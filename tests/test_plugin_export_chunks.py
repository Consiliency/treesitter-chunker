"""Export traversal contracts for the real JavaScript and TypeScript plugins."""

import pytest

from chunker import PluginConfig
from chunker.languages.javascript import JavaScriptPlugin
from chunker.languages.typescript import TypeScriptPlugin
from chunker.types import compute_node_id


@pytest.fixture(
    params=[
        pytest.param((JavaScriptPlugin, "js"), id="javascript"),
        pytest.param((TypeScriptPlugin, "ts"), id="typescript"),
    ],
)
def plugin_file(request, tmp_path):
    plugin_class, extension = request.param
    return plugin_class, tmp_path / f"example.{extension}"


@pytest.mark.parametrize(
    ("prefix", "node_type", "declaration", "suffix", "nested_chunks"),
    [
        ("export ", "function_declaration", "function f() {}", "", []),
        (
            "export default ",
            "class_declaration",
            "class C { m() {} }",
            "",
            [("method_definition", "m() {}", "class_declaration")],
        ),
        ("export default ", "arrow_function", "() => 42", ";", []),
    ],
)
def test_exported_declaration_is_emitted_once(
    plugin_file, prefix, node_type, declaration, suffix, nested_chunks
):
    plugin_class, path = plugin_file
    plugin = plugin_class()
    header = "// café\n"
    path.write_text(f"{header}{prefix}{declaration}{suffix}\n", encoding="utf-8")

    chunks = plugin.chunk_file(path)

    assert [(c.node_type, c.content, c.parent_context) for c in chunks] == [
        (node_type, declaration, ""),
        *nested_chunks,
    ]
    chunk = chunks[0]
    byte_start = len((header + prefix).encode())
    assert (chunk.byte_start, chunk.byte_end) == (
        byte_start,
        byte_start + len(declaration.encode()),
    )
    assert (chunk.start_line, chunk.end_line) == (2, 2)
    assert chunk.chunk_id == compute_node_id(
        str(path), plugin.language_name, [], byte_start, declaration
    )


def test_exported_interface_keeps_enclosing_namespace_context(tmp_path):
    path = tmp_path / "example.ts"
    path.write_text(
        "namespace N { export interface Nested { id: number } }\n"
        "export interface Top { id: number }\n",
        encoding="utf-8",
    )

    chunks = TypeScriptPlugin().chunk_file(path)

    assert [(c.node_type, c.parent_context) for c in chunks] == [
        ("internal_module", ""),
        ("interface_declaration", "namespace N"),
        ("interface_declaration", ""),
    ]
    assert len({c.chunk_id for c in chunks}) == len(chunks)


def test_exported_const_keeps_wrapper_declarator_and_arrow(plugin_file):
    plugin_class, path = plugin_file
    path.write_text(
        "export const f = () => 42;\nfunction local() {}\n", encoding="utf-8"
    )

    chunks = plugin_class().chunk_file(path)

    assert [(c.node_type, c.content, c.parent_context) for c in chunks] == [
        ("export_statement", "export const f = () => 42;", ""),
        ("variable_declarator", "f = () => 42", "export_statement"),
        ("arrow_function", "() => 42", "variable_declarator"),
        ("function_declaration", "function local() {}", ""),
    ]
    assert len({c.chunk_id for c in chunks}) == len(chunks)


@pytest.mark.parametrize(
    ("config", "expected_node_type", "expected_content"),
    [
        (
            PluginConfig(min_chunk_size=2),
            "function_declaration",
            "function outer() {\n    function inner() {}\n}",
        ),
        (PluginConfig(max_chunk_size=1), "function_declaration", "function inner() {}"),
        (
            PluginConfig(chunk_types={"function_declaration"}, min_chunk_size=2),
            "function_declaration",
            "function outer() {\n    function inner() {}\n}",
        ),
        (
            PluginConfig(chunk_types={"export_statement"}),
            "export_statement",
            "export function outer() {\n    function inner() {}\n}",
        ),
    ],
)
def test_export_selection_respects_filters_and_custom_types(
    plugin_file, config, expected_node_type, expected_content
):
    plugin_class, path = plugin_file
    path.write_text(
        "export function outer() {\n    function inner() {}\n}\n",
        encoding="utf-8",
    )

    chunks = plugin_class(config).chunk_file(path)

    assert [(c.node_type, c.content, c.parent_context) for c in chunks] == [
        (expected_node_type, expected_content, ""),
    ]
