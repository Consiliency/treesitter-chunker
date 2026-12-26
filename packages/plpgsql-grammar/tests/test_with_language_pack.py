"""Use the grammar next to the language pack's `postgres`, as Chunker will.

Separate from test_grammar.py because this needs the language pack, and has to
fail rather than skip when the pack is missing.
"""

from test_grammar import FUNCTION
from tree_sitter import Language, Parser
from tree_sitter_language_pack import get_language
from treesitter_chunker_plpgsql_grammar import language_plpgsql


def _find(node, kind):
    if node.type == kind:
        return node
    return next(filter(None, (_find(child, kind) for child in node.children)), None)


def test_both_grammars_read_one_file():
    postgres = Parser(get_language("postgres"))
    plpgsql = Parser(Language(language_plpgsql()))

    file = postgres.parse(FUNCTION).root_node
    assert not file.has_error
    assert _find(file, "CreateFunctionStmt")

    quoted = _find(file, "dollar_quoted_string")
    tag = len(b"$body$")
    start = quoted.start_byte + tag
    body = plpgsql.parse(FUNCTION[start : quoted.end_byte - tag]).root_node
    assert not body.has_error
    loop = _find(body, "stmt_for")
    text = FUNCTION[start + loop.start_byte : start + loop.end_byte]
    assert text.startswith(b"FOR r IN SELECT")
    assert text.endswith(b"END LOOP;")

    # Each parser must still use its own tables and scanner after the other ran.
    assert plpgsql.parse(FUNCTION).root_node.has_error
    assert postgres.parse(FUNCTION[start : quoted.end_byte - tag]).root_node.has_error
    assert not postgres.parse(FUNCTION).root_node.has_error
