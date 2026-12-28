"""Replay source-reviewed decisions against both immutable fixture snapshots."""

from collections import Counter, defaultdict
from hashlib import sha1, sha256
import json
from pathlib import Path

import pytest

from chunker.boundary import canonicalize_for_parity, parity_digest

ROOT = Path(__file__).parent / "fixtures/call_resolution"
BEFORE = ROOT / "off_mode_baseline_v3"
AFTER = ROOT / "off_mode_baseline_py49"
CHANGES = json.loads((ROOT / "qualified_transition.json").read_bytes())


def load(root, name):
    return json.loads((root / name).read_bytes())


def index(edges, boundary):
    rows = {}
    for row in edges:
        if row["type"] == "calls":
            key = row["call_site_id"]
        elif boundary:
            key = (
                row["source"],
                row["type"],
                row["reference"],
                row["metadata"]["file"],
                row["location"]["start_line"],
            )
        else:
            key = (row["from"], row["type"], row["reference"], row["file"], row["line"])
        assert key not in rows
        rows[key] = row
    return rows


def replay(graph, ir, changes, mode):
    """Change only the reviewed targets. Derive IDs, memberships and counts."""
    rows = index(graph["relationships"], False)
    edges = index(ir["edges"], True)
    for change in changes:
        owner, kind, ref = (change[key] for key in ("owner", "type", "reference"))
        symbol = graph["symbol_lookup"][owner]
        assert change["language"] == symbol["language"]
        path, line = symbol["file"], symbol["line"]
        key = change["site"] or (owner, kind, ref, path, line)
        assert (rows[key]["candidates"] if key in rows else None) == change["before"]
        ids = change["after"]
        if ids is None:
            del rows[key], edges[key]
            continue
        internal = len(ids) == 1
        target = ids[0] if internal else ref
        status = "resolved" if internal else "ambiguous" if ids else "unresolved"
        provenance = {"resolver": "extract_symbol_graph", "source": "syntax"}
        row = rows.setdefault(
            key,
            {
                "from": owner,
                "type": kind,
                "reference": ref,
                "file": path,
                "line": line,
                "resolution_mode": mode,
                "provenance": provenance,
            },
        )
        row.update(to=target, resolution=status, is_internal=internal, candidates=ids)
        edge = edges.setdefault(
            key,
            {
                "source": owner,
                "type": kind,
                "reference": ref,
                "metadata": {"file": path},
                "location": {
                    "byte_start": None,
                    "byte_end": None,
                    "start_line": line,
                    "end_line": line,
                },
                "provenance": {
                    **provenance,
                    "resolution_mode": mode,
                    **({"enforcement_grade": "strict"} if mode == "strict" else {}),
                },
            },
        )
        edge.update(target=target, resolution=status, candidates=ids)
        edge["metadata"]["is_internal"] = internal
        if kind != "calls":
            identity = "|".join(map(str, (owner, target, kind, ref, line, path)))
            edge["id"] = "edge:" + sha1(identity.encode()).hexdigest()[:16]
    graph["metadata"]["total_relationships"] = len(rows)
    graph["relationships"] = rows
    ir["edges"] = list(edges.values())
    by_source = defaultdict(list)
    counts = Counter()
    for edge in ir["edges"]:
        by_source[edge["source"]].append(edge["id"])
        counts[edge["resolution"]] += 1
    for node in ir["nodes"]:
        node["relationships"] = sorted(by_source[node["id"]])
    for status in ("resolved", "unresolved", "ambiguous"):
        ir["metrics"][status + "_edges"] = counts[status]
    ir["metrics"]["edges_total"] = len(edges)
    assert sum(counts.values()) == len(edges)
    return graph, canonicalize_for_parity(ir)


def check_run(run, mode, *, mutate=None):
    graph_name = f"{run}/symbol_graph.{mode}.json"
    ir_name = f"{run}/boundary_ir.{mode}.parity.json"
    graph, ir = replay(
        load(BEFORE, graph_name), load(BEFORE, ir_name), CHANGES.get(run, ()), mode
    )
    current = load(AFTER, graph_name)
    current["relationships"] = index(current["relationships"], False)
    observed = load(AFTER, ir_name)
    digest = load(AFTER, "parity_digests.json")[run][mode]
    if mutate:
        digest = mutate(observed, digest)
    assert current == graph
    assert observed == ir
    assert parity_digest(ir) == digest


@pytest.mark.parametrize("mode", ["permissive", "strict"])
def test_reviewed_transition(mode):
    runs = load(BEFORE, "parity_digests.json")
    assert len(runs) == 127 and set(CHANGES) <= runs.keys()
    files = 0
    for run in runs:
        check_run(run, mode)
        path = f"{run}/cache_keys.{mode}.json"
        old, new = load(BEFORE, path)["files"], load(AFTER, path)["files"]
        assert old.keys() == new.keys()
        for name, entry in old.items():
            files += 1
            old_payload, payload = entry["key_payload"], dict(new[name]["key_payload"])
            family_version = {
                "python": "49",
                "javascript": "34",
                "typescript": "34",
                "tsx": "34",
            }.get(payload["language"])
            if family_version:
                assert payload.pop("call_resolution_version") == family_version
            assert (
                old_payload["tool_version"] == "7.0.0"
                and payload["tool_version"] == "8.0.0"
            )
            assert payload == {**old_payload, "tool_version": "8.0.0"}
            for version, record in (("3", entry), ("4", new[name])):
                fields = {
                    k: v
                    for k, v in record["key_payload"].items()
                    if not k.startswith("semantic_")
                }
                encoded = json.dumps(
                    fields, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                ).encode()
                assert (
                    record["cache_key"]
                    == f"boundary:v{version}:" + sha256(encoded).hexdigest()
                )
    assert files == 351


@pytest.mark.parametrize(
    "mutation", ["endpoint", "id", "deletion", "provenance", "digest"]
)
def test_unclassified_changes_fail(mutation):
    def corrupt(ir, digest):
        if mutation == "endpoint":
            next(e for e in ir["edges"] if e["resolution"] == "resolved")[
                "target"
            ] = "different"
        elif mutation == "id":
            next(e for e in ir["edges"] if e["type"] == "dependencies")[
                "id"
            ] = "different"
        elif mutation == "deletion":
            ir["edges"].remove(
                next(e for e in ir["edges"] if e["resolution"] == "ambiguous")
            )
        elif mutation == "provenance":
            ir["edges"][0]["provenance"]["resolver"] = "different"
        else:
            return "0" * 64
        return digest

    run = "r9-ts/default" if mutation == "deletion" else "py-import-as/default"
    with pytest.raises(AssertionError):
        check_run(run, "strict", mutate=corrupt)
