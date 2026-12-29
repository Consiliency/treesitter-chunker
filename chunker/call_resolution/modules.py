"""Tier 2 module resolution for JS/TS (plan sections 9.1-9.3, 9.7, 9.8).

Pure functions over the run's scope facts; no filesystem access. The run's
file set is the facts' display paths (relative to the extraction root, with
``/`` separators).

**Specifiers (9.2, ruling 2.2).** Only relative specifiers (``./``,
``../``) resolve. Bare specifiers, ``#imports``, ``node:``, URLs and
absolute paths give ``external-module``; a path that leaves the root gives
``outside-root``. The candidate list follows TypeScript's order:

1. ``p.js`` -> ``p.ts``, ``p.tsx``, ``p.d.ts``, ``p.js``;
2. ``p.jsx`` -> ``p.tsx``, ``p.d.ts``, ``p.jsx``;
3. ``p.ts``, ``p.tsx``, ``p.d.ts`` -> that file;
4. ``.mjs``, ``.cjs``, ``.mts``, ``.cts`` -> ``unknown-variant``;
5. otherwise ``p.ts``, ``p.tsx``, ``p.d.ts``, ``p.js``, ``p.jsx``, then
   ``p/index.`` with the same five extensions.

A ``.js`` or ``.jsx`` specifier also lists ``p.js/index.<ext>``, the
directory TypeScript tries after the file, so a directory of that name only
adds ambiguity. A JavaScript importer with an explicit ``.js``, ``.jsx``,
``.ts`` or ``.tsx`` extension maps to that exact file only.

The decision: any candidate whose extension this run did not collect (the
language filter), or that lies under a skipped directory, gives
``unknown-variant``; so does a candidate a run file matches only after case
folding and Unicode normalization, since case-insensitive file systems would
find that file. Then more than one existing candidate gives
``ambiguous-extension`` (owner decision O-1 (a)); exactly one is the target,
or ``dts-target`` for a ``.d.ts``; none gives ``module-not-found``.
Specifiers with a ``?``, ``#``, ``%``, ``\\``, an empty segment or a trailing
``/`` fail closed as ``unknown-variant``: toolchains read them differently.

**Exports (9.3).** For name ``x`` in module M: M's explicit export entry (a
local binding, resolved by M's Tier 1 lookup; an import in M is a hop), then
``export { x } from`` hops, then, if ``x`` has no explicit export and is not
``default``, the star exports: exactly one provider is followed, none gives
``export-not-found`` and several give ``star-conflict``. A star source that
cannot be read (any failure) fails the whole lookup closed, because it might
provide ``x``. At most three hops follow the first target module
(``hop-limit``); revisiting a ``(module, name)`` pair is a ``cycle``.

**CommonJS reach.** A module whose own exports object CommonJS code may
write, or one another file of the run may write through a namespace import,
``require`` or ``import()`` (its ``taints``), gives ``commonjs`` wherever a
lookup reaches it; so does every module when some JS/TS file may write any
module's exports (``taint_all``) or is unsupported (its writes are
unknown).
"""

from __future__ import annotations

import logging
import posixpath
import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import unquote

logger = logging.getLogger(__name__)

# Extensions of the JS family and the language that collects each
# (``chunker.auto.ZeroConfigAPI.EXTENSION_MAP``; a test pins the copy).
JS_EXTENSION_LANGUAGES: Mapping[str, str] = {
    ".ts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".jsx": "javascript",
}
# ``chunker.symbol_graph.SKIP_PARTS`` (a test pins the copy).
SKIPPED_DIRECTORIES = frozenset(
    {
        "__pycache__",
        ".git",
        ".venv",
        "venv",
        "node_modules",
        ".tox",
        ".pytest_cache",
        "build",
        "dist",
        ".eggs",
        "archive",
    }
)
HOP_LIMIT = 3
# Owner decision O-2 ("scope by caller"): the closed, case-sensitive,
# path-based test-file classifier. A file is test code when a basename
# segment between dots is ``test`` or ``spec`` (``svc.test.ts``,
# ``svc.spec.tsx``), or a directory segment is exactly one of
# TEST_DIRECTORIES. A test file any production file reaches is production.
TEST_NAME_SEGMENTS = frozenset({"test", "spec"})
TEST_DIRECTORIES = frozenset({"__tests__", "__mocks__", "test", "tests"})
# Middle segments of a sibling ``<stem>.<segment>.<ext>`` that no resolver
# picks for ``<stem>``. Any other segment may be a platform or module suffix
# (React Native's ``svc.ios.ts``, TypeScript ``moduleSuffixes``) that a
# toolchain resolves before ``svc.ts``, so it fails closed (a closed
# allow-list).
INERT_SUFFIXES = frozenset(
    {
        "test",
        "spec",
        "stories",
        "story",
        "bench",
        "d",
        "types",
        "styles",
        "mock",
        "mocks",
        "fixture",
        "fixtures",
        "e2e",
        "config",
    }
)
_EXTENSIONS = (".ts", ".tsx", ".d.ts", ".js", ".jsx")
_UNCOLLECTED_SUFFIXES = (".mjs", ".cjs", ".mts", ".cts")
_ALIAS_EXTENSIONS = (
    ".d.mts",
    ".d.cts",
    ".d.ts",
    ".js",
    ".jsx",
    ".mjs",
    ".cjs",
    ".ts",
    ".tsx",
    ".mts",
    ".cts",
)
_UNREAD_CHARACTERS = frozenset("?#%\\")
_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*):")
_SHORT_NAME = re.compile(r"[^~]{1,6}~[0-9]+(\.[^.]{0,3})?$")
_C0_AND_SPACE = "".join(chr(code) for code in range(0x21))
_URL_NOISE = re.compile(r"[\t\n\r]")
_UNCOMPUTABLE_SCHEMES = frozenset({"file", "data"})


