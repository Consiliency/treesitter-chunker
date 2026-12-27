"""The `[sql]` table of `.chunkerrc` decides the language of `.sql` files."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

import pytest
from typer.testing import CliRunner

from chunker import semantic_query
from chunker._internal import sql_setting
from chunker._internal.sql_setting import SqlSetting
from chunker.auto import ZeroConfigAPI
from chunker.boundary import adapter, extract_boundary_ir
from chunker.boundary.serialization import dumps_boundary_ir, parity_digest
from chunker.core import chunk_file
from chunker.exceptions import ConfigurationError
from chunker.grammar.registry import UniversalLanguageRegistry
from chunker.multi_language import LanguageDetectorImpl, MultiLanguageProcessorImpl
from chunker.plugin_manager import PluginManager
from chunker.semantic_query import SemanticQuery
from chunker.symbol_graph import extract_symbol_facts_for_file, extract_symbol_graph
from chunker.vfs import InMemoryFileSystem, LocalFileSystem, ZipFileSystem
from chunker.vfs_chunker import VFSChunker, chunk_file_from_vfs
from cli.main import app

SQL = "CREATE FUNCTION f() RETURNS integer LANGUAGE sql AS $$ SELECT 1 FROM t $$;\n"
POSTGRES = '[sql]\ndialect = "postgres"\n'
GENERIC = '[sql]\ndialect = "generic"\n'

# A repository, and the language that each `.sql` file in it has.
FILES = {
    ".chunkerrc": POSTGRES
    + 'overrides = [{ path = "lite/**", dialect = "generic" },'
    + ' { path = "lite/**/pg_*.sql", dialect = "postgres" }]\n',
    "py/app.py": "def save():\n    f()\n",
    "top.sql": SQL,
    "db/a.sql": SQL,
    "db/deep/b.SQL": SQL,
    "lite/c.sql": SQL,
    "lite/x/d.sql": SQL,
    "lite/x/pg_e.sql": SQL,
    "own/.chunkerrc": GENERIC,
    "own/f.sql": SQL,
    "filter/.chunkerrc": "min_chunk_size = 1\n",
    "filter/g.sql": SQL,
}
LANGUAGES = {
    "top.sql": "postgres",
    "db/a.sql": "postgres",
    "db/deep/b.SQL": "postgres",
    "lite/c.sql": "sql",
    "lite/x/d.sql": "sql",
    "lite/x/pg_e.sql": "postgres",
    "own/f.sql": "sql",
    "filter/g.sql": "postgres",
}


def _write(root: Path, files: dict[str, str | bytes]) -> Path:
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode() if isinstance(text, str) else text)
    return root


def _link(link: Path, target: str | Path) -> None:
    try:
        link.symlink_to(Path(target))
    except OSError as error:
        if getattr(error, "winerror", None) == 1314:
            pytest.skip("this Windows account may not create symbolic links")
        raise


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = _write(tmp_path / "repo", FILES)
    (root / ".git").mkdir()
    return root


# Each function returns the language of each `.sql` file, from the root of a repository.


def _of_ir(ir: Any) -> dict[str, str]:
    return {
        file["path"]: file["language"]
        for file in ir["files"]
        if file["path"].lower().endswith(".sql")
    }


def _boundary(repo: Path) -> dict[str, str]:
    return _of_ir(extract_boundary_ir(repo))


def _boundary_cached(repo: Path) -> dict[str, str]:
    options: Any = {"incremental": True, "cache_dir": repo.parent / "cache"}
    first = _of_ir(extract_boundary_ir(repo, **options))
    assert _of_ir(extract_boundary_ir(repo, **options)) == first
    return first


def _symbol_graph(repo: Path) -> dict[str, str]:
    symbols = extract_symbol_graph(repo)["symbol_lookup"].values()
    return {
        item["file"]: item["language"]
        for item in symbols
        if item["file"] != "py/app.py"
    }


def _symbol_facts(repo: Path) -> dict[str, str]:
    return {
        name: extract_symbol_facts_for_file(repo / name, repo)["language"]
        for name in LANGUAGES
    }


def _semantic_query_languages(repo: Path) -> dict[str, str]:
    seen = {}
    real = semantic_query.chunk_file

    def chunk_file(path: Path, language: str, **options: Any) -> Any:
        seen[path.relative_to(repo).as_posix()] = language
        return real(path, language, **options)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(semantic_query, "chunk_file", chunk_file)
        SemanticQuery(repo).find_symbols("f")
    return seen


def _semantic_query(repo: Path) -> dict[str, str]:
    seen = _semantic_query_languages(repo)
    del seen["py/app.py"]
    return seen


def _automatic(repo: Path) -> dict[str, str]:
    api = ZeroConfigAPI(
        UniversalLanguageRegistry(repo.parent, None, None, repo.parent / "cache")
    )
    found = {name: api.auto_chunk_file(repo / name).language for name in LANGUAGES}
    assert found == {name: api.detect_language(repo / name) for name in LANGUAGES}
    return found


def _cli(*args: str | Path) -> dict[str, str]:
    result = CliRunner().invoke(app, [str(arg) for arg in args])
    assert result.exit_code == 0, result.output
    return {
        chunk["file_path"]: chunk["language"]
        for chunk in map(json.loads, result.stdout.splitlines())
    }


def _cli_chunk(repo: Path) -> dict[str, str]:
    found = {}
    for name in LANGUAGES:
        (found[name],) = _cli("chunk", repo / name, "-o", "jsonl").values()
    return found


def _cli_chunk_with_config(repo: Path) -> dict[str, str]:
    """Name a config, so that the general loader does not open any other."""
    config = _write(repo.parent, {"empty.toml": ""}) / "empty.toml"
    found = {}
    for name in LANGUAGES:
        args = ("chunk", repo / name, "--config", config, "-o", "jsonl")
        (found[name],) = _cli(*args).values()
    return found


def _cli_batch(repo: Path) -> dict[str, str]:
    found = _cli("batch", repo, "-i", "*.sql,*.SQL", "-q", "-o", "jsonl", "-j", "2")
    return {Path(name).relative_to(repo).as_posix(): found[name] for name in found}


def _api_client(repo: Path, patch: pytest.MonkeyPatch) -> Any:
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from api import server

    patch.setenv("TREE_SITTER_CHUNKER_API_ROOT", str(repo))
    patch.setenv("TREE_SITTER_CHUNKER_API_TOKEN", "token")
    client = TestClient(server.app)
    client.headers["Authorization"] = "Bearer token"
    return client


def _rest_api(repo: Path) -> dict[str, str]:
    with pytest.MonkeyPatch.context() as patch:
        client = _api_client(repo, patch)
        return {
            name: client.post("/chunk/file", json={"file_path": name}).json()[
                "language"
            ]
            for name in LANGUAGES
        }


def _rest_api_graph(repo: Path) -> dict[str, str]:
    with pytest.MonkeyPatch.context() as patch:
        client = _api_client(repo, patch)
        nodes = client.post("/graph/xref", json={"paths": list(LANGUAGES)}).json()
    return {
        Path(node["file"]).relative_to(repo.resolve()).as_posix(): node["lang"]
        for node in nodes["nodes"]
    }


def _virtual_files(repo: Path) -> dict[str, str]:
    chunker = VFSChunker()
    found: dict[str, str] = {}
    with pytest.MonkeyPatch.context() as patch:
        # On Windows it reads only from the current drive.
        patch.chdir(repo)
        for name in LANGUAGES:
            found[name] = next(iter(chunker.chunk_file(str(repo / name)))).language
            stream = chunker.chunk_file(str(repo / name), streaming=True)
            assert next(iter(stream)).language == found[name]
    return found


def _virtual_folder(repo: Path) -> dict[str, str]:
    chunks = VFSChunker(LocalFileSystem(repo)).chunk_directory(".")
    return {
        Path(name).as_posix(): found[0].language
        for name, found in chunks
        if name.lower().endswith(".sql")
    }


def _virtual_root(repo: Path) -> dict[str, str]:
    chunker = VFSChunker(LocalFileSystem(repo))
    return {name: next(iter(chunker.chunk_file(name))).language for name in LANGUAGES}


def _multi_language(repo: Path) -> dict[str, str]:
    processor = MultiLanguageProcessorImpl()
    found = {}
    for name in LANGUAGES:
        chunks = processor.process_mixed_file(str(repo / name), "")
        found[name] = chunks[0].language
    return found


ENTRY_POINTS = [
    _boundary,
    _boundary_cached,
    _symbol_graph,
    _symbol_facts,
    _semantic_query,
    _automatic,
    _cli_chunk,
    _cli_batch,
    _rest_api,
    _rest_api_graph,
    _virtual_files,
    _virtual_folder,
    _virtual_root,
    _multi_language,
]


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_all_entry_points_give_a_file_the_same_language(
    repo: Path, entry_point: Any
) -> None:
    assert entry_point(repo) == LANGUAGES


@pytest.mark.parametrize("entry_point", ENTRY_POINTS)
def test_without_the_table_all_files_are_generic(repo: Path, entry_point: Any) -> None:
    for config in (".chunkerrc", "own/.chunkerrc"):
        (repo / config).write_text("parallel_workers = 1\n")
    assert entry_point(repo) == dict.fromkeys(LANGUAGES, "sql")


@pytest.mark.parametrize("name", ["db/a.sql", "own/f.sql"])
@pytest.mark.parametrize("language", ["sql", "postgres"])
def test_a_named_language_wins(repo: Path, name: str, language: str) -> None:
    path = repo / name
    (repo / ".chunkerrc").write_text(POSTGRES)
    ir = extract_boundary_ir(path, language, sql_dialect="postgres")
    assert _of_ir(ir) == {path.name: language}
    assert "sql" not in ir["run"]
    assert extract_symbol_facts_for_file(path, repo, language)["language"] == language
    graph = extract_symbol_graph(path, language)
    assert {item["language"] for item in graph["symbol_lookup"].values()} == {language}
    api = ZeroConfigAPI(
        UniversalLanguageRegistry(repo.parent, None, None, repo.parent / "cache")
    )
    assert api.auto_chunk_file(path, language).language == language
    for command in ("chunk", "batch"):
        found = _cli(command, path, "-l", language, "-q", "-o", "jsonl")
        assert list(found.values()) == [language]
    with pytest.MonkeyPatch.context() as patch:
        answer = _api_client(repo, patch).post(
            "/chunk/file", json={"file_path": name, "language": language}
        )
    assert answer.json()["language"] == language
    chunks = VFSChunker(LocalFileSystem(repo)).chunk_file(name, language)
    assert next(iter(chunks)).language == language


def _brief(chunks: Any) -> list[tuple[str, int, int]]:
    return [(chunk.language, chunk.byte_start, chunk.byte_end) for chunk in chunks]


def test_a_named_language_wins_in_a_mixed_file(repo: Path) -> None:
    process = MultiLanguageProcessorImpl().process_mixed_file
    path = str(repo / "db/a.sql")
    named = _brief(process(path, "sql"))
    assert {language for language, _, _ in named} == {"sql"}
    assert process(path, "")[0].language == "postgres"
    assert process(path, "sql", SQL)[0].language == "sql"
    # Content from the caller is used, and not that of the file.
    given = process(path, "", "SELECT 1;\nSELECT 2;\n")
    assert {chunk.language for chunk in given} == {"postgres"}
    assert [chunk.content for chunk in given] == ["SELECT 1", "SELECT 2"]
    # Also if the table says something else, or there is none.
    assert process(str(repo / "own/f.sql"), "postgres")[0].language == "postgres"
    (repo / ".chunkerrc").unlink()
    assert _brief(process(path, "sql")) == _brief(process(path, "")) == named


@pytest.mark.parametrize("config", [POSTGRES, None])
@pytest.mark.parametrize("own_detector", [False, True])
def test_a_named_language_wins_over_a_guess_from_the_content(
    tmp_path: Path, config: str | None, own_detector: bool
) -> None:
    text = "/*\nimport os\nimport re\n*/\nCREATE TABLE t(x int);\n"
    root = _write(tmp_path, {".chunkerrc": config or "", "a.sql": text})
    processor = MultiLanguageProcessorImpl()
    if own_detector:
        processor.detector = type("Own", (LanguageDetectorImpl,), {})()
    path = str(root / "a.sql")
    chunks = processor.process_mixed_file(path, primary_language="sql")
    assert chunks
    assert _brief(chunks) == _brief(chunk_file(path, "sql"))
    # Without a name, the table or the content decides.
    unnamed = processor.process_mixed_file(path, "")
    expected = chunk_file(path, "postgres") if config else []
    assert _brief(unnamed) == _brief(expected)


@pytest.mark.parametrize(
    "text",
    [
        SQL,
        "/*\nimport os\nimport re\n*/\nCREATE TABLE t(x int);\n",
        "SELECT '{}';\n",
        "SELECT 'SELECT a FROM b';\r\nSELECT 1;\r\n",
    ],
)
def test_generic_is_the_same_as_no_table_in_a_mixed_file(repo: Path, text: str) -> None:
    process = MultiLanguageProcessorImpl().process_mixed_file
    path = repo / "own/f.sql"
    path.write_bytes(text.encode())
    generic = _brief(process(str(path), ""))
    (repo / "own/.chunkerrc").unlink()
    (repo / ".chunkerrc").unlink()
    assert _brief(process(str(path), "")) == generic


@pytest.mark.parametrize(
    "source",
    [
        b"CREATE TABLE t(a int);\r\nCREATE TABLE u(a int);",
        b"-- caf\xe9\nCREATE TABLE t (a int);",
        b"SELECT '\xe9';\r\n\r\nSELECT 'x\r\ny';\r\n",
        b"",
    ],
)
def test_places_are_those_of_the_bytes_of_the_file(repo: Path, source: bytes) -> None:
    path = repo / "db/a.sql"
    path.write_bytes(source)
    expected = _brief(chunk_file(path, "postgres"))
    for _, start, end in expected:
        assert source[start:end].startswith((b"CREATE TABLE", b"SELECT"))
        assert source[start:end].endswith((b")", b"'", b";"))
    folder = VFSChunker(LocalFileSystem(repo))
    for chunks in (
        MultiLanguageProcessorImpl().process_mixed_file(str(path), ""),
        folder.chunk_file("db/a.sql"),
        folder.chunk_file("db/a.sql", streaming=True),
        dict(folder.chunk_directory("db"))[str(Path("db/a.sql"))],
    ):
        assert _brief(chunks) == expected
    # This looks no higher than the folder of the file.
    (repo / "db/.chunkerrc").write_text(POSTGRES)
    spans = [node["span"] for node in extract_boundary_ir(path)["nodes"]]
    places = {(span["byte_start"], span["byte_end"]) for span in spans}
    assert places == {(start, end) for _, start, end in expected}


def test_a_plugin_does_not_read_postgresql_as_generic_sql(repo: Path) -> None:
    manager = PluginManager()
    manager.load_builtin_plugins()
    with pytest.raises(ValueError, match="No plugin registered for language: postgres"):
        manager.chunk_file(repo / "db/a.sql")
    assert manager.chunk_file(repo / "own/f.sql")[0].language == "sql"
    assert manager.chunk_file(repo / "db/a.sql", "sql")[0].language == "sql"
    # The setting is about `.sql` files only.
    assert manager.registry.get_language_for_file(repo / "db/a.psql") == "sql"


def test_a_file_that_is_not_on_disk_has_no_setting(repo: Path, tmp_path: Path) -> None:
    import zipfile

    archive = tmp_path / "a.zip"
    with zipfile.ZipFile(archive, "w") as file:
        file.writestr("db/a.sql", SQL)
    memory = InMemoryFileSystem()
    # The name is also that of a file on disk.
    memory.add_file(str(repo / "db/a.sql"), SQL)
    chunks = VFSChunker(memory).chunk_file(str(repo / "db/a.sql"))
    assert next(iter(chunks)).language == "sql"
    with ZipFileSystem(archive) as files:
        assert next(iter(VFSChunker(files).chunk_file("db/a.sql"))).language == "sql"


def test_an_analysis_of_a_project_counts_the_languages(repo: Path) -> None:
    found = MultiLanguageProcessorImpl().analyzer.analyze_structure(str(repo))
    counts = Counter(LANGUAGES.values())
    assert {name: found["languages"][name] for name in counts} == counts


def test_the_content_does_not_change_the_setting(repo: Path) -> None:
    # This looks like Python, and has a query in a string.
    text = "import os\nimport re\nSELECT 'SELECT a FROM b';\n"
    (repo / "db/a.sql").write_text(text)
    processor = MultiLanguageProcessorImpl()
    (region,) = processor.identify_language_regions(str(repo / "db/a.sql"), text)
    assert (region.language, region.end_pos) == ("postgres", len(text))


# Where the search stops


def test_the_search_stops_at_the_folder_with_git(tmp_path: Path) -> None:
    _write(tmp_path, {".chunkerrc": POSTGRES, "a/b/c.sql": SQL})
    path = tmp_path / "a/b/c.sql"
    assert SqlSetting().language(path) == "postgres"
    # In a worktree or submodule, `.git` is a file.
    (tmp_path / "a/.git").write_text("gitdir: elsewhere\n")
    assert SqlSetting().language(path) == "sql"
    (tmp_path / "a/.chunkerrc").write_text(POSTGRES)
    assert SqlSetting().language(path) == "postgres"
    # A file outside of the root has no setting.
    assert SqlSetting(tmp_path / "a/b").language(path) == "sql"
    assert SqlSetting(tmp_path / "other").language(path) == "sql"


def test_only_a_setting_in_the_scan_root_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(tmp_path, {".chunkerrc": POSTGRES, "scan/db/a.sql": SQL})
    scan = tmp_path / "scan"
    path = scan / "db/a.sql"
    for root in (scan, path.parent, path):
        ir = extract_boundary_ir(root)
        assert list(_of_ir(ir).values()) == ["sql"]
        assert "sql" not in ir["run"]
        symbols = extract_symbol_graph(root)["symbol_lookup"].values()
        assert {item["language"] for item in symbols} == {"sql"}
    chunks = VFSChunker(LocalFileSystem(scan)).chunk_file("db/a.sql")
    assert next(iter(chunks)).language == "sql"
    answer = _api_client(scan, monkeypatch).post(
        "/chunk/file", json={"file_path": "db/a.sql"}
    )
    assert answer.json()["language"] == "sql"
    assert set(_semantic_query_languages(scan).values()) == {"sql"}
    # These read one file at a time and have no root.
    assert _cli("chunk", path, "-o", "jsonl") == {str(path): "postgres"}
    assert _cli("batch", scan, "-q", "-o", "jsonl") == {str(path): "postgres"}


def test_the_scan_root_can_be_a_file_or_relative_or_a_link(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _write(tmp_path / "db", {".chunkerrc": POSTGRES, "a.sql": SQL})
    _link(tmp_path / "link", db)
    monkeypatch.chdir(db)
    for root in (db / "a.sql", Path("a.sql"), Path(), tmp_path / "link"):
        ir = extract_boundary_ir(root)
        assert _of_ir(ir) == {"a.sql": "postgres"}
        assert ir["run"]["sql"] == {"source": "config", "files": [".chunkerrc"]}


def test_the_folder_of_a_link_decides_for_a_linked_file(repo: Path) -> None:
    _link(repo / "db/link.sql", repo / "own/f.sql")
    _link(repo / "own/link.sql", repo / "db/a.sql")
    expected = {"db/link.sql": "postgres", "own/link.sql": "sql"}
    with pytest.MonkeyPatch.context() as patch:
        client = _api_client(repo, patch)
        for name, language in expected.items():
            assert _of_ir(extract_boundary_ir(repo))[name] == language
            assert _cli("chunk", repo / name, "-o", "jsonl") == {
                str(repo / name): language
            }
            chunks = VFSChunker(LocalFileSystem(repo)).chunk_file(name)
            assert next(iter(chunks)).language == language
            answer = client.post("/chunk/file", json={"file_path": name})
            assert answer.json()["language"] == language


def test_the_name_of_a_link_decides_for_the_api(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write(repo, {"db/schema.txt": SQL, "db/code.py": "def f():\n    pass\n"})
    _link(repo / "db/link.sql", "schema.txt")
    _link(repo / "own/link.sql", "../db/code.py")
    _link(repo / "db/link.txt", "a.sql")
    client = _api_client(repo, monkeypatch)

    def ask(name: str) -> tuple[Any, Any]:
        chunk = client.post("/chunk/file", json={"file_path": name})
        graph = client.post("/graph/xref", json={"paths": [name]})
        assert chunk.status_code == graph.status_code
        if chunk.status_code != 200:
            return chunk.status_code, None
        (language,) = {node["lang"] for node in graph.json()["nodes"]}
        return chunk.json()["language"], language

    assert ask("db/link.sql") == ("postgres", "postgres")
    # All else is as without the table: the target decides.
    assert ask("own/link.sql") == ("python", "python")
    assert ask("db/link.txt") == ("sql", "sql")
    (repo / ".chunkerrc").unlink()
    assert ask("db/link.sql") == (400, None)


def test_a_file_system_of_one_file_searches_upwards(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("top.sql", "db/a.sql", "own/f.sql"):
        path = str(repo / name)
        monkeypatch.chdir((repo / name).parent)
        for chunks in (
            chunk_file_from_vfs(path),
            VFSChunker(LocalFileSystem(repo / name)).chunk_file(path),
            VFSChunker(LocalFileSystem(repo / name)).chunk_file(path, streaming=True),
            VFSChunker(LocalFileSystem(Path(Path(name).name))).chunk_file(path),
        ):
            assert next(iter(chunks)).language == LANGUAGES[name]
        assert next(iter(chunk_file_from_vfs(path, language="sql"))).language == "sql"
    # It ends at the folder with `.git`, as for `chunk`.
    (repo / "db/.git").mkdir()
    chunks = chunk_file_from_vfs(str(repo / "db/a.sql"))
    assert next(iter(chunks)).language == "sql"


LINKED = ["outside", "inside", "wrong", "pipe", "broken"]


@pytest.mark.parametrize("target", LINKED)
@pytest.mark.parametrize(
    "entry_point",
    [
        *(_boundary, _boundary_cached, _symbol_graph, _virtual_root, _rest_api),
        *(_rest_api_graph, _cli_chunk_with_config, _virtual_files, _multi_language),
    ],
)
def test_a_linked_config_is_not_opened(
    repo: Path,
    entry_point: Any,
    target: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _write(repo.parent, {"outside": POSTGRES, "wrong": "[sql]\nsecret = 1\n"})
    _write(repo, {"inside": POSTGRES})
    if target == "pipe":
        if not hasattr(os, "mkfifo"):
            pytest.skip("the system has no named pipes")
        # To open it would wait forever.
        os.mkfifo(repo.parent / "pipe")
    link = repo / ".chunkerrc"
    link.unlink()
    _link(link, (repo if target == "inside" else repo.parent) / target)
    opened = []
    real = os.open

    def os_open(path: Any, *args: Any, **options: Any) -> int:
        opened.append(os.path.realpath(path))  # Of a link, this is its target.
        return real(path, *args, **options)

    monkeypatch.setattr(os, "open", os_open)
    assert entry_point(repo) == dict.fromkeys(LANGUAGES, "sql")
    assert os.path.realpath(repo / "own/.chunkerrc") in opened
    assert os.path.realpath(link) not in opened
    messages = {
        record.getMessage()
        for record in caplog.records
        if record.name == sql_setting.__name__
    }
    assert messages == {
        "Ignored for [sql], because it is a symbolic link: "
        f"{repo.resolve() / '.chunkerrc'}"
    }


def test_the_search_goes_on_after_a_linked_config(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": POSTGRES, "db/a.sql": SQL, "g": ""})
    _link(root / "db/.chunkerrc", root / "g")
    ir = extract_boundary_ir(root)
    assert _of_ir(ir) == {"db/a.sql": "postgres"}
    assert ir["run"]["sql"]["files"] == [".chunkerrc"]
    assert len(caplog.records) == 1


def test_a_config_that_becomes_a_link_or_a_pipe_is_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": POSTGRES, "a.sql": SQL})
    outside = _write(tmp_path, {"outside": POSTGRES}) / "outside"
    config = root / ".chunkerrc"
    seen = config.lstat()
    monkeypatch.setattr(Path, "lstat", lambda _path: seen)
    changes = []
    if hasattr(os, "O_NOFOLLOW"):
        changes.append(lambda: _link(config, outside))
    if hasattr(os, "mkfifo"):
        changes.append(lambda: os.mkfifo(config))
    for change in changes:
        config.unlink()
        change()
        with pytest.raises(ConfigurationError, match="Cannot read the file"):
            SqlSetting(root).language(root / "a.sql")


def test_a_config_counts_only_if_the_search_reaches_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = _write(tmp_path / "home", {".chunkerrc": POSTGRES, "work/a.sql": SQL})
    path = _write(tmp_path / "work", {"a.sql": SQL}) / "a.sql"
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for args in ([], ["--config", home / ".chunkerrc"]):
        assert _cli("chunk", path, "-o", "jsonl", *args) == {str(path): "sql"}
    # The home folder is nothing special: its file counts for what is below it.
    path = home / "work/a.sql"
    assert _cli("chunk", path, "-o", "jsonl") == {str(path): "postgres"}
    (home / "work/.git").mkdir()
    assert _cli("chunk", path, "-o", "jsonl") == {str(path): "sql"}


# Patterns


@pytest.mark.parametrize(
    ("pattern", "names"),
    [
        ("*.sql", ["a.sql"]),
        ("**", ["a.sql", "x/a.sql", "x/y/a.sql", "x/y/B.sql"]),
        ("**/a.sql", ["a.sql", "x/a.sql", "x/y/a.sql"]),
        ("*/a.sql", ["x/a.sql"]),
        ("x/**", ["x/a.sql", "x/y/a.sql", "x/y/B.sql"]),
        ("**/y/**", ["x/y/a.sql", "x/y/B.sql"]),
        ("*/**", ["x/a.sql", "x/y/a.sql", "x/y/B.sql"]),
        ("a.sql/**", []),
        ("x/**/**/a.sql", ["x/a.sql", "x/y/a.sql"]),
        ("**/[!a].sql", ["x/y/B.sql"]),
        ("**/?.SQL", []),
        ("**/b.sql", []),
        ("x", []),
        ("y/**", []),
    ],
)
def test_a_pattern_is_matched_from_the_folder_of_its_file(
    tmp_path: Path, pattern: str, names: list[str]
) -> None:
    files = ["a.sql", "x/a.sql", "x/y/a.sql", "x/y/B.sql"]
    root = _write(tmp_path / "r", dict.fromkeys(files, SQL))
    override = f'overrides = [{{ path = "{pattern}", dialect = "postgres" }}]\n'
    (root / ".chunkerrc").write_text("[sql]\n" + override)
    ir = extract_boundary_ir(root)
    assert [name for name in files if _of_ir(ir)[name] == "postgres"] == names
    # As the standard library matches, but see the test of its speed.
    assert names == [name for name in files if PurePosixPath(name).full_match(pattern)]


def test_a_pattern_matches_a_whole_name(tmp_path: Path) -> None:
    config = "[sql]\noverrides = [{ path = 'a.sql', dialect = 'postgres' }]\n"
    setting = SqlSetting(_write(tmp_path, {".chunkerrc": config}))
    names = ["a.sql", "ba.sql", "a.sql.sql"]
    languages = [setting.language(tmp_path / name) for name in names]
    assert languages == ["postgres", "sql", "sql"]


def test_a_hostile_pattern_is_fast(tmp_path: Path) -> None:
    override = '{ path = "' + "**/" * 1000 + "*a" * 90 + '*b", dialect = "postgres" }'
    config = f"[sql]\noverrides = [{', '.join([override] * 20)}]\n"
    root = _write(tmp_path, {".chunkerrc": config})
    started = time.perf_counter()
    assert SqlSetting().language(root / ("a" * 200 + ".sql")) == "sql"
    assert time.perf_counter() - started < 5


@pytest.mark.parametrize(
    "path",
    [
        "[" + "z-aX" * 40_000 + "].sql",
        "[" + "z-aX" * 1022 + "].sql*",
        "[" * 4096,
        "[a]" * 1365,
        "*a" * 2048,
        "**/" * 1364 + "x/*",
    ],
    # Without short names, the names of the tests are too long for Windows.
    ids=["too-long", "ranges", "open", "closed", "star", "folders"],
)
def test_a_long_pattern_is_fast(tmp_path: Path, path: str) -> None:
    config = f'[sql]\noverrides = [{{ path = "{path}", dialect = "postgres" }}]\n'
    root = _write(tmp_path, {".chunkerrc": config, "a.sql": SQL})
    started = time.perf_counter()
    if len(path) > 4096 or path.endswith("["):
        message = "without its ]" if path.endswith("[") else "longer than 4096 char"
        with pytest.raises(ConfigurationError, match=message):
            SqlSetting().language(root / "a.sql")
    else:
        assert SqlSetting().language(root / "a.sql") == "sql"
    assert time.perf_counter() - started < 5


def test_many_patterns_with_many_folders_are_fast(tmp_path: Path) -> None:
    override = '{ path = "%s", dialect = "postgres" }'
    paths = ["**/" * 1300 + "x", "a/" * 2000 + "x"] * 250
    overrides = ", ".join(override % path for path in paths)
    _write(tmp_path, {".chunkerrc": f"[sql]\noverrides = [{overrides}]\n"})
    folder = tmp_path.joinpath(*["a"] * 20)
    setting = SqlSetting(tmp_path)
    started = time.perf_counter()
    for n in range(30):
        assert setting.language(folder / f"{n}.sql") == "sql"
    assert setting.language(folder / "x") == "postgres"
    assert time.perf_counter() - started < 5


def test_the_limit_of_a_pattern_is_exact(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def language(path: str) -> str:
        table = f'[sql]\noverrides = [{{ path = "{path}", dialect = "postgres" }}]'
        _write(tmp_path, {".chunkerrc": table})
        return SqlSetting(tmp_path).language(tmp_path / "a.sql")

    assert language("[" + "a" * 4090 + "].sql") == "postgres"
    # A pattern that is too long is not even looked at.
    monkeypatch.setattr(sql_setting, "_has_open_bracket", None)
    monkeypatch.setattr(sql_setting, "translate", None)
    with pytest.raises(ConfigurationError, match="override 1 .* longer than 4096"):
        language("[" + "a" * 4091 + "].sql")


def test_a_pattern_is_compiled_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    overrides = ", ".join(
        f'{{ path = "{"[a]" * 700}{n}", dialect = "postgres" }}' for n in range(600)
    )
    root = _write(tmp_path, {".chunkerrc": f"[sql]\noverrides = [{overrides}]\n"})
    compiled = []
    real = re.compile
    monkeypatch.setattr(re, "compile", lambda *a: compiled.append(1) or real(*a))
    setting = SqlSetting()
    for n in range(9):
        # As if the cache of `fnmatch` was too small. Its size depends on the version.
        fnmatch._compile_pattern.cache_clear()
        assert setting.language(root / f"{n}.sql") == "sql"
    assert setting.language(root / ("a" * 700 + "599")) == "postgres"
    assert len(compiled) == 600


def test_a_bracket_can_be_a_character(tmp_path: Path) -> None:
    config = "[sql]\noverrides = [{ path = 'x[[]1].sql', dialect = 'postgres' }]\n"
    root = _write(tmp_path, {".chunkerrc": config, "x[1].sql": SQL, "x1.sql": SQL})
    assert SqlSetting().language(root / "x[1].sql") == "postgres"
    assert SqlSetting().language(root / "x1.sql") == "sql"


# Wrong files

WRONG = [
    ("[sql]\ndialect = 'mysql'", "dialect of [sql] must be"),
    ("[sql]\ndialect = 'Postgres'", "not 'Postgres'"),
    ("[sql]\ndialect = ['postgres']", "not ['postgres']"),
    ("[sql]\ndialetc = 'postgres'", "unknown key 'dialetc'"),
    ("sql = 'postgres'", "[sql] must be a table"),
    ("[[sql]]\ndialect = 'postgres'", "[sql] must be a table"),
    ("[sql.overrides]\npath = '*'", "overrides in [sql] must be a list"),
    ("[sql]\noverrides = ['old/**']", "override 1 in [sql] must be a table"),
    ("[sql]\noverrides = [{dialect = 'generic'}]", "override 1 in [sql] has no path"),
    ("[sql]\noverrides = [{path = '*'}]", "override 1 in [sql] has no dialect"),
    (
        "[sql]\noverrides = [{path = '*', dialect = 'generic'}, {path = '*', dialect = 1}]",
        "dialect of override 2 in [sql] must be",
    ),
    (
        "[sql]\noverrides = [{path = '*', dialect = 'generic', glob = 1}]",
        "override 1 in [sql] has the unknown key 'glob'",
    ),
    *(
        (
            f"[sql]\noverrides = [{{path = {pattern}, dialect = 'generic'}}]",
            "path of override 1 in [sql] must be relative",
        )
        for pattern in (
            "1",
            "''",
            "'/old/**'",
            "'old/'",
            "'./old/**'",
            "'../old/**'",
            "'old**'",
            r"'old\*.sql'",
            f"'{'/' * 4096}'",
        )
    ),
    *(
        (
            f"[sql]\noverrides = [{{path = '{pattern}', dialect = 'generic'}}]",
            "path of override 1 in [sql] has a [ without its ]",
        )
        for pattern in ("a[", "[/]", "[]", "[!]", "[a][!", "x/[]a/**", "[" * 4096)
    ),
    ("[sql]\ndialect = postgres", "is not valid TOML"),
    ("[sql\ndialect = 'postgres'", "is not valid TOML"),
    ("a = 1\r\n  [ 'sql' ]\r\nb", "is not valid TOML"),
    ("[sql]\ndialect = 'postgres'\nx = " + "[" * 5000, "is not valid TOML"),
    ("[[sql.overrides]]\npath = ", "is not valid TOML"),
    (b"[sql]\ndialect = 'postgres' # \xff", "is not valid TOML"),
    (b"\xef\xbb\xbf[sql]\ndialect = 'postgres'", "is not valid TOML"),
    ("[sql]\ndialect = 'postgres'".encode("utf-16"), "is not valid TOML"),
]


@pytest.mark.parametrize(("config", "message"), WRONG)
def test_a_wrong_table_is_an_error_that_names_the_file(
    tmp_path: Path, config: str | bytes, message: str
) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": config, "db/a.sql": SQL, "b.py": ""})
    for options in ({}, {"incremental": True, "cache_dir": tmp_path / "cache"}):
        with pytest.raises(ConfigurationError) as caught:
            extract_boundary_ir(root, **options)
        assert message in str(caught.value)
        assert str(root / ".chunkerrc") in str(caught.value)
        assert len(str(caught.value)) < 400 + len(str(root))
    # Who needs no answer is not disturbed.
    extract_boundary_ir(root, "sql")
    extract_boundary_ir(root, "python")
    extract_boundary_ir(root, sql_dialect="generic")
    (root / "db/a.sql").unlink()
    extract_boundary_ir(root)


def test_every_entry_point_reports_a_wrong_table(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(repo)  # On Windows, VFSChunker reads only from the current drive.
    (repo / ".chunkerrc").write_text("[sql]\ndialect = 'mysql'\n")
    config = str((repo / ".chunkerrc").resolve())
    path = repo / "db/a.sql"
    for args in (
        ["boundary", repo],
        ["boundary", repo, "--incremental", "--cache-dir", repo.parent / "cache"],
        ["chunk", path, "-q"],
        ["batch", path, "-q"],
    ):
        result = CliRunner().invoke(app, [str(arg) for arg in args])
        assert result.exit_code == 1
        assert config in result.stderr
        assert "Traceback" not in result.output
    with pytest.MonkeyPatch.context() as patch:
        client = _api_client(repo, patch)
        for url, body in (
            ("/chunk/file", {"file_path": "db/a.sql"}),
            ("/graph/xref", {"paths": ["db/a.sql"]}),
        ):
            answer = client.post(url, json=body)
            assert answer.status_code == 400
            assert config in answer.json()["detail"]
    manager = PluginManager()
    manager.load_builtin_plugins()
    api = ZeroConfigAPI(
        UniversalLanguageRegistry(repo.parent, None, None, repo.parent / "cache")
    )
    for call in (
        lambda: extract_symbol_graph(repo),
        lambda: SemanticQuery(repo).find_symbols("f"),
        lambda: api.auto_chunk_file(path),
        lambda: manager.chunk_file(path),
        lambda: VFSChunker().chunk_file(str(path)),
        lambda: list(VFSChunker().chunk_directory(str(repo))),
        lambda: MultiLanguageProcessorImpl().process_mixed_file(str(path), ""),
        lambda: MultiLanguageProcessorImpl().detect_project_languages(str(repo)),
    ):
        with pytest.raises(ConfigurationError, match="dialect of"):
            call()


def test_an_error_that_is_raised_again_does_not_grow(tmp_path: Path) -> None:
    setting = SqlSetting(_write(tmp_path, {".chunkerrc": "[sql]\nx = 1"}))
    lengths = set()
    errors: list[ConfigurationError] = []
    for _ in range(3):
        with pytest.raises(ConfigurationError) as caught:
            setting.language(tmp_path / "a.sql")
        lengths.add(len(caught.traceback))
        errors.append(caught.value)
    assert len(lengths) == 1
    # Threads that share a setting must not share an error either.
    assert len(set(map(id, errors))) == 3
    assert len(set(map(str, errors))) == 1


@pytest.mark.parametrize("rest", [b" # \xff", b"\nx = " + b"[" * 5000])
def test_the_command_line_names_a_file_that_is_no_text_or_too_deep(
    repo: Path, rest: bytes
) -> None:
    (repo / ".chunkerrc").write_bytes(POSTGRES.encode().rstrip() + rest)
    config = str((repo / ".chunkerrc").resolve())
    for args in (["chunk"], ["batch", "-j", "1"]):
        command = [args[0], str(repo / "db/a.sql"), *args[1:]]
        result = CliRunner().invoke(app, command)
        assert result.exit_code == 1
        assert isinstance(result.exception, SystemExit)
        assert "is not valid TOML" in result.stderr
        assert config in result.stderr
        # Without a `.sql` file it is a warning, as for all files that are not TOML.
        command[1] = str(repo / "py/app.py")
        result = CliRunner().invoke(app, [*command, "-o", "jsonl"])
        assert result.exit_code == 0
        assert f"Failed to load config from {config}" in result.stderr
        assert json.loads(result.stdout)["language"] == "python"


def test_a_batch_goes_on_after_a_wrong_table(repo: Path) -> None:
    (repo / "own/.chunkerrc").write_text("[sql]\ndialect = 'mysql'\n")
    result = CliRunner().invoke(app, ["batch", str(repo), "-q", "-o", "jsonl"])
    assert result.exit_code == 1
    assert result.stderr.count("dialect of [sql] must be") == 1
    paths = {json.loads(line)["file_path"] for line in result.stdout.splitlines()}
    assert paths == {str(repo / name) for name in LANGUAGES if name != "own/f.sql"} | {
        str(repo / "py/app.py")
    }


@pytest.mark.parametrize(
    "config",
    [
        "min_chunk_size = ",
        "# [sql]\nx",
        "[sqlite]\nx",
        "[sql-lint]\nx",
        "[tool.sql]\nx",
        b"\xff\xfe",
        "x = " + "[" * 5000,
        "",
    ],
)
def test_a_wrong_file_without_the_table_changes_nothing(
    tmp_path: Path, config: str | bytes
) -> None:
    files = {".chunkerrc": POSTGRES, "db/.chunkerrc": config, "db/a.sql": SQL}
    root = _write(tmp_path, files)
    # The search goes on in the folder above.
    assert SqlSetting().language(root / "db/a.sql") == "postgres"
    (root / ".chunkerrc").unlink()
    assert SqlSetting(root).language(root / "db/a.sql") == "sql"


def test_only_a_regular_file_is_a_config(tmp_path: Path) -> None:
    root = _write(tmp_path, {"x/a.sql": SQL, "y/a.sql": SQL, "z/a.sql": SQL})
    (root / "x/.chunkerrc").mkdir()
    _link(root / "y/.chunkerrc", "nothing")
    if hasattr(os, "mkfifo"):
        # To open a named pipe would wait forever.
        os.mkfifo(root / "z/.chunkerrc")
    setting = SqlSetting(root)
    assert {setting.language(root / name / "a.sql") for name in "xyz"} == {"sql"}


def test_a_config_that_cannot_be_read_is_an_error(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: Any, *_args: Any, **_options: Any) -> int:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(os, "open", refuse)
    with pytest.raises(ConfigurationError, match="Cannot read.*Permission denied"):
        SqlSetting().language(repo / "db/a.sql")


# Cost


@pytest.fixture
def looked_at(monkeypatch: pytest.MonkeyPatch) -> Counter[Path]:
    """Count in which folders the setting is looked for."""
    folders: Counter[Path] = Counter()
    real = sql_setting._read_table

    def read_table(file: Path) -> Any:
        folders[file.parent] += 1
        return real(file)

    monkeypatch.setattr(sql_setting, "_read_table", read_table)
    return folders


def _rest_api_folder(repo: Path) -> None:
    paths = [str(path.relative_to(repo)) for path in repo.rglob("*.sql")]
    with pytest.MonkeyPatch.context() as patch:
        answer = _api_client(repo, patch).post("/graph/xref", json={"paths": paths})
    assert answer.status_code == 200


def _analyze(repo: Path) -> None:
    MultiLanguageProcessorImpl().detect_project_languages(str(repo))


@pytest.mark.parametrize("config", [None, POSTGRES, "[sql]\ndialect = 'mysql'\n"])
@pytest.mark.parametrize(
    "run",
    [
        *(_boundary, _symbol_graph, _semantic_query, _cli_batch, _virtual_folder),
        *(_analyze, _rest_api_folder),
    ],
)
def test_a_run_looks_at_each_folder_once(
    tmp_path: Path, looked_at: Counter[Path], run: Any, config: str | None
) -> None:
    files = {f"{folder}/{n}.sql": SQL for folder in ("a", "a/b", "c") for n in range(9)}
    root = _write(tmp_path / "repo", files | {"d/e.py": "", "py/app.py": "x = 1\n"})
    (root / ".git").mkdir()
    if config:
        (root / ".chunkerrc").write_text(config)
    try:
        run(root)
    except (ConfigurationError, AssertionError):
        assert config is not None
        assert "mysql" in config
    assert set(looked_at.values()) == {1}
    if config != WRONG[0][0] + "\n":
        assert set(looked_at) == {root, root / "a", root / "a/b", root / "c"}


def test_a_cached_run_looks_at_each_folder_once(
    repo: Path, looked_at: Counter[Path]
) -> None:
    for _ in range(2):
        extract_boundary_ir(repo, incremental=True, cache_dir=repo.parent / "cache")
        assert set(looked_at.values()) == {1}
        looked_at.clear()


def test_a_run_without_sql_files_looks_nowhere(
    tmp_path: Path, looked_at: Counter[Path]
) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": "[sql]\nx = 1", "a.py": "x = 1\n"})
    for run in (_boundary, _boundary_cached, extract_symbol_graph, _analyze):
        run(root)
    _cli("batch", root, "-q", "-o", "jsonl")
    assert not looked_at


# Boundary IR


def _same(root: Path, cache: Path, **options: Any) -> Any:
    """Return the Boundary IR, after a check that a cache does not change it."""
    plain = dumps_boundary_ir(extract_boundary_ir(root, **options))
    for _ in range(2):
        cached = extract_boundary_ir(root, incremental=True, cache_dir=cache, **options)
        assert dumps_boundary_ir(cached) == plain
    ir = json.loads(plain)
    jsonschema = pytest.importorskip("jsonschema")
    schema = Path(adapter.__file__).with_name("boundary_ir.schema.json")
    jsonschema.Draft202012Validator(json.loads(schema.read_text())).validate(ir)
    return ir


def test_a_damaged_index_does_not_lose_the_edges_of_a_cached_file(
    repo: Path,
) -> None:
    cache = repo.parent / "cache"
    (repo / "db/a.sql").write_text(
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS $$ SELECT g() FROM t $$;"
    )
    edges = [edge["type"] for edge in _same(repo, cache)["edges"]]
    assert {"reads", "calls"} <= set(edges)
    (index,) = cache.rglob("index.json")
    content = json.loads(index.read_text())
    hashes = content["content_hashes"]
    good = dict(hashes)
    hashes.update(dict.fromkeys(hashes, "sha1:0"))
    index.write_text(json.dumps(content))
    _same(repo, cache)
    assert json.loads(index.read_text())["content_hashes"] == good


@pytest.mark.parametrize("call_resolution", ["name", "imports"])
def test_a_cache_follows_every_change_of_the_setting(
    repo: Path, call_resolution: str
) -> None:
    def check(**expected: Any) -> Any:
        ir = _same(repo, repo.parent / "cache", call_resolution=call_resolution)
        assert _of_ir(ir) == {**LANGUAGES, **expected.pop("changed", {})}
        assert ir["run"].get("sql", {}).get("files") == expected["files"]
        return ir

    both = [".chunkerrc", "own/.chunkerrc"]
    first = check(files=both)
    config = repo / ".chunkerrc"
    text = config.read_text()
    # The pattern
    config.write_text(text.replace("lite/**/pg_*", "lite/c"))
    changed = {"lite/c.sql": "postgres", "lite/x/pg_e.sql": "sql"}
    check(changed=changed, files=both)
    # The dialect
    config.write_text(text.replace('"postgres"', '"generic"', 1))
    generic = dict.fromkeys(LANGUAGES, "sql")
    check(changed={**generic, "lite/x/pg_e.sql": "postgres"}, files=both)
    # A new file in a folder
    config.write_text(text)
    (repo / "db/.chunkerrc").write_text(GENERIC)
    changed = {"db/a.sql": "sql", "db/deep/b.SQL": "sql"}
    check(changed=changed, files=[".chunkerrc", "db/.chunkerrc", "own/.chunkerrc"])
    # No file
    (repo / "db/.chunkerrc").unlink()
    (repo / "own/.chunkerrc").unlink()
    config.unlink()
    check(changed=generic, files=None)
    # And as at first
    _write(repo, {name: FILES[name] for name in both})
    assert check(files=both) == first


@pytest.mark.skipif(os.name == "nt", reason="a name cannot have a backslash")
@pytest.mark.parametrize("dialects", ["pp", "pg", "gp", "gg"])
def test_two_files_with_one_path_give_the_same_result_each_time(
    tmp_path: Path, dialects: str
) -> None:
    names = {"p": "postgres", "g": "generic"}
    folder, top = (names[letter] for letter in dialects)
    config = f"""
        [sql]
        dialect = "{top}"
        overrides = [{{ path = "db/**", dialect = "{folder}" }}]
    """
    files = {".chunkerrc": config, "db/a.sql": SQL, "db\\a.sql": "SELECT 1;\n"}
    root = _write(tmp_path / "r", files)
    runs = [
        extract_boundary_ir(root, incremental=True, cache_dir=tmp_path / "cache")
        for _ in range(4)
    ]
    # Only the last file is in it, a limit that all languages have.
    language = {"postgres": "postgres", "generic": "sql"}[top]
    assert [item["language"] for item in runs[0]["files"]] == [language]
    assert len({dumps_boundary_ir(ir) for ir in runs}) == 1


@pytest.mark.skipif(os.name == "nt", reason="a name cannot have a backslash")
def test_a_wrong_table_of_either_file_with_one_path_is_an_error(tmp_path: Path) -> None:
    wrong = "[sql]\ndialect = 'mysql'\n"
    files = {"db/.chunkerrc": wrong, "db/a.sql": "SELECT 1;", "db\\a.sql": "SELECT 1;"}
    root = _write(tmp_path / "r", files)
    options: Any = {"incremental": True, "cache_dir": tmp_path / "cache"}
    for run in ({}, options, options):
        with pytest.raises(ConfigurationError, match="dialect of"):
            extract_boundary_ir(root, **run)
    # Both ways also name the same tables if there is nothing wrong.
    (root / "db/.chunkerrc").write_text(POSTGRES)
    for run in ({}, options, options):
        used = extract_boundary_ir(root, **run)["run"]["sql"]
        assert used == {"source": "config", "files": ["db/.chunkerrc"]}


def test_a_new_setting_changes_only_the_records_of_its_files(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    written = []
    real = adapter.save_cache_record

    def save(cache_root: Path, record: Any) -> None:
        written.append(record.path)
        real(cache_root, record)

    monkeypatch.setattr(adapter, "save_cache_record", save)

    def run() -> list[str]:
        written.clear()
        extract_boundary_ir(repo, incremental=True, cache_dir=repo.parent / "cache")
        return sorted(written)

    assert run() == sorted([*LANGUAGES, "py/app.py"])
    assert run() == []
    (repo / "filter/.chunkerrc").write_text(GENERIC)
    assert run() == ["filter/g.sql"]
    assert run() == []


def test_postgresql_files_do_not_change_the_rest_of_a_run(repo: Path) -> None:
    ir = _same(repo, repo.parent / "cache")
    edges = {(edge["type"], edge["reference"]): edge for edge in ir["edges"]}
    assert edges["reads", "t"]["resolution"] == "unresolved"
    # The function `f` of a PostgreSQL file is no target of a call in Python.
    assert edges["calls", "f"]["resolution"] == "unresolved"
    assert "postgres" in ir["run"]["grammars"]

    def python(ir: Any) -> Any:
        return [node for node in ir["nodes"] if node["language"] == "python"]

    assert python(ir)
    assert python(ir) == python(extract_boundary_ir(repo, "python"))
    # A file gets the same nodes as if the language was named.
    named = extract_boundary_ir(repo, "postgres")
    path = "db/a.sql"
    assert [node for node in ir["nodes"] if node["path"] == path] == [
        node for node in named["nodes"] if node["path"] == path
    ]


def test_an_explicit_dialect_turns_the_search_off(
    repo: Path, looked_at: Counter[Path]
) -> None:
    (repo / "own/.chunkerrc").write_text("[sql]\ndialect = 'mysql'\n")
    for dialect, language in (("postgres", "postgres"), ("generic", "sql")):
        ir = _same(repo, repo.parent / "cache", sql_dialect=dialect)
        assert _of_ir(ir) == dict.fromkeys(LANGUAGES, language)
        assert ir["run"]["sql"] == {"source": "explicit", "dialect": dialect}
    assert not looked_at
    for dialect in ("mysql", "sql", ""):
        with pytest.raises(ValueError, match="Unsupported sql_dialect"):
            extract_boundary_ir(repo, sql_dialect=dialect)


def test_how_the_dialect_was_set_is_not_in_the_digest(tmp_path: Path) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": POSTGRES, "a.sql": SQL})
    config = extract_boundary_ir(root)
    explicit = extract_boundary_ir(root, sql_dialect="postgres")
    assert config["run"]["sql"] != explicit["run"]["sql"]
    assert parity_digest(config) == parity_digest(explicit)
    generic = extract_boundary_ir(root, sql_dialect="generic")
    assert parity_digest(generic) != parity_digest(config)
    (root / ".chunkerrc").unlink()
    none = extract_boundary_ir(root)
    assert "sql" not in none["run"]
    assert parity_digest(none) == parity_digest(generic)


def test_a_cached_run_keeps_the_bytes_of_one_file(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alive = 0
    most = []
    real = adapter._read_postgres

    class Source(bytes):
        def __del__(self) -> None:
            nonlocal alive
            alive -= 1

    def read(path: Path) -> Any:
        nonlocal alive
        alive += 1
        most.append(alive)
        return Source(real(path))

    monkeypatch.setattr(adapter, "_read_postgres", read)
    for _ in range(2):
        most.clear()
        extract_boundary_ir(repo, incremental=True, cache_dir=repo.parent / "cache")
        assert len(most) == list(LANGUAGES.values()).count("postgres")
        # The file before is freed when the next one was read.
        assert max(most) <= 2


def test_a_folder_without_files_is_an_error_as_before(tmp_path: Path) -> None:
    root = _write(tmp_path / "r", {".chunkerrc": POSTGRES})
    ir = _same(root, tmp_path / "cache")
    assert [item["code"] for item in ir["diagnostics"]] == ["boundary.graph_error"]
