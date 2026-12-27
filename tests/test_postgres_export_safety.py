import io
import re

import pytest

from chunker.export import PostgreSQLExporter
from chunker.export import postgres_spec_exporter as exporter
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
]


def _script(value: str, *, streaming: bool = False) -> str:
    chunk = CodeChunk(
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
    )
    relationship = ChunkRelationship(
        value,
        value,
        RelationshipType.CALLS,
        {value: value},
    )
    output = io.StringIO()
    if streaming:
        PostgreSQLExporter().export_streaming(
            iter([chunk]),
            iter([relationship]),
            output,
        )
    else:
        metadata = ExportMetadata(
            fmt=ExportFormat.POSTGRESQL,
            version=value,
            created_at=value,
            source_files=[value],
            chunk_count=1,
            relationship_count=1,
            options={value: value},
        )
        PostgreSQLExporter().export([chunk], [relationship], output, metadata)
    return re.sub(r"(?m)^-- Generated: .*$", "", output.getvalue())


def _without_literals(sql: str) -> str:
    """Remove every string literal, as PostgreSQL reads one by default."""
    return re.sub(r"'(?:[^']|'')*'", "?", sql)


@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("value", HOSTILE_VALUES)
def test_script_keeps_hostile_text_inside_literals(value, streaming):
    script = _script(value, streaming=streaming)

    assert "\0" not in script
    assert _without_literals(script) == _without_literals(
        _script("plain", streaming=streaming),
    )


@pytest.mark.parametrize("streaming", [False, True])
def test_script_sets_how_literals_are_read_before_the_first_one(streaming):
    script = _script("plain", streaming=streaming)

    before_begin = script[: script.index("BEGIN;")]
    assert "SET client_encoding = 'UTF8';" in before_begin
    assert "SET standard_conforming_strings = on;" in before_begin


def test_script_writes_null_for_missing_parents():
    chunk = CodeChunk("python", "a.py", "module", 1, 1, 0, 1, "", "x", chunk_id="id")
    output = io.StringIO()

    PostgreSQLExporter().export([chunk], [], output)

    assert (
        "('id', 'python', 'a.py', 'module', 1, 1, 0, 1, NULL, 'x', NULL, "
        "'[]'::jsonb, '[]'::jsonb)"
    ) in output.getvalue()


def test_spec_exporter_literal_has_no_nul_character():
    assert exporter._sql_literal("a\0'b") == "'a''b'"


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
