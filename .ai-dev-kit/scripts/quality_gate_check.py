#!/usr/bin/env python3
"""Run the mechanical part of the phase quality gate and print a JSON report.

Usage: quality_gate_check.py [--repo DIR] SPEC   (SPEC is a JSON file, or - for stdin)

All spec keys are required except ``timeout_seconds`` (per command, default 600):

    {"base_branch": "main",
     "lanes": [{"lane": "SL-1", "commit": "<merged commit SHA>"}],
     "contracts": [{"id": "IF-0-P1", "file": "src/a.py", "signature": "def f("}],
     "test_commands": [["pytest", "tests/integration"]],
     "acceptance_criteria": ["Duplicate email returns 409"],
     "timeout_seconds": 600}

``status`` is ``clear`` (exit 0), ``fail`` (exit 1) or ``unknown`` (exit 2). Anything
that could not be proven is ``unknown``. ``clear`` is not an approval: the items in
``needs_judgment`` still need a reviewer. Test commands are argument lists supplied by
the caller and never pass through a shell. This script changes nothing itself.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time

OK, FAIL, UNKNOWN = "ok", "fail", "unknown"
EXIT_CODES = {"clear": 0, "fail": 1, "unknown": 2}
GIT_TIMEOUT = 60
MAX_TIMEOUT = 7200
TAIL_BYTES = 8000
KILLED_CODES = (130, 137, 143)  # 128 + SIGINT, SIGKILL, SIGTERM from a wrapper
TEST_RUNNERS = re.compile(r"(?:pytest|py\.test|unittest)(?:\.exe)?", re.IGNORECASE)
NO_TESTS = re.compile(
    r"\b(?:no tests ran|ran 0 tests|no tests (?:were )?found|collected 0 items)\b",
    re.IGNORECASE,
)
# Go installs extra versions as go1.26.8 and so on.
SUITE_RUNNERS = re.compile(r"(?:go(?:\d[\w.]*)?|cargo)(?:\.exe)?", re.IGNORECASE)
VALUE_OPTIONS = {"-C", "--C", "-Z", "--color", "--config"}  # before the subcommand
# Go and Cargo report each package or target on its own line, so one run can hold
# both kinds. These match from the start of a line.
GO_PACKAGE = rb"ok[ \t]+\S+[ \t]+(?:[\d.]+s|\(cached\))"
SUITE_RAN = re.compile(
    rb"running [1-9]\d* tests?\b|" + GO_PACKAGE + rb"(?!.*\[no tests to run\])"
)
GO_WARNING = b"testing: warning: no tests to run"
SUITE_EMPTY = re.compile(
    rb"running 0 tests\b|"
    + GO_PACKAGE
    + rb".*\[no tests to run\]|\?[ \t]+\S+[ \t]+\[no test files\]"
    + rb"|\t\S+\t+coverage: 0\.0% of statements"  # -cover, no test files
)


class SpecError(ValueError):
    """The gate input is missing or malformed."""


def is_text(value):
    return isinstance(value, str) and bool(value.strip()) and "\0" not in value


def is_record(value, keys):
    return isinstance(value, dict) and all(is_text(value.get(key)) for key in keys)


def is_argv(value):
    return (
        isinstance(value, list)
        and bool(value)
        and is_text(value[0])
        and all(isinstance(arg, str) and "\0" not in arg for arg in value)
    )


def load_spec(text):
    try:
        spec = json.loads(text)
    except (ValueError, RecursionError) as error:
        raise SpecError(f"input is not valid JSON: {error}") from error
    if not isinstance(spec, dict):
        raise SpecError("input must be a JSON object")
    if not is_text(spec.get("base_branch")):
        raise SpecError("base_branch must be a non-empty string")
    rules = {
        "lanes": (
            lambda v: is_record(v, ("lane", "commit"))
            and re.fullmatch(r"[0-9a-fA-F]{7,64}", v["commit"]),
            "objects with a lane and a hexadecimal commit SHA",
        ),
        "contracts": (
            lambda v: is_record(v, ("id", "file", "signature")),
            "objects with non-empty id, file and signature",
        ),
        "test_commands": (is_argv, "argument arrays, not command strings"),
        "acceptance_criteria": (is_text, "non-empty strings"),
    }
    for key, (valid, expected) in rules.items():
        values = spec.get(key)
        if not isinstance(values, list) or not all(valid(v) for v in values):
            raise SpecError(f"{key} must be a list of {expected}")
    timeout = spec.setdefault("timeout_seconds", 600)
    if type(timeout) is not int or not 1 <= timeout <= MAX_TIMEOUT:
        raise SpecError(f"timeout_seconds must be an integer from 1 to {MAX_TIMEOUT}")
    return spec


def git(repo, *args):
    """Return (exit code, stdout bytes); the exit code is None if git did not finish."""
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    command = ["git", "-c", "core.fsmonitor=false", "-C", repo, *args]
    try:
        done = subprocess.run(
            command,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None, b""
    return done.returncode, done.stdout


def git_text(repo, *args):
    """Remove trailing line endings, preserving porcelain status columns."""
    code, output = git(repo, *args)
    return output.decode("utf-8", "replace").rstrip("\r\n") if code == 0 else None


def result(name, status, detail, **evidence):
    return {"check": name, "status": status, "detail": detail, **evidence}


def check_tree(name, repo):
    output = git_text(
        repo,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--ignore-submodules=none",
    )
    if output is None:
        return result(name, UNKNOWN, "git status failed")
    if output:
        entries = output.splitlines()
        detail = f"{len(entries)} uncommitted change(s)"
        return result(name, FAIL, detail, entries=entries[:20])
    return result(name, OK, "clean")


def check_branch(repo, expected):
    branch = git_text(repo, "branch", "--show-current")
    if branch is None:
        return result("branch", UNKNOWN, "could not read the current branch")
    detail = f"on {branch or 'a detached HEAD'}, expected {expected}"
    return result("branch", OK if branch == expected else FAIL, detail)


def check_lane(repo, head, lane):
    name = f"lane:{lane['lane']}"
    code, _ = git(repo, "merge-base", "--is-ancestor", lane["commit"], head)
    if code == 0:
        return result(name, OK, f"{lane['commit']} is merged")
    if code == 1:
        return result(name, FAIL, f"{lane['commit']} is not merged")
    return result(name, UNKNOWN, f"could not resolve {lane['commit']}")


def check_contract(repo, head, contract):
    # Read the committed blob, so ignored or out-of-repo files never count.
    name, path = f"contract:{contract['id']}", contract["file"]
    if any(part in ("", ".", "..") for part in path.split("/")):
        return result(name, FAIL, f"invalid repository path: {path}")
    code, entry = git(repo, "--literal-pathspecs", "ls-tree", "-z", head, "--", path)
    if code != 0:
        return result(name, UNKNOWN, f"could not inspect {path}")
    if not entry.startswith((b"100644 blob ", b"100755 blob ")):
        return result(name, FAIL, f"{path} is not a file in the commit")
    oid = entry.partition(b"\t")[0].split()[-1].decode("ascii")
    code, blob = git(repo, "cat-file", "blob", oid)
    if code != 0:
        return result(name, UNKNOWN, f"could not read {path}")
    text = blob.decode("utf-8", "replace").replace("\r\n", "\n")
    if contract["signature"].replace("\r\n", "\n") not in text:
        return result(name, FAIL, f"signature not found in {path}")
    return result(name, OK, f"literal signature found in {path}")


def kill_tree(process):
    try:
        if os.name == "posix":
            os.killpg(process.pid, signal.SIGKILL)
        else:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=30,
                check=False,
            )
    except (OSError, subprocess.TimeoutExpired):
        pass
    process.kill()
    process.wait()


def tail(stream):
    size = stream.seek(0, os.SEEK_END)
    stream.seek(max(0, size - TAIL_BYTES))
    text = stream.read().decode("utf-8", "replace")
    cut = size - TAIL_BYTES
    return f"[first {cut} bytes cut]{text}" if cut > 0 else text


def output_lines(stream):
    """Yield (package, line) for each whole line; package is None without -json.

    go test -json can split one line over several events and mix packages.
    A cut-off last line is dropped, because it may have lost a marker.
    """
    partial = {}
    remaining = stream.seek(0, os.SEEK_END)  # a surviving process may still write
    stream.seek(0)
    while line := stream.readline(remaining):
        remaining -= len(line)
        event = None
        if line.startswith(b"{"):
            try:
                event = json.loads(line)
            except (ValueError, RecursionError):
                pass
        if isinstance(event, dict) and isinstance(event.get("Output"), str):
            package = str(event.get("Package"))
            key = (package, str(event.get("Test")))
            parts = partial.setdefault(key, [])
            parts.append(event["Output"].encode("utf-8", "surrogatepass"))
            if parts[-1].endswith(b"\n"):
                yield package, b"".join(parts)
                del partial[key]
        elif line.endswith(b"\n"):
            yield None, line


def scan_suites(stream):
    """Return whether Go or Cargo reported (a suite that ran, an empty suite).

    Reads past the tail, which can lose either kind of line. The plain "ok" line
    of a package that warned it had no tests to run is no proof that any ran.
    """
    empty = False
    warned = set()
    for package, line in output_lines(stream):
        if GO_WARNING in line:  # may follow text that lacked a newline
            warned.add(package)
            empty = True
        elif SUITE_RAN.match(line):
            if package not in warned:
                return True, empty
            warned.discard(package)
        elif SUITE_EMPTY.match(line):
            warned.discard(package)
            empty = True
    return False, empty


def runs_suites(argv):
    """Return whether argv is a go test or cargo test command."""
    if not SUITE_RUNNERS.fullmatch(os.path.basename(argv[0])):
        return False
    options = iter(argv[1:])
    for option in options:
        if option in VALUE_OPTIONS:
            next(options, None)
        elif not option.startswith(("-", "+")):  # +toolchain
            return option in {"test", "t"}
    return False


def judge_test(argv, code, output, suites):
    """Map an exit code to (status, detail); a None code means it timed out."""
    if code is None:
        return UNKNOWN, "timed out and was killed"
    if code < 0 or code in KILLED_CODES:
        return UNKNOWN, f"killed before finishing (exit {code})"
    if code == 5 and any(TEST_RUNNERS.fullmatch(os.path.basename(a)) for a in argv):
        return UNKNOWN, "no tests were collected"
    if code != 0:
        return FAIL, f"exited {code}"
    if not output.strip():
        return UNKNOWN, "exited 0 without output, so nothing shows that tests ran"
    if NO_TESTS.search(output):
        return UNKNOWN, "exited 0 but reported that no tests ran"
    ran, empty = suites
    in_tail = re.search(r"(?m)^running 0 tests\b|(?i:\bno tests to run\b)", output)
    # Another runner may print the output of an inner go or cargo command.
    if not ran and (in_tail or (empty and runs_suites(argv))):
        return UNKNOWN, "only empty test suites were reported"
    return OK, "exited 0"


def run_test(name, argv, repo, timeout):
    if os.name == "nt" and argv[0].rstrip(" .").lower().endswith((".bat", ".cmd")):
        detail = "batch files always run through a shell; name the real executable"
        return result(name, UNKNOWN, detail, argv=argv)
    # Files, not pipes: a surviving grandchild could hold a pipe open after a timeout.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
        started = time.monotonic()
        try:
            process = subprocess.Popen(
                argv,
                cwd=repo,
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=os.name == "posix",
            )
        except (OSError, ValueError) as error:
            return result(name, UNKNOWN, f"could not start: {error}", argv=argv)
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            code = None
        finally:
            if process.returncode is None:
                kill_tree(process)
        evidence = {
            "argv": argv,
            "exit_code": code,
            "seconds": round(time.monotonic() - started, 1),
            "stdout_tail": tail(stdout),
            "stderr_tail": tail(stderr),
        }
        streams = (stdout, stderr) if code == 0 else ()
        suites = [any(seen) for seen in zip(*map(scan_suites, streams))]
    output = f"{evidence['stdout_tail']}\n{evidence['stderr_tail']}"
    status, detail = judge_test(argv, code, output, suites or (False, False))
    return result(name, status, detail, **evidence)


def check_unmoved(repo, branch, head):
    now = (
        git_text(repo, "branch", "--show-current"),
        git_text(repo, "rev-parse", "--verify", "HEAD^{commit}"),
    )
    if None in now:
        return result("head_after_tests", UNKNOWN, "could not read HEAD")
    if now != (branch, head):
        return result("head_after_tests", FAIL, "tests moved HEAD or changed branch")
    return result("head_after_tests", OK, "unchanged")


def run_checks(spec, start):
    """Return (repo root, head, checks)."""
    repo = git_text(start, "rev-parse", "--show-toplevel")
    head = repo and git_text(repo, "rev-parse", "--verify", "HEAD^{commit}")
    if not head:
        return repo, None, [result("repository", UNKNOWN, "no readable git commit")]

    checks = [
        check_branch(repo, spec["base_branch"]),
        check_tree("tree_before_tests", repo),
        *(check_lane(repo, head, lane) for lane in spec["lanes"]),
    ]
    if not spec["lanes"]:
        checks.append(result("lanes", UNKNOWN, "no lane commits supplied"))
    ready = all(check["status"] == OK for check in checks)

    checks += [check_contract(repo, head, item) for item in spec["contracts"]]
    if not spec["acceptance_criteria"]:
        checks.append(result("acceptance_criteria", UNKNOWN, "none supplied"))
    if not spec["test_commands"]:
        checks.append(result("tests", UNKNOWN, "no approved test commands supplied"))
    elif not ready:
        detail = "not run: the branch, tree or lane checks did not succeed"
        checks.append(result("tests", UNKNOWN, detail))
    else:
        for number, argv in enumerate(spec["test_commands"], 1):
            name = f"test:{number}"
            checks.append(run_test(name, argv, repo, spec["timeout_seconds"]))
        checks.append(check_tree("tree_after_tests", repo))
        checks.append(check_unmoved(repo, spec["base_branch"], head))
    return repo, head, checks


def build_report(text, start):
    try:
        spec = load_spec(text)
    except SpecError as error:
        checks = [result("input", UNKNOWN, str(error))]
        return {"status": "unknown", "checks": checks, "needs_judgment": []}
    repo, head, checks = run_checks(spec, start)
    statuses = {check["status"] for check in checks}
    status = "clear" if statuses == {OK} else "unknown"
    if FAIL in statuses:
        status = "fail"
    contracts = [f"Contract semantics: {item['id']}" for item in spec["contracts"]]
    return {
        "status": status,
        "repo": repo,
        "base_branch": spec["base_branch"],
        "head": head,
        "checks": checks,
        "needs_judgment": [
            *(f"Acceptance criterion: {item}" for item in spec["acceptance_criteria"]),
            *(contracts or ["Confirm that the phase defines no contracts"]),
            "Confirm from the output that the intended tests ran and were not skipped",
        ],
    }


def stop(_signum, _frame):
    # Unwinds through run_test, which kills the running test's process tree.
    raise SystemExit(EXIT_CODES["unknown"])


def main():
    parser = argparse.ArgumentParser(description="Mechanical quality-gate checks.")
    parser.add_argument("spec", help="JSON spec file, or - for stdin")
    parser.add_argument("--repo", default=".", help="directory inside the repository")
    args = parser.parse_args()
    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    try:
        if args.spec == "-":
            raw = sys.stdin.buffer.read()
        else:
            with open(args.spec, "rb") as stream:
                raw = stream.read()
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        print(f"could not read the spec: {error}", file=sys.stderr)
        text = ""
    report = build_report(text, args.repo)
    print(json.dumps(report, indent=2))
    return EXIT_CODES[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
