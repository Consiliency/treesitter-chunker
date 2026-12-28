from __future__ import annotations

import re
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
_TYPE_LIKE_NAMES = frozenset(
    {"identifier", "template_function", "qualified_identifier"},
)
_POINTERS = frozenset({"pointer_declarator", "reference_declarator"})
_LITERALS = frozenset({"char_literal", "string_literal", "raw_string_literal"})
# A function in a template without a body is a `declaration`.
_FUNCTIONS = frozenset({"function_definition", "declaration"})
_WORD_END = re.compile(r"\w\Z")
_WORD_START = re.compile(r"\w")
_TEMPLATE_HEAD = frozenset({"template_parameter_list", "requires_clause", "comment"})


def _tokens(node: Node) -> list[Node]:
    """Return the tokens of a node. A literal is one token."""
    if not node.children or node.type in _LITERALS:
        return [node]
    return [token for child in node.children for token in _tokens(child)]


def _text(source: bytes, first: Node, last: Node | None = None, end: int = -1) -> str:
    """Return the code from one node to another, without comments.

    The spaces do not depend on the layout: `operator  ==` is `operator==`.
    """
    nodes = [first]
    if last is not None and first.parent is not None:
        nodes = [
            node
            for node in first.parent.children
            if first.start_byte <= node.start_byte <= last.start_byte
        ]
    text = ""
    position = first.start_byte
    for token in (token for node in nodes for token in _tokens(node)):
        if token.type == "comment" or (0 <= end < token.end_byte):
            continue
        word = source[token.start_byte : token.end_byte].decode(
            "utf-8", errors="ignore"
        )
        is_apart = token.start_byte > position
        if is_apart and _WORD_END.search(text) and _WORD_START.match(word):
            text += " "
        text += ", " if word == "," else word
        position = token.end_byte
    return text.strip()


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


def _conversion_name(node: Node, source: bytes) -> str:
    """Return the name of `operator bool() const`, which ends before `()`."""
    part = node.child_by_field_name("declarator")
    while part is not None and part.type != "abstract_function_declarator":
        part = _inner_declarator(part)
    parameters = part and part.child_by_field_name("parameters")
    return _text(source, node, end=parameters.start_byte if parameters else -1)


def _parameters(declarator: Node) -> list[Node]:
    parameters = declarator.child_by_field_name("parameters")
    if parameters is None:
        return []
    return [node for node in parameters.named_children if node.type != "comment"]


def _call_text(declarator: Node, source: bytes) -> str:
    """Return `TEST(Suite, name)` for a declarator, without a `noexcept` after it."""
    parameters = declarator.child_by_field_name("parameters")
    return _text(source, declarator, end=parameters.end_byte if parameters else -1)


def _last_name(node: Node | None) -> Node | None:
    """Return the `f` of `A::B<T>::f`."""
    while node is not None and node.type in _NAME_WRAPPERS | {"template_type"}:
        node = node.child_by_field_name("name")
    return node


def _template_parameters(node: Node) -> set[bytes]:
    """Return the names of the type parameters of all templates around a node."""
    names = set()
    parent = node.parent
    while parent is not None:
        if parent.type == "template_declaration":
            parameters = parent.child_by_field_name("parameters")
            for parameter in parameters.named_children if parameters else []:
                name = _template_parameter(parameter)
                if name is not None and name.text:
                    names.add(name.text)
        parent = parent.parent
    return names


def _template_parameter(parameter: Node) -> Node | None:
    """Return the `U` of `class U = f`, `class... U` or `Concept U`."""
    if parameter.type == "template_template_parameter_declaration":
        parts = [n for n in parameter.named_children if n.type != "comment"]
        parameter = parts[-1]
    if "type_parameter" not in parameter.type:
        return parameter.child_by_field_name("declarator")
    if parameter.child_by_field_name("default_type") is not None:
        return parameter.child_by_field_name("name")
    names = [n for n in parameter.named_children if n.type == "type_identifier"]
    return names[-1] if names else None


def _name_like_type(parameter: Node, types: set[bytes]) -> Node | None:
    """Return the `f` of `T (f)`, which looks like the type of a parameter.

    A template parameter in ``types`` is a type, but `A::f` can have the same name.
    """
    type_node = parameter.child_by_field_name("type")
    name = _last_name(type_node)
    if name is None or (name is type_node and name.text in types):
        return None
    return name if name.type in _TYPE_LIKE_NAMES | {"type_identifier"} else None


