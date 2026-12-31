"""Boundary IR parses each file once, and all its parts come from that."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from chunker import core
from chunker.boundary import adapter, extract_boundary_ir

SOURCES = {
    "a.py": b"import os\n\ndef f():\n    return g()\n",
    "b.ts": b"export function g() { return f(); }\r\n",
    "bad.py": b"def h(:\n    pass\n",
    "bytes.go": b"package p\n// \xff\nfunc F() { G() }\n",
    "c.rb": b"class K\n  def run\n  end\nend\n",
    "deep.js": b"function d() { return " + b"(" * 1200 + b"1" + b")" * 1200 + b"; }\n",
    "docs.md": b"# Title\n",
    "lone_cr.py": b"def r():\r    pass\r",
}


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    for name, source in SOURCES.items():
        (root / name).write_bytes(source)
    return root


def _options(tmp_path: Path, incremental: bool) -> dict[str, Any]:
    return {"incremental": incremental, "cache_dir": tmp_path / "cache"}


@pytest.mark.parametrize("incremental", [False, True])
def test_each_file_is_parsed_once(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    parsed: list[tuple[str, bytes]] = []
    original = core.parse_chunk_source

    def count(parser: Any, source: bytes, language: str) -> Any:
        parsed.append((language, bytes(source)))
        return original(parser, source, language)

    monkeypatch.setattr(core, "parse_chunk_source", count)
    monkeypatch.setattr(adapter, "parse_chunk_source", count)
    ir = extract_boundary_ir(project, **_options(tmp_path, incremental))
    assert {file["path"] for file in ir["files"]} == set(SOURCES)
    assert sorted(language for language, _ in parsed) == sorted(
        file["language"] for file in ir["files"]
    )
    if incremental:
        parsed.clear()
        assert extract_boundary_ir(project, **_options(tmp_path, True)) == ir
        assert parsed == []


@pytest.mark.parametrize("incremental", [False, True])
def test_a_file_that_changes_during_the_run_has_one_state(
    project: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    expected = extract_boundary_ir(project)
    # With a cache, the first read is for the key.
    reads = dict.fromkeys(SOURCES, 1 if incremental else 0)
    original = Path.read_bytes

    def read_then_change(path: Path) -> bytes:
        content = original(path)
        if path.parent == project and path.name in SOURCES:
            if reads[path.name] == 0:
                path.write_bytes(b"another text\n")
            reads[path.name] -= 1
        return content

    monkeypatch.setattr(Path, "read_bytes", read_then_change)
    ir = extract_boundary_ir(project, **_options(tmp_path, incremental))
    for part in ("files", "nodes", "edges", "diagnostics"):
        assert ir[part] == expected[part]
