import json
from functools import partial
from pathlib import Path

import pytest
from typer.testing import CliRunner

from chunker.boundary import adapter
from cli.main import app


runner = CliRunner()


@pytest.mark.parametrize("cache_name", [".", "cache"], ids=["source-root", "marker"])
def test_boundary_cli_rejects_invalid_incremental_cache_placement(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cache_name: str
):
    root = tmp_path / "src"
    root.mkdir()
    source = root / "app.py"
    source.write_text("def ok():\n    return 1\n", encoding="utf-8")
    cache_dir = root / cache_name
    output = tmp_path / "boundary.json"
    if cache_name == ".":
        detail = ": it must differ from the source root."
    else:
        # Marker modes use the shared validator but aren't exposed as CLI options.
        monkeypatch.setattr(
            adapter,
            "_incremental_cache_exclusion",
            partial(adapter._incremental_cache_exclusion, module_imports="facts_only"),
        )
        detail = (
            " for module_imports='facts_only'. Choose a cache directory outside "
            "the source root or under a dot-directory within it."
        )

    result = runner.invoke(
        app,
        [
            "boundary",
            str(root),
            "--incremental",
            "--cache-dir",
            str(cache_dir),
            "--output",
            str(output),
        ],
        catch_exceptions=False,
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == f"Invalid incremental cache directory {cache_dir}{detail}\n"
    assert not output.exists()
    assert list(root.iterdir()) == [source]


def test_boundary_cli_escapes_cache_path_controls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from chunker.exceptions import IncrementalCachePlacementError

    # Exercise characters that cannot all be used in filenames on every OS.
    def reject_cache(root: Path, cache_root: Path) -> None:
        raise IncrementalCachePlacementError(
            "Invalid cache C:\\new\\café\r\n\x0b\x1b[31m\x7f\x85\u2028\u2029"
        )

    monkeypatch.setattr(adapter, "_incremental_cache_exclusion", reject_cache)
    result = runner.invoke(
        app,
        ["boundary", str(tmp_path), "--incremental", "--summary"],
        catch_exceptions=False,
    )

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr == (
        r"Invalid cache C:\new\café\r\n\x0b\x1b[31m\x7f\x85\u2028\u2029" + "\n"
    )
    assert len(result.stderr.splitlines()) == 1


def test_boundary_cli_propagates_unrelated_incremental_value_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    error = ValueError("unrelated cache failure")

    def fail_to_load_cache(_cache_dir: Path) -> None:
        raise error

    monkeypatch.setattr(adapter, "load_cache_index", fail_to_load_cache)
    result = runner.invoke(
        app,
        [
            "boundary",
            str(tmp_path),
            "--incremental",
            "--cache-dir",
            str(tmp_path / ".cache"),
        ],
    )

    assert result.exit_code != 0
    assert result.exception is error
    assert result.stdout == result.stderr == ""


def test_boundary_cli_incremental_stdout_is_parseable_and_stable(tmp_path: Path):
    cache_dir = tmp_path / ".boundary-cache"
    (tmp_path / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    cold = runner.invoke(
        app,
        [
            "boundary",
            str(tmp_path),
            "--lang",
            "python",
            "--incremental",
            "--cache-dir",
            str(cache_dir),
        ],
    )
    warm = runner.invoke(
        app,
        [
            "boundary",
            str(tmp_path),
            "--lang",
            "python",
            "--incremental",
            "--cache-dir",
            str(cache_dir),
        ],
    )

    assert cold.exit_code == 0
    assert warm.exit_code == 0
    assert cold.stderr == warm.stderr == ""
    assert json.loads(cold.stdout)["schema_version"] == "3.0"
    assert cold.stdout == warm.stdout
    assert (cache_dir / "index.json").is_file()


@pytest.mark.parametrize("cache_name", ["cache", ".boundary-cache"])
def test_boundary_cli_auto_language_excludes_only_the_configured_cache(
    tmp_path: Path, cache_name: str
):
    nested = tmp_path / "nested"
    nested.mkdir()
    cache_dir = nested / ".." / "nested" / cache_name
    (tmp_path / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")
    sibling = tmp_path / cache_name
    sibling.mkdir()
    (sibling / "helper.py").write_text("def helper():\n    pass\n", encoding="utf-8")

    args = ["boundary", str(tmp_path), "--incremental", "--cache-dir", str(cache_dir)]
    runs = [runner.invoke(app, args) for _ in range(3)]

    for result in runs:
        assert result.exit_code == 0, result.exception
        assert {file["path"] for file in json.loads(result.stdout)["files"]} == {
            "app.py",
            f"{cache_name}/helper.py",
        }
    assert runs[0].stdout == runs[1].stdout == runs[2].stdout
    assert (cache_dir / "index.json").is_file()


def test_boundary_cli_incremental_output_file_quiet_and_cache_dir(tmp_path: Path):
    cache_dir = tmp_path / "cache"
    output = tmp_path / "boundary.json"
    (tmp_path / "app.py").write_text("def ok():\n    return 1\n", encoding="utf-8")

    result = runner.invoke(
        app,
        [
            "boundary",
            str(tmp_path),
            "--lang",
            "python",
            "--incremental",
            "--cache-dir",
            str(cache_dir),
            "--force-rebuild",
            "--output",
            str(output),
            "--quiet",
        ],
    )

    assert result.exit_code == 0
    assert result.stdout == ""
    assert output.exists()
    assert (cache_dir / "index.json").exists()
