"""Tests for the installed native TypeScript and TSX grammar capsules."""

import re
from pathlib import Path

import pytest
from tree_sitter import Language, Parser
from treesitter_chunker_typescript_grammar import language_tsx, language_typescript


CORPUS = Path(__file__).parent / "corpus"
PARSERS = {
    "typescript": Parser(Language(language_typescript())),
    "tsx": Parser(Language(language_tsx())),
}
DIALECTS = tuple(PARSERS)
CASE = re.compile(
    r"^={3,}\n(?P<title>[^\n:][^\n]*)\n(?P<attributes>(?::[^\n]*\n)*)={3,}\n",
    re.MULTILINE,
)
DIVIDER = re.compile(r"^-{3,}\n", re.MULTILINE)


def _corpus():
    """Yield (id, dialect, source, expected tree) for every corpus case."""
    for path in sorted(CORPUS.glob("*.txt")):
        text = path.read_text(encoding="utf-8")
        headers = list(CASE.finditer(text))
        ends = [header.start() for header in headers[1:]] + [len(text)]
        for header, end in zip(headers, ends, strict=True):
            body = text[header.end() : end]
            *_, divider = DIVIDER.finditer(body)
            named = re.findall(r":language\((\w+)\)", header["attributes"])
            for dialect in named or DIALECTS:
                yield pytest.param(
                    dialect,
                    body[: divider.start()].removesuffix("\n"),
                    body[divider.end() :],
                    id=f"{path.stem}-{header['title']}-{dialect}",
                )


def _normalize(tree: str) -> str:
    return re.sub(r"\s+\)", ")", " ".join(tree.split()))


def _parse(dialect, source):
    return PARSERS[dialect].parse(source.encode()).root_node


def _descendants(node):
    yield node
    for child in node.children:
        yield from _descendants(child)


def _call(dialect, source):
    """Return the only call in a source that must parse without recovery."""
    root = _parse(dialect, source)
    assert not root.has_error, source
    (call,) = [n for n in _descendants(root) if n.type == "call_expression"]
    return call


@pytest.mark.parametrize("dialect", DIALECTS)
def test_abi_matches_the_language_pack(dialect):
    assert PARSERS[dialect].language.abi_version == 14


def test_corpus_is_complete():
    cases = list(_corpus())
    titles = {case.id.rsplit("-", 1)[0] for case in cases}
    assert (len(titles), len(cases)) == (129, 255)


