"""Receiver-sensitive targets through the public graph and Boundary APIs."""

import pytest

from chunker.boundary import extract_boundary_ir
from chunker.call_resolution import engine, py_modules
from chunker.symbol_graph import (
    assemble_symbol_graph,
    collect_source_files,
    extract_symbol_facts_for_file,
    extract_symbol_graph,
)


def write(root, files):
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")


def rows(graph, kind, spelling):
    return [
        r
        for r in graph["relationships"]
        if r["type"] == kind and r["reference"] == spelling
    ]


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
@pytest.mark.parametrize("resolution", ["strict", "permissive"])
def test_issue_reproduction(tmp_path, mode, resolution):
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "scripts/escalations.py": "def get(key): ...\n",
            "tests/agent_wiring.py": "async def wait_for(x): ...\n",
            "pkg/app.py": "def serve(): ...\nclass Service:\n    def tools(self): ...\n",
            "pkg/config.py": (
                "import asyncio\nimport os\nfrom pkg import app\nTOP = app.serve()\n"
                "def load():\n    env = os.environ\n    return env.get('X')\n"
                "async def run(coro):\n    from pkg import app, tools\n    return await asyncio.wait_for(coro, 1)\n"
            ),
        },
    )
    opts = {"call_resolution": mode, "resolution_mode": resolution, "fail_fast": True}
    graph = extract_symbol_graph(tmp_path, **opts)
    ir = extract_boundary_ir(tmp_path, **opts)
    # Eleven in the functions, and the call of ``app.serve`` in the module.
    assert len(graph["relationships"]) == len(ir["edges"]) == 12
    for kind, spelling in [
        ("calls", "env.get"),
        ("calls", "asyncio.wait_for"),
        ("dependencies", "get"),
        ("dependencies", "wait_for"),
        ("dependencies", "tools"),
        ("imports", "from pkg import app, tools"),
    ]:
        (row,) = rows(graph, kind, spelling)
        (edge,) = [
            e for e in ir["edges"] if e["type"] == kind and e["reference"] == spelling
        ]
        assert row["to"] == edge["target"] == spelling
        assert row["resolution"] == edge["resolution"] == "unresolved"
        assert row["candidates"] == edge["candidates"] == []
        assert row["is_internal"] is edge["metadata"]["is_internal"] is False
        if kind == "calls":
            source = (tmp_path / row["file"]).read_bytes()
            assert (
                source[row["callee_byte_start"] : row["callee_byte_end"]]
                == spelling.encode()
            )
            assert row["call_site_id"] == edge["id"]
    (row,) = rows(graph, "calls", "app.serve")
    assert graph["symbol_lookup"][row["from"]]["name"] == "<module>"
    assert row["resolution"] == "resolved"
    assert graph["symbol_lookup"][row["to"]]["file"] == "pkg/app.py"


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
def test_lexical_module_class_and_unproved_receivers(tmp_path, mode):
    write(
        tmp_path,
        {
            "pkg/__init__.py": "from .impl import serve as serve\n",
            "pkg/impl.py": "def serve(): pass\n",
            "pkg/models.py": "class Config:\n    @classmethod\n    def load(cls): pass\n",
            "foreign.ts": "export function only_foreign(){}\n",
            "client.py": (
                "import pkg\nfrom pkg.models import Config as C\n"
                "def use(): return pkg.serve(), C.load()\n"
                "def bad(p: Service): return p.load(), p.only_foreign()\n"
                "def shadow():\n    pkg.serve()\n    pkg = 2\n"
                "def locals_():\n    Local.f()\n    class Local:\n        @staticmethod\n        def f(): pass\n    Local.f()\n"
            ),
            "pkg/client.py": "from . import impl\ndef test(): return impl.serve()\n",
            "decoy.py": "def serve(): pass\ndef load(): pass\n",
        },
    )
    g = extract_symbol_graph(tmp_path, call_resolution=mode)

    def labels(row):
        return [
            (g["symbol_lookup"][k]["file"], g["symbol_lookup"][k]["qualified_name"])
            for k in row["candidates"]
        ]

    assert [labels(r) for r in rows(g, "calls", "pkg.serve")] == [
        [("pkg/impl.py", "serve")],
        [],
    ]
    assert labels(rows(g, "calls", "C.load")[0]) == [("pkg/models.py", "Config.load")]
    assert [labels(r) for r in rows(g, "calls", "Local.f")] == [
        [],
        [("client.py", "locals_.Local.f")],
    ]
    for name in ("p.load", "p.only_foreign", "impl.serve"):
        assert rows(g, "calls", name)[0]["candidates"] == []
    assert rows(g, "dependencies", "only_foreign")[0]["candidates"] == []


