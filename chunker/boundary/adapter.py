"""Adapter from current extraction outputs to Boundary IR."""

from __future__ import annotations

import math
import hashlib
import json
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any, Literal

from chunker._internal.chunk_parse import parse_chunk_source
from chunker._internal.language_pack import REQUIRED_GRAMMARS
from chunker._internal.sql_setting import SqlSetting
from chunker._internal.syntax_errors import first_syntax_error
from chunker._internal.unread_regex import unread_regexes
from chunker.call_resolution.facts import fact_version
from chunker.core import (
    _LONE_CR,
    NESTED_TOO_DEEP,
    _chunk_postgres,
    _line_ending_offsets,
    _lone_cr_parse_copy,
    _MetadataSyntax,
    _physical_row,
    chunk_file,
    ensure_regular_file,
)
from chunker.exceptions import (
    IncrementalCachePlacementError,
    NonRegularFileError,
    ParserInitError,
)
from chunker.parser import get_language_info, get_parser
from chunker.symbol_graph import (
    MODULE_SYMBOL,
    _call_site_id,
    _collected_through_symlink,
    _detect_language,
    _sql_setting,
    assemble_symbol_graph,
    collect_source_files,
    empty_symbol_facts,
    extensionless_siblings,
    extract_symbol_facts_for_file,
    extract_symbol_graph,
    module_layout,
    module_node_id,
    normalize_include_dirs,
    validate_call_resolution,
)
from chunker.types import (
    CallResolution,
    CodeChunk,
    compute_definition_id,
    compute_file_id,
)

from .cache import (
    BoundaryCacheRecord,
    _base_key_fields,
    build_boundary_cache_key,
    load_cache_index,
    load_cache_record,
    prune_cache_record,
    save_cache_index,
    save_cache_record,
)
from .identity import select_node_identity
from .impact import (
    compute_impacted_paths,
    detect_changed_paths,
    normalize_boundary_path,
)
from .serialization import canonicalize_boundary_ir
from .semantic import SemanticEdge, SemanticResolver, SemanticResolverContext
from .types import (
    BOUNDARY_CACHE_KEY_PREFIX,
    BOUNDARY_IR_SCHEMA_VERSION,
    BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION,
    RESOLUTION_MODES,
    SEMANTIC_RESOLVER_API_VERSION,
    TIMING_KEYS,
    ResolutionMode,
)

try:
    TOOL_VERSION = version("treesitter-chunker")
except PackageNotFoundError:  # pragma: no cover - source tree without install metadata
    TOOL_VERSION = None


def _display_path(file_path: Path, root: Path) -> str:
    base = root if root.is_dir() else root.parent
    try:
        return str(file_path.relative_to(base))
    except ValueError:
        return str(file_path)


def _module_name(display_path: str) -> str:
    path = Path(display_path)
    parts = list(path.parts)
    if parts:
        parts[-1] = Path(parts[-1]).stem
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else path.stem


def _content_hash(source: bytes) -> str:
    return "sha1:" + hashlib.sha1(source).hexdigest()


def _cache_source_identity(path: Path, language: str | None) -> tuple[str, bool]:
    source = path.read_bytes()
    physical_rows = language not in (None, "python") and bool(_LONE_CR.search(source))
    return _content_hash(source), physical_rows


def _read_postgres(path: Path) -> bytes | Exception:
    """Read a PostgreSQL file, or return the error for `_chunk_source` to raise.

    Its hash, its nodes and its edges all come from these bytes. If the file was read
    for each of them, a change in between could leave a wrong record in the cache.
    """
    try:
        ensure_regular_file(path)
        return path.read_bytes()
    except (OSError, NonRegularFileError) as exc:
        return exc


def _postgres_identity(source: bytes | Exception) -> tuple[str, bool]:
    """Return what `_cache_source_identity` does. The hash is empty after an error."""
    if isinstance(source, Exception):
        return "", False
    return _content_hash(source), bool(_LONE_CR.search(source))


def _chunk_source(
    path: Path, language: str, display_path: str, source: bytes | Exception | None
) -> list[CodeChunk]:
    """Return the chunks of a file, from `source` if it is a PostgreSQL file."""
    if isinstance(source, Exception):
        raise source
    if source is not None:
        return _chunk_postgres(source, display_path, include_retrieval_metadata=True)
    return chunk_file(
        path,
        language,
        extract_metadata=True,
        include_retrieval_metadata=True,
        identity_path=display_path,
    )


def _stable_hash(*values: object) -> str:
    seed = "|".join(str(value) for value in values)
    return hashlib.sha1(seed.encode("utf-8")).hexdigest()


def _stable_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _stable_value(value[key]) for key in sorted(value)}
    if isinstance(value, set):
        # A set is genuinely order-insensitive AND has no source order to
        # preserve, so it is the one collection we must order deterministically
        # here. Stringify-sort to give canon a stable insertion order.
        return sorted(_stable_value(item) for item in value)
    if isinstance(value, list | tuple):
        # canon S4: list/tuple order is preserved ALWAYS. NEVER content-sniff
        # all-string lists into sorted(dict.fromkeys(...)) -- that destroyed
        # order-significant fields (imports) and silently de-duplicated (BUG-1).
        # Order-insensitive fields are sorted at construction / in the serializer.
        return [_stable_value(item) for item in value]
    if isinstance(value, str | int | float | bool) or value is None:
        return value
    return str(value)


def _span(chunk: CodeChunk) -> dict[str, int]:
    return {
        "byte_end": chunk.byte_end,
        "byte_start": chunk.byte_start,
        "end_line": chunk.end_line,
        "start_line": chunk.start_line,
    }


def _boundary_kind(chunk: CodeChunk, metadata: dict[str, Any]) -> str:
    if metadata.get("type_kind"):
        return str(metadata["type_kind"])
    if chunk.language == "go" and metadata.get("kind") == "type":
        content = chunk.content or ""
        if " struct " in f" {content} " or content.lstrip().startswith("struct"):
            return "struct"
        if " interface " in f" {content} " or content.lstrip().startswith("interface"):
            return "interface"
    return str(metadata.get("kind") or chunk.node_type)


def _ensure_definition_id(chunk: CodeChunk, display_path: str) -> None:
    # Always (re)compute from the canonical repo-relative display_path (BUG-3):
    # the chunk may already carry a definition_id computed from a different
    # (e.g. absolute) path, so do NOT early-return when it is already set.
    if not chunk.qualified_route:
        return
    chunk.definition_id = compute_definition_id(
        display_path,
        chunk.language,
        chunk.qualified_route,
    )


def _node_record(
    chunk: CodeChunk,
    display_path: str,
    file_id: str,
    module_name: str,
) -> dict[str, Any]:
    _ensure_definition_id(chunk, display_path)
    identity = select_node_identity(chunk, module_name)
    metadata = chunk.metadata or {}
    return {
        "id": identity["value"],
        "identity": identity,
        "definition_id": chunk.definition_id or None,
        "node_id": chunk.node_id or None,
        "symbol_id": chunk.symbol_id,
        "file_id": file_id,
        "path": display_path,
        "language": chunk.language,
        "kind": _boundary_kind(chunk, metadata),
        "symbol": metadata.get("symbol"),
        "qualified_name": metadata.get("qualified_name"),
        "semantic_path": metadata.get("semantic_path"),
        "signature": metadata.get("signature_text") or metadata.get("signature"),
        "span": _span(chunk),
        "parent": chunk.parent_chunk_id,
        "relationships": [],
        "metadata": _stable_value(
            {
                "dependencies": metadata.get("dependencies", []),
                "exports": metadata.get("exports", []),
                "imports": metadata.get("imports", []),
                "parent_symbol": metadata.get("parent_symbol"),
                "semantic_text": metadata.get("semantic_text"),
            }
        ),
        "provenance": {
            "extractor": "chunk_file",
            "metadata": "retrieval",
        },
    }


def _module_node_records(
    owners: dict[str, dict[str, Any]],
    byte_end: int,
    display_path: str,
    language: str | None,
    file_id: str,
) -> list[dict[str, Any]]:
    """Return the node of the whole file, if ``owners`` of the graph has it.

    ``byte_end`` is the length of the decoded text, as for the offsets of all nodes.
    The node has no text of the file: that is in the nodes of the chunks.
    """
    module_id = module_node_id(display_path, language or "")
    module = owners.get(module_id)
    if module is None:
        return []
    return [
        {
            "id": module_id,
            "identity": {"source": "definition_id", "value": module_id},
            "definition_id": module_id,
            "node_id": module["node_id"],
            "symbol_id": None,
            "file_id": file_id,
            "path": display_path,
            "language": language,
            "kind": "module",
            "symbol": MODULE_SYMBOL,
            "qualified_name": MODULE_SYMBOL,
            "semantic_path": module["semantic_path"],
            "signature": "",
            "span": {
                "byte_end": byte_end,
                "byte_start": 0,
                "end_line": module["end_line"],
                "start_line": 1,
            },
            "parent": None,
            "relationships": [],
            "metadata": {
                "dependencies": [],
                "exports": [],
                "imports": [],
                "parent_symbol": None,
                "semantic_text": None,
            },
            "provenance": {"extractor": "extract_symbol_graph", "metadata": "none"},
        }
    ]


