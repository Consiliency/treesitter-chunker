"""Core chunking functions used by multiple modules."""

from __future__ import annotations

import codecs
import hashlib
import os
import re
import stat
from array import array
from bisect import bisect_left
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from ._internal.chunk_parse import parse_chunk_source
from ._internal.file_utils import FileMetadata
from .languages import language_config_registry

__all__ = [
    "chunk_file",
    "chunk_text",
]

# Imported lazily below to avoid circular import with multi_language
from .exceptions import NonRegularFileError
from .metadata import MetadataExtractorFactory
from .parser import get_parser
from .types import (
    CodeChunk,
    compute_definition_id,
    compute_file_id,
    compute_node_id,
    compute_symbol_id,
)

if TYPE_CHECKING:
    import mmap

    from tree_sitter import Node

# Languages whose source treats a lone CR as a line terminator everywhere, so
# parsing a CR->LF copy has the same meaning as the raw file. Python's lexical
# rules accept LF, CRLF and lone CR as physical line endings.
_LONE_CR_LINE_ENDING_LANGUAGES = frozenset({"python"})
_LONE_CR = re.compile(rb"\r(?!\n)")
_LINE_ENDING_PATTERN = rb"\r\n|\r|\n"


def _lone_cr_parse_copy(source: bytes | mmap.mmap, language: str) -> bytes | None:
    """Return a CR->LF parse copy of raw ``source``, or ``None`` to parse it as is.

    Tree-sitter counts rows by LF only, and the Python grammar does not treat
    a lone CR as a newline, so CR-only Python source parsed with errors and
    every chunk reported line 1 (treesitter-chunker#471). For Python source
    containing a lone CR (one not followed by LF), the copy replaces each lone
    CR with LF. The replacement is one byte for one byte, so the map from
    parse offsets to raw offsets is the identity: byte spans, and content
    sliced from the raw ``source``, still refer to the physical bytes, while
    rows advance once per LF, CRLF or lone CR line ending. LF and CRLF source,
    and source in every other language, is parsed unchanged (``None``).
    """
    if (
        language not in _LONE_CR_LINE_ENDING_LANGUAGES
        or _LONE_CR.search(source) is None
    ):
        return None
    parse_copy = _LONE_CR.sub(b"\n", source)
    if len(parse_copy) != len(source):  # pragma: no cover - invariant
        raise AssertionError("CR->LF parse copy must keep every byte offset")
    return parse_copy


def _line_ending_offsets(source: bytes | mmap.mmap) -> array[int]:
    """Index the final byte of each complete physical terminator."""
    return array("Q", (m.end() - 1 for m in re.finditer(_LINE_ENDING_PATTERN, source)))


def _chunk_line_offsets(source: bytes | mmap.mmap, language: str) -> Sequence[int]:
    if language != "python" and _LONE_CR.search(source):
        return _line_ending_offsets(source)
    return ()


def _physical_row(offsets: Sequence[int], cursor: int) -> int:
    return 1 + bisect_left(offsets, cursor)


def _extract_definition_name(
    node: Node, source: bytes, language: str | None = None
) -> str | None:
    """Extract the definition name from an AST node.

    Tries common field names used across languages:
    - "name" (most common: Python, JS, TS, Go, Rust, etc.)
    - "identifier" (some grammars)
    - "declarator" then "name" (C/C++ style)

    Returns None if no name can be extracted (anonymous definition).
    """
    config = language_config_registry.get(language) if language else None
    if config:
        resolved = config.get_definition_name(node, source)
        if resolved:
            return resolved
    # Zig wraps function prototypes and variable declarations in Decl.
    if node.type == "Decl" and node.named_children:
        declaration = node.named_children[0]
        zig_name = declaration.child_by_field_name(
            "function"
        ) or declaration.child_by_field_name("variable_type_function")
        if zig_name is not None:
            return source[zig_name.start_byte : zig_name.end_byte].decode("utf-8")
    # Try direct "name" field first (most common)
    name_node = getattr(node, "child_by_field_name", lambda _: None)("name")
    if name_node is not None:
        return source[name_node.start_byte : name_node.end_byte].decode(
            "utf-8",
            errors="ignore",
        )

    # Try "identifier" field (some grammars)
    id_node = getattr(node, "child_by_field_name", lambda _: None)("identifier")
    if id_node is not None:
        return source[id_node.start_byte : id_node.end_byte].decode(
            "utf-8",
            errors="ignore",
        )

    # Try declarator pattern (C/C++ style: type declarator { name })
    declarator = getattr(node, "child_by_field_name", lambda _: None)("declarator")
    if declarator is not None:
        decl_name = getattr(declarator, "child_by_field_name", lambda _: None)("name")
        if decl_name is not None:
            return source[decl_name.start_byte : decl_name.end_byte].decode(
                "utf-8",
                errors="ignore",
            )
        # Some declarators ARE the name directly (identifier type)
        if getattr(declarator, "type", "") == "identifier":
            return source[declarator.start_byte : declarator.end_byte].decode(
                "utf-8",
                errors="ignore",
            )

    # C/C++ member and out-of-line definitions. The grammar buries the name
    # under a function_declarator (for methods) or names a data member with a
    # field_identifier directly, neither of which is exposed as a "name" field.
    cpp_name = _extract_c_member_name(node, source)
    if cpp_name is not None:
        return cpp_name

    return None


def _extract_c_member_name(node: Node, source: bytes) -> str | None:
    """Extract a name from C++ member and out-of-line definition nodes.

    Handles the C++ declarator shapes the generic ``name``/``identifier`` field
    lookups miss:
    - ``field_identifier`` (in-class data members, e.g. ``int total;``, and
      in-class method declarations whose name sits under a function_declarator)
    - ``pointer_declarator`` / ``reference_declarator`` wrapping a
      ``field_identifier`` (pointer/reference data members)
    - ``qualified_identifier`` under a ``function_declarator`` (out-of-line
      ``Class::method``), where the last ``identifier`` segment is the name.

    Deliberately does NOT resolve a bare ``identifier`` under a
    ``function_declarator`` (a C-style free function): the base lookups leave
    those anonymous, and naming them would rewrite C qualified routes and
    definition_ids. Returns the unqualified name, or ``None`` if none applies.
    """
    for child in getattr(node, "children", []) or []:
        child_type = getattr(child, "type", "")
        if child_type == "field_identifier":
            return source[child.start_byte : child.end_byte].decode(
                "utf-8",
                errors="ignore",
            )
        # Pointer/reference data members wrap the field_identifier in a
        # (possibly nested) pointer_declarator / reference_declarator.
        if child_type in {"pointer_declarator", "reference_declarator"}:
            name = _extract_c_member_name(child, source)
            if name is not None:
                return name
        if child_type == "function_declarator":
            for sub in getattr(child, "children", []) or []:
                sub_type = getattr(sub, "type", "")
                if sub_type == "field_identifier":
                    return source[sub.start_byte : sub.end_byte].decode(
                        "utf-8",
                        errors="ignore",
                    )
                if sub_type == "qualified_identifier":
                    return _last_qualified_segment(sub, source)
                # NOTE: deliberately do NOT resolve a plain `identifier` here.
                # That shape is a C-style free function (`int add(){}`) which
                # the base name lookups intentionally leave anonymous; resolving
                # it would rewrite C qualified routes and definition_ids and
                # break C's pinned IR. C++ in-class methods use `field_identifier`
                # and out-of-line methods use `qualified_identifier` (handled
                # above), so dropping this case loses nothing for C++. C++ free
                # functions stay anonymous too, matching the C convention.
    return None