def _none(reason: str) -> dict[str, Any]:
    return {"outcome": "none", "reason": reason}


def _extension(path: str) -> str:
    """The collecting extension of a candidate (``.d.ts`` collects as ``.ts``)."""
    return posixpath.splitext(path)[1].lower()


def fold_path(path: str) -> str:
    return unicodedata.normalize("NFC", path).casefold()


@dataclass(frozen=True)
class ModuleIndex:
    """The run's JS/TS files, for specifier resolution."""

    paths: frozenset[str]
    folded: Mapping[str, frozenset[str]]
    language_filter: str | None = None
    # Every file of the run, of any language (``package.json`` included).
    run_paths: frozenset[str] = frozenset()
    # Folded directory -> folded names of the JS/TS files in it.
    names: Mapping[str, frozenset[str]] = field(default_factory=dict)
    # JS/TS files collected through a symlink (E5-5).
    symlinks: frozenset[str] = frozenset()

    # Populated on the final proof index, after namespace write analysis.
    # None means the caller could not rule out an exact extensionless file.
    extensionless_paths: frozenset[str] | None = frozenset()

    # Strict physical candidate checks for alias substitution and the
    # module-system exception. Only alias substitution adds emit vetoes.
    disk_paths: Mapping[str, frozenset[str]] | None = None
    alias_blocked: frozenset[str] | None = None
    include_dirs: tuple[str, ...] = ()

    @classmethod
    def build(
        cls,
        paths: Sequence[str],
        language_filter: str | None,
        run_paths: Sequence[str] = (),
        symlinks: Sequence[str] | set[str] = (),
        *,
        include_dirs: tuple[str, ...] = (),
    ) -> ModuleIndex:
        folded: dict[str, set[str]] = {}
        names: dict[str, set[str]] = {}
        for path in paths:
            folded.setdefault(fold_path(path), set()).add(path)
            directory, _, name = fold_path(path).rpartition("/")
            names.setdefault(directory, set()).add(name)
        return cls(
            paths=frozenset(paths),
            folded={key: frozenset(value) for key, value in folded.items()},
            language_filter=language_filter.lower() if language_filter else None,
            run_paths=frozenset(run_paths) | frozenset(paths),
            names={key: frozenset(value) for key, value in names.items()},
            symlinks=frozenset(symlinks),
            include_dirs=include_dirs,
        )

    def suffixed_sibling(self, candidates: Sequence[str]) -> bool:
        """Whether a run file ``<stem>.<segment>.<ext>`` may shadow a
        candidate ``<stem>.<ext>`` under a platform or module suffix."""
        known = {fold_path(candidate) for candidate in candidates}
        for candidate in candidates:
            stem = _stem(candidate)
            if stem is None:
                continue
            directory, _, base = fold_path(stem).rpartition("/")
            for name in self.names.get(directory, ()):
                if (
                    not name.startswith(base + ".")
                    or f"{directory}/{name}".lstrip("/") in known
                ):
                    continue
                middle = _stem(name[len(base) + 1 :])
                if middle is not None and middle not in INERT_SUFFIXES:
                    return True
        return False

    def collected(self, candidate: str) -> bool:
        language = JS_EXTENSION_LANGUAGES.get(_extension(candidate))
        if language is None:
            return False
        return self.language_filter is None or self.language_filter == language


def _stem(path: str) -> str | None:
    """``path`` without its JS/TS extension (``.d.ts`` counts as one)."""
    lower = path.lower()
    for extension in (".d.ts", ".tsx", ".ts", ".jsx", ".js"):
        if lower.endswith(extension):
            return path[: -len(extension)]
    return None


def is_test_path(path: str) -> bool:
    """Whether a display path names test code by the O-2 classifier."""
    *directories, name = path.split("/")
    if any(part in TEST_DIRECTORIES for part in directories):
        return True
    return any(part in TEST_NAME_SEGMENTS for part in name.split(".")[1:-1])


def is_relative(specifier: str) -> bool:
    return specifier.startswith(("./", "../"))


def _dot_segment(specifier: str) -> bool:
    """A ``.`` or ``..`` segment after the leading ``./`` or ``../`` prefix
    (E5-5, A3/B-3): TypeScript and Node read ``./lib/.`` and ``./x/..`` as
    directories, never as files."""
    rest = specifier
    if rest.startswith("./"):
        rest = rest[2:]
    else:
        while rest.startswith("../"):
            rest = rest[3:]
    return any(part in (".", "..") for part in rest.split("/"))


