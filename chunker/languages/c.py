from __future__ import annotations

from typing import TYPE_CHECKING

from .base import LanguageConfig, language_config_registry
from .plugin_base import LanguagePlugin

if TYPE_CHECKING:
    from tree_sitter import Node

    from chunker.types import CodeChunk

_NAME_TYPES = frozenset(
    {
        "identifier",
        "field_identifier",
        "type_identifier",
        "operator_name",
        "destructor_name",
    },
)
# Nodes around a name: `A::f`, `f<int>`, `x.template f<int>`.
_NAME_WRAPPERS = frozenset(
    {
        "qualified_identifier",
        "template_function",
        "template_method",
        "dependent_name",
    },
)
_TEMPLATE_HEAD = frozenset({"template_parameter_list", "requires_clause", "comment"})


def _text(source: bytes, start: int, end: int) -> str:
    """Return source text with each run of whitespace as one space."""
    return " ".join(source[start:end].decode("utf-8", errors="ignore").split())


def _inner_declarator(node: Node) -> Node | None:
    """Return the declarator or name inside a declarator."""
    inner = node.child_by_field_name("declarator")
    if inner is not None:
        return inner
    # Reference, parenthesized and attributed declarators have no such field.
    return next(
        (
            child
            for child in node.named_children
            if child.type.endswith("_declarator")
            or child.type in _NAME_TYPES
            or child.type in _NAME_WRAPPERS
        ),
        None,
    )


def _declared_name(node: Node, source: bytes) -> tuple[str | None, bool]:
    """Return the name that a definition declares, and if it is a function's."""
    is_function = False
    current = node.child_by_field_name("declarator")
    while current is not None:
        if current.type in _NAME_TYPES:
            return _text(source, current.start_byte, current.end_byte), is_function
        if current.type == "operator_cast":
            # `operator bool() const`: the name ends before the parameters.
            end = current.end_byte
            part = current.child_by_field_name("declarator")
            while part is not None:
                parameters = part.child_by_field_name("parameters")
                if parameters is not None:
                    end = parameters.start_byte
                part = part.child_by_field_name("declarator")
            return _text(source, current.start_byte, end), True
        if current.type in _NAME_WRAPPERS:
            current = current.child_by_field_name("name")
            continue
        inner = _inner_declarator(current)
        if current.type == "function_declarator":
            is_function = True
            if inner is not None and inner.type == "function_declarator":
                # No function returns a function: `FN(name)(int x) {` is a macro
                # call. As a member, `T (WINAPI *cb)(int);` looks the same.
                if node.type != "function_definition":
                    return None, True
                return _text(source, inner.start_byte, inner.end_byte), True
        current = inner
    return None, is_function


def _macro_call(node: Node, source: bytes) -> str | None:
    """Return the macro call that stands for the head of a function definition.

    ``TEST(Suite, Case) {`` looks like a function named ``TEST``. The arguments
    are part of the name, as they tell the definitions in one file apart.
    """
    declarator = node.child_by_field_name("declarator")
    type_node = node.child_by_field_name("type")
    if declarator is None:
        return None
    if type_node is not None:
        # `TEST(name) {` looks like a variable `name` of type `TEST`.
        if (
            type_node.type != "type_identifier"
            or declarator.type != "parenthesized_declarator"
        ):
            return None
        return _text(source, type_node.start_byte, declarator.end_byte)
    parameters = declarator.child_by_field_name("parameters")
    name = declarator.child_by_field_name("declarator")
    if parameters is None or name is None or name.type != "identifier":
        return None
    owner = node.parent
    while owner is not None and (
        owner.type == "template_declaration" or owner.type.startswith("preproc_")
    ):
        owner = owner.parent
    if owner is not None and owner.type == "field_declaration_list":
        return None  # A constructor has no return type either.
    for parameter in parameters.named_children:
        kind = parameter.child_by_field_name("type")
        if (
            kind is not None
            and kind.type == "type_identifier"
            and parameter.child_by_field_name("declarator") is None
        ):
            return _text(source, declarator.start_byte, parameters.end_byte)
    return None


