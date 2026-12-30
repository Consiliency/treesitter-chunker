"""The snapshot with the owners of calls only adds to the one before (#1025)."""

import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).parent / "fixtures/call_resolution"
BEFORE = ROOT / "off_mode_baseline_v10"
AFTER = ROOT / "off_mode_baseline"
DOCUMENTS = sorted(
    path.relative_to(BEFORE).as_posix()
    for path in BEFORE.rglob("*.json")
    if path.name.startswith(("symbol_graph.", "boundary_ir."))
)
# In these trees a bare name had candidates in another language (#1113).
SEVERAL_LANGUAGES = {"mixed-family/default", "py-builtin-family/default"}


def _load(root: Path, name: str) -> Any:
    return json.loads((root / name).read_bytes())


def _without(row: dict[str, Any], *fields: str) -> dict[str, Any]:
    return {key: value for key, value in row.items() if key not in fields}


@pytest.mark.parametrize("name", DOCUMENTS)
def test_every_record_from_before_is_kept(name: str) -> None:
    old, new = _load(BEFORE, name), _load(AFTER, name)
    assert set(old) == set(new)
    several = name.rsplit("/", 1)[0] in SEVERAL_LANGUAGES
    if "symbol_lookup" in old:
        assert old["symbols"] == new["symbols"]
        assert old["symbol_lookup"].items() <= new["symbol_lookup"].items()
        assert [f for f in new["call_facts"] if f in old["call_facts"]] == old[
            "call_facts"
        ]
        edges = "relationships"
    else:
        nodes = {node["id"]: node for node in new["nodes"]}
        for node in old["nodes"]:
            now = nodes[node["id"]]
            assert _without(now, "relationships") == _without(node, "relationships")
            assert several or set(node["relationships"]) <= set(now["relationships"])
        edges = "edges"
    if not several:
        assert [edge for edge in new[edges] if edge in old[edges]] == old[edges]


@pytest.mark.parametrize("name", [n for n in DOCUMENTS if "/symbol_graph." in n])
def test_every_new_edge_is_a_call_with_its_owner(name: str) -> None:
    old, new = _load(BEFORE, name), _load(AFTER, name)
    owners = set(new["symbol_lookup"])
    declarations = set(old["symbol_lookup"])
    known = {fact["id"] for fact in old["call_facts"]}
    sites = [e for e in new["relationships"] if e["type"] == "calls"]
    assert {edge["call_site_id"] for edge in sites} == {
        fact["id"] for fact in new["call_facts"]
    }
    for edge in sites:
        assert edge["from"] in owners
        # An owner that is no declaration is never a target.
        assert set(edge["candidates"]) <= declarations
    others = [e for e in new["relationships"] if e["type"] != "calls"]
    assert len(others) <= len(old["relationships"]) - len(known)
