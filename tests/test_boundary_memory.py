"""Boundary IR is hashed in pieces and copied once, with the same results."""

from __future__ import annotations

import copy
import json
import tracemalloc
from typing import TYPE_CHECKING, Any

import pytest

from chunker.boundary import (
    _canon,
    canonicalize_boundary_ir,
    canonicalize_for_parity,
    canonicalize_for_parity_bytes,
    extract_boundary_ir,
    parity_digest,
)

if TYPE_CHECKING:
    from pathlib import Path

PROFILE = "semantic-content"


def _ir(**fields: Any) -> dict[str, Any]:
    return {
        "schema_version": "3.0",
        "source": {"kind": "repository", "path": "/checkout"},
        "files": [{"id": "f", "path": "a.py", "diagnostics": ["b", "a"]}],
        "nodes": [
            {"id": "n2", "path": "a.py", "text": 'quote " slash \\ tab \t'},
            {"id": "n1", "path": "a.py", "text": "e\u0301 \U0001f600 \x7f"},
        ],
        "edges": [
            {"id": "e", "source": "n1", "candidates": ["n2", "n1"], "weight": 0.5}
        ],
        "diagnostics": [],
        "run": {"root": "/checkout", "options": {"minimum": 1e-07, "flag": True}},
        **fields,
    }


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"nodes": [], "edges": []},
        {"nodes": [{"id": "n", "metadata": {"pair": (1, None, {"b": 2, "a": 1})}}]},
        {"extra": ("a", {"b": [1, 2]}), "another": None, "Z": {}, "number": -3},
        {"digest": "top", "nodes": [{"id": "n", "digest": "nested"}]},
        {"cafe\u0301": 1, "caf\u00ea": [2], "z\U0001f600": [3], "z\uffff": 4},
    ],
    ids=["usual", "empty", "tuple", "other-fields", "digest", "keys-not-ascii"],
)
def test_the_pieces_are_what_canon_writes(fields: dict[str, Any]) -> None:
    ir = _ir(**fields)
    before = copy.deepcopy(ir)

    view = canonicalize_for_parity(ir)
    assert canonicalize_for_parity_bytes(ir) == _canon.canonical_bytes(view)
    assert parity_digest(ir) == _canon.digest(view, PROFILE)
    assert ir == before


@pytest.mark.parametrize(
    "fields",
    [
        {"nodes": [{"id": "n", "text": "\ud800"}]},
        {"other": "\udfff"},
        {"caf\u00e9": 1, "cafe\u0301": 2},
        {"nodes": [{"id": "n", "caf\u00e9": 1, "cafe\u0301": 2}]},
        {"edges": [{"id": "e", "metadata": {1: "a"}}]},
        {"nodes": [{"id": "n", "metadata": {"set": {1}}}]},
    ],
    ids=["surrogate", "field", "equal-keys", "equal-keys-in-node", "key", "type"],
)
def test_refused_values_have_the_error_of_canon(fields: dict[str, Any]) -> None:
    ir = _ir(**fields)
    with pytest.raises(_canon.CanonError) as expected:
        _canon.digest(canonicalize_for_parity(ir), PROFILE)
    for refuse in (parity_digest, canonicalize_for_parity_bytes):
        with pytest.raises(_canon.CanonError) as raised:
            refuse(ir)
        assert str(raised.value) == str(expected.value)


def test_the_digest_does_not_hold_the_whole_text() -> None:
    text = "x" * 20_000 + "\U0001f600"
    ir = _ir(nodes=[{"id": f"n{number:03}", "text": text} for number in range(100)])
    parity_digest(ir)
    tracemalloc.start()
    try:
        parity_digest(ir)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    # The text of all nodes has 2 million characters, that of one has 20 thousand.
    assert peak < 1_000_000


def test_the_canonical_copy_shares_nothing_that_can_change() -> None:
    inner = {"b": [1], "a": 2}
    node = {"id": "n", "relationships": ["b", "a"], "metadata": {"pair": (inner,)}}
    ir = _ir(nodes=(node,), extra=bytearray(b"a"))
    before = copy.deepcopy(ir)

    canonical = canonicalize_boundary_ir(ir)
    assert ir == before
    assert canonical["nodes"][0]["relationships"] == ["a", "b"]
    canonical["nodes"][0]["metadata"]["pair"][0]["b"].append(2)
    canonical["extra"].append(1)
    canonical["run"]["options"]["flag"] = False
    canonical["files"][0]["diagnostics"].append("c")
    assert ir == before


@pytest.mark.parametrize("incremental", [False, True])
@pytest.mark.parametrize("include_timings", [False, True])
def test_an_extracted_ir_is_canonical(
    tmp_path: Path, incremental: bool, include_timings: bool
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "b.py").write_text("def g():\n    return f()\n", encoding="utf-8")
    (project / "a.py").write_text("def f():\n    pass\n", encoding="utf-8")
    options = {"incremental": True, "cache_dir": tmp_path / "cache"}
    for _ in range(2):
        ir = extract_boundary_ir(
            project,
            include_timings=include_timings,
            **(options if incremental else {}),
        )
        # The order of the keys counts, too.
        assert json.dumps(ir) == json.dumps(canonicalize_boundary_ir(ir))
        assert all(
            (value is not None) == include_timings
            for value in ir["run"]["timings"].values()
        )
