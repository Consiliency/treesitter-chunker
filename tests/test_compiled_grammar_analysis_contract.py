"""Compiled grammar analysis reports real artifacts and absent languages."""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from functools import partial
from hashlib import sha256
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures(
    "native_probe_lifetimes", "native_policy_environment"
)

from tests.native_barrier import (
    publish_text,
    published_signal,
    read_published_text,
)
from tests.native_probe_lifetime import (
    remove_retained_probe_root,
    retain_probe_observer,
)

from chunker.grammar_management.core import load_compiled_grammar
from chunker.languages.compatibility.grammar_analyzer import GrammarAnalyzer
from chunker.languages.compatibility.schema import (
    CompatibilityLevel,
    CompatibilityRule,
    CompatibilitySchema,
    LanguageVersion,
)
from tests.language_smoke import LOAD_TOLERANT_DEADLINE_SECONDS


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "packages/baml-grammar/src"
FIXTURE = ROOT / "packages/baml-grammar/tests/fixtures/declarations.baml"


def trusted_artifacts(path: Path) -> dict[str, dict[str, str]]:
    return {"baml": {"sha256": sha256(path.read_bytes()).hexdigest()}}


def _compile_probe_fixture(tmp_path: Path, sources: list[Path]) -> Path:
    suffix = (
        ".dll"
        if sys.platform == "win32"
        else ".dylib" if sys.platform == "darwin" else ".so"
    )
    library = tmp_path / f"probe{suffix}"
    if sys.platform == "win32":
        vswhere = (
            Path(os.environ["PROGRAMFILES(X86)"])
            / "Microsoft Visual Studio/Installer/vswhere.exe"
        )
        installation = subprocess.check_output(
            [
                str(vswhere),
                "-latest",
                "-products",
                "*",
                "-requires",
                "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
                "-property",
                "installationPath",
            ],
            text=True,
        ).strip()
        vcvars = Path(installation) / "VC/Auxiliary/Build/vcvars64.bat"
        environment = subprocess.check_output(
            f'cmd.exe /d /s /c ""{vcvars}" >nul && set"',
            text=True,
        )
        compiler_env = {
            key: value
            for key, value in os.environ.items()
            if key.upper() not in {"PATH", "INCLUDE", "LIB", "LIBPATH"}
        }
        for line in environment.splitlines():
            key, separator, value = line.partition("=")
            if separator and key.upper() in {"PATH", "INCLUDE", "LIB", "LIBPATH"}:
                compiler_env[key.upper()] = value
        compiler = shutil.which("cl", path=compiler_env["PATH"])
        assert compiler is not None, "MSVC compiler is required for native fixtures"
        command = [
            compiler,
            "/nologo",
            "/LD",
            f"/I{SOURCE}",
            *map(str, sources),
            "/link",
            f"/OUT:{library}",
        ]
    else:
        compiler_env = None
        command = [
            "cc",
            "-dynamiclib" if sys.platform == "darwin" else "-shared",
            "-fPIC",
            f"-I{SOURCE}",
            *map(str, sources),
            "-o",
            str(library),
        ]
    print(f"native_fixture_compiler={command[0]}", flush=True)
    compiled = subprocess.run(
        command, cwd=tmp_path, env=compiler_env, check=False, capture_output=True
    )
    assert compiled.returncode == 0, compiled.stderr.decode(errors="replace")
    assert library.is_file()
    print(
        json.dumps(
            {
                "native_fixture_path": str(library),
                "byte_length": library.stat().st_size,
                "sha256": sha256(library.read_bytes()).hexdigest(),
                "compiler": command[0],
            }
        ),
        flush=True,
    )
    return library


def test_portable_probe_parses_real_baml_and_releases_snapshot(tmp_path: Path) -> None:
    from chunker.grammar.integrity import probe_native_grammar

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    snapshots = []

    def inspect(snapshot: Path) -> None:
        assert snapshot != library
        assert snapshot.read_bytes() == library.read_bytes()
        snapshots.append(snapshot)

    result = probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
        inspect_artifact=inspect,
    )
    assert result.supported and result.reason == "ok"
    assert result.artifact_sha256 == sha256(library.read_bytes()).hexdigest()
    assert len(snapshots) == 1 and not snapshots[0].exists()
    assert (
        not load_compiled_grammar(library, "baml")
        .parse(FIXTURE.read_bytes())
        .root_node.has_error
    )


def test_failed_snapshot_inspection_rejects_and_cleans_real_grammar(tmp_path):
    from chunker.grammar.integrity import probe_native_grammar

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    snapshots = []

    def inspect(snapshot):
        snapshots.append(snapshot)
        assert snapshot.read_bytes() == library.read_bytes()
        raise ValueError("metadata extraction failed")

    result = probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
        inspect_artifact=inspect,
    )
    assert not result.supported and result.reason == "inspect_failed"
    assert result.artifact_sha256 is None
    assert len(snapshots) == 1 and not snapshots[0].exists()


@pytest.mark.parametrize("state", ["corrupt", "wrong_symbol", "null_language"])
def test_pinned_invalid_native_artifact_is_rejected(tmp_path, state):
    from chunker._internal.grammar_management import SmartGrammarManager
    from chunker.grammar.integrity import probe_native_grammar

    if state == "corrupt":
        library = tmp_path / "probe.so"
        library.write_bytes(b"reviewed corrupt native fixture")
    else:
        code = tmp_path / "invalid.c"
        name = "unrelated_symbol" if state == "wrong_symbol" else "tree_sitter_baml"
        code.write_text(
            "#ifdef _WIN32\n__declspec(dllexport)\n#endif\n"
            f"void *{name}(void) {{ return 0; }}\n",
            encoding="utf-8",
        )
        library = _compile_probe_fixture(tmp_path, [code])
    grammar = tmp_path / "baml.so"
    grammar.write_bytes(library.read_bytes())
    pins = trusted_artifacts(grammar)
    result = probe_native_grammar(grammar, "baml", provenance=pins["baml"])
    assert not result.supported and result.reason == "load_failed"
    assert result.artifact_sha256 is None
    health = SmartGrammarManager(
        tmp_path, tmp_path / "sources", trusted_artifacts=pins
    ).diagnose_grammar_issues("baml")
    assert health.status == "corrupted" and health.validation_reason == "load_failed"


@pytest.mark.parametrize(
    ("action", "reason"),
    [
        ("exit(0);", "ack_missing"),
        ("_exit(0);", "ack_missing"),
        ("abort();", "child_failed"),
        ("PAUSE();", "timeout"),
    ],
)
def test_native_constructor_failure_never_admits_grammar(
    tmp_path: Path, monkeypatch, action: str, reason: str
) -> None:
    from chunker.grammar.integrity import probe_native_grammar

    sentinel = tmp_path / "entered"
    monkeypatch.setenv("CHUNKER_TEST_NATIVE_SENTINEL", str(sentinel))
    code = tmp_path / "constructor.c"
    code.write_text(
        """
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#include <process.h>
#include <crtdbg.h>
#define PAUSE() Sleep(60000)
#else
#include <unistd.h>
#include <sys/resource.h>
#define PAUSE() sleep(60)
#endif
static void enter(void) {
#ifdef _WIN32
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    _set_abort_behavior(0, _WRITE_ABORT_MSG | _CALL_REPORTFAULT);
#else
    struct rlimit limit = {0, 0};
    setrlimit(RLIMIT_CORE, &limit);
#endif
    FILE *marker = fopen(getenv("CHUNKER_TEST_NATIVE_SENTINEL"), "wb");
    if (marker) { fputs("entered", marker); fclose(marker); }
    ACTION
}
#ifdef _WIN32
BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    if (reason == DLL_PROCESS_ATTACH) enter();
    return TRUE;
}
#else
__attribute__((constructor)) static void start(void) { enter(); }
#endif
""".replace(
            "ACTION", action
        ),
        encoding="utf-8",
    )
    library = _compile_probe_fixture(tmp_path, [code])
    untrusted = probe_native_grammar(library, "baml", provenance=None)
    assert not sentinel.exists(), "unapproved constructor entered native code"
    assert untrusted.reason == "untrusted"
    for invalid_pin in ({}, {"sha256": None}, {"sha256": "invalid"}, {"sha256": 1}):
        assert (
            probe_native_grammar(library, "baml", provenance=invalid_pin).reason
            == "untrusted"
        )
    assert not sentinel.exists()
    # The default deadline: a hanging constructor must still reach native entry
    # after a first-load Windows trust check (treesitter-chunker#547).
    result = probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
    )
    assert sentinel.read_bytes() == b"entered"
    assert not result.supported and result.reason == reason
    assert result.artifact_sha256 is None
    renamed = library.with_name("released" + library.suffix)
    library.rename(renamed)
    renamed.unlink()


def test_default_deadline_admits_load_blocked_like_windows_trust_check(
    tmp_path: Path, monkeypatch
) -> None:
    """A load that waits as long as the measured Windows fallback is admitted.

    On WIN, a stalled Smart App Control cloud check held the first load of a new
    unsigned library for 10.03-10.06 seconds before Windows allowed it
    (treesitter-chunker#547). This constructor blocks the load for 11 seconds
    instead, so it does not depend on the host's policy or network.
    """
    from chunker.grammar import integrity

    sentinel = tmp_path / "entered"
    monkeypatch.setenv("CHUNKER_TEST_NATIVE_SENTINEL", str(sentinel))
    code = tmp_path / "slow-entry.c"
    code.write_text(
        """
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#define BLOCK_LOAD() Sleep(11000)
#else
#include <unistd.h>
#define BLOCK_LOAD() sleep(11)
#endif
static void enter(void) {
    BLOCK_LOAD();
    FILE *marker = fopen(getenv("CHUNKER_TEST_NATIVE_SENTINEL"), "wb");
    if (marker) { fputs("entered", marker); fclose(marker); }
}
#ifdef _WIN32
BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    (void)instance; (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) enter();
    return TRUE;
}
#else
__attribute__((constructor)) static void start(void) { enter(); }
#endif
""",
        encoding="utf-8",
    )
    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c", code])
    deadlines = []
    original = integrity._read_child

    def read(command, cwd, timeout, **kwargs):
        deadlines.append(timeout)
        return original(command, cwd, timeout, **kwargs)

    monkeypatch.setattr(integrity, "_read_child", read)
    result = integrity.probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
    )
    assert result.supported and result.reason == "ok", (result, deadlines)
    assert deadlines == [30.0]
    assert sentinel.read_bytes() == b"entered"
    assert result.artifact_sha256 == sha256(library.read_bytes()).hexdigest()


