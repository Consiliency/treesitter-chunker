"""Exit status and retry contracts for the source grammar scripts."""

import importlib
import runpy
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from chunker.grammar import manager
from chunker.grammar_management._local_grammar import native_library_suffix

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Record retry delays instead of waiting."""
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
    script, failure, language, diagnostic, tmp_path, monkeypatch, capsys
):
    suffix = native_library_suffix()
    if failure == "stale artifact":
        (tmp_path / f"{language}{suffix}").write_bytes(b"cached library")

    class FakeManager:
        def __init__(self, grammars_dir, build_dir):
            self.grammars_dir = grammars_dir
            self.build_dir = build_dir

        def add_grammar(self, name, url):
            assert name in {"python", "rust"}

        def fetch_grammar(self, name, *, strict_pull=False, allow_existing=True):
            assert strict_pull is True
            return name != language or failure != "fetch"

        def get_grammar_info(self, name):
            return SimpleNamespace(error="Git clone failed: connection reset")

        def build_grammar(self, name):
            assert name != language or failure != "fetch"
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
    script, tmp_path, monkeypatch, capsys, sleeps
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
    built = []

    class TempManager(manager.TreeSitterGrammarManager):
        def __init__(self, grammars_dir, build_dir):
            super().__init__(grammars_dir=tmp_path / "grammars", build_dir=build_dir)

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
    assert "Failed to fetch grammar 'rust' (attempts: 3)" in captured.err
    assert sleeps == [1.0, 2.0]
    assert "Fetched grammars:" not in captured.out
    assert "Built grammars:" not in captured.out
    assert built == []
    assert (checkout / "grammar.js").read_text() == "module.exports = {};\n"


@pytest.mark.parametrize("script", ["fetch_grammars", "build_lib"])
@pytest.mark.parametrize(
    ("errors", "delays", "exit_code"),
    [
        (["Git clone failed: connection reset"], [1.0], 0),
        (["Git clone failed: timeout", "Git pull failed: timeout"], [1.0, 2.0], 0),
        (["Git clone failed: connection reset"] * 3, [1.0, 2.0], 1),
        (["Git clone failed: remote: Repository not found."], [], 1),
        (["Git clone failed: fatal: No space left on device"], [], 1),
        (["Executable not found: git"], [], 1),
        (["Cannot publish grammar clone: Directory not empty"], [], 1),
    ],
)
def test_only_transient_fetch_failures_are_retried(
    script, errors, delays, exit_code, tmp_path, monkeypatch, capsys, sleeps
):
    pending = list(errors)
    attempts = []

    class FakeManager:
        def __init__(self, grammars_dir, build_dir):
            self.grammars_dir = grammars_dir
            self.build_dir = build_dir
            self.error = None

        def add_grammar(self, name, url):
            pass

        def fetch_grammar(self, name, *, strict_pull=False, allow_existing=True):
            attempts.append(name)
            self.error = pending.pop(0) if pending else None
            return self.error is None

        def get_grammar_info(self, name):
            return SimpleNamespace(error=self.error)

        def build_grammar(self, name):
            (self.build_dir / f"{name}{native_library_suffix()}").write_bytes(b"lib")
            return True

    monkeypatch.setattr(manager, "TreeSitterGrammarManager", FakeManager)
    monkeypatch.setenv("CHUNKER_WHEEL_LANGS", "rust")
    monkeypatch.setenv("CHUNKER_GRAMMAR_BUILD_DIR", str(tmp_path))
    monkeypatch.syspath_prepend(str(SCRIPTS))

    with pytest.raises(SystemExit) as exc:
        runpy.run_path(str(SCRIPTS / f"{script}.py"), run_name="__main__")

    assert exc.value.code == exit_code
    assert sleeps == delays
    assert attempts == ["rust"] * (len(delays) + 1)
    failed = f"Failed to fetch grammar 'rust' (attempts: {len(attempts)})"
    assert (failed in capsys.readouterr().err) is (exit_code == 1)


def test_injected_backoff_never_exceeds_three_attempts(monkeypatch, sleeps):
    attempts, waits = [], []

    def fail(name, *, strict_pull, allow_existing):
        attempts.append(name)
        return False

    fake = SimpleNamespace(
        add_grammar=lambda name, url: None,
        fetch_grammar=fail,
        get_grammar_info=lambda name: SimpleNamespace(error="Git pull failed: reset"),
    )
    fetch = _import_fetch_grammars(monkeypatch).fetch_grammars
    assert fetch(fake, ["rust"], backoff_delays=(0.5,) * 5, sleep=waits.append) == []
    assert attempts == ["rust"] * 3
    assert waits == [0.5, 0.5]
    assert sleeps == []


def _manager_with_fake_git(tmp_path, monkeypatch, clone):
    monkeypatch.setattr(
        manager._build_tools.ToolSelection, "require", lambda _, name: name
    )

    def run(args, **kwargs):
        assert args[:2] == ["git", "clone"]
        code = clone(Path(args[-1]))
        return subprocess.CompletedProcess(args, code, stderr="checkout failed")

    monkeypatch.setattr(subprocess, "run", run)
    return manager.TreeSitterGrammarManager(tmp_path / "grammars", tmp_path / "build")


def test_retry_discards_partial_clone_and_clears_error(tmp_path, monkeypatch, sleeps):
    def clone(target):
        (target / ".git").mkdir(parents=True)
        if not sleeps:
            return 128
        (target / "grammar.js").write_text("module.exports = {};")
        return 0

    actual = _manager_with_fake_git(tmp_path, monkeypatch, clone)
    fetch = _import_fetch_grammars(monkeypatch).fetch_grammars
    assert fetch(actual, ["rust"]) == ["rust"]
    assert sleeps == [1.0]
    grammars = tmp_path / "grammars"
    assert {p.name for p in grammars.iterdir()} == {"grammars.json", "tree-sitter-rust"}
    assert (grammars / "tree-sitter-rust" / "grammar.js").is_file()
    restored = manager.TreeSitterGrammarManager(grammars, tmp_path / "build")
    info = restored.get_grammar_info("rust")
    assert info.status == manager.GrammarStatus.NOT_BUILT
    assert info.error is None


@pytest.mark.parametrize("git_status", [0, 128])
def test_failed_clone_keeps_competing_checkout(git_status, tmp_path, monkeypatch):
    destination = tmp_path / "grammars" / "tree-sitter-rust"

    def clone(target):
        # Another caller creates the destination before this Git returns.
        destination.mkdir()
        (destination / "grammar.js").write_text("other caller")
        if target == destination:
            return 128  # Git refuses a destination with content.
        target.mkdir()
        (target / "grammar.js").write_text("this caller")
        return git_status

    actual = _manager_with_fake_git(tmp_path, monkeypatch, clone)
    actual.add_grammar("rust", "https://github.com/tree-sitter/tree-sitter-rust")
    fetched = actual.fetch_grammar("rust", strict_pull=True)
    assert destination.is_dir(), "the other caller's checkout was deleted"
    assert (destination / "grammar.js").read_text() == "other caller"
    assert fetched is False
    assert {p.name for p in destination.parent.iterdir()} == {
        "grammars.json",
        "tree-sitter-rust",
    }


def test_retry_leaves_a_checkout_created_during_backoff(tmp_path, monkeypatch):
    destination = tmp_path / "grammars" / "tree-sitter-rust"

    def other_process(delay):
        destination.mkdir()
        (destination / "grammar.js").write_text("other caller")

    # Any Git command except clone fails the fake's assertion.
    actual = _manager_with_fake_git(tmp_path, monkeypatch, lambda target: 128)
    fetch = _import_fetch_grammars(monkeypatch).fetch_grammars
    assert fetch(actual, ["rust"], sleep=other_process) == []
    assert (destination / "grammar.js").read_text() == "other caller"


def test_staging_cleanup_failure_is_reported(tmp_path, monkeypatch, caplog):
    staging = tmp_path / "grammars" / "staging"

    def clone(target):
        target.mkdir(parents=True)
        return 0

    actual = _manager_with_fake_git(tmp_path, monkeypatch, clone)
    actual.add_grammar("rust", "https://github.com/tree-sitter/tree-sitter-rust")
    monkeypatch.setattr(
        manager.tempfile,
        "TemporaryDirectory",
        lambda **kwargs: SimpleNamespace(name=str(staging), cleanup=lambda: None),
    )
    assert actual.fetch_grammar("rust") is True
    assert f"Could not remove staging directory {staging}" in caplog.text
