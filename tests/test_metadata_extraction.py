"""Tests for metadata extraction functionality."""

import pytest

from chunker.core import chunk_text
from chunker.metadata import MetadataExtractorFactory
from chunker.metadata.languages import (
    JavaScriptComplexityAnalyzer,
    JavaScriptMetadataExtractor,
    PythonComplexityAnalyzer,
    PythonMetadataExtractor,
    TypeScriptMetadataExtractor,
)
from chunker.parser import get_parser


class TestMetadataExtractorFactory:
    """Test the metadata extractor factory."""

    @staticmethod
    def test_create_python_extractor():
        """Test creating Python metadata extractor."""
        extractor = MetadataExtractorFactory.create_extractor("python")
        assert isinstance(extractor, PythonMetadataExtractor)

    @staticmethod
    def test_create_javascript_extractor():
        """Test creating JavaScript metadata extractor."""
        extractor = MetadataExtractorFactory.create_extractor("javascript")
        assert isinstance(extractor, JavaScriptMetadataExtractor)

    @staticmethod
    def test_create_typescript_extractor():
        """Test creating TypeScript metadata extractor."""
        extractor = MetadataExtractorFactory.create_extractor("typescript")
        assert isinstance(extractor, TypeScriptMetadataExtractor)

    @staticmethod
    def test_create_unsupported_language():
        """Test creating extractor for unsupported language."""
        extractor = MetadataExtractorFactory.create_extractor("cobol")
        assert extractor is None

    @staticmethod
    def test_create_analyzer():
        """Test creating complexity analyzer."""
        analyzer = MetadataExtractorFactory.create_analyzer("python")
        assert isinstance(analyzer, PythonComplexityAnalyzer)

    @staticmethod
    def test_create_both():
        """Test creating both extractor and analyzer."""
        extractor, analyzer = MetadataExtractorFactory.create_both(
            "javascript",
        )
        assert isinstance(extractor, JavaScriptMetadataExtractor)
        assert isinstance(analyzer, JavaScriptComplexityAnalyzer)

    @staticmethod
    def test_is_supported():
        """Test language support check."""
        assert MetadataExtractorFactory.is_supported("python")
        assert MetadataExtractorFactory.is_supported("javascript")
        assert MetadataExtractorFactory.is_supported("typescript")
        assert not MetadataExtractorFactory.is_supported("cobol")

    @staticmethod
    def test_supported_languages():
        """Test getting list of supported languages."""
        languages = MetadataExtractorFactory.supported_languages()
        assert "python" in languages
        assert "javascript" in languages
        assert "typescript" in languages
        assert "jsx" in languages
        assert "tsx" in languages


class TestPythonMetadataExtraction:
    """Test Python-specific metadata extraction."""

    @pytest.fixture
    def extractor(self):
        return PythonMetadataExtractor()

    @pytest.fixture
    def analyzer(self):
        return PythonComplexityAnalyzer()

    @staticmethod
    def test_extract_simple_function_signature(extractor):
        """Test extracting signature from simple function."""
        code = '\ndef hello():\n    print("Hello, world!")\n'
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature is not None
        assert signature.name == "hello"
        assert signature.parameters == []
        assert signature.return_type is None
        assert signature.decorators == []
        assert signature.modifiers == []

    @staticmethod
    def test_extract_function_with_parameters(extractor):
        """Test extracting function with parameters."""
        code = """
def greet(name: str, age: int = 18) -> str:
    return f"Hello {name}, you are {age}\"
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "greet"
        assert len(signature.parameters) == 2
        assert signature.parameters[0]["name"] == "name"
        assert signature.parameters[0]["type"] == "str"
        assert signature.parameters[1]["name"] == "age"
        assert signature.parameters[1]["type"] == "int"
        assert signature.parameters[1]["default"] == "18"
        assert signature.return_type == "str"

    @staticmethod
    def test_extract_decorated_function(extractor):
        """Test extracting decorated function."""
        code = """
