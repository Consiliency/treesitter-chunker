"""JavaScript/TypeScript-specific metadata extraction."""

import re
from collections.abc import Callable, Iterable
from typing import Any

from tree_sitter import Node

from chunker.interfaces.metadata import SignatureInfo
from chunker.metadata.extractor import BaseMetadataExtractor
from chunker.metadata.metrics import BaseComplexityAnalyzer
from chunker.metadata.subtree import NodeKey, Readers, node_key


def has_js_line_terminator(source: bytes) -> bool:
    return any(
        mark in source for mark in (b"\n", b"\r", b"\xe2\x80\xa8", b"\xe2\x80\xa9")
    )


# Whitespace and comments.
_JS_TRIVIA = re.compile(
    rb"(?:\s|\xc2\xa0|\xe1\x9a\x80|\xe2\x80[\x80-\x8a\xa8\xa9\xaf]|\xe2\x81\x9f"
    rb"|\xe3\x80\x80|\xef\xbb\xbf"
    rb"|//(?:(?!\xe2\x80[\xa8\xa9])[^\r\n])*+|/\*.*?\*/)*+",
    re.DOTALL,
)
# ``canFollowTypeArgumentsInExpression`` in TypeScript 5.9: what follows ``>`` on
# any line, and what follows it on the same line. An operator or a token that
# starts no expression can follow. Everything else makes ``<`` a comparison.
_AFTER_TYPES = re.compile(rb"[(`]|<[<=]|[+-]=|\Z")
_NOT_AFTER_TYPES = re.compile(rb"[<>]|\+(?!\+)|-(?!-)")
_AFTER_TYPES_ON_THE_LINE = re.compile(
    rb"[*/%&|^=?,;:)\]}]|!=|\.(?![0-9])"
    rb"|(?:as|break|case|catch|const|continue|debugger|default|do|else|enum|export"
    rb"|extends|finally|for|if|in|instanceof|return|satisfies|switch|throw|try|var"
    rb"|while|with)(?![\w$\\\x80-\xff])"
)


# What stands before the callee in ``!f(x)``.
_PREFIX_OPERATOR = re.compile(
    rb"[!~+-]|(?:await|delete|typeof|void)(?![\w$\\\x80-\xff])"
)


def after_js_trivia(source: bytes, position: int) -> int:
    """The start of the next token."""
    trivia = _JS_TRIVIA.match(source, position)
    return position if trivia is None else trivia.end()


def _can_follow_type_arguments(source: bytes, end: int) -> bool:
    if source[end : end + 1] in {b">", b"="}:
        # One operator, such as ``>>`` or ``>=``.
        return False
    token = after_js_trivia(source, end)
    if _AFTER_TYPES.match(source, token):
        return True
    if _NOT_AFTER_TYPES.match(source, token):
        return False
    return (
        has_js_line_terminator(source[end:token])
        or _AFTER_TYPES_ON_THE_LINE.match(source, token) is not None
    )


# ``a as T <b> (c)`` compares.
_TAKES_NO_TYPES = frozenset(
    {"as_expression", "satisfies_expression", "update_expression"}
)


def _is_in_heritage(types: Node) -> bool:
    """Whether these are the types of a name after ``extends`` or ``implements``.

    They can be on the next line.
    """
    owner = types.parent
    if owner is not None and owner.type == "generic_type":
        owner = owner.parent
    return owner is not None and owner.type in {
        "extends_clause",
        "extends_type_clause",
        "implements_clause",
    }


def are_type_arguments(types: Node, source: bytes) -> bool:
    """Whether TypeScript reads apparent type arguments of an expression as such.

    If not, ``a<b>(c)`` compares. The grammar ignores what follows ``>``. Nothing
    takes type arguments after ``a as T`` or ``a++``.
    """
    if not _can_follow_type_arguments(source, types.end_byte):
        return False
    owner = types.parent
    if (
        owner is not None
        and owner.type in {"call_expression", "instantiation_expression"}
        and JavaScriptMetadataExtractor.called_node(owner).type in _TAKES_NO_TYPES
    ):
        return False
    return type_break(types, source, types.end_byte, members=True) is None


def type_break(
    types: Node, source: bytes, end: int, *, members: bool = False
) -> Node | None:
    """Return the token before ``end`` that TypeScript reads as no part of ``types``.

    The grammar ignores that a type ends at a line terminator before ``[`` and ``<``,
    and before ``extends`` and ``is``.
    It reads ``a && b`` as an intersection. A computed name can contain any expression.
    In an object type, the next member can start there. Only ``members`` looks at it.
    """
    previous = None
    pending = [types]
    while pending:
        node = pending.pop()
        if node.is_extra:
            continue
        if node.start_byte >= end:
            break
        if node.type in {"interface_body", "object_type"} and not members:
            previous = node
            continue
        if node.child_count and node.type not in {
            "computed_property_name",
            "string",
            "template_string",
        }:
            pending.extend(reversed(node.children))
            continue
        parent = node.parent
        if previous is not None and parent is not None:
            if (
                (node.type == "[" and parent.type in {"array_type", "lookup_type"})
                or (node.type == "extends" and parent.type == "conditional_type")
                or (node.type == "is" and parent.type == "type_predicate")
                or (
                    node.type == "<"
                    and parent.type == "type_arguments"
                    and not _is_in_heritage(parent)
                )
            ) and has_js_line_terminator(source[previous.end_byte : node.start_byte]):
                return node
            if (
                node.type in {"&", "|"}
                and previous.type == node.type
                and previous.end_byte == node.start_byte
            ):
                return node
        if node.type in {"&&", "||"}:
            return node
        previous = node
    return None


_PLAIN_TYPE_NODES = frozenset(
    {
        "type_arguments",
        "type_identifier",
        "identifier",
        "property_identifier",
        "nested_type_identifier",
        "generic_type",
        "member_expression",
        "type_query",
        "instantiation_expression",
        "array_type",
        "lookup_type",
        "tuple_type",
        "optional_type",
        "rest_type",
        "type_annotation",
        "union_type",
        "intersection_type",
        "parenthesized_type",
        "predefined_type",
        "literal_type",
        "index_type_query",
        "readonly_type",
        "this_type",
        "number",
        "true",
        "false",
        "null",
        "undefined",
        "string",
        "string_fragment",
        "escape_sequence",
        "object_type",
        "property_signature",
        "method_signature",
        "call_signature",
        "construct_signature",
        "function_type",
        "constructor_type",
        "formal_parameters",
        "required_parameter",
        "optional_parameter",
        "conditional_type",
        "infer_type",
        "index_signature",
        "mapped_type_clause",
        "type_predicate",
        "type_predicate_annotation",
        "type_parameters",
        "type_parameter",
        "constraint",
        "default_type",
        "template_literal_type",
        "template_type",
    }
)
_PLAIN_TYPE_TOKENS = frozenset(
    {
        "<",
        ">",
        ",",
        ".",
        "[",
        "]",
        "(",
        ")",
        "|",
        "&",
        ":",
        "?",
        "...",
        "typeof",
        "keyof",
        "readonly",
        "this",
        "import",
        "'",
        '"',
        "any",
        "bigint",
        "boolean",
        "never",
        "number",
        "object",
        "string",
        "symbol",
        "undefined",
        "unknown",
        "void",
        "null",
        "true",
        "false",
        "-",
        "{",
        "}",
        ";",
        "=>",
        "new",
        "extends",
        "infer",
        "abstract",
        "unique symbol",
        "get",
        "set",
        "in",
        "is",
        "as",
        "=",
        "`",
        "${",
    }
)