@pytest.mark.parametrize(
    "writer",
    [
        "class Other:\n    def change(self, g): type(self).f = g\n",
        "class Other:\n    @classmethod\n    def change(cls, g): cls.f = g\n",
        "def change(p, n, g): setattr(p, n, g)\n",
        "def change(p, n): delattr(p, n)\n",
        "def change(p, n, g): p.__setattr__(n, g)\n",
        "def change(p, n): object.__delattr__(p, n)\n",
        "def change(p, n, g):\n    write = setattr\n    write(p, n, g)\n",
        "from models import C as Alias\ndef change(): del Alias.f\n",
        "from models import C as Alias\ndef change(): unknown(Alias)\n",
    ],
)
def test_cached_class_proof_rechecks_other_files(tmp_path, writer):
    root = tmp_path / "src"
    cache = tmp_path / "cache"
    write(
        root,
        {
            "models.py": "class C:\n    def f(self): pass\n",
            "use.py": "from models import C\ndef use(): return C.f()\n",
        },
    )
    opts = {"incremental": True, "cache_dir": cache}

    def calls(ir):
        return [
            e["resolution"]
            for e in ir["edges"]
            if e["type"] == "calls" and e["reference"] == "C.f"
        ]

    assert calls(extract_boundary_ir(root, **opts)) == ["resolved"]
    write(root, {"writer.py": writer})
    fresh = extract_boundary_ir(root)
    assert calls(fresh) == ["unresolved"]
    assert (
        extract_boundary_ir(root, **opts)
        == extract_boundary_ir(root, force_rebuild=True, **opts)
        == fresh
    )


def test_private_method_uses_its_runtime_attribute_name(tmp_path):
    write(
        tmp_path,
        {
            "models.py": "class C:\n    def __secret(self): pass\n",
            "use.py": (
                "from models import C\n"
                "def use(): return C.__secret(), C._C__secret()\n"
                "class Other:\n    def use(self): return C.__secret()\n"
            ),
        },
    )
    graph = extract_symbol_graph(tmp_path)
    assert [r["candidates"] for r in rows(graph, "calls", "C.__secret")] == [[], []]
    (resolved,) = rows(graph, "calls", "C._C__secret")
    (target,) = resolved["candidates"]
    assert graph["symbol_lookup"][target]["qualified_name"] == "C.__secret"


def test_dependency_positions_and_mixed_reads(tmp_path):
    write(
        tmp_path,
        {
            "decoy.py": "def load(): pass\ndef registry(): pass\n",
            "use.py": (
                "import asyncio as registry\n"
                "def ext(): return registry.load(), registry.__name__\n"
                "def mixed(): return registry.load(), load()\n"
                "def target(items):\n    for load, other in items: pass\n"
                "def deleted():\n    del load\n"
                "def kw(): fn(load=1)\n"
                "def store(obj): obj.load = 1\n"
            ),
        },
    )
    g = extract_symbol_graph(tmp_path)
    outcomes = {
        g["symbol_lookup"][r["from"]]["name"]: r["resolution"]
        for r in rows(g, "dependencies", "load")
    }
    assert outcomes == {
        "ext": "unresolved",
        "mixed": "resolved",
        "target": "unresolved",
        "deleted": "unresolved",
        "kw": "unresolved",
        "store": "unresolved",
    }
    assert all(
        r["resolution"] == "resolved" for r in rows(g, "dependencies", "registry")
    )
    fs = [
        extract_symbol_facts_for_file(p, tmp_path)
        for p in collect_source_files(tmp_path)
    ]
    caller = next(f for f in fs if f["path"] == "use.py")
    caller["chunk_records"][-1]["dependencies"].append("registry")
    assert (
        rows(assemble_symbol_graph(fs), "dependencies", "registry")[-1]["candidates"]
        == []
    )
    for f in fs:
        f.pop("scope_facts")
    legacy = assemble_symbol_graph(fs)
    assert all(r["candidates"] == [] for r in rows(legacy, "dependencies", "load"))
    assert rows(legacy, "calls", "load")[0]["resolution"] == "resolved"


