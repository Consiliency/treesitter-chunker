"""Exercise the denied-pack gate in isolated, real Python interpreters."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import run_platform_core

ROOT = Path(__file__).resolve().parents[1]
SECTION = "language pack used without the pack marker"
REQUEST = "PACK <run> :: GET /parsers.json"
CACHE = "TREE_SITTER_LANGUAGE_PACK_CACHE_DIR"
MANIFEST = "TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL"

WHEEL_PARSE = """\
from unittest.mock import patch
import tree_sitter_javascript
import tree_sitter_python
from tree_sitter import Language
from chunker.parser import get_parser

def wheel_parse():
    for lang, binding, source, kind in [
        ("python", tree_sitter_python, b"answer = 42", "module"),
        ("javascript", tree_sitter_javascript, b"const answer = 42;", "program"),
    ]:
        # Select with the default trust configuration even on a developer's checkout.
        with patch("chunker._internal.trusted_artifacts.user_config_pin_path", return_value=None):
            parser = get_parser(lang)
        assert parser.language == Language(binding.language())
        root = parser.parse(source).root_node
        assert root.type == kind and root.named_child_count and not root.has_error
    return "wheel parsed"
"""

DENIED = """\
def denied():
    from tree_sitter_language_pack import DownloadError
    from tree_sitter_language_pack.api import get_language
    try:
        get_language("go")
    except DownloadError:
        return "caught DownloadError"
    raise AssertionError("expected a native pack denial")
"""


def child(root, args, env, **overrides):
    # Explicit plugins only. Nested runs cannot write the platform job's skip
    # or coverage reports, or inherit its selectors and pytest plugin options.
    child_env = {
        k: v
        for k, v in env.items()
        if not k.startswith(("CHUNKER_PYTEST_SKIP_REPORT", "COV_CORE_", "COVERAGE_"))
        and k not in {"PYTEST_PLUGINS", "PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST"}
    }
    child_env.update(
        PYTHONPATH=str(ROOT),
        PYTHONIOENCODING="utf-8",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        COVERAGE_FILE=str(root / ".coverage"),
        **overrides,
    )
    return subprocess.run(
        [sys.executable, *args],
        cwd=root,
        env=child_env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        timeout=60,
        check=False,
    )


def suite(root, *args, env, config=None, **overrides):
    if config is None:
        config = root / "pytest.ini"
        config.write_text("[pytest]\n", encoding="utf-8")
    return child(
        root,
        [
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "-c",
            str(config),
            "--rootdir=.",
            "--confcutdir=.",
            *args,
        ],
        env,
        **overrides,
    )


def test_pack_marker_is_registered_for_strict_markers(tmp_path):
    (tmp_path / "test_mark.py").write_text(
        "import pytest\n@pytest.mark.pack\ndef test_real(): pass\n", encoding="utf-8"
    )
    proc = suite(
        tmp_path,
        "--strict-markers",
        "--collect-only",
        "test_mark.py",
        env=os.environ,
        config=ROOT / "pyproject.toml",
    )
    assert proc.returncode == 0, proc.stdout
    assert "test_mark.py::test_real" in proc.stdout


def test_deny_environment_blocks_the_pack_but_not_wheel_grammars(tmp_path, monkeypatch):
    previous = tmp_path / "previous-cache"
    monkeypatch.setenv(CACHE, str(previous))
    monkeypatch.setenv(MANIFEST, "previous-manifest")
    monkeypatch.setenv("no_proxy", "retained.example")
    before = os.environ.copy()
    with run_platform_core.hermetic_env() as gate:
        cache = Path(gate.env[CACHE])
        assert cache != previous and list(cache.iterdir()) == []
        for key in ("no_proxy", "NO_PROXY"):
            assert {"retained.example", "127.0.0.1"} <= set(gate.env[key].split(","))
        wheels = child(tmp_path, ["-c", WHEEL_PARSE + "\nwheel_parse()"], gate.env)
        assert wheels.returncode == 0, wheels.stdout
        assert gate.finish(0) == 0

        probe = (
            DENIED
            + "\nfrom tree_sitter_language_pack import cache_dir\n"
            + "print(cache_dir())\nprint(denied())\n"
        )
        pack = child(tmp_path, ["-c", probe], gate.env)
        assert pack.returncode == 0, pack.stdout
        actual, caught = pack.stdout.strip().splitlines()[-2:]
        assert Path(actual).resolve().is_relative_to(cache.resolve())
        assert caught == "caught DownloadError"
        assert gate.finish(0) == 1
        assert os.environ.copy() == before
    with pytest.raises(FileNotFoundError):
        cache.parent.lstat()
    assert os.environ.copy() == before


def test_gate_reports_a_passing_test_that_calls_the_pack(tmp_path):
    (tmp_path / "test_calls.py").write_text(
        """import pytest
