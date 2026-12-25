"""Routing, aggregate-result and workflow topology contracts for #647."""

from __future__ import annotations

import ast
import copy
import importlib.util
import json
import os
import py_compile
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look up the defining module while evaluating annotations.
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(sys.modules, name, module)
        spec.loader.exec_module(module)
    return module


changes = load_script("ci_changes")
gate = load_script("ci_gate")
run_platform_core = load_script("run_platform_core")
POLICIES = {
    "test_release_hygiene_policy.py",
    "test_workflow_permissions_policy.py",
    "test_lint_path_policy.py",
    "test_type_gate_policy.py",
    "test_scratch_root_policy.py",
    "test_hygiene_reachability.py",
    "test_repo_hygiene.py",
    "test_ci_scope_policy.py",
    "test_ci_nightly_policy.py",
}


def workflow(name="ci.yml"):
    return yaml.safe_load(
        (ROOT / ".github/workflows" / name).read_text(encoding="utf-8")
    )


@pytest.mark.parametrize(
    "path",
    [
        "chunker/x.py",
        "cli/a",
        "tests/a",
        "spec_tests/a",
        "scripts/a",
        "tools/a",
        "grammars/a",
        "packages/a",
        "examples/a",
        "api/a",
        "config/a",
        "templates/a",
        "generated/a",
        "artifacts/a",
        "benchmarks/a",
        "packaging/a",
        "conda/a",
        "homebrew/a",
        ".github/workflows/ci.yml",
        "pyproject.toml",
        "uv.lock",
        ".python-version",
        "requirements-build.txt",
        "MANIFEST.in",
        "Dockerfile.dev",
        ".chunkerrc.json",
        ".pre-commit-config.yaml",
        "treesitter-chunker.rb",
        "new/thing.md",
        ".hidden",
        "CHANGELOG.md",
        "docs/sphinx/index.rst",
        "docs/language-coverage.json",
        "docs/development/mypy-baseline.txt",
        "docs/interface-boundary-spec.md",
        "plans/hygiene-reachability-audit.txt",
        "specs/schema.json",
        "docs/config.py",
        "scripts/ci_changes.py",
        "scripts/ci_gate.py",
        "DOCS/index.md",
        "docs/a.MD",
    ],
)
def test_code_paths(path):
    assert changes.classify([("M", path)])["code"] == "true"
    assert changes.classify([("M", path)])["docs"] == "true"


@pytest.mark.parametrize(
    ("path", "docs"),
    [
        ("README.md", True),
        ("CONTRIBUTING.md", True),
        ("CODE_REVIEW_X.md", True),
        ("mkdocs.yml", True),
        ("docs/index.md", True),
        ("docs/deep/a.rst", True),
        ("docs/a.txt", True),
        ("docs/a.png", True),
        ("docs/a.jpg", True),
        ("docs/a.jpeg", True),
        ("docs/a.svg", True),
        ("docs/a.gif", True),
        ("docs/a.webp", True),
        ("docs/a.css", True),
        ("plans/a.md", False),
        ("specs/nested/a.md", False),
        ("docs/你好 a\nb.md", True),
    ],
)
def test_light_paths(path, docs):
    result = changes.classify([("M", path)])
    assert result["code"] == "false"
    assert result["docs"] == str(docs).lower()
    assert result["policy"] == "true"


def test_deleted_inputs_and_union():
    for path in changes.BUILD_INPUT_ROOT_FILES:
        assert changes.classify([("D", path)])["code"] == "true"
    assert changes.classify([])["docs"] == "false"
    assert changes.classify([("M", "docs/a.md"), ("M", "plans/a.md")])["docs"] == "true"
    assert (
        changes.classify([("D", "chunker/x.py"), ("A", "docs/x.md")])["code"] == "true"
    )
    assert (
        changes.classify([("M", f"docs/{i}.md") for i in range(401)])["code"] == "false"
    )
    assert (
        changes.classify(
            [("M", f"docs/{i}.md") for i in range(401)] + [("M", "unknown/x")]
        )["code"]
        == "true"
    )


def test_build_input_inventory():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    names = set()
    for field in ("readme", "license"):
        value = project.get(field)
        if isinstance(value, dict):
            value = value.get("file")
        if isinstance(value, str) and (ROOT / value).is_file():
            names.add(value)
    for pattern in project.get("license-files", []):
        names.update(
            p.name for p in ROOT.glob(pattern) if p.is_file() and p.parent == ROOT
        )
    for line in (ROOT / "MANIFEST.in").read_text().splitlines():
        if line.startswith("include "):
            for pattern in line.split()[1:]:
                if "/" not in pattern:
                    names.update(p.name for p in ROOT.glob(pattern) if p.is_file())
    assert names <= changes.BUILD_INPUT_ROOT_FILES


ALL_PR_LANES = {
    "schema": "1",
    "code": "true",
    "docs": "true",
    "policy": "true",
    "full": "false",
}


@pytest.mark.parametrize(
    "raw",
    [
        b"M\0a",
        b"M\0",
        b"M\0\0",
        b"\xff\0a\0",
        b"R100\0a\0b\0",
        b"C100\0a\0b\0",
        b"R100\0a\0",
        b"C100\0a\0",
        b"M\0../a\0",
        b"M\0/\xff.md\0",
        b"M\0docs//\xff.md\0",
        b"M\0docs/./\xff.md\0",
        b"M\0docs/../\xff.md\0",
    ],
)
def test_malformed_diff(raw):
    with pytest.raises(ValueError):
        changes.parse_diff(raw)


@pytest.mark.parametrize("bad", [b"X\0a\0", b"A\0../a\0"])
@pytest.mark.parametrize("bad_first", [True, False])
def test_byte_path_cannot_mask_invalid_record(bad, bad_first):
    valid = b"M\0docs/\xff.md\0"
    with pytest.raises(ValueError):
        changes.parse_diff(bad + valid if bad_first else valid + bad)


