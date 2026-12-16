"""Check mutation reporting with real and stubbed pytest runs on tiny source trees."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TS_JS_RUNNER = "call_resolution_tier2_mutations"
PYTHON_RUNNER = "call_resolution_tier2_py_mutations"
BOTH_RUNNERS = pytest.mark.parametrize(
    "runner",
    [TS_JS_RUNNER, PYTHON_RUNNER],
    indirect=True,
    ids=["ts-js", "python"],
)
TARGET = "chunker/input.py"
ORIGINAL = "value = 1\n"
NODE = "tests/test_example.py::TestRules::test_rule"
PARAM_NODE = f"{NODE}[space - text: [nested]::value]"
AMBIGUOUS_NODE = f"{NODE}[foo] - detail]"
NAMED_FAILURE = f"FAILED {NODE}\n"


@pytest.fixture
def runner(request, tmp_path, monkeypatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        request.param,
        SCRIPTS / f"{request.param}.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in ("chunker", "tests", "scripts"):
        (tmp_path / name).mkdir()
    (tmp_path / "pyproject.toml").touch()
    (tmp_path / TARGET).write_text(ORIGINAL, encoding="utf-8")
    monkeypatch.setattr(module, "ROOT", tmp_path)
    monkeypatch.setattr(
        module,
        "MUTATIONS",
        (
            ("case", TARGET, ORIGINAL, "value = 2\n"),
            ("followup", TARGET, ORIGINAL, "value = 3\n"),
        ),
    )
    monkeypatch.setattr(module.sys, "argv", [spec.origin])
    return module


@BOTH_RUNNERS
@pytest.mark.parametrize(
    ("returncode", "output", "status", "detail"),
    [
        (1, NAMED_FAILURE, "KILLED", NODE),
        (
            1,
            f"FAILED {PARAM_NODE} - AssertionError: [1] != [2]\n",
            "KILLED",
            f"{PARAM_NODE} - AssertionError: [1] != [2]",
        ),
        (
            1,
            f"FAILED {AMBIGUOUS_NODE} - assert 1...\n",
            "KILLED",
            f"{AMBIGUOUS_NODE} - assert 1...",
        ),
        (1, "1 failed in 0.21s\n", "UNVERIFIED", "exit 1 without a failing test ID"),
        (1, "", "UNVERIFIED", "exit 1 without a failing test ID"),
        (1, "FAILED \n", "UNVERIFIED", "exit 1 without a failing test ID"),
        (1, "FAILED garbage\n", "UNVERIFIED", "exit 1 without a failing test ID"),
        (
            1,
            "FAILED tests/test_example.py::\n",
            "UNVERIFIED",
            "exit 1 without a failing test ID",
        ),
        (
            1,
            f"FAILED {NODE}[unfinished - AssertionError\n",
            "UNVERIFIED",
            "exit 1 without a failing test ID",
        ),
        (1, f"FAILED {NODE}", "UNVERIFIED", "exit 1 without a failing test ID"),
        (None, NAMED_FAILURE, "TIMEOUT", "timeout (hang)"),
        (0, NAMED_FAILURE, "SURVIVED", ""),
        (2, NAMED_FAILURE, "BROKEN", "exit 2"),
    ],
    ids=[
        "plain-node",
        "parametrized-node",
        "delimiter-in-param-id",
        "nameless",
        "empty",
        "empty-failed-line",
        "garbage",
        "missing-test-name",
        "truncated-parameters",
        "unterminated-line",
        "timeout-with-partial-output",
        "passed",
        "collection-error",
    ],
)
def test_mutation_outcomes(
    runner, monkeypatch, capsys, returncode, output, status, detail
):
    # The follow-up edit can apply only if the first edit was restored.
    seen = []

    def run_pytest(copy: Path) -> subprocess.CompletedProcess[str]:
        assert copy != runner.ROOT
        seen.append((copy / TARGET).read_text(encoding="utf-8"))
        if len(seen) == 1:
            return subprocess.CompletedProcess([], 0, "", "")
        if len(seen) == 2:
            if returncode is None:
                raise subprocess.TimeoutExpired("pytest", 300, output=output.encode())
            return subprocess.CompletedProcess([], returncode, output, "")
        return subprocess.CompletedProcess([], 1, NAMED_FAILURE, "")

    monkeypatch.setattr(runner, "_pytest", run_pytest)
    killed = status == "KILLED"
    assert runner.main() == (0 if killed else 1)
    captured = capsys.readouterr()
    assert captured.out.splitlines() == [
        f"{status}\tcase\t{detail}",
        f"KILLED\tfollowup\t{NODE}",
        f"{2 if killed else 1}/2 killed",
    ]
    assert captured.err == ""
    assert seen == [ORIGINAL, "value = 2\n", "value = 3\n"]
    assert (runner.ROOT / TARGET).read_text(encoding="utf-8") == ORIGINAL


@BOTH_RUNNERS
def test_real_pytest_reports_only_the_current_edit(runner, monkeypatch, capsys):
    root = runner.ROOT
    for folder in ("chunker", "scripts", "tests"):
        cache = root / folder / "__pycache__"
        cache.mkdir()
        (cache / "copied").touch()
    (root / "chunker/__init__.py").touch()
    test = "tests/test_sample.py"
    (root / test).write_text(
        """import os
