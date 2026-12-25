"""Application-control classification remains fail-closed and request-bound."""

import json
import os
import pickle
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from chunker.grammar import integrity
from chunker.grammar._native_policy import (
    APPLICATION_CONTROL_MESSAGE,
    NativePolicyBlockedError,
    is_application_control_error,
)
from tests.native_policy import (
    skip_policy_error,
    skip_policy_reply,
    skip_policy_reply_under_status_fault,
)


def require_injection_marker(marker, expected, completed):
    output = completed.stdout + completed.stderr
    if (
        not marker.exists()
        and completed.returncode == 0
        and "1 skipped" in output
        and APPLICATION_CONTROL_MESSAGE in output
    ):
        pytest.skip(APPLICATION_CONTROL_MESSAGE)
    assert marker.read_text(encoding="utf-8") == expected, output


def test_injection_marker_handles_only_verified_prerequisite_skip(tmp_path):
    marker = tmp_path / "missing"
    skipped = SimpleNamespace(
        stdout=f"1 skipped: {APPLICATION_CONTROL_MESSAGE}", stderr="", returncode=0
    )
    with pytest.raises(pytest.skip.Exception, match="Blocked by OS"):
        require_injection_marker(marker, "load", skipped)
    skipped.stdout = "1 skipped: unrelated reason"
    try:
        with pytest.raises(FileNotFoundError):
            require_injection_marker(marker, "load", skipped)
    except pytest.skip.Exception:
        pytest.fail("unrelated skip must not become a policy skip")
    skipped.stdout = f"1 failed: {APPLICATION_CONTROL_MESSAGE}"
    skipped.returncode = 1
    with pytest.raises(FileNotFoundError):
        require_injection_marker(marker, "load", skipped)


def test_concurrent_policy_skip_does_not_hide_other_failure():
    from tests.test_trusted_artifacts_contract import (
        _check_concurrent_admission_outcomes,
    )

    policy_skip = pytest.skip.Exception(APPLICATION_CONTROL_MESSAGE)
    failed = integrity.NativeProbeResult(False, "load_failed", None)
    try:
        with pytest.raises(AssertionError, match="completed admissions must succeed"):
            _check_concurrent_admission_outcomes([(failed, None)], [policy_skip])
    except pytest.skip.Exception:
        pytest.fail("policy skip must not hide an admission failure")


@pytest.mark.parametrize(
    "node",
    [
        "tests/test_trusted_artifacts_contract.py::test_verdict_reused_only_for_same_bytes_and_pin",
        "tests/test_trusted_artifacts_contract.py::test_concurrent_copies_of_one_pair_probe_once",
        "tests/test_registry_admission_contract.py::test_pinned_individual_library_loads_only_its_admitted_copy",
        "tests/test_validator_admission_contract.py::test_abi_check_admits_through_probe_without_loading",
        "tests/test_analyzer_admission_contract.py::test_analyzer_forwards_only_one_field_record",
        "tests/test_compiled_grammar_analysis_contract.py::test_native_actual_worker_status_required_after_real_ack[zero]",
        "tests/test_compiled_grammar_analysis_contract.py::test_native_actual_worker_status_required_after_real_ack[abnormal]",
        "tests/test_compiled_grammar_analysis_contract.py::test_native_actual_worker_status_required_after_real_ack[unavailable]",
    ],
)
@pytest.mark.parametrize(("winerror", "expected"), [(4551, "skipped"), (5, "failed")])
def test_admit_suites_distinguish_worker_policy_denials(
    tmp_path, node, winerror, expected
):
    """Force the real worker before the suite's policy fixture wraps its reader."""
    plugin = tmp_path / "policy_injection.py"
    plugin.write_text(
        """
import os
from chunker.grammar import integrity
original = integrity._read_child
def injected(command, cwd, timeout, **kwargs):
    from pathlib import Path
    Path(os.environ['ADMIT_TEST_MARKER']).write_text('worker', encoding='utf-8')
    command = list(command)
    anchor = 'from chunker.grammar.integrity import _native_probe_child; '
    assert anchor in command[3]
    denied = "def denied(*args):\\n error = OSError('injected denial')\\n error.winerror = %d\\n raise error\\n" % int(os.environ['ADMIT_TEST_WINERROR'])
    command[3] = command[3].replace(anchor, anchor + 'import chunker.grammar_management.core as core; exec(%r); core.load_compiled_grammar=denied; ' % denied)
    return original(command, cwd, timeout, **kwargs)
integrity._read_child = injected
""",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(tmp_path), str(root)))
    env["ADMIT_TEST_WINERROR"] = str(winerror)
    env["ADMIT_TEST_MARKER"] = str(tmp_path / "injected")
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "policy_injection", node, "-q", "-rs"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = completed.stdout + completed.stderr
    assert (tmp_path / "injected").read_text(encoding="utf-8") == "worker", output
    assert f"1 {expected}" in output, output
    assert completed.returncode == (0 if expected == "skipped" else 1), output
    if expected == "skipped":
        assert APPLICATION_CONTROL_MESSAGE in output