def candidate_list(
    specifier: str, importer: str, importer_language: str | None
) -> tuple[tuple[str, ...], str | None]:
    """``(candidates, reason)``: the root-relative candidates, or a reason."""
    if specifier in (".", ".."):
        # A directory import of the importer's own or parent directory.
        return (), "unknown-variant"
    if not is_relative(specifier):
        return (), "external-module"
    if (
        _UNREAD_CHARACTERS & set(specifier)
        or specifier.endswith("/")
        or "//" in specifier
        or _dot_segment(specifier)
    ):
        return (), "unknown-variant"
    joined = posixpath.join(posixpath.dirname(importer), specifier)
    base = posixpath.normpath(joined)
    if base == ".." or base.startswith(("../", "/")):
        return (), "outside-root"
    lower = base.lower()
    if lower.endswith(_UNCOLLECTED_SUFFIXES):
        return (), "unknown-variant"
    extension = posixpath.splitext(base)[1]
    if extension.lower() in (".js", ".jsx", ".ts", ".tsx") and extension != (
        extension.lower()
    ):
        # ``./svc.JS``: toolchains disagree on whether it is an extension.
        return (), "unknown-variant"
    explicit = lower.endswith((".js", ".jsx", ".ts", ".tsx"))
    if importer_language == "javascript" and explicit:
        return (base,), None
    if lower.endswith((".ts", ".tsx")):  # ``.d.ts`` included
        return (base,), None
    if lower.endswith(".js"):
        stem = base[:-3]
        files = tuple(f"{stem}{ext}" for ext in (".ts", ".tsx", ".d.ts", ".js"))
        return files + tuple(f"{base}/index{ext}" for ext in _EXTENSIONS), None
    if lower.endswith(".jsx"):
        stem = base[:-4]
        files = tuple(f"{stem}{ext}" for ext in (".tsx", ".d.ts", ".jsx"))
        return files + tuple(f"{base}/index{ext}" for ext in _EXTENSIONS), None
    return (
        tuple(f"{base}{ext}" for ext in _EXTENSIONS)
        + tuple(f"{base}/index{ext}" for ext in _EXTENSIONS)
    ), None


def lenient_targets(
    index: ModuleIndex, specifier: str, importer: str
) -> tuple[str, ...] | None:
    """Every run file a taint specifier may name under any toolchain (E5-4).

    Rejected forms still taint: a query or hash is cut, ``\\`` becomes
    ``/``, percent escapes are decoded (both spellings are tried), empty
    segments collapse, a trailing ``/``, ``.`` or ``..`` means a directory,
    extensions are matched in any case and paths after case folding.
    ``None`` when the target cannot be computed (it leaves the root);
    ``()`` for a bare specifier, which is R12 (treesitter-chunker#702).
    """
    if _uncomputable_specifier(specifier):
        # Fold 4: a package ``imports`` alias (``#x``), an absolute path or a
        # ``file:`` URL may name any file of the run.
        return None
    if specifier not in (".", "..") and not specifier.startswith(
        ("./", "../", ".\\", "..\\")
    ):
        return ()
    spellings = {specifier, unquote(specifier)}
    found: list[str] = []
    for spelling in sorted(spellings):
        text = spelling.replace("\\", "/")
        for mark in ("?", "#"):
            text = text.split(mark, 1)[0]
        while "//" in text:
            text = text.replace("//", "/")
        parts = text.split("/")
        directory_only = text.endswith("/") or parts[-1] in (".", "..")
        base = posixpath.normpath(
            posixpath.join(posixpath.dirname(importer), text.rstrip("/") or ".")
        )
        if base == ".." or base.startswith(("../", "/")):
            return None
        if any(_skipped(part, index.include_dirs) for part in base.split("/")):
            # P5-14: the path crosses a directory the run does not collect (or
            # scans for links), so a symlink there may reach any file.
            return None
        bases = [] if directory_only else [base]
        stem = _stem(base)
        if stem is not None:
            bases.append(stem)
        candidates: list[str] = [base]
        for item in bases:
            candidates.extend(f"{item}{ext}" for ext in _EXTENSIONS)
        prefix = "" if base == "." else f"{base}/"
        candidates.extend(f"{prefix}index{ext}" for ext in _EXTENSIONS)
        if stem is not None:
            candidates.extend(f"{stem}/index{ext}" for ext in _EXTENSIONS)
        for candidate in candidates:
            for path in sorted(index.folded.get(fold_path(candidate), ())):
                if path not in found:
                    found.append(path)
    return tuple(found)


def _skipped(part: str, include_dirs: tuple[str, ...]) -> bool:
    """P5-21/P5-32: a path segment that may name a skipped directory: after
    case folding (and upper-casing, for case mappings that fold apart) and
    after Win32 strips a trailing dot or space; any segment with ``:`` (an
    NTFS stream such as ``build::$INDEX_ALLOCATION``); and any 8.3 short
    name (``BUILD~1``), which may alias any directory."""
    # Collection matches exact names. Keep vetoing any alternate spelling
    # that could select a directory the run did not see.
    if part in include_dirs:
        return False
    base = part.rstrip(". ")
    return (
        base.casefold() in SKIPPED_DIRECTORIES
        or base.upper().casefold() in SKIPPED_DIRECTORIES
        or ":" in part
        or _SHORT_NAME.match(base) is not None
    )


