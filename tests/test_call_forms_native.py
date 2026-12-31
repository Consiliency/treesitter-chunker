"""Native call forms with byte spans from real parsers and Boundary IR."""

from __future__ import annotations

from pathlib import Path

import pytest

from chunker import chunk_file, extract_boundary_ir, get_parser
from chunker.metadata.languages import go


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
        "func use() { var int = 1; F[int](1) }",
        "func use() { const int = 1; F[int](1) }",
        "func use() { int := 1; F[int](1) }",
        "func use() { for int := range m { F[int](1) } }",
        "func use() { switch int := x.(type) { default: F[int](1) } }",
        "func use() { select { case int := <-ch: F[int](1) } }",
        'import int "example.com/index"\nfunc use() { F[int](1) }',
        'import "example.com/int"\nfunc use() { F[int](1) }',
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


def test_go_names_count_only_in_their_scope(tmp_path: Path):
    edges = _assert_calls(
        tmp_path / "a.go",
        "go",
        "package p\n"
        'import "x/lib"\n'
        "func F[T any](x T) T { return x }\n"
        "func hides(F []func(int), i int) { F[i](1) }\n"
        "func after(F int) { }\n"
        "func whole[T any](x T) T { return F[T](x) }\n"
        "func later() { F[int](2); F := []func(int){}; F[0](3) }\n"
        "type L[K any] struct{}\n"
        "func (l *L[K]) add(k K) { F[K](k); lib.G[K](k) }\n"
        "func inner[T any](t []func(int)) { func(T []func(int)) { T[0](4) }(t) }\n"
        "func local() { type U struct{}; F[U](U{}) }\n",
        [
            ("F[T](x)", "F", "F", "call"),
            ("F[int](2)", "F", "F", "call"),
            ("F[K](k)", "F", "F", "call"),
            ("lib.G[K](k)", "lib.G", "G", "call"),
            ("F[U](U{})", "F", "F", "call"),
        ],
    )
    assert [e["resolution"] for e in edges].count("resolved") == 4


@pytest.mark.parametrize(
    "declaration",
    [
        "func (r Receiver[int]) use() { F[int](1) }",
        "func use[int any]() { F[int](1) }",
        "func use() { type int string; F[int](1) }",
    ],
)
def test_go_a_new_type_with_a_known_name_is_still_a_type(
    tmp_path: Path, declaration: str
):
    _assert_calls(
        tmp_path / "a.go",
        "go",
        f"package p\n{declaration}\n",
        [("F[int](1)", "F", "F", "call")],
    )


def test_cpp_allocation_of_a_pointer_constructs_no_object(tmp_path: Path):
    _assert_calls(
        tmp_path / "a.cpp",
        "cpp",
        "struct X {};\n"
        "void f(void *b) {\n"
        "  X **p = new X*(nullptr);\n"
        "  X **q = new X /* c */ *(nullptr);\n"
        "  X *s = new X[3];\n"
        "  X *t = new (b) X(1);\n"
        "}\n",
        [
            ("new X[3]", "X", "X", "constructor"),
            ("new (b) X(1)", "X", "X", "constructor"),
        ],
    )


def test_go_a_dot_import_does_not_hide_a_function_of_the_file(tmp_path: Path):
    _assert_calls(
        tmp_path / "a.go",
        "go",
        'package p\nimport . "example.com/types"\nfunc F[T any](v T) {}\n'
        "func use() { F[int](1); G[int](2) }\n",
        [("F[int](1)", "F", "F", "call")],
    )


def test_cpp_comparisons_and_fundamental_types_are_no_calls(tmp_path: Path):
    _assert_calls(
        tmp_path / "a.cpp",
        "cpp",
        "template <bool B> int pick(int);\n"
        "bool outside(int x, int lo, int hi) { return x < lo || x > (hi - 1); }\n"
        "bool inside(int x, int lo, int hi) { return x < lo && hi > (x); }\n"
        "int choose(int x, int a, int b) { return x < a ? b : x > (a); }\n"
        "auto n = unsigned{1};\nauto l = long{1};\n"
        "int right() { return pick<true>(2); }\n",
        [("pick<true>(2)", "pick", "pick", "call")],
    )


@pytest.mark.parametrize("language", ["c", "cpp"])
def test_attributes_are_no_calls(tmp_path: Path, language: str):
    _assert_calls(
        tmp_path / f"a.{language}",
        language,
        "int format(int a) { return a; }\n"
        "void report(const char *f, ...) __attribute__((format(printf, 1, 2)));\n"
        '__attribute__((section("x"))) int value = 1;\n'
        "__attribute__((aligned(8))) void run(void) { format(1); }\n",
        [("format(1)", "format", "format", "call")],
    )


def test_c_text_that_the_parser_misreads_has_no_calls(tmp_path: Path):
    source = (
        'extern "C" {\n'
        "#define FIRST(a) second(third(a)) \\\n"
        "    fourth(a)\n"
        "Item *next(void);\n"
        'MODULE("name")\n'
        "int value = make(1);\n"
        "} } @ $\n"
        "# define LAST(a) fifth(a)\n"
        "Unknown * other(Kind kind) MACRO;\n"
        "Item() = default;\n"
        "int run(void) { return go(1); }\n"
    )
    path = tmp_path / "a.h"
    path.write_text(source, encoding="utf-8")
    ir = extract_boundary_ir(path, "c")
    references = {e["reference"] for e in ir["edges"] if e["type"] == "calls"}
    assert references == {"MODULE", "make", "go"}


