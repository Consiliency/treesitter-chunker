"""Exercise both suite runners against a tiny real pytest target."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from coverage import CoverageData

from scripts import run_full_suite, run_platform_core


@pytest.mark.parametrize(
    ("runner", "failure", "write_json"),
    [
        (run_full_suite, False, True),
        (run_platform_core, True, True),
        (run_full_suite, False, False),
    ],
    ids=["full-suite", "platform-core-failure", "log-only"],
)
def test_runner_reports_skips(monkeypatch, tmp_path, runner, failure, write_json):
    report = tmp_path / "skips.json"
    if write_json:
        monkeypatch.setenv("CHUNKER_PYTEST_SKIP_REPORT", str(report))
    else:
        monkeypatch.delenv("CHUNKER_PYTEST_SKIP_REPORT", raising=False)
    monkeypatch.setenv("PYTEST_DISABLE_PLUGIN_AUTOLOAD", "1")
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    config = tmp_path / "pytest.ini"
    config.write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_collection.py").write_text(
        "import pytest\npytest.skip('collection reason', allow_module_level=True)\n",
        encoding="utf-8",
    )
    target = tmp_path / "test_sample.py"
    target.write_text(
        """import pytest

def test_pass():
    pass

@pytest.mark.skipif(True, reason="hardware: café")
def test_hardware():
    pass

@pytest.fixture
def unavailable():
    pytest.skip("setup reason")

def test_setup(unavailable):
    pass

def test_runtime():
    pytest.skip("runtime reason")

@pytest.mark.parametrize(
    "value",
    [pytest.param(False, marks=pytest.mark.xfail(reason="xfail reason", strict=True))],
)
def test_expected_failure(value):
    assert value