def _uncomputable_specifier(specifier: str) -> bool:
    """``#x``, an absolute path, a drive letter, or a ``file:`` or ``data:``
    URL in any case (P5-18): each may name any file of the run. As in WHATWG
    URL parsing, leading and trailing C0 controls and spaces are stripped and
    every tab, LF and CR is removed first."""
    specifier = _URL_NOISE.sub("", specifier.strip(_C0_AND_SPACE))
    if specifier.startswith(("#", "/", "\\")) or (
        len(specifier) > 2
        and specifier[0].isalpha()
        and specifier[1:3] in (":/", ":\\")
    ):
        return True
    scheme = _SCHEME.match(specifier)
    return scheme is not None and scheme.group(1).lower() in _UNCOMPUTABLE_SCHEMES


def existing_candidates(
    index: ModuleIndex, specifier: str, importer: str, language: str | None
) -> tuple[str, ...]:
    """Every run file a specifier may name, exact or after case folding."""
    candidates, _ = candidate_list(specifier, importer, language)
    found: list[str] = []
    for candidate in candidates:
        for path in sorted(index.folded.get(fold_path(candidate), ())):
            if path not in found:
                found.append(path)
    return tuple(found)


def resolve_specifier(
    index: ModuleIndex, specifier: str, importer: str, language: str | None
) -> tuple[str | None, str | None]:
    """``(path, None)`` for the one target file, or ``(None, reason)``."""
    if importer in index.symlinks:
        # Node resolves a symlinked file's imports from its real path, tsc
        # from the link (E5-5, A4): toolchains disagree.
        return None, "unknown-variant"
    requested = posixpath.normpath(
        posixpath.join(posixpath.dirname(importer), specifier)
    )
    if index.alias_blocked is not None and requested not in index.paths:
        # In a JS entry point tsc can select the lone TypeScript source.
        language = "typescript"
    candidates, reason = candidate_list(specifier, importer, language)
    if reason is not None:
        return None, reason
    if requested in index.run_paths and requested not in candidates:
        # ``./svc.vue`` beside ``svc.vue.ts``: a loader would read the exact
        # file (E5-5).
        return None, "unknown-variant"
    for candidate in candidates:
        if not index.collected(candidate):
            return None, "unknown-variant"
        if any(_skipped(part, index.include_dirs) for part in candidate.split("/")):
            return None, "unknown-variant"
        if any(
            path != candidate for path in index.folded.get(fold_path(candidate), ())
        ):
            # A case-insensitive file system would find this file too.
            return None, "unknown-variant"
    existing = [candidate for candidate in candidates if candidate in index.paths]
    if len(existing) > 1 or index.suffixed_sibling(candidates):
        return None, "ambiguous-extension"
    if not existing:
        return None, "module-not-found"
    target = existing[0]
    if index.alias_blocked is not None and (
        target in index.alias_blocked or not _unique_alias_prefix(index, target)
    ):
        return None, "unknown-variant"
    if index.disk_paths is not None and not _unique_disk_target(
        index.disk_paths, requested, target
    ):
        return None, "unknown-variant"
    if target in index.symlinks:
        return None, "unknown-variant"
    directory = target.rpartition("/")[0]
    if directory == requested and (
        f"{directory}/package.json" in index.run_paths
        or index.language_filter is not None
    ):
        # A directory import: TypeScript and Node read the directory's
        # ``package.json`` (``types``, ``main``) before ``index``. It is not
        # read here (R6), and a language filter leaves it uncollected.
        return None, "unknown-variant"
    if target.lower().endswith(".d.ts"):
        return None, "dts-target"
    if not posixpath.splitext(requested)[1]:
        if specifier != specifier.strip(_C0_AND_SPACE) or _URL_NOISE.search(specifier):
            # Node URL resolution can discard these characters before lookup.
            return None, "unknown-variant"
        if index.extensionless_paths is None:
            return None, "unknown-variant"
        if fold_path(requested) in index.extensionless_paths:
            return None, "ambiguous-extension"
    return target, None


@dataclass(frozen=True)
class ModuleFile:
    """What Tier 2 reads from one JS/TS file's scope facts."""

    path: str
    language: str | None
    supported: bool
    exports: Mapping[str, Any] = field(default_factory=dict)
    stars: tuple[str, ...] = ()
    commonjs: bool = False
    opaque: bool = False
    has_decorator: bool = False
    has_ambient_module: bool = False


