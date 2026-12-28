"""C and C++ functions are identified by their names, not by their lines."""

from __future__ import annotations

import pytest

from chunker import chunk_text
from chunker.streaming import chunk_file_streaming

# A member that returns a pointer or a reference is a `field_declaration`.
FUNCTIONS = {"function_definition", "method_declaration", "field_declaration"}

C_NAMES = [
    ("int f(int a) { return a; }", "f"),
    ("static inline const char *f(void) { return 0; }", "f"),
    ("char **f(void) { return 0; }", "f"),
    ("int (f)(int a) { return a; }", "f"),
    ("int (*f(int k))(int) { return 0; }", "f"),
    ("int f(a) int a; { return a; }", "f"),
    ("int f(void) __attribute__((cold)) { return 0; }", "f"),
    ("T (f)(int a) { return a; }", "f"),
    ("T (f(void)) { return 1; }", "f"),
    ("T (*f(int k))(int) { return 0; }", "f"),
    # The head of the definition is a macro call.
    ("TEST(name) { check(); }", "TEST(name)"),
    ("int FN(name)(int a) { return a; }", "FN(name)"),
]
CPP_NAMES = [
    *[row for row in C_NAMES if "int a;" not in row[0]],
    ("main() { return 0; }", "main"),
    ("main(void) { return 0; }", "main"),
    ("main(/* a */ void /* b */) { return 0; }", "main"),
    ("TEST(TEST, one) { check(); }", "TEST(TEST, one)"),
    ("TEST(TEST &, one) { check(); }", "TEST(TEST&, one)"),
    ("TEST(int) { check(); }", "TEST(int)"),
    ("TEST(int *) { check(); }", "TEST(int*)"),
    ("TEST(Suite, name) noexcept { check(); }", "TEST(Suite, name)"),
    ("TEST(Suite,\n     name) { check(); }", "TEST(Suite, name)"),
    ("int& f() { static int x; return x; }", "f"),
    ("auto f() -> int { return 1; }", "f"),
    ("bool operator==(const A& a, const A& b) { return true; }", "operator=="),
    ('long operator"" _km(long x) { return x; }', 'operator""_km'),
    ("T (f)() { return {}; }", "f"),
    ("n::T (f(void)) { return {}; }", "f"),
    ("W<int> (A::f(int a)) { return {}; }", "f"),
    ("n::A::A(F(void)) {}", "A"),
    ("template<class T> W<T>::W(F(void)) {}", "W"),
    ("static T (A::f)(int a, B) { return {}; }", "f"),
    ("bool operator /* equal */ ==(A, A) { return true; }", "operator=="),
    ("A::A() : x(1) {}", "A"),
    ("A::~A() {}", "~A"),
    ("int *A::f() { return 0; }", "f"),
    ("A& n::A::operator=(const A& a) { return *this; }", "operator="),
    ("A::operator bool() const { return true; }", "operator bool"),
    ("A::operator const char *() const { return 0; }", "operator const char*"),
    ("A::operator int&() const { return x; }", "operator int&"),
    ("A::operator int && () { return x; }", "operator int&&"),
]
MEMBERS = [
    ("K(Foo) {}", "K"),
    ("K(F(void)) {}", "K"),
    ("template<class T> K(F(T)) {}", "K"),
    ("T (f(void)) { return 1; }", "f"),
    ("T (f)() { return 1; }", "f"),
    ("TEST(Suite, one) {}", "TEST(Suite, one)"),
    ("TEST(Suite, two) noexcept {}", "TEST(Suite, two)"),
    ("~K() {}", "~K"),
    ("~ /* end */ K() {}", "~K"),
    ("operator const int&() const { return n; }", "operator const int&"),
    ("void *operator new [] (size_t n) { return 0; }", "operator new[]"),
    ("void operator()(int) {}", "operator()"),
    ("int (a), f();", "f"),
    ("void (*f[4])(int);", "f"),
    ("operator int() { return 1; }", "operator int"),
    ("operator  int() { return 1; }", "operator int"),
    ("operator\n  unsigned /* c */ long() { return 1; }", "operator unsigned long"),
    ("operator \\\n  bool() { return true; }", "operator bool"),
    ("void *operator /* c */ new(size_t n) { return 0; }", "operator new"),
    ("void operator  delete [ ](void *p) {}", "operator delete[]"),
    ("operator X<' '>() { return {}; }", "operator X<' '>"),
    ("operator X< ',' ,1>() { return {}; }", "operator X<',', 1>"),
    ("K operator , (int) { return *this; }", "operator,"),
    ("int a, f();", "f"),
    ("int a = 1, *b, *f();", "f"),
    ("int *(p), f();", "f"),
    ("int *p[3], f();", "f"),
    ("int (*cb)(int), f();", "f"),
    ("int a, (*cb)(int);", "a"),
    ("int (*f())[3];", "f"),
    ("K& operator+(int) { return *this; }", "operator+"),
    ("K& operator=(const K&);", "operator="),
    ("int *f() const;", "f"),
    ("int (*f)(int);", "f"),
    ("friend bool operator<(K a, K b) { return true; }", "operator<"),
]