def _last_qualified_segment(node: Node, source: bytes) -> str | None:
    """Return the final unqualified identifier of a C++ qualified_identifier."""
    current = node
    # qualified_identifier nests (a::b::c -> a :: (b :: c)); descend to the leaf.
    while True:
        nested = None
        leaf = None
        for child in getattr(current, "children", []) or []:
            child_type = getattr(child, "type", "")
            if child_type == "qualified_identifier":
                nested = child
            elif child_type == "identifier":
                leaf = child
        if nested is not None:
            current = nested
            continue
        if leaf is not None:
            return source[leaf.start_byte : leaf.end_byte].decode(
                "utf-8",
                errors="ignore",
            )
        return None


def _parse_route_segment(segment: str) -> tuple[str, str]:
    """Split a qualified route segment into node type and name."""
    if ":" not in segment:
        return segment, segment
    node_type, name = segment.split(":", 1)
    return node_type, name


def _lua_expression_lineage(
    parent: CodeChunk | None, qualified_name: str
) -> tuple[str, str | None, list[str], list[str]]:
    """Keep Lua expression links and routes from before declarations were chunked."""
    kind = "function_definition"
    if parent is None:
        return "", None, [kind], [qualified_name]
    return (
        kind,
        parent.node_id,
        [*parent.parent_route, kind],
        [*parent.qualified_route, qualified_name],
    )


def _normalize_kind(node_type: str) -> str:
    """Normalize language-specific node types to retrieval-friendly kinds."""
    lowered = (node_type or "").lower()

    if "constructor" in lowered:
        return "constructor"
    if "method" in lowered:
        return "method"
    if any(token in lowered for token in {"function", "func", "procedure"}):
        return "function"
    if "class" in lowered:
        return "class"
    if "interface" in lowered:
        return "interface"
    if "trait" in lowered:
        return "trait"
    if "enum" in lowered:
        return "enum"
    if "struct" in lowered:
        return "struct"
    if any(token in lowered for token in {"module", "namespace", "package"}):
        return "module"
    if "type" in lowered:
        return "type"
    return node_type


def _route_symbol_name(segment: str) -> str | None:
    """Extract a readable symbol name from a route segment."""
    _node_type, name = _parse_route_segment(segment)
    if not name or name.startswith("anon@"):
        return None
    return name


def _format_signature_text(signature: object) -> str | None:
    """Format signature metadata into a normalized string."""
    if signature is None:
        return None
    if isinstance(signature, str):
        return signature
    if not isinstance(signature, dict):
        return str(signature)

    name = signature.get("name")
    params = []
    for param in signature.get("parameters", []):
        if isinstance(param, dict):
            param_text = param.get("name", "?")
            if param.get("type"):
                param_text += f": {param['type']}"
            if param.get("default") is not None:
                param_text += f" = {param['default']}"
        else:
            param_text = str(param)
        params.append(param_text)

    signature_text = f"({', '.join(params)})"
    if name:
        signature_text = f"{name}{signature_text}"
    if signature.get("return_type"):
        signature_text += f" -> {signature['return_type']}"
    return signature_text


def _normalize_text_list(value: object, *, sort: bool = True) -> list[str]:
    """Normalize metadata values into a stable string list.

    ``sort=True`` (default) returns a sorted, de-duplicated list for genuinely
    order-insensitive (set-semantic) fields such as exports/dependencies.
    ``sort=False`` preserves source order (still de-duplicating, order-stably)
    for order-significant fields such as imports -- canon S4 forbids reordering
    an order-significant list, and BUG-1b established imports as order-significant
    (side-effecting import order can matter). Never sort to mask nondeterminism.
    """
    if value is None:
        return []
    if isinstance(value, str):
        values = [value]
    elif isinstance(value, (list, tuple, set)):
        values = [str(item) for item in value if item is not None]
    else:
        values = [str(value)]
    deduped = dict.fromkeys(item.strip() for item in values if item and item.strip())
    return sorted(deduped) if sort else list(deduped)


def _build_semantic_text(
    chunk: CodeChunk, retrieval_metadata: dict[str, object]
) -> str:
    """Build retrieval-oriented semantic text for a chunk."""
    lines = [
        f"language: {chunk.language}",
        f"file: {chunk.file_path or '<memory>'}",
        f"kind: {retrieval_metadata['kind']}",
    ]

    for key in (
        "symbol",
        "qualified_name",
        "parent_symbol",
        "semantic_path",
        "signature_text",
    ):
        value = retrieval_metadata.get(key)
        if value:
            label = key.replace("_", " ")
            lines.append(f"{label}: {value}")

    for key in ("imports", "exports", "dependencies"):
        # imports are order-significant (preserve source order); exports and
        # dependencies are set-semantic (sort). See _normalize_text_list / BUG-1b.
        values = _normalize_text_list(
            retrieval_metadata.get(key), sort=(key != "imports")
        )
        if values:
            lines.append(f"{key}: {', '.join(values)}")

    docstring = chunk.metadata.get("docstring") if chunk.metadata else None
    if docstring:
        lines.append(f"docstring: {docstring}")

    if chunk.content:
        lines.append("content:")
        lines.append(chunk.content)

    return "\n".join(lines)


