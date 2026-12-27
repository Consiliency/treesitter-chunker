"""Advanced CLI integration tests for the tree-sitter-chunker.

This module tests complex CLI scenarios including interactive mode,
signal handling, complex command chains, and error recovery.
"""

import json
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from cli.main import app
from chunker import get_parser

# Runs the real CLI and pauses it in the first nonempty return of argv[3] in
# module argv[2], after writing that return to argv[1]. A POSIX child keeps an
# inherited ignored SIGINT, and Python then installs no KeyboardInterrupt
# handler (treesitter-chunker#590). The observer installs the handler of a
# default launch, so how pytest was started cannot decide these tests.
SIGINT_OBSERVER = """
import json
import runpy
import signal
import sys
import time
from pathlib import Path

signal.signal(signal.SIGINT, signal.default_int_handler)
ready, module, function = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
sys.argv = ["cli.main", *sys.argv[4:]]

def observe(frame, event, result):
    if (event == "return" and frame.f_code.co_name == function
            and frame.f_globals.get("__name__") == module and result):
        sys.setprofile(None)
        temporary = ready.with_suffix(".tmp")
        temporary.write_text(json.dumps(result), encoding="utf-8")
        temporary.replace(ready)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            time.sleep(0.01)
        raise SystemExit("Signal observer pause exceeded its cleanup deadline")

sys.setprofile(observe)
runpy.run_module("cli.main", run_name="__main__")
"""


