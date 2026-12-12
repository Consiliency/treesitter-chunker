"""Exit status contracts for the source grammar scripts."""

import runpy
import shutil
import subprocess
from pathlib import Path

import pytest

from chunker.grammar import manager
from chunker.grammar_management._local_grammar import native_library_suffix

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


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

        def fetch_grammar(self, name, *, strict_pull=False):
            assert strict_pull is True
            return name != language or failure != "fetch"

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
def test_failed_pull_of_existing_checkout_fails(script, tmp_path, monkeypatch, capsys):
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
    assert "Failed to fetch grammar 'rust'" in captured.err
    assert "Fetched grammars:" not in captured.out
    assert "Built grammars:" not in captured.out
    assert built == []
    assert (checkout / "grammar.js").read_text() == "module.exports = {};\n"
