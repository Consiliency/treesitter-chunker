"""Smoke-tier coverage gate across the entire tree-sitter-language-pack.

This complements -- does not duplicate -- the deep golden determinism gate
(``tests/test_boundary_ir_golden_snapshots.py`` + ``test_boundary_ir_determinism``),
which holds 12 languages to byte-level goldens. This gate is the *comprehensive*
tier: every pack language must keep loading under the pin, and the per-language
coverage classification must match the committed
``docs/language-coverage.json`` oracle.

Why diff-against-committed rather than hand-written asserts: the committed JSON
is both the published coverage report *and* the test oracle, so they can never
drift apart. The diff catches regressions in BOTH directions -- a language that
stops loading (the C#/ABI-15 class) AND a language that newly gains or loses an
extraction surface. ``scripts/regenerate_language_coverage.py`` is the one
sanctioned way to update the oracle; an unintended change shows up as a JSON
diff in review.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import warnings
from pathlib import Path
from typing import Any

import pytest

from chunker._internal.language_pack import UNSAFE_PACK_LANGUAGES
from tests.boundary_ir_conformance import assert_grammar_runtime_pins
from tests import language_smoke
from tests.language_smoke import (
    DEADLINE_EXPIRED,
    EMPTY,
    EXTRACTION_GAP,
    FAILS_TO_LOAD,
    LOAD_ONLY,
    LOADS,
    RICH,
    SPARSE,
    compute_coverage,
    confirm_load,
    load_language,
    pack_languages,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
COVERAGE_JSON = REPO_ROOT / "docs" / "language-coverage.json"


def _committed_coverage() -> dict:
    return json.loads(COVERAGE_JSON.read_text(encoding="utf-8"))


def test_grammar_runtime_pins_held() -> None:
    """Fail closed if the ABI-paired stack drifted off-pin before anything else."""
    assert_grammar_runtime_pins()


def test_pack_pinned_exactly_at_committed_version() -> None:
    """Guard the diff-against-committed oracle against pack patch float.

    The committed coverage JSON's per-language ``node_count`` / ``kinds`` are
    baked against the EXACT pack version the report was generated on. The
    pyproject range (``>=1.20,<1.21``) and ``assert_grammar_runtime_pins`` would
    both stay green on a future ``1.20.x`` whose grammars shifted, turning the
    coverage diff red with a confusing message. Assert the exact committed pack
    version here so any float fails loudly with a clear cause: regenerate the
    oracle on the new pin, or hold the pack.
    """
    from importlib import metadata

    committed_pack = _committed_coverage()["pins"]["tree_sitter_language_pack"]
    expected = committed_pack.lstrip("=")
    installed = metadata.version("tree-sitter-language-pack")
    assert installed == expected, (
        f"tree-sitter-language-pack=={installed} but the committed coverage "
        f"oracle was baked against {expected}. The coverage JSON's per-language "
        "node_count/kinds are version-exact; a different 1.20.x can shift them. "
        "Regenerate via scripts/regenerate_language_coverage.py on the new pin "
        "(and review the diff), or hold the pack at the committed version."
    )


def test_coverage_report_is_committed() -> None:
    """The published coverage report must exist (it is the test oracle)."""
    assert COVERAGE_JSON.exists(), (
        "docs/language-coverage.json is missing. Run "
        "scripts/regenerate_language_coverage.py on the pinned stack."
    )


@pytest.mark.parametrize(
    "language",
    tuple(name for name in pack_languages() if name not in UNSAFE_PACK_LANGUAGES),
)
def test_every_pack_language_loads(language: str) -> None:
    """Every non-denied pack grammar loads and parses under the pin.

    This is the forward-drift tripwire: a future ABI break that silently breaks
    a language (the C#/ABI-15 failure mode) turns this RED instead of passing
    silently. A five-second deadline expiry is confirmed once under the
    load-tolerant bound before it counts (treesitter-chunker#143); a load error
    or a probe that never finishes still fails.
    """
    status, error = confirm_load(language)
    assert status == LOADS, f"{language} failed to load under the pinned stack: {error}"


def _stall_probes_at(monkeypatch: pytest.MonkeyPatch, *deadlines: float) -> None:
    """Make probes run under ``deadlines`` a child that cannot finish in time.

    A real ``python`` probe can finish inside a 1 ms deadline when the parent
    is descheduled between spawning the child and starting its timeout clock
    (treesitter-chunker#700). Swapping in a sleeping child keeps the real
    subprocess kill path under test without depending on scheduler timing.
    Probes under any other deadline run unchanged.
    """
    real_run = subprocess.run

    def run(
        args: Any, *posargs: Any, timeout: float | None = None, **kwargs: Any
    ) -> Any:
        if timeout in deadlines:
            args = [sys.executable, "-c", "import time; time.sleep(60)"]
        return real_run(args, *posargs, timeout=timeout, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)


def test_deadline_expiry_is_not_reported_as_load_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A killed probe is ``deadline_expired``; a real load error is not."""
    _stall_probes_at(monkeypatch, 0.001)
    status, error = load_language("python", deadline=0.001)
    assert status == DEADLINE_EXPIRED
    assert error == "parse exceeded the 0.001-second hard-kill deadline"

    status, error = load_language("not_a_pack_language")
    assert status == FAILS_TO_LOAD
    assert error


def test_confirm_load_retries_only_a_deadline_expiry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Starvation is confirmed away; a probe that never finishes stays expired."""
    status, _error = confirm_load("not_a_pack_language")
    assert status == FAILS_TO_LOAD

    monkeypatch.setattr(language_smoke, "LOAD_DEADLINE_SECONDS", 0.001)
    _stall_probes_at(monkeypatch, 0.001)
    with pytest.warns(
        language_smoke.LoadDeadlineRescued,
        match=r"python: first probe failed \(parse exceeded the 0\.001-second",
    ):
        assert confirm_load("python") == (LOADS, None)

    monkeypatch.setattr(language_smoke, "LOAD_TOLERANT_DEADLINE_SECONDS", 0.002)
    _stall_probes_at(monkeypatch, 0.001, 0.002)
    with warnings.catch_warnings():
        warnings.simplefilter("error", language_smoke.LoadDeadlineRescued)
        status, error = confirm_load("python")
    assert status == DEADLINE_EXPIRED
    assert error == (
        "parse exceeded the 0.001-second hard-kill deadline; confirmation: "
        "parse exceeded the 0.002-second hard-kill deadline"
    )


def test_unsafe_pack_grammars_are_contained_and_not_advertised() -> None:
    """A broken native grammar must not hang tests or reach chunker users.

    Pack 0.13.0's COBOL parser could loop inside native code indefinitely, where
    Python signal timeouts could not interrupt it. Pack 1.20 still loops on a
    malformed one-byte input, so the smoke probe must kill and reap it and
    chunker must omit the unsafe pack grammar from its runtime surface.
    """
    from chunker._internal.language_pack import list_pack_languages

    status, error = load_language("cobol")
    assert status == DEADLINE_EXPIRED
    assert error == "parse exceeded the 5-second hard-kill deadline"
    assert "cobol" not in list_pack_languages()


def _offline_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment.update(
        {
            "ALL_PROXY": "http://127.0.0.1:9",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
        }
    )
    return environment


def test_prefetched_parser_loads_without_network() -> None:
    """A warmed parser cache remains usable when network acquisition is blocked."""
    from tree_sitter_language_pack import prefetch

    prefetch(["python"])
    probe = """
from tree_sitter import Parser
from tree_sitter_language_pack import get_language

tree = Parser(get_language("python")).parse(b"def f():\\n return 1\\n")
assert tree.root_node.type == "module"
"""
    result = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        check=False,
        env=_offline_environment(),
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr


def test_offline_cache_miss_fails_explicitly(tmp_path: Path) -> None:
    """A cold offline cache reports a download error instead of a false load."""
    probe = """
import sys
from tree_sitter_language_pack import DownloadError, PackConfig, configure, get_language

configure(PackConfig(cache_dir=sys.argv[1]))
try:
    get_language("python")
except DownloadError:
    raise SystemExit(0)
raise SystemExit("cold offline cache unexpectedly loaded python")
"""
    result = subprocess.run(
        [sys.executable, "-c", probe, str(tmp_path / "cold-cache")],
        capture_output=True,
        check=False,
        env=_offline_environment(),
        text=True,
        timeout=15,
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_coverage_matches_committed_oracle() -> None:
    """Live sweep must match the committed coverage JSON (drift both directions).

    A language that stops loading, or one that newly gains/loses an extraction
    surface, changes the live computation and fails this diff. Regenerate the
    oracle deliberately via scripts/regenerate_language_coverage.py and review
    the JSON diff in the PR.
    """
    committed = _committed_coverage()
    live = compute_coverage()

    # Normalize the volatile pins block exactly as the regenerate script does, so
    # a patch bump inside the pinned range does not fail the gate.
    live["pins"] = {
        "tree_sitter": ">=0.26.1,<0.27",
        "tree_sitter_language_pack": "==1.20.0",
    }

    assert live["summary"] == committed["summary"], (
        "Coverage summary drifted from the committed oracle. "
        "Regenerate via scripts/regenerate_language_coverage.py and review."
    )
    assert live["languages"] == committed["languages"], (
        "Per-language coverage drifted from the committed oracle. "
        "Regenerate via scripts/regenerate_language_coverage.py and review the diff."
    )


def test_extraction_sampled_languages_nonempty() -> None:
    """Every RICH/SPARSE language must keep emitting >= 1 boundary kind.

    These are the languages with a curated valid sample and a real boundary
    surface; them going EMPTY is a regression (ABI drift / the C#-class silent
    break). EMPTY / EXTRACTION_GAP / LOAD_ONLY languages are intentionally NOT
    asserted non-empty here -- asserting a boundary surface that does not exist
    today would be asserting a feature, not guarding a regression; the
    diff-against-committed oracle already tracks those.
    """
    committed = _committed_coverage()["languages"]
    sampled = {
        name: rec
        for name, rec in committed.items()
        if rec["extraction"] in (RICH, SPARSE)
    }
    assert sampled, "expected at least one extraction-verified language"
    for name, rec in sorted(sampled.items()):
        assert rec["node_count"] >= 1, f"{name} unexpectedly emits zero nodes"
        assert rec["kinds"], f"{name} unexpectedly emits zero kinds"


def test_taxonomy_buckets_are_disjoint_and_total() -> None:
    """Sanity: every language carries exactly one extraction classification."""
    committed = _committed_coverage()
    valid = {RICH, SPARSE, EMPTY, EXTRACTION_GAP, LOAD_ONLY}
    for name, rec in committed["languages"].items():
        assert rec["extraction"] in valid, f"{name} has unknown class {rec}"