def _build_retrieval_metadata(chunk: CodeChunk) -> dict[str, object]:
    """Derive language-agnostic retrieval metadata from a chunk."""
    metadata = chunk.metadata or {}
    route_symbols = [
        name
        for name in (_route_symbol_name(segment) for segment in chunk.qualified_route)
        if name
    ]
    signature = metadata.get("signature")
    symbol = None
    if isinstance(signature, dict):
        symbol = signature.get("name")
    elif isinstance(metadata.get("symbol"), str):
        symbol = metadata.get("symbol")
    if not symbol and route_symbols:
        symbol = route_symbols[-1]
    if not symbol and chunk.parent_context:
        symbol = chunk.parent_context.split(".")[-1]
    symbol = str(symbol) if symbol else None

    parent_symbol = route_symbols[-2] if len(route_symbols) > 1 else None
    kind = _normalize_kind(chunk.node_type)
    parent_node_types = [
        _parse_route_segment(segment)[0] for segment in chunk.qualified_route[:-1]
    ]
    if kind == "function" and any(
        _normalize_kind(node_type) in {"class", "struct", "interface", "trait"}
        for node_type in parent_node_types
    ):
        kind = "method"
    qualified_name = ".".join(route_symbols) if route_symbols else symbol
    semantic_path = chunk.file_path or "<memory>"
    if qualified_name:
        semantic_path = f"{semantic_path}::{qualified_name}"

    retrieval_metadata: dict[str, object] = {
        "kind": kind,
        "symbol": symbol,
        "qualified_name": qualified_name,
        "parent_symbol": parent_symbol,
        "semantic_path": semantic_path,
        "signature_text": _format_signature_text(signature),
        # imports order-significant -> preserve; exports/dependencies set-semantic.
        "imports": _normalize_text_list(metadata.get("imports"), sort=False),
        "exports": _normalize_text_list(metadata.get("exports")),
        "dependencies": _normalize_text_list(
            metadata.get("dependencies", chunk.dependencies)
        ),
    }
    retrieval_metadata["semantic_text"] = _build_semantic_text(
        chunk, retrieval_metadata
    )
    return retrieval_metadata


def _apply_retrieval_metadata(chunks: list[CodeChunk]) -> None:
    """Attach normalized retrieval metadata to each chunk in-place."""
    for chunk in chunks:
        if chunk.metadata is None:
            chunk.metadata = {}
        chunk.metadata.update(_build_retrieval_metadata(chunk))


def _svelte_lines(
    text: str, start_line: int, physical: bool
) -> Iterator[tuple[int, str]]:
    # Preserve splitlines' historical selection even for Unicode separators.
    # Only CR/LF segments advance the displayed row on remapped inputs.
    if not physical:
        yield from enumerate(text.splitlines(), start_line)
        return
    for segment in text.splitlines(keepends=True):
        yield start_line, segment.splitlines()[0]
        if segment.endswith(("\r", "\n")):
            start_line += 1


# UTF-8 encodings of the line boundaries recognized by str.splitlines().
_SVELTE_LINE_END = re.compile(rb"\r\n?|[\n\v\f\x1c-\x1e]|\xc2\x85|\xe2\x80[\xa8\xa9]")
_SVELTE_MARKER = re.compile(rb"\{#(if|each|await|key)")


def _svelte_indentation(source: bytes | mmap.mmap, start: int, end: int) -> bool:
    """Check Unicode whitespace without copying a potentially file-sized prefix."""
    blocks = (source[pos : min(pos + 8192, end)] for pos in range(start, end, 8192))
    return all(
        not text or text.isspace()
        for text in codecs.iterdecode(blocks, "utf-8", errors="replace")
    )


def _svelte_control_flow_chunks(
    source: bytes | mmap.mmap, physical: bool = False, file_path: str = ""
) -> Iterator[CodeChunk]:
    """Yield the root's template marker lines before its AST chunks."""
    start = identity_start = 0
    row = 1
    while start < len(source):
        separator = _SVELTE_LINE_END.search(source, start)
        end = separator.start() if separator else len(source)
        opener = source.find(b"{#", start, end)
        if opener != -1 and (marker := _SVELTE_MARKER.match(source, opener, end)):
            if opener == start or _svelte_indentation(source, start, opener):
                node_type = marker[1].decode("ascii") + "_block"
                yield CodeChunk(
                    language="svelte",
                    file_path=file_path,
                    node_type=node_type,
                    start_line=row,
                    end_line=row,
                    byte_start=identity_start,
                    byte_end=identity_start + end - start,
                    parent_context="template",
                    content=source[start:end].decode("utf-8", errors="replace"),
                    parent_route=[node_type],
                    definition_id=compute_definition_id(
                        file_path, "svelte", [node_type]
                    ),
                )
        if separator is None:
            break
        # Synthetic IDs historically charge one byte for any splitlines separator.
        # Physical rows on remapped inputs advance only for CR/LF terminators.
        identity_start += end - start + 1
        if not physical or source[end : end + 1] in {b"\r", b"\n"}:
            row += 1
        start = separator.end()


_DART_SIGNATURE_KINDS = {
    "function_signature": "function_declaration",
    "method_signature": "method_declaration",
    "getter_signature": "getter_declaration",
    "setter_signature": "setter_declaration",
    "constructor_signature": "constructor_declaration",
    "factory_constructor_signature": "factory_constructor",
}
_ELIXIR_DECLARATIONS = {
    b"def": "function_definition",
    b"defp": "function_definition",
    b"defmacro": "function_definition",
    b"defmacrop": "function_definition",
    b"defmodule": "module_definition",
    b"defprotocol": "protocol_definition",
    b"defimpl": "implementation_definition",
    b"defstruct": "struct_definition",
}
_SCALA_METHOD_OWNERS = frozenset(
    {"class_definition", "trait_definition", "object_definition", "template_body"}
)
_SQL_STATEMENT_KINDS = frozenset({"insert", "update", "delete", "select"})
_CLOJURE_DEFINING_FORMS = frozenset(
    {
        "defn",
        "defn-",
        "def",
        "defmacro",
        "defprotocol",
        "deftype",
        "defrecord",
        "defmulti",
        "defmethod",
        "defonce",
        "defstruct",
    }
)