@pytest.mark.parametrize(("winerror", "expected"), [(4551, "skipped"), (5, "failed")])
@pytest.mark.parametrize("site", ["worker", "load"])
def test_registry_child_distinguishes_worker_policy_denials(
    tmp_path, winerror, expected, site
):
    plugin = tmp_path / "child_injection.py"
    plugin.write_text(
        '''
import os
def pytest_collection_modifyitems(items):
    module = items[0].module
    if os.environ["ADMIT_TEST_SITE"] == "load":
        anchor = "real_load = registry_module.ctypes.CDLL"
        injection = """
def denied_load(*args, **kwargs):
    import os
    from pathlib import Path
    Path(os.environ['ADMIT_TEST_MARKER']).write_text('load', encoding='utf-8')
    error = OSError('injected load denial')
    error.winerror = int(os.environ['ADMIT_TEST_WINERROR'])
    raise error
real_load = denied_load
"""
        assert anchor in module.PARSE_SCRIPT
        module.PARSE_SCRIPT = module.PARSE_SCRIPT.replace(anchor, anchor + injection)
        return
    anchor = "real_probe = integrity.probe_native_grammar"
    injection = """
real_read = integrity._read_child
def injected_read(command, cwd, timeout, **kwargs):
    import os
    from pathlib import Path
    Path(os.environ['ADMIT_TEST_MARKER']).write_text('worker', encoding='utf-8')
    command = list(command)
    anchor = 'from chunker.grammar.integrity import _native_probe_child; '
    assert anchor in command[3]
    denied = "def denied(*args):\\\\n error = OSError('injected denial')\\\\n error.winerror = %d\\\\n raise error\\\\n" % int(os.environ['ADMIT_TEST_WINERROR'])
    command[3] = command[3].replace(anchor, anchor + 'import chunker.grammar_management.core as core; exec(%r); core.load_compiled_grammar=denied; ' % denied)
    return real_read(command, cwd, timeout, **kwargs)
integrity._read_child = injected_read
"""
    assert anchor in module.PARSE_SCRIPT
    module.PARSE_SCRIPT = module.PARSE_SCRIPT.replace(anchor, injection + anchor)
''',
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join((str(tmp_path), str(root)))
    env["ADMIT_TEST_WINERROR"] = str(winerror)
    env["ADMIT_TEST_SITE"] = site
    env["ADMIT_TEST_MARKER"] = str(tmp_path / "injected")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "child_injection",
            "tests/test_registry_admission_contract.py::test_pinned_local_grammar_parses_through_get_parser",
            "-q",
            "-rs",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = completed.stdout + completed.stderr
    require_injection_marker(tmp_path / "injected", site, completed)
    assert f"1 {expected}" in output, output
    assert completed.returncode == (0 if expected == "skipped" else 1), output
    if expected == "skipped":
        assert APPLICATION_CONTROL_MESSAGE in output


@pytest.mark.parametrize(
    ("node", "path_fragment", "fake_package"),
    [
        (
            "tests/test_registry_admission_contract.py::test_pinned_individual_library_loads_only_its_admitted_copy",
            "chunker-admitted-",
            False,
        ),
        (
            "tests/test_registry_admission_contract.py::test_record_verified_package_grammar_loads_without_pin",
            "admitfixture",
            False,
        ),
        (
            "tests/test_validator_admission_contract.py::test_click_group_option_and_config_fallback",
            "chunker-admitted-",
            False,
        ),
        (
            "tests/test_validator_admission_contract.py::test_parse_samples_without_path_stays_off_the_parse_path",
            "chunker-admitted-",
            False,
        ),
        (
            "tests/test_validator_admission_contract.py::test_parse_samples_without_path_keeps_package_supplied_grammars",
            "python",
            True,
        ),
    ],
)
@pytest.mark.parametrize(("winerror", "expected"), [(4551, "skipped"), (5, "failed")])
def test_direct_load_distinguishes_policy_denials(
    tmp_path, node, path_fragment, fake_package, winerror, expected
):
    plugin = tmp_path / "load_injection.py"
    plugin.write_text(
        """
import ctypes, os, sys
import pytest
@pytest.fixture(autouse=True)
def package_fixture(tmp_path, monkeypatch):
    if os.environ['ADMIT_TEST_FAKE_PACKAGE'] == '1':
        from tests.test_registry_admission_contract import _fake_distribution
        from chunker._internal import package_supplier
        suffix = {'win32': '.dll', 'darwin': '.dylib'}.get(sys.platform, '.so')
        _fake_distribution(tmp_path / 'distribution', monkeypatch, {'python' + suffix: b'RECORD verified fixture'})
        yield
        package_supplier._package_grammar_records.cache_clear()
    else:
        yield
real = ctypes.CDLL
def load(name, *args, **kwargs):
    if os.environ["ADMIT_TEST_PATH"] in str(name):
        from pathlib import Path
        Path(os.environ["ADMIT_TEST_MARKER"]).write_text("load", encoding="utf-8")
        error = OSError("injected load denial")
        error.winerror = int(os.environ["ADMIT_TEST_WINERROR"])
        raise error
    return real(name, *args, **kwargs)
ctypes.CDLL = load
""",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        PYTHONPATH=os.pathsep.join((str(tmp_path), str(root))),
        ADMIT_TEST_WINERROR=str(winerror),
        ADMIT_TEST_PATH=path_fragment,
        ADMIT_TEST_MARKER=str(tmp_path / "injected"),
        ADMIT_TEST_FAKE_PACKAGE="1" if fake_package else "0",
    )
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "load_injection", node, "-q", "-rs"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = completed.stdout + completed.stderr
    require_injection_marker(tmp_path / "injected", "load", completed)
    assert f"1 {expected}" in output, output
    assert completed.returncode == (0 if expected == "skipped" else 1), output
    if expected == "skipped":
        assert APPLICATION_CONTROL_MESSAGE in output


@pytest.mark.parametrize(
    "fault", ["load_failed", "malformed", "nonce", "timeout", "overflow", "duplicate"]
)
def test_unavailable_status_does_not_mask_other_worker_faults(tmp_path, fault):
    plugin = tmp_path / "reply_fault.py"
    plugin.write_text(
        """
import json, os
from pathlib import Path
from chunker.grammar import integrity
original = integrity._read_child
def injected(command, cwd, timeout, **kwargs):
    command = list(command)
    anchor = 'from chunker.grammar.integrity import _native_probe_child; '
    assert anchor in command[3]
    code = 5 if os.environ["ADMIT_TEST_FAULT"] == "load_failed" else 4551
    denied = "def denied(*args):\\n error = OSError('injected denial')\\n error.winerror = %d\\n raise error\\n" % code
    command[3] = command[3].replace(anchor, anchor + 'import chunker.grammar_management.core as core; exec(%r); core.load_compiled_grammar=denied; ' % denied)
    reply = original(command, cwd, timeout, **kwargs)
    fault = os.environ["ADMIT_TEST_FAULT"]
    Path(os.environ["ADMIT_TEST_MARKER"]).write_text(fault, encoding="utf-8")
    rc, stdout, stderr, timed_out, overflow = reply
    if fault == "malformed":
        stdout = b"not JSON"
    elif fault == "nonce":
        record = json.loads(stdout)
        record["nonce"] = "wrong"
        stdout = json.dumps(record).encode()
    elif fault == "duplicate":
        stdout = stdout.rstrip()[:-1] + b',"failure":"policy_blocked"}'
    elif fault == "timeout":
        timed_out = True
    elif fault == "overflow":
        overflow = True
    return rc, stdout, stderr, timed_out, overflow
integrity._read_child = injected
""",
        encoding="utf-8",
    )
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        PYTHONPATH=os.pathsep.join((str(tmp_path), str(root))),
        ADMIT_TEST_FAULT=fault,
        ADMIT_TEST_MARKER=str(tmp_path / "injected"),
    )
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "reply_fault",
            "tests/test_compiled_grammar_analysis_contract.py::test_native_actual_worker_status_required_after_real_ack[unavailable]",
            "-q",
        ],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = completed.stdout + completed.stderr
    assert (tmp_path / "injected").read_text(encoding="utf-8") == fault, output
    assert completed.returncode == 1 and "1 failed" in output, output
    assert "skipped" not in output


