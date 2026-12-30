"""Rust-specific metadata extraction."""

from array import array
from collections.abc import Iterator
from typing import Any

from tree_sitter import Node

from chunker.interfaces.metadata import SignatureInfo
from chunker.metadata.extractor import BaseMetadataExtractor
from chunker.parser import get_parser


_EXPRESSION_MACROS = {
    "println",
    "print",
    "eprintln",
    "eprint",
    "format",
    "write",
    "writeln",
    "panic",
    "assert",
    "assert_eq",
    "assert_ne",
    "debug_assert",
    "debug_assert_eq",
    "debug_assert_ne",
    "vec",
    "dbg",
    "todo",
    "unimplemented",
    "unreachable",
}
_STD_MACRO_ROOTS = {"std", "core", "alloc"}
_MACRO_EXPRESSION_PREFIX = b"fn f(){f("


class RustMetadataExtractor(BaseMetadataExtractor):
    """Rust-specific metadata extraction implementation."""

    def __init__(self, language: str = "rust"):
        """Initialize the Rust metadata extractor."""
        super().__init__(language)

    def extract_signature(self, node: Node, source: bytes) -> SignatureInfo | None:
        """Extract function/method signature information."""
        if node.type not in {"function_item", "impl_item"}:
            return None

        name_node = self._find_child_by_type(node, "identifier")
        if not name_node:
            return None

        name = self._get_node_text(name_node, source)

        parameters = []
        receiver = None
        params_node = self._find_child_by_type(node, "parameters")
        if params_node:
            parameters = self._extract_parameters(params_node, source)
            # `&self` stays in `parameters` (it is written in the list) and is
            # also reported as the method receiver.
            self_node = self._find_child_by_type(params_node, "self_parameter")
            if self_node:
                receiver = self._get_node_text(self_node, source)

        return_type = None
        return_type_node = node.child_by_field_name("return_type")
        if return_type_node:
            return_type = self._get_node_text(return_type_node, source)

        modifiers = []
        visibility_node = self._find_child_by_type(node, "visibility_modifier")
        if visibility_node:
            visibility = self._get_node_text(visibility_node, source)
            if visibility:
                modifiers.append(visibility)

        # Check for async
        for child in node.children:
            if child.type == "async" or (
                child.type == "identifier"
                and self._get_node_text(child, source) == "async"
            ):
                modifiers.append("async")
                break

        # Check for const
        if self._has_const_modifier(node, source):
            modifiers.append("const")

        # Check for unsafe
        if self._has_unsafe_modifier(node, source):
            modifiers.append("unsafe")

        return SignatureInfo(
            name=name,
            parameters=parameters,
            return_type=return_type,
            decorators=[],
            modifiers=modifiers,
            receiver=receiver,
        )

    def extract_docstring(self, node: Node, source: bytes) -> str | None:
        """Extract doc comment from a node."""
        # Rust uses /// or //! for doc comments
        comment = self._extract_leading_comment(node, source)
        if comment and (comment.startswith(("///", "//!"))):
            return comment.strip("/").strip()
        return None

    def extract_imports(self, node: Node, source: bytes) -> list[str]:
        """Extract use statements."""
        imports = []

        def collect_imports(n: Node, _depth: int):
            if n.type == "use_declaration":
                imports.append(self._get_node_text(n, source).strip())

        self._walk_tree(node, collect_imports)
        return imports

    def extract_calls(self, node: Node, source: bytes) -> list[dict[str, Any]]:
        """
        Extract Rust-specific function and method calls.

        Handles:
        - Function calls: func()
        - Method calls: obj.method()
        - Associated function calls: Type::function()
        - Macro calls: println!(), vec![]
        """
        calls = []
        pending = [node]
        while pending:
            n = pending.pop()
            # Regular function/method calls
            if n.type == "call_expression":
                func_node = n.child(0)
                if func_node:
                    call_info = self._extract_rust_call_info(n, func_node, source)
                    if call_info:
                        calls.append(call_info)

            # Macro calls
            elif n.type == "macro_invocation":
                # Extract macro name
                macro_node = self._find_child_by_type(n, "identifier")
                if not macro_node and n.children:
                    # Sometimes the macro name is in a scoped_identifier
                    for child in n.children:
                        if child.type == "scoped_identifier":
                            # Get the last identifier in the scope
                            identifiers = []
                            self._collect_identifiers_recursive(
                                child,
                                identifiers,
                                source,
                            )
                            if identifiers:
                                macro_name = identifiers[-1]
                                call_info = self._create_call_info(
                                    n, child, source, macro_name
                                )
                                call_info["type"] = "macro"
                                calls.append(call_info)
                        elif child.type == "identifier":
                            macro_node = child
                            break

                if macro_node:
                    call_info = self._create_call_info(n, macro_node, source)
                    if call_info:
                        call_info["type"] = "macro"
                        calls.append(call_info)

                macro = n.child_by_field_name("macro")
                tokens = self._find_child_by_type(n, "token_tree")
                if macro is not None and tokens is not None:
                    name = self._expression_macro_name(macro, source)
                    if name is not None:
                        calls.extend(
                            self._extract_macro_argument_calls(tokens, name, source)
                        )
                continue

            pending.extend(reversed(n.named_children))
        return calls

    def _expression_macro_name(self, node: Node, source: bytes) -> str | None:
        name: Node | None = node
        if node.type == "scoped_identifier":
            path = node.child_by_field_name("path")
            if path is not None:
                if path.type == "scoped_identifier" and not path.child_by_field_name(
                    "path"
                ):
                    path = path.child_by_field_name("name")
                if (
                    path is None
                    or path.type != "identifier"
                    or (
                        self._get_node_text(path, source).removeprefix("r#")
                        not in _STD_MACRO_ROOTS
                    )
                ):
                    return None
            name = node.child_by_field_name("name")
        if name is None or name.type != "identifier":
            return None
        text = self._get_node_text(name, source).removeprefix("r#")
        return text if text in _EXPRESSION_MACROS else None

    def _extract_macro_argument_calls(
        self, tokens: Node, macro: str, source: bytes
    ) -> list[dict[str, Any]]:
        calls: list[dict[str, Any]] = []
        pending = [self._macro_expression_calls(tokens, macro, source)]
        while pending:
            call_or_macro = next(pending[-1], None)
            if call_or_macro is None:
                pending.pop()
            elif isinstance(call_or_macro, tuple):
                nested_tokens, nested_name = call_or_macro
                pending.append(
                    self._macro_expression_calls(nested_tokens, nested_name, source)
                )
            else:
                calls.append(call_or_macro)
        return calls

    def _macro_expression_calls(
        self, tokens: Node, macro: str, source: bytes
    ) -> Iterator[dict[str, Any] | tuple[Node, str]]:
        if (
            tokens.has_error
            or source.find(b"(", tokens.start_byte + 1, tokens.end_byte - 1) < 0
        ):
            return
        # Preserve the nested macro syntax, including brace macros used as
        # statements. Omit their interiors so each byte is reparsed at most once.
        body_start = tokens.start_byte + 1
        body_end = tokens.end_byte - 1
        edits: list[tuple[int, int, bytes]] = []
        nested: dict[int, Node] = {}
        has_calls = False
        is_vec = macro == "vec"
        groups = [self._macro_group_children(tokens)]
        while groups:
            item = next(groups[-1], None)
            if item is None:
                groups.pop()
                continue
            child, previous, before_previous = item
            if len(groups) == 1 and is_vec and child.type == ";":
                edits.append((child.start_byte, child.end_byte, b","))
            if child.type != "token_tree":
                continue
            if (
                previous is not None
                and previous.type == "!"
                and before_previous is not None
                and before_previous.type == "identifier"
            ):
                nested[child.start_byte] = child
                edits.append((child.start_byte + 1, child.end_byte - 1, b""))
            else:
                if source[child.start_byte] == ord("("):
                    has_calls = True
                groups.append(self._macro_group_children(child))
        if not has_calls and not nested:
            return

        body = bytearray()
        offsets = array("I")
        start = body_start
        for begin, end, replacement in edits:
            body.extend(source[start:begin])
            body.extend(replacement)
            if nested:
                offsets.extend(range(start, begin + len(replacement)))
            start = end
        body.extend(source[start:body_end])
        if nested:
            offsets.extend(range(start, body_end))
        expression = _MACRO_EXPRESSION_PREFIX + body + b");}"
        prefix_length = len(_MACRO_EXPRESSION_PREFIX)

        def original(offset: int, *, is_end: bool = False) -> int:
            local = offset - prefix_length
            if not nested:
                return body_start + local
            return offsets[local - 1] + 1 if is_end else offsets[local]

        root = get_parser("rust").parse(expression).root_node
        if root.has_error:
            return
        stack = [root]
        while stack:
            n = stack.pop()
            if n.type in {"macro_definition", "closure_parameters"}:
                continue
            if n.type == "match_pattern":
                guard = n.child_by_field_name("condition")
                if guard is not None:
                    stack.append(guard)
                continue
            if n.type == "macro_invocation":
                name_node = n.child_by_field_name("macro")
                arguments = self._find_child_by_type(n, "token_tree")
                if name_node is not None and arguments is not None and nested:
                    name = self._expression_macro_name(name_node, expression)
                    if name is not None:
                        group = nested.get(original(arguments.start_byte))
                        if group is not None:
                            yield group, name
                continue
            if n.type == "call_expression" and (
                prefix_length <= n.start_byte < n.end_byte <= prefix_length + len(body)
            ):
                callee = n.child_by_field_name("function")
                arguments = n.child_by_field_name("arguments")
                if callee is not None and arguments is not None:
                    info = self._extract_rust_call_info(n, callee, expression)
                    if info is not None:
                        info["arguments_start"] = arguments.start_byte
                        for key in info:
                            if key in {"start", "end"} or key.endswith(
                                ("_start", "_end")
                            ):
                                # arguments_start can equal the end of the callee.
                                is_end = key == "end" or key.endswith("_end")
                                info[key] = original(info[key], is_end=is_end)
                        info["raw_reference"] = source[
                            info["callee_start"] : info["callee_end"]
                        ].decode("utf-8")
                        yield info
            pattern = n.child_by_field_name("pattern")
            stack.extend(
                child
                for child in reversed(n.named_children)
                if child != pattern or child.type == "match_pattern"
            )

    @staticmethod
    def _macro_group_children(
        group: Node,
    ) -> Iterator[tuple[Node, Node | None, Node | None]]:
        previous = before_previous = None
        for child in group.children:
            if not child.is_extra:
                yield child, previous, before_previous
                before_previous, previous = previous, child

    def _extract_rust_call_info(
        self,
        call_node: Node,
        func_node: Node,
        source: bytes,
    ) -> dict[str, Any] | None:
        """Extract Rust-specific call information."""
        if func_node.type in {"generic_function", "parenthesized_expression"}:
            callee: Node | None = func_node
            while callee is not None and callee.type == "parenthesized_expression":
                # `(make)(1)` calls `make`, and `(self.f)(1)` what the field holds.
                inner = [item for item in callee.named_children if not item.is_extra]
                callee = inner[0] if len(inner) == 1 else None
            if callee is not None and callee.type == "generic_function":
                callee = callee.child_by_field_name("function")
            arguments = call_node.child_by_field_name("arguments")
            if callee is None or arguments is None or func_node.has_error:
                return None
            name = {
                "identifier": callee,
                "field_expression": callee.child_by_field_name("field"),
                "scoped_identifier": callee.child_by_field_name("name"),
            }.get(callee.type)
            if name is None or name.type not in {"identifier", "field_identifier"}:
                return None
            return self._create_call_info(
                call_node,
                callee,
                source,
                self._get_node_text(name, source),
                callee_end=callee.end_byte,
                arguments_start=arguments.start_byte,
            )
        if func_node.type == "identifier":
            # Simple function call
            return self._create_call_info(call_node, func_node, source)
        if func_node.type == "field_expression":
            # Method call: obj.method()
            # Get the field identifier (method name)
            field_node = self._find_child_by_type(func_node, "field_identifier")
            if field_node:
                func_name = self._get_node_text(field_node, source)
                return self._create_call_info(call_node, func_node, source, func_name)
        elif func_node.type == "scoped_identifier":
            # Associated function call: Type::function()
            # Get the last identifier in the scope
            identifiers = []
            self._collect_identifiers_recursive(func_node, identifiers, source)
            if identifiers:
                func_name = identifiers[-1]
                return self._create_call_info(call_node, func_node, source, func_name)

        return None

    def extract_dependencies(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols that this chunk depends on."""
        dependencies = set()
        identifiers = self._extract_identifiers(node, source)
        defined = self._extract_defined_symbols(node, source)
        dependencies = identifiers - defined

        # Filter out Rust keywords and common macros
        rust_builtins = {
            "println",
            "print",
            "eprintln",
            "eprint",
            "panic",
            "assert",
            "assert_eq",
            "assert_ne",
            "vec",
            "format",
            "write",
            "writeln",
            "todo",
            "unimplemented",
            "unreachable",
            "dbg",
            "include",
            "include_str",
            "include_bytes",
            "Some",
            "None",
            "Ok",
            "Err",
            "Box",
            "Vec",
            "String",
            "HashMap",
            "HashSet",
            "Option",
            "Result",
            "Default",
            "Clone",
            "Copy",
            "Debug",
            "Display",
        }
        dependencies -= rust_builtins

        return dependencies

    def extract_exports(self, node: Node, source: bytes) -> list[str]:
        """Extract exported symbols."""
        exports = []

        # In Rust, public items are exported
        if node.type in {
            "function_item",
            "struct_item",
            "enum_item",
            "trait_item",
            "impl_item",
        }:
            visibility_node = self._find_child_by_type(node, "visibility_modifier")
            if visibility_node and "pub" in self._get_node_text(
                visibility_node,
                source,
            ):
                name_node = self._find_child_by_type(node, "identifier")
                if name_node:
                    exports.append(self._get_node_text(name_node, source))

        return exports

    def _extract_parameters(self, params_node: Node, source: bytes) -> list[str]:
        """Extract parameter list from a parameters node."""
        parameters = []
        for child in params_node.children:
            if child.type in {"parameter", "self_parameter", "variadic_parameter"}:
                param_text = self._get_node_text(child, source)
                parameters.append(param_text)
        return parameters

    def _extract_defined_symbols(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols defined within this node."""
        defined = set()

        def collect_definitions(n: Node, _depth: int):
            if n.type in {"let_declaration", "const_item", "static_item"}:
                # Variable/constant definitions
                pattern_node = self._find_child_by_type(n, "identifier")
                if pattern_node:
                    defined.add(self._get_node_text(pattern_node, source))
            elif n.type in {"function_item", "struct_item", "enum_item"}:
                # Type/function definitions
                name_node = self._find_child_by_type(n, "identifier")
                if name_node:
                    defined.add(self._get_node_text(name_node, source))

        self._walk_tree(node, collect_definitions)
        return defined

    def _has_const_modifier(self, node: Node, source: bytes) -> bool:
        """Check if node has const modifier."""
        for child in node.children:
            if child.type == "const" or (
                child.type == "identifier"
                and self._get_node_text(child, source) == "const"
            ):
                return True
        return False

    def _has_unsafe_modifier(self, node: Node, source: bytes) -> bool:
        """Check if node has unsafe modifier."""
        for child in node.children:
            if child.type == "unsafe" or (
                child.type == "identifier"
                and self._get_node_text(child, source) == "unsafe"
            ):
                return True
        return False