def _add_postgres_report(
    file_record: dict[str, Any],
    node_records: list[dict[str, Any]],
    source: bytes | Exception | None,
    *,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Add to a PostgreSQL file and its nodes what its SQL says.

    Takes the nodes of this file, with their final ids. Returns the edges and the
    diagnostics of the file.
    """
    from chunker._internal.postgres.report import postgres_report

    path = file_record["path"]
    for node in node_records:
        node["metadata"]["sql"] = {"references_read": False}
    if file_record["status"] == "error" or not isinstance(source, bytes):
        return [], []
    edges: list[dict[str, Any]] = []
    diagnostics: list[dict[str, Any]] = []
    try:
        report = postgres_report(source, fail_fast=fail_fast)
        for node, statement in zip(node_records, report["statements"], strict=True):
            span = node["span"]
            if [span["byte_start"], span["byte_end"]] != statement["span"]:
                msg = "The nodes do not fit the report"
                raise RuntimeError(msg)
            node["kind"] = statement["kind"]
            node["metadata"]["sql"] = _stable_value(statement["sql"])
        edges = [
            _postgres_edge_record(
                reference,
                str(node_records[reference["statement"]]["id"]),
                path,
                resolution_mode,
            )
            for reference in report["references"]
        ]
        file_record["skipped_spans"] = report["skipped"]
        for item in report["unread"]:
            details = {
                key: item[key]
                for key in ("reason", "language", "exception")
                if key in item
            }
            if "statement" in item:
                details["owner"] = node_records[item["statement"]]["id"]
            message = f"SQL was not read: {item['reason']}"
            if item["reason"] == "grammar_missing":
                # Single quotes, because JSON puts a backslash before double ones.
                message += (
                    ". To read it, run: pip install 'treesitter-chunker[postgres]'"
                )
            diagnostics.append(
                _diagnostic(
                    message,
                    stage="parse",
                    code="boundary.sql_unread",
                    path=path,
                    location=item.get("location"),
                    details=details,
                    severity="warning",
                )
            )
    except Exception as exc:
        if fail_fast:
            raise
        for node in node_records:
            node["metadata"]["sql"]["references_read"] = False
        file_record["status"] = "error"
        edges = []
        diagnostics = [
            _diagnostic(
                str(exc),
                stage="parse",
                code="boundary.parse_error",
                path=path,
                details={"exception": type(exc).__name__},
            )
        ]
    # Two syntax errors can have the same place, and then the same id.
    unique = {str(diagnostic["id"]): diagnostic for diagnostic in diagnostics}
    file_record["diagnostics"] = sorted({*file_record["diagnostics"], *unique})
    return edges, list(unique.values())


def _add_postgres_edges(
    edges: list[dict[str, Any]],
    edge_records: list[dict[str, Any]],
    relationships_by_source: dict[str, list[str]],
) -> None:
    for edge in {str(edge["id"]): edge for edge in edges}.values():
        edge_records.append(edge)
        relationships_by_source.setdefault(str(edge["source"]), []).append(
            str(edge["id"])
        )


def _postgres_edge_record(
    reference: dict[str, Any],
    source: str,
    path: str,
    resolution_mode: ResolutionMode,
) -> dict[str, Any]:
    """Make the edge for one place in a routine body, always unresolved."""
    location, name = reference["location"], reference["reference"]
    start, end = location["byte_start"], location["byte_end"]
    # The formula of the call sites in other languages. Its offsets tell apart two
    # uses of a table on one line.
    site = _call_site_id(source, path, start, end, start, end, name)
    is_call = reference["type"] == "calls"
    metadata = {"file": path, "is_internal": False}
    if "sql" in reference:
        metadata["sql"] = reference["sql"]
    record = {
        "id": site if is_call else f"edge:{_stable_hash(reference['type'], site)[:16]}",
        "source": source,
        "target": name,
        "type": reference["type"],
        "resolution": "unresolved",
        "reference": name,
        "candidates": [],
        "location": location,
        "provenance": {
            "resolver": "extract_symbol_graph",
            "source": "syntax",
            "resolution_mode": resolution_mode,
            **({"enforcement_grade": "strict"} if resolution_mode == "strict" else {}),
        },
        "metadata": metadata,
    }
    if is_call:
        record["call_site_id"] = site
        record["file"] = path
    return record


def _add_symbol_indexes(
    indexes: dict[str, str],
    chunk: CodeChunk,
    node: dict[str, Any],
    module_name: str,
) -> None:
    node_id = str(node["id"])
    for value in (
        chunk.definition_id,
        chunk.node_id,
        chunk.symbol_id,
        node.get("definition_id"),
        node.get("node_id"),
        node.get("symbol_id"),
    ):
        if value:
            indexes[str(value)] = node_id
    qualified_name = node.get("qualified_name")
    symbol = node.get("symbol")
    if qualified_name:
        indexes[f"{module_name}:{qualified_name}"] = node_id
        indexes[str(qualified_name)] = node_id
    if symbol:
        indexes[f"{module_name}:{symbol}"] = node_id
        indexes[str(symbol)] = node_id


def _edge_record(
    relationship: dict[str, Any],
    symbol_indexes: dict[str, str],
    nodes_by_id: dict[str, dict[str, Any]],
    resolution_mode: ResolutionMode,
) -> dict[str, Any] | None:
    source_ref = str(relationship.get("from") or "")
    reference = str(relationship.get("reference") or relationship.get("to") or "")
    target_ref = str(relationship.get("to") or reference)
    source_node = nodes_by_id.get(source_ref)
    if source_node is None:
        return None
    source = source_ref
    is_internal = bool(relationship.get("is_internal"))
    resolution = str(relationship.get("resolution") or "")
    if resolution not in {"resolved", "ambiguous", "unresolved"}:
        resolution = "resolved" if is_internal else "unresolved"
    if resolution == "resolved":
        target = symbol_indexes.get(target_ref, target_ref)
    else:
        target = reference
    raw_candidates = relationship.get("candidates")
    if isinstance(raw_candidates, list):
        candidates = sorted(
            dict.fromkeys(
                symbol_indexes.get(str(candidate), str(candidate))
                for candidate in raw_candidates
                if str(candidate)
            )
        )
    else:
        candidates = [target] if resolution == "resolved" and target else []
    relationship_type = str(relationship.get("type") or "reference")
    line = relationship.get("line")
    call_site_id = relationship.get("call_site_id")
    is_call_site = relationship_type == "calls" and isinstance(call_site_id, str)
    raw_location = relationship.get("location") if is_call_site else None
    location = (
        {
            "byte_end": raw_location.get("byte_end"),
            "byte_start": raw_location.get("byte_start"),
            "end_line": raw_location.get("end_line"),
            "start_line": raw_location.get("start_line"),
        }
        if isinstance(raw_location, dict)
        else {
            "byte_end": None,
            "byte_start": None,
            "end_line": line if isinstance(line, int) else None,
            "start_line": line if isinstance(line, int) else None,
        }
    )
    relationship_file = relationship.get("file")
    if relationship_file is not None:
        relationship_file = normalize_boundary_path(str(relationship_file))
        source_path = normalize_boundary_path(str(source_node.get("path") or ""))
        if relationship_file != source_path:
            return None
    edge_id = (
        str(call_site_id)
        if is_call_site
        else (
            "edge:"
            + _stable_hash(
                source,
                target,
                relationship_type,
                reference,
                line,
                relationship_file or "",
            )[:16]
        )
    )
    provenance: dict[str, Any] = {
        "resolver": "extract_symbol_graph",
        "source": "syntax",
        "resolution_mode": resolution_mode,
    }
    if resolution_mode == "strict":
        provenance["enforcement_grade"] = "strict"
    # Opt-in call resolution (treesitter-chunker#682): a narrowed call edge
    # carries the mode and the rule IDs that changed its candidates. Unchanged
    # edges never carry them.
    relationship_provenance = relationship.get("provenance")
    if isinstance(relationship_provenance, dict):
        for key in ("call_resolution", "call_rules"):
            if key in relationship_provenance:
                value = relationship_provenance[key]
                provenance[key] = list(value) if isinstance(value, list) else value
    record: dict[str, Any] = {
        "id": edge_id,
        "source": source,
        "target": target,
        "type": relationship_type,
        "resolution": resolution,
        "reference": reference,
        "candidates": candidates,
        "location": location,
        "provenance": provenance,
        "metadata": {
            "file": relationship_file,
            "is_internal": is_internal,
        },
    }
    if is_call_site:
        record["call_site_id"] = call_site_id
        record["file"] = relationship_file
    return record


def _diagnostic(
    message: str,
    *,
    stage: str,
    code: str,
    path: str | None = None,
    location: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    severity: str = "error",
) -> dict[str, Any]:
    stable_details = _stable_value(details or {})
    stable_location = _stable_value(location)
    seed = json.dumps(
        {
            "stage": stage,
            "code": code,
            "path": path,
            "location": stable_location,
            "message": message,
            "details": stable_details,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return {
        "id": f"diagnostic:{_stable_hash(seed)[:16]}",
        "severity": severity,
        "code": code,
        "message": message,
        "path": path,
        "location": stable_location,
        "stage": stage,
        "details": stable_details,
    }


def _unread_code(
    path: Path,
    language: str | None,
    display_path: str,
    chunks: list[CodeChunk],
    syntax: _MetadataSyntax | None,
) -> list[dict[str, Any]]:
    """Return a warning for each part of a file that may hide code.

    For a file with syntax errors, that is one warning, at the first of them. A file
    that is nested too deeply has only lines of text as `chunks`, and one warning.
    ``syntax`` is what the chunks come from, if that is known. PostgreSQL files have a
    report of their own, and BAML files with syntax errors do not get here.
    """
    if language is None or language in {"postgres", "baml"}:
        return []
    if syntax is not None and syntax.root is not None:
        source, root = syntax.source, syntax.root
    else:
        raw = None if syntax is None else syntax.raw
        # The same bytes as in chunk_file(), so that offsets fit the nodes.
        source = (
            (path.read_bytes() if raw is None else raw)
            .decode("utf-8", errors="replace")
            .encode("utf-8")
        )
        copy = _lone_cr_parse_copy(source, language)
        root = parse_chunk_source(
            get_parser(language), source if copy is None else copy, language
        ).root_node
    diagnostics = []
    error = first_syntax_error(root)
    if error is not None:
        line_ends = _line_ending_offsets(source)
        diagnostics.append(
            _diagnostic(
                "The file has a syntax error for the parser, so code can be missing",
                stage="parse",
                code="boundary.syntax_error",
                path=display_path,
                location={
                    "byte_end": error.end_byte,
                    "byte_start": error.start_byte,
                    "end_line": _physical_row(
                        line_ends, max(error.start_byte, error.end_byte - 1)
                    ),
                    "start_line": _physical_row(line_ends, error.start_byte),
                },
                severity="warning",
            )
        )
    if any(
        chunk.metadata.get("fallback_reason") == NESTED_TOO_DEEP for chunk in chunks
    ):
        diagnostics.append(
            _diagnostic(
                "The code is nested too deeply, so the file is only split into lines",
                stage="parse",
                code="boundary.code_unread",
                path=display_path,
                location={
                    "byte_end": len(source),
                    "byte_start": 0,
                    "end_line": _physical_row(
                        _line_ending_offsets(source), max(0, len(source) - 1)
                    ),
                    "start_line": 1,
                },
                details={"reason": NESTED_TOO_DEEP},
                severity="warning",
            )
        )
    diagnostics.extend(
        _diagnostic(
            "The parser may have mistaken a division after type arguments for a "
            "regular expression",
            stage="parse",
            code="boundary.code_unread",
            path=display_path,
            location=location,
            details={"reason": "regex_after_type_arguments"},
            severity="warning",
        )
        for location in unread_regexes(source, language, root)
    )
    return diagnostics


@dataclass
class _FileNodes:
    """What Boundary IR has about the code of one file, apart from its edges."""

    nodes: list[dict[str, Any]] = field(default_factory=list)
    diagnostics: list[dict[str, Any]] = field(default_factory=list)
    status: str = "parsed"
    parse_failures: int = 0
    metadata_failures: int = 0
    content_hash: str | None = None


def _file_nodes(
    path: Path,
    language: str | None,
    display_path: str,
    *,
    fail_fast: bool,
    timing_spans: dict[str, float],
    source: bytes | Exception | None = None,
    chunks: list[CodeChunk] | None = None,
    syntax: _MetadataSyntax | None = None,
) -> _FileNodes:
    """Return the nodes and diagnostics of one file.

    ``source`` is only for PostgreSQL. The file is read unless ``chunks`` and
    ``syntax`` have what `extract_symbol_facts_for_file` read.
    """
    found = _FileNodes()
    if syntax is not None and syntax.raw is not None:
        found.content_hash = _content_hash(syntax.raw)
    if not language:
        found.status = "skipped"
        return found
    started_at = time.perf_counter()
    try:
        if chunks is None:
            chunks = _chunk_source(path, language, display_path, source)
        found.diagnostics = _unread_code(path, language, display_path, chunks, syntax)
        _add_duration(timing_spans, "parse_ms", started_at)
    except Exception as exc:  # pragma: no cover - parser dependent
        _add_duration(timing_spans, "parse_ms", started_at)
        if fail_fast:
            raise
        found.parse_failures += 1
        found.status = "error"
        found.diagnostics.append(
            _diagnostic(
                str(exc),
                stage="parse",
                code="boundary.parse_error",
                path=display_path,
                details={"exception": type(exc).__name__},
            )
        )

    file_id = compute_file_id(display_path)
    module = _module_name(display_path)
    for chunk in chunks or ():
        started_at = time.perf_counter()
        try:
            node = _node_record(chunk, display_path, file_id, module)
            _add_duration(timing_spans, "metadata_normalization_ms", started_at)
            found.nodes.append(node)
        except Exception as exc:  # pragma: no cover - defensive normalization
            _add_duration(timing_spans, "metadata_normalization_ms", started_at)
            if fail_fast:
                raise
            found.metadata_failures += 1
            found.status = "error"
            found.diagnostics.append(
                _diagnostic(
                    str(exc),
                    stage="metadata",
                    code="boundary.metadata_error",
                    path=display_path,
                    location=_span(chunk),
                    details={"exception": type(exc).__name__},
                )
            )
    return found


def _timings(include_timings: bool, spans: dict[str, float]) -> dict[str, float | None]:
    if not include_timings:
        return dict.fromkeys(TIMING_KEYS)
    return {key: round(max(0.0, spans.get(key, 0.0)), 3) for key in TIMING_KEYS}


def _add_duration(spans: dict[str, float], key: str, started_at: float) -> None:
    spans[key] = spans.get(key, 0.0) + (time.perf_counter() - started_at) * 1000


def _failure_buckets(diagnostics: list[dict[str, Any]]) -> dict[str, int]:
    buckets: dict[str, int] = {}
    for diagnostic in diagnostics:
        code = str(diagnostic.get("code") or "")
        if code:
            buckets[code] = buckets.get(code, 0) + 1
    return {key: buckets[key] for key in sorted(buckets)}


def _grammar_version(language: str | None) -> str | None:
    if not language:
        return None
    source = ""
    if language in REQUIRED_GRAMMARS:
        source = f"source={get_language_info(language).capabilities['grammar_source']}:"
    elif language == "baml":
        source = (
            "source=official:treesitter-chunker-baml-grammar@"
            f"{_distribution_version('treesitter-chunker-baml-grammar')}:"
        )
    elif language == "postgres":
        from chunker._internal.postgres.report import postgres_grammar_versions

        source = f"{postgres_grammar_versions()}:"
    return (
        f"tree-sitter-{language}:"
        f"{source}"
        f"pack={_distribution_version('tree-sitter-language-pack')}:"
        f"runtime={_distribution_version('tree-sitter')}"
    )


def _run_grammars(file_records: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the `run` field that names the grammars of PostgreSQL files."""
    if any(record["language"] == "postgres" for record in file_records):
        return {"grammars": {"postgres": _grammar_version("postgres")}}
    return {}


def _distribution_version(distribution: str) -> str | None:
    try:
        return version(distribution)
    except PackageNotFoundError:  # pragma: no cover - source tree without metadata
        return None


def _cache_dir_for(root: Path, cache_dir: str | Path | None) -> Path:
    if cache_dir is not None:
        return Path(cache_dir)
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:16]
    return Path.home() / ".cache" / "treesitter-chunker" / "boundary" / digest


