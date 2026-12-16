"""Exit status and retry contracts for the source grammar scripts."""

import importlib
import runpy
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from chunker.grammar import manager
from chunker.grammar_management._local_grammar import native_library_suffix

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
EXPECTED_RETRY_DELAYS = [1.0, 2.0]


@pytest.fixture(autouse=True)
def recorded_sleeps(monkeypatch):
    """Intercept time.sleep so no grammar script test ever sleeps for real."""
    delays: list[float] = []
    monkeypatch.setattr(time, "sleep", delays.append)
    return delays


def _import_fetch_grammars(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return importlib.import_module("fetch_grammars")


@pytest.mark.parametrize(
    ("script", "failure", "language", "diagnostic"),
    [
        ("fetch_grammars", "fetch", "rust", "fetch"),
        ("build_lib", "fetch", "rust", "fetch"),
        ("build_lib", "build", "rust", "build"),
        ("build_lib", "missing artifact", "rust", "artifact"),
        ("build_lib", "empty artifact", "rust", "artifact"),
        ("build_lib", "stale artifact", "rust", "artifact"),
        ("fetch_grammars", "unknown", "bogus", "unknown"),
        ("build_lib", "unknown", "bogus", "unknown"),
        ("fetch_grammars", None, "rust", None),
        ("build_lib", None, "rust", None),
    ],
)
def test_grammar_script_exit_status(
    script,
    failure,
    language,
    diagnostic,
    tmp_path,
    monkeypatch,
    capsys,
    recorded_sleeps,
):
    suffix = native_library_suffix()
    if failure == "stale artifact":
        (tmp_path / f"{language}{suffix}").write_bytes(b"cached library")

    add_calls: list[str] = []
    fetch_calls: list[str] = []
    build_calls: list[str] = []

    class FakeManager:
        def __init__(self, grammars_dir, build_dir):
            self.grammars_dir = grammars_dir
            self.build_dir = build_dir

        def add_grammar(self, name, url):
            assert name in {"python", "rust"}
            add_calls.append(name)

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            fetch_calls.append(name)
            return name != language or failure != "fetch"

        def build_grammar(self, name):
            assert name != language or failure != "fetch"
            build_calls.append(name)
            artifact = self.build_dir / f"{name}{suffix}"
            if name == language and failure == "build":
                return False
            if name == language and failure in {"missing artifact", "stale artifact"}:
                return True
            data = (
                b"" if name == language and failure == "empty artifact" else b"library"
            )
            artifact.write_bytes(data)
            return True

    monkeypatch.setattr(manager, "TreeSitterGrammarManager", FakeManager)
    monkeypatch.setenv("CHUNKER_WHEEL_LANGS", f"python,{language}")
    monkeypatch.setenv("CHUNKER_GRAMMAR_BUILD_DIR", str(tmp_path))
    monkeypatch.syspath_prepend(str(SCRIPTS))

    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(SCRIPTS / f"{script}.py"), run_name="__main__")

    captured = capsys.readouterr()
    summary = "Fetched grammars:" if script == "fetch_grammars" else "Built grammars:"
    expected_known = ["python"] if failure == "unknown" else ["python", language]
    assert add_calls == expected_known
    if failure == "fetch":
        assert fetch_calls == ["python", language, language, language]
        assert recorded_sleeps == EXPECTED_RETRY_DELAYS
    else:
        assert fetch_calls == expected_known
        assert recorded_sleeps == []
    if script == "build_lib":
        expected_built = (
            ["python"] if failure in {"fetch", "unknown"} else ["python", language]
        )
        assert build_calls == expected_built
    else:
        assert build_calls == []

    if diagnostic is None:
        assert exc.value.code == 0
        assert not captured.err
        assert summary in captured.out
    else:
        assert exc.value.code != 0
        assert language in captured.err and diagnostic in captured.err.lower()
        assert summary not in captured.out