@pytest.mark.parametrize(("dialect", "source", "expected"), _corpus())
def test_grammar_corpus(dialect, source, expected):
    actual = str(_parse(dialect, source))
    expected = re.sub(r"^\s*;.*$", "", expected, flags=re.MULTILINE)
    if not re.search(r"\w+: \(", expected):
        actual = re.sub(r"\w+: ", "", actual)
    assert _normalize(actual) == _normalize(expected)


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "source",
    [
        'const a = f<typeof import("x")>();',
        'const a = await f<typeof import("x")>();',
        'const a = f<typeof import("x"), Foo>();',
        'const a = f<import("x").T>();',
        'const a = f<typeof import("x")>("y");',
        'const a = f<import("x")>(y);',
        'const a = f<import("x").T>(y);',
        'const a = f<typeof import("x")>;',
        'const a = f<import("x", { with: { type: "json" } }).T>(y);',
        'const a = f<Awaited<ReturnType<typeof import("x").g>>>("y");',
        'const a = f<Map<string, import("x").T>>(y);',
        'const a = f<T | import("x").T>(y);',
        'const a = f<() => import("x").T>(y);',
        'const a = new C<import("x").T>(y);',
        'const a = f<import("x").T<U>>(y);',
        'const a = f<import("x").T[]>(y);',
        'const a = f<import("x").T[0]>(y);',
        'const a = f<typeof import("x")<U>>(y);',
    ],
)
def test_import_type_is_the_first_type_argument(dialect, source):
    root = _parse(dialect, source)
    assert not root.has_error
    assert any(n.type == "type_arguments" for n in _descendants(root))
    assert not any(n.type == "binary_expression" for n in _descendants(root))


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "type_text", ["Row", "Row[]", "{ n: number }", "{ n: number }[]", "() => void"]
)
def test_tagged_template_with_type_arguments_is_a_call(dialect, type_text):
    call = _call(dialect, f"const r = await tx<{type_text}>`select 1`;")
    assert call.parent.type == "await_expression"
    assert call.child_by_field_name("function").text == b"tx"
    types = call.child_by_field_name("type_arguments")
    assert types.text.decode() == f"<{type_text}>"
    assert call.child_by_field_name("arguments").type == "template_string"


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("a < b > c;", "binary_expression"),
        ('a < typeof import("x");', "binary_expression"),
        ("a < typeof import(getPath()) > (b);", "binary_expression"),
        ("a < import(getPath()) > (b);", "binary_expression"),
        ('a < typeof import("x" + y) > (b);', "binary_expression"),
        ('a < typeof import("x", options) > (b);', "binary_expression"),
        ('a < typeof import("x").f(y) > (b);', "binary_expression"),
        ('a < import("x").f(y) > (b);', "binary_expression"),
        ("a < typeof import(getPath()) > `b`;", "binary_expression"),
        ('a < typeof import("x") && y > (b);', "binary_expression"),
        ('a < typeof import("x") || y > (b);', "binary_expression"),
        ('a < typeof import("x", { with: opts }) > (b);', "binary_expression"),
        ('a < typeof import("x", { with: { ...opts } }) > (b);', "binary_expression"),
        ('a < typeof import("x")?.then > (b);', "binary_expression"),
        ('a < typeof import("x")?.["then"] > (b);', "binary_expression"),
        ('a < typeof import("x") > [b];', "binary_expression"),
        ('a < typeof import("x") > -b;', "binary_expression"),
        ("a < b && c > (d);", "binary_expression"),
        ("a < b && c > `d`;", "binary_expression"),
        ("a < b > [c];", "binary_expression"),
        ("a as typeof b.c;", "as_expression"),
        ("a<b>(c);", "call_expression"),
        ("a<b>;", "instantiation_expression"),
        ("tx`select 1`;", "call_expression"),
        ('import("x");', "call_expression"),
    ],
)
def test_neighbouring_forms_keep_their_meaning(dialect, source, kind):
    root = _parse(dialect, source)
    assert not root.has_error
    assert root.named_children[0].named_children[0].type == kind


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("type_text", "kind", "children"),
    [
        ('import("m")[]', "array_type", ["call_expression"]),
        ('import("m").T[][]', "array_type", ["array_type"]),
        ('import("m")<U>', "generic_type", ["call_expression", "type_arguments"]),
        ('import("m").T<U>', "generic_type", ["member_expression", "type_arguments"]),
        ('keyof import("m").T[]', "index_type_query", ["array_type"]),
        ('import("m").T[] | U', "union_type", ["array_type", "type_identifier"]),
        ('U | import("m").T[]', "union_type", ["type_identifier", "array_type"]),
        ('[import("m").T<U>?]', "tuple_type", ["optional_type"]),
        ('[item?: import("m").T[]]', "tuple_type", ["optional_parameter"]),
        ('import("m").T["key"]', "lookup_type", ["member_expression", "literal_type"]),
        ('typeof import("m").T<U>[]', "array_type", ["type_query"]),
        ('typeof import("m").T[U]', "lookup_type", ["type_query", "type_identifier"]),
        ('import("m", { with: {} }).T[]', "array_type", ["member_expression"]),
        ('import("m", { assert: {} }).T[]', "array_type", ["member_expression"]),
    ],
)
def test_import_type_operands(dialect, type_text, kind, children):
    root = _parse(dialect, f"type Result = {type_text};")
    assert not root.has_error
    value = root.named_children[0].child_by_field_name("value")
    assert value.type == kind
    assert [child.type for child in value.named_children] == children


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "source",
    [
        "type T = keyof import(getPath()).Value;",
        'type T = import("m").load(0).Value[];',
        'type T = import("m").Value<U>.Other;',
        'type T = import("m")?.Value[];',
        'type T = import("m", { other: { type: "json" } }).Value[];',
        'type T = import("m",).Value[];',
        'type T = import("m", { with: {} },).Value[];',
        "export type *;",
        "export type * as Name;",
    ],
)
def test_new_forms_do_not_admit_invalid_syntax(dialect, source):
    assert _parse(dialect, source).has_error


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "source",
    [
        'type T = import("m").Value<>;',
        'type T = import("m", { with: { type: 123 } }).Value[];',
        # TypeScript parses this form and reports TS2857 when checking it.
        'export type * from "m" with { type: "json" };',
    ],
)
def test_typescript_syntax_unsupported_here(dialect, source):
    assert _parse(dialect, source).has_error


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("query", ["", "typeof "])
@pytest.mark.parametrize(
    "trivia",
    [
        "\n/**/ ",
        "/* first */\n/* second */ ",
        "/**/\n",
        "/*\n*/",
        "// note\n/**/ ",
        "\r/**/",
        "/**/\r\n/**/",
        "\u2028/**/",
        "/*\u2029*/",
    ],
)
def test_import_type_angle_after_trivia_with_a_line_break_is_a_comparison(
    dialect, query, trivia
):
    source = f'const r = x as {query}import("m").T{trivia}< a > +b;'
    root = _parse(dialect, source)
    assert not root.has_error
    value = root.named_children[0].named_children[0].child_by_field_name("value")
    assert value.child_by_field_name("operator").text == b">"
    left = value.child_by_field_name("left")
    assert left.child_by_field_name("operator").text == b"<"
    cast = left.child_by_field_name("left")
    assert cast.text == f'x as {query}import("m").T'.encode()


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("operator", ["as", "satisfies"])
@pytest.mark.parametrize("prefix", ["", "keyof ", "typeof "])
@pytest.mark.parametrize("qualifier", ["", ".T"])
@pytest.mark.parametrize("tail", ["<= 5", "<=5", "<= b > c"])
def test_less_than_or_equal_after_an_import_type_is_a_comparison(
    dialect, operator, prefix, qualifier, tail
):
    cast = f'a {operator} {prefix}import("m"){qualifier}'
    root = _parse(dialect, f"const x = {cast} {tail};")
    assert not root.has_error
    value = root.named_children[0].named_children[0].child_by_field_name("value")
    if tail.endswith("> c"):
        assert value.child_by_field_name("operator").text == b">"
        value = value.child_by_field_name("left")
    assert value.child_by_field_name("operator").text == b"<="
    assert value.child_by_field_name("left").text == cast.encode()


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize("trivia", ["\t/**/ /**/", "\u00a0", "/* note */\u00a0"])
def test_import_type_accepts_generic_arguments_after_same_line_trivia(dialect, trivia):
    root = _parse(dialect, f'type T = import("m").T{trivia}<U>;')
    assert not root.has_error
    value = root.named_children[0].child_by_field_name("value")
    assert value.type == "generic_type"
    assert value.child_by_field_name("type_arguments").text == b"<U>"