def _is_argument(parameter: Node, source: bytes) -> bool:
    """Return if a parameter has no name, as in a macro call `TEST(Suite, name)`."""
    if parameter.child_by_field_name("type") is None:
        return False
    declarator = parameter.child_by_field_name("declarator")
    if declarator is None:
        return parameter.text != b"void"
    return _declared_name(parameter, declarator, source)[0] is None


def _nested_name(outer: Node, declarator: Node, source: bytes) -> str | None:
    """Return the name in `X(name)(int a)`, which looks like a function in a function."""
    if outer.type not in _FUNCTIONS:
        return None  # A member such as `T (WINAPI *cb)(int);`
    parameters = _parameters(declarator)
    if outer.child_by_field_name("type") is None and len(parameters) == 1:
        # `T (f)(int a) {`: the function `f` returns `T`.
        name = _name_like_type(parameters[0], _template_parameters(outer))
        if name is not None:
            return _text(source, name)
    # `int FN(name)(int a) {`: a macro call gives the name.
    return _call_text(declarator, source)


def _declared_name(
    node: Node, declarator: Node | None, source: bytes
) -> tuple[str | None, str]:
    """Return the name that a declarator declares, and what it is the name of.

    That is a ``function``, a ``pointer`` to a function, or empty for other data.
    """
    kind = outer = ""
    current = declarator
    while current is not None:
        if current.type in _NAME_TYPES:
            name = _text(source, current)
            if current.type == "operator_name" and outer == "array_declarator":
                name += "[]"  # `operator delete [ ]` looks like an array.
            return name, kind
        if current.type == "operator_cast":
            return _conversion_name(current, source), "function"
        if current.type in _NAME_WRAPPERS:
            current = current.child_by_field_name("name")
            continue
        inner = _inner_declarator(current)
        if current.type == "function_declarator":
            kind = "function"
            if inner is not None and inner.type == "function_declarator":
                return _nested_name(node, inner, source), kind
        elif kind and current.type in _POINTERS:
            kind = "pointer"
        outer = current.type
        current = inner
    return None, kind


def _enclosing_class(node: Node) -> Node | None:
    owner = node.parent
    while owner is not None and (
        owner.type == "template_declaration" or owner.type.startswith("preproc_")
    ):
        owner = owner.parent
    if owner is None or owner.type not in {
        "field_declaration_list",
        "compound_statement",  # `class EXPORT K {` looks like a function `K`.
    }:
        return None
    return owner.parent


def _is_constructor(head: Node, owner: Node | None) -> bool:
    """Return if ``head`` names a constructor: `K` in the class `K`, or `K::K`."""
    name: Node | None = head
    if head.type == "qualified_identifier":
        scope = None
        while name is not None and name.type == "qualified_identifier":
            scope = name.child_by_field_name("scope")
            name = name.child_by_field_name("name")
        class_name = _last_name(scope)
    elif owner is not None:
        class_name = _last_name(
            owner.child_by_field_name("name") or owner.child_by_field_name("declarator")
        )
    else:
        return False
    name = _last_name(name)
    return bool(name and class_name and name.text == class_name.text)


def _is_copy_constructor(head: Node, parameter: Node) -> bool:
    """Return if this is `K(const K&) {` in a class that the parser cannot read."""
    name = _last_name(parameter.child_by_field_name("type"))
    declarator = parameter.child_by_field_name("declarator")
    if name is None or name.text != head.text or declarator is None:
        return False
    root = head
    while root.parent is not None:
        root = root.parent
    return root.has_error and "reference_declarator" in declarator.type


def _untyped_name(node: Node, declarator: Node, source: bytes) -> str | None:
    """Return the name in `X(...) {` or `X(...);`, if it is not simply `X`."""
    head = declarator.child_by_field_name("declarator")
    if head is None or head.type not in _TYPE_LIKE_NAMES:
        return None
    if _is_constructor(head, _enclosing_class(node)):
        return None
    is_declaration = node.type == "declaration"
    if is_declaration and any(
        child.type == "trailing_return_type" for child in declarator.children
    ):
        return None  # `W(T) -> W<T>;` tells how to get the type of a `W`.
    parameters = _parameters(declarator)
    if len(parameters) == 1:
        inner = parameters[0].child_by_field_name("declarator")
        name = _name_like_type(parameters[0], _template_parameters(node))
        # `T (f(void)) {`: the function `f` returns `T`.
        is_function = inner is not None and inner.type == "abstract_function_declarator"
        # `T (a);` declares the variable `a`.
        is_variable = inner is None and is_declaration
        if name is not None and (is_function or is_variable):
            return _text(source, name)
    if is_declaration or head.type != "identifier":
        return None
    if parameters and _is_copy_constructor(head, parameters[0]):
        return None
    # A function has names for its parameters, a macro call has only arguments.
    is_macro = any(_is_argument(parameter, source) for parameter in parameters)
    return _call_text(declarator, source) if is_macro else None


