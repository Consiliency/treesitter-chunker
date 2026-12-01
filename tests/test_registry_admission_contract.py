"""Registry discovery, package supplier and parse-path pins (treesitter-chunker#362).

ADMIT SL-reg: R1-R4 load a local grammar only under its own pin (through an
admitted private copy) or when it is a RECORD-verified file of our own wheel;
``chunker.parser`` reads the user-config pin file once; a defective file grants
no local trust; and the on-demand fetch-and-build is retired (F1).

Native checks use real grammars compiled from ``packages/baml-grammar/src``
with the exported symbol renamed, so the registry (not the BAML companion)
resolves them. Pin-file locations are isolated: subprocess tests set ``HOME``,
``USERPROFILE``, ``APPDATA`` and ``XDG_CONFIG_HOME``; in-process tests redirect
``Path.home()`` and set ``APPDATA`` and ``XDG_CONFIG_HOME``.
"""

from __future__ import annotations

import base64
import ctypes
import json
import os
import platform
import subprocess
import sys
import textwrap
from hashlib import sha256
from importlib.metadata import PathDistribution
from pathlib import Path

import pytest
from tree_sitter import Parser

from chunker._internal import package_supplier
from chunker._internal import registry as registry_module
from chunker._internal.registry import LanguageRegistry, default_library_path
from chunker._internal.trusted_artifacts import (
    TRUSTED_ARTIFACTS_SCHEMA,
    user_config_pin_path,
)
from chunker.exceptions import LanguageNotFoundError
from tests.test_compiled_grammar_analysis_contract import (
    FIXTURE,
    SOURCE,
    _compile_probe_fixture,
)
from tests.native_policy import skip_policy_error, skip_policy_subprocess

pytestmark = pytest.mark.usefixtures(
    "native_policy_environment", "registry_policy_load"
)


@pytest.fixture
def registry_policy_load(monkeypatch):
    real = registry_module.ctypes.CDLL

    def load(*args, **kwargs):
        try:
            return real(*args, **kwargs)
        except OSError as error:
            skip_policy_error(error)
            raise

    monkeypatch.setattr(registry_module.ctypes, "CDLL", load)


ROOT = Path(__file__).resolve().parents[1]
SUFFIX = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
LANGUAGE = "admitfixture"
SAMPLE = FIXTURE.read_bytes()


def require(condition: object, name: str) -> None:
    if not condition:
        raise AssertionError(name)


def _renamed_source(directory: Path, language: str) -> Path:
    unit = directory / f"{language}.c"
    unit.write_text(
        f'#define tree_sitter_baml tree_sitter_{language}\n#include "parser.c"\n',
        encoding="utf-8",
    )
    return unit


