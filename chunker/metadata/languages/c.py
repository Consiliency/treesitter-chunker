"""C/C++-specific metadata extraction."""

import re
from bisect import bisect_right
from collections.abc import Iterable
from typing import Any

from tree_sitter import Node

from chunker.interfaces.metadata import SignatureInfo
from chunker.metadata.extractor import BaseMetadataExtractor
from chunker.metadata.subtree import Readers

_POINTER_TYPE = re.compile(rb"(?:\s|//[^\n]*\n|/\*(?:[^*]|\*(?!/))*\*/)*\*")
_MACRO_DEFINITION = re.compile(rb"^[ \t]*#[ \t]*define\b(?:\\\r?\n|[^\n])*", re.M)
# Types of the language that the grammar reads as names of classes.
_FUNDAMENTAL_TYPES = frozenset(
    {"auto", "long", "short", "signed", "unsigned", "wchar_t", "char8_t"}
)
# The nodes around code that runs, or that declares something with a body. A block alone
# proves nothing: a C parser reads the C++ line ``namespace a {`` as one.
_CODE_NODES = frozenset(
    {
        "do_statement",
        "field_declaration_list",
        "for_range_loop",
        "for_statement",
        "function_definition",
        "if_statement",
        "lambda_expression",
        "switch_statement",
        "try_statement",
        "while_statement",
    }
)