def policy_error(code=4551):
    error = OSError("deliberate OS policy denial")
    error.winerror = code
    return error


@pytest.mark.parametrize(
    ("code", "blocked"),
    [(4551, True), (1260, True), (5, False), (577, False), (13, False)],
)
def test_policy_classification_requires_explicit_os_code(code, blocked):
    assert is_application_control_error(policy_error(code)) is blocked
    assert not is_application_control_error(PermissionError(13, "WinError 4551"))
    assert not is_application_control_error(RuntimeError("Application Control policy"))


def test_direct_loader_policy_error_is_actionable_and_keeps_os_evidence(monkeypatch):
    from chunker.grammar_management import core

    original = policy_error()

    def denied(*args):
        raise original

    monkeypatch.setattr(core.ctypes, "CDLL", denied)
    with pytest.raises(NativePolicyBlockedError) as caught:
        core.load_compiled_grammar(Path("blocked.dll"), "baml")
    assert caught.value.__cause__ is original
    assert caught.value.winerror == 4551
    restored = pickle.loads(pickle.dumps(caught.value))
    assert isinstance(restored, NativePolicyBlockedError)
    assert restored.winerror == 4551
    assert APPLICATION_CONTROL_MESSAGE in str(restored)
    assert APPLICATION_CONTROL_MESSAGE in str(caught.value)
    assert "unsigned" in str(caught.value).lower()
    assert "administrator" in str(caught.value)