def test_group_requires_complete_binding_and_unions_targets(tmp_path):
    write(
        tmp_path,
        {
            "a.py": "def get(): pass\n",
            "b.py": "def get(): pass\n",
            "use.py": (
                "def both(flag):\n    if flag:\n        import a as ns\n    else:\n        import b as ns\n    return ns.get()\n"
                "def partial(flag):\n    if flag:\n        import a as ns\n    return ns.get()\n"
                "def many():\n    import a\n    import b\n    return a.get, b.get\n"
            ),
        },
    )
    g = extract_symbol_graph(tmp_path)
    assert [r["resolution"] for r in rows(g, "calls", "ns.get")] == [
        "ambiguous",
        "unresolved",
    ]
    assert [r["resolution"] for r in rows(g, "dependencies", "get")] == [
        "ambiguous",
        "unresolved",
        "ambiguous",
    ]


@pytest.mark.parametrize("ext", ["js", "jsx", "ts", "tsx"])
@pytest.mark.parametrize("mode", ["name", "imports", "structural"])
def test_namespace_proof_and_bare_control(tmp_path, ext, mode):
    write(
        tmp_path,
        {
            f"svc.{ext}": "export function t(){}\n",
            f"other.{ext}": "export function t(){}\n",
            f"use.{ext}": "import * as ns from './svc';\nexport function use(){return ns.t()}\nexport function shadow(ns){return ns.t()}\nexport function optional(){return ns?.t()}\n",
        },
    )
    g = extract_symbol_graph(tmp_path, call_resolution=mode)
    candidates = [r["candidates"] for r in rows(g, "calls", "ns.t")]
    assert (
        len(candidates[0]) == 1
        and g["symbol_lookup"][candidates[0][0]]["file"] == f"svc.{ext}"
    )
    assert candidates[1] == [] and rows(g, "calls", "ns?.t")[0]["candidates"] == []
    assert all("call_rules" not in r["provenance"] for r in rows(g, "calls", "ns.t"))
    ids = [r["to"] for r in rows(g, "calls", "ns.t")]
    ir = extract_boundary_ir(tmp_path, call_resolution=mode)
    assert sorted(ids) == sorted(
        e["target"]
        for e in ir["edges"]
        if e["type"] == "calls" and e["reference"] == "ns.t"
    )


def test_binding_seam_and_module_without_symbols(tmp_path):
    write(
        tmp_path,
        {
            "empty.py": "# module only\n",
            "use.py": "import empty as ns\nimport asyncio as ext\n",
        },
    )
    facts = [
        extract_symbol_facts_for_file(p, tmp_path)
        for p in collect_source_files(tmp_path)
    ]
    run = engine.build_run_context(
        facts, {}, "name", directory_symlinks=False
    ).py_modules
    scope = next(f["scope_facts"] for f in facts if f["path"] == "use.py")
    for row in scope["import_sites"]:
        binding = row[7]
        value = run.resolve_binding("use.py", binding)
        if row[4] == "ns":
            assert value.path == "empty.py"
        else:
            assert isinstance(value, str)
            assert (
                py_modules.resolve_import(run, "use.py", binding, ["sleep"])["reason"]
                == value
            )


def test_member_dependency_is_analyzed_at_its_own_span(tmp_path):
    write(
        tmp_path,
        {
            "svc.ts": "export function t(){}\n",
            "decoy.ts": "export function t(){}\n",
            "use.ts": "import * as ns from './svc';\nexport function use(){ return ns.t; }\nexport function shadow(ns){ return ns.t; }\n",
        },
    )
    facts = [
        extract_symbol_facts_for_file(p, tmp_path)
        for p in collect_source_files(tmp_path)
    ]
    caller = next(f for f in facts if f["path"] == "use.ts")
    # JS metadata currently emits identifier spellings. Exercise the exact metadata node
    # when a provider emits the property spelling as well.
    from chunker.metadata.languages.typescript import TypeScriptMetadataExtractor
    from unittest.mock import patch

    original = TypeScriptMetadataExtractor.extract_dependencies

    def with_property(self, node, source):
        return original(self, node, source) | {"t", "absent"}

    with patch.object(
        TypeScriptMetadataExtractor, "extract_dependencies", with_property
    ):
        g = extract_symbol_graph(tmp_path)
    assert caller["scope_facts"]["supported"]
    reads = rows(g, "dependencies", "t")
    assert [
        (
            g["symbol_lookup"][r["from"]]["name"],
            [g["symbol_lookup"][i]["file"] for i in r["candidates"]],
        )
        for r in reads
        if r["file"] == "use.ts"
    ] == [("use", ["svc.ts"]), ("shadow", [])]
    assert all(not r["candidates"] for r in rows(g, "dependencies", "absent"))