def _build(directory: Path, languages: list[str], name: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    sources = [_renamed_source(directory, language) for language in languages]
    library = _compile_probe_fixture(directory, sources)
    target = directory / f"{name}{SUFFIX}"
    library.replace(target)
    return target


@pytest.fixture(scope="module")
def fixture_library(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    return _build(tmp_path_factory.mktemp("single"), [LANGUAGE], LANGUAGE).read_bytes()


@pytest.fixture(scope="module")
def combined_library(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    return _build(
        tmp_path_factory.mktemp("combined"), ["alpha", "beta"], "languages"
    ).read_bytes()


# The native CI fixtures are ordinary 64-bit system linker outputs. PE and
# other architectures deliberately get parsing with cache bypass.
_CACHEABLE_FIXTURE = sys.platform in {
    "linux",
    "darwin",
} and platform.machine().lower() in {
    "x86_64",
    "aarch64",
    "arm64",
}


def _expected_source(data: bytes) -> str | None:
    return f"custom:sha256:{sha256(data).hexdigest()}" if _CACHEABLE_FIXTURE else None


def _pin(data: bytes) -> dict[str, str]:
    return {"sha256": sha256(data).hexdigest()}


def _document(artifacts: dict[str, object]) -> str:
    return json.dumps({"schema": TRUSTED_ARTIFACTS_SCHEMA, "artifacts": artifacts})


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    home = tmp_path / "home"
    home.mkdir()
    env = {
        "HOME": str(home),
        "USERPROFILE": str(home),
        "APPDATA": str(home / "AppData" / "Roaming"),
        "XDG_CONFIG_HOME": str(home / "xdg"),
    }
    # In-process: redirect Path.home() and set APPDATA/XDG_CONFIG_HOME, but
    # leave the process HOME/USERPROFILE alone (on Windows the language-pack's
    # native cache lookup breaks for the rest of the process otherwise).
    # Subprocess tests receive all four in ``env``.
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("APPDATA", env["APPDATA"])
    monkeypatch.setenv("XDG_CONFIG_HOME", env["XDG_CONFIG_HOME"])
    monkeypatch.delenv("CHUNKER_GRAMMAR_BUILD_DIR", raising=False)
    package_supplier._package_grammar_records.cache_clear()
    return env


def _write_config(text: str) -> Path:
    path = user_config_pin_path()
    assert path is not None
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _record_loads(monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    loads: list[Path] = []
    real = registry_module.ctypes.CDLL

    def recording(name, *args, **kwargs):
        loads.append(Path(name))
        return real(name, *args, **kwargs)

    monkeypatch.setattr(registry_module.ctypes, "CDLL", recording)
    return loads


def _parses(language) -> bool:
    tree = Parser(language).parse(SAMPLE)
    return tree.root_node is not None and not tree.root_node.has_error


# --- parse path (chunker.parser) in a fresh process ---------------------------------

PARSE_SCRIPT = textwrap.dedent(
    """
    import json, sys
    from chunker.grammar import integrity
    from chunker.grammar._native_policy import is_application_control_error
    from chunker._internal import registry as registry_module
    real_probe = integrity.probe_native_grammar
    real_load = registry_module.ctypes.CDLL
    def probe(*args, **kwargs):
        result = real_probe(*args, **kwargs)
        if result.reason == 'policy_blocked':
            print(json.dumps({'schema': 'native_test.policy_result.v1', 'reason': 'policy_blocked'}), flush=True)
            raise SystemExit(77)
        return result
    def load(*args, **kwargs):
        try:
            return real_load(*args, **kwargs)
        except OSError as error:
            if is_application_control_error(error):
                print(json.dumps({'schema': 'native_test.policy.v1', 'winerror': error.winerror}), flush=True)
                raise SystemExit(77)
            raise
    integrity.probe_native_grammar = probe
    registry_module.ctypes.CDLL = load
    from chunker.parser import get_parser, acquire_parser
    out = {}
    for name in sys.argv[2:]:
        try:
            parser = get_parser(name)
            tree = parser.parse(open(sys.argv[1], "rb").read() if name != "python" else b"x = 1\\n")
            out[name] = {"ok": not tree.root_node.has_error}
        except Exception as error:
            out[name] = {"error": type(error).__name__, "message": str(error)}
    print(json.dumps(out))
    """
)


def _parse_in_process(isolated, build_dir: Path, cwd: Path, *languages: str):
    env = {**os.environ, **isolated, "CHUNKER_GRAMMAR_BUILD_DIR": str(build_dir)}
    # The child imports this checkout, not whichever one an editable install
    # points at.
    env["PYTHONPATH"] = str(ROOT)
    completed = subprocess.run(
        [sys.executable, "-c", PARSE_SCRIPT, str(FIXTURE), *languages],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        check=False,
    )
    skip_policy_subprocess(completed)
    require(completed.returncode == 0, f"child failed {completed.stderr}")
    return json.loads(completed.stdout.strip().splitlines()[-1]), completed.stderr


def test_pinned_local_grammar_parses_through_get_parser(
    isolated, tmp_path, fixture_library
):
    build = tmp_path / "build"
    build.mkdir()
    (build / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    _write_config(_document({LANGUAGE: _pin(fixture_library)}))
    result, _ = _parse_in_process(isolated, build, tmp_path, LANGUAGE, "python")
    require(result[LANGUAGE] == {"ok": True}, f"pinned fixture parses {result}")
    require(result["python"] == {"ok": True}, f"official python {result}")


def test_unpinned_local_grammar_is_ignored_by_get_parser(
    isolated, tmp_path, fixture_library
):
    build = tmp_path / "build"
    build.mkdir()
    candidate = build / f"{LANGUAGE}{SUFFIX}"
    candidate.write_bytes(fixture_library)
    result, _ = _parse_in_process(isolated, build, tmp_path, LANGUAGE)
    outcome = result[LANGUAGE]
    require(outcome.get("error") == "LanguageNotFoundError", f"ignored {outcome}")
    require(str(candidate) in outcome["message"], "names the candidate")
    require("untrusted" in outcome["message"], f"names the cause {outcome}")


def test_defective_config_keeps_package_grammars_and_names_the_defect(
    isolated, tmp_path, fixture_library
):
    build = tmp_path / "build"
    build.mkdir()
    (build / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    config = _write_config("{broken")
    result, stderr = _parse_in_process(isolated, build, tmp_path, "python", LANGUAGE)
    require(result["python"] == {"ok": True}, f"package-supplied grammar {result}")
    outcome = result[LANGUAGE]
    require(outcome.get("error") == "LanguageNotFoundError", f"untrusted {outcome}")
    require(
        str(config) in outcome["message"] and "not valid JSON" in outcome["message"],
        f"error names file and defect {outcome}",
    )
    require(stderr.count("grants no local trust") == 1, f"one warning {stderr!r}")


def test_on_demand_fetch_and_build_is_retired(isolated, tmp_path, monkeypatch):
    """F1: a miss raises without cloning or compiling (wasm has a source URL)."""
    sources = json.loads((ROOT / "config" / "grammar_sources.json").read_text("utf-8"))
    require("wasm" in sources, "the probe language has a configured source")
    from chunker import parser as parser_module
    from chunker.grammar import manager as manager_module

    constructed = []
    monkeypatch.setattr(
        manager_module,
        "TreeSitterGrammarManager",
        lambda *args, **kwargs: constructed.append(args) or pytest.fail("built"),
    )
    state = parser_module._ParserState()
    state.default_library_path = tmp_path / f"missing{SUFFIX}"
    monkeypatch.setattr(parser_module, "_state", state)
    monkeypatch.chdir(tmp_path)
    for call in (parser_module.get_parser, parser_module.acquire_parser):
        with pytest.raises(LanguageNotFoundError):
            call("wasm")
    require(constructed == [], "no grammar manager")
    require(not (tmp_path / "grammars").exists(), "nothing cloned into cwd")
    require(not (tmp_path / "build").exists(), "nothing built into cwd")


# --- registry discovery under pins ------------------------------------------------


def test_registry_constructor_never_reads_config(
    isolated, tmp_path, fixture_library, monkeypatch
):
    build = tmp_path / "build"
    build.mkdir()
    candidate = build / f"{LANGUAGE}{SUFFIX}"
    candidate.write_bytes(fixture_library)
    _write_config(_document({LANGUAGE: _pin(fixture_library)}))
    loads = _record_loads(monkeypatch)
    for pins in (None, {}):
        registry = LanguageRegistry(build / f"missing{SUFFIX}", trusted_artifacts=pins)
        with pytest.raises(LanguageNotFoundError) as caught:
            registry.get_language(LANGUAGE)
        require("untrusted" in str(caught.value), f"{pins!r}: {caught.value}")
    require(loads == [], f"nothing loaded {loads}")


def test_pinned_individual_library_loads_only_its_admitted_copy(
    isolated, tmp_path, fixture_library, monkeypatch
):
    build = tmp_path / "build"
    build.mkdir()
    candidate = build / f"{LANGUAGE}{SUFFIX}"
    candidate.write_bytes(fixture_library)
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(
        build / f"missing{SUFFIX}",
        trusted_artifacts={LANGUAGE: _pin(fixture_library)},
    )
    require(_parses(registry.get_language(LANGUAGE)), "pinned fixture parses")
    require(loads, "a library was loaded")
    require(candidate not in loads, f"candidate never mapped {loads}")
    require(
        all(path.parent.name.startswith("chunker-admitted-") for path in loads),
        f"only admitted copies {loads}",
    )
    require(
        all(path.read_bytes() == fixture_library for path in loads), "approved bytes"
    )


@pytest.mark.parametrize("route", ["validation", "individual", "combined"])
def test_language_construction_failure_requires_a_fresh_probe(
    isolated, tmp_path, fixture_library, monkeypatch, route
):
    from chunker._internal import native_admission
    from chunker._internal import registry as registry_module
    from chunker.grammar import integrity

    build = tmp_path / "build"
    build.mkdir()
    filename = "languages" if route == "combined" else LANGUAGE
    candidate = build / f"{filename}{SUFFIX}"
    candidate.write_bytes(fixture_library)
    library_path = candidate if route == "combined" else build / f"missing{SUFFIX}"
    pins = {LANGUAGE: _pin(fixture_library)}
    probe = integrity.probe_native_grammar
    calls = []

    def recording(*args, **kwargs):
        calls.append(args[1])
        return probe(*args, **kwargs)

    monkeypatch.setattr(integrity, "probe_native_grammar", recording)
    native_admission.store_verdict(
        "unrelated-verdict", language="unrelated", content_sha256="a" * 64
    )
    registry = LanguageRegistry(library_path, trusted_artifacts=pins)

    def fail_language(capsule):
        raise ValueError("injected Language construction failure")

    with monkeypatch.context() as patch:
        patch.setattr(registry_module, "Language", fail_language)
        if route == "validation":
            require(
                not registry._validate_language_library(
                    candidate, f"tree_sitter_{LANGUAGE}"
                ),
                "failed constructor rejects validation",
            )
        elif route == "individual":
            require(
                registry._try_load_from_individual_library(LANGUAGE) is None,
                "failed constructor rejects individual load",
            )
        else:
            registry.discover_languages()
    require(
        "load_failed" in (registry.unavailable_cause(LANGUAGE) or ""),
        "constructor failure is reported as load_failed",
    )
    prior = len(calls)
    require(prior > 0, "real native admission ran before constructor failure")
    restored = LanguageRegistry(library_path, trusted_artifacts=pins)
    require(_parses(restored.get_language(LANGUAGE)), "next resolution parses")
    require(len(calls) > prior, "failed construction cannot reuse its verdict/copy")
    require(
        native_admission.has_verdict("unrelated-verdict"), "unrelated verdict retained"
    )


def test_wrong_pin_rejects_local_library(
    isolated, tmp_path, fixture_library, monkeypatch
):
    build = tmp_path / "build"
    build.mkdir()
    (build / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(
        build / f"missing{SUFFIX}",
        trusted_artifacts={LANGUAGE: {"sha256": "0" * 64}},
    )
    with pytest.raises(LanguageNotFoundError, match="integrity_mismatch"):
        registry.get_language(LANGUAGE)
    require(loads == [], "no load")


def test_combined_library_admits_each_language_on_its_own_pin(
    isolated, tmp_path, combined_library, monkeypatch
):
    """Rule 5: mapping a combined library for one language admits no other."""
    directory = tmp_path / "combined"
    directory.mkdir()
    combined = directory / f"languages{SUFFIX}"
    combined.write_bytes(combined_library)
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(
        combined, trusted_artifacts={"alpha": _pin(combined_library)}
    )
    require(_parses(registry.get_language("alpha")), "alpha parses")
    with pytest.raises(LanguageNotFoundError):
        registry.get_language("beta")
    require(combined not in loads, f"combined library never mapped whole {loads}")

    both = LanguageRegistry(
        combined,
        trusted_artifacts={
            "alpha": _pin(combined_library),
            "beta": _pin(combined_library),
        },
    )
    for name in ("alpha", "beta"):
        assert _parses(both.get_language(name))
        assert both.get_metadata(name).capabilities.get(
            "grammar_source"
        ) == _expected_source(combined_library)


def test_individual_libraries_are_admitted_per_requested_language(
    isolated, tmp_path, combined_library, monkeypatch
):
    """Rule 5 for per-language files: a pin admits only its own language.

    ``alpha`` and ``beta`` are identical bytes exporting both symbols, so the
    ``alpha`` pin's digest matches ``beta`` too; ``beta`` still has no pin.
    """
    build = tmp_path / "build"
    build.mkdir()
    (build / f"alpha{SUFFIX}").write_bytes(combined_library)
    (build / f"beta{SUFFIX}").write_bytes(combined_library)
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(
        build / f"missing{SUFFIX}",
        trusted_artifacts={"alpha": _pin(combined_library)},
    )
    require(_parses(registry.get_language("alpha")), "alpha parses")
    before = list(loads)
    with pytest.raises(LanguageNotFoundError) as caught:
        registry.get_language("beta")
    require("untrusted" in str(caught.value), f"beta has no pin: {caught.value}")
    require(loads == before, f"nothing loaded for beta {loads[len(before) :]}")


def test_individual_library_pin_is_keyed_by_requested_language(
    isolated, tmp_path, monkeypatch
):
    """R4: a filename variant (``my-lang``) is found for ``my_lang``, but the
    pin consulted is the requested language's, never the variant's."""
    build = tmp_path / "build"
    library = _build(build, ["my_lang"], "my-lang")
    data = library.read_bytes()
    variant = LanguageRegistry(
        build / f"missing{SUFFIX}", trusted_artifacts={"my-lang": _pin(data)}
    )
    with pytest.raises(LanguageNotFoundError) as caught:
        variant.get_language("my_lang")
    require("untrusted" in str(caught.value), f"variant pin ignored {caught.value}")
    # The directory scan may admit the file under its own stem's pin, but that
    # registers no ``my_lang``.
    require(not variant.has_language("my_lang"), "my_lang stays unavailable")
    requested = LanguageRegistry(
        build / f"missing{SUFFIX}", trusted_artifacts={"my_lang": _pin(data)}
    )
    require(_parses(requested.get_language("my_lang")), "requested-language pin")


def test_relative_library_path_is_made_absolute(
    isolated, tmp_path, fixture_library, monkeypatch
):
    """A relative library path still finds and admits its sibling grammar."""
    from chunker import parser as parser_module

    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    _write_config(_document({LANGUAGE: _pin(fixture_library)}))
    monkeypatch.chdir(tmp_path)
    state = parser_module._ParserState()
    monkeypatch.setattr(parser_module, "_state", state)
    parser_module._initialize(Path("lib") / f"missing{SUFFIX}")
    require(state.registry is not None, "initialized")
    require(state.registry._library_path.is_absolute(), "absolute library path")
    tree = parser_module.get_parser(LANGUAGE).parse(SAMPLE)
    require(not tree.root_node.has_error, "relative library path parses")


def test_relative_build_dir_override_is_made_absolute(
    isolated, tmp_path, fixture_library
):
    """A relative ``CHUNKER_GRAMMAR_BUILD_DIR`` is resolved against the cwd."""
    work = tmp_path / "work"
    (work / "grammars").mkdir(parents=True)
    (work / "grammars" / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    _write_config(_document({LANGUAGE: _pin(fixture_library)}))
    result, _ = _parse_in_process(isolated, Path("grammars"), work, LANGUAGE)
    require(result[LANGUAGE] == {"ok": True}, f"relative override parses {result}")


def test_pin_file_beside_a_custom_library_is_refused(
    isolated, tmp_path, fixture_library, monkeypatch
):
    """The parse path passes its library path to the pin reader, so a pin file
    in the custom library's (tool-written) directory grants nothing."""
    from chunker import parser as parser_module
    from chunker._internal import trusted_artifacts

    lib = tmp_path / "lib"
    lib.mkdir()
    (lib / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    planted = lib / "trusted-artifacts.json"
    planted.write_text(_document({LANGUAGE: _pin(fixture_library)}), "utf-8")
    monkeypatch.setattr(trusted_artifacts, "user_config_pin_path", lambda: planted)
    loads = _record_loads(monkeypatch)
    state = parser_module._ParserState()
    monkeypatch.setattr(parser_module, "_state", state)
    parser_module._initialize(lib / f"languages{SUFFIX}")
    with pytest.raises(LanguageNotFoundError) as caught:
        parser_module.get_parser(LANGUAGE)
    message = str(caught.value)
    require(str(planted) in message, f"names the refused pin file {message}")
    require("grants no local trust" in message, f"no trust {message}")
    require(loads == [], f"nothing loaded {loads}")


# --- package-supplied grammars of our own wheel (EC-ADMIT-7) --------------------------


def _fake_distribution(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    files: dict[str, bytes],
    *,
    record: dict[str, bytes | None] | None = None,
) -> Path:
    """Install-like tree: site/chunker/... plus a dist-info with a RECORD."""
    site = tmp_path / "site"
    package = site / "chunker"
    build = package / "data" / "grammars" / "build"
    build.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    for name, data in files.items():
        (build / name).write_bytes(data)
    dist_info = site / "treesitter_chunker-6.0.0.dist-info"
    dist_info.mkdir()
    (dist_info / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: treesitter-chunker\nVersion: 6.0.0\n",
        encoding="utf-8",
    )
    rows = ["chunker/__init__.py,,"]
    for entry, data in (record if record is not None else dict(files.items())).items():
        name = entry if "/" in entry else f"chunker/data/grammars/build/{entry}"
        if data is None:
            rows.append(f"{name},,")
        else:
            digest = base64.urlsafe_b64encode(sha256(data).digest()).rstrip(b"=")
            rows.append(f"{name},sha256={digest.decode()},{len(data)}")
    (dist_info / "RECORD").write_text("\n".join(rows) + "\n", encoding="utf-8")
    distribution = PathDistribution(dist_info)
    monkeypatch.setattr(package_supplier, "_package_distribution", lambda: distribution)
    monkeypatch.setattr(
        package_supplier, "_package_init_file", lambda: package / "__init__.py"
    )
    monkeypatch.setattr(registry_module, "package_grammar_build_dir", lambda: build)
    package_supplier._package_grammar_records.cache_clear()
    return build


def test_record_verified_package_grammar_loads_without_pin(
    isolated, tmp_path, fixture_library, monkeypatch
):
    build = _fake_distribution(
        tmp_path, monkeypatch, {f"{LANGUAGE}{SUFFIX}": fixture_library}
    )
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(tmp_path / f"missing{SUFFIX}", trusted_artifacts={})
    require(_parses(registry.get_language(LANGUAGE)), "package grammar parses")
    require(set(loads) == {build / f"{LANGUAGE}{SUFFIX}"}, f"loaded in place {loads}")
    assert "grammar_source" not in registry.get_metadata(LANGUAGE).capabilities


def test_package_grammar_mismatching_record_fails_closed_even_with_pin(
    isolated, tmp_path, fixture_library, monkeypatch
):
    tampered = fixture_library + b"appended after install"
    build = _fake_distribution(
        tmp_path,
        monkeypatch,
        {f"{LANGUAGE}{SUFFIX}": tampered},
        record={f"{LANGUAGE}{SUFFIX}": fixture_library},
    )
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(
        tmp_path / f"missing{SUFFIX}", trusted_artifacts={LANGUAGE: _pin(tampered)}
    )
    with pytest.raises(LanguageNotFoundError, match="integrity_mismatch"):
        registry.get_language(LANGUAGE)
    require(loads == [], f"never loaded {loads}")
    require(build.joinpath(f"{LANGUAGE}{SUFFIX}").read_bytes() == tampered, "untouched")


@pytest.mark.parametrize("case", ["no_entry", "no_hash", "other_algorithm"])
def test_package_dir_file_without_record_hash_is_an_ordinary_candidate(
    isolated, tmp_path, fixture_library, monkeypatch, case
):
    name = f"{LANGUAGE}{SUFFIX}"
    if case == "no_entry":
        record: dict[str, bytes | None] = {}
    elif case == "no_hash":
        record = {name: None}
    else:
        record = {name: fixture_library}
    build = _fake_distribution(
        tmp_path, monkeypatch, {name: fixture_library}, record=record
    )
    if case == "other_algorithm":
        record_file = next(tmp_path.joinpath("site").glob("*.dist-info")) / "RECORD"
        record_file.write_text(
            record_file.read_text("utf-8").replace("sha256=", "md5="), encoding="utf-8"
        )
        package_supplier._package_grammar_records.cache_clear()
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(tmp_path / f"missing{SUFFIX}", trusted_artifacts={})
    with pytest.raises(LanguageNotFoundError, match="untrusted"):
        registry.get_language(LANGUAGE)
    require(loads == [], f"{case}: never loaded without a pin {loads}")
    pinned = LanguageRegistry(
        tmp_path / f"missing{SUFFIX}",
        trusted_artifacts={LANGUAGE: _pin(fixture_library)},
    )
    require(_parses(pinned.get_language(LANGUAGE)), f"{case}: pinned copy parses")
    require(build / name not in loads, f"{case}: the file itself is never mapped")


def test_record_entries_outside_the_exact_directory_are_ignored(
    isolated, tmp_path, fixture_library, monkeypatch
):
    name = f"{LANGUAGE}{SUFFIX}"
    _fake_distribution(
        tmp_path,
        monkeypatch,
        {name: fixture_library},
        record={
            f"chunker/data/grammars/build/../build/{name}": fixture_library,
            f"chunker/data/grammars/{name}": fixture_library,
        },
    )
    registry = LanguageRegistry(tmp_path / f"missing{SUFFIX}", trusted_artifacts={})
    with pytest.raises(LanguageNotFoundError, match="untrusted"):
        registry.get_language(LANGUAGE)


def test_shadowing_distribution_supplies_nothing(
    isolated, tmp_path, fixture_library, monkeypatch
):
    _fake_distribution(tmp_path, monkeypatch, {f"{LANGUAGE}{SUFFIX}": fixture_library})
    other = tmp_path / "other" / "chunker" / "__init__.py"
    other.parent.mkdir(parents=True)
    other.write_text("", encoding="utf-8")
    monkeypatch.setattr(package_supplier, "_package_init_file", lambda: other)
    package_supplier._package_grammar_records.cache_clear()
    registry = LanguageRegistry(tmp_path / f"missing{SUFFIX}", trusted_artifacts={})
    with pytest.raises(LanguageNotFoundError, match="untrusted"):
        registry.get_language(LANGUAGE)


@pytest.mark.skipif(os.name == "nt", reason="directory symlinks need privileges")
def test_package_identity_survives_symlinked_site_path(
    isolated, tmp_path, fixture_library, monkeypatch
):
    build = _fake_distribution(
        tmp_path, monkeypatch, {f"{LANGUAGE}{SUFFIX}": fixture_library}
    )
    alias = tmp_path / "site-alias"
    alias.symlink_to(tmp_path / "site", target_is_directory=True)
    aliased_build = alias / build.relative_to(tmp_path / "site")
    monkeypatch.setattr(
        registry_module, "package_grammar_build_dir", lambda: aliased_build
    )
    registry = LanguageRegistry(tmp_path / f"missing{SUFFIX}", trusted_artifacts={})
    require(_parses(registry.get_language(LANGUAGE)), "symlinked path still supplied")


def test_package_supplied_symlink_candidate_is_not_supplied(
    isolated, tmp_path, fixture_library, monkeypatch
):
    if os.name == "nt":
        pytest.skip("file symlinks need privileges on Windows")
    build = _fake_distribution(
        tmp_path, monkeypatch, {f"{LANGUAGE}{SUFFIX}": fixture_library}
    )
    link = tmp_path / f"link{SUFFIX}"
    link.symlink_to(build / f"{LANGUAGE}{SUFFIX}")
    require(
        registry_module.package_supplied_digest(link) == ("local", None),
        "a symlink never counts",
    )


# --- small interfaces ---------------------------------------------------------------


def test_universal_registry_forwards_pins(tmp_path, monkeypatch):
    from chunker.grammar.registry import UniversalLanguageRegistry

    pins = {LANGUAGE: {"sha256": "a" * 64}}
    universal = UniversalLanguageRegistry(
        tmp_path / f"missing{SUFFIX}",
        discovery_service=object(),
        download_service=object(),
        cache_dir=tmp_path / "cache",
        trusted_artifacts=pins,
    )
    pins[LANGUAGE]["sha256"] = "b" * 64
    require(
        universal._base_registry._trusted_artifacts == {LANGUAGE: {"sha256": "a" * 64}},
        "forwarded and copied",
    )


def test_default_library_path_matches_parse_path():
    from chunker import parser as parser_module

    require(
        parser_module._ParserState().default_library_path == default_library_path(),
        "one definition of the default combined library",
    )
    require(default_library_path().suffix == SUFFIX, "platform suffix")


def test_ctypes_is_only_reached_through_admission(monkeypatch, tmp_path, isolated):
    """A library outside every source is neither hashed into trust nor loaded."""
    stray = tmp_path / f"stray{SUFFIX}"
    stray.write_bytes(b"not approved")
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(stray, trusted_artifacts={})
    registry.list_languages()
    require(loads == [], f"no load of an unpinned combined library {loads}")
    require(ctypes is registry_module.ctypes, "same module")


def test_discovery_scan_never_loads_unpinned_library(
    monkeypatch, tmp_path, isolated, fixture_library
):
    """R2: scan directories confer no trust; discovery maps nothing unpinned."""
    build = tmp_path / "build"
    build.mkdir()
    (build / f"{LANGUAGE}{SUFFIX}").write_bytes(fixture_library)
    loads = _record_loads(monkeypatch)
    registry = LanguageRegistry(build / f"missing{SUFFIX}", trusted_artifacts={})
    require(LANGUAGE not in registry.list_languages(), "not discovered")
    require(loads == [], f"discovery loaded nothing {loads}")
    require(
        any("untrusted" in note for note in registry._local_rejections[LANGUAGE]),
        "rejection recorded",
    )


def test_admitted_build_cache_reuses_only_its_own_chunks(
    tmp_path, isolated, monkeypatch
):
    from chunker import parser
    from chunker.parallel import ParallelChunker

    # Use the same native parser tables with two different names for a
    # chunkable node. Compile both so each platform can sign/load its own image.
    source = tmp_path / "sample.cs"
    source.write_bytes(b"class Cat {\n  name string\n}\n")
    build = tmp_path / "build"
    build.mkdir()
    candidate = build / f"csharp{SUFFIX}"
    # Raw registry lookup can select a separate grammar for the alias.
    alias = _build(tmp_path / "alias", ["c_sharp"], "c_sharp")
    alias_bytes = alias.read_bytes()
    (build / alias.name).write_bytes(alias_bytes)
    worker = ParallelChunker("c_sharp", num_workers=1, cache_dir=tmp_path / "cache")
    parser_c = (SOURCE / "parser.c").read_text(encoding="utf-8")
    previous = None
    for kind in ("class_declaration", "struct_declaration"):
        directory = tmp_path / kind
        directory.mkdir()
        unit = directory / "grammar.c"
        unit.write_text(
            "#define tree_sitter_baml tree_sitter_csharp\n"
            + parser_c.replace('"class_declaration"', f'"{kind}"'),
            encoding="utf-8",
        )
        data = _compile_probe_fixture(directory, [unit]).read_bytes()
        candidate.write_bytes(data)
        _write_config(_document({"csharp": _pin(data), "c_sharp": _pin(alias_bytes)}))
        state = parser._ParserState()
        state.default_library_path = build / f"missing{SUFFIX}"
        monkeypatch.setattr(parser, "_state", state)
        if previous is not None:
            assert worker.cache.get_cached_chunks(source, "c_sharp") is None
        _, chunks = worker._process_single_file(source)
        assert [c.node_type for c in chunks] == [kind, "field_declaration"]
        if not _CACHEABLE_FIXTURE:
            assert (
                parser.get_language_info("c_sharp").capabilities.get("grammar_source")
                is None
            )
            assert worker.cache.get_cached_chunks(source, "c_sharp") is None
            continue
        assert worker.cache.get_cached_chunks(source, "c_sharp") == chunks
        with monkeypatch.context() as guard:
            from chunker import parallel

            guard.setattr(
                parallel,
                "_chunk_file_snapshot",
                lambda *args: pytest.fail("cold on warm read"),
            )
            guard.setattr(
                state.registry,
                "_open_local_library",
                lambda *args: pytest.fail("reopened on warm read"),
            )
            assert worker._process_single_file(source)[1] == chunks
        expected = f"custom:sha256:{sha256(data).hexdigest()}"
        info = parser.get_language_info("c_sharp")
        assert (info.name, info.capabilities["grammar_source"]) == ("csharp", expected)
        assert state.registry.get_metadata("c_sharp").capabilities[
            "grammar_source"
        ] == (f"custom:sha256:{sha256(alias_bytes).hexdigest()}")
        assert sha256(alias_bytes).digest() != sha256(data).digest()
        kinds = (info.version, info.node_types_count)
        if previous is not None:
            old_registry, old_language, old_source, old_kinds = previous
            assert old_source != expected and old_kinds == kinds
            assert old_registry.get_language("csharp") is old_language
            assert (
                old_registry.get_metadata("csharp").capabilities["grammar_source"]
                == old_source
            )
        previous = (
            state.registry,
            state.registry.get_language("csharp"),
            expected,
            kinds,
        )


def test_unlisted_selection_survives_probes_and_metadata_edits(
    tmp_path, isolated, fixture_library, monkeypatch
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    candidate = tmp_path / f"{LANGUAGE}{SUFFIX}"
    registry = LanguageRegistry(
        tmp_path / f"missing{SUFFIX}",
        trusted_artifacts={LANGUAGE: _pin(fixture_library)},
    )
    assert LANGUAGE not in registry.list_languages()
    candidate.write_bytes(fixture_library)
    assert registry.has_language(LANGUAGE)
    start = Barrier(2)
    loads = _record_loads(monkeypatch)

    def select():
        start.wait(timeout=30)
        return registry.get_language(LANGUAGE)

    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(select) for _ in range(2)]
        selected, concurrent = [call.result(timeout=30) for call in calls]
    assert len(loads) == 1
    assert concurrent is selected
    assert _parses(selected)
    assert registry._validate_language_library(candidate, f"tree_sitter_{LANGUAGE}")
    for info in (
        registry.discover_languages()[LANGUAGE],
        registry.get_all_metadata()[LANGUAGE],
        registry.get_metadata(LANGUAGE),
    ):
        info.capabilities["grammar_source"] = "annotation"
    with monkeypatch.context() as guard:
        guard.setattr(
            registry,
            "_open_local_library",
            lambda *args: pytest.fail("reopened selected grammar"),
        )
        assert registry.has_language(LANGUAGE)
        assert LANGUAGE in registry.list_languages()
        assert registry.get_language(LANGUAGE) is selected
        assert registry.get_metadata(LANGUAGE).capabilities.get(
            "grammar_source"
        ) == _expected_source(fixture_library)


@pytest.mark.skipif(sys.platform != "linux", reason="uses ELF dependency symbol lookup")
def test_admitted_library_with_dependency_owned_grammar_bypasses_cache(
    tmp_path, isolated, fixture_library, monkeypatch
):
    from chunker import parser
    from chunker._internal.cache import chunk_cache_identity

    dependency = tmp_path / "libfixture.so"
    dependency.write_bytes(fixture_library)
    build = tmp_path / "build"
    build.mkdir()
    combined = build / "languages.so"
    unit = tmp_path / "forward.c"
    unit.write_text(
        "extern const void *tree_sitter_admitfixture(void);\n"
        "const void *tree_sitter_forward(void) { return tree_sitter_admitfixture(); }\n",
        encoding="utf-8",
    )
    subprocess.run(
        ["cc", "-shared", "-fPIC", str(unit), str(dependency), "-o", str(combined)],
        check=True,
    )
    pin = _pin(combined.read_bytes())
    _write_config(_document({LANGUAGE: pin, "forward": pin}))
    state = parser._ParserState()
    state.default_library_path = combined
    monkeypatch.setattr(parser, "_state", state)

    # The first export belongs to the dependency and the second to the
    # admitted library. Both return the dependency's actual grammar table.
    for name in (LANGUAGE, "forward"):
        assert not parser.get_parser(name).parse(SAMPLE).root_node.has_error
        assert "grammar_source" not in parser.get_language_info(name).capabilities
        assert chunk_cache_identity(name) is None


@pytest.mark.skipif(
    sys.platform != "linux", reason="uses ELF shared and static linking"
)
@pytest.mark.parametrize("shared", [True, False], ids=["shared-data", "static-data"])
def test_admitted_grammar_with_linked_data(tmp_path, isolated, shared):
    """The same grammar with a separately built data object or shared library."""
    data = tmp_path / "version.c"
    data.write_text('const char fixture_version[] = "1.0";\n', encoding="utf-8")
    link_input = tmp_path / ("libversion.so" if shared else "version.o")
    subprocess.run(
        [
            "cc",
            "-fPIC",
            "-shared" if shared else "-c",
            str(data),
            "-o",
            str(link_input),
        ],
        check=True,
    )
    unit = _renamed_source(tmp_path, LANGUAGE)
    with unit.open("a", encoding="utf-8") as source:
        source.write(
            "extern const char fixture_version[];\n"
            "const char *grammar_build_version(void) { return fixture_version; }\n"
        )
    image = _compile_probe_fixture(tmp_path, [unit, link_input])
    candidate = image.rename(tmp_path / f"{LANGUAGE}{SUFFIX}")
    digest = sha256(candidate.read_bytes()).hexdigest()
    registry = LanguageRegistry(
        tmp_path / f"missing{SUFFIX}", trusted_artifacts={LANGUAGE: {"sha256": digest}}
    )
    assert _parses(registry.get_language(LANGUAGE))
    actual = registry.get_metadata(LANGUAGE).capabilities.get("grammar_source")
    assert actual == (None if shared else _expected_source(candidate.read_bytes()))


@pytest.mark.parametrize("unavailable", ["ownership", "mapping"])
def test_unknown_image_provenance_preserves_parsing(
    tmp_path, isolated, fixture_library, monkeypatch, unavailable
):
    from chunker._internal import native_admission

    data = fixture_library
    native_admission.forget_private_copy(LANGUAGE, sha256(data).hexdigest())
    (tmp_path / f"{LANGUAGE}{SUFFIX}").write_bytes(data)
    if unavailable == "ownership":
        monkeypatch.setattr(registry_module, "_owns_grammar_image", lambda *args: False)
    else:

        def unavailable_mapping(*args, **kwargs):
            raise OSError("image mapping unavailable")

        monkeypatch.setattr(native_admission.mmap, "mmap", unavailable_mapping)
    registry = LanguageRegistry(
        tmp_path / f"missing{SUFFIX}", trusted_artifacts={LANGUAGE: _pin(data)}
    )
    assert _parses(registry.get_language(LANGUAGE))
    assert "grammar_source" not in registry.get_metadata(LANGUAGE).capabilities