def _select_declaration(
    node: Node,
    source: bytes | mmap.mmap,
    language: str,
    should_chunk: Callable[[str], bool],
) -> tuple[str, Node] | None:
    """Return the public kind and final node of a selected declaration."""
    kind = node.type
    if language == "r" and kind == "call":
        callee = node.child(0)
        if (
            callee is not None
            and callee.type == "identifier"
            and callee.end_byte - callee.start_byte <= len(b"setGeneric")
        ):
            name = source[callee.start_byte : callee.end_byte]
            if name in {b"setClass", b"setMethod", b"setGeneric"}:
                return name.decode("ascii"), node
    if not should_chunk(kind):
        return None
    if language == "dart":
        if kind in _DART_SIGNATURE_KINDS:
            sibling = node.next_sibling
            while sibling is not None and sibling.is_extra:
                sibling = sibling.next_sibling
            end_node = (
                sibling
                if sibling is not None and sibling.type == "function_body"
                else node
            )
            return _DART_SIGNATURE_KINDS[kind], end_node
        if kind == "class_definition":
            kind = "class_declaration"
        elif kind == "type_alias":
            kind = "typedef_declaration"
    elif language == "elixir" and kind == "call":
        target = node.child_by_field_name("target")
        if (
            target is not None
            and target.type == "identifier"
            and target.end_byte - target.start_byte <= len(b"defprotocol")
        ):
            kind = _ELIXIR_DECLARATIONS.get(
                source[target.start_byte : target.end_byte], kind
            )
    elif language == "scala":
        if kind == "class_definition":
            # A case class starts with the `case` keyword.
            if node.children and node.children[0].type == "case":
                kind = "case_class_definition"
        elif kind == "function_definition":
            # A function inside a class, trait or object is a method.
            parent = node.parent
            while parent is not None:
                if parent.type in _SCALA_METHOD_OWNERS:
                    kind = "method_definition"
                    break
                parent = parent.parent
    elif language == "sql":
        if kind in _SQL_STATEMENT_KINDS or kind.startswith("create_"):
            kind = f"{kind}_statement"
        elif kind == "ERROR":
            # The grammar rejects some CREATE PROCEDURE/FUNCTION dialects.
            content = (
                source[node.start_byte : node.end_byte]
                .decode("utf-8", errors="replace")
                .lower()
            )
            if "create procedure" in content:
                kind = "create_procedure_statement"
            elif "create function" in content:
                kind = "create_function_statement"
    elif language == "clojure" and kind == "list_lit":
        # A list form led by a defining symbol takes that symbol as its kind.
        children = node.named_children
        if children and children[0].type == "sym_lit":
            form_name = (
                source[children[0].start_byte : children[0].end_byte]
                .decode("utf-8", errors="replace")
                .strip()
            )
            if form_name in _CLOJURE_DEFINING_FORMS:
                kind = form_name
    return kind, node


def resolve_chunk_predicates(
    language: str,
) -> tuple[Callable[[str], bool], Callable[[str], bool]]:
    """Return ``(should_chunk, should_ignore)`` predicates for a language.

    This is the single source of truth for WHICH node types are chunkable per
    language, derived from ``language_config_registry`` with the same
    per-language adjustments (Go/Clojure/Dart/C# fallback) that ``_walk`` used
    inline. The streaming walker imports this so it selects an identical node
    set without re-parsing or materializing the full chunk list.
    """
    config = language_config_registry.get(language)
    if not config:
        # Fallback to hardcoded defaults for backward compatibility
        if language in {"csharp", "c_sharp"}:
            # Tree-sitter C# node types
            chunk_types = {
                "class_declaration",
                "struct_declaration",
                "interface_declaration",
                "enum_declaration",
                "method_declaration",
                "constructor_declaration",
                "property_declaration",
                "field_declaration",
                "record_declaration",
            }
        else:
            chunk_types = {
                "function_definition",
                "class_definition",
                "method_definition",
            }
            if language == "lua":
                chunk_types.add("function_declaration")

        def should_chunk(node_type: str) -> bool:
            return node_type in chunk_types

        def should_ignore(_node_type: str) -> bool:
            return False

        return should_chunk, should_ignore

    should_chunk = config.should_chunk_node
    should_ignore = config.should_ignore_node
    # Go: ensure common declaration node types are chunked even if rules are minimal
    if language == "go":
        go_decl_like = {
            "function_declaration",
            "method_declaration",
            "type_declaration",
            "type_spec",
            "const_declaration",
            "var_declaration",
        }

        def should_chunk(node_type: str) -> bool:  # type: ignore[no-redef]
            return config.should_chunk_node(node_type) or node_type in go_decl_like

    # For LISPy languages like Clojure, treat top-level list forms as chunks
    if language == "clojure":

        def should_chunk(node_type: str) -> bool:  # type: ignore[no-redef]
            return node_type == "list_lit" or config.should_chunk_node(node_type)

    # For Dart, the grammar exposes separate signature/body nodes. Treat
    # signatures as declarations for chunking.
    elif language == "dart":
        dart_extra_decl_like = {"class_definition", "type_alias"}

        def should_chunk(node_type: str) -> bool:  # type: ignore[no-redef]
            return (
                config.should_chunk_node(node_type)
                or node_type in _DART_SIGNATURE_KINDS
                or node_type in dart_extra_decl_like
            )

    return should_chunk, should_ignore


@dataclass
class _MetadataSyntax:
    """Keep the source and exact metadata nodes for a single graph extraction."""

    root: Node | None = None
    source: bytes = b""
    nodes: dict[int, Node] = field(default_factory=dict)


