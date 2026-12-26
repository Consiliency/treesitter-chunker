"""Chunking PostgreSQL files when the caller names the language `postgres`."""

from __future__ import annotations

import json

import pytest
from typer.testing import CliRunner

from chunker.auto import ZeroConfigAPI
from chunker.chunker import chunk_file_with_token_limit, chunk_text_with_token_limit
from chunker.core import _chunk_file_snapshot, _finish_chunks, chunk_file, chunk_text
from chunker.grammar.registry import UniversalLanguageRegistry
from chunker.incremental import DefaultIncrementalProcessor
from chunker.parallel import chunk_directory_parallel
from chunker.parser import get_parser
from chunker.performance.enhanced_chunker import EnhancedChunker
from chunker.streaming import _streaming_snapshot, chunk_file_streaming
from chunker.token.chunker import TreeSitterTokenAwareChunker
from chunker.vfs import InMemoryFileSystem, LocalFileSystem
from chunker.vfs_chunker import VFSChunker
from cli.main import app, process_file

SHOP = """\
\\set ON_ERROR_STOP on
CREATE TABLE app.orders (id integer PRIMARY KEY);

-- Closes one order.
CREATE FUNCTION app.close_order(p_id integer, OUT note text)
LANGUAGE plpgsql AS $$
BEGIN
  UPDATE app.orders SET id = p_id;
END;
$$;
CREATE TRIGGER closed AFTER UPDATE ON app.orders
FOR EACH ROW EXECUTE FUNCTION app.close_order();

DO $$ BEGIN DELETE FROM app.orders; END $$;
GRANT SELECT ON app.orders TO reader;
"""

# What the generic grammar makes of it: kind, span and start of the chunk ID.
GENERIC = [
    ("ERROR", 0, 21, "14031e6e"),
    ("ERROR", 0, 1, "cdf019a0"),
    ("statement", 22, 70, "22ac60e1"),
    ("create_table_statement", 22, 70, "d6d19247"),
    ("comment", 73, 93, "dfa34391"),
    ("create_function_statement", 94, 177, "7491734f"),
    ("statement", 186, 217, "5c365a1f"),
    ("update_statement", 186, 217, "3e93828f"),
    ("ERROR", 224, 227, "d56670e6"),
    ("statement", 228, 324, "a9b7c122"),
    ("create_trigger_statement", 228, 324, "0c485243"),
    ("ERROR", 327, 332, "86816b1c"),
    ("statement", 339, 361, "358448d2"),
    ("delete_statement", 339, 345, "1015b67b"),
    ("ERROR", 367, 369, "fa2c78f8"),
    ("ERROR", 371, 376, "3d9a61e4"),
    ("statement", 377, 407, "be049c84"),
    ("select_statement", 377, 407, "03b67c8c"),
    ("ERROR", 384, 400, "4dd40a23"),
]

# Not UTF-8, with every kind of line ending and a byte order mark.
MIXED = (
    b"\xef\xbb\xbfCREATE TABLE \xe9t\xe9 (id int);\r\n"
    b"SELECT '\xe9';\rDO $$ \xff\n $$; SELECT '\xc3\xa9' AS caf\xc3\xa9;\n"
    b"CREATE INDEX ON t (a); CREATE INDEX ON t (a);"
)


def _routes(source: str | bytes) -> list[str]:
    if isinstance(source, bytes):
        source = source.decode("utf-8", "surrogateescape")
    return [chunk.qualified_route[0] for chunk in chunk_text(source, "postgres")]


def _record(chunk):
    return vars(chunk)


def test_one_chunk_for_each_statement(tmp_path):
    path = tmp_path / "shop.sql"
    path.write_text(SHOP, newline="")
    chunks = chunk_file(path, "postgres")
    assert [
        (chunk.node_type, chunk.qualified_route, chunk.start_line, chunk.end_line)
        for chunk in chunks
    ] == [
        (
            "create_table_statement",
            ["create_table_statement:app.orders"],
            2,
            2,
        ),
        (
            "create_function_statement",
            ["create_function_statement:app.close_order(integer)"],
            5,
            10,
        ),
        (
            "create_trigger_statement",
            ["create_trigger_statement:closed ON app.orders"],
            11,
            12,
        ),
        ("do_statement", ["do_statement:anon@14"], 14, 14),
        ("statement", ["statement:anon@15"], 15, 15),
    ]
    assert all(chunk.language == "postgres" for chunk in chunks)
    assert all(chunk.parent_chunk_id is None for chunk in chunks)
    # Every statement is whole, without its semicolon.
    assert chunks[1].content.startswith("CREATE FUNCTION app.close_order(")
    assert chunks[1].content.endswith("END;\n$$")
    assert chunks[4].content == "GRANT SELECT ON app.orders TO reader"
    assert chunks[1].metadata == {
        "symbol": "close_order",
        "signature": {
            "name": "close_order",
            "parameters": ["integer"],
            "return_type": None,
        },
    }