@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
@pytest.mark.parametrize("resolution", ["strict", "permissive"])
@pytest.mark.parametrize(
    ("language", "files", "qualified", "bare"),
    [
        (
            "go",
            {
                "x.go": "package x\nfunc One(){}\nfunc Many(){}\nfunc Use(){ pkg.One(); pkg.Many(); One() }\n",
                "y.go": "package x\nfunc Many(){}\n",
            },
            ("pkg.One", "pkg.Many"),
            "One",
        ),
        (
            "rust",
            {
                "x.rs": "fn one() {}\nfn many() {}\nfn run() { a::b::one(); crate::a::many(); a::b.one(); one(); }\n",
                "y.rs": "fn many() {}\n",
            },
            ("a::b::one", "crate::a::many", "a::b.one"),
            "one",
        ),
        (
            "cpp",
            {
                "x.cpp": "void f() {}\nvoid g() {}\nvoid run(P* p) { ns::g(); p->f(); f(); }\n"
            },
            ("ns::g", "p->f"),
            "f",
        ),
    ],
)
def test_calls_without_qualifier_resolver(
    tmp_path, mode, resolution, language, files, qualified, bare
):
    write(tmp_path, files)
    opts = {"call_resolution": mode, "resolution_mode": resolution, "fail_fast": True}
    graph = extract_symbol_graph(tmp_path, language, **opts)
    ir = extract_boundary_ir(tmp_path, language, **opts)
    for name in qualified:
        (row,) = rows(graph, "calls", name)
        (edge,) = [e for e in ir["edges"] if e["id"] == row["call_site_id"]]
        assert row["resolution"] == edge["resolution"] == "unresolved"
        assert row["candidates"] == edge["candidates"] == []
        assert row["to"] == edge["target"] == edge["reference"] == name
        assert row["is_internal"] is edge["metadata"]["is_internal"] is False
    assert rows(graph, "calls", bare)[0]["resolution"] == "resolved"


def test_complex_qualified_dependency_without_resolver(tmp_path, monkeypatch):
    from chunker.metadata.languages.go import GoMetadataExtractor

    write(tmp_path, {"x.go": "package x\nfunc One(){}\nfunc Use(){ One() }\n"})
    references = {"pkg.One()", "x.y[0].One", "pkg::One()", "p->One()"}
    monkeypatch.setattr(
        GoMetadataExtractor,
        "extract_dependencies",
        lambda self, node, source: references | {"One"},
    )
    graph = extract_symbol_graph(tmp_path, "go", fail_fast=True)
    ir = extract_boundary_ir(tmp_path, "go", fail_fast=True)
    for reference in references:
        (row,) = [
            r
            for r in rows(graph, "dependencies", reference)
            if graph["symbol_lookup"][r["from"]]["name"] == "Use"
        ]
        (edge,) = [
            e
            for e in ir["edges"]
            if e["source"] == row["from"] and e["reference"] == reference
        ]
        assert row["to"] == edge["target"] == reference
        assert row["candidates"] == edge["candidates"] == []
        assert row["resolution"] == edge["resolution"] == "unresolved"
    assert rows(graph, "dependencies", "One")[0]["resolution"] == "resolved"


@pytest.mark.parametrize(
    "body",
    [
        "global marker",
        "marker: int = 1",
        "left, (marker, right) = values",
        "with stream() as marker: pass",
        "try: pass\n    except* Error as marker: pass",
        "if (marker := value): pass",
        "result = lambda marker: True",
        "result = [True for marker in stream]",
        "async for marker in stream: pass",
        "match value:\n        case Item(marker=x): pass",
        "match value:\n        case [marker]: pass",
        "def marker(): pass",
        "class marker: pass",
        "def nested(marker): pass",
        "def nested[marker](): pass",
    ],
)
def test_non_read_positions_withhold_decoy(tmp_path, body):
    write(
        tmp_path,
        {
            "entry.py": "async def subject():\n    " + body + "\n",
            "decoy.py": "def marker(): pass\n",
        },
    )
    graph = extract_symbol_graph(tmp_path)
    subject = next(
        i
        for i, node in graph["symbol_lookup"].items()
        if node["qualified_name"] == "subject"
    )
    fact = extract_symbol_facts_for_file(tmp_path / "entry.py", tmp_path)
    assert fact["scope_facts"]["supported"]
    assert fact["scope_facts"]["reads"].get(subject, {}).get("marker", []) == []
    assert all(
        not r["candidates"]
        for r in rows(graph, "dependencies", "marker")
        if r["from"] == subject
    )


