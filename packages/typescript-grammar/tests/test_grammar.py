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
    """Yield (id, dialect, source, expected tree) for every upstream corpus case."""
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
    assert (len(titles), len(cases)) == (123, 244)


@pytest.mark.parametrize(("dialect", "source", "expected"), _corpus())
def test_upstream_corpus(dialect, source, expected):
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


def test_the_dialects_stay_distinct():
    assert not _parse("typescript", "<A>b;").has_error
    assert _parse("tsx", "<A>b;").has_error
    assert not _parse("tsx", "const e = <div>hi</div>;").has_error
    assert _parse("typescript", "const e = <div>hi</div>;").has_error
