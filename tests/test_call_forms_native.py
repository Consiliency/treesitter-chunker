"""Native call forms with byte spans from real parsers and Boundary IR."""

from __future__ import annotations

from pathlib import Path

import pytest

from chunker import chunk_file, extract_boundary_ir, get_parser


def _assert_calls(
    path: Path,
    language: str,
    source: str,
    expected: list[tuple[str, str, str, str]],
) -> list[dict]:
    raw = source.encode()
    path.write_bytes(raw)
    assert not get_parser(language).parse(raw).root_node.has_error

    sites = []
    for call, reference, name, kind in expected:
        call_bytes = call.encode()
        start = raw.index(call_bytes)
        callee_bytes = reference.encode()
        callee_start = start + call_bytes.index(callee_bytes)
        sites.append(
            (
                start,
                start + len(call_bytes),
                callee_start,
                callee_start + len(callee_bytes),
                reference,
                name,
                kind,
            )
        )

    observed = set()
    for chunk in chunk_file(path, language, extract_metadata=True):
        metadata = chunk.metadata or {}
        calls = metadata.get("call_spans", [])
        assert metadata.get("calls", []) == [call["name"] for call in calls]
        spans = [
            (
                call["start"],
                call["end"],
                call["callee_start"],
                call["callee_end"],
                call["raw_reference"],
                call["name"],
                call.get("type", "call"),
            )
            for call in calls
        ]
        assert len(set(spans)) == len(spans)
        observed.update(spans)
    assert observed == set(sites)

    ir = extract_boundary_ir(path, language, call_resolution="imports", fail_fast=True)
    edges = [edge for edge in ir["edges"] if edge["type"] == "calls"]
    assert sorted(
        (
            edge["location"]["byte_start"],
            edge["location"]["byte_end"],
            edge["reference"],
        )
        for edge in edges
    ) == sorted((site[0], site[1], site[4]) for site in sites)
    return edges


def test_c_existing_calls_and_compound_literal(tmp_path: Path):
    _assert_calls(
        tmp_path / "calls.c",
        "c",
        "struct X { int a; }; void run(void) { (plain)(5); (struct X){1}; }",
        [("(plain)(5)", "(plain)", "plain", "call")],
    )


def test_cpp_templates_and_constructors(tmp_path: Path):
    _assert_calls(
        tmp_path / "calls.cpp",
        "cpp",
        """struct D : ns::Base {
            D() : ns::Base /* base */ (1), Field(one()), Other{2} {}
            D(int) : D{} {}
            void run() {
                make<int>();
                ns::make<int>();
                obj.make<double>();
                ptr->make<long>();
                auto c = new X;
                auto a = new X();
                auto b = new X{1};
                auto d = new (place()) ns::X<int>[length()]{build()};
                auto e = X{2};
                auto f = ns::X<int>{3};
                auto g = new (buf) int[3];
                auto h = new unsigned long;
                auto i = {1};
                auto j = int(x);
                auto k = int{4};
                auto l = new X[2];
                auto m = new typename T::Item;
                auto n = static_cast<int>(x);
                auto o = dynamic_cast<X*>(x);
                auto p = const_cast<X*>(x);
                auto q = reinterpret_cast<X*>(x);
            }
        };""",
        [
            ("ns::Base /* base */ (1)", "ns::Base", "Base", "constructor"),
            ("one()", "one", "one", "call"),
            ("D{}", "D", "D", "constructor"),
            ("make<int>()", "make", "make", "call"),
            ("ns::make<int>()", "ns::make<int>", "make", "call"),
            ("obj.make<double>()", "obj.make", "make", "call"),
            ("ptr->make<long>()", "ptr->make", "make", "call"),
            ("new X()", "X", "X", "constructor"),
            ("new X{1}", "X", "X", "constructor"),
            ("new X", "X", "X", "constructor"),
            (
                "new (place()) ns::X<int>[length()]{build()}",
                "ns::X",
                "X",
                "constructor",
            ),
            ("place()", "place", "place", "call"),
            ("length()", "length", "length", "call"),
            ("build()", "build", "build", "call"),
            ("X{2}", "X", "X", "constructor"),
            ("ns::X<int>{3}", "ns::X", "X", "constructor"),
            ("new X[2]", "X", "X", "constructor"),
            ("new typename T::Item", "T::Item", "Item", "constructor"),
        ],
    )


