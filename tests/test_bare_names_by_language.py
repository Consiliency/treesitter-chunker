"""A bare name means only a declaration of a related language (treesitter-chunker#1113)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from chunker.boundary import extract_boundary_ir
from chunker.symbol_graph import extract_symbol_graph

DECLARATIONS = {
    "a.py": "def load():\n    return 1\n",
    "a.ts": "export function load() { return 1; }\n",
    "a.js": "export function load() { return 1; }\n",
    "a.go": "package a\nfunc load() int { return 1 }\n",
    "a.rs": "fn load() -> i32 { 1 }\n",
    "a.c": "int load(void) { return 1; }\n",
    "a.cpp": "int load() { return 1; }\n",
}
USERS = {
    "use.py": "def use():\n    return load()\n",
    "use.ts": "export function use() { return load(); }\n",
    "use.tsx": "export function use() { return load(); }\n",
    "use.js": "export function use() { return load(); }\n",
    "use.go": "package a\nfunc use() int { return load() }\n",
    "use.rs": "fn use_it() -> i32 { load() }\n",
    "use.c": "int use(void) { return load(); }\n",
    "use.cpp": "int use() { return load(); }\n",
}
RELATED = {
    "use.py": {"a.py"},
    "use.ts": {"a.ts", "a.js"},
    "use.tsx": {"a.ts", "a.js"},
    "use.js": {"a.ts", "a.js"},
    "use.go": {"a.go"},
    "use.rs": {"a.rs"},
    "use.c": {"a.c", "a.cpp"},
    "use.cpp": {"a.c", "a.cpp"},
}


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).write_text(text)
    return root


def _edges(root: Path, kind: str, reference: str, **options: Any) -> dict[str, Any]:
    """The edges of ``kind`` to ``reference``, by the file of their owner."""
    graph = extract_symbol_graph(root, **options)
    assert graph["errors"] == []
    symbols = graph["symbol_lookup"]
    found = {}
    for edge in graph["relationships"]:
        if edge["type"] == kind and edge["reference"] == reference:
            files = {symbols[item]["file"] for item in edge["candidates"]}
            found[symbols[edge["from"]]["file"]] = (edge["resolution"], files)
    return found


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
@pytest.mark.parametrize("kind", ["calls", "dependencies"])
def test_a_bare_name_has_candidates_of_related_languages_only(
    tmp_path: Path, kind: str, mode: str
) -> None:
    found = _edges(
        _write(tmp_path, {**DECLARATIONS, **USERS}),
        kind,
        "load",
        call_resolution=mode,
    )
    assert set(found) == set(USERS)
    for name, (resolution, files) in found.items():
        assert files == RELATED[name], name
        assert resolution == ("resolved" if len(files) == 1 else "ambiguous"), name


@pytest.mark.parametrize("user", sorted(USERS))
def test_a_declaration_in_an_unrelated_language_is_no_target(
    tmp_path: Path, user: str
) -> None:
    unrelated = {
        name: text for name, text in DECLARATIONS.items() if name not in RELATED[user]
    }
    root = _write(tmp_path, {**unrelated, user: USERS[user]})
    assert _edges(root, "calls", "load") == {user: ("unresolved", set())}
    document = extract_boundary_ir(root)
    (call,) = (edge for edge in document["edges"] if edge["type"] == "calls")
    assert (call["resolution"], call["candidates"]) == ("unresolved", [])


def test_a_baml_function_does_not_make_a_typescript_call_ambiguous(
    tmp_path: Path,
) -> None:
    pytest.importorskip("tree_sitter_baml")
    root = _write(
        tmp_path,
        {
            "a.baml": 'function Extract(x: string) -> string { client C prompt #"x"# }\n',
            "a.ts": "function Extract() { return 1; }\n"
            "export function use() { return Extract(); }\n",
        },
    )
    document = extract_boundary_ir(root)
    assert {file["language"] for file in document["files"]} == {"baml", "typescript"}
    (call,) = (edge for edge in document["edges"] if edge["type"] == "calls")
    assert call["resolution"] == "resolved"
