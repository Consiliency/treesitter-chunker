import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from cli.main import app


runner = CliRunner()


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
    assert json.loads(cold.stdout)["schema_version"] == "3.0"
    assert cold.stdout == warm.stdout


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