class CMetadataExtractor(BaseMetadataExtractor):
    """C/C++-specific metadata extraction implementation."""

    def __init__(self, language: str = "c"):
        """Initialize the C/C++ metadata extractor."""
        super().__init__(language)
        self.is_cpp = language == "cpp"

    def extract_signature(self, node: Node, source: bytes) -> SignatureInfo | None:
        """Extract function signature information."""
        if node.type == "field_declaration":
            if not self.is_cpp:
                return None
            return self._extract_member_declaration_signature(node, source)
        if node.type not in {"function_definition", "function_declarator"}:
            return None

        # Find the declarator which contains the function name
        declarator = node
        if node.type == "function_definition":
            declarator = self._find_child_by_type(node, "function_declarator")
            if not declarator:
                # Sometimes it's a pointer_declarator containing a function_declarator
                pointer_decl = self._find_child_by_type(node, "pointer_declarator")
                if pointer_decl:
                    declarator = self._find_child_by_type(
                        pointer_decl,
                        "function_declarator",
                    )

        if not declarator:
            return None

        # Extract function name
        name = None
        for child in declarator.children:
            if child.type == "identifier" or child.type == "field_identifier":
                name = self._get_node_text(child, source)
                break

        if not name:
            return None

        # Extract parameters
        parameters = []
        params_node = self._find_child_by_type(declarator, "parameter_list")
        if params_node:
            parameters = self._extract_parameters(params_node, source)

        # Extract return type
        return_type = None
        if node.type == "function_definition":
            # Return type is usually before the declarator
            for i, child in enumerate(node.children):
                if child == declarator or (
                    child.type == "pointer_declarator"
                    and declarator in self._get_all_descendants(child)
                ):
                    # Get all nodes before the declarator as return type
                    if i > 0:
                        return_type_nodes = node.children[:i]
                        return_type = " ".join(
                            self._get_node_text(n, source) for n in return_type_nodes
                        ).strip()
                    break

        modifiers = []
        # Check for static, inline, etc.
        if node.type == "function_definition":
            for child in node.children:
                if child.type == "storage_class_specifier" or child.type in {
                    "type_qualifier",
                    "inline",
                }:
                    modifier = self._get_node_text(child, source)
                    if modifier:
                        modifiers.append(modifier)

        return SignatureInfo(
            name=name,
            parameters=parameters,
            return_type=return_type,
            decorators=[],
            modifiers=modifiers,
        )

    # Name nodes a member function declarator can carry. A parenthesized
    # declarator (`int (*cb)(int);`) is a function-pointer data member.
    _MEMBER_NAME_TYPES = frozenset(
        {"field_identifier", "identifier", "operator_name", "destructor_name"},
    )
    _LEADING_MEMBER_MODIFIERS = frozenset(
        {
            "virtual",
            "storage_class_specifier",
            "explicit_function_specifier",
            "inline",
            "friend",
        },
    )
    _TRAILING_MEMBER_MODIFIERS = frozenset(
        {"type_qualifier", "virtual_specifier", "noexcept", "ref_qualifier"},
    )

    def _extract_member_declaration_signature(
        self,
        node: Node,
        source: bytes,
    ) -> SignatureInfo | None:
        """Extract an in-class C++ member function declaration.

        ``std::string dispatch(const std::string& id) const override;`` is a
        ``field_declaration`` whose declarator is a ``function_declarator``,
        possibly wrapped in pointer or reference declarators that belong to
        the return type.
        """
        declarator = node.child_by_field_name("declarator")
        return_suffix = ""
        while declarator is not None and declarator.type in {
            "pointer_declarator",
            "reference_declarator",
        }:
            for child in declarator.children:
                if not child.is_named and child.type in {"*", "&", "&&"}:
                    return_suffix += child.type
                    break
            inner = declarator.child_by_field_name("declarator")
            if inner is None:
                inner = next(
                    (
                        child
                        for child in declarator.named_children
                        if child.type
                        in {
                            "function_declarator",
                            "pointer_declarator",
                            "reference_declarator",
                        }
                    ),
                    None,
                )
            declarator = inner
        if declarator is None or declarator.type != "function_declarator":
            return None

        name_node = declarator.child_by_field_name("declarator")
        if name_node is None or name_node.type not in self._MEMBER_NAME_TYPES:
            return None
        name = self._get_node_text(name_node, source)

        parameters = []
        params_node = declarator.child_by_field_name("parameters")
        if params_node:
            parameters = self._extract_parameters(params_node, source)

        return_type = None
        type_node = node.child_by_field_name("type")
        if type_node is not None:
            parts = [
                self._get_node_text(child, source)
                for child in node.children
                if child.type == "type_qualifier"
                and child.end_byte <= type_node.start_byte
            ]
            parts.append(self._get_node_text(type_node, source))
            return_type = " ".join(parts) + return_suffix

        modifiers = [
            self._get_node_text(child, source)
            for child in node.children
            if child.type in self._LEADING_MEMBER_MODIFIERS
        ]
        modifiers.extend(
            self._get_node_text(child, source)
            for child in declarator.children
            if child.type in self._TRAILING_MEMBER_MODIFIERS
        )
        default_value = node.child_by_field_name("default_value")
        if (
            default_value is not None
            and self._get_node_text(default_value, source) == "0"
        ):
            modifiers.append("pure")

        return SignatureInfo(
            name=name,
            parameters=parameters,
            return_type=return_type,
            decorators=[],
            modifiers=[modifier for modifier in modifiers if modifier],
        )

    def extract_docstring(self, node: Node, source: bytes) -> str | None:
        """Extract comment from a node."""
        # C/C++ uses // or /* */ for comments
        comment = self._extract_leading_comment(node, source)
        if comment:
            if comment.startswith("//"):
                return comment.strip("/").strip()
            if comment.startswith("/*"):
                return comment.strip("/*").strip("*/").strip()
        return None

    def _readers(self) -> Readers:
        return {
            **super()._readers(),
            "imports": (frozenset({"preproc_include"}), self._read_stripped_text),
            "definitions": (
                frozenset(
                    {
                        "declaration",
                        "enum_specifier",
                        "function_definition",
                        "struct_specifier",
                        "union_specifier",
                    }
                ),
                self._read_definitions,
            ),
        }

    def extract_imports(self, node: Node, source: bytes) -> list[str]:
        """Extract include statements."""
        return self._within("imports", node, source)

    def extract_calls(self, node: Node, source: bytes) -> list[dict[str, Any]]:
        """
        Extract C/C++-specific function calls.

        Handles:
        - Function calls: func()
        - Method calls (C++): obj.method(), obj->method()
        - Function pointer calls: (*func_ptr)()
        - Macro calls: MACRO()
        """
        calls = []
        # Each node with the answer to: is a call in it a misread declaration? ``None``
        # means that nothing says so yet, and ``False`` that the node is in real code.
        whole_file = node.type == "translation_unit"
        pending: list[tuple[Node, bool | None]] = [
            (node, None if whole_file else False)
        ]
        definitions = (
            [m.span() for m in _MACRO_DEFINITION.finditer(source)] if whole_file else []
        )
        while pending:
            n, misread = pending.pop()
            if n.type == "attribute_specifier":
                # ``__attribute__((format(printf, 1, 2)))`` calls no function.
                continue
            pending.extend(
                (child, self._is_misread(n, child, misread))
                for child in reversed(n.named_children)
            )
            if n.type == "call_expression" and (
                misread or self._is_in_definition(n, definitions)
            ):
                continue
            # C/C++ uses "call_expression" for function calls
            if n.type == "call_expression":
                func_node = n.child(0)
                if func_node:
                    call_info = self._extract_c_call_info(n, func_node, source)
                    # Some qualified templates already have a call span.
                    if call_info is None and self.is_cpp:
                        call_info = self._extract_cpp_template_call(
                            n, func_node, source
                        )
                    if call_info:
                        calls.append(call_info)
            elif self.is_cpp and n.type in {
                "new_expression",
                "compound_literal_expression",
                "field_initializer",
            }:
                call_info = self._extract_cpp_constructor(n, source)
                if call_info is not None:
                    calls.append(call_info)

        return calls

    @staticmethod
    def _is_misread(parent: Node, child: Node, misread: bool | None) -> bool | None:
        """Say whether calls in ``child`` are declarations for a compiler.

        After a syntax error, the parser reads ``Item *next(void);`` as a product and
        ``Item() = default;`` as an assignment. Outside of functions, a statement can
        only be the call of a macro, or an assignment in a function with a misread head.
        """
        if parent.type in _CODE_NODES:
            return False
        if misread is None and parent.type == "expression_statement":
            if child.type not in {"assignment_expression", "call_expression"}:
                return True
        elif misread is None and parent.type == "assignment_expression":
            statement = parent.parent
            if (
                statement is not None
                and statement.type == "expression_statement"
                and child == parent.child_by_field_name("left")
            ):
                return True
        return misread

    @staticmethod
    def _is_in_definition(node: Node, definitions: list[tuple[int, int]]) -> bool:
        """After a syntax error, the parser reads the text of ``#define`` as code."""
        index = bisect_right(definitions, (node.start_byte, node.end_byte)) - 1
        return index >= 0 and node.start_byte < definitions[index][1]

    @staticmethod
    def _is_comparison(arguments: Node | None) -> bool:
        """``a < b || c > (d)`` reads as a template with the argument ``b || c``."""
        return arguments is not None and any(
            child.type == "conditional_expression"
            or (
                child.type == "binary_expression"
                and (operator := child.child_by_field_name("operator")) is not None
                and operator.type in {"||", "&&", "or", "and"}
            )
            for child in arguments.named_children
        )

    def _extract_cpp_template_call(
        self, node: Node, callee: Node, source: bytes
    ) -> dict[str, Any] | None:
        arguments = node.child_by_field_name("arguments")
        if arguments is None or callee.has_error:
            return None
        target = (
            callee.child_by_field_name("field")
            if callee.type == "field_expression"
            else callee
        )
        target = self._cpp_terminal_name(target, unwrap_template=False)
        if target is None or target.type not in {
            "template_function",
            "template_method",
        }:
            return None
        name = target.child_by_field_name("name")
        if name is None or self._is_comparison(target.child_by_field_name("arguments")):
            return None
        func_name = self._get_node_text(name, source)
        if func_name in {
            "static_cast",
            "dynamic_cast",
            "const_cast",
            "reinterpret_cast",
        }:
            return None
        info = self._create_call_info(
            node,
            callee,
            source,
            func_name,
            callee_end=name.end_byte,
            arguments_start=arguments.start_byte,
        )
        self._leave_out_template(info, name, source)
        return info

    @staticmethod
    def _leave_out_template(info: dict[str, Any], name: Node, source: bytes) -> None:
        """``o.template make<int>(1)`` calls the same as ``o.make<int>(1)``."""
        dependent = name.parent.parent if name.parent is not None else None
        if dependent is not None and dependent.type == "dependent_name":
            before = source[info["callee_start"] : dependent.start_byte]
            after = source[name.start_byte : name.end_byte]
            info["raw_reference"] = (before + after).decode("utf-8")

    @staticmethod
    def _cpp_terminal_name(
        node: Node | None, *, unwrap_template: bool = True
    ) -> Node | None:
        while node is not None:
            if node.type == "qualified_identifier" or (
                unwrap_template
                and node.type
                in {"template_function", "template_method", "template_type"}
            ):
                node = node.child_by_field_name("name")
            elif node.type in {"dependent_name", "dependent_type"}:
                node = next((n for n in node.named_children if not n.is_extra), None)
            else:
                break
        return node

    def _extract_cpp_constructor(
        self, node: Node, source: bytes
    ) -> dict[str, Any] | None:
        if node.has_error:
            return None
        target: Node | None
        arguments: Node | None
        if node.type == "field_initializer":
            parts = [child for child in node.named_children if not child.is_extra]
            if len(parts) != 2 or parts[1].type not in {
                "argument_list",
                "initializer_list",
            }:
                return None
            target, arguments = parts
            if target.type == "field_identifier":
                # An unqualified initializer can name a member. The constructor's
                # own name, in a definition without a return type, is delegation.
                initializers = node.parent
                definition = initializers.parent if initializers is not None else None
                if definition is None or definition.child_by_field_name("type"):
                    return None
                declarator = definition.child_by_field_name("declarator")
                constructor = self._cpp_terminal_name(
                    declarator.child_by_field_name("declarator")
                    if declarator is not None
                    else None
                )
                if (
                    constructor is None
                    or constructor.type != "identifier"
                    or (
                        self._get_node_text(constructor, source)
                        != self._get_node_text(target, source)
                    )
                ):
                    return None
        else:
            target = node.child_by_field_name("type")
            if target is not None:
                if target.type == "dependent_type":
                    target = next(
                        (n for n in target.named_children if not n.is_extra), None
                    )
                elif target.type in {
                    "class_specifier",
                    "struct_specifier",
                    "union_specifier",
                }:
                    target = target.child_by_field_name("name")
            arguments = (
                node.child_by_field_name("value")
                if node.type == "compound_literal_expression"
                else node.child_by_field_name("arguments")
            )
            if (
                node.type == "new_expression"
                and arguments is None
                and _POINTER_TYPE.match(source, node.end_byte)
            ):
                # The grammar reads ``new X*(p)`` as a product. It allocates a pointer.
                return None

        name = self._cpp_terminal_name(target)
        if (
            target is None
            or target.has_error
            or name is None
            or name.type
            not in {
                "type_identifier",
                "field_identifier",
            }
            or self._get_node_text(name, source).split()[0] in _FUNDAMENTAL_TYPES
        ):
            return None
        info = self._create_call_info(
            node,
            target,
            source,
            self._get_node_text(name, source),
            callee_end=name.end_byte,
            arguments_start=(
                arguments.start_byte if arguments is not None else node.end_byte
            ),
        )
        info["type"] = "constructor"
        self._leave_out_template(info, name, source)
        return info

    def _extract_c_call_info(
        self,
        call_node: Node,
        func_node: Node,
        source: bytes,
    ) -> dict[str, Any] | None:
        """Extract C/C++-specific call information."""
        while func_node.type == "parenthesized_expression":
            # Function pointer call: (*func_ptr)()
            inner_node = func_node.children[1] if len(func_node.children) > 1 else None
            if inner_node is None:
                return None
            if inner_node.type == "pointer_expression":
                # Dereference pointer
                ptr_node = inner_node.children[-1] if inner_node.children else None
                if ptr_node and ptr_node.type == "identifier":
                    func_name = self._get_node_text(ptr_node, source)
                    return self._create_call_info(
                        call_node, func_node, source, func_name
                    )
            func_node = inner_node
        if func_node.type == "identifier":
            # Simple function call or macro
            return self._create_call_info(call_node, func_node, source)
        if func_node.type == "field_expression":
            # Method call: obj.method() or obj->method()
            field_node = self._find_child_by_type(func_node, "field_identifier")
            if field_node:
                func_name = self._get_node_text(field_node, source)
                return self._create_call_info(call_node, func_node, source, func_name)
        elif func_node.type == "qualified_identifier" and self.is_cpp:
            # C++ qualified calls: namespace::function()
            # Get the last identifier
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

        # Filter out C standard library functions and macros
        c_builtins = {
            "printf",
            "scanf",
            "fprintf",
            "fscanf",
            "sprintf",
            "sscanf",
            "malloc",
            "calloc",
            "realloc",
            "free",
            "exit",
            "abort",
            "strlen",
            "strcpy",
            "strncpy",
            "strcmp",
            "strncmp",
            "strcat",
            "memcpy",
            "memmove",
            "memset",
            "memcmp",
            "fopen",
            "fclose",
            "fread",
            "fwrite",
            "fgetc",
            "fputc",
            "NULL",
            "EOF",
            "stdin",
            "stdout",
            "stderr",
            "size_t",
            "FILE",
            "void",
            "int",
            "char",
            "float",
            "double",
            "long",
            "short",
            "unsigned",
            "signed",
            "const",
            "static",
        }

        if self.is_cpp:
            # Add C++ specific builtins
            cpp_builtins = {
                "std",
                "cout",
                "cin",
                "cerr",
                "endl",
                "string",
                "vector",
                "map",
                "set",
                "list",
                "queue",
                "stack",
                "deque",
                "unique_ptr",
                "shared_ptr",
                "weak_ptr",
                "make_unique",
                "make_shared",
                "new",
                "delete",
                "nullptr",
                "true",
                "false",
                "bool",
                "namespace",
                "class",
                "template",
                "typename",
                "auto",
            }
            c_builtins |= cpp_builtins

        dependencies -= c_builtins

        return dependencies

    def extract_exports(self, node: Node, source: bytes) -> list[str]:
        """Extract exported symbols."""
        exports = []

        # In C, functions not marked static are exported
        # In C++, we also need to consider class members
        if node.type == "function_definition":
            # Check if it's static
            is_static = False
            for child in node.children:
                if child.type == "storage_class_specifier":
                    if "static" in self._get_node_text(child, source):
                        is_static = True
                        break

            if not is_static:
                sig = self.extract_signature(node, source)
                if sig and sig.name:
                    exports.append(sig.name)

        return exports

    def _extract_parameters(self, params_node: Node, source: bytes) -> list[str]:
        """Extract parameter list from a parameter_list node."""
        parameters = []
        for child in params_node.children:
            if child.type in {
                "parameter_declaration",
                "optional_parameter_declaration",
                "variadic_parameter",
                "variadic_parameter_declaration",
            }:
                param_text = self._get_node_text(child, source)
                if param_text:
                    parameters.append(param_text)
            elif child.type == "...":
                # C++ spells a C-style variadic as an anonymous `...` token.
                parameters.append("...")
        return parameters

    def _extract_defined_symbols(self, node: Node, source: bytes) -> set[str]:
        """Extract symbols defined within this node."""
        return set(self._within("definitions", node, source))

    def _read_definitions(self, node: Node, source: bytes) -> Iterable[str]:
        """Read the symbols that this node itself defines."""
        if node.type == "declaration":
            # Variable declarations
            for declarator in self._find_all_declarators(node):
                if declarator.type == "identifier":
                    yield self._get_node_text(declarator, source)
        elif node.type == "function_definition":
            # Function definitions
            signature = self.extract_signature(node, source)
            if signature and signature.name:
                yield signature.name
        else:
            # Type definitions
            yield from self._read_child(node, source, "type_identifier")

    def _find_all_declarators(self, node: Node) -> list[Node]:
        """Find all declarators in a declaration node."""
        declarators = []
        pending = [(child, False) for child in reversed(node.children)]
        while pending:
            current, in_declarator = pending.pop()
            if in_declarator and current.type == "identifier":
                declarators.append(current)
            elif current.type in {
                "init_declarator",
                "declarator",
                "pointer_declarator",
                "array_declarator",
                "function_declarator",
            }:
                pending.extend([(child, True) for child in reversed(current.children)])
        return declarators

    def _get_all_descendants(self, node: Node) -> list[Node]:
        """Get all descendant nodes."""
        descendants = []
        pending = list(reversed(node.children))
        while pending:
            current = pending.pop()
            descendants.append(current)
            pending.extend(reversed(current.children))
        return descendants


class CppMetadataExtractor(CMetadataExtractor):
    """C++-specific metadata extraction implementation."""

    def __init__(self, language: str = "cpp"):
        """Initialize the C++ metadata extractor."""
        super().__init__(language="cpp")