def _walk(
    node: Node,
    source: bytes,
    language: str,
    parent_ctx: str | None = None,
    parent_chunk: CodeChunk | None = None,
    extractor=None,
    analyzer=None,
    parent_route: list[str] | None = None,
    parent_qualified_route: list[str] | None = None,
    depth: int = 0,
    line_offsets: Sequence[int] = (),
    syntax: _MetadataSyntax | None = None,
    lua_expression_parent: CodeChunk | None = None,
) -> list[CodeChunk]:
    """Walk the AST and extract chunks based on language configuration."""
    if language == "postgres":
        from ._internal.postgres.chunks import postgres_chunks

        # Its reader parses the whole file itself, so a part of it cannot work.
        if node.parent is not None:
            raise ValueError("PostgreSQL is chunked by file: pass the root node")
        return postgres_chunks(source, extract_metadata=extractor is not None)
    if depth >= 900:
        raise RecursionError("chunk tree exceeds safe traversal depth")
    # Get language configuration + the chunk/ignore predicates (shared with the
    # streaming walker so streaming selects the SAME per-language node types).
    should_chunk, should_ignore = resolve_chunk_predicates(language)

    if depth == 0:
        line_offsets = _chunk_line_offsets(source, language)
    chunks: list[CodeChunk] = []
    is_svelte_root = language == "svelte" and node.type in {"document", "source_file"}
    if is_svelte_root:
        chunks.extend(_svelte_control_flow_chunks(source, bool(line_offsets)))
    current_chunk = None
    current_qualified_route: list[str] | None = None

    # Skip ignored nodes
    if should_ignore(node.type) or (
        language in {"ruby", "python"} and not node.is_named
    ):
        return chunks

    # Ensure route lists
    parent_route = (parent_route or []).copy()
    parent_qualified_route = (parent_qualified_route or []).copy()

    selection = _select_declaration(node, source, language, should_chunk)
    if selection is not None:
        adjusted_node_type, end_node = selection
        span_start = node.start_byte
        span_end = end_node.end_byte
        if language == "haskell":
            # Normalize Haskell node variants to canonical names expected by tests
            if node.type == "type_declaration" or node.type == "type_synomym":
                adjusted_node_type = "type_synonym"
            elif node.type == "class":
                adjusted_node_type = "class_declaration"
            elif node.type == "instance":
                adjusted_node_type = "instance_declaration"
            elif node.type == "header":
                adjusted_node_type = "module_declaration"
        elif language == "cpp":
            # C++ buries in-class methods inside `field_declaration` (a
            # function_declarator marks a method vs. a data member) and writes
            # out-of-line definitions as `function_definition` with a
            # qualified_identifier (Class::method). Promote both to
            # `method_declaration` so the emitted kind is `method` rather than
            # `field`/`function`. Plain data members stay `field_declaration`
            # (kind `field_declaration`), matching how Java emits fields.
            if node.type == "field_declaration":
                if any(
                    getattr(child, "type", "") == "function_declarator"
                    for child in node.children
                ):
                    adjusted_node_type = "method_declaration"
            elif node.type == "function_definition":
                declarator = node.child_by_field_name("declarator")
                if declarator is not None and any(
                    getattr(child, "type", "") == "qualified_identifier"
                    for child in declarator.children
                ):
                    adjusted_node_type = "method_declaration"
        elif language == "julia":
            # Map Julia assignment nodes that are actually function definitions
            if node.type == "assignment":
                # Check if left side is a call_expression (function signature)
                for child in node.children:
                    if child.type == "call_expression":
                        adjusted_node_type = "short_function_definition"
                        break
            elif node.type == "abstract_definition":
                adjusted_node_type = "abstract_type_definition"
            elif node.type == "primitive_definition":
                adjusted_node_type = "primitive_type_definition"
        # For R, include the name identifier for assignment-based function defs by
        # expanding the span to include the full assignment expression
        if language == "r" and node.type in {"function_definition"}:
            parent = getattr(node, "parent", None)
            if parent is not None and parent.type in {
                "assignment",
                "left_assignment",
                "right_assignment",
                "binary_operator",
            }:
                # Expand to the parent span so the chunk content includes the name and <-
                span_start = min(span_start, parent.start_byte)
                span_end = max(span_end, parent.end_byte)
        text = source[span_start:span_end].decode()
        current_route = [*parent_route, adjusted_node_type]

        # Build qualified_route with definition names for content-insensitive ID
        start_line = node.start_point[0] + 1
        def_name = _extract_definition_name(node, source, language)
        if def_name:
            qualified_name = f"{adjusted_node_type}:{def_name}"
        else:
            # Anonymous definition - use line number as fallback
            qualified_name = f"{adjusted_node_type}:anon@{start_line}"
        current_qualified_route = [*(parent_qualified_route or []), qualified_name]

        context = parent_ctx or ""
        parent_id = parent_chunk.node_id if parent_chunk else None
        route, qualified_route = current_route, current_qualified_route
        is_lua_expression = (
            language == "lua"
            and node.type == "function_definition"
            and language_config_registry.get(language) is None
        )
        if is_lua_expression:
            context, parent_id, route, qualified_route = _lua_expression_lineage(
                lua_expression_parent, qualified_name
            )
        current_chunk = CodeChunk(
            language=language,
            file_path="",
            node_type=adjusted_node_type,
            start_line=start_line,
            end_line=(
                end_node.end_point[0] + 1
                if line_offsets or span_end == end_node.end_byte
                else source.count(b"\n", 0, span_end) + 1
            ),
            byte_start=span_start,
            byte_end=span_end,
            parent_context=context,
            content=text,
            parent_chunk_id=parent_id,
            parent_route=route,
            qualified_route=qualified_route,
        )
        if is_lua_expression:
            lua_expression_parent = current_chunk

        # Extract metadata if extractors are available
        if extractor or analyzer:
            metadata = {}

            if extractor:
                # Extract signature. TypeScript method declarations without a body
                # keep their existing chunk output: adding the signature here would
                # change Boundary IR, symbol IDs and graph edges
                # (Consiliency/treesitter-chunker#936).
                signature = None
                if (
                    language not in {"typescript", "tsx"}
                    or node.type != "method_signature"
                ):
                    signature = extractor.extract_signature(node, source)
                if signature:
                    metadata["signature"] = {
                        "name": signature.name,
                        "parameters": signature.parameters,
                        "return_type": signature.return_type,
                        "decorators": signature.decorators,
                        "modifiers": signature.modifiers,
                    }
                    if signature.receiver is not None:
                        metadata["signature"]["receiver"] = signature.receiver
                # Extract docstring
                docstring = extractor.extract_docstring(node, source)
                if docstring:
                    metadata["docstring"] = docstring

                # Extract dependencies
                if syntax is not None:
                    syntax.nodes[id(current_chunk)] = node
                dependencies = extractor.extract_dependencies(node, source)
                metadata["dependencies"] = sorted(dependencies) if dependencies else []
                current_chunk.dependencies = (
                    sorted(dependencies) if dependencies else []
                )

                # Extract imports
                imports = extractor.extract_imports(node, source)
                if imports:
                    metadata["imports"] = imports

                # Extract exports
                exports = extractor.extract_exports(node, source)
                if exports:
                    metadata["exports"] = sorted(exports)

                # Extract calls with spans
                calls = extractor.extract_calls(node, source)
                if calls:
                    # Backward compatibility: extract just names
                    metadata["calls"] = [call["name"] for call in calls]
                    # New detailed format: include spans
                    metadata["call_spans"] = calls

            if analyzer:
                # Calculate complexity metrics
                complexity = analyzer.analyze_complexity(node, source)
                metadata["complexity"] = {
                    "cyclomatic": complexity.cyclomatic,
                    "cognitive": complexity.cognitive,
                    "nesting_depth": complexity.nesting_depth,
                    "lines_of_code": complexity.lines_of_code,
                    "logical_lines": complexity.logical_lines,
                }

            # Set metadata type field for all languages when metadata extraction is enabled
            if language in {"typescript", "tsx"}:
                # TypeScript-specific metadata type mapping
                if adjusted_node_type == "interface_declaration":
                    metadata["type"] = "interface_declaration"
                elif adjusted_node_type == "type_alias_declaration":
                    metadata["type"] = "type_alias_declaration"
                elif adjusted_node_type == "enum_declaration":
                    metadata["type"] = "enum_declaration"
                elif adjusted_node_type in {"internal_module", "module"}:
                    metadata["type"] = "namespace_declaration"
                elif adjusted_node_type == "abstract_class_declaration":
                    metadata["type"] = "class_declaration"
                    metadata["abstract"] = True
                else:
                    metadata["type"] = adjusted_node_type
            else:
                # For other languages, set type to node_type by default
                metadata["type"] = adjusted_node_type

            current_chunk.metadata = metadata
        else:
            # For compatibility, even if no extractors create an empty metadata dict
            current_chunk.metadata = {}

        chunks.append(current_chunk)
        # Set better context for select languages
        if language == "go":
            try:
                if adjusted_node_type in {
                    "function_declaration",
                    "method_declaration",
                    "type_spec",
                    "type_declaration",
                }:
                    name_node = getattr(node, "child_by_field_name", lambda _n: None)(
                        "name",
                    )
                    if name_node is not None:
                        item_name = source[
                            name_node.start_byte : name_node.end_byte
                        ].decode(
                            "utf-8",
                            errors="ignore",
                        )
                        # Assign entity name to parent_context for compatibility with tests
                        current_chunk.parent_context = item_name
            except Exception:
                pass
        # Dart: also emit a synthetic 'widget_class' chunk for Flutter widgets
        if (
            language == "dart"
            and adjusted_node_type == "class_declaration"
            and ("extends StatelessWidget" in text or "extends StatefulWidget" in text)
        ):
            widget_chunk = CodeChunk(
                language=language,
                file_path="",
                node_type="widget_class",
                start_line=current_chunk.start_line,
                end_line=current_chunk.end_line,
                byte_start=current_chunk.byte_start,
                byte_end=current_chunk.byte_end,
                parent_context=current_chunk.parent_context,
                content=current_chunk.content,
                parent_chunk_id=current_chunk.parent_chunk_id,
                parent_route=[*current_route, "widget_class"],
            )
            chunks.append(widget_chunk)
        # Vue: synthesize a component_definition from script contents
        if language == "vue" and node.type == "script_element":
            try:
                script_text = text
                if ("export default" in script_text) or (
                    "defineComponent" in script_text
                ):
                    comp_chunk = CodeChunk(
                        language=language,
                        file_path="",
                        node_type="component_definition",
                        start_line=current_chunk.start_line,
                        end_line=current_chunk.end_line,
                        byte_start=current_chunk.byte_start,
                        byte_end=current_chunk.byte_end,
                        parent_context="script_element",
                        content=current_chunk.content,
                        parent_chunk_id=current_chunk.parent_chunk_id,
                        parent_route=[*current_route, "component_definition"],
                    )
                    chunks.append(comp_chunk)
            except Exception:
                pass
        # Svelte: synthesize reactive_statement chunks from script contents
        if language == "svelte" and node.type == "script_element":
            try:
                # Extract raw script body between tags if present
                script_text = text
                body = script_text
                gt = script_text.find(">")
                end_tag = script_text.rfind("</")
                body_offset = 0
                if gt != -1 and end_tag != -1 and gt + 1 < end_tag:
                    body = script_text[gt + 1 : end_tag]
                    body_offset = gt + 1
                first_row = current_chunk.start_line
                if line_offsets:
                    body_byte = node.start_byte + len(
                        script_text[:body_offset].encode()
                    )
                    first_row = _physical_row(line_offsets, body_byte)
                reactive_lines = _svelte_lines(body, first_row, bool(line_offsets))
                # FILE-ABSOLUTE byte offset per line so two byte-identical `$:`
                # lines in DIFFERENT script blocks (module vs instance) never
                # collide to one chunk_id (IDENTITY panel: body-relative offsets
                # reset per <script> and collided across blocks).
                _line_byte = node.start_byte + body_offset
                for row, line in reactive_lines:
                    stripped = line.strip()
                    if stripped.startswith("$:"):
                        reactive_chunk = CodeChunk(
                            language=language,
                            file_path="",
                            node_type="reactive_statement",
                            start_line=row,
                            end_line=row,
                            byte_start=_line_byte,
                            byte_end=_line_byte + len(line.encode("utf-8")),
                            parent_context="script_element",
                            content=line,
                            parent_chunk_id=current_chunk.parent_chunk_id,
                            parent_route=[*current_route, "reactive_statement"],
                        )
                        chunks.append(reactive_chunk)
                    _line_byte += len(line.encode("utf-8")) + 1  # +1 for '\n'
            except Exception:
                pass
        parent_ctx = node.type  # nested functions, etc.
        parent_route = current_route
        parent_qualified_route = current_qualified_route

    # Walk children with current chunk as parent
    for child in node.children:
        chunks.extend(
            _walk(
                child,
                source,
                language,
                parent_ctx,
                current_chunk or parent_chunk,
                extractor,
                analyzer,
                parent_route=parent_route,
                parent_qualified_route=parent_qualified_route,
                depth=depth + 1,
                line_offsets=line_offsets,
                syntax=syntax,
                lua_expression_parent=lua_expression_parent,
            ),
        )

    # Julia-specific post-processing: merge preceding comments with definitions
    if language == "julia":
        chunks = _merge_julia_comments_with_definitions(
            chunks, source if line_offsets else None
        )

    # MATLAB-specific post-processing: detect scripts
    if language == "matlab":
        chunks = _detect_matlab_scripts(chunks, node, source, parent_chunk)

    if depth == 0 and line_offsets:
        # Selection, Julia merging and anonymous identity use parser rows.
        for chunk in chunks:
            if (
                language == "svelte"
                and not chunk.qualified_route
                and (
                    chunk.parent_context == "template"
                    or chunk.node_type == "reactive_statement"
                )
            ):
                continue  # Synthetic rows use the source line that produced them.
            chunk.start_line = _physical_row(line_offsets, chunk.byte_start)
            chunk.end_line = _physical_row(line_offsets, chunk.byte_end)

    return chunks