def functions(source, language):
    chunks = chunk_text(source, language, "x", include_retrieval_metadata=True)
    return [chunk for chunk in chunks if chunk.node_type in FUNCTIONS]


def name(chunk):
    return chunk.qualified_route[-1].partition(":")[2]


@pytest.mark.parametrize(
    ("language", "source", "expected"),
    [("c", *row) for row in C_NAMES]
    + [("cpp", *row) for row in CPP_NAMES]
    + [("cpp", f"class K {{\n  {code}\n}};", want) for code, want in MEMBERS],
)
def test_function_has_its_name_on_every_line(language, source, expected):
    (chunk,) = functions(source, language)
    (moved,) = functions(f"\n\n{source}", language)
    assert name(chunk) == expected
    assert moved.start_line == chunk.start_line + 2
    assert moved.definition_id == chunk.definition_id


CONTAINERS = [
    ("template<class T> T f(T x) { return x; }", "template_declaration:anon@f", "f"),
    (
        "template<> int f<int>(int x) { return x; }",
        "template_declaration:anon@f",
        "f",
    ),
    (
        "template<class T> requires C<T>\nclass W { int f() { return 1; } };",
        "template_declaration:anon@W",
        "W.f",
    ),
    (
        "template<class T> template<class U> int W<T>::f(U u) { return 1; }",
        "template_declaration:anon@f",
        "f",
    ),
    (
        "template<class T> T (f(void)) { return {}; }",
        "template_declaration:anon@f",
        "f",
    ),
    (
        "template<class T> n::U (f(T a)) { return 1; }",
        "template_declaration:anon@f",
        "f",
    ),
    ("namespace { int f() { return 1; } }", "namespace_definition:anon@", "f"),
    ("typedef struct S { int f() { return 1; } } T;", "type_definition:anon@T", "S.f"),
]


@pytest.mark.parametrize(("source", "outer", "qualified_name"), CONTAINERS)
def test_function_in_a_chunk_without_a_symbol(source, outer, qualified_name):
    """The outer chunk adds nothing to the qualified name and no line to the ID."""
    (chunk,) = functions(source, "cpp")
    (moved,) = functions(f"\n\n{source}", "cpp")
    assert chunk.qualified_route[0] == outer
    assert chunk.metadata["qualified_name"] == qualified_name
    assert moved.definition_id == chunk.definition_id


@pytest.mark.parametrize("member", ["", "(b)", "b[2]", "*(b)", "*b[2]"])
def test_function_in_a_nested_class(member):
    source = f"class A {{\n  class B {{ int f() {{ return 1; }} }} {member};\n}};"
    _nested, chunk = functions(source, "cpp")
    assert chunk.qualified_route[1] == "field_declaration:anon@B"
    assert chunk.metadata["qualified_name"] == "A.B.f"
    assert functions(f"\n{source}", "cpp")[1].definition_id == chunk.definition_id


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("U (f)(void);", "f"),
        ("U (f(void));", "f"),
        ("n::T (f(U a));", "f"),
        ("int (f(U a));", "f"),
        ("U (*f(int))(void);", "f"),
        ("U (a);", "a"),
        ("K(U);", "K"),
        ("K(U(void));", "K"),
        ("K(U) -> K<U>;", "K"),
        ("K(A(void)) -> K<int>;", "K"),
    ],
)
@pytest.mark.parametrize(
    "around", ["{}", "class K {{ {} }};", "class EXPORT K {{ {} }};"]
)
def test_template_without_a_body_has_the_declared_name(code, expected, around):
    source = around.format(f"template<class U> {code}")
    template, moved = (
        next(c for c in chunk_text(text, "cpp", "x") if "template" in c.node_type)
        for text in (source, f"\n{source}")
    )
    assert name(template) == f"anon@{expected}"
    assert moved.definition_id == template.definition_id


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("namespace a::b { void f() {} }", "namespace a::\n  b { void f() {} }"),
        (
            "template<> struct X<int, 1> { void f() {} };",
            "template<> struct X<\n  int /* c */,1 > { void f() {} };",
        ),
        ("struct A::B { void f() {} };", "struct A ::\n B { void f() {} };"),
    ],
)
def test_name_around_a_function_does_not_depend_on_the_layout(first, second):
    assert [c.definition_id for c in chunk_text(first, "cpp", "x")] == [
        c.definition_id for c in chunk_text(second, "cpp", "x")
    ]


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("template<class T> R (A<T>::T(void)) {}", "T"),
        ("template<class T> R (A<T>::T)(void) {}", "T"),
        ("template<class U = f> U (n::f(void)) {}", "f"),
        ("template<class U = f> U (f(void)) {}", "f"),
        ("template<class U = f> U (f)(void) {}", "f"),
        ("template<f x> int (f(void)) {}", "f"),
        ("template<Concept U> U (f(U)) {}", "f"),
        ("template<template<class> class U = f> int (f(void)) {}", "f"),
        ("template<template<class> class U /* c */> TEST(U(void)) {}", "TEST(U(void))"),
        ("template<class... U> void (f(U...)) {}", "f"),
        ("template<class U> TEST(U) {}", "TEST(U)"),
        ("template<class U> FN(U)(int a) {}", "FN(U)"),
    ],
)
def test_template_parameters_are_not_the_name(code, expected):
    template, function = chunk_text(code, "cpp", "x")
    assert name(template) == f"anon@{expected}"
    assert name(function) == expected


