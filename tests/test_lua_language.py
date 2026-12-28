"""Regression coverage for Lua extraction with the locked grammar."""

from dataclasses import asdict
from pathlib import Path

import pytest

from chunker.boundary import extract_boundary_ir
from chunker.core import chunk_file, chunk_text
from chunker.languages import LanguageConfig, language_config_registry
from chunker.parser import get_parser
from chunker.streaming import chunk_file_streaming


@pytest.mark.parametrize(
    ("source", "name_node_type", "name", "end_byte"),
    [
        ("function f() end", "identifier", "f", 16),
        ("local function g() end", "identifier", "g", 22),
        ("function M.f(x) return x end", "dot_index_expression", "M.f", 28),
        ("function M:m() end", "method_index_expression", "M:m", 18),
        ("function a.b.c() end", "dot_index_expression", "a.b.c", 20),
    ],
)
def test_lua_function_declarations(tmp_path, source, name_node_type, name, end_byte):
    raw = (source + "\n").encode()
    path = tmp_path / "sample.lua"
    path.write_bytes(raw)
    root = get_parser("lua").parse(raw).root_node
    assert not root.has_error
    (declaration,) = root.named_children
    assert declaration.type == "function_declaration"
    assert declaration.child_by_field_name("name").type == name_node_type

    (regular,) = chunk_file(path, "lua", include_retrieval_metadata=True)
    (streamed,) = chunk_file_streaming(path, "lua", include_retrieval_metadata=True)
    (fresh,) = chunk_text(
        raw.decode(), "lua", str(path), include_retrieval_metadata=True
    )
    assert asdict(regular) == asdict(streamed) == asdict(fresh)
    assert regular.node_type == "function_declaration"
    assert (
        regular.content == source == raw[regular.byte_start : regular.byte_end].decode()
    )
    assert (
        regular.start_line,
        regular.end_line,
        regular.byte_start,
        regular.byte_end,
    ) == (
        1,
        1,
        0,
        end_byte,
    )
    assert regular.qualified_route == [f"function_declaration:{name}"]
    assert regular.metadata["symbol"] == regular.metadata["qualified_name"] == name
    assert regular.symbol_id

    (node,) = extract_boundary_ir(path, "lua")["nodes"]
    assert node["kind"] == "function"
    assert node["symbol"] == node["qualified_name"] == name
    assert node["span"] == {
        "start_line": 1,
        "end_line": 1,
        "byte_start": 0,
        "byte_end": end_byte,
    }


@pytest.mark.parametrize(
    ("source", "start_byte", "end_byte"),
    [
        ("local f = function() end\n", 10, 24),
        ("M.f = function() end\n", 6, 20),
        ("local M = {f = function() end}\n", 15, 29),
    ],
)
def test_lua_function_expressions_keep_their_span(
    tmp_path, source, start_byte, end_byte
):
    path = tmp_path / "sample.lua"
    path.write_bytes(source.encode())
    (regular,) = chunk_file(path, "lua")
    (streamed,) = chunk_file_streaming(path, "lua")
    assert asdict(regular) == asdict(streamed)
    assert regular.qualified_route == ["function_definition:anon@1"]
    assert (regular.start_line, regular.end_line) == (1, 1)
    assert (regular.byte_start, regular.byte_end) == (start_byte, end_byte)
    assert regular.content == "function() end"


def test_lua_nested_function_declaration_preserves_expression_identity(
    tmp_path, monkeypatch
):
    monkeypatch.chdir(tmp_path)
    path = Path("sample.lua")
    source = (
        "function outer()\n"
        "  local function inner() end\n"
        "  local f = function() end\n"
        "end\n"
    )
    path.write_bytes(source.encode())
    regular = chunk_file(path, "lua", include_retrieval_metadata=True)
    streamed = list(chunk_file_streaming(path, "lua", include_retrieval_metadata=True))
    assert [asdict(c) for c in regular] == [asdict(c) for c in streamed]
    outer, inner, expression = regular
    assert inner.content == "local function inner() end"
    assert (inner.start_line, inner.end_line, inner.byte_start, inner.byte_end) == (
        2,
        2,
        19,
        45,
    )
    assert inner.metadata["qualified_name"] == "outer.inner"
    assert inner.parent_chunk_id == outer.node_id
    assert expression.content == "function() end"
    assert (expression.start_line, expression.end_line) == (3, 3)
    assert (expression.byte_start, expression.byte_end) == (58, 72)
    assert (
        expression.node_id
        == expression.chunk_id
        == "cb9912aa0cc421401a7a8ce674da8c5d521bc06b"
    )
    assert expression.definition_id == "b660d8b356ea0901551dd1112aa950bb3c56d650"
    assert expression.parent_chunk_id is None
    assert expression.metadata["symbol"] is None

    nodes = sorted(
        extract_boundary_ir(path, "lua")["nodes"], key=lambda n: n["span"]["byte_start"]
    )
    assert [node["symbol"] for node in nodes] == ["outer", "inner", None]
    assert nodes[1]["parent"] == nodes[0]["node_id"]
    assert nodes[2]["node_id"] == expression.node_id
    assert nodes[2]["id"] == expression.definition_id
    assert nodes[2]["parent"] is None


