"""Contract tests for the exported Click grammar commands."""

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from io import BytesIO
from pathlib import Path

import pytest
import yaml
from click.testing import CliRunner
from chunker import get_parser
from chunker.grammar_management import ComprehensiveGrammarCLI, grammar_cli
from chunker.grammar_management.core import load_compiled_grammar


FIXTURE = Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
BAML_FIXTURE = (
    Path(__file__).parent.parent
    / "packages/baml-grammar/tests/fixtures/declarations.baml"
)


@pytest.mark.parametrize("library_name", ["libpython.so", "tree_sitter_python.so"])
def test_click_lists_local_grammar_and_reports_missing_language(
    tmp_path: Path, monkeypatch, library_name: str
) -> None:
    tree = get_parser("python").parse(FIXTURE.read_bytes())
    assert tree.root_node.type == "module"
    assert not tree.root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    package_dir = cache_dir / "grammars" / "package"
    user_dir.mkdir(parents=True)
    package_dir.mkdir(parents=True)
    user_library = user_dir / library_name
    shutil.copyfile(native_spec.origin, user_library)
    shutil.copyfile(native_spec.origin, package_dir / library_name)

    runner = CliRunner()
    command = ["--cache-dir", str(cache_dir)]
    listed = runner.invoke(grammar_cli, [*command, "list"])
    assert listed.exit_code == 0
    assert "Total grammars: 1" in listed.output
    assert "User-installed grammars" in listed.output
    assert "python" in listed.output

    info = runner.invoke(grammar_cli, [*command, "info", "python"])
    assert info.exit_code == 0
    assert f"Path: {user_library}" in info.output
    assert "Status: ❌ Unhealthy" in info.output

    missing = runner.invoke(grammar_cli, [*command, "test", "missing", str(FIXTURE)])
    assert missing.exit_code == 1
    assert "Grammar for 'missing' not found" in missing.output


