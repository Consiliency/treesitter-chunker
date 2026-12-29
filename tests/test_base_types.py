"""Base types in chunk metadata and in the graph (Consiliency/treesitter-chunker#1049)."""

from __future__ import annotations

import re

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
        (
            "python",
            "class A(b[0], b[(-1)], b[:], B['C'], D[E, F][G]): pass",
            ["B", "D"],
        ),
        ("python", "class A(  # c\n  (  # c\n  B),  # c\n  m . C): pass", ["B", "m.C"]),
        ("python", "class A(b.\\\nC, (\\\nD)): pass", ["b.C", "D"]),
        ("python", "class A(B, B): pass", ["B"]),
        ("python", "class A(): pass", None),
        ("javascript", "class A extends b.C {}", ["b.C"]),
        ("javascript", "const A = class extends B {}", ["B"]),
        ("javascript", "const A = (/* c */ class extends B {})", ["B"]),
        ("javascript", "class A extends mixin(B) {}", None),
        (
            "typescript",
            "class A<T> extends B<T> implements I, j.K<T> {}",
            ["B", "I", "j.K"],
        ),
        ("typescript", "class A extends (/* c */ B) {}", ["B"]),
        ("typescript", "interface A extends M<T>, n.o.P {}", ["M", "n.o.P"]),
        ("tsx", "abstract class A extends B {}", ["B"]),
        ("java", "class A extends b.C<T> implements I, @N J<T> {}", ["b.C", "I", "J"]),
        ("java", "class A extends b./* c */C /* c */ {}", ["b.C"]),
        ("java", "interface A extends M, N<T> {}", ["M", "N"]),
        ("java", "record A(int a) implements I {}", ["I"]),
        ("c_sharp", "class A : b.C<T>.D, global::I {}", ["b.C.D", "global::I"]),
        ("c_sharp", "record A(int X) : B(X), I;", ["B", "I"]),
        ("c_sharp", "class A : I<B>, /* c */ I<C>, J {}", ["I", "J"]),
        ("c_sharp", "enum A : byte { X }", None),
        ("kotlin", "class A : b.C<T>(1), I, J by j {}", ["b.C", "I", "J"]),
        ("kotlin", "class A : b./* c */C(), /* c */ I {}", ["b.C", "I"]),
        ("swift", "class A: b.C<T>, @unchecked Sendable {}", ["b.C", "Sendable"]),
        ("swift", "protocol A: B {}", ["B"]),
        (
            "php",
            "<?php class A extends \\B\\C implements I, J {}",
            ["\\B\\C", "I", "J"],
        ),
        ("ruby", "class A < B::C\nend", ["B::C"]),
        ("ruby", "class A < (B)\nend", ["B"]),
        ("ruby", "class A < Struct.new(:a)\nend", None),
        (
            "cpp",
            "class A : public b::C<T>, private virtual D {};",
            ["b::C", "D"],
        ),
        (
            "cpp",
            "struct A : B<int>::template C<int>, /* c */ D {};",
            ["B::C", "D"],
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
    names = {
        c.node_id: f"{c.file_path} {c.qualified_route[-1].replace('_definition', '')}"
        for c in chunks
    }
    _, edges = build_xref(chunks)
    return [
        (names[edge["src"]], names[edge["dst"]])
        for edge in edges
        if edge["type"] == "INHERITS"
    ]


@pytest.mark.parametrize(
    "name",
    [
        "B<int>",
        "B<n::C<D>>",
        "O<T>::B",
        "O<P<T>>::B<int>",
        "B<(1 << 3)>",
        "B<1 << 3>",
        "O<(1 > 2)>::B",
        "B<((1 > 2) || (3 > 2))>",
        "B<'<'>",
        "B<'\\'', '>'>",
        "B<1'000'000>",
        "B<sizeof(int) <= 4>",
        "B<void (*)(int)>",
    ],
)
def test_type_arguments_are_not_part_of_the_name(name: str) -> None:
    source = f"template<> struct {name} {{}};\nstruct A : B<8> {{}};\n"
    chunks = chunk_text(source, "cpp", "x")
    # In the route, a space is left only after a comma and between two words.
    base = re.sub(r"(?<!,) ", "", name)
    assert _inherits(chunks) == [("x struct_specifier:A", f"x struct_specifier:{base}")]


@pytest.mark.parametrize(
    ("language", "source", "base", "derived"),
    [
        ("python", "class B: pass\nclass A(m.B): pass", "class", "class"),
        (
            "javascript",
            "class B {}\nclass A extends B {}",
            "class_declaration",
            "class_declaration",
        ),
        (
            "javascript",
            "const B = class {}\nconst A = class extends B {}",
            "variable_declarator",
            "variable_declarator",
        ),
        (
            "typescript",
            "interface B {}\nclass A implements B {}",
            "interface_declaration",
            "class_declaration",
        ),
        (
            "java",
            "class B { B() {} }\nclass A extends B {}",
            "class_declaration",
            "class_declaration",
        ),
        (
            "c_sharp",
            "class B { B() {} }\nclass A : B {}",
            "class_declaration",
            "class_declaration",
        ),
        (
            "swift",
            "protocol B {}\nstruct A: B {}",
            "protocol_declaration",
            "class_declaration",
        ),
        (
            "php",
            "<?php class B {}\nclass A extends \\M\\B {}",
            "class_declaration",
            "class_declaration",
        ),
        ("ruby", "class B; end\nclass A < M::B; end", "class", "class"),
        (
            "cpp",
            "template<class T> struct B {};\nclass A : public B<int> {};",
            "struct_specifier",
            "class_specifier",
        ),
    ],
)
def test_the_graph_has_an_edge_to_the_base_type(
    language: str, source: str, base: str, derived: str
) -> None:
    chunks = chunk_text(source + "\n", language, "x")
    assert _inherits(chunks) == [(f"x {derived}:A", f"x {base}:B")]


def test_the_edges_stay_in_one_language_and_leave_out_the_class_itself() -> None:
    chunks = [
        chunk
        for path, language, source in [
            ("a.py", "python", "class A(other.A): pass\n"),
            ("a.py", "python", "class A(other.A): pass\n"),  # the same chunk twice
            ("b.py", "python", "class A: pass\n"),
            ("c.js", "javascript", "class A {}\n"),
            ("d.ts", "typescript", "class D extends A {}\n"),
            ("e.py", "python", "def D(): pass\nclass E(D): pass\n"),
            ("g.cs", "csharp", "class G {}\n"),
            ("h.cs", "c_sharp", "class H : G {}\n"),
            ("i.cpp", "cpp", "template<> class I<n::X> {};\n"),
            ("j.cpp", "cpp", "class J : I<n::X> {};\n"),
            ("k.cpp", "cpp", "template<class T> struct K<L<T>>::M {};\n"),
            ("n.cpp", "cpp", "struct N : K<L<int>>::M {};\nstruct O : K<int> {};\n"),
            ("p.js", "javascript", "const P = (class extends Q {});\n"),
            ("r.js", "javascript", "const P = class$factory();\n"),
            ("s.js", "javascript", "const P = class { static x() {} }.x();\n"),
            ("t.js", "javascript", "const P = (class { static x() {} }).x();\n"),
            ("u.js", "javascript", "class U extends P {}\n"),
            ("f.js", "javascript", "const D = () => class {};\nclass F extends D {}\n"),
        ]
        for chunk in chunk_text(source, language, path)
    ]
    assert _inherits(chunks) == [
        ("a.py class:A", "b.py class:A"),
        ("d.ts class_declaration:D", "c.js class_declaration:A"),
        ("h.cs class_declaration:H", "g.cs class_declaration:G"),
        ("j.cpp class_specifier:J", "i.cpp class_specifier:I<n::X>"),
        ("n.cpp struct_specifier:N", "k.cpp struct_specifier:K<L<T>>::M"),
        ("u.js class_declaration:U", "p.js variable_declarator:P"),
        ("f.js class_declaration:F", "d.ts class_declaration:D"),
    ]
