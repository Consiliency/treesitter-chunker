"""The warning of Boundary IR for files with syntax errors (Consiliency/treesitter-chunker#1049)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from chunker.boundary import dumps_boundary_ir, extract_boundary_ir

SAMPLES = Path(__file__).parent / "fixtures" / "language_smoke" / "samples"


def _warnings(ir: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in ir["diagnostics"] if d["code"] == "boundary.syntax_error"]


@pytest.mark.parametrize(
    ("name", "source", "place"),
    [
        ("a.py", "def f():\n    pass\n\ndef (:\n", "def (:"),
        ("a.js", "function f() { return 1; }\nlet = = 2;\n", "="),
        # Something is missing here, so the place is empty.
        ("a.js", "function f() { return (1; }\n", ""),
        ("a.ts", "function f(): void {}\nconst = ;\n", "const ="),
        ("a.go", "package a\n\nfunc f() {}\n\nfunc ) {}\n", "func )"),
        ("a.c", "int f(void) { return 1; }\nint g( { }\n", "int g( { }"),
    ],
)
def test_a_file_with_a_syntax_error_has_one_warning(
    tmp_path: Path, name: str, source: str, place: str
) -> None:
    (tmp_path / name).write_text(source, encoding="utf-8")

    ir = extract_boundary_ir(tmp_path, fail_fast=True)

    (warning,) = _warnings(ir)
    location = warning["location"]
    assert source[location["byte_start"] : location["byte_end"]] == place
    line = source[: location["byte_start"]].count("\n") + 1
    assert (location["start_line"], location["end_line"]) == (line, line)
    assert (warning["severity"], warning["path"]) == ("warning", name)
    (file,) = ir["files"]
    assert file["status"] == "parsed"
    assert file["diagnostics"] == [warning["id"]]
    assert ir["metrics"]["parse_failures"] == 0
    assert ir["nodes"]


@pytest.mark.parametrize("name", ["a.py", "a.js"])
@pytest.mark.parametrize("line_end", [b"\n", b"\r", b"\r\n"])
def test_the_location_fits_the_nodes(
    tmp_path: Path, name: str, line_end: bytes
) -> None:
    lines = {
        "a.py": [b"# \xff", b"def f():", b"    pass", b"", b"def (:", b""],
        "a.js": [b"// \xff", b"function f() {", b"}", b"", b"let = = 2;", b""],
    }[name]
    source = line_end.join(lines)
    (tmp_path / name).write_bytes(source)

    ir = extract_boundary_ir(tmp_path)

    (warning,) = _warnings(ir)
    (node,) = ir["nodes"]
    assert (node["span"]["start_line"], node["span"]["end_line"]) == (2, 3)
    assert warning["location"]["start_line"] == 5
    between = warning["location"]["byte_start"] - node["span"]["byte_start"]
    rest = source[source.index(lines[1]) + between :]
    assert rest.startswith((b"def (:", b"= 2;"))


def test_the_cached_result_is_the_same(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "bad.py").write_text("def f():\n    pass\n\ndef (:\n", encoding="utf-8")
    (root / "good.py").write_text("def g():\n    pass\n", encoding="utf-8")
    cold = extract_boundary_ir(root)
    assert [d["path"] for d in _warnings(cold)] == ["bad.py"]

    for _ in range(2):
        cached = extract_boundary_ir(
            root, incremental=True, cache_dir=tmp_path / "cache"
        )
        assert dumps_boundary_ir(cached) == dumps_boundary_ir(cold)

    (root / "bad.py").write_text("def f():\n    pass\n", encoding="utf-8")
    fixed = extract_boundary_ir(root, incremental=True, cache_dir=tmp_path / "cache")
    assert _warnings(fixed) == []


@pytest.mark.parametrize(
    ("name", "source", "options", "codes"),
    [
        ("a.baml", "class {", {}, ["boundary.graph_error", "boundary.parse_error"]),
        (
            "a.sql",
            "SELEC 1;",
            {"sql_dialect": "postgres"},
            ["boundary.sql_unread"],
        ),
    ],
)
def test_other_reports_have_no_second_warning(
    tmp_path: Path, name: str, source: str, options: dict[str, Any], codes: list[str]
) -> None:
    (tmp_path / name).write_text(source, encoding="utf-8")
    ir = extract_boundary_ir(tmp_path, **options)
    assert [d["code"] for d in ir["diagnostics"]] == codes


def test_the_samples_of_all_languages_have_no_warning() -> None:
    ir = extract_boundary_ir(SAMPLES, sql_dialect="generic")
    assert len(ir["files"]) > 20
    assert {d["path"] for d in _warnings(ir)} <= {"sample.postgres.sql"}
