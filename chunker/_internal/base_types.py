"""Read the names of the base types that a class declaration lists."""

from __future__ import annotations

from typing import Any

# The parts of a declaration that list base types.
_CLAUSES = frozenset(
    {
        "base_class_clause",  # C++
        "base_clause",  # PHP
        "base_list",  # C#
        "class_heritage",  # JavaScript, TypeScript
        "class_interface_clause",  # PHP
        "delegation_specifier",  # Kotlin
        "extends_interfaces",  # Java
        "extends_type_clause",  # TypeScript
        "inheritance_specifier",  # Swift
        "super_interfaces",  # Java
        "superclass",  # Java, Ruby
    }
)
_LISTS = _CLAUSES | {"extends_clause", "implements_clause", "type_list"}
_NAME_PARTS = frozenset(
    {
        "constant",
        "identifier",
        "name",
        "namespace_identifier",
        "property_identifier",
        "type_identifier",
    }
)
_NAMES = frozenset(
    {
        "alias_qualified_name",
        "annotated_type",
        "attribute",
        "constructor_invocation",
        "generic_name",
        "generic_type",
        "member_expression",
        "namespace_name",
        "nested_identifier",
        "nested_type_identifier",
        "parenthesized_expression",
        "primary_constructor_base_type",
        "qualified_identifier",
        "qualified_name",
        "relative_name",
        "scope_resolution",
        "scoped_type_identifier",
        "template_type",
        "user_type",
    }
)
_NOT_IN_NAME = frozenset(
    {
        "(",
        ")",
        "annotation",
        "argument_list",
        "block_comment",
        "comment",
        "line_comment",
        "marker_annotation",
        "template_argument_list",
        "type_argument_list",
        "type_arguments",
        "value_arguments",
    }
)


def base_type_names(node: Any, source: bytes) -> list[str]:
    """Return the base types of a class declaration, as written, in source order.

    Type arguments are left out. An expression that is not a name, such as a call,
    is not in the list.
    """
    if node.type == "variable_declarator":  # const A = class extends B {}
        node = node.child_by_field_name("value")
        if node is None or node.type != "class":
            return []
    bases = node.child_by_field_name("superclasses")  # Python
    stack = [child for child in node.children if child.type in _CLAUSES]
    stack = [bases] if bases is not None else stack[::-1]
    names: dict[str, None] = {}
    while stack:
        part = stack.pop()
        if part.type in _LISTS or part == bases:
            stack.extend(reversed(part.named_children))
        elif name := _name(part, source):
            names[name] = None
    return list(names)


def _name(node: Any, source: bytes) -> str | None:
    while node.type in {"parenthesized_expression", "subscript"}:  # Python: (Base[T])
        node = node.named_children[0]
    parts = []
    stack = [node]
    while stack:
        part = stack.pop()
        if part.type in _NOT_IN_NAME:
            continue
        if part.type in _NAME_PARTS or not part.is_named:
            parts.append(source[part.start_byte : part.end_byte])
        elif part.type == "explicit_delegation":  # Kotlin: Base by value
            stack.append(part.named_children[0])
        elif part.type in _NAMES:
            stack.extend(reversed(part.children))
        else:
            return None
    return b"".join(parts).decode("utf-8", errors="replace")