def test_rust_turbofish_and_macro_token_tree(tmp_path: Path):
    macro = """println!("é fake()",
        ns::next(inner()), obj.field.run(), obj.union(), make::<i32>(2),
        std :: dbg!(nested(), vec![element(); size()]),
        { dbg!{braced()} after_brace() },
        opaque!(ignored()), custom::dbg!(also_ignored()), /* false_call() */
        if (condition()) { execute() },
        if let Some(p) = lookup() { found(p) },
        match value { Tuple(pattern) => hit(), dbg!(hidden_pattern()) if guard() => miss() },
        Item { field: build() })"""
    _assert_calls(
        tmp_path / "calls.rs",
        "rust",
        f"""fn run() {{
            make::<i32>(1);
            T::make::<i32>();
            obj.make::<i32>();
            {macro};
            opaque!(println!("", hidden()));
            dbg!(Tuple(pattern) => malformed());
            let _ = Item {{ field: 1 }};
        }}""",
        [
            ("make::<i32>(1)", "make", "make", "call"),
            ("T::make::<i32>()", "T::make", "make", "call"),
            ("obj.make::<i32>()", "obj.make", "make", "call"),
            (macro, "println", "println", "macro"),
            ("ns::next(inner())", "ns::next", "next", "call"),
            ("inner()", "inner", "inner", "call"),
            ("obj.field.run()", "obj.field.run", "run", "call"),
            ("obj.union()", "obj.union", "union", "call"),
            ("make::<i32>(2)", "make", "make", "call"),
            ("nested()", "nested", "nested", "call"),
            ("element()", "element", "element", "call"),
            ("size()", "size", "size", "call"),
            ("braced()", "braced", "braced", "call"),
            ("after_brace()", "after_brace", "after_brace", "call"),
            ("condition()", "condition", "condition", "call"),
            ("execute()", "execute", "execute", "call"),
            ("lookup()", "lookup", "lookup", "call"),
            ("found(p)", "found", "found", "call"),
            ("hit()", "hit", "hit", "call"),
            ("guard()", "guard", "guard", "call"),
            ("miss()", "miss", "miss", "call"),
            ("build()", "build", "build", "call"),
            ('opaque!(println!("", hidden()))', "opaque", "opaque", "macro"),
            ("dbg!(Tuple(pattern) => malformed())", "dbg", "dbg", "macro"),
        ],
    )


def test_go_generic_calls_and_conversions(tmp_path: Path):
    edges = _assert_calls(
        tmp_path / "calls.go",
        "go",
        """package p
import mod "example.com/module"
type Element int
type Alias = string
type Converted[T any] []T
func Local[P any](x P) {}
func use(x any, idx int, indexed []func(int)) {
    Local[Other](1)
    External[int](2)
    External[Element](3)
    External[Alias](4)
    External[[]int](5)
    External[map[string]int](6)
    mod.Func[int](7)
    External[int](8, 9)
    External[int,string](10, "")
    External[idx](11)
    indexed[idx](12, 13)
    External[Unknown](14)
    External[Table[idx]](15)
    Converted[int](x)
    []byte(x)
    map[string]int(x)
    _ = Converted[int]{1}
    _ = ElementStruct{1}
}
""",
        [
            ("Local[Other](1)", "Local", "Local", "call"),
            ("External[int](2)", "External", "External", "call"),
            ("External[Element](3)", "External", "External", "call"),
            ("External[Alias](4)", "External", "External", "call"),
            ("External[[]int](5)", "External", "External", "call"),
            ("External[map[string]int](6)", "External", "External", "call"),
            ("mod.Func[int](7)", "mod.Func", "Func", "call"),
            ("External[int](8, 9)", "External", "External", "call"),
            ('External[int,string](10, "")', "External", "External", "call"),
        ],
    )
    assert all(
        edge["resolution"] == "unresolved"
        for edge in edges
        if edge["reference"] != "Local"
    )


@pytest.mark.parametrize(
    "declaration",
    [
        "func use(int int) { F[int](1) }",
        "func use() (int int) { F[int](1); return }",
        "func (int Receiver) use() { F[int](1) }",
        "func (r Receiver[int]) use() { F[int](1) }",
        "func use[int any]() { F[int](1) }",
        "func use() { var int = 1; F[int](1) }",
        "func use() { const int = 1; F[int](1) }",
        "func use() { type int string; F[int](1) }",
        "func use() { int := 1; F[int](1) }",
        "func use() { for int := range m { F[int](1) } }",
        "func use() { switch int := x.(type) { default: F[int](1) } }",
        "func use() { select { case int := <-ch: F[int](1) } }",
        'import int "example.com/index"\nfunc use() { F[int](1) }',
        'import "example.com/int"\nfunc use() { F[int](1) }',
        'import . "example.com/types"\nfunc use() { F[int](1) }',
        "func use(Element int) { F[Element](1) }",
        "func use(F []func(int), a int) { F[a](1) }",
        "func use(pkg Receiver) { pkg.F[int](1) }",
    ],
)
def test_go_shadowed_generic_call_is_not_inferred(tmp_path: Path, declaration: str):
    imports, sep, after = declaration.partition("\n")
    prefix = "package p\n" + (imports + "\n" if sep else "")
    source = (
        prefix
        + "type Element int\nfunc F[T any](v T) {}\n"
        + (after if sep else declaration)
        + "\n"
    )
    _assert_calls(tmp_path / "shadow.go", "go", source, [])


def test_rust_calls_of_a_name_in_parentheses(tmp_path: Path):
    edges = _assert_calls(
        tmp_path / "a.rs",
        "rust",
        "fn make(i: i32) {}\n"
        "fn f(s: S) {\n"
        "    (make)(1);\n"
        "    ((make::<i32>))(2);\n"
        "    (s.callback)(3);\n"
        "    (a::b /* why */)(4);\n"
        "    (if x { a } else { b })(5);\n"
        "    (*pointer)(6);\n"
        "    (|x| x)(7);\n"
        "}\n",
        [
            ("(make)(1)", "make", "make", "call"),
            ("((make::<i32>))(2)", "make", "make", "call"),
            ("(s.callback)(3)", "s.callback", "callback", "call"),
            ("(a::b /* why */)(4)", "a::b", "b", "call"),
        ],
    )
    resolved = [e["reference"] for e in edges if e["resolution"] == "resolved"]
    assert resolved == ["make", "make"]