import sys
from pathlib import Path

import pytest
from chunker.input import value

@pytest.fixture
def check(pytestconfig):
    assert not pytestconfig.pluginmanager.hasplugin("timeout")
    assert "PYTEST_TIMEOUT" not in os.environ and "PYTEST_ADDOPTS" not in os.environ
    assert sys.dont_write_bytecode
    assert not list(Path.cwd().glob("*/__pycache__/copied"))
    if value == 2:
        print("\\nFAILED tests/test_sample.py::test_rule[fake]")
        pytest.fail("setup only")

@pytest.mark.parametrize("arg", [1], ids=["a] - b"])
def test_rule(check, arg):
    if value == 3:
        pytest.fail("café")
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTEST_ADDOPTS", "-s --no-summary")
    monkeypatch.setenv("PYTEST_TIMEOUT", "60")
    monkeypatch.setenv("FORCE_COLOR", "1")
    monkeypatch.setenv("PYTHONIOENCODING", "latin-1")
    monkeypatch.setenv("COLUMNS", "160")
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    runner.TESTS = (test,)
    runner.MUTATIONS += (("passing", TARGET, ORIGINAL, "value = 4\n"),)

    assert runner.main() == 1
    assert capsys.readouterr().out.splitlines() == [
        "UNVERIFIED\tcase\texit 1 without a failing test ID",
        f"KILLED\tfollowup\t{test}::test_rule[a] - b] - Failed: café",
        "SURVIVED\tpassing\t",
        "1/3 killed",
    ]