def plain_type_arguments(types: Node, source: bytes) -> bool:
    """Whether an expression's type arguments are certainly types, all of them."""
    if types.has_error or not are_type_arguments(types, source):
        return False
    pending = [types]
    while pending:
        node = pending.pop()
        if node.is_extra:
            continue
        if (
            node.type == "="
            and node.parent is not None
            and node.parent.type != "default_type"
        ):
            return False
        if node.type == "computed_property_name":
            # It goes away with the type, whatever is in it.
            continue
        if node.type == "call_expression":
            function = node.child_by_field_name("function")
            arguments = node.child_by_field_name("arguments")
            if function is None or function.type != "import" or arguments is None:
                return False
            if [child.type for child in node.children if not child.is_extra] != [
                "import",
                "arguments",
            ]:
                return False
            values = [
                child.type for child in arguments.named_children if not child.is_extra
            ]
            if values != ["string"]:
                return False
            continue
        if node.type == "unary_expression":
            if node.parent is None or node.parent.type != "literal_type":
                return False
            if [child.type for child in node.children if not child.is_extra] != [
                "-",
                "number",
            ]:
                return False
        elif node.type not in (
            _PLAIN_TYPE_NODES if node.is_named else _PLAIN_TYPE_TOKENS
        ):
            return False
        pending.extend(node.children)
    return True


def previous_end(node: Node) -> int | None:
    """The end of the sibling before ``node``, without comments."""
    before = node.prev_sibling
    while before is not None and before.is_extra:
        before = before.prev_sibling
    return None if before is None else before.end_byte


class _Claimed(list[int]):
    """The start of each ``new`` that receives arguments, in the order of the tree."""

    add = list.append
    update = list.extend


class _CallSites:
    """The calls in a node, and the range of those in each chunk inside it.

    See `SubtreeFacts`. The walk for calls is a separate one because it also has to know
    each ``new`` directly before a node.
    """

    def __init__(
        self,
        extractor: "JavaScriptMetadataExtractor",
        root: Node,
        source: bytes,
        is_chunk: Callable[[str], bool] | None = None,
    ) -> None:
        self._root = root  # The IDs of its nodes stay unique while the tree exists.
        # For each chunk, its range in each of the three lists.
        self._ranges: dict[NodeKey, tuple[slice, slice, slice]] = {}
        # A ``new`` without arguments is pending. If its start is claimed, then another
        # call has its arguments.
        self._calls: list[dict[str, Any]] = []
        self._pending: list[dict[str, Any]] = []
        self._claimed = _Claimed()
        calls, pending, claimed = self._calls, self._pending, self._claimed
        extract, chain = extractor._extract_calls_at, extractor._CHAIN
        types: dict[str, bool] = {}
        opened: list[tuple[NodeKey, tuple[int, int, int]]] = []
        # An entry without a node ends the last range in ``opened``.
        todo: list[tuple[Node | None, tuple[int, ...]]] = [(root, ())]
        while todo:
            node, outer_new = todo.pop()
            if node is None:
                key, firsts = opened.pop()
                self._ranges[key] = (
                    slice(firsts[0], len(self._calls)),
                    slice(firsts[1], len(self._pending)),
                    slice(firsts[2], len(self._claimed)),
                )
                continue
            kind = node.type
            can_be_chunk = types.get(kind)
            if can_be_chunk is None:
                can_be_chunk = types[kind] = is_chunk is not None and is_chunk(kind)
            # On its own, a node has no ``new`` before it.
            if (can_be_chunk and not outer_new) or node is root:
                firsts = len(self._calls), len(self._pending), len(self._claimed)
                opened.append((node_key(node), firsts))
                todo.append((None, ()))
            extract(node, source, calls, pending, claimed, outer_new)
            children = node.children
            if not children:
                continue
            if kind == "new_expression":
                first = node.child_by_field_name("constructor")
                outer_new = (*outer_new, node.start_byte)
            else:
                first = children[0] if kind in chain else None
            if first is None:
                todo.extend([(child, ()) for child in reversed(children)])
            else:
                todo.extend(
                    [
                        (child, outer_new if child == first else ())
                        for child in reversed(children)
                    ]
                )

    def within(self, node: Node) -> list[dict[str, Any]] | None:
        """Return the calls in ``node``, or None if this walk did not note its range."""
        ranges = self._ranges.get(node_key(node))
        if ranges is None:
            return None
        calls, pending, claimed = ranges
        # Drop a ``new`` without arguments only if another record is about it.
        starts = set(self._claimed[claimed])
        dropped = {
            id(call) for call in self._pending[pending] if call["start"] in starts
        }
        return [dict(call) for call in self._calls[calls] if id(call) not in dropped]


