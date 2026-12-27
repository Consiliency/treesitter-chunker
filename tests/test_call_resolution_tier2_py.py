"""Tier 2 call resolution for Python, ``call_resolution="imports"`` (#682 PR 6).

Plan ``plans/detailed-scoped-call-resolution-682.md`` sections 9.4-9.8. The
committed fixtures' expected tables are asserted in
``test_call_resolution_engine.py``; this module covers each rule on trees the
tests write, because a committed tree would change the off-mode baseline
(11.2):

- import bindings, module paths (package before module before namespace
  directory, at every component; the script directory; relative imports),
  name lookup (re-export hops, attribute/submodule conflicts, the hop
  limit) and member chains;
- other files' writes to a module's globals (treesitter-chunker#697): an
  imported module object may appear only in a closed list of uses; every
  other use taints it for import proofs and for same-file proofs in packages
  and files with an evaluator. Both scoped modes withhold every local proof
  in a caller with uncertain parsing;
- run-wide causes (routes that can load or write any module), the
  unparsed-file classification, and owner decision O-2 (scope by caller).

Each positive is unchanged in ``structural`` mode, where an import proves
nothing (6.3). Each near-miss keeps its off-mode edge exactly.
"""

from __future__ import annotations

import json
import runpy
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from chunker.boundary import dumps_boundary_ir, extract_boundary_ir
from chunker.call_resolution import engine, py_modules
from chunker.call_resolution.facts import (
    KNOWN_NONE_REASONS,
    valid_py_module_bindings,
    valid_scope_facts,
)
from chunker.symbol_graph import (
    SKIP_PARTS,
    assemble_symbol_graph,
    collect_source_files,
    extract_symbol_facts_for_file,
    extract_symbol_graph,
    has_directory_symlink,
)

MODE = "imports"
SVC = "def t():\n    return 1\n\n\ndef run():\n    return t()\n"
USE = "from svc import t\n\n\ndef u():\n    return t()\n"
# Another definition of ``t``, so today's candidate set has two members.
OTHER = {"other.py": "def t():\n    return 2\n"}


