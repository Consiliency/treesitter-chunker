"""Go-specific metadata extraction."""

from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from functools import cache
from heapq import heappop, heappush
from typing import Any, NamedTuple

from tree_sitter import Node, Query, QueryCursor

from chunker.interfaces.metadata import SignatureInfo
from chunker.metadata.extractor import BaseMetadataExtractor
from chunker.parser import get_parser

_PREDECLARED_TYPES = {
    "any",
    "bool",
    "byte",
    "comparable",
    "complex64",
    "complex128",
    "error",
    "float32",
    "float64",
    "int",
    "int8",
    "int16",
    "int32",
    "int64",
    "rune",
    "string",
    "uint",
    "uint8",
    "uint16",
    "uint32",
    "uint64",
    "uintptr",
}
_BINDING_DECLARATIONS = {
    "var_spec",
    "const_spec",
    "parameter_declaration",
    "variadic_parameter_declaration",
    "type_parameter_declaration",
}
_COMPOSITE_TYPES = {
    "array_type",
    "channel_type",
    "function_type",
    "interface_type",
    "map_type",
    "slice_type",
    "struct_type",
}


# The nodes that end the scope of a name that is declared in them.
_PARAMETER_SCOPES = {
    "func_literal",
    "function_declaration",
    "function_type",
    "method_declaration",
    "method_elem",
    "type_alias",
    "type_spec",
}
_LOCAL_SCOPES = {
    "block",
    "communication_case",
    "default_case",
    "expression_case",
    "expression_switch_statement",
    "for_statement",
    "func_literal",
    "if_statement",
    "type_case",
    "type_switch_statement",
}


class _GoCallBindings(NamedTuple):
    """What the names of a file mean: ``type``, ``generic``, ``import`` or ``other``."""

    package: dict[str, str]
    # The names inside of functions: from which byte on each has which meaning. It is
    # ``None`` where the package decides.
    local: dict[str, tuple[list[int], list[str | None]]]
    dot_import: bool

    def meaning(self, name: str, at: int) -> str | None:
        """What ``name`` means at a byte. The innermost declaration counts."""
        if name in self.local:
            starts, meanings = self.local[name]
            index = bisect_right(starts, at) - 1
            if index >= 0 and (meaning := meanings[index]) is not None:
                return meaning
        return self.package.get(name)


def _innermost(
    scopes: list[tuple[int, int, str]],
) -> tuple[list[int], list[str | None]]:
    """Cut overlapping scopes into parts, each with the meaning of the smallest one."""
    opened = sorted(scopes, reverse=True)
    starts: list[int] = []
    meanings: list[str | None] = []
    active: list[tuple[int, bool, str, int]] = []
    for at in sorted({edge for start, end, _ in scopes for edge in (start, end)}):
        while opened and opened[-1][0] == at:
            start, end, meaning = opened.pop()
            heappush(active, (end - start, meaning != "other", meaning, end))
        while active and active[0][3] <= at:
            heappop(active)
        starts.append(at)
        meanings.append(active[0][2] if active else None)
    return starts, meanings


@cache
def _go_query(*, bindings: bool) -> Query:
    language = get_parser("go").language
    assert language is not None
    if not bindings:
        return Query(language, "[(call_expression) (type_conversion_expression)] @site")
    node_types = _BINDING_DECLARATIONS | {
        "type_spec",
        "type_alias",
        "function_declaration",
        "short_var_declaration",
        "range_clause",
        "receive_statement",
        "type_switch_statement",
        "method_declaration",
        "import_spec",
    }
    alternatives = " ".join(f"({kind})" for kind in sorted(node_types))
    return Query(language, f"[{alternatives}] @binding")