@BOTH_RUNNERS
def test_script_reports_all_rows_on_ascii_stdout(runner):
    root = runner.ROOT
    (root / "chunker/__init__.py").touch()
    test = "tests/test_sample.py"
    (root / test).write_text(
        """import pytest
from chunker.input import value

def test_rule():
    if value != 1:
        pytest.fail("got → x" if value == 2 else "plain")
""",
        encoding="utf-8",
    )
    # Run the real entry point with only this fixture's two edits.
    source = Path(runner.__file__).read_text(encoding="utf-8")
    prefix, guard, body = source.rpartition('if __name__ == "__main__":')
    assert guard
    script = root / "scripts" / "runner.py"
    script.write_text(
        f"{prefix}TESTS = ({test!r},)\nMUTATIONS = {runner.MUTATIONS!r}\n{guard}{body}",
        encoding="utf-8",
    )
    result = subprocess.run(
        [sys.executable, "-B", str(script)],
        cwd=root,
        env={**os.environ, "PYTHONIOENCODING": "ascii:strict", "COLUMNS": "160"},
        capture_output=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    assert result.stdout.splitlines() == [
        b"KILLED\tcase\ttests/test_sample.py::test_rule - Failed: got \\u2192 x",
        b"KILLED\tfollowup\ttests/test_sample.py::test_rule - Failed: plain",
        b"2/2 killed",
    ]


@BOTH_RUNNERS
def test_failing_baseline_stops_before_mutations(runner, monkeypatch, capsys):
    pytest_run = Mock(
        return_value=subprocess.CompletedProcess([], 1, NAMED_FAILURE, "")
    )
    monkeypatch.setattr(runner, "_pytest", pytest_run)

    assert runner.main() == 2
    pytest_run.assert_called_once()
    assert capsys.readouterr() == (
        f"{NAMED_FAILURE}\n",
        "baseline fails; no mutation is meaningful\n",
    )


@pytest.mark.parametrize("runner", [PYTHON_RUNNER], indirect=True)
def test_python_mutation_id_selection(runner, monkeypatch, capsys):
    pytest_run = Mock(
        side_effect=[
            subprocess.CompletedProcess([], 0, "", ""),
            subprocess.CompletedProcess([], 1, NAMED_FAILURE, ""),
        ],
    )
    monkeypatch.setattr(runner, "_pytest", pytest_run)

    assert runner.main(["missing"]) == 2
    pytest_run.assert_not_called()
    assert "unknown mutation ids" in capsys.readouterr().err
    assert runner.main(["followup"]) == 0
    assert pytest_run.call_count == 2
    assert capsys.readouterr().out.splitlines() == [
        f"KILLED\tfollowup\t{NODE}",
        "1/1 killed",
    ]


def _edit_problems(
    root: Path, mutations: tuple[tuple[str, str, str, str], ...]
) -> list[str]:
    """Name each edit that is missing, ambiguous or a no-op in ``root``."""
    problems = []
    seen = set()
    sources: dict[str, str | None] = {}
    for ident, relative, old, new in mutations:
        if ident in seen:
            problems.append(f"{ident}: duplicate id")
        seen.add(ident)
        if relative not in sources:
            try:
                sources[relative] = (root / relative).read_text(encoding="utf-8")
            except FileNotFoundError:
                sources[relative] = None
        text = sources[relative]
        if text is None:
            problems.append(f"{ident}: target file missing at {relative}")
            continue
        count = text.count(old) if old else 0
        if count == 0:
            problems.append(f"{ident}: old text missing from {relative}")
        elif count > 1:
            problems.append(f"{ident}: old text occurs {count} times in {relative}")
        elif text.replace(old, new, 1) == text:
            problems.append(f"{ident}: edit leaves {relative} unchanged")
    return problems


@pytest.mark.parametrize("name", [TS_JS_RUNNER, PYTHON_RUNNER], ids=["ts-js", "python"])
def test_every_mutation_applies_to_this_checkout(name):
    """Each edit must match once and change its file (treesitter-chunker#935)."""
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.MUTATIONS
    problems = _edit_problems(module.ROOT, module.MUTATIONS)
    if problems:
        pytest.fail("\n".join(problems))


def test_edit_check_names_each_bad_edit(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\nx = 1\ny = 2\n", encoding="utf-8")
    edits = (
        ("moved", "gone.py", "x = 1", ""),
        ("missing", "a.py", "z = 3", ""),
        ("ambiguous", "a.py", "x = 1", "x = 2"),
        ("no-op", "a.py", "y = 2", "y = 2"),
        ("empty", "a.py", "", "w = 0\n"),
        ("good", "a.py", "y = 2", "y = 3"),
        ("good", "a.py", "y = 2", "y = 4"),
    )
    assert _edit_problems(tmp_path, edits) == [
        "moved: target file missing at gone.py",
        "missing: old text missing from a.py",
        "ambiguous: old text occurs 2 times in a.py",
        "no-op: edit leaves a.py unchanged",
        "empty: old text missing from a.py",
        "good: duplicate id",
    ]
