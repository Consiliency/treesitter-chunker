"""Nested chunks get the same parent context wherever the parent starts."""

import copy
import pickle
from types import SimpleNamespace

import pytest

from chunker.languages.c import CPlugin
from chunker.languages.cpp import CppPlugin
from chunker.languages.javascript import JavaScriptPlugin
from chunker.languages.julia import JuliaPlugin
from chunker.languages.matlab import MATLABPlugin
from chunker.languages.ocaml import OCamlPlugin
from chunker.languages.python import PythonPlugin
from chunker.languages.r import RPlugin
from chunker.languages.rust import RustPlugin
from chunker.languages.typescript import TypeScriptPlugin
from chunker.types import CodeChunk, compute_node_id

# plugin, extension, comment, source, {(node type, start of content): context}
CASES = {
    "c": (
        CPlugin,
        "c",
        "/* {} */",
        "struct Foo { union Bar { int a; } b; };\n"
        "int outer(void) { struct Inner { int x; } y; return 0; }\n",
        {
            ("union_specifier", "union Bar"): "struct Foo",
            ("struct_specifier", "struct Inner"): "function outer",
        },
    ),
    "cpp": (
        CppPlugin,
        "cpp",
        "/* {} */",
        "class Foo { int bar() { return 1; } };\n"
        "template <typename T> class Box { T get() { return v; } };\n",
        {
            ("function_definition", "int bar"): "Foo",
            ("class_specifier", "class Box"): "Box",
            ("function_definition", "T get"): "Box::Box",
        },
    ),
    "javascript": (
        JavaScriptPlugin,
        "js",
        "// {}",
        "class Foo { bar() { const f = () => 1; } }\n"
        "function g() { function h() {} }\n",
        {
            ("method_definition", "bar()"): "class Foo",
            ("variable_declarator", "f ="): "method bar",
            ("function_declaration", "function h"): "function g",
        },
    ),
    "julia": (
        JuliaPlugin,
        "jl",
        "# {}",
        "module Foo\nfunction baz()\n  1\nend\nend\n",
        {("function_definition", "function baz"): "module:Foo"},
    ),
    "matlab": (
        MATLABPlugin,
        "m",
        "% {}",
        "classdef Foo\n  methods\n    function r = bar(obj)\n"
        "      r = 1;\n    end\n  end\nend\n",
        {("function_definition", "function r = bar"): "class:Foo"},
    ),
    "ocaml": (
        OCamlPlugin,
        "ml",
        "(* {} *)",
        "module Foo = struct\n  let bar x = x\nend\n"
        "class baz = object\n  method m = let f y = y in f 1\nend\n",
        {
            ("value_definition", "let bar"): "module:Foo",
            ("value_definition", "let f"): "class:baz",
        },
    ),
    "python": (
        PythonPlugin,
        "py",
        "# {}",
        "class Foo:\n    def bar(self):\n        def baz(): pass\n",
        {
            ("function_definition", "def bar"): "Foo",
            ("function_definition", "def baz"): "Foo.bar",
        },
    ),
    "rust": (
        RustPlugin,
        "rs",
        "// {}",
        "impl Foo { fn bar() -> i32 { 1 } }\nmod m { struct S; }\n",
        {
            ("function_item", "fn bar"): "impl Foo",
            ("block", "{ 1 }"): "impl Foo::bar",
            ("struct_item", "struct S"): "m",
        },
    ),
    "typescript": (
        TypeScriptPlugin,
        "ts",
        "// {}",
        "class Foo { bar(): void {} }\n"
        "namespace N { interface I { a: number } }\n"
        "abstract class A { m() {} }\n",
        {
            ("method_definition", "bar()"): "class Foo",
            ("interface_declaration", "interface I"): "namespace N",
            ("method_definition", "m()"): "abstract class A",
        },
    ),
}


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
@pytest.mark.parametrize(
    "text",
    [None, "x", "é日本", "é日本 " * 40],
    ids=["none", "ascii", "multibyte", "long"],
)
@pytest.mark.parametrize("language", CASES)
def test_parent_context_does_not_depend_on_preceding_text(
    language, text, newline, tmp_path
):
    plugin_class, extension, comment, body, expected = CASES[language]
    header = "" if text is None else comment.format(text) + "\n"
    source = (header + body).replace("\n", newline).encode()
    path = tmp_path / f"example.{extension}"
    path.write_bytes(source)
    plugin = plugin_class()

    chunks = plugin.chunk_file(path)

    actual = {}
    for node_type, start in expected:
        (chunk,) = (
            c
            for c in chunks
            if c.node_type == node_type and c.content.startswith(start)
        )
        actual[node_type, start] = chunk.parent_context
        assert source[chunk.byte_start : chunk.byte_end] == chunk.content.encode()
        assert chunk.chunk_id == compute_node_id(
            str(path), plugin.language_name, [], chunk.byte_start, chunk.content
        )
    assert actual == expected