class GoMetadataExtractor(BaseMetadataExtractor):
    """Go-specific metadata extraction implementation."""

    def __init__(self, language: str = "go"):
        """Initialize the Go metadata extractor."""
        super().__init__(language)
        self._call_bindings: tuple[Node, bytes, _GoCallBindings] | None = None

    def extract_signature(self, node: Node, source: bytes) -> SignatureInfo | None:
        """Extract function/method signature information.

        A method's receiver list is reported as ``receiver`` and is never part
        of ``parameters``; the result list keeps its complete source text, for
        example ``string`` or ``(string, error)``.
        """
        if node.type not in {"function_declaration", "method_declaration"}:
            return None

        # Functions name with `identifier`, methods with `field_identifier`.
        name_node = node.child_by_field_name("name")
        if not name_node:
            return None

        name = self._get_node_text(name_node, source)

        parameters = []
        params_node = node.child_by_field_name("parameters")
        if params_node:
            parameters = self._extract_parameters(params_node, source)

        return_type = None
        result_node = node.child_by_field_name("result")
        if result_node:
            return_type = self._get_node_text(result_node, source).strip() or None

        modifiers = []
        receiver = None
        if node.type == "method_declaration":
            receiver_node = node.child_by_field_name("receiver")
            if receiver_node:
                modifiers.append("method")
                receiver = (
                    ", ".join(self._extract_parameters(receiver_node, source)) or None
                )

        return SignatureInfo(
            name=name,
            parameters=parameters,
            return_type=return_type,
            decorators=[],
            modifiers=modifiers,
            receiver=receiver,
        )

    def extract_docstring(self, node: Node, source: bytes) -> str | None:
        """Extract comment from a node."""
        # Go uses // or /* */ for comments
        comment = self._extract_leading_comment(node, source)
        if comment:
            if comment.startswith("//"):
                return comment.strip("/").strip()
            if comment.startswith("/*"):
                return comment.strip("/*").strip("*/").strip()
        return None

    def extract_imports(self, node: Node, source: bytes) -> list[str]:
        """Extract import statements."""
        imports = []

        def collect_imports(n: Node, _depth: int):
            if n.type == "import_declaration":
                imports.append(self._get_node_text(n, source).strip())
            elif n.type == "import_spec":
                # Individual import within an import block
                import_text = self._get_node_text(n, source).strip()
                if import_text:
                    imports.append(import_text)

        self._walk_tree(node, collect_imports)
        return imports

    def extract_calls(self, node: Node, source: bytes) -> list[dict[str, Any]]:
        """
        Extract Go-specific function and method calls.

        Handles:
        - Function calls: func()
        - Method calls: obj.Method()
        - Package function calls: fmt.Println()
        - Built-in functions: make(), len(), append()
        """
        calls = []
        bindings: _GoCallBindings | None = None
        for _, match in QueryCursor(_go_query(bindings=False)).matches(node):
            n = match["site"][0]
            if n.type == "call_expression":
                func_node = n.child(0)
                if func_node is not None:
                    call_info = self._extract_go_call_info(n, func_node, source)
                    if call_info:
                        calls.append(call_info)
                        continue

            candidate = self._go_generic_candidate(n)
            if candidate is not None:
                if bindings is None:
                    bindings = self._go_call_bindings(node, source)
                call_info = self._extract_go_generic_call(
                    n, *candidate, source, bindings
                )
                if call_info is not None:
                    calls.append(call_info)
        return calls

    @staticmethod
    def _go_generic_candidate(node: Node) -> tuple[Node, list[Node]] | None:
        if node.has_error:
            return None
        if node.type == "type_conversion_expression":
            generic = node.child_by_field_name("type")
            if generic is not None and generic.type == "generic_type":
                callee = generic.child_by_field_name("type")
                arguments = generic.child_by_field_name("type_arguments")
                if callee is not None and arguments is not None:
                    return callee, [
                        arg for arg in arguments.named_children if not arg.is_extra
                    ]
        else:
            generic = node.child_by_field_name("function")
            if generic is not None and generic.type == "index_expression":
                callee = generic.child_by_field_name("operand")
                index = generic.child_by_field_name("index")
                if callee is not None and index is not None:
                    return callee, [index]
        return None

    def _go_call_bindings(self, node: Node, source: bytes) -> _GoCallBindings:
        root = node
        while root.parent is not None:
            root = root.parent
        if self._call_bindings is not None:
            cached_root, cached_source, bindings = self._call_bindings
            if cached_source is source and cached_root == root:
                return bindings

        package: dict[str, str] = {}
        local: defaultdict[str, list[tuple[int, int, str]]] = defaultdict(list)
        dot_import = False

        def declare(names: Iterable[Node], meaning: str, scope: Node, at: int) -> None:
            for name in names:
                text = self._get_node_text(name, source)
                if scope.type != "source_file":
                    local[text].append((at, scope.end_byte, meaning))
                elif package.setdefault(text, meaning) != meaning:
                    package[text] = "other"

        def around(inner: Node, kinds: set[str]) -> Node:
            while inner.parent is not None and inner.type not in kinds:
                inner = inner.parent
            return inner

        binding_nodes = (
            QueryCursor(_go_query(bindings=True)).captures(root).get("binding", [])
        )
        for n in binding_nodes:
            parent = n.parent or n
            if n.type == "function_declaration":
                generic = n.child_by_field_name("type_parameters") is not None
                declare(
                    n.children_by_field_name("name"),
                    "generic" if generic else "other",
                    root,
                    0,
                )
            elif n.type in {"type_spec", "type_alias"}:
                scope = around(parent, _LOCAL_SCOPES)
                declare(n.children_by_field_name("name"), "type", scope, n.start_byte)
            elif n.type in {"var_spec", "const_spec"}:
                scope = around(parent, _LOCAL_SCOPES)
                declare(n.children_by_field_name("name"), "other", scope, n.end_byte)
            elif n.type in _BINDING_DECLARATIONS:
                scope = around(parent, _PARAMETER_SCOPES)
                meaning = "type" if n.type == "type_parameter_declaration" else "other"
                declare(
                    n.children_by_field_name("name"), meaning, scope, scope.start_byte
                )
            elif n.type in {
                "short_var_declaration",
                "range_clause",
                "receive_statement",
            }:
                left = n.child_by_field_name("left")
                if left is not None and (
                    n.type == "short_var_declaration"
                    or any(child.type == ":=" for child in n.children)
                ):
                    names = [c for c in left.named_children if c.type == "identifier"]
                    scope = around(parent, _LOCAL_SCOPES)
                    declare(names, "other", scope, n.end_byte)
            elif n.type == "type_switch_statement":
                alias = n.child_by_field_name("alias")
                if alias is not None:
                    # ``switch F := F[int](1).(type)`` still calls the outer ``F``.
                    value = n.child_by_field_name("value") or alias
                    declare(alias.named_children, "other", n, value.end_byte)
            elif n.type == "method_declaration":
                receiver = n.child_by_field_name("receiver")
                parameter = receiver.named_child(0) if receiver is not None else None
                receiver_type = (
                    parameter.child_by_field_name("type")
                    if parameter is not None
                    else None
                )
                if receiver_type is not None and receiver_type.type == "pointer_type":
                    receiver_type = receiver_type.named_child(0)
                if receiver_type is not None and receiver_type.type == "generic_type":
                    args = receiver_type.child_by_field_name("type_arguments")
                    names = [
                        first
                        for arg in (args.named_children if args is not None else ())
                        if arg.type == "type_elem"
                        and (first := arg.named_child(0)) is not None
                        and first.type == "type_identifier"
                    ]
                    declare(names, "type", n, n.start_byte)
            elif n.type == "import_spec":
                name = n.child_by_field_name("name")
                if name is not None:
                    if name.type == "dot":
                        dot_import = True
                    elif name.type == "package_identifier":
                        declare([name], "import", root, 0)
                else:
                    path = n.child_by_field_name("path")
                    if path is not None:
                        basename = self._get_node_text(path, source)[1:-1].split("/")
                        if (
                            len(basename) > 1
                            and basename[-1].startswith("v")
                            and (basename[-1][1:].isdigit())
                        ):
                            basename.pop()
                        package.setdefault(basename[-1], "import")

        scopes = {name: _innermost(found) for name, found in local.items()}
        bindings = _GoCallBindings(package, scopes, dot_import)
        self._call_bindings = root, source, bindings
        return bindings

    @staticmethod
    def _go_type_argument(
        node: Node, source: bytes, bindings: _GoCallBindings, known_generic: bool
    ) -> bool:
        pending = [(node, known_generic)]
        while pending:
            part, certain = pending.pop()
            if part.type in {"identifier", "type_identifier"}:
                name = source[part.start_byte : part.end_byte].decode("utf-8")
                meaning = bindings.meaning(name, part.start_byte)
                if meaning is None:
                    if not certain and (
                        bindings.dot_import or name not in _PREDECLARED_TYPES
                    ):
                        return False
                elif meaning != "type":
                    return False
            elif part.type in {"qualified_type", "selector_expression"}:
                package = part.child_by_field_name(
                    "package"
                ) or part.child_by_field_name("operand")
                if (
                    not certain
                    or package is None
                    or package.type
                    not in {
                        "package_identifier",
                        "identifier",
                    }
                ):
                    return False
                name = source[package.start_byte : package.end_byte].decode("utf-8")
                if bindings.meaning(name, package.start_byte) not in (None, "import"):
                    return False
            elif part.type in {
                "type_elem",
                "parenthesized_type",
                "parenthesized_expression",
            }:
                pending.extend(
                    (child, certain)
                    for child in part.named_children
                    if not child.is_extra
                )
            elif part.type in {"pointer_type", "unary_expression"}:
                operator = part.child(0)
                operand = part.named_child(0)
                if operator is None or operator.type != "*" or operand is None:
                    return False
                pending.append((operand, certain))
            elif part.type == "generic_type":
                base = part.child_by_field_name("type")
                args = part.child_by_field_name("type_arguments")
                if base is None or args is None:
                    return False
                pending.extend(((base, certain), (args, True)))
            elif (
                part.type in _COMPOSITE_TYPES
                or certain
                and part.type
                in {
                    "field_declaration_list",
                    "field_declaration",
                    "parameter_list",
                    "parameter_declaration",
                    "variadic_parameter_declaration",
                    "method_elem",
                    "type_arguments",
                    "negated_type",
                }
            ):
                # Array lengths and member/parameter names are value positions.
                length = part.child_by_field_name("length")
                pending.extend(
                    (child, True)
                    for child in part.named_children
                    if not child.is_extra
                    and child != length
                    and child.type
                    not in {
                        "identifier",
                        "field_identifier",
                        "interpreted_string_literal",
                        "raw_string_literal",
                    }
                )
            else:
                return False
        return True

    def _extract_go_generic_call(
        self,
        node: Node,
        callee: Node,
        arguments: list[Node],
        source: bytes,
        bindings: _GoCallBindings,
    ) -> dict[str, Any] | None:
        known_generic = False
        if callee.type in {"identifier", "type_identifier"}:
            name = self._get_node_text(callee, source)
            meaning = bindings.meaning(name, callee.start_byte)
            if meaning not in (None, "generic"):
                return None
            if meaning is None and bindings.dot_import:
                return None
            known_generic = meaning == "generic"
        elif callee.type in {"qualified_type", "selector_expression"}:
            package = callee.child_by_field_name(
                "package"
            ) or callee.child_by_field_name("operand")
            member = callee.child_by_field_name("name") or callee.child_by_field_name(
                "field"
            )
            if (
                package is None
                or member is None
                or package.type
                not in {
                    "package_identifier",
                    "identifier",
                }
            ):
                return None
            qualifier = self._get_node_text(package, source)
            if bindings.meaning(qualifier, package.start_byte) not in (None, "import"):
                return None
            name = self._get_node_text(member, source)
        else:
            return None
        if not arguments or not all(
            self._go_type_argument(arg, source, bindings, known_generic)
            for arg in arguments
        ):
            return None
        operands = node.child_by_field_name("arguments") or self._find_child_by_type(
            node, "("
        )
        return self._create_call_info(
            node,
            callee,
            source,
            name,
            callee_end=callee.end_byte,
            arguments_start=operands.start_byte if operands is not None else None,
        )

    def _extract_go_call_info(
        self,
        call_node: Node,
        func_node: Node,
        source: bytes,
    ) -> dict[str, Any] | None:
        """Extract Go-specific call information."""
        if func_node.type == "identifier":
            # Simple function call or built-in
            return self._create_call_info(call_node, func_node, source)
        if func_node.type == "selector_expression":
            # Method call or package function: obj.Method() or fmt.Println()
            # Get the field identifier (method/function name)
            field_node = self._find_child_by_type(func_node, "field_identifier")
            if field_node:
                func_name = self._get_node_text(field_node, source)
                return self._create_call_info(call_node, func_node, source, func_name)
        elif func_node.type == "parenthesized_expression":
            # Function in parentheses: (func)()
            inner_node = func_node.children[1] if len(func_node.children) > 1 else None
            if inner_node:
                return self._extract_go_call_info(call_node, inner_node, source)

        return None

    def extract_dependencies(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols that this chunk depends on."""
        dependencies = set()
        identifiers = self._extract_identifiers(node, source)
        defined = self._extract_defined_symbols(node, source)
        dependencies = identifiers - defined

        # Filter out Go built-in functions and types
        go_builtins = {
            "append",
            "cap",
            "close",
            "complex",
            "copy",
            "delete",
            "imag",
            "len",
            "make",
            "new",
            "panic",
            "print",
            "println",
            "real",
            "recover",
            "bool",
            "byte",
            "complex64",
            "complex128",
            "error",
            "float32",
            "float64",
            "int",
            "int8",
            "int16",
            "int32",
            "int64",
            "rune",
            "string",
            "uint",
            "uint8",
            "uint16",
            "uint32",
            "uint64",
            "uintptr",
            "true",
            "false",
            "nil",
            "iota",
        }
        dependencies -= go_builtins

        return dependencies

    def extract_exports(self, node: Node, source: bytes) -> list[str]:
        """Extract exported symbols."""
        exports = []

        # In Go, exported identifiers start with an uppercase letter
        if node.type in {
            "function_declaration",
            "method_declaration",
            "type_declaration",
            "const_declaration",
            "var_declaration",
        }:
            name_node = self._find_child_by_type(node, "identifier")
            if name_node:
                name = self._get_node_text(name_node, source)
                if name and name[0].isupper():
                    exports.append(name)

        # Handle type specs within type declarations
        def collect_type_exports(n: Node, _depth: int):
            if n.type == "type_spec":
                name_node = self._find_child_by_type(n, "type_identifier")
                if name_node:
                    name = self._get_node_text(name_node, source)
                    if name and name[0].isupper():
                        exports.append(name)

        self._walk_tree(node, collect_type_exports)

        return exports

    def _extract_parameters(self, params_node: Node, source: bytes) -> list[str]:
        """Extract parameter list from a parameter_list node."""
        parameters = []
        for child in params_node.children:
            if (
                child.type == "parameter_declaration"
                or child.type == "variadic_parameter_declaration"
            ):
                param_text = self._get_node_text(child, source)
                parameters.append(param_text)
        return parameters

    def _extract_defined_symbols(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols defined within this node."""
        defined = set()

        def collect_definitions(n: Node, _depth: int):
            if n.type == "short_var_declaration":
                # := declarations
                left_node = n.children[0] if n.children else None
                if left_node and left_node.type == "expression_list":
                    for child in left_node.children:
                        if child.type == "identifier":
                            defined.add(self._get_node_text(child, source))
            elif n.type in {"var_spec", "const_spec"}:
                # var and const declarations
                for child in n.children:
                    if child.type == "identifier":
                        defined.add(self._get_node_text(child, source))
            elif n.type in {"function_declaration", "method_declaration"}:
                # Function/method names
                name_node = self._find_child_by_type(n, "identifier")
                if name_node:
                    defined.add(self._get_node_text(name_node, source))
            elif n.type == "type_spec":
                # Type definitions
                name_node = self._find_child_by_type(n, "type_identifier")
                if name_node:
                    defined.add(self._get_node_text(name_node, source))

        self._walk_tree(node, collect_definitions)
        return defined