import tree_sitter_language_pack as pack
from tree_sitter_language_pack.api import get_language as alias

@pytest.fixture
def direct():
    with pytest.raises(pack.DownloadError):
        pack.get_parser("go")

@pytest.fixture
def teardown_alias():
    yield
    with pytest.raises(pack.DownloadError):
        alias("go")

def test_direct(direct): pass
def test_alias(teardown_alias): pass
def test_control(): pass
""",
        encoding="utf-8",
    )
    with run_platform_core.hermetic_env() as gate:
        proc = suite(tmp_path, "-p", "scripts.pytest_pack_gate", env=gate.env)
        assert "3 passed" in proc.stdout, proc.stdout
        assert gate.finish(proc.returncode) == 1
        assert proc.returncode == 1
        assert SECTION in proc.stdout and REQUEST in proc.stdout
        calls = [s for s in proc.stdout.splitlines() if s.startswith("PACK test_")]
        assert calls == [
            "PACK test_calls.py::test_alias :: get_language",
            "PACK test_calls.py::test_direct :: get_parser",
        ]


def worker_suite(root, gate, method, operation, expected):
    (root / "worker.py").write_text(operation, encoding="utf-8")
    if method == "cli":
        work = f"""
    cmd = [sys.executable, "-c", "from worker import execute; print(execute())"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=True)
    assert proc.stdout.strip() == {expected!r}
"""
    else:
        work = f"""
    with ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
        future = pool.submit(execute)
        try:
            assert future.result(timeout=30) == {expected!r}
        finally:
            if not future.done():
                pool.kill_workers()
"""
    (root / "test_worker.py").write_text(
        """import multiprocessing, subprocess, sys
from concurrent.futures import ProcessPoolExecutor
from worker import execute

def test_worker():
"""
        + work,
        encoding="utf-8",
    )
    return suite(root, "-p", "scripts.pytest_pack_gate", env=gate.env)


@pytest.mark.parametrize("method", ["cli", "spawn"])
def test_gate_records_a_swallowed_child_denial(tmp_path, method):
    with run_platform_core.hermetic_env() as gate:
        proc = worker_suite(
            tmp_path,
            gate,
            method,
            DENIED + "\nexecute = denied\n",
            "caught DownloadError",
        )
        assert "1 passed" in proc.stdout, proc.stdout
        assert [s for s in proc.stdout.splitlines() if s.startswith("PACK ")] == [
            REQUEST
        ], proc.stdout
        assert gate.finish(proc.returncode) == 1
        assert proc.returncode == 1


@pytest.mark.parametrize("method", ["cli", "spawn"])
def test_gate_is_silent_when_no_test_calls_the_pack(tmp_path, method):
    # A sibling can have its own HTTP server and replace a binding with a fake.
    (tmp_path / "test_local.py").write_text(
        """from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from http.client import HTTPConnection
import tree_sitter_language_pack as pack

def test_local(monkeypatch):
    monkeypatch.setattr(pack, 'get_parser', lambda _: 'fake')
    assert pack.get_parser('go') == 'fake'
    assert pack.cache_dir()
    with HTTPServer(('127.0.0.1', 0), BaseHTTPRequestHandler) as server:
        thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05})
        thread.start()
        conn = HTTPConnection('127.0.0.1', server.server_port, timeout=5)
        try:
            conn.request('GET', '/unrelated')
            assert conn.getresponse().status == 501
        finally:
            conn.close()
            server.shutdown()
            thread.join()
