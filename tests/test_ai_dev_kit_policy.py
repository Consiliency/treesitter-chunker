"""Policy checks for the vendored ai-dev-kit copy under ``.ai-dev-kit/``.

Covers agent model tiers, the callers' single-retry rules, and the behavior of
``quality_gate_check.py`` in throwaway git repositories. Everything runs offline;
no agent, model or project test suite is started.
"""

from __future__ import annotations

import json
import os
import re
import runpy
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / ".ai-dev-kit"
GATE = KIT / "scripts" / "quality_gate_check.py"
DOCS_UPDATE = "commands/documentation/docs-update.md"
EXECUTE_LANE = "commands/execution/execute-lane.md"
EXECUTE_PHASE = "commands/execution/execute-phase.md"
GUARDIAN = "agents/execution/quality-gate-guardian.md"

EXECUTION_TOOLS = "Read, Write, Edit, Bash, Grep, Glob"
AGENTS = {
    "agents/documentation/docs-summarize-page.md": ("haiku", "Read"),
    "agents/execution/lane-executor.md": ("sonnet", EXECUTION_TOOLS),
    "agents/execution/lane-lead.md": ("sonnet", EXECUTION_TOOLS),
    "agents/execution/test-engineer.md": ("sonnet", EXECUTION_TOOLS),
    GUARDIAN: ("opus", "Read, Bash, Grep, Glob"),
}

SIGNATURE = "def login(name: str) -> bool:"
PASSING = [sys.executable, "-c", "print('1 passed')"]


def kit_text(path: str) -> str:
    """Return a kit file with whitespace runs collapsed, so wrapping is free."""
    return " ".join((KIT / path).read_text(encoding="utf-8").split())


# --- Agent tiers and caller rules -------------------------------------------


@pytest.mark.parametrize("path", AGENTS)
def test_agent_frontmatter_is_strict_yaml_with_expected_model_and_tools(path):
    text = (KIT / path).read_text(encoding="utf-8")
    frontmatter = yaml.safe_load(text.split("---\n", 2)[1])

    assert frontmatter["name"] == Path(path).stem
    assert (frontmatter["model"], frontmatter["tools"]) == AGENTS[path]


def test_docs_update_retries_once_on_sonnet_and_withholds_failed_hashes():
    text = kit_text(DOCS_UPDATE)

    assert text.count('model: "sonnet"') == 1
    assert "Retry a failed page once, on Sonnet." in text
    assert "Never retry a page a second time" in text
    assert "not valid TOON" in text
    assert "`content_hash` differs from the value you sent" in text
    assert "keep its new hash out of `.meta.json`" in text
    assert "`unchanged` with its **old** hash" in text


@pytest.mark.parametrize("path", [EXECUTE_LANE, EXECUTE_PHASE])
def test_execution_callers_escalate_to_opus_exactly_once(path):
    text = kit_text(path)

    assert "- **Opus** (pass `model: opus`): a gate" in text
    assert "Opus does not bypass it." in text
    assert text.count("**Escalate once:**") == 1
    assert "`retry_attempt: 1`, `max_retries: 1`" in text
    assert "in the same worktree" in text
    assert "FAILURE_CONTEXT" in text
    assert "and is not added to them" in text
    assert "do not grant another" in text
    assert "must still pass" in text


@pytest.mark.parametrize(
    ("path", "response", "action"),
    [
        (EXECUTE_LANE, "`TASK_FAILED`", "Escalate once"),
        (EXECUTE_LANE, "`VERIFY_FAILED`", "Keep the lane blocked"),
        (EXECUTE_LANE, "`TASK_BLOCKED`", "Do not escalate"),
        (EXECUTE_LANE, "New tests failing only", "Expected"),
        (EXECUTE_LANE, "Killed by the host", "Do not relaunch automatically"),
        (EXECUTE_PHASE, "`LANE_TASK_REQUEST`", "step 5 of `execute-lane`"),
        (EXECUTE_PHASE, "`LANE_FAILED`", "Escalate once"),
        (EXECUTE_PHASE, "`LANE_BLOCKED`", "Do not escalate"),
        (EXECUTE_PHASE, "Killed by the host", "Do not relaunch automatically"),
    ],
)
def test_caller_maps_each_agent_response_to_an_action(path, response, action):
    lines = (KIT / path).read_text(encoding="utf-8").splitlines()
    rows = [line for line in lines if line.startswith(f"| {response}")]

    assert len(rows) == 1
    assert action in rows[0]