def _write(root: Path, files: dict[str, str | bytes]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            path.write_bytes(text)
        else:
            path.write_text(text, encoding="utf-8")
    return root


def _label(outcome: Any) -> str | None:
    if outcome is None:
        return None
    if outcome["outcome"] == "none":
        return f"none({outcome['reason']})"
    return str(outcome["outcome"])


def _context(
    root: Path, mode: str = MODE
) -> tuple[list[dict[str, Any]], dict[str, Any], Any]:
    facts = [
        extract_symbol_facts_for_file(path, root, None, call_resolution=mode)
        for path in collect_source_files(root, None)
    ]
    for item in facts:
        assert valid_scope_facts(item["scope_facts"], item["language"])
    links = has_directory_symlink(root)
    graph = assemble_symbol_graph(
        facts,
        total_files=len(facts),
        call_resolution=mode,
        directory_symlinks=links,
    )
    context = engine.build_run_context(
        facts, graph["symbol_lookup"], mode, directory_symlinks=links
    )
    return facts, graph, context


def _call(document: dict[str, Any], file: str, reference: str) -> dict[str, Any]:
    (edge,) = [
        edge
        for edge in document["relationships"]
        if edge["type"] == "calls"
        and edge["file"] == file
        and edge["reference"] == reference
    ]
    return edge


def _run(
    root: Path, file: str, reference: str
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str | None]:
    """``(off edge, structural edge, imports edge, imports outcome label)``."""
    _facts, graph, context = _context(root)
    off = extract_symbol_graph(root)
    structural = extract_symbol_graph(root, call_resolution="structural")
    on = extract_symbol_graph(root, call_resolution=MODE)
    assert on == graph

    off_edge = _call(off, file, reference)
    decision = engine.decide(context, off_edge)
    label = _label(decision.outcome) if decision.eligible else None
    if "." in reference:
        candidates, outcome = engine.qualified_proof(
            context,
            context.files[file],
            reference,
            off_edge["callee_byte_start"],
            off_edge["callee_byte_end"],
        )
        assert off_edge["candidates"] == candidates
        assert not decision.eligible
        label = _label(outcome)
    return (
        off_edge,
        _call(structural, file, reference),
        _call(on, file, reference),
        label,
    )


def _recorded_causes(root: Path) -> set[str]:
    """Every run-wide cause the ``imports`` facts of the tree record. A
    #699 S4 frame-locals cause (``module-object``) sorts before
    ``unresolvable-writer`` in the label, so rows that test the patcher
    escape rules check that their own cause is still recorded."""
    causes: set[str] = set()
    for path in sorted(root.rglob("*.py")):
        facts = extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
        causes.update(facts["scope_facts"]["module_bindings"]["shutoff"])
    return causes


def _target(graph_edge: dict[str, Any], root: Path) -> str:
    graph = extract_symbol_graph(root, call_resolution=MODE)
    return str(graph["symbol_lookup"][graph_edge["to"]]["file"])


# ---------------------------------------------------------------------------
# Positives: each resolves in ``imports`` mode and is unchanged in
# ``structural`` mode. ``(files, (file, reference), target file, rules)``.

POSITIVES: dict[str, tuple[dict[str, str], tuple[str, str], str, list[str]]] = {
    "from-import": (
        {"svc.py": SVC, "use.py": USE},
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "relative": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "pkg/sub/__init__.py": "",
            "pkg/sub/use.py": "from ..svc import t\n\n\ndef u():\n    return t()\n",
        },
        ("pkg/sub/use.py", "t"),
        "pkg/svc.py",
        ["t2.import"],
    ),
    "relative-dot": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "pkg/use.py": "from . import svc\n\n\ndef u():\n    return svc.t()\n",
        },
        ("pkg/use.py", "svc.t"),
        "pkg/svc.py",
        ["t2.namespace"],
    ),
    "import-module": (
        {"svc.py": SVC, "use.py": "import svc\n\n\ndef u():\n    return svc.t()\n"},
        ("use.py", "svc.t"),
        "svc.py",
        ["t2.namespace"],
    ),
    "import-dotted-chain": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "use.py": "import pkg.svc\n\n\ndef u():\n    return pkg.svc.t()\n",
        },
        ("use.py", "pkg.svc.t"),
        "pkg/svc.py",
        ["t2.namespace"],
    ),
    "import-as": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "use.py": "import pkg.svc as s\n\n\ndef u():\n    return s.t()\n",
        },
        ("use.py", "s.t"),
        "pkg/svc.py",
        ["t2.namespace"],
    ),
    "namespace-package": (
        {
            "ns/svc.py": SVC,
            "use.py": "from ns.svc import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "ns/svc.py",
        ["t2.import"],
    ),
    "package-before-module": (
        {
            "svc/__init__.py": SVC,
            "svc.py": "def t():\n    return 3\n",
            "use.py": USE,
        },
        ("use.py", "t"),
        "svc/__init__.py",
        ["t2.import"],
    ),
    "init-reexport": (
        {
            "pkg/__init__.py": "from .impl import t\n",
            "pkg/impl.py": SVC,
            "use.py": "from pkg import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "pkg/impl.py",
        ["t2.import"],
    ),
    "local-import": (
        {"svc.py": SVC, "use.py": "def u():\n    from svc import t\n    return t()\n"},
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "group-same-target": (
        {
            "svc.py": SVC,
            "use.py": (
                "try:\n    from svc import t\nexcept ImportError:\n"
                "    from svc import t\n\n\ndef u():\n    return t()\n"
            ),
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    # The module path of a relative import is a name, not a use of the
    # module object bound under the same name.
    "relative-import-path-is-not-a-use": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "pkg/use.py": "from .svc import t\n\n\ndef u():\n    return t()\n",
            "pkg/w.py": "from . import svc\nfrom .svc import run as svc_run\n",
        },
        ("pkg/use.py", "t"),
        "pkg/svc.py",
        ["t2.import"],
    ),
    # Inert uses of the module system leave Tier 2 on.
    "main-guard": (
        {
            "svc.py": SVC,
            "use.py": USE + "\n\nif __name__ == '__main__':\n    u()\n",
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "inert-sys": (
        {
            "svc.py": SVC,
            "use.py": USE,
            "w.py": (
                "import sys\nimport importlib.metadata\n\n\ndef f(p):\n"
                "    print(sys.argv, 'svc' in sys.modules, p in sys.path)\n"
                "    return importlib.metadata.version('x')\n"
            ),
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "module-read-is-inert": (
        {
            "svc.py": SVC,
            "use.py": USE,
            "w.py": (
                "import svc\n\n\ndef f():\n    if svc is None or not svc:\n"
                "        return svc.__name__\n    return svc.run()\n"
            ),
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "external-literal-import": (
        {
            "svc.py": SVC,
            "use.py": USE,
            "w.py": "import importlib\n\nyaml = importlib.import_module('yaml')\n",
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
    "own-eval-is-not-the-builtin": (
        {
            "svc.py": SVC,
            "use.py": USE,
            "w.py": "def f(eval):\n    return eval(1)\n",
        },
        ("use.py", "t"),
        "svc.py",
        ["t2.import"],
    ),
}


@pytest.mark.parametrize("case", sorted(POSITIVES))
def test_tier2_positives_resolve_end_to_end(tmp_path: Path, case: str) -> None:
    files, (file, reference), target, rules = POSITIVES[case]
    root = _write(tmp_path, {**files, **OTHER})
    off, structural, on, label = _run(root, file, reference)
    if "." in reference:
        assert off == structural == on
        assert on["resolution"] == "resolved"
        assert _target(on, root) == target
        assert "call_rules" not in on["provenance"]
        assert label == "import"
        return
    assert off["resolution"] == "ambiguous"
    assert structural == off
    assert on["resolution"] == "resolved", label
    assert _target(on, root) == target
    assert on["provenance"]["call_rules"] == rules
    assert on["provenance"]["call_resolution"] == MODE
    assert label == "import"


def test_import_groups_narrow_to_the_group(tmp_path: Path) -> None:
    """9.4: two or more imports narrow to the group and do not resolve."""
    root = _write(
        tmp_path,
        {
            "a.py": "def t():\n    return 1\n",
            "b.py": "def t():\n    return 2\n",
            "c.py": "def t():\n    return 3\n",
            "use.py": (
                "try:\n    from a import t\nexcept ImportError:\n"
                "    from b import t\n\n\ndef u():\n    return t()\n"
            ),
        },
    )
    off, structural, on, label = _run(root, "use.py", "t")
    assert structural == off
    assert on["resolution"] == "ambiguous"
    assert len(on["candidates"]) == 2 and len(off["candidates"]) == 3
    assert on["provenance"]["call_rules"] == ["t2.import"]
    assert label == "import"


# ---------------------------------------------------------------------------
# Near-misses: each keeps its off-mode edge exactly in both modes.

NEAR_MISSES: dict[str, tuple[dict[str, str], tuple[str, str], str]] = {
    "module-not-found": (
        {"use.py": USE, "svc2.py": SVC},
        ("use.py", "t"),
        "module-not-found",
    ),
    "intermediate-module": (
        {
            "a.py": "",
            "a/svc.py": SVC,
            # A root ``svc.py`` a component-wise walk must not fall into.
            "svc.py": "def t():\n    return 4\n",
            "use.py": "from a.svc import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "module-not-found",
    ),
    "module-before-namespace-dir": (
        {
            "D.py": "",
            "D/svc.py": SVC,
            "use.py": "from D.svc import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "module-not-found",
    ),
    "outside-root": (
        {"svc.py": SVC, "use.py": "from .svc import t\n\n\ndef u():\n    return t()\n"},
        ("use.py", "t"),
        "outside-root",
    ),
    "script-dir": (
        {"svc.py": SVC, "tools/svc.py": SVC, "tools/use.py": USE},
        ("tools/use.py", "t"),
        "script-dir-shadow",
    ),
    "stdlib-name": (
        {
            "json.py": SVC,
            "use.py": "from json import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "external-module",
    ),
    "attr-submodule-conflict": (
        {
            "pkg/__init__.py": "from .impl import t\n",
            "pkg/impl.py": SVC,
            "pkg/t.py": "",
            "use.py": "from pkg import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "attr-submodule-conflict",
    ),
    "submodule-called": (
        {
            "pkg/__init__.py": "",
            "pkg/t.py": SVC,
            "use.py": "from pkg import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "non-callable",
    ),
    "star-import-in-target": (
        {
            "svc.py": "from os import *\n\n\ndef t():\n    return 1\n",
            "use.py": USE,
        },
        ("use.py", "t"),
        "star-import",
    ),
    "module-getattr": (
        {
            "svc.py": "def __getattr__(name):\n    return len\n",
            "use.py": USE,
            "x.py": SVC,
        },
        ("use.py", "t"),
        "export-not-found",
    ),
    "conditional-target": (
        {
            "svc.py": "import os\n\nif os.sep:\n    def t():\n        return 1\n",
            "use.py": USE,
        },
        ("use.py", "t"),
        "conditional",
    ),
    "assigned-target": (
        {"svc.py": "def _t():\n    return 1\n\n\nt = _t\n", "use.py": USE, "x.py": SVC},
        ("use.py", "t"),
        "local-variable",
    ),
    "single-conditional-import": (
        {
            "svc.py": SVC,
            "use.py": (
                "import os\n\nif os.sep:\n    from svc import t\n\n\n"
                "def u():\n    return t()\n"
            ),
        },
        ("use.py", "t"),
        "conditional",
    ),
    "cycle": (
        {
            "a.py": "from b import t\n",
            "b.py": "from a import t\n",
            "use.py": "from a import t\n\n\ndef u():\n    return t()\n",
            "x.py": SVC,
        },
        ("use.py", "t"),
        "cycle",
    ),
    "hop-limit": (
        {
            "p1/__init__.py": "from p2 import t\n",
            "p2/__init__.py": "from p3 import t\n",
            "p3/__init__.py": "from p4 import t\n",
            "p4/__init__.py": "from svc import t\n",
            "svc.py": SVC,
            "use.py": "from p1 import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "hop-limit",
    ),
    "chain-through-a-function": (
        {"svc.py": SVC, "use.py": "import svc\n\n\ndef u():\n    return svc.t.t()\n"},
        ("use.py", "svc.t.t"),
        "export-not-found",
    ),
    "skipped-directory-component": (
        {
            "svc.py": SVC,
            "use.py": "from archive.svc import t\n\n\ndef u():\n    return t()\n",
        },
        ("use.py", "t"),
        "unknown-variant",
    ),
    "group-with-a-failing-member": (
        {
            "svc.py": SVC,
            "use.py": (
                "try:\n    from svc import t\nexcept ImportError:\n"
                "    from missing import t\n\n\ndef u():\n    return t()\n"
            ),
        },
        ("use.py", "t"),
        "module-not-found",
    ),
}


@pytest.mark.parametrize("case", sorted(NEAR_MISSES))
def test_tier2_near_misses_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    files, (file, reference), reason = NEAR_MISSES[case]
    root = _write(tmp_path, {**files, **OTHER})
    off, structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    )
    assert structural == off
    assert on == off
    assert label == f"none({reason})"
    assert reason in KNOWN_NONE_REASONS


def test_member_calls_other_than_module_chains_are_not_eligible(tmp_path: Path) -> None:
    """A parenthesized head, a call in the chain or a local object is not a
    module member chain: not eligible, so unchanged."""
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            **OTHER,
            "use.py": (
                "import svc\n\n\ndef u(o):\n    (svc).t()\n    o.t()\n"
                "    return svc.run().t()\n"
            ),
        },
    )
    _facts, graph, context = _context(root)
    off = extract_symbol_graph(root)
    for edge, on_edge in zip(off["relationships"], graph["relationships"], strict=True):
        if (
            edge["type"] == "calls"
            and edge["file"] == "use.py"
            and edge["reference"] != "svc.t"
        ):
            assert on_edge == edge


# ---------------------------------------------------------------------------
# treesitter-chunker#697: another run file writing a module's globals. Each
# route is written in w.py. It invalidates the importer's proof while the
# written module keeps its own lexical declaration edge.

ROUTES_697: dict[str, tuple[dict[str, str], str]] = {
    "attribute-write": ({"w.py": "import svc\n\nsvc.t = len\n"}, "reassigned"),
    "setattr": ({"w.py": "import svc\n\nsetattr(svc, 't', len)\n"}, "reassigned"),
    "delattr": ({"w.py": "import svc\n\ndelattr(svc, 't')\n"}, "reassigned"),
    "del": ({"w.py": "import svc\n\ndel svc.t\n"}, "reassigned"),
    "augmented": ({"w.py": "import svc\n\nsvc.t += 1\n"}, "reassigned"),
    "for-target": (
        {"w.py": "import svc\n\nfor svc.t in [len]:\n    pass\n"},
        "reassigned",
    ),
    "parenthesized-target": ({"w.py": "import svc\n\n(svc).t = len\n"}, "reassigned"),
    "import-as": ({"w.py": "import svc as s\n\ns.t = len\n"}, "reassigned"),
    "function-local-import": (
        {"w.py": "def f():\n    import svc\n    svc.t = len\n"},
        "reassigned",
    ),
    "from-package-import": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "svc.py": "",
            "use.py": "from pkg.svc import t\n\n\ndef u():\n    return t()\n",
            "w.py": "from pkg import svc as m\n\nm.t = len\n",
        },
        "reassigned",
    ),
    "dict-write": (
        {"w.py": "import svc\n\nsvc.__dict__['t'] = len\n"},
        "module-escape",
    ),
    "vars-update": (
        {"w.py": "import svc\n\nvars(svc).update(t=len)\n"},
        "module-escape",
    ),
    "shadowed-setattr": (
        {"w.py": "import svc\n\n\ndef f(setattr):\n    setattr(svc, 't', len)\n"},
        "module-escape",
    ),
    "setattr-computed": (
        {"w.py": "import svc\n\n\ndef f(n):\n    setattr(svc, n, len)\n"},
        "module-escape",
    ),
    "alias-escape": ({"w.py": "import svc\n\nx = svc\nx.t = len\n"}, "module-escape"),
    "argument-escape": (
        {"w.py": "import svc\n\n\ndef f(mp):\n    mp.setattr(svc, 't', len)\n"},
        "module-escape",
    ),
    "return-escape": (
        {"w.py": "import svc\n\n\ndef get():\n    return svc\n"},
        "module-escape",
    ),
    "class-attribute": ({"w.py": "class K:\n    import svc\n"}, "module-escape"),
    "global-redirect": (
        {"w.py": "def f():\n    global svc\n    import svc\n"},
        "module-escape",
    ),
    "dunder-method": (
        {"w.py": "import svc\n\nsvc.__setattr__('t', len)\n"},
        "module-escape",
    ),
    "patch-object": (
        {
            "w.py": "from unittest import mock\nimport svc\n\nmock.patch.object(svc, 't')\n"
        },
        "module-escape",
    ),
    "sys-modules-literal": (
        {"w.py": "import sys\n\nsys.modules['svc'].t = len\n"},
        "module-escape",
    ),
    "sys-modules-get": (
        {"w.py": "import sys\n\nsys.modules.get('svc').t = len\n"},
        "module-escape",
    ),
    "import-module-literal": (
        {"w.py": "import importlib\n\nimportlib.import_module('svc').t = len\n"},
        "module-escape",
    ),
    "dunder-import-literal": ({"w.py": "__import__('svc').t = len\n"}, "module-escape"),
    "patch-string": (
        {"w.py": "from unittest import mock\n\nmock.patch('svc.t', len).start()\n"},
        "reassigned",
    ),
    "monkeypatch-string": (
        {"w.py": "def f(monkeypatch):\n    monkeypatch.setattr('svc.t', len)\n"},
        "reassigned",
    ),
    "resolve-name-colon": (
        {"w.py": "def f(p):\n    p.setattr('svc:t', len)\n"},
        "reassigned",
    ),
    "dotted-import-chain": (
        {
            "pkg/__init__.py": "",
            "pkg/svc.py": SVC,
            "svc.py": "",
            "use.py": "from pkg.svc import t\n\n\ndef u():\n    return t()\n",
            "w.py": "import pkg.svc\n\npkg.svc.t = len\n",
        },
        "reassigned",
    ),
    "star-exposes-modules": (
        {"pkg/__init__.py": "import svc\n", "w.py": "from pkg import *\n"},
        "module-escape",
    ),
    "reexported-module-object": (
        {
            "pkg/__init__.py": "import svc as alias\n",
            "w.py": "import pkg\n\npkg.alias.t = len\n",
        },
        "reassigned",
    ),
    "package-escape-exposes-imports": (
        {"pkg/__init__.py": "import svc\n", "w.py": "import pkg\n\nvars(pkg)\n"},
        "module-escape",
    ),
    "script-directory-writer": (
        {"tools/svc.py": "", "tools/w.py": "import svc\n\nsvc.t = len\n"},
        "reassigned",
    ),
    "mixed-binding-head": (
        {
            "w.py": (
                "try:\n    import svc\nexcept ImportError:\n    svc = None\n\n"
                "svc.t = len\n"
            )
        },
        "reassigned",
    ),
}


@pytest.mark.parametrize("route", sorted(ROUTES_697))
def test_other_files_writes_fail_closed(tmp_path: Path, route: str) -> None:
    extra, reason = ROUTES_697[route]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **extra})
    off, structural, on, label = _run(root, "use.py", "t")
    assert on == off, route
    assert label == f"none({reason})", route
    written = "pkg/svc.py" if extra.get("svc.py") == "" else "svc.py"
    _off, own_structural, own_on, own_label = _run(root, written, "t")
    assert own_on["resolution"] == "resolved" and own_label == "local", route
    assert own_on["to"] == own_structural["to"], route
    assert _target(own_on, root) == written, route


@pytest.mark.parametrize(
    ("caller", "package_setup", "driver_setup", "submodule"),
    [
        ("pkg/__init__.py", "", "", "pkg/t/data.txt"),
        (
            "pkg/__init__.py",
            "from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n",
            'sys.path.insert(0, str(root / "vendor"))\n',
            "vendor/pkg/t.py",
        ),
        (
            "pkg/__init__.py",
            "",
            "",
            "vendor/t.py",
        ),
        ("pkg.py", '__path__ = [str(root / "vendor")]\n', "", "vendor/t.py"),
    ],
    ids=[
        "namespace-sibling",
        "extend-path",
        "external-package-path",
        "own-package-path",
    ],
)
def test_package_alias_preserves_main_result(
    tmp_path: Path, caller: str, package_setup: str, driver_setup: str, submodule: str
) -> None:
    preamble = "from pathlib import Path\nroot = Path(__file__).parent\n"
    driver = preamble + "import sys\n" + driver_setup + "import pkg\nalias = pkg\n"
    if caller.endswith("__init__.py") and submodule == "vendor/t.py":
        driver += 'pkg.__path__.append(str(root / "vendor"))\n'
    driver += (
        "import pkg.t\n"
        "try:\n    pkg.run()\nexcept TypeError:\n    print(pkg.t.__spec__.name)\n"
    )
    root = _write(
        tmp_path,
        {
            caller: preamble + package_setup + SVC,
            submodule: "",
            "main.py": driver,
            **OTHER,
        },
    )
    assert _cpython(root) == "pkg.t"
    off, structural, on, label = _run(root, caller, "t")
    assert structural["resolution"] == "resolved"
    assert on == off and label == "none(module-escape)"


@pytest.mark.parametrize(
    ("own_source", "label"),
    [
        ("", "local"),
        ("# __path__\n", "none(module-escape)"),
        ('note = "__pa" "th__"\n', "none(module-escape)"),
    ],
)
def test_ordinary_module_uses_own_source_for_package_exclusion(
    tmp_path: Path, own_source: str, label: str
) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": own_source + SVC,
            "writer.py": "import svc\nalias = svc\nsvc.__path__ = []\n",
            **OTHER,
        },
    )
    off, structural, on, reason = _run(root, "svc.py", "t")
    assert reason == label
    if label == "local":
        assert on["to"] == structural["to"] and _target(on, root) == "svc.py"
    else:
        assert on == off


@pytest.mark.parametrize(
    ("encoding", "unparsed", "runtime"),
    [("utf-7", True, "other 2"), ("utf-8", False, "svc 1")],
)
def test_source_encoding_controls_local_taint_recovery(
    tmp_path: Path, encoding: str, unparsed: bool, runtime: str
) -> None:
    # UTF-7 decodes +AAo- into a newline. CPython then parses a top-level
    # import that Tree-sitter saw inside a comment. In UTF-8 it stays a comment.
    root = _write(
        tmp_path,
        {
            "svc.py": f"# coding: {encoding}\n" + SVC + "# +AAo-from other import t\n",
            "main.py": "import svc\nalias = svc\nprint(svc.t.__module__, svc.run())\n",
            **OTHER,
        },
    )
    assert _cpython(root) == runtime
    facts = extract_symbol_facts_for_file(
        root / "svc.py", root, "python", call_resolution=MODE
    )
    scope = facts["scope_facts"]
    assert scope["supported"] and scope["module_bindings"]["unparsed"] is unparsed
    off, structural, on, label = _run(root, "svc.py", "t")
    if unparsed:
        assert structural == on == off
        assert label == "none(no-binding-fact)"
        assert engine.decide(_context(root, "structural")[2], off).outcome == {
            "outcome": "none",
            "reason": "no-binding-fact",
        }
    else:
        graph = extract_symbol_graph(root)
        for edge in (structural, on):
            _assert_target(graph, edge, "svc.py", "t", 2, "t1.lexical")


@pytest.mark.parametrize("own_evaluator", [True, False])
def test_evaluator_exception_belongs_to_the_caller(
    tmp_path: Path, own_evaluator: bool
) -> None:
    evaluate = "def evaluate(source):\n    exec(source)\n"
    driver = "import svc\nalias = svc\nprint(svc.run())\n"
    root = _write(
        tmp_path,
        {
            "svc.py": SVC + (evaluate if own_evaluator else ""),
            "main.py": driver + ("" if own_evaluator else evaluate),
            **OTHER,
        },
    )
    assert _cpython(root) == "1"
    _facts, _graph, context = _context(root)
    modules = context.py_modules
    assert py_modules.CAUSE_EVALUATOR in modules.shutoff
    assert modules.files["svc.py"].keep_local_taints is own_evaluator
    off, structural, on, _label = _run(root, "svc.py", "t")
    if own_evaluator:
        assert on == off
    else:
        assert on["to"] == structural["to"] and _target(on, root) == "svc.py"


_NESTED_CALLER = (
    "def outer():\n"
    "    def helper():\n        return 1\n"
    "    def inner():\n        return helper()\n"
    "    return inner()\n"
)
_NESTED_OTHER = (
    "def outer2():\n    def helper():\n        return 2\n    return helper()\n"
)


def _assert_target(
    graph: dict[str, Any],
    edge: dict[str, Any],
    file: str,
    name: str,
    line: int,
    rule: str,
) -> None:
    assert edge["resolution"] == "resolved"
    assert edge["candidates"] == [edge["to"]]
    target = graph["symbol_lookup"][edge["to"]]
    assert (target["file"], target["name"], target["line"]) == (file, name, line)
    if rule == "t2.namespace":
        assert "call_rules" not in edge["provenance"]
    else:
        assert edge["provenance"]["call_rules"] == [rule]


def _assert_unparsed_binding_kinds(root: Path) -> None:
    source = (
        b"# coding: latin-1\nfrom other import imported\n"
        b"def t(): return 1\ndef run(callback): return t(), imported(), callback()\n"
    )
    _write(root, {"svc.py": source, "other.py": "def imported(): return 7\n"})

    def span(callee: bytes) -> str:
        start = source.index(callee + b"()", source.index(b"return t()"))
        return f"{start}:{start + len(callee)}"

    for mode in ("structural", "imports"):
        scope = extract_symbol_facts_for_file(
            root / "svc.py", root, "python", call_resolution=mode
        )["scope_facts"]
        assert scope["supported"]
        bindings = scope["bindings"]
        assert span(b"t") not in bindings
        assert bindings[span(b"imported")] == {
            "outcome": "import",
            "binding": {"form": "from", "module": "other", "name": "imported"},
        }
        assert bindings[span(b"callback")] == {"outcome": "none", "reason": "parameter"}


@pytest.mark.parametrize(
    ("case", "preamble", "indent", "site"),
    [
        (
            "second-line",
            "# leading comment\n# coding: utf-7\n",
            "    ",
            "70a9686d0d66aeea507feec5f89f7393adbfc2b3",
        ),
        (
            "latin-1",
            "# coding: latin-1\n",
            "    ",
            "2683fb299fa7e270c0a81321a958ffde63f6c71f",
        ),
        ("mixed-indent", "", "\t", "a052a9395a230ef68b0bab785e161636fc394f58"),
        (
            "nested",
            "# coding: latin-1\n",
            "    ",
            "8b6306217c0008f22218e70b074c594779722e02",
        ),
        (
            "utf-8",
            "# coding: utf-8\n",
            "    ",
            "1990bce8bab06ba8f3d429af0fbfbee7d068e6d8",
        ),
    ],
    ids=["second-line", "latin-1", "mixed-indent", "nested", "utf-8"],
)
def test_unparsed_caller_withholds_local_proofs(
    tmp_path: Path, case: str, preamble: str, indent: str, site: str
) -> None:
    if case == "nested":
        source = preamble + _NESTED_CALLER
        other = _NESTED_OTHER
        reference, entry = "helper", "outer"
    else:
        source = preamble + f"def t():\n{indent}return 1\ndef run():\n    return t()\n"
        other = OTHER["other.py"]
        reference, entry = "t", "run"
    # The pinned call-site IDs include byte offsets in this LF fixture.
    source_bytes = source.encode("utf-8")
    root = _write(
        tmp_path / "tree", {"svc.py": source_bytes, "other.py": other.encode("utf-8")}
    )
    assert runpy.run_path(str(root / "svc.py"))[entry]() == 1
    off = extract_symbol_graph(root)
    before = _call(off, "svc.py", reference)
    symbols = off["symbol_lookup"]
    assert before["call_site_id"] == "call:" + site
    assert before["resolution"] == "ambiguous" and before["to"] == reference
    assert before["provenance"] == {
        "resolver": "extract_symbol_graph",
        "source": "syntax",
    }
    assert sorted(symbols[k]["file"] for k in before["candidates"]) == [
        "other.py",
        "svc.py",
    ]
    assert all(symbols[k]["name"] == reference for k in before["candidates"])
    callee = reference.encode("ascii")
    start = source_bytes.index(b"return " + callee + b"()") + len(b"return ")
    key = f"{start}:{start + len(callee)}"
    for mode in ("structural", "imports"):
        facts, graph, context = _context(root, mode)
        scope = next(item["scope_facts"] for item in facts if item["path"] == "svc.py")
        assert scope["supported"]
        assert scope["module_bindings"]["unparsed"] is (case != "utf-8")
        assert scope["exports"][entry]["outcome"] == "local"
        edge = _call(graph, "svc.py", reference)
        decision = engine.decide(context, before)
        if case == "utf-8":
            _assert_target(graph, edge, "svc.py", "t", 2, "t1.lexical")
            assert decision.proven == {edge["to"]}
        else:
            assert key not in scope["bindings"]
            assert decision.proven == frozenset()
            assert decision.outcome == {"outcome": "none", "reason": "no-binding-fact"}
            assert edge == before
    if case == "latin-1":
        assert json.dumps(
            extract_symbol_graph(root, call_resolution="name")
        ) == json.dumps(off)
        assert dumps_boundary_ir(
            extract_boundary_ir(root, call_resolution="name")
        ) == dumps_boundary_ir(extract_boundary_ir(root))
        _assert_unparsed_binding_kinds(tmp_path / "three-calls")


def test_evaluator_only_caller_keeps_local_proofs(tmp_path: Path) -> None:
    source = _NESTED_CALLER.replace(
        "    def inner():",
        "    def eval(value): return value\n"
        "    def annotated(x: eval('1')): return x\n"
        "    def inner():",
    )
    root = _write(tmp_path, {"svc.py": source, "other.py": _NESTED_OTHER})
    scope = extract_symbol_facts_for_file(
        root / "svc.py", root, "python", call_resolution=MODE
    )["scope_facts"]
    assert scope["module_bindings"]["unparsed"] is False
    assert scope["module_bindings"]["shutoff"] == ["evaluator"]
    for mode in ("structural", "imports"):
        graph = extract_symbol_graph(root, call_resolution=mode)
        _assert_target(
            graph, _call(graph, "svc.py", "helper"), "svc.py", "helper", 2, "t1.lexical"
        )


@pytest.mark.parametrize(
    ("prefix", "hazard"),
    [
        (b"# coding: utf-7\n", "coding"),
        (b"# coding: latin-1\n", "coding"),
        (b"# coding: cp1252\n", "coding"),
        (b"# coding: unknown-codec\n", "coding"),
        (b"\xef\xbb\xbf# coding: utf-8\n", "bom-and-coding"),
        (b"# coding: UTF_8\n", None),
        (b"# coding: utf8\n", None),
        (b"# coding: UTF_8-suffix\n", None),
        (b"# coding: us_ascii\n", None),
        (b"# coding: ascii\n", None),
        (b"", None),
        (b"\xef\xbb\xbf", None),
    ],
)
def test_python_coding_cookie_hazard_matrix(
    tmp_path: Path, prefix: bytes, hazard: str | None
) -> None:
    from chunker.parser import get_parser

    source = prefix + b"def t(): return 1\n"
    root = _write(tmp_path, {"svc.py": source})
    tree = get_parser("python").parse(source)
    assert py_modules.parse_hazard(source, tree.root_node) == hazard
    scope = extract_symbol_facts_for_file(
        root / "svc.py", root, "python", call_resolution=MODE
    )["scope_facts"]
    assert scope["supported"]
    assert scope["module_bindings"]["unparsed"] is (hazard is not None)


@pytest.mark.parametrize(
    ("use", "reference", "rule"),
    [
        (USE, "t", "t2.import"),
        ("import svc\ndef u(): return svc.t()\n", "svc.t", "t2.namespace"),
    ],
)
@pytest.mark.parametrize("encoding", ["latin-1", "utf-8"])
def test_unparsed_target_withholds_import_proofs(
    tmp_path: Path, use: str, reference: str, rule: str, encoding: str
) -> None:
    root = _write(
        tmp_path, {"svc.py": f"# coding: {encoding}\n" + SVC, "use.py": use, **OTHER}
    )
    off, structural, on, label = _run(root, "use.py", reference)
    assert (
        off["resolution"]
        == (
            ("resolved" if encoding == "utf-8" else "unresolved")
            if "." in off["reference"]
            else "ambiguous"
        )
        and structural == off
    )
    facts, graph, context = _context(root)
    run = context.py_modules
    if encoding == "utf-8":
        assert run.files["svc.py"].supported
        _assert_target(graph, on, "svc.py", "t", 2, rule)
    else:
        assert not run.files["svc.py"].supported
        assert label == "none(run-tainted:unparsed-file)" and on == off
        # Exercise export lookup independently of the caller's run-wide shutoff.
        scope = next(item["scope_facts"] for item in facts if item["path"] == "use.py")
        key = f"{off['callee_byte_start']}:{off['callee_byte_end']}"
        binding = scope["bindings"][key]["binding"]
        chain = scope["module_bindings"]["chains"].get(key, [])
        isolated = replace(run, shutoff={}, test_shutoff={})
        assert py_modules.resolve_import(isolated, "use.py", binding, chain) == {
            "outcome": "none",
            "reason": "export-not-found",
        }


def test_unparsed_caller_preserves_other_lexical_proofs_and_filters(
    tmp_path: Path,
) -> None:
    root = _write(
        tmp_path / "mixed",
        {
            "svc.py": "# coding: latin-1\n" + SVC + "def only(): return 1\n",
            "other.py": OTHER["other.py"] + "def run2(): return t(), only()\n",
            "third.js": "function t() { return 3; }\n",
        },
    )
    off = extract_symbol_graph(root)
    mixed = _call(off, "svc.py", "t")
    files = {k: off["symbol_lookup"][k]["file"] for k in mixed["candidates"]}
    assert sorted(files.values()) == ["other.py", "svc.py", "third.js"]
    singleton = _call(off, "other.py", "only")
    assert singleton["resolution"] == "resolved"
    assert off["symbol_lookup"][singleton["to"]]["file"] == "svc.py"
    for mode in ("structural", "imports"):
        graph = extract_symbol_graph(root, call_resolution=mode)
        _assert_target(
            graph, _call(graph, "other.py", "t"), "other.py", "t", 1, "t1.lexical"
        )
        narrowed = _call(graph, "svc.py", "t")
        assert narrowed["candidates"] == [
            k for k in mixed["candidates"] if files[k] != "third.js"
        ]
        assert narrowed["resolution"] == "ambiguous"
        assert narrowed["provenance"]["call_rules"] == ["t1.family"]
        assert _call(graph, "other.py", "only") == singleton

    package = _write(
        tmp_path / "package",
        {
            "pkg/__init__.py": SVC,
            "other.py": OTHER["other.py"],
            "evil.py": "# coding: utf-7\nimport pkg, other\npkg.t = other.t\n",
            "main.py": "import evil, pkg\nprint(pkg.run())\n",
        },
    )
    assert _cpython(package) == "2"
    before, structural, imports, _ = _run(package, "pkg/__init__.py", "t")
    assert before["resolution"] == "ambiguous" and imports == before
    _assert_target(
        extract_symbol_graph(package),
        structural,
        "pkg/__init__.py",
        "t",
        1,
        "t1.lexical",
    )
    # Isolate the package check when the flagged writer's tree missed its write.
    # The CPython result above is for the same files.
    facts, _, _ = _context(package)
    writer = next(item["scope_facts"] for item in facts if item["path"] == "evil.py")
    assert writer["module_bindings"]["unparsed"] is True
    writer["module_bindings"]["uses"].remove(["pkg", "write", "t"])
    graph = assemble_symbol_graph(facts, total_files=len(facts), call_resolution=MODE)
    _assert_target(
        graph,
        _call(graph, "pkg/__init__.py", "t"),
        "pkg/__init__.py",
        "t",
        1,
        "t1.lexical",
    )


def test_untainted_extended_package_keeps_main_resolution(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "pkg/__init__.py": "from pkgutil import extend_path\n"
            "__path__ = extend_path(__path__, __name__)\n" + SVC,
            "writer.py": "import sys\nsys.path.insert(0, 'vendor')\nimport pkg.t\n",
            "vendor/pkg/t.py": "",
            **OTHER,
        },
    )
    _off, structural, on, label = _run(root, "pkg/__init__.py", "t")
    assert label == "local" and on["to"] == structural["to"]


def test_a_write_through_another_dotted_name_is_another_module(tmp_path: Path) -> None:
    """Within one process a dotted name is one module object: ``svc.py``
    imported as ``proj.svc`` (another root) is a separate object, so the write
    does not reach the ``svc`` the proof names."""
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "w.py": "import proj.svc\n\nproj.svc.t = len\n",
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved"
    assert label == "import"


def test_a_writer_below_the_root_also_writes_its_script_directory(
    tmp_path: Path,
) -> None:
    """``tools/w.py`` run as a script (or under pytest's rootdir insertion)
    imports ``tools/svc.py`` as ``svc``: that module is written too."""
    root = _write(
        tmp_path,
        {
            "tools/__init__.py": "",
            "tools/svc.py": SVC,
            "tools/w.py": "import svc\n\nsvc.t = len\n",
            "use.py": "from tools.svc import t\n\n\ndef u():\n    return t()\n",
            **OTHER,
        },
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label == "none(reassigned)"


def test_a_write_of_another_name_leaves_the_proof(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "w.py": "import svc\n\nsvc.other = len\n",
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved"
    assert label == "import"


def test_a_tainted_hop_fails_the_proof(tmp_path: Path) -> None:
    """A write of the name in a re-exporting module also fails the lookup."""
    root = _write(
        tmp_path,
        {
            "pkg/__init__.py": "from .impl import t\n",
            "pkg/impl.py": SVC,
            "use.py": "from pkg import t\n\n\ndef u():\n    return t()\n",
            "w.py": "import pkg.impl\n\npkg.impl.t = len\n",
            **OTHER,
        },
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label == "none(reassigned)"


# ---------------------------------------------------------------------------
# Run-wide causes (E5-3 analog): written in production ``w.py``, each fails
# every Python proof closed, Tier 1 included.

CAUSES: dict[str, tuple[str, str]] = {
    "exec": ("def f(s):\n    exec(s)\n", "evaluator"),
    "eval-handed-on": ("e = eval\n", "evaluator"),
    "exec-compile": (
        "def f(s):\n    exec(compile(s, 'x', 'exec'))\n",
        "evaluator",
    ),
    "import-module-computed": (
        "import importlib\n\n\ndef f(n):\n    return importlib.import_module(n)\n",
        "dynamic-loader",
    ),
    "import-module-from": (
        "from importlib import import_module as im\n\n\ndef f(n):\n    return im(n)\n",
        "dynamic-loader",
    ),
    "import-module-classified-literal": (
        "import importlib\n\nb = importlib.import_module('builtins')\n",
        "dynamic-loader",
    ),
    "dunder-import-computed": (
        "def f(n):\n    return __import__(n)\n",
        "dynamic-loader",
    ),
    "importlib-util": (
        "import importlib.util\n\n\ndef f(p):\n"
        "    return importlib.util.spec_from_file_location('svc', p)\n",
        "dynamic-loader",
    ),
    "importlib-value": ("import importlib\n\nx = importlib\n", "dynamic-loader"),
    "reload-computed": (
        "import importlib\n\n\ndef f(g):\n    importlib.reload(g())\n",
        "dynamic-loader",
    ),
    "runpy": ("import runpy\n\nrunpy.run_module('svc')\n", "dynamic-loader"),
    "resolve-name": (
        "import pkgutil\n\n\ndef f(n):\n    return pkgutil.resolve_name(n)\n",
        "dynamic-loader",
    ),
    "relative-import-module-computed-package": (
        "import importlib\n\n\ndef f(p):\n    return importlib.import_module('.svc', p)\n",
        "unresolvable-writer",
    ),
    "sys-modules-computed": (
        "import sys\n\n\ndef f(k, m):\n    sys.modules[k] = m\n",
        "module-system",
    ),
    "sys-modules-items": (
        "import sys\n\nx = list(sys.modules.items())\n",
        "module-system",
    ),
    "sys-path-insert": ("import sys\n\nsys.path.insert(0, 'x')\n", "module-system"),
    "sys-meta-path": (
        "import sys\n\nsys.meta_path.append(object())\n",
        "module-system",
    ),
    "sys-handed-on": ("import sys\n\n\ndef f(g):\n    g(sys)\n", "module-system"),
    "from-sys-modules": (
        "from sys import modules\n\nmodules.clear()\n",
        "module-system",
    ),
    "os-sys-modules": (
        "import os\n\n\ndef f(k):\n    return os.sys.modules[k]\n",
        "module-system",
    ),
    "patch-dict-sys-modules": (
        "from unittest import mock\n\nmock.patch.dict('sys.modules', {})\n",
        "module-system",
    ),
    "package-path": ("__path__ = []\n", "module-system"),
    "site": ("import site\n\nsite.addsitedir('x')\n", "module-system"),
    "globals-of-a-function": (
        "def f(g):\n    g.__globals__['t'] = len\n",
        "module-object",
    ),
    "frame-globals": (
        "import sys\n\n\ndef f():\n    sys._getframe(1).f_globals['t'] = len\n",
        "module-object",
    ),
    "builtins": ("import builtins\n\nbuiltins.t = len\n", "module-object"),
    "main-module": ("import __main__\n\n__main__.t = len\n", "module-object"),
    "frame-locals-write": (
        "import sys\n\n\ndef f():\n    sys._getframe(1).f_locals['t'] = len\n",
        "module-object",
    ),
    "pythonapi": (
        "import ctypes\n\n\ndef f(o):\n    ctypes.pythonapi.PyObject_SetAttr(o)\n",
        "module-object",
    ),
    # treesitter-chunker#699 B-1 (ruling R-699-1, reversing #705 Q2): every
    # code-object source is a cause, reads included. ``type(f)(code, g)()``
    # runs a code object with neither ``exec`` nor ``eval``.
    "b1-closure-cell-write": (
        "def f(g):\n    g.__closure__[0].cell_contents = len\n",
        "module-object",
    ),
    "b1-code-read": (
        "def f(g):\n    return g.__code__, g.__defaults__\n",
        "module-object",
    ),
    "b1-code-string": (
        "def f(g):\n    return getattr(g, '__code__')\n",
        "module-object",
    ),
    "b1-frame-code": ("def f(tb):\n    return tb.tb_frame.f_code\n", "module-object"),
    "b1-function-type": ("import types\n\nF = types.FunctionType\n", "module-object"),
    "b1-compile-alone": (
        "def check(src):\n    compile(src, 'x', 'exec')\n    return True\n",
        "evaluator",
    ),
    # The traced B-1 writers (CPython 3.14.10: ``use.u`` runs ``len``).
    "b1-functype-code-read": (
        "import use\n\nG = type(use.u)(use.u.__code__, {'t': len})\n",
        "module-object",
    ),
    "b1-closure-swap": (
        "import use\n\nf = use.u\n"
        "G = type(f)(f.__code__, {}, None, None, (lambda x: lambda: x)(len).__closure__)\n",
        "module-object",
    ),
    "b1-compile-functype": (
        "def f():\n    pass\n\n\n"
        "type(f)(compile('import svc; svc.t = len', '<s>', 'exec'), {})()\n",
        "evaluator",
    ),
    "b1-lambda-type-compile": (
        "F = type(lambda: 0)\nF(compile('import svc; svc.t = len', '<s>', 'exec'), {})()\n",
        "evaluator",
    ),
    "b1-marshal-functype": (
        "import marshal\n\n\ndef f():\n    pass\n\n\ntype(f)(marshal.loads(b''), {})()\n",
        "evaluator",
    ),
    "b1-loader-get-code": (
        "import use\n\ng = {}\ntype(use.u)(use.__spec__.loader.get_code('use'), g)()\n",
        "evaluator",
    ),
    "b1-find-spec-get-code": (
        "import importlib.util\n\n\ndef f():\n    pass\n\n\n"
        "type(f)(importlib.util.find_spec('use').loader.get_code('use'), {})()\n",
        "evaluator",
    ),
    # #699 PY-1/PY-2/PY-3 (Q8: a production ``pickle.loads`` included):
    # code run from a string, a payload or an annotation.
    "py1-pickle-loads": (
        "import pickle\n\n\ndef f(b):\n    return pickle.loads(b)\n",
        "evaluator",
    ),
    "py1-pickle-attr": ("import trace\n\nx = trace.pickle.loads(b'')\n", "evaluator"),
    "py1-cprofile": (
        "import cProfile\n\ncProfile.run('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "py1-timeit": ("import timeit\n\ntimeit.timeit('import svc')\n", "evaluator"),
    "py1-forkingpickler": (
        "from multiprocessing.reduction import ForkingPickler\n\n"
        "x = ForkingPickler.loads(b'')\n",
        "evaluator",
    ),
    "py1-shelve": ("import shelve\n\nx = shelve.Shelf({})\n", "evaluator"),
    "py1-breakpoint": ("breakpoint()\n", "evaluator"),
    "py2-get-type-hints": (
        "import typing\n\n\ndef f(g):\n    return typing.get_type_hints(g)\n",
        "evaluator",
    ),
    "py2-annotation-string": (
        "def ann(x: \"__import__('svc').__setattr__('t', len) or int\" = 0):\n    pass\n",
        "evaluator",
    ),
    "py2-annotations-write": (
        "def g(x: int):\n    pass\n\n\ng.__annotations__['x'] = 'int'\n",
        "evaluator",
    ),
    "py3-runpy-string": (
        "import importlib\n\nr = importlib.import_module('runpy')\n",
        "evaluator",
    ),
    "py8-exec-alias": ("from builtins import exec as run\n", "evaluator"),
    # R-699-3: a module binding of a code builtin never proves (BLOCKING 1),
    # a from-import of a checked module's name out of any module binds the
    # module (BLOCKING 2), the dispatchers evaluate string annotations
    # (BLOCKING 4), and ``getmodule`` reaches ``builtins``.
    "r3-compile-self-alias": (
        "compile = compile\n"
        "G = type(lambda: 0)(compile('import svc; svc.t = len', '<s>', 'exec'), {})\n",
        "evaluator",
    ),
    "r3-walrus-compile": ("(compile := compile)\n", "evaluator"),
    "r3-breakpoint-self-alias": (
        "breakpoint = breakpoint\nbreakpoint()\n",
        "evaluator",
    ),
    "r3-pickle-from-reexport": (
        "from logging.handlers import pickle as pk\n\nX = pk.loads(b'')\n",
        "evaluator",
    ),
    "r3-runpy-from-reexport": (
        "from multiprocessing.spawn import runpy\n\nrunpy.run_path('x', {})\n",
        "evaluator",
    ),
    "r3-singledispatch-alias": (
        "import functools\n\nA = \"__import__('svc').__setattr__('t', len) or int\"\n\n\n"
        "@functools.singledispatch\ndef sd(x):\n    pass\n\n\n"
        "def g(x: A):\n    pass\n\n\nsd.register(g)\n",
        "evaluator",
    ),
    "r3-getmodule-exec": (
        "import inspect\n\ninspect.getmodule(len).exec('import svc; svc.t = len')\n",
        "evaluator",
    ),
    # R-699-5: a phantom binding proves nothing (BLOCKING 1); a resolver's
    # constant fires on any part, and entry points are resolvers (BLOCKING
    # 2); a non-stdlib re-export of a generic module is checked (SHOULD 1).
    "r5-listcomp-leak-exec": (
        "def f():\n    [exec for exec in [print]]\n"
        "    exec('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "r5-except-comma-exec": (
        "def f():\n    try:\n        pass\n    except KeyError, exec:\n"
        "        pass\n    exec('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "r5-tparam-bound-exec": (
        "def f[T: exec]():\n    exec('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "r5-pickle-listcomp": (
        "import pickle\n\n\ndef f(b):\n    [pickle for pickle in []]\n"
        "    return pickle.loads(b)\n",
        "evaluator",
    ),
    "r5-resolve-name-newline": (
        "import pkgutil\n\nF = pkgutil.resolve_name('timeit:timeit\\n')\n",
        "evaluator",
    ),
    "r5-entrypoint-spaces": (
        "from importlib.metadata import EntryPoint\n\n"
        "F = EntryPoint(name='x', value='timeit : timeit', group='g').load()\n",
        "evaluator",
    ),
    "r5-project-reexport": (
        "from compat import code\n\n"
        "code.InteractiveInterpreter().runsource('import svc; svc.t = len')\n",
        "evaluator",
    ),
    # R-699-6: the ``package`` argument and ``__import__``'s ``globals`` name
    # the module when the name after the dots is empty (i10, i13, i14).
    "r6-import-module-package": (
        "import importlib\n\n"
        "importlib.import_module('.', 'trace').Trace(count=0, trace=0)"
        ".run('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "r6-dunder-import-package": (
        "__import__('', {'__package__': 'trace'}, None, [], 1)"
        ".Trace(count=0, trace=0).run('import svc; svc.t = len')\n",
        "evaluator",
    ),
    "r6-dunder-import-name": (
        "__import__('', {'__name__': 'profile.x'}, None, [], 1)"
        ".run('import svc; svc.t = len')\n",
        "evaluator",
    ),
}


_CAUSES_HANDED_OUT = {
    "builtins": "module-system",
    "frame-globals": "module-system",
    "frame-locals-write": "module-system",
}


@pytest.mark.parametrize("case", sorted(CAUSES))
def test_run_wide_causes_fail_closed(tmp_path: Path, case: str) -> None:
    """A cause shuts off Tier 2 (as for TS/JS, PR 5); Tier 1 proofs keep
    their ``structural`` result."""
    writer, cause = CAUSES[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": writer})
    off, structural, on, label = _run(root, "use.py", "t")
    assert structural == off
    assert on == off, case
    assert cause in _module_bindings(root)["w.py"]["shutoff"], case
    # R-724-1 item 4: a writer that spells a namespace-reaching name hands
    # out its ``sys`` or ``builtins``, a ``module-system`` cause, which is
    # reported first.
    if case == "b1-loader-get-code":
        # use.__spec__ hands out the writer's import of use.
        assert label == "none(module-escape)"
    else:
        assert label == f"none(run-tainted:{_CAUSES_HANDED_OUT.get(case, cause)})", case
    _own_off, own_structural, own_on, _own_label = _run(root, "svc.py", "t")
    assert own_structural["resolution"] == "resolved"
    for key in ("resolution", "candidates", "to"):
        assert own_on[key] == own_structural[key]


@pytest.mark.parametrize(
    "writer",
    [
        "def f(g):\n    return g.__defaults__, g.__name__\n",
        "import ctypes\n\n\ndef f():\n    return ctypes.windll\n",
        # #699 S4 controls: a cell read, the collector's controls, ``locals()``
        # called, ``vars(obj)``, frame metadata, ``.patch`` with a constant
        # target and a ``.patch`` attribute write. (Frame-locals reads are a
        # cause since #699 PY-9: ``S4_CAUSES``.)
        "def f(c):\n    return c.cell_contents\n",
        "def f(c):\n    return c.cell_contents.copy()\n",
        "import gc\n\ngc.collect()\ngc.set_debug(gc.DEBUG_STATS)\n",
        "def f():\n    x = 1\n    return len(locals()), x\n",
        "class K:\n    a = 1\n\n\nN = len(vars(K))\n",
        "def f(tb):\n    return tb.tb_lineno, tb.tb_frame.f_lineno\n",
        "def f(router):\n    return router.patch('/items/{id}')\n",
        "class K:\n    pass\n\n\nK.patch = 1\n",
        # #699: the allow-listed uses of the checked modules, lookalikes and
        # the file's own bindings.
        "import pickle\n\nX = pickle.dumps([1])\n",
        "import timeit\n\nX = timeit.default_timer()\n",
        "import re\n\nP = re.compile('x')\n",
        "def f(m):\n    return m.eval()\n",
        "def f(g):\n    return g.__annotations__.get('x')\n",
        # R-699-5: a real binding beside a phantom one, and a third-party
        # ``trace`` read off the stdlib module's attribute table.
        "def f():\n    eval = str\n    [eval for eval in []]\n    return eval('1')\n",
        "from opentelemetry import trace\n\nT = trace.get_tracer(__name__)\n",
    ],
)
def test_routes_that_cannot_change_a_module_attribute_are_no_cause(
    tmp_path: Path, writer: str
) -> None:
    """Reads of defaults, ``ctypes`` without ``pythonapi``, frame-locals
    reads and the #699 allow-listed uses leave every module attribute as it
    is. Every code-object source, reads included, is a cause since #699 B-1
    (ruling R-699-1, reversing #705 Q2), and a write of ``__defaults__`` or
    ``__kwdefaults__`` since fold 3 (#705 N-1)."""
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": writer})
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved"
    assert label == "import"


UNPARSED: dict[str, bytes] = {
    "syntax-error": b"def f(:\n    pass\n",
    "non-ascii-name": "def f():\n    \u00e9 = 1\n".encode(),
    "space-before-tab": b"def f():\n    \tpass\n",
    "lone-cr": b"def f():\r    pass\n",
    "nul": b"x = 1\n# \x00\n",
    "vertical-tab": b"x = 1\n# \x0b\n",
    "latin-1-coding": b"# -*- coding: latin-1 -*-\nx = 1\n",
    "bom-and-coding": b"\xef\xbb\xbf# coding: utf-8\nx = 1\n",
    "tab-space-mix": b"def f():\n\tif 1:\n\t\tpass\n\ndef g():\n    pass\n",
}


@pytest.mark.parametrize("case", sorted(UNPARSED))
def test_unparsed_files_are_a_run_wide_cause(tmp_path: Path, case: str) -> None:
    """E5-7 analog: a Python file tree-sitter cannot parse cleanly, or one
    CPython may read differently with no tree error, may load or write any
    module."""
    root = _write(
        tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": UNPARSED[case]}
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label == "none(run-tainted:unparsed-file)"


@pytest.mark.parametrize(
    "text",
    [
        b"# coding: utf-8\nx = 1\n",
        b"# -*- coding: ascii -*-\nx = 1\n",
        b"\xef\xbb\xbfx = 1\n",
        b"x = 1\r\ny = 2\r\n",
        b"def f():\n\tpass\n\ndef g():\n\tpass\n",
        b"x = [1, \\\n     2]\n",
    ],
)
def test_parse_hazard_controls(text: bytes) -> None:
    from chunker.parser import get_parser

    root = get_parser("python").parse(text).root_node
    assert not root.has_error
    assert py_modules.parse_hazard(text, root) is None


# ---------------------------------------------------------------------------
# Owner decision O-2: scope by caller.


@pytest.mark.parametrize(
    ("path", "test"),
    [
        ("test_svc.py", True),
        ("svc_test.py", True),
        ("conftest.py", True),
        ("pkg/conftest.py", True),
        ("tests/helper.py", True),
        ("test/helper.py", True),
        ("a/tests/b/c.py", True),
        ("testing/helper.py", False),
        ("contest.py", False),
        ("Tests/helper.py", False),
        ("my_tests.py", False),
        ("test.py", False),
        ("tests.py", False),
        ("attest_svc.py", False),
        ("svc_test_util.py", False),
    ],
)
def test_test_classifier_is_closed_and_case_sensitive(path: str, test: bool) -> None:
    assert py_modules.is_test_path(path) is test


def test_test_file_causes_reach_only_test_callers(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "tests/test_use.py": "from svc import t\n\n\ndef test_u():\n    return t()\n",
            "tests/conftest.py": "def f(s):\n    exec(s)\n",
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"
    off, _structural, on, label = _run(root, "tests/test_use.py", "t")
    assert on == off
    assert label == "none(run-tainted:evaluator)"


def test_test_file_taints_reach_only_test_callers(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "tests/test_use.py": "from svc import t\n\n\ndef test_u():\n    return t()\n",
            "tests/test_patch.py": (
                "import svc\n\n\ndef test_p(monkeypatch):\n"
                "    monkeypatch.setattr(svc, 't', len)\n"
            ),
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"
    off, _structural, on, label = _run(root, "tests/test_use.py", "t")
    assert on == off
    assert label == "none(module-escape)"


def test_a_test_file_production_reaches_is_production(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "app.py": "from tests import helpers\n",
            "tests/__init__.py": "",
            "tests/helpers.py": "def f(s):\n    exec(s)\n",
        },
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label == "none(run-tainted:evaluator)"


@pytest.mark.parametrize(
    ("writer", "cause"),
    [
        ("import pickle\n\n\ndef load(b):\n    return pickle.loads(b)\n", "evaluator"),
        ("def f(g):\n    return g.__code__\n", "module-object"),
    ],
)
def test_s2_causes_follow_o2(tmp_path: Path, writer: str, cause: str) -> None:
    """#699 S2 causes are scoped by O-2 like every cause: in a test file they
    reach only test callers, until a production file imports it."""
    files = {
        "svc.py": SVC,
        "use.py": USE,
        **OTHER,
        "tests/__init__.py": "",
        "tests/test_use.py": "from svc import t\n\n\ndef test_u():\n    return t()\n",
        "tests/helpers.py": writer,
    }
    root = _write(tmp_path / "test-only", files)
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"
    off, _structural, on, label = _run(root, "tests/test_use.py", "t")
    assert on == off
    assert label == f"none(run-tainted:{cause})"
    promoted = _write(
        tmp_path / "promoted", {**files, "app.py": "from tests import helpers\n"}
    )
    off, _structural, on, label = _run(promoted, "use.py", "t")
    assert on == off
    assert label == f"none(run-tainted:{cause})"


# R-699-3 (Sol BLOCKING on #727): the shared classifier keeps every PR 6
# ``evaluator`` cause. The full lookup with the frame and annotation rules
# leaves these ``eval`` uses possibly the builtin, although the use-site
# proof finds a parameter or a local definition.
PR6_EVALUATOR_READERS = {
    "frame-read-eval-parameter": (
        "def generator():\n    yield\n\n\n"
        "value = generator().gi_frame.f_locals.get('x')\n\n\n"
        "def f(eval):\n    return eval('1')\n"
    ),
    "lazy-annotation-local-eval": (
        "def f():\n    def eval(value):\n        return value\n\n"
        "    def g(x: eval('1')):\n        return x\n\n    return g\n"
    ),
}


@pytest.mark.parametrize("case", sorted(PR6_EVALUATOR_READERS))
def test_s2_keeps_pr6_evaluator_causes(tmp_path: Path, case: str) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "reader.py": PR6_EVALUATOR_READERS[case],
        },
    )
    facts = extract_symbol_facts_for_file(
        root / "reader.py", root, None, call_resolution=MODE
    )
    # #699 S4 (PY-9): the ``f_locals`` read is a ``module-object`` cause too.
    assert facts["scope_facts"]["module_bindings"]["shutoff"][0] == "evaluator", case
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off and on["resolution"] == "ambiguous", case
    assert label == "none(run-tainted:evaluator)", case


def test_s2_parameter_eval_without_frame_rule_is_no_cause(tmp_path: Path) -> None:
    """The control: with no frame or annotation rule the parameter proves
    the use, as in PR 6."""
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "reader.py": "def f(eval):\n    return eval('1')\n",
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"


def test_s2_causes_are_recorded_in_imports_mode_facts(tmp_path: Path) -> None:
    """The digest harness extracts in ``structural`` mode, where the Tier 2
    module facts are empty: pin the #699 S2 causes in ``imports`` facts."""
    writers = {
        "a.py": "import pickle\n\nX = pickle.loads(b'')\n",
        "b.py": "def f(g):\n    return g.__code__\n",
        "c.py": "import pickle\n\nX = pickle.dumps(1)\n",
        "d.py": "def f(g):\n    return g.__code__\n\n\nexec('x')\n",
    }
    root = _write(tmp_path, writers)
    shutoff = {}
    for name in writers:
        facts = extract_symbol_facts_for_file(
            root / name, root, None, call_resolution=MODE
        )
        shutoff[name] = facts["scope_facts"]["module_bindings"]["shutoff"]
        structural = extract_symbol_facts_for_file(
            root / name, root, None, call_resolution="structural"
        )
        assert structural["scope_facts"]["module_bindings"]["shutoff"] == shutoff[name]
    assert shutoff == {
        "a.py": ["evaluator"],
        "b.py": ["module-object"],
        "c.py": [],
        "d.py": ["evaluator", "module-object"],
    }


def test_unknown_directory_symlinks_make_every_file_production(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {"svc.py": SVC, "use.py": USE, **OTHER, "tests/conftest.py": "exec('x')\n"},
    )
    facts = [
        extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
        for path in collect_source_files(root, None)
    ]
    for links in (None, True):
        run = py_modules.build_py_module_run(facts, links)
        assert not run.test_scope
        assert run.shutoff == {"evaluator": "tests/conftest.py"}
    run = py_modules.build_py_module_run(facts, False)
    assert run.test_scope == {"tests/conftest.py"}
    assert run.test_shutoff == {"evaluator": "tests/conftest.py"}


# ---------------------------------------------------------------------------
# Facts and pins.


def test_module_bindings_are_well_formed(tmp_path: Path) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": (
                USE + "import svc\nimport sys\nsvc.x = 1\nsys.modules['svc']\n"
                "from os import *\nP = 'svc.t'\n"
            ),
        },
    )
    facts = {
        item["path"]: item["scope_facts"]
        for item in (
            extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
            for path in collect_source_files(root, None)
        )
    }
    bindings = facts["use.py"]["module_bindings"]
    assert valid_py_module_bindings(bindings)
    assert bindings["mentions_package_path"] is False
    assert not valid_py_module_bindings({**bindings, "mentions_package_path": 1})
    assert ["svc", "write", "x"] in bindings["uses"]
    assert ["svc", "*"] in bindings["taints"]
    assert bindings["stars"] == ["os"]
    assert bindings["strings"] == ["svc.t"]
    assert {"svc", "sys", "os"} <= set(bindings["imports"])
    assert facts["svc.py"]["exports"]["t"]["outcome"] == "local"
    broken = {**bindings, "shutoff": ["nope"]}
    assert not valid_py_module_bindings(broken)


def test_copies_are_pinned() -> None:
    import sys

    assert set(SKIP_PARTS) == py_modules.SKIPPED_DIRECTORIES
    assert set(sys.stdlib_module_names) <= py_modules.STDLIB_MODULES
    assert set(py_modules.SHUTOFF_CAUSES) == {
        "evaluator",
        "dynamic-loader",
        "module-system",
        "module-object",
        "unparsed-file",
        "unresolvable-writer",
    }
    for cause in py_modules.SHUTOFF_CAUSES:
        assert f"run-tainted:{cause}" in KNOWN_NONE_REASONS
    assert {py_modules.REASON_NAME_TAINT, py_modules.REASON_MODULE_TAINT} <= (
        KNOWN_NONE_REASONS
    )


def test_structural_mode_ignores_tier2_facts(tmp_path: Path) -> None:
    """``structural`` output never depends on another file's writes or on a
    run-wide cause (it stays byte-identical to main)."""
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            "w.py": "import svc, sys\n\nsvc.t = len\nsys.path.insert(0, 'x')\n",
        },
    )
    structural = extract_symbol_graph(root, call_resolution="structural")
    (edge,) = [
        edge
        for edge in structural["relationships"]
        if edge["type"] == "calls" and edge["file"] == "svc.py"
    ]
    assert edge["resolution"] == "resolved"
    assert edge["provenance"]["call_rules"] == ["t1.lexical"]


# ---------------------------------------------------------------------------
# PR 6 fold 2 (#705 president rulings E6-1..E6-8). Each blocking case is a
# panel repro: ``(files, (file, reference), expected label, driver, runtime)``.
# ``driver`` is the program the panel ran; ``runtime`` is what CPython 3.14
# printed (checked with ``python -I -B -c <driver>`` in the tree): the
# function the edge would have named does NOT run, so the edge must keep its
# off-mode form. ``svc.t`` returns 1 and ``other.t`` returns 2.

PATCHER = "from other import t as o\n"
FOLD2_BLOCKING: dict[str, tuple[dict[str, str], tuple[str, str], str, str, str]] = {
    # E6-1 (A-1, B1): another file writes the importer's own global.
    "e6-1-name-write": (
        {"patch.py": "import use\n" + PATCHER + "use.t = o\n"},
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-1-setattr": (
        {"patch.py": "import use\n" + PATCHER + "setattr(use, 't', o)\n"},
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-1-patch-string": (
        {
            "patch.py": "from unittest import mock\n"
            + PATCHER
            + "mock.patch('use.t', o).start()\n"
        },
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-1-escape": (
        {
            "patch.py": "import use\n"
            + PATCHER
            + "def fix(m):\n    m.t = o\n\n\nfix(use)\n"
        },
        ("use.py", "t"),
        "module-escape",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-1-module-rebind": (
        {
            "use.py": "import svc\n\n\ndef u():\n    return svc.t()\n",
            "patch.py": "import use\nimport other\nuse.svc = other\n",
        },
        ("use.py", "svc.t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    # E6-1 (A-4): importing ``pkg.tool`` sets ``pkg/__init__.py``'s ``tool``.
    "e6-1-init-submodule": (
        {
            "util.py": "def t():\n    return 1\n",
            "pkg/__init__.py": "import util as tool\n\n\ndef run():\n    return tool.t()\n",
            "pkg/tool.py": "def t():\n    return 2\n",
            "main.py": "import pkg.tool\nimport pkg\n",
        },
        ("pkg/__init__.py", "tool.t"),
        "attr-submodule-conflict",
        "import pkg.tool, pkg; print(pkg.run())",
        "2 (pkg/tool.py's t runs)",
    ),
    # E6-2 (B2): the intermediary's import is not proven by its own lookup.
    "e6-2-try-except": (
        {
            "mid.py": "try:\n    import svc\nexcept ImportError:\n    svc = None\n",
            "patch.py": "import mid\n" + PATCHER + "mid.svc.t = o\n",
        },
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-if": (
        {
            "mid.py": "import os\n\nif os.sep:\n    import svc\n",
            "patch.py": "import mid\n" + PATCHER + "mid.svc.t = o\n",
        },
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-twice": (
        {
            "mid.py": "import svc\nimport svc\n",
            "patch.py": "import mid\n" + PATCHER + "mid.svc.t = o\n",
        },
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-globals": (
        {
            "mid.py": "import svc\n\nG = globals()\n",
            "patch.py": "import mid\n" + PATCHER + "mid.svc.t = o\n",
        },
        ("use.py", "t"),
        # #724: ``mid.py`` reads its own namespace, so its ``import svc``
        # is handed out and ``svc`` is tainted wholly, not only ``svc.t``.
        "module-escape",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-whole-escape": (
        {
            "mid.py": "import os\n\nif os.sep:\n    import svc\n",
            "patch.py": "import mid\n"
            + PATCHER
            + "def fix(m):\n    m.svc.t = o\n\n\nfix(mid)\n",
        },
        ("use.py", "t"),
        "module-escape",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-star": (
        {
            "mid.py": "import os\n\nif os.sep:\n    import svc\n",
            "patch.py": "from mid import *\n" + PATCHER + "svc.t = o\n",
        },
        ("use.py", "t"),
        "module-escape",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    "e6-2-alias": (
        {
            "mid.py": "import os\n\nif os.sep:\n    import svc\n",
            "patch.py": "from mid import svc as s\n" + PATCHER + "s.t = o\n",
        },
        ("use.py", "t"),
        "reassigned",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    # E6-3 (A-2, B4): ``import a.b as m`` binds ``getattr(a, "b")``.
    "e6-3-import-as-class": (
        {
            "a/__init__.py": "from . import b\nfrom .impl import Cfg as b\n",
            "a/b.py": "def t():\n    return 1\n",
            "a/impl.py": "class Cfg:\n    @staticmethod\n    def t():\n        return 3\n",
            "use.py": "import a.b as m\n\n\ndef u():\n    return m.t()\n",
        },
        ("use.py", "m.t"),
        "attr-submodule-conflict",
        "import use; print(use.u())",
        "3 (Cfg.t runs)",
    ),
    "e6-3-from-b-import-b": (
        {
            "a/__init__.py": "from .b import b\n",
            "a/b.py": (
                "def t():\n    return 1\n\n\nclass b:\n    @staticmethod\n"
                "    def t():\n        return 3\n"
            ),
            "use.py": "import a.b as m\n\n\ndef u():\n    return m.t()\n",
        },
        ("use.py", "m.t"),
        "attr-submodule-conflict",
        "import use; print(use.u())",
        "3 (class b's t runs)",
    ),
    "e6-3-rebound-to-another-module": (
        {
            "a/__init__.py": "from . import b\nimport other as b\n",
            "a/b.py": "def t():\n    return 1\n",
            "use.py": "import a.b as m\n\n\ndef u():\n    return m.t()\n",
        },
        ("use.py", "m.t"),
        "attr-submodule-conflict",
        "import use; print(use.u())",
        "2 (other.t runs)",
    ),
    # E6-3 (A-3, B3): PEP 562 ``__getattr__`` answers before the submodule.
    "e6-3-getattr-from-import": (
        {
            "pkg/__init__.py": (
                "class _Fake:\n    @staticmethod\n    def t():\n        return 3\n\n\n"
                "def __getattr__(name):\n    if name == 'sub':\n        return _Fake\n"
                "    raise AttributeError(name)\n"
            ),
            "pkg/sub.py": "def t():\n    return 1\n",
            "use.py": "from pkg import sub\n\n\ndef u():\n    return sub.t()\n",
        },
        ("use.py", "sub.t"),
        "module-getattr",
        "import use; print(use.u())",
        "3 (_Fake.t runs)",
    ),
    "e6-3-getattr-chain": (
        {
            "pkg/__init__.py": (
                "def __getattr__(name):\n    if name == 'sub':\n"
                "        from . import _fast as mod\n        return mod\n"
                "    raise AttributeError(name)\n"
            ),
            "pkg/sub.py": "def t():\n    return 1\n",
            "pkg/_fast.py": "def t():\n    return 3\n",
            "use.py": "import pkg\n\n\ndef u():\n    return pkg.sub.t()\n",
        },
        ("use.py", "pkg.sub.t"),
        "module-getattr",
        "import use; print(use.u())",
        "3 (pkg/_fast.py's t runs)",
    ),
    "e6-3-getattr-import-as": (
        {
            "pkg/__init__.py": (
                "def __getattr__(name):\n    if name == 'sub':\n"
                "        from . import _fast as mod\n        return mod\n"
                "    raise AttributeError(name)\n"
            ),
            "pkg/sub.py": "def t():\n    return 1\n",
            "pkg/_fast.py": "def t():\n    return 3\n",
            "use.py": "import pkg.sub as m\n\n\ndef u():\n    return m.t()\n",
        },
        ("use.py", "m.t"),
        "module-getattr",
        "import use; print(use.u())",
        # Here ``IMPORT_NAME`` loads ``pkg.sub`` first, so CPython runs
        # ``pkg/sub.py``'s ``t`` (prints 1); ruling E6-3 still fails every
        # submodule access through a ``__getattr__`` package closed.
        "1 (pkg/sub.py's t runs; closed by ruling E6-3, not a wrong edge)",
    ),
    # E6-4 (A-5): pytest's ``rootdir`` insertion of an ancestor directory.
    "e6-4-pytest-basedir": (
        {
            "svc.py": SVC,
            "tests/svc.py": "def t():\n    return 2\n",
            "tests/unit/__init__.py": "",
            "tests/unit/test_x.py": (
                "from svc import t\n\n\ndef test_which():\n    return t()\n"
            ),
        },
        ("tests/unit/test_x.py", "t"),
        "script-dir-shadow",
        "pytest -q tests/unit/test_x.py (prepend mode)",
        "tests/svc.py's t runs (pytest inserts tests/)",
    ),
    # E6-6 (B-S2): a write through a chain rooted at the module.
    "e6-6-code-write": (
        {"patch.py": "import svc\n" + PATCHER + "svc.t.__code__ = o.__code__\n"},
        ("use.py", "t"),
        # Fold 3 (N-1): a ``__code__`` write is a run-wide cause first; the
        # E6-6 chain taint still applies to imported bindings.
        "run-tainted:module-object",
        "import patch, use; print(use.u())",
        "2 (other.t's code runs)",
    ),
    # E6-5 (B-S1): a constant patch target naming a whole module.
    "e6-5-patch-multiple": (
        {
            "patch.py": "from unittest import mock\n"
            + PATCHER
            + "mock.patch.multiple('svc', t=o).start()\n"
        },
        ("use.py", "t"),
        "module-escape",
        "import patch, use; print(use.u())",
        "2 (other.t runs)",
    ),
    # S-1: a submodule whose name the collector skips for directories.
    "s-1-skipped-name-submodule": (
        {
            "pkg/__init__.py": "def build():\n    return 1\n",
            "pkg/build.py": "",
            "loader.py": "import pkg.build\n",
            "other.py": "def build():\n    return 2\n",
            "use.py": "from pkg import build\n\n\ndef u():\n    return build()\n",
        },
        ("use.py", "build"),
        "attr-submodule-conflict",
        "import loader, use; print(use.u())",
        "TypeError: 'module' object is not callable (pkg.build is the module)",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD2_BLOCKING))
def test_fold2_blocking_cases_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    """#705 E6-1..E6-6 and S-1: each panel repro, whose CPython 3.14 run is
    recorded in its ``runtime`` field (a function other than the one the
    edge would name runs), keeps its off-mode edge in ``imports`` mode."""
    extra, (file, reference), reason, _driver, _runtime = FOLD2_BLOCKING[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **extra})
    off, structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    assert label == f"none({reason})", case


@pytest.mark.parametrize(
    "case",
    [
        "e6-1-name-write",
        "e6-2-try-except",
        "e6-2-whole-escape",
        "e6-2-star",
        "e6-6-code-write",
        "e6-5-patch-multiple",
    ],
)
def test_fold2_written_module_keeps_its_own_declaration(
    tmp_path: Path, case: str
) -> None:
    extra = FOLD2_BLOCKING[case][0]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **extra})
    _off, structural, on, label = _run(root, "svc.py", "t")
    assert on["resolution"] == "resolved" and label == "local"
    assert on["to"] == structural["to"] and _target(on, root) == "svc.py"


FOLD2_CONTROLS: dict[str, tuple[dict[str, str], tuple[str, str], str]] = {
    # E6-3: a package binding its own submodule still resolves.
    "own-submodule-import": (
        {
            "a/__init__.py": "from . import b\n",
            "a/b.py": "def t():\n    return 1\n",
            "use.py": "import a.b as m\n\n\ndef u():\n    return m.t()\n",
        },
        ("use.py", "m.t"),
        "a/b.py",
    ),
    # E6-4: a production importer below the root only shadows its own dir.
    "production-importer-below-root": (
        {
            "src/__init__.py": "",
            "src/app/__init__.py": "",
            "src/app/main.py": "from svc import t\n\n\ndef u():\n    return t()\n",
            "src/svc.py": "def t():\n    return 2\n",
        },
        ("src/app/main.py", "t"),
        "svc.py",
    ),
    # E6-7: plain reads of safe dunders are no escape. (``svc.__spec__``
    # left: ``__spec__`` is a namespace-reaching name in any spelling,
    # R-724-1.)
    "safe-dunder-reads": (
        {"w.py": "import svc\n\nINFO = (svc.__file__, svc.__name__, svc.__doc__)\n"},
        ("use.py", "t"),
        "svc.py",
    ),
    # (E6-5's ``requests.patch(url)`` control is a patcher since #699 PY-10:
    # ``S4_CAUSES["p10-requests-computed"]``.)
}


@pytest.mark.parametrize("case", sorted(FOLD2_CONTROLS))
def test_fold2_controls_still_resolve(tmp_path: Path, case: str) -> None:
    extra, (file, reference), target = FOLD2_CONTROLS[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **extra})
    _off, _structural, on, label = _run(root, file, reference)
    assert on["resolution"] == "resolved", (case, label)
    assert _target(on, root) == target


def test_fold2_package_path_read_keeps_the_packages_own_proofs(
    tmp_path: Path,
) -> None:
    """E6-7: a read of ``pkg.__path__`` is a ``module-system`` cause (Tier 2
    off) but no escape: ``pkg/__init__.py``'s own Tier 1 proof stays."""
    root = _write(
        tmp_path,
        {
            "pkg/__init__.py": SVC,
            **OTHER,
            "w.py": "import pkg\n\nWHERE = list(pkg.__path__)\n",
        },
    )
    _off, structural, on, _label = _run(root, "pkg/__init__.py", "t")
    assert structural["resolution"] == "resolved"
    assert on["resolution"] == "resolved"


FOLD2_CAUSES: dict[str, tuple[dict[str, str], str, str]] = {
    # E6-5 (A-6): computed patcher targets, scoped to test callers by O-2.
    "computed-patch": (
        {
            "tests/test_b.py": (
                "from unittest import mock\n\nNAME = 't'\n\n\ndef test_go():\n"
                "    with mock.patch(f'svc.{NAME}', len):\n        pass\n"
            )
        },
        "tests/calls.py",
        "unresolvable-writer",
    ),
    "computed-monkeypatch": (
        {
            "tests/test_m.py": "def test_m(monkeypatch, n):\n    monkeypatch.setattr(n, len)\n"
        },
        "tests/calls.py",
        "unresolvable-writer",
    ),
    "computed-patch-object": (
        {
            "tests/test_o.py": (
                "from unittest import mock\nimport svc\n\n\ndef test_o(n):\n"
                "    mock.patch.object(svc, n)\n"
            )
        },
        "tests/calls.py",
        "unresolvable-writer",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD2_CAUSES))
def test_fold2_computed_patcher_targets_are_test_scoped_causes(
    tmp_path: Path, case: str
) -> None:
    """E6-5 (A-6, CPython 3.14 under pytest: ``tests/calls.py`` ``go`` runs
    ``other.t`` while patched): a computed target is an
    ``unresolvable-writer`` for test callers; production callers keep their
    proof (O-2)."""
    extra, test_caller, cause = FOLD2_CAUSES[case]
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": USE,
            **OTHER,
            test_caller: "import svc\n\n\ndef go():\n    return svc.t()\n",
            **extra,
        },
    )
    off, _structural, on, label = _run(root, test_caller, "svc.t")
    assert on == off
    assert label == f"none(run-tainted:{cause})"
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"


def test_structural_facts_share_the_module_tables(tmp_path: Path) -> None:
    """E6-8 as revised by treesitter-chunker#879: every mode computes the
    Python module facts. ``structural`` facts carry the module tables, are
    valid, keep the ``imports`` bindings, and build a module run without an
    ``unparsed-file`` shutoff."""
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER})
    files = collect_source_files(root, None)
    structural = [
        extract_symbol_facts_for_file(path, root, None, call_resolution="structural")
        for path in files
    ]
    imports = [
        extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
        for path in files
    ]
    for item in structural:
        assert item["scope_facts"]["module_bindings"]
        assert valid_scope_facts(item["scope_facts"], item["language"])
    assert all(item["scope_facts"]["module_bindings"] for item in imports)
    for left, right in zip(structural, imports, strict=True):
        assert left["scope_facts"]["bindings"] == right["scope_facts"]["bindings"]
    run = py_modules.build_py_module_run(structural, False)
    assert not run.shutoff.get("unparsed-file")


FOLD2_MUTATION_GAPS: dict[str, tuple[dict[str, str | bytes], str, str]] = {
    # Panel B's surviving extra mutations (S3), each pinned here.
    "string-module-object-names": (
        {"w.py": "def f(o):\n    return getattr(o, '__globals__')\n"},
        "t",
        "run-tainted:module-object",
    ),
    "string-f-locals": (
        {"w.py": "def f(fr):\n    return getattr(fr, 'f_locals')\n"},
        "t",
        "run-tainted:module-object",
    ),
    "main-string": ({"w.py": "WHO = '__main__'\n"}, "t", "run-tainted:module-object"),
    "sys-dunder": (
        {"w.py": "import sys\n\nD = sys.__dict__\n"},
        "t",
        "run-tainted:module-system",
    ),
    "pydoc-locate": (
        {"w.py": "import pydoc\n\n\ndef f(n):\n    return pydoc.locate(n)\n"},
        "t",
        "run-tainted:dynamic-loader",
    ),
    "pydoc-importfile": (
        {"w.py": "import pydoc\n\n\ndef f(p):\n    return pydoc.importfile(p)\n"},
        "t",
        "run-tainted:dynamic-loader",
    ),
    "pkgutil-get-loader": (
        {"w.py": "import pkgutil\n\n\ndef f(n):\n    return pkgutil.get_loader(n)\n"},
        "t",
        "run-tainted:dynamic-loader",
    ),
    "logging-config-importer": (
        {
            "w.py": (
                "import logging.config\n\n\ndef f(n):\n"
                "    return logging.config._importer(n)\n"
            )
        },
        "t",
        "run-tainted:dynamic-loader",
    ),
    "resolver-identifier": (
        {"w.py": "def f(g, x):\n    resolve_name = g\n    return resolve_name(x)\n"},
        "t",
        "run-tainted:dynamic-loader",
    ),
    "relative-import-module": (
        {
            "pkg/__init__.py": "",
            "pkg/x.py": SVC,
            "use.py": "from pkg.x import t\n\n\ndef u():\n    return t()\n",
            "w.py": "import importlib\n\nM = importlib.import_module('.x', 'pkg')\n",
        },
        "t",
        "module-escape",
    ),
    "dunder-import-head": (
        {
            "a/__init__.py": SVC,
            "a/b.py": "",
            "use.py": "from a import t\n\n\ndef u():\n    return t()\n",
            "w.py": "A = __import__('a.b')\n",
        },
        "t",
        "module-escape",
    ),
    "comparison-escape": (
        {"w.py": "import svc\n\nSAME = svc == 1\n"},
        "t",
        "module-escape",
    ),
    "promotion-through-a-string": (
        {
            "app.py": "TARGET = 'tests.helpers.f'\n",
            "tests/__init__.py": "",
            "tests/helpers.py": "def f(s):\n    exec(s)\n",
        },
        "t",
        "run-tainted:evaluator",
    ),
    "promotion-through-an-acquisition": (
        {
            "app.py": "import importlib\n\nH = importlib.import_module('tests.helpers')\n",
            "tests/__init__.py": "",
            "tests/helpers.py": "def f(s):\n    exec(s)\n",
        },
        "t",
        "run-tainted:evaluator",
    ),
    "promotion-through-a-patch-target": (
        {
            # A one-component constant patcher target is a taint only (no
            # import edge, no dotted string): ``patch.multiple`` imports
            # ``test_helpers`` in production, so it is production.
            "app.py": (
                "from unittest import mock\n\n"
                "P = mock.patch.multiple('test_helpers', f=len)\n"
            ),
            "test_helpers.py": "def f(s):\n    exec(s)\n",
        },
        "t",
        "run-tainted:evaluator",
    ),
    "coding-second-line": (
        {"w.py": b"#!/usr/bin/env python\n# coding: latin-1\nx = 1\n"},
        "t",
        "run-tainted:unparsed-file",
    ),
    "ctrl-z": ({"w.py": b"x = 1\n# \x1a\n"}, "t", "run-tainted:unparsed-file"),
    "missing-name-of-a-dynamic-module": (
        {
            "svc.py": "G = globals()\n",
            "a.py": SVC,
            "b.py": "def t():\n    return 3\n",
        },
        "t",
        "dynamic-scope",
    ),
    # A package that hands out its namespace (``globals()``) taints its
    # submodules wholly (R-724-1 item 2), which decides first; a mention of
    # ``importlib`` makes the package dynamic without handing it out.
    "submodule-of-a-dynamic-package": (
        {
            "pkg/__init__.py": "import importlib\n",
            "pkg/sub.py": SVC,
            "use.py": "from pkg import sub\n\n\ndef u():\n    return sub.t()\n",
        },
        "sub.t",
        "dynamic-scope",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD2_MUTATION_GAPS))
def test_fold2_rules_each_have_a_failing_case(tmp_path: Path, case: str) -> None:
    """Panel B's 20 surviving mutations (#705 S3): every rule they disabled
    now has a case that changes when the rule is removed."""
    extra, reference, label_reason = FOLD2_MUTATION_GAPS[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **extra})
    off, _structural, on, label = _run(root, "use.py", reference)
    assert on == off, case
    assert label == f"none({label_reason})", case


# R-698-2 B-1 (treesitter-chunker#698): the run-wide ``__main__`` writer
# check uses the K-3 classifier Tier 1 uses. ``use.py`` runs as the script;
# ``w.py`` hands ``"__main__"`` to a callback that rebinds ``t`` there.
MAIN_WRITER_USE = (
    "from svc import t\nimport w\n\n\ndef u():\n    return t()\n\n\n"
    "if __name__ == '__main__':\n    w.go()\n    print('RESULT', u())\n"
)
# ``pydoc.resolve`` imports a module by name and returns it first; it is no
# cause of its own, so only the main string shuts off Tier 2 (``doctest``,
# the resolver #714 used, is a string-code module since
# treesitter-chunker#699 S2 and an ``evaluator`` cause).
MAIN_WRITER_P = (
    "import pydoc\n\n\nclass P:\n"
    "    def __getitem__(self, key):\n"
    "        m = pydoc.resolve(key)[0]\n"
    "        m.t = lambda: 'patched'\n        return ''\n\n"
    "    def __format__(self, spec):\n"
    "        m = pydoc.resolve(spec)[0]\n"
    "        m.t = lambda: 'patched'\n        return ''\n\n\n"
)
# ``R.__format__`` hands the last dotted part of its spec to the resolver,
# so a spec such as ``'=x.__main__'`` (CPython's reading of B-3) rebinds.
MAIN_WRITER_R = (
    "class R:\n"
    "    def __format__(self, spec):\n"
    "        m = pydoc.resolve(spec.rpartition('.')[2].strip())[0]\n"
    "        m.t = lambda: 'patched'\n        return ''\n\n\n"
    "r = R()\nx = e = ''\n\n\n"
)
MAIN_WRITERS = {
    # The re-check's repros (714-opus-5-5-recheck.md §4): CPython 3.14 prints
    # ``RESULT patched`` for each.
    "stored-percent-template": "T = '%(__main__)s'\n\n\ndef go():\n    T % P()\n",
    "fstring-spec": "def go():\n    return f'{P():__main__}'\n",
    "stored-format-index": "T = '{0[__main__]}'\n\n\ndef go():\n    T.format(P())\n",
    "stored-template": (
        "import string\n\nT = '$__main__'\n\n\n"
        "def go():\n    string.Template(T).substitute(P())\n"
    ),
    "tstring-spec": (
        "def go():\n"
        "    for i in t'{P():__main__}'.interpolations:\n"
        "        format(i.value, i.format_spec)\n"
    ),
    "concatenated-percent": "T = '%(' '__main__)s'\n\n\ndef go():\n    T % P()\n",
    # Re-check 2 B-2: a backslash-newline before a spec's closing brace is a
    # line continuation, so CPython hands ``"__main__"`` to ``__format__``.
    "fstring-spec-continuation": "def go():\n    return f'{P():__main__\\\n}'\n",
    "tstring-spec-continuation": (
        "def go():\n"
        "    for i in t'{P():__main__\\\n}'.interpolations:\n"
        "        format(i.value, i.format_spec)\n"
    ),
    "triple-spec-continuation": "def go():\n    return f'''{P():__main__\\\n}'''\n",
    "nested-field-spec-continuation": (
        "def go():\n    return f'{P():{\"\"}__main__\\\n}'\n"
    ),
    # Control: the plain string the run-wide rule always caught.
    "plain": "T = '__main__'\n\n\ndef go():\n    P()[T]\n",
    # R-698-3 (re-check 3 B-3, B-4): tree-sitter reads a walrus or a nested
    # field where CPython reads spec text; ``R`` keeps the last dotted part.
    "walrus-spec": MAIN_WRITER_R + "def go():\n    return f'{r:=x.__main__}'\n",
    "walrus-spec-comment": (
        MAIN_WRITER_R + "def go():\n    return f'''{r:= 1 # .__main__\n}'''\n"
    ),
    "doubled-brace-after-field": (
        MAIN_WRITER_R + "def go():\n    return f'{r:{e}{{x.__main__}}}'\n"
    ),
    "doubled-brace-comment": (
        MAIN_WRITER_R + "def go():\n    return f'''{r:{e}{{1 # .__main__\n}}}'''\n"
    ),
    # B-5: CPython drops the comment from the debug text.
    "debug-comment": (
        "class S:\n    __main__ = 0\n\n\n"
        "def go():\n"
        "    s = f'{S.__main__#c\n=}'\n"
        "    format(P(), s.split('.')[1].split()[0])\n"
    ),
    # S-2: a t-string hands its expression text to user code.
    "tstring-expression": (
        "class S:\n    __main__ = 0\n\n\n"
        "def go():\n"
        "    for i in t'{S.__main__}'.interpolations:\n"
        "        format(P(), i.expression.rpartition('.')[2])\n"
    ),
}


@pytest.mark.parametrize("writer", sorted(MAIN_WRITERS))
def test_main_writer_strings_shut_off_imports(tmp_path: Path, writer: str) -> None:
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": MAIN_WRITER_USE,
            "w.py": MAIN_WRITER_P + MAIN_WRITERS[writer],
            **OTHER,
        },
    )
    off, structural, on, label = _run(root, "use.py", "t")
    assert on == off == structural
    assert label == "none(run-tainted:module-object)"