@pytest.mark.parametrize("script", ["fetch_grammars", "build_lib"])
def test_failed_pull_of_existing_checkout_fails(
    script, tmp_path, monkeypatch, capsys, recorded_sleeps
):
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    checkout = tmp_path / "grammars" / "tree-sitter-rust"
    checkout.mkdir(parents=True)
    (checkout / "grammar.js").write_text("module.exports = {};\n")
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
    for args in (
        ["init", "-q"],
        ["add", "grammar.js"],
        [*identity, "commit", "-q", "-m", "previous checkout"],
        ["remote", "add", "origin", "https://github.com/tree-sitter/tree-sitter-rust"],
    ):
        subprocess.run([git, *args], cwd=checkout, check=True)
    # The remote reset succeeds; the pull cannot reach the network.
    monkeypatch.setenv("GIT_ALLOW_PROTOCOL", "file")
    added: list[str] = []
    fetched: list[tuple[str, bool]] = []
    built: list[str] = []

    class TempManager(manager.TreeSitterGrammarManager):
        def __init__(self, grammars_dir, build_dir):
            super().__init__(grammars_dir=tmp_path / "grammars", build_dir=build_dir)

        def add_grammar(self, name, repository_url, commit_hash=None):
            added.append(name)
            return super().add_grammar(name, repository_url, commit_hash=commit_hash)

        def fetch_grammar(self, name, *, strict_pull=False):
            fetched.append((name, strict_pull))
            return super().fetch_grammar(name, strict_pull=strict_pull)

        def build_grammar(self, name):
            built.append(name)
            return False

    monkeypatch.setattr(manager, "TreeSitterGrammarManager", TempManager)
    monkeypatch.setenv("CHUNKER_WHEEL_LANGS", "rust")
    monkeypatch.setenv("CHUNKER_GRAMMAR_BUILD_DIR", str(tmp_path / "build"))
    monkeypatch.syspath_prepend(str(SCRIPTS))

    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(SCRIPTS / f"{script}.py"), run_name="__main__")

    captured = capsys.readouterr()
    assert exc.value.code == 1
    assert "Failed to fetch grammar 'rust'" in captured.err
    assert "Fetched grammars:" not in captured.out
    assert "Built grammars:" not in captured.out
    assert added == ["rust"]
    assert fetched == [("rust", True), ("rust", True), ("rust", True)]
    assert recorded_sleeps == EXPECTED_RETRY_DELAYS
    assert built == []
    assert (checkout / "grammar.js").read_text() == "module.exports = {};\n"


@pytest.mark.parametrize(
    ("outcomes", "expected_fetched", "expected_calls", "expected_delays"),
    [
        ([True], ["rust"], 1, []),
        ([False, True], ["rust"], 2, [1.0]),
        ([False, False, True], ["rust"], 3, [1.0, 2.0]),
        ([False, False, False], [], 3, [1.0, 2.0]),
    ],
)
def test_fetch_grammars_retry_outcomes(
    outcomes,
    expected_fetched,
    expected_calls,
    expected_delays,
    monkeypatch,
    capsys,
    recorded_sleeps,
):
    fetch_mod = _import_fetch_grammars(monkeypatch)
    remaining = list(outcomes)
    add_calls: list[tuple[str, str]] = []
    fetch_calls: list[tuple[str, bool]] = []
    injected_delays: list[float] = []

    class FakeManager:
        def add_grammar(self, name, url):
            add_calls.append((name, url))

        def fetch_grammar(self, name, *, strict_pull=False):
            fetch_calls.append((name, strict_pull))
            return remaining.pop(0)

    fetched = fetch_mod.fetch_grammars(
        FakeManager(), ["rust"], sleep=injected_delays.append
    )

    captured = capsys.readouterr()
    assert fetched == expected_fetched
    assert add_calls == [("rust", fetch_mod.REPOSITORIES["rust"])]
    assert fetch_calls == [("rust", True)] * expected_calls
    assert injected_delays == expected_delays
    assert recorded_sleeps == []
    if expected_fetched:
        assert "Failed to fetch grammar 'rust'" not in captured.err
        if expected_calls == 1:
            assert not captured.err
    else:
        assert "Failed to fetch grammar 'rust'" in captured.err