@pytest.mark.parametrize(
    ("status", "path"),
    [
        (b"A", b"name-\xff.md"),
        (b"M", b"docs/\xc3\xa9-\x80.png"),
        (b"D", b"plans/\xe2\x82.md"),
        (b"T", b"specs/\xfe.md"),
        (b"A", b"name-\xff.py"),
    ],
)
def test_byte_paths_require_all_pr_lanes(status, path):
    parsed = changes.parse_diff(status + b"\0" + path + b"\0")
    [(parsed_status, parsed_path)] = parsed
    assert parsed_status == status.decode("ascii")
    assert parsed_path.encode("utf-8", "surrogateescape") == path
    assert changes.classify(parsed) == ALL_PR_LANES


@pytest.mark.parametrize(
    "raw",
    [
        b"D\0docs/old.md\0A\0docs/new-\xff.md\0",
        b"D\0docs/old-\xff.md\0A\0docs/new.md\0",
    ],
)
def test_byte_path_in_move_runs_all_pr_lanes(raw):
    assert changes.classify(changes.parse_diff(raw)) == ALL_PR_LANES


def test_nul_diff():
    path = "docs/é\ufffd\r\nx.md"
    parsed = changes.parse_diff(("D\0notes.md\0A\0" + path + "\0").encode("utf-8"))
    assert parsed == [("D", "notes.md"), ("A", path)]
    assert changes.classify(parsed) == {**ALL_PR_LANES, "code": "false"}


def git(repo, *args):
    return subprocess.check_output(["git", "-C", str(repo), *args]).decode().strip()


def test_real_pr_byte_path(tmp_path, monkeypatch):
    repo = tmp_path
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "fixture@example.test")
    git(repo, "config", "user.name", "fixture")
    git(repo, "commit", "--allow-empty", "-m", "base")
    base = git(repo, "rev-parse", "HEAD")
    git(repo, "switch", "-c", "byte-path")

    # Populate the index directly so the host filesystem never sees the name.
    cmd = ["git", "-C", str(repo)]
    blob = subprocess.check_output([*cmd, "hash-object", "-w", "--stdin"], input=b"doc")
    path = b"docs/name-\xff.md"
    subprocess.run(
        [*cmd, "update-index", "-z", "--index-info"],
        input=b"100644 " + blob.strip() + b"\t" + path + b"\0",
        check=True,
    )
    git(repo, "commit", "--quiet", "-m", "add byte path")
    head = git(repo, "rev-parse", "HEAD")
    raw = subprocess.check_output(
        [*cmd, "diff", "--no-renames", "--name-status", "-z", base, head, "--"]
    )
    assert raw == b"A\0" + path + b"\0"

    monkeypatch.chdir(repo)
    monkeypatch.setattr(changes, "repo_url", lambda _repo: str(repo))
    event = {
        "repository": {"default_branch": "main"},
        "pull_request": {
            "base": {"sha": base, "ref": "main", "repo": {}},
            "head": {"sha": head, "repo": {}},
        },
    }
    assert changes.detect("pull_request", event) == ALL_PR_LANES


def test_real_pr_graph_and_force_push(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "fixture@example.test")
    git(repo, "config", "user.name", "fixture")

    def commit(path, text):
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        git(repo, "add", ".")
        git(repo, "commit", "-m", "fixture")
        return git(repo, "rev-parse", "HEAD")

    base = commit("README.md", "base")
    git(repo, "switch", "-c", "parent")
    parent = commit("chunker/x.py", "code")
    git(repo, "switch", "-c", "child")
    head = commit("docs/index.md", "docs")
    monkeypatch.chdir(repo)
    monkeypatch.setattr(changes, "repo_url", lambda _repo: str(repo))
    event = {
        "repository": {"default_branch": "main"},
        "pull_request": {
            "base": {"sha": parent, "ref": "parent", "repo": {}},
            "head": {"sha": head, "repo": {}},
        },
    }
    assert changes.detect("pull_request", event)["code"] == "true"
    # Retargeting must preserve classification even without an edited-event run.
    event["pull_request"]["base"].update(sha=base, ref="main")
    assert changes.detect("pull_request", event)["code"] == "true"
    git(repo, "switch", "-c", "control", base)
    control = commit("docs/index.md", "control")
    event["pull_request"]["head"]["sha"] = control
    event["before"] = head  # never use old head / last push
    routed = changes.detect("pull_request", event)
    assert (routed["code"], routed["docs"]) == ("false", "true")
    event["repository"]["default_branch"] = "unreachable"
    with pytest.raises(subprocess.CalledProcessError):
        changes.detect("pull_request", event)
    event["pull_request"]["head"]["sha"] = "bad"
    with pytest.raises(ValueError):
        changes.detect("pull_request", event)