@pytest.mark.parametrize(
    ("sql", "routes"),
    [
        # Overloads are different functions.
        (
            "CREATE FUNCTION f(a int) RETURNS int LANGUAGE sql AS '1';"
            "CREATE FUNCTION f(a text) RETURNS int LANGUAGE sql AS '1';"
            "CREATE PROCEDURE f() LANGUAGE sql AS '1';",
            [
                "create_function_statement:f(int)",
                "create_function_statement:f(text)",
                "create_procedure_statement:f()",
            ],
        ),
        # The same trigger or policy name can be on two tables.
        (
            "CREATE TRIGGER t AFTER INSERT ON a FOR EACH ROW EXECUTE FUNCTION f();"
            "CREATE TRIGGER t AFTER INSERT ON b FOR EACH ROW EXECUTE FUNCTION f();"
            "CREATE POLICY p ON a; CREATE POLICY p ON b;",
            [
                "create_trigger_statement:t ON a",
                "create_trigger_statement:t ON b",
                "create_policy_statement:p ON a",
                "create_policy_statement:p ON b",
            ],
        ),
        # A CREATE that names no object of ours is a statement like any other.
        (
            "CREATE EXTENSION x;\nCREATE AGGREGATE a (int) (sfunc = f, stype = int);",
            ["statement:anon@1", "statement:anon@2"],
        ),
        (
            "BEGIN;\nCREATE INDEX ON t (a);\nCOMMIT;",
            [
                "statement:anon@1",
                "create_index_statement:anon@2",
                "statement:anon@3",
            ],
        ),
        # What CREATE SCHEMA creates is listed, and not a second time around it.
        (
            "CREATE SCHEMA a;\nCREATE SCHEMA s CREATE TABLE t () CREATE VIEW v AS"
            " SELECT 1;\nSELECT 1",
            [
                "statement:anon@1",
                "create_table_statement:t",
                "create_view_statement:v",
                "statement:anon@3",
            ],
        ),
        # Neither the data of COPY nor text in a body is a statement.
        (
            "COPY t FROM stdin;\nSELECT 1;\n\\.\nDO $$ CREATE TABLE x (); $$;",
            ["statement:anon@1", "do_statement:anon@4"],
        ),
        # What could be read around an error is kept.
        (
            "SELECT 1;\nCREATE TABLE (((;\nCREATE TABLE t ();",
            ["statement:anon@1", "create_table_statement:t"],
        ),
    ],
)
def test_routes(sql, routes):
    assert _routes(sql) == routes


def test_a_policy_without_its_table_does_not_get_a_made_up_one():
    (chunk,) = chunk_text("CREATE POLICY p ON ;", "postgres", "a.sql")
    assert chunk.qualified_route == ["create_policy_statement:p"]


def test_a_repeated_definition_keeps_its_definition_id():
    once = "CREATE OR REPLACE FUNCTION f() RETURNS int LANGUAGE sql AS '1';\n"
    first, second = chunk_text(once * 2, "postgres", "a.sql")
    assert first.definition_id == second.definition_id
    assert first.chunk_id != second.chunk_id


@pytest.mark.parametrize(
    "source",
    [
        b"",
        b" \r\n",
        b"-- only\n/* a comment */\n",
        b"this is not sql at all",
        b"\0\0",
        b"/* never closed",
        b"\\connect db\n",
        b";;;",
    ],
)
def test_a_file_without_a_readable_statement_has_no_chunks(tmp_path, source):
    path = tmp_path / "a.sql"
    path.write_bytes(source)
    assert chunk_file(path, "postgres") == []
    assert list(chunk_file_streaming(path, "postgres")) == []


def test_the_automatic_api_keeps_text_that_gave_no_chunks(tmp_path):
    api = ZeroConfigAPI(
        UniversalLanguageRegistry(tmp_path, None, None, tmp_path / "cache")
    )
    path = tmp_path / "a.sql"
    path.write_text("this is not sql at all\n", newline="")
    result = api.auto_chunk_file(path, "postgres")
    assert [chunk["content"] for chunk in result.chunks] == ["this is not sql at all\n"]
    path.write_bytes(b"not sql \xff\n")
    result = api.auto_chunk_file(path, "postgres")
    assert [chunk["content"] for chunk in result.chunks] == ["not sql \ufffd\n"]
    # Both dollar tags would become the same one if their bytes were replaced.
    tags = b"SELECT $\xe9$a $\xf1$;\nSELECT 99;\nSELECT $\xf1$b $\xe9$;\nSELECT 1;"
    path.write_bytes(SHOP.encode() + b"SELECT '\xff', '\xc3\xa9';\n" + tags)
    for limit in (None, 5):
        result = api.auto_chunk_file(path, "postgres", token_limit=limit)
        expected = (
            chunk_file_with_token_limit(path, "postgres", limit)
            if limit
            else chunk_file(path, "postgres")
        )
        assert [
            (c["content"], c["start_line"], c["end_line"]) for c in result.chunks
        ] == [(chunk.content, chunk.start_line, chunk.end_line) for chunk in expected]


