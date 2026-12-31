"""Shared symbol graph extraction built on enriched chunk metadata."""

from __future__ import annotations

import hashlib
import logging
import os
import posixpath
import re
import stat
from bisect import bisect_left
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from fnmatch import fnmatchcase
from heapq import heappop, heappush
from pathlib import Path
from typing import Any

from .auto import ZeroConfigAPI
from ._internal.registry import baml_companion_available
from ._internal.sql_setting import SqlSetting
from .call_resolution import engine as call_resolution_engine
from .call_resolution.modules import JS_EXTENSION_LANGUAGES, fold_path
from .call_resolution.facts import (
    compute_scope_facts,
    unsupported_scope_facts,
    valid_scope_facts,
    valid_symbol_entry,
)
from .call_resolution.occurrences import dependency_reads
from .core import _MetadataSyntax, _line_ending_offsets, _physical_row, chunk_file
from .metadata.factory import MetadataExtractorFactory
from .metadata.languages.signature_only import SignatureOnlyMetadataExtractor
from .types import (
    CALL_RESOLUTION_MODES,
    RESOLUTION_MODES,
    CallResolution,
    CodeChunk,
    ResolutionMode,
    ResolutionStatus,
    compute_definition_id,
    compute_node_id,
)

logger = logging.getLogger(__name__)