def _incremental_cache_exclusion(
    root: Path,
    cache_root: Path,
    *,
    module_imports: Literal["full", "facts_only"] | None = None,
) -> Path | None:
    """Validate an in-tree cache for a marker run and return its resolved path."""
    if not root.is_dir():
        return None

    cache_path = cache_root.resolve()
    try:
        relative = cache_path.relative_to(root.resolve())
    except ValueError:
        return None

    if not relative.parts:
        msg = (
            f"Invalid incremental cache directory {cache_root}: it must differ "
            "from the source root."
        )
        raise IncrementalCachePlacementError(msg)
    if module_imports is not None and not any(
        part.startswith(".") for part in relative.parts
    ):
        msg = (
            f"Invalid incremental cache directory {cache_root} for "
            f"module_imports={module_imports!r}. Choose a cache directory outside "
            "the source root or under a dot-directory within it."
        )
        raise IncrementalCachePlacementError(msg)
    return cache_path


def _cache_key_payload(
    *,
    display_path: str,
    content_hash: str,
    language: str | None,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    semantic_resolvers: tuple[SemanticResolver, ...] | None = None,
    semantic_min_confidence: float = 0.0,
    call_resolution: CallResolution = "name",
    symlink: bool = False,
    include_dirs: tuple[str, ...] = (),
) -> dict[str, Any]:
    semantic_requested = semantic_resolvers is not None
    payload: dict[str, Any] = {
        "path": normalize_boundary_path(display_path),
        "content_hash": content_hash,
        "language": language,
        "grammar_version": _grammar_version(language),
        "runtime_version": _distribution_version("tree-sitter"),
        "tool_version": TOOL_VERSION,
        "schema_version": (
            BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION
            if semantic_requested
            else BOUNDARY_IR_SCHEMA_VERSION
        ),
        "resolution_mode": resolution_mode,
        "fail_fast": fail_fast,
        "include_retrieval_metadata": True,
        "semantic_schema_version": (
            BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION if semantic_requested else None
        ),
        "semantic_resolvers": (
            list(_semantic_resolver_fingerprints(semantic_resolvers))
            if semantic_requested
            else None
        ),
        "semantic_min_confidence": (
            semantic_min_confidence if semantic_requested else None
        ),
    }
    if language == "postgres":
        # Raise this when the same file gives other records. 1: named_only on edges.
        # 2: the message of grammar_missing says how to install the grammar.
        # 3: read more MERGE branches, quantified subqueries and comparisons.
        payload["postgres_record_version"] = 3
    if call_resolution != "name":
        payload["call_resolution"] = call_resolution
    if include_dirs:
        payload["include_dirs"] = list(include_dirs)
    if fact_version(language) is not None or call_resolution != "name":
        payload["call_resolution_version"] = fact_version(language)
        if symlink:
            # The scope facts record a symlinked file (E5-5).
            payload["call_resolution_symlink"] = True
    return payload