@pytest.mark.parametrize("source", [SHOP.encode(), MIXED])
def test_offsets_and_lines_are_those_of_the_file(tmp_path, source):
    path = tmp_path / "a.sql"
    path.write_bytes(source)
    chunks = chunk_file(path, "postgres")
    assert chunks
    for chunk in chunks:
        raw = source[chunk.byte_start : chunk.byte_end]
        assert chunk.content == raw.decode("utf-8", "replace")
        before = source[: chunk.byte_start].decode("latin-1")
        # The added letter ends the text on the line that the chunk starts on.
        assert chunk.start_line == len((before + "x").splitlines())
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)


@pytest.mark.parametrize("source", [SHOP.encode(), MIXED, b"", b"-- nothing\n"])
def test_entry_points_agree(tmp_path, source):
    path = tmp_path / "a.sql"
    path.write_bytes(source)
    text = source.decode("utf-8", "surrogateescape")
    expected = [_record(chunk) for chunk in chunk_file(path, "postgres")]

    results = {
        "chunk_text": chunk_text(text, "postgres", str(path)),
        "snapshot": _chunk_file_snapshot(path, "postgres")[0],
        "streaming": chunk_file_streaming(path, "postgres"),
        "enhanced": EnhancedChunker().chunk_file(path, "postgres"),
        "incremental": EnhancedChunker().chunk_file_incremental(path, "postgres"),
    }
    if source:
        results["streaming snapshot"] = _streaming_snapshot(path, "postgres")[0]
    for streaming in (False, True):
        results[f"parallel, streaming={streaming}"] = chunk_directory_parallel(
            tmp_path,
            "postgres",
            num_workers=1,
            use_streaming=streaming,
            cache_dir=tmp_path / "cache",
        )[path]
        # A virtual file has its own path, which is part of the IDs.
        for vfs in (LocalFileSystem(tmp_path), InMemoryFileSystem()):
            if isinstance(vfs, InMemoryFileSystem):
                vfs.add_file("a.sql", source)
            chunks = VFSChunker(vfs).chunk_file("a.sql", "postgres", streaming)
            results[f"{type(vfs).__name__}, streaming={streaming}"] = _finish_chunks(
                list(chunks), "postgres", str(path), False
            )
    for name, chunks in results.items():
        assert [_record(chunk) for chunk in chunks] == expected, name

    # These give chunks fewer or more fields than chunk_file, in every language.
    def spans(chunks):
        return [(c.node_type, c.byte_start, c.byte_end, c.content) for c in chunks]

    tree = get_parser("postgres").parse(source)
    for chunks in (
        chunk_file_with_token_limit(path, "postgres", 10_000),
        chunk_text_with_token_limit(text, "postgres", 10_000),
        TreeSitterTokenAwareChunker().chunk(tree.root_node, source, "a", "postgres"),
    ):
        assert spans(chunks) == spans(chunk_file(path, "postgres"))
    assert [row["content"] for row in process_file(path, "postgres")] == [
        chunk["content"] for chunk in expected
    ]


def test_retrieval_metadata_is_the_same_when_streaming(tmp_path):
    path = tmp_path / "shop.sql"
    path.write_text(SHOP, newline="")
    chunks = chunk_file(path, "postgres", include_retrieval_metadata=True)
    streamed = chunk_file_streaming(path, "postgres", include_retrieval_metadata=True)
    assert [_record(chunk) for chunk in streamed] == [_record(c) for c in chunks]
    function = chunks[1].metadata
    assert function["kind"] == "function"
    assert function["symbol"] == "close_order"
    assert function["qualified_name"] == "app.close_order(integer)"
    assert function["signature_text"] == "close_order(integer)"


def test_an_edited_file_is_read_again(tmp_path):
    path = tmp_path / "a.sql"
    chunker = EnhancedChunker()
    path.write_text("CREATE TABLE a ();\nSELECT 1;\n")
    chunker.chunk_file(path, "postgres")
    path.write_text("SELECT 0;\nCREATE TABLE a (id int);\nSELECT 1;\n")
    assert [
        (chunk.start_line, chunk.content)
        for chunk in chunker.chunk_file_incremental(path, "postgres")
    ] == [(1, "SELECT 0"), (2, "CREATE TABLE a (id int)"), (3, "SELECT 1")]
    # Chunks kept from reading the same file as generic SQL are not reused.
    chunker.chunk_file(path, "sql")
    assert chunker.chunk_file_incremental(path, "postgres") == chunk_file(
        path, "postgres"
    )