def test_recovered_fetch_clears_saved_error(tmp_path, monkeypatch, recorded_sleeps):
    fetch_mod = _import_fetch_grammars(monkeypatch)
    grammars, build = tmp_path / "grammars", tmp_path / "build"
    actual = manager.TreeSitterGrammarManager(grammars, build)
    monkeypatch.setattr(
        manager._build_tools.ToolSelection, "require", lambda _, name: name
    )

    def clone(args, **kwargs):
        assert args[:2] == ["git", "clone"]
        checkout = Path(args[-1])
        checkout.mkdir()
        if not recorded_sleeps:
            return subprocess.CompletedProcess(args, 1, stderr="interrupted")
        (checkout / "grammar.js").write_text("module.exports = {};")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", clone)
    assert fetch_mod.fetch_grammars(actual, ["rust"]) == ["rust"]
    assert recorded_sleeps == [1.0]
    restored = manager.TreeSitterGrammarManager(grammars, build)
    for instance in (actual, restored):
        info = instance.get_grammar_info("rust")
        assert info.status == manager.GrammarStatus.NOT_BUILT
        assert info.error is None


def test_fetch_grammars_custom_backoff_and_validation(monkeypatch, recorded_sleeps):
    fetch_mod = _import_fetch_grammars(monkeypatch)
    injected_delays: list[float] = []
    calls: list[str] = []

    class AlwaysFailManager:
        def add_grammar(self, name, url):
            calls.append(f"add:{name}")

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            calls.append(f"fetch:{name}")
            return False

    assert (
        fetch_mod.fetch_grammars(
            AlwaysFailManager(),
            ["python"],
            backoff_delays=(0.25, 0.5),
            sleep=injected_delays.append,
        )
        == []
    )
    assert calls == ["add:python", "fetch:python", "fetch:python", "fetch:python"]
    assert injected_delays == [0.25, 0.5]
    assert recorded_sleeps == []

    for kwargs in (
        {"max_attempts": 0},
        {"max_attempts": 4},
        {"max_attempts": False},
        {"max_attempts": 2, "backoff_delays": ()},
        {"backoff_delays": (-0.1,)},
        {"backoff_delays": (float("inf"),)},
        {"backoff_delays": (True,)},
    ):
        calls.clear()
        with pytest.raises(ValueError):
            fetch_mod.fetch_grammars(
                AlwaysFailManager(), ["python"], sleep=injected_delays.append, **kwargs
            )
        assert calls == []


@pytest.mark.parametrize(
    ("behavior", "expected_exc"),
    [
        ("raise", RuntimeError),
        ("none", TypeError),
        ("int_zero", TypeError),
    ],
)
def test_fetch_grammars_no_retry_on_programming_errors(
    behavior, expected_exc, monkeypatch, recorded_sleeps
):
    fetch_mod = _import_fetch_grammars(monkeypatch)
    add_calls: list[str] = []
    fetch_calls: list[str] = []
    injected_delays: list[float] = []

    class BrokenManager:
        def add_grammar(self, name, url):
            add_calls.append(name)

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            fetch_calls.append(name)
            if behavior == "raise":
                raise RuntimeError("bug in manager")
            if behavior == "none":
                return None
            return 0

    with pytest.raises(expected_exc):
        fetch_mod.fetch_grammars(
            BrokenManager(), ["rust"], sleep=injected_delays.append
        )

    assert add_calls == ["rust"]
    assert fetch_calls == ["rust"]
    assert injected_delays == []
    assert recorded_sleeps == []


