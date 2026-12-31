"""Every call has an owner, also outside functions and classes (treesitter-chunker#1025)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from chunker import chunk_file
from chunker.boundary import extract_boundary_ir
from chunker.boundary.cache import load_cache_index, load_cache_record
from chunker.symbol_graph import (
    MODULE_SYMBOL,
    extract_symbol_graph,
    find_symbols,
    module_node_id,
)

# language, file, source with one call of `make` outside every function
SOURCES = {
    "python": ("a.py", "def make(): pass\nmake()\n"),
    "javascript": ("a.js", "function make() {}\nmake();\n"),
    "typescript": ("a.ts", "function make() {}\nmake();\n"),
    "tsx": ("a.tsx", "function make() {}\nmake();\n"),
    "c": ("a.c", "int make(void) { return 1; }\nint top = make();\n"),
    "cpp": ("a.cpp", "int make() { return 1; }\nint top = make();\n"),
    "rust": ("a.rs", "fn make() -> i32 { 1 }\nmake!();\n"),
    "go": ("a.go", "package a\nfunc make1() int { return 1 }\nvar top = make1()\n"),
}


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
    return root


def _owners(root: Path, **options: Any) -> dict[str, tuple[str, str]]:
    """The kind and the name of the owner of each call, by its reference."""
    graph = extract_symbol_graph(root, **options)
    assert graph["errors"] == []
    symbols = graph["symbol_lookup"]
    calls = [edge for edge in graph["relationships"] if edge["type"] == "calls"]
    found = {
        edge["reference"]: (
            symbols[edge["from"]]["kind"],
            symbols[edge["from"]]["name"],
        )
        for edge in calls
    }
    assert len(found) == len(calls)
    # Boundary IR has the same calls with the same owners.
    document = extract_boundary_ir(root, **options)
    nodes = {node["id"]: node for node in document["nodes"]}
    edges = {
        edge["id"]: edge["source"]
        for edge in document["edges"]
        if edge["type"] == "calls"
    }
    assert edges == {edge["call_site_id"]: edge["from"] for edge in calls}
    assert all(edge in nodes[source]["relationships"] for edge, source in edges.items())
    return found


def _modules(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        node["path"]: node
        for node in document["nodes"]
        if node["symbol"] == MODULE_SYMBOL
    }


MODULE = ("module", MODULE_SYMBOL)


@pytest.mark.parametrize(
    ("name", "source", "expected"),
    [
        (
            "a.ts",
            "export const a = f(), b = g();\n"
            "if (ok()) { const c = j(); k(); }\n"
            "const obj = { key: foo(), m() { h(); }, f: () => bar() };\n"
            "class K { static x = init(); y = inst(); }\n"
            "namespace N { const v = y(); z(); }\n"
            "const t = `${tpl()}`;\n",
            {
                "f": ("variable_declarator", "a"),
                "g": ("variable_declarator", "b"),
                "ok": MODULE,
                "j": ("variable_declarator", "c"),
                "k": MODULE,
                "foo": ("variable_declarator", "obj"),
                "h": ("method", "m"),
                "bar": ("function", "<anonymous>"),
                "init": ("class", "K"),
                "inst": ("class", "K"),
                "y": ("module", "N"),
                "z": ("module", "N"),
                "tpl": ("variable_declarator", "t"),
            },
        ),
        (
            "a.py",
            "A = f()\n"
            "if ok():\n    g()\n"
            "@dec(arg())\ndef d(x=default()):\n    body()\n"
            "class C:\n    field = value()\n",
            {
                "f": MODULE,
                "ok": MODULE,
                "g": MODULE,
                "dec": ("function", "d"),
                "arg": ("function", "d"),
                "default": ("function", "d"),
                "body": ("function", "d"),
                "value": ("class", "C"),
            },
        ),
        (
            "a.go",
            "package a\nvar a, b = f(), g()\nvar (\n\tc = h()\n)\n"
            "func run() {\n\tvar d = i()\n}\n",
            {
                "f": ("var_declaration", ""),
                "g": ("var_declaration", ""),
                "h": ("var_declaration", ""),
                "i": ("function", "run"),
            },
        ),
        (
            "a.rs",
            "static S: i32 = f(1);\nconst C: i32 = g(2);\nfn run() { let x = h(); }\n",
            {
                "f": ("static_item", "S"),
                "g": ("const_item", "C"),
                "h": ("function", "run"),
            },
        ),
        (
            "a.cpp",
            "int top = f(9);\nstruct Y { int v = init(); };\nvoid run() { g(); }\n",
            {"f": MODULE, "init": ("struct", "Y"), "g": ("function", "run")},
        ),
    ],
    ids=["typescript", "python", "go", "rust", "cpp"],
)
@pytest.mark.parametrize("mode", ["name", "imports"])
def test_a_call_belongs_to_the_smallest_declaration_or_the_module(
    tmp_path: Path, name: str, source: str, expected: dict[str, Any], mode: str
) -> None:
    root = _write(tmp_path, {name: source})
    assert _owners(root, call_resolution=mode) == expected


@pytest.mark.parametrize("language", sorted(SOURCES))
def test_each_language_has_one_module_node(tmp_path: Path, language: str) -> None:
    name, source = SOURCES[language]
    root = _write(tmp_path / "project", {name: source})
    document = extract_boundary_ir(root)
    (call,) = (edge for edge in document["edges"] if edge["type"] == "calls")
    if language != "rust":  # Its only call outside an item is that of a macro.
        assert call["resolution"] == "resolved"
    (module,) = _modules(document).values()
    assert module["id"] == module_node_id(name, language)
    assert module["identity"] == {"source": "definition_id", "value": module["id"]}
    assert (module["kind"], module["language"]) == ("module", language)
    assert module["qualified_name"] == MODULE_SYMBOL
    assert (module["signature"], module["parent"], module["symbol_id"]) == (
        "",
        None,
        None,
    )
    lines = source.count("\n")
    assert module["span"] == {
        "byte_start": 0,
        "byte_end": len(source),
        "start_line": 1,
        "end_line": lines,
    }
    # No field has the text of the file, and no chunk is a child of the module.
    assert "make" not in json.dumps(module)
    assert all(node["parent"] != module["id"] for node in document["nodes"])
    # It is no chunk.
    assert all(
        (chunk.metadata or {}).get("symbol") != MODULE_SYMBOL
        for chunk in chunk_file(root / name, language)
    )


@pytest.mark.parametrize(
    ("name", "source", "has_module"),
    [
        ("a.py", "", False),
        ("a.py", "\n\n", False),
        ("a.py", "# only a comment\n", False),
        ("a.py", '"""A docstring."""\n', True),
        ("a.py", "import os\n", True),
        ("a.py", "def (:\n", True),
        ("a.js", "#!/usr/bin/env node\n// nothing\n", False),
        ("a.js", '"use strict";\n', True),
        ("a.rs", "#!/usr/bin/env run\n// nothing\n/* here */\n", False),
        ("a.rs", "/// for\nstruct S;\n", True),
        ("a.c", "/* nothing */\n", False),
        ("a.c", "#include <a.h>\n", True),
        ("a.go", "package a\n", True),
        # The calls of these languages are not read.
        ("A.java", "class A { int x = f(); }\n", False),
        ("a.rb", "f()\n", False),
    ],
)
def test_files_with_code_have_a_module_node(
    tmp_path: Path, name: str, source: str, has_module: bool
) -> None:
    root = _write(tmp_path, {name: source})
    assert set(_modules(extract_boundary_ir(root))) == ({name} if has_module else set())
    symbols = extract_symbol_graph(root)["symbol_lookup"].values()
    assert (MODULE_SYMBOL in {item["name"] for item in symbols}) is has_module


def test_the_id_of_the_module_does_not_depend_on_the_content(tmp_path: Path) -> None:
    files = ["pkg.py", "pkg/__init__.py", "pkg.ts", "a.b.py", "a/b.py", "é.py"]
    one = _write(tmp_path / "one", dict.fromkeys(files, "x = f()\n"))
    two = _write(tmp_path / "two", dict.fromkeys(files, "y = 1\n\n"))
    first, second = (_modules(extract_boundary_ir(root)) for root in (one, two))
    ids = {path: node["id"] for path, node in first.items()}
    assert ids == {path: node["id"] for path, node in second.items()}
    assert len(set(ids.values())) == len(files)
    assert all(first[path]["node_id"] != second[path]["node_id"] for path in files)


@pytest.mark.parametrize("end", ["\n", "\r", "\r\n"])
def test_the_module_ends_on_the_last_line(tmp_path: Path, end: str) -> None:
    lines = ["function f() {}", "", "f();"]
    for name, text in (("a.js", end.join(lines)), ("b.js", end.join([*lines, ""]))):
        _write(tmp_path, {name: text})
    (tmp_path / "c.js").write_bytes(b"/* \xff */ f();" + end.encode())
    modules = _modules(extract_boundary_ir(tmp_path))
    assert [modules[name]["span"]["end_line"] for name in ("a.js", "b.js")] == [3, 3]
    # The offsets fit the decoded text, as those of all nodes.
    assert modules["c.js"]["span"]["byte_end"] == len(
        "/* \ufffd */ f();".encode()
    ) + len(end)


OWNER_SHARES_A_NAME = {
    # `work` of a.ts is a variable that owns a call. `work` of b.ts is a function.
    "a.ts": 'import * as ns from "./b";\n'
    "export const work = ns.start();\n"
    "export function use() { return work(); }\n",
    "b.ts": "export function start() { return 1; }\n"
    "export function work() { return 2; }\n",
}


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
def test_an_owner_is_never_a_target(tmp_path: Path, mode: str) -> None:
    root = _write(tmp_path, OWNER_SHARES_A_NAME)
    graph = extract_symbol_graph(root, call_resolution=mode)
    symbols = graph["symbol_lookup"]
    edges = {(edge["type"], edge["reference"]): edge for edge in graph["relationships"]}
    for kind in ("calls", "dependencies"):
        edge = edges[kind, "work"]
        assert edge["resolution"] == "resolved"
        assert symbols[edge["to"]]["file"] == "b.ts"
    # The language of the owner is known, so the member of the module resolves.
    start = edges["calls", "ns.start"]
    assert symbols[start["from"]]["name"] == "work"
    assert symbols[start["to"]]["name"] == "start"
    targets = {
        candidate for edge in graph["relationships"] for candidate in edge["candidates"]
    }
    assert all(symbols[item]["kind"] in ("function", "class") for item in targets)


def test_names_of_declarations_are_found_without_the_owners(tmp_path: Path) -> None:
    _write(tmp_path, OWNER_SHARES_A_NAME)
    assert [item["name"] for item in find_symbols(tmp_path, "*")] == [
        "use",
        "start",
        "work",
    ]
    assert find_symbols(tmp_path, "*", kind="module") == []


def test_the_owners_are_no_imports_or_dependencies(tmp_path: Path) -> None:
    root = _write(tmp_path, {"a.py": "import os\nfrom m import f\nx = f(os.sep)\n"})
    document = extract_boundary_ir(root)
    assert [edge["type"] for edge in document["edges"]] == ["calls"]
    graph = extract_symbol_graph(root)
    assert graph["symbols"] == {"classes": [], "functions": [], "imports": []}


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
def test_cold_and_incremental_runs_agree(tmp_path: Path, mode: str) -> None:
    files = dict(SOURCES.values())
    root = _write(tmp_path / "project", {**files, **OWNER_SHARES_A_NAME, "e.py": ""})
    options: dict[str, Any] = {
        "incremental": True,
        "cache_dir": tmp_path / "cache",
        "call_resolution": mode,
    }
    cold = extract_boundary_ir(root, call_resolution=mode)
    assert extract_boundary_ir(root, **options) == cold
    assert extract_boundary_ir(root, **options) == cold
    # The last call outside a function goes away. The node of the file stays.
    before = _modules(cold)["a.py"]
    _write(root, {"a.py": "def make(): pass\n"})
    changed = extract_boundary_ir(root, **options)
    assert changed == extract_boundary_ir(root, call_resolution=mode)
    after = _modules(changed)["a.py"]
    assert before["id"] == after["id"]
    assert before["relationships"] and not after["relationships"]


@pytest.mark.parametrize("damage", ["owner", "owners", "node", "language", "version"])
def test_a_record_without_its_owners_is_read_again(tmp_path: Path, damage: str) -> None:
    root = _write(tmp_path / "project", {"a.go": SOURCES["go"][1]})
    cache = tmp_path / "cache"
    options: dict[str, Any] = {"incremental": True, "cache_dir": cache}
    expected = extract_boundary_ir(root, **options)
    key = load_cache_index(cache).records["a.go"]
    assert load_cache_record(cache, key) is not None
    (path,) = (item for item in cache.iterdir() if item.name != "index.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    owners = record["symbol_facts"]["call_owners"]
    module = module_node_id("a.go", "go")
    assert len(owners) == 2
    if damage == "owner":
        owners.pop(next(item for item in owners if item != module))
    elif damage == "owners":
        del record["symbol_facts"]["call_owners"]
    elif damage == "node":
        record["node_records"] = [
            node for node in record["node_records"] if node["id"] != module
        ]
    elif damage == "language":
        owners[module]["language"] = "python"
    else:
        record["record_version"] = 1
    path.write_text(json.dumps(record), encoding="utf-8")
    assert load_cache_record(cache, key) is None
    assert extract_boundary_ir(root, **options) == expected
    assert load_cache_record(cache, key) is not None


def test_the_node_of_a_file_fits_the_text_of_its_graph(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _write(tmp_path / "project", {"a.py": "f()\n"})

    def changed(path: Path) -> bytes:
        return b"another text\n"

    # The file changes after the graph is made. The record keeps one state.
    monkeypatch.setattr("chunker.boundary.adapter._decoded", changed)
    cached: dict[str, Any] = {"incremental": True, "cache_dir": tmp_path / "cache"}
    for options in ({}, cached, cached):
        span = _modules(extract_boundary_ir(root, **options))["a.py"]["span"]
        assert span == {"byte_start": 0, "byte_end": 4, "start_line": 1, "end_line": 1}


def test_a_deep_file_keeps_its_calls(tmp_path: Path) -> None:
    # As deep as the chunks can go. The walk of the whole file must not fail.
    depth = 400
    source = "int top = " + "(" * depth + "f()" + ")" * depth + ";\n"
    root = _write(tmp_path, {"a.c": source + "void run(void) { g(); }\n"})
    assert _owners(root) == {"f": MODULE, "g": ("function", "run")}


@pytest.mark.parametrize("too_deep", [False, True])
def test_a_deep_file_still_works(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, too_deep: bool
) -> None:
    from chunker import core

    def fail(*_args: Any, **_kwargs: Any) -> Any:
        raise RecursionError

    if too_deep:
        # The file has only lines of text as chunks, which own no calls.
        monkeypatch.setattr(core, "_walk", fail)
    depth = 1200
    source = "const a = " + "(" * depth + "f()" + ")" * depth + ";\n"
    root = _write(tmp_path, {"a.js": source, "b.js": "g();\n"})
    graph = extract_symbol_graph(root, fail_fast=True)
    names = {
        graph["symbol_lookup"][edge["from"]]["name"] for edge in graph["relationships"]
    }
    assert names == ({MODULE_SYMBOL} if too_deep else {"a", MODULE_SYMBOL})
    assert set(_modules(extract_boundary_ir(root))) == {"a.js", "b.js"}


def test_many_owners_are_found_in_one_pass(tmp_path: Path) -> None:
    from chunker import symbol_graph

    count = 300
    reads = 0

    class Counted(dict):
        def __getitem__(self, key: str) -> Any:
            nonlocal reads
            reads += key in {"byte_start", "byte_end"}
            return super().__getitem__(key)

    owners = [
        Counted(
            id=str(item),
            kind="",
            byte_start=item * 10,
            byte_end=item * 10 + 9,
            order=item,
        )
        for item in range(count)
    ]
    calls = [
        {"start": item * 10 + 4, "end": item * 10 + 8}
        | {"callee_start": item * 10 + 4, "callee_end": item * 10 + 5}
        for item in range(count)
    ]
    facts = symbol_graph._call_facts_for_chunks(
        [], [], b"x" * count * 10, "a.ts", calls, owners, {"id": "m", "order": 0}
    )
    assert [fact["from"] for fact in facts] == [str(item) for item in range(count)]
    assert reads < 12 * count


_JS_DECORATORS = (
    "@dc(1) class K {\n  @dm(1) hi(PARAMETER) {}\n  @da(1) get it() {}\n"
    "  @df(1) field = 1;\n}\nconst A = @de(1) class {};\n"
)
_PYTHON_DECORATORS = (
    "@dc(1)\nclass K:\n    @dm(1)\n    def hi(self): pass\n@dd(1)\ndef go(): pass\n"
)


@pytest.mark.parametrize(
    ("name", "expected", "in_function"),
    [
        (
            "a.py",
            {"dc": "K", "dm": "hi", "dd": "go"},
            {"dc": "K", "dm": "hi", "dd": "go"},
        ),
        (
            "a.js",
            {"dc": "K", "dm": "hi", "da": "it", "df": "K", "de": "A", "dx": None},
            {"dc": "outer", "dm": "hi", "da": "it", "df": "outer", "de": "outer"},
        ),
        (
            "a.ts",
            {"dc": "K", "dm": "K", "da": "K", "df": "K", "de": "A", "dx": None}
            | {"dp": "hi"},
            {"dc": "outer", "dm": "outer", "da": "outer", "df": "outer"}
            | {"de": "outer", "dp": "hi"},
        ),
    ],
)
def test_the_owners_of_decorators_are_as_documented(
    tmp_path: Path, name: str, expected: dict, in_function: dict
) -> None:
    if name == "a.py":
        source = _PYTHON_DECORATORS
        inside = "def outer():\n" + "".join(
            f"    {line}\n" for line in source.splitlines()
        )
    else:
        parameter = "@dp(1) p" if name == "a.ts" else ""
        source = _JS_DECORATORS.replace("PARAMETER", parameter)
        inside = "function outer() {\n" + source + "}\n"
        source += "@dx(1) export class E {}\n"
    for directory, text, owners in (
        ("top", source, expected),
        ("inside", inside, in_function),
    ):
        ir = extract_boundary_ir(_write(tmp_path / directory, {name: text}))
        nodes = {node["id"]: node["symbol"] for node in ir["nodes"]}
        assert {
            edge["reference"]: nodes[edge["source"]]
            for edge in ir["edges"]
            if edge["type"] == "calls"
        } == owners


def test_a_namespace_owns_the_decorators_outside_its_classes(tmp_path: Path) -> None:
    source = (
        "namespace Space {\n  @dx(1) export class E {}\n  @dc(1) class K {}\n"
        "  const A = @de(1) class {};\n}\n"
    )
    ir = extract_boundary_ir(_write(tmp_path, {"a.ts": source}))
    nodes = {node["id"]: node["symbol"] for node in ir["nodes"]}
    assert {
        edge["reference"]: nodes[edge["source"]]
        for edge in ir["edges"]
        if edge["type"] == "calls"
    } == {"dx": "Space", "dc": "K", "de": "Space"}