@dataclass(frozen=True)
class ModuleRun:
    """The run's module graph inputs, built once per assembly."""

    index: ModuleIndex
    files: Mapping[str, ModuleFile]
    # Modules whose exports a production file may write (every caller).
    tainted: frozenset[str] = frozenset()
    # Run-wide causes (E5-3) in production files, each with the first file.
    shutoff: Mapping[str, str] = field(default_factory=dict)
    # O-2: taints and run-wide causes that originate in test files apply
    # only to callers in test files.
    test_tainted: frozenset[str] = frozenset()
    test_shutoff: Mapping[str, str] = field(default_factory=dict)
    # Test-classified files no production file reaches.
    test_scope: frozenset[str] = frozenset()

    # Alias substitution requires stable source paths and emitted loads,
    # including paths to writers elsewhere in the run.
    alias_loads_stable: bool = False
    namespace_call_receivers: frozenset[str] = frozenset()
    # Available only in scopes where module-system is the sole applicable
    # cause and every static dependency has a reliable path.
    named_import_index: ModuleIndex | None = None
    test_named_import_index: ModuleIndex | None = None

    @property
    def taint_all(self) -> bool:
        return bool(self.shutoff)

    def caller_taints(self, importer: str) -> frozenset[str]:
        """The tainted modules a call from ``importer`` must avoid."""
        if importer in self.test_scope:
            return self.tainted | self.test_tainted
        return self.tainted


TYPESCRIPT_SUFFIXES = (".ts", ".tsx", ".mts", ".cts")


def alias_module_run(run: ModuleRun, variant_paths: Sequence[str]) -> ModuleRun | None:
    """Reject unsafe modules at every hop, leaving ordinary Tier 2 untouched."""
    # The TypeScript checker can bind a symbol to a wildcard ambient module
    # even when traceResolution identifies a physical implementation. A TS
    # input missing from the facts could supply exactly such a declaration.
    if any(module.has_ambient_module for module in run.files.values()):
        return None
    disk_names: dict[str, set[str]] = {}
    for path in variant_paths:
        if path.lower().endswith(TYPESCRIPT_SUFFIXES):
            module = run.files.get(path)
            if module is None or not module.supported:
                return None
        folded = fold_path(path)
        if folded.endswith(_ALIAS_EXTENSIONS):
            directory, _, name = folded.rpartition("/")
            disk_names.setdefault(directory, set()).add(name)
    blocked = {path for path, module in run.files.items() if module.has_decorator}
    # CommonJS namespace calls receive the exports object. The emitted body
    # can write it even without an explicit ``this`` in the source (e.g. a
    # class field downleveled to ES5). Only alias substitution uses this veto.
    blocked.update(run.namespace_call_receivers)
    return replace(
        run,
        index=replace(
            run.index,
            names={key: frozenset(names) for key, names in disk_names.items()},
            alias_blocked=frozenset(blocked),
            disk_paths=_disk_path_index(variant_paths),
        ),
    )


def _unique_alias_prefix(index: ModuleIndex, target: str) -> bool:
    """Renamed substitution also excludes any sibling with the target stem as a prefix."""
    directory, _, selected = fold_path(target).rpartition("/")
    prefix = posixpath.splitext(selected)[0]
    return not any(
        name != selected and name.startswith(prefix)
        for name in index.names.get(directory, ())
    )


def _disk_path_index(paths: Sequence[str]) -> Mapping[str, frozenset[str]]:
    by_spelling: dict[str, set[str]] = {}
    for path in paths:
        by_spelling.setdefault(fold_path(path), set()).add(path)
    return {key: frozenset(files) for key, files in by_spelling.items()}


def _unique_disk_target(
    disk_paths: Mapping[str, frozenset[str]], requested: str, target: str
) -> bool:
    """Require one physical implementation across Node and TypeScript lookups."""
    base = fold_path(requested)
    # Node's CommonJS loader also probes JSON and native addons.
    extensions = (*_ALIAS_EXTENSIONS, ".json", ".node")
    paths = {base}
    paths.update(base + ext for ext in extensions)
    for suffix in _ALIAS_EXTENSIONS:
        if base.endswith(suffix):
            paths.update(base.removesuffix(suffix) + ext for ext in extensions)
    directory, _, name = base.rpartition("/")
    stem, dot, tail = name.rpartition(".")
    if dot:
        paths.add(posixpath.join(directory, f"{stem}.d.{tail}.ts"))
    # Package targets are opaque to the ordinary resolver. Any manifest at
    # a possible directory target prevents proving a unique declaration.
    if any(f"{path}/package.json" in disk_paths for path in paths):
        return False
    candidates = paths | {f"{path}/index{ext}" for path in paths for ext in extensions}
    return {
        file for candidate in candidates for file in disk_paths.get(candidate, ())
    } == {target}