SKIP_PARTS = {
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
_INCLUDABLE_DIRECTORIES = ("archive", "build", "dist")

CLASS_KINDS = {"class", "interface", "struct", "enum", "trait", "type"}
FUNCTION_KINDS = {"function", "method", "constructor"}
SYMBOL_KINDS = CLASS_KINDS | FUNCTION_KINDS | {"module"}
# The name of the node that stands for a whole file. No declaration can have it.
MODULE_SYMBOL = "<module>"
_IMPORT_KEYWORDS = {
    "import",
    "from",
    "as",
    "require",
    "package",
    "using",
    "namespace",
    "static",
    "new",
}


def _candidate_extensions(language: str | None) -> set[str]:
    extension_map = ZeroConfigAPI.EXTENSION_MAP
    if language is None:
        extensions = set(extension_map)
        if not baml_companion_available():
            extensions.discard(".baml")
        return extensions
    normalized = language.lower()
    if normalized == "postgres":
        # The file name does not tell the dialect, so no extension maps to it.
        return {".sql"}
    return {ext for ext, lang in extension_map.items() if lang == normalized}


def validate_call_resolution(call_resolution: object) -> None:
    """Raise ``ValueError`` for an unknown ``call_resolution`` value."""
    if call_resolution not in CALL_RESOLUTION_MODES:
        msg = f"Unsupported call_resolution: {call_resolution}"
        raise ValueError(msg)


def normalize_include_dirs(include_dirs: Iterable[str]) -> tuple[str, ...]:
    """Validate and order Boundary IR's skipped-directory overrides."""
    if isinstance(include_dirs, str | bytes):
        msg = (
            "include_dirs takes a sequence of directory names, such as "
            f'("build",), not {include_dirs!r}.'
        )
        raise TypeError(msg)
    include_dirs = tuple(include_dirs)
    for name in include_dirs:
        if name not in _INCLUDABLE_DIRECTORIES:
            allowed = ", ".join(_INCLUDABLE_DIRECTORIES)
            msg = f"Invalid include_dirs name {name!r}. Choose from {allowed}."
            raise ValueError(msg)
    return tuple(sorted(set(include_dirs)))


def _should_skip_path(relative_path: Path, include_dirs: tuple[str, ...]) -> bool:
    return any(
        part in SKIP_PARTS and part not in include_dirs for part in relative_path.parts
    )


def _within_excluded_dir(path: Path, exclude_dir: Path | None) -> bool:
    # Match by location: resolve the parent, never the entry's own link target.
    if exclude_dir is None:
        return False
    return (path.parent.resolve() / path.name).is_relative_to(exclude_dir)


_ALIAS_SCAN_LIMIT = 4 * 1024 * 1024


def _unsafe_alias_file(path: Path) -> bool:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or path.is_junction():
        return True
    if not stat.S_ISREG(info.st_mode):
        return False
    if info.st_size > _ALIAS_SCAN_LIMIT:
        return True
    with path.open("rb") as stream:
        data = stream.read(_ALIAS_SCAN_LIMIT + 1).lower()
    return (
        len(data) > _ALIAS_SCAN_LIMIT
        or b"rootdirs" in data
        or b"modulesuffixes" in data
    )


def module_layout(
    path: str | Path,
    *,
    exclude_dir: Path | None = None,
    include_dirs: Iterable[str] = (),
) -> tuple[bool, tuple[str, ...] | None]:
    """Return the ordinary link flag and a fresh inventory for JS alias lookup.

    A missing inventory withholds alias substitution and the exception for
    ordinary named imports when ``module-system`` is the only cause. The check
    for extensionless files uses extensionless_siblings().
    """
    include_dirs = normalize_include_dirs(include_dirs)
    root = Path(path)
    linked = has_directory_symlink(
        root, exclude_dir=exclude_dir, include_dirs=include_dirs
    )
    if linked or not root.is_dir() or _within_excluded_dir(root, exclude_dir):
        return linked, None

    def scan_error(error: OSError) -> None:
        raise error

    variants: list[str] = []
    try:
        for folder, directories, files in root.walk(on_error=scan_error):
            directories[:] = [
                d
                for d in directories
                if d not in {".git", "node_modules"}
                and not _within_excluded_dir(folder / d, exclude_dir)
            ]
            types = folder / "node_modules" / "@types"
            if types.is_dir() and not _within_excluded_dir(types, exclude_dir):
                return linked, None
            if any((folder / name).is_junction() for name in directories):
                return linked, None
            for name in files:
                entry = folder / name
                if _within_excluded_dir(entry, exclude_dir):
                    continue
                if _unsafe_alias_file(entry):
                    return linked, None
                variants.append(entry.relative_to(root).as_posix())
    except OSError:
        # A partial inventory invalidates only the JS alias proof.
        return linked, None
    return linked, tuple(variants)


def extensionless_siblings(
    root: str | Path, files: Sequence[Path], *, exclude_dir: Path | None = None
) -> tuple[str, ...] | None:
    """List the files without an extension that can shadow a collected JS/TS file.

    Only the stem of a collected implementation or the containing directory
    of an index implementation can be selected by an extensionless request.
    Names are compared like in the alias inventory (NFC, case-folded), because
    ``SDK`` is ``./sdk`` on a case-insensitive filesystem. Only folders that can
    hold such a name are listed, so nothing else in the tree has an effect.
    Use native paths from collect_source_files so a lossy display path can
    invalidate the snapshot.
    """
    root = Path(root)
    bases: set[str] = set()
    if len(files) == 1 and files[0] == root:
        root = root.parent
    for file_path in files:
        path = file_path.relative_to(root).as_posix()
        stem, extension = posixpath.splitext(path)
        if extension.lower() not in JS_EXTENSION_LANGUAGES:
            continue
        if "\\" in path:
            # Boundary display paths turn a literal POSIX backslash into "/".
            # So neither its own imports nor imports of it can be placed.
            return None
        if not posixpath.splitext(stem)[1]:
            bases.add(fold_path(stem))
        directory, _, name = stem.rpartition("/")
        if name == "index" and directory and not posixpath.splitext(directory)[1]:
            bases.add(fold_path(directory))
    if not bases:
        return ()
    parents = {base[:i] for base in bases for i, char in enumerate(base) if char == "/"}

    def scan_error(error: OSError) -> None:
        raise error

    blocked = []
    try:
        for folder, directories, names in root.walk(on_error=scan_error):
            prefix = folder.relative_to(root)
            directories[:] = [
                name
                for name in directories
                if name not in {".git", "node_modules"}
                and fold_path((prefix / name).as_posix()) in parents
                and not _within_excluded_dir(folder / name, exclude_dir)
            ]
            for name in names:
                path = (prefix / name).as_posix()
                if fold_path(path) not in bases:
                    continue
                try:
                    if stat.S_ISDIR((folder / name).stat().st_mode):
                        continue
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError:
                    # An unreadable candidate cannot prove the path is absent.
                    pass
                blocked.append(path)
    except OSError:
        return None
    return tuple(sorted(blocked))


def has_directory_symlink(
    path: str | Path,
    *,
    exclude_dir: Path | None = None,
    include_dirs: Iterable[str] = (),
) -> bool:
    """Whether a directory symlink lies under ``path`` outside the skipped
    directories (P5-2). Collection never follows one, so Tier 2's O-2
    promotion cannot see what it reaches."""
    include_dirs = normalize_include_dirs(include_dirs)
    root = Path(path)
    if not root.is_dir() or _within_excluded_dir(root, exclude_dir):
        return False
    try:
        for current, directories, _ in os.walk(root, followlinks=False):
            kept = []
            for name in directories:
                if name in SKIP_PARTS and name not in include_dirs:
                    continue
                entry = Path(current) / name
                if _within_excluded_dir(entry, exclude_dir):
                    continue
                # P5-16: a Windows directory junction behaves like a link.
                if entry.is_symlink() or entry.is_junction():
                    return True
                kept.append(name)
            directories[:] = kept
    except OSError:
        return True
    return False


def collect_source_files(
    path: str | Path,
    language: str | None = None,
    *,
    exclude_dir: Path | None = None,
    include_dirs: Iterable[str] = (),
) -> list[Path]:
    """Collect files in case-sensitive component order, excluding a resolved directory."""
    include_dirs = normalize_include_dirs(include_dirs)
    root = Path(path)
    if not root.exists() or _within_excluded_dir(root, exclude_dir):
        return []

    extensions = _candidate_extensions(language)
    if root.is_file():
        if language is None or root.suffix.lower() in extensions:
            return [root]
        return []

    files = [
        file_path
        for file_path in root.rglob("*")
        if file_path.is_file()
        and not _should_skip_path(file_path.relative_to(root), include_dirs)
        and file_path.suffix.lower() in extensions
        and not _within_excluded_dir(file_path, exclude_dir)
    ]
    return sorted(files, key=lambda p: p.parts)


def _sql_setting(root: Path, dialect: str | None = None) -> SqlSetting:
    """Return the setting for a run on `root`. It never looks above that folder."""
    return SqlSetting(root if root.is_dir() else root.parent, dialect)


def _detect_language(
    file_path: Path,
    fallback_language: str | None,
    root: Path,
    sql: SqlSetting | None = None,
) -> str | None:
    if fallback_language:
        return fallback_language.lower()
    if file_path.suffix.lower() == ".baml" and not baml_companion_available():
        return None
    language = ZeroConfigAPI.EXTENSION_MAP.get(file_path.suffix.lower())
    if language == "sql":
        return (sql or _sql_setting(root)).language(file_path)
    return language


def _module_name(file_path: Path, root: Path) -> str:
    try:
        rel_path = file_path.relative_to(root if root.is_dir() else root.parent)
    except ValueError:
        rel_path = file_path
    parts = list(rel_path.parts)
    if parts and parts[-1].count("."):
        parts[-1] = parts[-1].rsplit(".", maxsplit=1)[0]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else file_path.stem


def _collected_through_symlink(file_path: Path, root: Path) -> bool:
    """Whether ``file_path``, or a directory between it and ``root``, is a
    symbolic link (Tier 2 call resolution fails closed on it, E5-5)."""
    base = root if root.is_dir() else root.parent
    current = file_path
    try:
        while current != base and current != current.parent:
            if current.is_symlink():
                return True
            current = current.parent
    except OSError:
        return True
    return False


def _display_file(file_path: Path, root: Path) -> str:
    from .boundary.impact import normalize_boundary_path

    try:
        display_file = str(
            file_path.relative_to(root if root.is_dir() else root.parent)
        )
    except ValueError:
        display_file = str(file_path)
    return normalize_boundary_path(display_file)


def _normalize_reference(value: object) -> str | None:
    if isinstance(value, dict):
        for key in ("qualified_name", "symbol", "name", "module", "path"):
            candidate = value.get(key)
            if isinstance(candidate, str) and candidate.strip():
                return candidate.strip()
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _reference_candidates(reference: str) -> list[str]:
    tokens = [
        token for token in re.findall(r"[A-Za-z_][A-Za-z0-9_\.]*", reference) if token
    ]
    candidates: list[str] = []
    for token in tokens:
        lowered = token.lower()
        if lowered in _IMPORT_KEYWORDS:
            continue
        candidates.append(token)
        if "." in token:
            candidates.extend(part for part in token.split(".") if part)
    candidates.append(reference)
    seen = set()
    ordered = []
    for candidate in candidates:
        if candidate not in seen:
            seen.add(candidate)
            ordered.append(candidate)
    return ordered


# Languages whose code can use a function of the others by its bare name.
_C_FAMILY = frozenset({"c", "cpp", "cuda", "objc"})


def _name_family(language: str | None) -> str | None:
    """The group of languages in which a bare name can mean the same declaration."""
    family = call_resolution_engine.language_family(language)
    return "c" if family in _C_FAMILY else family


def _build_resolution_indexes(
    symbol_lookup: dict[str, dict[str, Any]],
) -> dict[str | None, tuple[dict[str, set[str]], dict[str, set[str]]]]:
    """Index the symbols of each language family by qualified name and by name."""
    indexes: defaultdict[
        str | None,
        tuple[defaultdict[str, set[str]], defaultdict[str, set[str]]],
    ] = defaultdict(lambda: (defaultdict(set), defaultdict(set)))
    for symbol_id, symbol in symbol_lookup.items():
        by_qualified, by_name = indexes[_name_family(symbol.get("language"))]
        qualified_name = symbol.get("qualified_name")
        if qualified_name:
            by_qualified[str(qualified_name)].add(symbol_id)
        name = symbol.get("name")
        if name:
            by_name[str(name)].add(symbol_id)
    return {
        family: (dict(by_qualified), dict(by_name))
        for family, (by_qualified, by_name) in indexes.items()
    }


def _resolve_reference_candidates(
    reference: str,
    by_qualified: dict[str, set[str]],
    by_name: dict[str, set[str]],
) -> list[str]:
    for candidate in _reference_candidates(reference):
        if candidate in by_qualified:
            return sorted(by_qualified[candidate])
    candidates: set[str] = set()
    for candidate in _reference_candidates(reference):
        candidates.update(by_name.get(candidate, set()))
    return sorted(candidates)


def _resolution_status(candidates: list[str]) -> ResolutionStatus:
    if len(candidates) == 1:
        return "resolved"
    if candidates:
        return "ambiguous"
    return "unresolved"


_SIMPLE_REFERENCE = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*(?:\s*(?:\?\.|\.|::|->)\s*[A-Za-z_][A-Za-z0-9_]*)*"
)