@staticmethod
@lru_cache(maxsize=128)
def compute(x: int) -> int:
    return x * x
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        decorated_node = tree.root_node.children[0]
        func_node = None
        for child in decorated_node.children:
            if child.type == "function_definition":
                func_node = child
                break
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "compute"
        assert "staticmethod" in signature.decorators
        assert "lru_cache(maxsize=128)" in signature.decorators
        assert "staticmethod" in signature.modifiers

    @staticmethod
    def test_extract_async_function(extractor):
        """Test extracting async function."""
        code = '\nasync def fetch_data(url: str) -> dict:\n    return {"data": "example"}\n'
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "fetch_data"
        assert "async" in signature.modifiers

    @staticmethod
    def test_extract_docstring(extractor):
        """Test extracting docstring."""
        code = """
def calculate(x: int, y: int) -> int:
    ""\"Calculate the sum of two numbers.

    Args:
        x: First number
        y: Second number

    Returns:
        The sum of x and y
    ""\"
    return x + y
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        docstring = extractor.extract_docstring(func_node, code.encode())
        assert docstring is not None
        assert "Calculate the sum of two numbers" in docstring
        assert "Args:" in docstring
        assert "Returns:" in docstring

    @staticmethod
    def test_extract_dependencies(extractor):
        """Test extracting dependencies."""
        code = """
def process_data(data: List[str]) -> Dict[str, int]:
    result = defaultdict(int)
    for item in data:
        cleaned = clean_text(item)
        result[cleaned] += 1
    return dict(result)
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        dependencies = extractor.extract_dependencies(func_node, code.encode())
        assert "List" in dependencies
        assert "Dict" in dependencies
        assert "defaultdict" in dependencies
        assert "clean_text" in dependencies
        assert "result" not in dependencies
        assert "item" not in dependencies
        assert "cleaned" not in dependencies

    @staticmethod
    def test_cyclomatic_complexity_simple(analyzer):
        """Test cyclomatic complexity for simple function."""
        code = "\ndef simple():\n    return 42\n"
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        complexity = analyzer.calculate_cyclomatic_complexity(func_node)
        assert complexity == 1

    @staticmethod
    def test_cyclomatic_complexity_with_conditions(analyzer):
        """Test cyclomatic complexity with conditions."""
        code = """
def check_value(x):
    if x > 0:
        if x > 10:
            return "large"
        else:
            return "small"
    elif x < 0:
        return "negative"
    else:
        return "zero\"
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        complexity = analyzer.calculate_cyclomatic_complexity(func_node)
        assert complexity == 4

    @staticmethod
    def test_cognitive_complexity(analyzer):
        """Test cognitive complexity calculation."""
        code = """
def complex_logic(items):
    total = 0
    for item in items:  # +1
        if item > 0:    # +2 (1 + 1 for nesting)
            if item % 2 == 0:  # +3 (1 + 2 for nesting)
                total += item
            else:
                total -= item
    return total
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        complexity = analyzer.calculate_cognitive_complexity(func_node)
        assert complexity >= 6

    @staticmethod
    def test_nesting_depth(analyzer):
        """Test nesting depth calculation."""
        code = """
def nested_function():
    if True:
        for i in range(10):
            while i > 0:
                if i % 2 == 0:
                    pass
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        depth = analyzer.calculate_nesting_depth(func_node)
        assert depth == 4

    @staticmethod
    def test_logical_lines_count(analyzer):
        """Test counting logical lines."""
        code = """
def example():
    # This is a comment
    x = 1  # inline comment

    ""\"
    This is a docstring
    spanning multiple lines
    ""\"

    y = 2
    return x + y
"""
        parser = get_parser("python")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        lines = analyzer.count_logical_lines(func_node, code.encode())
        assert lines >= 3


class TestJavaScriptMetadataExtraction:
    """Test JavaScript-specific metadata extraction."""

    @pytest.fixture
    def extractor(self):
        return JavaScriptMetadataExtractor()

    @pytest.fixture
    def analyzer(self):
        return JavaScriptComplexityAnalyzer()

    @staticmethod
    def test_extract_function_declaration(extractor):
        """Test extracting function declaration."""
        code = """