@pytest.mark.parametrize(
    "fault",
    [
        "duplicate",
        "nonce",
        "malformed",
        "numeric_flags",
        "failure_list",
        "nested",
        "oversized_integer",
        "duplicate_record",
    ],
)
def test_probe_rejects_altered_real_child_acknowledgment(
    tmp_path: Path, monkeypatch, fault: str
) -> None:
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    original = integrity._read_child
    calls = []

    def alter(*args, **kwargs):
        rc, stdout, stderr, timed_out, overflow = original(*args, **kwargs)
        assert rc == 0 and not timed_out and not overflow, (
            rc,
            stdout,
            stderr,
            timed_out,
            overflow,
            kwargs["lifecycle"],
        )
        calls.append(json.loads(stdout))
        if fault == "duplicate":
            stdout = stdout.rstrip()[:-1] + b', "loader_returned": true}'
        elif fault in {"nonce", "numeric_flags"}:
            record = json.loads(stdout)
            if fault == "nonce":
                record["nonce"] = "wrong"
            else:
                record["loader_returned"] = record["parse_returned"] = 1
            stdout = json.dumps(record).encode()
        elif fault == "failure_list":
            record = json.loads(stdout)
            record["failure"] = []
            stdout = json.dumps(record).encode()
            rc = 1
        elif fault == "nested":
            stdout = b"[" * 2000 + b"0" + b"]" * 2000
        elif fault == "oversized_integer":
            stdout = b"9" * 5000
        elif fault == "duplicate_record":
            stdout += stdout
        else:
            stdout = b"not JSON"
        return rc, stdout, stderr, timed_out, overflow

    monkeypatch.setattr(integrity, "_read_child", alter)
    result = integrity.probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
    )
    assert len(calls) == 1 and calls[0]["parse_returned"]
    expected_reason = "child_failed" if fault == "failure_list" else "ack_invalid"
    assert not result.supported and result.reason == expected_reason
    assert result.artifact_sha256 is None


def test_probe_ignores_candidate_pythonpath_shadow(tmp_path: Path, monkeypatch) -> None:
    from chunker.grammar.integrity import probe_native_grammar

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    sentinel = tmp_path / "shadow-entered"
    (tmp_path / "sitecustomize.py").write_text(
        f"from pathlib import Path; Path({str(sentinel)!r}).write_text('entered')",
        encoding="utf-8",
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    result = probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
    )
    assert result.supported
    assert not sentinel.exists()
    control = subprocess.run(
        [sys.executable, "-c", "pass"], cwd=tmp_path, check=False, capture_output=True
    )
    assert control.returncode == 0 and sentinel.read_text() == "entered"


def test_probe_inspects_snapshot_after_original_replacement(
    tmp_path: Path, monkeypatch
) -> None:
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    original_bytes = library.read_bytes()
    expected = trusted_artifacts(library)["baml"]
    original = integrity._read_child
    captured = []

    def replace(*args, **kwargs):
        result = original(*args, **kwargs)
        assert result[0] == 0
        replacement = library.with_name("replacement" + library.suffix)
        replacement.write_bytes(b"replacement bytes")
        replacement.replace(library)
        return result

    monkeypatch.setattr(integrity, "_read_child", replace)
    result = integrity.probe_native_grammar(
        library,
        "baml",
        provenance=expected,
        sample=FIXTURE.read_bytes(),
        inspect_artifact=lambda path: captured.append(path.read_bytes()),
    )
    assert result.supported and captured == [original_bytes]
    assert result.artifact_sha256 == expected["sha256"]
    rejected = integrity.probe_native_grammar(library, "baml", provenance=expected)
    assert not rejected.supported and rejected.reason == "integrity_mismatch"


def test_probe_loads_snapshot_when_original_changes_before_child(
    tmp_path: Path, monkeypatch
) -> None:
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    expected = trusted_artifacts(library)["baml"]
    real_child = integrity._read_child
    entered = []

    def replace_then_load(command, cwd, timeout, **kwargs):
        library.write_bytes(b"replaced original")
        entered.append(True)
        return real_child(command, cwd, timeout, **kwargs)

    monkeypatch.setattr(integrity, "_read_child", replace_then_load)
    result = integrity.probe_native_grammar(
        library, "baml", provenance=expected, sample=FIXTURE.read_bytes()
    )
    assert entered == [True]
    assert result.supported and result.artifact_sha256 == expected["sha256"]


@pytest.mark.parametrize("consumer", ["analyzer", "manager"])
def test_native_consumers_revalidate_same_stat_replacement_and_removal(
    tmp_path: Path, consumer: str
) -> None:
    from chunker._internal.grammar_management import SmartGrammarManager

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    grammar = tmp_path / "baml.so"
    grammar.write_bytes(library.read_bytes())
    pins = trusted_artifacts(grammar)
    observation = None
    if consumer == "analyzer":
        owner = GrammarAnalyzer(tmp_path, trusted_artifacts=pins)

        def supported():
            nonlocal observation
            observation = owner.get_grammar_capabilities("baml")
            return observation["supported"]

    else:
        owner = SmartGrammarManager(
            tmp_path, tmp_path / "sources", trusted_artifacts=pins
        )

        def supported():
            nonlocal observation
            observation = owner.diagnose_grammar_issues("baml")
            return observation.status == "healthy"

    assert supported(), observation
    initial_stat = grammar.stat()
    original = grammar.read_bytes()
    grammar.write_bytes(b"x" * len(original))
    os.utime(grammar, ns=(initial_stat.st_atime_ns, initial_stat.st_mtime_ns))
    assert grammar.stat().st_size == initial_stat.st_size
    assert grammar.stat().st_mtime_ns == initial_stat.st_mtime_ns
    assert not supported(), observation
    grammar.write_bytes(original)
    assert supported(), observation
    owner.trusted_artifacts["baml"]["sha256"] = "0" * 64
    assert not supported(), observation
    owner.trusted_artifacts = pins
    assert supported(), observation
    grammar.unlink()
    assert not supported(), observation


@pytest.mark.parametrize("pin_state", ["missing", "stale"])
def test_real_repository_install_reports_failed_native_admission(
    tmp_path: Path, monkeypatch, pin_state: str
) -> None:
    from chunker._internal.user_grammar_tools import UserGrammarTools
    from chunker.grammar.integrity import probe_native_grammar

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    pins = trusted_artifacts(library)
    assert probe_native_grammar(
        library, "baml", provenance=pins["baml"], sample=FIXTURE.read_bytes()
    ).supported
    repository = tmp_path / "fixture-repository"
    repository.mkdir()
    (repository / "baml.so").write_bytes(library.read_bytes())
    (repository / "src").mkdir()
    (repository / "src/parser.c").touch()
    (repository / "declarations.baml").write_bytes(FIXTURE.read_bytes())
    real_run = subprocess.run
    for args in (
        ["git", "init", "-b", "main"],
        ["git", "config", "core.longpaths", "true"],
        ["git", "add", "."],
        [
            "git",
            "-c",
            "user.name=Native Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-m",
            "fixture",
        ],
    ):
        real_run(args, cwd=repository, check=True, capture_output=True)

    def offline_install(args, **kwargs):
        if Path(args[0]).stem == "git" and args[1] == "clone":
            args = [*args[:-2], str(repository), args[-1]]
        elif Path(args[0]).stem == "tree-sitter" and args[1:] == ["generate"]:
            return subprocess.CompletedProcess(args, 0)
        elif Path(args[0]).stem == "gcc":
            shutil.copyfile(library, args[args.index("-o") + 1])
            return subprocess.CompletedProcess(args, 0)
        return real_run(args, **kwargs)

    from chunker.grammar_management import _build_tools

    real_resolve = _build_tools.resolve_tool
    monkeypatch.setattr(
        _build_tools,
        "resolve_tool",
        lambda name: (
            str(tmp_path / name)
            if name in {"gcc", "tree-sitter"}
            else real_resolve(name)
        ),
    )
    monkeypatch.setattr(
        "chunker._internal.user_grammar_tools.subprocess.run", offline_install
    )
    rejected_pins = {} if pin_state == "missing" else {"baml": {"sha256": "0" * 64}}
    build = tmp_path / "installed"
    build.mkdir()
    tools = UserGrammarTools(
        build, tmp_path / "sources", trusted_artifacts=rejected_pins
    )
    result = tools.install_grammar(
        "baml", "https://github.com/Consiliency/native-fixture.git"
    )
    # Publication admits the staged library first (treesitter-chunker#162), so
    # a rejected library is never copied into the build directory.
    assert result["status"] == "error", result
    assert "Cloned repository" in result["steps_completed"]
    assert "Copied baml.so to build directory" not in result["steps_completed"]
    assert list(build.iterdir()) == []
    if pin_state == "missing":
        expected = (
            "Native admission failed for baml.so: untrusted (the library is not "
            "trusted by an approved SHA-256 pin); the installed library is "
            "unchanged. No approved pin was supplied for baml: add its reviewed SHA-256 to the user-config pin file, pass "
            "--trusted-artifacts PATH to the grammar command, or pass "
            "trusted_artifacts to UserGrammarTools."
        )
    else:
        expected = (
            "Native admission failed for baml.so: integrity_mismatch (the "
            "library does not match its approved SHA-256 pin); the installed "
            "library is unchanged."
        )
    assert result["errors"] == [expected]
    assert result["warnings"] == []


@pytest.mark.parametrize("artifact_state", ["missing", "stale_pin"])
def test_unchanged_real_repository_update_validates_installed_artifact(
    tmp_path: Path, monkeypatch, artifact_state: str
) -> None:
    from chunker._internal.user_grammar_tools import UserGrammarTools
    from chunker.grammar.integrity import probe_native_grammar

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    grammar = tmp_path / "baml.so"
    grammar.write_bytes(library.read_bytes())
    pins = trusted_artifacts(grammar)
    assert probe_native_grammar(
        grammar, "baml", provenance=pins["baml"], sample=FIXTURE.read_bytes()
    ).supported
    sources = tmp_path / "sources"
    checkout = sources / "tree-sitter-baml"
    checkout.mkdir(parents=True)
    (checkout / "declarations.baml").write_bytes(FIXTURE.read_bytes())
    real_run = subprocess.run
    for args in (
        ["git", "init", "-b", "main"],
        ["git", "config", "core.longpaths", "true"],
        ["git", "add", "declarations.baml"],
        [
            "git",
            "-c",
            "user.name=Native Fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "-m",
            "fixture",
        ],
        [
            "git",
            "remote",
            "add",
            "origin",
            "https://github.com/Consiliency/native-fixture.git",
        ],
    ):
        real_run(args, cwd=checkout, check=True, capture_output=True)

    def offline_fetch(args, **kwargs):
        if Path(args[0]).stem == "git" and args[1:] == ["fetch", "origin"]:
            args = [args[0], "fetch", str(checkout), "main:refs/remotes/origin/main"]
        return real_run(args, **kwargs)

    monkeypatch.setattr(
        "chunker._internal.user_grammar_tools.subprocess.run", offline_fetch
    )
    tools = UserGrammarTools(tmp_path, sources, trusted_artifacts=pins)
    if artifact_state == "missing":
        grammar.unlink()
    else:
        grammar.write_bytes(b"x" * grammar.stat().st_size)
    result = tools.update_grammar("baml")
    assert result["status"] == "warning", result
    assert "Fetched latest changes" in result["steps_completed"]
    assert any("already up to date" in warning for warning in result["warnings"])
    assert any("failed native admission" in warning for warning in result["warnings"])


def _symbol_count(symbols: dict) -> int:
    return sum(len(value) for value in symbols.values() if isinstance(value, list))


def _assert_symbols_found(
    confirm: Callable[[], dict], symbols: dict, reported: int
) -> None:
    """Hold a reported symbol count to the analysis outcome that produced it.

    A completed analysis must find symbols. A five-second ``nm`` deadline that
    expired under host load must be reported as such, with no symbols counted,
    and a re-analysis of the same artifact under the load-tolerant bound must
    then find them (treesitter-chunker#207). ``confirm`` runs that re-analysis
    at most once per artifact. Any other outcome fails.
    """
    analysis = symbols["analysis"]
    assert reported == _symbol_count(symbols)
    if analysis["status"] == "complete":
        assert reported > 0
        return
    assert analysis["status"] == "deadline_expired", analysis
    assert reported == 0
    confirmed = confirm()
    assert confirmed["analysis"]["status"] == "complete", confirmed["analysis"]
    assert _symbol_count(confirmed) > 0