def _merge_julia_comments_with_definitions(
    chunks: list[CodeChunk], physical_source: bytes | None
) -> list[CodeChunk]:
    """Merge Julia comment chunks with following definition chunks."""
    if not chunks:
        return chunks

    merged_chunks = []
    i = 0
    while i < len(chunks):
        current_chunk = chunks[i]

        # Check if this is a line comment followed by a definition
        if (
            current_chunk.node_type == "line_comment"
            and i + 1 < len(chunks)
            and chunks[i + 1].node_type
            in {
                "struct_definition",
                "function_definition",
                "module_definition",
                "macro_definition",
                "macrocall_expression",
                "abstract_definition",
                "primitive_definition",
                "abstract_type_definition",
                "primitive_type_definition",
            }
        ):
            next_chunk = chunks[i + 1]

            # Check if they're adjacent (comment right before definition)
            if (
                current_chunk.end_line + 1 == next_chunk.start_line
                or current_chunk.end_line == next_chunk.start_line
            ):
                # Parser-adjacent nodes can span several physical rows on lone CR.
                # Keep their intervening bytes when reporting physical spans.
                if physical_source is not None:
                    merged_content = physical_source[
                        current_chunk.byte_start : next_chunk.byte_end
                    ].decode()
                else:
                    merged_content = current_chunk.content + "\n" + next_chunk.content

                # Create a new chunk with the merged content
                merged_chunk = CodeChunk(
                    language=next_chunk.language,
                    file_path=next_chunk.file_path,
                    node_type=next_chunk.node_type,
                    start_line=current_chunk.start_line,
                    end_line=next_chunk.end_line,
                    byte_start=current_chunk.byte_start,
                    byte_end=next_chunk.byte_end,
                    parent_context=next_chunk.parent_context,
                    content=merged_content,
                    parent_chunk_id=next_chunk.parent_chunk_id,
                    parent_route=next_chunk.parent_route,
                )

                # Copy metadata from the definition chunk
                if hasattr(next_chunk, "metadata"):
                    merged_chunk.metadata = next_chunk.metadata

                merged_chunks.append(merged_chunk)
                i += 2  # Skip both chunks
                continue

        # If not merging, just add the current chunk
        merged_chunks.append(current_chunk)
        i += 1

    return merged_chunks