def _has_qualifier(reference: str) -> bool:
    return "." in reference or "::" in reference or "->" in reference


def _resolve_call_reference_candidates(
    reference: str,
    by_qualified: dict[str, set[str]],
    by_name: dict[str, set[str]],
) -> list[str]:
    """Do not infer a callee from tokens inside arbitrary source expressions.

    Call references are verbatim source slices, unlike normalized import names.
    Only a bare identifier may use the name index here. Qualified calls
    need a language-specific proof, and complex expressions keep their raw
    spelling even when one of their tokens names a declaration.
    """
    if not _SIMPLE_REFERENCE.fullmatch(reference.strip()) or _has_qualifier(reference):
        return []
    return _resolve_reference_candidates(reference, by_qualified, by_name)


def _import_record(import_text: str, line: int) -> dict[str, Any]:
    names = [
        candidate
        for candidate in _reference_candidates(import_text)
        if "." not in candidate
    ]
    return {
        "module": import_text,
        "names": names,
        "alias": "",
        "line": line,
        "is_from_import": import_text.lstrip().startswith("from "),
    }


def _call_site_id(
    caller: str,
    file_name: str,
    call_byte_start: int,
    call_byte_end: int,
    callee_byte_start: int,
    callee_byte_end: int,
    reference: str,
) -> str:
    seed = "|".join(
        str(value)
        for value in (
            caller,
            file_name,
            call_byte_start,
            call_byte_end,
            callee_byte_start,
            callee_byte_end,
            reference,
            "calls",
        )
    )
    return "call:" + hashlib.sha1(seed.encode("utf-8")).hexdigest()


def _line_bounds(
    newline_offsets: Sequence[int], start: int, end: int
) -> tuple[int, int]:
    start_line = _physical_row(newline_offsets, start)
    final_byte = max(start, end - 1)
    end_line = _physical_row(newline_offsets, final_byte)
    return start_line, end_line


def module_node_id(display_file: str, language: str) -> str:
    """The ID of the node of a whole file. It does not depend on the content."""
    # The routes of definitions have the form "type:name", so none is equal.
    return compute_definition_id(display_file, language, [MODULE_SYMBOL])


def _last_line(source: bytes) -> int:
    """The number of the last line, without the index that only calls need."""
    ends = source.count(b"\n") + source.count(b"\r") - source.count(b"\r\n")
    return max(1, ends + (not source.endswith((b"\n", b"\r"))))


def _call_extractor(language: str) -> Any | None:
    """The extractor that reads the calls of a language, if there is one."""
    extractor = MetadataExtractorFactory.create_extractor(language)
    if isinstance(extractor, SignatureOnlyMetadataExtractor):
        return None
    return extractor


def _has_code(root: Any) -> bool:
    """Say whether a file has more than comments and a first line for the shell."""
    return any(
        not (
            child.is_missing
            or "comment" in child.type
            or child.type in ("hash_bang_line", "shebang")
        )
        for child in root.children
    )


