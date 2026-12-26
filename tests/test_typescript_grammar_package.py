"""TypeScript and TSX come from chunker's own grammar package (#1017)."""

from __future__ import annotations

import sys
import tomllib
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import tree_sitter_language_pack as pack

from chunker import chunk_file, chunk_text, get_parser
from chunker import parser as parser_module
from chunker._internal import registry as registry_module
from chunker._internal.cache import ASTCache, chunk_cache_identity
from chunker.boundary import extract_boundary_ir
from chunker.exceptions import ParserInitError
from chunker.parallel import chunk_files_parallel
from chunker.streaming import chunk_file_streaming

PIN = "treesitter-chunker-typescript-grammar==0.1.0"
MODULE = "treesitter_chunker_typescript_grammar"
DIALECTS = [("typescript", "ts"), ("tsx", "tsx")]
# Each statement, and the function it calls.
FORMS = {
    "import-type": ('f<typeof import("x")>()', "f"),
    "import-type-with-argument": ('f<typeof import("x")>("y")', "f"),
    "template-array-type": ("tx<Row[]>`select 1`", "tx"),
    "template-plain-type": ("tx<Row>`select 1`", "tx"),
}
SOURCE = """export function first() {{
  const a = {form};
  return a;
}}
export function second() {{
  return 2;
}}
"""


@pytest.fixture(autouse=True)
def fresh_parser_state(monkeypatch, tmp_path):
    """Use a new registry without local grammars, and no pack grammar."""
    state = parser_module._ParserState()
    state.default_library_path = tmp_path / "missing" / "languages.so"
    monkeypatch.setattr(parser_module, "_state", state)
    monkeypatch.setattr(state, "_user_config_pins", lambda path: ({}, None))

    def no_pack(*args, **kwargs):
        pytest.fail("language pack used for a required grammar")

    monkeypatch.setattr(pack, "get_language", no_pack)
    monkeypatch.setattr(pack, "get_parser", no_pack)


@pytest.mark.parametrize(("language", "suffix"), DIALECTS)
@pytest.mark.parametrize("form", FORMS)
def test_issue_forms_are_calls_in_chunks(tmp_path, language, suffix, form):
    code, called = FORMS[form]
    source = SOURCE.format(form=code)
    assert not get_parser(language).parse(source.encode()).root_node.has_error

    chunks = chunk_text(source, language=language)
    assert Counter(chunk.node_type for chunk in chunks) == {
        "export_statement": 2,
        "function_declaration": 2,
        "variable_declarator": 1,
    }
    for chunk in chunks:
        inside_first = chunk.start_line <= 4
        assert (chunk.metadata or {}).get("calls") == (
            [called] if inside_first else None
        ), chunk

    path = tmp_path / f"app.{suffix}"
    path.write_text(source, encoding="utf-8")
    spans = [(chunk.node_type, chunk.byte_start, chunk.byte_end) for chunk in chunks]
    streamed = chunk_file_streaming(path, language)
    assert sorted(
        (chunk.node_type, chunk.byte_start, chunk.byte_end) for chunk in streamed
    ) == sorted(spans)


@pytest.mark.parametrize(("language", "suffix"), DIALECTS)
@pytest.mark.parametrize("form", FORMS)
def test_issue_forms_are_calls_in_boundary_ir(tmp_path, language, suffix, form):
    code, called = FORMS[form]
    (tmp_path / f"app.{suffix}").write_text(SOURCE.format(form=code), encoding="utf-8")

    ir = extract_boundary_ir(tmp_path, language)

    assert [item["status"] for item in ir["files"]] == ["parsed"]
    assert ir["diagnostics"] == []
    assert [edge["target"] for edge in ir["edges"] if edge["type"] == "calls"] == [
        called
    ]


@pytest.mark.parametrize("language", ["typescript", "tsx"])
def test_forms_that_parsed_without_an_error_but_were_misread(language):
    arrow = "(tx) => tx<Row[]>`select 1`"
    chunks = chunk_text(f"const r = run({arrow});\n", language=language)
    assert [c.content for c in chunks if c.node_type == "arrow_function"] == [arrow]

    [chunk] = chunk_text("const x = d as a.b.C<D>;\n", language=language)
    assert {"C", "D"} <= set(chunk.dependencies)