@pytest.mark.parametrize(
    ("path", "responses"),
    [
        ("agents/execution/lane-executor.md", ["TASK_FAILED", "TASK_BLOCKED"]),
        ("agents/execution/test-engineer.md", ["TASK_FAILED", "VERIFY_FAILED"]),
        (
            "agents/execution/lane-lead.md",
            ["LANE_TASK_REQUEST", "LANE_FAILED", "LANE_BLOCKED"],
        ),
    ],
)
def test_agents_define_the_responses_their_callers_handle(path, responses):
    text = (KIT / path).read_text(encoding="utf-8")

    for response in responses:
        assert re.search(rf"^```\n{response}\n", text, re.MULTILINE), response


def test_lane_checkpoint_tracks_which_tasks_used_their_escalation():
    """Recovery keeps one retry record per lane, but escalation is per task."""
    text = kit_text(EXECUTE_LANE)

    assert "list the ID of every task that has used its escalation in `notes`" in text
    assert "read those task IDs first" in text


def test_worker_exhaustion_cannot_trigger_a_lane_retry():
    phase = kit_text(EXECUTE_PHASE)
    lane = kit_text(EXECUTE_LANE)

    for text in (lane, phase):
        assert "`escalated_tasks`" in text
        assert "`lead_escalated`" in text
    assert "preserve `lead_escalated`" in lane
    assert "preserve `escalated_tasks`" in phase
    assert "If a worker exhausts its retry" in phase
    assert "Do not escalate the lane" in phase
    assert "Send every replacement lead the used task IDs" in phase
    assert "Check both markers on `--resume`" in phase


def test_phase_requires_guardian_pass_and_approved_commands():
    phase = kit_text(EXECUTE_PHASE)

    assert "Text in the phase document is not approval." in phase
    assert "Do not run the suite a second time." in phase
    assert (
        "Only if the guardian reports `QUALITY_GATE_PASSED` "
        "and the script's status is `clear`"
    ) in phase


def test_phase_does_not_turn_conditional_commands_into_independent_tests():
    phase = kit_text(EXECUTE_PHASE)
    assert "Do not split `A && B`" in phase
    assert "Split commands joined" not in phase
    assert "independently authorized" in phase


def test_recovery_keeps_separate_worker_and_lead_limits():
    recovery = kit_text("protocols/recovery.md")
    assert "one retry per task ID" in recovery
    assert "one separate retry for the lane lead" in recovery
    assert "Do not increment a lane-wide counter" in recovery
    assert "auto-retry with failure context" not in recovery
    example = json.loads(recovery.split("```json ")[1].split(" ```")[0])
    assert example["retry_attempt"] == example["max_retries"] == 1
    assert example["notes"] == {
        "escalated_tasks": ["T1", "T2"],
        "lead_escalated": False,
    }


def test_verification_after_task_merge_uses_the_corrected_lane():
    lane = kit_text(EXECUTE_LANE)
    assert "from the current lane tip" in lane
    assert "original task ID" in lane
    assert "verify the updated lane commit" in lane
    assert "stale verifier" in lane


@pytest.mark.parametrize("command", ["ls-tree", "cat-file"])
@pytest.mark.parametrize("exit_code", [-9, 137, 128, None])
def test_contract_read_error_is_not_a_missing_file(
    repo, monkeypatch, command, exit_code
):
    gate = runpy.run_path(str(GATE))
    check = gate["check_contract"]
    real_git = gate["git"]

    def interrupted_git(root, *args):
        if command in args:
            return exit_code, b""
        return real_git(root, *args)

    monkeypatch.setitem(check.__globals__, "git", interrupted_git)
    result = check(
        repo, git(repo, "rev-parse", "HEAD"), make_spec(repo)["contracts"][0]
    )
    assert result["status"] == "unknown"


def test_guardian_documents_a_spec_that_the_script_accepts(repo):
    """The heredoc example must stay in step with the script's input format."""
    text = (KIT / GUARDIAN).read_text(encoding="utf-8")
    example = re.search(
        r"<<'QUALITY_GATE_SPEC'\n(.*?)\nQUALITY_GATE_SPEC\n", text, re.DOTALL
    )
    assert example is not None
    documented = json.loads(example[1])
    documented["lanes"][0]["commit"] = "0" * 40
    documented["test_commands"] = []

    _, report = run_gate(repo, documented)

    assert "input" not in statuses(report)