@pytest.mark.parametrize(
    "declaration",
    [
        "@decorator\nclass C:\n    def f(self): pass",
        "class C(Base):\n    def f(self): pass",
        "class C(metaclass=M):\n    def f(self): pass",
        "class C:\n    @property\n    def f(self): pass",
        "classmethod = decorator\nclass C:\n    @classmethod\n    def f(cls): pass",
        "class C:\n    def f(self, p=value()): pass",
        "class C:\n    def f(self): pass\n    def f(self): pass",
        "class C:\n    def f(self): pass\nC = another",
        "class C:\n    def f(self): pass\nunknown(C)",
    ],
)
def test_unproved_class_suite_or_identity(tmp_path, declaration):
    write(tmp_path, {"use.py": declaration + "\ndef use(): return C.f()\n"})
    (edge,) = rows(extract_symbol_graph(tmp_path), "calls", "C.f")
    assert edge["candidates"] == [] and edge["to"] == "C.f"


@pytest.mark.parametrize("resolution", ["strict", "permissive"])
@pytest.mark.parametrize(
    ("methods", "setup", "expected"),
    [
        pytest.param("", "", "resolved", id="no-escape"),
        pytest.param("", "external.configure(C)\n", "unresolved", id="direct"),
        pytest.param("", "external.configure(C.__mro__[0])\n", "unresolved", id="mro"),
        pytest.param("", "external.configure(C.__bases__)\n", "unresolved", id="bases"),
        pytest.param("", "external.configure(C.__class__)\n", "unresolved", id="class"),
        pytest.param(
            "",
            "external.configure((C).__class__)\n",
            "unresolved",
            id="parenthesized-class",
        ),
        pytest.param("", "external.configure(C.__dict__)\n", "unresolved", id="dict"),
        pytest.param(
            "", "external.configure(C.mro()[0])\n", "unresolved", id="mro-method"
        ),
        pytest.param("", "external.configure(vars(C))\n", "unresolved", id="vars"),
        pytest.param(
            "", "obj = C()\nexternal.configure(type(obj))\n", "unresolved", id="type"
        ),
        pytest.param(
            "",
            "obj = C()\nalias = obj\nexternal.configure(type(alias))\n",
            "unresolved",
            id="type-of-alias",
        ),
        pytest.param(
            "", "external.configure(C().__class__)\n", "unresolved", id="instance-class"
        ),
        pytest.param(
            "    def expose(self): external(type(self))\n",
            "C().expose()\n",
            "unresolved",
            id="instance-receiver-type",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "external.configure(C.expose.__self__)\n",
            "unresolved",
            id="bound-method-self",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "external.configure(C.expose)\n",
            "unresolved",
            id="bound-classmethod-escape",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): external(cls)\n",
            "C.expose()\n",
            "unresolved",
            id="classmethod-escape",
        ),
        pytest.param(
            "    @classmethod\n    def expose(owner, /): external(owner)\n",
            "C.expose()\n",
            "unresolved",
            id="renamed-classmethod-receiver",
        ),
        pytest.param(
            "    def expose(self): external(__class__)\n",
            "C.expose(None)\n",
            "unresolved",
            id="class-cell",
        ),
        pytest.param(
            "    def expose(self): external(super())\n",
            "C().expose()\n",
            "unresolved",
            id="implicit-super",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "external(C().expose)\n",
            "unresolved",
            id="instance-bound-classmethod",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "obj = C()\nalias = obj\nexternal(alias.expose)\n",
            "unresolved",
            id="alias-bound-classmethod",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n"
            "    def hand(self): external(self.expose)\n",
            "C().hand()\n",
            "unresolved",
            id="receiver-bound-classmethod",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "external(getattr(C(), 'expose'))\n",
            "unresolved",
            id="getattr-bound-classmethod",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): external(type(cls()))\n",
            "C.expose()\n",
            "unresolved",
            id="implicit-class-constructor",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls):\n        obj = cls()\n        external(obj.__class__)\n",
            "C.expose()\n",
            "unresolved",
            id="implicit-constructor-alias",
        ),
        pytest.param(
            "    def expose(self): external(type(__class__()))\n",
            "C().expose()\n",
            "unresolved",
            id="class-cell-constructor",
        ),
        pytest.param(
            "    @classmethod\n    def expose(__cls): external(__cls)\n",
            "C.expose()\n",
            "unresolved",
            id="mangled-classmethod-receiver",
        ),
        pytest.param(
            "    @classmethod\n    def __hidden(cls): pass\n"
            "    @classmethod\n    def expose(cls): external(cls.__hidden)\n",
            "C.expose()\n",
            "unresolved",
            id="private-bound-classmethod",
        ),
        pytest.param(
            "",
            "external(getattr(C(), '__class__'))\n",
            "unresolved",
            id="literal-instance-class-getattr",
        ),
        pytest.param(
            "",
            "obj = other = C()\nexternal(type(obj))\n",
            "unresolved",
            id="chained-assignment-type",
        ),
        pytest.param(
            "    def __new__(cls):\n        external(cls)\n        return object.__new__(cls)\n",
            "C()\n",
            "unresolved",
            id="new-receiver-escape",
        ),
        pytest.param(
            "    def __new__(cls):\n        external(cls.__mro__)\n        return object.__new__(cls)\n",
            "C()\n",
            "unresolved",
            id="new-receiver-mro",
        ),
        pytest.param(
            "    def __new__(cls): return object.__new__(cls)\n",
            "object = external\nC()\n",
            "unresolved",
            id="new-shadowed-allocator",
        ),
        pytest.param(
            "    @staticmethod\n    def __dict__(): pass\n",
            "external(C.__dict__)\n",
            "unresolved",
            id="declared-data-descriptor",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "C().expose()\n",
            "resolved",
            id="immediate-instance-classmethod-call",
        ),
        pytest.param(
            "    @classmethod\n    def expose(cls): pass\n",
            "getattr(C(), 'expose')()\n",
            "resolved",
            id="getattr-classmethod-call",
        ),
        pytest.param(
            "    @staticmethod\n    def mro(): pass\n",
            "C.mro()\n",
            "resolved",
            id="declared-mro-method",
        ),
        pytest.param(
            "    @staticmethod\n    def __subclasses__(): pass\n",
            "C.__subclasses__()\n",
            "resolved",
            id="declared-subclasses-method",
        ),
        pytest.param(
            "    def __new__(cls): return object.__new__(cls)\n",
            "C()\n",
            "resolved",
            id="new-object-allocator",
        ),
        pytest.param(
            "    def __new__(cls): return super().__new__(cls)\n",
            "C()\n",
            "resolved",
            id="new-super-allocator",
        ),
        pytest.param(
            "    @classmethod\n    def build(cls):\n        cls.g()\n        return cls()\n"
            "    @staticmethod\n    def g(): pass\n",
            "C.build()\n",
            "resolved",
            id="ordinary-classmethod",
        ),
        pytest.param(
            "    def attr(self): pass\n",
            "value = C.attr\nname = C.attr.__name__\n",
            "resolved",
            id="plain-read",
        ),
        pytest.param(
            "    @classmethod\n    def build(cls):\n"
            "        def inner(cls, __class__): external(cls, __class__)\n"
            "        inner(None, None)\n",
            "C.build()\n",
            "resolved",
            id="shadowed-implicit-receivers",
        ),
        pytest.param(
            "    def inspect(self): return __class__.__name__, super().__repr__()\n",
            "C().inspect()\n",
            "resolved",
            id="ordinary-class-cell-and-super",
        ),
    ],
)
def test_local_class_receiver_escape(tmp_path, resolution, methods, setup, expected):
    write(
        tmp_path,
        {
            "use.py": "class C:\n    def f(self): pass\n"
            + methods
            + setup
            + "def use(): return C.f(None)\n"
        },
    )
    graph = extract_symbol_graph(tmp_path, resolution_mode=resolution, fail_fast=True)
    (call,) = rows(graph, "calls", "C.f")
    assert call["resolution"] == expected
    if expected == "resolved":
        (target,) = call["candidates"]
        assert graph["symbol_lookup"][target]["qualified_name"] == "C.f"
    else:
        assert call["candidates"] == [] and call["to"] == "C.f"