def _innermost_owners(
    observations: list[dict[str, Any]], owners: list[dict[str, Any]]
) -> dict[int, dict[str, Any]]:
    """Find for each observation, by its ``id()``, the best owner around it.

    A function goes before other owners, then the shortest one, then the first one.
    """
    owners_by_start = sorted(
        owners, key=lambda item: (item["byte_start"], item["order"])
    )
    owner_heap: list[tuple[tuple[int, int, int], int, dict[str, Any]]] = []
    owner_index = 0
    found: dict[int, dict[str, Any]] = {}
    for observation in sorted(
        observations,
        key=lambda item: (
            item["call_start"],
            item["call_end"],
            item["callee_start"],
            item["callee_end"],
            item["reference"],
            item["order"],
        ),
    ):
        while (
            owner_index < len(owners_by_start)
            and owners_by_start[owner_index]["byte_start"] <= observation["call_start"]
        ):
            candidate = owners_by_start[owner_index]
            owner_rank = (
                0 if candidate["kind"] in FUNCTION_KINDS else 1,
                candidate["byte_end"] - candidate["byte_start"],
                candidate["order"],
            )
            heappush(owner_heap, (owner_rank, candidate["order"], candidate))
            owner_index += 1

        deferred = []
        while owner_heap:
            candidate = owner_heap[0][2]
            if candidate["byte_end"] < observation["call_start"]:
                heappop(owner_heap)
                continue
            if candidate["byte_end"] < observation["call_end"]:
                deferred.append(heappop(owner_heap))
                continue
            found[id(observation)] = candidate
            break
        for entry in deferred:
            heappush(owner_heap, entry)
    return found


