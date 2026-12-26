"""Tests for the installed native PL/pgSQL grammar capsule."""

import ctypes
import re
from pathlib import Path

import pytest
from tree_sitter import Language, Parser
from treesitter_chunker_plpgsql_grammar import _binding, language_plpgsql


CORPUS = Path(__file__).parent / "corpus"
PARSER = Parser(Language(language_plpgsql()))
CASE = re.compile(r"^={3,}\n(?P<title>[^\n]+)\n={3,}\n", re.MULTILINE)
DIVIDER = re.compile(r"^-{3,}\n", re.MULTILINE)

# The "ü" and "é" take two bytes each, so byte and character offsets differ.
FUNCTION = """\
CREATE FUNCTION shop.close_order(p_order bigint) RETURNS numeric
LANGUAGE plpgsql AS $body$
DECLARE
  v_total numeric := 0;
  r record;
BEGIN
  -- Prüfsumme
  SELECT sum(price) INTO v_total FROM shop.items WHERE order_id = p_order;
  IF v_total IS NULL THEN
    RAISE NOTICE 'café; order %', p_order;
    RETURN 0;
  END IF;
  FOR r IN SELECT id FROM shop.items LOOP
    PERFORM shop.touch(r.id);
  END LOOP;
  EXECUTE format('ANALYZE %I', 'items') INTO v_total USING p_order;
  v_total := round(v_total, 2);
  RETURN v_total;
EXCEPTION WHEN division_by_zero THEN
  RETURN NULL;
END;
$body$;
""".encode()


def _corpus():
    """Yield (id, source, expected tree) for every upstream corpus case."""
    for path in sorted(CORPUS.glob("*.txt")):
        text = path.read_text(encoding="utf-8")
        headers = list(CASE.finditer(text))
        ends = [header.start() for header in headers[1:]] + [len(text)]
        for header, end in zip(headers, ends, strict=True):
            body = text[header.end() : end]
            *_, divider = DIVIDER.finditer(body)
            yield pytest.param(
                body[: divider.start()].removesuffix("\n"),
                body[divider.end() :],
                id=f"{path.stem}-{header['title']}",
            )


def _normalize(tree: str) -> str:
    return re.sub(r"\s+\)", ")", " ".join(tree.split()))


def _parse(source):
    return PARSER.parse(source).root_node


def _descendants(node):
    yield node
    for child in node.children:
        yield from _descendants(child)


def test_language_is_the_pinned_one():
    language = PARSER.language
    assert (language.name, language.abi_version) == ("plpgsql", 15)
    assert language.semantic_version == (19, 0, 0)


def test_corpus_is_complete():
    assert len(list(_corpus())) == 84


@pytest.mark.parametrize(("source", "expected"), _corpus())
def test_upstream_corpus(source, expected):
    assert _normalize(str(_parse(source.encode()))) == _normalize(expected)


def test_function_body_spans_are_byte_offsets():
    start = FUNCTION.index(b"$body$") + len(b"$body$")
    end = FUNCTION.rindex(b"$body$")
    root = _parse(FUNCTION[start:end])
    assert not root.has_error

    # Slice the whole file, so a wrong offset gives the wrong text.
    found = [
        (node.type, FUNCTION[start + node.start_byte : start + node.end_byte].decode())
        for node in _descendants(root)
        if node.type in {"comment", "decl_varname", "sql_expression", "into_target"}
    ]
    assert found == [
        ("decl_varname", "v_total"),
        ("sql_expression", "0"),
        ("decl_varname", "r"),
        ("comment", "-- Prüfsumme"),
        (
            "sql_expression",
            "SELECT sum(price) INTO v_total FROM shop.items WHERE order_id = p_order",
        ),
        ("sql_expression", "v_total IS NULL "),
        ("sql_expression", "p_order"),
        ("sql_expression", "0"),
        ("sql_expression", "SELECT id FROM shop.items "),
        ("sql_expression", "shop.touch(r.id)"),
        ("sql_expression", "format('ANALYZE %I', 'items') "),
        ("into_target", "v_total"),
        ("sql_expression", "p_order"),
        ("sql_expression", "v_total "),
        ("sql_expression", "round(v_total, 2)"),
        ("sql_expression", "v_total"),
        ("sql_expression", "NULL"),
    ]


def test_sql_inside_a_body_is_not_checked():
    # Callers must parse each sql_expression themselves to find such mistakes.
    assert not _parse(b"BEGIN SELEC 1; END;").has_error


@pytest.mark.parametrize(
    "source",
    [
        b"",
        b" \n",
        b"\x00",
        b"\xff\xfe",
        b"SELECT 1;",
        b"BEGIN x := 'a\x00b'; END;",
        b"BEGIN x := 'open; END;",
        b'BEGIN x := "open; END;',
        b"BEGIN x := $q$ open; END;",
        b"BEGIN /* open; END;",
        b"BEGIN IF x THEN",
        b"BEGIN x := 1; END; trailing words",
    ],
)
def test_malformed_bodies_report_an_error(source):
    root = _parse(source)
    assert root.has_error
    assert root.end_byte <= len(source)


def test_invalid_utf8_inside_a_string_keeps_byte_spans():
    source = b"BEGIN x := '\xff\xfe;'; y := 2; END;"
    root = _parse(source)
    assert not root.has_error
    texts = [n.text for n in _descendants(root) if n.type == "sql_expression"]
    assert texts == [b"x ", b"'\xff\xfe;'", b"y ", b"2"]


def test_a_very_long_line_is_one_expression():
    expression = b"a + " * 250_000 + b"1"
    root = _parse(b"BEGIN x := " + expression + b"; END;")
    assert not root.has_error
    assert expression in [n.text for n in _descendants(root)]


def test_native_module_exports_only_its_entry_point():
    # Exported grammar symbols could clash with another copy of this grammar.
    library = ctypes.CDLL(_binding.__file__)
    assert hasattr(library, "PyInit__binding")
    assert not hasattr(library, "tree_sitter_plpgsql")
    assert not hasattr(library, "tree_sitter_plpgsql_external_scanner_scan")