@pytest.mark.parametrize("resolution", ["strict", "permissive"])
def test_cached_local_class_proof_rechecks_escape_edit(
    tmp_path, monkeypatch, resolution
):
    from unittest.mock import Mock

    from chunker.boundary import adapter

    root, cache = tmp_path / "src", tmp_path / "cache"
    cls = "class C:\n    def f(self): pass\n"
    use = "def use(): return C.f(None)\n"
    write(root, {"use.py": cls + use, "other.py": "def unrelated(): pass\n"})
    opts = {"incremental": True, "cache_dir": cache, "resolution_mode": resolution}

    def call(ir):
        (edge,) = [
            e for e in ir["edges"] if e["type"] == "calls" and e["reference"] == "C.f"
        ]
        return edge

    assert call(extract_boundary_ir(root, **opts))["resolution"] == "resolved"
    write(root, {"use.py": cls + "external.configure(C.__mro__[0])\n" + use})
    reparse = Mock(wraps=adapter._extract_file_cache_record)
    monkeypatch.setattr(adapter, "_extract_file_cache_record", reparse)
    edited = extract_boundary_ir(root, **opts)
    reparse.assert_called_once()
    assert reparse.call_args.args[0] == root / "use.py"
    reparse.reset_mock()
    assert extract_boundary_ir(root, **opts) == edited
    reparse.assert_not_called()
    assert extract_boundary_ir(root, resolution_mode=resolution) == edited
    assert call(edited)["resolution"] == "unresolved"
    assert call(edited)["candidates"] == []