function greet(name, age = 18) {
    return `Hello ${name}, you are ${age}`;
}
"""
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "greet"
        assert len(signature.parameters) == 2
        assert signature.parameters[0]["name"] == "name"
        assert signature.parameters[1]["name"] == "age"
        assert signature.parameters[1]["default"] == "18"

    @staticmethod
    def test_extract_arrow_function(extractor):
        """Test extracting arrow function."""
        code = "\nconst multiply = (a, b) => a * b;\n"
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        arrow_func = None

        def find_arrow_func(node):
            nonlocal arrow_func
            if node.type == "arrow_function":
                arrow_func = node
                return
            for child in node.children:
                find_arrow_func(child)

        find_arrow_func(tree.root_node)
        assert arrow_func is not None, "Arrow function not found in AST"
        signature = extractor.extract_signature(arrow_func, code.encode())
        assert signature.name == "<anonymous>"
        assert len(signature.parameters) == 2

    @staticmethod
    def test_extract_async_function(extractor):
        """Test extracting async function."""
        code = "\nasync function fetchData(url) {\n    return await fetch(url);\n}\n"
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "fetchData"
        assert "async" in signature.modifiers

    @staticmethod
    def test_extract_generator_function(extractor):
        """Test extracting generator function."""
        code = """
function* fibonacci() {
    let a = 0, b = 1;
    while (true) {
        yield a;
        [a, b] = [b, a + b];
    }
}
"""
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "fibonacci"
        assert "generator" in signature.modifiers

    @staticmethod
    def test_extract_jsdoc(extractor):
        """Test extracting JSDoc comments."""
        code = """
/**
 * Calculates the area of a rectangle.
 * @param {number} width - The width of the rectangle
 * @param {number} height - The height of the rectangle
 * @returns {number} The area of the rectangle
 */
function calculateArea(width, height) {
    return width * height;
}
"""
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[1]
        docstring = extractor.extract_docstring(func_node, code.encode())
        assert docstring is not None
        assert "Calculates the area of a rectangle" in docstring

    @staticmethod
    def test_javascript_complexity(analyzer):
        """Test JavaScript complexity analysis."""
        code = """
function processItems(items) {
    let result = [];
    for (let item of items) {
        if (item && item.active) {
            try {
                result.push(transform(item));
            } catch (e) {
                console.error(e);
            }
        }
    }
    return result;
}
"""
        parser = get_parser("javascript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        cyclomatic = analyzer.calculate_cyclomatic_complexity(func_node)
        assert cyclomatic >= 4
        cognitive = analyzer.calculate_cognitive_complexity(func_node)
        assert cognitive >= 5


class TestTypeScriptMetadataExtraction:
    """Test TypeScript-specific metadata extraction."""

    @pytest.fixture
    def extractor(self):
        return TypeScriptMetadataExtractor()

    @staticmethod
    def test_extract_typed_function(extractor):
        """Test extracting TypeScript function with types."""
        code = "\nfunction add(a: number, b: number): number {\n    return a + b;\n}\n"
        parser = get_parser("typescript")
        tree = parser.parse(code.encode())
        assert not tree.root_node.has_error
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature is not None
        assert signature.name == "add"
        assert len(signature.parameters) == 2
        assert signature.parameters[0]["name"] == "a"
        assert signature.parameters[0]["type"] == "number"
        assert signature.parameters[1]["name"] == "b"
        assert signature.parameters[1]["type"] == "number"
        assert signature.return_type == "number"
        assert "interface_method" not in signature.modifiers

    @staticmethod
    def test_extract_interface_method(extractor):
        """Test extracting interface method signatures from an interface body."""
        code = """