def _call_facts_for_chunks(
    chunks: list[Any],
    owners: list[dict[str, Any]],
    source: bytes,
    display_file: str,
    file_calls: Sequence[dict[str, Any]] = (),
    other_owners: Sequence[dict[str, Any]] = (),
    module: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return a fact for every call that has an owner.

    ``owners`` are the declarations. Only a call in none of them belongs to one of
    ``other_owners``, or else to ``module``. ``file_calls`` are the calls of the whole
    file, of which those outside the chunks are added.
    """
    observations: list[dict[str, Any]] = []
    known_sites: set[tuple[int, int, int, int]] = set()
    per_chunk = [
        (
            order,
            (chunk.metadata or {}).get("call_spans", []),
            (chunk.byte_start, chunk.byte_end, chunk.node_type),
        )
        for order, chunk in enumerate(chunks)
    ]
    per_chunk.append((len(chunks), list(file_calls), (0, len(source), "")))
    for order, spans, (chunk_start, chunk_end, node_type) in per_chunk:
        if not isinstance(spans, list):
            continue
        for span in spans:
            if not isinstance(span, dict):
                continue
            call_start = span.get("start")
            call_end = span.get("end")
            callee_start = span.get("callee_start")
            callee_end = span.get("callee_end")
            if not (
                isinstance(call_start, int)
                and isinstance(call_end, int)
                and isinstance(callee_start, int)
                and isinstance(callee_end, int)
            ):
                continue
            if not (
                0 <= call_start < call_end <= len(source)
                and call_start <= callee_start < callee_end <= call_end
            ):
                continue
            site = (call_start, call_end, callee_start, callee_end)
            if order < len(chunks):
                known_sites.add(site)
            elif site in known_sites:
                continue
            reference = span.get("raw_reference")
            if not isinstance(reference, str) or not reference:
                reference = source[callee_start:callee_end].decode("utf-8")
            observations.append(
                {
                    "call_start": call_start,
                    "call_end": call_end,
                    "callee_start": callee_start,
                    "callee_end": callee_end,
                    "reference": reference,
                    "call_kind": str(span.get("type") or "call"),
                    "order": order,
                    "chunk_start": chunk_start,
                    "chunk_end": chunk_end,
                    "node_type": node_type,
                }
            )

    decorated_owner_index = sorted(
        (
            owner
            for owner in owners
            if owner["parent_context"] == "decorated_definition"
        ),
        key=lambda item: (item["byte_start"], item["order"]),
    )
    decorated_owner_starts = [owner["byte_start"] for owner in decorated_owner_index]
    decorated_owners: dict[tuple[Any, ...], dict[str, Any]] = {}
    for observation in observations:
        if observation["node_type"] == "decorated_definition":
            decorated_index = bisect_left(
                decorated_owner_starts, observation["chunk_start"]
            )
            wrapper_owner = None
            while (
                decorated_index < len(decorated_owner_index)
                and decorated_owner_index[decorated_index]["byte_start"]
                <= observation["chunk_end"]
            ):
                candidate = decorated_owner_index[decorated_index]
                if candidate["byte_end"] <= observation["chunk_end"]:
                    wrapper_owner = candidate
                    break
                decorated_index += 1
            if wrapper_owner is not None:
                site_key = (
                    display_file,
                    observation["call_start"],
                    observation["call_end"],
                    observation["callee_start"],
                    observation["callee_end"],
                    observation["reference"],
                )
                if not (
                    wrapper_owner["byte_start"] <= observation["call_start"]
                    and observation["call_end"] <= wrapper_owner["byte_end"]
                ):
                    decorated_owners[site_key] = wrapper_owner

    observation_owners = _innermost_owners(observations, owners)
    observation_owners.update(
        _innermost_owners(
            [item for item in observations if id(item) not in observation_owners],
            list(other_owners),
        )
    )

    selected: dict[tuple[Any, ...], tuple[tuple[Any, ...], dict[str, Any]]] = {}
    for observation in observations:
        site_key = (
            display_file,
            observation["call_start"],
            observation["call_end"],
            observation["callee_start"],
            observation["callee_end"],
            observation["reference"],
        )
        owner = decorated_owners.get(site_key)
        if owner is not None:
            pass
        else:
            owner = observation_owners.get(id(observation), module)
            if owner is None:
                continue

        key = (
            owner["id"],
            display_file,
            observation["call_start"],
            observation["call_end"],
            observation["callee_start"],
            observation["callee_end"],
            observation["reference"],
        )
        selection_rank = (owner["order"], observation["order"])
        current = selected.get(key)
        if current is None or selection_rank < current[0]:
            selected[key] = (selection_rank, {**observation, "owner": owner})

    if not selected:
        return []

    newline_offsets = _line_ending_offsets(source)
    call_facts = []
    for _, observation in sorted(
        selected.values(),
        key=lambda item: (
            item[1]["call_start"],
            item[1]["call_end"],
            item[1]["callee_start"],
            item[0],
        ),
    ):
        owner = observation["owner"]
        start_line, end_line = _line_bounds(
            newline_offsets, observation["call_start"], observation["call_end"]
        )
        fact_id = _call_site_id(
            owner["id"],
            display_file,
            observation["call_start"],
            observation["call_end"],
            observation["callee_start"],
            observation["callee_end"],
            observation["reference"],
        )
        call_facts.append(
            {
                "id": fact_id,
                "from": owner["id"],
                "file": display_file,
                "type": "calls",
                "reference": observation["reference"],
                "location": {
                    "byte_start": observation["call_start"],
                    "byte_end": observation["call_end"],
                    "start_line": start_line,
                    "end_line": end_line,
                },
                "callee_byte_start": observation["callee_start"],
                "callee_byte_end": observation["callee_end"],
                "call_kind": observation["call_kind"],
            }
        )
    return call_facts


def empty_symbol_facts(
    file_path: Path,
    root: Path,
    language: str | None,
    call_resolution: CallResolution,
) -> dict[str, Any]:
    """Return the facts of a file from which nothing was extracted."""
    detected_language = _detect_language(file_path, language, root)
    display_file = _display_file(file_path, root)
    call_resolution_on = call_resolution != "name"
    supported_family = call_resolution_engine.language_family(detected_language) in (
        "js",
        "python",
    )
    scope_facts = unsupported_scope_facts(detected_language)
    scope_facts["includes_bare_calls"] = call_resolution_on
    scope_facts["collected_through_symlink"] = (
        supported_family or call_resolution_on
    ) and _collected_through_symlink(file_path, root)
    return {
        "path": display_file,
        "display_file": display_file,
        "module": _module_name(file_path, root),
        "language": detected_language,
        "symbol_lookup": {},
        "import_strings": [],
        "imports": [],
        "chunk_records": [],
        "call_facts": [],
        "call_owners": {},
        # The length of the text from which the owners come.
        "source_bytes": 0,
        "errors": [],
        "scope_facts": scope_facts,
    }


# Gets the path of a file, its language, its chunks and its syntax.
_OnRead = Callable[[Path, str, list[CodeChunk], _MetadataSyntax], None]


def extract_symbol_facts_for_file(
    file_path: Path,
    root: Path,
    language: str | None = None,
    *,
    fail_fast: bool = False,
    call_resolution: CallResolution = "name",
    _on_read: _OnRead | None = None,
) -> dict[str, Any]:
    """Extract deterministic per-file symbol facts used by graph assembly.

    ``_on_read`` gets what was read of the file, after the facts are complete.
    Private scope facts retain the exact metadata nodes' read occurrences.
    All modes collect qualifier evidence. Scoped modes also index bare callees.
    """
    validate_call_resolution(call_resolution)
    call_resolution_on = call_resolution != "name"
    facts = empty_symbol_facts(file_path, root, language, call_resolution)
    detected_language = facts["language"]
    display_file = facts["display_file"]
    module_name = facts["module"]
    supported_family = call_resolution_engine.language_family(detected_language) in (
        "js",
        "python",
    )
    if not detected_language:
        return facts
    call_extractor = _call_extractor(detected_language)
    read = _MetadataSyntax()
    syntax = read if call_extractor is not None else None
    try:
        chunks = chunk_file(
            file_path,
            detected_language,
            extract_metadata=True,
            include_retrieval_metadata=True,
            identity_path=display_file,
            _syntax=read,
        )
    except Exception as exc:  # pragma: no cover - defensive around parser failures
        if fail_fast:
            raise
        facts["errors"].append(f"Error extracting symbols from {file_path}: {exc}")
        return facts

    if syntax is not None and syntax.root is not None:
        source = syntax.source
    else:
        raw = file_path.read_bytes() if read.raw is None else read.raw
        source = raw.decode("utf-8", errors="replace").encode("utf-8")
    reads: dict[str, Any] = {}
    symbol_lookup: dict[str, dict[str, Any]] = {}
    fact_import_strings: list[str] = []
    imports_output: list[dict[str, Any]] = []
    chunk_records: list[dict[str, Any]] = []
    owners: list[dict[str, Any]] = []
    # Chunks that own only the calls outside every declaration.
    other_owners: list[dict[str, Any]] = []
    other_records: dict[str, dict[str, Any]] = {}
    symbol_spans: list[list[Any]] = []
    identity_occurrences: defaultdict[str, int] = defaultdict(int)
    for order, chunk in enumerate(chunks):
        metadata = chunk.metadata or {}
        identity_base = str(chunk.definition_id or chunk.node_id)
        occurrence = identity_occurrences[identity_base]
        identity_occurrences[identity_base] += 1
        symbol_id = (
            identity_base if occurrence == 0 else f"{identity_base}#{occurrence}"
        )
        fact_import_strings.extend(
            str(value) for value in metadata.get("imports", []) if str(value)
        )
        symbol = metadata.get("symbol")
        kind = metadata.get("kind")
        symbol_record = {
            "name": str(symbol or ""),
            "kind": str(kind or chunk.node_type),
            "file": display_file,
            "line": chunk.start_line,
            "end_line": chunk.end_line,
            "module": module_name,
            "parent_class": str(metadata.get("parent_symbol") or ""),
            "qualified_name": metadata.get("qualified_name"),
            "signature": metadata.get("signature_text"),
            "semantic_path": metadata.get("semantic_path"),
            "language": detected_language,
            "definition_id": chunk.definition_id or None,
            "node_id": chunk.node_id or None,
        }
        if not symbol or not kind or kind not in SYMBOL_KINDS:
            # Not the pieces into which a file is cut that is too deep to walk.
            if syntax is not None and id(chunk) in syntax.nodes:
                other_records[symbol_id] = symbol_record
                other_owners.append(
                    {
                        "id": symbol_id,
                        "kind": "",
                        "byte_start": chunk.byte_start,
                        "byte_end": chunk.byte_end,
                        "order": order,
                    }
                )
            continue
        symbol_lookup[symbol_id] = symbol_record
        symbol_span = [chunk.node_type, chunk.byte_start, chunk.byte_end, symbol_id]
        if (supported_family or call_resolution_on) and valid_symbol_entry(symbol_span):
            # A malformed span (for example zero width) is left out rather
            # than failing the run; a proof that needs it fails closed as
            # ``unmapped``.
            symbol_spans.append(symbol_span)
        owners.append(
            {
                "id": symbol_id,
                "kind": str(kind),
                "byte_start": chunk.byte_start,
                "byte_end": chunk.byte_end,
                "order": order,
                "parent_context": chunk.parent_context,
            }
        )
        import_strings = [
            str(value) for value in metadata.get("imports", []) if str(value)
        ]
        imports_output.extend(
            _import_record(import_text, chunk.start_line)
            for import_text in import_strings
        )
        if syntax is not None and supported_family:
            reads[symbol_id] = dependency_reads(
                syntax.nodes.get(id(chunk)),
                source,
                detected_language,
                metadata.get("dependencies") or (),
            )
        chunk_records.append(
            {
                "context": {
                    "id": symbol_id,
                    "line": chunk.start_line,
                    "file": display_file,
                },
                "imports": import_strings,
                "dependencies": [
                    str(value)
                    for value in metadata.get("dependencies", [])
                    if str(value)
                ],
                "calls": (
                    list(metadata.get("calls", []))
                    if isinstance(metadata.get("calls"), list)
                    else []
                ),
            }
        )
    facts["symbol_lookup"] = symbol_lookup
    facts["import_strings"] = sorted(dict.fromkeys(fact_import_strings))
    facts["imports"] = imports_output
    facts["chunk_records"] = chunk_records
    module = None
    file_calls: list[dict[str, Any]] = []
    call_owners: dict[str, dict[str, Any]] = {}
    if (
        call_extractor is not None
        and syntax is not None
        and syntax.root is not None
        and _has_code(syntax.root)
    ):
        module_id = module_node_id(display_file, detected_language)
        module = {"id": module_id, "order": len(chunks)}
        try:
            file_calls = list(call_extractor.extract_calls(syntax.root, source))
        except RecursionError:
            if fail_fast:
                raise
            # The calls in the chunks are known already.
            facts["errors"].append(
                f"The code of {display_file} is nested too deeply to read its calls "
                "outside functions"
            )
        call_owners[module_id] = {
            "name": MODULE_SYMBOL,
            "kind": "module",
            "file": display_file,
            "line": 1,
            "end_line": _last_line(source),
            "module": module_name,
            "parent_class": "",
            "qualified_name": MODULE_SYMBOL,
            "signature": "",
            "semantic_path": f"{display_file}::{MODULE_SYMBOL}",
            "language": detected_language,
            "definition_id": module_id,
            "node_id": compute_node_id(
                display_file,
                detected_language,
                [MODULE_SYMBOL],
                0,
                source.decode("utf-8"),
            ),
        }
    facts["call_facts"] = _call_facts_for_chunks(
        chunks, owners, source, display_file, file_calls, other_owners, module
    )
    callers = {fact["from"] for fact in facts["call_facts"]}
    call_owners.update(
        (owner_id, record)
        for owner_id, record in other_records.items()
        if owner_id in callers
    )
    facts["call_owners"] = call_owners
    facts["source_bytes"] = len(source)
    if supported_family or call_resolution_on:
        facts["scope_facts"] = compute_scope_facts(
            language=detected_language,
            source=source,
            call_facts=facts["call_facts"],
            symbols=symbol_spans,
            suffix=file_path.suffix.lower(),
            path=display_file,
            symlink=facts["scope_facts"]["collected_through_symlink"],
            mode=call_resolution,
            root=syntax.root if syntax is not None else None,
            reads=reads,
        )
    if _on_read is not None:
        _on_read(file_path, detected_language, chunks, read)
    return facts


def assemble_symbol_graph(
    facts: list[dict[str, Any]],
    *,
    total_files: int | None = None,
    no_source_error: str | None = None,
    resolution_mode: ResolutionMode = "permissive",
    call_resolution: CallResolution = "name",
    language_filter: str | None = None,
    directory_symlinks: bool | None = None,
    variant_paths: Sequence[str] | None = None,
    extensionless_paths: Sequence[str] | None = None,
    include_dirs: Iterable[str] = (),
) -> dict[str, Any]:
    """Assemble public symbol graph output from per-file facts.

    ``directory_symlinks`` says whether a directory
    symlink lies under the run root (:func:`has_directory_symlink`); when it
    is not ``False``, Tier 2 treats every test file as production (P5-2).

    ``call_resolution`` (experimental) narrows ambiguous call edges with the
    per-file ``scope_facts``, which every fact must then carry. Imports mode
    can also substitute a proven nested declaration or renamed JS/TS import.
    ``language_filter`` is the run's ``language`` argument; the run's file
    set comes from the facts. Supply the complete filename snapshot from module_layout in
    ``variant_paths``, or None if the inventory is incomplete. Assembly does
    no filesystem access. ``extensionless_paths`` lists the files that can
    shadow an import without an extension (root-relative POSIX paths, e.g.
    from extensionless_siblings). An empty sequence proves absence, unless
    ``variant_paths`` names such a file: the two are combined. Without
    ``extensionless_paths``, only ``variant_paths`` is used; if both are None,
    extensionless proofs are withheld.
    """
    include_dirs = normalize_include_dirs(include_dirs)
    if resolution_mode not in RESOLUTION_MODES:
        msg = f"Unsupported resolution_mode: {resolution_mode}"
        raise ValueError(msg)
    validate_call_resolution(call_resolution)
    filter_value: object = language_filter
    if filter_value is not None and not isinstance(filter_value, str):
        msg = f"Unsupported language_filter: {filter_value!r}"
        raise ValueError(msg)
    call_resolution_on = call_resolution != "name"
    context_facts = []
    for file_facts in facts:
        if valid_scope_facts(
            file_facts.get("scope_facts"), file_facts.get("language")
        ) and (
            not call_resolution_on or file_facts["scope_facts"]["includes_bare_calls"]
        ):
            context_facts.append(file_facts)
        elif call_resolution_on:
            raise ValueError(
                f"call_resolution={call_resolution!r} requires valid scope_facts for {file_facts.get('path')!r}"
            )
        else:
            context_facts.append(
                {
                    **file_facts,
                    "scope_facts": unsupported_scope_facts(file_facts.get("language")),
                }
            )
    if total_files == 0 and no_source_error:
        empty_metadata: dict[str, Any] = {
            "files_processed": 0,
            "total_classes": 0,
            "total_functions": 0,
            "total_imports": 0,
            "total_relationships": 0,
            "errors": [no_source_error],
        }
        if call_resolution_on:
            empty_metadata["call_resolution"] = call_resolution
        return {
            "symbols": {"classes": [], "functions": [], "imports": []},
            "relationships": [],
            "call_facts": [],
            "metadata": empty_metadata,
            "symbol_lookup": {},
            "errors": [no_source_error],
        }

    symbol_lookup: dict[str, dict[str, Any]] = {}
    # Owners of calls that are no declarations. No reference can mean them, so the
    # indexes and the proofs do not get them.
    call_owners: dict[str, dict[str, Any]] = {}
    imports_output: list[dict[str, Any]] = []
    chunk_records: list[dict[str, Any]] = []
    call_facts: list[dict[str, Any]] = []
    errors: list[str] = []
    for file_facts in facts:
        symbol_lookup.update(file_facts.get("symbol_lookup", {}))
        call_owners.update(file_facts.get("call_owners", {}))
        imports_output.extend(file_facts.get("imports", []))
        chunk_records.extend(file_facts.get("chunk_records", []))
        call_facts.extend(file_facts.get("call_facts", []))
        errors.extend(str(error) for error in file_facts.get("errors", []))

    # A bare name means only a declaration in the language of its user or in a
    # related one: the same name in another language is a coincidence.
    indexes = _build_resolution_indexes(symbol_lookup)
    context = call_resolution_engine.build_run_context(
        context_facts,
        symbol_lookup,
        call_resolution,
        language_filter=language_filter,
        directory_symlinks=directory_symlinks,
        variant_paths=variant_paths,
        extensionless_paths=extensionless_paths,
        include_dirs=include_dirs,
    )

    def dependency_candidates(file_name: str, owner: str, reference: str) -> list[str]:
        file = context.files.get(file_name)
        language = symbol_lookup.get(owner, {}).get("language")
        by_qualified, by_name = indexes.get(_name_family(language), ({}, {}))
        if call_resolution_engine.language_family(language) not in ("js", "python"):
            return (
                []
                if _has_qualifier(reference)
                else _resolve_reference_candidates(reference, by_qualified, by_name)
            )
        found = set()
        if file:
            for role, start, end, expression in file.reads.get(owner, {}).get(
                reference, ()
            ):
                if role == "bare":
                    found.update(
                        _resolve_reference_candidates(reference, by_qualified, by_name)
                    )
                else:
                    found.update(
                        call_resolution_engine.qualified_proof(
                            context, file, expression, start, end
                        )[0]
                    )
        return sorted(found)

    relationships: list[dict[str, Any]] = []
    seen_relationships: set[tuple[str, str, str, str]] = set()

    for chunk_record in chunk_records:
        relationship_context = chunk_record["context"]
        from_id = relationship_context["id"]
        line = relationship_context["line"]
        file_name = relationship_context["file"]
        for relationship_type, values in (
            ("imports", chunk_record.get("imports", [])),
            ("dependencies", chunk_record.get("dependencies", [])),
        ):
            for value in values:
                reference = _normalize_reference(value)
                if not reference:
                    continue
                candidates = (
                    []
                    if relationship_type == "imports"
                    else dependency_candidates(file_name, from_id, reference)
                )
                resolution = _resolution_status(candidates)
                to_id = candidates[0] if resolution == "resolved" else reference
                if to_id == from_id:
                    continue
                dedupe_key = (from_id, to_id, relationship_type, reference)
                if dedupe_key in seen_relationships:
                    continue
                seen_relationships.add(dedupe_key)
                relationships.append(
                    {
                        "from": from_id,
                        "to": to_id,
                        "type": relationship_type,
                        "line": line,
                        "file": file_name,
                        "is_internal": resolution == "resolved",
                        "reference": reference,
                        "resolution": resolution,
                        "candidates": candidates,
                        "resolution_mode": resolution_mode,
                        "provenance": {
                            "resolver": "extract_symbol_graph",
                            "source": "syntax",
                        },
                    }
                )

    call_facts = sorted(
        call_facts,
        key=lambda fact: (
            str(fact.get("file") or ""),
            int(fact.get("location", {}).get("byte_start", 0)),
            int(fact.get("location", {}).get("byte_end", 0)),
            str(fact.get("id") or ""),
        ),
    )
    seen_call_sites: set[str] = set()
    for fact in call_facts:
        call_site_id = str(fact["id"])
        if call_site_id in seen_call_sites:
            continue
        seen_call_sites.add(call_site_id)
        from_id = str(fact["from"])
        reference = str(fact["reference"])
        file = context.files.get(str(fact["file"]))
        caller = symbol_lookup.get(from_id) or call_owners.get(from_id, {})
        language = caller.get("language")
        if call_resolution_engine.language_family(language) in (
            "python",
            "js",
        ) and not call_resolution_engine.is_bare_identifier(reference):
            candidates = (
                call_resolution_engine.qualified_proof(
                    context,
                    file,
                    reference,
                    fact["callee_byte_start"],
                    fact["callee_byte_end"],
                    constructor=fact["call_kind"] == "constructor",
                )[0]
                if file
                else []
            )
        else:
            candidates = _resolve_call_reference_candidates(
                reference, *indexes.get(_name_family(language), ({}, {}))
            )
        resolution = _resolution_status(candidates)
        to_id = candidates[0] if resolution == "resolved" else reference
        relationships.append(
            {
                "from": from_id,
                "to": to_id,
                "type": "calls",
                "line": fact["location"]["start_line"],
                "file": fact["file"],
                "is_internal": resolution == "resolved",
                "reference": reference,
                "resolution": resolution,
                "candidates": candidates,
                "resolution_mode": resolution_mode,
                "provenance": {
                    "resolver": "extract_symbol_graph",
                    "source": "syntax",
                },
                "call_site_id": call_site_id,
                "location": fact["location"],
                "callee_byte_start": fact["callee_byte_start"],
                "callee_byte_end": fact["callee_byte_end"],
                "call_kind": fact["call_kind"],
            }
        )

    if call_resolution_on:
        call_resolution_engine.narrow_relationships(relationships, context)

    class_symbols = [
        symbol for symbol in symbol_lookup.values() if symbol["kind"] in CLASS_KINDS
    ]
    function_symbols = [
        symbol for symbol in symbol_lookup.values() if symbol["kind"] in FUNCTION_KINDS
    ]
    total = len(facts) if total_files is None else total_files
    metadata = {
        "files_processed": total - len(errors),
        "total_classes": len(class_symbols),
        "total_functions": len(function_symbols),
        "total_imports": len(imports_output),
        "total_relationships": len(relationships),
        "errors": errors,
    }
    if call_resolution_on:
        metadata["call_resolution"] = call_resolution
    return {
        "symbols": {
            "classes": class_symbols,
            "functions": function_symbols,
            "imports": imports_output,
        },
        "relationships": relationships,
        "call_facts": call_facts,
        "metadata": metadata,
        "symbol_lookup": {**symbol_lookup, **call_owners},
        "errors": errors,
    }


def extract_symbol_graph(
    path: str | Path,
    language: str | None = None,
    resolution_mode: ResolutionMode = "permissive",
    fail_fast: bool = False,
    *,
    call_resolution: CallResolution = "name",
    exclude_dir: Path | None = None,
    _boundary_sql: SqlSetting | None = None,
    _include_dirs: tuple[str, ...] = (),
    _source_bytes: dict[Path, int] | None = None,
    _on_read: _OnRead | None = None,
) -> dict[str, Any]:
    """Extract a language-agnostic symbol graph from chunk metadata.

    In every mode, qualified references require receiver evidence.
    Languages without a resolver keep the raw reference for ., :: and -> chains.
    Import statements are unresolved observations in every language. Bare-name
    matching is heuristic. The experimental structural and imports modes add
    lexical and import proofs for bare calls. See docs/call-resolution.md.
    """
    if resolution_mode not in RESOLUTION_MODES:
        msg = f"Unsupported resolution_mode: {resolution_mode}"
        raise ValueError(msg)
    validate_call_resolution(call_resolution)
    root = Path(path)
    files = collect_source_files(
        root, language, exclude_dir=exclude_dir, include_dirs=_include_dirs
    )
    if not files:
        no_files_metadata: dict[str, Any] = {
            "files_processed": 0,
            "total_classes": 0,
            "total_functions": 0,
            "total_imports": 0,
            "total_relationships": 0,
            "errors": [f"No source files found in {root}"],
        }
        if call_resolution != "name":
            no_files_metadata["call_resolution"] = call_resolution
        return {
            "symbols": {"classes": [], "functions": [], "imports": []},
            "relationships": [],
            "call_facts": [],
            "metadata": no_files_metadata,
            "symbol_lookup": {},
            "errors": [f"No source files found in {root}"],
        }

    sql = _boundary_sql or _sql_setting(root)
    # All before the first file is read, so that a wrong setting shows at once.
    languages = [_detect_language(path, language, root, sql) for path in files]
    facts = []
    for file_path, detected_language in zip(files, languages, strict=True):
        if detected_language == "postgres" and _boundary_sql is not None:
            # Boundary IR reads these files itself. The graph has no edges for them.
            facts.append(
                empty_symbol_facts(file_path, root, "postgres", call_resolution)
            )
            continue
        facts.append(
            extract_symbol_facts_for_file(
                file_path,
                root,
                detected_language,
                fail_fast=fail_fast,
                call_resolution=call_resolution,
                _on_read=_on_read,
            )
        )
        if _source_bytes is not None:
            _source_bytes[file_path] = facts[-1]["source_bytes"]
    links, variants = module_layout(
        root, exclude_dir=exclude_dir, include_dirs=_include_dirs
    )
    return assemble_symbol_graph(
        facts,
        total_files=len(files),
        resolution_mode=resolution_mode,
        call_resolution=call_resolution,
        language_filter=language,
        directory_symlinks=links,
        variant_paths=variants,
        extensionless_paths=extensionless_siblings(
            root, files, exclude_dir=exclude_dir
        ),
        include_dirs=_include_dirs,
    )


def find_symbols(
    path: str | Path, pattern: str, kind: str | None = None
) -> list[dict[str, Any]]:
    """Find declarations matching a glob-style pattern."""
    graph = extract_symbol_graph(path)
    matches = []
    for symbol_id, symbol in graph["symbol_lookup"].items():
        if symbol["kind"] not in SYMBOL_KINDS or symbol["name"] in ("", MODULE_SYMBOL):
            continue  # It only owns calls.
        if kind and symbol.get("kind") != kind:
            continue
        name = str(symbol.get("name") or "")
        qualified_name = str(symbol.get("qualified_name") or "")
        if fnmatchcase(name, pattern) or (
            qualified_name and fnmatchcase(qualified_name, pattern)
        ):
            matches.append({"id": symbol_id, **symbol})
    matches.sort(
        key=lambda symbol: (
            symbol.get("file", ""),
            symbol.get("line", 0),
            symbol.get("name", ""),
        )
    )
    return matches