@pytest.mark.parametrize("dialect", DIALECTS)
def test_edit_inside_comment_rechecks_the_import_type_angle(dialect):
    parser = PARSERS[dialect]
    prefix = b'const r = x as import("m").T /*'
    suffix = b"*/ < a > +b;"
    tree = parser.parse(prefix + suffix)
    at = len(prefix)
    tree.edit(at, at, at + 1, (0, at), (0, at), (1, 0))
    source = prefix + b"\n" + suffix
    root = parser.parse(source, tree).root_node
    assert str(root) == str(parser.parse(source).root_node)
    value = root.named_children[0].named_children[0].child_by_field_name("value")
    assert value.child_by_field_name("operator").text == b">"


@pytest.mark.parametrize("dialect", DIALECTS)
def test_generic_import_type_arguments_cannot_start_on_the_next_line(dialect):
    root = _parse(dialect, 'f<import("m").T\n<U>>(x);')
    assert not root.has_error
    assert root.named_children[0].named_children[0].type == "binary_expression"


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("declaration", "following", "kinds"),
    [
        ('type T = import("m").T', "   \nlet x = 1;", ["type_alias_declaration"]),
        ('type T = import("m").T', " \t\r\nlet x;", ["type_alias_declaration"]),
        ('type T = import("m").T', "  \n/**/ let x;", ["type_alias_declaration"]),
        ('type T = import("m").T /* note */', " \nlet x;", ["type_alias_declaration"]),
        ('type T = typeof import("m")', "   \nlet x;", ["type_alias_declaration"]),
        ('type T = import("m").T', "   ", ["type_alias_declaration"]),
        ('let x: import("m")', "   \nread();", ["lexical_declaration"]),
        ('let x = y as import("m").T', "   \nread();", ["lexical_declaration"]),
        (
            'function f(): import("m").T',
            "   \nfunction f() {}",
            ["function_signature"],
        ),
        (
            'declare function f(): import("m").T',
            "   \nlet x;",
            ["ambient_declaration", "function_signature"],
        ),
    ],
)
def test_import_type_declaration_ends_before_trailing_whitespace(
    dialect, declaration, following, kinds
):
    root = _parse(dialect, declaration + following)
    assert not root.has_error
    expected_end = len(declaration.encode())
    for kind in kinds:
        (node,) = [node for node in _descendants(root) if node.type == kind]
        assert node.end_byte == expected_end


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("source", "constructor", "arguments", "types"),
    [
        ("new f!(x)", b"f!", b"(x)", None),
        ("new a.b!(x)", b"a.b!", b"(x)", None),
        ("new a!.b(x)", b"a!.b", b"(x)", None),
        ("new a!.b!.c<T>(x)", b"a!.b!.c", b"(x)", b"<T>"),
        ("new a![k](x)", b"a![k]", b"(x)", None),
        ("new a!", b"a!", None, None),
        ("new a!.b", b"a!.b", None, None),
        ("new a!\n(b)", b"a!", b"(b)", None),
    ],
)
def test_non_null_assertion_stays_in_the_constructor(
    dialect, source, constructor, arguments, types
):
    prefix = "/* π */ "
    root = _parse(dialect, prefix + source)
    assert not root.has_error
    (new,) = [n for n in _descendants(root) if n.type == "new_expression"]
    assert new.parent.type == "expression_statement"
    assert (new.start_byte, new.end_byte) == (
        len(prefix.encode()),
        len((prefix + source).encode()),
    )
    for field, expected in (
        ("constructor", constructor),
        ("arguments", arguments),
        ("type_arguments", types),
    ):
        child = new.child_by_field_name(field)
        if expected is None:
            assert child is None
        else:
            start = len(prefix.encode()) + source.encode().index(expected)
            assert (child.text, child.start_byte, child.end_byte) == (
                expected,
                start,
                start + len(expected),
            )


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    ("source", "expressions", "constructors"),
    [
        ("new f(x)!", ["non_null_expression"], [(b"new f(x)", b"f")]),
        ("new f(x)!.b()", ["call_expression"], [(b"new f(x)", b"f")]),
        ("new f()!.b!()", ["call_expression"], [(b"new f()", b"f")]),
        ("(new a)!.b()", ["call_expression"], [(b"new a", b"a")]),
        ("new a.b(x)", ["new_expression"], [(b"new a.b(x)", b"a.b")]),
        ("a!.b()", ["call_expression"], []),
        (
            "new new a()(x)",
            ["new_expression"],
            [(b"new new a()(x)", b"new a()(x)"), (b"new a()", b"a")],
        ),
        ("new a\n!(b)", ["new_expression", "unary_expression"], [(b"new a", b"a")]),
    ],
)
def test_non_null_constructor_neighbours(dialect, source, expressions, constructors):
    root = _parse(dialect, source)
    assert not root.has_error
    assert [stmt.named_children[0].type for stmt in root.named_children] == expressions
    assert [
        (n.text, n.child_by_field_name("constructor").text)
        for n in _descendants(root)
        if n.type == "new_expression"
    ] == constructors


