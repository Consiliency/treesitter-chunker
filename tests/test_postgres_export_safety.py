import io
import json
import re
import tempfile
from pathlib import Path

import pytest

from chunker._internal.postgres_literal import (
    postgres_copy_text,
    postgres_json,
    postgres_literal,
)
from chunker.export import PostgreSQLExporter
from chunker.export import postgres_spec_exporter as exporter
from chunker.export.postgres_exporter import PostgresExporter
from chunker.interfaces.export import (
    ChunkRelationship,
    ExportFormat,
    ExportMetadata,
    RelationshipType,
)
from chunker.types import CodeChunk

HOSTILE_VALUES = [
    "x'); DROP TABLE chunks; --",
    "x''); DROP TABLE chunks; --",
    "x\0'); DROP TABLE chunks; --",
    "x\\'); DROP TABLE chunks; --",
    "x\n'); DROP TABLE chunks;\n\\! echo run\n--",
    "x' || current_user || '",
    "caf\u00e9 \u8868\U0001f600'); DROP TABLE chunks; --",
]


def _chunk(value: str) -> CodeChunk:
    return CodeChunk(
        language=value,
        file_path=value,
        node_type=value,
        start_line=1,
        end_line=2,
        byte_start=0,
        byte_end=9,
        parent_context=value,
        content=value,
        chunk_id=value,
        parent_chunk_id=value,
        references=[value],
        dependencies=[value],
        metadata={value: value},
    )


def _structured_script(value: str) -> str:
    output = io.StringIO()
    metadata = ExportMetadata(
        fmt=ExportFormat.POSTGRESQL,
        version=value,
        created_at=value,
        source_files=[value],
        chunk_count=1,
        relationship_count=1,
        options={value: value},
    )
    relationship = ChunkRelationship(
        value, value, RelationshipType.CALLS, {value: value}
    )
    PostgreSQLExporter().export([_chunk(value)], [relationship], output, metadata)
    return output.getvalue()


def _streamed_script(value: str) -> str:
    output = io.StringIO()
    relationship = ChunkRelationship(
        value, value, RelationshipType.CALLS, {value: value}
    )
    PostgreSQLExporter().export_streaming(
        iter([_chunk(value)]), iter([relationship]), output
    )
    return output.getvalue()


def _direct_script(value: str) -> str:
    direct = PostgresExporter()
    chunk = _chunk(value)
    direct.add_chunks([chunk])
    direct.add_relationship(chunk, chunk, value, {value: value})
    return "\n".join(direct.get_insert_statements())


def _spec_script(value: str) -> str:
    row = dict.fromkeys(("id", "file", "lang", "symbol", "kind"), value)
    with (
        tempfile.TemporaryDirectory() as folder,
        pytest.MonkeyPatch.context() as patch,
    ):
        patch.setattr(exporter, "_collect_chunks", lambda _: [])
        patch.setattr(
            exporter,
            "_rows_for_nodes_edges_spans",
            lambda _: (
                [{**row, "attrs": {value: value}}],
                [{"src": value, "dst": value, "type": value}],
                [[value, value, 0, 1]],
            ),
        )
        exporter.export(folder)
        return (Path(folder) / "chunker_export.sql").read_text(encoding="utf-8")


def _without_values(script: str) -> str:
    """Remove the time stamp and every E'...' literal, as PostgreSQL reads one."""
    script = re.sub(r"(?m)^-- Generated: .*$", "", script)
    return re.sub(r"E'(?:[^'\\]|\\.|'')*'", "?", script)


@pytest.mark.parametrize(
    "write", [_structured_script, _streamed_script, _direct_script, _spec_script]
)
@pytest.mark.parametrize("value", HOSTILE_VALUES)
def test_script_keeps_hostile_text_inside_literals(value, write):
    script = write(value)

    assert script.isascii()
    assert "\0" not in script
    assert _without_values(script) == _without_values(write("plain"))


@pytest.mark.parametrize(
    ("value", "literal"),
    [
        (None, "NULL"),
        ("", "E''"),
        ("it's", "E'it''s'"),
        ("C:\\new\\'", r"E'C:\\new\\'''"),
        ("a\r\n\tb", r"E'a\r\n\tb'"),
        ('say "x"', r"E'say \"x\"'"),
        ("caf\u00e9 \U0001f600", r"E'caf\u00e9 \ud83d\ude00'"),
        ("a\0'b", "E'a''b'"),
    ],
)
def test_literal(value, literal):
    assert postgres_literal(value) == literal


def test_json_literal_keeps_the_escapes_of_the_json_text():
    assert postgres_json({"a": 'b"\n'}) == (r"""E'{\"a\": \"b\\\"\\n\"}'::jsonb""")


COPY_VALUES = [
    *HOSTILE_VALUES,
    "",
    "\\.",
    "a = 1\n\\.\nDROP TABLE chunks;\n",
    "a\r\n\\.\r\nb\r",
    "\\N",
    "\ta\tb\t",
    "a\\",
    "a\\\nb\\\tc\\\rd",
    r"\n \t \x41 \101",
    "".join(map(chr, range(1, 33))) + "0\x7f\x85\u2028\ufeff",
]


def _copy_cell(cell: str) -> str | None:
    """Undo the escapes of one cell, as PostgreSQL does."""
    if cell == r"\N":
        return None
    names = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v"}

    def undo(match: re.Match[str]) -> str:
        text = match[1]
        if text[0] == "x" and len(text) > 1:
            return chr(int(text[1:], 16))
        if text[0] in "01234567":
            return chr(int(text, 8))
        return names.get(text, text)

    return re.sub(r"(?s)\\(x[0-9A-Fa-f]{1,2}|[0-7]{1,3}|.)", undo, cell)