interface Calculator {
    add(a: number, b: number): number;
    subtract(a: number, b: number): number;
}
"""
        source = code.encode()
        parser = get_parser("typescript")
        tree = parser.parse(source)
        assert not tree.root_node.has_error
        interface_node = tree.root_node.named_children[0]
        assert interface_node.type == "interface_declaration"
        body_node = interface_node.child_by_field_name("body")
        assert body_node is not None
        assert body_node.type == "interface_body"
        method_nodes = [
            child
            for child in body_node.named_children
            if child.type == "method_signature"
        ]
        assert len(method_nodes) == 2

        signatures = [
            extractor.extract_signature(method_node, source)
            for method_node in method_nodes
        ]
        assert all(signature is not None for signature in signatures)
        by_name = {signature.name: signature for signature in signatures}
        assert set(by_name) == {"add", "subtract"}

        expected_params = [
            {"name": "a", "type": "number", "default": None},
            {"name": "b", "type": "number", "default": None},
        ]
        for method_name in ("add", "subtract"):
            signature = by_name[method_name]
            assert signature.name == method_name
            assert signature.parameters == expected_params
            assert signature.return_type == "number"
            assert "interface_method" in signature.modifiers
            assert "overload" not in signature.modifiers

    @staticmethod
    def test_interface_method_negative_controls(extractor):
        """Non-interface declarations must not be labeled as interface methods."""
        code = """
class CalculatorImpl {
    add(a: number, b: number): number;
    add(a: number, b: number): number {
        return a + b;
    }
}

type CalculatorType = {
    multiply(a: number, b: number): number;
};

interface HasValue {
    value: number;
}
"""
        source = code.encode()
        parser = get_parser("typescript")
        tree = parser.parse(source)
        assert not tree.root_node.has_error

        class_node, type_alias_node, interface_node = tree.root_node.named_children
        class_body = class_node.child_by_field_name("body")
        assert class_body is not None
        class_method_sig = next(
            child
            for child in class_body.named_children
            if child.type == "method_signature"
        )
        class_method_def = next(
            child
            for child in class_body.named_children
            if child.type == "method_definition"
        )

        overload_sig = extractor.extract_signature(class_method_sig, source)
        assert overload_sig is not None
        assert overload_sig.name == "add"
        assert overload_sig.return_type == "number"
        assert "interface_method" not in overload_sig.modifiers
        assert "overload" in overload_sig.modifiers

        method_def_sig = extractor.extract_signature(class_method_def, source)
        assert method_def_sig is not None
        assert method_def_sig.name == "add"
        assert "interface_method" not in method_def_sig.modifiers

        object_type = type_alias_node.child_by_field_name("value")
        assert object_type is not None
        object_method_sig = next(
            child
            for child in object_type.named_children
            if child.type == "method_signature"
        )
        object_sig = extractor.extract_signature(object_method_sig, source)
        assert object_sig is not None
        assert object_sig.name == "multiply"
        assert object_sig.return_type == "number"
        assert "interface_method" not in object_sig.modifiers
        assert "overload" not in object_sig.modifiers

        interface_body = interface_node.child_by_field_name("body")
        assert interface_body is not None
        prop_sig = next(
            child
            for child in interface_body.named_children
            if child.type == "property_signature"
        )
        assert extractor.extract_signature(prop_sig, source) is None
        assert extractor.extract_signature(interface_node, source) is None

        js_extractor = JavaScriptMetadataExtractor()
        assert js_extractor.extract_signature(class_method_sig, source) is None
        assert js_extractor.extract_signature(object_method_sig, source) is None

    @staticmethod
    @pytest.mark.parametrize(
        ("member", "name", "return_type"),
        [
            ("isText(x: unknown): x is string;", "isText", "x is string"),
            ("check(x: unknown): asserts x;", "check", "asserts x"),
            ("[Symbol.iterator](): Iterator<T>;", "[Symbol.iterator]", "Iterator<T>"),
            ("close?();", "close", None),
        ],
    )
    def test_interface_method_name_and_return_forms(
        extractor, member, name, return_type
    ):
        """Less common names and return annotations are read in full."""
        source = f"interface Box<T> {{ {member} }}".encode()
        tree = get_parser("typescript").parse(source)
        assert not tree.root_node.has_error
        body = tree.root_node.named_children[0].child_by_field_name("body")
        signature = extractor.extract_signature(body.named_children[0], source)
        assert signature is not None
        assert (signature.name, signature.return_type) == (name, return_type)

    @staticmethod
    def test_ambient_class_methods_are_overloads_only_when_repeated(extractor):
        """A bodiless method is an overload only if its name is declared again."""
        source = b"""