@pytest.mark.parametrize("dialect", DIALECTS)
@pytest.mark.parametrize(
    "clause",
    ["*", "* as Name", '* as "quoted-name"', "{ Value }", "{ Value as Other }"],
)
def test_type_only_exports_keep_the_type_token_and_source(dialect, clause):
    root = _parse(dialect, f'export type {clause} from "m";')
    assert not root.has_error
    (statement,) = root.named_children
    assert statement.type == "export_statement"
    assert "type" in [child.type for child in statement.children]
    assert statement.child_by_field_name("source").text == b'"m"'


@pytest.mark.parametrize("quote", ['"', "'"])
def test_jsx_attribute_ampersands_do_not_eat_entities_or_quotes(quote):
    text = "p&view=x &&amp; &#38; &#x26; &unfinished&"
    root = _parse("tsx", f"<b title={quote}{text}{quote} flag />")
    assert not root.has_error
    attributes = [n for n in _descendants(root) if n.type == "jsx_attribute"]
    assert attributes[-1].text == b"flag"
    fragments = attributes[0].named_children[1].named_children
    assert b"".join(n.text for n in fragments) == text.encode()
    assert [
        n.text.strip() for n in fragments if n.type == "html_character_reference"
    ] == [b"&amp;", b"&#38;", b"&#x26;"]


def test_jsx_text_ampersands_do_not_eat_entities_or_delimiters():
    root = _parse("tsx", "<b>&amp; A&B &#x; &#123456; &{read()}<i />&#X26;&</b>")
    assert not root.has_error
    element = root.named_children[0].named_children[0]
    assert [(node.type, node.text) for node in element.named_children[1:-1]] == [
        ("html_character_reference", b"&amp;"),
        ("jsx_text", b" A&B &#x; &#123456; &"),
        ("jsx_expression", b"{read()}"),
        ("jsx_self_closing_element", b"<i />"),
        ("html_character_reference", b"&#X26;"),
        ("jsx_text", b"&"),
    ]


def test_the_dialects_stay_distinct():
    assert not _parse("typescript", "<A>b;").has_error
    assert _parse("tsx", "<A>b;").has_error
    assert not _parse("tsx", "const e = <div>hi</div>;").has_error
    assert _parse("typescript", "const e = <div>hi</div>;").has_error