class JavaScriptMetadataExtractor(BaseMetadataExtractor):
    """JavaScript/TypeScript-specific metadata extraction implementation."""

    # The calls that ``_read_ahead`` found.
    _read_ahead_calls: _CallSites | None = None

    def __init__(self, language: str = "javascript"):
        """Initialize the JavaScript metadata extractor."""
        super().__init__(language)

    def extract_signature(self, node: Node, source: bytes) -> SignatureInfo | None:
        """Extract function/method signature information."""
        if node.type not in {
            "function_declaration",
            "method_definition",
            "arrow_function",
            "function",
            "function_expression",
            "generator_function_declaration",
        }:
            return None
        name = None
        if (
            node.type
            in {
                "function_declaration",
                "method_definition",
                "generator_function_declaration",
            }
            or node.type == "function_expression"
        ):
            name_node = self._find_child_by_type(node, "identifier")
            if name_node:
                name = self._get_node_text(name_node, source)
        if node.type == "method_definition":
            prop_name_node = self._find_child_by_type(node, "property_identifier")
            if prop_name_node:
                name = self._get_node_text(prop_name_node, source)
        parameters = []
        params_node = self._find_child_by_type(node, "formal_parameters")
        if params_node:
            parameters = self._extract_parameters(params_node, source)
        elif single := node.child_by_field_name("parameter"):
            # ``x => x`` has no parentheses.
            if self._has_name(single):
                parameters = [self._parse_parameter(single, source)]
        return_type = None
        # The field also covers ``x is T`` and ``asserts x`` annotations.
        type_annotation_node = node.child_by_field_name("return_type")
        if type_annotation_node:
            return_type = (
                self._get_node_text(
                    type_annotation_node,
                    source,
                )
                .strip(":")
                .strip()
            )
        decorators = []
        if node.parent and node.parent.type == "decorator":
            decorator_text = self._get_node_text(node.parent, source).strip(
                "@",
            )
            decorators.append(decorator_text)
        modifiers = []
        if self._has_async_modifier(node, source):
            modifiers.append("async")
        if node.type == "generator_function_declaration" or self._is_generator(
            node,
            source,
        ):
            modifiers.append("generator")
        if node.type == "method_definition":
            for child in node.children:
                if child.type in {
                    "static",
                    "private",
                    "public",
                    "protected",
                    "readonly",
                }:
                    modifiers.append(child.type)
                elif child.type == "async" and "async" not in modifiers:
                    modifiers.append("async")
        return SignatureInfo(
            name=name or "<anonymous>",
            parameters=parameters,
            return_type=return_type,
            decorators=decorators,
            modifiers=modifiers,
        )

    def extract_docstring(self, node: Node, source: bytes) -> str | None:
        """Extract JSDoc comment from a node."""
        prev_node = node.prev_sibling
        if (
            prev_node is not None
            and prev_node.type == "comment"
            and self._is_jsdoc_comment(prev_node, source)
        ):
            return self._parse_jsdoc(prev_node, source)
        comment = self._extract_leading_comment(node, source)
        if comment and comment.strip().startswith("/**"):
            return self._clean_jsdoc_comment(comment)
        return None

    def _readers(self) -> Readers:
        return {
            **super()._readers(),
            "imports": (
                frozenset({"call_expression", "import_clause", "import_statement"}),
                self._read_import,
            ),
            "definitions": (
                frozenset(
                    {
                        "class_declaration",
                        "const_declaration",
                        "formal_parameters",
                        "function_declaration",
                        "variable_declarator",
                    }
                ),
                self._read_definitions,
            ),
            "exports": (frozenset({"export_statement"}), self._read_exports),
        }

    def _read_import(self, node: Node, source: bytes) -> Iterable[str]:
        if node.type == "call_expression":
            function = self._find_child_by_type(node, "identifier")
            if function is None or self._get_node_text(function, source) != "require":
                return ()
        return self._read_stripped_text(node, source)

    def _read_ahead(
        self, node: Node, source: bytes, is_chunk: Callable[[str], bool]
    ) -> None:
        """Read the facts and calls of ``node`` and of the chunks inside it."""
        super()._read_ahead(node, source, is_chunk)
        self._read_ahead_calls = _CallSites(self, node, source, is_chunk)

    def _forget(self) -> None:
        """Drop what ``_read_ahead`` found."""
        super()._forget()
        self._read_ahead_calls = None

    def extract_imports(self, node: Node, source: bytes) -> list[str]:
        """Extract import statements used within a node."""
        return self._within("imports", node, source)

    def extract_dependencies(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols that this chunk depends on."""
        dependencies = set()
        identifiers = self._extract_identifiers(node, source)
        defined = self._extract_defined_symbols(node, source)
        dependencies = identifiers - defined
        js_builtins = {
            "console",
            "window",
            "document",
            "global",
            "process",
            "module",
            "exports",
            "require",
            "import",
            "export",
            "default",
            "undefined",
            "null",
            "this",
            "super",
            "new",
            "typeof",
            "instanceof",
            "delete",
            "void",
            "in",
            "of",
            "true",
            "false",
            "NaN",
            "Infinity",
            "Object",
            "Array",
            "String",
            "Number",
            "Boolean",
            "Function",
            "Symbol",
            "Date",
            "RegExp",
            "Error",
            "JSON",
            "Math",
            "Promise",
            "Set",
            "Map",
            "WeakSet",
            "WeakMap",
            "Proxy",
            "Reflect",
            "parseInt",
            "parseFloat",
            "isNaN",
            "isFinite",
            "alert",
            "prompt",
            "confirm",
            "setTimeout",
            "setInterval",
            "clearTimeout",
            "clearInterval",
            "addEventListener",
            "removeEventListener",
            "fetch",
            "XMLHttpRequest",
        }
        dependencies -= js_builtins
        return dependencies

    def extract_exports(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols that this chunk exports/defines."""
        exports = set()
        if node.type in {"function_declaration", "method_definition"}:
            name_node = self._find_child_by_type(node, "identifier")
            if not name_node and node.type == "method_definition":
                name_node = self._find_child_by_type(node, "property_identifier")
            if name_node:
                exports.add(self._get_node_text(name_node, source))
        elif node.type == "class_declaration":
            name_node = self._find_child_by_type(node, "identifier")
            if name_node:
                exports.add(self._get_node_text(name_node, source))
        elif node.type in {"variable_declaration", "lexical_declaration"}:
            for child in node.children:
                if child.type == "variable_declarator":
                    name_node = self._find_child_by_type(child, "identifier")
                    if name_node:
                        exports.add(self._get_node_text(name_node, source))
        self._extract_export_symbols(node, source, exports)
        return exports

    def _extract_parameters(
        self,
        params_node: Node,
        source: bytes,
    ) -> list[dict[str, Any]]:
        """Extract parameter information from formal_parameters node."""
        # ``ERROR`` and a missing name come from the recovery after a syntax error.
        return [
            self._parse_parameter(child, source)
            for child in params_node.named_children
            if child.type not in {"comment", "html_comment", "ERROR"}
            and self._has_name(child)
        ]

    @classmethod
    def _has_name(cls, param_node: Node) -> bool:
        """Whether a parameter has a name, which can be missing after an error."""
        node = cls._parameter_name(param_node)
        while node.type == "rest_pattern":
            # ``...: T`` has an ``ERROR`` before its type.
            for child in node.named_children:
                if child.type not in {"comment", "html_comment"}:
                    node = child
                    break
            else:
                return False
        return node.type != "ERROR" and node.end_byte > node.start_byte

    @staticmethod
    def _parameter_name(param_node: Node) -> Node:
        """Return the name or pattern: ``pattern`` or, in JavaScript, ``left``."""
        field = param_node.child_by_field_name
        return field("pattern") or field("left") or param_node

    def _parse_parameter(self, param_node: Node, source: bytes) -> dict[str, Any]:
        """Parse a single parameter node."""
        name = self._get_node_text(self._parameter_name(param_node), source)
        if param_node.type == "optional_parameter":
            name += "?"
        field = param_node.child_by_field_name
        type_node = field("type")
        default_node = field("value") or field("right")
        return {
            "name": name,
            "type": (
                self._get_node_text(type_node, source).strip(":").strip()
                if type_node
                else None
            ),
            "default": (
                self._get_node_text(default_node, source) if default_node else None
            ),
        }

    def _has_async_modifier(self, node: Node, source: bytes) -> bool:
        """Check if function has async modifier."""
        prev_sibling = node.prev_sibling
        if prev_sibling is not None and prev_sibling.type == "async":
            return True
        text = self._get_node_text(node, source)
        return text.strip().startswith("async ")

    def _is_generator(self, node: Node, source: bytes) -> bool:
        """Check if function is a generator."""
        return (
            node.type == "generator_function_declaration"
            or "*" in self._get_node_text(node, source)[:20]
        )

    def _is_jsdoc_comment(self, node: Node, source: bytes) -> bool:
        """Check if comment is JSDoc format."""
        text = self._get_node_text(node, source)
        return text.strip().startswith("/**") and text.strip().endswith("*/")

    def _parse_jsdoc(self, comment_node: Node, source: bytes) -> str:
        """Parse JSDoc comment."""
        text = self._get_node_text(comment_node, source)
        return self._clean_jsdoc_comment(text)

    @staticmethod
    def _clean_jsdoc_comment(comment: str) -> str:
        """Clean JSDoc comment text."""
        lines = comment.strip().split("\n")
        cleaned = []
        for line in lines:
            stripped_line = line.strip()
            if stripped_line in {"/**", "*/"}:
                continue
            if stripped_line.startswith("*"):
                stripped_line = stripped_line[1:].strip()
            cleaned.append(stripped_line)
        return "\n".join(cleaned).strip()

    def _extract_defined_symbols(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols defined within this node."""
        return set(self._within("definitions", node, source))

    def _read_definitions(self, node: Node, source: bytes) -> Iterable[str]:
        """Read the symbols that this node itself defines."""
        if node.type != "formal_parameters":
            yield from self._read_child(node, source, "identifier")
            return
        for parameter in node.children:
            if parameter.type == "identifier":
                yield self._get_node_text(parameter, source)

    def _read_exports(self, node: Node, source: bytes) -> Iterable[str]:
        exports: set[str] = set()
        self._process_export_statement(node, source, exports)
        return exports

    def _extract_export_symbols(self, node: Node, source: bytes, exports: set[str]):
        """Extract exported symbols."""
        exports.update(self._within("exports", node, source))

    def _process_export_statement(self, node: Node, source: bytes, exports: set[str]):
        """Process an export statement node."""
        for child in node.children:
            if child.type in {"function_declaration", "class_declaration"}:
                self._add_declared_export(child, source, exports)
            elif child.type == "lexical_declaration":
                self._process_lexical_declaration_exports(child, source, exports)

    def _add_declared_export(self, node: Node, source: bytes, exports: set[str]):
        """Add a function or class declaration export."""
        name_node = self._find_child_by_type(node, "identifier")
        if name_node:
            exports.add(self._get_node_text(name_node, source))

    def _process_lexical_declaration_exports(
        self,
        node: Node,
        source: bytes,
        exports: set[str],
    ):
        """Process exports from lexical declarations."""
        for declarator in node.children:
            if declarator.type != "variable_declarator":
                continue

            id_node = self._find_child_by_type(declarator, "identifier")
            if id_node:
                exports.add(self._get_node_text(id_node, source))

    def extract_calls(self, node: Node, source: bytes) -> list[dict[str, Any]]:
        """Extract function/method calls with their byte spans."""
        ahead = self._read_ahead_calls
        found = None if ahead is None else ahead.within(node)
        if found is None:
            found = _CallSites(self, node, source).within(node)
        return found or []

    def _extract_calls_at(
        self,
        node: Node,
        source: bytes,
        calls: list,
        pending: list[dict[str, Any]],
        claimed: _Claimed,
        outer_new: tuple[int, ...],
    ) -> None:
        """Extract the calls that ``node`` itself is, without those of its children.

        ``outer_new`` has the start of each ``new`` directly before ``node``.
        ``pending`` gets each constructor record that seems to have its arguments
        further out, and ``claimed`` the start of each ``new`` that receives some.
        """
        kind = node.type
        if kind == "call_expression":
            call_info = self._extract_js_call_info(node, source, outer_new)
            if call_info:
                calls.append(call_info)
                if call_info["type"] == "tagged_template":
                    # ``new f!`x``` constructs the result of the template call.
                    claimed.update(self._callee(node)[1])
        elif kind == "new_expression":
            call_info, is_pending = self._extract_constructor_site(
                node, source, outer_new, claimed
            )
            if call_info:
                calls.append(call_info)
                if is_pending:
                    pending.append(call_info)
            if (
                node.child_by_field_name("arguments") is not None
                and (callee := node.child_by_field_name("constructor")) is not None
                and (
                    position := (
                        callee.start_byte
                        if self._constructs_a_template(node)
                        else self._first_boundary(callee, source)
                    )
                )
                is not None
            ):
                # ``new a + b!(x)`` calls ``b``.
                call_info = self._call_after_boundary(node, source, position)
                if call_info:
                    if call_info["type"] == "constructor":
                        claimed.add(call_info["start"])
                    calls.append(call_info)

        elif (
            kind == "ERROR" and (found := self._constructor_in_error(node)) is not None
        ):
            new, constructor = found
            call_info = self._constructor_record(
                new, constructor, constructor.end_byte, source
            )
            if call_info:
                calls.append(call_info)

        elif kind == "decorator":
            expr = self._single_expression(node)
            if (
                expr is not None
                and not expr.has_error
                # JavaScript can recover ``@a?.b`` as ``@a`` followed by an error.
                and not source.startswith(b"?.", after_js_trivia(source, expr.end_byte))
                and self._decorator_name(expr)
            ):
                calls.append(
                    {
                        "name": self._extract_member_name(expr, source),
                        "start": node.start_byte,
                        "end": node.end_byte,
                        "type": "decorator",
                        "raw_reference": self._get_node_text(expr, source),
                        "callee_start": expr.start_byte,
                        "callee_end": expr.end_byte,
                    }
                )

        # Also handle tagged template literals (e.g., styled.div`...`)
        elif kind == "tagged_template_expression":
            tag_node = node.children[0] if node.children else None
            if tag_node:
                name = self._extract_member_name(tag_node, source)
                if name:
                    calls.append(
                        {
                            "name": name,
                            "start": node.start_byte,
                            "end": node.end_byte,
                            "type": "tagged_template",
                            "raw_reference": self._get_node_text(tag_node, source),
                            "callee_start": tag_node.start_byte,
                            "callee_end": tag_node.end_byte,
                        },
                    )

    def _extract_constructor_site(
        self,
        node: Node,
        source: bytes,
        outer_new: tuple[int, ...],
        claimed: _Claimed,
    ) -> tuple[dict[str, Any] | None, bool]:
        """Return the record of a ``new``, and whether outer arguments may be its own."""
        constructor = node.child_by_field_name("constructor")
        if constructor is None or self._constructs_a_template(node):
            return None, False
        types = node.child_by_field_name("type_arguments")
        boundaries = self._callee_boundaries(constructor, source, constructed=True)
        end = node.end_byte
        pending = False
        if boundaries:
            constructor, end, inside_new, _ = boundaries[-1]
            if inside_new:
                return None, False
        elif types is not None and not are_type_arguments(types, source):
            end = constructor.end_byte
        elif node.child_by_field_name("arguments") is not None:
            start = self._callee_start(node, outer_new)[1]
            if start is not None:
                claimed.add(start)
            return self._extract_js_call_info(node, source, outer_new), False
        elif (
            self._constructs_new(constructor)
            # ``new new A()()!.d`` reads ``d`` from what both construct.
            or self._callee_start(node, ())[1] is None
        ):
            return None, False
        else:
            pending_end = self._pending_constructor_end(node, source)
            if pending_end is not None:
                end = pending_end
                pending = True
            elif types is not None:
                # Arguments after ``new a<T>`` are its own, so what follows here
                # makes ``<`` a comparison.
                end = constructor.end_byte
            else:
                pending = True
        return self._constructor_record(node, constructor, end, source), pending

    def _constructor_record(
        self, new: Node, constructor: Node, end: int, source: bytes
    ) -> dict[str, Any] | None:
        constructor = self._without_non_null(constructor)
        start = constructor.start_byte
        name = self._extract_member_name(constructor, source, constructor=True)
        if (
            not name
            and new.type == "new_expression"
            and (wrapped := self._wrapped_name(constructor)) is not None
        ):
            constructor, start = wrapped
            name = self._extract_member_name(constructor, source, constructor=True)
        if not name or (constructor.type == "identifier" and name == "new"):
            return None
        return {
            "name": f"new {name}",
            "start": new.start_byte,
            "end": end,
            "type": "constructor",
            "raw_reference": source[start : constructor.end_byte].decode("utf-8"),
            "callee_start": start,
            "callee_end": constructor.end_byte,
        }

    @classmethod
    def _first_boundary(cls, callee: Node, source: bytes) -> int | None:
        """Return where the rest of a constructor's callee starts, if it ends early."""
        boundaries = cls._callee_boundaries(callee, source, constructed=True)
        return boundaries[0][3] if boundaries else None

    @staticmethod
    def _constructor_in_error(error: Node) -> tuple[Node, Node] | None:
        """Return ``new`` and ``a`` of ``new a as T`` if the grammar has it in an error.

        It does if the next line starts with ``[``, ``<`` or a template. ``new`` can
        stand in the error or before it, there also as an identifier.
        """
        if error.type != "ERROR":
            return None
        casts = {"as_expression", "satisfies_expression"}
        nodes = [child for child in error.children if child.type != "comment"]
        for index, node in enumerate(nodes):
            operand = node
            while operand.type not in casts and operand.children:
                operand = operand.children[0]
            if operand.type in casts:
                while operand.type in casts:
                    operand = operand.children[0]
            elif index + 1 < len(nodes) and nodes[index + 1].type in {
                "as",
                "satisfies",
            }:
                operand = node
            else:
                continue
            new = nodes[index - 1] if index else error.prev_sibling
            while new is not None and new.type == "comment":
                new = new.prev_sibling
            while new is not None and new.children:
                new = new.children[-1]
            if new is not None and new.text == b"new":
                return new, operand
        return None

    @classmethod
    def _constructs_a_template(cls, node: Node) -> bool:
        """Whether ``node`` is ``new a as T`` with a template on the next line."""
        return any(cls._constructor_in_error(child) for child in node.children)

    @classmethod
    def _constructs_new(cls, constructor: Node) -> bool:
        """Whether the callee of ``new`` starts with a ``new`` without arguments."""
        while constructor.type in cls._CHAIN:
            constructor = constructor.children[0]
        return cls._constructor(constructor) is not None

    def _extract_js_call_info(
        self,
        call_node: Node,
        source: bytes,
        outer_new: tuple[int, ...] = (),
    ) -> dict[str, Any] | None:
        """Extract information from a JavaScript call expression."""
        if not call_node.children:
            return None
        if call_node.type == "call_expression":
            types = call_node.child_by_field_name("type_arguments")
            if types is not None and not are_type_arguments(types, source):
                return None
            boundaries = self._callee_boundaries(
                call_node.children[0], source, constructed=bool(outer_new)
            )
            if boundaries:
                return self._call_after_boundary(call_node, source, boundaries[0][3])
        start, constructor_start = self._callee_start(call_node, outer_new)
        if constructor_start is not None and call_node.type != "new_expression":
            return None
        func_node, skipped_new = self._callee(call_node)
        callee_start = start
        reference = source[start : func_node.end_byte].decode("utf-8")

        # Extract the function name
        name = None
        call_type = "function"

        if constructor_start is not None:
            constructor_name = self._extract_member_name(
                func_node, source, constructor=True
            )
            name = f"new {constructor_name}" if constructor_name else None
            call_type = "constructor"
        elif func_node.type == "identifier":
            name = self._get_node_text(func_node, source)
        elif func_node.type == "member_expression":
            name = self._extract_member_name(func_node, source)
            call_type = "method"
        elif call_node.type != "new_expression" and self._is_call_result(
            func_node, (*outer_new, *skipped_new)
        ):
            # Keep the full callee spelling, including parentheses and comments.
            name = reference
        elif func_node.type == "super":
            name = "super"
            call_type = "super"

        if self._is_template_call(call_node):
            call_type = "tagged_template"

        if not name:
            wrapped = self._wrapped_name(func_node)
            if wrapped is None:
                return None
            func_node, callee_start = wrapped
            name = self._extract_member_name(func_node, source)
            if not name:
                return None
            reference = source[callee_start : func_node.end_byte].decode("utf-8")
            if constructor_start is not None:
                name = f"new {name}"
            elif (
                call_type != "tagged_template" and func_node.type == "member_expression"
            ):
                call_type = "method"

        return {
            "name": name,
            "start": start if constructor_start is None else constructor_start,
            "end": call_node.end_byte,
            "type": call_type,
            "raw_reference": reference,
            "callee_start": callee_start,
            "callee_end": func_node.end_byte,
        }

    def _call_after_boundary(
        self, call_node: Node, source: bytes, position: int
    ) -> dict[str, Any] | None:
        """Return the call in ``(x).b()`` or ``b(x)`` after the end of a callee."""
        callee = call_node.child_by_field_name("constructor") or call_node.children[0]
        while (
            inner := (
                callee.children[0]
                if callee.type == "non_null_expression"
                else self._operand(callee)
            )
        ) is not None:
            callee = inner
        first = callee
        while first.type in self._CHAIN and first.type != "call_expression":
            first = first.children[0]
        constructed = self._constructor(first)
        if constructed is not None and first.start_byte >= position:
            # ``new new a() + new b!.d!()`` constructs ``b!.d``.
            name = self._extract_member_name(callee, source, constructor=True)
            if not name:
                return None
            return {
                "name": f"new {name}",
                "start": first.start_byte,
                "end": call_node.end_byte,
                "type": "constructor",
                "raw_reference": source[
                    constructed.start_byte : callee.end_byte
                ].decode("utf-8"),
                "callee_start": constructed.start_byte,
                "callee_end": callee.end_byte,
            }
        name = self._extract_member_name(callee, source)
        if not name:
            return None
        call_type = "function" if callee.type == "identifier" else "method"
        start = self._operand_start(call_node, source, position)
        if start is None:
            return None
        first = callee if call_type == "function" else callee.children[0]
        if start >= first.end_byte:
            return None
        start = max(start, callee.start_byte)
        return {
            "name": name,
            "start": start,
            "end": call_node.end_byte,
            "type": (
                "tagged_template" if self._is_template_call(call_node) else call_type
            ),
            "raw_reference": source[start : callee.end_byte].decode("utf-8"),
            "callee_start": start,
            "callee_end": callee.end_byte,
        }

    @staticmethod
    def _operand_start(call_node: Node, source: bytes, position: int) -> int | None:
        """Skip the operators and type assertions before an operand."""
        start = after_js_trivia(source, position)
        while True:
            if (prefix := _PREFIX_OPERATOR.match(source, start)) is not None:
                start = prefix.end()
            elif source[start : start + 1] == b"<":
                # A type assertion, ``a<T><U>(x).b()``.
                angle = call_node.descendant_for_byte_range(start, start + 1)
                types = None if angle is None else angle.parent
                if types is None or types.type != "type_arguments":
                    return None
                start = types.end_byte
            else:
                return start
            start = after_js_trivia(source, start)

    @classmethod
    def has_no_callee(cls, node: Node, source: bytes) -> bool:
        """Whether apparent arguments are an operand, as in ``a as T < b > (c)``."""
        arguments = node.child_by_field_name("arguments")
        if arguments is None or node.type not in {"call_expression", "new_expression"}:
            return False
        if (cut := cls._boundary(node, source)) is not None:
            position = cut[1]
        else:
            callee = node.child_by_field_name("constructor") or node.children[0]
            boundaries = cls._callee_boundaries(
                callee, source, constructed=node.type == "new_expression"
            )
            if not boundaries:
                return False
            position = boundaries[0][3]
        start = cls._operand_start(node, source, position)
        return start is not None and start >= arguments.start_byte

    # What can follow a callee: a call, a member, or ``!``.
    _CHAIN = frozenset(
        {
            "call_expression",
            "member_expression",
            "non_null_expression",
            "subscript_expression",
        }
    )

    _INFIX = frozenset({"as_expression", "binary_expression", "satisfies_expression"})

    @classmethod
    def called_node(cls, call_node: Node) -> Node:
        """Return the callee of a call as TypeScript reads it.

        The grammar reads ``await f<T>(x)`` as ``(await f)<T>(x)``, and
        ``a + f<T>(x)`` as ``(a + f)<T>(x)``. TypeScript calls ``f`` first.
        The callee of ``f!(x)`` is ``f``, and the grammar reads ``!f!(x)`` as
        ``((!f)!)(x)``. ``new f!`x``` calls ``f`` and constructs the result.
        """
        return cls._called_after_new(call_node) or cls._callee(call_node)[0]

    @classmethod
    def is_call(cls, node: Node) -> bool:
        """Whether ``node`` is a call, also if the grammar has it as ``new a + f!(x)``."""
        return node.type == "call_expression" or (
            cls._called_after_new(node) is not None
        )

    @classmethod
    def _called_after_new(cls, node: Node) -> Node | None:
        """Return ``f`` if the grammar reads ``new a + f!(x)`` as ``new ((a + f)!)(x)``."""
        if node.type != "new_expression" or not node.child_by_field_name("arguments"):
            return None
        callee = node.child_by_field_name("constructor")
        if callee is None or callee.type != "non_null_expression":
            return None
        callee = cls._without_non_null(callee)
        return cls._asserted(callee) if callee.type in cls._INFIX else None

    @classmethod
    def _callee(cls, call_node: Node) -> tuple[Node, list[int]]:
        """Return the callee, and the start of each ``new`` between it and the call."""
        node = cls._without_operators(call_node)
        skipped_new = []
        if call_node.type == "new_expression" or cls._is_template_call(call_node):
            while (constructor := cls._constructor(node)) is not None:
                skipped_new.append(node.start_byte)
                node = cls._asserted(constructor)
        return node, skipped_new

    @staticmethod
    def _constructor(node: Node) -> Node | None:
        """Return what ``new`` without arguments constructs."""
        if node.type != "new_expression" or node.child_by_field_name("arguments"):
            return None
        return node.child_by_field_name("constructor")

    @classmethod
    def _without_operators(cls, call_node: Node) -> Node:
        """Return the callee of a call without an operator or ``!`` around it."""
        if (constructor := call_node.child_by_field_name("constructor")) is not None:
            return cls._without_non_null(constructor)
        node = call_node.children[0]
        type_arguments = call_node.child_by_field_name("type_arguments")
        if type_arguments:
            is_call = not cls._is_no_type(type_arguments)
        else:
            is_call = node.type == "non_null_expression"
        return cls._asserted(node) if is_call else node

    @staticmethod
    def _is_template_call(call_node: Node) -> bool:
        return any(child.type == "template_string" for child in call_node.children[1:])

    @classmethod
    def call_of(cls, node: Node) -> Node | None:
        """Return the call whose callee is ``node``, as TypeScript reads it."""
        outer = node
        # The scope analysis passes ``<T>f!`` for ``f``.
        while node.type in {"non_null_expression", "type_assertion"}:
            node = cls._operand(node) or node.children[0]
        while (parent := outer.parent) is not None:
            if cls.is_call(parent):
                return parent if cls.called_node(parent) == node else None
            if parent.type != "non_null_expression" and outer not in {
                cls._operand(parent),
                cls._constructor(parent),
            }:
                return None
            outer = parent
        return None

    @classmethod
    def _asserted(cls, node: Node) -> Node:
        """Return what ``!`` after an expression, or a call with types, applies to."""
        # Comparisons that are only calls with types if their callee takes some. The
        # search goes on in the callee of the last one.
        undecided: list[Node] = []
        while True:
            if node.type == "non_null_expression":
                node = node.children[0]
                continue
            if (callee := cls._callee_before_types(node)) is not None:
                undecided.append(node)
                node = callee
                continue
            if node.type == "binary_expression":
                operand = node.child_by_field_name("right")
            else:
                operand = cls._operand(node)
            while operand is None and undecided:
                takes_types = cls._takes_types(node)
                node = undecided.pop()
                if not takes_types:
                    operand = node.child_by_field_name("right")
            if operand is None:
                return node
            node = operand

    @classmethod
    def _operand(cls, node: Node) -> Node | None:
        """Return the last operand if an operator or ``<T>`` stands before it."""
        if node.type == "binary_expression":
            if cls._types_as_comparison(node) is not None:
                return None
            return node.child_by_field_name("right")
        if node.type in {
            "await_expression",
            "type_assertion",
            "unary_expression",
        } or (
            # Not ``a++``.
            node.type == "update_expression"
            and not node.children[0].is_named
        ):
            for child in reversed(node.named_children):
                if child.type not in {"comment", "html_comment"}:
                    return child
        return None

    @staticmethod
    def _is_no_type(type_arguments: Node) -> bool:
        """Whether apparent type arguments contain what TypeScript has in no type.

        The grammar also accepts a call other than an import, an optional chain and
        a unary plus. So ``a < typeof f(x) > (b)`` and ``a < +1 > (b)`` compare.
        A computed property name in a type can contain any expression.
        """
        # A long union is a deep tree, so do not recurse.
        nodes = [type_arguments]
        while nodes:
            node = nodes.pop()
            if node.type == "?.":
                return True
            children = node.children
            if children:
                first = children[0].type
                if (node.type == "call_expression" and first != "import") or (
                    node.type == "unary_expression" and first == "+"
                ):
                    return True
                nodes.extend(
                    child
                    for child in children
                    if child.type != "computed_property_name"
                )
        return False

    @classmethod
    def _callee_start(
        cls, call_node: Node, outer_new: tuple[int, ...]
    ) -> tuple[int, int | None]:
        """Find where a callee starts and which preceding ``new`` receives the arguments.

        An operator before the first call is not part of the callee. Arguments belong
        to the last ``new`` that has none yet. An older grammar can read
        ``new a!.b(x)`` as ``((new a)!).b(x)``. TypeScript constructs ``a!.b``.
        A template belongs to the callee: ``new a!.b`x`(y)`` calls ``a!.b`` with it.
        """
        starts = list(outer_new)
        if call_node.type == "new_expression":
            starts.append(call_node.start_byte)
        arguments = 0
        node = cls._without_operators(call_node)
        while node.children:
            if node.type == "call_expression":
                arguments += not cls._is_template_call(node)
                node = cls._without_operators(node)
            elif node.type == "new_expression":
                starts.append(node.start_byte)
                arguments += node.child_by_field_name("arguments") is not None
                node = node.child_by_field_name("constructor") or node.children[0]
            elif node.type in {"non_null_expression", "type_assertion"}:
                node = cls._asserted(node)
            elif node.type in cls._CHAIN:
                node = node.children[0]
            else:
                break
        starts.append(node.start_byte)
        without_arguments = max(0, len(starts) - 1 - arguments)
        return (
            starts[without_arguments],
            (
                starts[without_arguments - 1]
                if without_arguments > 0 and not cls._is_template_call(call_node)
                else None
            ),
        )

    @classmethod
    def _is_call_result(cls, node: Node, outer_new: tuple[int, ...]) -> bool:
        parenthesized = node.type == "parenthesized_expression"
        while node.type == "parenthesized_expression":
            inner = cls._single_expression(node)
            if inner is None:
                return False
            node = inner
        if node.type != "call_expression":
            return False
        start, constructor_start = cls._callee_start(
            node, () if parenthesized else outer_new
        )
        if constructor_start is not None:
            return False
        # ``(await f<T>())`` is the result of ``await``, not of the call.
        return not parenthesized or start == node.start_byte

    @staticmethod
    def _single_expression(node: Node) -> Node | None:
        children = [
            child
            for child in node.named_children
            if child.type not in {"comment", "html_comment"}
        ]
        return children[0] if len(children) == 1 else None

    _OPERATIONS = frozenset(
        {
            "arrow_function",
            "as_expression",
            "assignment_expression",
            "augmented_assignment_expression",
            "await_expression",
            "binary_expression",
            "satisfies_expression",
            "sequence_expression",
            "ternary_expression",
            "unary_expression",
            "update_expression",
            "yield_expression",
        }
    )

    @classmethod
    def _wrapped_name(cls, node: Node) -> tuple[Node, int] | None:
        """Read a name inside parentheses and erased TypeScript wrappers.

        The number is where the name starts. That can be after the start of the node.
        """
        if node.type != "parenthesized_expression" or node.has_error:
            return None
        while node.type in {
            "parenthesized_expression",
            "non_null_expression",
            "as_expression",
            "satisfies_expression",
            "type_assertion",
            "instantiation_expression",
        }:
            if node.type in {"parenthesized_expression", "non_null_expression"}:
                inner = cls._single_expression(node)
            elif node.type == "type_assertion":
                inner = cls._operand(node)
            else:
                inner = next(
                    (child for child in node.named_children if child.type != "comment"),
                    None,
                )
            if inner is None:
                return None
            node = inner
        if node.type == "identifier":
            return node, node.start_byte
        if node.type != "member_expression":
            return None
        # The grammar reads ``x && o!.f`` as a member of ``x && o``, and ``<T>o!.f`` as
        # one of ``<T>o``.
        base: Node | None = node
        start = node.start_byte
        while base is not None:
            if base.type in {
                "member_expression",
                "non_null_expression",
                "subscript_expression",
                "call_expression",
                "instantiation_expression",
            }:
                base = base.children[0]
            elif base.type == "type_assertion":
                base = cls._operand(base)
                start = node.start_byte if base is None else base.start_byte
            else:
                break
        return None if base is None or base.type in cls._OPERATIONS else (node, start)

    @staticmethod
    def _decorator_name(node: Node) -> bool:
        while node.type == "member_expression":
            prop = node.child_by_field_name("property")
            receiver = node.child_by_field_name("object")
            if (
                prop is None
                or prop.type != "property_identifier"
                or receiver is None
                or node.child_by_field_name("optional_chain") is not None
            ):
                return False
            node = receiver
        return node.type == "identifier" and not node.is_missing

    @staticmethod
    def _without_non_null(node: Node) -> Node:
        while node.type == "non_null_expression":
            node = node.children[0]
        return node

    @classmethod
    def _pending_constructor_end(cls, node: Node, source: bytes) -> int | None:
        """Follow postfix syntax that the grammar attached outside a pending `new`."""
        end = node.end_byte
        while (parent := node.parent) is not None:
            constructed = parent.type == "new_expression"
            if constructed:
                if node != parent.child_by_field_name("constructor"):
                    break
            elif parent.type not in cls._CHAIN or node != parent.children[0]:
                break
            if (cut := cls._boundary(parent, source)) is not None:
                return cut[0]
            if parent.type == "call_expression" or (
                constructed and parent.child_by_field_name("arguments") is not None
            ):
                return None
            if constructed:
                if (types := parent.child_by_field_name("type_arguments")) is not None:
                    end = types.end_byte
            elif parent.type == "non_null_expression":
                end = parent.end_byte
            node = parent
        return end

    @classmethod
    def _callee_boundaries(
        cls, node: Node, source: bytes, *, constructed: bool
    ) -> list[tuple[Node, int, bool, int]]:
        """Find the operands in a callee that the next token does not continue.

        Returns for each the operand, its end, whether a ``new`` inside the callee
        is about it, and where the rest starts. The last one is the first in the
        source. The grammar puts ``!`` around ``a + b`` in ``new a + b!``, but
        ``new`` is only about ``a``.
        """
        found = []
        for operand, end, inside_new, rest in cls._callee_operands(
            node, source, constructed=constructed
        ):
            # ``new a + b<T>!(x).c()`` calls ``(x).c``.
            while not isinstance(rest, int):
                right = cls._callee_operands(rest, source, constructed=False)
                rest = right[0][3] if right else rest.start_byte
            found.append((operand, end, inside_new, rest))
        return found

    @classmethod
    def _callee_operands(
        cls, node: Node, source: bytes, *, constructed: bool
    ) -> list[tuple[Node, int, bool, int | Node]]:
        """Find what `_callee_boundaries` returns.

        Instead of where the rest starts, there can be the operand that has the rest.
        """
        found: list[tuple[Node, int, bool, int | Node]] = []
        inside_new = False
        while node.children:
            operand = node.children[0]
            if node.type == "new_expression":
                constructor = node.child_by_field_name("constructor")
                if constructor is None:
                    break
                inside_new = constructed = True
                operand = constructor
            elif (types := cls._types_as_comparison(node)) is not None:
                node = types
                continue
            elif node.type in cls._INFIX and constructed:
                last = node.children[-1]
                while last.type in cls._INFIX:
                    last = last.children[-1]
                found.append((operand, operand.end_byte, inside_new, last))
                node = operand
                continue
            elif (last_operand := cls._operand(node)) is not None:
                # The grammar reads ``await f<T>(x)`` as ``(await f)<T>(x)``.
                node = last_operand
                continue
            elif node.type not in cls._CHAIN and (
                node.type != "instantiation_expression"
            ):
                break
            if (cut := cls._boundary(node, source)) is not None:
                found.append((operand, cut[0], inside_new, cut[1]))
            node = operand
        return found

    @classmethod
    def _types_as_comparison(cls, node: Node) -> Node | None:
        """Return ``f`` for ``f<T>`` and ``[b]`` on the next line.

        The grammar compares there. In TypeScript a line terminator after ``>`` makes
        ``<T>`` type arguments, and ``[b]`` reads an element of ``f<T>``.
        """
        callee = cls._callee_before_types(node)
        if callee is None or not cls._takes_types(cls._asserted(callee)):
            return None
        return callee

    @staticmethod
    def _takes_types(callee: Node) -> bool:
        return callee.type not in _TAKES_NO_TYPES and (
            callee.child_by_field_name("type_arguments") is None
            or callee.child_by_field_name("arguments") is not None
        )

    @staticmethod
    def _callee_before_types(node: Node) -> Node | None:
        """Return ``f`` for ``f<T>`` and ``[b]``, whether ``f`` takes types or not."""
        if node.type != "binary_expression" or len(node.children) != 3:
            return None
        inner, operator, element = node.children
        if (
            operator.type == ">"
            and element.type == "array"
            and operator.end_point.row != element.start_point.row
            and inner.type == "binary_expression"
            and [child.type for child in inner.children[1:]] == ["<", "identifier"]
        ):
            return inner.children[0]
        return None

    @staticmethod
    def _boundary(node: Node, source: bytes) -> tuple[int, int] | None:
        """Where the operand of ``node`` ends if the rest of ``node`` is not about it.

        A line terminator before ``!`` ends it, and so does ``<`` in a comparison.
        A cast takes no arguments.
        The second number is where the rest starts.
        """
        if node.type == "non_null_expression":
            end = node.children[0].end_byte
            bang = node.children[-1]
            if (
                bang.type == "!"
                and not bang.is_missing
                and has_js_line_terminator(source[end : bang.start_byte])
            ):
                return end, bang.start_byte
            return None
        types = node.child_by_field_name("type_arguments")
        if types is None and node.type == "call_expression":
            cast, rest = node.children[0], node.children[1]
            if cast.type == "non_null_expression" and cast.children[-1].is_missing:
                # The grammar needs a ``!`` before a template here.
                cast = cast.children[0]
            if cast.type not in {"as_expression", "satisfies_expression"}:
                return None
            last = type_break(cast.children[-1], source, cast.end_byte)
            if last is None:
                return cast.end_byte, rest.start_byte
            end = previous_end(last) or last.start_byte
            if last.type == "<" and last.parent is not None:
                end = previous_end(last.parent) or last.start_byte
                return end, last.parent.end_byte
            return end, last.start_byte
        if types is None or are_type_arguments(types, source):
            return None
        before = previous_end(types)
        return None if before is None else (before, types.end_byte)

    def _extract_member_name(
        self, member_node: Node, source: bytes, *, constructor: bool = False
    ) -> str | None:
        """Extract the full name from a member expression."""
        if member_node.type == "identifier":
            return self._get_node_text(member_node, source)

        if member_node.type != "member_expression":
            return None

        parts = []
        current = member_node

        while current and current.type == "member_expression":
            # Get the property name
            property_node = None
            for child in current.children:
                if (
                    child.type == "property_identifier"
                    # The method that is called, as in ``this.#load()``.
                    or child.type == "private_property_identifier"
                    and current == member_node
                    or (child.type == "identifier" and child != current.children[0])
                ):
                    property_node = child
                    break

            if property_node:
                parts.append(self._get_node_text(property_node, source))

            # Move to the object part
            current = current.children[0] if current.children else None
            if constructor and current is not None:
                current = self._without_non_null(current)
                if (constructed := self._constructor(current)) is not None:
                    current = self._without_non_null(constructed)

        # Get the base object
        if current and current.type == "identifier":
            parts.append(self._get_node_text(current, source))

        parts.reverse()
        return ".".join(parts) if parts else None


class JavaScriptComplexityAnalyzer(BaseComplexityAnalyzer):
    """JavaScript/TypeScript-specific complexity analysis."""

    def __init__(self):
        super().__init__("javascript")

    def _get_decision_point_types(self) -> set[str]:
        """Get JavaScript-specific decision point types."""
        base = super()._get_decision_point_types()
        js_specific = {
            "if_statement",
            "else_clause",
            "while_statement",
            "for_statement",
            "for_in_statement",
            "for_of_statement",
            "do_statement",
            "switch_statement",
            "case_clause",
            "try_statement",
            "catch_clause",
            "finally_clause",
            "conditional_expression",
            "binary_expression",
            "logical_expression",
        }
        return base.union(js_specific)

    def _get_cognitive_complexity_factors(self) -> dict[str, int]:
        """Get JavaScript-specific cognitive complexity factors."""
        base = super()._get_cognitive_complexity_factors()
        js_specific = {
            "if_statement": 1,
            "else_clause": 0,
            "while_statement": 1,
            "for_statement": 1,
            "for_in_statement": 1,
            "for_of_statement": 1,
            "do_statement": 1,
            "switch_statement": 1,
            "case_clause": 0,
            "try_statement": 1,
            "catch_clause": 1,
            "finally_clause": 0,
            "conditional_expression": 1,
            "binary_expression": 0,
            "logical_expression": 1,
            "arrow_function": 0,
            "recursive_call": 1,
        }
        return {**base, **js_specific}

    @staticmethod
    def _increases_nesting(node_type: str) -> bool:
        """Check if JavaScript node type increases nesting."""
        return node_type in {
            "if_statement",
            "while_statement",
            "for_statement",
            "for_in_statement",
            "for_of_statement",
            "do_statement",
            "switch_statement",
            "try_statement",
            "function_declaration",
            "function_expression",
            "arrow_function",
            "method_definition",
            "class_declaration",
            "block_statement",
        }

    @staticmethod
    def _is_comment_line(line: str) -> bool:
        """Check if line is a JavaScript comment."""
        line = line.strip()
        return (
            line.startswith(("//", "/*", "*"))
            or line.endswith(
                "*/",
            )
            or line == "*/"
        )
