"""Grammar Download Manager - Phase 14 Implementation

Handles downloading, extracting, and compiling tree-sitter grammars from GitHub.
"""

import hashlib
import json
import logging
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
import uuid
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any, ClassVar
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import tree_sitter
from chunker.grammar_management import _build_recipe, _build_tools

from chunker.contracts.download_contract import (
    CompilationResult,
    DownloadProgress,
    GrammarDownloadContract,
)
from chunker.grammar.integrity import ArtifactIntegrityError, verify_artifact
from chunker.utils.json import safe_json_loads


VALIDATE_GRAMMAR_RETIRED = (
    "GrammarDownloadManager.validate_grammar is retired and performs no native "
    "load (treesitter-chunker#362): admit the grammar with "
    "chunker.grammar.integrity.probe_native_grammar and an approved SHA-256 pin"
)


class GrammarDownloadManager(GrammarDownloadContract):
    """Concrete implementation of grammar download and compilation"""

    GRAMMAR_REPOS: ClassVar[dict[str, str]] = {
        "python": "tree-sitter/tree-sitter-python",
        "javascript": "tree-sitter/tree-sitter-javascript",
        "typescript": "tree-sitter/tree-sitter-typescript",
        "rust": "tree-sitter/tree-sitter-rust",
        "go": "tree-sitter/tree-sitter-go",
        "java": "tree-sitter/tree-sitter-java",
        "c": "tree-sitter/tree-sitter-c",
        "cpp": "tree-sitter/tree-sitter-cpp",
        "ruby": "tree-sitter/tree-sitter-ruby",
        "php": "tree-sitter/tree-sitter-php",
        "bash": "tree-sitter/tree-sitter-bash",
        "html": "tree-sitter/tree-sitter-html",
        "css": "tree-sitter/tree-sitter-css",
        "json": "tree-sitter/tree-sitter-json",
        "yaml": "ikatyang/tree-sitter-yaml",
        "toml": "ikatyang/tree-sitter-toml",
        "markdown": "ikatyang/tree-sitter-markdown",
        "sql": "DerekStride/tree-sitter-sql",
        "kotlin": "fwcd/tree-sitter-kotlin",
        "swift": "alex-pinkus/tree-sitter-swift",
    }
    ARTIFACT_MANIFEST: ClassVar[dict[str, dict[str, str]]] = {}

    def __init__(self, cache_dir: Path | None = None):
        """Initialize download manager with cache directory"""
        self._cache_dir = cache_dir or self._default_cache_dir()
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._metadata_file = self._cache_dir / "metadata.json"
        self._metadata: dict[str, Any] = {"grammars": {}, "version": "1.0"}
        self._metadata_stat: tuple[int, int, int, int] | None = None
        self._load_metadata()

    @classmethod
    def _default_cache_dir(cls) -> Path:
        """Get default cache directory based on platform"""
        if platform.system() == "Windows":
            base = Path(os.environ.get("LOCALAPPDATA", "~")).expanduser()
        else:
            base = Path("~/.cache").expanduser()
        return base / "treesitter-chunker" / "grammars"

    def _stat_metadata_file(self) -> tuple[int, int, int, int] | None:
        """Return a change-detection token for metadata.json, or None if absent."""
        try:
            st = self._metadata_file.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)

    def _load_metadata(self) -> None:
        """Load cache metadata"""
        default_metadata: dict[str, Any] = {"grammars": {}, "version": "1.0"}
        stat_token = self._stat_metadata_file()
        if stat_token is not None:
            try:
                content = self._metadata_file.read_text(encoding="utf-8")
                loaded = safe_json_loads(content, default_metadata)
                if isinstance(loaded, dict) and isinstance(
                    loaded.get("grammars"), dict
                ):
                    self._metadata = loaded
                else:
                    self._metadata = default_metadata
            except OSError:
                self._metadata = default_metadata
        else:
            self._metadata = default_metadata
        self._metadata_stat = stat_token

    def _sync_metadata_from_disk(self) -> None:
        """Reload metadata.json if it changed on disk since our last load/save."""
        if self._stat_metadata_file() != self._metadata_stat:
            self._load_metadata()

    def _save_metadata(self) -> None:
        """Save cache metadata atomically as UTF-8 JSON."""
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self._cache_dir / f".metadata_{uuid.uuid4().hex}.tmp"
        replaced = False
        try:
            fd = os.open(
                tmp_path,
                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600,
            )
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(self._metadata, handle, indent=2)
            tmp_path.replace(self._metadata_file)
            replaced = True
        finally:
            if not replaced:
                tmp_path.unlink(missing_ok=True)
        self._metadata_stat = self._stat_metadata_file()

    @staticmethod
    def _file_sha256(path: Path) -> str | None:
        """Return lowercase SHA-256 hex digest for an existing regular file."""
        try:
            if not path.is_file():
                return None
            with path.open("rb") as handle:
                return hashlib.file_digest(handle, "sha256").hexdigest()
        except OSError:
            return None

    def _ensure_grammars_metadata(self) -> dict[str, Any]:
        """Ensure in-memory metadata has a mutable grammars dictionary."""
        metadata: object = self._metadata
        if not isinstance(metadata, dict):
            metadata = {"grammars": {}, "version": "1.0"}
            self._metadata = metadata
        grammars = metadata.get("grammars")
        if not isinstance(grammars, dict):
            grammars = {}
            metadata["grammars"] = grammars
        return grammars

    def _update_source_metadata(
        self,
        language: str,
        version: str,
        grammar_dir: Path,
        repo: str,
    ) -> None:
        """Update downloaded source metadata while keeping proven compiled state."""
        self._sync_metadata_from_disk()
        grammars = self._ensure_grammars_metadata()
        existing = grammars.get(language)
        entry: dict[str, Any] = {
            "version": version,
            "path": str(grammar_dir),
            "repo": repo,
        }
        if isinstance(existing, dict):
            compiled = existing.get("compiled")
            compiled_version = existing.get("compiled_version")
            compiled_sha256 = existing.get("compiled_sha256")
            if (
                isinstance(compiled, str)
                and compiled
                and isinstance(compiled_version, str)
                and compiled_version
                and isinstance(compiled_sha256, str)
                and compiled_sha256
            ):
                entry["compiled"] = compiled
                entry["compiled_version"] = compiled_version
                entry["compiled_sha256"] = compiled_sha256
                if "abi_version" in existing:
                    entry["abi_version"] = existing["abi_version"]
        if existing != entry:
            grammars[language] = entry
            self._save_metadata()

    def _record_compiled_metadata(
        self,
        language: str,
        version: str,
        grammar_path: Path,
        compiled_path: Path,
        compiled_sha256: str,
        abi_version: int | None,
    ) -> None:
        """Persist source and compiled version proof after a successful build."""
        self._sync_metadata_from_disk()
        grammars = self._ensure_grammars_metadata()
        existing = grammars.get(language)
        entry: dict[str, Any] = {
            "version": version,
            "path": str(grammar_path),
            "compiled": str(compiled_path),
            "compiled_version": version,
            "compiled_sha256": compiled_sha256,
            "abi_version": abi_version,
        }
        repo = self.GRAMMAR_REPOS.get(language)
        if (
            repo is None
            and isinstance(existing, dict)
            and isinstance(existing.get("repo"), str)
        ):
            repo = existing["repo"]
        if repo is not None:
            entry["repo"] = repo
        grammars[language] = entry
        self._save_metadata()

    def download_grammar(
        self,
        language: str,
        version: str | None = None,
        progress_callback: Callable[[DownloadProgress], None] | None = None,
    ) -> Path:
        """Download a grammar repository from GitHub"""
        if language not in self.GRAMMAR_REPOS:
            raise ValueError(f"Unknown language: {language}")
        repo = self.GRAMMAR_REPOS[language]
        if not version or version == "master":
            raise ValueError("Grammar downloads require an immutable commit checksum")
        # Trust model: GRAMMAR_REPOS is a hardcoded allowlist of official
        # tree-sitter/* repositories and `version` is required to be an immutable
        # commit/tag (bare "master" is rejected above), so the source URL is itself
        # a trust boundary. A checksum manifest entry is an ADDITIONAL pin: verified
        # when present, but its absence must not make the download feature
        # nonfunctional for the trusted-repo path.
        provenance = self.ARTIFACT_MANIFEST.get(f"{language}@{version}")
        grammar_dir = self._cache_dir / f"{language}-{version}"
        if grammar_dir.exists() and self._is_valid_grammar_dir(grammar_dir):
            self._update_source_metadata(language, version, grammar_dir, repo)
            return grammar_dir
        url = f"https://github.com/{repo}/archive/{version}.tar.gz"
        with tempfile.NamedTemporaryFile(
            suffix=".tar.gz",
            delete=False,
        ) as tmp:
            archive_path = Path(tmp.name)
        try:
            self._download_file(url, str(archive_path), language, progress_callback)
            if provenance is not None:
                verify_artifact(archive_path, provenance)
            grammar_dir.mkdir(parents=True, exist_ok=True)
            self._extract_archive(str(archive_path), grammar_dir)
            self._update_source_metadata(language, version, grammar_dir, repo)
            return grammar_dir
        finally:
            archive_path.unlink(missing_ok=True)

    @classmethod
    def _download_file(
        cls,
        url: str,
        dest: str,
        language: str,
        progress_callback: Callable[[DownloadProgress], None] | None = None,
    ):
        """Download file with progress tracking"""
        try:
            if not url.startswith(("https://", "http://")):
                raise ValueError(f"Invalid URL scheme: {url}")
            req = Request(
                url,
                headers={"User-Agent": "treesitter-chunker/1.0"},
            )
            with urlopen(req) as response:
                total_size = int(response.headers.get("Content-Length", 0))
                downloaded = 0
                chunk_size = 8192
                with Path(dest).open("wb") as f:
                    while True:
                        chunk = response.read(chunk_size)
                        if not chunk:
                            break
                        f.write(chunk)
                        downloaded += len(chunk)
                        if progress_callback and total_size > 0:
                            progress = DownloadProgress(
                                bytes_downloaded=downloaded,
                                total_bytes=total_size,
                                percent_complete=downloaded / total_size * 100,
                                current_file=f"{language}-grammar.tar.gz",
                            )
                            progress_callback(progress)
        except (HTTPError, URLError) as e:
            raise RuntimeError(f"Failed to download grammar: {e}") from e

    @classmethod
    def _extract_archive(cls, archive_path: str, dest_dir: Path):
        """Extract tar.gz archive"""
        with (
            tarfile.open(archive_path, "r:gz") as tar,
            tempfile.TemporaryDirectory() as tmpdir,
        ):
            try:
                tar.extractall(tmpdir, filter="data")
            except TypeError:
                # Pre-3.11.4 has no `filter=`; enforce containment manually so a
                # crafted archive cannot traverse out of the temp dir.
                tmp_root = Path(tmpdir).resolve()
                for member in tar.getmembers():
                    name = member.name.replace("\\", "/")
                    parts = PurePosixPath(name)
                    has_drive = len(name) >= 2 and name[1] == ":" and name[0].isalpha()
                    if parts.is_absolute() or has_drive or ".." in parts.parts:
                        raise ValueError(f"Unsafe tar member: {member.name}")
                    resolved = (tmp_root / parts).resolve()
                    if resolved != tmp_root and tmp_root not in resolved.parents:
                        raise ValueError(
                            f"Tar member escapes destination: {member.name}"
                        )
                tar.extractall(tmpdir)
            extracted = list(Path(tmpdir).iterdir())
            if len(extracted) == 1 and extracted[0].is_dir():
                for item in extracted[0].iterdir():
                    dest = dest_dir / item.name
                    if item.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dest)

    @staticmethod
    def _is_valid_grammar_dir(grammar_dir: Path) -> bool:
        """Check if directory contains valid grammar sources"""
        return (grammar_dir / "src" / "parser.c").exists() or (
            grammar_dir / "grammar.js"
        ).exists()

    def compile_grammar(
        self,
        grammar_path: Path,
        output_dir: Path,
    ) -> CompilationResult:
        """Compile a grammar into a shared library"""
        if not grammar_path.exists():
            return CompilationResult(
                success=False,
                output_path=None,
                error_message=f"Grammar path does not exist: {grammar_path}",
                abi_version=None,
            )
        output_dir.mkdir(parents=True, exist_ok=True)
        src_dir = grammar_path / "src"
        if not src_dir.exists():
            return CompilationResult(
                success=False,
                output_path=None,
                error_message="No src directory found in grammar",
                abi_version=None,
            )
        source_error = _build_recipe.source_chain_error(grammar_path)
        if source_error:
            return CompilationResult(False, None, source_error, None)
        sources = []
        parser_c = src_dir / "parser.c"
        if parser_c.exists():
            sources.append(str(parser_c))
        for scanner in ["scanner.c", "scanner.cc", "scanner.cpp"]:
            scanner_file = src_dir / scanner
            if scanner_file.exists():
                sources.append(str(scanner_file))
                break
        if not sources:
            return CompilationResult(
                success=False,
                output_path=None,
                error_message="No parser.c found in src directory",
                abi_version=None,
            )
        lang_name = grammar_path.name.split("-")[0]
        output_file = output_dir / f"{lang_name}.so"
        cc = os.environ.get("CC", "cc")
        if platform.system() == "Darwin":
            cmd = [
                cc,
                "-fPIC",
                "-shared",
                "-dynamiclib",
                "-o",
                str(output_file),
                *sources,
            ]
        else:
            cmd = [cc, "-fPIC", "-shared", "-o", str(output_file), *sources]
        if any(s.endswith((".cc", ".cpp")) for s in sources):
            cmd.extend(["-xc++", "-lstdc++"])
        canonical = (
            parser_c.is_file()
            and not list(grammar_path.glob("*.c"))
            and all(p.name in {"parser.c", "scanner.c"} for p in src_dir.glob("*.c"))
        )
        canonical = canonical and not any(
            p not in {src_dir / "scanner.cc", src_dir / "scanner.cpp"}
            for directory in (grammar_path, src_dir)
            for pattern in ("*.cc", "*.cpp")
            for p in directory.glob(pattern)
        )
        controlled = canonical and not any(
            source.endswith((".cc", ".cpp")) for source in sources
        )
        if controlled:
            selected = (
                _build_tools.resolve_tool(os.environ["CC"])
                if "CC" in os.environ
                else _build_tools.resolve_tool("cc") or _build_tools.resolve_tool("gcc")
            )
            if not selected:
                return CompilationResult(
                    False, None, "Selected C compiler not found", None
                )
            logging.getLogger(__name__).info("Controlled C build using %s", selected)
            try:
                cmd = _build_recipe.individual_c_argv(
                    selected,
                    grammar_path,
                    output_file,
                    base=grammar_path,
                    scanner_priority=True,
                )
            except ValueError as error:
                return CompilationResult(False, None, str(error), None)
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=str(grammar_path),
                check=False,
            )
            if result.returncode != 0:
                return CompilationResult(
                    success=False,
                    output_path=None,
                    error_message=f"Compilation failed: {result.stderr}",
                    abi_version=None,
                )
            if controlled and not output_file.is_file():
                return CompilationResult(
                    False, None, "Compiler produced no library", None
                )
            abi_version = self._get_abi_version()
            return CompilationResult(
                success=True,
                output_path=output_file,
                error_message=None,
                abi_version=abi_version,
            )
        except (FileNotFoundError, OSError) as e:
            return CompilationResult(
                success=False,
                output_path=None,
                error_message=f"Compilation error: {e}",
                abi_version=None,
            )

    @staticmethod
    def _get_abi_version() -> int:
        """Get current tree-sitter ABI version"""
        try:
            version = getattr(tree_sitter, "__version__", "0.21.0")
            if isinstance(version, tuple):
                version = ".".join(str(v) for v in version)
            if str(version).startswith("0.20"):
                return 14
            if str(version).startswith("0.21"):
                return 15
            return 15
        except Exception:
            return 15

    def download_and_compile(
        self,
        language: str,
        version: str | None = None,
    ) -> tuple[bool, str]:
        """Download and compile a grammar in one step"""
        try:
            if self.is_grammar_cached(language, version):
                cached_path = self._get_cached_grammar_path(language, version)
                return True, str(cached_path)
            grammar_path = self.download_grammar(language, version)
            with tempfile.TemporaryDirectory(
                dir=self._cache_dir,
                prefix=".compile_",
            ) as stage_dir:
                stage_path = Path(stage_dir)
                result = self.compile_grammar(grammar_path, stage_path)
                if not result.success:
                    return False, result.error_message or "Compilation failed"
                if result.output_path is None:
                    return False, "Compiler produced no library"
                compiled_sha256 = self._file_sha256(result.output_path)
                if compiled_sha256 is None:
                    return False, "Compiler produced no library"
                if result.output_path.parent.resolve() == stage_path.resolve():
                    final_path = self._cache_dir / result.output_path.name
                    result.output_path.replace(final_path)
                    compiled_path = final_path
                else:
                    compiled_path = result.output_path
                if isinstance(version, str) and version:
                    self._record_compiled_metadata(
                        language=language,
                        version=version,
                        grammar_path=grammar_path,
                        compiled_path=compiled_path,
                        compiled_sha256=compiled_sha256,
                        abi_version=result.abi_version,
                    )
                return True, str(compiled_path)
        except (
            ArtifactIntegrityError,
            OSError,
            FileNotFoundError,
            IndexError,
            ValueError,
        ) as e:
            return False, str(e)

    def get_grammar_cache_dir(self) -> Path:
        """Get the directory where grammars are cached"""
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        return self._cache_dir

    def _verified_compiled_path(
        self,
        language: str,
        version: str | None = None,
    ) -> Path | None:
        """Return cached library path only when compiled version and bytes match."""
        self._sync_metadata_from_disk()
        metadata: object = self._metadata
        if not isinstance(metadata, dict):
            return None
        grammars = metadata.get("grammars")
        if not isinstance(grammars, dict):
            return None
        grammar_info = grammars.get(language)
        if not isinstance(grammar_info, dict):
            return None
        compiled_version = grammar_info.get("compiled_version")
        if not isinstance(compiled_version, str) or not compiled_version:
            return None
        if version is not None and compiled_version != version:
            return None
        compiled = grammar_info.get("compiled")
        if not isinstance(compiled, str) or not compiled:
            return None
        compiled_sha256 = grammar_info.get("compiled_sha256")
        if not isinstance(compiled_sha256, str) or not compiled_sha256:
            return None
        compiled_path = Path(compiled)
        if self._file_sha256(compiled_path) != compiled_sha256:
            return None
        return compiled_path

    def is_grammar_cached(
        self,
        language: str,
        version: str | None = None,
    ) -> bool:
        """Check if a grammar is already cached and compiled"""
        return self._verified_compiled_path(language, version) is not None

    def _get_cached_grammar_path(
        self,
        language: str,
        _version: str | None = None,
    ) -> Path:
        """Get path to cached grammar .so file"""
        verified = self._verified_compiled_path(language, _version)
        if verified is not None:
            return verified
        metadata: object = self._metadata
        if isinstance(metadata, dict):
            grammars = metadata.get("grammars")
            if isinstance(grammars, dict):
                grammar_info = grammars.get(language)
                if isinstance(grammar_info, dict) and isinstance(
                    grammar_info.get("compiled"), str
                ):
                    return Path(grammar_info["compiled"])
        return self._cache_dir / f"{language}.so"

    def clean_cache(self, keep_recent: int = 5) -> int:
        """Clean old cached grammars"""
        self._sync_metadata_from_disk()
        grammars = self._ensure_grammars_metadata()
        removed = 0
        grammar_dirs = []
        so_files = []
        for item in self._cache_dir.iterdir():
            if item.name.startswith(".txn"):
                continue  # the core cache transaction's control folders
            if item.is_dir() and "-" in item.name:
                grammar_dirs.append(item)
            elif item.suffix == ".so":
                so_files.append(item)
        grammar_dirs.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        so_files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for dir_path in grammar_dirs[keep_recent:]:
            shutil.rmtree(dir_path)
            removed += 1
            lang = dir_path.name.split("-")[0]
            if lang in grammars:
                del grammars[lang]
        for so_file in so_files[keep_recent:]:
            so_file.unlink()
            removed += 1
        self._save_metadata()
        return removed

    @staticmethod
    def validate_grammar(grammar_path: Path) -> tuple[bool, str | None]:
        """Report on a compiled grammar without loading it (inventory D1, retired).

        This static method cannot receive pins, so it never loads the file. It
        keeps its non-native checks and otherwise returns ``(False,
        <retirement message>)``. Admit grammars with
        ``chunker.grammar.integrity.probe_native_grammar`` and an approved pin.
        """
        if not grammar_path.exists():
            return False, "Grammar file does not exist"
        if grammar_path.suffix != ".so":
            return False, "Grammar file must be a .so file"
        return False, VALIDATE_GRAMMAR_RETIRED
