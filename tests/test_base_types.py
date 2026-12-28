"""Base types in chunk metadata and in the graph (Consiliency/treesitter-chunker#1049)."""

from __future__ import annotations

import pytest

from chunker import chunk_text
from chunker.graph.xref import build_xref
from chunker.types import CodeChunk


@pytest.mark.parametrize(
    ("language", "source", "bases"),
    [
        (
            "python",
            "class A(B, m.C[T], (D), metaclass=M, *xs): pass",
            ["B", "m.C", "D"],
        ),
        ("python", "class A(f(B), g(x)[T], B if x else C): pass", None),
        ("python", "class A(b[0].C, (B[T]), D): pass", ["B", "D"]),
        ("python", "class A(B, B): pass", ["B"]),
        ("python", "class A(): pass", None),
        ("javascript", "class A extends b.C {}", ["b.C"]),
        ("javascript", "const A = class extends B {}", ["B"]),
        ("javascript", "class A extends mixin(B) {}", None),
        (
            "typescript",
            "class A<T> extends B<T> implements I, j.K<T> {}",
            ["B", "I", "j.K"],
        ),
        ("typescript", "interface A extends M<T>, n.o.P {}", ["M", "n.o.P"]),
        ("tsx", "abstract class A extends B {}", ["B"]),
        ("java", "class A extends b.C<T> implements I, @N J<T> {}", ["b.C", "I", "J"]),
        ("java", "interface A extends M, N<T> {}", ["M", "N"]),
        ("java", "record A(int a) implements I {}", ["I"]),
        ("c_sharp", "class A : b.C<T>.D, global::I {}", ["b.C.D", "global::I"]),
        ("c_sharp", "record A(int X) : B(X), I;", ["B", "I"]),
        ("c_sharp", "enum A : byte { X }", None),
        ("kotlin", "class A : b.C<T>(1), I, J by j {}", ["b.C", "I", "J"]),
        ("swift", "class A: b.C<T>, @unchecked Sendable {}", ["b.C", "Sendable"]),
        ("swift", "protocol A: B {}", ["B"]),
        (
            "php",
            "<?php class A extends \\B\\C implements I, J {}",
            ["\\B\\C", "I", "J"],
        ),
        ("ruby", "class A < B::C\nend", ["B::C"]),
        ("ruby", "class A < Struct.new(:a)\nend", None),
        (
            "cpp",
            "class A : public b::C<T>, private virtual D {};",
            ["b::C", "D"],
        ),
    ],
)
def test_a_class_lists_its_base_types(
    language: str, source: str, bases: list[str] | None
) -> None:
    (chunk,) = chunk_text(source + "\n", language)
    assert chunk.metadata.get("inherits") == bases


def test_only_the_class_itself_has_the_list() -> None:
    source = "@d\nclass A(B):\n    def f(self): pass\n    class C(D): pass\n"
    assert [
        (c.qualified_route[-1], c.metadata.get("inherits"))
        for c in chunk_text(source, "python")
    ] == [
        ("decorated_definition:anon@1", None),
        ("class_definition:A", ["B"]),
        ("function_definition:f", None),
        ("class_definition:C", ["D"]),
    ]


def _inherits(chunks: list[CodeChunk]) -> list[tuple[str, str]]:
    names = {c.node_id: f"{c.file_path}:{c.start_line}" for c in chunks}
    _, edges = build_xref(chunks)
    return [
        (names[edge["src"]], names[edge["dst"]])
        for edge in edges
        if edge["type"] == "INHERITS"
    ]


@pytest.mark.parametrize(
    ("language", "source"),
    [
        ("python", "class B: pass\nclass A(m.B): pass\n"),
        ("javascript", "class B {}\nclass A extends B {}\n"),
        ("typescript", "interface B {}\nclass A implements B {}\n"),
        ("java", "class B { B() {} }\nclass A extends B {}\n"),
        ("c_sharp", "class B { B() {} }\nclass A : B {}\n"),
        ("swift", "protocol B {}\nstruct A: B {}\n"),
        ("php", "<?php class B {}\nclass A extends \\M\\B {}\n"),
        ("ruby", "class M::B; end\nclass A < M::B; end\n"),
        ("cpp", "template<class T> struct B {};\nclass A : public B<int> {};\n"),
    ],
)
def test_the_graph_has_an_edge_to_the_base_type(language: str, source: str) -> None:
    assert _inherits(chunk_text(source, language, "x")) == [("x:2", "x:1")]


def test_the_edges_stay_in_one_language_and_leave_out_the_class_itself() -> None:
    chunks = [
        chunk
        for path, language, source in [
            ("a.py", "python", "class A(other.A): pass\n"),
            ("b.py", "python", "class A: pass\n"),
            ("c.js", "javascript", "class A {}\n"),
            ("d.ts", "typescript", "class D extends A {}\n"),
            ("e.py", "python", "def D(): pass\nclass E(D): pass\n"),
        ]
        for chunk in chunk_text(source, language, path)
    ]
    assert _inherits(chunks) == [("a.py:1", "b.py:1"), ("d.ts:1", "c.js:1")]