declare class Store {
    load(id: string): string;
    get size(): number;
    set size(value: number);
    find(id: string): string;
    find(id: number): string;
    static find(id: number): Store;
}
"""
        tree = get_parser("typescript").parse(source)
        assert not tree.root_node.has_error
        class_node = tree.root_node.named_children[0].named_children[0]
        methods = [
            child
            for child in class_node.child_by_field_name("body").named_children
            if child.type == "method_signature"
        ]
        signatures = [extractor.extract_signature(node, source) for node in methods]
        assert [(sig.name, sig.modifiers) for sig in signatures] == [
            ("load", []),
            ("size", []),
            ("size", []),
            ("find", ["overload"]),
            ("find", ["overload"]),
            ("find", ["static"]),
        ]

    @staticmethod
    @pytest.mark.parametrize("language", ["typescript", "tsx"])
    def test_interface_method_chunk_output_is_unchanged(language):
        """Extractor support does not alter chunk metadata or the symbol ID."""
        code = "interface Calculator {\n    add(a: number, b: number): number;\n}\n"
        chunks = chunk_text(code, language, "calculator.ts")
        (method,) = [c for c in chunks if c.node_type == "method_signature"]
        assert "signature" not in method.metadata
        assert method.symbol_id is None

    @staticmethod
    def test_extract_optional_parameter_type(extractor):
        """Optional parameters (``x?: type``) must keep their type annotation.

        Regression test: the ``optional_parameter`` branch of
        ``_parse_parameter`` used to read the name but never the
        ``type_annotation`` child, silently dropping the type for every
        optional param while the adjacent ``required_parameter`` branch kept
        it.
        """
        code = "\nfunction greet(name?: string, age: number): string {\n    return name;\n}\n"
        parser = get_parser("typescript")
        tree = parser.parse(code.encode())
        func_node = tree.root_node.children[0]
        signature = extractor.extract_signature(func_node, code.encode())
        assert signature.name == "greet"
        assert len(signature.parameters) == 2
        assert signature.parameters[0]["name"] == "name?"
        assert signature.parameters[0]["type"] == "string"
        assert signature.parameters[1]["name"] == "age"
        assert signature.parameters[1]["type"] == "number"


class TestIntegrationWithChunker:
    """Test metadata extraction integration with chunker."""

    @staticmethod
    def test_chunk_with_metadata_python():
        """Test chunking Python code with metadata extraction."""
        code = """
def factorial(n: int) -> int:
    ""\"Calculate factorial of n.""\"
    if n <= 1:
        return 1
    return n * factorial(n - 1)

class Calculator:
    def add(self, a: int, b: int) -> int:
        return a + b