@pytest.mark.parametrize(
    ("code", "reason"),
    [(4551, "policy_blocked"), (1260, "policy_blocked"), (5, "load_failed")],
)
def test_real_child_worker_emits_distinct_policy_failure(
    tmp_path, monkeypatch, capsys, code, reason
):
    from chunker.grammar_management import core

    snapshot = tmp_path / "fixture.dll"
    snapshot.write_bytes(b"approved fixture bytes")
    digest = sha256(snapshot.read_bytes()).hexdigest()
    monkeypatch.setattr(integrity, "_worker_ready", lambda *args: None)

    def denied(*args):
        raise policy_error(code)

    monkeypatch.setattr(core, "load_compiled_grammar", denied)
    assert (
        integrity._native_probe_child(str(snapshot), "baml", digest, "", "request") == 1
    )
    record = json.loads(capsys.readouterr().out)
    assert record == {
        "schema": "native_probe.v1",
        "nonce": "request",
        "language": "baml",
        "sha256": digest,
        "failure": reason,
    }
    assert "loader_returned" not in record and "parse_returned" not in record


@pytest.mark.parametrize(
    ("fault", "reason"),
    [
        (None, "policy_blocked"),
        ("nonce", "child_failed"),
        ("digest", "child_failed"),
        ("worker_status", "child_failed"),
        ("forced", "child_failed"),
        ("unsafe", "child_failed"),
        ("empty", "child_failed"),
    ],
)
def test_parent_policy_failure_never_admits_or_inspects(
    tmp_path, monkeypatch, fault, reason
):
    artifact = tmp_path / "fixture.dll"
    artifact.write_bytes(b"approved fixture bytes")
    digest = sha256(artifact.read_bytes()).hexdigest()
    inspected = []

    def child(command, cwd, timeout, *, worker_nonce, lifecycle):
        lifecycle.worker_status = 7 if fault == "worker_status" else 1
        lifecycle.cleanup_safe = fault != "unsafe"
        lifecycle.forced = fault == "forced"
        record = {
            "schema": "native_probe.v1",
            "nonce": worker_nonce,
            "language": "baml",
            "sha256": digest,
            "failure": "policy_blocked",
        }
        if fault == "nonce":
            record["nonce"] = "wrong"
        if fault == "digest":
            record["sha256"] = "0" * 64
        return (
            1,
            b"" if fault == "empty" else json.dumps(record).encode(),
            b"",
            False,
            False,
        )

    monkeypatch.setattr(integrity, "_read_child", child)
    result = integrity.probe_native_grammar(
        artifact,
        "baml",
        provenance={"sha256": digest},
        inspect_artifact=inspected.append,
    )
    assert (
        not result.supported
        and result.reason == reason
        and result.artifact_sha256 is None
    )
    assert inspected == []
    assert result.message == (
        APPLICATION_CONTROL_MESSAGE if reason == "policy_blocked" else None
    )


def test_parent_launch_policy_error_has_distinct_result(tmp_path, monkeypatch):
    artifact = tmp_path / "fixture.dll"
    artifact.write_bytes(b"approved fixture bytes")

    def denied(*args, **kwargs):
        raise policy_error()

    monkeypatch.setattr(integrity.subprocess, "Popen", denied)
    roots = []
    original = integrity.tempfile.mkdtemp

    def root(*args, **kwargs):
        value = original(*args, **kwargs)
        roots.append(Path(value))
        return value

    monkeypatch.setattr(integrity.tempfile, "mkdtemp", root)
    result = integrity.probe_native_grammar(
        artifact,
        "baml",
        provenance={"sha256": sha256(artifact.read_bytes()).hexdigest()},
    )
    assert result == integrity.NativeProbeResult(False, "policy_blocked", None)
    assert result.message == APPLICATION_CONTROL_MESSAGE
    assert roots[
        0
    ].exists(), "policy classification must not erase uncertain launch state"
    # This injected Popen never created a process; fixture cleanup owns this root.
    integrity.shutil.rmtree(roots[0])


def test_policy_guidance_reaches_manager_and_analyzer(tmp_path, monkeypatch):
    from chunker._internal import grammar_management as managers
    from chunker.languages.compatibility import grammar_analyzer as analyzers

    blocked = integrity.NativeProbeResult(False, "policy_blocked", None)
    monkeypatch.setattr(
        managers, "probe_native_grammar", lambda *args, **kwargs: blocked
    )
    monkeypatch.setattr(
        analyzers, "probe_native_grammar", lambda *args, **kwargs: blocked
    )
    (tmp_path / "baml.so").write_bytes(b"fixture")
    # ADMIT (treesitter-chunker#362): an unpinned local grammar is untrusted
    # before any probe, so pin the fixture's bytes to reach the probe's verdict.
    pins = {"baml": {"sha256": sha256(b"fixture").hexdigest()}}
    manager = managers.SmartGrammarManager(
        tmp_path, tmp_path / "sources", trusted_artifacts=pins
    )
    health = manager.diagnose_grammar_issues("baml")
    assert (
        health.status == "incompatible" and health.validation_reason == "policy_blocked"
    )
    assert APPLICATION_CONTROL_MESSAGE in health.issues
    assert not any("Recompile" in item for item in health.recommendations)
    analyzer = analyzers.GrammarAnalyzer(tmp_path, trusted_artifacts=pins)
    report = analyzer.generate_grammar_report("baml")
    assert APPLICATION_CONTROL_MESSAGE in report
    capabilities = analyzer.get_grammar_capabilities("baml")
    assert not capabilities["supported"] and capabilities["artifact_sha256"] is None
    assert capabilities["validation_message"] == APPLICATION_CONTROL_MESSAGE
    exported = tmp_path / "analysis.json"
    analyzer.export_analysis_data(exported)
    record = json.loads(exported.read_text())
    assert record["grammars"] == {}
    assert (
        record["validation_failures"]["baml"]["capabilities"]["validation_message"]
        == APPLICATION_CONTROL_MESSAGE
    )