def test_fetch_grammars_partial_batch_preserves_order(monkeypatch, recorded_sleeps):
    fetch_mod = _import_fetch_grammars(monkeypatch)
    outcomes = {
        "python": [True],
        "javascript": [False, False, False],
        "rust": [False, True],
    }
    add_calls: list[str] = []
    fetch_calls: list[str] = []
    injected_delays: list[float] = []

    class PartialManager:
        def add_grammar(self, name, url):
            add_calls.append(name)

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            fetch_calls.append(name)
            return outcomes[name].pop(0)

    fetched = fetch_mod.fetch_grammars(
        PartialManager(),
        ["python", "bogus", "javascript", "rust"],
        sleep=injected_delays.append,
    )

    assert fetched == ["python", "rust"]
    assert add_calls == ["python", "javascript", "rust"]
    assert fetch_calls == [
        "python",
        "javascript",
        "javascript",
        "javascript",
        "rust",
        "rust",
    ]
    assert injected_delays == [1.0, 2.0, 1.0]
    assert recorded_sleeps == []


@pytest.mark.parametrize("script", ["fetch_grammars", "build_lib"])
@pytest.mark.parametrize(
    (
        "languages",
        "outcomes",
        "expected_code",
        "expected_add",
        "expected_fetch",
        "expected_built",
        "expected_delays",
        "expected_err",
    ),
    [
        (
            ["python", "rust"],
            {"python": [True], "rust": [False, True]},
            0,
            ["python", "rust"],
            ["python", "rust", "rust"],
            ["python", "rust"],
            [1.0],
            None,
        ),
        (
            ["python", "rust"],
            {"python": [True], "rust": [False, False, True]},
            0,
            ["python", "rust"],
            ["python", "rust", "rust", "rust"],
            ["python", "rust"],
            [1.0, 2.0],
            None,
        ),
        (
            ["python", "javascript", "rust"],
            {
                "python": [True],
                "javascript": [False, False, False],
                "rust": [False, True],
            },
            1,
            ["python", "javascript", "rust"],
            ["python", "javascript", "javascript", "javascript", "rust", "rust"],
            ["python", "rust"],
            [1.0, 2.0, 1.0],
            "Failed to fetch grammar 'javascript'",
        ),
        (
            ["python", "bogus", "rust"],
            {"python": [True], "rust": [False, True]},
            1,
            ["python", "rust"],
            ["python", "rust", "rust"],
            ["python", "rust"],
            [1.0],
            "Unknown grammar language: 'bogus'",
        ),
    ],
)
def test_grammar_scripts_recovery_and_partial_batch(
    script,
    languages,
    outcomes,
    expected_code,
    expected_add,
    expected_fetch,
    expected_built,
    expected_delays,
    expected_err,
    tmp_path,
    monkeypatch,
    capsys,
    recorded_sleeps,
):
    suffix = native_library_suffix()
    remaining = {lang: list(seq) for lang, seq in outcomes.items()}
    add_calls: list[str] = []
    fetch_calls: list[str] = []
    build_calls: list[str] = []

    class FakeManager:
        def __init__(self, grammars_dir, build_dir):
            self.grammars_dir = grammars_dir
            self.build_dir = build_dir

        def add_grammar(self, name, url):
            add_calls.append(name)

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            fetch_calls.append(name)
            return remaining[name].pop(0)

        def build_grammar(self, name):
            build_calls.append(name)
            (self.build_dir / f"{name}{suffix}").write_bytes(b"library")
            return True

    monkeypatch.setattr(manager, "TreeSitterGrammarManager", FakeManager)
    monkeypatch.setenv("CHUNKER_WHEEL_LANGS", ",".join(languages))
    monkeypatch.setenv("CHUNKER_GRAMMAR_BUILD_DIR", str(tmp_path))
    monkeypatch.syspath_prepend(str(SCRIPTS))

    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(SCRIPTS / f"{script}.py"), run_name="__main__")

    captured = capsys.readouterr()
    summary = "Fetched grammars:" if script == "fetch_grammars" else "Built grammars:"
    assert exc.value.code == expected_code
    assert add_calls == expected_add
    assert fetch_calls == expected_fetch
    assert recorded_sleeps == expected_delays
    if script == "build_lib":
        assert build_calls == expected_built
    else:
        assert build_calls == []

    if expected_code == 0:
        assert summary in captured.out
        assert "Failed to fetch grammar" not in captured.err
    else:
        assert summary not in captured.out
        assert expected_err in captured.err
        assert "Failed to fetch grammar 'rust'" not in captured.err