def build_module_run(
    facts: Sequence[Mapping[str, Any]],
    language_filter: str | None,
    directory_symlinks: bool | None = None,
    disk_paths: Sequence[str] | None = None,
    extensionless_paths: Sequence[str] | None = None,
    *,
    include_dirs: tuple[str, ...] = (),
) -> ModuleRun:
    """Index the run's JS/TS files, the tainted modules and the run-wide
    causes (E5-1, E5-3, E5-4), scoped by the caller (O-2)."""
    from .engine import INLINE_SCRIPT_LANGUAGES, language_family
    from .js_modules import (
        CAUSE_MODULE_SYSTEM,
        CAUSE_UNPARSED_FILE,
        CAUSE_UNRESOLVABLE_WRITER,
    )

    files: dict[str, ModuleFile] = {}
    taints: list[tuple[str, str]] = []
    edges: dict[str, list[str]] = {}
    uncomputable: set[str] = set()
    filename_taints: list[tuple[str, str]] = []
    filename_writers = any(
        str((item.get("scope_facts") or {}).get("language")) in INLINE_SCRIPT_LANGUAGES
        for item in facts
    )
    unsafe_alias_emit = False
    uncertain_dependencies: set[str] = set()
    ns_uses: list[tuple[str, str | None, str, str, str]] = []
    causes: list[tuple[str, str]] = []
    symlinks: set[str] = set()
    for item in sorted(facts, key=lambda fact: str(fact.get("path") or "")):
        scope = item.get("scope_facts") or {}
        language = scope.get("language")
        if language_family(language) != "js":
            continue
        path = str(item.get("path") or "")
        supported = bool(scope.get("supported"))
        bindings = scope.get("module_bindings") or {}
        unsafe_alias_emit |= bool(bindings.get("unsafe_alias_emit"))
        if bindings.get("unreadable_dependency"):
            uncertain_dependencies.add(path)
        if bindings.get("symlink"):
            symlinks.add(path)
        if not supported:
            # E5-7: a JS/TS file tree-sitter cannot parse cleanly may load or
            # write anything: a run-wide cause, scoped by O-2 like any other.
            # Its own outgoing targets are unknown; incoming edges from
            # parsed files still promote it.
            causes.append((CAUSE_UNPARSED_FILE, path))
        for name in bindings.get("shutoff", ()):
            causes.append((str(name), path))
        for specifier in bindings.get("taints", ()):
            taints.append((path, str(specifier)))
        if bindings.get("uncomputable"):
            uncomputable.add(path)
        for specifier in bindings.get("filename_taints", ()):
            filename_taints.append((path, str(specifier)))
        if not supported or {"__filename", "*"} & set(
            scope.get("script_globals") or ()
        ):
            # P5-13 (c): this file may write a global ``__filename``.
            filename_writers = True
        edges[path] = [
            str(specifier)
            # P5-27: every source that can name a file feeds the O-2 graph,
            # ``createRequire(__filename)`` literal targets included.
            for key in ("imports", "taints", "stars", "filename_taints")
            for specifier in bindings.get(key, ())
        ]
        for use in bindings.get("ns_uses", ()):
            ns_uses.append((path, language, str(use[0]), str(use[1]), str(use[2])))
        files[path] = ModuleFile(
            path=path,
            language=language,
            supported=supported,
            exports=scope.get("exports") or {} if supported else {},
            stars=tuple(str(spec) for spec in bindings.get("stars", ())),
            commonjs=bool(bindings.get("commonjs")),
            opaque=bool(bindings.get("opaque")) or not supported,
            has_decorator=bool(bindings.get("has_decorator")),
            has_ambient_module=bool(bindings.get("has_ambient_module")),
        )
    for path, specifier in filename_taints:
        if filename_writers:
            # ``__filename`` may name another file: uncomputable (P5-13).
            causes.append((CAUSE_UNRESOLVABLE_WRITER, path))
            uncomputable.add(path)
        else:
            taints.append((path, specifier))
    run_paths = sorted(str(item.get("path") or "") for item in facts)
    index = ModuleIndex.build(
        sorted(files), language_filter, run_paths, symlinks, include_dirs=include_dirs
    )
    if directory_symlinks is not False:
        # P5-2: a directory symlink under the root (or not knowing) means a
        # production import may reach a test file through a path the run
        # never collected, so every test file is production.
        production = frozenset(files)
    else:
        production = _production_files(index, files, edges, symlinks, uncomputable)
    tainted: dict[bool, set[str]] = {True: set(), False: set()}

    def taint(path: str, specifier: str) -> None:
        targets = None if path in symlinks else lenient_targets(index, specifier, path)
        if targets is None:
            # The written module cannot be computed (E5-4).
            causes.append((CAUSE_UNRESOLVABLE_WRITER, path))
        else:
            tainted[path in production].update(targets)

    for path, specifier in taints:
        taint(path, specifier)
    namespace_call_receivers: set[str] = set()
    structural = ModuleRun(index, files)
    for path, language, specifier, member, kind in ns_uses:
        # E5-1 (A2/B-5): ``ns.name`` must be a verified export, and
        # ``ns.f()`` must reach a declaration that never mentions ``this``.
        target, _ = resolve_specifier(index, specifier, path, language)
        if kind == "call":
            receivers = lenient_targets(index, specifier, path)
            namespace_call_receivers.update(files if receivers is None else receivers)
        verified = False
        if target is not None:
            found = _lookup(structural, target, member, 0, (), None)
            if isinstance(found, _Found):
                outcome = found.outcome
                verified = kind != "call" or (
                    outcome.get("outcome") == "local" and outcome.get("this") is False
                )
        if not verified:
            taint(path, specifier)
    shutoff: dict[bool, dict[str, str]] = {True: {}, False: {}}
    for name, path in causes:
        shutoff[path in production].setdefault(name, path)
    for in_production, found_causes in shutoff.items():
        for name, path in sorted(found_causes.items()):
            logger.info(
                "call resolution: %s for %s (%s in %s, %s)",
                (
                    "Tier 2 requires an ordinary named import proof"
                    if name == CAUSE_MODULE_SYSTEM
                    else "Tier 2 is off"
                ),
                "this run" if in_production else "callers in test files",
                name,
                path,
                "production" if in_production else "test-scoped",
            )
    # An uncertain call target does not imply a new write to a known export.
    # Keep namespace safety verification above on the original candidate index.
    # The alias inventory can be missing for reasons that say nothing about
    # these files, so the caller's own list decides whether the proof is possible.
    snapshot = disk_paths
    if extensionless_paths is not None:
        snapshot = [
            *extensionless_paths,
            *(path for path in disk_paths or () if "\\" not in path),
        ]
    extensionless = (
        frozenset(
            fold_path(path) for path in snapshot if not posixpath.splitext(path)[1]
        )
        if snapshot is not None and not any("\\" in path for path in snapshot)
        else None
    )
    index = replace(index, extensionless_paths=extensionless)
    unstable_paths = {
        path
        for path, sources in edges.items()
        if any(s != s.strip(_C0_AND_SPACE) or _URL_NOISE.search(s) for s in sources)
    }
    uncertain_dependencies.update(unstable_paths)
    # ESM strips URL fragments/queries before percent-decoding. CommonJS
    # can instead open the literal filename. The O-2 and taint walks may
    # therefore miss a file on a relative dependency elsewhere in the run.
    for path, sources in edges.items():
        if any(
            source.startswith(("./", "../", ".\\", "..\\"))
            and not _UNREAD_CHARACTERS.isdisjoint(source)
            for source in sources
        ):
            uncertain_dependencies.add(path)
    module_system = {CAUSE_MODULE_SYSTEM}
    production_exception = shutoff[
        True
    ].keys() == module_system and production.isdisjoint(uncertain_dependencies)
    test_exception = (
        shutoff[True].keys() | shutoff[False].keys() == module_system
        and not uncertain_dependencies
    )
    strict_index = None
    if (
        (production_exception or test_exception)
        and disk_paths is not None
        and directory_symlinks is False
        and extensionless is not None
        and len(run_paths) == len(index.run_paths)
        and all("\\" not in str(item.get("module", "")) for item in facts)
    ):
        strict_index = replace(index, disk_paths=_disk_path_index(disk_paths))
    return ModuleRun(
        index,
        files,
        frozenset(tainted[True]),
        dict(shutoff[True]),
        frozenset(tainted[False]),
        dict(shutoff[False]),
        frozenset(files) - production,
        namespace_call_receivers=frozenset(namespace_call_receivers),
        alias_loads_stable=not unsafe_alias_emit and not unstable_paths,
        named_import_index=strict_index if production_exception else None,
        test_named_import_index=strict_index if test_exception else None,
    )