def assert_not_policy_skip(label, predicate, *args):
    """A rejected case must stay a test failure; an over-accepting predicate fails."""
    try:
        predicate(*args)
    except pytest.skip.Exception as skipped:
        pytest.fail(f"{label} must stay a test failure, not a policy skip: {skipped}")


def valid_policy_reply():
    state = SimpleNamespace(
        worker_status=1,
        cleanup_safe=True,
        discovery_complete=True,
        error="",
        forced=False,
        start_completed=True,
    )
    command = ["python", "snapshot", "baml", "digest", "", "nonce"]
    record = {
        "schema": "native_probe.v1",
        "nonce": "nonce",
        "language": "baml",
        "sha256": "digest",
        "failure": "policy_blocked",
    }
    return state, command, record


def test_test_skip_accepts_only_positive_policy_evidence():
    state, command, record = valid_policy_reply()
    reply = (1, json.dumps(record).encode(), b"", False, False)
    with pytest.raises(
        pytest.skip.Exception, match="Blocked by OS application-control policy"
    ):
        skip_policy_reply(reply, command, state, "nonce")
    with pytest.raises(pytest.skip.Exception, match="4551"):
        skip_policy_error(policy_error())
    for label, error in (
        ("access denied", PermissionError(13, "access denied")),
        ("generic OSError", OSError("generic loader failure")),
        ("winerror 5", policy_error(5)),
        ("winerror 32", policy_error(32)),
        ("bool winerror", policy_error(True)),
    ):
        assert_not_policy_skip(label, skip_policy_error, error)


@pytest.mark.parametrize(
    "fault",
    [
        "empty",
        "nonce",
        "duplicate",
        "malformed",
        "generic",
        "timeout",
        "status",
        "unsafe",
        "forced",
    ],
)
def test_test_skip_preserves_protocol_failures(fault):
    state, command, record = valid_policy_reply()
    if fault == "nonce":
        record["nonce"] = "wrong"
    if fault == "generic":
        record["failure"] = "load_failed"
    if fault == "status":
        state.worker_status = 7
    if fault == "unsafe":
        state.cleanup_safe = False
    if fault == "forced":
        state.forced = True
    stdout = json.dumps(record).encode()
    if fault == "empty":
        stdout = b""
    if fault == "malformed":
        stdout = b"not JSON"
    if fault == "duplicate":
        stdout = stdout[:-1] + b',"failure":"policy_blocked"}'
    assert_not_policy_skip(
        fault,
        skip_policy_reply,
        (1, stdout, b"", fault == "timeout", False),
        command,
        state,
        "nonce",
    )


INJECTED = "GetExitCodeProcess unavailable"


def status_fault_policy_reply():
    state, command, record = valid_policy_reply()
    state.worker_status, state.error = None, INJECTED
    return state, command, (1, json.dumps(record).encode(), b"", False, False)


def test_status_fault_skip_accepts_only_observed_policy_failure():
    state, command, reply = status_fault_policy_reply()
    with pytest.raises(
        pytest.skip.Exception, match="Blocked by OS application-control policy"
    ):
        skip_policy_reply_under_status_fault(
            reply, command, state, "nonce", [1, 1], INJECTED
        )


@pytest.mark.parametrize(
    "fault",
    [
        "no_observation",
        "observed_zero",
        "observed_mixed",
        "other_error",
        "product_status",
        "unsafe",
        "forced",
        "timeout",
        "generic",
        "overflow",
        "malformed",
        "nonce",
        "normal",
        "duplicate",
    ],
)
def test_status_fault_skip_preserves_protocol_failures(fault):
    state, command, reply = status_fault_policy_reply()
    observed = {"no_observation": [], "observed_zero": [0], "observed_mixed": [1, 0]}
    if fault == "other_error":
        state.error = "WaitForSingleObject unavailable"
    if fault == "product_status":
        state.worker_status = 1
    if fault == "unsafe":
        state.cleanup_safe = False
    if fault == "forced":
        state.forced = True
    if fault == "timeout":
        reply = reply[:3] + (True, False)
    if fault == "generic":
        record = json.loads(reply[1])
        record["failure"] = "load_failed"
        reply = (1, json.dumps(record).encode(), b"", False, False)
    if fault == "overflow":
        reply = reply[:3] + (False, True)
    if fault == "malformed":
        reply = (1, b"not JSON", b"", False, False)
    if fault == "nonce":
        record = json.loads(reply[1])
        record["nonce"] = "wrong"
        reply = (1, json.dumps(record).encode(), b"", False, False)
    if fault == "normal":
        reply = (0, b'{"loader_returned": true}', b"", False, False)
    if fault == "duplicate":
        reply = (1, reply[1][:-1] + b',"failure":"policy_blocked"}', b"", False, False)
    assert_not_policy_skip(
        fault,
        skip_policy_reply_under_status_fault,
        reply,
        command,
        state,
        "nonce",
        observed.get(fault, [1]),
        INJECTED,
    )