@pytest.mark.skipif(sys.platform != "linux", reason="Analyzer inspects ELF .so symbols")
def test_local_baml_grammar_capabilities_and_missing_language(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grammar_path = tmp_path / "baml.so"
    metadata_source = tmp_path / "metadata.c"
    metadata_source.write_text(
        'const char *tree_sitter_baml_test_version = "grammar version 0.1.0";',
        encoding="utf-8",
    )
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-O2",
            "-Wl,--as-needed",
            "-I",
            str(SOURCE),
            str(SOURCE / "parser.c"),
            str(metadata_source),
            "-o",
            str(grammar_path),
        ],
        check=True,
        capture_output=True,
    )
    source = FIXTURE.read_bytes()
    tree = load_compiled_grammar(grammar_path, "baml").parse(source)
    assert tree.root_node.type == "source_file"
    assert not tree.root_node.has_error

    assert GrammarAnalyzer(tmp_path).analyze_grammar_file("baml") is None
    analyzer = GrammarAnalyzer(
        tmp_path, trusted_artifacts=trusted_artifacts(grammar_path)
    )
    # Record each real analysis result so a count is judged by its own outcome.
    analyses: list[dict] = []
    analyze_symbols = analyzer.analyze_grammar_symbols

    def recorded(path: Path, **kwargs) -> dict:
        symbols = analyze_symbols(path, **kwargs)
        analyses.append(symbols)
        return symbols

    monkeypatch.setattr(analyzer, "analyze_grammar_symbols", recorded)

    # Every analysis reads the same artifact, so an expiry is confirmed once
    # and the result reused; this keeps the test inside the smoke timeout.
    confirmations: list[dict] = []

    def confirm() -> dict:
        if not confirmations:
            confirmations.append(
                analyze_symbols(grammar_path, timeout=LOAD_TOLERANT_DEADLINE_SECONDS)
            )
        return confirmations[0]

    assert analyzer.supported_languages == ["baml"]
    grammar = analyzer.analyze_grammar_file("baml")
    assert grammar is not None
    assert grammar.language == "baml"
    assert grammar.grammar_file == str(grammar_path)
    assert grammar.version == "0.1.0"
    assert grammar.release_date is None
    capabilities = analyzer.get_grammar_capabilities("baml")
    assert capabilities["supported"] is True
    assert capabilities["version"] == grammar.version
    assert capabilities["file_size"] == grammar_path.stat().st_size
    assert capabilities["symbol_analysis"] == analyses[-1]["analysis"]
    _assert_symbols_found(confirm, analyses[-1], capabilities["symbols_count"])
    assert (
        capabilities["artifact_sha256"]
        == trusted_artifacts(grammar_path)["baml"]["sha256"]
    )

    assert analyzer.analyze_grammar_file("missing") is None
    missing = analyzer.get_grammar_capabilities("missing")
    assert missing["supported"] is False
    assert missing["version"] is None
    assert "symbol_analysis" not in missing
    assert missing["symbols_count"] == 0
    assert missing["file_size"] == 0
    assert missing["validation_reason"] == "missing"

    report = analyzer.generate_grammar_report("baml")
    report_count = _symbol_count(analyses[-1])
    assert "Status: Supported" in report
    assert f"Version: {grammar.version}" in report
    assert f"Symbols Count: {report_count}" in report
    _assert_symbols_found(confirm, analyses[-1], report_count)
    missing_report = analyzer.generate_grammar_report("missing")
    assert "Status: Not Supported" in missing_report
    assert "Symbol Analysis:" not in missing_report

    export_path = tmp_path / "analysis.json"
    analyzer.export_analysis_data(export_path)
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["metadata"]["total_languages"] == 1
    assert exported["grammars"]["baml"]["file"] == str(grammar_path)
    assert exported["grammars"]["baml"]["capabilities"]["supported"] is True
    _assert_symbols_found(
        confirm,
        analyses[-1],
        exported["grammars"]["baml"]["capabilities"]["symbols_count"],
    )
    assert exported["validation_failures"] == {}
    assert (
        not load_compiled_grammar(grammar_path, "baml")
        .parse(source)
        .root_node.has_error
    )


@pytest.mark.skipif(sys.platform != "linux", reason="Analyzer inspects ELF .so symbols")
@pytest.mark.timeout(150)
def test_public_symbol_analysis_after_expiry_and_completion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"]).rename(
        tmp_path / "baml.so"
    )
    analyzer = GrammarAnalyzer(tmp_path, trusted_artifacts=trusted_artifacts(library))
    analyze_symbols = analyzer.analyze_grammar_symbols
    export_path = tmp_path / "analysis.json"
    # An expiry is transient. All three surfaces must report it, then recover
    # on the same grammar once the real nm has time to finish.
    for deadline, status, detail in [
        (1e-9, "deadline_expired", "nm exceeded the 1e-09-second deadline"),
        (LOAD_TOLERANT_DEADLINE_SECONDS, "complete", "nm completed"),
    ]:
        monkeypatch.setattr(
            analyzer,
            "analyze_grammar_symbols",
            partial(analyze_symbols, timeout=deadline),
        )
        expected = {"status": status, "deadline_seconds": deadline, "detail": detail}
        capabilities = analyzer.get_grammar_capabilities("baml")
        assert capabilities["supported"] is True
        assert capabilities["symbol_analysis"] == expected
        count = capabilities["symbols_count"]
        if status == "complete":
            assert count > 0
        else:
            assert count == 0

        # Public callers may edit their result. A settled inspector record can
        # be reused by other calls and must keep the original status.
        capabilities["symbol_analysis"]["status"] = "caller edit"
        report = analyzer.generate_grammar_report("baml")
        assert f"Symbols Count: {count}\nSymbol Analysis: {status}\n" in report
        analyzer.export_analysis_data(export_path)
        exported = json.loads(export_path.read_text(encoding="utf-8"))
        assert (
            exported["grammars"]["baml"]["capabilities"]["symbol_analysis"] == expected
        )


@pytest.mark.skipif(
    sys.platform != "linux", reason="Fixture uses ELF linking and compiler comments"
)
def test_grammar_metadata_does_not_infer_versions_or_releases_from_mtime(
    tmp_path: Path,
) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / "baml.so"
    second = second_dir / "baml.so"
    subprocess.run(
        [
            "cc",
            "-shared",
            "-fPIC",
            "-O2",
            "-I",
            str(SOURCE),
            str(SOURCE / "parser.c"),
            "-Wl,--as-needed",
            "-o",
            str(first),
        ],
        check=True,
        capture_output=True,
    )
    # The existing string heuristics do not read ABI-15 semantic metadata.
    subprocess.run(
        ["objcopy", "--remove-section=.comment", str(first)],
        check=True,
        capture_output=True,
    )
    tree = load_compiled_grammar(first, "baml").parse(FIXTURE.read_bytes())
    assert tree.root_node.type == "source_file"
    assert not tree.root_node.has_error
    assert tree.root_node.named_child_count > 0
    second.write_bytes(first.read_bytes())
    os.utime(first, (1609459200, 1609459200))
    os.utime(second, (1640995200, 1640995200))
    assert first.read_bytes() == second.read_bytes()
    assert first.stat().st_mtime != second.stat().st_mtime

    for directory, artifact in ((first_dir, first), (second_dir, second)):
        analyzer = GrammarAnalyzer(
            directory, trusted_artifacts=trusted_artifacts(artifact)
        )
        assert analyzer.extract_grammar_version(artifact) is None
        grammar = analyzer.analyze_grammar_file("baml")
        assert grammar is not None
        assert grammar.version == "unknown"
        assert grammar.release_date is None
        assert grammar.to_dict()["release_date"] is None
        for constraint in (">=1.0", "<=1.0", "1.0-2.0"):
            rule = CompatibilityRule(
                "baml", "*", constraint, CompatibilityLevel.INCOMPATIBLE
            )
            assert not rule.matches_grammar_version(grammar)
            schema = CompatibilitySchema()
            schema.add_grammar_version(grammar)
            schema.add_compatibility_rule(rule)
            assert (
                schema.find_compatible_grammar(LanguageVersion("baml", "1.0"))
                is grammar
            )
        assert "Version: unknown" in analyzer.generate_grammar_report("baml")
        export = directory / "analysis.json"
        analyzer.export_analysis_data(export)
        exported = json.loads(export.read_text(encoding="utf-8"))
        assert exported["grammars"]["baml"]["version"] == "unknown"
        assert exported["grammars"]["baml"]["capabilities"]["version"] == "unknown"


