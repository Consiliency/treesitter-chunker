"""Language registry for dynamic discovery and management of tree-sitter languages."""

from __future__ import annotations

import ctypes
import importlib.metadata
import importlib.util
import logging
import os
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from packaging.version import Version
from tree_sitter import Language, Parser

from chunker._internal.error_handling import log_grammar_discovery_summary
from chunker._internal.language_pack import REQUIRED_GRAMMARS
from chunker._internal.package_supplier import (
    package_grammar_build_dir,
    package_supplied_digest,
)
from chunker._internal.trusted_artifacts import copy_trusted_artifacts
from chunker.exceptions import (
    BAML_COMPANION_VERSIONS,
    BamlExtraRequiredError,
    LanguageNotFoundError,
    LibraryLoadError,
    ParserInitError,
)

logger = logging.getLogger(__name__)


def _platform_library_suffix() -> str:
    return {"darwin": ".dylib", "win32": ".dll"}.get(sys.platform, ".so")


def default_library_path() -> Path:
    """Return the default combined grammar library used by ``chunker.parser``.

    The package's ``languages<ext>`` is preferred when it exists; otherwise the
    checkout's ``build/my-languages<ext>``. Pin-holding components that need a
    registry (for example ``GrammarValidator.test_parse_samples``) build their
    own ``LanguageRegistry`` with this path instead of using ``chunker.parser``.
    """
    suffix = _platform_library_suffix()
    combined = package_grammar_build_dir() / f"languages{suffix}"
    if combined.exists():
        return combined
    return (
        Path(__file__).resolve().parent.parent.parent
        / "build"
        / f"my-languages{suffix}"
    )


def baml_companion_version() -> str | None:
    """Read the optional distribution version without loading its parser."""
    try:
        return version("treesitter-chunker-baml-grammar")
    except PackageNotFoundError:
        return None


def baml_companion_available() -> bool:
    """Check the reviewed optional distribution without loading its parser."""
    return baml_companion_version() in BAML_COMPANION_VERSIONS and (
        importlib.util.find_spec("treesitter_chunker_baml_grammar") is not None
    )


@dataclass
class LanguageMetadata:
    """Metadata about a tree-sitter language."""

    name: str
    version: str = "unknown"
    node_types_count: int = 0
    has_scanner: bool = False
    symbol_name: str = ""
    capabilities: dict[str, Any] = field(default_factory=dict)


def _baml_metadata() -> LanguageMetadata:
    companion_version = baml_companion_version()
    has_scanner = companion_version == "0.2.0"
    return LanguageMetadata(
        name="baml",
        version=companion_version or "unknown",
        has_scanner=has_scanner,
        symbol_name="tree_sitter_baml",
        capabilities={
            "compatible": None,
            "language_version": "unknown",
            "external_scanner": has_scanner,
            "companion_version": companion_version,
        },
    )


# Loaders return provenance with the exact Language they constructed. A probe
# can discard this pair without publishing anything to the registry.
type _LoadedGrammar = tuple[Language, str | None]


@dataclass(frozen=True)
class _OpenedLibrary:
    library: ctypes.CDLL
    path: Path
    digest: str | None
    cache_digest: str | None


class _DlInfo(ctypes.Structure):
    _fields_ = [
        ("filename", ctypes.c_char_p),
        ("base", ctypes.c_void_p),
        ("symbol", ctypes.c_char_p),
        ("symbol_address", ctypes.c_void_p),
    ]


def _owns_grammar_image(
    lib: ctypes.CDLL, private_path: Path, export: int, table: int
) -> bool:
    """Do both addresses belong to the admitted private image?

    Symbol lookup can find a dependency's export, and a local export can
    return a dependency's TSLanguage. An unknown owner cannot supply a key.
    """
    try:
        if sys.platform == "win32":
            owner = ctypes.WinDLL("kernel32")["GetModuleHandleExW"]
            owner.argtypes = [
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.POINTER(ctypes.c_void_p),
            ]
            owner.restype = ctypes.c_int
            handle = ctypes.c_void_p()
            # FROM_ADDRESS | UNCHANGED_REFCOUNT: inspect an existing mapping.
            return all(
                owner(0x6, address, ctypes.byref(handle))
                and handle.value == lib._handle
                for address in (export, table)
            )
        if sys.platform not in {"linux", "darwin"}:
            return False
        # Resolve dladdr from the running process, without loading a library.
        dladdr = ctypes.pythonapi["dladdr"]
        dladdr.argtypes = [ctypes.c_void_p, ctypes.POINTER(_DlInfo)]
        dladdr.restype = ctypes.c_int
        info = _DlInfo()
        # Admission creates this filename exclusively for this image. Compare
        # the loader's recorded spelling; never reopen its reported pathname.
        filename = os.fsencode(private_path)
        return all(
            dladdr(address, ctypes.byref(info)) and info.filename == filename
            for address in (export, table)
        )
    except (AttributeError, OSError, ValueError):
        return False