@pytest.mark.parametrize("resolution", ["strict", "permissive"])
def test_pre_fix_python_cache_records_are_not_reused(tmp_path, monkeypatch, resolution):
    """Records from Python fact version 48, before #890, refill once."""
    from unittest.mock import Mock

    from chunker.boundary import adapter
    from chunker.call_resolution import facts, py_scope

    root, cache = tmp_path / "src", tmp_path / "cache"
    use = (
        "class C:\n    def f(self): pass\n"
        "external.configure(C.__mro__[0])\n"
        "def use(): return C.f(None)\n"
    )
    write(root, {"use.py": use, "other.py": "def unrelated(): pass\n"})
    opts = {"incremental": True, "cache_dir": cache, "resolution_mode": resolution}

    def call(ir):
        (edge,) = [
            e for e in ir["edges"] if e["type"] == "calls" and e["reference"] == "C.f"
        ]
        return edge

    with monkeypatch.context() as before:
        # The version 48 analyzer kept the class shape after a reflective read.
        before.setitem(facts.CALL_RESOLUTION_FACT_VERSIONS, "python", "48")
        before.setattr(py_scope, "_safe_class_use", lambda *args: True)
        assert call(extract_boundary_ir(root, **opts))["resolution"] == "resolved"
    reparse = Mock(wraps=adapter._extract_file_cache_record)
    monkeypatch.setattr(adapter, "_extract_file_cache_record", reparse)
    warm = extract_boundary_ir(root, **opts)
    assert sorted(c.args[0].name for c in reparse.call_args_list) == [
        "other.py",
        "use.py",
    ]
    reparse.reset_mock()
    assert extract_boundary_ir(root, **opts) == warm
    reparse.assert_not_called()
    assert extract_boundary_ir(root, resolution_mode=resolution) == warm
    assert call(warm)["resolution"] == "unresolved"
    assert call(warm)["candidates"] == []


def test_instance_tracing_is_linear_in_shared_spellings(tmp_path, monkeypatch):
    """Tracing ``type(x)`` does not rescan every ``x`` in the file per use."""
    from chunker.call_resolution import py_scope

    counts = []
    lookup = py_scope._Analysis.lookup

    def counted(self, *args, **kwargs):
        counts[-1] += 1
        return lookup(self, *args, **kwargs)

    monkeypatch.setattr(py_scope._Analysis, "lookup", counted)
    for n in (40, 80):
        counts.append(0)
        functions = "".join(
            f"def g{i}():\n    x = C()\n    return type(x).__name__\n" for i in range(n)
        )
        root = tmp_path / str(n)
        write(root, {"m.py": "class C:\n    def f(self): pass\n" + functions})
        extract_symbol_graph(root)
    assert counts[1] <= 2.2 * counts[0], counts