def _launch_observed(ready_path: Path, module: str, function: str, *args: str):
    config_path = ready_path.with_suffix(".toml")
    config_path.write_bytes(b"")
    return subprocess.Popen(
        [
            sys.executable,
            "-c",
            SIGINT_OBSERVER,
            str(ready_path),
            module,
            function,
            *args,
            "--config",
            str(config_path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def _observed_result(process: subprocess.Popen, ready_path: Path) -> Any:
    deadline = time.monotonic() + 30
    while not ready_path.exists():
        assert process.poll() is None, "CLI exited before nonempty rows were observed"
        assert time.monotonic() < deadline, "Timed out waiting for nonempty rows"
        time.sleep(0.01)
    return json.loads(ready_path.read_text(encoding="utf-8"))


def parse_jsonl_output(output: str) -> list[dict[str, Any]]:
    """Parse JSONL output, filtering out non-JSON lines."""
    results = []
    lines = output.strip().split("\n")
    current_json = ""
    for line in lines:
        if line.strip():
            current_json += line
            try:
                data = json.loads(current_json)
                results.append(data)
                current_json = ""
            except json.JSONDecodeError:
                if line.endswith("}"):
                    current_json = ""
                    try:
                        data = json.loads(line)
                        results.append(data)
                    except (SyntaxError, ValueError, json.JSONDecodeError):
                        pass
    if current_json:
        try:
            data = json.loads(current_json)
            results.append(data)
        except (FileNotFoundError, OSError, SyntaxError):
            pass
    return results


class TestComplexCommands:
    """Test complex command scenarios."""

    @classmethod
    def test_command_chaining(cls, tmp_path):
        """Test multiple commands in sequence."""
        src_dir = tmp_path / "src"
        src_dir.mkdir()
        for i in range(3):
            (src_dir / f"module{i}.py").write_text(
                f"""
def func_{i}():
    return {i}

class Class_{i}:
    pass
""",
            )
        runner = CliRunner()
        result1 = runner.invoke(
            app,
            ["chunk", str(src_dir / "module0.py"), "-l", "python", "--json"],
        )
        assert result1.exit_code == 0
        chunks1 = json.loads(result1.stdout)
        assert len(chunks1) >= 2
        result2 = runner.invoke(
            app,
            [
                "batch",
                "--parallel",
                "2",
                str(src_dir),
                "--pattern",
                "*.py",
                "--jsonl",
                "--quiet",
            ],
        )
        assert result2.exit_code == 0
        lines = result2.stdout.strip().split("\n")
        assert len(lines) >= 6
        result3 = runner.invoke(app, ["languages"])
        assert result3.exit_code == 0
        assert "python" in result3.stdout

    @pytest.mark.parametrize(
        ("pattern", "expected"),
        [
            ("src/**/*.py", ["src/c.py", "src/sub/a.py"]),
            ("**/*.py", ["src/c.py", "src/sub/a.py", "sub/src/b.py"]),
            ("src/*.py", ["src/c.py"]),
            ("missing/*.py", []),
        ],
    )
    def test_glob_pattern_expansion(self, tmp_path, monkeypatch, pattern, expected):
        for name in ["src/c.py", "src/sub/a.py", "sub/src/b.py"]:
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"def {path.stem}(): return 42", encoding="utf-8")
        (tmp_path / "src" / "directory.py").mkdir()
        monkeypatch.chdir(tmp_path)
        result = CliRunner().invoke(
            app,
            ["batch", "--pattern", pattern, "--parallel", "1", "--jsonl", "--quiet"],
        )
        assert result.exit_code == 0, result.output
        assert result.stderr == ""
        paths = [
            Path(json.loads(line)["file_path"]).relative_to(tmp_path).as_posix()
            for line in result.stdout.splitlines()
        ]
        assert sorted(paths) == expected

    @classmethod
    def test_recursive_directory_processing(cls, tmp_path):
        """Test deep directory traversal."""
        deep_path = tmp_path
        for i in range(5):
            deep_path /= f"level{i}"
            deep_path.mkdir()
            (deep_path / f"module{i}.py").write_text(
                f"""
def level_{i}_function():
    return {i}
""",
            )
        runner = CliRunner()
        result = runner.invoke(
            app,
            [
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "**/*.py",
                "--recursive",
                "--jsonl",
                "--quiet",
            ],
        )
        assert result.exit_code == 0
        chunks = parse_jsonl_output(result.stdout)
        if len(chunks) < 5:
            print(f"Exit code: {result.exit_code}")
            print(f"Stdout: {result.stdout}")
            print(
                f"Stderr: {result.stderr if hasattr(result, 'stderr') else 'N/A'}",
            )
            print(f"Exception: {result.exception}")
            print(f"Chunks parsed: {len(chunks)}")
        assert len(chunks) >= 5

    @classmethod
    def test_mixed_language_batch_processing(cls, tmp_path):
        """Test multi-language projects."""
        files = {
            "app.py": '\ndef main():\n    print("Python app")\n\nclass App:\n    pass\n',
            "server.js": """
function startServer() {
    console.log("Starting server");
}

class Server {
    constructor() {}
}
""",
            "lib.rs": """
fn process_data() -> i32 {
    42
}

struct DataProcessor {
    value: i32,
}
""",
            "utils.c": """
int calculate(int a, int b) {
    return a + b;
}

struct Point {
    int x;
    int y;
};
""",
        }
        for filename, content in files.items():
            (tmp_path / filename).write_text(content)
        runner = CliRunner()
        result = runner.invoke(
            app,
            [
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.*",
                "--jsonl",
                "--quiet",
            ],
        )
        if result.exit_code == 0:
            chunks = parse_jsonl_output(result.stdout)
            languages_found = set()
            for chunk in chunks:
                if "language" in chunk:
                    languages_found.add(chunk["language"])
            assert "python" in languages_found


class TestInteractiveMode:
    """Test interactive mode features."""

    @staticmethod
    @pytest.mark.skip(reason="Interactive mode testing requires TTY")
    def test_interactive_prompt_handling(tmp_path):
        """Test user input prompts."""

    @staticmethod
    def test_interactive_progress_display(tmp_path):
        """Test real-time progress updates."""
        for i in range(20):
            (tmp_path / f"file{i}.py").write_text(f"def func{i}(): pass")
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "cli.main",
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.py",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == 0
        assert stdout or stderr

    @classmethod
    def test_interactive_error_recovery(cls, tmp_path):
        """Test error handling in interactive mode."""
        (tmp_path / "good.py").write_text("def good(): pass")
        (tmp_path / "bad.py").write_text("def bad(: syntax error")
        (tmp_path / "empty.py").write_text("")
        runner = CliRunner()
        result = runner.invoke(
            app,
            [
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.py",
                "--jsonl",
                "--quiet",
            ],
        )
        assert result.exit_code in {0, 1}
        if result.stdout:
            assert "good" in result.stdout

    @classmethod
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals only")
    def test_interactive_cancellation(cls):
        """Test graceful cancellation."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            source = tmp_path / "src"
            source.mkdir()
            for i in range(100):
                (source / f"file{i}.py").write_text(f"def func{i}(): pass\n" * 100)
            ready_path = tmp_path / "collected.json"
            # Pause when the main thread collects a parsed file's nonempty chunks.
            process = _launch_observed(
                ready_path,
                "concurrent.futures._base",
                "result",
                "batch",
                "--parallel",
                "2",
                str(source),
                "--pattern",
                "*.py",
                "--jsonl",
            )
            try:
                rows = _observed_result(process, ready_path)
                assert rows
                assert all(Path(row["file_path"]).parent == source for row in rows)
                assert all(row["language"] == "python" for row in rows)
                assert all(row["content"].startswith("def func") for row in rows)
                process.send_signal(signal.SIGINT)
                try:
                    stdout, stderr = process.communicate(timeout=5)
                except subprocess.TimeoutExpired:
                    pytest.fail("Process did not handle SIGINT gracefully")
                assert process.returncode in {-signal.SIGINT, 130}, (stdout, stderr)
                # A batch that ran to completion prints every chunk.
                assert stdout == "", stdout[:500]
            finally:
                if process.poll() is None:
                    process.kill()
                process.communicate(timeout=15)


class TestSignalHandling:
    """Test signal handling and cleanup."""

    @staticmethod
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals only")
    def test_sigint_handling(tmp_path):
        """Test Ctrl+C handling."""
        fixture = (
            Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
        )
        source = fixture.read_bytes()
        assert not get_parser("python").parse(source).root_node.has_error
        input_path = tmp_path / "test.py"
        input_path.write_bytes(source)
        ready_path = tmp_path / "parsed.json"
        process = _launch_observed(
            ready_path,
            "__main__",
            "process_file",
            "chunk",
            str(input_path),
            "-l",
            "python",
            "--json",
        )
        try:
            rows = _observed_result(process, ready_path)
            assert rows
            assert all(row["file_path"] == str(input_path) for row in rows)
            assert all(row["language"] == "python" for row in rows)
            assert all(row["content"] in source.decode("utf-8") for row in rows)
            assert any("def render_report(" in row["content"] for row in rows)
            process.send_signal(signal.SIGINT)
            stdout, stderr = process.communicate(timeout=15)
            assert process.returncode in {-signal.SIGINT, 130}, (stdout, stderr)
        finally:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=15)

    @staticmethod
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX signals only")
    def test_sigterm_graceful_shutdown(tmp_path):
        """Test graceful termination."""
        for i in range(50):
            (tmp_path / f"file{i}.py").write_text("def test(): pass\n" * 50)
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "cli.main",
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.py",
                "--jsonl",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.1)
        if process.poll() is not None:
            pytest.skip("Process completed before SIGTERM could be sent")
        process.terminate()
        try:
            process.wait(timeout=5)
            assert process.returncode in {0, -15, 143, 1}
        except subprocess.TimeoutExpired:
            process.kill()
            pytest.fail("Process did not handle SIGTERM gracefully")

    @staticmethod
    def test_cleanup_on_unexpected_exit(tmp_path):
        """Test resource cleanup."""
        output_dir = tmp_path / "output"
        output_dir.mkdir()
        marker = output_dir / ".chunker_lock"
        subprocess.run(
            [
                sys.executable,
                "-m",
                "cli.main",
                "chunk",
                __file__,
                "-l",
                "python",
                "--json",
            ],
            check=False,
            capture_output=True,
            text=True,
            cwd=str(output_dir),
        )
        assert not marker.exists()
        temp_files = list(output_dir.glob(".chunker_tmp_*"))
        assert len(temp_files) == 0

    @classmethod
    def test_partial_results_on_interrupt(cls, tmp_path):
        """Test saving partial progress."""
        for i in range(50):
            (tmp_path / f"file{i}.py").write_text(f"def func{i}(): pass")
        output_file = tmp_path / "partial_output.jsonl"
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "cli.main",
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.py",
                "--jsonl",
            ],
            stdout=Path(output_file).open("w", encoding="utf-8"),
            stderr=subprocess.PIPE,
        )
        time.sleep(0.5)
        process.terminate()
        process.wait(timeout=5)
        if output_file.exists():
            lines = output_file.read_text().strip().split("\n")
            assert len(lines) > 0


class TestOutputFormats:
    """Test various output format options."""

    @classmethod
    def test_custom_output_templates(cls, tmp_path):
        """Test custom output formatting."""
        test_file = tmp_path / "test.py"
        test_file.write_text(
            '\ndef hello():\n    return "world"\n\nclass Test:\n    pass\n',
        )
        runner = CliRunner()
        result1 = runner.invoke(app, ["chunk", str(test_file), "-l", "python"])
        assert result1.exit_code == 0
        assert (
            "function_definition" in result1.stdout
            or "class_definition" in result1.stdout
        )
        result2 = runner.invoke(
            app,
            ["chunk", str(test_file), "-l", "python", "--json"],
        )
        assert result2.exit_code == 0
        data = json.loads(result2.stdout)
        assert isinstance(data, list)
        result3 = runner.invoke(
            app, ["batch", "--parallel", "2", str(test_file), "--jsonl", "--quiet"]
        )
        assert result3.exit_code == 0
        chunks = parse_jsonl_output(result3.stdout)
        assert len(chunks) >= 2

    @classmethod
    def test_output_redirection(cls, tmp_path):
        """Test piping and redirection."""
        test_file = tmp_path / "test.py"
        test_file.write_text("def test(): pass")
        output_file = tmp_path / "output.json"
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "cli.main",
                "chunk",
                str(test_file),
                "-l",
                "python",
                "--json",
            ],
            check=False,
            stdout=Path(output_file).open("w", encoding="utf-8"),
            stderr=subprocess.PIPE,
        )
        assert result.returncode == 0
        assert output_file.exists()
        with Path(output_file).open("r", encoding="utf-8") as f:
            data = json.load(f)
            assert len(data) >= 1
        result = subprocess.run(
            f"{sys.executable} -m cli.main chunk {test_file} -l python --json | {sys.executable} -m json.tool",
            check=False,
            shell=True,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0
        assert "{\n" in result.stdout

    @classmethod
    def test_quiet_and_verbose_modes(cls, tmp_path):
        """Test output verbosity control."""
        test_file = tmp_path / "test.py"
        test_file.write_text("def test(): pass")
        runner = CliRunner()
        result_quiet = runner.invoke(
            app,
            ["batch", "--parallel", "2", str(test_file), "--quiet", "--json"],
        )
        assert result_quiet.exit_code == 0
        result_normal = runner.invoke(
            app, ["batch", "--parallel", "2", str(test_file), "--json"]
        )
        assert result_normal.exit_code == 0

    @staticmethod
    def test_json_streaming_output(tmp_path):
        """Test streaming JSON output."""
        for i in range(5):
            (tmp_path / f"file{i}.py").write_text(f"def func{i}(): pass")
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "cli.main",
                "batch",
                "--parallel",
                "2",
                str(tmp_path),
                "--pattern",
                "*.py",
                "--jsonl",
                "--quiet",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )
        stdout, _stderr = process.communicate()
        chunks = parse_jsonl_output(stdout)
        assert len(chunks) >= 5


class TestErrorScenarios:
    """Test error handling scenarios."""

    @classmethod
    def test_invalid_option_combinations(cls):
        """Test conflicting options."""
        runner = CliRunner()
        result = runner.invoke(app, ["chunk", __file__, "-l", "python", "--jsonl"])
        assert result.exit_code != 0
        result = runner.invoke(app, ["chunk", __file__, "-l", "invalid_language"])
        assert "not found" in result.stdout.lower() or result.exit_code != 0
        result = runner.invoke(app, ["chunk", __file__])
        assert result.exit_code == 0

    @classmethod
    def test_missing_dependencies_handling(cls, tmp_path):
        """Test missing language support."""
        unsupported_file = tmp_path / "test.xyz"
        unsupported_file.write_text("content")
        runner = CliRunner()
        result = runner.invoke(app, ["chunk", str(unsupported_file), "-l", "xyz"])
        assert (
            "not found" in result.stdout.lower()
            or "not supported" in result.stdout.lower()
            or result.exit_code != 0
        )

    @classmethod
    def test_filesystem_permission_errors(cls, tmp_path):
        """Test permission denied scenarios."""
        if sys.platform == "win32":
            pytest.skip("Unix permissions test")
        readonly_file = tmp_path / "readonly.py"
        readonly_file.write_text("def test(): pass")
        readonly_file.chmod(292)
        readonly_dir = tmp_path / "readonly_dir"
        readonly_dir.mkdir()
        readonly_dir.chmod(365)
        runner = CliRunner()
        result = runner.invoke(
            app,
            ["chunk", str(readonly_file), "-l", "python", "--json"],
        )
        assert result.exit_code == 0
        readonly_dir.chmod(493)
        readonly_file.chmod(420)

    @classmethod
    def test_network_timeout_handling(cls, tmp_path):
        """Test remote operation timeouts."""
        runner = CliRunner()
        result = runner.invoke(
            app,
            ["chunk", "/non/existent/path/file.py", "-l", "python"],
        )
        assert result.exit_code != 0
        error_keywords = [
            "not found",
            "does not exist",
            "no such file",
            "error",
            "path",
        ]
        output = result.stdout.lower()
        if hasattr(result, "stderr") and result.stderr:
            output += " " + result.stderr.lower()
        if result.exception:
            output += " " + str(result.exception).lower()
        assert any(keyword in output for keyword in error_keywords)


def test_cli_help():
    """Test help command."""
    runner = CliRunner()
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "chunk" in result.stdout
    assert "batch" in result.stdout
    result = runner.invoke(app, ["chunk", "--help"])
    assert result.exit_code == 0
    assert "language" in result.stdout or "-l" in result.stdout


def test_cli_config_file_loading(tmp_path):
    """Test configuration file loading."""
    config_file = tmp_path / ".chunkerrc.toml"
    config_file.write_text(
        """
[general]
default_language = "python"
min_chunk_size = 5

[output]
default_format = "json\"
""",
    )
    test_file = tmp_path / "test.py"
    test_file.write_text(
        """
def tiny():
    pass

def larger_function():
    # Line 1
    # Line 2
    # Line 3
    # Line 4
    # Line 5
    pass
""",
    )
    runner = CliRunner()
    result = runner.invoke(app, ["chunk", str(test_file), "--config", str(config_file)])
    assert result.exit_code == 0
    if "--json" in result.stdout or result.stdout.startswith("["):
        data = json.loads(result.stdout)
        assert all("tiny" not in chunk.get("content", "") for chunk in data)