def test_isolated_worker_policy_failure_uses_real_protocol(tmp_path, monkeypatch):
    artifact = tmp_path / "fixture.dll"
    artifact.write_bytes(b"approved fixture bytes")
    digest = sha256(artifact.read_bytes()).hexdigest()
    original = integrity._read_child
    observations = []
    denied = (
        "def denied(*args):\n"
        "    error = OSError('deliberate test policy denial')\n"
        "    error.winerror = 4551\n"
        "    raise error\n"
    )

    def read(command, cwd, timeout, **kwargs):
        command = list(command)
        command[3] = command[3].replace(
            "raise SystemExit(_native_probe_child(*sys.argv[2:]))",
            "import chunker.grammar_management.core as core; "
            f"exec({denied!r}); core.load_compiled_grammar=denied; "
            "raise SystemExit(_native_probe_child(*sys.argv[2:]))",
        )
        reply = original(command, cwd, timeout, **kwargs)
        observations.append((reply, kwargs["lifecycle"], cwd))
        return reply

    monkeypatch.setattr(integrity, "_read_child", read)
    inspected = []
    result = integrity.probe_native_grammar(
        artifact,
        "baml",
        provenance={"sha256": digest},
        inspect_artifact=inspected.append,
    )
    assert result == integrity.NativeProbeResult(False, "policy_blocked", None)
    assert result.message == APPLICATION_CONTROL_MESSAGE
    assert inspected == []
    reply, state, root = observations[0]
    assert reply[0] == state.worker_status == 1
    assert not reply[3] and not reply[4] and reply[2] == b""
    assert state.start_completed and state.cleanup_safe and not state.forced
    assert not root.exists()


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "generic_exit",
        "generic_code",
        "float_code",
        "duplicate",
        "text_only",
        "malformed",
    ],
)
def test_isolated_positive_control_requires_typed_policy_record(fault):
    from tests.native_policy import skip_policy_subprocess

    stdout = b'{"schema":"native_test.policy.v1","winerror":4551}'
    status = 77
    if fault == "generic_exit":
        status = 1
    if fault == "generic_code":
        stdout = b'{"schema":"native_test.policy.v1","winerror":5}'
    # Mutation accept_non_int_winerror (drop the exact-int guard) fails this case.
    if fault == "float_code":
        stdout = b'{"schema":"native_test.policy.v1","winerror":4551.0}'
    if fault == "duplicate":
        stdout = stdout[:-1] + b',"winerror":4551}'
    if fault == "text_only":
        stdout = b"WinError 4551: blocked by Application Control"
    if fault == "malformed":
        stdout = b"["
    result = SimpleNamespace(returncode=status, stdout=stdout)
    if fault is None:
        with pytest.raises(pytest.skip.Exception, match="WinError 4551"):
            skip_policy_subprocess(result)
    else:
        assert_not_policy_skip(fault, skip_policy_subprocess, result)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows indirect fault launcher")
def test_fault_launcher_preserves_positive_policy_failure(tmp_path, monkeypatch):
    from tests import test_compiled_grammar_analysis_contract as compiled

    artifact = tmp_path / "fixture.dll"
    artifact.write_bytes(b"approved fixture bytes")
    monkeypatch.setattr(compiled, "_compile_probe_fixture", lambda *args: artifact)
    real_read = integrity._read_child
    denied = (
        "def denied(*args):\n"
        "    error = OSError('deliberate test policy denial')\n"
        "    error.winerror = 4551\n"
        "    raise error\n"
    )

    def inject(command, cwd, timeout, **kwargs):
        command = list(command)
        index = command.index("-c") + 1
        command[index] = command[index].replace(
            "import os; result=",
            "import chunker.grammar_management.core as core; "
            f"exec({denied!r}); core.load_compiled_grammar=denied; import os; result=",
        )
        reply = real_read(command, cwd, timeout, **kwargs)
        skip_policy_reply(reply, command, kwargs["lifecycle"], kwargs["worker_nonce"])
        return reply

    monkeypatch.setattr(integrity, "_read_child", inject)
    with pytest.raises(
        pytest.skip.Exception, match="Blocked by OS application-control policy"
    ):
        compiled.test_native_valid_ack_abnormal_worker_launcher_zero(
            tmp_path, monkeypatch
        )