def _build_boundary_cache_key(payload: dict[str, Any]) -> str:
    if payload.get("semantic_schema_version") is None:
        return build_boundary_cache_key(payload)
    key_payload = _base_key_fields(payload)
    key_payload.update(
        {
            "semantic_min_confidence": payload.get("semantic_min_confidence"),
            "semantic_resolvers": payload.get("semantic_resolvers"),
            "semantic_schema_version": payload.get("semantic_schema_version"),
        }
    )
    encoded = json.dumps(
        key_payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return BOUNDARY_CACHE_KEY_PREFIX + hashlib.sha256(encoded).hexdigest()


def _validate_semantic_min_confidence(value: float) -> None:
    # Reject non-finite explicitly: `value < 0 or value > 1` lets NaN through
    # (all comparisons with NaN are False), and NaN has no canonical serialization.
    if not math.isfinite(value) or not (0.0 <= value <= 1.0):
        msg = "semantic_min_confidence must be a finite value in [0.0, 1.0]"
        raise ValueError(msg)


def _semantic_resolver_fingerprints(
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
) -> tuple[dict[str, Any], ...]:
    if semantic_resolvers is None:
        return ()
    fingerprints = []
    for resolver in semantic_resolvers:
        fingerprints.append(
            {
                "resolver_id": str(getattr(resolver, "resolver_id", "")),
                "resolver_version": str(getattr(resolver, "resolver_version", "")),
                "resolver_api_version": SEMANTIC_RESOLVER_API_VERSION,
                "supported_languages": sorted(
                    str(language)
                    for language in tuple(getattr(resolver, "supported_languages", ()))
                ),
            }
        )
    return tuple(
        sorted(
            fingerprints,
            key=lambda item: (item["resolver_id"], item["resolver_version"]),
        )
    )


def _ordered_semantic_resolvers(
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
) -> tuple[SemanticResolver, ...]:
    if semantic_resolvers is None:
        return ()
    return tuple(
        sorted(
            semantic_resolvers,
            key=lambda resolver: (
                str(getattr(resolver, "resolver_id", "")),
                str(getattr(resolver, "resolver_version", "")),
            ),
        )
    )


def _semantic_context(
    *,
    root: Path,
    language: str | None,
    resolution_mode: ResolutionMode,
    file_records: list[dict[str, Any]],
    node_records: list[dict[str, Any]],
    edge_records: list[dict[str, Any]],
    diagnostics: list[dict[str, Any]],
) -> SemanticResolverContext:
    return SemanticResolverContext(
        root=root,
        language=language,
        resolution_mode=resolution_mode,
        files=tuple(_stable_value(record) for record in file_records),
        nodes=tuple(_stable_value(record) for record in node_records),
        edges=tuple(_stable_value(record) for record in edge_records),
        diagnostics=tuple(_stable_value(record) for record in diagnostics),
    )


def _semantic_edge_record(edge: SemanticEdge) -> dict[str, Any]:
    target = edge.target_node_id or edge.reference
    edge_id = (
        "edge:"
        + _stable_hash(
            "semantic",
            edge.resolver_id,
            edge.source_node_id,
            target,
            edge.relationship_type,
            edge.reference,
        )[:16]
    )
    location = edge.location or {}
    return {
        "id": edge_id,
        "source": edge.source_node_id,
        "target": target,
        "type": edge.relationship_type,
        "resolution": edge.resolution,
        "reference": edge.reference,
        "candidates": list(edge.candidates),
        "location": {
            "byte_end": location.get("byte_end"),
            "byte_start": location.get("byte_start"),
            "end_line": location.get("end_line"),
            "start_line": location.get("start_line"),
        },
        "provenance": {
            "confidence": edge.confidence,
            "resolver": edge.resolver_id,
            "resolver_api_version": SEMANTIC_RESOLVER_API_VERSION,
            "resolver_version": edge.resolver_version,
            "source": "semantic",
        },
        "metadata": _stable_value(edge.metadata),
    }


def _merge_semantic_edges(
    *,
    root: Path,
    language: str | None,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
    semantic_min_confidence: float,
    file_records: list[dict[str, Any]],
    node_records: list[dict[str, Any]],
    edge_records: list[dict[str, Any]],
    diagnostics: list[dict[str, Any]],
    relationships_by_source: dict[str, list[str]],
) -> None:
    if semantic_resolvers is None:
        return
    context = _semantic_context(
        root=root,
        language=language,
        resolution_mode=resolution_mode,
        file_records=file_records,
        node_records=node_records,
        edge_records=edge_records,
        diagnostics=diagnostics,
    )
    semantic_by_key: dict[tuple[str, str, str, str, str], dict[str, Any]] = {}
    for resolver in _ordered_semantic_resolvers(semantic_resolvers):
        resolver_id = str(getattr(resolver, "resolver_id", ""))
        resolver_version = str(getattr(resolver, "resolver_version", ""))
        supported = tuple(
            str(item) for item in getattr(resolver, "supported_languages", ())
        )
        if language and supported and language not in supported:
            continue
        try:
            semantic_edges = resolver.enrich(context)
            for semantic_edge in semantic_edges:
                if semantic_edge.confidence < semantic_min_confidence:
                    continue
                edge = _semantic_edge_record(semantic_edge)
                key = (
                    resolver_id,
                    str(edge["source"]),
                    str(edge["target"]),
                    str(edge["type"]),
                    str(edge["reference"]),
                )
                existing = semantic_by_key.get(key)
                if (
                    existing is None
                    or edge["provenance"]["confidence"]
                    > existing["provenance"]["confidence"]
                ):
                    semantic_by_key[key] = edge
        except Exception as exc:
            if fail_fast:
                raise
            diagnostics.append(
                _diagnostic(
                    f"Semantic resolver {resolver_id} failed: {exc}",
                    stage="semantic",
                    code="boundary.semantic_resolver_error",
                    details={
                        "exception": type(exc).__name__,
                        "resolver": resolver_id,
                        "resolver_version": resolver_version,
                    },
                )
            )
    for edge in sorted(
        semantic_by_key.values(),
        key=lambda item: (
            item["source"],
            item["target"],
            item["type"],
            item["reference"],
            item["provenance"]["resolver"],
            item["id"],
        ),
    ):
        edge_records.append(edge)
        relationships_by_source.setdefault(str(edge["source"]), []).append(
            str(edge["id"])
        )


def _dependency_summary(
    symbol_facts: dict[str, Any],
    node_records: list[dict[str, Any]],
) -> dict[str, Any]:
    references: set[str] = set()
    for chunk_record in symbol_facts.get("chunk_records", []):
        for key in ("imports", "dependencies"):
            for value in chunk_record.get(key, []):
                if isinstance(value, dict):
                    references.update(str(item) for item in value.values() if item)
                elif value:
                    references.add(str(value))
    for call_fact in symbol_facts.get("call_facts", []):
        if isinstance(call_fact, dict) and isinstance(call_fact.get("reference"), str):
            references.add(call_fact["reference"])
    exports: set[str] = set()
    for node in node_records:
        for key in ("symbol", "qualified_name"):
            value = node.get(key)
            if value:
                exports.add(str(value))
    return {
        "exports": sorted(exports),
        "module": symbol_facts.get("module"),
        "references": sorted(references),
        "relationship_endpoints": [],
    }


def _extract_file_cache_record(
    file_path: Path,
    root: Path,
    detected_language: str | None,
    *,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    cache_key: str,
    key_payload: dict[str, Any],
    timing_spans: dict[str, float],
    call_resolution: CallResolution = "name",
    source: bytes | Exception | None = None,
) -> tuple[BoundaryCacheRecord, int, int]:
    display_path = normalize_boundary_path(_display_path(file_path, root))
    file_id = compute_file_id(display_path)
    found: _FileNodes | None = None

    def on_read(
        path: Path, name: str, chunks: list[CodeChunk], syntax: _MetadataSyntax
    ) -> None:
        nonlocal found
        found = _file_nodes(
            path,
            name,
            display_path,
            fail_fast=fail_fast,
            timing_spans=timing_spans,
            chunks=chunks,
            syntax=syntax,
        )

    if detected_language == "postgres":
        # As in extract_symbol_graph.
        symbol_facts = empty_symbol_facts(
            file_path, root, detected_language, call_resolution
        )
    else:
        symbol_facts = extract_symbol_facts_for_file(
            file_path,
            root,
            detected_language,
            fail_fast=fail_fast,
            call_resolution=call_resolution,
            _on_read=on_read,
        )
    if found is None:
        found = _file_nodes(
            file_path,
            detected_language,
            display_path,
            fail_fast=fail_fast,
            timing_spans=timing_spans,
            source=source,
        )
    node_records = found.nodes
    diagnostics = found.diagnostics
    parse_failures = found.parse_failures
    file_diagnostics = [str(item["id"]) for item in diagnostics]
    if found.status == "parsed":
        node_records.extend(
            _module_node_records(
                symbol_facts["call_owners"],
                symbol_facts["source_bytes"],
                display_path,
                detected_language,
                file_id,
            )
        )
    _dedupe_node_identities(node_records)
    file_record = {
        "id": file_id,
        "path": display_path,
        "language": detected_language,
        "content_hash": key_payload["content_hash"],
        "parser": f"tree-sitter-{detected_language}" if detected_language else None,
        "status": found.status,
        "diagnostics": sorted(dict.fromkeys(file_diagnostics)),
    }
    if detected_language == "postgres":
        started_at = time.perf_counter()
        symbol_facts["postgres_edges"], unread = _add_postgres_report(
            file_record,
            node_records,
            source,
            resolution_mode=resolution_mode,
            fail_fast=fail_fast,
        )
        _add_duration(timing_spans, "parse_ms", started_at)
        diagnostics.extend(unread)
    record = BoundaryCacheRecord(
        path=display_path,
        content_hash=str(key_payload["content_hash"]),
        cache_key=cache_key,
        key_payload=key_payload,
        file_record=file_record,
        node_records=node_records,
        symbol_facts=symbol_facts,
        diagnostics=diagnostics,
        dependency_summary=_dependency_summary(symbol_facts, node_records),
    )
    return record, parse_failures, found.metadata_failures


def _dedupe_node_identities(node_records: list[dict[str, Any]]) -> None:
    """Disambiguate Boundary nodes whose canonical id collides.

    Same-name overloads share a ``definition_id`` because ``qualified_route``
    cannot express the signature, so ``select_node_identity`` would give them the
    same Boundary node id and the id-keyed ``symbol_indexes`` would collapse them
    (dropping one). When several nodes carry the same ``id``, the first keeps it and
    the others get an ordinal (``#1``, ``#2``) in stable input order. Unlike the
    ``node_id``, it does not depend on a position.
    """
    seen: dict[str, int] = {}
    for node in node_records:
        node_id = str(node.get("id"))
        count = seen.get(node_id, 0)
        if count:
            # STABLE ORDINAL (#1, #2, ...) in input order -- NOT node_id, which
            # carries byte_start and would churn the overload's boundary id on any
            # upstream edit. Same-name overloads extract in a stable order, so the
            # ordinal keeps colliding-node ids position-INDEPENDENT.
            new_id = f"{node_id}#{count}"
            node["id"] = new_id
            identity = node.get("identity")
            if isinstance(identity, dict):
                identity["value"] = new_id
                identity["disambiguated_from"] = node_id
        seen[node_id] = count + 1


def _node_symbol_indexes(node_records: list[dict[str, Any]]) -> dict[str, str]:
    indexes = {str(node["id"]): str(node["id"]) for node in node_records}
    for node in node_records:
        node_id = str(node["id"])
        for key in (
            "definition_id",
            "node_id",
            "symbol_id",
            "qualified_name",
            "symbol",
        ):
            value = node.get(key)
            if value:
                # first-wins: do NOT let a later same-name overload
                # silently steal edges from the first. Edges are not matched to
                # overloads by signature.
                indexes.setdefault(str(value), node_id)
        module_name = _module_name(str(node.get("path") or ""))
        for key in ("qualified_name", "symbol"):
            value = node.get(key)
            if value:
                indexes.setdefault(f"{module_name}:{value}", node_id)
    return indexes


def _assemble_boundary_ir(
    *,
    root: Path,
    language: str | None,
    canonical: bool,
    created_at: str | None,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    include_timings: bool,
    file_records: list[dict[str, Any]],
    node_records: list[dict[str, Any]],
    symbol_facts: list[dict[str, Any]],
    files: list[Path],
    diagnostics: list[dict[str, Any]],
    parse_failures: int,
    metadata_failures: int,
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
    semantic_min_confidence: float,
    timing_spans: dict[str, float],
    total_started_at: float,
    sql: SqlSetting,
    include_dirs: tuple[str, ...],
    call_resolution: CallResolution = "name",
    exclude_dir: Path | None = None,
) -> dict[str, Any]:
    started_at = time.perf_counter()
    links, variants = module_layout(
        root, exclude_dir=exclude_dir, include_dirs=include_dirs
    )
    graph = assemble_symbol_graph(
        symbol_facts,
        total_files=len(file_records),
        no_source_error=(
            f"No source files found in {root}" if not file_records else None
        ),
        resolution_mode=resolution_mode,
        call_resolution=call_resolution,
        language_filter=language,
        directory_symlinks=links,
        variant_paths=variants,
        extensionless_paths=extensionless_siblings(
            root, files, exclude_dir=exclude_dir
        ),
        include_dirs=include_dirs,
    )
    _add_duration(timing_spans, "graph_assembly_ms", started_at)
    diagnostics.extend(
        _diagnostic(
            str(message),
            stage="graph",
            code="boundary.graph_error",
            details={"source": "extract_symbol_graph"},
        )
        for message in graph.get("errors", [])
    )
    parse_failures = sum(
        1
        for diagnostic in diagnostics
        if diagnostic.get("code") == "boundary.parse_error"
    )
    metadata_failures = sum(
        1
        for diagnostic in diagnostics
        if diagnostic.get("code") == "boundary.metadata_error"
    )
    _dedupe_node_identities(node_records)
    symbol_indexes = _node_symbol_indexes(node_records)
    nodes_by_id = {str(node["id"]): node for node in node_records}
    edge_records: list[dict[str, Any]] = []

    seen_edges: set[str] = set()
    relationships_by_source: dict[str, list[str]] = {}
    started_at = time.perf_counter()
    for relationship in graph.get("relationships", []):
        edge = _edge_record(relationship, symbol_indexes, nodes_by_id, resolution_mode)
        if edge is None:
            continue
        if edge["id"] in seen_edges:
            continue
        seen_edges.add(edge["id"])
        edge_records.append(edge)
        relationships_by_source.setdefault(str(edge["source"]), []).append(
            str(edge["id"])
        )
    _add_postgres_edges(
        [edge for facts in symbol_facts for edge in facts.get("postgres_edges", [])],
        edge_records,
        relationships_by_source,
    )
    _merge_semantic_edges(
        root=root,
        language=language,
        resolution_mode=resolution_mode,
        fail_fast=fail_fast,
        semantic_resolvers=semantic_resolvers,
        semantic_min_confidence=semantic_min_confidence,
        file_records=file_records,
        node_records=node_records,
        edge_records=edge_records,
        diagnostics=diagnostics,
        relationships_by_source=relationships_by_source,
    )
    _add_duration(timing_spans, "resolution_ms", started_at)
    for node in node_records:
        node["relationships"] = sorted(
            dict.fromkeys(relationships_by_source.get(str(node["id"]), []))
        )

    resolved_edges = sum(1 for edge in edge_records if edge["resolution"] == "resolved")
    ambiguous_edges = sum(
        1 for edge in edge_records if edge["resolution"] == "ambiguous"
    )
    unresolved_edges = sum(
        1 for edge in edge_records if edge["resolution"] == "unresolved"
    )
    graph_failures = len(graph.get("errors", []))
    semantic_requested = semantic_resolvers is not None
    run_options: dict[str, Any] = {
        "include_retrieval_metadata": True,
        "language": language,
        "resolution_mode": resolution_mode,
        "fail_fast": fail_fast,
        "include_timings": include_timings,
    }
    if call_resolution != "name":
        run_options["call_resolution"] = call_resolution
    if include_dirs:
        run_options["include_dirs"] = list(include_dirs)
    if semantic_requested:
        run_options["semantic_min_confidence"] = semantic_min_confidence
        run_options["semantic_resolvers"] = list(
            _semantic_resolver_fingerprints(semantic_resolvers)
        )
    ir: dict[str, Any] = {
        "schema_version": (
            BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION
            if semantic_requested
            else BOUNDARY_IR_SCHEMA_VERSION
        ),
        "source": {
            "kind": "file" if root.is_file() else "repository",
            "path": root.as_posix(),
        },
        "files": file_records,
        "nodes": node_records,
        "edges": edge_records,
        "diagnostics": diagnostics,
        "metrics": {
            "files_total": len(file_records),
            "files_processed": len(file_records),
            "files_parsed": sum(
                1 for item in file_records if item["status"] == "parsed"
            ),
            "files_skipped": sum(
                1 for item in file_records if item["status"] == "skipped"
            ),
            "files_failed": sum(
                1 for item in file_records if item["status"] == "error"
            ),
            "nodes_total": len(node_records),
            "edges_total": len(edge_records),
            "diagnostics_total": len(diagnostics),
            "resolved_edges": resolved_edges,
            "ambiguous_edges": ambiguous_edges,
            "unresolved_edges": unresolved_edges,
            "parse_failures": parse_failures,
            "metadata_failures": metadata_failures,
            "graph_failures": graph_failures,
            "serialization_failures": 0,
            "failure_buckets": _failure_buckets(diagnostics),
        },
        "run": {
            "tool": "treesitter-chunker",
            "tool_version": TOOL_VERSION,
            "root": root.as_posix(),
            "created_at": created_at,
            "canonical": canonical,
            "options": run_options,
            "timings": {},
            **_run_grammars(file_records),
            **({} if language else sql.run_field()),
        },
    }
    timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
    started_at = time.perf_counter()
    if canonical:
        try:
            ir["run"]["timings"] = _timings(include_timings, timing_spans)
            canonical_ir = canonicalize_boundary_ir(ir)
            _add_duration(timing_spans, "serialization_ms", started_at)
            timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
            # Only the timings are new, so there is no need to copy the whole IR again.
            timings = _timings(include_timings, timing_spans)
            canonical_ir["run"]["timings"] = dict(sorted(timings.items()))
            return canonical_ir
        except Exception:
            if fail_fast:
                raise
            ir["metrics"]["serialization_failures"] = 1
            diagnostic = _diagnostic(
                "Boundary IR serialization failed",
                stage="serialization",
                code="boundary.serialization_error",
                details={},
            )
            ir["diagnostics"].append(diagnostic)
            ir["metrics"]["diagnostics_total"] = len(ir["diagnostics"])
            ir["metrics"]["failure_buckets"] = _failure_buckets(ir["diagnostics"])
            ir["run"]["timings"] = _timings(include_timings, timing_spans)
            return ir
    _add_duration(timing_spans, "serialization_ms", started_at)
    timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
    ir["run"]["timings"] = _timings(include_timings, timing_spans)
    return ir


def extract_boundary_ir(
    path: str | Path,
    language: str | None = None,
    *,
    canonical: bool = True,
    created_at: str | None = None,
    resolution_mode: ResolutionMode = "strict",
    fail_fast: bool = False,
    include_timings: bool = False,
    incremental: bool = False,
    cache_dir: str | Path | None = None,
    force_rebuild: bool = False,
    semantic_resolvers: tuple[SemanticResolver, ...] | None = None,
    semantic_min_confidence: float = 0.0,
    call_resolution: CallResolution = "name",
    sql_dialect: Literal["postgres", "generic"] | None = None,
    include_dirs: Iterable[str] = (),
) -> dict[str, Any]:
    """Extract Boundary IR for a source file or repository.

    In every mode, qualified references require receiver evidence.
    Languages without a resolver keep the raw reference for ., :: and -> chains.
    Import statements are unresolved observations in every language. Bare-name
    matching is heuristic. The experimental structural and imports modes add
    lexical and import proofs for bare calls. See docs/call-resolution.md.

    ``sql_dialect`` says what dialect all ``.sql`` files have. With ``None``, the
    ``[sql]`` table of a ``.chunkerrc`` in ``path`` can say so. Neither has an effect if
    ``language`` is given. A wrong table raises ``ConfigurationError``.

    ``include_dirs`` opts into scanning directories named ``archive``, ``build``
    or ``dist`` below the selected root. Other names raise ``ValueError``, and a
    single string raises ``TypeError``.
    """
    if resolution_mode not in RESOLUTION_MODES:
        msg = f"Unsupported resolution_mode: {resolution_mode}"
        raise ValueError(msg)
    validate_call_resolution(call_resolution)
    include_dirs = normalize_include_dirs(include_dirs)
    _validate_semantic_min_confidence(semantic_min_confidence)
    semantic_resolvers = (
        None if semantic_resolvers is None else tuple(semantic_resolvers)
    )
    total_started_at = time.perf_counter()
    timing_spans: dict[str, float] = {}
    root = Path(path)
    sql = _sql_setting(root, sql_dialect)
    if incremental:
        return _extract_boundary_ir_incremental(
            root,
            language,
            canonical=canonical,
            created_at=created_at,
            resolution_mode=resolution_mode,
            fail_fast=fail_fast,
            include_timings=include_timings,
            cache_dir=cache_dir,
            force_rebuild=force_rebuild,
            semantic_resolvers=semantic_resolvers,
            semantic_min_confidence=semantic_min_confidence,
            timing_spans=timing_spans,
            total_started_at=total_started_at,
            call_resolution=call_resolution,
            sql=sql,
            include_dirs=include_dirs,
        )
    return _extract_boundary_ir_cold(
        root,
        language,
        canonical=canonical,
        created_at=created_at,
        resolution_mode=resolution_mode,
        fail_fast=fail_fast,
        include_timings=include_timings,
        semantic_resolvers=semantic_resolvers,
        semantic_min_confidence=semantic_min_confidence,
        timing_spans=timing_spans,
        total_started_at=total_started_at,
        call_resolution=call_resolution,
        sql=sql,
        include_dirs=include_dirs,
    )


def _extract_boundary_ir_cold(
    root: Path,
    language: str | None,
    *,
    canonical: bool,
    created_at: str | None,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    include_timings: bool,
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
    semantic_min_confidence: float,
    timing_spans: dict[str, float],
    total_started_at: float,
    call_resolution: CallResolution,
    sql: SqlSetting,
    include_dirs: tuple[str, ...],
    exclude_dir: Path | None = None,
) -> dict[str, Any]:
    started_at = time.perf_counter()
    files = collect_source_files(
        root, language, exclude_dir=exclude_dir, include_dirs=include_dirs
    )
    _add_duration(timing_spans, "parse_ms", started_at)
    started_at = time.perf_counter()
    graph: dict[str, Any] = {}
    source_bytes: dict[Path, int] = {}
    languages = [_detect_language(path, language, root, sql) for path in files]
    # What the graph extraction read, so that no file is read and parsed again.
    found_nodes: dict[Path, _FileNodes] = {}
    nodes_seconds = 0.0

    def on_read(
        path: Path, name: str, chunks: list[CodeChunk], syntax: _MetadataSyntax
    ) -> None:
        nonlocal nodes_seconds
        read_at = time.perf_counter()
        found_nodes[path] = _file_nodes(
            path,
            name,
            normalize_boundary_path(_display_path(path, root)),
            fail_fast=fail_fast,
            timing_spans=timing_spans,
            chunks=chunks,
            syntax=syntax,
        )
        nodes_seconds += time.perf_counter() - read_at

    # The graph has nothing about PostgreSQL files, but would open them.
    if not files or any(name != "postgres" for name in languages):
        graph = extract_symbol_graph(
            root,
            language,
            resolution_mode=resolution_mode,
            fail_fast=fail_fast,
            call_resolution=call_resolution,
            exclude_dir=exclude_dir,
            _boundary_sql=sql,
            _include_dirs=include_dirs,
            _source_bytes=source_bytes,
            _on_read=on_read,
        )
    _add_duration(timing_spans, "graph_assembly_ms", started_at + nodes_seconds)
    file_records: list[dict[str, Any]] = []
    node_records: list[dict[str, Any]] = []
    edge_records: list[dict[str, Any]] = []
    diagnostics = [
        _diagnostic(
            str(message),
            stage="graph",
            code="boundary.graph_error",
            details={"source": "extract_symbol_graph"},
        )
        for message in graph.get("errors", [])
    ]
    postgres_edges: list[dict[str, Any]] = []
    symbol_indexes: dict[str, str] = {}
    parse_failures = 0
    metadata_failures = 0
    serialization_failures = 0

    for file_path, detected_language in zip(files, languages, strict=True):
        # BUG-4: normalize on the cold path too, so cold and incremental funnel
        # every path through the same total normalization before any ID.
        display_path = normalize_boundary_path(_display_path(file_path, root))
        file_id = compute_file_id(display_path)
        source: bytes | Exception | None = None
        if detected_language == "postgres":
            source = _read_postgres(file_path)
        found = found_nodes.pop(file_path, None) or _file_nodes(
            file_path,
            detected_language,
            display_path,
            fail_fast=fail_fast,
            timing_spans=timing_spans,
            source=source,
        )
        parse_failures += found.parse_failures
        metadata_failures += found.metadata_failures
        diagnostics.extend(found.diagnostics)
        first_node = len(node_records)
        node_records.extend(found.nodes)
        content_hash = (
            found.content_hash or _content_hash(file_path.read_bytes())
            if source is None
            else _postgres_identity(source)[0]
        )

        if found.status == "parsed" and file_path in source_bytes:
            node_records.extend(
                _module_node_records(
                    graph.get("symbol_lookup", {}),
                    source_bytes[file_path],
                    display_path,
                    detected_language,
                    file_id,
                )
            )
        file_records.append(
            {
                "id": file_id,
                "path": display_path,
                "language": detected_language,
                "content_hash": content_hash,
                "parser": (
                    f"tree-sitter-{detected_language}" if detected_language else None
                ),
                "status": found.status,
                "diagnostics": sorted(
                    dict.fromkeys(str(item["id"]) for item in found.diagnostics)
                ),
            }
        )
        if detected_language == "postgres":
            started_at = time.perf_counter()
            file_nodes = node_records[first_node:]
            # An id holds the path, so no node of another file can have the same.
            _dedupe_node_identities(file_nodes)
            edges, unread = _add_postgres_report(
                file_records[-1],
                file_nodes,
                source,
                resolution_mode=resolution_mode,
                fail_fast=fail_fast,
            )
            _add_duration(timing_spans, "parse_ms", started_at)
            postgres_edges.extend(edges)
            diagnostics.extend(unread)
            parse_failures += sum(
                item["code"] == "boundary.parse_error" for item in unread
            )

    # Disambiguate colliding node ids + rebuild the symbol index from the
    # deduped records BEFORE edge resolution, so no chunk is dropped and
    # edges resolve to real nodes (IDENTITY panel: cold path skipped this).
    _dedupe_node_identities(node_records)
    symbol_indexes = _node_symbol_indexes(node_records)
    nodes_by_id = {str(node["id"]): node for node in node_records}

    seen_edges: set[str] = set()
    relationships_by_source: dict[str, list[str]] = {}
    started_at = time.perf_counter()
    for relationship in graph.get("relationships", []):
        edge = _edge_record(relationship, symbol_indexes, nodes_by_id, resolution_mode)
        if edge is None:
            continue
        if edge["id"] in seen_edges:
            continue
        seen_edges.add(edge["id"])
        edge_records.append(edge)
        relationships_by_source.setdefault(str(edge["source"]), []).append(
            str(edge["id"])
        )
    _add_postgres_edges(postgres_edges, edge_records, relationships_by_source)
    _merge_semantic_edges(
        root=root,
        language=language,
        resolution_mode=resolution_mode,
        fail_fast=fail_fast,
        semantic_resolvers=semantic_resolvers,
        semantic_min_confidence=semantic_min_confidence,
        file_records=file_records,
        node_records=node_records,
        edge_records=edge_records,
        diagnostics=diagnostics,
        relationships_by_source=relationships_by_source,
    )
    _add_duration(timing_spans, "resolution_ms", started_at)

    for node in node_records:
        node["relationships"] = sorted(
            dict.fromkeys(relationships_by_source.get(str(node["id"]), []))
        )

    resolved_edges = sum(1 for edge in edge_records if edge["resolution"] == "resolved")
    ambiguous_edges = sum(
        1 for edge in edge_records if edge["resolution"] == "ambiguous"
    )
    unresolved_edges = sum(
        1 for edge in edge_records if edge["resolution"] == "unresolved"
    )
    graph_failures = len(graph.get("errors", []))
    failure_buckets = _failure_buckets(diagnostics)
    semantic_requested = semantic_resolvers is not None
    run_options: dict[str, Any] = {
        "include_retrieval_metadata": True,
        "language": language,
        "resolution_mode": resolution_mode,
        "fail_fast": fail_fast,
        "include_timings": include_timings,
    }
    if call_resolution != "name":
        run_options["call_resolution"] = call_resolution
    if include_dirs:
        run_options["include_dirs"] = list(include_dirs)
    if semantic_requested:
        run_options["semantic_min_confidence"] = semantic_min_confidence
        run_options["semantic_resolvers"] = list(
            _semantic_resolver_fingerprints(semantic_resolvers)
        )
    ir: dict[str, Any] = {
        "schema_version": (
            BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION
            if semantic_requested
            else BOUNDARY_IR_SCHEMA_VERSION
        ),
        "source": {
            "kind": "file" if root.is_file() else "repository",
            "path": root.as_posix(),
        },
        "files": file_records,
        "nodes": node_records,
        "edges": edge_records,
        "diagnostics": diagnostics,
        "metrics": {
            "files_total": len(file_records),
            "files_processed": len(file_records),
            "files_parsed": sum(
                1 for item in file_records if item["status"] == "parsed"
            ),
            "files_skipped": sum(
                1 for item in file_records if item["status"] == "skipped"
            ),
            "files_failed": sum(
                1 for item in file_records if item["status"] == "error"
            ),
            "nodes_total": len(node_records),
            "edges_total": len(edge_records),
            "diagnostics_total": len(diagnostics),
            "resolved_edges": resolved_edges,
            "ambiguous_edges": ambiguous_edges,
            "unresolved_edges": unresolved_edges,
            "parse_failures": parse_failures,
            "metadata_failures": metadata_failures,
            "graph_failures": graph_failures,
            "serialization_failures": serialization_failures,
            "failure_buckets": failure_buckets,
        },
        "run": {
            "tool": "treesitter-chunker",
            "tool_version": TOOL_VERSION,
            "root": root.as_posix(),
            "created_at": created_at,
            "canonical": canonical,
            "options": run_options,
            "timings": {},
            **_run_grammars(file_records),
            **({} if language else sql.run_field()),
        },
    }
    timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
    started_at = time.perf_counter()
    if canonical:
        try:
            ir["run"]["timings"] = _timings(include_timings, timing_spans)
            canonical_ir = canonicalize_boundary_ir(ir)
            _add_duration(timing_spans, "serialization_ms", started_at)
            timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
            # Only the timings are new, so there is no need to copy the whole IR again.
            timings = _timings(include_timings, timing_spans)
            canonical_ir["run"]["timings"] = dict(sorted(timings.items()))
            return canonical_ir
        except Exception:
            if fail_fast:
                raise
            serialization_failures += 1
            ir["metrics"]["serialization_failures"] = serialization_failures
            diagnostic = _diagnostic(
                "Boundary IR serialization failed",
                stage="serialization",
                code="boundary.serialization_error",
                details={},
            )
            ir["diagnostics"].append(diagnostic)
            ir["metrics"]["diagnostics_total"] = len(ir["diagnostics"])
            ir["metrics"]["failure_buckets"] = _failure_buckets(ir["diagnostics"])
            ir["run"]["timings"] = _timings(include_timings, timing_spans)
            return ir
    _add_duration(timing_spans, "serialization_ms", started_at)
    timing_spans["total_ms"] = (time.perf_counter() - total_started_at) * 1000
    ir["run"]["timings"] = _timings(include_timings, timing_spans)
    return ir


def _reader_failed(record: BoundaryCacheRecord) -> bool:
    """Say whether an error hid what a PostgreSQL file uses. It may not come again."""
    return any(
        (diagnostic.get("details") or {}).get("reason") == "reader_failed"
        for diagnostic in record.diagnostics
    )


def _extract_boundary_ir_incremental(
    root: Path,
    language: str | None,
    *,
    canonical: bool,
    created_at: str | None,
    resolution_mode: ResolutionMode,
    fail_fast: bool,
    include_timings: bool,
    cache_dir: str | Path | None,
    force_rebuild: bool,
    semantic_resolvers: tuple[SemanticResolver, ...] | None,
    semantic_min_confidence: float,
    timing_spans: dict[str, float],
    total_started_at: float,
    sql: SqlSetting,
    include_dirs: tuple[str, ...],
    call_resolution: CallResolution = "name",
) -> dict[str, Any]:
    cache_root = _cache_dir_for(root, cache_dir)
    exclude_dir = _incremental_cache_exclusion(root, cache_root)
    started_at = time.perf_counter()
    files = collect_source_files(
        root, language, exclude_dir=exclude_dir, include_dirs=include_dirs
    )
    _add_duration(timing_spans, "parse_ms", started_at)
    index = load_cache_index(cache_root)
    current_payloads: dict[str, dict[str, Any]] = {}
    current_keys: dict[str, str] = {}
    current_hashes: dict[str, str] = {}
    languages: dict[str, str | None] = {}
    invalid_paths: set[str] = set()
    cached_records: dict[str, BoundaryCacheRecord] = {}
    recomputed: dict[str, BoundaryCacheRecord] = {}

    # Of two files with one path, as `a/b` and `a\b` have, only the last one counts. To
    # look at both would let each run replace the record of the run before. But the
    # language is found for both, so that a wrong `[sql]` table is always an error.
    path_by_display: dict[str, Path] = {}
    for file_path in files:
        display_path = normalize_boundary_path(_display_path(file_path, root))
        path_by_display[display_path] = file_path
        languages[display_path] = _detect_language(file_path, language, root, sql)
    for display_path, file_path in path_by_display.items():
        detected_language = languages[display_path]
        source: bytes | Exception | None = None
        if detected_language == "postgres":
            source = _read_postgres(file_path)
            content_hash, physical_rows = _postgres_identity(source)
        else:
            content_hash, physical_rows = _cache_source_identity(
                file_path, detected_language
            )
        try:
            payload = _cache_key_payload(
                display_path=display_path,
                content_hash=content_hash,
                language=detected_language,
                resolution_mode=resolution_mode,
                fail_fast=fail_fast,
                semantic_resolvers=semantic_resolvers,
                semantic_min_confidence=semantic_min_confidence,
                call_resolution=call_resolution,
                symlink=_collected_through_symlink(file_path, root),
                include_dirs=include_dirs,
            )
        except ParserInitError:
            if fail_fast:
                raise
            return _extract_boundary_ir_cold(
                root,
                language,
                canonical=canonical,
                created_at=created_at,
                resolution_mode=resolution_mode,
                fail_fast=False,
                include_timings=include_timings,
                semantic_resolvers=semantic_resolvers,
                semantic_min_confidence=semantic_min_confidence,
                timing_spans={},
                total_started_at=time.perf_counter(),
                call_resolution=call_resolution,
                exclude_dir=exclude_dir,
                sql=sql,
                include_dirs=include_dirs,
            )
        if physical_rows:
            payload["physical_row_version"] = 1
        cache_key = _build_boundary_cache_key(payload)
        current_payloads[display_path] = payload
        current_keys[display_path] = cache_key
        current_hashes[display_path] = content_hash
        previous_key = index.records.get(display_path)
        if previous_key == cache_key and not force_rebuild:
            record = load_cache_record(cache_root, cache_key)
            if (
                record is None
                or record.file_record.get("status") == "error"
                or _reader_failed(record)
                or record.key_payload != payload
                or record.path != display_path
                or record.content_hash != content_hash
            ):
                # A damaged on-mode record is a safe miss (#682, plan 4.4).
                invalid_paths.add(display_path)
            else:
                cached_records[display_path] = record
        else:
            invalid_paths.add(display_path)
        if source is not None and display_path in cached_records:
            # The key covers all that this record depends on, so no other file and no
            # damaged index can make it out of date.
            index.content_hashes[display_path] = content_hash
        elif source is not None:
            # Now, so that the bytes of only one file are kept.
            recomputed[display_path], _, _ = _extract_file_cache_record(
                file_path,
                root,
                detected_language,
                resolution_mode=resolution_mode,
                fail_fast=fail_fast,
                cache_key=cache_key,
                key_payload=payload,
                timing_spans=timing_spans,
                call_resolution=call_resolution,
                source=source,
            )

    changed_paths, deleted_paths = detect_changed_paths(
        current_hashes,
        index,
        invalid_paths=invalid_paths,
        force_rebuild=force_rebuild,
    )
    for deleted_path in deleted_paths:
        old_key = index.records.pop(deleted_path, None)
        index.content_hashes.pop(deleted_path, None)
        if old_key:
            prune_cache_record(cache_root, old_key)

    current_summaries: dict[str, dict[str, Any]] = {}
    parse_failures = 0
    metadata_failures = 0
    for display_path in changed_paths:
        file_path = path_by_display.get(display_path)
        if file_path is None or display_path in recomputed:
            continue
        record, parse_count, metadata_count = _extract_file_cache_record(
            file_path,
            root,
            languages[display_path],
            resolution_mode=resolution_mode,
            fail_fast=fail_fast,
            cache_key=current_keys[display_path],
            key_payload=current_payloads[display_path],
            timing_spans=timing_spans,
            call_resolution=call_resolution,
        )
        recomputed[display_path] = record
        current_summaries[display_path] = record.dependency_summary
        parse_failures += parse_count
        metadata_failures += metadata_count

    impact_records = {**cached_records, **recomputed}
    impacted_paths = compute_impacted_paths(
        changed_paths,
        deleted_paths,
        impact_records,
        current_summaries=current_summaries,
    )
    for display_path in impacted_paths:
        if display_path in recomputed or languages.get(display_path) == "postgres":
            continue
        file_path = path_by_display.get(display_path)
        if file_path is None:
            continue
        record, parse_count, metadata_count = _extract_file_cache_record(
            file_path,
            root,
            languages[display_path],
            resolution_mode=resolution_mode,
            fail_fast=fail_fast,
            cache_key=current_keys[display_path],
            key_payload=current_payloads[display_path],
            timing_spans=timing_spans,
            call_resolution=call_resolution,
        )
        recomputed[display_path] = record
        parse_failures += parse_count
        metadata_failures += metadata_count

    records: list[BoundaryCacheRecord] = []
    # The dict retains collection's native path-component order for assembly.
    for display_path, file_path in path_by_display.items():
        record = recomputed.get(display_path) or cached_records.get(display_path)
        if record is None:
            record, parse_count, metadata_count = _extract_file_cache_record(
                file_path,
                root,
                languages[display_path],
                resolution_mode=resolution_mode,
                fail_fast=fail_fast,
                cache_key=current_keys[display_path],
                key_payload=current_payloads[display_path],
                timing_spans=timing_spans,
                call_resolution=call_resolution,
            )
            recomputed[display_path] = record
            parse_failures += parse_count
            metadata_failures += metadata_count
        records.append(record)

    for display_path, record in recomputed.items():
        save_cache_record(cache_root, record)
        index.records[display_path] = record.cache_key
        index.content_hashes[display_path] = record.content_hash
    save_cache_index(cache_root, index)

    return _assemble_boundary_ir(
        root=root,
        language=language,
        canonical=canonical,
        created_at=created_at,
        resolution_mode=resolution_mode,
        fail_fast=fail_fast,
        include_timings=include_timings,
        file_records=[record.file_record for record in records],
        node_records=[node for record in records for node in record.node_records],
        symbol_facts=[record.symbol_facts for record in records],
        files=files,
        diagnostics=[
            diagnostic for record in records for diagnostic in record.diagnostics
        ],
        parse_failures=parse_failures,
        metadata_failures=metadata_failures,
        semantic_resolvers=semantic_resolvers,
        semantic_min_confidence=semantic_min_confidence,
        timing_spans=timing_spans,
        total_started_at=total_started_at,
        call_resolution=call_resolution,
        exclude_dir=exclude_dir,
        sql=sql,
        include_dirs=include_dirs,
    )
