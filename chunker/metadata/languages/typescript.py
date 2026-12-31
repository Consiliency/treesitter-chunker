"""TypeScript-specific metadata extraction.

This module extends the JavaScript extractor to handle TypeScript-specific features.
"""

from collections.abc import Iterable

from tree_sitter import Node

from chunker.interfaces.metadata import SignatureInfo
from chunker.metadata.subtree import Readers

from .javascript import JavaScriptComplexityAnalyzer, JavaScriptMetadataExtractor


class TypeScriptMetadataExtractor(JavaScriptMetadataExtractor):
    """TypeScript-specific metadata extraction implementation."""

    def __init__(self, language: str = "typescript"):
        """Initialize the TypeScript metadata extractor."""
        super().__init__(language)

    def extract_signature(self, node: Node, source: bytes) -> SignatureInfo | None:
        """Extract function/method signature information with TypeScript-specific handling."""
        if node.type == "method_signature":
            base_signature: SignatureInfo | None = self._extract_method_signature(
                node,
                source,
            )
        else:
            base_signature = super().extract_signature(node, source)
        if not base_signature:
            return None
        if (
            self._is_abstract_method(
                node,
                source,
            )
            and "abstract" not in base_signature.modifiers
        ):
            base_signature.modifiers.append("abstract")
        if (
            self._is_overload_signature(
                node,
                source,
            )
            and "overload" not in base_signature.modifiers
        ):
            base_signature.modifiers.append("overload")
        return base_signature

    def _extract_method_signature(
        self,
        node: Node,
        source: bytes,
    ) -> SignatureInfo:
        """Extract signature metadata from a TypeScript ``method_signature`` node."""
        name_node = self._find_child_by_type(node, "property_identifier")
        if not name_node:
            name_node = self._find_child_by_type(node, "identifier")
        if not name_node:
            name_node = node.child_by_field_name("name")
        name = self._get_node_text(name_node, source) if name_node else "<anonymous>"

        params_node = self._find_child_by_type(node, "formal_parameters")
        parameters = (
            self._extract_parameters(params_node, source) if params_node else []
        )

        return_type: str | None = None
        # The field also covers ``x is T`` and ``asserts x`` annotations.
        return_type_node = node.child_by_field_name("return_type")
        if return_type_node:
            return_type = (
                self._get_node_text(return_type_node, source).strip(":").strip()
            )

        decorators: list[str] = []
        if node.parent and node.parent.type == "decorator":
            decorators.append(self._get_node_text(node.parent, source).strip("@"))

        modifiers: list[str] = []
        if self._is_interface_method(node):
            modifiers.append("interface_method")
        for child in node.children:
            if child.type == "accessibility_modifier":
                modifier_text = self._get_node_text(child, source)
                if modifier_text and modifier_text not in modifiers:
                    modifiers.append(modifier_text)
            elif (
                child.type
                in {
                    "static",
                    "private",
                    "public",
                    "protected",
                    "readonly",
                    "async",
                }
                and child.type not in modifiers
            ):
                modifiers.append(child.type)

        return SignatureInfo(
            name=name,
            parameters=parameters,
            return_type=return_type,
            decorators=decorators,
            modifiers=modifiers,
        )

    @staticmethod
    def _is_interface_method(node: Node) -> bool:
        """Check if a method signature is declared directly in an interface body."""
        return (
            node.type == "method_signature"
            and node.parent is not None
            and node.parent.type == "interface_body"
            and node.parent.parent is not None
            and node.parent.parent.type == "interface_declaration"
        )

    def _readers(self) -> Readers:
        return {
            **super()._readers(),
            "type_imports": (
                frozenset({"import_statement"}),
                self._read_type_imports,
            ),
            "type_references": (
                frozenset({"generic_type", "type_identifier"}),
                self._read_type_reference,
            ),
        }

    def extract_dependencies(self, node: Node, source: bytes) -> set[str]:
        """Extract dependencies with TypeScript type imports."""
        dependencies = super().extract_dependencies(node, source)
        type_imports = self._extract_type_imports(node, source)
        dependencies.update(type_imports)
        type_refs = self._extract_type_references(node, source)
        dependencies.update(type_refs)
        return dependencies

    def extract_exports(self, node: Node, source: bytes) -> set[str]:
        """Extract exports including TypeScript-specific exports."""
        exports = super().extract_exports(node, source)
        if node.type in {"interface_declaration", "type_alias_declaration"}:
            name_node = self._find_child_by_type(node, "type_identifier")
            if name_node:
                exports.add(self._get_node_text(name_node, source))
        elif node.type == "enum_declaration":
            name_node = self._find_child_by_type(node, "identifier")
            if name_node:
                exports.add(self._get_node_text(name_node, source))
        return exports

    # The nodes that can have the keyword ``abstract`` as a direct child.
    _WITH_ABSTRACT = frozenset(
        {
            "ERROR",
            "abstract_class_declaration",
            "abstract_method_signature",
            "construct_signature",
            "constructor_type",
            "public_field_definition",
        }
    )

    @classmethod
    def _is_abstract_method(cls, node: Node, _source: bytes) -> bool:
        """Check if method is abstract."""
        parent = node.parent
        # A search in a file or class with thousands of functions, for each of them,
        # would take quadratic time.
        if parent is None or parent.type not in cls._WITH_ABSTRACT:
            return False
        return any(
            sibling.type == "abstract" and sibling.end_byte <= node.start_byte
            for sibling in parent.children
        )

    def _is_overload_signature(self, node: Node, source: bytes) -> bool:
        """Check if this is a function or class method overload signature."""
        if node.type == "function_signature":
            return True
        if (
            node.type != "method_signature"
            or node.parent is None
            or node.parent.type != "class_body"
        ):
            return False
        # An ambient class declares every method without a body, so only another
        # declaration of the same name makes this one an overload.
        name = self._overload_name(node, source)
        return name is not None and any(
            sibling != node and self._overload_name(sibling, source) == name
            for sibling in node.parent.named_children
        )

    def _overload_name(self, node: Node, source: bytes) -> tuple[str, bool] | None:
        """Return the name and static flag of a method that can be overloaded."""
        if node.type not in {"method_signature", "method_definition"}:
            return None
        child_types = {child.type for child in node.children}
        name_node = node.child_by_field_name("name")
        if name_node is None or child_types & {"get", "set"}:
            return None
        return self._get_node_text(name_node, source), "static" in child_types

    def _extract_type_imports(self, node: Node, source: bytes) -> set[str]:
        """Extract type-only imports."""
        return set(self._within("type_imports", node, source))

    def _read_type_imports(self, node: Node, source: bytes) -> Iterable[str]:
        type_imports: set[str] = set()
        self._process_type_import(node, source, type_imports)
        return type_imports

    def _process_type_import(self, node: Node, source: bytes, type_imports: set[str]):
        """Process a potential type import statement."""
        text = self._get_node_text(node, source)
        if "import type" not in text:
            return

        import_clause = self._find_child_by_type(node, "import_clause")
        if not import_clause:
            return

        named_imports = self._find_child_by_type(import_clause, "named_imports")
        if not named_imports:
            return

        self._extract_named_type_imports(named_imports, source, type_imports)

    def _extract_named_type_imports(
        self,
        named_imports: Node,
        source: bytes,
        type_imports: set[str],
    ):
        """Extract individual type imports from named imports."""
        for child in named_imports.children:
            if child.type != "import_specifier":
                continue

            id_node = self._find_child_by_type(child, "identifier")
            if id_node:
                type_imports.add(self._get_node_text(id_node, source))

    def _extract_type_references(self, node: Node, source: bytes) -> set[str]:
        """Extract referenced type names."""
        return set(self._within("type_references", node, source))

    def _read_type_reference(self, node: Node, source: bytes) -> Iterable[str]:
        if node.type == "type_identifier":
            return self._read_text(node, source)
        return self._read_child(node, source, "type_identifier")


class TypeScriptComplexityAnalyzer(JavaScriptComplexityAnalyzer):
    """TypeScript-specific complexity analysis."""

    def __init__(self):
        """Initialize with TypeScript language."""
        super(JavaScriptComplexityAnalyzer, self).__init__("typescript")
        self._decision_points = self._get_decision_point_types()
        self._cognitive_factors = self._get_cognitive_complexity_factors()

    def _get_decision_point_types(self) -> set[str]:
        """Get TypeScript-specific decision point types."""
        js_points = super()._get_decision_point_types()
        ts_specific = {"as_expression", "satisfies_expression", "non_null_expression"}
        return js_points.union(ts_specific)

    def _get_cognitive_complexity_factors(self) -> dict[str, int]:
        """Get TypeScript-specific cognitive complexity factors."""
        js_factors = super()._get_cognitive_complexity_factors()
        ts_specific = {
            "as_expression": 0,
            "satisfies_expression": 0,
            "non_null_expression": 1,
            "type_predicate": 1,
        }
        return {**js_factors, **ts_specific}