""",
        encoding="utf-8",
    )
    with run_platform_core.hermetic_env() as gate:
        proc = worker_suite(
            tmp_path,
            gate,
            method,
            WHEEL_PARSE + "\nexecute = wheel_parse\n",
            "wheel parsed",
        )
        assert "2 passed" in proc.stdout, proc.stdout
        assert gate.finish(proc.returncode) == 0, proc.stdout
        assert SECTION not in proc.stdout and "PACK " not in proc.stdout


def test_gate_preserves_failure_status(tmp_path):
    (tmp_path / "test_status.py").write_text(
        DENIED
        + "\nimport pytest\ndef test_status():\n"
        + "    assert denied() == 'caught DownloadError'\n"
        + "    pytest.exit('existing nonzero status', returncode=7)\n",
        encoding="utf-8",
    )
    with run_platform_core.hermetic_env() as gate:
        proc = suite(tmp_path, "-p", "scripts.pytest_pack_gate", env=gate.env)
        assert REQUEST in proc.stdout, proc.stdout
        assert proc.returncode == 7
        assert gate.finish(proc.returncode) == 7


def test_gate_observes_collection_calls_and_restores_bindings(tmp_path):
    (tmp_path / "test_collect.py").write_text(
        """import pickle
import tree_sitter_language_pack as pack
from tree_sitter_language_pack.api import get_language
assert pickle.loads(pickle.dumps(pack.get_language)) is get_language
try:
    get_language(unexpected=True)
except TypeError:
    pass

def test_fake():
    assert pack.download_group("go") == "already mocked"
""",
        encoding="utf-8",
    )
    invoke = """import pytest, tree_sitter_language_pack as pack
original = pack.api.get_language
fake = pack.download_group = lambda name: "already mocked"
code = pytest.main(["-q", "-p", "no:cacheprovider", "-p", "scripts.pytest_pack_gate"])
assert pack.get_language is pack.api.get_language is original
assert pack.download_group is fake
raise SystemExit(code)
"""
    with run_platform_core.hermetic_env() as gate:
        proc = child(tmp_path, ["-c", invoke], gate.env)
        assert "1 passed" in proc.stdout and proc.returncode == 1, proc.stdout
        assert [s for s in proc.stdout.splitlines() if s.startswith("PACK ")] == [
            "PACK <session> :: get_language"
        ]
        assert gate.finish(0) == 0  # Attribution alone supplied the pytest verdict.


def test_gate_refuses_active_xdist(tmp_path):
    with run_platform_core.hermetic_env() as gate:
        proc = suite(
            tmp_path,
            "-p",
            "xdist.plugin",
            "-n",
            "1",
            "-p",
            "scripts.pytest_pack_gate",
            env=gate.env,
        )
        assert proc.returncode == pytest.ExitCode.USAGE_ERROR, proc.stdout
        assert "requires serial pytest" in proc.stdout


def test_gate_reports_a_request_after_pytest_finishes(tmp_path, capsys):
    (tmp_path / "test_late.py").write_text(
        DENIED + "\nimport atexit\ndef test_late(): atexit.register(denied)\n",
        encoding="utf-8",
    )
    with run_platform_core.hermetic_env() as gate:
        proc = suite(tmp_path, "-p", "scripts.pytest_pack_gate", env=gate.env)
        assert proc.returncode == 0 and "1 passed" in proc.stdout, proc.stdout
        assert SECTION not in proc.stdout
        assert gate.finish(proc.returncode) == 1
        assert capsys.readouterr().out.splitlines() == [REQUEST]


def test_append_mode_keeps_rows_from_an_earlier_phase(tmp_path):
    report = tmp_path / "skips.json"
    common = {"nodeid": "test_common.py", "reason": "shared collection skip"}
    (tmp_path / "test_common.py").write_text(
        "import pytest\npytest.skip('shared collection skip', allow_module_level=True)\n",
        encoding="utf-8",
    )
    for phase in ("a", "z"):
        (tmp_path / f"test_{phase}.py").write_text(
            f"import pytest\ndef test_skip(): pytest.skip('phase {phase} café')\n",
            encoding="utf-8",
        )
    a, z = (
        {"nodeid": f"test_{p}.py::test_skip", "reason": f"phase {p} café"}
        for p in ("a", "z")
    )
    for phase, append, expected in [
        ("a", True, [a, common]),
        ("z", True, [a, common, z]),
        ("z", False, [common, z]),
    ]:
        proc = suite(
            tmp_path,
            "-p",
            "scripts.pytest_skip_report",
            f"test_{phase}.py",
            "test_common.py",
            env=os.environ,
            CHUNKER_PYTEST_SKIP_REPORT=str(report),
            **({"CHUNKER_PYTEST_SKIP_REPORT_APPEND": "1"} if append else {}),
        )
        assert proc.returncode == 0 and "2 skipped" in proc.stdout, proc.stdout
        assert json.loads(report.read_text(encoding="utf-8")) == expected