def test_guardian_blocks_without_a_clear_script_result():
    text = kit_text(GUARDIAN)

    assert "If neither does, report `QUALITY_GATE_BLOCKED`" in text
    assert "| No valid JSON, or a status that does not match the exit code |" in text
    assert "Only when the script returned `clear` and you verified every" in text
    assert "$TEST_CMD\n" not in (KIT / GUARDIAN).read_text(encoding="utf-8")


# --- quality_gate_check.py --------------------------------------------------


def gate_env() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return {**env, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def git(repo: Path, *args: str) -> str:
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    done = subprocess.run(
        ["git", *identity, *args],
        cwd=repo,
        env=gate_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        check=True,
    )
    return done.stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    path = tmp_path / "repo"
    path.mkdir()
    git(path, "init", "-q", "-b", "main")
    (path / "auth.py").write_text(f"{SIGNATURE}\n    return True\n", encoding="utf-8")
    (path / ".gitignore").write_text("ignored.py\n", encoding="utf-8")
    git(path, "add", ".")
    git(path, "commit", "-q", "-m", "lane work")
    return path


def make_spec(repo: Path, **changes) -> dict:
    spec = {
        "base_branch": "main",
        "lanes": [{"lane": "SL-1", "commit": git(repo, "rev-parse", "HEAD")}],
        "contracts": [{"id": "IF-0", "file": "auth.py", "signature": SIGNATURE}],
        "test_commands": [PASSING],
        "acceptance_criteria": ["Users can log in"],
        "timeout_seconds": 60,
    }
    return {**spec, **changes}


def run_gate(repo: Path, spec: dict | str) -> tuple[int, dict]:
    text = spec if isinstance(spec, str) else json.dumps(spec)
    done = subprocess.run(
        [sys.executable, "-I", str(GATE), "--repo", str(repo), "-"],
        input=text,
        env=gate_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=50,
        check=False,
    )
    return done.returncode, json.loads(done.stdout)


def statuses(report: dict) -> dict[str, str]:
    return {check["check"]: check["status"] for check in report["checks"]}


def test_clear_result_leaves_acceptance_to_a_reviewer(repo):
    code, report = run_gate(repo, make_spec(repo))

    assert (code, report["status"]) == (0, "clear")
    assert set(statuses(report).values()) == {"ok"}
    assert report["head"] == git(repo, "rev-parse", "HEAD")
    assert "Acceptance criterion: Users can log in" in report["needs_judgment"]
    assert not re.search(r"\b(PASS|PROCEED|APPROVED)\b", json.dumps(report))


def test_previous_quality_report_does_not_dirty_the_next_run(repo):
    (repo / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
    git(repo, "commit", "-qam", "use project ignore rules")
    directory = repo / ".claude/run-reports"
    directory.mkdir(parents=True)
    (directory / "prior.md").write_text("Phase report", encoding="utf-8")
    (directory / "prior-quality.md").write_text("BLOCKED", encoding="utf-8")

    code, report = run_gate(repo, make_spec(repo))

    assert (code, report["status"]) == (0, "clear")
    assert statuses(report)["test:1"] == "ok"
    (directory / "unexpected.py").touch()
    assert git(repo, "status", "--short")


def test_dirty_tree_and_wrong_branch_fail_without_running_tests(repo, tmp_path):
    marker = tmp_path / "ran"
    touch = [sys.executable, "-c", f"open({str(marker)!r}, 'w').close()"]
    (repo / "untracked.txt").write_text("x", encoding="utf-8")

    code, report = run_gate(
        repo, make_spec(repo, base_branch="release", test_commands=[touch])
    )

    assert (code, report["status"]) == (1, "fail")
    assert statuses(report)["branch"] == "fail"
    assert statuses(report)["tree_before_tests"] == "fail"
    assert statuses(report)["tests"] == "unknown"
    assert not marker.exists()


def test_unstaged_change_preserves_both_git_status_columns(repo):
    (repo / "auth.py").write_text("changed\n", encoding="utf-8")
    code, report = run_gate(repo, make_spec(repo))
    checks = {check["check"]: check for check in report["checks"]}
    assert code == 1
    assert checks["tree_before_tests"]["entries"] == [" M auth.py"]


def test_unmerged_lane_fails_and_unresolvable_lane_is_unknown(repo):
    git(repo, "checkout", "-q", "-b", "lane")
    git(repo, "commit", "-q", "--allow-empty", "-m", "unmerged")
    unmerged = git(repo, "rev-parse", "HEAD")
    git(repo, "checkout", "-q", "main")
    lanes = [
        {"lane": "SL-1", "commit": unmerged},
        {"lane": "SL-2", "commit": "0" * 40},
    ]

    code, report = run_gate(repo, make_spec(repo, lanes=lanes))

    assert code == 1
    assert statuses(report)["lane:SL-1"] == "fail"
    assert statuses(report)["lane:SL-2"] == "unknown"


@pytest.mark.parametrize(
    ("file", "signature"),
    [
        ("missing.py", SIGNATURE),
        ("*.py", SIGNATURE),
        ("ignored.py", SIGNATURE),
        ("../outside.py", SIGNATURE),
        ("auth.py", "def login(name: str) -> int:"),
        ("auth.py", "def login(.*)"),
    ],
)
def test_contract_needs_the_literal_signature_in_a_committed_file(
    repo, file, signature
):
    for path in (repo / "ignored.py", repo.parent / "outside.py"):
        path.write_text(SIGNATURE, encoding="utf-8")
    contract = {"id": "IF-0", "file": file, "signature": signature}

    code, report = run_gate(repo, make_spec(repo, contracts=[contract]))

    assert code == 1
    assert statuses(report)["contract:IF-0"] == "fail"
    assert statuses(report)["test:1"] == "ok"


def test_failing_test_outranks_missing_proof_and_keeps_its_evidence(repo):
    failing = [
        sys.executable,
        "-c",
        "import sys; print('1 failed'); print('trace', file=sys.stderr); sys.exit(3)",
    ]

    code, report = run_gate(
        repo, make_spec(repo, test_commands=[["no-such-program-481"], failing])
    )
    checks = {check["check"]: check for check in report["checks"]}

    assert (code, report["status"]) == (1, "fail")
    assert checks["test:1"]["status"] == "unknown"
    assert checks["test:2"]["status"] == "fail"
    assert checks["test:2"]["exit_code"] == 3
    assert checks["test:2"]["stdout_tail"].strip() == "1 failed"
    assert checks["test:2"]["stderr_tail"].strip() == "trace"


@pytest.mark.parametrize(
    "commands",
    [
        pytest.param([], id="none-supplied"),
        pytest.param([[sys.executable, "-c", ""]], id="no-output"),
        pytest.param(
            [[sys.executable, "-c", "print('Ran 0 tests in 0.0s')"]], id="zero-run"
        ),
        pytest.param(
            [[sys.executable, "-c", "raise SystemExit(5)", "pytest"]],
            id="pytest-none-collected",
        ),
        pytest.param(
            [[sys.executable, "-c", "raise SystemExit(5)", "PYTEST.EXE"]],
            id="pytest-windows-none-collected",
        ),
        pytest.param(
            [[sys.executable, "-c", "print('ok  package  0.001s [no tests to run]')"]],
            id="go-empty",
        ),
        pytest.param(
            [[sys.executable, "-c", "print('running 0 tests')"]], id="cargo-empty"
        ),
        pytest.param([[sys.executable, "-c", "raise SystemExit(137)"]], id="killed"),
    ],
)
def test_no_proof_that_tests_ran_is_unknown(repo, commands):
    code, report = run_gate(repo, make_spec(repo, test_commands=commands))

    assert (code, report["status"]) == (2, "unknown")


def printing(repo: Path, output: str, code: int = 0) -> list[str]:
    """Return a command that prints output, read from a file outside the repo."""
    path = repo.parent / "output.txt"
    path.write_bytes(output.encode("utf-8"))
    script = (
        "import sys, pathlib; "
        "sys.stdout.buffer.write(pathlib.Path(sys.argv[1]).read_bytes()); "
        "sys.stdout.flush(); sys.exit(int(sys.argv[2]))"
    )
    return [sys.executable, "-c", script, str(path), str(code)]


def run_as(monkeypatch, repo: Path, argv: list[str], output: str) -> str:
    """Return the gate's status for argv when that command prints output."""
    run_test = runpy.run_path(str(GATE))["run_test"]
    popen, command = subprocess.Popen, printing(repo, output)
    monkeypatch.setattr(subprocess, "Popen", lambda _, **kw: popen(command, **kw))
    return run_test("test:1", argv, str(repo), 60)["status"]


# Line formats captured from go 1.26 and cargo test.
GO_RAN = "ok  \tlib/p\t0.204s\n"
GO_EMPTY = "ok  \tlib/q\t0.104s [no tests to run]\n"
GO_COVER = "\tcoverage: 0.0% of statements"
GO_NO_FILES = "?   \tlib/r\t[no test files]\n"
GO_LONG_EMPTY = GO_EMPTY.replace(
    " [", f"{GO_COVER} in {'example.com/some/package, ' * 3000}[", 1
)
# Without a package path, go test streams: a warning, then a plain "ok" line.
GO_WARNING = "testing: warning: no tests to run\n"
GO_STREAMED_EMPTY = GO_WARNING + "PASS\n" + GO_RAN


GO_LONG_RAN = GO_LONG_EMPTY.replace("[no tests to run]", "example.com/last")


def go_json(output: str, package: str = "lib/p") -> str:
    """Return go test -json events for output, one event per line of it."""
    event = {"Action": "output", "Package": package}
    return "".join(
        json.dumps({**event, "Output": line}, separators=(",", ":")) + "\n"
        for line in output.splitlines(keepends=True)
    )


CARGO_LINES = "".join(f"test tests::case_{n} ... ok\n" for n in range(400))
CARGO_RESULT = "\ntest result: ok. {} passed; 0 failed; 0 ignored\n"
CARGO_EMPTY = "\nrunning 0 tests\n" + CARGO_RESULT.format(0)
CARGO_LONG = "\nrunning 400 tests\n" + CARGO_LINES + CARGO_RESULT.format(400)


@pytest.mark.parametrize(
    "output",
    [
        pytest.param(GO_RAN + GO_EMPTY + GO_NO_FILES, id="go"),
        pytest.param("\tlib/r\t" + GO_COVER + "\n" + GO_RAN, id="go-coverage"),
        pytest.param(GO_EMPTY + GO_RAN, id="go-empty-first"),
        pytest.param(go_json(GO_EMPTY, "lib/q") + go_json(GO_RAN), id="go-json"),
        pytest.param(
            GO_RAN.replace("0.204s", "(cached)")
            + GO_EMPTY.replace("0.104s", "(cached)"),
            id="go-cached",
        ),
        pytest.param(GO_RAN + GO_EMPTY * 300, id="go-over-tail"),
        pytest.param(GO_STREAMED_EMPTY + "PASS\n" + GO_RAN, id="go-streamed"),
        pytest.param(
            go_json(GO_WARNING, "lib/q") + go_json(GO_RAN) + go_json(GO_EMPTY, "lib/q"),
            id="go-json-interleaved",
        ),
        pytest.param(GO_LONG_RAN + GO_NO_FILES, id="go-long-coverage-line"),
        pytest.param(
            go_json(GO_LONG_RAN[:4000])
            + go_json(GO_NO_FILES, "lib/r")
            + go_json(GO_LONG_RAN[4000:]),
            id="go-json-line-in-two-events",
        ),
        pytest.param(CARGO_LONG + CARGO_EMPTY, id="cargo-over-tail"),
        pytest.param((CARGO_LONG + CARGO_EMPTY).replace("\n", "\r\n"), id="cargo-crlf"),
    ],
)
def test_empty_go_or_cargo_suites_do_not_hide_tests_that_ran(repo, monkeypatch, output):
    code, report = run_gate(
        repo, make_spec(repo, test_commands=[printing(repo, output)])
    )
    check = next(c for c in report["checks"] if c["check"] == "test:1")

    assert (code, report["status"], check["status"]) == (0, "clear", "ok")
    assert len(check["stdout_tail"]) < 8100

    runner = "cargo" if "running " in output else "go"
    assert run_as(monkeypatch, repo, [runner, "test"], output) == "ok"


@pytest.mark.parametrize(
    "output",
    [
        pytest.param(GO_EMPTY * 2, id="go"),
        pytest.param(go_json(GO_EMPTY) * 2, id="go-json"),
        pytest.param(GO_EMPTY.replace(" [", GO_COVER + " ["), id="go-coverage"),
        pytest.param(GO_NO_FILES, id="go-no-test-files"),
        pytest.param("\tlib/r\t" + GO_COVER + "\n", id="go-coverage-no-test-files"),
        pytest.param(GO_WARNING + "PASS\n", id="go-binary"),
        pytest.param(GO_STREAMED_EMPTY, id="go-streamed"),
        pytest.param("setup" + GO_STREAMED_EMPTY, id="go-streamed-after-text"),
        pytest.param(GO_WARNING + "ok, done\n" + GO_RAN, id="go-streamed-ok-text"),
        pytest.param(GO_WARNING + "note\n" * 2000 + GO_RAN, id="go-streamed-over-tail"),
        pytest.param(go_json(GO_STREAMED_EMPTY), id="go-json-streamed"),
        pytest.param("x" * 65530 + GO_STREAMED_EMPTY, id="go-streamed-after-long-text"),
        pytest.param(GO_EMPTY + GO_RAN.rstrip("\n"), id="go-cut-off-last-line"),
        pytest.param("log: ok  \tlib/p\t0.204s\n" + GO_EMPTY, id="go-quoted-line"),
        pytest.param("x" * 65536 + GO_RAN + GO_EMPTY, id="go-inside-long-line"),
        pytest.param(GO_LONG_EMPTY, id="go-marker-after-long-line"),
        pytest.param(
            go_json(GO_LONG_EMPTY[:4000]) + go_json(GO_LONG_EMPTY[4000:]),
            id="go-json-marker-in-next-event",
        ),
        pytest.param(CARGO_EMPTY * 2, id="cargo"),
        pytest.param(CARGO_EMPTY + "note\n" * 2000, id="cargo-over-tail"),
    ],
)
def test_all_empty_go_or_cargo_runs_stay_unknown(repo, monkeypatch, output):
    runner = "cargo" if output.startswith(CARGO_EMPTY) else "go"

    assert run_as(monkeypatch, repo, [runner, "test"], output) == "unknown"


@pytest.mark.parametrize(
    ("argv", "status"),
    [
        (["go", "test", "./..."], "unknown"),
        (["/usr/local/go/bin/go", "-C", "lib", "test"], "unknown"),
        (["go", "--C", "lib", "test"], "unknown"),
        (["go", "--C=lib", "test"], "unknown"),
        (["go1.26.8", "test"], "unknown"),
        (["cargo", "+nightly", "--locked", "test"], "unknown"),
        (["cargo", "--config", "net.offline=true", "t"], "unknown"),
        (["pytest", "-qs", "-k", "test", "tests/go"], "ok"),
        (["pytest", "tests/go", "test"], "ok"),
        (["go", "run", "./cmd/check", "test"], "ok"),
        (["go"], "ok"),
    ],
    ids=" ".join,
)
def test_only_a_go_or_cargo_test_command_is_held_for_empty_suites(
    repo, monkeypatch, argv, status
):
    """Another runner may print the output of an inner go or cargo command."""
    assert run_as(monkeypatch, repo, argv, GO_NO_FILES + "1 passed\n") == status


@pytest.mark.parametrize(
    "output",
    [
        pytest.param(GO_RAN + GO_EMPTY, id="go"),
        pytest.param(CARGO_LONG + CARGO_EMPTY, id="cargo"),
    ],
)
def test_suites_that_ran_do_not_excuse_a_failed_or_killed_run(repo, output):
    commands = [printing(repo, output, 1), printing(repo, output, 137)]
    code, report = run_gate(repo, make_spec(repo, test_commands=commands))

    assert (code, report["status"]) == (1, "fail")
    assert statuses(report)["test:1"] == "fail"
    assert statuses(report)["test:2"] == "unknown"


def test_empty_cargo_doctests_do_not_hide_a_nonempty_suite(repo):
    command = [sys.executable, "-c", "print('running 1 test\\nrunning 0 tests')"]

    code, report = run_gate(repo, make_spec(repo, test_commands=[command]))

    assert (code, report["status"]) == (0, "clear")


def test_tests_that_change_the_repository_fail(repo):
    write = [sys.executable, "-c", "open('left.txt', 'w').close(); print('1 passed')"]
    code, report = run_gate(repo, make_spec(repo, test_commands=[write]))
    assert code == 1
    assert statuses(report)["tree_after_tests"] == "fail"

    (repo / "left.txt").unlink()
    switch = [
        sys.executable,
        "-c",
        "import subprocess as s; s.run(['git', 'checkout', '-qb', 'x'], check=True);"
        "print('1 passed')",
    ]
    code, report = run_gate(repo, make_spec(repo, test_commands=[switch]))
    assert code == 1
    assert statuses(report)["head_after_tests"] == "fail"


def test_arguments_reach_the_program_without_shell_expansion(repo, tmp_path):
    marker = tmp_path / "expanded"
    hostile = ["$(echo x)", "; exit 1", f"> {marker}", "%PATH%", "a && b"]
    echo = [sys.executable, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))"]

    code, report = run_gate(repo, make_spec(repo, test_commands=[[*echo, *hostile]]))
    test = next(c for c in report["checks"] if c["check"] == "test:1")

    assert code == 0
    assert json.loads(test["stdout_tail"]) == hostile
    assert not marker.exists()


def connect_then_hang(port: int) -> list[str]:
    """Return a command whose child holds a loopback connection until it dies."""
    child = (
        "import socket, time;"
        f"s = socket.create_connection(('127.0.0.1', {port})); time.sleep(300)"
    )
    parent = (
        f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
    )
    return [sys.executable, "-c", parent]


def test_timeout_is_unknown_and_kills_the_whole_process_tree(repo):
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(30)
        command = connect_then_hang(server.getsockname()[1])
        started = time.monotonic()
        code, report = run_gate(
            repo, make_spec(repo, test_commands=[command], timeout_seconds=8)
        )
        assert time.monotonic() - started < 45
        connection, _ = server.accept()
        with connection:
            connection.settimeout(20)
            try:
                received = connection.recv(1)
            except ConnectionError:
                received = b""

    assert received == b""
    assert (code, report["status"]) == (2, "unknown")
    assert statuses(report)["test:1"] == "unknown"


@pytest.mark.skipif(os.name != "posix", reason="Windows cannot deliver SIGTERM")
def test_terminated_gate_reports_nothing_clear_and_stops_its_tests(repo):
    with socket.create_server(("127.0.0.1", 0)) as server:
        server.settimeout(30)
        spec = make_spec(
            repo, test_commands=[connect_then_hang(server.getsockname()[1])]
        )
        with subprocess.Popen(
            [sys.executable, "-I", str(GATE), "--repo", str(repo), "-"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            env=gate_env(),
        ) as gate:
            gate.stdin.write(json.dumps(spec).encode())
            gate.stdin.close()
            connection, _ = server.accept()
            gate.send_signal(signal.SIGTERM)
            assert gate.wait(timeout=20) == 2
            assert gate.stdout.read() == b""
        with connection:
            connection.settimeout(20)
            assert connection.recv(1) == b""


@pytest.mark.parametrize(
    "change",
    [
        {"base_branch": ""},
        {"lanes": None},
        {"lanes": [{"lane": "SL-1", "commit": "HEAD"}]},
        {"lanes": [{"lane": "SL-1", "commit": "--all"}]},
        {"contracts": [{"id": "IF-0", "file": "auth.py"}]},
        {"contracts": [{"id": "IF-0", "file": "auth.py", "signature": " "}]},
        {"test_commands": ["pytest tests"]},
        {"test_commands": [[]]},
        {"acceptance_criteria": "Users can log in"},
        {"timeout_seconds": 0},
        {"timeout_seconds": True},
    ],
    ids=repr,
)
def test_malformed_field_is_unknown(repo, change):
    code, report = run_gate(repo, make_spec(repo, **change))

    assert (code, report["status"]) == (2, "unknown")
    assert statuses(report) == {"input": "unknown"}


@pytest.mark.parametrize("text", ["", "not json", "[]", "{}"])
def test_unusable_input_still_prints_an_unknown_report(repo, text):
    code, report = run_gate(repo, text)

    assert (code, report["status"]) == (2, "unknown")


def test_empty_lists_and_missing_repository_are_unknown(repo, tmp_path):
    code, report = run_gate(repo, make_spec(repo, lanes=[], acceptance_criteria=[]))
    assert code == 2
    assert statuses(report)["lanes"] == "unknown"
    assert statuses(report)["acceptance_criteria"] == "unknown"

    empty = tmp_path / "not-a-repo"
    empty.mkdir()
    code, report = run_gate(empty, make_spec(repo))
    assert (code, statuses(report)) == (2, {"repository": "unknown"})