def test_cpp_comments_after_new_are_no_pointer(tmp_path: Path):
    _assert_calls(
        tmp_path / "a.cpp",
        "cpp",
        "struct X {};\nvoid f() {\n"
        "    X* p = new X /* owned */;\n"
        "    /* initialize */ *p = X{};\n"
        "    X** q = new X /* a **/ // b\n        * (p);\n"
        "}\n",
        [
            ("new X", "X", "X", "constructor"),
            ("X{}", "X", "X", "constructor"),
        ],
    )


def test_go_a_type_switch_name_is_known_after_its_value(tmp_path: Path):
    _assert_calls(
        tmp_path / "a.go",
        "go",
        "package p\nfunc F[T any](v T) any { return v }\n"
        "func use() {\n    switch F := F[int](1).(type) {\n"
        "    case []func(int): F[int](2)\n    }\n}\n",
        [("F[int](1)", "F", "F", "call")],
    )


def test_go_finds_the_innermost_meaning_of_a_name():
    scopes = [(10, 90, "other"), (20, 40, "type"), (60, 70, "type"), (65, 95, "type")]
    starts, meanings = go._innermost(scopes)
    bindings = go._GoCallBindings({"F": "generic"}, {"F": (starts, meanings)}, False)
    for at in range(100):
        inside = [(end - start, m) for start, end, m in scopes if start <= at < end]
        assert bindings.meaning("F", at) == (min(inside)[1] if inside else "generic")


def test_cpp_calls_in_a_lambda_outside_functions_are_read(tmp_path: Path):
    path = tmp_path / "a.cpp"
    path.write_text(
        "const auto table = []() {\n    Table t;\n"
        "    for (int i = 0; i < 4; ++i) { t[i] = square(i); }\n"
        "    total += count(t);\n    return t;\n}();\n",
        encoding="utf-8",
    )
    ir = extract_boundary_ir(path, "cpp")
    references = {e["reference"] for e in ir["edges"] if e["type"] == "calls"}
    assert references == {"square", "count"}


def test_declarations_in_a_block_outside_functions_are_no_calls(tmp_path: Path):
    # The C parser reads the namespaces of some C++ headers as such a block.
    path = tmp_path / "a.h"
    path.write_text(
        "{\n  Unknown * next(Item * item, Kind & kind);\n"
        "  Item() = default;\n  state = make(1);\n"
        "  if (state) { *state = find(2); }\n}\n",
        encoding="utf-8",
    )
    ir = extract_boundary_ir(path, "c")
    references = {e["reference"] for e in ir["edges"] if e["type"] == "calls"}
    assert references == {"make", "find"}


def test_cpp_an_assignment_in_an_initializer_has_its_calls(tmp_path: Path):
    path = tmp_path / "a.cpp"
    path.write_text(
        "int store;\nint& slot() { return store; }\nint make() { return 7; }\n"
        "int x = (slot() = make());\nint y{slot() = make()};\n",
        encoding="utf-8",
    )
    ir = extract_boundary_ir(path, "cpp")
    references = sorted(e["reference"] for e in ir["edges"] if e["type"] == "calls")
    assert references == ["make", "make", "slot", "slot"]


@pytest.mark.parametrize("newline", ["\n", "\r\n"], ids=["lf", "crlf"])
def test_cpp_the_keyword_template_is_not_part_of_a_callee(tmp_path: Path, newline: str):
    path = tmp_path / "a.cpp"
    path.write_text(
        "template <class T> struct S { void run(T o, T *p) {\n"
        "  o.template h<int>(1); p->template h<int>(2); this->template g<T>();\n"
        "  o.\n  template /* a */ k<int>(3); o.a.template b<int>().template c<int>();\n"
        "  o.h<int>(4);\n} };\nauto x = value.template get<0>();\n",
        encoding="utf-8",
        newline=newline,
    )
    raw = path.read_bytes()
    ir = extract_boundary_ir(path, "cpp")
    expected = {"o.h", "p->h", "this->g", f"o.{newline}  k", "o.a.b", "value.get"}
    expected.add("o.a.template b<int>().c")  # The receiver stays as written.
    references = [e["reference"] for e in ir["edges"] if e["type"] == "calls"]
    assert set(references) == expected
    assert references.count("o.h") == 2
    spans = [
        span
        for chunk in chunk_file(path, "cpp")
        for span in chunk.metadata["call_spans"]
    ]
    texts = {raw[s["callee_start"] : s["callee_end"]].decode() for s in spans}
    assert "o.template h" in texts
    assert {span["raw_reference"] for span in spans} <= expected


@pytest.mark.parametrize("language", ["c", "cpp"])
def test_calls_through_pointers_keep_their_text(tmp_path: Path, language: str):
    member = "(o.*m)(3); " if language == "cpp" else ""
    path = tmp_path / f"a.{language}"
    path.write_text(
        "int run(void) { (*p)(1); (&g)(2); " + member + "h[0](1); return 0; }\n",
        encoding="utf-8",
    )
    ir = extract_boundary_ir(path, language)
    references = {e["reference"] for e in ir["edges"] if e["type"] == "calls"}
    assert references == {"(*p)", "(&g)"} | ({"(o.*m)"} if member else set())


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("new typename T::template Box<int>()", "T::Box"),
        ("new typename T::template /* k */ Box<int>(1)", "T::Box"),
        (
            "new typename T::template Outer<int>::template Box<int>()",
            "T::template Outer<int>::Box",
        ),
        ("new typename T::Box()", "T::Box"),
        ("T::template make<int>(1)", "T::template make<int>"),
    ],
)
def test_cpp_dependent_names(tmp_path: Path, source: str, expected: str):
    path = tmp_path / "a.cpp"
    path.write_text(f"template <class T> void f() {{ auto a = {source}; }}\n")
    ir = extract_boundary_ir(path, "cpp")
    assert [e["reference"] for e in ir["edges"] if e["type"] == "calls"] == [expected]