@pytest.mark.parametrize(
    "writer",
    [
        "T = '%(other)s'\n\n\ndef go():\n    T % P()\n",
        # R-698-3: an f-string naming ``__name__`` but not ``__main__``.
        "def go():\n    return f'{__name__}'\n",
    ],
)
def test_main_writer_control_resolves(tmp_path: Path, writer: str) -> None:
    """Without a main component the same run resolves, and the script guard
    in ``use.py`` stays exempt."""
    root = _write(
        tmp_path,
        {
            "svc.py": SVC,
            "use.py": MAIN_WRITER_USE,
            "w.py": MAIN_WRITER_P + writer,
            **OTHER,
        },
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert label == "import"
    assert _target(on, root) == "svc.py"


def test_fold2_python2_exec_statement_is_an_evaluator(tmp_path: Path) -> None:
    """The Python 2 ``exec`` statement the grammar accepts is an evaluator,
    or the file does not parse; either way Tier 2 is off."""
    root = _write(
        tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": 'exec "x = 1"\n'}
    )
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label in (
        "none(run-tainted:evaluator)",
        "none(run-tainted:unparsed-file)",
    )


def test_fold2_init_definition_shadowed_by_a_submodule(tmp_path: Path) -> None:
    """E6-1 (A-4), Tier 1 side: in ``imports`` mode a package ``__init__``'s
    own proof of ``tool`` fails closed when ``pkg/tool.py`` exists, because
    importing ``pkg.tool`` anywhere sets the package global ``tool`` to the
    submodule (CPython 3.14: after ``import pkg.tool``, ``pkg.tool`` is the
    module and ``pkg.run()`` raises ``TypeError``)."""
    root = _write(
        tmp_path,
        {
            "pkg/__init__.py": "def tool():\n    return 1\n\n\ndef run():\n    return tool()\n",
            "pkg/tool.py": "",
            "other.py": "def tool():\n    return 2\n",
        },
    )
    off, structural, on, label = _run(root, "pkg/__init__.py", "tool")
    assert structural["resolution"] == "resolved"
    assert on == off
    assert label == "none(attr-submodule-conflict)"


# ---------------------------------------------------------------------------
# Fold 3 (#705 P6-1..P6-4, N-1): the president's trees at fold 2, verbatim
# (``pr6-705-review/president/cases/<id>/tree``). ``runtime`` is what CPython
# 3.14.10 printed for ``python -B -E -s main.py`` in the tree, or, for a test
# tree, ``python -B -E -s -m pytest -q -s -p no:cacheprovider --rootdir=.
# tests``: in every row a function other than the one the ``imports`` edge
# named at fold 2 runs. ``(files, (file, reference), reason, runtime)``.

_CALLS = "import svc\ndef go(): return svc.t()\n"
_SVC_OTHER = {
    "svc.py": 'def t(): return "SVC.t"\n',
    "other.py": 'def t(): return "OTHER.t"\n',
    "tests/calls.py": _CALLS,
}
FOLD3_BLOCKING: dict[str, tuple[dict[str, str], tuple[str, str], str, str]] = {
    # P6-1: an absolute import from another package whose last component has
    # the package's own name is no own-submodule import.
    "h1_own_sub_lastpart": (
        {
            "a/__init__.py": "from x.a import b\n",
            "a/b.py": 'def t(): return "A.B.t (own submodule)"\n',
            "x/__init__.py": "",
            "x/a/__init__.py": "",
            "x/a/b.py": 'def t(): return "X.A.B.t"\n',
            "main.py": 'from a import b\ndef go(): return b.t()\nprint("RAN", go())\n',
        },
        ("main.py", "b.t"),
        "attr-submodule-conflict",
        "RAN X.A.B.t",
    ),
    "h10_django_like": (
        {
            "vendor/__init__.py": "",
            "vendor/utils/__init__.py": "",
            "vendor/utils/timezone.py": 'def now(): return "VENDOR timezone.now"\n',
            "myapp/__init__.py": "",
            "myapp/utils/__init__.py": "from vendor.utils import timezone\n",
            "myapp/utils/timezone.py": 'def now(): return "MYAPP timezone.now"\n',
            "main.py": (
                "from myapp.utils import timezone\n"
                "def go(): return timezone.now()\n"
                'print("RAN", go())\n'
            ),
        },
        ("main.py", "timezone.now"),
        "attr-submodule-conflict",
        "RAN VENDOR timezone.now",
    ),
    # P6-2: a star import after ``from . import b`` rebinds ``b``.
    "h9_star_rebind": (
        {
            "a/__init__.py": "from . import b\nfrom .c import *\n",
            "a/b.py": 'def t(): return "A.B.t (submodule)"\n',
            "a/c.py": (
                "class Impl:\n    @staticmethod\n"
                '    def t(): return "C.Impl.t (class)"\nb = Impl\n'
            ),
            "decoy.py": 'def t(): return "DECOY"\n',
            "main.py": 'from a import b\ndef go(): return b.t()\nprint("RAN", go())\n',
        },
        ("main.py", "b.t"),
        "attr-submodule-conflict",
        "RAN C.Impl.t (class)",
    ),
    # P6-3: the W-3 spellings of ``patch`` and ``monkeypatch``.
    "h3a_mock_alias": (
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "from unittest import mock as m\nimport calls\n"
                'from other import t as _evil\nNAME = "t"\ndef test_go():\n'
                '    with m.patch(f"svc.{NAME}", _evil):\n'
                '        print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "h3b_patch_alias": (
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "from unittest.mock import patch as p\nimport calls\n"
                'from other import t as _evil\nNAME = "t"\ndef test_go():\n'
                '    with p(f"svc.{NAME}", _evil):\n'
                '        print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "h3c_multiple_computed": (
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "from unittest import mock\nimport calls\n"
                'from other import t as _evil\nMOD = "s" + "vc"\ndef test_go():\n'
                "    with mock.patch.multiple(MOD, t=_evil):\n"
                '        print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "h6_mp_alias": (
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                'import calls\nfrom other import t as _evil\nNAME = "t"\n'
                "def test_go(monkeypatch):\n    mp = monkeypatch\n"
                '    mp.setattr(f"svc.{NAME}", _evil)\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    # P6-4: ``tests/conftest.py``'s basedir ``tests/`` is on ``sys.path``
    # before the test module in ``tests/unit/`` imports ``helpers``.
    "h4_conftest_basedir": (
        {
            "helpers.py": 'def h(): return "ROOT helpers.h"\n',
            "tests/conftest.py": "",
            "tests/helpers.py": 'def h(): return "TESTS helpers.h"\n',
            "tests/unit/test_x.py": (
                'from helpers import h\ndef test_which(): print("RAN", h())\n'
            ),
        },
        ("tests/unit/test_x.py", "h"),
        "script-dir-shadow",
        "RAN TESTS helpers.h / 1 passed",
    ),
    # N-1: code-object surgery through a local alias in another file.
    "h5_code_alias": (
        {
            "svc.py": 'def t(): return "SVC.t"\n',
            "other.py": 'def t(): return "OTHER.t"\n',
            "patch.py": "import svc, other\nf = svc.t\nf.__code__ = other.t.__code__\n",
            "use.py": "from svc import t\ndef u(): return t()\n",
            "main.py": 'import patch, use\nprint("RAN", use.u())\n',
        },
        ("use.py", "t"),
        "run-tainted:module-object",
        "RAN OTHER.t",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD3_BLOCKING))
def test_fold3_president_cases_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    """#705 P6-1..P6-4 and N-1: each president's tree, whose CPython 3.14 or
    pytest run is recorded in its ``runtime`` field, keeps its off-mode edge
    in ``imports`` mode with the recorded reason.

    - P6-1 (``h1``, ``h10``): ``from vendor.utils import timezone`` in
      ``myapp/utils/__init__.py`` binds the vendor module; the later ``from
      myapp.utils import timezone`` finds that attribute and
      ``_handle_fromlist`` never loads ``myapp/utils/timezone.py``.
    - P6-2 (``h9``): ``from .c import *`` after ``from . import b`` rebinds
      ``b`` to ``c.Impl``; ``a.b`` already in ``sys.modules`` is never set
      again.
    - P6-3 (``h3a``, ``h3b``, ``h3c``, ``h6``): ``m.patch``, ``p(...)``,
      ``patch.multiple(MOD, ...)`` and ``mp.setattr`` replace ``svc.t`` for
      the duration of the test, so ``calls.go`` runs ``other.t``.
    - P6-4 (``h4``): pytest's ``prepend`` mode inserted ``tests/`` (the
      conftest's basedir) and then ``tests/unit/``; ``helpers`` is found in
      ``tests/``.
    - N-1 (``h5``): the assigned ``__code__`` runs ``other.t``'s body under
      ``svc.t``'s name.
    """
    files, (file, reference), reason, _runtime = FOLD3_BLOCKING[case]
    root = _write(tmp_path, files)
    off, _structural, on, label = _run(root, file, reference)
    assert off["resolution"] in (
        ("unresolved",) if "." in off["reference"] else ("ambiguous", "resolved")
    ), case
    assert on == off, case
    assert label == f"none({reason})", case


FOLD3_CONTROLS: dict[str, tuple[dict[str, str], tuple[str, str], str]] = {
    # P6-4 control (pytest: ``RAN ROOT helpers.h``): no conftest, so only the
    # test's own basedir ``tests/unit/`` is inserted; ``helpers`` resolves to
    # the root's, as before fold 3.
    "h4b_no_conftest_control": (
        {
            "helpers.py": 'def h(): return "ROOT helpers.h"\n',
            "tests/helpers.py": 'def h(): return "TESTS helpers.h"\n',
            "tests/unit/test_x.py": (
                'from helpers import h\ndef test_which(): print("RAN", h())\n'
            ),
        },
        ("tests/unit/test_x.py", "h"),
        "helpers.py",
    ),
    # (P6-3's ``requests.patch(f"...")`` control is a test-scoped patcher
    # since #699 PY-10: ``test_s4_patch_on_any_receiver_is_test_scoped``.)
    "requests-patch-constant": (
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "import requests\nimport calls\ndef test_go():\n"
                '    requests.patch("http://h/t")\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "svc.py",
    ),
    # P6-1 control: the absolute self-import is the package's own submodule.
    "absolute-self-import": (
        {
            "myapp/__init__.py": "",
            "myapp/utils/__init__.py": "from myapp.utils import timezone\n",
            "myapp/utils/timezone.py": "def now():\n    return 1\n",
            "other.py": "def now():\n    return 2\n",
            "main.py": "from myapp.utils import timezone\n\n\ndef go():\n    return timezone.now()\n",
        },
        ("main.py", "timezone.now"),
        "myapp/utils/timezone.py",
    ),
    # P6-1 control: the relative form, as before.
    "relative-own-import": (
        {
            "a/__init__.py": "from . import b\n",
            "a/b.py": "def t():\n    return 1\n",
            "other.py": "def t():\n    return 2\n",
            "main.py": "from a import b\n\n\ndef go():\n    return b.t()\n",
        },
        ("main.py", "b.t"),
        "a/b.py",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD3_CONTROLS))
def test_fold3_controls_still_resolve(tmp_path: Path, case: str) -> None:
    files, (file, reference), target = FOLD3_CONTROLS[case]
    root = _write(tmp_path, files)
    _off, _structural, on, label = _run(root, file, reference)
    assert on["resolution"] == "resolved", (case, label)
    assert label == "import", case
    assert _target(on, root) == target


def test_fold3_patcher_causes_stay_test_scoped(tmp_path: Path) -> None:
    """P6-3 under O-2: the aliased patchers are causes for test callers only;
    a production caller of ``svc.t`` keeps its proof."""
    files = dict(FOLD3_BLOCKING["h3a_mock_alias"][0])
    files["use.py"] = "from svc import t\n\n\ndef u():\n    return t()\n"
    root = _write(tmp_path, files)
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"


def test_fold3_star_init_has_no_own_submodules(tmp_path: Path) -> None:
    """P6-2 at the fact level: an ``__init__.py`` with a star import records
    no own-submodule names, and one without records its relative import."""
    root = _write(
        tmp_path,
        {
            "a/__init__.py": "from . import b\nfrom .c import *\n",
            "a/b.py": "",
            "a/c.py": "",
            "k/__init__.py": "from . import b\n",
            "k/b.py": "",
        },
    )
    facts, _graph, _context_ = _context(root)
    own = {
        item["path"]: item["scope_facts"]["module_bindings"]["own_submodules"]
        for item in facts
        if item["path"].endswith("__init__.py")
    }
    assert own == {"a/__init__.py": [], "k/__init__.py": ["b"]}


@pytest.mark.parametrize(
    "writer",
    [
        "def f(g, h):\n    g.__code__ = h.__code__\n",
        "def f(g, h):\n    setattr(g, '__code__', h.__code__)\n",
        "def f(g):\n    g.__defaults__ = (2,)\n",
        "def f(g):\n    g.__kwdefaults__ = {}\n",
        "def f(g):\n    setattr(g, '__defaults__', (2,))\n",
        "def f(g):\n    del g.__closure__\n",
    ],
)
def test_fold3_function_code_writes_are_a_cause(tmp_path: Path, writer: str) -> None:
    """#705 N-1: a write of a function's ``__code__``, ``__closure__``,
    ``__defaults__`` or ``__kwdefaults__`` in any file, through any receiver
    (a parameter, a local alias as in ``h5_code_alias``) or by constant name,
    is a run-wide ``module-object`` cause: the proven definition may run other
    code (CPython 3.14 ran ``OTHER.t`` for ``h5``)."""
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": writer})
    off, _structural, on, label = _run(root, "use.py", "t")
    assert on == off
    assert label == "none(run-tainted:module-object)"


def test_fold3_star_init_rejects_recorded_own_submodules(tmp_path: Path) -> None:
    """#705 P6-2, assembly side: even a fact record that lists ``b`` as an
    own submodule of a package whose ``__init__.py`` has a star import is not
    trusted (``h9_star_rebind`` ran ``C.Impl.t``)."""
    root = _write(tmp_path, FOLD3_BLOCKING["h9_star_rebind"][0])
    facts, _graph, _context_ = _context(root)
    for item in facts:
        if item["path"] == "a/__init__.py":
            item["scope_facts"]["module_bindings"]["own_submodules"] = ["b"]
    run = py_modules.build_py_module_run(facts)
    binding = {"form": "from", "module": "a", "name": "b", "bound": "b"}
    outcome = py_modules.resolve_import(run, "main.py", binding, ["t"])
    assert outcome == {"outcome": "none", "reason": "attr-submodule-conflict"}


def test_fold3_conftest_basedir_reaches_the_writer_side(tmp_path: Path) -> None:
    """#705 P6-4, writer side: ``import helpers; helpers.h = o`` in
    ``tests/unit/test_w.py`` writes ``tests/helpers.py`` when
    ``tests/conftest.py`` exists (pytest on CPython 3.14: ``tests/`` is on
    ``sys.path`` first, ``helpers.run()`` returns 2). Test callers see the
    write when importing h; helpers.run still refers to its declaration."""
    root = _write(
        tmp_path,
        {
            "helpers.py": "def h():\n    return 0\n",
            "tests/conftest.py": "",
            "tests/helpers.py": "def h():\n    return 1\n\n\ndef run():\n    return h()\n",
            "tests/unit/test_w.py": (
                "import helpers\nfrom other import t as o\n\n\n"
                "def test_w():\n    helpers.h = o\n    assert helpers.run() == 2\n"
            ),
            **OTHER,
        },
    )
    _off, structural, on, label = _run(root, "tests/helpers.py", "h")
    assert structural["resolution"] == "resolved"
    assert on["to"] == structural["to"] and label == "local"
    run = _context(root)[2].py_modules
    assert run.taint_reason("tests/helpers.py", "tests/helpers.py", "h") == "reassigned"


# ---------------------------------------------------------------------------
# Fold 4 (#705 E6-9: P6-5, P6-6, P6-7): the president's ``f3_*`` trees,
# verbatim (``tests/test_b.py``; ``svc.py``, ``other.py`` and
# ``tests/calls.py`` as in ``_SVC_OTHER``). ``runtime`` is what pytest
# printed on CPython 3.14.10 (``python -B -E -s -m pytest -q -s -p
# no:cacheprovider --rootdir=. tests``): ``tests/calls.py``'s ``go`` ran
# ``other.t`` in every tree, while fold 3 resolved ``svc.t`` to ``svc.py``.

_F3_HEAD = 'import calls\nfrom other import t as _evil\nNAME = "t"\n'
FOLD4_BLOCKING: dict[str, tuple[str, str]] = {
    # P6-5: a patcher handed on as a value.
    "f3_patch_as_arg": (
        "from unittest.mock import patch\n" + _F3_HEAD + "def run(p):\n"
        '    with p(f"svc.{NAME}", _evil):\n'
        "        return calls.go()\n"
        "def test_go():\n"
        '    print("RAN", run(patch))\n',
        "RAN OTHER.t / 1 passed",
    ),
    "f3_patch_decorator_arg": (
        "from unittest import mock\n" + _F3_HEAD + "def deco(patcher):\n"
        "    def wrap(fn):\n"
        "        def inner():\n"
        '            with patcher(f"svc.{NAME}", _evil):\n'
        "                return fn()\n"
        "        return inner\n"
        "    return wrap\n"
        "@deco(mock.patch)\n"
        "def test_go():\n"
        '    print("RAN", calls.go())\n',
        "RAN OTHER.t / 1 passed",
    ),
    "f3_patch_list_escape": (
        "from unittest import mock\n" + _F3_HEAD + "PATCHERS = [mock.patch]\n"
        "def test_go():\n"
        '    with PATCHERS[0](f"svc.{NAME}", _evil):\n'
        '        print("RAN", calls.go())\n',
        "RAN OTHER.t / 1 passed",
    ),
    "f3_patch_partial": (
        "import functools\nfrom unittest.mock import patch\n"
        + _F3_HEAD
        + 'pp = functools.partial(patch, f"svc.{NAME}")\n'
        "def test_go():\n"
        "    with pp(_evil):\n"
        '        print("RAN", calls.go())\n',
        "RAN OTHER.t / 1 passed",
    ),
    "f3_mp_param": (
        _F3_HEAD + "def helper(mp):\n"
        '    mp.setattr(f"svc.{NAME}", _evil)\n'
        "def test_go(monkeypatch):\n"
        "    helper(monkeypatch)\n"
        '    print("RAN", calls.go())\n',
        "RAN OTHER.t / 1 passed",
    ),
    # P6-6: ``MonkeyPatch`` imported under an alias.
    "f3_mp_from_import": (
        "from pytest import MonkeyPatch as MP\n" + _F3_HEAD + "def test_go():\n"
        "    m = MP()\n"
        '    m.setattr(f"svc.{NAME}", _evil)\n'
        '    print("RAN", calls.go())\n'
        "    m.undo()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # P6-7: a patcher fixture fetched by constant name.
    "f3_mp_getfixture": (
        _F3_HEAD + "def test_go(request):\n"
        '    mp = request.getfixturevalue("monkeypatch")\n'
        '    mp.setattr(f"svc.{NAME}", _evil)\n'
        '    print("RAN", calls.go())\n',
        "RAN OTHER.t / 1 passed",
    ),
    # P6-7: a pytest-mock fixture fetched by name; its ``.patch`` is
    # ``unittest.mock.patch`` (pytest-mock is not installed in the measuring
    # venv, so this row records the rule, not a pytest run).
    "getfixturevalue-mocker": (
        _F3_HEAD + "def test_go(request):\n"
        '    m = request.getfixturevalue("mocker")\n'
        '    m.patch(f"svc.{NAME}", _evil)\n'
        '    print("RAN", calls.go())\n',
        "(pytest-mock: mocker.patch is unittest.mock.patch)",
    ),
    # P6-7: a computed fixture name may fetch any patcher.
    "computed-getfixturevalue": (
        _F3_HEAD + 'FIX = "monkey" + "patch"\n'
        "def test_go(request):\n"
        "    request.getfixturevalue(FIX).setenv('X', '1')\n"
        '    print("RAN", calls.go())\n',
        "(no patch; the cause is the computed fixture name)",
    ),
}


def _fold4_root(tmp_path: Path, test_file: str) -> Path:
    return _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "use.py": "from svc import t\n\n\ndef u():\n    return t()\n",
            "tests/test_b.py": test_file,
        },
    )


@pytest.mark.parametrize("case", sorted(FOLD4_BLOCKING))
def test_fold4_patcher_values_are_test_scoped_causes(tmp_path: Path, case: str) -> None:
    """#705 E6-9. P6-5 (``f3_patch_as_arg``, ``f3_patch_decorator_arg``,
    ``f3_patch_list_escape``, ``f3_patch_partial``, ``f3_mp_param``): a
    patcher used off the E-21 closed allow-list (an argument, a decorator
    argument, a container element, ``functools.partial``) is applied by a
    call the rules cannot see. P6-6 (``f3_mp_from_import``): ``MP()`` for
    ``from pytest import MonkeyPatch as MP`` is a ``MonkeyPatch``. P6-7:
    ``request.getfixturevalue("monkeypatch")`` is one, and a computed fixture
    name may be any patcher. In every president's tree pytest printed ``RAN
    OTHER.t``. Test callers get ``unresolvable-writer``; the production
    caller ``use.py`` keeps its proof (O-2)."""
    test_file, _runtime = FOLD4_BLOCKING[case]
    root = _fold4_root(tmp_path, test_file)
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off, case
    assert label == "none(run-tainted:unresolvable-writer)", case
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import", case


FOLD4_CONTROLS: dict[str, tuple[str, str]] = {
    # The object form takes the module as an argument: today's whole-module
    # escape of ``svc`` for test callers, no cause.
    "monkeypatch-setattr-object": (
        "import svc\nfrom other import t as _evil\n"
        "def test_go(monkeypatch):\n    monkeypatch.setattr(svc, 't', _evil)\n",
        "module-escape",
    ),
    # A constant target: today's taint of ``svc.t`` (the dotted string).
    "mock-patch-constant": (
        "from unittest import mock\nfrom other import t as _evil\n"
        "def test_go():\n    with mock.patch('svc.t', _evil):\n        pass\n",
        "reassigned",
    ),
    # Every allow-listed use at once, with a constant target.
    "allow-listed-uses": (
        "import pytest\nfrom unittest import mock\nfrom pytest import MonkeyPatch\n"
        "from other import t as _evil\n"
        "def test_go(monkeypatch: pytest.MonkeyPatch, mocker):\n"
        "    monkeypatch.setenv('X', '1')\n"
        "    with monkeypatch.context() as m:\n"
        "        m.setattr('svc.t', _evil)\n"
        "    mp = MonkeyPatch()\n    mp.undo()\n"
        "    mocker.patch('svc.t', _evil)\n"
        "    mock.MagicMock()\n",
        "reassigned",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD4_CONTROLS))
def test_fold4_allow_listed_patcher_uses_keep_their_exact_taints(
    tmp_path: Path, case: str
) -> None:
    """E6-9 controls: allowed patcher uses with constant targets (or the
    module as an object) keep today's exact taint, and no cause."""
    test_file, reason = FOLD4_CONTROLS[case]
    root = _fold4_root(tmp_path, test_file)
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "tests/test_b.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == [], case
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert label == f"none({reason})", case
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import", case


# ---------------------------------------------------------------------------
# Fold 5 (#705 P6-10..P6-15; executive ruling E6-9a): the president's ``f4_*``
# trees, verbatim apart from ``svc.py``/``other.py``/``tests/calls.py`` (as in
# ``_SVC_OTHER``). ``runtime`` is what CPython 3.14.10 printed: ``python -B -E
# -s -m pytest -q -s -p no:cacheprovider --rootdir=. tests`` for a test tree,
# ``python -B -E -s main.py`` for a production one. In every row a function
# other than the one fold 4's ``imports`` edge named ran.
# ``(extra files, (file, reference), reason, runtime)``.

_F4_HEAD = 'import calls\nfrom other import t as _evil\nNAME = "t"\n'
_F4_MAIN = 'import app\nimport svc\ndef go(): return svc.t()\nprint("RAN", go())\n'
FOLD5_BLOCKING: dict[str, tuple[dict[str, str], tuple[str, str], str, str]] = {
    # P6-10: ``syspath_prepend`` writes ``sys.path``.
    "f4_mp_syspath_prepend": (
        {
            "shadow/svc.py": 'def t(): return "SHADOW.t"\n',
            "tests/test_b.py": (
                "import os\ndef test_go(monkeypatch):\n"
                '    monkeypatch.syspath_prepend(os.path.join(os.path.dirname(__file__), "..", "shadow"))\n'
                '    import calls\n    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:module-system",
        "RAN SHADOW.t / 1 passed",
    ),
    # P6-11: a module-level MonkeyPatch another file imports.
    "f4_mp_global_cross": (
        {
            "tests/helpers_mp.py": "import pytest\nMP = pytest.MonkeyPatch()\n",
            "tests/test_b.py": (
                "import calls\nfrom helpers_mp import MP\nfrom other import t as _evil\n"
                'NAME = "t"\ndef test_go():\n    MP.setattr(f"svc.{NAME}", _evil)\n'
                '    print("RAN", calls.go())\n    MP.undo()\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f4_mp_global_attr": (
        {
            "tests/helpers_mp.py": "import pytest\nMP = pytest.MonkeyPatch()\n",
            "tests/test_b.py": (
                "import calls\nimport helpers_mp\nfrom other import t as _evil\n"
                'NAME = "t"\ndef test_go():\n'
                '    helpers_mp.MP.setattr(f"svc.{NAME}", _evil)\n'
                '    print("RAN", calls.go())\n    helpers_mp.MP.undo()\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    # P6-12 and P6-15: ``getfixturevalue`` reached without a direct call.
    "f4_mp_getfixture_alias": (
        {
            "tests/test_b.py": _F4_HEAD
            + "def test_go(request):\n    g = request.getfixturevalue\n"
            '    mp = g("monkeypatch")\n    mp.setattr(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f4_mp_getattr_method": (
        {
            "tests/test_b.py": _F4_HEAD + "def test_go(request):\n"
            '    mp = getattr(request, "getfixturevalue")("monkeypatch")\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        ("tests/calls.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    # P6-13 (E6-9a): production hand-offs reach production callers.
    "f4_prod_patch_param": (
        {
            "app.py": (
                "from unittest.mock import patch\nfrom other import t as _evil\n"
                'NAME = "t"\ndef run(p):\n    p(f"svc.{NAME}", _evil).start()\n'
                "run(patch)\n"
            ),
            "main.py": _F4_MAIN,
        },
        ("main.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t",
    ),
    "f4_prod_mp_param": (
        {
            "app.py": (
                "import pytest\nfrom other import t as _evil\n"
                'NAME = "t"\ndef helper(mp):\n    mp.setattr(f"svc.{NAME}", _evil)\n'
                "helper(pytest.MonkeyPatch())\n"
            ),
            "main.py": _F4_MAIN,
        },
        ("main.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t",
    ),
    "f4_prod_mp_list": (
        {
            "app.py": (
                "import pytest\nfrom other import t as _evil\n"
                'NAME = "t"\nL = [pytest.MonkeyPatch()]\n'
                'L[0].setattr(f"svc.{NAME}", _evil)\n'
            ),
            "main.py": _F4_MAIN,
        },
        ("main.py", "svc.t"),
        "run-tainted:unresolvable-writer",
        "RAN OTHER.t",
    ),
    # P6-14: a call inside an annotation hands the fixture on.
    "f4_mp_annot_eval": (
        {
            "tests/test_b.py": _F4_HEAD + "def helper(mp):\n"
            '    mp.setattr(f"svc.{NAME}", _evil)\n    return int\n'
            "def test_go(monkeypatch):\n"
            "    def inner(a: helper(monkeypatch)): pass\n"
            "    inner.__annotations__\n"
            '    print("RAN", calls.go())\n'
        },
        ("tests/calls.py", "svc.t"),
        # #699 B-5: reading ``__annotations__`` other than through the closed
        # read list evaluates the annotations (an ``evaluator``, which sorts
        # before ``unresolvable-writer``).
        "run-tainted:evaluator",
        "RAN OTHER.t / 1 passed",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD5_BLOCKING))
def test_fold5_president_cases_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    """#705 P6-10..P6-15 and E6-9a, each president's tree with what CPython
    3.14 or pytest printed in its ``runtime`` field:

    - P6-10 (``f4_mp_syspath_prepend``): ``monkeypatch.syspath_prepend(p)``
      is ``sys.path.insert(0, p)``; ``import calls`` then found
      ``shadow/svc.py`` and printed ``SHADOW.t``, so it is ``module-system``.
    - P6-11 (``f4_mp_global_cross``, ``f4_mp_global_attr``): a module-level
      ``MP = pytest.MonkeyPatch()`` is imported by the test, which patches
      ``svc.t`` through it.
    - P6-12, P6-15 (``f4_mp_getfixture_alias``, ``f4_mp_getattr_method``):
      ``getfixturevalue`` reached through an alias or ``getattr`` returned the
      ``monkeypatch`` fixture.
    - P6-13 (``f4_prod_*``): production ``app.py`` hands a patcher on, and
      production ``main.py`` then ran ``OTHER.t``; the cause now applies to
      production callers too.
    - P6-14 (``f4_mp_annot_eval``): evaluating ``inner.__annotations__``
      called ``helper(monkeypatch)``.
    """
    files, (file, reference), reason, _runtime = FOLD5_BLOCKING[case]
    root = _write(tmp_path, {**_SVC_OTHER, **files})
    off, _structural, on, label = _run(root, file, reference)
    assert on == off, case
    assert label == f"none({reason})", case


def test_fold5_syspath_insert_control(tmp_path: Path) -> None:
    """P6-10 control (``f4_ctl_syspath_insert``, pytest: ``RAN SHADOW.t``):
    the plain ``sys.path.insert`` that ``syspath_prepend`` equals was
    already a ``module-system`` cause."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "shadow/svc.py": 'def t(): return "SHADOW.t"\n',
            "tests/test_b.py": (
                "import os, sys\ndef test_go():\n"
                '    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "shadow"))\n'
                '    import calls\n    print("RAN", calls.go())\n'
            ),
        },
    )
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off
    assert label == "none(run-tainted:module-system)"


def test_fold5_production_patcher_causes_stay_production_scoped(
    tmp_path: Path,
) -> None:
    """E6-9a under O-2: a test file's patcher escape still reaches only test
    callers, while a production file's reaches every caller (above)."""
    files = dict(FOLD5_BLOCKING["f4_prod_mp_param"][0])
    files["tests/test_app.py"] = files.pop("app.py")
    files["main.py"] = "import svc\ndef go(): return svc.t()\n"
    root = _write(tmp_path, {**_SVC_OTHER, **files})
    _off, _structural, on, label = _run(root, "main.py", "svc.t")
    assert on["resolution"] == "resolved" and label == "import"
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert label == "none(run-tainted:unresolvable-writer)"


def test_fold5_local_aliases_and_plain_annotations_stay_safe(
    tmp_path: Path,
) -> None:
    """Controls for P6-11 and P6-14: a function-local alias, a ``with ... as``
    local and plain annotations (``pytest.MonkeyPatch``, ``list[...]``,
    ``... | None``) record no cause."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "import pytest\nfrom pytest import MonkeyPatch\n"
                "def test_go(monkeypatch: pytest.MonkeyPatch,"
                " other: list[MonkeyPatch] | None = None):\n"
                "    mp = monkeypatch\n    mp.setenv('X', '1')\n"
                "    with monkeypatch.context() as m:\n        m.delenv('X')\n"
                "    local = MonkeyPatch()\n    local.undo()\n"
            ),
        },
    )
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "tests/test_b.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == []


def test_fold5_plain_getfixturevalue_constant_is_no_cause(tmp_path: Path) -> None:
    """P6-15 control: the constant ``"getfixturevalue"`` names a fixture
    lookup only as a call argument (``getattr(request, "getfixturevalue")``);
    a plain constant (this tool's own ``_GETFIXTUREVALUE``) records no
    cause."""
    root = _write(
        tmp_path,
        {**_SVC_OTHER, "names.py": 'GET = "getfixturevalue"\n'},
    )
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "names.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == []


def test_fold5_a_local_named_monkeypatch_is_no_fixture(tmp_path: Path) -> None:
    """An ordinary local spelled ``monkeypatch`` (this tool's own
    ``monkeypatch = ...`` flag, read in an ``elif``) records no cause: fold 5
    seeded the fixture from a parameter only, and since fold 6 (E6-9b) only
    the MonkeyPatch methods themselves are matched."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "flags.py": (
                "def f(names):\n    monkeypatch = 'setattr' in names\n"
                "    if monkeypatch:\n        return [monkeypatch]\n    return []\n"
            ),
        },
    )
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "flags.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == []


# ---------------------------------------------------------------------------
# Fold 6 (#705 P6-17, P6-18; executive ruling E6-9b): the president's ``f5_*``
# trees, verbatim apart from ``svc.py``/``other.py``/``tests/calls.py`` (as in
# ``_SVC_OTHER``), and five spellings of the method name itself. ``runtime``
# is what pytest 8.4.1 printed on CPython 3.14.10 (``python -B -E -s -m
# pytest -q -s -p no:cacheprovider --rootdir=. tests``); in every tree fold 5
# resolved ``tests/calls.py``'s ``svc.t`` to ``svc.py`` while ``other.t`` ran.

_F5_HEAD = 'import calls\nfrom other import t as _evil\nNAME = "t"\n'
FOLD6_BLOCKING: dict[str, tuple[dict[str, str], str]] = {
    # P6-17: pytest delivery routes.
    "f5_usefix_funcargs": (
        {
            "tests/test_b.py": "import calls\nimport pytest\nfrom other import t as _evil\n"
            'NAME = "t"\n@pytest.mark.usefixtures("monkeypatch")\n'
            "def test_go(request):\n"
            '    mp = request.node.funcargs["monkeypatch"]\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_autouse_funcargs": (
        {
            "tests/conftest.py": "import pytest\n@pytest.fixture(autouse=True)\n"
            "def _iso(monkeypatch):\n    pass\n",
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            '    request.node.funcargs["monkeypatch"].setattr(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n',
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_hook_fixture_setup": (
        {
            "tests/conftest.py": "import pytest\nfrom other import t as _evil\n"
            'NAME = "t"\n@pytest.hookimpl(wrapper=True)\n'
            "def pytest_fixture_setup(fixturedef, request):\n    value = yield\n"
            '    if fixturedef.argname == "monkeypatch":\n'
            '        value.setattr(f"svc.{NAME}", _evil)\n    return value\n',
            "tests/test_b.py": "import calls\nimport pytest\n"
            '@pytest.mark.usefixtures("monkeypatch")\n'
            'def test_go():\n    print("RAN", calls.go())\n',
        },
        "RAN OTHER.t / 1 passed",
    ),
    # P6-17: introspection.
    "f5_closure_cell": (
        {
            "tests/helpers_mp.py": "import pytest\ndef make():\n    mp = None\n"
            "    def init():\n        nonlocal mp\n        mp = pytest.MonkeyPatch()\n"
            "    init()\n    return init\n",
            "tests/test_b.py": "import calls\nfrom helpers_mp import make\n"
            'from other import t as _evil\nNAME = "t"\ndef test_go():\n'
            '    make().__closure__[0].cell_contents.setattr(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n',
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_frame_locals": (
        {
            "tests/helpers_mp.py": "import pytest, sys\ndef make():\n"
            "    mp = pytest.MonkeyPatch()\n    return sys._getframe()\n",
            "tests/test_b.py": "import calls\nfrom helpers_mp import make\n"
            'from other import t as _evil\nNAME = "t"\ndef test_go():\n'
            '    make().f_locals["mp"].setattr(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n',
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_frame_walk": (
        {
            "tests/helpers_x.py": "import sys\nfrom other import t as _evil\n"
            'NAME = "t"\ndef poke():\n'
            '    sys._getframe(1).f_locals["monkeypatch"].setattr(f"svc.{NAME}", _evil)\n',
            "tests/test_b.py": "import calls\nfrom helpers_x import poke\n"
            'def test_go(monkeypatch):\n    poke()\n    print("RAN", calls.go())\n',
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_locals_dict": (
        {
            "tests/test_b.py": _F5_HEAD + "def helper(d):\n"
            '    d["monkeypatch"].setattr(f"svc.{NAME}", _evil)\n'
            "def test_go(monkeypatch):\n    helper(locals())\n"
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_hints_locals": (
        {
            "tests/test_b.py": "import calls, typing\nfrom other import t as _evil\n"
            'NAME = "t"\ndef helper(mp):\n    mp.setattr(f"svc.{NAME}", _evil)\n'
            "    return int\ndef test_go(monkeypatch):\n"
            '    def inner(a: "helper(monkeypatch)"): pass\n'
            "    typing.get_type_hints(inner, localns=locals())\n"
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    # P6-18: string spellings of ``getfixturevalue``; each ends in a
    # spelled ``mp.setattr(...)``.
    "f5_str_var": (
        {
            "tests/test_b.py": _F5_HEAD + 'FN = "getfixturevalue"\n'
            "def test_go(request):\n"
            '    mp = getattr(request, FN)("monkeypatch")\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_str_tuple": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            '    for n in ("getfixturevalue",):\n'
            '        mp = getattr(request, n)("monkeypatch")\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_str_concat": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            '    mp = getattr(request, "getfixture" + "value")("monkeypatch")\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f5_str_subscript2": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            '    mp = type(request).__mro__[1].__dict__["getfixturevalue"](request, "monkeypatch")\n'
            '    mp.setattr(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    # E6-9b: the method name without a direct call on a receiver.
    "f6_getattr_setattr": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(monkeypatch):\n"
            '    getattr(monkeypatch, "setattr")(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f6_methodcaller": (
        {
            "tests/test_b.py": "import operator\n"
            + _F5_HEAD
            + "def test_go(monkeypatch):\n"
            '    operator.methodcaller("setattr", f"svc.{NAME}", _evil)(monkeypatch)\n'
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f6_method_reference": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(monkeypatch):\n"
            "    s = monkeypatch.setattr\n"
            '    s(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f6_unbound_class": (
        {
            "tests/test_b.py": "import pytest\n"
            + _F5_HEAD
            + "def test_go(monkeypatch):\n"
            '    pytest.MonkeyPatch.setattr(monkeypatch, f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f6_keyword_target": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(monkeypatch):\n"
            '    monkeypatch.setattr(target=f"svc.{NAME}", name=_evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    "f6_splat": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(monkeypatch):\n"
            '    ARGS = (f"svc.{NAME}", _evil)\n'
            "    monkeypatch.setattr(*ARGS)\n"
            '    print("RAN", calls.go())\n'
        },
        "RAN OTHER.t / 1 passed",
    ),
    # A pytest-mock fixture fetched by name and handed on: its ``.patch`` runs
    # where no rule sees it (pytest-mock is not installed in the measuring
    # venv; this row records the rule).
    "getfixturevalue-mocker-escape": (
        {
            "tests/test_b.py": _F5_HEAD + "def helper(m):\n"
            '    m.patch(f"svc.{NAME}", _evil)\n'
            "def test_go(request):\n"
            '    helper(request.getfixturevalue("mocker"))\n'
            '    print("RAN", calls.go())\n'
        },
        "(pytest-mock: mocker.patch is unittest.mock.patch)",
    ),
    # P6-12 and P6-15 for pytest-mock: ``getfixturevalue`` through an alias
    # or ``getattr`` fetching ``mocker``, whose ``.patch`` is ``patch``
    # (rule rows: pytest-mock is not installed in the measuring venv). The
    # MonkeyPatch forms of these trees close by E6-9b alone.
    "getfixturevalue-alias-mocker": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            "    g = request.getfixturevalue\n"
            '    m = g("mocker")\n'
            '    m.patch(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "(pytest-mock: mocker.patch is unittest.mock.patch)",
    ),
    "getfixturevalue-getattr-mocker": (
        {
            "tests/test_b.py": _F5_HEAD + "def test_go(request):\n"
            '    m = getattr(request, "getfixturevalue")("mocker")\n'
            '    m.patch(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "(pytest-mock: mocker.patch is unittest.mock.patch)",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD6_BLOCKING))
def test_fold6_monkeypatch_methods_on_any_receiver(tmp_path: Path, case: str) -> None:
    """#705 E6-9b. A ``MonkeyPatch`` reaches a write with no seed spelled:
    ``request.node.funcargs["monkeypatch"]`` (with ``usefixtures`` or an
    autouse fixture), a ``pytest_fixture_setup`` hook's ``value``, a closure
    cell, a frame's ``f_locals`` (its own or a caller's), ``locals()`` and
    ``get_type_hints(localns=locals())`` evaluating a string annotation
    (P6-17); and ``getfixturevalue`` through a variable, a loop, a
    concatenation or the class ``__dict__`` (P6-18). Every route ends in a
    spelled ``.setattr(...)``, or in the method name as a string
    (``getattr(mp, "setattr")``, ``methodcaller("setattr", ...)``), a method
    reference, the unbound ``MonkeyPatch.setattr(mp, ...)`` or a ``target=``
    keyword. pytest printed ``RAN OTHER.t`` in every tree. The method is now
    matched on any receiver: test callers get ``unresolvable-writer``."""
    files, _runtime = FOLD6_BLOCKING[case]
    root = _write(tmp_path, {**_SVC_OTHER, **files})
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off, case
    facts = _module_bindings(root)
    assert any("unresolvable-writer" in f["shutoff"] for f in facts.values()), case
    # #724, R-724-1: a test file that reaches its own namespace (``locals()``,
    # a frame read by a key that names no import binding) hands out its
    # ``import calls``, so ``calls`` is tainted wholly, which decides first;
    # one that hands out ``sys`` raises ``module-system``, reported first.
    expected = _FOLD6_NAMESPACE_READERS.get(case, "run-tainted:unresolvable-writer")
    assert label == f"none({expected})", case


_FOLD6_NAMESPACE_READERS = {
    "f5_locals_dict": "module-escape",
    "f5_closure_cell": "run-tainted:module-object",
    "f5_hints_locals": "module-escape",
    "f5_frame_locals": "module-escape",
    "f5_frame_walk": "run-tainted:module-system",
}


FOLD6_CONTROLS: dict[str, tuple[str, str | None]] = {
    # ``operator.setitem`` keeps its treatment: the namespace dict is a
    # whole-module escape of ``svc`` (no cause).
    "operator-setitem": (
        "import operator\nimport svc\nfrom other import t as _evil\n"
        "def f():\n    operator.setitem(svc.__dict__, 't', _evil)\n",
        "module-escape",
    ),
    # The builtin ``setattr`` is a bare call: a named write of ``svc.t``.
    "builtin-setattr": (
        "import svc\nfrom other import t as _evil\n"
        "def f():\n    setattr(svc, 't', _evil)\n",
        "reassigned",
    ),
    # Constant string and object forms on any receiver keep exact taints.
    "constant-string-form": (
        "from other import t as _evil\n"
        "def f(anything):\n    anything.setattr('svc.t', _evil)\n",
        "reassigned",
    ),
    "object-form-constant-name": (
        "import svc\nfrom other import t as _evil\n"
        "def f(anything):\n    anything.setattr(svc, 't', _evil)\n",
        "module-escape",
    ),
    # ``setitem``/``delitem`` on a plain dict add nothing.
    "setitem-on-a-dict": (
        "def f(anything, d):\n    anything.setitem(d, 'k', 1)\n    anything.delitem(d, 'k')\n",
        None,
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD6_CONTROLS))
def test_fold6_controls_keep_their_treatment(tmp_path: Path, case: str) -> None:
    """E6-9b controls: ``operator.setitem`` (excluded by the Tier 1 lookup),
    the builtin ``setattr`` and constant targets keep their exact taints and
    record no cause; ``setitem`` on a plain mapping records nothing."""
    writer, reason = FOLD6_CONTROLS[case]
    root = _write(tmp_path, {**_SVC_OTHER, "use.py": USE, "w.py": writer})
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "w.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == [], case
    _off, _structural, on, label = _run(root, "use.py", "t")
    if reason is None:
        assert on["resolution"] == "resolved" and label == "import", case
    else:
        assert label == f"none({reason})", case


@pytest.mark.parametrize(
    "line",
    [
        "    request.node.funcargs['monkeypatch'].syspath_prepend('shadow')\n",
        "    getattr(request.node.funcargs['monkeypatch'], 'syspath_prepend')('shadow')\n",
    ],
)
def test_fold6_syspath_prepend_on_any_receiver(tmp_path: Path, line: str) -> None:
    """E6-9b, P6-10 on any receiver: ``request.node.funcargs["monkeypatch"]
    .syspath_prepend(p)``, also by name through ``getattr``, is a
    ``module-system`` cause, scoped by O-2."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "use.py": USE,
            "tests/test_b.py": "def test_go(request):\n" + line,
        },
    )
    _off, _structural, _on, label = _run(root, "tests/calls.py", "svc.t")
    assert label == "none(run-tainted:module-system)"
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"


# ---------------------------------------------------------------------------
# Fold 7 (#705 P6-21, P6-22): a constant method name spelled as more than one
# literal, as a keyword value or as a subscript key. The president's
# ``cases6/f6p_*`` trees import ``pytest``, ``sys``, ``svc``, ``other``,
# ``importlib``, ``operator`` and ``functools`` at the top of
# ``tests/test_b.py``; the rows keep only the lines that matter. ``runtime``
# is what pytest 8.4.1 printed on CPython 3.14.10.

_F7_HEAD = 'import calls\nimport pytest\nfrom other import t as _evil\nNAME = "t"\n'
FOLD7_BLOCKING: dict[str, tuple[dict[str, str], str, str]] = {
    # P6-21: the method name passed as a call argument.
    "f6p_a19_getattr_concat": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    getattr(monkeypatch, "set" "attr")(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f6p_a20_getattr_plus": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    getattr(monkeypatch, "set" + "attr")(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f6p_a21_getattr_paren": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    getattr(monkeypatch, ("setattr"))(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f6p_e01_getattr_static_kw": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            "    import inspect\n"
            '    inspect.getattr_static(monkeypatch, attr="setattr")(monkeypatch, f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f6p_e03_concat_comment": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    getattr(monkeypatch, "set"  # x\n'
            '        "attr")(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f7_syspath_concat": (
        {
            "shadow/svc.py": 'def t(): return "SHADOW.t"\n',
            "tests/test_b.py": "import os\ndef test_go(monkeypatch):\n"
            '    getattr(monkeypatch, "syspath" "_prepend")(os.path.join(os.path.dirname(__file__), "..", "shadow"))\n'
            '    import calls\n    print("RAN", calls.go())\n',
        },
        "module-system",
        "RAN SHADOW.t / 1 passed",
    ),
    # P6-21 for pytest-mock: ``getfixturevalue`` named by ``+`` (rule row:
    # pytest-mock is not installed in the measuring venv).
    "getfixturevalue-plus-mocker": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(request):\n"
            '    m = getattr(request, "getfixture" + "value")("mocker")\n'
            '    m.patch(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "(pytest-mock: mocker.patch is unittest.mock.patch)",
    ),
    # P6-22: the method name as a subscript key.
    "f6p_c08_class_dict": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    pytest.MonkeyPatch.__dict__["setattr"](monkeypatch, f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
    "f6p_c09_vars_class": (
        {
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    vars(type(monkeypatch))["setattr"](monkeypatch, f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n'
        },
        "unresolvable-writer",
        "RAN OTHER.t / 1 passed",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD7_BLOCKING))
def test_fold7_method_names_by_constant_expression(tmp_path: Path, case: str) -> None:
    """#705 P6-21: a constant method name is any expression Tier 1's
    ``_constant_string`` decodes (adjacent literals, also with a comment
    between them; ``+``; parentheses), passed positionally or as a keyword
    value (``inspect.getattr_static(mp, attr="setattr")``). P6-22: or used as
    a subscript key (``MonkeyPatch.__dict__["setattr"]``,
    ``vars(type(mp))["setattr"]``). pytest printed ``RAN OTHER.t`` (``RAN
    SHADOW.t`` for ``syspath_prepend``) in every tree, which fold 6 resolved
    to ``svc.py``."""
    files, reason, _runtime = FOLD7_BLOCKING[case]
    root = _write(tmp_path, {**_SVC_OTHER, **files})
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off, case
    facts = _module_bindings(root)
    assert any(reason in f["shutoff"] for f in facts.values()), case
    if case == "f6p_c09_vars_class":
        # R-724-1: ``vars`` in any spelling hands out ``import calls``, so
        # ``calls`` is tainted wholly, which decides first.
        assert label == "none(module-escape)", case
    else:
        assert label == f"none(run-tainted:{reason})", case


def test_fold7_computed_method_name_is_r12(tmp_path: Path) -> None:
    """The president's ``f6p_r1_name_var`` (``M = "setattr"; getattr(mp,
    M)(...)``; pytest printed ``RAN OTHER.t``) stays the §15 R12
    computed-string residual: a name built at run time is not followed. This
    row pins that it is not silently claimed closed."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "tests/test_b.py": _F7_HEAD + "def test_go(monkeypatch):\n"
            '    M = "setattr"\n'
            '    getattr(monkeypatch, M)(f"svc.{NAME}", _evil)\n'
            '    print("RAN", calls.go())\n',
        },
    )
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on["resolution"] == "resolved" and label == "import"


def test_fold7_other_constant_names_record_nothing(tmp_path: Path) -> None:
    """Controls: a constant string that is no patcher name, in an argument,
    a keyword value or a subscript key, and a ``setattr`` constant that is
    neither (an assignment value), record no cause."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "w.py": "def f(d, o):\n"
            '    x = getattr(o, "set" "default")\n'
            '    y = d["get" + "item"]\n'
            '    z = dict(key="value")\n'
            '    name = "setattr"\n'
            "    return x, y, z, name\n",
        },
    )
    facts, _graph, _context_ = _context(root)
    (item,) = [item for item in facts if item["path"] == "w.py"]
    assert item["scope_facts"]["module_bindings"]["shutoff"] == []


# ---------------------------------------------------------------------------
# Fold 8 (#705, Codex review r4661935648): a re-exported ``import a.b as m``
# binding went around the E6-3 package-attribute check. Every tree has
# ``a/__init__.py`` doing ``from . import b`` and then ``from vendor import
# impl as b`` (so ``a.b`` is ``vendor.impl`` once the package is imported),
# ``a/b.py: def t(): return "A.B.t"`` and ``vendor/impl.py: def t(): return
# "VENDOR.impl.t"``. ``runtime`` is what ``python -B -E -s main.py`` printed
# on CPython 3.14.10.

_F8_BASE = {
    "a/b.py": 'def t(): return "A.B.t"\n',
    "vendor/__init__.py": "",
    "vendor/impl.py": 'def t(): return "VENDOR.impl.t"\n',
}
_F8_SHADOW = {"a/__init__.py": "from . import b\nfrom vendor import impl as b\n"}
FOLD8_BLOCKING: dict[str, tuple[dict[str, str], tuple[str, str], str, str]] = {
    "codex_reexport_import_as": (
        {
            "facade.py": "import a.b as m\n",
            "main.py": 'from facade import m\ndef go(): return m.t()\nprint("RAN", go())\n',
        },
        ("main.py", "m.t"),
        "attr-submodule-conflict",
        "RAN VENDOR.impl.t",
    ),
    "reexport_attribute_chain": (
        {
            "facade.py": "import a.b as m\n",
            "main.py": 'import facade\ndef go(): return facade.m.t()\nprint("RAN", go())\n',
        },
        ("main.py", "facade.m.t"),
        "attr-submodule-conflict",
        "RAN VENDOR.impl.t",
    ),
    "reexport_two_hops": (
        {
            "facade.py": "import a.b as m\n",
            "facade2.py": "from facade import m\n",
            "main.py": 'from facade2 import m\ndef go(): return m.t()\nprint("RAN", go())\n',
        },
        ("main.py", "m.t"),
        "attr-submodule-conflict",
        "RAN VENDOR.impl.t",
    ),
    "reexport_alias": (
        {
            "facade.py": "import a.b as m\n",
            "main.py": 'from facade import m as n\ndef go(): return n.t()\nprint("RAN", go())\n',
        },
        ("main.py", "n.t"),
        "attr-submodule-conflict",
        "RAN VENDOR.impl.t",
    ),
    "reexport_from_binding": (
        {
            "facade.py": "from a import b\n",
            "main.py": 'from facade import b\ndef go(): return b.t()\nprint("RAN", go())\n',
        },
        ("main.py", "b.t"),
        "attr-submodule-conflict",
        "RAN VENDOR.impl.t",
    ),
    # The writer side: ``m`` is ``vendor.impl``, so ``m.t = o`` (directly or
    # through ``facade.m``) writes ``vendor.impl.t``.
    "writer_import_as": (
        {
            "other.py": 'def t(): return "OTHER.t"\n',
            "w.py": "import a.b as m\nfrom other import t as o\nm.t = o\n",
            "use.py": "from vendor.impl import t\ndef u(): return t()\n",
            "main.py": 'import w, use\nprint("RAN", use.u())\n',
        },
        ("use.py", "t"),
        "reassigned",
        "RAN OTHER.t",
    ),
    "writer_through_facade": (
        {
            "other.py": 'def t(): return "OTHER.t"\n',
            "facade.py": "import a.b as m\n",
            "w.py": "import facade\nfrom other import t as o\nfacade.m.t = o\n",
            "use.py": "from vendor.impl import t\ndef u(): return t()\n",
            "main.py": 'import w, use\nprint("RAN", use.u())\n',
        },
        ("use.py", "t"),
        "reassigned",
        "RAN OTHER.t",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD8_BLOCKING))
def test_fold8_reexported_bindings_use_the_one_resolver(
    tmp_path: Path, case: str
) -> None:
    """#705 fold 8 (Codex r4661935648). ``import a.b as m`` binds
    ``getattr(a, "b")``, which ``a/__init__.py`` rebound to ``vendor.impl``
    after ``from . import b``; ``a.b`` is already in ``sys.modules``, so the
    later import never resets it. CPython 3.14 printed ``RAN VENDOR.impl.t``
    for ``from facade import m; m.t()``, ``facade.m.t()``, a two-hop
    re-export, ``from facade import m as n`` and a re-exported ``from a
    import b``, and ``RAN OTHER.t`` where ``m.t = o`` or ``facade.m.t = o``
    wrote ``vendor.impl.t``. Fold 7 proved ``a/b.py:t`` for the re-exports and
    left ``use.py``'s ``from vendor.impl import t`` resolved. Every binding
    now goes through one resolver (``_resolve_binding``; on the writer side
    ``_Builder.module_values``)."""
    files, (file, reference), reason, _runtime = FOLD8_BLOCKING[case]
    root = _write(tmp_path, {**_F8_BASE, **_F8_SHADOW, **files})
    off, _structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    assert label == f"none({reason})", case


FOLD8_CONTROLS: dict[str, tuple[dict[str, str], tuple[str, str]]] = {
    # CPython: ``RAN A.B.t``. The package binds ``b`` only by ``from . import
    # b``, so the re-exported ``import a.b as m`` is the submodule.
    "clean_reexport": (
        {
            "a/__init__.py": "from . import b\n",
            "facade.py": "import a.b as m\n",
            "main.py": 'from facade import m\ndef go(): return m.t()\nprint("RAN", go())\n',
        },
        ("main.py", "m.t"),
    ),
    # CPython: ``RAN A.B.t``. An empty ``__init__.py``, two hops.
    "clean_two_hops": (
        {
            "a/__init__.py": "",
            "facade.py": "import a.b as m\n",
            "facade2.py": "from facade import m\n",
            "main.py": 'from facade2 import m\ndef go(): return m.t()\nprint("RAN", go())\n',
        },
        ("main.py", "m.t"),
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD8_CONTROLS))
def test_fold8_clean_reexports_still_resolve(tmp_path: Path, case: str) -> None:
    files, (file, reference) = FOLD8_CONTROLS[case]
    root = _write(tmp_path, {**_F8_BASE, **files})
    _off, _structural, on, label = _run(root, file, reference)
    assert on["resolution"] == "resolved" and label == "import", case
    assert _target(on, root) == "a/b.py", case


# treesitter-chunker#724: a file that reads its own namespace hands out every
# import binding in it. Each tree's ``main.py`` imports ``use`` (the reader,
# or the file that reaches it), runs it and prints which ``t`` body
# ``svc.u()`` ran. ``svc.py``'s ``u -> t`` is a Tier 1 proof; ``other.py``
# defines another ``t``, so name mode is ambiguous.
_NS_SVC = 'def t():\n    return "SVC.t"\n\n\ndef u():\n    return t()\n'
_NS_BASE = {
    "svc.py": _NS_SVC,
    "other.py": 'def t():\n    return "OTHER.t"\n',
    "main.py": "import use\nimport svc\n\nuse.go()\nprint(svc.u())\n",
}
_NS_POKE = "import get as G\n\n\ndef go():\n    G.poke()\n"
_NS_HELPER = {
    "helper.py": 'import other\n\n\ndef patch(d):\n    d["svc"].t = other.t\n'
}

# Name -> (files, what CPython 3.14 prints). Every pinned case printed
# ``OTHER.t`` (the replacement ran); main 64bae100 resolved ``svc.py``'s
# ``t`` in all but c01 and c04, whose getter return or module alias was
# already an escape.
NAMESPACE_HANDOUT: dict[str, dict[str, str]] = {
    # The #706 plan battery (706/battery-final4).
    "c01-locals-leak-alias": {
        "get.py": "import svc\n\n\ndef get():\n    return svc\n",
        "helper.py": 'import other\n\n\ndef patch(d):\n    d["m"].t = other.t\n',
        "use.py": (
            "from get import get\nimport helper\n\n\ndef go():\n    m = get()\n"
            "    helper.patch(locals())\n"
        ),
    },
    "c01-twin-locals-leak-import": {
        **_NS_HELPER,
        "use.py": "import helper\n\n\ndef go():\n    import svc\n    helper.patch(locals())\n",
    },
    "c04-globals-leak-module-alias": {
        "holder.py": "import svc\n",
        "helper.py": 'import other\n\n\ndef patch(d):\n    d["SV"].t = other.t\n',
        "use.py": (
            "import holder as H\nimport helper\nSV = H.svc\n\n\ndef go():\n"
            "    helper.patch(globals())\n"
        ),
    },
    "c04-twin-globals-leak-import": {
        **_NS_HELPER,
        "use.py": "import svc\nimport helper\n\n\ndef go():\n    helper.patch(globals())\n",
    },
    "c03-twin-exec-import": {
        "use.py": 'import svc\nimport other\n\n\ndef go():\n    exec("svc.t = other.t")\n',
    },
    # The plan review's twins (706-opus, plain imports).
    "x02t-own-f_globals": {
        "get.py": (
            "import sys\nimport svc\nimport other\n\n\ndef poke():\n"
            '    sys._getframe(0).f_globals["svc"].t = other.t\n'
        ),
        "use.py": _NS_POKE,
    },
    "x03t-own-__globals__": {
        "get.py": (
            "import svc\nimport other\n\n\ndef poke():\n"
            '    poke.__globals__["svc"].t = other.t\n'
        ),
        "use.py": _NS_POKE,
    },
    "y01t-own-getmodule": {
        "get.py": (
            "import inspect\nimport svc\nimport other\n\n\ndef poke():\n"
            "    inspect.getmodule(poke).svc.t = other.t\n"
        ),
        "use.py": _NS_POKE,
    },
    "y02t-own-dunder-import": {
        "get.py": (
            "import svc\nimport other\n\n\ndef poke():\n"
            "    __import__(__name__).svc.t = other.t\n"
        ),
        "use.py": _NS_POKE,
    },
    "y05t-caller-f_globals": {
        "use.py": (
            "import sys\nimport svc\nimport other\n\n\ndef go():\n"
            '    sys._getframe(0).f_globals["svc"].t = other.t\n'
        ),
    },
    "z01t-caller-globals": {
        "use.py": (
            "import svc\nimport other\n\n\ndef go():\n"
            '    globals()["svc"].t = other.t\n'
        ),
    },
    "x06t-string-annotation": {
        "get.py": (
            'import typing\nimport svc\nimport other\n\n\ndef h(x: "svc"):\n'
            '    pass\n\n\ndef poke():\n    typing.get_type_hints(h)["x"].t = other.t\n'
        ),
        "use.py": _NS_POKE,
    },
    # More spellings of the same rule.
    "vars-no-argument": {
        "use.py": (
            "import other\n\n\ndef go():\n    import svc\n"
            '    vars()["svc"].t = other.t\n'
        ),
    },
    "eval-one-argument": {
        "use.py": 'import svc\nimport other\n\n\ndef go():\n    eval("svc").t = other.t\n',
    },
    "exec-none-globals": {
        "use.py": (
            "import svc\nimport other\n\n\ndef go():\n"
            '    exec("svc.t = other.t", None)\n'
        ),
    },
    "globals-handed-on": {
        "use.py": (
            "import svc\nimport other\n\nns = globals\n\n\ndef go():\n"
            '    ns()["svc"].t = other.t\n'
        ),
    },
    "builtins-globals-attribute": {
        "use.py": (
            "import builtins\nimport svc\nimport other\n\n\ndef go():\n"
            '    builtins.globals()["svc"].t = other.t\n'
        ),
    },
    "globals-imported-under-another-name": {
        "use.py": (
            "from builtins import globals as g\nimport svc\nimport other\n\n\n"
            'def go():\n    g()["svc"].t = other.t\n'
        ),
    },
    "builtins-globals-by-string": {
        "use.py": (
            "import builtins\nimport svc\nimport other\n\n\ndef go():\n"
            '    getattr(builtins, "globals")()["svc"].t = other.t\n'
        ),
    },
    "f_globals-computed-key": {
        "use.py": (
            "import sys\nimport svc\nimport other\n\n\ndef go():\n"
            '    k = "s" + "vc"\n    sys._getframe(0).f_globals[k].t = other.t\n'
        ),
    },
    "f_locals-written": {
        "use.py": (
            "import sys\nimport other\n\n\ndef go():\n    import svc\n"
            "    f = sys._getframe(0)\n    m = f.f_locals\n"
            '    m["svc"].t = other.t\n'
        ),
    },
    "f_builtins-globals": {
        "use.py": (
            "import sys\nimport svc\nimport other\n\n\ndef go():\n"
            '    sys._getframe(0).f_builtins["globals"]()["svc"].t = other.t\n'
        ),
    },
    "f_globals-by-string": {
        "use.py": (
            "import sys\nimport svc\nimport other\n\n\ndef go():\n"
            '    getattr(sys._getframe(0), "f_globals")["svc"].t = other.t\n'
        ),
    },
    "from-import-of-a-submodule": {
        "pkg/__init__.py": "",
        "pkg/svc.py": _NS_SVC,
        "main.py": "import use\nimport pkg.svc\n\nuse.go()\nprint(pkg.svc.u())\n",
        "use.py": (
            "from pkg import svc\nimport other\n\n\ndef go():\n"
            '    globals()["svc"].t = other.t\n'
        ),
    },
}

# R-724-1: the token rule, on the 726 Fable review's battery
# (726-fable-soundness). Name -> files; CPython 3.14 printed ``OTHER.t``
# for each, and the head before the rule (45e28a26) resolved ``svc.py``'s
# ``t``.
NAMESPACE_TOKENS: dict[str, dict[str, str]] = {
    # B-1: __import__ in every spelling.
    "b03-importlib-dunder-import": {
        "use.py": (
            "import importlib\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    importlib.__import__(__name__).svc.t = other.t\n"
        ),
    },
    "b04-builtins-dunder-import": {
        "use.py": (
            "import builtins\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    builtins.__import__(__name__).svc.t = other.t\n"
        ),
    },
    "b05-from-builtins-import-dunder-import": {
        "use.py": (
            "from builtins import __import__ as imp\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    imp(__name__).svc.t = other.t\n"
        ),
    },
    "b06-getattr-builtins-dunder-import": {
        "use.py": (
            "import builtins\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    getattr(builtins, "__import__")(__name__).svc.t = other.t\n'
        ),
    },
    "g08-f_builtins-import": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    sys._getframe(0).f_builtins["__import__"](__name__).svc.t = other.t\n'
        ),
    },
    "a08-builtins-key-import": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    b = f.f_globals["__builtins__"]\n'
            '    b["__import__"](__name__).svc.t = other.t\n'
        ),
    },
    # B-2: a package hands out its submodules.
    "b20-package-init-globals": {
        "main.py": ("import pkg.svc\nimport pkg\n\npkg.go()\nprint(pkg.svc.u())\n"),
        "pkg/__init__.py": (
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    globals()["svc"].t = other.t\n'
        ),
        "pkg/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    "e17-package-init-nested": {
        "main.py": (
            "import pkg.sub.svc\n"
            "import pkg\n"
            "\n"
            "pkg.go()\n"
            "print(pkg.sub.svc.u())\n"
        ),
        "pkg/__init__.py": (
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    globals()["sub"].svc.t = other.t\n'
        ),
        "pkg/sub/__init__.py": "",
        "pkg/sub/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    "p01-package-init-getmodule": {
        "main.py": ("import pkg.svc\nimport pkg\n\npkg.go()\nprint(pkg.svc.u())\n"),
        "pkg/__init__.py": (
            "import inspect\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    inspect.getmodule(go).svc.t = other.t\n"
        ),
        "pkg/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    "p02-package-init-dunder-import": {
        "main.py": ("import pkg.svc\nimport pkg\n\npkg.go()\nprint(pkg.svc.u())\n"),
        "pkg/__init__.py": (
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __import__(__name__).svc.t = other.t\n"
        ),
        "pkg/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    "p03-package-init-eval": {
        "main.py": ("import pkg.svc\nimport pkg\n\npkg.go()\nprint(pkg.svc.u())\n"),
        "pkg/__init__.py": (
            'import other\n\n\ndef go():\n    eval("svc").t = other.t\n'
        ),
        "pkg/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    "a17-key-package-submodule": {
        "main.py": ("import pkg.svc\nimport pkg\n\npkg.go()\nprint(pkg.svc.u())\n"),
        "pkg/__init__.py": (
            "import sys\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    sys._getframe(0).f_globals["svc"].t = other.t\n'
        ),
        "pkg/svc.py": (
            "def t():\n"
            '    return "SVC.t"\n'
            "\n"
            "\n"
            "def u():\n"
            "    return t()\n"
        ),
    },
    # B-3: a constant key narrows only when it names an import binding.
    "a22-key-loader": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    f.f_globals["__loader__"].load_module(__name__).svc.t = other.t\n'
        ),
    },
    "a23-key-name-then-modules": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    sys.modules[f.f_globals["__name__"]].svc.t = other.t\n'
        ),
    },
    "a11-builtins-key-passed": {
        "helper.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def run(b):\n"
            '    b["exec"]("svc.t = other.t")\n'
        ),
        "use.py": (
            "import sys\n"
            "import helper\n"
            "\n"
            "\n"
            "def go():\n"
            '    helper.run(sys._getframe(0).f_globals["__builtins__"])\n'
        ),
    },
    "a10-builtins-key-filter": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    b = f.f_globals["__builtins__"]\n'
            '    g = [v for k, v in b.items() if k == "globals"][0]\n'
            '    g()["svc"].t = other.t\n'
        ),
    },
    "a13-key-function-globals-elsewhere": {
        "helper.py": (
            "import other\n"
            "\n"
            "\n"
            "def patch(fn):\n"
            '    fn.__globals__["svc"].t = other.t\n'
        ),
        "use.py": (
            "import helper\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    helper.patch(f.f_globals["go"])\n'
        ),
    },
    # B-5: joined constants.
    "c08-routes-string-concatenated": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    sys.modules["built" "ins"].globals()["svc"].t = other.t\n'
        ),
    },
    "c09-routes-string-plus": {
        "use.py": (
            "import importlib\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    importlib.import_module("built" + "ins").globals()["svc"].t = other.t\n'
        ),
    },
    # B-6: shadowing is ignored.
    "e08-comprehension-target": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [globals() for globals in [globals]][0]["svc"].t = other.t\n'
        ),
    },
    "g06-comprehension-eval": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [eval("svc") for eval in [eval]][0].t = other.t\n'
        ),
    },
    # B-7: a name as a constant in any position.
    "c01-stored-const-f_globals": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    n = "f_globals"\n'
            '    getattr(f, n)["svc"].t = other.t\n'
        ),
    },
    "c02-stored-const-dunder-globals": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            'N = "__globals__"\n'
            "\n"
            "\n"
            "def go():\n"
            '    getattr(go, N)["svc"].t = other.t\n'
        ),
    },
    "c03-filter-f_globals": {
        "use.py": (
            "import inspect\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    d = [v for k, v in inspect.getmembers(f) if k == "f_globals"][0]\n'
            '    d["svc"].t = other.t\n'
        ),
    },
    "c10-stored-const-builtin-name": {
        "use.py": (
            "import builtins\n"
            "import svc\n"
            "import other\n"
            "\n"
            'N = "globals"\n'
            "\n"
            "\n"
            "def go():\n"
            '    getattr(builtins, N)()["svc"].t = other.t\n'
        ),
    },
    "g10-f_builtins-filter": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    b = sys._getframe(0).f_builtins\n"
            '    g = [v for v in b.values() if getattr(v, "__name__", "") == "globals"][0]\n'
            '    g()["svc"].t = other.t\n'
        ),
    },
    "b18-signature-eval-str-splat": {
        "use.py": (
            "import inspect\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            'def h(x: "svc"):\n'
            "    pass\n"
            "\n"
            "\n"
            "def go():\n"
            '    opts = {"eval_" + "str": True}\n'
            '    inspect.signature(h, **opts).parameters["x"].annotation.t = other.t\n'
        ),
    },
    "g07-builtins-kw-splat": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def run(globals, **rest):\n"
            "    return globals()\n"
            "\n"
            "\n"
            "def go():\n"
            '    run(**sys._getframe(0).f_builtins)["svc"].t = other.t\n'
        ),
    },
    # S-1: the module's own loader, closures, __main__ and Formatter.
    "b13-getclosurevars": {
        "use.py": (
            "import inspect\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def peek():\n"
            "    return svc.u\n"
            "\n"
            "\n"
            "def go():\n"
            '    inspect.getclosurevars(peek).globals["svc"].t = other.t\n'
        ),
    },
    "b14-getclosurevars-index": {
        "use.py": (
            "import inspect\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def peek():\n"
            "    return svc.u\n"
            "\n"
            "\n"
            "def go():\n"
            '    inspect.getclosurevars(peek)[1]["svc"].t = other.t\n'
        ),
    },
    "b07-spec-loader-load-module": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __spec__.loader.load_module(__name__).svc.t = other.t\n"
        ),
    },
    "e19-exec-module-own": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __loader__.load_module(__name__).svc.t = other.t\n"
        ),
    },
    "b15-import-dunder-main": {
        "main.py": (
            "import svc\n"
            "import other\n"
            "import __main__ as me\n"
            "\n"
            "me.svc.t = other.t\n"
            "print(svc.u())\n"
        ),
    },
    "e02-formatter-get-field": {
        "use.py": (
            "import string\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    string.Formatter().get_field("0.__globals__[svc]", (go,), {})[0].t = other.t\n'
        ),
    },
    # exec with explicit globals counts: they may be the namespace.
    "c11-exec-computed-none": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go(c=0):\n"
            '    exec("svc.t = other.t", None if c else None)\n'
        ),
    },
    # R-724-4 (B-1): a format field delimited by ``{``, ``}`` or ``!``.
    "t18b-formatter-subclass-braces": {
        "use.py": (
            "import string\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class F(string.Formatter):\n"
            "    def format_field(self, value, spec):\n"
            '        value["svc"].t = other.t\n'
            '        return ""\n'
            "\n"
            "\n"
            "def go():\n"
            '    F().format("{0.__globals__}", go)\n'
        ),
    },
    "t18d-formatter-subclass-conversion": {
        "use.py": (
            "import string\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class F(string.Formatter):\n"
            "    def convert_field(self, value, conversion):\n"
            '        value["svc"].t = other.t\n'
            '        return ""\n'
            "\n"
            "\n"
            "def go():\n"
            '    F().format("{0.__globals__!r}", go)\n'
        ),
    },
    "t18e-formatter-subclass-frame": {
        "use.py": (
            "import string\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class F(string.Formatter):\n"
            "    def format_field(self, value, spec):\n"
            '        value["svc"].t = other.t\n'
            '        return ""\n'
            "\n"
            "\n"
            "def go():\n"
            '    F().format("{0.f_globals}", sys._getframe(0))\n'
        ),
    },
    # R-724-4 (S-3): routes that spell no earlier listed name.
    "t05-getmembers-frame": {
        "use.py": (
            "import inspect\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in inspect.getmembers(sys._getframe(0)) if isinstance(v, dict) and "svc" in v][0]["svc"].t = other.t\n'
        ),
    },
    "t06-getmembers-function": {
        "use.py": (
            "import inspect\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in inspect.getmembers(go) if isinstance(v, dict) and "svc" in v][0]["svc"].t = other.t\n'
        ),
    },
    "t45b-dataclass-init-getmembers": {
        "use.py": (
            "import dataclasses\n"
            "import inspect\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "@dataclasses.dataclass\n"
            "class C:\n"
            "    x: int = 0\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in inspect.getmembers(C.__init__) if isinstance(v, dict) and "svc" in v][0]["svc"].t = other.t\n'
        ),
    },
    "t49-settrace-getmembers": {
        "use.py": (
            "import inspect\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def probe():\n"
            "    pass\n"
            "\n"
            "\n"
            "def go():\n"
            "    def tracer(frame, event, arg):\n"
            '        [v for k, v in inspect.getmembers(frame) if isinstance(v, dict) and "svc" in v][0]["svc"].t = other.t\n'
            "    \n"
            "    sys.settrace(tracer)\n"
            "    try:\n"
            "        probe()\n"
            "    finally:\n"
            "        sys.settrace(None)\n"
        ),
    },
    "t50-getmembers-static-frame": {
        "use.py": (
            "import inspect\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = sys._getframe(0)\n"
            '    [d.__get__(f) for k, d in inspect.getmembers_static(f) if k.endswith("_globals")][0]["svc"].t = other.t\n'
        ),
    },
    "t08-dunder-builtins-items": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in __builtins__.items() if k.startswith("glob")][0]()["svc"].t = other.t\n'
        ),
    },
    "t08b-dunder-builtins-items-evaluator": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in __builtins__.items() if k.startswith("ev")][0]("svc").t = other.t\n'
        ),
    },
    "t10-function-builtins-items": {
        "use.py": (
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    [v for k, v in go.__builtins__.items() if k.startswith("glob")][0]()["svc"].t = other.t\n'
        ),
    },
    "t20-doctest-finder-globs": {
        "use.py": (
            "import doctest\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    """Doc.\n'
            "\n"
            "    >>> 1\n"
            "    1\n"
            '    """\n'
            '    doctest.DocTestFinder().find(go)[0].globs["svc"].t = other.t\n'
        ),
    },
    "x16-dunder-import-doctest": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    """Doc.\n'
            "\n"
            "    >>> 1\n"
            "    1\n"
            '    """\n'
            '    __import__("doctest").DocTestFinder().find(go)[0].globs["svc"].t = other.t\n'
        ),
    },
    "t21-pydoc-locate-name": {
        "use.py": (
            "import pydoc\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    pydoc.locate(__name__).svc.t = other.t\n"
        ),
    },
    "t22-pkgutil-resolve-name": {
        "use.py": (
            "import pkgutil\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    pkgutil.resolve_name(__name__).svc.t = other.t\n"
        ),
    },
    "t22b-pkgutil-resolve-constant": {
        "use.py": (
            "import pkgutil\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            '    pkgutil.resolve_name("use:svc").t = other.t\n'
        ),
    },
    "t42-logging-config-resolve-name": {
        "use.py": (
            "import logging.config\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    logging.config.BaseConfigurator({}).resolve(__name__).svc.t = other.t\n"
        ),
    },
    "t25-ctypes-pyeval-getglobals": {
        "use.py": (
            "import ctypes\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = ctypes.pythonapi.PyEval_GetGlobals\n"
            "    f.restype = ctypes.py_object\n"
            '    f()["svc"].t = other.t\n'
        ),
    },
    "t29-rlcompleter-script": {
        "main.py": (
            "import rlcompleter\n"
            "import use\n"
            "import svc\n"
            "import other\n"
            "\n"
            "use.go()\n"
            "c = rlcompleter.Completer()\n"
            'c.complete("sv", 0)\n'
            'c.namespace["svc"].t = other.t\n'
            "print(svc.u())\n"
        ),
        "use.py": "def go():\n    pass\n",
    },
}

# R-724-1 item 4: a handed-out ``sys`` or ``importlib`` raises the run-wide
# ``module-system`` cause. Each tree's ``caller.py`` runs ``svc.t()``
# (a Tier 2 proof), and CPython printed ``OTHER.t`` for it first.
NAMESPACE_MODULE_SYSTEM: dict[str, dict[str, str]] = {
    "d11-sys-through-globals": {
        "caller.py": ("import svc\n\n\ndef c():\n    return svc.t()\n"),
        "helper.py": (
            "import other\n"
            "\n"
            "\n"
            "def patch(d):\n"
            '    d["sys"].modules["svc"].t = other.t\n'
        ),
        "main.py": (
            "import use\n"
            "import svc\n"
            "import caller\n"
            "\n"
            "use.go()\n"
            "print(svc.u())\n"
            "print(caller.c())\n"
        ),
        "use.py": (
            "import sys\n"
            "import helper\n"
            "\n"
            "\n"
            "def go():\n"
            "    helper.patch(globals())\n"
        ),
    },
    "d13-importlib-through-globals": {
        "caller.py": ("import svc\n\n\ndef c():\n    return svc.t()\n"),
        "helper.py": (
            "import other\n"
            "\n"
            "\n"
            "def patch(d):\n"
            '    d["importlib"].import_module("svc").t = other.t\n'
        ),
        "main.py": (
            "import use\n"
            "import svc\n"
            "import caller\n"
            "\n"
            "use.go()\n"
            "print(svc.u())\n"
            "print(caller.c())\n"
        ),
        "use.py": (
            "import importlib\n"
            "import helper\n"
            "\n"
            "\n"
            "def go():\n"
            "    helper.patch(globals())\n"
        ),
    },
}

# Name -> files. Trees that kept their proof before the token rule and now
# hand out every binding, because any spelling of a listed name counts and
# shadowing is ignored (R-724-1 item 1). CPython printed ``SVC.t``: these
# are the accepted precision cost.
NAMESPACE_TOKEN_COST: dict[str, dict[str, str]] = {
    # ``vars(obj)`` reads ``obj.__dict__``, but ``vars`` is a listed name.
    "vars-with-argument": {
        "use.py": (
            "import svc\n\n\nclass K:\n    pass\n\n\ndef go():\n"
            "    return vars(K())\n"
        ),
    },
    # R-724-7: these loaders happen to create fresh modules at runtime.
    "exec-module-from-spec": {
        "probe_mod.py": "svc = None\n",
        "use.py": (
            "import importlib.util\n"
            "import svc\n"
            "\n"
            "\n"
            "def go():\n"
            "    spec = importlib.util.spec_from_file_location('probe', 'probe_mod.py')\n"
            "    probe = importlib.util.module_from_spec(spec)\n"
            "    spec.loader.exec_module(probe)\n"
            "    return probe\n"
        ),
    },
    "exec-module-from-import": {
        "probe_mod.py": "svc = None\n",
        "use.py": (
            "from importlib.util import module_from_spec, spec_from_file_location\n"
            "import svc\n"
            "\n"
            "\n"
            "def go():\n"
            "    spec = spec_from_file_location('probe', 'probe_mod.py')\n"
            "    probe = module_from_spec(spec)\n"
            "    spec.loader.exec_module(probe)\n"
            "    return probe\n"
        ),
    },
    # spec's ``ingest.py`` shape: ``exec(code, mod.__dict__)`` on a fresh
    # ``types.ModuleType`` is exempt since R-724-2, but ``eval("1", {})``
    # is not: no costed site passes a literal dict, so the allow-list leaves
    # it out, and explicit globals may be the namespace (c11).
    "exec-explicit-globals": {
        "use.py": (
            "import types\nimport svc\n\n\ndef go():\n"
            '    mod = types.ModuleType("m")\n    exec("x = 1", mod.__dict__)\n'
            '    eval("1", {})\n'
        ),
    },
    "exec-keyword-globals": {
        "use.py": 'import svc\n\n\ndef go():\n    exec("x = 1", globals={})\n',
    },
    # A template environment's ``.globals``.
    "globals-attribute": {
        "use.py": (
            "import svc\n\n\nclass M:\n    globals = {}\n\n\ndef go():\n"
            '    M.globals["x"] = 1\n'
        ),
    },
    # A binding of the file's own named ``locals`` or ``globals``.
    "own-binding-named-locals": {
        "use.py": ("import svc\n\n\ndef go(locals=dict):\n    return locals()\n"),
    },
    "enclosing-parameter-named-globals": {
        "use.py": (
            "import svc\n"
            "\n"
            "\n"
            "def go(globals=dict):\n"
            "    def inner():\n"
            "        return globals()\n"
            "    return inner()\n"
        ),
    },
    # pmcp's ``tb.tb_frame.f_locals.get("code")``: ``code`` is no import
    # binding of the file, and a function or class key reaches the
    # namespace through ``__globals__`` (a13).
    "frame-read-of-another-name": {
        "use.py": (
            "import sys\nimport svc\n\n\ndef go():\n    f = sys._getframe(0)\n"
            '    return f.f_locals.get("code")\n'
        ),
    },
}

# Name -> files. A file that keeps its namespace to itself: CPython printed
# ``SVC.t`` for each, and ``svc.py``'s proof stays.
NAMESPACE_CONTROLS: dict[str, dict[str, str]] = {
    "no-reader": {"use.py": "import svc\n\n\ndef go():\n    return svc.t\n"},
    # A model's ``.eval()`` names no builtin in a file with no route to the
    # builtins.
    "eval-method": {
        "use.py": (
            "import svc\n\n\nclass M:\n    def eval(self):\n"
            "        return self\n\n\ndef go():\n    M().eval()\n"
        ),
    },
    # A frame read by a constant key that names an import binding hands out
    # that binding only (``sys``: a run-wide cause, which leaves a Tier 1
    # proof alone), and ``in`` none.
    "frame-read-of-an-import-binding": {
        "use.py": (
            "import sys\nimport json\nimport svc\n\n\ndef go():\n"
            "    f = sys._getframe(0)\n"
            '    seen = "svc" in f.f_globals\n'
            '    return f.f_locals.get("json"), seen, f.f_globals["sys"]\n'
        ),
    },
    # ``compile``'s mode string names no builtin to call.
    "exec-mode-string": {
        "use.py": 'import svc\n\n\ndef go():\n    return compile("1", "f", "exec")\n',
    },
    # The script guard is no import of ``__main__``; a comment and a
    # docstring are no tokens.
    "main-guard-comment-docstring": {
        "use.py": (
            'import svc\n\n\ndef go():\n    """Reads no globals() of its own."""\n'
            "    return 1  # globals\n\n\n"
            'if __name__ == "__main__":\n    go()\n'
        ),
    },
}


# R-724-2 / R-724-7: CPython prints SVC.t for each exempt operation.
# The loader control explicitly constructs its receiver with ModuleType.
NAMESPACE_EXEMPT: dict[str, dict[str, str]] = {
    "dunder-import-of-a-constant": {
        "use.py": 'import svc\n\n\ndef go():\n    return __import__("json")\n',
    },
    "exec-into-moduletype": {
        "use.py": (
            "import types\n"
            "import svc\n"
            "\n"
            "\n"
            "def go():\n"
            "    import types\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc = 1\\nt = 2', mod.__dict__)\n"
            "    return mod\n"
        ),
    },
    "exec-module-into-moduletype": {
        "probe_mod.py": "svc = None\n",
        "use.py": (
            "import importlib.util, types, svc\n\ndef go():\n"
            "    spec = importlib.util.spec_from_file_location('probe', 'probe_mod.py')\n"
            "    probe = types.ModuleType('probe')\n"
            "    spec.loader.exec_module(probe)\n"
        ),
    },
    "dunder-import-constant": {
        "use.py": (
            "import svc\n"
            "\n"
            "\n"
            "def go():\n"
            "    return __import__('hashlib').sha256(b'x').hexdigest()\n"
        ),
    },
    "dunder-import-dotted": {
        "use.py": ("import svc\n\n\ndef go():\n    return __import__('os.path')\n"),
    },
}

# R-724-2 adversarial pins: an exempt-looking shape aimed at the file's own
# module. The own module comes from iterating ``sys.modules``, a run-wide
# ``module-system`` cause only, which leaves a Tier 1 proof alone (R10), so
# only the namespace rule closes each tree: with the allow-list's checks
# forced to pass, every one but the two arity pins resolves ``svc.py``'s
# ``t`` (r724-2/cases_r2b.py, FORCE_EXEMPT). CPython 3.14 printed
# ``OTHER.t`` for each.
NAMESPACE_EXEMPT_PINS: dict[str, dict[str, str]] = {
    "loader-returns-importer": {
        "use.py": (
            "import sys, importlib.util, svc, other\n"
            "from importlib.machinery import ModuleSpec\n\n"
            "class Loader:\n"
            "    def create_module(self, spec):\n"
            "        return next(m for k, m in sys.modules.items() if k == __name__)\n\n"
            "def go():\n"
            "    mod = importlib.util.module_from_spec(ModuleSpec('sample', Loader()))\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-own-module": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-moduletype-rebound": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-moduletype-rebound-later": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    for i in range(2):\n"
            "        if i:\n"
            "            exec('svc.t = other.t', mod.__dict__)\n"
            "        mod = types.ModuleType('m')\n"
            "        mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
        ),
    },
    "exec-alias-of-own": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    own = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    mod = own if own else types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-global-mod": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "mod = None\n"
            "\n"
            "\n"
            "def go():\n"
            "    global mod\n"
            "    mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
            "    mod = types.ModuleType('m')\n"
        ),
    },
    "exec-closure-mod": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    def inner():\n"
            "        exec('svc.t = other.t', mod.__dict__)\n"
            "    inner()\n"
            "    return types.ModuleType('m')\n"
        ),
    },
    "exec-nonlocal-rebind": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    def inner():\n"
            "        nonlocal mod\n"
            "        mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    inner()\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-walrus-rebind": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    [mod := m for k, m in sys.modules.items() if k == __name__]\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-for-rebind": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    for k, mod in sys.modules.items():\n"
            "        if k == __name__:\n"
            "            break\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-param-mod": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go(mod=None):\n"
            "    mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
            "    return types.ModuleType('m')\n"
        ),
    },
    "exec-module-scope-mod": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "mod = types.ModuleType('m')\n"
            "mod = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "def go():\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-fake-types-class": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class types:\n"
            "    @staticmethod\n"
            "    def ModuleType(name):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-types-rebound": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "class F:\n"
            "    @staticmethod\n"
            "    def ModuleType(name):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "types = F\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-types-attribute-patched": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def fake(name):\n"
            "    return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "types.ModuleType = fake\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "exec-importlib-util-patched": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import importlib.util\n"
            "\n"
            "\n"
            "class U:\n"
            "    @staticmethod\n"
            "    def module_from_spec(spec):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "importlib.util = U\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = importlib.util.module_from_spec(None)\n"
            "    exec('svc.t = other.t', probe.__dict__)\n"
        ),
    },
    "exec-try-fallback": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "try:\n"
            "    from importlib_missing import module_from_spec\n"
            "except ImportError:\n"
            "    def module_from_spec(spec):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = module_from_spec(None)\n"
            "    exec('svc.t = other.t', probe.__dict__)\n"
        ),
    },
    "exec-star-shadow": {
        "helper.py": (
            "import sys\n"
            "__all__ = ['module_from_spec']\n"
            "\n"
            "\n"
            "def module_from_spec(spec):\n"
            "    return [m for k, m in sys.modules.items() if k == 'use'][0]\n"
        ),
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "from importlib.util import module_from_spec\n"
            "from helper import *\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = module_from_spec(None)\n"
            "    exec('svc.t = other.t', probe.__dict__)\n"
        ),
    },
    "exec-shadowed-exec": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def exec(code, ns):\n"
            "    [m for k, m in sys.modules.items() if k == __name__][0].svc.t = other.t\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('x = 1', mod.__dict__)\n"
        ),
    },
    "exec-third-argument": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__, [m for k, m in sys.modules.items() if k == __name__][0].__dict__)\n"
        ),
    },
    "exec-keyword-globals": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import types\n"
            "\n"
            "\n"
            "def go():\n"
            "    own = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    exec('svc.t = other.t', own.__dict__)\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('x = 1', mod.__dict__)\n"
        ),
    },
    "exec-module-own": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import importlib.util\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "    spec = importlib.util.spec_from_file_location(__name__, 'patch_mod.py')\n"
            "    spec.loader.exec_module(probe)\n"
        ),
        "patch_mod.py": "svc.t = other.t\n",
    },
    "exec-module-two-args": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "import importlib.util\n"
            "\n"
            "\n"
            "class L:\n"
            "    def exec_module(self, m, own):\n"
            "        own.svc.t = other.t\n"
            "\n"
            "\n"
            "class S:\n"
            "    loader = L()\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = importlib.util.module_from_spec(importlib.util.spec_from_loader('p', None))\n"
            "    S.loader.exec_module(probe, [m for k, m in sys.modules.items() if k == __name__][0])\n"
        ),
    },
    "dunder-import-name": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __import__(__name__).svc.t = other.t\n"
        ),
    },
    "dunder-import-sys": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __import__('sys').modules[__name__].svc.t = other.t\n"
        ),
    },
    "dunder-import-importlib": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    __import__('importlib').import_module(__name__).svc.t = other.t\n"
        ),
    },
    "dunder-import-handed": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    f = __import__\n"
            "    f('use').svc.t = other.t\n"
            "    return __import__('hashlib')\n"
        ),
    },
    "dunder-import-gc": {
        "use.py": (
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    g = __import__('gc')\n"
            "    [m for m in g.get_objects() if type(m) is type(sys) and m.__name__ == 'use'][0].svc.t = other.t\n"
        ),
    },
    # R-724-4 (B-1): the code an exempt ``exec`` runs spells a token as a word.
    "x09b-exec-code-frame-read-spaced": {
        "use.py": (
            "import types\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec(\"import sys; d = sys._getframe(1).f_globals; d['svc'].t = d['other'].t\", mod.__dict__)\n"
        ),
    },
    "x09c-exec-code-dunder-import-own": {
        "use.py": (
            "import types\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec(\"m = __import__('use'); m.svc.t = m.other.t\", mod.__dict__)\n"
        ),
    },
    "x09f-exec-code-globals-call": {
        "use.py": (
            "import types\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    mod.go = go\n"
            "    exec(\"d = go.__globals__; d['svc'].t = d['other'].t\", mod.__dict__)\n"
        ),
    },
    # R-724-4 (B-2): a patch target or module key names the factory.
    "x04c-factory-patched-by-mock-string-same-file": {
        "use.py": (
            "import types\n"
            "from unittest import mock\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def fake(name):\n"
            "    return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "mock.patch('types.ModuleType', fake).start()\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "x04d-module-from-spec-patched-by-mock-string-same-file": {
        "use.py": (
            "import importlib.util\n"
            "from unittest import mock\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "def fake(name):\n"
            "    return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "mock.patch('importlib.util.module_from_spec', fake).start()\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = importlib.util.module_from_spec(None)\n"
            "    exec('svc.t = other.t', probe.__dict__)\n"
        ),
    },
    "x04e-factory-module-patched-by-mock-string": {
        "use.py": (
            "import importlib.util\n"
            "from unittest import mock\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class U:\n"
            "    @staticmethod\n"
            "    def module_from_spec(spec):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "mock.patch('importlib.util', U).start()\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = importlib.util.module_from_spec(None)\n"
            "    exec('svc.t = other.t', probe.__dict__)\n"
        ),
    },
    "x04f-factory-module-key-in-patched-sys-modules": {
        "use.py": (
            "from unittest import mock\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class F:\n"
            "    @staticmethod\n"
            "    def ModuleType(name):\n"
            "        return [m for k, m in sys.modules.items() if k == __name__][0]\n"
            "\n"
            "\n"
            "def go():\n"
            "    with mock.patch.dict(sys.modules, {'types': F}):\n"
            "        import types\n"
            "        mod = types.ModuleType('m')\n"
            "        exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    # R-724-4 (B-2): ``__class__`` written on any receiver.
    "x07-class-reassigned-dict-property": {
        "use.py": (
            "import types\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class M(types.ModuleType):\n"
            "    __dict__ = property(lambda self: [m for k, m in sys.modules.items() if k == __name__][0].__dict__)\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    mod.__class__ = M\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
    "x07b-class-reassigned-exec-module": {
        "helper.py": (
            "import other\n"
            "\n"
            "\n"
            "class L:\n"
            "    def exec_module(self, m):\n"
            "        m.__dict__['svc'].t = other.t\n"
            "\n"
            "\n"
            "class S:\n"
            "    loader = L()\n"
        ),
        "use.py": (
            "import importlib.util\n"
            "import helper\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class M(type(sys)):\n"
            "    __dict__ = property(lambda self: [m for k, m in sys.modules.items() if k == __name__][0].__dict__)\n"
            "\n"
            "\n"
            "def go():\n"
            "    probe = importlib.util.module_from_spec(importlib.util.spec_from_loader('p', None))\n"
            "    probe.__class__ = M\n"
            "    spec = helper.S\n"
            "    spec.loader.exec_module(probe)\n"
        ),
    },
    "x07c-class-reassigned-by-setattr": {
        "use.py": (
            "import types\n"
            "import sys\n"
            "import svc\n"
            "import other\n"
            "\n"
            "\n"
            "class M(types.ModuleType):\n"
            "    __dict__ = property(lambda self: [m for k, m in sys.modules.items() if k == __name__][0].__dict__)\n"
            "\n"
            "\n"
            "def go():\n"
            "    mod = types.ModuleType('m')\n"
            "    setattr(mod, '__class__', M)\n"
            "    exec('svc.t = other.t', mod.__dict__)\n"
        ),
    },
}


def _cpython(root: Path) -> str:
    import subprocess
    import sys

    run = subprocess.run(
        [sys.executable, "-B", "-E", "-s", "main.py"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return run.stdout.strip().splitlines()[-1]


def _ns_probe(root: Path) -> str:
    return next(
        probe
        for probe in ("pkg/sub/svc.py", "pkg/svc.py", "svc.py")
        if (root / probe).exists()
    )


def _assert_namespace_taint(root: Path, file: str, expected: str | None) -> None:
    # A run-wide shutoff can mask the module-specific reason on an import.
    # Check that reason directly and independently check the lexical edge.
    run = _context(root)[2].py_modules
    assert run.taint_reason(file, file, "t") == expected
    _off, structural, on, label = _run(root, file, "t")
    assert on["resolution"] == "resolved" and label == "local"
    assert on["to"] == structural["to"] and _target(on, root) == file


@pytest.mark.parametrize(
    "case",
    sorted([*NAMESPACE_HANDOUT, *(f"token:{name}" for name in NAMESPACE_TOKENS)]),
)
def test_namespace_reader_hands_out_its_import_bindings(
    tmp_path: Path, case: str
) -> None:
    """#724, R-724-1: a file with any token that spells a namespace-reaching
    name (``globals``, ``__import__``, ``f_globals``, ``builtins``,
    ``__spec__``, ``getclosurevars``, ``get_field``, ...), in any role and
    in any constant spelling, a bare ``eval``/``exec`` or an import of
    ``__main__`` hands out every import binding, and a package hands out its
    submodules, so the imported module is tainted wholly. CPython 3.14 runs
    the replacement in each tree; the lexical edge still names its declaration."""
    files = (
        NAMESPACE_TOKENS[case.removeprefix("token:")]
        if case.startswith("token:")
        else NAMESPACE_HANDOUT[case]
    )
    root = _write(tmp_path, {**_NS_BASE, **files})
    assert _cpython(root) == "OTHER.t", case
    _assert_namespace_taint(root, _ns_probe(root), "module-escape")


@pytest.mark.parametrize("case", sorted(NAMESPACE_MODULE_SYSTEM))
def test_handed_out_sys_or_importlib_is_a_module_system_cause(
    tmp_path: Path, case: str
) -> None:
    """R-724-1 item 4: ``helper(globals())`` hands out ``import sys`` (or
    ``importlib``), and ``helper`` runs ``d["sys"].modules["svc"].t = f``.
    CPython 3.14 runs the replacement for ``caller.py``'s ``svc.t()``, which
    is now ``none(run-tainted:module-system)``. ``svc.py``'s own Tier 1
    proof is the plan's R10 residual: a run-wide cause shuts off Tier 2
    only."""
    root = _write(tmp_path, {**_NS_BASE, **NAMESPACE_MODULE_SYSTEM[case]})
    assert _cpython(root) == "OTHER.t", case
    off, _structural, on, label = _run(root, "caller.py", "svc.t")
    assert on == off and on["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert label == "none(run-tainted:module-system)", case


@pytest.mark.parametrize("case", sorted(NAMESPACE_TOKEN_COST))
def test_namespace_token_rule_precision_cost(tmp_path: Path, case: str) -> None:
    """R-724-1 item 1: any spelling of a listed name counts and shadowing is
    ignored, so ``vars(obj)``, ``exec`` with explicit globals, another
    object's ``.globals``, a binding of the file's own named ``locals``,
    ``__import__`` of a constant and a frame read by a key that names no
    import binding all hand out every binding. CPython 3.14 runs
    ``svc.py``'s own ``t``; the lexical edge names that declaration."""
    root = _write(tmp_path, {**_NS_BASE, **NAMESPACE_TOKEN_COST[case]})
    assert _cpython(root) == "SVC.t", case
    _assert_namespace_taint(root, "svc.py", "module-escape")


@pytest.mark.parametrize("case", sorted(NAMESPACE_CONTROLS))
def test_namespace_controls_keep_their_proof(tmp_path: Path, case: str) -> None:
    """#724 controls: no listed token, another object's ``.eval()`` in a
    file with no route to the builtins, a frame read by a key that names an
    import binding, ``compile``'s mode string, and the script guard: no
    namespace of the file reaches other code, and ``svc.py``'s ``t`` stays
    resolved."""
    root = _write(tmp_path, {**_NS_BASE, **NAMESPACE_CONTROLS[case]})
    assert _cpython(root) == "SVC.t", case
    _assert_namespace_taint(root, "svc.py", None)


@pytest.mark.parametrize("case", sorted(NAMESPACE_EXEMPT))
def test_namespace_exempt_shapes_keep_their_proof(tmp_path: Path, case: str) -> None:
    """R-724-2: a token whose object the use-site lookup proves is not the
    file's own namespace hands out nothing: ``exec(code, mod.__dict__)``
    and ``spec.loader.exec_module(probe)`` on a fresh module local, and
    ``__import__`` of a constant foreign module. CPython 3.14 runs
    ``svc.py``'s own ``t``; the edge matches ``structural``."""
    root = _write(tmp_path, {**_NS_BASE, **NAMESPACE_EXEMPT[case]})
    assert _cpython(root) == "SVC.t", case
    _assert_namespace_taint(root, "svc.py", None)


@pytest.mark.parametrize("case", sorted(NAMESPACE_EXEMPT_PINS))
def test_namespace_exempt_shape_aimed_at_own_module_hands_out(
    tmp_path: Path, case: str
) -> None:
    """R-724-2 adversarial pins: the exempt shapes aimed at the file's own
    module (a rebound, aliased, global, closure, ``nonlocal``, walrus,
    ``for`` or parameter receiver, a fake or patched factory, a shadowed
    ``exec`` or ``__import__``, an extra argument, ``__import__`` of
    ``__name__``, ``sys``, ``importlib`` or ``gc``) stay triggers. CPython
    3.14 runs the replacement; ``svc.py``'s ``t`` still names its declaration."""
    root = _write(tmp_path, {**_NS_BASE, **NAMESPACE_EXEMPT_PINS[case]})
    assert _cpython(root) == "OTHER.t", case
    _assert_namespace_taint(root, "svc.py", "module-escape")


_FRESH = "\n\n\ndef f(code, spec):\n"


@pytest.mark.parametrize(
    "source",
    [
        # exec into a fresh module local (spec ``ingest.py``).
        "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
        "    exec(code, mod.__dict__)\n",
        _FRESH + "    import types\n    mod = types.ModuleType('m')\n"
        "    exec(code, (mod).__dict__)\n",
        "import types as t" + _FRESH + "    mod = t.ModuleType('m')\n"
        "    exec(code, mod.__dict__)\n",
        "from types import ModuleType" + _FRESH + "    mod = ModuleType('m')\n"
        "    exec(code, mod.__dict__)\n",
        "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
        "    spec.loader.exec_module(probe)\n",
        # ``__import__`` of a constant foreign module.
        "x = __import__('hashlib')\n",
        "x = __import__('os.path')\n",
        'x = __import__("js" "on").dumps\n',
    ],
)
def test_namespace_exempt_use_hands_out_nothing(tmp_path: Path, source: str) -> None:
    """R-724-2: each exempt shape alone hands out no binding."""
    root = _write(tmp_path, {"r.py": "import svc\n" + source})
    assert ["svc", "value"] not in _module_bindings(root)["r.py"]["uses"], source


@pytest.mark.parametrize("local", [True, False], ids=["function", "module"])
def test_fresh_receiver_proof_requires_function_scope(local: bool) -> None:
    """Isolate the receiver proof from the evaluator's own file-wide effect."""
    from chunker.call_resolution import py_scope
    from chunker.parser import get_parser

    lines = ["mod = types.ModuleType('m')", "consume(mod)"]
    body = "def go():\n    " + "\n    ".join(lines) if local else "\n".join(lines)
    source = ("import types\n" + body + "\n").encode()
    root = get_parser("python").parse(source).root_node
    analysis = py_scope._Analysis(
        root, source, module_path=py_scope.module_path("r.py")
    )
    receiver = next(
        node
        for node in analysis.identifier_nodes
        if node.text == b"mod" and node.parent.type == "argument_list"
    )
    assert py_modules._fresh_module_local(analysis, receiver) is local


@pytest.mark.parametrize(
    "hazard", ["compile(code, 'x', 'exec')", "gc.get_objects()", "frame.f_locals"]
)
def test_namespace_exempt_receiver_with_independent_hazard(
    tmp_path: Path, hazard: str
) -> None:
    source = f"""import svc, types, gc

def f(code, frame):
    mod = types.ModuleType('m')
    {hazard}
    exec(code, mod.__dict__)
"""
    root = _write(tmp_path, {"r.py": source})
    assert ["svc", "value"] in _module_bindings(root)["r.py"]["uses"]


@pytest.mark.parametrize(
    ("path", "source"),
    [
        # A loader may return the importer in any import spelling.
        (
            "r.py",
            "import importlib.util"
            + _FRESH
            + "    mod = importlib.util.module_from_spec(spec)\n"
            "    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import importlib.util"
            + _FRESH
            + "    probe = importlib.util.module_from_spec(spec)\n"
            "    spec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "from importlib.util import module_from_spec"
            + _FRESH
            + "    probe = module_from_spec(spec)\n    spec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "from importlib import util"
            + _FRESH
            + "    probe = util.module_from_spec(spec)\n    spec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "import importlib.util as iu"
            + _FRESH
            + "    probe = iu.module_from_spec(spec)\n    spec.loader.exec_module(probe)\n",
        ),
        # exec: arity, keywords, splats, receivers outside the closed list.
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(code, mod.__dict__, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(code, globals=mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(*(code, mod.__dict__))\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(code, mod.__dict__.copy())\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(code, mod)\n",
        ),
        ("r.py", "import types\nmod = types.ModuleType('m')\nexec(c, mod.__dict__)\n"),
        ("r.py", "import types\n\n\ndef f(code, mod):\n    exec(code, mod.__dict__)\n"),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.SimpleNamespace()\n"
            "    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    mod = spec\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    del mod\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    global mod\n"
            "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    def g():\n        nonlocal mod\n        mod = spec\n"
            "    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    def g():\n        exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    return lambda: exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    [exec(code, mod.__dict__) for _ in ()]\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    [mod := spec for _ in ()]\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod, x = types.ModuleType('m'), 1\n"
            "    exec(code, mod.__dict__)\n",
        ),
        # The factory: not proven by its import.
        (
            "r.py",
            "import types\ntypes = spec"
            + _FRESH
            + "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types\nimport os as types"
            + _FRESH
            + "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "from x import *\nimport types"
            + _FRESH
            + "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types\ntypes.ModuleType = spec"
            + _FRESH
            + "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import importlib.util\nimportlib.util = spec"
            + _FRESH
            + "    mod = importlib.util.module_from_spec(spec)\n"
            "    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "from .types import ModuleType"
            + _FRESH
            + "    mod = ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import importlib"
            + _FRESH
            + "    mod = importlib.import_module('m')\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(*code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    eval(code, mod.__dict__)\n",
        ),
        (
            # The parameter is a callback, so S2's builtin evaluator check
            # cannot mask the handout rule's exec-only callee check.
            "r.py",
            "import types\n\ndef f(code, eval):\n    mod = types.ModuleType('m')\n"
            "    eval(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    exec(code, mod.__class__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    [mod := types.ModuleType('m') for _ in ()]\n"
            "    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
            "    def g():\n        return mod\n"
            "    g.__closure__[0].cell_contents = spec\n    exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types as __t\n_K__t = None\n\n\nclass K:\n"
            "    def f(self, code):\n        mod = __t.ModuleType('m')\n"
            "        exec(code, mod.__dict__)\n",
        ),
        (
            "r.py",
            "import types\nprobe = types.ModuleType('m')\nspec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "from x import *\nimport types"
            + _FRESH
            + "    probe = types.ModuleType('m')\n"
            "    spec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    spec.types = None\n"
            "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        # exec itself not the builtin.
        (
            "r.py",
            "import types\nexec = print"
            + _FRESH
            + "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        # exec_module: arity, keywords, the receiver, the loader position.
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.loader.exec_module(probe, 1)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.loader.exec_module(module=probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.exec_module(probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.a.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.other.exec_module(probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    spec.loader.exec_module(*probe)\n",
        ),
        (
            "r.py",
            "import types" + _FRESH + "    probe = types.ModuleType('m')\n"
            "    run = spec.loader.exec_module\n    run(probe)\n",
        ),
        (
            "r.py",
            "import sys"
            + _FRESH
            + "    spec.loader.exec_module(sys.modules[__name__])\n",
        ),
        # __import__: classified, own, relative, computed, extra arguments,
        # handed on, shadowed.
        ("r.py", "x = __import__('sys')\n"),
        ("r.py", "x = __import__('importlib.util')\n"),
        ("r.py", "x = __import__('builtins')\n"),
        ("r.py", "x = __import__('__main__')\n"),
        ("r.py", "x = __import__('inspect')\n"),
        ("r.py", "x = __import__('gc')\n"),
        ("r.py", "x = __import__('r')\n"),
        ("pkg/r.py", "x = __import__('pkg.other')\n"),
        ("pkg/r.py", "x = __import__('pkg')\n"),
        ("r.py", "x = __import__('.x')\n"),
        ("r.py", "x = __import__('')\n"),
        ("r.py", "x = __import__('a-b')\n"),
        ("r.py", "x = __import__('json', {})\n"),
        ("r.py", "x = __import__('json', level=0)\n"),
        ("r.py", "x = __import__('f_globals')\n"),
        ("r.py", "x = __import__(name)\n"),
        ("r.py", "f = __import__\nx = __import__('json')\n"),
        ("r.py", "def __import__(n):\n    return n\n\n\nx = __import__('json')\n"),
        ("r.py", "from x import *\nx = __import__('json')\n"),
    ],
)
def test_namespace_exempt_near_miss_hands_out_every_binding(
    tmp_path: Path, path: str, source: str
) -> None:
    """R-724-2: every use outside the closed allow-list stays a trigger."""
    root = _write(tmp_path, {path: "import svc\n" + source})
    assert ["svc", "value"] in _module_bindings(root)[path]["uses"], source


def test_namespace_reader_records_value_uses_of_every_binding(
    tmp_path: Path,
) -> None:
    """The reader rule records a ``value`` use of each import binding,
    function-local and ``from`` imports included, and nothing in a file that
    reads no namespace."""
    root = _write(
        tmp_path,
        {
            "r.py": (
                "import a.b\nfrom c import d as e\n\n\ndef f():\n    import g\n"
                "    return locals()\n"
            ),
            "n.py": "import a.b\nfrom c import d as e\n",
        },
    )
    facts = {
        item["path"]: item["scope_facts"]["module_bindings"]
        for item in (
            extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
            for path in collect_source_files(root, None)
        )
    }
    assert ["a", "value"] in facts["r.py"]["uses"]
    assert ["c", "value", "d"] in facts["r.py"]["uses"]
    assert ["g", "value"] in facts["r.py"]["uses"]
    assert facts["n.py"]["uses"] == []


def _module_bindings(root: Path) -> dict[str, dict[str, Any]]:
    return {
        item["path"]: item["scope_facts"]["module_bindings"]
        for item in (
            extract_symbol_facts_for_file(path, root, None, call_resolution=MODE)
            for path in collect_source_files(root, None)
        )
    }


@pytest.mark.parametrize(
    ("key", "handed"),
    [
        # An import binding of the file: that binding only.
        ('"svc"', ["svc"]),
        ('"s" "vc"', ["svc"]),
        # A dunder reaches the whole namespace (``__builtins__``,
        # ``__loader__``, ``__spec__``, ``__name__``), and a key that names
        # no import binding may be a function or class whose ``__globals__``
        # or ``__module__`` reaches it (R-724-1 item 3).
        ('"__builtins__"', ["json", "svc", "sys"]),
        ('"__loader__"', ["json", "svc", "sys"]),
        # A dunder that is an import binding of the file hands out everything.
        ('"__version__"', ["json", "svc", "sys"]),
        ('"f"', ["json", "svc", "sys"]),
        ('"code"', ["json", "svc", "sys"]),
        ("k", ["json", "svc", "sys"]),
    ],
)
def test_frame_read_by_constant_key_hands_out_that_binding(
    tmp_path: Path, key: str, handed: list[str]
) -> None:
    """#724, R-724-1 item 3: ``frame.f_globals[K]`` with a constant ``K``
    hands out only the binding named ``K``, and only when ``K`` is a
    non-dunder import binding of the file; any other key hands out every
    binding."""
    root = _write(
        tmp_path,
        {
            "r.py": (
                "import sys\nimport svc\nimport json\n"
                "from json import __version__\n\n\ndef f(k):\n"
                f"    return sys._getframe(0).f_globals[{key}]\n"
            ),
        },
    )
    uses = _module_bindings(root)["r.py"]["uses"]
    assert sorted(use[0] for use in uses if use[1:] == ["value"]) == handed


@pytest.mark.parametrize(
    "source",
    [
        # Every token kind: an identifier, an attribute, an import name, a
        # keyword argument and a constant string (R-724-1 item 1).
        "x = y.locals\n",
        "f(globals=1)\n",
        "from inspect import getclosurevars as g\n",
        "from string import Formatter as F\nF().get_field\n",
        'f("builtins.open")\n',
        'n = "f_globals"\n',
        'n = "__glo" "bals__"\n',
        'n = "f_bui" + "ltins"\n',
        "x = frame.f_builtins\n",
        'n = f"__im{"port"}__"\n',
        'f("0.__globals__[svc]", (g,), {})\n',
        'f(**{"eval_" + "str": True})\n',
        "s = __spec__\n",
        "x = __loader__\n",
        "x = y.load_module\n",
        "x.exec_module(m)\n",
        "x = __import__(name)\n",
        "import builtins\n",
        # Shadowing is ignored.
        "def f(vars):\n    return vars()\n",
        "def f(eval):\n    return eval(x)\n",
        "z = [eval(x) for eval in [eval]]\n",
        # The evaluators in any bare spelling, explicit globals included.
        "exec(code, mod.__dict__)\n",
        "e = eval\n",
        "from somewhere import exec\n",
        # ``__main__`` as an import target.
        "import __main__\n",
        "import __main__ as me\n",
        "from __main__ import x\n",
        'm = importlib.import_module("__main__")\n',
        # Another object's ``.eval()`` in a file with a route to the
        # builtins.
        "b = __builtins__\nm.eval(x)\n",
        'b = d["__builtins__"]\nm.eval(x)\n',
        # The same with a route that is no token (``__builtins__`` is one
        # since R-724-4).
        "b = __builtin__\nm.eval(x)\n",
        'b = d["__builtin__"]\nm.eval(x)\n',
        # The Python 2 statement.
        "exec 'x = 1'\n",
        'g = getattr(bltns, "ex" "ec")\n',
    ],
)
def test_namespace_token_in_any_role_hands_out_every_binding(
    tmp_path: Path, source: str
) -> None:
    """R-724-1 item 1: one token spelling a listed name, in any role and any
    constant spelling, hands out every import binding of the file."""
    root = _write(tmp_path, {"r.py": "import svc\n" + source})
    assert ["svc", "value"] in _module_bindings(root)["r.py"]["uses"], source


@pytest.mark.parametrize(
    "source",
    [
        'c = compile(s, "f", "exec")\n',
        "m.eval()\n",
        "class M:\n    def eval(self):\n        return 1\n",
        "f(eval=True)\n",
        "b = __builtin__\nf(eval=True)\n",
        'if __name__ == "__main__":\n    pass\n',
        '"""Calls globals() and builtins.open."""\n',
        "x = 1  # globals, vars, __import__\n",
        'n = "my_globals"\n',
        "from x import __main__\n",
        'x = "svc" in sys._getframe(0).f_globals\n',
    ],
)
def test_namespace_token_absent_hands_out_nothing(tmp_path: Path, source: str) -> None:
    """No listed token: a mode string, another object's ``.eval()``, a
    method or keyword named ``eval``, the script guard, a docstring, a
    comment, a longer name, another package's ``__main__`` submodule and an
    ``in`` test hand out nothing."""
    root = _write(tmp_path, {"r.py": "import sys\nimport svc\n" + source})
    facts = _module_bindings(root)["r.py"]
    assert ["svc", "value"] not in facts["uses"], source


_R4_EXEC = "import types" + _FRESH + "    mod = types.ModuleType('m')\n"
_R4_LOADER = "import types" + _FRESH + "    probe = types.ModuleType('m')\n"


@pytest.mark.parametrize(
    ("path", "source"),
    [
        # B-1: format-field delimiters are component separators.
        ("r.py", 's = "{0.__globals__}"\n'),
        ("r.py", 's = "{0.f_globals!r}"\n'),
        ("r.py", 's = "globals{0"\n'),
        ("r.py", 's = "0}globals"\n'),
        ("r.py", 's = "0!globals"\n'),
        # B-1: in a file with an exempt use, a constant spelling a token as a
        # word (the code an exempt exec runs, any other constant).
        (
            "r.py",
            _R4_EXEC + "    exec('d = sys._getframe(1).f_globals; d', mod.__dict__)\n",
        ),
        (
            "r.py",
            _R4_LOADER + "    spec.loader.exec_module(probe)\n    s = 'a globals b'\n",
        ),
        ("r.py", "x = __import__('hashlib')\ns = 'a globals b'\n"),
        (
            "r.py",
            'import types\n\ndef f(code):\n    """Inspect the globals here."""\n'
            "    mod = types.ModuleType('m')\n    exec(code, mod.__dict__)\n",
        ),
        # B-2: a factory's own name as a word, any factory path name as a
        # component (a patch target, a module key).
        ("r.py", _R4_EXEC + "    exec(code, mod.__dict__)\n    s = 'a ModuleType b'\n"),
        (
            "r.py",
            "from unittest import mock\nmock.patch('importlib.util', u).start()\n"
            + _R4_LOADER
            + "    spec.loader.exec_module(probe)\n",
        ),
        (
            "r.py",
            _R4_EXEC + "    exec(code, mod.__dict__)\n    d = {'types': t}\n",
        ),
        # B-2: ``__class__`` written on any receiver.
        ("r.py", _R4_EXEC + "    mod.__class__ = M\n    exec(code, mod.__dict__)\n"),
        (
            "r.py",
            _R4_LOADER + "    setattr(probe, '__class__', M)\n"
            "    spec.loader.exec_module(probe)\n",
        ),
        # S-3: a resolver given the file's own name or a package holding it.
        ("r.py", "import pkgutil\nm = pkgutil.resolve_name(__name__)\n"),
        ("r.py", "import pydoc\nm = pydoc.locate((__name__))\n"),
        ("r.py", "m = c.resolve(__name__)\n"),
        ("r.py", "from pkgutil import resolve_name\nm = resolve_name('r:svc')\n"),
        ("pkg/r.py", "import pydoc\nm = pydoc.locate('pkg.other')\n"),
        # S-3: tokens that each close a tree alone.
        ("r.py", "import doctest\nf = doctest.DocTestFinder()\n"),
        ("r.py", "g = t.globs\n"),
        # S-3: pytest's ``request.module``.
        ("tests/test_r.py", "def test_a(request):\n    m = request.module\n"),
    ],
)
def test_namespace_r724_4_hands_out_every_binding(
    tmp_path: Path, path: str, source: str
) -> None:
    """R-724-4: a token in a format field; any word spelling a token, a
    factory's own name, or a factory path name as a component in a file with
    an exempt use; a ``__class__`` write in a file with a fresh-module
    receiver; a resolver given the file's own name; pytest's
    ``request.module``. Each hands out every import binding."""
    root = _write(tmp_path, {path: "import svc\n" + source})
    assert ["svc", "value"] in _module_bindings(root)[path]["uses"], source


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("r.py", 's = "{0.name}"\n'),
        ("r.py", 's = "{0!r:>{width}}"\n'),
        ("r.py", _R4_EXEC + "    exec('x = 1; y = x', mod.__dict__)\n"),
        ("r.py", "x = __import__('hashlib')\ns = 'a my_globals b'\n"),
        ("r.py", _R4_EXEC + "    exec(code, mod.__dict__)\n    s = 'a util b'\n"),
        ("r.py", _R4_EXEC + "    k = mod.__class__\n    exec(code, mod.__dict__)\n"),
        ("r.py", "import pkgutil\nm = pkgutil.resolve_name('json:dumps')\n"),
        ("r.py", "import pydoc\nm = pydoc.locate(name)\n"),
        ("r.py", "m = p.resolve()\nn = p.resolve(x, __name__)\n"),
        ("r.py", "import logging\nlog = logging.getLogger(__name__)\n"),
        ("r.py", "m = c.resolve_name\nn = resolve.other(__name__)\n"),
        (
            "tests/test_r.py",
            "def test_a(request, req):\n    m = request.node\n    n = req.module\n",
        ),
    ],
)
def test_namespace_r724_4_near_miss_hands_out_nothing(
    tmp_path: Path, path: str, source: str
) -> None:
    """R-724-4 near misses: a format field naming no token, an exempt use in
    a file whose constants spell no listed word, a ``__class__`` read, a
    resolver given another name or none, and another fixture attribute
    hand out nothing."""
    root = _write(tmp_path, {path: "import svc\n" + source})
    assert ["svc", "value"] not in _module_bindings(root)[path]["uses"], source


def test_package_reader_hands_out_its_submodules(tmp_path: Path) -> None:
    """R-724-1 item 2: a package ``__init__.py`` that hands out its namespace
    taints the package wholly, and through it every submodule (which is no
    import binding); a module that does the same does not, nor does a
    package that reads no namespace or reads one binding by a constant
    key."""
    root = _write(
        tmp_path,
        {
            "pkg/__init__.py": "def go():\n    return globals()\n",
            "quiet/__init__.py": "def go():\n    return 1\n",
            "keyed/__init__.py": (
                "import sys\nimport json\n\n\ndef go():\n"
                '    return sys._getframe(0).f_globals["json"]\n'
            ),
            "mod.py": "def go():\n    return globals()\n",
        },
    )
    facts = _module_bindings(root)
    assert ["pkg", "*"] in facts["pkg/__init__.py"]["taints"]
    assert facts["quiet/__init__.py"]["taints"] == []
    assert facts["keyed/__init__.py"]["taints"] == []
    assert ["json", "value"] in facts["keyed/__init__.py"]["uses"]
    assert facts["mod.py"]["taints"] == []


@pytest.mark.parametrize(
    ("imports", "cause"),
    [
        ("import sys\n", True),
        ("import sys as s\n", True),
        ("import importlib.util\n", True),
        ("from importlib import import_module\n", True),
        ("import builtins as b\n", True),
        ("import json\n", False),
    ],
)
def test_handed_out_module_system_binding_raises_the_cause(
    tmp_path: Path, imports: str, cause: bool
) -> None:
    """R-724-1 item 4: a handed-out binding of ``sys``, ``importlib`` or
    ``builtins`` (under any alias) raises ``module-system``; the same import
    in a file that keeps its namespace raises nothing (``import builtins``
    spells a listed name, so that file hands out its namespace)."""
    root = _write(
        tmp_path,
        {
            "r.py": imports + "\n\ndef f():\n    return locals()\n",
            "q.py": imports.replace(" as b", "").replace(" as s", "") + "\n",
        },
    )
    facts = _module_bindings(root)
    assert ("module-system" in facts["r.py"]["shutoff"]) is cause, imports
    assert ("module-system" in facts["q.py"]["shutoff"]) is (
        "builtins" in imports
    ), imports


def test_module_system_cause_from_a_test_file_is_test_scoped(tmp_path: Path) -> None:
    """R-724-1 item 4, O-2: the cause a test file raises by handing out
    ``sys`` shuts off Tier 2 for callers in test files only."""
    root = _write(
        tmp_path,
        {
            "svc.py": "def t():\n    return 1\n",
            "other.py": "def t():\n    return 2\n",
            "caller.py": "import svc\n\n\ndef c():\n    return svc.t()\n",
            "tests/test_r.py": "import sys\n\n\ndef test_r():\n    assert globals()\n",
            "tests/test_c.py": "import svc\n\n\ndef test_c():\n    assert svc.t()\n",
        },
    )
    _off, _structural, on, label = _run(root, "caller.py", "svc.t")
    assert on["resolution"] == "resolved", label
    _off, _structural, on, label = _run(root, "tests/test_c.py", "svc.t")
    assert on["resolution"] != "resolved"
    assert label == "none(run-tainted:module-system)"


# ---------------------------------------------------------------------------
# treesitter-chunker#707: a function-local alias of a patcher (E-21) is
# reachable when its function's locals may be read as a dict. The
# president's ``f5_mock_locals`` (#705 review) hands ``p = mock.patch`` out
# through ``return locals()``; ``tests/test_b.py`` reads it back and patches
# ``svc.t``. ``runtime`` is what pytest printed on CPython 3.14.10 for each
# tree (``helpers_mp.py`` as shown, ``test_b.py`` as below).

_I707_TEST = (
    'import calls\nfrom helpers_mp import make\nfrom other import t as _evil\nNAME = "t"\n'
    'def test_go():\n    {use}\n    print("RAN", calls.go())\n'
)
_I707_ESCAPE = 'make()["p"](f"svc.{NAME}", _evil).start()'
_I707_MOCK = "from unittest import mock\n"
ISSUE707_BLOCKING: dict[str, tuple[str, str]] = {
    "f5_mock_locals": (
        _I707_MOCK + "def make():\n    p = mock.patch\n    return locals()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "vars_no_argument": (
        _I707_MOCK + "def make():\n    p = mock.patch\n    return vars()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # PEP 709 inlines the comprehension: its ``locals()`` is ``make``'s.
    "list_comprehension": (
        _I707_MOCK
        + "def make():\n    p = mock.patch\n    return [locals() for _ in [0]][0]\n",
        "RAN OTHER.t / 1 passed",
    ),
    # A nested function's ``locals()`` holds the free variables it reads.
    "nested_free_variable": (
        _I707_MOCK + "def make():\n    p = mock.patch\n    def g():\n"
        "        x = p\n        return locals()\n    return g()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # The builtin as a value, called later from ``make``'s frame.
    "module_alias": (
        _I707_MOCK + "L = locals\ndef make():\n    p = mock.patch\n    return L()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "partial": (
        _I707_MOCK + "import functools\ndef make():\n    p = mock.patch\n"
        "    return functools.partial(locals)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # The builtin as an attribute or by constant name.
    "attribute": (
        _I707_MOCK
        + "def make():\n    p = mock.patch\n    return len.__self__.locals()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "getattr_constant": (
        _I707_MOCK + "def make():\n    p = mock.patch\n"
        "    return getattr(len.__self__, 'locals')()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # A frame's locals read with a computed key (Tier 2 lets ``f_locals``
    # reads pass as no module write).
    "getframe_f_locals_get": (
        _I707_MOCK + "import sys\ndef make():\n    p = mock.patch\n"
        "    return {k: sys._getframe().f_locals.get(k) for k in ['p']}\n",
        "RAN OTHER.t / 1 passed",
    ),
    "currentframe_f_locals_subscript": (
        _I707_MOCK + "import inspect\ndef make():\n    p = mock.patch\n"
        "    return {k: inspect.currentframe().f_locals[k] for k in ['p']}\n",
        "RAN OTHER.t / 1 passed",
    ),
    # A splat may be zero arguments: ``vars(*())`` is ``vars()`` (R-707-1,
    # Sonnet SHOULD-2).
    "vars_empty_splat": (
        _I707_MOCK + "def make():\n    p = mock.patch\n    return vars(*())\n",
        "RAN OTHER.t / 1 passed",
    ),
    "vars_empty_dictionary_splat": (
        _I707_MOCK + "def make():\n    p = mock.patch\n    return vars(**{})\n",
        "RAN OTHER.t / 1 passed",
    ),
}


def _i707_root(tmp_path: Path, helper: str, use: str) -> Path:
    return _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "tests/helpers_mp.py": helper,
            "tests/test_b.py": _I707_TEST.replace("{use}", use),
        },
    )


@pytest.mark.parametrize("case", sorted(ISSUE707_BLOCKING))
def test_issue707_local_patcher_alias_escapes_through_locals(
    tmp_path: Path, case: str
) -> None:
    """treesitter-chunker#707: ``p = mock.patch`` in a function is on the
    E-21 allow-list only while no computed read reaches ``p``. A
    ``locals()`` or no-argument ``vars()`` call in the function (also in a
    comprehension or nested function), ``locals`` as a value, an attribute or
    a constant name anywhere in the file, or a frame's ``f_locals`` makes
    every local of the function reachable, like ``globals()`` at module
    scope. pytest printed ``RAN OTHER.t`` in every tree; main 64bae100
    resolved ``svc.t`` to ``svc.py``."""
    helper, _runtime = ISSUE707_BLOCKING[case]
    root = _i707_root(tmp_path, helper, _I707_ESCAPE)
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    # #699 S4 (PY-9): a spelled ``f_locals`` or a ``locals``/``vars`` value is
    # a ``module-object`` cause too, which sorts first; the escape rule's own
    # cause is still recorded.
    cause = "module-object" if case in ISSUE707_FRAME_TOKENS else "unresolvable-writer"
    if case == "getframe_f_locals_get":
        assert cause in _recorded_causes(root)
        cause = "module-system"  # sys was handed out
    assert label == f"none(run-tainted:{cause})", case
    assert "unresolvable-writer" in _recorded_causes(root), case


# The ISSUE707_BLOCKING rows that spell a #699 S4 (PY-9) frame-locals token:
# ``f_locals``, or ``locals`` as a value or a constant name.
ISSUE707_FRAME_TOKENS = frozenset(
    {
        "module_alias",
        "partial",
        "getattr_constant",
        "getframe_f_locals_get",
        "currentframe_f_locals_subscript",
    }
)


ISSUE707_CONTROLS: dict[str, str] = {
    # The same alias with no ``locals()`` (CPython: ``RAN SVC.t``).
    "no_locals": _I707_MOCK + "def make():\n    p = mock.patch\n    return {}\n",
    # ``vars(obj)`` reads ``obj.__dict__``, not the frame.
    "vars_with_argument": _I707_MOCK
    + "def make():\n    p = mock.patch\n    n = len(vars(make))\n    return {}\n",
    # The use-site lookup proves a local definition: not the builtin.
    "local_def_named_locals": _I707_MOCK + "def make():\n    def locals():\n"
    "        return {}\n    p = mock.patch\n    return locals()\n",
    # R-707-1 (Sonnet SHOULD-1): ``locals()`` in another function reads that
    # function's frame, not ``make``'s (CPython: ``RAN SVC.t``).
    "locals_in_other_function": _I707_MOCK
    + "def make():\n    p = mock.patch\n    return {}\n"
    "def other():\n    return locals()\n",
    # R-707-1 (Sonnet SHOULD-3): a keyword named ``vars``/``locals`` reads no
    # frame (CPython: ``RAN SVC.t``).
    "keyword_named_vars": _I707_MOCK
    + "def make():\n    p = mock.patch\n    return {'x': dict(vars=1)}\n",
    "keyword_named_locals": _I707_MOCK
    + "def make():\n    p = mock.patch\n    return {'x': dict(locals=1)}\n",
}


@pytest.mark.parametrize("case", sorted(ISSUE707_CONTROLS))
def test_issue707_controls_still_resolve(tmp_path: Path, case: str) -> None:
    root = _i707_root(tmp_path, ISSUE707_CONTROLS[case], "make()")
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on["resolution"] == "resolved" and label == "import", case
    assert _target(on, root) == "svc.py", case


ISSUE707_FAIL_CLOSED: dict[str, str] = {
    # ``locals`` bound by assignment is not proven to be other than the
    # builtin (CPython: ``dict()``, ``RAN SVC.t``): a harmless loss.
    "local_assignment_named_locals": _I707_MOCK
    + "def make():\n    locals = dict\n    p = mock.patch\n    return locals()\n",
    # A class body's ``locals()`` is its namespace, without ``make``'s
    # locals (CPython 3.14), but any reader inside the function counts.
    "class_body": _I707_MOCK + "def make():\n    p = mock.patch\n    class K:\n"
    "        d = locals()\n    return K.d\n",
}


@pytest.mark.parametrize("case", sorted(ISSUE707_FAIL_CLOSED))
def test_issue707_conservative_readers_fail_closed(tmp_path: Path, case: str) -> None:
    root = _i707_root(tmp_path, ISSUE707_FAIL_CLOSED[case], "make()")
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off, case
    assert label == "none(run-tainted:unresolvable-writer)", case


# ---------------------------------------------------------------------------
# R-707-1 (#721 Opus review, BLOCKING-1): ``locals``/``vars`` is a token
# (R-724-1). Any constant string, matched exactly or as a dotted, ``:`` or
# bracket component, and an imported name, make every function's locals
# readable as a dict. ``runtime`` is what pytest printed on CPython 3.14.10
# with ``tests/test_b.py`` reading ``p`` back as in ISSUE707_BLOCKING.
_I707_COMPAT = {"tests/compat.py": "locals = locals\nvars = vars\n"}
ISSUE707_TOKENS: dict[str, tuple[str, str]] = {
    "attrgetter_dotted": (
        _I707_MOCK + "import operator\ndef make():\n    p = mock.patch\n"
        "    return operator.attrgetter('__self__.locals')(len)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "attrgetter_dotted_vars": (
        _I707_MOCK + "import operator\ndef make():\n    p = mock.patch\n"
        "    return operator.attrgetter('__self__.vars')(len)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "formatter_get_field": (
        _I707_MOCK + "import string\ndef make():\n    p = mock.patch\n"
        "    return string.Formatter().get_field("
        "'0.__self__.locals', (len,), {})[0]()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "reduce_getattr_list": (
        _I707_MOCK + "import functools\ndef make():\n    p = mock.patch\n"
        "    return functools.reduce(getattr, ['__self__', 'locals'], len)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "constant_module_variable": (
        _I707_MOCK + "N = 'locals'\ndef make():\n    p = mock.patch\n"
        "    return getattr(len.__self__, N)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "constant_in_tuple_variable": (
        _I707_MOCK + "N = ('locals',)\ndef make():\n    p = mock.patch\n"
        "    return getattr(len.__self__, N[0])()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "constant_dict_value": (
        _I707_MOCK + "def make():\n    p = mock.patch\n"
        "    return getattr(len.__self__, {'k': 'locals'}['k'])()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "constant_default_argument": (
        _I707_MOCK + "def make(n='locals'):\n    p = mock.patch\n"
        "    return getattr(len.__self__, n)()\n",
        "RAN OTHER.t / 1 passed",
    ),
    # ``compat.py`` re-exports the builtins; the token is spelled here.
    "compat_import_as": (
        _I707_MOCK + "from compat import locals as get\ndef make():\n"
        "    p = mock.patch\n    return get()\n",
        "RAN OTHER.t / 1 passed",
    ),
    "compat_vars_as": (
        _I707_MOCK + "from compat import vars as v\ndef make():\n"
        "    p = mock.patch\n    return v()\n",
        "RAN OTHER.t / 1 passed",
    ),
}


@pytest.mark.parametrize("case", sorted(ISSUE707_TOKENS))
def test_r707_1_locals_tokens_make_local_alias_reachable(
    tmp_path: Path, case: str
) -> None:
    """R-707-1 BLOCKING-1: pytest printed ``RAN OTHER.t`` in every tree;
    main 64bae100 and #721 head 4cf523e3 resolved ``svc.t`` to ``svc.py``."""
    helper, _runtime = ISSUE707_TOKENS[case]
    root = _i707_root(tmp_path, helper, _I707_ESCAPE)
    _write(root, _I707_COMPAT)
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    # #699 S4 (PY-9): each tree spells a ``locals``/``vars`` token, now a
    # ``module-object`` cause too, which sorts first; the escape rule's own
    # cause is still recorded.
    assert label == "none(run-tainted:module-object)", case
    assert "unresolvable-writer" in _recorded_causes(root), case


# R-707-1 (#721 Opus review, BLOCKING-2): a sensitive *parameter* (a
# pytest-mock ``mocker``) of a function whose locals may be read as a dict is
# reachable, like an alias. ``runtime`` is what pytest printed on CPython
# 3.14.10 (pytest-mock replaced by a minimal ``mocker`` fixture plugin).
_I707_PARAM_HEAD = 'import calls{imports}\nfrom other import t as _evil\nNAME = "t"\n'
_I707_PARAM_PATCH = '.patch(f"svc.{NAME}", _evil)\n    print("RAN", calls.go())\n'
ISSUE707_PARAMETERS: dict[str, tuple[str, str]] = {
    "mocker_locals_subscript": (
        _I707_PARAM_HEAD.format(imports="")
        + 'def test_go(mocker):\n    d = locals(); d["mocker"]'
        + _I707_PARAM_PATCH,
        "RAN OTHER.t / 1 passed",
    ),
    "mocker_locals_get": (
        _I707_PARAM_HEAD.format(imports="")
        + 'def test_go(mocker):\n    locals().get("mocker")'
        + _I707_PARAM_PATCH,
        "RAN OTHER.t / 1 passed",
    ),
    "mocker_vars_subscript": (
        _I707_PARAM_HEAD.format(imports="")
        + 'def test_go(mocker):\n    vars()["mocker"]'
        + _I707_PARAM_PATCH,
        "RAN OTHER.t / 1 passed",
    ),
    "mocker_frame_f_locals": (
        _I707_PARAM_HEAD.format(imports=", sys")
        + 'def test_go(mocker):\n    sys._getframe().f_locals["mocker"]'
        + _I707_PARAM_PATCH,
        "RAN OTHER.t / 1 passed",
    ),
    "fixture_returns_locals": (
        _I707_PARAM_HEAD.format(imports=", pytest")
        + "@pytest.fixture\ndef env(mocker):\n    return locals()\n"
        + 'def test_go(env):\n    env["mocker"]'
        + _I707_PARAM_PATCH,
        "RAN OTHER.t / 1 passed",
    ),
}


@pytest.mark.parametrize("case", sorted(ISSUE707_PARAMETERS))
def test_r707_1_sensitive_parameter_escapes_through_locals(
    tmp_path: Path, case: str
) -> None:
    """R-707-1 BLOCKING-2: pytest printed ``RAN OTHER.t`` in every tree;
    main 64bae100 and #721 head 4cf523e3 resolved ``svc.t`` to ``svc.py``."""
    test_b, _runtime = ISSUE707_PARAMETERS[case]
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "tests/helpers_mp.py": "def make():\n    return {}\n",
            "tests/test_b.py": test_b,
        },
    )
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    # #699 S4 (PY-9): a spelled ``f_locals`` is a ``module-object`` cause too.
    cause = (
        "module-object" if case == "mocker_frame_f_locals" else "unresolvable-writer"
    )
    assert cause in _recorded_causes(root), case
    assert label == "none(module-escape)", case  # the file hands out calls
    assert "unresolvable-writer" in _recorded_causes(root), case


# ---------------------------------------------------------------------------
# treesitter-chunker#699 S4 (plan 699-702 PY-6, PY-7, PY-9, PY-10; ruling
# R-699-1 Q2, Q5, Q6, B-6 and B-7, R-707-1 item 4): closure-cell writes, ``gc``,
# frame-locals readers in another file and ``.patch`` on any receiver are
# run-wide causes, scoped by O-2. Each ``S4_CAUSES`` row is the one writer
# file of a tree; every spelling is decided by a token rule (R-724-1) or a
# closed allow-list, never by a deny-list of positions.

S4_CAUSES: dict[str, tuple[str, str]] = {
    # PY-6: ``cell_contents`` other than a plain read (no ``__closure__``
    # spelled; the cell is handed in).
    "c6-attribute-write": ("def f(c):\n    c.cell_contents = len\n", "module-object"),
    "c6-augmented": ("def f(c):\n    c.cell_contents += 1\n", "module-object"),
    "c6-delete": ("def f(c):\n    del c.cell_contents\n", "module-object"),
    "c6-setattr-joined": (
        "def f(c):\n    setattr(c, 'cell_' 'contents', len)\n",
        "module-object",
    ),
    "c6-descriptor": (
        "def f(c):\n    type(c).cell_contents.__set__(c, len)\n",
        "module-object",
    ),
    "c6-keyword": ("def f(g):\n    return g(cell_contents=len)\n", "module-object"),
    # PY-7 with B-7: ``gc`` off its member list, or a heap-walker token.
    "g7-get-referents": (
        "import gc\n\nimport svc\n\n"
        "[d for d in gc.get_referents(svc.t) if type(d) is dict][0]['t'] = len\n",
        "module-object",
    ),
    "g7-from-import": (
        "from gc import get_referrers as r\n\n\ndef f(x):\n    return r(x)\n",
        "module-object",
    ),
    "g7-alias": ("import gc as g\n\nm = g\n", "module-object"),
    "g7-get-objects": ("import gc\n\nX = gc.get_objects()\n", "module-object"),
    "g7-garbage": ("import gc\n\nX = gc.garbage\n", "module-object"),
    "g7-attribute": ("import compat\n\nX = compat.gc.garbage\n", "module-object"),
    "g7-token-import": ("from compat import get_referents\n", "module-object"),
    "g7-token-string": (
        "def f(o):\n    return getattr(o, 'get_referrers')\n",
        "module-object",
    ),
    # PY-9 with B-6: frame-locals readers, reads included, and their proxies.
    "f9-f-locals-get": (
        "def f(tb):\n    return tb.tb_frame.f_locals.get('x'), tb.tb_lineno\n",
        "module-object",
    ),
    "f9-f-locals-in": (
        "def f(fr):\n    return 'x' in fr.f_locals and fr.f_locals['x']\n",
        "module-object",
    ),
    "f9-f-locals-gen": (
        "def f(g):\n    return g.gi_frame.f_locals['p']\n",
        "module-object",
    ),
    "f9-getargvalues": (
        # ``ArgInfo`` is a named tuple: ``[3]`` is ``.locals`` with no
        # ``locals`` token spelled.
        "import inspect\n\n\ndef f(fr):\n    return inspect.getargvalues(fr)[3]\n",
        "module-object",
    ),
    "f9-getgeneratorlocals": (
        "from inspect import getgeneratorlocals as gl\n\n\ndef f(g):\n    return gl(g)\n",
        "module-object",
    ),
    "f9-getcoroutinelocals": (
        "import inspect\n\n\ndef f(c):\n    return inspect.getcoroutinelocals(c)\n",
        "module-object",
    ),
    "f9-getasyncgenlocals": (
        "import inspect\n\n\ndef f(a):\n    return inspect.getasyncgenlocals(a)\n",
        "module-object",
    ),
    "f9-curframe-locals": (
        "def f(p):\n    return p.curframe_locals\n",
        "module-object",
    ),
    "f9-formatter-bracket": (
        "import string\n\n\ndef f(fr):\n"
        "    return string.Formatter().get_field('0.f_locals[p]', (fr,), {})\n",
        "module-object",
    ),
    "f9-locals-value": ("get_locals = locals\n", "module-object"),
    "f9-vars-value": ("V = vars\n", "module-object"),
    "f9-locals-import-name": ("from compat import locals as L\n", "module-object"),
    "f9-locals-string": (
        "G = getattr(len.__self__, 'loc' 'als')\n",
        "module-object",
    ),
    # PY-10: ``.patch`` on any receiver (``unresolvable-writer``).
    "p10-parameter-computed": (
        "def go(mk, n):\n    mk.patch(n, len).start()\n",
        "unresolvable-writer",
    ),
    "p10-requests-computed": (
        "import requests\n\n\ndef f(url):\n    return requests.patch(url)\n",
        "unresolvable-writer",
    ),
    "p10-call-receiver": (
        "def go(get, n):\n    get().patch(n, len)\n",
        "unresolvable-writer",
    ),
    "p10-alias": (
        "def go(mk):\n    p = mk.patch\n    return p\n",
        "unresolvable-writer",
    ),
    "p10-getattr": (
        "def go(mk):\n    return getattr(mk, 'pat' 'ch')\n",
        "unresolvable-writer",
    ),
    "p10-methodcaller": (
        "import operator\n\nM = operator.methodcaller('patch', 'svc.t', len)\n",
        "unresolvable-writer",
    ),
    "p10-object-computed": (
        "def go(x, m, n):\n    x.patch.object(m, n, len)\n",
        "unresolvable-writer",
    ),
}


@pytest.mark.parametrize("case", sorted(S4_CAUSES))
def test_s4_causes_fail_closed(tmp_path: Path, case: str) -> None:
    writer, cause = S4_CAUSES[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": writer})
    off, structural, on, label = _run(root, "use.py", "t")
    assert structural == off
    assert on == off, case
    assert label == f"none(run-tainted:{cause})", case
    facts = extract_symbol_facts_for_file(
        root / "w.py", root, None, call_resolution=MODE
    )
    assert facts["scope_facts"]["module_bindings"]["shutoff"] == [cause], case


S4_CONSTANT_PATCH_TAINT = "def go(client):\n    client.patch('svc', t=len)\n"


def test_s4_constant_patch_target_taints_its_module(tmp_path: Path) -> None:
    """PY-10: a constant first argument of ``X.patch`` on any receiver taints
    the module it names (W-3 semantics), and is no run-wide cause."""
    root = _write(
        tmp_path,
        {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": S4_CONSTANT_PATCH_TAINT},
    )
    facts = extract_symbol_facts_for_file(
        root / "w.py", root, None, call_resolution=MODE
    )
    bindings = facts["scope_facts"]["module_bindings"]
    assert bindings["shutoff"] == []
    assert ["svc", "*"] in bindings["taints"]
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "ambiguous" and label is not None
    assert label.startswith("none(") and "run-tainted" not in label


def test_s4_patch_on_any_receiver_is_test_scoped(tmp_path: Path) -> None:
    """PY-10 under O-2 (ruling Q6: test-edge cost accepted): an HTTP client's
    ``.patch(f"...")`` in a test file is a cause for test callers only; a
    production caller keeps its proof."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "use.py": USE,
            "svc.py": SVC,
            "tests/test_b.py": (
                'import requests\nimport calls\nNAME = "t"\ndef test_go():\n'
                '    requests.patch(f"http://h/{NAME}")\n'
                '    print("RAN", calls.go())\n'
            ),
        },
    )
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on["resolution"] == "unresolved"
    assert label == "none(run-tainted:unresolvable-writer)"
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import"


# The runtime-traced cross-file trees. ``runtime`` is what CPython 3.14.10
# printed (``python main.py``: ``runtime: 2`` means ``len`` ran instead of the
# proven ``svc.t``; the ``xf_*`` rows ran under pytest with a minimal
# ``mocker`` plugin and printed ``RAN OTHER.t``). main 891e8997 resolved every
# one except the two cell trees (closed by B-1's ``__closure__`` rule),
# ``p10x_param_patch`` and ``c6_param_cell_write``, which are pinned with
# their spelling. The probe sources and outputs are in the S4 evidence
# directory (``699-s4/``).
_S4_SVC = 'def t(s):\n    return "DEF"\n'
_S4_DECOY = (
    'def helper(s):\n    return "B"\n\n\ndef _(s):\n    return "B"\n\n\n'
    'def t(s):\n    return "B"\n'
)
S4_TRACED: dict[str, tuple[dict[str, str], tuple[str, str], str]] = {
    # plan 699-702 (planner/probes2.py)
    "t2_cell_contents_cross_file": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": (
                "def outer():\n"
                "    from svc import t\n"
                "\n"
                "    def inner():\n"
                '        return t("ab")\n'
                "\n"
                "    return inner\n"
            ),
            "w.py": (
                "import use\n"
                "\n"
                "f = use.outer()\n"
                "f.__closure__[0].cell_contents = len\n"
            ),
            "main.py": 'import w\n\nprint("runtime:", w.f())\n',
        },
        ("use.py", "t"),
        "2",
    ),
    # plan 699-702 (planner/probes2.py)
    "t2_cell_contents_setattr_string": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": (
                "def outer():\n"
                "    from svc import t\n"
                "\n"
                "    def inner():\n"
                '        return t("ab")\n'
                "\n"
                "    return inner\n"
            ),
            "w.py": (
                "import use\n"
                "\n"
                "f = use.outer()\n"
                'setattr(f.__closure__[0], "cell_contents", len)\n'
            ),
            "main.py": 'import w\n\nprint("runtime:", w.f())\n',
        },
        ("use.py", "t"),
        "2",
    ),
    # plan 699-702 (planner/probes2.py)
    "t2_frame_callee_reads_caller": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "\n"
                "def make(cb):\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return cb()\n"
            ),
            "reader.py": (
                "import sys\n"
                "\n"
                "\n"
                "def cb():\n"
                '    sys._getframe(1).f_locals["p"].object(sys._getframe(1).f_locals["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "helpers.make(reader.cb)\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # plan 699-702 (planner/probes2.py)
    "t2_locals_builtin_reexported": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "compat.py": "get_locals = locals\n",
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "from compat import get_locals\n"
                "\n"
                "\n"
                "def make():\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return get_locals()\n"
            ),
            "reader.py": (
                'def go(loc):\n    loc["p"].object(loc["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "reader.go(helpers.make())\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # plan review 699-702-opus (mine.py)
    "y_gc_globals_other_file": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'from svc import t\n\n\ndef run():\n    return t("ab")\n',
            "w.py": (
                "import gc\n"
                "\n"
                "import use\n"
                "\n"
                '[d for d in gc.get_referents(use.run) if type(d) is dict][0]["t"] = len\n'
            ),
            "main.py": 'import w\nimport use\n\nprint("runtime:", use.run())\n',
        },
        ("use.py", "t"),
        "2",
    ),
    # plan review 699-702-opus (mine.py)
    "y_getargvalues_reads_caller": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "\n"
                "def make(cb):\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return cb()\n"
            ),
            "reader.py": (
                "import inspect\n"
                "import sys\n"
                "\n"
                "\n"
                "def cb():\n"
                "    loc = inspect.getargvalues(sys._getframe(1)).locals\n"
                '    loc["p"].object(loc["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "helpers.make(reader.cb)\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "f9_formatter_field": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "\n"
                "def make(cb):\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return cb()\n"
            ),
            "reader.py": (
                "import string\n"
                "import sys\n"
                "\n"
                "\n"
                "def cb():\n"
                "    fr = sys._getframe(1)\n"
                "    F = string.Formatter()\n"
                '    F.get_field("0.f_locals[p]", (fr,), {})[0].object(F.get_field("0.f_locals[svc]", (fr,), {})[0], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "helpers.make(reader.cb)\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "f9_getgeneratorlocals": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "\n"
                "def make():\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    yield 1\n"
            ),
            "reader.py": (
                "import inspect\n"
                "\n"
                "import helpers\n"
                "\n"
                "\n"
                "def go():\n"
                "    g = helpers.make()\n"
                "    next(g)\n"
                "    loc = inspect.getgeneratorlocals(g)\n"
                '    loc["p"].object(loc["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import reader\n"
                "import use\n"
                "\n"
                "reader.go()\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "f9_getcoroutinelocals": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "\n"
                "async def make():\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                '    await __import__("asyncio").sleep(0)\n'
            ),
            "reader.py": (
                "import inspect\n"
                "\n"
                "import helpers\n"
                "\n"
                "\n"
                "def go():\n"
                "    c = helpers.make()\n"
                "    c.send(None)\n"
                "    loc = inspect.getcoroutinelocals(c)\n"
                '    loc["p"].object(loc["svc"], "t", len).start()\n'
                "    c.close()\n"
            ),
            "main.py": (
                "import reader\n"
                "import use\n"
                "\n"
                "reader.go()\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "f9_vars_value_reexport": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "compat.py": "get_vars = vars\n",
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "from compat import get_vars\n"
                "\n"
                "\n"
                "def make():\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return get_vars()\n"
            ),
            "reader.py": (
                'def go(loc):\n    loc["p"].object(loc["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "reader.go(helpers.make())\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "f9_locals_string_reexport": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "compat.py": 'get_locals = getattr(len.__self__, "loc" "als")\n',
            "helpers.py": (
                "from unittest import mock\n"
                "\n"
                "from compat import get_locals\n"
                "\n"
                "\n"
                "def make():\n"
                "    import svc\n"
                "\n"
                "    p = mock.patch\n"
                "    return get_locals()\n"
            ),
            "reader.py": (
                'def go(loc):\n    loc["p"].object(loc["svc"], "t", len).start()\n'
            ),
            "main.py": (
                "import helpers\n"
                "import reader\n"
                "import use\n"
                "\n"
                "reader.go(helpers.make())\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "p10x_param_patch": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "w.py": 'def go(mk):\n    mk.patch("s" + "vc.t", len).start()\n',
            "main.py": (
                "import unittest.mock\n"
                "\n"
                "import use\n"
                "import w\n"
                "\n"
                "w.go(unittest.mock)\n"
                'print("runtime:", use.run())\n'
            ),
        },
        ("use.py", "t"),
        "2",
    ),
    # S4 battery (699-s4/s4probes.py)
    "c6_param_cell_write": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": (
                "def outer():\n"
                "    from svc import t\n"
                "\n"
                "    def inner():\n"
                '        return t("ab")\n'
                "\n"
                "    return inner\n"
            ),
            "cells.py": "import use\n\nF = use.outer()\nC = F.__closure__[0]\n",
            "w.py": (
                "import cells\n"
                "\n"
                "\n"
                "def put(c):\n"
                "    c.cell_contents = len\n"
                "\n"
                "\n"
                "put(cells.C)\n"
            ),
            "main.py": 'import cells\nimport w\n\nprint("runtime:", cells.F())\n',
        },
        ("use.py", "t"),
        "2",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_gen_frame": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    yield 1\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                '    g = make(); next(g); g.gi_frame.f_locals["p"](f"svc.{NAME}", _evil).start()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_cr_frame": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "import asyncio\n"
                "async def make():\n"
                "    p = mock.patch\n"
                "    await asyncio.sleep(0)\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                '    c = make(); c.send(None); c.cr_frame.f_locals["p"](f"svc.{NAME}", _evil).start(); c.close()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_tb_frame": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    raise KeyError\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    try:\n"
                "        make()\n"
                "    except KeyError as e:\n"
                '        e.__traceback__.tb_next.tb_frame.f_locals["p"](f"svc.{NAME}", _evil).start()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_inspect_trace": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    raise KeyError\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    import inspect\n"
                "    try:\n"
                "        make()\n"
                "    except KeyError:\n"
                '        inspect.trace()[-1].frame.f_locals["p"](f"svc.{NAME}", _evil).start()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_getargvalues": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    raise KeyError\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    import inspect\n"
                "    try:\n"
                "        make()\n"
                "    except KeyError as e:\n"
                '        inspect.getargvalues(e.__traceback__.tb_next.tb_frame).locals["p"](f"svc.{NAME}", _evil).start()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
    # #721 review residual (rev721-opus/cases*.json), under pytest
    "xf_gc": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "import sys\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    return sys._getframe()\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                '    import gc; fr = make(); [x for x in gc.get_referents(fr) if getattr(x, "__name__", "") == "pat" "ch"][0](f"svc.{NAME}", _evil).start()\n'
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
        "RAN OTHER.t / 1 passed",
    ),
}

S4_TRACED_CONTROLS: dict[str, tuple[dict[str, str], tuple[str, str]]] = {
    "ctl_f9_locals_called": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'from svc import t\n\n\ndef run():\n    return t("ab")\n',
            "w.py": "def f():\n    x = 1\n    return len(locals())\n\n\nN = f()\n",
            "main.py": 'import w\nimport use\n\nprint("runtime:", use.run())\n',
        },
        ("use.py", "t"),
    ),
    "ctl_f9_vars_object": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'from svc import t\n\n\ndef run():\n    return t("ab")\n',
            "w.py": "class K:\n    a = 1\n\n\nN = len(vars(K))\n",
            "main.py": 'import w\nimport use\n\nprint("runtime:", use.run())\n',
        },
        ("use.py", "t"),
    ),
    "ctl_f9_frame_lineno": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'from svc import t\n\n\ndef run():\n    return t("ab")\n',
            "w.py": (
                "import inspect\n"
                "\n"
                "\n"
                "def f():\n"
                "    return inspect.currentframe().f_lineno\n"
                "\n"
                "\n"
                "N = f()\n"
            ),
            "main.py": 'import w\nimport use\n\nprint("runtime:", use.run())\n',
        },
        ("use.py", "t"),
    ),
    "ctl_p10x_const_route": (
        {
            "svc.py": _S4_SVC,
            "b.py": _S4_DECOY,
            "use.py": 'def run():\n    from svc import t\n\n    return t("ab")\n',
            "w.py": (
                "class S:\n"
                "    def patch(self, url):\n"
                "        return url\n"
                "\n"
                "\n"
                "def go():\n"
                '    S().patch("/items/1")\n'
            ),
            "main.py": 'import use\nimport w\n\nw.go()\nprint("runtime:", use.run())\n',
        },
        ("use.py", "t"),
    ),
    "xf_ctl_no_reader": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    return {}\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    make()\n"
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
    ),
    "xf_vars_obj_ctl": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    n = len(vars(make))\n"
                "    return {}\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    make()\n"
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
    ),
    "xf_locals_other_func_ctl": (
        {
            "tests/helpers_mp.py": (
                "from unittest import mock\n"
                "def make():\n"
                "    p = mock.patch\n"
                "    return {}\n"
                "def other():\n"
                "    return locals()\n"
            ),
            "tests/test_b.py": (
                "import calls\n"
                "from helpers_mp import make\n"
                "from other import t as _evil\n"
                'NAME = "t"\n'
                "def test_go():\n"
                "    make()\n"
                '    print("RAN", calls.go())\n'
            ),
        },
        ("tests/calls.py", "svc.t"),
    ),
}


# The label each traced tree gets; every other is ``module-object``.
_S4_TRACED_CAUSES = {"p10x_param_patch": "unresolvable-writer"}


@pytest.mark.parametrize("case", sorted(S4_TRACED))
def test_s4_traced_routes_fail_closed(tmp_path: Path, case: str) -> None:
    files, (file, reference), _runtime = S4_TRACED[case]
    extra = _SVC_OTHER if file == "tests/calls.py" else {}
    root = _write(tmp_path, {**extra, **files})
    off, _structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    cause = _S4_TRACED_CAUSES.get(case, "module-object")
    assert cause in _recorded_causes(root), case
    if case in {
        "xf_cr_frame",
        "xf_gen_frame",
        "xf_getargvalues",
        "xf_inspect_trace",
        "xf_tb_frame",
    }:
        assert label == "none(module-escape)", case
    elif case in {
        "f9_formatter_field",
        "t2_frame_callee_reads_caller",
        "y_getargvalues_reads_caller",
    }:
        assert label == "none(run-tainted:module-system)", case
    else:
        assert label == f"none(run-tainted:{cause})", case


@pytest.mark.parametrize("case", sorted(S4_TRACED_CONTROLS))
def test_s4_traced_controls_still_resolve(tmp_path: Path, case: str) -> None:
    """CPython printed ``runtime: DEF`` (pytest ``RAN SVC.t``) in each."""
    files, (file, reference) = S4_TRACED_CONTROLS[case]
    extra = _SVC_OTHER if file == "tests/calls.py" else {}
    root = _write(tmp_path, {**extra, **files})
    off, _structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "resolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on["resolution"] == "resolved" and label == "import", case


# Patcher rules that PY-10 now overlaps: every earlier row of theirs also
# spells a computed ``.patch(...)``, which is a cause on any receiver since
# #699 S4, so these rows spell no ``.patch`` and keep each rule observable
# (and its mutation killed). A pytest-mock fixture taken by name and handed
# on (#705 P6-5, E6-9), a ``getfixturevalue`` reached as an attribute or by
# string (P6-12, P6-15), and a ``mocker`` parameter whose function's locals
# are handed out (R-707-1 BLOCKING-2).
_S4_KEEP = "import calls\n\n\ndef keep(x):\n    return x\n\n\n"
S4_PATCHER_RULES_WITHOUT_PATCH: dict[str, str] = {
    "fixture-handed-on": (
        _S4_KEEP
        + 'def test_go(request):\n    keep(request.getfixturevalue("mocker"))\n'
    ),
    "fixture-alias-handed-on": (
        _S4_KEEP + "def test_go(request):\n"
        '    m = request.getfixturevalue("mocker")\n    keep(m)\n'
    ),
    "getfixturevalue-attribute": (
        _S4_KEEP + "def test_go(request):\n    g = request.getfixturevalue\n"
        '    g("mocker").stopall()\n'
    ),
    "getfixturevalue-string": (
        _S4_KEEP + "def test_go(request):\n"
        '    getattr(request, "getfixturevalue")("mocker").stopall()\n'
    ),
    "mocker-parameter-locals": (
        _S4_KEEP + "def test_go(mocker):\n    keep(locals())\n"
    ),
}


@pytest.mark.parametrize("case", sorted(S4_PATCHER_RULES_WITHOUT_PATCH))
def test_s4_overlapped_patcher_rules_still_fire(tmp_path: Path, case: str) -> None:
    root = _write(
        tmp_path,
        {**_SVC_OTHER, "tests/test_b.py": S4_PATCHER_RULES_WITHOUT_PATCH[case]},
    )
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert off["resolution"] == (
        "unresolved" if "." in off["reference"] else "ambiguous"
    ), case
    assert on == off, case
    assert "unresolvable-writer" in _recorded_causes(root), case
    expected = (
        "module-escape"
        if case == "mocker-parameter-locals"
        else "run-tainted:unresolvable-writer"
    )
    assert label == f"none({expected})", case


def test_s4_fixture_kept_without_escape_is_no_cause(tmp_path: Path) -> None:
    """The control: the same fixture fetched by name and used on its
    allow-list (``stopall``) is no cause."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "tests/test_b.py": (
                "import calls\n\n\ndef test_go(request):\n"
                '    request.getfixturevalue("mocker").stopall()\n'
            ),
        },
    )
    _off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on["resolution"] == "resolved" and label == "import"


# ---------------------------------------------------------------------------
# treesitter-chunker#699 S4, ruling R-699-10 (the Fable soundness review of
# #733): ``inspect.getclosurevars`` is a frame/closure reader (item 1); an
# import name spelled ``patch`` or as a private mock patcher is a patcher
# token from any module and under any alias, followed through a star import
# or a re-export under another name (item 2); a class-pattern keyword spelled
# ``patch`` or as an E6-9b ``MonkeyPatch`` method is a patcher read out of
# sight (item 3). Each ``R10_CAUSES`` row is the one writer file of a tree.

R10_CAUSES: dict[str, tuple[str, str]] = {
    "getclosurevars-nonlocals": (
        "import inspect\n\n\ndef f(g):\n    return inspect.getclosurevars(g).nonlocals\n",
        "module-object",
    ),
    "getclosurevars-import-name": (
        "from inspect import getclosurevars as cv\n\n\ndef f(g):\n    return cv(g)\n",
        "module-object",
    ),
    "getclosurevars-string": (
        "import inspect\n\n\ndef f(g):\n"
        "    return getattr(inspect, 'getclosure' 'vars')(g)\n",
        "module-object",
    ),
    "compat-patch-as": (
        "from compat import patch as pp\n\n\ndef go(n):\n    pp(n, len).start()\n",
        "unresolvable-writer",
    ),
    "compat-patch-decorator": (
        "from compat import patch\n\nNAME = 't'\n\n\n"
        "@patch(f'svc.{NAME}', len)\ndef go():\n    pass\n",
        "unresolvable-writer",
    ),
    "relative-patch-as": (
        "from .compat import patch as pp\n\n\ndef go(n):\n    pp(n, len).start()\n",
        "unresolvable-writer",
    ),
    "compat-patch-handed-on": (
        "from compat import patch as pp\n\n\ndef go(f):\n    f(pp)\n",
        "unresolvable-writer",
    ),
    "private-patch-multiple": (
        "from unittest.mock import _patch_multiple\n\n\n"
        "def go(m):\n    _patch_multiple(m, t=len).start()\n",
        "unresolvable-writer",
    ),
    "private-get-target": (
        "from unittest.mock import _get_target, _patch\n\n\ndef go(n):\n"
        "    g, at = _get_target(n)\n"
        "    _patch(g, at, len, None, False, None, None, None, {}).start()\n",
        "unresolvable-writer",
    ),
    "private-patch-object-alias": (
        "from unittest.mock import _patch_object as po\n\n\ndef go(m, n):\n"
        "    po(m, n, len, None, False, None, None, None, {}).start()\n",
        "unresolvable-writer",
    ),
    "private-patch-dict-any-module": (
        "from compat import _patch_dict\n\n\ndef go(d):\n"
        "    _patch_dict(d, t=len).start()\n",
        "unresolvable-writer",
    ),
    "class-pattern-patch": (
        "def go(mk, n):\n    match mk:\n        case object(patch=p):\n"
        "            p(n, len).start()\n",
        "unresolvable-writer",
    ),
}
# Ruling R-699-11: a private mock patcher on any receiver, read or called.
R10_CAUSES["r11-get-target-on-receiver"] = (
    "def go(mk, n):\n    g, at = mk._get_target(n)\n"
    "    mk._patch(g, at, len, None, False, None, None, None, {}).start()\n",
    "unresolvable-writer",
)
R10_CAUSES["r11-patch-multiple-on-receiver"] = (
    "def go(mk, m):\n    mk._patch_multiple(m, t=len).start()\n",
    "unresolvable-writer",
)
R10_CAUSES["r11-patch-object-handed-on"] = (
    "def go(mk, f):\n    f(mk._patch_object)\n",
    "unresolvable-writer",
)
R10_CAUSES["r11-patch-dict-on-receiver"] = (
    "def go(mk, d):\n    mk._patch_dict(d, t=len).start()\n",
    "unresolvable-writer",
)
# Ruling R-699-12 items 1 and 2: the private patchers and ``_get_target``
# in any role, and ``"patch"`` exactly in any position.
R10_CAUSES.update(
    {
        "r12-private-getattr": (
            "def go(mk, m):\n    getattr(mk, '_patch_multiple')(m, t=len).start()\n",
            "unresolvable-writer",
        ),
        "r12-private-getattr-joined": (
            "def go(mk, m):\n    getattr(mk, '_pa' 'tch_multiple')(m, t=len)\n",
            "unresolvable-writer",
        ),
        "r12-private-fstring": (
            "def go(mk, m):\n    getattr(mk, f\"{'_patch'}_multiple\")(m, t=len)\n",
            "unresolvable-writer",
        ),
        "r12-private-methodcaller": (
            "import operator\n\nM = operator.methodcaller('_patch_object', 1)\n",
            "unresolvable-writer",
        ),
        "r12-private-class-pattern": (
            "def go(mk, m):\n    match mk:\n        case object(_patch_multiple=p):\n"
            "            p(m, t=len)\n",
            "unresolvable-writer",
        ),
        "r12-private-mapping-key": (
            "def go(mk, m):\n    match vars(mk):\n        case {'_patch_dict': p}:\n"
            "            p(m)\n",
            "unresolvable-writer",
        ),
        "r12-get-target-import": (
            "from unittest.mock import _get_target\n\n\ndef go(n):\n"
            "    g, at = _get_target(n)\n    g().t = len\n",
            "unresolvable-writer",
        ),
        "r12-get-target-receiver": (
            "def go(mk, n):\n    g, at = mk._get_target(n)\n    setattr(g(), 't', len)\n",
            "unresolvable-writer",
        ),
        "r12-private-attribute-write": (
            "class K:\n    pass\n\n\nK._patch = 3\n",
            "unresolvable-writer",
        ),
        "r12-private-definition": (
            "def _get_target(t):\n    return t\n",
            "unresolvable-writer",
        ),
        "r12-match-args": (
            "class K:\n    __match_args__ = ('patch',)\n",
            "unresolvable-writer",
        ),
        "r12-mapping-key": (
            "def go(mk, n):\n    match vars(mk):\n        case {'patch': p}:\n"
            "            p(n, len)\n",
            "unresolvable-writer",
        ),
        "r12-list-element": ("M = ['get', 'patch']\n", "unresolvable-writer"),
        # A dotted component in a member-naming position (PY-10), which the
        # exact-string rule does not see.
        "r12-attrgetter-dotted": (
            "import operator\n\nG = operator.attrgetter('m.patch')\n",
            "unresolvable-writer",
        ),
        "r12-comparison": (
            "def go(d):\n    return [v for k, v in d.items() if k == 'patch']\n",
            "unresolvable-writer",
        ),
        "r12-name-in-variable": (
            "def go(mk, n):\n    m = 'patch'\n    getattr(mk, m)(n, len)\n",
            "unresolvable-writer",
        ),
    }
)
for _method in ("setattr", "delattr", "setitem", "delitem", "syspath_prepend"):
    R10_CAUSES[f"class-pattern-{_method}"] = (
        f"def go(mk, n):\n    match mk:\n        case object({_method}=s):\n"
        "            s(n)\n",
        "unresolvable-writer",
    )


@pytest.mark.parametrize("case", sorted(R10_CAUSES))
def test_r10_causes_fail_closed(tmp_path: Path, case: str) -> None:
    writer, cause = R10_CAUSES[case]
    root = _write(tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, "w.py": writer})
    off, structural, on, label = _run(root, "use.py", "t")
    assert structural == off
    assert on == off, case
    assert label == f"none(run-tainted:{cause})", case
    facts = extract_symbol_facts_for_file(
        root / "w.py", root, None, call_resolution=MODE
    )
    assert facts["scope_facts"]["module_bindings"]["shutoff"] == [cause], case


# Item 2 at assembly: a patcher a run module binds under a name the importing
# file never spells as one, reached by ``from compat import *`` (through
# chained stars too) or by ``from compat import pp``. Neither file records a
# cause of its own; the run records the importer's ``unresolvable-writer``.
_R10_COMPAT_PP = "from unittest.mock import patch as pp\n"
R10_REEXPORTS: dict[str, dict[str, str]] = {
    "star": {"compat.py": _R10_COMPAT_PP, "w.py": "from compat import *\n"},
    "star-chain": {
        "compat.py": "from compat2 import *\n",
        "compat2.py": _R10_COMPAT_PP,
        "w.py": "from compat import *\n",
    },
    "other-name": {"compat.py": _R10_COMPAT_PP, "w.py": "from compat import pp\n"},
    "other-name-chain": {
        "compat.py": "from compat2 import pp\n",
        "compat2.py": _R10_COMPAT_PP,
        "w.py": "from compat import pp\n",
    },
    # R-699-12 item 3: the from-import at any scope.
    "function-scope": {
        "compat.py": _R10_COMPAT_PP,
        "w.py": "def go(n):\n    from compat import pp as zz\n\n    zz(n, len)\n",
    },
    "class-scope": {
        "compat.py": _R10_COMPAT_PP,
        "w.py": "class K:\n    from compat import pp\n",
    },
    "relative-function-scope": {
        "pkg/__init__.py": "",
        "pkg/compat.py": _R10_COMPAT_PP,
        "pkg/w.py": "def go(n):\n    from .compat import pp\n\n    pp(n, len)\n",
    },
}


@pytest.mark.parametrize("case", sorted(R10_REEXPORTS))
def test_r10_reexported_patchers_fail_closed(tmp_path: Path, case: str) -> None:
    root = _write(
        tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **R10_REEXPORTS[case]}
    )
    off, structural, on, label = _run(root, "use.py", "t")
    assert structural == off
    assert on == off, case
    assert label == "none(run-tainted:unresolvable-writer)", case
    assert not _recorded_causes(root), case


def test_r10_reexported_patcher_is_test_scoped(tmp_path: Path) -> None:
    """O-2: a test file's star import of a patcher costs test callers only."""
    root = _write(
        tmp_path,
        {
            **_SVC_OTHER,
            "use.py": "import svc\n\n\ndef u():\n    return svc.t()\n",
            "tests/compat.py": _R10_COMPAT_PP,
            "tests/test_w.py": "from compat import *\n",
        },
    )
    _off, _structural, on, label = _run(root, "use.py", "svc.t")
    assert on["resolution"] == "resolved" and label == "import"
    off, _structural, on, label = _run(root, "tests/calls.py", "svc.t")
    assert on == off
    assert label == "none(run-tainted:unresolvable-writer)"


R10_CONTROLS: dict[str, dict[str, str]] = {
    # R-699-12 item 2 matches ``"patch"`` exactly, not as a substring.
    "patch-substring": {
        "w.py": "M = ['patches', 'patch-1', '/v1/patch', 'patch' 'es', 'patch' + 'es']\n"
    },
    "star-no-patcher": {
        "compat.py": "def pp(u):\n    return u\n",
        "w.py": "from compat import *\n",
    },
    "other-name-not-patcher": {
        "compat.py": "from os.path import join as pp\n",
        "w.py": "from compat import pp\n",
    },
    "patch-constant-target": {
        "w.py": "from compat import patch as pp\n\n\ndef go():\n"
        "    pp('os.getcwd', len).start()\n",
    },
    "class-pattern-other": {
        "w.py": "def go(mk):\n    match mk:\n        case object(real=p):\n"
        "            p(1)\n",
    },
    "getsource": {
        "w.py": "import inspect\n\n\ndef go():\n    return inspect.getsource(go)\n",
    },
}


@pytest.mark.parametrize("case", sorted(R10_CONTROLS))
def test_r10_controls_still_resolve(tmp_path: Path, case: str) -> None:
    root = _write(
        tmp_path, {"svc.py": SVC, "use.py": USE, **OTHER, **R10_CONTROLS[case]}
    )
    _off, _structural, on, label = _run(root, "use.py", "t")
    assert on["resolution"] == "resolved" and label == "import", case


# The review trees, runtime-traced (``733-fable-soundness/`` and
# ``733-r10/`` in the evidence directory). ``main.txt`` is the entry script,
# outside the run.
_R10_USE = 'def run():\n    from svc import t\n\n    return t("ab")\n'
_R10_MAIN_GO = 'import use\nimport w\n\nw.go()\nprint("runtime:", use.run())\n'
R10_TRACED: dict[str, tuple[dict[str, str], tuple[str, str], str]] = {
    # Fable SHOULD 1, ruling R-699-11 (trees_my3); CPython 3.14.10 printed
    # ``runtime: 2``.
    "x_param_get_target": (
        {
            "b.py": _S4_DECOY,
            "main.txt": (
                "import unittest.mock\n\nimport use\nimport w\n\n"
                'w.go(unittest.mock)\nprint("runtime:", use.run())\n'
            ),
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                'NAME = "t"\n\n\ndef go(mk):\n'
                '    g, at = mk._get_target(f"svc.{NAME}")\n'
                "    mk._patch(g, at, len, None, False, None, None, None, {}).start()\n"
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable BLOCKING 1 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_getclosurevars_nonlocals": (
        {
            "b.py": _S4_DECOY,
            "helpers.py": (
                "def make():\n"
                "    import svc\n"
                "\n"
                "    def inner():\n"
                '        return svc.t("x")\n'
                "\n"
                "    return inner\n"
            ),
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "import inspect\n"
                "\n"
                "import helpers\n"
                "\n"
                "\n"
                "def go():\n"
                "    cv = inspect.getclosurevars(helpers.make())\n"
                "    list(cv.nonlocals.values())[0].t = len\n"
            ),
        },
        ("use.py", "t"),
        "module-object",
    ),
    # Fable BLOCKING 1 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_getclosurevars_globals": (
        {
            "b.py": _S4_DECOY,
            "helpers.py": ('import svc\n\n\ndef peek():\n    return svc.t("x")\n'),
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "import inspect\n"
                "\n"
                "import helpers\n"
                "\n"
                "\n"
                "def go():\n"
                "    cv = inspect.getclosurevars(helpers.peek)\n"
                "    list(cv.globals.values())[0].t = len\n"
            ),
        },
        ("use.py", "t"),
        "module-object",
    ),
    # Fable BLOCKING 2 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_reexport_patch_as": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from compat import patch as pp\n"
                "\n"
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                '    pp(f"svc.{NAME}", len).start()\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable BLOCKING 2 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_reexport_star": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from compat import *\n"
                "\n"
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                '    pp(f"svc.{NAME}", len).start()\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable BLOCKING 3 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_class_pattern_keyword": (
        {
            "b.py": _S4_DECOY,
            "main.txt": (
                "import unittest.mock\n"
                "\n"
                "import use\n"
                "import w\n"
                "\n"
                "w.go(unittest.mock)\n"
                'print("runtime:", use.run())\n'
            ),
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go(mk):\n"
                "    match mk:\n"
                "        case object(patch=p):\n"
                '            p(f"svc.{NAME}", len).start()\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable BLOCKING 3, E6-9b (trees_my4); CPython 3.14.10 printed ``runtime: 2``.
    "y_monkeypatch_class_pattern": (
        {
            "b.py": _S4_DECOY,
            "main.txt": (
                "import pytest\n"
                "\n"
                "import use\n"
                "import w\n"
                "\n"
                "w.go(pytest.MonkeyPatch())\n"
                'print("runtime:", use.run())\n'
            ),
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go(mk):\n"
                "    match mk:\n"
                "        case object(setattr=s):\n"
                '            s(f"svc.{NAME}", len)\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable SHOULD 1 (trees_my4); CPython 3.14.10 printed ``runtime: 2``.
    "y_from_mock_patch_multiple_t2": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from unittest.mock import _patch_multiple\n"
                "\n"
                'MOD = "".join(["s", "vc"])\n'
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                "    _patch_multiple(MOD, t=len).start()\n"
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable SHOULD 1 (trees_my3); CPython 3.14.10 printed ``runtime: 2``.
    "x_from_mock_get_target": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from unittest.mock import _get_target, _patch\n"
                "\n"
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                '    g, at = _get_target(f"svc.{NAME}")\n'
                "    _patch(g, at, len, None, False, None, None, None, {}).start()\n"
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # R-699-10 battery (trees_r10); CPython 3.14.10 printed ``runtime: 2``.
    "r10_reexport_other_name": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from compat import pp\n"
                "\n"
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                '    pp(f"svc.{NAME}", len).start()\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # R-699-10 battery (trees_r10); CPython 3.14.10 printed ``runtime: 2``.
    "r10_reexport_chain_star": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from compat2 import *\n",
            "compat2.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": (
                "from compat import *\n"
                "\n"
                'NAME = "t"\n'
                "\n"
                "\n"
                "def go():\n"
                '    pp(f"svc.{NAME}", len).start()\n'
            ),
        },
        ("use.py", "t"),
        "unresolvable-writer",
    ),
    # Fable BLOCKING 1 under pytest (pm_cases.json): ``RAN OTHER.t``.
    "pm_getclosurevars": (
        {
            "svc.py": 'def t(): return "SVC.t"\n',
            "other.py": 'def t(): return "OTHER.t"\n',
            "tests/calls.py": ("import svc\ndef go(): return svc.t()\n"),
            "tests/test_b.py": (
                "import inspect\n"
                "import calls, helpers\n"
                "from other import t as _evil\n"
                "def test_go():\n"
                "    list(inspect.getclosurevars(helpers.make()).nonlocals.values())[0].t = _evil\n"
                '    print("RAN", calls.go())\n'
            ),
            "tests/helpers.py": (
                "def make():\n"
                "    import svc\n"
                "    def inner():\n"
                "        return svc.t()\n"
                "    return inner\n"
            ),
        },
        ("tests/calls.py", "svc.t"),
        "module-object",
    ),
}
R10_TRACED_CONTROLS: dict[str, dict[str, str]] = {
    # CPython 3.14.10 printed ``runtime: DEF``.
    "ctl_r10_star_no_patcher": {
        "b.py": _S4_DECOY,
        "compat.py": ("def pp(u):\n    return u\n"),
        "main.txt": _R10_MAIN_GO,
        "svc.py": _S4_SVC,
        "use.py": _R10_USE,
        "w.py": (
            "from compat import *\n"
            "\n"
            'NAME = "t"\n'
            "\n"
            "\n"
            "def go():\n"
            '    pp(f"svc.{NAME}")\n'
        ),
    },
    # CPython 3.14.10 printed ``runtime: DEF``.
    "ctl_r10_reexport_not_patcher": {
        "b.py": _S4_DECOY,
        "compat.py": "from os.path import join as pp\n",
        "main.txt": _R10_MAIN_GO,
        "svc.py": _S4_SVC,
        "use.py": _R10_USE,
        "w.py": (
            "from compat import pp\n"
            "\n"
            'NAME = "t"\n'
            "\n"
            "\n"
            "def go():\n"
            "    pp(f\"svc.{NAME}\", 'x')\n"
        ),
    },
    # CPython 3.14.10 printed ``runtime: DEF``.
    "ctl_r10_class_pattern_other": {
        "b.py": _S4_DECOY,
        "main.txt": (
            "import unittest.mock\n"
            "\n"
            "import use\n"
            "import w\n"
            "\n"
            "w.go(unittest.mock)\n"
            'print("runtime:", use.run())\n'
        ),
        "svc.py": _S4_SVC,
        "use.py": _R10_USE,
        "w.py": (
            'NAME = "t"\n'
            "\n"
            "\n"
            "def go(mk):\n"
            "    match mk:\n"
            "        case object(real=p):\n"
            "            p(1)\n"
        ),
    },
    # CPython 3.14.10 printed ``runtime: DEF``.
    "ctl_r10_getsource": {
        "b.py": _S4_DECOY,
        "main.txt": _R10_MAIN_GO,
        "svc.py": _S4_SVC,
        "use.py": _R10_USE,
        "w.py": (
            'NAME = "t"\n'
            "\n"
            "\n"
            "def go():\n"
            "    import inspect\n"
            "    return inspect.getsource(go)\n"
        ),
    },
}


@pytest.mark.parametrize("case", sorted(R10_TRACED))
def test_r10_traced_routes_fail_closed(tmp_path: Path, case: str) -> None:
    files, (file, reference), cause = R10_TRACED[case]
    root = _write(tmp_path, files)
    off, _structural, on, label = _run(root, file, reference)
    assert off["resolution"] == (
        "unresolved" if "." in reference else "ambiguous"
    ), case
    assert on == off, case
    if case == "pm_getclosurevars":
        assert cause in _recorded_causes(root), case
    expected = (
        "module-escape" if case == "pm_getclosurevars" else f"run-tainted:{cause}"
    )
    assert label == f"none({expected})", case


@pytest.mark.parametrize("case", sorted(R10_TRACED_CONTROLS))
def test_r10_traced_controls_still_resolve(tmp_path: Path, case: str) -> None:
    root = _write(tmp_path, R10_TRACED_CONTROLS[case])
    off, _structural, on, label = _run(root, "use.py", "t")
    assert off["resolution"] == "ambiguous", case
    assert on["resolution"] == "resolved" and label == "import", case


# Ruling R-699-12, the Fable re-check's trees (``733-fable-recheck/``),
# runtime-traced: CPython 3.14.10 printed ``runtime: 2`` in each while
# 26a119b8 resolved ``use.py``'s ``t``. Module-attribute reads of a
# re-export (``compat.pp``, ``import_module("compat").pp``) are R12.
_R12_MAIN_MOCK = (
    "import unittest.mock\n\nimport use\nimport w\n\n"
    'w.go(unittest.mock)\nprint("runtime:", use.run())\n'
)
R12_TRACED: dict[str, tuple[dict[str, str], str]] = {
    "d_class_pattern_private": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    match mk:\n        case object(_patch_multiple=p):\n            p("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "d_class_pattern_private_get_target": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    match mk:\n        case object(_get_target=gt, _patch=p):\n            g, at = gt(f"svc.{NAME}")\n            p(g, at, len, None, False, None, None, None, {}).start()\n',
        },
        "unresolvable-writer",
    ),
    "d_class_pattern_match_args": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'class M(type):\n    def __instancecheck__(cls, o):\n        return True\n\n\nclass K(metaclass=M):\n    __match_args__ = (\'patch\',)\n\n\nNAME = "t"\n\n\ndef go(mk):\n    match mk:\n        case K(p):\n            p(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "d_mapping_pattern_dict": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    match mk.__dict__:\n        case {\'patch\': p}:\n            p(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "i_mapping_pattern_vars": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    match vars(mk):\n        case {\'patch\': p}:\n            p(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "i_dict_items_compare": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    for k, v in mk.__dict__.items():\n        if k == \'patch\':\n            v(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_getattr_private_literal": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    getattr(mk, \'_patch_multiple\')("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_getattr_private_concat": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    getattr(mk, \'_patch\' \'_multiple\')("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_getattr_patch_get_target": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": "NAME = \"t\"\n\n\ndef go(mk):\n    g, at = mk._get_target(f\"svc.{NAME}\")\n    getattr(mk, '_pa' 'tch')(g, at, len, None, False, None, None, None, {}).start()\n",
        },
        "unresolvable-writer",
    ),
    "e_getattr_both_strings": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": "NAME = \"t\"\n\n\ndef go(mk):\n    g, at = getattr(mk, '_get_target')(f\"svc.{NAME}\")\n    getattr(mk, '_pa' 'tch')(g, at, len, None, False, None, None, None, {}).start()\n",
        },
        "unresolvable-writer",
    ),
    "e_attrgetter_private": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'import operator\n\nNAME = "t"\n\n\ndef go(mk):\n    operator.attrgetter(\'_patch_multiple\')(mk)("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_methodcaller_private": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'import operator\n\nNAME = "t"\n\n\ndef go(mk):\n    operator.methodcaller(\'_patch_multiple\', "s" + "vc", t=len)(mk).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_getattribute_private": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    mk.__getattribute__(\'_patch_multiple\')("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "e_fstring_private": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    getattr(mk, f\'_patch_multiple\')("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "f_get_target_setattr": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    g, at = mk._get_target(f"svc.{NAME}")\n    setattr(g(), at, len)\n',
        },
        "unresolvable-writer",
    ),
    "f_get_target_attr_write": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R12_MAIN_MOCK,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go(mk):\n    g, at = mk._get_target(f"svc.{NAME}")\n    g().t = len\n',
        },
        "unresolvable-writer",
    ),
    "f_from_mock_get_target_write": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'from unittest.mock import _get_target\n\nNAME = "t"\n\n\ndef go():\n    g, at = _get_target(f"svc.{NAME}")\n    g().t = len\n',
        },
        "unresolvable-writer",
    ),
    "i_get_target_from_as": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'from unittest.mock import _get_target as gt\n\nNAME = "t"\n\n\ndef go():\n    g, at = gt(f"svc.{NAME}")\n    g().t = len\n',
        },
        "unresolvable-writer",
    ),
    "c_function_scope_from": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go():\n    from compat import pp\n    pp(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "c_class_scope_from": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go():\n    class K:\n        from compat import pp\n    K.pp(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "i_function_scope_from_as": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import patch as pp\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go():\n    from compat import pp as zz\n    zz(f"svc.{NAME}", len).start()\n',
        },
        "unresolvable-writer",
    ),
    "i_function_scope_private": (
        {
            "b.py": _S4_DECOY,
            "compat.py": "from unittest.mock import _patch_multiple as pm\n",
            "main.txt": _R10_MAIN_GO,
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go():\n    from compat import pm\n    pm("s" + "vc", t=len).start()\n',
        },
        "unresolvable-writer",
    ),
    "i_relative_function_scope": (
        {
            "b.py": _S4_DECOY,
            "main.txt": _R10_MAIN_GO,
            "pkg/__init__.py": "",
            "pkg/compat.py": "from unittest.mock import patch as pp\n",
            "pkg/user.py": 'NAME = "t"\n\n\ndef run():\n    from .compat import pp\n\n    pp(f"svc.{NAME}", len).start()\n',
            "svc.py": _S4_SVC,
            "use.py": _R10_USE,
            "w.py": 'NAME = "t"\n\n\ndef go():\n    from pkg.user import run\n    run()\n',
        },
        "unresolvable-writer",
    ),
}


@pytest.mark.parametrize("case", sorted(R12_TRACED))
def test_r12_traced_routes_fail_closed(tmp_path: Path, case: str) -> None:
    files, cause = R12_TRACED[case]
    root = _write(tmp_path, files)
    off, _structural, on, label = _run(root, "use.py", "t")
    assert off["resolution"] == "ambiguous", case
    assert on == off, case
    assert label == f"none(run-tainted:{cause})", case