def test_non_default_base_diff_joins_the_union(tmp_path, monkeypatch):
    """A1 step 2: code that reaches the head only through newer main counts.

    The head merged a main that gained code after its non-default base
    branched. Against the main tip the PR is docs-only; against its own base
    it carries that code, so the union must route to code.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.email", "fixture@example.test")
    git(repo, "config", "user.name", "fixture")

    def commit(path, text):
        target = repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        git(repo, "add", ".")
        git(repo, "commit", "-m", "fixture")
        return git(repo, "rev-parse", "HEAD")

    commit("README.md", "base")
    git(repo, "switch", "-c", "older")
    older = commit("docs/older.md", "older docs")
    git(repo, "switch", "main")
    commit("chunker/x.py", "code on main")
    git(repo, "switch", "-c", "child", "older")
    git(repo, "merge", "--no-edit", "main")
    head = commit("docs/index.md", "docs")
    monkeypatch.chdir(repo)
    monkeypatch.setattr(changes, "repo_url", lambda _repo: str(repo))
    event = {
        "repository": {"default_branch": "main"},
        "pull_request": {
            "base": {"sha": older, "ref": "older", "repo": {}},
            "head": {"sha": head, "repo": {}},
        },
    }
    assert changes.detect("pull_request", event)["code"] == "true"


@pytest.fixture
def pr_event():
    return {
        "repository": {"default_branch": "main"},
        "pull_request": {
            "base": {
                "sha": "a" * 40,
                "ref": "main",
                "repo": {"full_name": "org/base"},
            },
            "head": {"sha": "b" * 40, "repo": {"full_name": "fork/head"}},
        },
    }


def test_deleted_head_fork_fails_changes_without_outputs(tmp_path, pr_event):
    pr_event["pull_request"]["head"]["repo"] = None
    event_path = tmp_path / "event.json"
    event_path.write_bytes(json.dumps(pr_event).encode("utf-8"))
    output_path = tmp_path / "output"
    summary_path = tmp_path / "summary"
    output_seed = b"seeded-output=1\n"
    summary_seed = b"seeded summary\n"
    output_path.write_bytes(output_seed)
    summary_path.write_bytes(summary_seed)

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/ci_changes.py")],
        cwd=tmp_path,
        env={
            **os.environ,
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_EVENT_PATH": str(event_path),
            "GITHUB_OUTPUT": str(output_path),
            "GITHUB_STEP_SUMMARY": str(summary_path),
            "GIT_ALLOW_PROTOCOL": "",
            "PYTHON_COLORS": "0",
        },
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="backslashreplace",
        check=False,
    )

    assert result.returncode != 0
    assert result.stdout == ""
    assert output_path.read_bytes() == output_seed
    assert summary_path.read_bytes() == summary_seed
    assert result.stderr.splitlines()[-1] == (
        "ValueError: The PR head repository no longer exists. "
        "Open a new PR from a live branch."
    )


def _drop_head_repo(head):
    del head["repo"]


def _empty_head_repo(head):
    head["repo"] = {}


def _bad_head_repo_name(head):
    head["repo"] = {"full_name": "bad name"}


@pytest.mark.parametrize(
    ("mutate", "error", "args"),
    [
        (_drop_head_repo, KeyError, ("repo",)),
        (_empty_head_repo, KeyError, ("full_name",)),
        (_bad_head_repo_name, ValueError, ("invalid repository",)),
    ],
)
def test_malformed_pr_repository_is_not_a_deleted_fork(
    monkeypatch, pr_event, mutate, error, args
):
    mutate(pr_event["pull_request"]["head"])
    monkeypatch.setattr(changes, "fetch_object", lambda _url, _sha: None)
    with pytest.raises(error) as caught:
        changes.detect("pull_request", pr_event)
    assert type(caught.value) is error
    assert caught.value.args == args


def test_live_pr_fetches_head_sha_from_fork(monkeypatch, pr_event):
    class HeadFetchStopError(Exception):
        pass

    calls = []

    def fetch_object(url, sha):
        calls.append((url, sha))
        if len(calls) == 2:
            raise HeadFetchStopError

    monkeypatch.setattr(changes, "fetch_object", fetch_object)
    with pytest.raises(HeadFetchStopError):
        changes.pr_changes(pr_event)
    assert calls == [
        ("https://github.com/org/base.git", "a" * 40),
        ("https://github.com/fork/head.git", "b" * 40),
    ]


@pytest.mark.parametrize(
    ("event", "full"),
    [
        ("schedule", "true"),
        ("workflow_dispatch", "true"),
        ("merge_group", "false"),
        ("push", "false"),
    ],
)
def test_full_events(event, full):
    result = changes.detect(event, {})
    assert result == {
        "schema": "1",
        "code": "true",
        "docs": "true",
        "policy": "true",
        "full": full,
    }


def test_only_schedule_can_route_to_verified_full_evidence():
    receipt = {"run_id": 123}
    scheduled = changes.detect("schedule", {}, receipt)
    assert scheduled == {**ALL_PR_LANES, "reuse": '{"run_id": 123}'}
    for event in ("workflow_dispatch", "merge_group", "push"):
        assert changes.detect(event, {}, receipt) == changes.detect(event, {})


def needs(code="true", docs="true", full="false"):
    data = {job: {"result": "success"} for job in gate.JOBS}
    data["nightly-decision"]["result"] = "skipped"
    data["changes"]["outputs"] = {
        "schema": "1",
        "code": code,
        "docs": docs,
        "policy": "true",
        "full": full,
    }
    return data


@pytest.mark.parametrize("phase", ["A", "C"])
@pytest.mark.parametrize("job", sorted(gate.JOBS))
@pytest.mark.parametrize("result", ["failure", "cancelled", "unknown", "", None])
def test_gate_rejects_nonpassing_results(phase, job, result):
    data = needs()
    data[job]["result"] = result
    assert not gate.evaluate(data, "pull_request", phase)[0]


def test_gate_skip_contract_and_mutations():
    data = needs("false", "false")
    for job in ("test", "platform", "controlled-linux", "docs"):
        data[job]["result"] = "skipped"
    assert gate.evaluate(data, "pull_request", "C")[0]
    assert not gate.evaluate(data, "pull_request", "A")[0]
    for job in ("policy", "changes"):
        bad = copy.deepcopy(data)
        bad[job]["result"] = "skipped"
        assert not gate.evaluate(bad, "pull_request", "C")[0]
    # Docs-only: heavy lanes may skip, but the required docs lane may not.
    docs_only = needs("false", "true")
    for job in ("test", "platform", "controlled-linux"):
        docs_only[job]["result"] = "skipped"
    assert gate.evaluate(docs_only, "pull_request", "C")[0]
    assert not gate.evaluate(docs_only, "pull_request", "A")[0]
    bad = copy.deepcopy(docs_only)
    bad["docs"]["result"] = "skipped"
    assert not gate.evaluate(bad, "pull_request", "C")[0]
    # Merge-queue runs need every lane; push runs no longer exist in phase C.
    assert gate.evaluate(needs(), "merge_group", "C")[0]
    assert not gate.evaluate(docs_only, "merge_group", "C")[0]
    assert gate.evaluate(needs(), "push", "A")[0]
    assert not gate.evaluate(needs(), "push", "C")[0]
    for flag in ("schema", "policy", "code", "docs", "full"):
        bad = needs()
        del bad["changes"]["outputs"][flag]
        assert not gate.evaluate(bad, "pull_request", "A")[0]
    for job in gate.JOBS:
        bad = needs()
        del bad[job]
        assert not gate.evaluate(bad, "pull_request", "A")[0]
    assert not gate.evaluate(needs("true", "false"), "pull_request", "C")[0]
    assert not gate.evaluate(needs(full="true"), "pull_request", "C")[0]
    assert not gate.evaluate(needs(), "workflow_dispatch", "A")[0]
    assert gate.evaluate(needs(full="true"), "workflow_dispatch", "A")[0]
    for job in ("test", "platform", "controlled-linux", "docs"):
        bad = needs()
        bad[job]["result"] = "skipped"
        assert not gate.evaluate(bad, "pull_request", "C")[0]
    # Even an unneeded job that actually ran and failed must reject.
    data["platform"]["result"] = "failure"
    assert not gate.evaluate(data, "pull_request", "C")[0]


def assert_topology(ci):
    jobs = ci["jobs"]
    gate_step = next(
        s
        for s in jobs["ci-gate"]["steps"]
        if s.get("name") == "Evaluate required results"
    )
    phase = gate_step["env"]["CI_PHASE"]
    assert phase in {"A", "C"}
    triggers = ci.get("on", ci.get(True))
    assert set(triggers["pull_request"]) == {"types"}
    assert triggers["pull_request"]["types"] == [
        "opened",
        "synchronize",
        "reopened",
        "ready_for_review",
    ]
    assert "merge_group" in triggers and "workflow_dispatch" in triggers
    assert triggers["schedule"] == [{"cron": "17 3 * * *"}]
    assert ("push" in triggers) == (phase == "A")
    assert set(jobs["ci-gate"]["needs"]) == gate.JOBS
    assert jobs["ci-gate"]["if"] == "${{ always() }}"
    assert jobs["ci-gate"]["name"] == "CI gate"
    assert gate_step["env"]["NEEDS_JSON"] == "${{ toJSON(needs) }}"
    assert gate_step["run"] == "python scripts/ci_gate.py"
    decision = jobs["nightly-decision"]
    assert decision["if"] == "${{ github.event_name == 'schedule' }}"
    assert decision["runs-on"] == "ubuntu-latest"
    decide = next(step for step in decision["steps"] if step.get("id") == "decide")
    assert decide["timeout-minutes"] == 4 < decision["timeout-minutes"]
    assert decide["continue-on-error"] is True
    assert (
        decision["outputs"]["reuse"]
        == "${{ steps.decide.outcome == 'success' && steps.decide.outputs.reuse || '' }}"
    )
    assert jobs["changes"]["needs"] == "nightly-decision"
    assert jobs["changes"]["if"] == "${{ !cancelled() }}"
    for job in ("changes", "ci-gate", "nightly-decision"):
        setup = [
            s
            for s in jobs[job]["steps"]
            if s.get("uses", "").startswith("actions/setup-python@")
        ]
        assert len(setup) == 1 and str(setup[0]["with"]["python-version"]) == "3.14"
    for job, flag in [
        ("test", "code"),
        ("platform", "code"),
        ("controlled-linux", "code"),
        ("docs", "docs"),
    ]:
        assert jobs[job]["needs"] == "changes"
        if phase == "A":
            assert "if" not in jobs[job]
        else:
            condition = f"!cancelled() && needs.changes.result == 'success' && needs.changes.outputs.{flag} == 'true'"
            if job in {"platform", "test"}:
                condition += " && needs.changes.outputs.reuse == ''"
            assert jobs[job]["if"] == "${{ " + condition + " }}"
        assert not jobs[job].get("continue-on-error")
    assert jobs["policy"]["needs"] == "changes"
    assert (
        jobs["policy"]["if"]
        == "${{ !cancelled() && needs.changes.result == 'success' }}"
    )
    policy = jobs["policy"]["steps"][-1]["run"]
    assert {
        s.removeprefix("tests/") for s in policy.split() if s.startswith("tests/")
    } == POLICIES
    assert "-n" not in policy
    assert not any(
        "prefetch" in str(s) or "build_lib" in str(s) for s in jobs["policy"]["steps"]
    )
    platform = jobs["platform"]
    assert platform["strategy"]["fail-fast"] is False
    assert "max-parallel" not in platform["strategy"]
    assert (
        platform["name"]
        == "test (${{ matrix.python-version }}, ${{ matrix.platform }}, ${{ matrix.platform-family }})"
    )
    assert {
        m["platform-family"]: m["pr-timeout"]
        for m in platform["strategy"]["matrix"]["include"]
    } == {"linux": 90, "macos": 45, "windows": 45}
    assert platform["timeout-minutes"] == (
        "${{ needs.changes.outputs.full == 'true' && 120 || matrix.pr-timeout }}"
    )
    assert "90 || 25" in jobs["test"]["timeout-minutes"]
    exempt = 0
    for name, job in jobs.items():
        assert "timeout-minutes" in job
        for step in job.get("steps", []):
            if "timeout-minutes" in step:
                # The one exception: the Codecov upload, at exactly five minutes.
                if (
                    name == "platform"
                    and step.get("name") == "Upload coverage"
                    and step.get("uses")
                    == "codecov/codecov-action@fb8b3582c8e4def4969c97caa2f19720cb33a72f"
                    and type(step["timeout-minutes"]) is int
                    and step["timeout-minutes"] == 5
                ):
                    exempt += 1
                    continue
                assert isinstance(job["timeout-minutes"], int)
                assert step["timeout-minutes"] <= job["timeout-minutes"]
    assert exempt == 1
    for job in jobs.values():
        for step in job.get("steps", []):
            if "matrix." in str(step.get("if", "")):
                assert step.get("name") == "Full suite on primary Python"
    assert ci["concurrency"] == {
        "group": "${{ github.workflow }}-${{ github.event.pull_request.number || github.ref }}-${{ github.event_name }}",
        "cancel-in-progress": "${{ github.event_name == 'pull_request' }}",
    }
    full = next(
        s for s in platform["steps"] if s.get("name") == "Full suite on primary Python"
    )
    assert (
        full["if"]
        == "needs.changes.outputs.full == 'true' && matrix.platform-family != 'linux'"
    )
    assert full["run"].endswith("scripts/run_full_suite.py")


def test_topology_and_mutations():
    ci = workflow()
    assert_topology(ci)
    bad = copy.deepcopy(ci)
    bad["jobs"]["ci-gate"]["needs"].remove("platform")
    with pytest.raises(AssertionError):
        assert_topology(bad)
    bad = copy.deepcopy(ci)
    bad["jobs"]["test"]["if"] = "${{ needs.changes.outputs.code }}"
    with pytest.raises(AssertionError):
        assert_topology(bad)

    def upload(data):
        steps = data["jobs"]["platform"]["steps"]
        return next(s for s in steps if s.get("name") == CODECOV_UPLOAD["name"])

    def first(job, **values):
        return lambda d: d["jobs"][job]["steps"][0].update(
            {key.replace("_", "-"): value for key, value in values.items()}
        )

    def move_upload_to_test(data):
        steps = data["jobs"]["platform"]["steps"]
        data["jobs"]["test"]["steps"].append(steps.pop(steps.index(upload(data))))

    timeout_mutations = {
        "longer bound on a platform step": first("platform", timeout_minutes=46),
        "bound on the platform checkout": first("platform", timeout_minutes=1),
        "bound on a test step": first("test", timeout_minutes=1),
        "shorter platform job": lambda d: d["jobs"]["platform"].update(
            {
                "timeout-minutes": "${{ needs.changes.outputs.full == 'true' && 120 || 1 }}"
            }
        ),
        "upload name on a tag": lambda d: upload(d).update(
            {"uses": "codecov/codecov-action@v5"}
        ),
        "upload moved into test": move_upload_to_test,
        "second upload in platform": lambda d: d["jobs"]["platform"]["steps"].append(
            copy.deepcopy(upload(d))
        ),
        "longer upload bound": lambda d: upload(d).update({"timeout-minutes": 46}),
        "upload bound as text": lambda d: upload(d).update({"timeout-minutes": "5"}),
        "upload name on another action": first(
            "platform", name="Upload coverage", timeout_minutes=5
        ),
        "upload action under another name": lambda d: upload(d).update(
            {"name": "Upload"}
        ),
        "step bound above a literal job bound": first(
            "nightly-decision", timeout_minutes=6
        ),
    }
    for name, mutate in timeout_mutations.items():
        bad = copy.deepcopy(ci)
        mutate(bad)
        assert bad != ci, name
        with pytest.raises(AssertionError):
            assert_topology(bad)


RECIPE_LANES = {
    "platform": (
        "Build grammars",
        "Check controlled grammar recipes",
        "Hosted platform mutations",
    ),
    "controlled-linux": (
        "Install locked environment",
        "Controlled builders on primary Python",
        "Hosted Linux mutations",
    ),
}
NON_LINUX = "runner.os != 'Linux'"
BUILDER_FILES = (
    "tests/test_reproducible_grammar_build.py",
    "tests/test_remaining_builder_contract.py",
)
# Only these validator cases are needed. The full file requires prefetched grammars.
VALIDATOR_CONTROLS = (
    "tests/test_validator_admission_contract.py::test_build_without_pin_is_not_admitted_and_with_pin_is_probed",
    "tests/test_validator_admission_contract.py::test_fallback_bytes_still_require_raw_pin",
)
RECIPE_POLICY_FILES = (
    "tests/test_release_hygiene_policy.py",
    "tests/test_ci_scope_policy.py",
)
LOCKED_PYTHON = "uv run --locked --all-extras python"


def assert_controlled_recipe_gate(job, lane):
    steps = job["steps"]
    names = RECIPE_LANES[lane]
    step_names = [step.get("name") for step in steps]
    assert all(step_names.count(name) == 1 for name in names), f"{lane} recipe steps"
    setup, baseline, mutation = (step_names.index(name) for name in names)
    # The mutation runner treats test failures as kills. A green unmutated
    # run in the same job must gate it before any source is changed.
    assert setup < baseline < mutation, f"{lane} recipe order"
    for key in ("if", "continue-on-error"):
        assert key not in steps[setup], f"{lane} setup must gate"
    if lane == "platform":
        mac = step_names.index("Record macOS toolchain")
        assert setup < mac < baseline, "macOS toolchain order"
        assert steps[mac].get("if") == "runner.os == 'macOS'"
        assert "continue-on-error" not in steps[mac]
    for index in (baseline, mutation):
        step = steps[index]
        diagnostic = f"{lane} {step['name']}"
        env = job.get("env", {}) | step.get("env", {})
        assert env.get("CHUNKER_REQUIRE_INSTALLER_COMPILER") == "1", "compiler flag"
        assert "PYTEST_ADDOPTS" not in env and "shell" not in step
        assert len(step["run"].splitlines()) == 1
        if lane == "platform":
            assert step.get("if") == NON_LINUX, f"{diagnostic} condition"
        else:
            assert "if" not in step, f"{diagnostic} condition"
        assert "continue-on-error" not in step, f"{diagnostic} must gate"
    files = BUILDER_FILES
    if lane == "platform":
        files += RECIPE_POLICY_FILES
        assert mutation < step_names.index(
            "Run platform core tests"
        ), "platform recipe order"
    else:
        files += VALIDATOR_CONTROLS
    expected = f"{LOCKED_PYTHON} -m pytest -q -s -rs".split() + list(files)
    assert steps[baseline]["run"].split() == expected, f"{lane} baseline tests"
    assert steps[mutation]["run"].split() == (
        f"{LOCKED_PYTHON} scripts/run_builder_mutations.py".split()
    ), f"{lane} mutation command"


def assert_controlled_recipe_coverage(jobs, linux_selectors):
    policy_job = jobs["policy"]
    policy = policy_job["steps"][-1]
    assert set(RECIPE_POLICY_FILES) <= set(policy["run"].split()), "policy recipe files"
    command = policy["run"]
    prefix = [
        "uv",
        "run",
        "--locked",
        "--all-extras",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
    ]
    assert "shell" not in policy and len(command.splitlines()) == 1, "policy command"
    args = command.split()
    assert args[: len(prefix)] == prefix, "policy command"
    assert sorted(args[len(prefix) :]) == sorted(
        f"tests/{p}" for p in POLICIES
    ), "policy command"
    assert "if" not in policy, "policy step must run"
    assert "continue-on-error" not in policy, "policy step must gate"
    assert "continue-on-error" not in policy_job, "policy job must gate"

    core = next(
        step for step in jobs["platform"]["steps"] if step.get("id") == "platform-core"
    )
    assert core["run"].strip() == (
        f"{LOCKED_PYTHON} scripts/run_platform_core.py --platform ${{{{ matrix.platform-family }}}}"
    )
    assert "if" not in core, "Linux platform-core must run"
    assert "continue-on-error" not in core, "Linux platform-core must gate"
    assert set(BUILDER_FILES) <= set(
        linux_selectors
    ), "Linux platform-core builder files"


@pytest.mark.parametrize("lane", RECIPE_LANES)
def test_controlled_recipe_gates(lane):
    assert_controlled_recipe_gate(workflow()["jobs"][lane], lane)


def test_controlled_recipe_coverage():
    assert_controlled_recipe_coverage(
        workflow()["jobs"], run_platform_core.tests_for_platform("linux")
    )


@pytest.mark.parametrize("lane", RECIPE_LANES)
@pytest.mark.parametrize(
    ("mutation", "diagnostic"),
    [
        ("optional-setup", "setup must gate"),
        ("compiler-disabled", "compiler flag"),
        ("delete-baseline", "recipe steps"),
        ("move-baseline-after-mutations", "recipe order"),
        ("change-baseline-condition", "condition"),
        ("allow-failing-baseline", "must gate"),
        ("allow-mutations-after-failure", "condition"),
        ("drop-first-builder", "baseline tests"),
        ("drop-second-builder", "baseline tests"),
    ],
)
def test_controlled_recipe_gate_mutations(lane, mutation, diagnostic):
    job = workflow()["jobs"][lane]
    steps = job["steps"]
    _, baseline_name, mutation_name = RECIPE_LANES[lane]
    baseline = next(step for step in steps if step.get("name") == baseline_name)
    mutate = next(step for step in steps if step.get("name") == mutation_name)
    match mutation:
        case "optional-setup":
            setup = next(s for s in steps if s.get("name") == RECIPE_LANES[lane][0])
            setup["continue-on-error"] = True
        case "compiler-disabled":
            baseline.setdefault("env", {})["CHUNKER_REQUIRE_INSTALLER_COMPILER"] = "0"
        case "delete-baseline":
            steps.remove(baseline)
        case "move-baseline-after-mutations":
            steps.remove(baseline)
            steps.insert(steps.index(mutate) + 1, baseline)
        case "change-baseline-condition":
            baseline["if"] = "runner.os == 'Windows'"
        case "allow-failing-baseline":
            baseline["continue-on-error"] = True
        case "allow-mutations-after-failure":
            mutate["if"] = "always()"
        case "drop-first-builder":
            baseline["run"] = baseline["run"].replace(f" {BUILDER_FILES[0]}", "")
        case "drop-second-builder":
            baseline["run"] = baseline["run"].replace(f" {BUILDER_FILES[1]}", "")
    with pytest.raises(AssertionError, match=diagnostic):
        assert_controlled_recipe_gate(job, lane)


@pytest.mark.parametrize("path", RECIPE_POLICY_FILES)
@pytest.mark.parametrize("lane", ["platform", "controlled-linux", "policy"])
def test_controlled_recipe_policy_file_mutations(lane, path):
    jobs = workflow()["jobs"]
    job = jobs[lane]
    steps = job["steps"]
    if lane == "policy":
        steps[-1]["run"] = steps[-1]["run"].replace(f" {path}", "")
        with pytest.raises(AssertionError, match="policy recipe files"):
            assert_controlled_recipe_coverage(
                jobs, run_platform_core.tests_for_platform("linux")
            )
        return
    step = next(step for step in steps if step.get("name") == RECIPE_LANES[lane][1])
    if lane == "controlled-linux":
        step["run"] += f" {path}"
    else:
        step["run"] = step["run"].replace(f" {path}", "")
    with pytest.raises(AssertionError, match=f"{lane} baseline tests"):
        assert_controlled_recipe_gate(job, lane)


@pytest.mark.parametrize("platform", ["linux", "darwin", "win32"])
def test_mutation_targets_have_clean_controls(platform):
    lane = "controlled-linux" if platform == "linux" else "platform"
    steps = workflow()["jobs"][lane]["steps"]
    baseline = next(s for s in steps if s.get("name") == RECIPE_LANES[lane][1])
    selectors = set(baseline["run"].split())
    # Build only the platform's table. Never invoke the hosted mutation runner.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "platform", platform)
        mutations = load_script("run_builder_mutations").MUTATIONS
    assert mutations
    missing = []
    for name, _, _, _, targets in mutations:
        for target in [targets] if isinstance(targets, str) else targets:
            function = target.partition("[")[0]
            if not selectors.intersection(
                {target, function, function.partition("::")[0]}
            ):
                missing.append((name, target))
    assert not missing, f"Missing clean controls: {missing}"


@pytest.mark.parametrize("selector", VALIDATOR_CONTROLS)
def test_linux_validator_control_is_required(selector):
    job = workflow()["jobs"]["controlled-linux"]
    step = next(
        s for s in job["steps"] if s.get("name") == RECIPE_LANES["controlled-linux"][1]
    )
    step["run"] = step["run"].replace(f" {selector}", "")
    with pytest.raises(AssertionError, match="baseline tests"):
        assert_controlled_recipe_gate(job, "controlled-linux")


def test_mac_toolchain_record_precedes_baseline():
    job = workflow()["jobs"]["platform"]
    steps = job["steps"]
    mac = next(s for s in steps if s.get("name") == "Record macOS toolchain")
    steps.remove(mac)
    steps.append(mac)
    with pytest.raises(AssertionError, match="macOS toolchain order"):
        assert_controlled_recipe_gate(job, "platform")


@pytest.mark.parametrize("change", ["comment", "collect-only", "shell"])
def test_policy_checks_must_execute(change):
    jobs = workflow()["jobs"]
    step = jobs["policy"]["steps"][-1]
    if change == "shell":
        step["shell"] = "custom {0}"
    elif change == "comment":
        step["run"] = step["run"].replace(" tests/", "\n# tests/", 1)
    else:
        step["run"] += " --collect-only"
    with pytest.raises(AssertionError, match="policy command"):
        assert_controlled_recipe_coverage(
            jobs, run_platform_core.tests_for_platform("linux")
        )


def test_platform_recipe_gate_cannot_repeat_on_linux():
    job = workflow()["jobs"]["platform"]
    steps = job["steps"]
    baseline = next(
        step for step in steps if step.get("name") == RECIPE_LANES["platform"][1]
    )
    del baseline["if"]
    with pytest.raises(
        AssertionError, match="platform Check controlled grammar recipes condition"
    ):
        assert_controlled_recipe_gate(job, "platform")


@pytest.mark.parametrize("path", BUILDER_FILES)
def test_controlled_recipe_linux_platform_core_file_mutation(path):
    selectors = run_platform_core.tests_for_platform("linux")
    selectors.remove(path)
    with pytest.raises(AssertionError, match="Linux platform-core builder files"):
        assert_controlled_recipe_coverage(workflow()["jobs"], selectors)


# The Codecov upload is tokenless by owner decision (treesitter-chunker#666):
# no Codecov token for the CLI, telemetry and verbose logging off, a verified
# uploader, and a bounded step whose failure does not fail the job.
CODECOV_UPLOAD = {
    "name": "Upload coverage",
    "if": "runner.os == 'Linux'",
    "continue-on-error": True,
    "timeout-minutes": 5,
    "uses": "codecov/codecov-action@fb8b3582c8e4def4969c97caa2f19720cb33a72f",
    "with": {
        "files": "./coverage.xml",
        "disable_search": True,
        "disable_telem": True,
        "fail_ci_if_error": True,
        "verbose": False,
    },
}
CODECOV_CREDENTIAL_NAMES = (
    "CODECOV_TOKEN",
    "CODECOV_UPLOAD_TOKEN",
    "CC_TOKEN",
    "CC_TOKEN_VAR",
)


def same_literal(found, expected):
    """Equality that keeps YAML true, 1 and "true" apart."""
    if isinstance(expected, dict):
        return (
            isinstance(found, dict)
            and set(found) == set(expected)
            and all(same_literal(found[key], expected[key]) for key in expected)
        )
    return type(found) is type(expected) and found == expected


def assert_codecov_upload(ci, raw):
    assert "pull_request_target" not in ci.get("on", ci.get(True))
    # The runner resolves expression contexts without regard to case.
    assert "secrets" not in raw.lower()
    for name in CODECOV_CREDENTIAL_NAMES:
        assert name.lower() not in raw.lower()
    assert raw.lower().count("codecov/codecov-action") == 1

    uploads = [
        (job, step)
        for job, body in ci["jobs"].items()
        for step in body.get("steps", [])
        if "codecov" in str(step.get("uses", "")).lower()
    ]
    assert len(uploads) == 1
    job, upload = uploads[0]
    assert job == "platform"
    assert set(upload) == set(CODECOV_UPLOAD)
    assert "env" not in upload
    for key, expected in CODECOV_UPLOAD.items():
        assert same_literal(upload[key], expected), key


def test_codecov_upload_is_tokenless_bounded_and_never_gates_ci():
    raw = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    ci = workflow()
    assert_codecov_upload(ci, raw)

    def platform(data):
        return data["jobs"]["platform"]["steps"]

    def upload(data):
        return next(s for s in platform(data) if "codecov" in s.get("uses", ""))

    def inputs(**values):
        return lambda d: upload(d)["with"].update(values)

    def step(**values):
        return lambda d: upload(d).update(
            {key.replace("_", "-"): value for key, value in values.items()}
        )

    mutations = {
        "token input": lambda d: upload(d)["with"].update({"token": "x"}),
        "step env": step(env={"UPLOAD": "x"}),
        "telemetry on": inputs(disable_telem=False),
        "telemetry default": lambda d: upload(d)["with"].pop("disable_telem"),
        "telemetry string": inputs(disable_telem="true"),
        "unverified uploader runs": inputs(fail_ci_if_error=False),
        "blocking": lambda d: upload(d).pop("continue-on-error"),
        "blocking value": step(continue_on_error=False),
        "unbounded": lambda d: upload(d).pop("timeout-minutes"),
        "longer bound": step(timeout_minutes=30),
        "bound as text": step(timeout_minutes="5"),
        "skip validation": inputs(skip_validation=True),
        "own binary": inputs(binary="./codecov"),
        "pypi uploader": inputs(use_pypi=True),
        "uploader version": inputs(version="v11.3.2"),
        "redirected upload": inputs(url="https://x.test"),
        "oidc": inputs(use_oidc=True),
        "other revision": step(uses="codecov/codecov-action@" + "0" * 40),
        "tag": step(uses="codecov/codecov-action@v5"),
        "second upload": lambda d: platform(d).insert(0, copy.deepcopy(upload(d))),
        "upload in another job": lambda d: d["jobs"]["test"]["steps"].append(
            platform(d).pop(platform(d).index(upload(d)))
        ),
        "verbose on": inputs(verbose=True),
        "renamed": step(name="Upload"),
        "report search": lambda d: upload(d)["with"].pop("disable_search"),
        "privileged trigger": lambda d: d.get("on", d.get(True)).update(
            pull_request_target={}
        ),
        "wrong report": inputs(files="./missing.xml"),
        "wrong producer": lambda d: upload(d).update({"if": "runner.os == 'Windows'"}),
        "every platform": lambda d: upload(d).pop("if"),
    }
    for name, mutate in mutations.items():
        bad = copy.deepcopy(ci)
        mutate(bad)
        assert bad != ci, name
        with pytest.raises(AssertionError):
            assert_codecov_upload(bad, raw)
    for comment in (
        "${{ secrets.X }}",
        "${{ SECRETS.X }}",
        "${{ Secrets['X'] }}",
        "secrets: inherit",
        "$CODECOV_TOKEN",
        "$CC_TOKEN",
        "$CODECOV_UPLOAD_TOKEN",
        "codecov/codecov-action@0",
        "Codecov/Codecov-Action@0",
    ):
        with pytest.raises(AssertionError):
            assert_codecov_upload(ci, f"{raw}\n# {comment}\n")


def test_no_duplicate_pr_contexts():
    contexts = []
    for path in (ROOT / ".github/workflows").glob("*.y*ml"):
        data = yaml.safe_load(path.read_text())
        if "pull_request" not in data.get("on", data.get(True, {})):
            continue
        for name, job in data["jobs"].items():
            if "matrix" in job.get("strategy", {}):
                matrix = job["strategy"]["matrix"]
                if name == "platform":
                    contexts.extend(
                        f"test ({m['python-version']}, {m['platform']}, {m['platform-family']})"
                        for m in matrix["include"]
                    )
                continue
            contexts.append(job.get("name", name))
    for name in (
        "test",
        "docs",
        "controlled-linux",
        "test (3.14, ubuntu-latest, linux)",
        "CI gate",
    ):
        assert contexts.count(name) == 1
    assert not (ROOT / ".github/workflows/test.yml").exists()
    assert "pull_request" not in workflow("docs.yml").get(True, {})


def test_cache_recipe_and_event_scope():
    warm = workflow("language-pack-cache.yml")
    triggers = warm.get("on", warm.get(True))
    assert triggers["push"]["paths"] == [
        "uv.lock",
        "pyproject.toml",
        ".github/workflows/ci.yml",
        ".github/workflows/language-pack-cache.yml",
    ]
    steps = warm["jobs"]["warm"]["steps"]
    source = workflow()["jobs"]["platform"]["steps"]
    for name in (
        "Check language pack cache path",
        "Restore language pack",
        "Prefetch language pack",
        "Save language pack",
        "Verify exact language pack hit offline",
    ):
        assert next(s for s in steps if s.get("name") == name) == next(
            s for s in source if s.get("name") == name
        )
    assert not any(
        token in str(steps)
        for token in (
            "pytest",
            "build_lib.py",
            "fetch_grammars.py",
            "run_platform_core.py",
        )
    )
    assert warm["concurrency"]["cancel-in-progress"] is False


WINDOWS_COMPILER_STEPS = (
    "Locate the image's MinGW-w64 gcc",
    "Install MSYS2 UCRT64 gcc (only if the image has no MinGW)",
    "Put MSYS2 UCRT64 gcc on PATH (fallback)",
    "Check the installer's gcc is MinGW-w64",
)


def assert_windows_compiler_before_build(steps):
    names = [step.get("name") for step in steps]
    build = names.index("Build grammars")
    setup = [names.index(name) for name in WINDOWS_COMPILER_STEPS]
    assert setup == sorted(setup) and setup[-1] < build, names
    windows = "runner.os == 'Windows'"
    fallback = f"{windows} && steps.mingw.outputs.found != 'true'"
    assert steps[setup[0]]["id"] == "mingw"
    assert [steps[i]["if"] for i in setup] == [windows, fallback, fallback, windows]
    assert all("continue-on-error" not in steps[i] for i in [*setup, build])
    assert "if" not in steps[build]
    build_command = "uv run --locked --all-extras python scripts/build_lib.py"
    assert steps[build]["run"] == build_command


def test_windows_compiler_is_set_up_before_platform_build():
    # treesitter-chunker#905: the required build must not use an implicit gcc.
    steps = workflow()["jobs"]["platform"]["steps"]
    assert_windows_compiler_before_build(steps)
    old = copy.deepcopy(steps)
    build = next(s for s in old if s.get("name") == "Build grammars")
    old.remove(build)
    fetch = next(i for i, s in enumerate(old) if s.get("name") == "Fetch grammars")
    old.insert(fetch + 1, build)
    with pytest.raises(AssertionError):
        assert_windows_compiler_before_build(old)


def test_scripts_compile_and_gate_env_only(tmp_path):
    # Parse with the supported floor's grammar, from requires-python.
    requires = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    floor = requires["project"]["requires-python"].removeprefix(">=")
    major, minor = (int(part) for part in floor.split("."))
    for name in ("ci_changes", "ci_gate", "ci_nightly", "ci_nightly_inputs"):
        py_compile.compile(
            str(ROOT / "scripts" / f"{name}.py"),
            cfile=str(tmp_path / f"{name}.pyc"),
            doraise=True,
        )
        ast.parse(
            (ROOT / "scripts" / f"{name}.py").read_text(),
            feature_version=(major, minor),
        )
    source = (ROOT / "scripts/ci_gate.py").read_text()
    assert 'os.environ["NEEDS_JSON"]' in source
    assert "sys.argv" not in source and "argparse" not in source
    assert '"auto"' not in (ROOT / "scripts/run_ci_smoke.py").read_text()


@pytest.mark.parametrize(
    "selector",
    [
        "tests/test_boundary_ir_resolution_modes.py",
        "tests/test_symbol_graph_incremental_facts.py",
        "tests/test_symbol_graph_resolution.py",
        "tests/test_qualified_transition.py",
        "tests/test_call_resolution_tier2_mutation_reporting.py::test_every_mutation_applies_to_this_checkout",
        "tests/test_call_resolution_tier2_mutation_reporting.py::test_edit_check_names_each_bad_edit",
    ],
)
def test_smoke_selects_resolution_regressions(selector):
    assert load_script("run_ci_smoke").CI_SMOKE_TESTS.count(selector) == 1


@pytest.mark.parametrize("result", ["success", "failure", "cancelled"])
def test_scheduled_full_gate_requires_all_lanes_after_fallback(result):
    data = needs(full="true")
    data["nightly-decision"] = {"result": result, "outputs": {}}
    assert gate.evaluate(data, "schedule", "C")[0]
    for job in ("test", "platform", "controlled-linux", "policy", "docs"):
        bad = copy.deepcopy(data)
        bad[job]["result"] = "skipped"
        assert not gate.evaluate(bad, "schedule", "C")[0]