def _detect_matlab_scripts(
    chunks: list[CodeChunk],
    node,
    source: bytes,
    parent_chunk,
) -> list[CodeChunk]:
    """Detect MATLAB scripts and add script chunks when appropriate."""
    # Only process at the source_file level (top level) with no parent chunk
    if node.type != "source_file" or parent_chunk is not None:
        return chunks

    # Check if there are top-level statements that make this a script
    has_top_level_code = False
    # Look for top-level statements in the node children
    for child in node.children:
        if child.type in {"assignment", "function_call", "command", "comment"}:
            has_top_level_code = True
            break

    # If there's top-level code, create a script chunk for the whole file
    if has_top_level_code:
        content = source.decode("utf-8", errors="replace")
        script_chunk = CodeChunk(
            language="matlab",
            file_path="",
            node_type="script",
            start_line=1,
            end_line=content.count("\n") + 1,
            byte_start=0,
            byte_end=len(source),
            parent_context="",
            content=content,
            parent_chunk_id=None,
            parent_route=["script"],
        )
        # Insert script chunk at the beginning
        chunks.insert(0, script_chunk)

    return chunks


def chunk_text(
    text: str,
    language: str,
    file_path: str = "",
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False,
    *,
    _syntax: _MetadataSyntax | None = None,
) -> list[CodeChunk]:
    """Parse text and return a list of `CodeChunk`.

    Args:
        text: Source code text to chunk
        language: Programming language
        file_path: Path to the file (optional)
        extract_metadata: Whether to extract metadata (default: True)
        include_retrieval_metadata: Whether to add retrieval-oriented metadata

    Returns:
        List of CodeChunk objects with optional metadata
    """
    if language == "postgres":
        # Undoes the decoding in _decode_errors, so offsets fit the file.
        return _chunk_postgres(
            text.encode(errors="surrogateescape"),
            file_path,
            extract_metadata,
            include_retrieval_metadata,
        )
    parser = get_parser(language)
    src = text.encode()
    # Parse a CR->LF copy for CR-only Python; walk and slice the raw bytes.
    parse_copy = _lone_cr_parse_copy(src, language)
    tree = parse_chunk_source(
        parser, src if parse_copy is None else parse_copy, language
    )

    if _syntax is not None:
        _syntax.root = tree.root_node
        _syntax.source = src

    config = language_config_registry.get(language)
    if config and config.strict_parse and tree.root_node.has_error:
        from .exceptions import ParsingError

        raise ParsingError(language, "syntax error in source")

    # Create metadata extractors if requested
    extractor = None
    analyzer = None
    if extract_metadata:
        extractor = MetadataExtractorFactory.create_extractor(language)
        analyzer = MetadataExtractorFactory.create_analyzer(language)

    try:
        chunks = _walk(
            tree.root_node,
            src,
            language,
            extractor=extractor,
            analyzer=analyzer,
            syntax=_syntax,
        )
    except RecursionError:
        from .fallback.sliding_window_fallback import SlidingWindowFallback

        chunks = SlidingWindowFallback().chunk_text(text, file_path)
    return _finish_chunks(chunks, language, file_path, include_retrieval_metadata)


def _chunk_postgres(
    source: bytes,
    file_path: str,
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False,
) -> list[CodeChunk]:
    """Return what `chunk_file` returns for a PostgreSQL file with these bytes."""
    from ._internal.postgres.chunks import postgres_chunks  # it imports this module

    return _finish_chunks(
        postgres_chunks(source, extract_metadata),
        "postgres",
        file_path,
        include_retrieval_metadata,
    )