"""
        chunks = chunk_text(code, "python", extract_metadata=True)
        factorial_chunk = next(
            c for c in chunks if c.node_type == "function_definition"
        )
        assert factorial_chunk.metadata is not None
        assert factorial_chunk.metadata["signature"]["name"] == "factorial"
        assert factorial_chunk.metadata["docstring"] == "Calculate factorial of n."
        assert factorial_chunk.metadata["complexity"]["cyclomatic"] == 2
        deps = factorial_chunk.metadata.get("dependencies", [])
        assert "factorial" in deps or len(deps) == 0
        add_chunk = next(
            (c for c in chunks if c.node_type == "method_definition"),
            None,
        )
        if add_chunk:
            assert add_chunk.metadata is not None
            assert add_chunk.metadata["signature"]["name"] == "add"
            assert add_chunk.metadata["signature"]["parameters"][0]["name"] == "self"
        else:
            assert any(c.node_type == "class_definition" for c in chunks)

    @staticmethod
    def test_chunk_without_metadata():
        """Test chunking without metadata extraction."""
        code = "\ndef simple():\n    return 42\n"
        chunks = chunk_text(code, "python", extract_metadata=False)
        assert len(chunks) == 1
        assert chunks[0].metadata == {}

    @staticmethod
    def test_chunk_with_retrieval_metadata_opt_in():
        """Test retrieval metadata is only added when requested."""
        code = """
class Calculator:
    def add(self, a, b):
        return a + b
"""
        default_chunks = chunk_text(code, "python", extract_metadata=True)
        enriched_chunks = chunk_text(
            code,
            "python",
            extract_metadata=True,
            include_retrieval_metadata=True,
        )

        default_chunk = next(
            c
            for c in default_chunks
            if c.metadata.get("signature", {}).get("name") == "add"
        )
        enriched_chunk = next(
            c
            for c in enriched_chunks
            if c.metadata.get("signature", {}).get("name") == "add"
        )

        assert "semantic_text" not in default_chunk.metadata
        assert enriched_chunk.metadata["kind"] == "method"
        assert enriched_chunk.metadata["symbol"] == "add"
        assert enriched_chunk.metadata["parent_symbol"] == "Calculator"
        assert enriched_chunk.metadata["qualified_name"] == "Calculator.add"
        assert "content:" in enriched_chunk.metadata["semantic_text"]

    @staticmethod
    def test_chunk_with_retrieval_metadata_cross_language():
        """Test retrieval metadata uses shared normalization across languages."""
        javascript_code = """
function greet(name) {
    return `hello ${name}`;
}
"""
        go_code = """
package main

func Greet(name string) string {
    return name
}
"""

        javascript_chunks = chunk_text(
            javascript_code,
            "javascript",
            extract_metadata=True,
            include_retrieval_metadata=True,
        )
        go_chunks = chunk_text(
            go_code,
            "go",
            extract_metadata=True,
            include_retrieval_metadata=True,
        )

        js_chunk = next(
            c for c in javascript_chunks if c.node_type == "function_declaration"
        )
        go_chunk = next(c for c in go_chunks if c.node_type == "function_declaration")

        for chunk in (js_chunk, go_chunk):
            assert chunk.metadata["kind"] == "function"
            assert chunk.metadata["symbol"]
            assert chunk.metadata["semantic_path"]
            assert chunk.metadata["semantic_text"]

    @staticmethod
    def test_chunk_with_metadata_javascript():
        """Test chunking JavaScript code with metadata."""
        code = """
/**
 * Greet a person
 * @param {string} name - Person's name
 */
function greet(name) {
    console.log(`Hello, ${name}!`);
}

const utils = {
    async fetchData(url) {
        const response = await fetch(url);
        return response.json();
    }
};
"""
        chunks = chunk_text(code, "javascript", extract_metadata=True)
        greet_chunk = next(
            (c for c in chunks if c.node_type == "function_declaration"),
            None,
        )
        assert greet_chunk is not None, "Expected function_declaration chunk not found"
        assert greet_chunk.metadata is not None
        assert greet_chunk.metadata["signature"]["name"] == "greet"
        assert "Greet a person" in greet_chunk.metadata["docstring"]
        deps = greet_chunk.metadata.get("dependencies", [])
        assert isinstance(deps, list)
        fetch_chunk = next(
            (c for c in chunks if c.node_type == "method_definition"),
            None,
        )
        assert fetch_chunk is not None, "Expected method_definition chunk not found"
        assert "async" in fetch_chunk.metadata["signature"]["modifiers"]
        deps = fetch_chunk.metadata.get("dependencies", [])
        assert isinstance(deps, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