def test_macro_calls_in_a_template_class_keep_their_arguments():
    calls = ["TEST(A, B)", "TEST(B, A)", "TEST(A)", "TEST(int)", "TEST(A(void))"]
    body = " ".join(f"{call} {{}}" for call in [*calls, "S(A)", "S(A, B)"])
    source = f"template<class A, class B> struct S {{ {body} }};"
    assert [name(chunk) for chunk in functions(source, "cpp")] == [*calls, "S", "S"]


def test_constructors_of_a_class_after_a_macro():
    source = "template<class T> class EXPORT K { K(T) {} K(Foo) {} K(T, Foo) {} };"
    assert [name(chunk) for chunk in functions(source, "cpp")] == ["K"] * 4


@pytest.mark.parametrize("first", ["const K &", "K &&", "K<T> &&x"])
def test_copy_constructor_in_a_class_that_the_parser_cannot_read(first):
    source = f"class EXPORT K final : A(B) {{ K({first}, int) {{}} }}; class {{"
    assert "K" in [name(chunk) for chunk in functions(source, "cpp")]
    assert not [c for c in functions(source, "cpp") if name(c).startswith("K(")]


def test_template_class_after_a_macro():
    """The parser reads `class EXPORT W` as a function `W`."""
    source = "template<class T> class EXPORT W { int f() { return 1; } };"
    _outer, chunk = functions(source, "cpp")
    _outer, moved = functions(f"\n{source}", "cpp")
    assert chunk.qualified_route[0] == "template_declaration:anon@W"
    assert moved.definition_id == chunk.definition_id


def test_template_declarations_have_different_ids():
    source = (
        "template<class T> using A = B<T>;\n"
        "template<class T> constexpr T pi = T(3);\n"
        "template<class T> void f(T);\n"
        "template<class T> struct S;\n"
        "template<class T> concept C = true;\n"
        "class K {\n"
        "  template<class T> friend class F;\n"
        "  template<class T> friend class n::G /* note */;\n"
        "  template<class T> friend void h(T);\n"
        "};\n"
    )
    chunks, moved = (
        [
            chunk
            for chunk in chunk_text(text, "cpp", "x", include_retrieval_metadata=True)
            if chunk.node_type == "template_declaration"
        ]
        for text in (source, f"\n{source}")
    )
    ids = [chunk.definition_id for chunk in chunks]
    assert len(set(ids)) == 8
    assert [chunk.definition_id for chunk in moved] == ids
    assert [name(c) for c in chunks] == [
        "anon@A",
        "anon@pi",
        "anon@f",
        "anon@S",
        "anon@C",
        "anon@F",
        "anon@G",
        "anon@h",
    ]
    names = [chunk.metadata["qualified_name"] for chunk in chunks]
    assert names == [None] * 5 + ["K"] * 3


def test_overloads_share_the_definition_id_only():
    first, second = functions("void f(int) {}\nvoid f(char) {}\n", "cpp")
    assert first.definition_id == second.definition_id
    assert first.chunk_id != second.chunk_id


def test_data_members_and_unnamed_types_keep_their_routes():
    source = "struct K { int a, *b; int *c; int d[2]; union { int e; }; };"
    routes = [c.qualified_route[-1] for c in chunk_text(source, "cpp", "x")]
    assert routes == [
        "struct_specifier:K",
        "field_declaration:a",
        "field_declaration:c",
        "field_declaration:anon@1",
        "field_declaration:anon@1",
        "union_specifier:anon@1",
        "field_declaration:e",
    ]


@pytest.mark.parametrize(
    ("language", "rows"),
    [
        ("c", C_NAMES),
        ("cpp", CPP_NAMES),
        ("cpp", CONTAINERS),
        ("cpp", [("class K {",), *MEMBERS, ("};",)]),
    ],
)
def test_streaming_gives_the_same_names(tmp_path, language, rows):
    source = "\n".join(row[0] for row in rows)
    path = tmp_path / f"x.{language}"
    path.write_text(source, encoding="utf-8")
    streamed = [
        [segment.partition(":")[2] for segment in c.qualified_route]
        for c in chunk_file_streaming(path, language)
    ]
    assert streamed == [
        [segment.partition(":")[2] for segment in c.qualified_route]
        for c in chunk_text(source, language, "x")
    ]