def test_click_build_without_local_source_preserves_compiled_grammar(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error
    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    user_dir.mkdir(parents=True)
    compiled = user_dir / "libpython.so"
    shutil.copyfile(native_spec.origin, compiled)
    original = compiled.read_bytes()

    no_tools = tmp_path / "no-tools"
    no_tools.mkdir()
    monkeypatch.setenv("PATH", str(no_tools))
    result = CliRunner().invoke(
        grammar_cli, ["--cache-dir", str(cache_dir), "build", "python"]
    )

    assert result.exit_code == 1, result.output
    assert "No source found for 'python' grammar" in result.output
    assert "Try fetching first" in result.output
    assert compiled.read_bytes() == original
    assert not parser.parse(source).root_node.has_error
    assert not home.exists()


def test_click_remove_only_deletes_user_installed_grammar(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    package_dir = cache_dir / "grammars" / "package"
    build_dir = cache_dir / "grammars" / "build"
    user_source = user_dir / "python"
    user_source.mkdir(parents=True)
    package_dir.mkdir(parents=True)
    build_dir.mkdir(parents=True)
    (user_source / "service.py").write_bytes(source)
    user_library = user_dir / "libpython.so"
    package_library = package_dir / "libpython.so"
    compiled_library = build_dir / "tree_sitter_python.so"
    for candidate in (user_library, package_library, compiled_library):
        shutil.copyfile(native_spec.origin, candidate)

    runner = CliRunner()
    command = ["--cache-dir", str(cache_dir), "remove", "python"]
    cancelled = runner.invoke(grammar_cli, command, input="n\n")
    assert cancelled.exit_code == 0, cancelled.output
    assert "Removal cancelled" in cancelled.output
    assert user_source.exists() and user_library.exists() and compiled_library.exists()

    removed = runner.invoke(grammar_cli, [*command, "--no-confirm"])
    assert removed.exit_code == 0, removed.output
    assert "Successfully removed 3 grammar components" in removed.output
    assert not user_source.exists()
    assert not user_library.exists()
    assert not compiled_library.exists()
    assert package_library.exists()
    assert not get_parser("python").parse(source).root_node.has_error
    assert not home.exists()


@pytest.mark.parametrize("clean_cache", [False, True])
def test_programmatic_cli_removal_honors_build_cache_flag(
    tmp_path: Path, monkeypatch, clean_cache: bool
) -> None:
    source = FIXTURE.read_bytes()
    tree = get_parser("python").parse(source)
    assert tree.root_node.type == "module"
    assert tree.root_node.child_count > 0
    assert not tree.root_node.has_error
    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    user_source = cli.user_grammars_dir / "python"
    user_source.mkdir()
    (user_source / "service.py").write_bytes(source)
    installed = cli.user_grammars_dir / "libpython.so"
    cached = cli.build_dir / "tree_sitter_python.so"
    packaged = cli.package_grammars_dir / "libpython.so"
    for candidate in (installed, cached, packaged):
        shutil.copyfile(native_spec.origin, candidate)
    cached_bytes = cached.read_bytes()
    packaged_bytes = packaged.read_bytes()

    assert cli.remove_grammar("python", confirm=False, clean_cache=clean_cache) == 0
    assert not user_source.exists()
    assert not installed.exists()
    assert packaged.read_bytes() == packaged_bytes
    if clean_cache:
        assert not cached.exists()
    else:
        assert cached.read_bytes() == cached_bytes
    assert not get_parser("python").parse(source).root_node.has_error
    assert not home.exists()


def test_click_remove_rejects_path_outside_user_grammars(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    outside_user_dir = cache_dir / "grammars" / "escape"
    outside_user_dir.mkdir(parents=True)
    outside_fixture = outside_user_dir / "service.py"
    outside_fixture.write_bytes(source)

    result = CliRunner().invoke(
        grammar_cli,
        ["--cache-dir", str(cache_dir), "remove", "../escape", "--no-confirm"],
    )

    assert result.exit_code == 1, result.output
    assert "Invalid grammar language" in result.output
    assert outside_fixture.read_bytes() == source
    assert (
        not get_parser("python").parse(outside_fixture.read_bytes()).root_node.has_error
    )
    assert not home.exists()


def test_click_list_all_reveals_shadowed_priority_candidate(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_library = cache_dir / "grammars" / "user" / "libpython.so"
    package_library = cache_dir / "grammars" / "package" / "libpython.so"
    user_library.parent.mkdir(parents=True)
    package_library.parent.mkdir(parents=True)
    shutil.copyfile(native_spec.origin, user_library)
    shutil.copyfile(native_spec.origin, package_library)

    command = ["--cache-dir", str(cache_dir), "--verbose", "list"]
    runner = CliRunner()
    selected = runner.invoke(grammar_cli, command)
    assert selected.exit_code == 0, selected.output
    assert "Total grammars: 1" in selected.output
    assert str(user_library) in selected.output
    assert str(package_library) not in selected.output

    all_candidates = runner.invoke(grammar_cli, [*command, "--all"])
    assert all_candidates.exit_code == 0, all_candidates.output
    assert "Total grammars: 2" in all_candidates.output
    assert "User-installed grammars" in all_candidates.output
    assert "Package-bundled grammars" in all_candidates.output
    assert str(user_library) in all_candidates.output
    assert str(package_library) in all_candidates.output

    fallback = ComprehensiveGrammarCLI(cache_dir=cache_dir)
    fallback.grammar_manager = None
    assert fallback.list_grammars(show_all=True, output_format="json") == 0
    fallback_candidates = json.loads(capsys.readouterr().out)
    assert set(fallback_candidates) == {str(user_library), str(package_library)}
    assert fallback.list_grammars(show_all=True) == 0
    fallback_table = capsys.readouterr().out
    assert "Total grammars: 2" in fallback_table
    assert "User-installed grammars" in fallback_table
    assert "Package-bundled grammars" in fallback_table
    assert not home.exists()


def test_exported_grammar_list_json_filters_local_grammars(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    python_source = FIXTURE.read_bytes()
    javascript_source = (
        Path(__file__).parent / "fixtures/boundary_ir/repos/javascript/service.js"
    ).read_bytes()
    assert not get_parser("python").parse(python_source).root_node.has_error
    assert not get_parser("javascript").parse(javascript_source).root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    user_dir.mkdir(parents=True)
    for language in ("python", "javascript"):
        shutil.copyfile(native_spec.origin, user_dir / f"lib{language}.so")

    cli = ComprehensiveGrammarCLI(cache_dir=cache_dir)
    assert cli.list_grammars(language_filter="PY", output_format="json") == 0
    listed = json.loads(capsys.readouterr().out)
    assert list(listed) == ["python"]
    assert listed["python"]["path"] == str(user_dir / "libpython.so")

    assert cli.list_grammars(language_filter="missing", output_format="json") == 1
    assert "No grammars found matching 'missing'" in capsys.readouterr().out
    assert not home.exists()


@pytest.mark.parametrize("output_format", ["json", "yaml"])
def test_click_export_contains_discovered_local_grammar(
    tmp_path: Path, monkeypatch, output_format: str
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_library = cache_dir / "grammars" / "user" / "libpython.so"
    user_library.parent.mkdir(parents=True)
    shutil.copyfile(native_spec.origin, user_library)
    output_file = tmp_path / f"grammars.{output_format}"

    result = CliRunner().invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(cache_dir),
            "export",
            str(output_file),
            "--format",
            output_format,
        ],
    )

    assert result.exit_code == 0, result.output
    exported = (
        json.loads(output_file.read_text(encoding="utf-8"))
        if output_format == "json"
        else yaml.safe_load(output_file.read_text(encoding="utf-8"))
    )
    assert exported["version"] == "1.0"
    assert list(exported["grammars"]) == ["python"]
    assert exported["grammars"]["python"]["path"] == str(user_library)
    assert exported["grammars"]["python"]["exists"] is True
    assert not get_parser("python").parse(source).root_node.has_error
    assert not home.exists()


def test_click_export_empty_cache_does_not_create_output(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    output_file = tmp_path / "grammars.json"

    result = CliRunner().invoke(
        grammar_cli,
        ["--cache-dir", str(tmp_path / "empty-cache"), "export", str(output_file)],
    )

    assert result.exit_code == 1, result.output
    assert "No grammars found to export" in result.output
    assert not output_file.exists()
    assert not home.exists()


def test_exported_grammar_info_json_selects_user_library(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_library = cache_dir / "grammars" / "user" / "libpython.so"
    package_library = cache_dir / "grammars" / "package" / "libpython.so"
    user_library.parent.mkdir(parents=True)
    package_library.parent.mkdir(parents=True)
    shutil.copyfile(native_spec.origin, user_library)
    shutil.copyfile(native_spec.origin, package_library)

    result = ComprehensiveGrammarCLI(cache_dir=cache_dir).info_grammar("python", "json")
    assert result == 0
    info = json.loads(capsys.readouterr().out)
    assert info["language"] == "python"
    assert info["path"] == str(user_library)
    assert info["priority"] == "USER"
    assert info["exists"] is True
    assert info["size"] == user_library.stat().st_size
    assert isinstance(info["validation"]["is_valid"], bool)
    assert isinstance(info["validation"]["errors"], list)
    assert package_library.exists()
    assert not parser.parse(source).root_node.has_error
    assert not home.exists()


def test_click_versions_reads_tags_from_configured_github_source(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error
    isolated_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("USERPROFILE", str(isolated_home))
    requested = []
    tags = [{"name": f"v{number}"} for number in range(12, 0, -1)]

    def read_tags(url, timeout):
        requested.append((url, timeout))
        return BytesIO(json.dumps(tags).encode("utf-8"))

    monkeypatch.setattr(urllib.request, "urlopen", read_tags)
    result = CliRunner().invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(tmp_path / "grammar-cache"),
            "--verbose",
            "versions",
            "python",
        ],
    )

    assert result.exit_code == 0, result.output
    assert requested == [
        ("https://api.github.com/repos/tree-sitter/tree-sitter-python/tags", 10)
    ]
    assert (
        "Repository: https://github.com/tree-sitter/tree-sitter-python.git"
        in result.output
    )
    assert "Available Versions (Tags):" in result.output
    for number in range(12, 2, -1):
        assert f"• v{number}" in result.output
    shown = {line.strip() for line in result.output.splitlines()}
    assert "• v2" not in shown
    assert "• v1" not in shown
    assert "... and 2 more" in result.output
    assert "• main (default)" in result.output
    assert not parser.parse(source).root_node.has_error
    assert not isolated_home.exists()


def test_click_versions_reports_empty_tags_and_api_failure(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error
    isolated_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("USERPROFILE", str(isolated_home))
    requested = []

    def empty_tags(url, timeout):
        requested.append((url, timeout))
        return BytesIO(b"[]")

    monkeypatch.setattr(urllib.request, "urlopen", empty_tags)
    command = ["--cache-dir", str(tmp_path / "grammar-cache"), "versions", "python"]
    empty = CliRunner().invoke(grammar_cli, command)
    assert empty.exit_code == 0, empty.output
    assert "No tagged versions found" in empty.output
    assert "Try fetching the latest development version" in empty.output
    assert "• main (default)" in empty.output
    assert "Available Versions (Tags):" not in empty.output

    def unavailable(url, timeout):
        requested.append((url, timeout))
        raise urllib.error.HTTPError(url, 403, "rate limited", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", unavailable)
    failed = CliRunner().invoke(grammar_cli, command)
    assert failed.exit_code == 0, failed.output
    assert "Could not fetch version info from API: HTTP Error 403" in failed.output
    assert "Repository likely has these common branches" in failed.output
    assert "• main (default)" in failed.output
    assert "Available Versions (Tags):" not in failed.output
    assert requested == [
        ("https://api.github.com/repos/tree-sitter/tree-sitter-python/tags", 10),
        ("https://api.github.com/repos/tree-sitter/tree-sitter-python/tags", 10),
    ]
    assert not parser.parse(source).root_node.has_error
    assert not isolated_home.exists()


def test_click_fetch_unknown_language_suggests_source_without_running_git(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    attempted_commands = []

    def forbid_command(*args, **kwargs):
        attempted_commands.append((args, kwargs))
        raise AssertionError("unknown grammar must not run a command")

    monkeypatch.setattr(subprocess, "run", forbid_command)
    cache_dir = tmp_path / "grammar-cache"
    result = CliRunner().invoke(
        grammar_cli,
        ["--cache-dir", str(cache_dir), "fetch", "pyth"],
    )

    assert result.exit_code == 1, result.output
    assert "No known source for 'pyth' grammar" in result.output
    assert "Did you mean one of these?" in result.output
    assert "• python" in result.output
    assert attempted_commands == []
    assert list((cache_dir / "grammars" / "user").iterdir()) == []
    assert not parser.parse(source).root_node.has_error
    assert not home.exists()


def test_click_removes_listed_user_library_and_keeps_package_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error
    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    package_dir = cache_dir / "grammars" / "package"
    user_dir.mkdir(parents=True)
    package_dir.mkdir(parents=True)
    user_library = user_dir / "libpython.so"
    package_library = package_dir / "libpython.so"
    shutil.copyfile(native_spec.origin, user_library)
    shutil.copyfile(native_spec.origin, package_library)
    package_bytes = package_library.read_bytes()

    runner = CliRunner()
    command = ["--cache-dir", str(cache_dir)]
    before = runner.invoke(grammar_cli, [*command, "list"])
    assert before.exit_code == 0
    assert "User-installed grammars" in before.output

    removed = runner.invoke(grammar_cli, [*command, "remove", "python", "--no-confirm"])
    assert removed.exit_code == 0, removed.output
    assert not user_library.exists()
    assert package_library.exists()
    after = runner.invoke(grammar_cli, [*command, "list"])
    assert after.exit_code == 0
    assert "Package-bundled grammars" in after.output
    info = runner.invoke(grammar_cli, [*command, "info", "python"])
    assert info.exit_code == 0
    assert f"Path: {package_library}" in info.output

    package_only = runner.invoke(
        grammar_cli, [*command, "remove", "python", "--no-confirm"]
    )
    assert package_only.exit_code == 1, package_only.output
    assert "No user-installed grammar found" in package_only.output
    assert "Only user-installed grammars can be removed" in package_only.output
    assert package_library.read_bytes() == package_bytes
    assert not get_parser("python").parse(source).root_node.has_error
    assert not (tmp_path / "home").exists()


def test_click_remove_respects_declined_confirmation(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error

    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    user_source = cache_dir / "grammars" / "user" / "python"
    package_source = cache_dir / "grammars" / "package" / "python"
    user_source.mkdir(parents=True)
    package_source.mkdir(parents=True)
    user_fixture = user_source / "service.py"
    package_fixture = package_source / "service.py"
    user_fixture.write_bytes(source)
    package_fixture.write_bytes(source)

    command = ["--cache-dir", str(cache_dir), "remove", "python"]
    declined = CliRunner().invoke(grammar_cli, command, input="n\n")
    assert declined.exit_code == 0, declined.output
    assert "Removal cancelled" in declined.output
    assert user_fixture.read_bytes() == source
    assert package_fixture.read_bytes() == source
    assert not parser.parse(user_fixture.read_bytes()).root_node.has_error
    assert not home.exists()

    confirmed = CliRunner().invoke(grammar_cli, command, input="y\n")
    assert confirmed.exit_code == 0, confirmed.output
    assert not user_source.exists()
    assert package_fixture.read_bytes() == source
    assert not parser.parse(package_fixture.read_bytes()).root_node.has_error
    assert not home.exists()


def test_click_remove_rejects_path_as_language(tmp_path: Path) -> None:
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    marker = outside_dir / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    result = CliRunner().invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(tmp_path / "grammar-cache"),
            "remove",
            str(outside_dir),
            "--no-confirm",
        ],
    )
    assert result.exit_code == 1
    assert "Invalid grammar language" in result.output
    assert marker.read_text(encoding="utf-8") == "keep"


def test_click_validate_local_missing_and_invalid_grammars(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error

    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    user_dir.mkdir(parents=True)
    grammar_src = Path(__file__).parent.parent / "packages/baml-grammar"
    baml_dir = user_dir / "baml"
    (baml_dir / "src").mkdir(parents=True)
    shutil.copyfile(grammar_src / "src/grammar.js", baml_dir / "grammar.js")
    shutil.copyfile(grammar_src / "src/parser.c", baml_dir / "src/parser.c")
    (user_dir / "libjava.so").touch()

    runner = CliRunner()
    command = ["--cache-dir", str(cache_dir), "validate"]
    valid = runner.invoke(grammar_cli, [*command, "baml", "--fix"])
    assert valid.exit_code == 0, valid.output
    assert "baml: healthy" in valid.output
    assert "Valid: 1" in valid.output

    missing = runner.invoke(grammar_cli, [*command, "missing"])
    assert missing.exit_code == 1
    assert "Grammar for 'missing' not found" in missing.output
    assert not isinstance(missing.exception, TypeError)

    invalid = runner.invoke(grammar_cli, [*command, "java"])
    assert invalid.exit_code == 1
    assert "java: corrupted" in invalid.output
    assert "Grammar file is empty" in invalid.output
    assert not isinstance(invalid.exception, TypeError)


def test_click_bulk_validate_discovers_both_compiled_names_with_priority(
    tmp_path: Path, monkeypatch
) -> None:
    source = FIXTURE.read_bytes()
    assert not get_parser("python").parse(source).root_node.has_error
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "home"))

    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    package_dir = cache_dir / "grammars" / "package"
    fallback_dir = cache_dir / "grammars" / "build"
    user_dir.mkdir(parents=True)
    package_dir.mkdir(parents=True)
    fallback_dir.mkdir(parents=True)
    (user_dir / "libpython.so").touch()
    (user_dir / "tree_sitter_python.so").write_bytes(b"not a library")
    (package_dir / "tree_sitter_python.so").write_bytes(b"not a library")
    (package_dir / "libjavascript.so").touch()
    (fallback_dir / "libgo.so").touch()

    grammar_src = Path(__file__).parent.parent / "packages/baml-grammar"
    baml_dir = user_dir / "baml"
    (baml_dir / "src").mkdir(parents=True)
    shutil.copyfile(grammar_src / "src/grammar.js", baml_dir / "grammar.js")
    shutil.copyfile(grammar_src / "src/parser.c", baml_dir / "src/parser.c")

    result = CliRunner().invoke(
        grammar_cli, ["--cache-dir", str(cache_dir), "validate"]
    )
    assert result.exit_code == 1, result.output
    assert "Validating 4 grammar(s)" in result.output
    assert "baml: healthy" in result.output
    assert "python: corrupted" in result.output
    assert "javascript: corrupted" in result.output
    assert "go: corrupted" in result.output
    assert result.output.count("Grammar file is empty") == 3
    assert "Valid: 1" in result.output
    assert "Invalid: 3" in result.output
    assert not (tmp_path / "home").exists()


def test_click_exports_selected_local_grammar(tmp_path: Path, monkeypatch) -> None:
    tree = get_parser("python").parse(FIXTURE.read_bytes())
    assert tree.root_node.type == "module"
    assert not tree.root_node.has_error

    native_spec = importlib.util.find_spec("tree_sitter_language_pack._native")
    assert native_spec is not None and native_spec.origin is not None

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    package_dir = cache_dir / "grammars" / "package"
    user_dir.mkdir(parents=True)
    package_dir.mkdir(parents=True)
    user_library = user_dir / "libpython.so"
    shutil.copyfile(native_spec.origin, user_library)
    shutil.copyfile(native_spec.origin, package_dir / "libpython.so")

    output_file = tmp_path / "grammars.json"
    result = CliRunner().invoke(
        grammar_cli,
        ["--cache-dir", str(cache_dir), "export", str(output_file)],
    )
    assert result.exit_code == 0, result.output
    exported = json.loads(output_file.read_text(encoding="utf-8"))
    assert list(exported["grammars"]) == ["python"]
    assert exported["grammars"]["python"]["path"] == str(user_library)
    assert exported["grammars"]["python"]["priority"] == "USER"


def test_click_cleanup_honors_requested_age_and_reports_removal(
    tmp_path: Path, monkeypatch
) -> None:
    parser = get_parser("python")
    source = FIXTURE.read_bytes()
    assert not parser.parse(source).root_node.has_error

    isolated_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("USERPROFILE", str(isolated_home))

    cache_dir = tmp_path / "grammar-cache"
    downloads = cache_dir / "downloads"
    builds = cache_dir / "builds"
    downloads.mkdir(parents=True)
    builds.mkdir(parents=True)
    stale = downloads / "stale.py"
    recent = builds / "recent.py"
    stale.write_bytes(source)
    recent.write_bytes(source)
    old_time = time.time() - 25 * 24 * 60 * 60
    recent_time = time.time() - 15 * 24 * 60 * 60
    os.utime(stale, (old_time, old_time))
    os.utime(recent, (recent_time, recent_time))

    result = CliRunner().invoke(
        grammar_cli, ["--cache-dir", str(cache_dir), "cleanup", "--days", "20"]
    )
    assert result.exit_code == 0, result.output
    assert "Files removed: 1" in result.output
    assert "Directories cleaned: downloads" in result.output
    assert not stale.exists()
    assert recent.exists()
    assert not parser.parse(recent.read_bytes()).root_node.has_error
    assert not isolated_home.exists()


@pytest.mark.parametrize("stale_directory", [False, True])
def test_click_cleanup_fallback_preserves_recent_local_fixture(
    tmp_path: Path, monkeypatch, stale_directory: bool
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error

    isolated_home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(isolated_home))
    monkeypatch.setenv("USERPROFILE", str(isolated_home))
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )

    cache_dir = tmp_path / "grammar-cache"
    downloads = cache_dir / "downloads"
    builds = cache_dir / "builds"
    downloads.mkdir(parents=True)
    builds.mkdir(parents=True)
    stale = downloads / ("stale" if stale_directory else "stale.py")
    recent = downloads / "recent.py"
    recent_build = builds / "recent.py"
    if stale_directory:
        stale.mkdir()
        nested = stale / "service.py"
        nested.write_bytes(source)
        assert not parser.parse(nested.read_bytes()).root_node.has_error
    else:
        stale.write_bytes(source)
    recent.write_bytes(source)
    recent_build.write_bytes(source)
    old_time = time.time() - 25 * 24 * 60 * 60
    recent_time = time.time() - 15 * 24 * 60 * 60
    os.utime(stale, (old_time, old_time))
    os.utime(recent, (recent_time, recent_time))
    os.utime(recent_build, (recent_time, recent_time))

    result = CliRunner().invoke(
        grammar_cli, ["--cache-dir", str(cache_dir), "cleanup", "--days", "20"]
    )
    assert result.exit_code == 0, result.output
    assert f"Files removed: {0 if stale_directory else 1}" in result.output
    if stale_directory:
        assert stale.is_dir()
        assert not parser.parse((stale / "service.py").read_bytes()).root_node.has_error
    else:
        assert "Directories cleaned: downloads\n" in result.output
        assert not stale.exists()
    assert recent.read_bytes() == source
    assert not parser.parse(recent.read_bytes()).root_node.has_error
    assert not parser.parse(recent_build.read_bytes()).root_node.has_error
    assert not isolated_home.exists()


@pytest.mark.parametrize("failure", ["import", "constructor"])
def test_public_fallback_reaches_cleanup_without_core(
    tmp_path: Path, failure: str
) -> None:
    source = FIXTURE.read_bytes()
    parser = get_parser("python")
    assert not parser.parse(source).root_node.has_error
    cache = tmp_path / "cache"
    entry = cache / "downloads" / "old-parent"
    entry.mkdir(parents=True)
    surviving = entry / "service.py"
    surviving.write_bytes(source)
    old = time.time() - 40 * 86400
    os.utime(entry, (old, old))
    if failure == "constructor":
        (cache / "builds").write_text("not a directory", encoding="utf-8")
    code = r"""
import importlib.abc
import sys
from pathlib import Path
if sys.argv[2] == "import":
    class DenyCore(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname == "chunker.grammar_management.core":
                raise ImportError("deliberately unavailable core")
    sys.meta_path.insert(0, DenyCore())
import chunker.grammar_management as public
from click.testing import CliRunner
if sys.argv[2] == "import":
    assert not hasattr(public, "GrammarManager")
    assert not hasattr(public, "GrammarPriority")
    assert not hasattr(public, "ValidationLevel")
    assert public.__all__ == ["ComprehensiveGrammarCLI", "GrammarStatus", "ProgressIndicator", "grammar_cli"]
else:
    from chunker.grammar_management.core import GrammarManager
    assert public.GrammarManager is GrammarManager
    assert set(public.__all__) == {"ComprehensiveGrammarCLI", "GrammarInstallationError", "GrammarInstaller", "GrammarManagementError", "GrammarManager", "GrammarPriority", "GrammarRegistry", "GrammarRegistryError", "GrammarStatus", "GrammarValidationError", "GrammarValidator", "InstallationInfo", "ProgressIndicator", "ValidationLevel", "ValidationResult", "grammar_cli"}
cli = public.ComprehensiveGrammarCLI(cache_dir=Path(sys.argv[1]))
assert cli.grammar_manager is None
result = CliRunner().invoke(public.grammar_cli, ["--cache-dir", sys.argv[1], "cleanup", "--days", "20"])
assert "Files removed: 0" in result.output, result.output
assert result.exit_code == (1 if sys.argv[2] == "constructor" else 0), result.output
"""
    env = os.environ.copy()
    for name in ("HOME", "USERPROFILE", "XDG_CACHE_HOME", "XDG_CONFIG_HOME"):
        env[name] = str(tmp_path / name.lower())
    completed = subprocess.run(
        [sys.executable, "-c", code, str(cache), failure],
        cwd=Path(__file__).parent.parent,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert surviving.read_bytes() == source
    assert not parser.parse(surviving.read_bytes()).root_node.has_error


def test_fallback_removes_only_wholly_expired_entries(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )
    monkeypatch.setattr("chunker.grammar_management.cli.time.time", lambda: 100 * 86400)
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    downloads = cli.cache_dir / "downloads"
    downloads.mkdir()
    expired = downloads / "expired"
    expired.mkdir()
    old_source = expired / "service.py"
    old_source.write_bytes(FIXTURE.read_bytes())
    cutoff = 80 * 86400
    os.utime(old_source, (cutoff - 1, cutoff - 1))
    os.utime(expired, (cutoff - 1, cutoff - 1))
    boundary = downloads / "boundary"
    boundary.mkdir()
    nested = boundary / "nested"
    nested.mkdir()
    boundary_source = nested / "service.py"
    boundary_source.write_bytes(FIXTURE.read_bytes())
    os.utime(boundary_source, (cutoff, cutoff))
    os.utime(nested, (cutoff - 1, cutoff - 1))
    os.utime(boundary, (cutoff - 1, cutoff - 1))
    parser = get_parser("python")
    assert not parser.parse(old_source.read_bytes()).root_node.has_error
    result = cli._cleanup_cache_fallback(20)
    assert result == {
        "files_removed": 1,
        "bytes_freed": len(FIXTURE.read_bytes()),
        "directories_cleaned": ["downloads"],
        "errors": [],
    }
    assert not expired.exists()
    assert not parser.parse(boundary_source.read_bytes()).root_node.has_error
    assert downloads.is_dir()


@pytest.mark.parametrize("location", ["namespace", "payload", "descendant"])
def test_fallback_preserves_link_targets(
    tmp_path: Path, monkeypatch, location: str
) -> None:
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    outside = tmp_path / "outside"
    outside.mkdir()
    sentinel = outside / "service.py"
    sentinel.write_bytes(FIXTURE.read_bytes())
    old = time.time() - 40 * 86400
    os.utime(sentinel, (old, old))
    os.utime(outside, (old, old))
    downloads = cli.cache_dir / "downloads"
    if location == "namespace":
        link = downloads
    else:
        downloads.mkdir()
        link = downloads / "entry"
        if location == "descendant":
            link.mkdir()
            link /= "linked"
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(outside)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        link.symlink_to(outside, target_is_directory=True)
    if location == "descendant":
        os.utime(link.parent, (old, old))
    result = cli._cleanup_cache_fallback(20)
    assert result["errors"]
    if location != "namespace":
        assert any(
            "Linked cache entry preserved" in error for error in result["errors"]
        )
    assert result["files_removed"] == result["bytes_freed"] == 0
    assert sentinel.read_bytes() == FIXTURE.read_bytes()
    assert not get_parser("python").parse(sentinel.read_bytes()).root_node.has_error
    assert link.exists()


@pytest.mark.parametrize("directory", [False, True])
def test_fallback_does_not_count_failed_removal(
    tmp_path: Path, monkeypatch, directory: bool
) -> None:
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    downloads = cli.cache_dir / "downloads"
    downloads.mkdir()
    entry = downloads / "expired"
    if directory:
        entry.mkdir()
        source = entry / "service.py"
    else:
        source = entry
    source.write_bytes(FIXTURE.read_bytes())
    old = time.time() - 40 * 86400
    os.utime(source, (old, old))
    os.utime(entry, (old, old))

    def deny(*args, **kwargs):
        raise PermissionError("injected filesystem denial")

    if directory:
        monkeypatch.setattr("chunker.grammar_management.cli.shutil.rmtree", deny)
    else:
        monkeypatch.setattr(Path, "unlink", deny)
    result = cli._cleanup_cache_fallback(20)
    assert result["files_removed"] == result["bytes_freed"] == 0
    assert result["directories_cleaned"] == []
    assert "injected filesystem denial" in result["errors"][0]
    assert not get_parser("python").parse(source.read_bytes()).root_node.has_error


def test_fallback_preserves_empty_namespace_roots(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    namespaces = [cli.cache_dir / name for name in ("downloads", "builds", "tmp")]
    for namespace in namespaces:
        namespace.mkdir()
        os.utime(namespace, (1, 1))
    assert cli._cleanup_cache_fallback(20) == {
        "files_removed": 0,
        "bytes_freed": 0,
        "directories_cleaned": [],
        "errors": [],
    }
    assert all(namespace.is_dir() for namespace in namespaces)


def test_fallback_rejects_linked_cache_root(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(
        "chunker.grammar_management.cli.GRAMMAR_COMPONENTS_AVAILABLE", False
    )
    cli = ComprehensiveGrammarCLI(cache_dir=tmp_path / "cache")
    cli.cache_dir.rename(tmp_path / "original")
    outside = tmp_path / "outside"
    downloads = outside / "downloads"
    downloads.mkdir(parents=True)
    sentinel = downloads / "service.py"
    sentinel.write_bytes(FIXTURE.read_bytes())
    os.utime(sentinel, (1, 1))
    if sys.platform == "win32":
        result = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(cli.cache_dir), str(outside)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    else:
        cli.cache_dir.symlink_to(outside, target_is_directory=True)
    result = cli._cleanup_cache_fallback(20)
    assert result["errors"]
    assert result["files_removed"] == result["bytes_freed"] == 0
    assert sentinel.read_bytes() == FIXTURE.read_bytes()
    assert not get_parser("python").parse(sentinel.read_bytes()).root_node.has_error


def test_click_parses_with_selected_local_grammar(tmp_path: Path, monkeypatch) -> None:
    if sys.platform != "linux":
        pytest.skip("Local shared-library build is Linux-only")

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    cache_dir = tmp_path / "grammar-cache"
    user_dir = cache_dir / "grammars" / "user"
    user_dir.mkdir(parents=True)
    user_library = user_dir / "libbaml.so"
    grammar_src = Path(__file__).parent.parent / "packages/baml-grammar/src"
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-O2",
            "-I",
            str(grammar_src),
            str(grammar_src / "parser.c"),
            "-o",
            str(user_library),
        ],
        check=True,
        capture_output=True,
    )
    pins = tmp_path / "pins.json"
    pins.write_text(
        json.dumps(
            {
                "schema": "chunker.trusted_artifacts.v1",
                "artifacts": {
                    "baml": {
                        "sha256": hashlib.sha256(user_library.read_bytes()).hexdigest()
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    runner = CliRunner()
    # A local grammar is admitted only under an approved pin (treesitter-chunker#362).
    command = ["--cache-dir", str(cache_dir), "--trusted-artifacts", str(pins)]

    info = runner.invoke(grammar_cli, [*command, "info", "baml"])
    assert info.exit_code == 0
    assert f"Path: {user_library}" in info.output
    assert "Status: ✅ Healthy" in info.output

    parsed = runner.invoke(grammar_cli, [*command, "test", "baml", str(BAML_FIXTURE)])
    assert parsed.exit_code == 0
    assert "Grammar test successful" in parsed.output
    assert "Abstract Syntax Tree:" not in parsed.output

    with_ast = runner.invoke(
        grammar_cli, [*command, "test", "baml", str(BAML_FIXTURE), "--ast"]
    )
    assert with_ast.exit_code == 0
    assert "Abstract Syntax Tree:" in with_ast.output
    tree = load_compiled_grammar(user_library, "baml").parse(BAML_FIXTURE.read_bytes())
    assert not tree.root_node.has_error
    assert str(tree.root_node) in with_ast.output

    malformed = tmp_path / "malformed.baml"
    malformed.write_text("class Broken {\n", encoding="utf-8")
    rejected = runner.invoke(grammar_cli, [*command, "test", "baml", str(malformed)])
    assert rejected.exit_code == 1
    assert "Grammar test failed" in rejected.output

    shutil.copyfile(user_library, user_dir / "libjavascript.so")
    unpinned = runner.invoke(
        grammar_cli, [*command, "test", "javascript", str(BAML_FIXTURE)]
    )
    assert unpinned.exit_code == 1
    assert "Native admission failed: untrusted" in unpinned.output
    # Even pinned, a library without the language's own symbol is rejected by
    # admission (rule 5: one library's digest admits only languages it serves).
    digest = hashlib.sha256(user_library.read_bytes()).hexdigest()
    both = tmp_path / "both-pins.json"
    both.write_text(
        json.dumps(
            {
                "schema": "chunker.trusted_artifacts.v1",
                "artifacts": {
                    "baml": {"sha256": digest},
                    "javascript": {"sha256": digest},
                },
            }
        ),
        encoding="utf-8",
    )
    wrong_grammar = runner.invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(cache_dir),
            "--trusted-artifacts",
            str(both),
            "test",
            "javascript",
            str(BAML_FIXTURE),
        ],
    )
    assert wrong_grammar.exit_code == 1
    assert "Native admission failed: load_failed" in wrong_grammar.output


@pytest.mark.skipif(
    sys.platform != "linux", reason="Local shared-library build is Linux-only"
)
@pytest.mark.parametrize(
    "force", [False, True], ids=["decline-rebuild", "forced-rebuild-missing-compiler"]
)
def test_click_build_preserves_compiled_local_grammar_without_build_tools(
    tmp_path: Path, monkeypatch, force: bool
) -> None:
    home = tmp_path / "home"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cache_dir = tmp_path / "grammar-cache"
    grammar_dir = cache_dir / "grammars"
    source_dir = grammar_dir / "user" / "baml"
    (source_dir / "src").mkdir(parents=True)
    grammar_src = Path(__file__).parent.parent / "packages/baml-grammar/src"
    shutil.copyfile(grammar_src / "grammar.js", source_dir / "grammar.js")
    shutil.copyfile(grammar_src / "parser.c", source_dir / "src/parser.c")
    build_dir = grammar_dir / "build"
    build_dir.mkdir()
    compiled = build_dir / "tree_sitter_baml.so"
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-O2",
            "-I",
            str(grammar_src),
            str(grammar_src / "parser.c"),
            "-o",
            str(compiled),
        ],
        check=True,
        capture_output=True,
    )
    fixture = BAML_FIXTURE.read_bytes()
    assert (
        not load_compiled_grammar(compiled, "baml").parse(fixture).root_node.has_error
    )
    original = compiled.read_bytes()

    empty_path = tmp_path / "no-tools"
    empty_path.mkdir()
    monkeypatch.setenv("PATH", str(empty_path))
    result = CliRunner().invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(cache_dir),
            "build",
            "baml",
            *(["--force"] if force else []),
        ],
        input="n\n",
    )
    if force:
        assert result.exit_code == 1, result.output
        assert "No gcc or cc found on PATH" in result.output
        assert "Rebuild anyway?" not in result.output
    else:
        assert result.exit_code == 0, result.output
        assert "Build cancelled" in result.output
    assert compiled.read_bytes() == original
    assert (
        not load_compiled_grammar(compiled, "baml").parse(fixture).root_node.has_error
    )
    assert not home.exists()


@pytest.fixture(scope="module")
def reviewed_baml(tmp_path_factory):
    from tests.test_compiled_grammar_analysis_contract import (
        SOURCE,
        _compile_probe_fixture,
    )

    return _compile_probe_fixture(
        tmp_path_factory.mktemp("reviewed-baml"), [SOURCE / "parser.c"]
    )


@pytest.mark.parametrize("simulated_suffix", [None, ".dll", ".dylib"])
def test_native_registry_names(tmp_path, monkeypatch, reviewed_baml, simulated_suffix):
    from chunker.grammar_management import (
        GrammarPriority,
        GrammarRegistry,
        _local_grammar,
    )

    suffix = simulated_suffix or reviewed_baml.suffix
    if simulated_suffix:
        monkeypatch.setattr(
            _local_grammar, "native_library_suffix", lambda: simulated_suffix
        )
    user = tmp_path / "user"
    package = tmp_path / "package"
    user.mkdir()
    package.mkdir()
    native = user / f"tree_sitter_baml{suffix}"
    other = user / f"libother{suffix}"
    legacy = user / "libbaml.so"
    foreign = ".dll" if suffix != ".dll" else ".dylib"
    for path in (native, other, user / f"libforeign{foreign}", package / "libbaml.so"):
        shutil.copyfile(reviewed_baml, path)

    def registry():
        return GrammarRegistry(user, package, tmp_path / "cache")

    assert registry().get_grammar_path("baml") == (native, GrammarPriority.USER)
    assert registry().get_grammar_path("other") == (other, GrammarPriority.USER)
    assert registry().get_grammar_path("foreign") is None
    shutil.copyfile(reviewed_baml, legacy)
    assert registry().get_grammar_path("baml") == (legacy, GrammarPriority.USER)


@pytest.mark.usefixtures("native_policy_environment")
def test_click_reports_admission_for_each_displayed_candidate(
    tmp_path, reviewed_baml, capsys, monkeypatch
):
    from chunker.grammar_management import cli as cli_module

    cache = tmp_path / "cache"
    reviewed_pin = {"sha256": hashlib.sha256(reviewed_baml.read_bytes()).hexdigest()}
    pins = {"baml": reviewed_pin, "python": reviewed_pin}
    tool = ComprehensiveGrammarCLI(cache, trusted_artifacts=pins)
    leaf = f"libbaml{reviewed_baml.suffix}"
    selected = tool.user_grammars_dir / leaf
    shadowed = tool.package_grammars_dir / leaf
    wrong = tool.user_grammars_dir / f"libpython{reviewed_baml.suffix}"
    for path in (selected, wrong):
        shutil.copyfile(reviewed_baml, path)
    shadowed.write_bytes(reviewed_baml.read_bytes() + b"changed")
    observed = []
    admit = cli_module.admitted_health

    def record(path, language, trusted_artifacts):
        observed.append(path)
        return admit(path, language, trusted_artifacts)

    monkeypatch.setattr(cli_module, "admitted_health", record)
    assert tool.list_grammars("baml", show_all=True, output_format="json") == 0
    rows = json.loads(capsys.readouterr().out)
    assert sorted(observed) == sorted([selected, shadowed])
    assert (
        rows[str(selected)]["status"],
        rows[str(selected)]["validation_reason"],
    ) == ("healthy", "ok")
    assert (
        rows[str(shadowed)]["status"],
        rows[str(shadowed)]["validation_reason"],
    ) == ("incompatible", "integrity_mismatch")

    pin_file = tmp_path / "pins.json"
    pin_file.write_text(
        json.dumps({"schema": "chunker.trusted_artifacts.v1", "artifacts": pins}),
        encoding="utf-8",
    )
    runner = CliRunner()
    cmd = ["--cache-dir", str(cache), "--trusted-artifacts", str(pin_file)]
    table = runner.invoke(grammar_cli, [*cmd, "list"])
    assert table.exit_code == 0, table.output
    for expected in ("Healthy: 1", "Issues: 1", "baml (healthy)", "python (corrupted)"):
        assert expected in table.output
    valid = runner.invoke(grammar_cli, [*cmd, "validate", "baml"])
    assert valid.exit_code == 0 and "baml: healthy" in valid.output
    invalid = runner.invoke(grammar_cli, [*cmd, "validate", "python"])
    assert invalid.exit_code == 1 and "tree_sitter_python" in invalid.output
    empty_pins = tmp_path / "empty-pins.json"
    empty_pins.write_text(
        json.dumps({"schema": "chunker.trusted_artifacts.v1", "artifacts": {}}),
        encoding="utf-8",
    )
    untrusted = runner.invoke(
        grammar_cli,
        [
            "--cache-dir",
            str(cache),
            "--trusted-artifacts",
            str(empty_pins),
            "validate",
            "baml",
        ],
    )
    assert (
        untrusted.exit_code == 1
        and "Supply an approved SHA-256 pin" in untrusted.output
    )
    observed.clear()
    bulk = runner.invoke(grammar_cli, [*cmd, "validate"])
    assert bulk.exit_code == 1, bulk.output
    assert sorted(observed) == sorted([selected, wrong])
    assert "python: corrupted" in bulk.output and "tree_sitter_python" in bulk.output


@pytest.mark.usefixtures("native_policy_environment")
def test_fresh_canonical_compatibility_reports_missing_baml_samples(
    tmp_path, reviewed_baml
):
    from chunker.grammar_management.compatibility import (
        CompatibilityChecker,
        CompatibilityLevel,
    )
    from chunker.grammar_management.core import GrammarManager

    pins = {"baml": {"sha256": hashlib.sha256(reviewed_baml.read_bytes()).hexdigest()}}
    manager = GrammarManager(
        tmp_path / "user",
        tmp_path / "package",
        tmp_path / "cache",
        trusted_artifacts=pins,
    )
    library = tmp_path / "user" / f"libbaml{reviewed_baml.suffix}"
    shutil.copyfile(reviewed_baml, library)
    checker = CompatibilityChecker(manager)
    for candidate in (None, library):
        result = checker.check_compatibility("baml", grammar_path=candidate)
        assert result.warnings == ["No test samples available for baml"]
        assert result.level == CompatibilityLevel.UNKNOWN
        assert result.score == pytest.approx(0.3)
        assert result.test_results is None


@pytest.mark.usefixtures("native_policy_environment")
def test_suffixed_source_directory_and_shadowed_compiled_candidate(
    tmp_path, reviewed_baml, monkeypatch
):
    from chunker.grammar_management import _local_grammar

    monkeypatch.setattr(_local_grammar, "native_library_suffix", lambda: ".dll")
    cache = tmp_path / "cache"
    tool = ComprehensiveGrammarCLI(cache)
    src = BAML_FIXTURE.parents[2] / "src"
    checkout = tool.user_grammars_dir / "libbaml.dll"
    (checkout / "src").mkdir(parents=True)
    shutil.copyfile(src / "grammar.js", checkout / "grammar.js")
    shutil.copyfile(src / "parser.c", checkout / "src/parser.c")
    library = tool.package_grammars_dir / "libbaml.so"
    shutil.copyfile(reviewed_baml, library)
    pins = {"baml": {"sha256": hashlib.sha256(reviewed_baml.read_bytes()).hexdigest()}}
    pin_file = tmp_path / "pins.json"
    pin_file.write_text(
        json.dumps({"schema": "chunker.trusted_artifacts.v1", "artifacts": pins}),
        encoding="utf-8",
    )

    assert tool.grammar_manager._registry.get_grammar_path("baml")[0] == library
    runner = CliRunner()
    cmd = ["--cache-dir", str(cache), "--trusted-artifacts", str(pin_file), "validate"]
    for language in (["libbaml.dll"], ["baml"], []):
        result = runner.invoke(grammar_cli, [*cmd, *language])
        assert result.exit_code == 0, result.output
        if language != ["baml"]:
            assert "libbaml.dll: healthy" in result.output
        if language != ["libbaml.dll"]:
            assert "✅ baml: healthy" in result.output


def test_native_admission_can_import_before_grammar_management():
    subprocess.run(
        [
            sys.executable,
            "-c",
            "from chunker._internal.native_admission import admit_native_candidate; "
            "from chunker.grammar_management import GrammarManager, grammar_cli",
        ],
        check=True,
    )