def _production_files(
    index: ModuleIndex,
    files: Mapping[str, ModuleFile],
    edges: Mapping[str, Sequence[str]],
    symlinks: set[str],
    uncomputable: set[str] = frozenset(),  # type: ignore[assignment]
) -> frozenset[str]:
    """O-2 promotion: the fixpoint of production files over the import
    graph (static imports, re-exports, literal ``require``/``import()`` and
    taints, each resolved leniently). Every file a production file reaches
    is production, whatever its name. A specifier whose target cannot be
    computed (outside the root, or from a symlinked file) promotes every
    test file, which keeps the result sound."""
    production = {path for path in files if not is_test_path(path)}
    pending = sorted(production)
    while pending:
        path = pending.pop()
        if path in uncomputable:
            # An edge whose targets cannot be computed (fold 4).
            return frozenset(files)
        for specifier in edges.get(path, ()):
            targets = (
                None if path in symlinks else lenient_targets(index, specifier, path)
            )
            reached = set(files) if targets is None else set(targets)
            for target in sorted(reached - production):
                production.add(target)
                pending.append(target)
    return frozenset(production)


@dataclass(frozen=True)
class _Found:
    """A lookup that found the name: its result (resolved or ``none``)."""

    outcome: Mapping[str, Any]
    path: str = ""


@dataclass(frozen=True)
class _Unknown:
    """A lookup that cannot tell whether the module provides the name."""

    reason: str


_NOT_FOUND = None


def run_tainted_reason(run: ModuleRun, importer: str | None = None) -> str | None:
    """``run-tainted:<cause>`` for the first run-wide cause that applies to a
    call from ``importer`` (O-2: test-scoped causes apply only to callers in
    test files), or ``None``."""
    from .js_modules import SHUTOFF_CAUSES

    active = dict(run.shutoff)
    if importer is not None and importer in run.test_scope:
        active.update(run.test_shutoff)
    for name in SHUTOFF_CAUSES:
        if name in active:
            return f"run-tainted:{name}"
    return None


