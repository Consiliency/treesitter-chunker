"""TypeScript and TSX come from chunker's own grammar package (#1017)."""

from __future__ import annotations

import sys
import tomllib
from collections import Counter
from dataclasses import asdict, replace
from importlib.metadata import PackageNotFoundError
from pathlib import Path
from types import SimpleNamespace

import pytest
import tree_sitter_language_pack as pack

from chunker import chunk_file, chunk_text, get_parser
from chunker import parser as parser_module
from chunker._internal import language_pack
from chunker._internal import registry as registry_module
from chunker._internal.cache import ASTCache, chunk_cache_identity
from chunker.auto import ZeroConfigAPI
from chunker.boundary import extract_boundary_ir
from chunker.exceptions import LanguageNotFoundError, ParserInitError
from chunker.grammar.registry import UniversalLanguageRegistry
from chunker.parallel import chunk_files_parallel
from chunker.streaming import chunk_file_streaming

PIN = "treesitter-chunker-typescript-grammar==0.2.0"
MODULE = "treesitter_chunker_typescript_grammar"
DIALECTS = [("typescript", "ts"), ("tsx", "tsx")]
# Each statement, and the function it calls.
FORMS = {
    "import-type": ('f<typeof import("x")>()', "f"),
    "import-type-with-argument": ('f<typeof import("x")>("y")', "f"),
    "import-type-array": ('f<import("x").T[]>("y")', "f"),
    "generic-import-type": ('f<import("x").T<U>>("y")', "f"),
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
    path.write_bytes(source.encode())  # Windows text mode would change the offsets.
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


def test_tsx_with_bare_ampersands_keeps_calls_in_boundary_ir(tmp_path):
    path = tmp_path / "view.tsx"
    path.write_text(
        'export function view() { return <b title="?q=a&view=b">A & B {load()}</b>; }',
        encoding="utf-8",
    )

    ir = extract_boundary_ir(tmp_path, "tsx")

    assert [item["status"] for item in ir["files"]] == ["parsed"]
    assert ir["diagnostics"] == []
    assert [edge["target"] for edge in ir["edges"] if edge["type"] == "calls"] == [
        "load"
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
            | {"grammar_source": source.replace("0.2.0", "0.1.0")},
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


def set_version(monkeypatch, language, found):
    """Give the package of one language another version, or an error."""
    real = registry_module.version

    def version(name):
        if name != language_pack.REQUIRED_GRAMMARS[language].distribution:
            return real(name)
        if isinstance(found, Exception):
            raise found
        return found

    monkeypatch.setattr(registry_module, "version", version)


def new_api(tmp_path):
    return ZeroConfigAPI(
        UniversalLanguageRegistry(
            tmp_path / "missing.so", None, None, tmp_path / "grammar-cache"
        )
    )


@pytest.mark.parametrize("language", ["typescript", "tsx", "python", "javascript"])
@pytest.mark.parametrize(
    "found",
    [
        None,
        "",
        "None",
        PackageNotFoundError("gone"),
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
    ],
    ids=["missing", "empty", "not-a-version", "no-distribution", "damaged"],
)
def test_a_package_without_a_valid_version_gives_no_identity(
    tmp_path, monkeypatch, language, found
):
    set_version(monkeypatch, language, found)
    for use in (
        parser_module.get_language_info,
        get_parser,
        chunk_cache_identity,
        new_api(tmp_path).registry.get_parser,
    ):
        with pytest.raises(ParserInitError, match="no valid version in its metadata"):
            use(language)


def test_damaged_metadata_is_an_error_for_that_language_only(tmp_path, monkeypatch):
    set_version(
        monkeypatch,
        "typescript",
        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte"),
    )
    (tmp_path / "app.ts").write_text("const a = 1;\n", encoding="utf-8")
    (tmp_path / "app.py").write_text("def f():\n    pass\n", encoding="utf-8")

    ir = extract_boundary_ir(
        tmp_path, incremental=True, cache_dir=tmp_path / ".cache", fail_fast=False
    )
    status = {item["path"]: item["status"] for item in ir["files"]}
    assert status == {"app.py": "parsed", "app.ts": "error"}
    result = new_api(tmp_path).chunk_text("const a = 1;\n", "typescript")
    assert result.metadata["fallback_reason"] == "tree_sitter_failed"


@pytest.mark.parametrize("language", ["typescript", "tsx", "python", "javascript"])
@pytest.mark.parametrize(
    "damage",
    [None, "import no_such_native_part", "def broken(:", "raise OSError('damaged')"],
    ids=["missing", "part-missing", "syntax-error", "os-error"],
)
def test_required_grammars_do_not_need_the_language_pack(
    tmp_path, monkeypatch, caplog, language, damage
):
    caplog.set_level("WARNING", logger=language_pack.__name__)
    if damage is None:
        monkeypatch.setitem(sys.modules, "tree_sitter_language_pack", None)
    else:
        broken = tmp_path / "site"
        broken.mkdir()
        (broken / "tree_sitter_language_pack.py").write_text(damage, encoding="utf-8")
        monkeypatch.syspath_prepend(broken)
        monkeypatch.delitem(sys.modules, "tree_sitter_language_pack")
    monkeypatch.setattr(language_pack, "_pack_available", None)
    monkeypatch.setattr(language_pack, "_pack_module", None)

    assert parser_module.get_language_info(language).capabilities["grammar_source"]
    assert language in parser_module.list_languages()
    assert get_parser(language).parse(b"f()").root_node.has_error is False
    source = tmp_path / "src"
    source.mkdir()
    (source / "app.ts").write_text("function f() {}\n", encoding="utf-8")
    ir = extract_boundary_ir(
        source, incremental=True, cache_dir=tmp_path / ".cache", fail_fast=True
    )
    assert [item["status"] for item in ir["files"]] == ["parsed"]
    with pytest.raises(LanguageNotFoundError):
        get_parser("rust")
    warned = "tree-sitter-language-pack could not be imported" in caplog.text
    assert warned is (damage is not None)


def test_required_grammars_match_the_declared_dependencies():
    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    declared = set(project["project"]["dependencies"])
    for grammar in language_pack.REQUIRED_GRAMMARS.values():
        assert f"{grammar.distribution}=={grammar.version}" in declared