def _read_copy(data: bytes) -> list[list[str | None]]:
    lines = data.decode("utf-8").split("\n")
    assert lines.pop() == ""
    assert "\\." not in lines
    assert not re.search(r"[\0-\x08\x0b-\x1f]", "".join(lines))
    rows = [line.split("\t") for line in lines]
    for cell in (cell for row in rows for cell in row):
        # PostgreSQL would join the next cell or line to a cell with an open escape.
        assert (len(cell) - len(cell.rstrip("\\"))) % 2 == 0, cell
    return [[_copy_cell(cell) for cell in row] for row in rows]


@pytest.mark.parametrize("value", COPY_VALUES)
def test_copy_files_keep_every_value(value, tmp_path):
    direct = PostgresExporter()
    # The empty first and last lines show that no value can reach another row.
    empty = CodeChunk("", "", "", 1, 1, 0, 0, "", "", chunk_id="empty")
    direct.add_chunks([empty, _chunk(value), empty])

    direct.export(tmp_path / "x", format="copy")

    assert {path.name for path in tmp_path.iterdir()} == {
        "x_schema.sql",
        "x_import.sql",
        "x_chunks.copy",
    }
    data = (tmp_path / "x_chunks.copy").read_bytes()
    first, row, last = _read_copy(data)
    assert first == last == ["empty", "", "1", "1", "0", "0", "", None, None, "{}"]
    text = value.replace("\0", "")
    # A chunk without an ID gets one, and an empty type or language is NULL.
    chunk_id = direct._get_chunk_id(_chunk(value)).replace("\0", "")
    assert row[:9] == [
        *(chunk_id, text, "1", "2", "0", "9", text),
        *(text or None, text or None),
    ]
    assert row[9] is not None
    assert json.loads(row[9]) == {value: value}

    command, rows = direct.get_copy_data()
    assert (tmp_path / "x_import.sql").read_bytes() == command.encode() + b"\n"
    assert data == "".join("\t".join(cells) + "\n" for cells in rows).encode()


def test_copy_command_names_the_format_and_the_encoding():
    command, rows = PostgresExporter().get_copy_data()

    # Without the encoding, the server reads the data in the client encoding.
    assert command.endswith(" FROM STDIN WITH (FORMAT text, ENCODING 'UTF8');")
    assert rows == []


@pytest.mark.parametrize(
    ("value", "cell"),
    [
        (None, r"\N"),
        ("", ""),
        (12, "12"),
        ("\\N", r"\\N"),
        ("\\.", r"\\."),
        ("a\r\n\tb\0c", r"a\r\n\tbc"),
        ("\x1a1", r"\x1a1"),
        ("\x01a", r"\x01a"),
        ("a\\", r"a\\"),
        ('it\'s "\u00e9"', 'it\'s "\u00e9"'),
    ],
)
def test_copy_text(value, cell):
    assert postgres_copy_text(value) == cell


def test_copy_data_keeps_missing_bytes_and_lone_surrogates(tmp_path):
    chunk = _chunk("a")
    chunk.byte_start = chunk.byte_end = None  # type: ignore[assignment]
    chunk.content = "a\ud800\nb"
    direct = PostgresExporter()
    direct.add_chunks([chunk])

    direct.export(tmp_path / "x", format="copy")

    data = (tmp_path / "x_chunks.copy").read_bytes()
    # The server refuses the bytes of a lone surrogate. It does not load other text.
    assert data.startswith(b"a\ta\t1\t2\t\\N\t\\N\ta\xed\xa0\x80\\nb\ta\ta\t")


def test_index_on_an_expression_has_its_own_parentheses():
    statements = "\n".join(PostgresExporter.get_index_statements())

    # PostgreSQL rejects ON chunks((...)::INTEGER).
    assert "ON chunks(((metadata->>'cyclomatic_complexity')::INTEGER)) " in statements


def test_script_writes_null_for_missing_parents():
    chunk = CodeChunk("python", "a.py", "module", 1, 1, 0, 1, "", "x", chunk_id="id")
    output = io.StringIO()

    PostgreSQLExporter().export([chunk], [], output)

    assert (
        "(E'id', E'python', E'a.py', E'module', 1, 1, 0, 1, NULL, E'x', NULL, "
        "E'[]'::jsonb, E'[]'::jsonb)"
    ) in output.getvalue()


def test_sql_file_escapes_every_interpolated_string(tmp_path, monkeypatch):
    injection = "value'; DROP TABLE nodes; --"
    monkeypatch.setattr(exporter, "_collect_chunks", lambda _: [object()])
    monkeypatch.setattr(
        exporter,
        "_rows_for_nodes_edges_spans",
        lambda _: (
            [
                {
                    "id": injection,
                    "file": injection,
                    "lang": injection,
                    "symbol": injection,
                    "kind": injection,
                    "attrs": {"value": injection},
                },
            ],
            [{"src": injection, "dst": injection, "type": injection, "weight": 1}],
            [[injection, injection, 0, 1]],
        ),
    )

    exporter.export(str(tmp_path))

    sql = (tmp_path / "chunker_export.sql").read_text(encoding="utf-8")
    assert "value''; DROP TABLE nodes; --" in sql


def test_direct_export_rejects_unapproved_dsn_host(tmp_path):
    with pytest.raises(ValueError, match="not approved"):
        exporter.export(
            str(tmp_path),
            {"dsn": "postgresql://user:password@unapproved.example/database"},
        )