def test_dependency_read_through_intermediate_store_receiver(tmp_path):
    write(
        tmp_path,
        {
            "pkg/__init__.py": "",
            "pkg/m.py": "def inner(): pass\n",
            "other.py": "def leaf(): pass\n",
            "use.py": "import pkg.m as ns\ndef use(value): ns.inner.leaf = value\n",
        },
    )
    graph = extract_symbol_graph(tmp_path)
    (inner,) = rows(graph, "dependencies", "inner")
    facts = extract_symbol_facts_for_file(tmp_path / "use.py", tmp_path)
    reads = facts["scope_facts"]["reads"][inner["from"]]
    assert [(row[0], row[3]) for row in reads["inner"]] == [("member", "ns.inner")]
    assert "leaf" not in reads
    # The existing module writer guard withholds the intermediate target.
    assert inner["resolution"] == "unresolved"
    assert rows(graph, "dependencies", "leaf")[0]["candidates"] == []


def test_class_scope_import_is_invisible_to_method(tmp_path):
    write(
        tmp_path,
        {
            "target.py": "def run(): pass\n",
            "use.py": "class C:\n    import target as ns\n    def use(self): return ns.run()\n",
        },
    )
    graph = extract_symbol_graph(tmp_path)
    assert rows(graph, "calls", "ns.run")[0]["candidates"] == []
    scope = extract_symbol_facts_for_file(tmp_path / "use.py", tmp_path)["scope_facts"]
    (site,) = scope["import_sites"]
    assert site[0] == "class" and site[4] == "ns"
    source = (tmp_path / "use.py").read_bytes()
    assert (
        source[site[5] : site[6]] == b"import target as ns"
        and source[site[9] : site[10]] == b"ns"
    )


@pytest.mark.parametrize(
    ("suffix", "source", "old_version"),
    [
        ("py", "def use(obj): return obj.f()\n", "47"),
        ("ts", "export function use(obj) { return obj.f(); }\n", "33"),
    ],
)
@pytest.mark.parametrize("damage", ["version", "occurrence", "symlink", "mode"])
def test_default_corrupt_qualifier_record_reparses(
    tmp_path, monkeypatch, suffix, source, old_version, damage
):
    import json
    from chunker.boundary import adapter
    from chunker.boundary.cache import load_cache_index

    root, cache = tmp_path / "src", tmp_path / "cache"
    name = f"use.{suffix}"
    write(root, {name: source})
    options = {"incremental": True, "cache_dir": cache}
    cold = extract_boundary_ir(root, **options)
    key = load_cache_index(cache).records[name]
    path = cache / (key.replace(":", "_") + ".json")
    record = json.loads(path.read_bytes())
    scope = record["symbol_facts"]["scope_facts"]
    if damage == "version":
        scope["version"] = old_version
    elif damage == "symlink":
        scope["collected_through_symlink"] = True
    elif damage == "mode":
        scope["includes_bare_calls"] = True
    else:
        scope["reads"] = {"x": {"f": [["member", 4, 2, "o.f"]]}}
    path.write_text(json.dumps(record))
    from unittest.mock import Mock

    reparse = Mock(wraps=adapter._extract_file_cache_record)
    monkeypatch.setattr(adapter, "_extract_file_cache_record", reparse)
    assert extract_boundary_ir(root, **options) == cold
    reparse.assert_called_once()
    reparse.reset_mock()
    assert extract_boundary_ir(root, **options) == cold
    reparse.assert_not_called()


def test_default_mode_is_identical_to_explicit_name(tmp_path):
    source = tmp_path / "src"
    write(
        source,
        {
            "svc.py": "def f(): pass\n",
            "use.py": "import svc\ndef use(): return svc.f()\n",
            "x.ts": "export function other(){}\n",
        },
    )
    assert extract_symbol_graph(source) == extract_symbol_graph(
        source, call_resolution="name"
    )
    cold = extract_boundary_ir(source)
    opts = {"cache_dir": tmp_path / "cache", "incremental": True}
    assert (
        cold
        == extract_boundary_ir(source, call_resolution="name")
        == extract_boundary_ir(source, **opts)
    )
    assert (
        cold
        == extract_boundary_ir(source, **opts)
        == extract_boundary_ir(source, force_rebuild=True, **opts)
    )