def _macro_call(node: Node, declarator: Node, source: bytes) -> str | None:
    """Return `TEST(name)` for `TEST(name) {`.

    It looks like a variable `name` of type `TEST`.
    """
    type_node = node.child_by_field_name("type")
    if (
        type_node is None
        or type_node.type != "type_identifier"
        or declarator.type != "parenthesized_declarator"
    ):
        return None
    names = [n.text for n in declarator.named_children if n.type != "comment"]
    if names == [b"void"]:
        return _text(source, type_node)  # `main(void) {`
    return _text(source, type_node, declarator)


def _function_name(node: Node, source: bytes) -> str | None:
    """Return the name of a function definition.

    If a macro call such as ``TEST(Suite, name)`` is in place of the function, the
    name has its arguments too, as they tell the definitions in one file apart.
    """
    declarator = node.child_by_field_name("declarator")
    if declarator is None:
        return None
    if node.child_by_field_name("type") is None:
        name = _untyped_name(node, declarator, source)
        if name is not None:
            return name
    name, kind = _declared_name(node, declarator, source)
    return name if kind else _macro_call(node, declarator, source)


def _type_name(node: Node, source: bytes) -> str | None:
    """Return the name of the class, struct, union or enum in a declaration."""
    type_node = node.child_by_field_name("type")
    name = type_node and type_node.child_by_field_name("name")
    return _text(source, name) if name else None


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
    if declared.type == "friend_declaration":
        # `friend class B;` has the name itself as its child.
        friends = [n for n in declared.named_children if n.type != "comment"]
        if friends:
            declared = friends[-1]
        friend = _last_name(declared)
        if friend is not None and friend.type in _NAME_TYPES:
            return _text(source, friend)
    if declared.type in _FUNCTIONS:
        function = _function_name(declared, source)
        if function is not None:
            return function
    declarator = declared.child_by_field_name("declarator")
    name, _kind = _declared_name(declared, declarator, source)
    if name is not None:
        return name
    name_node = declared.child_by_field_name("name")
    if name_node is None:
        return _type_name(declared, source)
    return _text(source, name_node)


def _is_named_by_core(declarator: Node | None) -> bool:
    """Return if ``_extract_c_member_name`` in the core has the name: `a`, `*a`."""
    while declarator is not None and declarator.type in _POINTERS:
        declarator = _inner_declarator(declarator)
    return declarator is not None and declarator.type == "field_identifier"


def _member_name(node: Node, source: bytes) -> str | None:
    """Return the name of a member function, or of a member that can contain one.

    In `int a, f();` this is the function.
    """
    declarators = node.children_by_field_name("declarator")
    names = [_declared_name(node, declarator, source) for declarator in declarators]
    functions = [name for name, kind in names if name and kind == "function"]
    if functions:
        return functions[0]
    if any(_is_named_by_core(declarator) for declarator in declarators):
        return None
    pointers = [name for name, kind in names if name and kind]
    if pointers:
        return pointers[0]
    type_node = node.child_by_field_name("type")
    data = [name for name, _kind in names if name]
    if data and (type_node is None or type_node.child_by_field_name("body") is None):
        return None
    name = _type_name(node, source) or (data[-1] if data else None)
    return f"anon@{name}" if name else None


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
        declarator = node.child_by_field_name("declarator")
        name = None
        if node.type == "function_definition":
            name = _function_name(node, source)
        elif node.type == "field_declaration":
            name = _member_name(node, source)
        elif node.type == "template_declaration":
            name = _template_name(node, source)
            name = f"anon@{name}" if name else None
        elif node.type == "type_definition":
            name, _kind = _declared_name(node, declarator, source)
            name = f"anon@{name}" if name else None
        elif node.type == "namespace_definition":
            # All unnamed namespaces of a file are the same namespace.
            name = None if node.child_by_field_name("name") else "anon@"
        if name:
            return name
        # The core has these names too, but with the spaces and comments in them.
        name_node = node.child_by_field_name("name")
        if name_node is None and declarator is not None:
            name_node = declarator.child_by_field_name("name")
        return _text(source, name_node) if name_node else None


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
