"""Observable semantic records from a real Svelte parse."""

from pathlib import Path

import pytest

from chunker import get_parser
from chunker.languages.svelte import SveltePlugin


FIXTURE = Path(__file__).parent / "fixtures/language_smoke/samples/semantic.svelte"


def test_svelte_semantic_records_preserve_script_context_and_source() -> None:
    source = FIXTURE.read_bytes()
    tree = get_parser("svelte").parse(source)
    assert tree.root_node.type == "document"
    assert not tree.root_node.has_error

    records = SveltePlugin.get_semantic_chunks(tree.root_node, source)
    scripts = [record for record in records if record["type"] == "script_element"]
    assert [(record["context"], record["language"]) for record in scripts] == [
        ("module", "typescript"),
        ("instance", "javascript"),
    ]
    assert "answer: number = 42" in scripts[0]["content"]
    assert "let items = [1, 2]" in scripts[1]["content"]

    reactive = [record for record in records if record["type"] == "reactive_statement"]
    assert len(reactive) == 1
    assert reactive[0]["content"].strip() == "$: count = items.length;"
    assert reactive[0]["start_line"] == 6

    styles = [record for record in records if record["type"] == "style_element"]
    assert len(styles) == 1
    assert styles[0]["preprocessor"] == "scss"
    assert "color: red" in styles[0]["content"]

    each = [record for record in records if record["type"] == "each_block"]
    assert len(each) == 1
    assert (each[0]["array"], each[0]["item"]) == ("items", "item")
    assert each[0]["start_line"] == 8
    assert each[0]["content"] == "{#each items as item}"


def test_inline_each_metadata_comes_from_parsed_opener() -> None:
    source = b"<section>{#each rows as row}{row}{/each}</section>"
    root = get_parser("svelte").parse(source).root_node
    assert not root.has_error
    section = root.named_children[0]
    statement = next(n for n in section.named_children if n.type == "each_statement")
    opener = statement.named_children[0]
    assert opener.type == "each_start_expr"
    assert opener.text == b"{#each rows as row}"

    assert SveltePlugin.get_semantic_chunks(root, source) == [
        {
            "type": "each_block",
            "start_line": 1,
            "end_line": 1,
            "content": "{#each rows as row}",
            "array": "rows",
            "item": "row",
        }
    ]


@pytest.mark.parametrize(
    ("separator", "parser_line"),
    [(b"\n", 2), (b"\r\n", 2), (b"\r", 1), ("\u2028".encode(), 1)],
    ids=["lf", "crlf", "cr", "unicode-line-separator"],
)
def test_line_leading_each_preserves_one_source_line(separator, parser_line):
    line = b"  {#each rows as row}<b>{row}</b>{/each}"
    source = separator.join([b"<p>before</p>", line, b"<p>after</p>"])
    root = get_parser("svelte").parse(source).root_node
    assert not root.has_error
    each = [
        record
        for record in SveltePlugin.get_semantic_chunks(root, source)
        if record["type"] == "each_block"
    ]
    assert len(each) == 1
    assert each[0] == {
        "type": "each_block",
        "start_line": parser_line,
        "end_line": parser_line,
        "content": line.decode(),
        "array": "rows",
        "item": "row",
    }


def test_each_store_binding_on_same_line_as_another_opener():
    first = "{#each $rows as row}"
    second = "{#each more as row}"
    line = f"  {first}{{row}}{{/each}} {second}{{row}}{{/each}}"
    source = line.encode()
    root = get_parser("svelte").parse(source).root_node
    assert not root.has_error
    records = SveltePlugin.get_semantic_chunks(root, source)
    assert [(r["array"], r["item"]) for r in records] == [
        ("$rows", "row"),
        ("more", "row"),
    ]
    assert [r["content"] for r in records] == [line, second]
