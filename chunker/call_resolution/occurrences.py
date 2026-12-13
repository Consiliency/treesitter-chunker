"""File-local dependency read evidence from the metadata extractor's own node."""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from tree_sitter import Node

from . import js_scope, py_scope

_PY_IMPORTS = {
    "import_statement",
    "import_from_statement",
    "future_import_statement",
    "global_statement",
    "nonlocal_statement",
}
_PY_TARGET_CONTAINERS = {
    "pattern_list",
    "tuple_pattern",
    "list_pattern",
    "list_splat_pattern",
    "parenthesized_expression",
    "as_pattern_target",
    "expression_list",
    "list",
    "tuple",
}


def _python_store(node: Node) -> bool:
    current = node
    parent = current.parent
    while parent is not None and parent.type in _PY_TARGET_CONTAINERS:
        current, parent = parent, parent.parent
    # The pinned grammar parses type(self).f = g as a type_alias_statement.
    if (
        parent is not None
        and parent.type == "type"
        and parent.parent is not None
        and parent.parent.type == "type_alias_statement"
    ):
        return parent == parent.parent.child_by_field_name("left")
    if parent is None:
        return False
    if parent.type in {
        "assignment",
        "augmented_assignment",
        "for_statement",
        "for_in_clause",
    }:
        return current == parent.child_by_field_name("left")
    if parent.type == "as_pattern":
        return current == parent.child_by_field_name("alias")
    return parent.type == "delete_statement"


def _js_store(node: Node) -> bool:
    current = node
    parent = current.parent
    while parent is not None:
        if parent.type in {
            "assignment_expression",
            "augmented_assignment_expression",
            "for_in_statement",
            "assignment_pattern",
            "object_assignment_pattern",
        }:
            return current == parent.child_by_field_name("left")
        if parent.type in {"required_parameter", "optional_parameter"}:
            return current == parent.child_by_field_name("pattern")
        if parent.type == "pair_pattern":
            if current != parent.child_by_field_name("value"):
                return True
        elif parent.type not in {
            "array_pattern",
            "object_pattern",
            "rest_pattern",
            "parenthesized_expression",
        }:
            break
        current, parent = parent, parent.parent
    if parent is None:
        return False
    if parent.type == "unary_expression":
        return parent.children[0].type == "delete"
    return (
        parent.type == "update_expression"
        or js_scope._declaration_name(current)
        or parent.type
        in {
            "method_definition",
            "method_signature",
            "interface_declaration",
            "type_alias_declaration",
            "enum_declaration",
            "internal_module",
            "type_parameter",
            "abstract_method_signature",
            "property_signature",
            "public_field_definition",
            "enum_assignment",
        }
        and current == parent.child_by_field_name("name")
    )


def dependency_reads(
    node: Any, source: bytes, language: str, spellings: Collection[str]
) -> dict[str, list[list[Any]]]:
    """Group eligible occurrences by emitted spelling, retaining the expression span."""
    reads: dict[str, list[list[Any]]] = {}
    if node is None or not spellings:
        return reads
    wanted = set(spellings)
    python = language == "python"
    excluded: set[int] = set()
    stack = [node]
    while stack:
        current = stack.pop()
        kind = current.type
        if kind in _PY_IMPORTS or kind in {
            "comment",
            "import_declaration",
            "import_clause",
        }:
            continue
        if python:
            if kind == "case_pattern":
                excluded.update(n.id for n in py_scope._pattern_captures(current))
            if (
                kind == "type_parameter"
                and current == current.parent.child_by_field_name("type_parameters")
            ):
                excluded.update(n.id for n in py_scope._type_parameter_names(current))
        stack.extend(reversed(current.named_children))
        if kind not in {
            "identifier",
            "type_identifier",
            "shorthand_property_identifier",
            "property_identifier",
        }:
            continue
        spelling = source[current.start_byte : current.end_byte].decode("utf-8")
        if spelling not in wanted or current.id in excluded:
            continue
        parent = current.parent
        if parent is None:
            continue
        expr = current
        role = "bare"
        if python:
            if parent.type == "attribute" and current == parent.child_by_field_name(
                "attribute"
            ):
                role, expr = "member", parent
            elif (
                py_scope._scope_binding_name(current)
                or parent.type == "keyword_argument"
                and current == parent.child_by_field_name("name")
                or parent.type == "keyword_pattern"
                and current == parent.named_children[0]
                or parent.type == "named_expression"
                and current == parent.child_by_field_name("name")
                or parent.type == "lambda"
                and current == parent.child_by_field_name("parameters")
            ):
                continue
            if _python_store(expr):
                continue
            # A dotted value pattern has its own grammar, without attribute nodes.
            if parent.type == "dotted_name" and current != parent.named_children[0]:
                continue
        else:
            if kind == "property_identifier":
                if (
                    parent.type != "member_expression"
                    or current != parent.child_by_field_name("property")
                ):
                    continue
                role, expr = "member", parent
            if _js_store(expr):
                continue
        text = source[expr.start_byte : expr.end_byte].decode("utf-8")
        reads.setdefault(spelling, []).append(
            [role, expr.start_byte, expr.end_byte, text]
        )
    return reads