def test_invalid_utf8_inside_the_parent_does_not_shift_its_name(tmp_path):
    path = tmp_path / "example.c"
    path.write_bytes(b"struct /* \xe9\xe9 */ Foo { union Bar { int a; } b; };\n")

    contexts = [(c.node_type, c.parent_context) for c in CPlugin().chunk_file(path)]

    assert contexts == [("struct_specifier", ""), ("union_specifier", "struct Foo")]


@pytest.mark.parametrize("header", ["", "# é日本\n"], ids=["none", "multibyte"])
def test_r_nested_function_context_is_the_enclosing_node_type(header, tmp_path):
    # The current R grammar has no assignment nodes, so no name is looked up.
    path = tmp_path / "example.R"
    path.write_bytes(
        f"{header}foo <- function(x) {{\n  bar <- function(y) y\n}}\n".encode()
    )

    contexts = [
        c.parent_context
        for c in RPlugin().chunk_file(path)
        if c.node_type == "function_definition"
    ]

    assert contexts == ["", "function_definition"]


@pytest.mark.parametrize("has_text", [True, False])
def test_r_function_assignment_reads_its_name_by_file_offset(has_text):
    content = "foo <- function(x) x"
    start = 100
    node = SimpleNamespace(
        type="left_assignment",
        start_byte=start,
        text=content.encode() if has_text else None,
        children=[
            SimpleNamespace(type="identifier", start_byte=start, end_byte=start + 3)
        ],
    )
    chunk = CodeChunk(
        language="r",
        file_path="example.R",
        node_type="function_assignment",
        start_line=5,
        end_line=5,
        byte_start=start,
        byte_end=start + len(content),
        parent_context="",
        content=content,
    )

    assert RPlugin().get_context_for_children(node, chunk) == "function:foo"


@pytest.mark.parametrize("header", ["", "# header\n"], ids=["none", "comment"])
def test_custom_name_override_reads_ordinary_chunk_bytes(header, tmp_path):
    class CustomPlugin(PythonPlugin):
        @staticmethod
        def get_node_name(node, source):
            if node.type == "class_definition":
                source = copy.deepcopy(pickle.loads(pickle.dumps(source)))
                return source[: source.index(b":")].split()[1].decode()
            return None

    path = tmp_path / "example.py"
    path.write_text(f"{header}class Foo:\n    def bar(self): pass\n")

    contexts = [c.parent_context for c in CustomPlugin().chunk_file(path)]

    assert contexts == ["", "Foo"]


@pytest.mark.parametrize("header", ["", "// header\n" * 9], ids=["none", "comment"])
def test_custom_cpp_name_override_reads_ordinary_bytes_in_templates(header, tmp_path):
    class CustomPlugin(CppPlugin):
        def get_node_name(self, node, source):
            if node.type == "class_specifier" and b"{" in source:
                return source[: source.index(b"{")].split()[-1].decode()
            return super().get_node_name(node, source)

    path = tmp_path / "example.cpp"
    path.write_text(
        f"{header}template <typename T> class Box {{ T get() {{ return v; }} }};\n"
    )

    contexts = [c.parent_context for c in CustomPlugin().chunk_file(path)]

    assert contexts == ["", "Box", "Box::Box"]


@pytest.mark.parametrize("suffix", ["", "\n"], ids=["same-length", "longer"])
@pytest.mark.parametrize("header", ["", "# header\n"], ids=["none", "comment"])
def test_context_uses_the_name_in_replaced_chunk_text(header, suffix, tmp_path):
    class CustomPlugin(PythonPlugin):
        def create_chunk(self, *args, **kwargs):
            chunk = super().create_chunk(*args, **kwargs)
            chunk.content = chunk.content.replace("Foo", "XXX") + suffix
            return chunk

    path = tmp_path / "example.py"
    path.write_text(f"{header}class Foo:\n    def bar(self): pass\n")

    contexts = [c.parent_context for c in CustomPlugin().chunk_file(path)]

    assert contexts == ["", "XXX"]


def test_two_argument_context_override_still_works(tmp_path):
    class CustomPlugin(PythonPlugin):
        def get_context_for_children(self, node, chunk):
            return f"custom {super().get_context_for_children(node, chunk)}"

    path = tmp_path / "example.py"
    path.write_text("# header\nclass Foo:\n    def bar(self): pass\n")

    assert [c.parent_context for c in CustomPlugin().chunk_file(path)] == [
        "",
        "custom Foo",
    ]