def _type_name(node: Node, source: bytes) -> str | None:
    """Return the name of the class, struct, union or enum in a declaration."""
    type_node = node.child_by_field_name("type")
    name = type_node and type_node.child_by_field_name("name")
    return _text(source, name.start_byte, name.end_byte) if name else None


def _template_name(node: Node, source: bytes) -> str | None:
    """Return the name of what a template declares."""
    declared = next(
        (
            child
            for child in reversed(node.named_children)
            if child.type not in _TEMPLATE_HEAD
        ),
        None,
    )
    if declared is None:
        return None
    if declared.type == "template_declaration":
        return _template_name(declared, source)
    if declared.type == "friend_declaration" and declared.named_children:
        declared = declared.named_children[-1]
    name, _is_function = _declared_name(declared, source)
    if name is not None:
        return name
    name_node = declared.child_by_field_name("name")
    if name_node is None:
        return _type_name(declared, source)
    return _text(source, name_node.start_byte, name_node.end_byte)


class CConfig(LanguageConfig):
    """Language configuration for C."""

    @property
    def language_id(self) -> str:
        return "c"

    @property
    def chunk_types(self) -> set[str]:
        """C-specific chunk types."""
        return {
            "function_definition",
            "struct_specifier",
            "union_specifier",
            "enum_specifier",
            "type_definition",
        }

    @property
    def file_extensions(self) -> set[str]:
        return {".c", ".h"}

    def get_definition_name(self, node: Node, source: bytes) -> str | None:
        """Return the name of a function, or of a chunk that can contain one.

        A template, a typedef, a member that only declares a nested class, and an
        unnamed namespace are no symbols of their own. They get a segment with
        ``anon@`` like other unnamed chunks, but with the name of what they declare
        in place of the line, so that the IDs of the functions in them do not
        depend on the line.
        """
        if node.type == "function_definition":
            macro = _macro_call(node, source)
            if macro is not None:
                return macro
        name: str | None
        if node.type in {"function_definition", "field_declaration"}:
            name, is_function = _declared_name(node, source)
            if is_function:
                return name
            if node.child_by_field_name("declarator") is not None:
                return None
            name = _type_name(node, source)
            return f"anon@{name}" if name else None
        if node.type == "template_declaration":
            name = _template_name(node, source)
            return f"anon@{name}" if name else None
        if node.type == "type_definition":
            name, _is_function = _declared_name(node, source)
            return f"anon@{name}" if name else None
        if node.type == "namespace_definition" and not node.child_by_field_name("name"):
            # All unnamed namespaces of a file are the same namespace.
            return "anon@"
        return None


# Register the C configuration
language_config_registry.register(CConfig())


class CPlugin(LanguagePlugin):
    """Plugin for C language chunking."""

    @property
    def language_name(self) -> str:
        return "c"

    @property
    def supported_extensions(self) -> set[str]:
        return {".c", ".h"}

    @property
    def default_chunk_types(self) -> set[str]:
        return {
            "function_definition",
            "struct_specifier",
            "union_specifier",
            "enum_specifier",
            "type_definition",
        }

    @staticmethod
    def get_node_name(node: Node, source: bytes) -> str | None:
        """Extract name from C nodes."""
        if node.type == "function_definition":
            for child in node.children:
                if child.type == "function_declarator":
                    for subchild in child.children:
                        if subchild.type == "identifier":
                            return source[
                                subchild.start_byte : subchild.end_byte
                            ].decode("utf-8")
        for child in node.children:
            if child.type in {"identifier", "type_identifier"}:
                return source[child.start_byte : child.end_byte].decode("utf-8")
        return None

    def get_context_for_children(self, node: Node, chunk: CodeChunk) -> str:
        """Build context string for nested definitions."""
        name = self.get_node_name(node, self._node_source(node, chunk))
        if name:
            if node.type == "struct_specifier":
                return f"struct {name}"
            if node.type == "union_specifier":
                return f"union {name}"
            if node.type == "enum_specifier":
                return f"enum {name}"
            if node.type == "function_definition":
                return f"function {name}"
        return node.type