def _module_reason(
    run: ModuleRun, path: str, taints: frozenset[str] | None
) -> str | None:
    """Why lookups in module ``path`` fail closed, or ``None``.

    ``taints`` are the tainted modules for the caller (O-2); ``None`` when
    verifying namespace uses, where only the module's own shape counts.
    """
    module = run.files.get(path)
    if module is None or not module.supported or module.opaque:
        return "export-not-found"
    if taints is None:
        return None
    # The run-wide shutoff is checked once, in :func:`resolve_import`.
    if module.commonjs or path in taints:
        return "commonjs"
    return None


def _lookup(
    run: ModuleRun,
    path: str,
    name: str,
    hops: int,
    seen: tuple[tuple[str, str], ...],
    taints: frozenset[str] | None,
) -> _Found | _Unknown | None:
    """Look up export ``name`` in module ``path`` (9.3).

    ``None`` means the module provides no such export.
    """
    if (path, name) in seen:
        return _Unknown("cycle")
    if hops > HOP_LIMIT:
        return _Unknown("hop-limit")
    reason = _module_reason(run, path, taints)
    if reason is not None:
        return _Unknown(reason)
    module = run.files[path]
    seen = (*seen, (path, name))
    entry = module.exports.get(name)
    if entry is not None:
        return _Found(_entry_result(run, module, entry, hops, seen, taints), path)
    if name == "default":
        return _NOT_FOUND
    found: list[_Found] = []
    for specifier in module.stars:
        target, failure = resolve_specifier(run.index, specifier, path, module.language)
        if target is None:
            return _Unknown(failure or "module-not-found")
        result = _lookup(run, target, name, hops + 1, seen, taints)
        if isinstance(result, _Unknown):
            return result
        if result is not None:
            found.append(result)
    if len(found) > 1:
        return _Found(_none("star-conflict"))
    return found[0] if found else _NOT_FOUND


def _entry_result(
    run: ModuleRun,
    module: ModuleFile,
    entry: Mapping[str, Any],
    hops: int,
    seen: tuple[tuple[str, str], ...],
    taints: frozenset[str] | None,
) -> Mapping[str, Any]:
    kind = entry.get("kind")
    if kind == "none":
        return _none(str(entry.get("reason")))
    if kind == "reexport":
        return _follow(
            run,
            module,
            str(entry.get("source")),
            str(entry.get("name")),
            hops + 1,
            seen,
            taints,
        )
    if kind == "local":
        outcome = entry.get("outcome") or {}
        if outcome.get("outcome") == "local":
            return {
                "outcome": "local",
                "path": module.path,
                "local": outcome,
                "this": entry.get("this") is not False,
            }
        if outcome.get("outcome") == "import":
            binding = outcome.get("binding") or {}
            if binding.get("attributes") is not None:
                return _none("unknown-variant")
            if binding.get("form") == "namespace":
                return _none("namespace-export")
            return _follow(
                run,
                module,
                str(binding.get("source")),
                str(binding.get("name")),
                hops + 1,
                seen,
                taints,
            )
        if outcome.get("outcome") == "none":
            return _none(str(outcome.get("reason")))
    return _none("export-not-found")


def _follow(
    run: ModuleRun,
    module: ModuleFile,
    specifier: str,
    name: str,
    hops: int,
    seen: tuple[tuple[str, str], ...],
    taints: frozenset[str] | None,
) -> Mapping[str, Any]:
    target, failure = resolve_specifier(
        run.index, specifier, module.path, module.language
    )
    if target is None:
        return _none(failure or "module-not-found")
    return _result(_lookup(run, target, name, hops, seen, taints))


def _result(found: _Found | _Unknown | None) -> Mapping[str, Any]:
    if found is None:
        return _none("export-not-found")
    if isinstance(found, _Unknown):
        return _none(found.reason)
    return found.outcome


def resolve_import(
    run: ModuleRun,
    importer: str,
    importer_language: str | None,
    binding: Mapping[str, Any],
    member: str | None,
    *,
    caller_name: str | None = None,
) -> Mapping[str, Any]:
    """Resolve one import binding (9.1) to a proof in its target module.

    Returns ``{"outcome": "local", "path": <target file>, "local": <the
    target's local outcome>, "this": <whether it mentions this>}`` or a
    ``none`` outcome. ``member`` is the property of a namespace member call
    (``ns.f()``); a namespace binding without one, or a named binding with
    one, is not resolved.
    """
    shutoff = run_tainted_reason(run, importer)
    if shutoff is not None:
        index = (
            run.test_named_import_index
            if importer in run.test_scope
            else run.named_import_index
        )
        if (
            index is None
            or member is not None
            or binding.get("form") != "named"
            or binding.get("name") != caller_name
            or caller_name is None
            or binding.get("attributes") is not None
        ):
            return _none(shutoff)
        run = replace(run, index=index)
    if binding.get("attributes") is not None:
        return _none("unknown-variant")
    form = binding.get("form")
    if form == "namespace":
        if member is None:
            return _none("non-callable")
        name = member
    elif member is not None:
        return _none("export-not-found")
    else:
        name = str(binding.get("name"))
    target, failure = resolve_specifier(
        run.index, str(binding.get("source")), importer, importer_language
    )
    if target is None:
        return _none(failure or "module-not-found")
    return _result(_lookup(run, target, name, 0, (), run.caller_taints(importer)))