class LanguageRegistry:
    """Registry for discovering and managing tree-sitter languages."""

    def __init__(
        self,
        library_path: Path,
        *,
        trusted_artifacts: Mapping[str, Mapping[str, str]] | None = None,
    ):
        """Initialize the registry with a path to the compiled language library.

        Args:
                library_path: Path to the .so/.dll/.dylib file containing languages
                trusted_artifacts: Approved pins (language -> {"sha256": hex}).
                    Local compiled grammars are used only under their own pin,
                    or when they are RECORD-verified files of this package's
                    own wheel. ``None`` means no pins; the registry never reads
                    a pin file itself.
        """
        # Admission needs absolute candidate paths (a relative candidate is
        # never admitted), so relative spellings are made absolute here.
        self._library_path = Path(library_path).absolute()
        self._trusted_artifacts = copy_trusted_artifacts(trusted_artifacts)
        #: Set by ``chunker.parser`` when its user-config pin file is defective.
        self._pin_file_defect: str | None = None
        self._pack_failure = threading.local()
        self._local_rejections: dict[str, list[str]] = {}
        self._combined_languages: dict[str, _OpenedLibrary] = {}
        self._library_digest: str | None = None
        self._library: ctypes.CDLL | None = None
        self._languages: dict[str, tuple[Language | None, LanguageMetadata]] = {}
        self._lock = threading.RLock()
        self._selection_locks: WeakValueDictionary[str, threading.Lock] = (
            WeakValueDictionary()
        )
        self._selection_errors: dict[str, str] = {}
        self._discovered = False
        # Do not raise if the combined library is missing; discovery falls back
        # to per-language libraries (admitted under their pins) and the packages.
        if not self._library_path.exists():
            logger.debug(
                "Shared library not found at %s; will use fallbacks",
                self._library_path,
            )

    def record_pin_file_defect(self, defect: str | None) -> None:
        """Record why the parse path's user-config pin file supplied no pins.

        Set by ``chunker.parser`` when the file is defective; the defect is
        repeated in errors for languages that would have needed a pin.
        """
        self._pin_file_defect = defect

    def _reject(self, language: str, path: Path, reason: str) -> None:
        """Record why a local candidate for ``language`` was not used."""
        note = f"{path}: {reason}"
        notes = self._local_rejections.setdefault(language, [])
        if not any(existing.startswith(f"{path}: ") for existing in notes):
            notes.append(note)
        logger.debug("Local grammar %s not used for %s: %s", path, language, reason)

    def unavailable_cause(self, language: str) -> str | None:
        """Explain why local candidates for ``language`` were not used.

        Names rejected local candidates and their admission reason, and a
        defective user-config pin file, or returns ``None``.
        """
        parts = []
        failure = getattr(self._pack_failure, "last", None)
        if failure and failure[0] == language:
            parts.append(failure[1])
        rejected = self._local_rejections.get(language)
        if rejected:
            parts.append(
                "Local compiled grammars were not used: "
                + "; ".join(rejected)
                + ". Local grammars need an approved SHA-256 pin in the "
                "user-config pin file (trusted-artifacts.json) or "
                "trusted_artifacts=."
            )
        if self._pin_file_defect:
            parts.append(
                "The user-config pin file is defective and grants no local "
                f"trust: {self._pin_file_defect}"
            )
        return "\n".join(parts) or None

    def _with_pin_note(self, reason: str) -> str:
        if self._pin_file_defect:
            return (
                f"{reason} (the user-config pin file is defective and grants no "
                f"local trust: {self._pin_file_defect})"
            )
        return reason

    def _open_local_library(self, path: Path, language: str) -> _OpenedLibrary | None:
        """Open a local grammar library for ``language`` under the contract.

        A RECORD-verified file of our own wheel is loaded in place. Any other
        local file is admitted for ``language`` under its own pin and only the
        admitted private copy is loaded (rule 5 for combined libraries). An
        unpinned candidate is neither opened nor loaded.

        Returns:
            The library, loaded path and digest usable for provenance, or
            ``None`` on failure. In-place loads may have no usable digest.
        """
        path = Path(path).absolute()
        status, digest = package_supplied_digest(path)
        if status == "mismatch":
            self._reject(
                language, path, "integrity_mismatch (differs from the package RECORD)"
            )
            return None
        if status == "supplied" and digest is not None:
            # On Windows, ctypes.CDLL() won't find a DLL's dependencies unless
            # the containing directory is registered (WinError 126).
            dll_ctx = None
            if sys.platform == "win32" and hasattr(os, "add_dll_directory"):
                dll_ctx = os.add_dll_directory(str(path.parent))
            try:
                # An in-place dlopen may reuse an older mapping of this path.
                # Only the required grammars keep a RECORD identity.
                source_digest = digest if language in REQUIRED_GRAMMARS else None
                return _OpenedLibrary(
                    ctypes.CDLL(str(path)), path, source_digest, source_digest
                )
            except OSError as error:
                self._reject(language, path, f"load_failed ({error})")
                return None
            finally:
                if dll_ctx is not None:
                    dll_ctx.__exit__(None, None, None)
        # Imported here: native_admission imports chunker.grammar, whose package
        # imports this module.
        from chunker._internal.native_admission import (
            admitted_private_image,
            forget_private_copy,
        )

        result, copy = admitted_private_image(path, language, self._trusted_artifacts)
        if copy is None or result.artifact_sha256 is None:
            self._reject(language, path, result.reason)
            return None
        try:
            # Give the loader the canonical spelling of our private image so
            # dladdr can identify it without resolving a pathname after load.
            loaded_path = copy.path.resolve()
            digest = (
                result.artifact_sha256
                if language in REQUIRED_GRAMMARS or copy.runtime_dependencies_only
                else None
            )
            return _OpenedLibrary(
                ctypes.CDLL(str(loaded_path)),
                loaded_path,
                result.artifact_sha256,
                digest,
            )
        except OSError as error:
            forget_private_copy(language, result.artifact_sha256)
            self._reject(language, path, f"load_failed ({error})")
            return None

    def _load_library(self) -> ctypes.CDLL:
        """Load the combined library in place when it is package-supplied.

        A combined library that is not a RECORD-verified file of our own wheel
        is never mapped as a whole; its pinned languages are admitted one by
        one in ``_discover_symbols``.
        """
        if self._library is None:
            if not self._library_path.exists():
                logger.info(
                    "Combined library %s is unavailable; relying on fallback discovery",
                    self._library_path,
                )
                raise LibraryLoadError(
                    self._library_path, "combined library not present"
                )
            status, digest = package_supplied_digest(self._library_path)
            if status != "supplied":
                raise LibraryLoadError(
                    self._library_path,
                    "not a package-supplied library; local languages load only "
                    "under their own pins",
                )
            self._library_digest = digest
            try:
                self._library = ctypes.CDLL(str(self._library_path))
                logger.info("Loaded library from %s", self._library_path)
            except OSError as e:
                logger.debug(
                    "Failed to load shared library %s: %s",
                    self._library_path,
                    e,
                )
                raise LibraryLoadError(self._library_path, str(e)) from e
        return self._library

    def _discover_symbols(self) -> list[tuple[str, str]]:
        """Discover available language symbols by scanning regimented grammar directories.

        Returns:
                List of (language_name, symbol_name) tuples
        """
        symbols = []

        # A configured combined library is not named after any one language, so
        # filename-derived discovery cannot reveal these required overrides.
        # Inspect the loaded image for overrides of the required grammar wheels
        # without invoking either native symbol during discovery.
        if self._library_path.is_file():
            try:
                combined_library = self._load_library()
            except LibraryLoadError:
                combined_library = None
            if combined_library is None:
                # Rule 5: try only pinned languages, each admitted on its own
                # pin; never inspect symbols of an unadmitted library.
                for lang_name in sorted(self._trusted_artifacts):
                    opened = self._open_local_library(self._library_path, lang_name)
                    if opened is None:
                        continue
                    symbol_name = f"tree_sitter_{lang_name}"
                    if hasattr(opened.library, symbol_name):
                        self._combined_languages[lang_name] = opened
                        symbols.append((lang_name, symbol_name))
            else:
                for lang_name in REQUIRED_GRAMMARS:
                    symbol_name = f"tree_sitter_{lang_name}"
                    if hasattr(combined_library, symbol_name):
                        symbols.append((lang_name, symbol_name))
                        logger.debug(
                            "Found language symbol %s in configured combined library %s",
                            symbol_name,
                            self._library_path,
                        )

        # PRIMARY SOURCE FOR DEV CHECKOUTS: sibling build directory next to the
        # configured combined library path (e.g. build/python.so, build/rust.so).
        build_dir = self._library_path.parent
        if build_dir.exists():
            logger.info("Scanning configured build directory: %s", build_dir)
            symbols.extend(self._scan_directory_for_languages(build_dir))

        # SECONDARY SOURCE: Package grammar directory (deterministic location)
        package_grammar_build = package_grammar_build_dir()
        if package_grammar_build.exists():
            logger.info("Scanning package grammar directory: %s", package_grammar_build)
            symbols.extend(self._scan_directory_for_languages(package_grammar_build))

        # TERTIARY SOURCE: User cache directory (if configured)
        user_cache = Path.home() / ".cache" / "treesitter-chunker" / "build"
        if user_cache.exists():
            logger.info("Scanning user cache directory: %s", user_cache)
            symbols.extend(self._scan_directory_for_languages(user_cache))

        # OVERRIDE SOURCE: Environment variable (for development/testing)
        from os import getenv as _getenv

        override = _getenv("CHUNKER_GRAMMAR_BUILD_DIR")
        if override:
            override_path = Path(override).absolute()
            if override_path.exists():
                logger.info("Scanning override directory: %s", override_path)
                symbols.extend(self._scan_directory_for_languages(override_path))

        # Remove duplicates while preserving order
        seen = set()
        unique_symbols = []
        for lang_name, symbol_name in symbols:
            if lang_name not in seen:
                seen.add(lang_name)
                unique_symbols.append((lang_name, symbol_name))

        logger.info("Discovered %s unique language symbols", len(unique_symbols))
        return unique_symbols

    def _scan_directory_for_languages(self, directory: Path) -> list[tuple[str, str]]:
        """Scan a specific directory for language libraries.

        Args:
            directory: Directory to scan for .so/.dll/.dylib files

        Returns:
            List of (language_name, symbol_name) tuples found in this directory
        """
        symbols = []
        # Use the platform-native shared library extension so that .dylib files
        # on macOS and .dll files on Windows are found even when _library_path
        # was constructed with a ".so" fallback extension.
        _platform_suffix = {
            "darwin": ".dylib",
            "win32": ".dll",
        }.get(sys.platform, ".so")
        combined_suffix = _platform_suffix

        for file_path in directory.glob(f"*{combined_suffix}"):
            if file_path.is_file():
                # Extract language name from filename (e.g., "python.so" -> "python")
                lang_name = file_path.stem
                symbol_name = f"tree_sitter_{lang_name}"
                if (
                    lang_name not in self._trusted_artifacts
                    and package_supplied_digest(file_path)[0] == "local"
                ):
                    # Scan directories confer no trust: without a pin the
                    # candidate is neither opened nor loaded.
                    self._reject(lang_name, file_path, "untrusted (no pin)")
                    continue

                # Validate this is a language library by checking for the symbol
                if self._validate_language_library(file_path, symbol_name):
                    symbols.append((lang_name, symbol_name))
                    logger.debug(
                        "Found language library: %s -> %s",
                        file_path.name,
                        lang_name,
                    )
                else:
                    logger.warning(
                        "File %s exists but doesn't contain expected symbol %s",
                        file_path.name,
                        symbol_name,
                    )

        return symbols

    def _validate_language_library(self, library_path: Path, symbol_name: str) -> bool:
        """Validate that a library file contains the expected language symbol.

        Args:
            library_path: Path to the library file
            symbol_name: Expected symbol name (e.g., "tree_sitter_python")

        Returns:
            True if the library contains the expected symbol
        """
        try:
            opened = self._open_local_library(library_path, library_path.stem)
            if opened is None:
                return False
            # Check if the symbol exists (only on a supplied or admitted library)
            if hasattr(opened.library, symbol_name):
                # Additional validation: try to create a Language object
                try:
                    self._language_from_ctypes_symbol(
                        opened.library,
                        symbol_name,
                        opened.path,
                        library_path.stem,
                        digest=opened.cache_digest,
                    )
                    return True
                except Exception as e:
                    from chunker._internal.native_admission import forget_private_copy

                    if opened.digest is not None:
                        forget_private_copy(library_path.stem, opened.digest)
                    self._reject(
                        library_path.stem,
                        Path(library_path).absolute(),
                        f"load_failed ({e})",
                    )
                    language_name = symbol_name.removeprefix("tree_sitter_")
                    if language_name in REQUIRED_GRAMMARS and isinstance(e, ValueError):
                        self._selection_errors[language_name] = (
                            f"Selected custom grammar failed to load: {e}"
                        )
                    logger.warning(
                        "Library %s has symbol %s but failed Language creation: %s",
                        library_path.name,
                        symbol_name,
                        e,
                    )
                    return False
            return False
        except (OSError, AttributeError) as e:
            logger.debug("Failed to validate library %s: %s", library_path.name, e)
            return False

    def _language_from_ctypes_symbol(
        self,
        lib: ctypes.CDLL,
        symbol_name: str,
        library_path: Path,
        language_name: str,
        *,
        digest: str | None = None,
    ) -> _LoadedGrammar:
        """Construct a tree-sitter Language from a loaded ctypes grammar symbol.

        ``digest`` is the admitted (or RECORD-verified) SHA-256 of the loaded
        bytes; the ``custom:sha256:`` source label uses it, never a re-read.
        """
        func = getattr(lib, symbol_name)
        func.restype = ctypes.c_void_p
        lang_ptr = func()
        if not lang_ptr:
            raise ValueError(
                f"{library_path} symbol {symbol_name} returned null for {language_name}"
            )

        py_capsule_new = ctypes.pythonapi.PyCapsule_New
        py_capsule_new.restype = ctypes.py_object
        py_capsule_new.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p]
        capsule = py_capsule_new(
            ctypes.c_void_p(lang_ptr),
            b"tree_sitter.Language",
            None,
        )
        language = Language(capsule)
        if digest is None and language_name in REQUIRED_GRAMMARS:
            raise ValueError(f"{library_path}: no admitted digest for {language_name}")
        if digest is not None and language_name not in REQUIRED_GRAMMARS:
            export = ctypes.cast(func, ctypes.c_void_p).value
            if export is None or not _owns_grammar_image(
                lib, library_path, export, lang_ptr
            ):
                digest = None
        return language, f"custom:sha256:{digest}" if digest else None

    def _select(self, loaded: _LoadedGrammar, metadata: LanguageMetadata) -> Language:
        """Publish a Language and its validated metadata as a single selection."""
        language, source = loaded
        # Listing may be reading the placeholder while a lazy load completes.
        metadata = replace(metadata, capabilities=metadata.capabilities.copy())
        if metadata.name in REQUIRED_GRAMMARS and source is None:
            raise ParserInitError(
                metadata.name, "Selected grammar provenance is unavailable"
            )
        try:
            Parser(language)
        except (TypeError, ValueError) as exc:
            if metadata.name == "baml" or metadata.name in REQUIRED_GRAMMARS:
                raise ParserInitError(
                    metadata.name, f"Selected grammar is incompatible: {exc}"
                ) from exc
            # The parser factory may fall back to the pack for this language.
            # Its extraction cannot be keyed by the rejected local grammar.
            metadata.capabilities["compatible"] = False
        else:
            metadata.capabilities["compatible"] = True
            if source is not None:
                metadata.capabilities["grammar_source"] = source
        metadata.version = str(language.abi_version)
        metadata.node_types_count = language.node_kind_count
        metadata.capabilities["language_version"] = metadata.version
        with self._lock:
            self._languages[metadata.name] = (language, metadata)
            self._selection_errors.pop(metadata.name, None)
        return language

    def discover_languages(self) -> dict[str, LanguageMetadata]:
        """Discover available languages and return their metadata."""
        return self.get_all_metadata()

    def _discover(self) -> None:
        if self._discovered:
            return
        try:
            lib = self._load_library()
        except LibraryLoadError:
            # Use nm fallback symbols when library cannot be loaded
            lib = None
        local_languages = []
        symbols = self._discover_symbols()
        if lib is None:
            # No combined library available - will rely on individual language libraries
            logger.info(
                "No combined library available, will scan for individual language libraries",
            )
        logger.info("Discovered %s potential language symbols", len(symbols))
        for lang_name, symbol_name in symbols:
            if lang_name == "baml":
                continue
            try:
                if lib is None:
                    combined = self._combined_languages.get(lang_name)
                    loaded = None
                    combined_error: Exception | None = None
                    if combined is not None:
                        try:
                            loaded = self._language_from_ctypes_symbol(
                                combined.library,
                                symbol_name,
                                combined.path,
                                lang_name,
                                digest=combined.cache_digest,
                            )
                        except (AttributeError, OSError, ValueError) as exc:
                            from chunker._internal.native_admission import (
                                forget_private_copy,
                            )

                            if combined.digest is not None:
                                forget_private_copy(lang_name, combined.digest)
                            combined_error = exc
                            self._reject(
                                lang_name, self._library_path, f"load_failed ({exc})"
                            )
                    if loaded is None:
                        # Try to load from individual library instead of just creating placeholder
                        loaded = self._try_load_from_individual_library_safely(
                            lang_name
                        )
                    if (
                        loaded is None
                        and lang_name in REQUIRED_GRAMMARS
                        and isinstance(combined_error, ValueError)
                    ):
                        # A selected (pinned) custom grammar that fails never
                        # silently falls back to the official provider.
                        raise ParserInitError(
                            lang_name,
                            f"Selected custom grammar failed to load: {combined_error}",
                        ) from combined_error
                    has_scanner = lang_name == "cpp"
                else:
                    try:
                        loaded = self._language_from_ctypes_symbol(
                            lib,
                            symbol_name,
                            self._library_path,
                            lang_name,
                            digest=(
                                self._library_digest
                                if lang_name in REQUIRED_GRAMMARS
                                else None
                            ),
                        )
                        has_scanner = hasattr(
                            lib,
                            f"{symbol_name}_external_scanner_create",
                        )
                    except (
                        AttributeError,
                        OSError,
                        ValueError,
                        DeprecationWarning,
                    ) as exc:
                        # Combined library missing symbol; try individual per-language library
                        loaded = self._try_load_from_individual_library_safely(
                            lang_name
                        )
                        if loaded is None:
                            if lang_name in REQUIRED_GRAMMARS and isinstance(
                                exc, ValueError
                            ):
                                raise ParserInitError(
                                    lang_name,
                                    f"Selected custom grammar failed to load: {exc}",
                                ) from exc
                            raise
                        has_scanner = True
                metadata = LanguageMetadata(
                    name=lang_name,
                    symbol_name=symbol_name,
                    has_scanner=has_scanner,
                    version="14",
                    capabilities={
                        "external_scanner": has_scanner,
                        "compatible": True,
                        "language_version": "14",
                    },
                )
                if loaded is None:
                    self._languages[lang_name] = (None, metadata)
                else:
                    self._select(loaded, metadata)
                local_languages.append(lang_name)

                logger.debug(
                    "Loaded language '%s' from symbol '%s'",
                    lang_name,
                    symbol_name,
                )
            except AttributeError as e:
                logger.warning("Failed to load symbol '%s': %s", symbol_name, e)
            except ParserInitError as e:
                self._languages.pop(lang_name, None)
                self._selection_errors[lang_name] = e.reason
                logger.error("Error loading language '%s': %s", lang_name, e)
            except (IndexError, KeyError, OSError) as e:
                logger.error("Error loading language '%s': %s", lang_name, e)
        # Advertise the required grammars, also if the pack is unavailable, and
        # pack languages without downloading or loading every grammar.
        from chunker._internal.language_pack import list_pack_languages

        for name in (*REQUIRED_GRAMMARS, *list_pack_languages()):
            if name == "baml":
                continue
            if name not in self._languages:
                metadata = LanguageMetadata(
                    name=name,
                    symbol_name=f"tree_sitter_{name}",
                    capabilities={
                        "external_scanner": None,
                        "compatible": None,
                        "language_version": "unknown",
                    },
                )
                self._languages[name] = (None, metadata)
        if "baml" not in self._languages and baml_companion_available():
            metadata = _baml_metadata()
            self._languages["baml"] = (None, metadata)
        self._discovered = True

        # Use enhanced error logging for discovery summary
        log_grammar_discovery_summary(
            local_languages,
            total_expected=30,
            available_languages=self._get_all_available_languages(),
        )

    def _try_load_from_individual_library(self, name: str) -> _LoadedGrammar | None:
        """Attempt to load a language from an individual per-language library.

        This provides a fallback path when the combined library does not
        include a requested language but a separately built library exists,
        e.g. built via the grammar manager.
        """
        # Determine candidate directories: next to the combined library,
        # an env override, and the user cache path (~/.cache/treesitter-chunker/build)
        base_dir = Path(self._library_path).parent
        search_dirs: list[Path] = [base_dir]

        # Add package grammar build directory where individual .so files are located
        package_grammar_build = package_grammar_build_dir()
        if package_grammar_build.exists():
            search_dirs.append(package_grammar_build)

        from os import getenv as _getenv

        override = _getenv("CHUNKER_GRAMMAR_BUILD_DIR")
        if override:
            search_dirs.append(Path(override).absolute())
        user_cache = Path.home() / ".cache" / "treesitter-chunker" / "build"
        search_dirs.append(user_cache)
        combined_suffix = Path(self._library_path).suffix or ".so"
        # Try multiple filename variants to account for alias differences (e.g., c_sharp -> csharp)
        alt_names = [name]
        simplified = name.replace("_", "")
        if simplified != name:
            alt_names.append(simplified)
        hyphenated = name.replace("_", "-")
        if hyphenated != name and hyphenated not in alt_names:
            alt_names.append(hyphenated)
        for directory in search_dirs:
            for candidate_name in alt_names:
                path_candidate = directory / f"{candidate_name}{combined_suffix}"
                if path_candidate.exists():
                    opened = None
                    try:
                        opened = self._open_local_library(path_candidate, name)
                        if opened is None:
                            continue
                        symbol_name = f"tree_sitter_{name}"
                        language = self._language_from_ctypes_symbol(
                            opened.library,
                            symbol_name,
                            opened.path,
                            name,
                            digest=opened.cache_digest,
                        )
                        logger.info(
                            "Loaded '%s' from individual library %s",
                            name,
                            path_candidate,
                        )
                        return language
                    except (
                        AttributeError,
                        OSError,
                        ValueError,
                        DeprecationWarning,
                    ) as e:
                        from chunker._internal.native_admission import (
                            forget_private_copy,
                        )

                        if opened is not None and opened.digest is not None:
                            forget_private_copy(name, opened.digest)
                        if opened is not None:
                            self._reject(
                                name, path_candidate.absolute(), f"load_failed ({e})"
                            )
                        if name in REQUIRED_GRAMMARS and isinstance(e, ValueError):
                            self._selection_errors[name] = (
                                f"Selected custom grammar failed to load: {e}"
                            )
                        logger.debug(
                            "Failed loading '%s' from %s: %s",
                            name,
                            path_candidate,
                            e,
                        )
        if name in self._selection_errors:
            raise ParserInitError(
                name, self._with_pin_note(self._selection_errors[name])
            )
        return None

    def _try_load_from_individual_library_safely(
        self, name: str
    ) -> _LoadedGrammar | None:
        """Attempt individual-library loading without making local failures terminal."""
        try:
            return self._try_load_from_individual_library(name)
        except (AttributeError, OSError, ValueError, DeprecationWarning) as e:
            logger.debug("Failed loading '%s' from individual library: %s", name, e)
            return None

    def get_language(self, name: str) -> Language:
        """Get a specific language, with lazy loading.

        Resolution order:
        1. Compiled grammar in package data directory
        2. Compiled grammar in user cache
        3. Required grammar wheels, then language pack (if available)
        4. Raise LanguageNotFoundError with guidance

        Args:
                name: Language name (e.g., 'python', 'rust')

        Returns:
                Tree-sitter Language instance

        Raises:
                LanguageNotFoundError: If language is not available
                LanguageLoadError: If language fails to load
        """
        with self._selection_lock(name):
            return self._get_language(name)

    def _selection_lock(self, name: str) -> threading.Lock:
        # An unrelated lazy pack download must not hold up an installed grammar.
        # Weak values release locks once the last lookup for a name completes.
        with self._lock:
            if name != "baml":
                self._discover()
            lock = self._selection_locks.get(name)
            if lock is None:
                lock = threading.Lock()
                self._selection_locks[name] = lock
            return lock

    def _get_language(self, name: str) -> Language:
        if name == "baml" and not baml_companion_available():
            installed = baml_companion_version()
            if installed is not None:
                raise BamlExtraRequiredError(installed)
            raise BamlExtraRequiredError
        if name in self._selection_errors:
            raise ParserInitError(
                name, self._with_pin_note(self._selection_errors[name])
            )
        entry = self._languages.get(name)
        if entry is not None and entry[0] is not None:
            return entry[0]
        if name == "baml":
            try:
                from treesitter_chunker_baml_grammar import language as baml_language

                loaded: _LoadedGrammar | None = (Language(baml_language()), None)
            except (ImportError, ValueError, TypeError) as exc:
                raise ParserInitError("baml", f"companion load failed: {exc}") from exc
        else:
            loaded = self._try_load_from_individual_library_safely(name)
            if loaded is None:
                loaded = self._try_load_from_language_pack(name)
        if loaded is None:
            raise LanguageNotFoundError(
                name,
                self._get_all_available_languages(),
                cause=self.unavailable_cause(name),
            )
        if entry is not None:
            metadata = entry[1]
        elif name == "baml":
            metadata = _baml_metadata()
        else:
            metadata = LanguageMetadata(name=name, symbol_name=f"tree_sitter_{name}")
        return self._select(loaded, metadata)

    def _try_load_from_language_pack(self, name: str) -> _LoadedGrammar | None:
        """Attempt a required grammar wheel or the language-pack fallback.

        This provides a fallback when no local compiled grammar is available.
        The language pack provides downloadable pre-compiled grammars for 371 languages.

        Args:
            name: Language name (e.g., "python", "rust")

        Returns:
            The loaded Language and its available source, or None.
        """
        try:
            from chunker._internal.language_pack import (
                PackAcquisitionTimeoutError,
                get_language_from_pack,
            )

            self._pack_failure.last = None

            language = get_language_from_pack(name)
            if language is None:
                return None
            source = None
            if (required := REQUIRED_GRAMMARS.get(name)) is not None:
                distribution = required.distribution
                try:
                    installed = version(distribution)
                    Version(installed)
                except Exception as exc:
                    # Damaged metadata can raise anything. Without a valid version,
                    # caches could mix the output of two grammars.
                    raise ParserInitError(
                        name,
                        f"Required {distribution}=={required.version} has no valid "
                        f"version in its metadata: {exc}. "
                        "Reinstall the declared grammar distribution.",
                    ) from exc
                source = f"official:{distribution}@{installed}"
            logger.info("Loaded '%s' from packaged grammar provider", name)
            return language, source
        except ImportError:
            # language_pack module not available (shouldn't happen with our deps)
            logger.debug("language_pack module not available")
            return None
        except PackAcquisitionTimeoutError as exc:
            self._pack_failure.last = (name, str(exc))
            return None

    def _get_all_available_languages(self) -> list[str]:
        """Get all available languages including those from the language pack.

        Returns:
            Combined list of all available language names
        """
        available = [name for name in list(self._languages) if name != "baml"]
        available += [name for name in REQUIRED_GRAMMARS if name not in available]
        try:
            from chunker._internal.language_pack import list_pack_languages

            pack_languages = list_pack_languages()
            for lang in pack_languages:
                if lang == "baml":
                    continue
                if lang not in available:
                    available.append(lang)
        except ImportError:
            pass
        if baml_companion_available() and "baml" not in available:
            available.append("baml")
        return sorted(available)

    def list_languages(self) -> list[str]:
        """List all available language names.

        Returns:
                Sorted list of language names including those from the language pack
        """
        with self._lock:
            self._discover()
            return self._get_all_available_languages()

    def get_metadata(self, name: str) -> LanguageMetadata:
        """Return a snapshot of the metadata for the grammar selected by name."""
        with self._selection_lock(name):
            if (
                name != "baml"
                and name not in self._languages
                and name not in self._trusted_artifacts
            ):
                raise LanguageNotFoundError(name, list(self._languages))
            self._get_language(name)
            metadata = self._languages[name][1]
            return replace(metadata, capabilities=metadata.capabilities.copy())

    def has_language(self, name: str) -> bool:
        """Check if a language is available.

        Args:
                name: Language name

        Returns:
                True if language is available
        """
        if name == "baml":
            return baml_companion_available()
        with self._selection_lock(name):
            if name in self._selection_errors:
                return True
            entry = self._languages.get(name)
            if entry is not None and entry[0] is not None:
                return True
            loaded = self._try_load_from_individual_library_safely(name)
            if loaded is None:
                loaded = self._try_load_from_language_pack(name)
            return loaded is not None

    def get_all_metadata(self) -> dict[str, LanguageMetadata]:
        """Return metadata snapshots without selecting any advertised grammar."""
        with self._lock:
            self._discover()
            return {
                name: replace(meta, capabilities=meta.capabilities.copy())
                for name, (_, meta) in self._languages.items()
            }
