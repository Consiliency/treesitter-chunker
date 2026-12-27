import io
import re
import tempfile
from pathlib import Path

import pytest

from chunker._internal.postgres_literal import postgres_json, postgres_literal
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