def _finish_chunks(
    chunks: list[CodeChunk],
    language: str,
    file_path: str,
    include_retrieval_metadata: bool,
) -> list[CodeChunk]:
    """Give the chunks of one file their path, final IDs and retrieval metadata."""

    def _effective_route(c: CodeChunk) -> list[str]:
        # Fallback chunks (line/window/csv) carry NO qualified/parent route, so a
        # route-only definition_id would be identical for every chunk in the file
        # and incremental MODIFIED classification (which keys on definition_id)
        # would collapse them all into one — dropping chunks. Seed a synthetic,
        # position-based route for routeless chunks so each is distinct while
        # staying stable under in-place edits that don't move its start line.
        route = c.qualified_route or c.parent_route
        if route:
            return route
        return [f"{c.node_type or 'chunk'}@L{c.start_line}"]

    # Build mapping from temporary IDs (no path) to final IDs (with path)
    tmp_to_final: dict[str, str] = {}
    for c in chunks:
        route = _effective_route(c)
        tmp_id = compute_node_id("", c.language, route, c.byte_start, c.content)
        final_id = compute_node_id(
            file_path, c.language, route, c.byte_start, c.content
        )
        tmp_to_final[tmp_id] = final_id

    for c in chunks:
        route = _effective_route(c)
        c.file_path = file_path
        # update file/node ids now that path is known
        c.file_id = compute_file_id(file_path)
        c.definition_id = compute_definition_id(file_path, c.language, route)
        c.node_id = compute_node_id(
            file_path, c.language, route, c.byte_start, c.content
        )
        c.chunk_id = c.node_id
        # fix parent id if it was set using temporary id
        if c.parent_chunk_id and c.parent_chunk_id in tmp_to_final:
            c.parent_chunk_id = tmp_to_final[c.parent_chunk_id]
        # recompute symbol id if signature present
        sig = c.metadata.get("signature") if c.metadata else None
        if sig and sig.get("name"):
            c.symbol_id = compute_symbol_id(language, file_path, sig["name"])
    if include_retrieval_metadata:
        _apply_retrieval_metadata(chunks)
        for c in chunks:
            symbol = c.metadata.get("symbol") if c.metadata else None
            if symbol:
                c.symbol_id = compute_symbol_id(language, file_path, str(symbol))
    return chunks


def _non_regular_kind(mode: int) -> str:
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISFIFO(mode):
        return "FIFO/named pipe"
    if stat.S_ISCHR(mode):
        return "character device"
    if stat.S_ISBLK(mode):
        return "block device"
    if stat.S_ISSOCK(mode):
        return "socket"
    return "special file"


def _decode_errors(language: str) -> str:
    """Return how to decode a file in this language that is not valid UTF-8."""
    if language == "baml":
        return "strict"
    # Replacing a byte moves every offset after it. In PostgreSQL files the
    # offsets are those of the original bytes.
    return "surrogateescape" if language == "postgres" else "replace"


def ensure_regular_file(path: str | Path) -> None:
    """Reject ``path`` unless it resolves to a regular file, without opening it.

    Uses ``Path.stat`` (``os.stat``, which follows symlinks), so symlinks to regular files are
    accepted. Missing paths raise ``FileNotFoundError`` as an open would.

    Raises:
        NonRegularFileError: if the path is a FIFO, device, socket or directory.
    """
    mode = Path(path).stat().st_mode
    if not stat.S_ISREG(mode):
        raise NonRegularFileError(path, _non_regular_kind(mode))


def chunk_file(
    path: str | Path,
    language: str,
    extract_metadata: bool = True,
    include_retrieval_metadata: bool = False,
    identity_path: str | None = None,
    *,
    _syntax: _MetadataSyntax | None = None,
) -> list[CodeChunk]:
    """Parse the file and return a list of `CodeChunk`.

    Args:
        path: Path to the file to chunk (used to READ the file).
        language: Programming language
        extract_metadata: Whether to extract metadata (default: True)
        include_retrieval_metadata: Whether to add retrieval-oriented metadata
        identity_path: Path baked into all chunk IDs (node_id/file_id/symbol_id/
            chunk_id), parent links, and semantic_text. Defaults to ``str(path)``
            to preserve legacy behavior; the Boundary adapter passes the
            normalized repo-relative path so IDs are checkout-root independent
            (BUG-3). The read path and the identity path are intentionally
            decoupled.

    Returns:
        List of CodeChunk objects with optional metadata

    Raises:
        NonRegularFileError: if ``path`` is not a regular file (for example a
            FIFO, device, socket or directory). Checked without opening it.
    """
    # Reject FIFOs, devices, sockets and directories before opening: opening a
    # FIFO blocks, and the blocking read cannot reliably be interrupted
    # (treesitter-chunker#435).
    ensure_regular_file(path)
    # Read file contents with robust decoding
    p = Path(path)
    identity = identity_path if identity_path is not None else str(path)
    if language == "baml":
        src = p.read_bytes().decode("utf-8")
    else:
        try:
            with p.open("r", encoding="utf-8", newline="") as file:
                src = file.read()
        except UnicodeDecodeError:
            # Fallback: avoid crashing on bad encodings
            src = p.read_bytes().decode("utf-8", errors=_decode_errors(language))

    return _chunk_file_text(
        src,
        p,
        language,
        identity,
        extract_metadata,
        include_retrieval_metadata,
        _syntax,
    )


def _chunk_file_snapshot(
    path: Path, language: str
) -> tuple[list[CodeChunk], FileMetadata]:
    ensure_regular_file(path)
    with path.open("rb") as source:
        raw = source.read()
        mtime = os.fstat(source.fileno()).st_mtime
    metadata = FileMetadata(path, len(raw), hashlib.sha256(raw).hexdigest(), mtime)
    src = raw.decode("utf-8", errors=_decode_errors(language))
    del raw
    return _chunk_file_text(src, path, language, str(path), True, False), metadata


def _chunk_file_text(
    src: str,
    p: Path,
    language: str,
    identity: str,
    extract_metadata: bool,
    include_retrieval_metadata: bool,
    syntax: _MetadataSyntax | None = None,
) -> list[CodeChunk]:
    # Special handling for R Markdown: extract embedded R code blocks
    if language == "r" and p.suffix.lower() in {".rmd", ".rmarkdown"}:
        from .multi_language import (  # local import to avoid cycle
            MultiLanguageProcessorImpl,
        )

        ml = MultiLanguageProcessorImpl()
        # Prefer robust Rmd extraction that supports ```{r chunk-name}
        pattern = re.compile(r"```\{r[^}]*\}\s*\r?\n([\s\S]*?)\r?\n```", re.DOTALL)
        snippets = [(m.group(1), m.start(1), m.end(1)) for m in pattern.finditer(src)]
        # Fallback to generic markdown extractor if custom pattern finds nothing
        if not snippets:
            snippets = ml.extract_embedded_code(
                src,
                host_language="markdown",
                target_language="r",
            )
        all_chunks: list[CodeChunk] = []
        for code, start, end in snippets:
            # Derive pseudo file name for chunk id stability (keyed on the
            # identity path so IDs are checkout-root independent).
            pseudo_path = f"{identity}:{start}-{end}"
            all_chunks.extend(
                chunk_text(
                    code,
                    "r",
                    pseudo_path,
                    extract_metadata=extract_metadata,
                    include_retrieval_metadata=include_retrieval_metadata,
                ),
            )
        return all_chunks

    return chunk_text(
        src,
        language,
        identity,
        extract_metadata=extract_metadata,
        include_retrieval_metadata=include_retrieval_metadata,
        **({"_syntax": syntax} if syntax is not None else {}),
    )