def test_lua_declaration_inside_table_function(tmp_path):
    source = b"local M = {f = function()\n  local function nested() end\nend}\n"
    path = tmp_path / "sample.lua"
    path.write_bytes(source)
    outer, nested = chunk_file(path, "lua")
    assert outer.content == "function()\n  local function nested() end\nend"
    assert nested.content == "local function nested() end"
    assert (nested.start_line, nested.end_line, nested.byte_start, nested.byte_end) == (
        2,
        2,
        28,
        55,
    )
    assert nested.parent_chunk_id == outer.node_id
    assert nested.qualified_route == [
        "function_definition:anon@1",
        "function_declaration:nested",
    ]


def test_lua_expression_keeps_its_expression_parent(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    path = Path("sample.lua")
    path.write_bytes(
        b"local make = function()\n"
        b"  function nested()\n"
        b"    return function() end\n"
        b"  end\n"
        b"end\n"
    )
    regular = chunk_file(path, "lua")
    streamed = list(chunk_file_streaming(path, "lua"))
    assert [asdict(c) for c in regular] == [asdict(c) for c in streamed]
    outer, declaration, inner = regular
    assert declaration.node_type == "function_declaration"
    assert declaration.parent_chunk_id == outer.node_id
    assert inner.content == "function() end"
    assert inner.node_id == "0248ec23017d359b1e78c30ddeea58881aeb82db"
    assert inner.definition_id == "364f62ffae787cd3791cf88b395a54d134d70335"
    assert (
        inner.parent_chunk_id
        == outer.node_id
        == "02cb71b645339cfffdf284e36b9d1ac3a663a392"
    )


def test_lua_custom_rules_keep_expression_parents(tmp_path, monkeypatch):
    class LuaAssignments(LanguageConfig):
        language_id = "lua"
        chunk_types = {"variable_declaration", "function_definition"}

    monkeypatch.setattr(
        language_config_registry, "_configs", language_config_registry._configs.copy()
    )
    language_config_registry.register(LuaAssignments())
    path = tmp_path / "sample.lua"
    path.write_bytes(b"local f = function() end\nfunction g() end\n")
    regular = chunk_file(path, "lua")
    streamed = list(chunk_file_streaming(path, "lua"))
    assert [asdict(c) for c in regular] == [asdict(c) for c in streamed]
    assignment, expression = regular
    assert assignment.content == "local f = function() end"
    assert expression.content == "function() end"
    assert expression.parent_chunk_id == assignment.node_id
    assert expression.qualified_route == [
        "variable_declaration:anon@1",
        "function_definition:anon@1",
    ]


def test_lua_calls_remain_in_function_content(tmp_path):
    source = b"function M:f() return g() + M.h() + M:m() end\nM:f()\n"
    path = tmp_path / "sample.lua"
    path.write_bytes(source)
    root = get_parser("lua").parse(source).root_node
    assert not root.has_error
    assert [node.type for node in root.named_children] == [
        "function_declaration",
        "function_call",
    ]
    (function,) = chunk_file(path, "lua")
    assert function.content == "function M:f() return g() + M.h() + M:m() end"
    assert (function.start_line, function.end_line) == (1, 1)
    ir = extract_boundary_ir(path, "lua")
    assert [node["symbol"] for node in ir["nodes"]] == ["M:f"]
    assert ir["edges"] == []