"""
        + ("\ndef test_failure():\n    assert False\n" if failure else ""),
        encoding="utf-8",
    )

    if runner is run_platform_core:
        monkeypatch.setattr("sys.argv", ["runner", "--platform", "macos"])
        original_targets = run_platform_core.tests_for_platform("macos")
    else:
        original_targets = ["tests", "spec_tests"]

    result = None

    def run_tiny_suite(cmd, *, check):
        nonlocal result
        assert cmd[-len(original_targets) :] == original_targets
        result = subprocess.run(
            [
                *cmd[: -len(original_targets)],
                "--color=no",
                "-c",
                str(config),
                str(tmp_path),
            ],
            check=check,
            capture_output=True,
            encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            timeout=30,
        )

        return result

    monkeypatch.setattr(runner, "subprocess", SimpleNamespace(run=run_tiny_suite))
    assert runner.main() == int(failure), result
    assert result is not None
    assert "runtime reason" in result.stdout
    summary = "1 passed, 4 skipped, 1 xfailed"
    if failure:
        summary = f"1 failed, {summary}"
        assert re.search(
            r"^FAILED .*test_sample\.py::test_failure\b",
            result.stdout,
            re.MULTILINE,
        ), result.stdout
    assert re.fullmatch(rf"{summary} in \d+\.\d+s", result.stdout.splitlines()[-1])

    if write_json:
        assert json.loads(report.read_text(encoding="utf-8")) == [
            {"nodeid": "test_collection.py", "reason": "collection reason"},
            {"nodeid": "test_sample.py::test_hardware", "reason": "hardware: café"},
            {"nodeid": "test_sample.py::test_runtime", "reason": "runtime reason"},
            {"nodeid": "test_sample.py::test_setup", "reason": "setup reason"},
        ]
    else:
        assert not report.exists()


def stub_platform_child(monkeypatch, platform):
    monkeypatch.setattr(sys, "argv", ["runner", "--platform", platform])
    monkeypatch.setattr(
        run_platform_core, "tests_for_platform", lambda _: ["sample.py"]
    )
    child = Mock(return_value=SimpleNamespace(returncode=23))
    monkeypatch.setattr(run_platform_core, "subprocess", SimpleNamespace(run=child))
    return child


@pytest.mark.parametrize("platform", ["linux", "macos", "windows"])
def test_platform_core_duration_argv_and_exit(monkeypatch, capsys, platform):
    child = stub_platform_child(monkeypatch, platform)
    argv = [
        sys.executable,
        "-m",
        "pytest",
        "-xq",
        "-rfEs",
        "-p",
        "scripts.pytest_skip_report",
        "sample.py",
    ]
    if platform == "linux":
        argv.extend(
            [
                "--cov=chunker",
                "--cov-report=xml",
                "--durations=0",
                "--durations-min=1.0",
            ]
        )

    assert run_platform_core.main() == 23
    child.assert_called_once_with(argv, check=False)
    output = capsys.readouterr().out
    if platform == "linux":
        assert re.search(
            r"^platform-core CPU model=.+ usable_logical=(\d+|unknown)$", output, re.M
        )
    else:
        assert "platform-core CPU" not in output


def test_linux_cpu_summary_reports_available_fields(monkeypatch, tmp_path, capsys):
    cpuinfo = tmp_path / "cpuinfo"
    records = "model name\t: First CPU\n\nmodel name\t: Second CPU\n"
    cpuinfo.write_text(records, encoding="utf-8")
    summary = run_platform_core.linux_cpu_summary
    for count in (2, 1):
        monkeypatch.setattr(os, "process_cpu_count", lambda n=count: n)
        assert (
            summary(cpuinfo)
            == f"platform-core CPU model=First CPU usable_logical={count}"
        )

    monkeypatch.setattr(os, "process_cpu_count", lambda: None)
    assert (
        summary(cpuinfo) == "platform-core CPU model=First CPU usable_logical=unknown"
    )
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2)
    cpuinfo.write_text("processor: 0\n", encoding="utf-8")
    assert summary(cpuinfo) == "platform-core CPU model=unknown usable_logical=2"

    child = stub_platform_child(monkeypatch, "linux")
    monkeypatch.setattr(
        run_platform_core, "linux_cpu_summary", lambda: summary(cpuinfo)
    )
    cpuinfo.unlink()
    assert run_platform_core.main() == 23
    child.assert_called_once()
    assert (
        "platform-core CPU model=unknown usable_logical=2"
        in capsys.readouterr().out.splitlines()
    )

    def denied_count():
        raise PermissionError

    child.reset_mock()
    cpuinfo.write_text(records, encoding="utf-8")
    monkeypatch.setattr(os, "process_cpu_count", denied_count)
    assert run_platform_core.main() == 23
    child.assert_called_once()
    assert (
        "platform-core CPU model=First CPU usable_logical=unknown"
        in capsys.readouterr().out.splitlines()
    )


def test_linux_platform_core_emits_named_duration(monkeypatch, tmp_path):
    parent = tmp_path / "parent"
    parent.mkdir()
    report = parent / "skips.json"
    parent_skips = b'[{"nodeid": "parent.py::test_skip", "reason": "parent skip"}]\n'
    report.write_bytes(parent_skips)
    coverage_file = parent / ".coverage"
    parent_source = str(parent / "parent.py")
    data = CoverageData(basename=coverage_file)
    data.add_lines({parent_source: {7}})
    data.write()
    monkeypatch.setenv("CHUNKER_PYTEST_SKIP_REPORT", str(report))
    monkeypatch.setenv("COVERAGE_FILE", str(coverage_file))

    child = tmp_path / "child"
    child.mkdir()
    (child / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    # Keep the real pytest-cov invocation small, including its XML report.
    (child / "chunker.py").write_text("value = 7\n", encoding="utf-8")
    target = child / "test_duration.py"
    target.write_text(
        "from chunker import value\n\ndef test_failure():\n    assert value == 8\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys, "argv", ["runner", "--platform", "linux"])
    monkeypatch.setattr(
        run_platform_core, "tests_for_platform", lambda _: [str(target)]
    )
    child_env = {
        key: value
        for key, value in os.environ.items()
        if key not in {"CHUNKER_PYTEST_SKIP_REPORT", "PYTEST_ADDOPTS"}
        and not key.startswith("COV_CORE_")
    }
    child_env.update(
        PYTHONPATH=str(Path(run_platform_core.__file__).resolve().parents[1]),
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        COVERAGE_FILE=str(child / ".coverage"),
    )
    result = None

    def run_tiny_suite(cmd, *, check):
        nonlocal result
        result = subprocess.run(
            [
                *cmd,
                "-c",
                "pytest.ini",
                "-p",
                "pytest_cov.plugin",
                "--color=no",
                "--durations-min=0",
            ],
            cwd=child,
            env=child_env,
            capture_output=True,
            text=True,
            check=check,
            timeout=30,
        )
        return result

    monkeypatch.setattr(
        run_platform_core, "subprocess", SimpleNamespace(run=run_tiny_suite)
    )
    assert run_platform_core.main() == 1, result
    assert result is not None
    assert "slowest durations" in result.stdout, result.stdout
    assert re.search(
        r"^\d+\.\d+s call +test_duration\.py::test_failure$", result.stdout, re.M
    ), result.stdout
    assert report.read_bytes() == parent_skips
    reopened = CoverageData(basename=coverage_file)
    reopened.read()
    assert reopened.measured_files() == {parent_source}
    assert reopened.lines(parent_source) == [7]