def test_staged_publication_policy_result_preserves_old_bytes_and_guidance(
    tmp_path, monkeypatch
):
    from chunker._internal import user_grammar_tools as tools_module

    build = tmp_path / "build"
    build.mkdir()
    destination = build / "baml.so"
    destination.write_bytes(b"old approved bytes")
    source = tmp_path / "new.dll"
    source.write_bytes(b"new approved fixture bytes")
    blocked = integrity.NativeProbeResult(False, "policy_blocked", None)
    monkeypatch.setattr(
        tools_module, "probe_native_grammar", lambda *args, **kwargs: blocked
    )
    pin = {"sha256": sha256(source.read_bytes()).hexdigest()}
    result = tools_module.publish_native_grammar(
        source, destination, "baml", provenance=pin
    )
    assert result == blocked and result.artifact_sha256 is None
    assert destination.read_bytes() == b"old approved bytes"
    assert list(build.iterdir()) == [destination]
    tools = tools_module.UserGrammarTools(
        build, tmp_path / "grammars", trusted_artifacts={"baml": pin}
    )
    outcome = {"errors": [], "status": "pending"}
    assert not tools._publish_library("baml", source, outcome)
    assert outcome["status"] == "error"
    assert APPLICATION_CONTROL_MESSAGE in outcome["errors"][0]
    assert destination.read_bytes() == b"old approved bytes"


@pytest.mark.parametrize("reason", ["policy_blocked", "child_failed", "load_failed"])
def test_trusted_driver_policy_result_is_narrow(reason):
    from tests.native_policy import skip_policy_subprocess

    result = SimpleNamespace(
        returncode=77,
        stdout=json.dumps({"schema": "native_test.policy_result.v1", "reason": reason}),
    )
    if reason == "policy_blocked":
        with pytest.raises(
            pytest.skip.Exception, match="Blocked by OS application-control policy"
        ):
            skip_policy_subprocess(result)
    else:
        assert_not_policy_skip(reason, skip_policy_subprocess, result)


@pytest.mark.parametrize(
    ("returncode", "stdout", "policy"),
    [
        (
            77,
            '{"schema":"native_test.policy_result.v1","reason":"policy_blocked"}',
            True,
        ),
        (
            1,
            '{"schema":"native_test.policy_result.v1","reason":"policy_blocked"}',
            False,
        ),
        (77, "WinError 4551", False),
        (
            77,
            '{"schema":"native_test.policy_result.v1","reason":"child_failed"}',
            False,
        ),
    ],
)
def test_marker_wait_classifies_only_trusted_policy_result(
    tmp_path, returncode, stdout, policy
):
    from tests.test_compiled_grammar_analysis_contract import _wait_for_file

    class Exited:
        def poll(self):
            return returncode

        def communicate(self, timeout):
            return stdout, ""

    process = Exited()
    process.returncode = returncode
    with pytest.raises(pytest.skip.Exception if policy else AssertionError):
        _wait_for_file(tmp_path / "unpublished", process)


