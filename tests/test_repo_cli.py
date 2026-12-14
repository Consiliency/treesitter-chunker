"""CLI coverage for repository processing and incremental checkpoints."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from git import Actor, Repo
from typer.testing import CliRunner

from chunker.exceptions import ParsingError
from chunker.interfaces.repo import RepoChunkResult
from chunker.repo.chunker_adapter import Chunker
from chunker.repo.processor import GitAwareRepoProcessor
from cli import repo_command
from cli.main import app

runner = CliRunner()


def _commit(repo: Repo, files: dict[str, str]) -> str:
    root = Path(repo.working_tree_dir)
    for name, content in files.items():
        (root / name).write_text(content, encoding="utf-8", newline="\n")
    repo.index.add(list(files))
    author = Actor("Test", "test@example.com")
    return repo.index.commit("Update files", author=author, committer=author).hexsha


@pytest.fixture
def repository(tmp_path: Path):
    with Repo.init(tmp_path / "repo", mkdir=True) as repo:
        _commit(repo, {"base.py": "def base():\n    return 1\n"})
        yield repo


def _process(repo: Repo, *args: str):
    return runner.invoke(
        app,
        [
            "repo",
            "process",
            repo.working_tree_dir,
            "--no-progress",
            "--max-workers",
            "1",
            *args,
        ],
    )


def test_repo_process_writes_chunks_as_json(repository: Repo, tmp_path: Path):
    output = tmp_path / "result.json"
    run = _process(repository, "--no-incremental", "--output", str(output))

    assert run.exit_code == 0, run.exception
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["repo_path"] == str(Path(repository.working_tree_dir).resolve())
    assert result["total_files"] == result["total_chunks"] == 1
    assert result["errors"] == []
    (file_result,) = result["files"]
    assert file_result["path"] == "base.py"
    (chunk,) = file_result["chunks"]
    assert chunk["type"] == "function_definition"
    assert chunk["name"] == "base"
    assert (chunk["start_line"], chunk["end_line"]) == (1, 2)
    assert chunk["size"] == len("def base():\n    return 1")
    assert chunk["metadata"]["file_path"] == "base.py"


def test_repo_process_writes_partial_results_and_retries(
    repository: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    initial = _process(repository)
    assert initial.exit_code == 0, initial.exception
    state = Path(repository.working_tree_dir) / ".chunker_state.json"
    initial_state = state.read_text(encoding="utf-8")
    head = _commit(
        repository,
        {
            "ok.py": "def ok():\n    return 1\n",
            "retry.py": "def retry():\n    return 2\n",
        },
    )
    output = tmp_path / "result.json"
    real_chunk = Chunker.chunk
    error = ParsingError("python", "transient test failure")

    def fail_one(cls, content: str, language: str, identity_path: str = ""):
        if identity_path == "retry.py":
            raise error
        return real_chunk(content, language, identity_path)

    with monkeypatch.context() as patch:
        patch.setattr(Chunker, "chunk", classmethod(fail_one))
        failed = _process(repository, "--output", str(output))

    assert failed.exit_code == 1
    partial = json.loads(output.read_text(encoding="utf-8"))
    assert partial["total_files"] == 2
    assert partial["total_chunks"] == 1
    assert partial["errors"] == [
        {"file": "retry.py", "error": str(error), "type": "ParsingError"}
    ]
    assert any(file["path"] == "ok.py" and file["chunks"] for file in partial["files"])
    assert state.read_text(encoding="utf-8") == initial_state

    recovered = _process(repository, "--output", str(output))
    assert recovered.exit_code == 0, recovered.exception
    result = json.loads(output.read_text(encoding="utf-8"))
    assert result["errors"] == []
    assert {file["path"] for file in result["files"]} == {"ok.py", "retry.py"}
    assert json.loads(state.read_text(encoding="utf-8"))["last_commit"] == head


def test_repo_process_keeps_checkpoint_when_json_serialization_fails(
    repository: Repo, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    initial = _process(repository)
    assert initial.exit_code == 0, initial.exception
    state = Path(repository.working_tree_dir) / ".chunker_state.json"
    initial_state = state.read_text(encoding="utf-8")
    _commit(repository, {"empty.py": ""})

    def fail_serialization(*args, **kwargs):
        raise TypeError("test serialization failure")

    monkeypatch.setattr(repo_command, "json", SimpleNamespace(dump=fail_serialization))
    failed = _process(repository, "--output", str(tmp_path / "result.json"))

    assert failed.exit_code == 1
    assert state.read_text(encoding="utf-8") == initial_state
    assert "test serialization failure" in failed.output


def test_repo_process_names_javascript_methods_from_route(
    repository: Repo, tmp_path: Path
):
    _commit(
        repository,
        {
            "account.js": (
                "class Account {\n"
                "  #debit(amount) { return amount; }\n"
                "  credit(amount) { return amount; }\n"
                "}\n"
            ),
        },
    )
    output = tmp_path / "result.json"
    run = _process(
        repository,
        "--no-incremental",
        "--file-pattern",
        "*.js",
        "--output",
        str(output),
    )

    assert run.exit_code == 0, run.exception
    (file_result,) = json.loads(output.read_text(encoding="utf-8"))["files"]
    assert [(chunk["type"], chunk["name"]) for chunk in file_result["chunks"]] == [
        ("class_declaration", "Account"),
        ("method_definition", "#debit"),
        ("method_definition", "credit"),
    ]


def test_on_result_cannot_clear_errors_to_advance_checkpoint(
    repository: Repo, monkeypatch: pytest.MonkeyPatch
):
    processor = GitAwareRepoProcessor(max_workers=1, show_progress=False)
    processor.process_repository(repository.working_tree_dir)
    state = Path(repository.working_tree_dir) / ".chunker_state.json"
    initial_state = state.read_text(encoding="utf-8")
    _commit(repository, {"retry.py": "def retry():\n    return 2\n"})

    def fail(cls, content: str, language: str, identity_path: str = ""):
        raise ParsingError("python", "transient test failure")

    def drain(result: RepoChunkResult) -> None:
        result.errors.clear()

    monkeypatch.setattr(Chunker, "chunk", classmethod(fail))
    result = processor.process_repository(repository.working_tree_dir, on_result=drain)

    assert result.errors == []
    assert state.read_text(encoding="utf-8") == initial_state


def test_repo_process_unwritable_output_keeps_checkpoint(
    repository: Repo, tmp_path: Path
):
    initial = _process(repository)
    assert initial.exit_code == 0, initial.exception
    state = Path(repository.working_tree_dir) / ".chunker_state.json"
    initial_state = state.read_text(encoding="utf-8")
    _commit(repository, {"more.py": "def more():\n    return 3\n"})
    output = tmp_path / "output-is-a-directory"
    output.mkdir()

    failed = _process(repository, "--output", str(output))

    assert failed.exit_code == 1
    assert state.read_text(encoding="utf-8") == initial_state
