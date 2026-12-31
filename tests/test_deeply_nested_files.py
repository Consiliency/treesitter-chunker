"""Files with deeply nested code are read in full, or have a warning."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from chunker import chunk_file, chunk_text, core
from chunker.boundary import dumps_boundary_ir, extract_boundary_ir
from chunker.metadata.languages.javascript import JavaScriptMetadataExtractor
from chunker.streaming import chunk_file_streaming

if TYPE_CHECKING:
    from pathlib import Path

DEPTH = sys.getrecursionlimit() + 200
SUM = " + ".join(["'a'"] * DEPTH)
OPEN, CLOSE = "(" * DEPTH, ")" * DEPTH

DEEP = {
    "sum.py": ("python", f"def first():\n    return {SUM}\n\ndef last():\n    g()\n"),
    "sum.js": (
        "javascript",
        f"function first() {{ return {SUM} + g(); }}\nfunction last() {{}}\n",
    ),
    "chain.ts": (
        "typescript",
        f"function first() {{ g(){'.then()' * DEPTH}; }}\nfunction last() {{}}\n",
    ),
    "callee.c": (
        "c",
        f"int first() {{ return {OPEN}g{CLOSE}(1); }}\nint last() {{ return 1; }}\n",
    ),
    "callee.go": (
        "go",
        f"package p\nfunc first() {{ {OPEN}g{CLOSE}() }}\nfunc last() {{}}\n",
    ),
    "value.rs": (
        "rust",
        f"fn first() -> i32 {{ {OPEN}g(){CLOSE} }}\nfn last() {{}}\n",
    ),
}


@pytest.fixture(params=DEEP)
def deep_file(request, tmp_path: Path) -> tuple[Path, str]:
    language, source = DEEP[request.param]
    path = tmp_path / request.param
    path.write_text(source, encoding="utf-8", newline="\n")
    return path, language


@pytest.mark.filterwarnings("error")
def test_a_deep_file_is_read_in_full(deep_file: tuple[Path, str]) -> None:
    path, language = deep_file
    chunks = chunk_file(path, language)
    names = [chunk.qualified_route[-1].split(":")[-1] for chunk in chunks]
    assert [name for name in names if name in {"first", "last"}] == ["first", "last"]
    assert all("fallback_reason" not in chunk.metadata for chunk in chunks)
    calls = [call for chunk in chunks for call in chunk.metadata.get("calls", ())]
    assert "g" in {call["name"] if isinstance(call, dict) else call for call in calls}


@pytest.mark.filterwarnings("error")
def test_streaming_reads_a_deep_file_in_full(deep_file: tuple[Path, str]) -> None:
    path, language = deep_file
    spans = [
        path.read_bytes()[chunk.byte_start : chunk.byte_end]
        for chunk in chunk_file_streaming(path, language)
    ]
    assert any(b"first" in span for span in spans)
    assert any(b"last" in span and b"first" not in span for span in spans)


@pytest.mark.filterwarnings("error")
def test_boundary_ir_has_the_symbols_of_a_deep_file(
    deep_file: tuple[Path, str],
) -> None:
    ir = extract_boundary_ir(deep_file[0])
    assert ir["diagnostics"] == []
    symbols = {str(node["symbol"]).split(".")[-1] for node in ir["nodes"]}
    assert {"first", "last"} <= symbols


@pytest.mark.filterwarnings("error")
def test_calls_after_a_deep_callee_with_types_are_found(tmp_path: Path) -> None:
    # The grammar reads each ``< T >`` before a line end as two comparisons.
    source = "a" + " < T >\n[0]!" * DEPTH + "(1);\nother();\nfunction f() { g(); }\n"
    (tmp_path / "types.ts").write_text(source, encoding="utf-8", newline="\n")
    ir = extract_boundary_ir(tmp_path)
    assert ir["diagnostics"] == []
    symbols = {node["id"]: node["symbol"] for node in ir["nodes"]}
    calls = {
        (symbols[edge["source"]], edge["reference"])
        for edge in ir["edges"]
        if edge["type"] == "calls"
    }
    assert {("<module>", "other"), ("f", "g")} <= calls


@pytest.mark.filterwarnings("error")
def test_the_name_of_a_deep_cpp_member_is_found() -> None:
    chunks = chunk_text(f"struct S {{ int {'*' * DEPTH}p; }};\n", "cpp")
    assert "field_declaration:p" in {chunk.qualified_route[-1] for chunk in chunks}


@pytest.mark.filterwarnings("error")
def test_a_function_after_many_template_heads_is_found(tmp_path: Path) -> None:
    path = tmp_path / "heads.cpp"
    path.write_text(f"{'template<class T> ' * DEPTH}void f() {{}}\nint last() {{}}\n")
    chunks = chunk_file(path, "cpp", extract_metadata=False)
    assert chunks[0].qualified_route == ["template_declaration:anon@f"]
    assert chunks[-1].qualified_route == ["function_definition:last"]
    streamed = list(chunk_file_streaming(path, "cpp"))
    assert [chunk.qualified_route for chunk in streamed] == [
        chunk.qualified_route for chunk in chunks
    ]


@pytest.mark.filterwarnings("error")
def test_a_comment_belongs_to_the_function_after_deep_julia_code() -> None:
    first = f"function first()\n  {OPEN}1{CLOSE}\nend"
    last = "# Doc.\nfunction last()\nend"
    chunks = chunk_text(f"{first}\n{last}\n", "julia")
    assert [chunk.content for chunk in chunks] == [first, last]


@pytest.mark.parametrize("incremental", [False, True])
def test_calls_outside_functions_are_not_lost_without_a_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "a.js").write_text("f();\nfunction g() { h(); }\n", encoding="utf-8")
    original = JavaScriptMetadataExtractor.extract_calls

    def too_deep(self, node, source):
        if node.type == "program":
            raise RecursionError
        return original(self, node, source)

    monkeypatch.setattr(JavaScriptMetadataExtractor, "extract_calls", too_deep)
    options = {"incremental": incremental, "cache_dir": tmp_path / "cache"}
    for _ in range(2):
        ir = extract_boundary_ir(root, **options)
        assert {edge["reference"] for edge in ir["edges"]} == {"h"}
        (diagnostic,) = ir["diagnostics"]
        assert diagnostic["code"] == "boundary.graph_error"
        assert diagnostic["message"] == (
            "The code of a.js is nested too deeply to read its calls outside functions"
        )
    with pytest.raises(RecursionError):
        extract_boundary_ir(root, fail_fast=True)


@pytest.mark.filterwarnings(
    "ignore::chunker.fallback.base.FallbackWarning",
)
def test_a_file_that_is_nested_too_deeply_has_a_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = "def first():\r\n    pass\r\n"
    (tmp_path / "deep.py").write_text(source, encoding="utf-8", newline="")
    project = tmp_path / "project"
    project.mkdir()
    (project / "deep.py").write_text(source, encoding="utf-8", newline="")

    def too_deep(*_args, **_kwargs):
        raise RecursionError

    monkeypatch.setattr(core, "_walk", too_deep)
    chunks = chunk_file(tmp_path / "deep.py", "python")
    assert {chunk.metadata["fallback_reason"] for chunk in chunks} == {
        "nested_too_deep"
    }
    options = {"cache_dir": tmp_path / "cache", "incremental": True}
    for ir in (
        extract_boundary_ir(tmp_path / "deep.py"),
        extract_boundary_ir(project),
        extract_boundary_ir(project, **options),
        extract_boundary_ir(project, **options),
    ):
        dumps_boundary_ir(ir)
        (file,) = ir["files"]
        (diagnostic,) = ir["diagnostics"]
        assert file["status"] == "parsed"
        assert file["diagnostics"] == [diagnostic["id"]]
        assert diagnostic["code"] == "boundary.code_unread"
        assert diagnostic["severity"] == "warning"
        assert diagnostic["details"] == {"reason": "nested_too_deep"}
        assert diagnostic["location"] == {
            "byte_end": len(source),
            "byte_start": 0,
            "end_line": 2,
            "start_line": 1,
        }