@pytest.mark.parametrize("suffix", ["actual", ".dll"])
@pytest.mark.parametrize("code", [4551, 1260, 5, "missing", None, True, 4551.0])
def test_sentinel_child_classifies_real_load_errors(tmp_path, code, suffix):
    from tests.test_native_grammar_library_contract import (
        ACTUAL_SUFFIX,
        ROOT,
        SENTINEL_CONTROL_SCRIPT,
        _check_sentinel_control,
    )

    marker = tmp_path / "injected"
    injection = (
        "from pathlib import Path\n"
        f"Path({str(marker)!r}).write_text('reached')\n"
        "def denied(*args):\n"
        "    error = OSError('injected')\n"
        + (f"    error.winerror = {code!r}\n" if code != "missing" else "")
        + "    raise error\n"
        "ctypes.CDLL = denied\n"
    )
    anchor = "try:\n    ctypes.CDLL(sys.argv[2])"
    assert SENTINEL_CONTROL_SCRIPT.count(anchor) == 1
    script = SENTINEL_CONTROL_SCRIPT.replace(anchor, injection + anchor)
    control = subprocess.run(
        [
            sys.executable,
            "-I",
            "-c",
            script,
            str(ROOT),
            str(tmp_path / f"helper{ACTUAL_SUFFIX if suffix == 'actual' else suffix}"),
        ],
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert marker.read_text() == "reached"
    sentinel = tmp_path / "sentinel"
    if type(code) is int and code in (4551, 1260):
        with pytest.raises(pytest.skip.Exception, match="Blocked by OS"):
            _check_sentinel_control(control, sentinel)
    else:
        assert control.returncode == 1
        assert b"OSError" in control.stderr
        assert control.stdout == b""
        with pytest.raises(AssertionError):
            _check_sentinel_control(control, sentinel)


@pytest.mark.parametrize("suffix", ["actual", ".dll"])
@pytest.mark.parametrize(
    ("status", "output", "exists"),
    [
        (None, b"", True),
        (False, b"", True),
        (3, b"", True),
        (
            77,
            b'{"schema":"native_test.policy_result.v1","reason":"policy_blocked"}',
            False,
        ),
        (77, b'{"schema":"native_test.policy.v1","winerror":4551}', True),
        (
            77,
            b'{"schema":"native_test.policy.v1","winerror":4551,"winerror":4551}',
            False,
        ),
        (77, b"WinError 4551", False),
        (77, b"{", False),
        (77, b'{"schema":"native_test.policy.v1","winerror":4551,"extra":1}', False),
        (77, b'{"schema":"native_test.policy.v1","winerror":4551.0}', False),
        (77, b'{"schema":"native_test.policy.v1","winerror":5}', False),
        (0, b"", False),
    ],
)
def test_sentinel_control_rejects_invalid_outcomes(
    tmp_path, status, output, exists, suffix
):
    from tests.test_native_grammar_library_contract import _check_sentinel_control

    sentinel = tmp_path / ("sentinel-" + suffix)
    if exists:
        sentinel.write_bytes(b"entered")
    result = SimpleNamespace(returncode=status, stdout=output, stderr=b"")
    try:
        with pytest.raises((AssertionError, FileNotFoundError)):
            _check_sentinel_control(result, sentinel)
    except pytest.skip.Exception:
        pytest.fail("invalid sentinel outcome must not skip")


@pytest.mark.parametrize("suffix", ["actual", ".dll"])
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (4551, "skipped"),
        (5, "failed"),
        ("exit", "failed"),
        ("timeout", "failed"),
        ("noop", "failed"),
    ],
)
def test_sentinel_test_propagates_child_policy(tmp_path, suffix, code, expected):
    plugin = tmp_path / "sentinel_injection.py"
    plugin.write_text(
        """
import os
import subprocess
original = subprocess.run
def wrapped(command, *args, **kwargs):
    if isinstance(command, list) and len(command) > 3 and command[1:3] == ["-I", "-c"] and "ctypes.CDLL(sys.argv[2])" in command[3]:
        command = list(command)
        anchor = "try:\\n    ctypes.CDLL(sys.argv[2])"
        assert command[3].count(anchor) == 1
        mode = os.environ["SENTINEL_INJECTION_CODE"]
        prefix = "from pathlib import Path\\nPath(%r).write_text('reached')\\n" % os.environ["SENTINEL_INJECTION_MARKER"]
        if mode == "exit":
            injection = prefix + "import os\\ndef denied(*args):\\n Path(os.environ['CHUNKER_TEST_NATIVE_SENTINEL']).write_bytes(b'entered')\\n os._exit(3)\\nctypes.CDLL=denied\\n"
        elif mode == "timeout":
            injection = prefix + "import time\\ndef denied(*args):\\n time.sleep(20)\\nctypes.CDLL=denied\\n"
            kwargs["timeout"] = 5
        elif mode == "noop":
            injection = prefix + "def denied(*args):\\n return None\\nctypes.CDLL=denied\\n"
        else:
            injection = prefix + "def denied(*args):\\n error=OSError('injected')\\n error.winerror=%d\\n raise error\\nctypes.CDLL=denied\\n" % int(mode)
        command[3] = command[3].replace(anchor, injection + anchor)
        result = original(command, *args, **kwargs)
        if mode == "exit":
            from pathlib import Path
            assert result.returncode == 3
            assert Path(kwargs["env"]["CHUNKER_TEST_NATIVE_SENTINEL"]).read_bytes() == b"entered"
        return result
    return original(command, *args, **kwargs)
subprocess.run = wrapped
""",
        encoding="utf-8",
    )
    marker = tmp_path / "injected"
    root = Path(__file__).resolve().parents[1]
    env = os.environ.copy()
    env.update(
        PYTHONPATH=str(tmp_path) + os.pathsep + str(root),
        SENTINEL_INJECTION_MARKER=str(marker),
        SENTINEL_INJECTION_CODE=str(code),
    )
    node = f"tests/test_native_grammar_library_contract.py::test_selection_paths_never_load_unapproved_library_in_parent[{suffix}]"
    completed = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "sentinel_injection", node, "-q", "-rs"],
        cwd=root,
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    output = completed.stdout + completed.stderr
    require_injection_marker(marker, "reached", completed)
    assert f"1 {expected}" in output, output
    if expected == "skipped":
        assert APPLICATION_CONTROL_MESSAGE in output
    if code == "timeout":
        assert "TimeoutExpired" in output
    assert completed.returncode == (0 if expected == "skipped" else 1), output


def test_sentinel_control_rejects_wrong_marker_bytes(tmp_path):
    from tests.test_native_grammar_library_contract import _check_sentinel_control

    marker = tmp_path / "sentinel"
    marker.write_bytes(b"wrong")
    with pytest.raises(AssertionError):
        _check_sentinel_control(
            SimpleNamespace(returncode=0, stdout=b"", stderr=b""), marker
        )