@pytest.mark.parametrize(("language", "suffix"), DIALECTS)
def test_worker_processes_use_the_package(tmp_path, language, suffix):
    paths = []
    for index, (code, _) in enumerate(FORMS.values()):
        path = tmp_path / f"app{index}.{suffix}"
        path.write_text(SOURCE.format(form=code), encoding="utf-8")
        paths.append(path)

    results = chunk_files_parallel(paths, language, num_workers=2, use_cache=False)

    for path, (_, called) in zip(paths, FORMS.values(), strict=True):
        calls = [(chunk.metadata or {}).get("calls") for chunk in results[path]]
        assert calls.count([called]) == 3, path


@pytest.mark.parametrize(("language", "suffix"), DIALECTS)
def test_grammar_identity_separates_cached_chunks(
    tmp_path, monkeypatch, language, suffix
):
    source = "official:" + PIN.replace("==", "@")
    info = parser_module.get_language_info(language)
    assert info.capabilities["grammar_source"] == source
    current = chunk_cache_identity(language)
    assert current is not None

    path = tmp_path / f"app.{suffix}"
    path.write_text(SOURCE.format(form="f()"), encoding="utf-8")
    fresh = chunk_file(path, language)
    cache = ASTCache(cache_dir=tmp_path / "cache")
    real_info = parser_module.get_language_info

    def older_package(name):
        metadata = real_info(name)
        return replace(
            metadata,
            capabilities=metadata.capabilities
            | {"grammar_source": source.replace("0.1.0", "0.0.9")},
        )

    with monkeypatch.context() as patch:
        patch.setattr(parser_module, "get_language_info", older_package)
        assert chunk_cache_identity(language) not in {None, current}
        stale = [replace(chunk, content="stale") for chunk in fresh]
        assert cache.cache_chunks(path, language, stale)
        assert cache.get_cached_chunks(path, language) == stale

    assert cache.get_cached_chunks(path, language) is None
    assert cache.cache_chunks(path, language, fresh)
    served = cache.get_cached_chunks(path, language)
    assert served is not None
    assert [asdict(chunk) for chunk in served] == [asdict(chunk) for chunk in fresh]


@pytest.mark.parametrize(("language", "suffix"), DIALECTS)
def test_missing_package_is_a_clear_error(tmp_path, monkeypatch, language, suffix):
    # None in sys.modules makes the import fail as it does without the package.
    monkeypatch.setitem(sys.modules, MODULE, None)
    path = tmp_path / f"app.{suffix}"
    path.write_text("export function first() {}\n", encoding="utf-8")

    for use in (
        lambda: chunk_text("const a = 1;", language=language),
        lambda: chunk_file(path, language),
        lambda: get_parser(language),
        lambda: parser_module.get_language_info(language),
        lambda: extract_boundary_ir(tmp_path, language, fail_fast=True),
    ):
        with pytest.raises(ParserInitError, match=PIN) as caught:
            use()
        assert "Reinstall the declared grammar distribution" in str(caught.value)

    ir = extract_boundary_ir(tmp_path, language)
    assert [item["status"] for item in ir["files"]] == ["error"]
    assert ir["nodes"] == []
    assert "boundary.parse_error" in {item["code"] for item in ir["diagnostics"]}


@pytest.mark.parametrize("error", [SyntaxError("bad"), RuntimeError("bad")])
def test_a_package_that_fails_in_any_way_is_a_clear_error(tmp_path, monkeypatch, error):
    def broken():
        raise error

    monkeypatch.setitem(
        sys.modules, MODULE, SimpleNamespace(language_typescript=broken)
    )
    (tmp_path / "app.ts").write_text("const a = 1;\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("def f():\n    pass\n", encoding="utf-8")

    with pytest.raises(ParserInitError, match=PIN):
        parser_module.get_language_info("typescript")
    ir = extract_boundary_ir(
        tmp_path, incremental=True, cache_dir=tmp_path / ".cache", fail_fast=False
    )
    status = {item["path"]: item["status"] for item in ir["files"]}
    assert status == {"app.py": "parsed", "app.ts": "error"}


@pytest.mark.parametrize("language", ["typescript", "tsx", "python", "javascript"])
def test_a_package_without_a_version_gives_no_identity(monkeypatch, language):
    monkeypatch.setattr(registry_module, "version", lambda name: None)
    with pytest.raises(ParserInitError, match="has no version in its metadata"):
        parser_module.get_language_info(language)


def test_required_grammars_match_the_declared_dependencies():
    from chunker._internal.language_pack import REQUIRED_GRAMMARS

    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    declared = set(project["project"]["dependencies"])
    for grammar in REQUIRED_GRAMMARS.values():
        assert f"{grammar.distribution}=={grammar.version}" in declared