def test_an_edited_function_is_a_modification():
    old = "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1'; SELECT 1;"
    chunks = chunk_text(old, "postgres", "a.sql")
    diff = DefaultIncrementalProcessor().compute_diff(
        chunks, old.replace("'SELECT 1'", "'SELECT 2'"), "postgres"
    )
    ((before, after),) = diff.modified_chunks
    assert before.qualified_route == after.qualified_route
    assert before.qualified_route == ["create_function_statement:f()"]


def test_a_part_of_a_tree_is_refused():
    source = b"SELECT 1; SELECT 2;"
    part = get_parser("postgres").parse(source).root_node.children[0]
    with pytest.raises(ValueError, match="pass the root node"):
        TreeSitterTokenAwareChunker().chunk(part, source, "a.sql", "postgres")


# The second is one U+FFFD, which is as long as the three bytes that it replaces.
@pytest.mark.parametrize("bad", [b"\xe9", b"\xf0\x9f\x92"])
def test_token_limit_keeps_offsets(tmp_path, bad):
    path = tmp_path / "a.sql"
    valid = b"SELECT 'a', 'b', 'c', 'd', '\xc3\xa9', 'f', 'g'"
    invalid = valid.replace(b"\xc3\xa9", bad)
    source = valid + b";\n" + invalid + b";\n" + valid
    path.write_bytes(source)
    chunks = chunk_file_with_token_limit(path, "postgres", 5)
    for chunk in chunks:
        raw = source[chunk.byte_start : chunk.byte_end]
        assert chunk.content == raw.decode("utf-8", "replace")
    whole = [chunk for chunk in chunks if chunk.node_type == "statement"]
    assert [chunk.start_line for chunk in whole] == [2]
    assert whole[0].metadata["token_limit_exceeded"] is True
    assert {chunk.start_line for chunk in chunks} == {1, 2, 3}


def test_command_line(tmp_path, monkeypatch):
    # The settings in this repository's own .chunkerrc would hide chunks.
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "shop.sql"
    path.write_text(SHOP, newline="")

    def run(*arguments, stdin=None):
        options = ["--lang", "postgres", "--output-format", "jsonl"]
        result = CliRunner().invoke(app, ["chunk", *arguments, *options], input=stdin)
        assert result.exit_code == 0
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        return [(row["node_type"], row["start_line"], row["content"]) for row in rows]

    expected = [
        (chunk.node_type, chunk.start_line, chunk.content)
        for chunk in chunk_file(path, "postgres")
    ]
    assert run(str(path)) == expected
    assert run("--stdin", stdin=SHOP) == expected


def test_sql_files_without_a_named_language_are_read_as_before(tmp_path):
    path = tmp_path / "shop.sql"
    path.write_text(SHOP, newline="")
    generic = chunk_text(SHOP, "sql", "shop.sql")
    # Recorded before `postgres` had chunks.
    assert [
        (chunk.node_type, chunk.byte_start, chunk.byte_end, chunk.chunk_id[:8])
        for chunk in generic
    ] == GENERIC
    assert {row["language"] for row in process_file(path, None)} == {"sql"}
    assert [row["content"] for row in process_file(path, None)] == [
        chunk.content for chunk in generic
    ]
    assert VFSChunker(LocalFileSystem(tmp_path)).chunk_file("shop.sql") == generic


def test_many_statements_and_hostile_input(tmp_path):
    # Repeated scans of the file would take minutes here.
    count = 20_000
    assert len(_routes("SELECT 1;" * count)) == count
    assert len(_routes("DO $$ x $$;\r" * count)) == count
    tables = "CREATE TABLE t () " * count
    assert len(_routes(tables)) == count
    assert len(_routes("CREATE SCHEMA s " + tables)) == count
    assert len(_routes("INSERT INTO t VALUES " + "(1)," * count + "(1)")) == 1
    for text in (";" * count, "a )" * count, "SELECT " + "(" * count, "'" * 9_999):
        _routes(text)
    # The grammar alone is quadratic here, so no entry point may parse raw text.
    path = tmp_path / "a.sql"
    path.write_text("/* " * 10 * count)
    assert EnhancedChunker().chunk_file(path, "postgres") == []
    assert list(chunk_file_streaming(path, "postgres")) == []
    assert VFSChunker(LocalFileSystem(tmp_path)).chunk_file("a.sql", "postgres") == []