def test_analyzer_rejects_partial_inspection_and_preserves_failure_export(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    grammar_path = tmp_path / "baml.so"
    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    if library != grammar_path:
        grammar_path.write_bytes(library.read_bytes())
    analyzer = GrammarAnalyzer(
        tmp_path, trusted_artifacts=trusted_artifacts(grammar_path)
    )

    def inspect_raises(_: Path) -> str:
        raise RuntimeError("inspection failed")

    monkeypatch.setattr(analyzer, "extract_grammar_version", inspect_raises)
    assert analyzer.analyze_grammar_file("baml") is None
    capabilities = analyzer.get_grammar_capabilities("baml")
    assert capabilities["supported"] is False
    assert capabilities["validation_reason"] == "inspect_failed"

    export_path = tmp_path / "analysis.json"
    analyzer.export_analysis_data(export_path)
    exported = json.loads(export_path.read_text(encoding="utf-8"))
    assert exported["grammars"] == {}
    assert (
        "symbol_analysis" not in exported["validation_failures"]["baml"]["capabilities"]
    )
    assert (
        exported["validation_failures"]["baml"]["validation_reason"] == "inspect_failed"
    )


def _wait_for_file(path, process=None, timeout=45, *, deadline=None):
    """Wait for a nonempty marker, supervising ``process`` when one is given.

    ``deadline`` is an absolute monotonic time shared with the payload open of
    the same phase; without one the phase lasts ``timeout`` seconds from here.
    An exited controller is classified, with its own drain budget, before the
    deadline is asserted.
    """
    import time

    if deadline is None:
        deadline = time.monotonic() + timeout
    while not path.exists() or path.stat().st_size == 0:
        if process is not None and process.poll() is not None:
            if path.exists() and path.stat().st_size:
                return
            from types import SimpleNamespace
            from tests.native_policy import skip_policy_subprocess

            stdout, stderr = process.communicate(timeout=5)
            skip_policy_subprocess(
                SimpleNamespace(returncode=process.returncode, stdout=stdout)
            )
            raise AssertionError(
                f"supervised controller exited before {path.name}: {(stdout, stderr)}"
            )
        remaining = deadline - time.monotonic()
        assert remaining > 0, f"missing barrier: {path}"
        time.sleep(min(0.01, remaining))


def _observe_driver_record(path, controller, observer, deadline):
    """Sample, await completion, read: in that order, within one phase.

    The caller has seen ``path`` visible and nonempty. Worker liveness is
    sampled at that observation, before the completion wait or any retried
    open can let time pass. Returns ``(alive, record)``.
    """
    alive = observer.alive()
    _wait_for_file(published_signal(path), controller, deadline=deadline)
    return alive, json.loads(read_published_text(path, deadline=deadline))


def test_native_marker_published_at_controller_exit_is_observed(tmp_path):
    import time

    marker = tmp_path / "returned"

    class ExitingController:
        def poll(self):
            publish_text(marker, '{"complete": true}')
            return 0

    deadline = time.monotonic() + 45
    _wait_for_file(published_signal(marker), ExitingController(), deadline=deadline)
    assert read_published_text(marker, deadline=deadline) == '{"complete": true}'


class _NativeObserver:
    """Driver-owned oracle, independent of production bookkeeping and reaping."""

    def __init__(self, pid, creation):
        import psutil

        self.process = psutil.Process(pid)
        self.process.create_time()
        self.handle = None
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            self.ctypes = ctypes
            self.api = ctypes.WinDLL("kernel32", use_last_error=True)
            signatures = {
                "OpenProcess": (
                    [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD],
                    wintypes.HANDLE,
                ),
                "GetProcessTimes": (
                    [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4,
                    wintypes.BOOL,
                ),
                "WaitForSingleObject": (
                    [wintypes.HANDLE, wintypes.DWORD],
                    wintypes.DWORD,
                ),
                "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
            }
            for name, (arguments, result) in signatures.items():
                function = getattr(self.api, name)
                function.argtypes, function.restype = arguments, result
            self.handle = self.api.OpenProcess(0x100000 | 0x1000, False, pid)
            assert self.handle, ctypes.get_last_error()
            times = [wintypes.FILETIME() for _ in range(4)]
            assert self.api.GetProcessTimes(
                self.handle, *(ctypes.byref(t) for t in times)
            )
            actual = f"{(times[0].dwHighDateTime << 32) | times[0].dwLowDateTime:016x}"
            self.creation = actual
            if creation is not None:
                assert actual == creation
        assert self.alive(), "observer must be acquired while fixture is alive"

    def alive(self):
        import psutil

        if self.handle is not None:
            result = self.api.WaitForSingleObject(self.handle, 0)
            assert result in {0, 258}, self.ctypes.get_last_error()
            return result == 258
        try:
            return (
                self.process.is_running()
                and self.process.status() != psutil.STATUS_ZOMBIE
            )
        except psutil.NoSuchProcess:
            return False

    def close(self):
        if self.handle is not None:
            assert self.api.CloseHandle(self.handle)
            self.handle = None


_CLEANUP_DRIVER = """import json, os, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from chunker.grammar import integrity
from tests.native_barrier import publish_text
library, cleanup, release, returned, return_observed = map(Path, sys.argv[2:7])
original = integrity.shutil.rmtree
observed = {}
def publish(path, record):
    # Complete payload first, then its separate completion signal.
    publish_text(path, json.dumps(record))
def wait(path):
    deadline = time.monotonic() + 45
    while not path.exists():
        if time.monotonic() > deadline: raise RuntimeError("driver did not release " + path.name)
        time.sleep(0.01)
published = Path(os.environ["CHUNKER_TEST_OPEN_PUBLISHED"])
def remove(path, *args, **kwargs):
    publish(cleanup, {"root": str(path), "launcher_reaped": observed["state"].launcher.returncode is not None})
    # Only a worker that published native entry has state for the test to observe
    # before cleanup. Without entry (for example a policy denial) report at once.
    if published.exists():
        wait(release)
    return original(path, *args, **kwargs)
original_read = integrity._read_child
def read(*args, **kwargs):
    observed["state"] = kwargs["lifecycle"]
    return original_read(*args, **kwargs)
integrity._read_child = read
integrity.shutil.rmtree = remove
result = integrity.probe_native_grammar(library, "baml", provenance={"sha256": sys.argv[7]})
if result.reason == "policy_blocked":
    print(json.dumps({"schema": "native_test.policy_result.v1", "reason": result.reason}), flush=True)
    raise SystemExit(77)
s = observed["state"]
record = {"reason": result.reason, "digest": result.artifact_sha256, "launcher": s.launcher.pid, "worker": s.worker.pid if s.worker else None, "launcher_reaped": s.launcher.returncode is not None}
publish(returned, record)
wait(return_observed)
print(json.dumps(record), flush=True)
"""


def test_cleanup_driver_reports_probe_without_native_entry_unreleased(tmp_path):
    """A probe that never entered native code is not held at the cleanup barrier.

    Only an entered worker has state for the test to observe before cleanup. A
    probe that ends without entry, such as an application-control denial, must
    report its result (exit 77 for a denial) rather than wait for a release the
    test grants only after native entry.
    """
    import time

    library = tmp_path / "invalid.dll"
    library.write_bytes(b"reviewed bytes that are not a native library")
    names = ("cleanup", "release", "returned", "return-observed")
    cleanup, release, returned, return_observed = (tmp_path / n for n in names)
    driver = tmp_path / "driver.py"
    driver.write_text(_CLEANUP_DRIVER, encoding="utf-8")
    environment = dict(os.environ)
    environment["CHUNKER_TEST_OPEN_PUBLISHED"] = str(tmp_path / "opened-published")
    controller = subprocess.Popen(
        [
            sys.executable,
            "-I",
            str(driver),
            str(ROOT),
            str(library),
            str(cleanup),
            str(release),
            str(returned),
            str(return_observed),
            sha256(library.read_bytes()).hexdigest(),
        ],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 45
        _wait_for_file(published_signal(returned), controller, deadline=deadline)
        assert not release.exists(), "the test granted no release"
        assert published_signal(
            cleanup
        ).exists(), "cleanup publication completes before the result is reported"
        cleanup_text = read_published_text(cleanup, deadline=deadline)
        assert json.loads(cleanup_text)["launcher_reaped"]
        record = json.loads(read_published_text(returned, deadline=deadline))
        assert record["reason"] == "load_failed" and record["digest"] is None
        return_observed.touch()
        stdout, stderr = controller.communicate(timeout=45)
        assert controller.returncode == 0, stderr
        assert json.loads(stdout) == record
    finally:
        release.touch()
        return_observed.touch()
        if controller.poll() is None:
            controller.kill()
            controller.communicate(timeout=10)


@pytest.mark.parametrize("fault", ["timeout", "stdout_overflow", "stderr_overflow"])
def test_native_probe_worker_exits_before_snapshot_cleanup(tmp_path, fault):
    import time

    code = tmp_path / "native_open.c"
    code.write_text(
        r"""
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#ifdef _WIN32
#include <windows.h>
#include <process.h>
static HANDLE opened;
#define PID _getpid()
#define PAUSE() Sleep(10)
static void enter(HMODULE module) {
    char path[32768];
    if (!GetModuleFileNameA(module, path, sizeof(path))) abort();
    opened = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (opened == INVALID_HANDLE_VALUE) abort();
#else
#include <unistd.h>
#include <fcntl.h>
#include <dlfcn.h>
static int opened;
#define PID getpid()
#define PAUSE() usleep(10000)
static void enter(void) {
    Dl_info info;
    if (!dladdr((void *)enter, &info)) abort();
    const char *path = info.dli_fname;
    opened = open(path, O_RDONLY);
    if (opened < 0) abort();
#endif
    const char *marker_path = getenv("CHUNKER_TEST_OPEN_MARKER");
    char pending[32768];
    int length = snprintf(pending, sizeof(pending), "%s.%ld.tmp", marker_path, (long)PID);
    if (length < 0 || length >= sizeof(pending)) abort();
    FILE *marker = fopen(pending, "wb");
    if (!marker) abort();
    fprintf(marker, "%ld\n%s\n", (long)PID, path);
    if (fclose(marker) || rename(pending, marker_path)) abort();
    /* Destination visibility alone does not acknowledge publication completion.
       Signal separately after every marker operation has returned. */
    FILE *published = fopen(getenv("CHUNKER_TEST_OPEN_PUBLISHED"), "wb");
    if (!published || fputc('1', published) == EOF || fclose(published)) abort();
    const char *trigger = getenv("CHUNKER_TEST_OPEN_TRIGGER");
    for (;;) {
        FILE *release = fopen(trigger, "rb");
        if (release) { fclose(release); break; }
        PAUSE();
    }
    int descriptor = atoi(getenv("CHUNKER_TEST_OPEN_DESCRIPTOR"));
    if (descriptor) {
        FILE *output = descriptor == 1 ? stdout : stderr;
        for (int i = 0; i < 131072; ++i) fputc('x', output);
        fflush(output);
    }
    for (;;) PAUSE();
}
#ifdef _WIN32
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID reserved) {
    if (reason == DLL_PROCESS_ATTACH) enter(module);
    return TRUE;
}
#else
__attribute__((constructor)) static void start(void) { enter(); }
#endif
""",
        encoding="utf-8",
    )
    library = _compile_probe_fixture(tmp_path, [code])
    pin = trusted_artifacts(library)["baml"]
    marker, trigger, cleanup, release, returned, return_observed = [
        tmp_path / name
        for name in (
            "opened",
            "trigger",
            "cleanup",
            "release",
            "returned",
            "return-observed",
        )
    ]
    published = tmp_path / "opened-published"
    driver = tmp_path / "driver.py"
    driver.write_text(_CLEANUP_DRIVER, encoding="utf-8")
    environment = dict(os.environ)
    environment.update(
        {
            "CHUNKER_TEST_OPEN_MARKER": str(marker),
            "CHUNKER_TEST_OPEN_PUBLISHED": str(published),
            "CHUNKER_TEST_OPEN_TRIGGER": str(trigger),
            "CHUNKER_TEST_OPEN_DESCRIPTOR": str(
                {"timeout": 0, "stdout_overflow": 1, "stderr_overflow": 2}[fault]
            ),
        }
    )
    controller = subprocess.Popen(
        [
            sys.executable,
            "-I",
            str(driver),
            str(ROOT),
            str(library),
            str(cleanup),
            str(release),
            str(returned),
            str(return_observed),
            pin["sha256"],
        ],
        env=environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    observer = None
    snapshot = None
    try:
        opened_deadline = time.monotonic() + 45
        _wait_for_file(published, controller, deadline=opened_deadline)
        lines = read_published_text(marker, deadline=opened_deadline).splitlines()
        pid, snapshot = int(lines[0]), Path(lines[1])
        assert snapshot != library and snapshot.parent.name.startswith(
            "chunker-native-probe-"
        )
        assert sha256(snapshot.read_bytes()).hexdigest() == pin["sha256"]
        ready = json.loads(
            (snapshot.parent / ".native-probe-worker.json").read_text(encoding="utf-8")
        )
        assert ready["pid"] == pid
        observer = _NativeObserver(pid, ready["windows_creation_filetime"])
        if fault != "timeout":
            trigger.touch()
        cleanup_deadline = time.monotonic() + 45
        while not cleanup.exists() and not returned.exists():
            if controller.poll() is not None:
                break
            assert (
                time.monotonic() < cleanup_deadline
            ), "controller did not reach cleanup or return"
            time.sleep(0.01)
        before = cleanup_record = None
        if cleanup.exists() and cleanup.stat().st_size:
            before, cleanup_record = _observe_driver_record(
                cleanup, controller, observer, cleanup_deadline
            )
        release.touch()
        return_deadline = time.monotonic() + 45
        _wait_for_file(returned, controller, deadline=return_deadline)
        at_return, return_record = _observe_driver_record(
            returned, controller, observer, return_deadline
        )
        return_observed.touch()
        stdout, stderr = controller.communicate(timeout=45)
        # Capture both oracle values before emergency cleanup, even on unlink failure.
        print(
            json.dumps(
                {
                    "native_open_observation": True,
                    "fault": fault,
                    "worker": pid,
                    "snapshot": str(snapshot),
                    "sha256": pin["sha256"],
                    "alive_before_cleanup": before,
                    "actual_worker_alive_at_return": at_return,
                    "return_observation": "post-probe barrier before controller exit",
                }
            ),
            flush=True,
        )
        assert before is not True and not at_return, {
            "actual_worker_alive_before_cleanup": before,
            "actual_worker_alive_at_return": at_return,
            "stderr": stderr,
        }
        assert controller.returncode == 0, stderr
        result = json.loads(stdout)
        assert result == return_record
        assert result["reason"] == ("timeout" if fault == "timeout" else "ack_invalid")
        assert result["digest"] is None and result["worker"] == pid
        assert (
            cleanup_record is not None
            and cleanup_record["launcher_reaped"]
            and result["launcher_reaped"]
        )
        if sys.platform == "win32":
            assert (
                result["launcher"] != pid
            ), "affected real venv redirector topology is required"
        assert not snapshot.parent.exists()
        renamed = library.with_name("released" + library.suffix)
        library.rename(renamed)
        renamed.unlink()
        print(
            json.dumps(
                {
                    "fault": fault,
                    "snapshot": str(snapshot),
                    "sha256": pin["sha256"],
                    "worker": pid,
                    "launcher": result["launcher"],
                    "alive_before_cleanup": before,
                    "alive_at_return": at_return,
                    "python": sys.version,
                    "executable": sys.executable,
                    "base_executable": sys._base_executable,
                }
            ),
            flush=True,
        )
    finally:
        release.touch()
        return_observed.touch()
        if observer is not None:
            if observer.alive():
                observer.process.kill()
                emergency_deadline = time.monotonic() + 10
                while observer.alive():
                    assert (
                        time.monotonic() < emergency_deadline
                    ), f"Retained probe PID {observer.process.pid} outlived teardown deadline"
                    time.sleep(0.01)
            observer.close()
        if controller.poll() is None:
            controller.kill()
        controller.communicate(timeout=10)
        if snapshot is not None and snapshot.parent.exists():
            remove_retained_probe_root(snapshot.parent)


class _BarrierClock:
    """Fake monotonic time for the barrier helper, in whole microseconds."""

    def __init__(self, oversleep=0):
        self.ticks, self.sleeps, self.oversleep = 5_000_000, [], oversleep

    def now(self):
        return self.ticks / 1_000_000

    def after(self, microseconds):
        return (self.ticks + microseconds) / 1_000_000

    def sleep(self, seconds):
        # Bounded, so a mutant that never gives up cannot spin.
        assert len(self.sleeps) < 500, "barrier open retried without bound"
        self.sleeps.append(round(seconds * 1_000_000))
        self.ticks += self.sleeps[-1] + self.oversleep


def _model_barrier(monkeypatch, *, windows=True, oversleep=0):
    """Model Windows and time in the barrier helper alone."""
    from tests import native_barrier

    clock = _BarrierClock(oversleep)
    monkeypatch.setattr(native_barrier, "_clock", clock.now)
    monkeypatch.setattr(native_barrier, "_sleep", clock.sleep)
    monkeypatch.setattr(native_barrier, "_is_windows", lambda: windows)
    return clock


def _open_denial(path, error_number, winerror=None, kind=PermissionError):
    error = kind(error_number, "injected barrier fault", str(path))
    if winerror is not None:
        # POSIX discards a fourth constructor argument; assign and confirm.
        error.winerror = winerror
        assert error.winerror == winerror
    return error


def _fault_opens(monkeypatch, path, fault):
    """Fault opens of exactly ``path``; ``fault(n)`` returns an error or None."""
    real_open, attempts = Path.open, []

    def controlled(self, *args, **kwargs):
        if self != path:
            return real_open(self, *args, **kwargs)
        attempts.append(self)
        error = fault(len(attempts))
        if error is not None:
            raise error
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", controlled)
    return attempts


def test_native_barrier_signals_only_after_replace_returns(tmp_path, monkeypatch):
    import errno

    path = tmp_path / "returned"
    real_replace, inside = Path.replace, []

    def replace(self, target):
        result = real_replace(self, target)
        # After the syscall and before the publisher regains control.
        inside.append(
            (
                Path(target).read_bytes(),
                self.exists(),
                published_signal(path).exists(),
            )
        )
        return result

    monkeypatch.setattr(Path, "replace", replace)
    publish_text(path, "complete é世")
    assert inside == [(b"complete \xc3\xa9\xe4\xb8\x96", False, False)]
    assert published_signal(path).read_bytes() == b"1"
    assert published_signal(path).name == "returned-published"

    failed = tmp_path / "cleanup"
    injected = OSError(errno.EIO, "injected replace failure")

    def failing_replace(self, target):
        raise injected

    monkeypatch.setattr(Path, "replace", failing_replace)
    with pytest.raises(OSError) as caught:
        publish_text(failed, "never published")
    assert caught.value is injected
    assert not failed.exists() and not published_signal(failed).exists()


@pytest.mark.parametrize(
    ("name", "winerror", "denials"),
    [
        pytest.param("cleanup", 5, 1, id="cleanup-5"),
        pytest.param("cleanup", 32, 2, id="cleanup-32"),
        pytest.param("cleanup", None, 2, id="cleanup-crt"),
        pytest.param("returned", 5, 2, id="returned-5"),
        pytest.param("returned", 32, 1, id="returned-32"),
        pytest.param("returned", None, 1, id="returned-crt"),
    ],
)
def test_native_barrier_recovers_only_an_eligible_open(
    tmp_path, monkeypatch, caplog, name, winerror, denials
):
    import errno
    import logging
    import warnings

    path = tmp_path / name
    publish_text(path, '{"text": "café 世界"}')
    clock = _model_barrier(monkeypatch)
    # An explicit code is isolated from the bare CRT errno 13 branch.
    number = errno.EACCES if winerror is None else errno.EPERM
    errors = [_open_denial(path, number, winerror) for _ in range(denials)]
    first = repr(errors[0])
    attempts = _fault_opens(
        monkeypatch, path, lambda n: errors[n - 1] if n <= denials else None
    )
    with (
        caplog.at_level(logging.WARNING, logger="tests.native_barrier"),
        warnings.catch_warnings(record=True) as warned,
    ):
        warnings.simplefilter("always")
        text = read_published_text(path, deadline=clock.after(45_000_000))
    assert text == '{"text": "café 世界"}'
    assert len(attempts) == denials + 1
    assert clock.sleeps == [10_000] * denials
    expected = (
        f"recovered barrier open: path={path} first_error={first} "
        f"denials={denials} elapsed=0.0{denials}0s"
    )
    logged = [r for r in caplog.records if r.name == "tests.native_barrier"]
    assert [(r.levelno, r.getMessage()) for r in logged] == [
        (logging.WARNING, expected)
    ]
    assert [(w.category, str(w.message)) for w in warned] == [
        (RuntimeWarning, expected)
    ]
    assert Path(warned[0].filename) == Path(__file__)


def test_native_barrier_persistent_denial_keeps_deadline_and_error(
    tmp_path, monkeypatch
):
    import errno

    path = tmp_path / "returned"
    publish_text(path, "{}")

    def run(budget, oversleep=0):
        raised, times = [], []
        with monkeypatch.context() as patch:
            clock = _model_barrier(patch, oversleep=oversleep)
            start = clock.ticks

            def deny(_attempt):
                times.append(clock.ticks - start)
                raised.append(_open_denial(path, errno.EACCES))
                return raised[-1]

            attempts = _fault_opens(patch, path, deny)
            try:
                read_published_text(path, deadline=clock.after(budget))
            except (
                BaseException
            ) as error:  # noqa: BLE001 - exact identity is the contract
                caught = error
            else:
                pytest.fail("a persistent denial was reported as a read")
        return caught, raised, times, clock.sleeps, attempts

    # An already-expired phase opens nothing.
    caught, raised, times, sleeps, attempts = run(0)
    assert type(caught) is AssertionError
    assert str(caught) == f"barrier phase expired before opening {path}"
    assert attempts == [] and raised == [] and sleeps == []

    # 25 ms left: distinct denials, the last sleep clipped to the remainder.
    caught, raised, times, sleeps, _ = run(25_000)
    assert times == [0, 10_000, 20_000] and sleeps == [10_000, 10_000, 5_000]
    assert caught is raised[-1] and len(set(map(id, raised))) == 3
    assert caught.filename == str(path) and caught.errno == errno.EACCES
    assert getattr(caught, "winerror", None) is None
    assert caught.__notes__ == [
        f"barrier open of {path} denied on 3 attempt(s) over 0.025s"
    ]

    # A long caller budget is capped one second after the first open.
    caught, raised, times, sleeps, _ = run(45_000_000)
    assert times == list(range(0, 1_000_000, 10_000)) and sum(sleeps) == 1_000_000
    assert caught is raised[-1] and caught.filename == str(path)
    assert caught.__notes__ == [
        f"barrier open of {path} denied on 100 attempt(s) over 1.000s"
    ]

    # A sleeper that overslept past the cutoff triggers no late open.
    caught, raised, times, sleeps, _ = run(45_000_000, oversleep=5_000_000)
    assert times == [0] and sleeps == [10_000]
    assert caught is raised[0] and caught.filename == str(path)


class _FaultyStream:
    """A real opened stream whose read or close raises one injected error."""

    def __init__(self, stream, stage, error):
        self.stream, self.stage, self.error = stream, stage, error

    def __enter__(self):
        return self

    def __exit__(self, *exception):
        self.close()
        return False

    def read(self):
        if self.stage == "read":
            raise self.error
        return self.stream.read()

    def close(self):
        self.stream.close()
        if self.stage == "close":
            raise self.error


@pytest.mark.parametrize(
    ("windows", "stage", "number", "winerror"),
    [
        pytest.param(False, "open", "EACCES", None, id="linux-eacces"),
        pytest.param(True, "open", "EPERM", None, id="windows-eperm"),
        pytest.param(True, "open", "EACCES", 1224, id="windows-unrelated-code"),
        pytest.param(True, "open", "EACCES", 33, id="windows-lock-violation"),
        pytest.param(True, "open", "EACCES", True, id="windows-non-integer-code"),
        pytest.param(True, "open", "EIO", None, id="windows-eio"),
        pytest.param(True, "read", "EACCES", 33, id="read-lock-violation"),
        pytest.param(True, "read", "EACCES", None, id="read-eligible-denial"),
        pytest.param(True, "close", "EACCES", 32, id="close-eligible-denial"),
    ],
)
def test_native_barrier_propagates_other_failures(
    tmp_path, monkeypatch, recwarn, windows, stage, number, winerror
):
    import errno

    path = tmp_path / "returned"
    publish_text(path, "{}")
    clock = _model_barrier(monkeypatch, windows=windows)
    number = getattr(errno, number)
    kind = PermissionError if number in {errno.EACCES, errno.EPERM} else OSError
    injected = _open_denial(path, number, winerror, kind)
    real_open, opened = Path.open, []

    def controlled(self, *args, **kwargs):
        if self != path:
            return real_open(self, *args, **kwargs)
        opened.append(None)
        if stage == "open":
            raise injected
        opened[-1] = real_open(self, *args, **kwargs)
        return _FaultyStream(opened[-1], stage, injected)

    monkeypatch.setattr(Path, "open", controlled)
    with pytest.raises(OSError) as caught:
        read_published_text(path, deadline=clock.after(45_000_000))
    assert caught.value is injected
    assert len(opened) == 1 and clock.sleeps == [] and not recwarn.list
    assert not hasattr(injected, "__notes__")
    assert opened[0] is None or opened[0].closed


def test_native_barrier_propagates_other_failures_on_first_consumption(
    tmp_path, monkeypatch, recwarn
):
    """An acknowledged payload that is absent or unusable fails on first use."""
    clock = _model_barrier(monkeypatch)
    deadline = clock.after(45_000_000)

    class Worker:
        def alive(self):
            return False

    for name, payload, failure in (
        ("cleanup", None, FileNotFoundError),
        ("returned", b"\xff\xfe{}", UnicodeDecodeError),
        ("opened", b'{"reason": ', json.JSONDecodeError),
    ):
        path = tmp_path / name
        published_signal(path).write_bytes(b"1")
        if payload is not None:
            path.write_bytes(payload)
        attempts = _fault_opens(monkeypatch, path, lambda _attempt: None)
        with pytest.raises(failure):
            _observe_driver_record(path, None, Worker(), deadline)
        assert len(attempts) == 1, name
    assert clock.sleeps == [] and not recwarn.list


@pytest.mark.parametrize("policy", [True, False], ids=["policy-77", "ordinary-1"])
def test_native_barrier_classifies_exit_at_deadline(tmp_path, policy):
    import time

    code = (
        "import json, sys; print(json.dumps({'schema': "
        "'native_test.policy_result.v1', 'reason': 'policy_blocked'})); "
        "raise SystemExit(77)"
        if policy
        else "import sys; sys.stderr.write('barrier-exit-token-609'); "
        "raise SystemExit(1)"
    )
    process = subprocess.Popen(
        [sys.executable, "-I", "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        # Exited, never drained, marker absent, phase already expired.
        assert process.wait(timeout=30) == (77 if policy else 1)
        real_communicate, drains = process.communicate, []

        def communicate(input=None, timeout=None):  # noqa: A002 - Popen's signature
            drains.append(timeout)
            return real_communicate(input=input, timeout=timeout)

        process.communicate = communicate
        with pytest.raises(
            pytest.skip.Exception if policy else AssertionError
        ) as caught:
            _wait_for_file(
                tmp_path / "unpublished", process, deadline=time.monotonic() - 1
            )
        assert drains == [5]
        if not policy:
            # The whole message: the marker's name, then (stdout, stderr).
            assert str(caught.value) == (
                "supervised controller exited before unpublished: "
                "('', 'barrier-exit-token-609')"
            )
    finally:
        if process.poll() is None:
            process.kill()
        process.communicate(timeout=10)


@pytest.mark.parametrize("name", ["cleanup", "returned"])
def test_native_barrier_observes_worker_before_waiting_for_payload(
    tmp_path, monkeypatch, name
):
    import errno
    import time

    module = sys.modules[__name__]
    real_wait, real_read = _wait_for_file, read_published_text
    waits, reads = [], []

    def wait(path, process=None, timeout=45, *, deadline=None):
        waits.append((path.name, deadline))
        return real_wait(path, process, timeout, deadline=deadline)

    def read(path, *, deadline):
        reads.append((path.name, deadline))
        return real_read(path, deadline=deadline)

    monkeypatch.setattr(module, "_wait_for_file", wait)
    monkeypatch.setattr(module, "read_published_text", read)

    class Worker:
        def __init__(self):
            self.state, self.samples = True, []

        def alive(self):
            self.samples.append(self.state)
            return self.state

    class Controller:
        """Publishes the completion signal on its third poll, if ever."""

        def __init__(self, path, worker, publishes):
            self.path, self.worker, self.publishes, self.polls = (
                path,
                worker,
                publishes,
                0,
            )

        def poll(self):
            self.polls += 1
            if self.polls == 2:
                self.worker.state = False
            if self.polls == 3 and self.publishes:
                published_signal(self.path).write_bytes(b"1")

    def arrange(directory, publishes):
        directory.mkdir()
        path = directory / name
        # Visible and nonempty, with its completion signal withheld.
        path.write_text('{"phase": "café"}', encoding="utf-8")
        worker = Worker()
        opens = _fault_opens(
            monkeypatch,
            path,
            lambda _attempt: (
                None
                if published_signal(path).exists()
                else PermissionError(errno.EACCES, "still publishing", str(path))
            ),
        )
        return path, worker, Controller(path, worker, publishes), opens

    path, worker, controller, opens = arrange(tmp_path / "completed", True)
    deadline = time.monotonic() + 45
    alive, record = _observe_driver_record(path, controller, worker, deadline)
    assert alive is True and worker.samples == [True] and worker.state is False
    assert record == {"phase": "café"}
    assert len(opens) == 1 and controller.polls == 3
    assert waits == [(name + "-published", deadline)]
    assert reads == [(name, deadline)]

    del waits[:], reads[:]
    path, worker, controller, opens = arrange(tmp_path / "withheld", False)
    started = time.monotonic()
    deadline = started + 0.2
    with pytest.raises(AssertionError) as missing:
        _observe_driver_record(path, controller, worker, deadline)
    # The assertion's own message is the first line; pytest appends its
    # explanation of the failed comparison after it.
    assert str(missing.value).split("\n", 1)[0] == (
        f"missing barrier: {published_signal(path)}"
    )
    assert time.monotonic() - started < 5, "the missing-signal wait is bounded"
    assert opens == [] and reads == [] and worker.samples == [True]
    assert waits == [(name + "-published", deadline)]


@pytest.mark.parametrize(
    ("exercise", "environmental", "opened_denials"),
    [
        pytest.param("no_entry", 0, 0, id="no_entry"),
        pytest.param("stdout_overflow", 0, 0, id="stdout_overflow"),
        # A real sharing denial can follow the injected one. That recovery is
        # valid too, so no exact open count is required.
        pytest.param("no_entry", 1, 0, id="no_entry-environmental-denial"),
        # The worker exercise also reads ``opened`` through the bounded open.
        # A denial there is a third, equally valid, recovery.
        pytest.param("stdout_overflow", 0, 1, id="stdout_overflow-opened-denial"),
    ],
)
def test_native_barrier_driver_uses_both_published_records(
    tmp_path, monkeypatch, caplog, exercise, environmental, opened_denials
):
    import errno
    import logging
    import re
    import warnings
    from tests import native_barrier

    module = sys.modules[__name__]
    monkeypatch.setattr(native_barrier, "_is_windows", lambda: True)
    payloads = {tmp_path / "cleanup": 0, tmp_path / "returned": 0}
    injected, reads = {}, dict(payloads)
    opened, opened_attempts = tmp_path / "opened", []
    # Every denial this process saw at an open, per path, as the reader's
    # ``first_error`` field would show it. Injected or real, in order.
    denied = {tmp_path / "cleanup": [], tmp_path / "returned": [], opened: []}

    def deny(path, text):
        error = PermissionError(errno.EACCES, text, str(path))
        denied[path].append(repr(error))
        return error

    def really_open(path, *args, **kwargs):
        try:
            return real_open(path, *args, **kwargs)
        except PermissionError as error:
            denied[path].append(repr(error))
            raise

    return_observed = tmp_path / "return-observed"
    events, recording = [], [True]
    real_open, real_touch, real_wait = Path.open, Path.touch, _wait_for_file
    real_init, real_alive = _NativeObserver.__init__, _NativeObserver.alive

    def controlled_open(self, *args, **kwargs):
        if self == opened:
            opened_attempts.append(self)
            if len(opened_attempts) <= opened_denials:
                raise deny(self, "environmental sharing denial")
            return really_open(self, *args, **kwargs)
        if self in payloads:
            assert published_signal(
                self
            ).exists(), f"{self.name} opened before its completion signal"
            payloads[self] += 1
            if payloads[self] == 1:
                if recording[0]:
                    events.append("open:" + self.name)
                # Deny the first open of each parent payload; permit the next.
                error = deny(self, "injected sharing denial")
                assert self not in injected
                injected[self] = repr(error)
                raise error
            if self.name == "returned" and payloads[self] <= 1 + environmental:
                raise deny(self, "environmental sharing denial")
            stream = really_open(self, *args, **kwargs)
            reads[self] += 1
            return stream
        return real_open(self, *args, **kwargs)

    def touch(self, *args, **kwargs):
        if self == return_observed:
            # Stop at the acknowledgment, before teardown.
            recording[0] = False
        return real_touch(self, *args, **kwargs)

    def wait(path, process=None, timeout=45, *, deadline=None):
        if recording[0] and path.name in {"cleanup-published", "returned-published"}:
            events.append("wait:" + path.name)
        return real_wait(path, process, timeout, deadline=deadline)

    def init(self, *args, **kwargs):
        real_init(self, *args, **kwargs)
        # Start after observer construction.
        del events[:]

    def alive(self):
        if recording[0]:
            events.append("alive")
        return real_alive(self)

    monkeypatch.setattr(Path, "open", controlled_open)
    monkeypatch.setattr(Path, "touch", touch)
    monkeypatch.setattr(module, "_wait_for_file", wait)
    monkeypatch.setattr(_NativeObserver, "__init__", init)
    monkeypatch.setattr(_NativeObserver, "alive", alive)
    with (
        caplog.at_level(logging.WARNING, logger="tests.native_barrier"),
        warnings.catch_warnings(record=True) as warned,
    ):
        warnings.simplefilter("always")
        # Each exercise asserts that the driver's stdout equals the record
        # read from ``returned``.
        if exercise == "no_entry":
            test_cleanup_driver_reports_probe_without_native_entry_unreleased(tmp_path)
        else:
            test_native_probe_worker_exits_before_snapshot_cleanup(tmp_path, exercise)
    # The injected denial happened and each record was then read exactly once.
    assert set(injected) == set(payloads) and set(reads.values()) == {1}
    assert payloads[tmp_path / "returned"] >= 2 + environmental
    recovered = [
        r.getMessage() for r in caplog.records if r.name == "tests.native_barrier"
    ]
    assert [str(w.message) for w in warned if w.category is RuntimeWarning] == recovered
    # Parse every recovery into its fields with one anchored pattern, taken
    # from the reader's format. Nothing below matches a prefix or a substring.
    record_format = re.compile(
        r"recovered barrier open: path=(?P<path>.*) first_error=(?P<first>.*) "
        r"denials=(?P<denials>0|[1-9][0-9]*) "
        r"elapsed=(?P<elapsed>(?:0|[1-9][0-9]*)\.[0-9]{3})s",
        re.DOTALL,
    )
    cleanup, returned = tmp_path / "cleanup", tmp_path / "returned"
    by_path = {cleanup: [], returned: [], opened: []}
    for position, message in enumerate(recovered):
        fields = record_format.fullmatch(message)
        assert fields is not None, f"malformed recovery record: {message!r}"
        path = Path(fields["path"])
        assert path in by_path, f"recovery for an unexpected path: {message!r}"
        # The reader formats the very path object it was given.
        assert fields["path"] == str(path), f"respelled path: {message!r}"
        by_path[path].append((position, fields["first"], int(fields["denials"])))
    # ``cleanup`` and ``returned``: exactly one record each, in that order,
    # naming the injected denial and counting every denied attempt observed.
    positions = []
    for path in (cleanup, returned):
        assert len(by_path[path]) == 1, (path.name, recovered)
        position, first, count = by_path[path][0]
        positions.append(position)
        assert first == injected[path] == denied[path][0]
        assert count == len(denied[path]) == payloads[path] - 1
    assert positions == sorted(positions), recovered
    # ``opened`` is read once, by the worker exercise alone: one record if and
    # only if that read was denied, with the same two fields.
    if exercise == "no_entry":
        assert opened_attempts == []
    else:
        assert len(denied[opened]) >= opened_denials
        assert len(opened_attempts) == len(denied[opened]) + 1
    assert len(by_path[opened]) == (1 if denied[opened] else 0), recovered
    for _position, first, count in by_path[opened]:
        assert first == denied[opened][0]
        assert count == len(denied[opened])
    if exercise == "no_entry":
        assert events == ["wait:returned-published", "open:cleanup", "open:returned"]
    else:
        # The worker is sampled before the first completion wait and the first
        # payload open of each phase.
        assert events == [
            "alive",
            "wait:cleanup-published",
            "open:cleanup",
            "alive",
            "wait:returned-published",
            "open:returned",
        ]


@pytest.mark.parametrize("status", ["zero", "abnormal", "unavailable"])
def test_native_actual_worker_status_required_after_real_ack(
    tmp_path, monkeypatch, status
):
    from chunker.grammar import integrity
    from tests.native_policy import skip_policy_reply_under_status_fault

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    original_read, original_exited = integrity._read_child, integrity._worker_exited
    observed, inspected, actual_statuses = [], [], []

    def read(command, cwd, timeout, **kwargs):
        if status == "abnormal":
            command = list(command)
            command[3] = command[3].replace(
                "raise SystemExit(_native_probe_child(*sys.argv[2:]))",
                "import os; result = _native_probe_child(*sys.argv[2:]); sys.stdout.flush(); os._exit(7 if result == 0 else result)",
            )
        result = original_read(command, cwd, timeout, **kwargs)
        state = kwargs["lifecycle"]
        if status == "unavailable":
            skip_policy_reply_under_status_fault(
                result, command, state, kwargs["worker_nonce"], actual_statuses, ""
            )
        if status == "unavailable":
            pairs = json.loads(result[1], object_pairs_hook=list)
            ack = dict(pairs)
            assert len(pairs) == len(ack)
            assert ack == {
                "schema": "native_probe.v1",
                "nonce": kwargs["worker_nonce"],
                "language": command[-4],
                "sha256": command[-3],
                "loader_returned": True,
                "parse_returned": True,
            }
            assert not result[3] and not result[4]
        else:
            ack = json.loads(result[1])
        observed.append(
            (
                state.worker_status,
                state.launcher.returncode,
                state.cleanup_safe,
                ack,
            )
        )
        return result

    def exited(state):
        done = original_exited(state)
        if done and status == "unavailable":
            actual_statuses.append(state.worker_status)
            state.worker_status = None
        return done

    monkeypatch.setattr(integrity, "_read_child", read)
    monkeypatch.setattr(integrity, "_worker_exited", exited)
    result = integrity.probe_native_grammar(
        library,
        "baml",
        provenance=trusted_artifacts(library)["baml"],
        sample=FIXTURE.read_bytes(),
        inspect_artifact=inspected.append,
    )
    worker_status, launcher_status, safe, ack = observed[0]
    assert ack["loader_returned"] is True and ack["parse_returned"] is True
    assert safe
    if status == "zero":
        assert result.supported and worker_status == launcher_status == 0
        assert len(inspected) == 1 and not inspected[0].exists()
    else:
        assert result.reason == "child_failed" and result.artifact_sha256 is None
        assert not inspected
        assert worker_status == (7 if status == "abnormal" else None)


def _write_fault_launcher(directory):
    """Launcher reports 0 only for the worker exit this fixture injected.

    The injecting worker publishes a sentinel before its deliberate exit 7, so
    a genuine child status 7 (or any other real failure) is never masked.
    """
    launcher, injected = directory / "fault_launcher.py", directory / "fault-injected"
    launcher.write_text(
        "import os,subprocess,sys; child=subprocess.Popen([sys._base_executable,*sys.argv[1:]], stdin=sys.stdin.buffer, stdout=sys.stdout.buffer, stderr=sys.stderr.buffer); status=child.wait(); "
        f"raise SystemExit(0 if status == 7 and os.path.exists({str(injected)!r}) else status)",
        encoding="utf-8",
    )
    return launcher, injected


def _inject_worker_exit_7(injected):
    """Worker suffix: inject exit 7 only after genuine success, with sentinel."""
    return (
        f"open({str(injected)!r}, 'x').close() if result == 0 else None; "
        "os._exit(7 if result == 0 else result)"
    )


def test_native_valid_ack_abnormal_worker_launcher_zero(tmp_path, monkeypatch):
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    original_read = integrity._read_child
    states, replies, roots = [], [], []
    launcher, injected = _write_fault_launcher(tmp_path)

    def read(command, cwd, timeout, **kwargs):
        import sysconfig

        command = list(command)
        # The fault worker directly uses the base interpreter; supply this test
        # environment's approved dependencies without another venv redirector.
        command[3] = (
            "import sys; sys.path.insert(0, "
            + repr(sysconfig.get_path("purelib"))
            + "); "
            + command[3]
        ).replace(
            "raise SystemExit(_native_probe_child(*sys.argv[2:]))",
            "import os; result=_native_probe_child(*sys.argv[2:]); sys.stdout.flush(); "
            + _inject_worker_exit_7(injected),
        )
        states.append(kwargs["lifecycle"])
        roots.append(cwd)
        result = original_read(
            [sys._base_executable, "-I", str(launcher), *command[1:]],
            cwd,
            timeout,
            **kwargs,
        )
        replies.append(result)
        return result

    monkeypatch.setattr(integrity, "_read_child", read)
    try:
        result = integrity.probe_native_grammar(
            library,
            "baml",
            provenance=trusted_artifacts(library)["baml"],
            sample=FIXTURE.read_bytes(),
        )
        if sys.platform == "win32" and states[0].worker is not None:
            print(
                json.dumps(
                    {
                        "actual_worker_status_control": True,
                        "worker_status": states[0].worker_status,
                        "launcher_status": replies[0][0],
                        "ack_bytes": repr(replies[0][1]),
                        "stderr": repr(replies[0][2]),
                        "result": result.reason,
                    }
                ),
                flush=True,
            )
        assert result.reason == "child_failed" and result.artifact_sha256 is None
        if sys.platform == "win32":
            assert states[0].worker is not None, replies
            assert states[0].worker.pid != states[0].launcher.pid
            assert states[0].worker_status == 7 and replies[0][0] == 0
            assert json.loads(replies[0][1])["parse_returned"] is True
            assert states[0].cleanup_safe and not roots[0].exists()
        else:
            assert states[0].worker is None and not states[0].cleanup_safe
            assert not replies and roots[0].exists()
    finally:
        for root in roots:
            if root.exists():
                remove_retained_probe_root(root)


def test_native_handle_acquisition_precedes_start(tmp_path, monkeypatch):
    import psutil
    from types import SimpleNamespace
    from chunker.grammar import integrity

    worker = subprocess.Popen(
        [sys._base_executable, "-I", "-c", "import time; time.sleep(60)"],
        stdin=subprocess.PIPE,
    )
    identity = psutil.Process(worker.pid)
    events = []
    candidate_creation = "0123456789abcdef"

    class Candidate:
        def __init__(self, pid):
            assert pid == worker.pid
            events.append("open")

        def creation(self):
            events.append("creation")
            return candidate_creation

        def exited(self):
            events.append("wait")
            return False

        def terminate(self):
            events.append("terminate")
            pytest.fail("unarmed candidate cannot be signaled")

        def close(self):
            events.append("close")

    windows = SimpleNamespace(platform="win32", exception=sys.exception)
    monkeypatch.setattr(integrity, "sys", windows)
    monkeypatch.setattr(integrity, "_WindowsProcess", Candidate)
    record = {
        "pid": worker.pid,
        "ppid": identity.ppid(),
        "windows_creation_filetime": "0000000000000000",
    }
    state = integrity._ProbeLifecycle(
        launch_attempted=True, launcher=worker, known={worker.pid: identity}
    )
    try:
        with pytest.raises(ValueError, match="identity mismatch"):
            integrity._register_worker(state, record)
        assert events == ["open", "creation", "close"]
        assert (
            state.worker_handle is None
            and not state.discovery_complete
            and worker.poll() is None
        )
        events.clear()
        record["windows_creation_filetime"] = candidate_creation
        integrity._register_worker(state, record)
        assert events == ["open", "creation", "wait"]
        assert state.worker_handle is not None and state.discovery_complete
        # Transfer completed before the controller can grant the start byte.
        state.aborted = True
        with pytest.raises(ValueError, match="launcher lost"):
            integrity._register_worker(state, record)
        assert events == [
            "open",
            "creation",
            "wait",
        ], "late registration cannot reopen by PID"
        state.worker_handle.close()
    finally:
        worker.kill()
        worker.wait(timeout=10)
        worker.stdin.close()


def _failing_close_candidate(pid, events, original, close_error):
    """Unarmed Windows handle: validation is cancelled, then disposal also fails."""

    class Candidate:
        def __init__(self, candidate_pid):
            assert candidate_pid == pid
            events.append("open")

        def creation(self):
            events.append("creation")
            raise original

        def exited(self):
            events.append("wait")
            pytest.fail("cancelled validation must not reach the exit check")

        def terminate(self):
            events.append("terminate")
            pytest.fail("unarmed candidate cannot be signaled")

        def close(self):
            events.append("close")
            raise close_error

    return Candidate


_CLOSE_FAILURES = pytest.mark.parametrize(
    "close_error",
    [OSError("unarmed close failure"), KeyboardInterrupt("second cancellation")],
    ids=["close_oserror", "close_interrupt"],
)


@_CLOSE_FAILURES
def test_native_unarmed_close_failure_preserves_original_cancellation(
    monkeypatch, close_error
):
    import traceback
    import psutil
    from types import SimpleNamespace
    from chunker.grammar import integrity

    worker = subprocess.Popen(
        [sys._base_executable, "-I", "-c", "import time; time.sleep(60)"],
        stdin=subprocess.PIPE,
    )
    identity = psutil.Process(worker.pid)
    events = []
    original = KeyboardInterrupt("original validation cancellation")
    candidate = _failing_close_candidate(worker.pid, events, original, close_error)
    windows = SimpleNamespace(platform="win32", exception=sys.exception)
    monkeypatch.setattr(integrity, "sys", windows)
    monkeypatch.setattr(integrity, "_WindowsProcess", candidate)
    record = {
        "pid": worker.pid,
        "ppid": identity.ppid(),
        "windows_creation_filetime": "0123456789abcdef",
    }
    state = integrity._ProbeLifecycle(
        launch_attempted=True, launcher=worker, known={worker.pid: identity}
    )
    try:
        try:
            integrity._register_worker(state, record)
        except BaseException as error:  # noqa: BLE001 - identity is the contract
            caught = error
        else:
            pytest.fail("cancelled registration unexpectedly succeeded")
        assert caught is original, f"original cancellation replaced by {caught!r}"
        frames = traceback.extract_tb(caught.__traceback__)
        assert frames[-1].name == "creation", "original traceback not preserved"
        assert events == ["open", "creation", "close"], "one close, no signal"
        assert state.worker is None and state.worker_handle is None
        assert not state.discovery_complete and worker.poll() is None
    finally:
        worker.kill()
        worker.wait(timeout=10)
        worker.stdin.close()


@_CLOSE_FAILURES
def test_native_probe_unarmed_close_failure_keeps_cancellation_and_root(
    tmp_path, monkeypatch, close_error
):
    import traceback
    from types import SimpleNamespace
    from chunker.grammar import integrity

    # Startup-only pinned bytes: the start byte is never granted, so no native
    # entry is possible. The real _read_child, bootstrap, worker and pipes run on
    # the actual OS; only registration sees the Windows handle adapter.
    library = tmp_path / "startup-only.so"
    library.write_bytes(b"reviewed startup-only fixture; native entry never granted")
    events, states = [], []
    original = KeyboardInterrupt("original validation cancellation")
    windows = SimpleNamespace(platform="win32", exception=sys.exception)
    real_register = integrity._register_worker

    def register(state, record):
        states.append(state)
        owner = _NativeObserver(record["pid"], record["windows_creation_filetime"])
        retain_probe_observer(Path(state.launcher.args[5]).parent, owner)
        candidate = _failing_close_candidate(
            record["pid"], events, original, close_error
        )
        real_sys, real_process = integrity.sys, integrity._WindowsProcess
        integrity.sys, integrity._WindowsProcess = windows, candidate
        try:
            return real_register(state, record)
        finally:
            integrity.sys, integrity._WindowsProcess = real_sys, real_process

    monkeypatch.setattr(integrity, "_register_worker", register)
    try:
        try:
            integrity.probe_native_grammar(
                library, "baml", provenance=trusted_artifacts(library)["baml"]
            )
        except BaseException as error:  # noqa: BLE001 - identity is the contract
            caught = error
        else:
            pytest.fail("cancellation was converted into a public probe result")
        assert caught is original, f"original cancellation replaced by {caught!r}"
        frames = traceback.extract_tb(caught.__traceback__)
        assert frames[-1].name == "creation", "original traceback not preserved"
        assert events == ["open", "creation", "close"], "one close, no signal"
        assert len(states) == 1
        state = states[0]
        root = Path(state.launcher.args[5]).parent
        assert state.launch_attempted and state.worker is None
        assert state.worker_handle is None and not state.discovery_complete
        assert not state.cleanup_safe and state.launcher.poll() is not None
        assert root.exists() and (root / integrity._READY_NAME).exists()
    finally:
        for state in states:
            if state.launcher is None:
                continue
            if state.launcher.poll() is None:
                state.launcher.kill()
                state.launcher.wait(timeout=10)
            retained = Path(state.launcher.args[5]).parent
            if retained.exists():
                remove_retained_probe_root(retained)


def test_analyzer_inspects_admitted_snapshot_after_original_replacement(
    tmp_path, monkeypatch
):
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    grammar = tmp_path / "baml.so"
    original_bytes = library.read_bytes()
    grammar.write_bytes(original_bytes)
    pins = trusted_artifacts(grammar)
    analyzer = GrammarAnalyzer(tmp_path, trusted_artifacts=pins)
    real_child = integrity._read_child
    entered = []

    def replace(command, cwd, timeout, **kwargs):
        result = real_child(command, cwd, timeout, **kwargs)
        assert result[0] == 0 and json.loads(result[1])["parse_returned"] is True
        entered.append(True)
        grammar.write_bytes(b"replaced original metadata")
        return result

    monkeypatch.setattr(integrity, "_read_child", replace)
    monkeypatch.setattr(
        analyzer,
        "extract_grammar_version",
        lambda path: "0.1.0" if path.read_bytes() == original_bytes else "9.9.9",
    )
    result = analyzer.analyze_grammar_file("baml")
    assert entered == [True]
    assert result is not None and result.version == "0.1.0"
    capabilities = analyzer._capabilities["baml"]
    assert capabilities["file_size"] == len(original_bytes)
    assert capabilities["artifact_sha256"] == pins["baml"]["sha256"]


@pytest.mark.parametrize("error_type", [OSError, KeyboardInterrupt])
def test_native_registered_read_fault_retains_root_and_original_exception(
    tmp_path, monkeypatch, error_type
):
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    original_read, original_exited = integrity._read_child, integrity._worker_exited
    observed, roots, states = [], [], []
    fault = error_type("original registered read fault")

    def exited(state):
        if state.worker is not None and not observed:
            observed.append(state.worker.pid)
            raise fault
        return original_exited(state)

    def read(command, cwd, timeout, **kwargs):
        roots.append(cwd)
        states.append(kwargs["lifecycle"])
        try:
            return original_read(command, cwd, timeout, **kwargs)
        except error_type as error:
            assert error is fault
            raise

    monkeypatch.setattr(integrity, "_worker_exited", exited)
    monkeypatch.setattr(integrity, "_read_child", read)
    try:
        if error_type is KeyboardInterrupt:
            with pytest.raises(KeyboardInterrupt) as raised:
                integrity.probe_native_grammar(
                    library, "baml", provenance=trusted_artifacts(library)["baml"]
                )
            assert raised.value is fault
        else:
            result = integrity.probe_native_grammar(
                library, "baml", provenance=trusted_artifacts(library)["baml"]
            )
            assert result.reason == "child_failed" and result.artifact_sha256 is None
        assert len(observed) == 1 and roots[0].exists() and not states[0].cleanup_safe
        assert states[0].launcher.poll() is not None
    finally:
        for root in roots:
            if root.exists():
                remove_retained_probe_root(root)


@pytest.mark.skipif(
    sys.platform != "win32", reason="Retained public Win32 worker handle status fault"
)
@pytest.mark.parametrize("operation", ["status", "wait"])
def test_native_windows_handle_failure_after_real_ack_rejects(
    tmp_path, monkeypatch, operation
):
    from chunker.grammar import integrity
    from tests.native_policy import skip_policy_reply_under_status_fault

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    real_status, real_exited, real_read = (
        integrity._WindowsProcess.status,
        integrity._WindowsProcess.exited,
        integrity._read_child,
    )
    failures, observations, roots, observed_statuses = [], [], [], []

    def status(handle):
        if operation == "status":
            # Keep the real status for the policy check only; the product never sees it.
            observed_statuses.append(real_status(handle))
            failures.append("status")
            raise OSError("GetExitCodeProcess unavailable")
        return real_status(handle)

    def exited(handle):
        done = real_exited(handle)
        if done and operation == "wait" and not failures:
            failures.append("wait")
            raise OSError("WaitForSingleObject unavailable")
        return done

    def read(*args, **kwargs):
        roots.append(args[1])
        try:
            result = real_read(*args, **kwargs)
            if operation == "status":
                skip_policy_reply_under_status_fault(
                    result,
                    args[0],
                    kwargs["lifecycle"],
                    kwargs["worker_nonce"],
                    observed_statuses,
                    "GetExitCodeProcess unavailable",
                )
            observations.append(json.loads(result[1]))
            return result
        except OSError:
            # The real native worker and handle have run; stdout is drained before status polling.
            assert failures == ["wait"]
            raise

    monkeypatch.setattr(integrity._WindowsProcess, "status", status)
    monkeypatch.setattr(integrity._WindowsProcess, "exited", exited)
    monkeypatch.setattr(integrity, "_read_child", read)
    try:
        result = integrity.probe_native_grammar(
            library,
            "baml",
            provenance=trusted_artifacts(library)["baml"],
            sample=FIXTURE.read_bytes(),
            inspect_artifact=lambda _: pytest.fail(
                "inspection after unavailable status"
            ),
        )
        assert (
            failures
            and result.reason == "child_failed"
            and result.artifact_sha256 is None
        )
        if operation == "status":
            assert observations[0]["parse_returned"] is True
    finally:
        for root in roots:
            if root.exists():
                remove_retained_probe_root(root)


def test_native_child_rechecks_snapshot_digest_before_constructor(
    tmp_path, monkeypatch
):
    from chunker.grammar import integrity

    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    library = _compile_probe_fixture(first, [SOURCE / "parser.c"])
    sentinel = tmp_path / "child-unapproved-constructor"
    code = second / "constructor.c"
    code.write_text(
        """
#include <stdio.h>
static void enter(void) {
    FILE *marker = fopen(SENTINEL, "wb");
    if (marker) { fputs("entered", marker); fclose(marker); }
}
#ifdef _WIN32
#include <windows.h>
__declspec(dllexport) void *tree_sitter_baml(void) { return NULL; }
BOOL WINAPI DllMain(HINSTANCE module, DWORD reason, LPVOID reserved) {
    if (reason == DLL_PROCESS_ATTACH) enter();
    return TRUE;
}
#else
void *tree_sitter_baml(void) { return NULL; }
__attribute__((constructor)) static void start(void) { enter(); }
#endif
""".replace(
            "SENTINEL", json.dumps(str(sentinel))
        ),
        encoding="utf-8",
    )
    replacement = _compile_probe_fixture(second, [code])
    original = integrity._read_child
    entered = []

    def replace(command, cwd, timeout, **kwargs):
        entered.append(True)
        Path(command[5]).write_bytes(replacement.read_bytes())
        return original(command, cwd, timeout, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(integrity, "_read_child", replace)
        result = integrity.probe_native_grammar(
            library, "baml", provenance=trusted_artifacts(library)["baml"]
        )
    assert entered == [True] and result.reason == "load_failed"
    assert result.artifact_sha256 is None and not sentinel.exists()
    control = integrity.probe_native_grammar(
        replacement, "baml", provenance=trusted_artifacts(replacement)["baml"]
    )
    assert control.reason == "load_failed" and sentinel.read_bytes() == b"entered"


@pytest.mark.parametrize("cleanup_error", [OSError, KeyboardInterrupt])
def test_native_inspection_cancellation_survives_owner_cleanup_error(
    tmp_path, monkeypatch, cleanup_error
):
    from chunker.grammar import integrity

    library = _compile_probe_fixture(tmp_path, [SOURCE / "parser.c"])
    snapshots = []
    cancellation = KeyboardInterrupt("original inspection cancellation")

    def inspect(snapshot):
        snapshots.append(snapshot)
        raise cancellation

    def cleanup(_root):
        raise cleanup_error("owner cleanup failed")

    try:
        with monkeypatch.context() as context:
            context.setattr(integrity.shutil, "rmtree", cleanup)
            with pytest.raises(KeyboardInterrupt) as caught:
                integrity.probe_native_grammar(
                    library,
                    "baml",
                    provenance=trusted_artifacts(library)["baml"],
                    inspect_artifact=inspect,
                )
            assert caught.value is cancellation
            assert snapshots[0].exists()
    finally:
        for snapshot in snapshots:
            if snapshot.parent.exists():
                remove_retained_probe_root(snapshot.parent)
