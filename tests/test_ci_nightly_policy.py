"""Exercise the scheduled decision with Actions-shaped records and zero network."""

from __future__ import annotations

import json
import subprocess
from datetime import UTC, datetime, timedelta
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 12, 3, 3, 30, 29, tzinfo=UTC)
REVISION = {
    "repository": "Consiliency/treesitter-chunker",
    "sha": "a" * 40,
    "tree": "b" * 40,
    "workflow": "c" * 40,
    "lock": "d" * 40,
    "project": "e" * 40,
}
REPO_ID = 123


@pytest.fixture
def nightly(monkeypatch):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import ci_nightly

    return ci_nightly


def response(key, items):
    return {"total_count": len(items), key: items}


def run_record(n, days):
    start = NOW - timedelta(days=days)
    repo = {"id": REPO_ID, "full_name": REVISION["repository"], "fork": False}
    return {
        "id": n,
        "repository": repo,
        "head_repository": repo.copy(),
        "head_branch": "main",
        "head_sha": REVISION["sha"],
        "head_commit": {"id": REVISION["sha"], "tree_id": REVISION["tree"]},
        "workflow_id": 1,
        "path": ".github/workflows/ci.yml",
        "run_attempt": 1,
        "event": "schedule",
        "status": "completed",
        "conclusion": "success",
        "run_started_at": start.isoformat(),
        "created_at": start.isoformat(),
        "updated_at": (start + timedelta(hours=1)).isoformat(),
    }


@pytest.fixture
def records(nightly):
    current = run_record(22, 0)
    current.update(status="in_progress", conclusion=None)
    prior = run_record(11, 1)
    history = response("workflow_runs", [current, prior])
    tools = {k: {"version": "observed"} for k in ("test", "windows", "macos", "linux")}
    matrix = {f"test (3.14, {v}, {k})": v for k, v in nightly.LABELS.items()}
    labels = dict.fromkeys(
        [*nightly.CONTROL_JOBS, "test", "nightly-failure"], "ubuntu-latest"
    )
    labels.update(matrix)
    jobs = [
        {
            "name": name,
            "status": "completed",
            "head_sha": REVISION["sha"],
            "run_id": 11,
            "conclusion": "skipped" if name == "nightly-failure" else "success",
            "completed_at": prior["updated_at"],
            "labels": [label],
            "steps": [
                {"name": s, "conclusion": "success"}
                for s in (
                    "Pytest",
                    "Run platform core tests",
                    "Full suite on primary Python",
                )
            ],
        }
        for name, label in labels.items()
    ]
    names = nightly.REPORTS | {nightly.marker(k, REVISION, v) for k, v in tools.items()}
    artifacts = [
        {
            "name": n,
            "size_in_bytes": 42,
            "expired": False,
            "digest": "sha256:" + "a" * 64,
            "workflow_run": {
                "id": 11,
                "repository_id": REPO_ID,
                "head_repository_id": REPO_ID,
                "head_sha": REVISION["sha"],
                "head_branch": "main",
            },
        }
        for n in names
    ]
    return {
        "ticks": history,
        "recent": response("workflow_runs", [current, prior]),
        "jobs": response("jobs", jobs),
        "artifacts": response("artifacts", artifacts),
        "tools": tools,
    }


def interval_page(path, rows):
    query = parse_qs(urlsplit(path).query)
    event = query["event"][0]
    assert event in {"schedule", "workflow_dispatch"}
    matching = [r for r in rows if r["event"] == event]
    start = (int(query["page"][0]) - 1) * 100
    return {
        "total_count": len(matching),
        "workflow_runs": matching[start : start + 100],
    }


def read_record(records, path):
    if "head_sha=" in path:
        return records["ticks"]
    if "created=" in path:
        return interval_page(path, records["recent"]["workflow_runs"])
    if "/artifacts?" in path:
        return records["artifacts"]
    if "/attempts/1/jobs?" in path:
        return records["jobs"]
    pytest.fail(f"unexpected API request {path}")


def decide(nightly, records):
    return nightly.decide(
        lambda path: read_record(records, path),
        REVISION,
        REPO_ID,
        22,
        lambda: records["tools"],
    )


def test_reuse_gate(nightly, records, monkeypatch):
    import ci_changes
    import ci_gate

    receipt = decide(nightly, records)
    assert receipt["age_seconds"] == 23 * 3600
    assert receipt["run_id"] == 11
    monkeypatch.setattr(nightly, "identity", lambda: REVISION)
    monkeypatch.setenv("GITHUB_RUN_ID", "22")
    needs = {job: {"result": "success"} for job in ci_gate.JOBS}
    needs["changes"]["outputs"] = ci_changes.detect("schedule", {}, receipt)
    needs["nightly-decision"]["outputs"] = {"reuse": json.dumps(receipt)}
    for job in ("test", "platform"):
        needs[job]["result"] = "skipped"
    assert ci_gate.evaluate(needs, "schedule", "C")[0]
    needs["nightly-decision"]["result"] = "failure"
    assert not ci_gate.evaluate(needs, "schedule", "C")[0]
    needs["nightly-decision"]["result"] = "success"
    for event in ("workflow_dispatch", "merge_group", "pull_request"):
        assert not ci_gate.evaluate(needs, event, "C")[0]
    needs["changes"]["outputs"]["reuse"] = json.dumps({**receipt, "run_id": 12})
    assert not ci_gate.evaluate(needs, "schedule", "C")[0]
    for key, value in (
        ("tick", 3),
        ("revision", {**REVISION, "tree": "bad"}),
        ("tick_id", 99),
        ("distance", 3),
        ("age_seconds", 0),
        ("completed_at", (NOW - timedelta(hours=48)).isoformat()),
    ):
        bad = json.dumps({**receipt, key: value})
        for job in ("nightly-decision", "changes"):
            needs[job]["outputs"]["reuse"] = bad
        assert not ci_gate.evaluate(needs, "schedule", "C")[0]


@pytest.mark.parametrize(
    ("field", "bad"),
    [
        ("head_sha", "f" * 40),
        ("tree", "f" * 40),
        ("workflow_id", 2),
        ("path", "other.yml"),
        ("fork", True),
        ("head_repository", {"fork": True}),
        ("conclusion", "failure"),
        ("conclusion", "cancelled"),
        ("status", "in_progress"),
        ("run_attempt", 2),
    ],
)
def test_wrong_source_runs_full(nightly, records, field, bad):
    prior = records["ticks"]["workflow_runs"][1]
    if field == "tree":
        prior["head_commit"]["tree_id"] = bad
    elif field == "fork":
        prior["head_repository"]["fork"] = bad
    else:
        prior[field] = bad
    with pytest.raises((ValueError, KeyError)):
        decide(nightly, records)


@pytest.mark.parametrize(
    "change",
    [
        "third",
        "missing-job",
        "failed-job",
        "wrong-label",
        "missing-suite",
        "missing-report",
        "expired",
        "wrong-origin",
        "old-workflow",
        "drift",
        "missing-tick",
        "failed-manual",
    ],
)
def test_ineligible_runs_full(nightly, records, change):
    jobs = records["jobs"]["jobs"]
    artifacts = records["artifacts"]["artifacts"]
    prior = records["ticks"]["workflow_runs"][1]
    if change == "third":
        records["ticks"]["workflow_runs"].append(run_record(10, 2))
        records["ticks"]["total_count"] = 3
    elif change == "missing-job":
        jobs.pop()
        records["jobs"]["total_count"] -= 1
    elif change == "failed-job":
        next(j for j in jobs if j["name"] == "policy")["conclusion"] = "failure"
    elif change == "wrong-label":
        jobs[0]["labels"] = ["other"]
    elif change == "missing-suite":
        next(j for j in jobs if "windows" in j["name"])["steps"].pop()
    elif change == "missing-report":
        artifacts.remove(
            next(a for a in artifacts if a["name"] == "full-suite-skips-windows")
        )
        records["artifacts"]["total_count"] -= 1
    elif change == "expired":
        artifacts[0]["expired"] = True
    elif change == "wrong-origin":
        artifacts[0]["workflow_run"]["id"] = 10
    elif change == "old-workflow":
        key = nightly.marker("macos", REVISION, records["tools"]["macos"])
        next(a for a in artifacts if a["name"] == key)["name"] = nightly.marker(
            "macos", {**REVISION, "workflow": "f" * 40}, records["tools"]["macos"]
        )
    elif change == "drift":
        records["tools"]["windows"]["version"] = "new"
    elif change == "missing-tick":
        prior["run_started_at"] = (NOW - timedelta(days=2)).isoformat()
    elif change == "failed-manual":
        other = dict(prior, id=20, event="workflow_dispatch", conclusion="failure")
        records["recent"]["workflow_runs"].insert(1, other)
        records["recent"]["total_count"] += 1
    with pytest.raises(ValueError):
        decide(nightly, records)


def test_api_error_requests_full(nightly, monkeypatch, tmp_path, capsys):
    def unavailable(_):
        raise OSError("API down")

    destination = tmp_path / "output"
    destination.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(destination))
    monkeypatch.setenv("GITHUB_REPOSITORY_ID", str(REPO_ID))
    monkeypatch.setenv("GITHUB_RUN_ID", "22")
    monkeypatch.setattr(nightly, "identity", lambda: REVISION)
    monkeypatch.setattr(nightly, "api", unavailable)
    nightly.decision()
    assert (
        capsys.readouterr().out
        == "Run all three OSes: scheduled tick history: OSError\n"
    )
    assert destination.read_text() == ""


@pytest.mark.parametrize(
    ("fail_at", "headers", "reason"),
    [
        ("head_sha=", {}, "scheduled tick history: HTTP 403"),
        ("/artifacts?", {}, "run artifacts: HTTP 403"),
        ("/jobs?", {}, "run jobs: HTTP 403"),
        ("event=schedule&created=", {}, "schedule interval history: HTTP 403"),
        ("event=workflow_dispatch", {}, "workflow_dispatch interval history: HTTP 403"),
        ("/README.md", {}, "runner image index: HTTP 403"),
        ("images/ubuntu/", {}, "ubuntu-latest image catalog: HTTP 403"),
        ("images/macos/", {}, "macos-latest image catalog: HTTP 403"),
        ("images/windows/", {}, "windows-2025 image catalog: HTTP 403"),
        ("cli.codecov.io", {}, "Codecov CLI checksum: HTTP 403"),
        ("/gists/", None, "deployment record: HTTP 403"),
        (
            "/gists/",
            {"x-ratelimit-remaining": "59"},
            "deployment record: HTTP 403 (x-ratelimit-remaining=59)",
        ),
        (
            "/gists/",
            {"x-ratelimit-remaining": "0"},
            "deployment record: HTTP 403 (x-ratelimit-remaining=0)",
        ),
        (
            "/gists/",
            {"retry-after": "60"},
            "deployment record: HTTP 403 (retry-after=60)",
        ),
        (
            "/gists/",
            {"x-ratelimit-remaining": "private header"},
            "deployment record: HTTP 403",
        ),
    ],
)
def test_lookup_failure_runs_full(
    nightly,
    records,
    published_inputs,
    monkeypatch,
    tmp_path,
    capsys,
    fail_at,
    headers,
    reason,
):
    import ci_nightly_inputs as inputs

    output = tmp_path / "output"
    output.touch()
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_REPOSITORY_ID", str(REPO_ID))
    monkeypatch.setenv("GITHUB_RUN_ID", "22")
    monkeypatch.setattr(nightly, "identity", lambda: REVISION)
    api_prefix = f"https://api.github.com/repos/{inputs.REPOSITORY}/actions/"
    gist_url = f"https://api.github.com/gists/{inputs.DEPLOYMENT_GIST}"
    calls = []
    public_fetch = inputs.urlopen

    def fetch(request, *, timeout):
        if isinstance(request, inputs.Request):
            url, auth = request.full_url, request.get_header("Authorization")
        else:
            url, auth = request, None
        calls.append((url, auth))
        if fail_at in url:
            raise HTTPError(
                url, 403, "private reason", headers, BytesIO(b"private body")
            )
        if url.startswith(api_prefix):
            return BytesIO(json.dumps(read_record(records, url)).encode())
        return public_fetch(request, timeout=timeout)

    monkeypatch.setattr(inputs, "urlopen", fetch)
    nightly.decision()
    assert capsys.readouterr().out == f"Run all three OSes: {reason}\n"
    assert output.read_text() == ""
    assert sum(fail_at in url for url, _ in calls) == 1
    for url, auth in calls:
        assert auth == ("Bearer fixture" if url.startswith(api_prefix) else None)
    if fail_at == "/gists/":
        assert calls[-1] == (gist_url, None)


def test_measure_after_job_completion(nightly, records, monkeypatch, tmp_path):
    receipt = decide(nightly, records)
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_RUN_ID", "22")
    monkeypatch.setenv("GITHUB_SHA", REVISION["sha"])
    monkeypatch.setattr(nightly, "identity", lambda: REVISION)
    job = {
        "name": "nightly-decision",
        "run_id": 22,
        "status": "completed",
        "started_at": NOW.isoformat(),
        "completed_at": (NOW + timedelta(seconds=45)).isoformat(),
    }
    monkeypatch.setattr(
        nightly,
        "github_json",
        lambda _path: response("jobs", [job]),
    )
    assert nightly.route("success", json.dumps(receipt)) == receipt
    assert '"decision_runner_minutes": 0.75' in summary.read_text()
    assert nightly.route("failure", json.dumps(receipt)) is None
    assert nightly.route("skipped", "") is None
    job["status"] = "in_progress"
    assert nightly.route("success", json.dumps(receipt)) == receipt
    assert '"decision_runner_minutes": null' in summary.read_text()
    assert "decision job is unfinished" in summary.read_text()
    assert nightly.route("success", "invalid receipt") is None

    def unavailable(_path):
        raise OSError("timing API unavailable")

    monkeypatch.setattr(nightly, "github_json", unavailable)
    assert nightly.route("success", json.dumps(receipt)) == receipt
    assert '"timing_error": "timing API unavailable"' in summary.read_text()


@pytest.fixture
def skipped_tick(nightly, records):
    from copy import deepcopy

    # Tick 3 was full, 4 reused it, 5 can cite only the original full.
    current, full = records["ticks"]["workflow_runs"]
    full["run_started_at"] = full["created_at"] = (
        NOW - timedelta(days=2, hours=1)
    ).isoformat()
    completed = NOW - timedelta(hours=47, minutes=59, seconds=59)
    full["updated_at"] = completed.isoformat()
    for job in records["jobs"]["jobs"]:
        job["completed_at"] = full["updated_at"]
    skip = run_record(17, 1)
    history = [current, skip, full]
    skipped_jobs = []
    for job in records["jobs"]["jobs"]:
        if job["name"].startswith("test ("):
            continue
        copy = dict(job, run_id=17, completed_at=skip["updated_at"])
        if job["name"] == "test":
            copy["conclusion"] = "skipped"
            skipped_jobs.append(dict(copy, name=nightly.MATRIX_JOB, labels=[]))
        skipped_jobs.append(copy)
    artifacts = deepcopy(records["artifacts"]["artifacts"][:2])
    for artifact, name in zip(
        artifacts, ("nightly-reuse-11", "documentation"), strict=True
    ):
        artifact["workflow_run"]["id"] = 17
        artifact["name"] = name

    def read(path):
        if "head_sha=" in path:
            return {"total_count": 5, "workflow_runs": history}
        if "created=" in path:
            return interval_page(path, history)
        if "/17/" in path:
            if "/artifacts?" in path:
                return response("artifacts", artifacts)
            return response("jobs", skipped_jobs)
        return records["artifacts" if "/artifacts?" in path else "jobs"]

    def decision():
        return nightly.decide(read, REVISION, REPO_ID, 22, lambda: records["tools"])

    return decision, full, skipped_jobs, artifacts


def test_skipped_tick_cannot_renew_or_replace_source(skipped_tick):
    decision, full, _, artifacts = skipped_tick
    receipt = decision()
    assert receipt["run_id"] == full["id"]
    assert receipt["age_seconds"] == 48 * 3600 - 1
    artifacts[0]["name"] = "nightly-reuse-9"
    with pytest.raises(ValueError, match="different full"):
        decision()


@pytest.mark.parametrize("seconds", [48 * 3600, 48 * 3600 + 1], ids=["48h", "older"])
def test_full_source_strict_age_limit(skipped_tick, records, seconds):
    decision, full, _, _ = skipped_tick
    full["updated_at"] = (NOW - timedelta(seconds=seconds)).isoformat()
    for job in records["jobs"]["jobs"]:
        job["completed_at"] = full["updated_at"]
    with pytest.raises(ValueError, match="stale"):
        decision()


def test_reused_tick_matrix_must_be_skipped(nightly, skipped_tick):
    decision, _, jobs, _ = skipped_tick
    next(j for j in jobs if j["name"] == nightly.MATRIX_JOB)["conclusion"] = "success"
    with pytest.raises(ValueError, match="unexpected result"):
        decision()


@pytest.mark.parametrize(
    ("status", "deployed", "eligible"),
    [
        ("Deployed", "20261122.9", True),
        ("Deploying to 20261129.15", "20261122.9", False),
        ("Deployed", "20261129.15", False),
    ],
)
def test_hosted_image_deployment(nightly, monkeypatch, status, deployed, eligible):
    import ci_nightly_inputs as inputs

    index = (
        "| Ubuntu [badge](https://img.shields.io/endpoint?url=https%3A%2F%2F"
        "gist.githubusercontent.com%2Fhosted-runners-images-bot%2F79267492faab096d04cdd25ce7014cec%2Fraw%2Fubuntu26.json)"
        " | x64 | `ubuntu-latest` or `ubuntu-26.04` | [ubuntu-26.04] |\n"
        "[ubuntu-26.04]: https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2604-Readme.md"
    )
    base = "https://raw.githubusercontent.com/actions/runner-images/main"
    files = {
        "ubuntu26.json": {
            "content": json.dumps(
                {"message": status, "schemaVersion": 1, "label": deployed}
            ),
            "truncated": False,
        }
    }
    monkeypatch.setattr(
        inputs,
        "urlopen",
        lambda *_a, **_kw: BytesIO(b"- Image Version: 20261122.9.1\n"),
    )
    if eligible:
        assert "20261122.9.1" in inputs.image_catalog(
            "ubuntu-latest", index, base, files
        )
    else:
        with pytest.raises(ValueError):
            inputs.image_catalog("ubuntu-latest", index, base, files)


def test_resolved_package_build_drift(nightly):
    import ci_nightly_inputs as inputs

    first = {
        "name": "graphviz",
        "version": "12.2.1",
        "build": "arm64_1",
        "sha256": "a" * 64,
    }
    library = dict(first, name="libexpat")
    assert inputs.conda_builds([first, library]) != inputs.conda_builds(
        [first, dict(library, sha256="b" * 64)]
    )
    with pytest.raises(ValueError):
        inputs.conda_builds([dict(first, sha256="")])


def test_overlapping_failed_manual_run_vetoes_reuse(nightly, records):
    source = records["ticks"]["workflow_runs"][1]
    earlier = dict(
        source,
        id=7,
        event="workflow_dispatch",
        conclusion="failure",
        created_at=(NOW - timedelta(days=2)).isoformat(),
        updated_at=(NOW - timedelta(hours=2)).isoformat(),
    )
    records["recent"]["workflow_runs"].append(earlier)
    records["recent"]["total_count"] += 1
    with pytest.raises(ValueError, match="intervening"):
        decide(nightly, records)
    earlier["updated_at"] = (NOW - timedelta(hours=25)).isoformat()
    assert decide(nightly, records)["run_id"] == 11


def test_current_rerun_and_first_tick_run_full(nightly, records):
    current = records["ticks"]["workflow_runs"][0]
    current["run_attempt"] = 2
    with pytest.raises(ValueError, match="rerun"):
        decide(nightly, records)
    current["run_attempt"] = 1
    records["ticks"] = response("workflow_runs", [current])
    with pytest.raises(ValueError, match="first or third"):
        decide(nightly, records)


def test_fork_pr_from_main_and_legacy_push_do_not_veto_reuse(nightly, records):
    fork = dict(
        run_record(19, 1),
        event="pull_request",
        conclusion="failure",
        head_repository={"id": 2, "fork": True, "full_name": "fork/project"},
    )
    records["recent"]["workflow_runs"].extend([fork, dict(fork, id=18, event="push")])
    assert decide(nightly, records)["run_id"] == 11


def test_intervening_failure_on_second_manual_page(nightly, records):
    prior = records["ticks"]["workflow_runs"][1]
    manuals = [dict(prior, id=n, event="workflow_dispatch") for n in range(100, 201)]
    records["recent"]["workflow_runs"].extend(manuals)
    assert decide(nightly, records)["run_id"] == 11
    manuals[-1]["conclusion"] = "failure"
    with pytest.raises(ValueError, match="intervening"):
        decide(nightly, records)


def test_incomplete_interval_page(nightly):
    with pytest.raises(ValueError, match="incomplete interval history"):
        list(
            nightly.interval_runs(
                lambda _: {"total_count": 101, "workflow_runs": []}, NOW
            )
        )


def test_tool_mismatch_summary_identifies_lane(nightly, records, monkeypatch, tmp_path):
    summary = tmp_path / "summary"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    records["tools"]["macos"]["version"] = "changed"
    with pytest.raises(ValueError, match="changed tool evidence for: macos$"):
        decide(nightly, records)
    details = json.loads(summary.read_text().split("```json\n")[1].split("\n```")[0])
    assert {entry["lane"] for entry in details if entry["present"]} == {
        "test",
        "linux",
        "windows",
    }
    assert {
        "lane": "macos",
        "marker": nightly.marker("macos", REVISION, {"version": "changed"}),
        "present": False,
        "expected": {"version": "changed"},
    } in details


@pytest.fixture
def input_samples():
    path = ROOT / "tests/fixtures/ci_nightly_inputs.json"
    return json.loads(path.read_bytes())


@pytest.mark.parametrize("wrong", ["id", "owner"])
def test_deployment_snapshot_identity(nightly, input_samples, wrong):
    import ci_nightly_inputs as inputs

    snapshot = input_samples["gist"]
    now = datetime.fromisoformat(snapshot["history"][0]["committed_at"])
    snapshot[wrong] = "another-id" if wrong == "id" else {"login": "another-owner"}
    with pytest.raises(ValueError, match="untrusted deployment record"):
        inputs.deployment_files(snapshot, now)


@pytest.mark.parametrize(
    ("age", "fresh"),
    [
        (timedelta(hours=9, minutes=14), True),
        (timedelta(hours=10), True),
        (timedelta(hours=10, seconds=1), False),
        (timedelta(seconds=-1), False),
    ],
)
def test_deployment_snapshot_age(nightly, input_samples, age, fresh):
    import ci_nightly_inputs as inputs

    snapshot = input_samples["gist"]
    now = datetime.fromisoformat(snapshot["history"][0]["committed_at"]) + age
    # Gist metadata edits must not refresh the badge commit.
    snapshot["updated_at"] = now.isoformat()
    if fresh:
        assert inputs.deployment_files(snapshot, now) == snapshot["files"]
    else:
        with pytest.raises(ValueError, match="unsettled"):
            inputs.deployment_files(snapshot, now)


@pytest.fixture
def published_inputs(nightly, input_samples, monkeypatch):
    """Replay public catalogs and solver output with the same tools as the full jobs."""
    from unittest.mock import Mock

    import ci_nightly_inputs as inputs

    samples = input_samples
    image_versions = {
        "test": "20261122.9.1",
        "linux": "20261122.9.1",
        "macos": "20261123.0526.1",
        "windows": "20261123.321.1",
    }
    grammars = dict(zip(inputs.GRAMMARS, ("a" * 40, "b" * 40, "c" * 40), strict=True))
    base = "https://raw.githubusercontent.com/actions/runner-images/main/"

    def fetch(url, **_kwargs):
        if isinstance(url, inputs.Request):
            assert (
                url.full_url == f"https://api.github.com/gists/{inputs.DEPLOYMENT_GIST}"
            )
            assert url.get_header("Authorization") is None
            return BytesIO(json.dumps(samples["gist"]).encode())
        if url == "https://cli.codecov.io/api/linux/latest":
            return BytesIO(json.dumps(samples["codecov"]).encode())
        assert url.startswith(base)
        return BytesIO(
            (
                "\n".join(samples["runner_images"][url.removeprefix(base)]) + "\n"
            ).encode()
        )

    def command(args, *, env, **_kwargs):
        assert "GH_TOKEN" not in env and "GITHUB_TOKEN" not in env
        if args[0] == "micromamba":
            target = args[args.index("--platform") + 1]
            if target == "osx-arm64":
                assert env["CONDA_OVERRIDE_OSX"] == "26.7.2"
            return json.dumps(samples["dry_run"][target])
        if args[:2] == ("git", "ls-remote"):
            return grammars[args[2].split("tree-sitter-")[-1]] + "\tHEAD\n"
        if args[:2] == ("git", "-C"):
            return grammars[args[2].split("tree-sitter-")[-1]] + "\n"
        if args[:2] == ("sudo", "apt-get"):
            return ""
        if args[0] == "dpkg-query":
            return "14.1.2-1ubuntu1"
        return {
            (
                "apt-cache",
                "policy",
                "graphviz",
            ): "graphviz:\n  Candidate: 14.1.2-1ubuntu1\n",
            ("dot", "-V"): "dot - graphviz version 12.2.1 (0)",
            ("gcc", "-dumpfullversion"): "15.2.0",
            ("gcc", "--version"): "Apple clang version 21.0.0 (clang-2100.1.1.101)",
            ("xcrun", "--show-sdk-version"): "26.5",
        }[args]

    clock = Mock(wraps=datetime)
    clock.now.return_value = datetime(2026, 11, 29, 3, 17, tzinfo=UTC)
    monkeypatch.setattr(inputs, "datetime", clock)
    monkeypatch.setattr(inputs, "urlopen", fetch)
    monkeypatch.setattr(inputs.subprocess, "check_output", command)
    monkeypatch.setattr(inputs.platform, "python_version", lambda: "3.14.10")
    monkeypatch.setattr(inputs.shutil, "which", lambda _: "C:/mingw64/bin/gcc.exe")
    monkeypatch.setenv("MAMBA_EXE", "micromamba")
    monkeypatch.setenv("GH_TOKEN", "fixture")
    monkeypatch.setenv("GITHUB_TOKEN", "fixture")
    monkeypatch.setenv("ImageVersion", image_versions["linux"])
    return image_versions


@pytest.mark.parametrize(
    ("argument", "diagnostic", "reason"),
    [
        (
            "apt-get",
            "E: Failed to fetch https://mirror/index  403  Forbidden",
            "APT package index: HTTP 403",
        ),
        (
            "osx-arm64",
            "Transfer finalized, status: 403 [url]",
            "macos Graphviz solve: HTTP 403",
        ),
        (
            "win-64",
            "Transfer finalized, status: 503 [url]",
            "windows Graphviz solve: HTTP 503",
        ),
        (
            "ls-remote",
            "The requested URL returned error: 403",
            "python grammar HEAD: HTTP 403",
        ),
        ("ls-remote", "unable to resolve host", "python grammar HEAD: exit 1"),
    ],
)
def test_tool_lookup_failure(
    published_inputs, monkeypatch, argument, diagnostic, reason
):
    import ci_nightly_inputs as inputs

    command = inputs.subprocess.check_output

    def fail(args, **kwargs):
        if argument in args:
            # micromamba keeps stdout JSON separate from stderr.
            if args[0] == "micromamba":
                assert kwargs["stderr"] == subprocess.PIPE
                raise subprocess.CalledProcessError(1, args, stderr=diagnostic)
            raise subprocess.CalledProcessError(1, args, output=diagnostic)
        return command(args, **kwargs)

    monkeypatch.setattr(inputs.subprocess, "check_output", fail)
    with pytest.raises(ValueError) as captured:
        inputs.expected()
    assert str(captured.value) == reason


def test_full_job_and_decision_tool_markers_agree(
    published_inputs, input_samples, tmp_path, monkeypatch
):
    import ci_nightly_inputs as inputs

    monkeypatch.chdir(tmp_path)
    # Small known bytes exercise the Codecov checksum without shipping an executable.
    (tmp_path / "codecov").write_bytes(b"fixture Codecov CLI\n")
    expected = inputs.expected()
    assert expected.keys() == published_inputs.keys()
    for lane, image in published_inputs.items():
        monkeypatch.setenv("ImageVersion", image)
        if lane in input_samples["conda_meta"]:
            prefix = tmp_path / lane
            (prefix / "conda-meta").mkdir(parents=True)
            monkeypatch.setenv("GRAPHVIZ_ENV", str(prefix))
            for pkg in input_samples["conda_meta"][lane]:
                (prefix / "conda-meta" / f"{pkg['name']}.json").write_text(
                    json.dumps(pkg), encoding="utf-8"
                )
        observed = inputs.observed(lane)
        assert observed == expected[lane], lane
        assert inputs.marker(lane, REVISION, observed) == inputs.marker(
            lane, REVISION, expected[lane]
        )


def test_measurement_permission_fallback(nightly, monkeypatch):
    calls = []

    def lookup(path, *, authenticated=True):
        calls.append(authenticated)
        assert path.endswith("/runs/22/attempts/1/jobs?per_page=100")
        if authenticated:
            raise HTTPError(
                path,
                403,
                "Forbidden",
                {},
                BytesIO(b'{"message":"Resource not accessible by integration"}'),
            )
        return response(
            "jobs",
            [
                {
                    "name": "nightly-decision",
                    "run_id": 22,
                    "status": "completed",
                    "started_at": NOW.isoformat(),
                    "completed_at": (NOW + timedelta(seconds=30)).isoformat(),
                }
            ],
        )

    monkeypatch.setattr(nightly, "github_json", lookup)
    assert nightly.decision_minutes(22, 1) == 0.5
    assert calls == [True, False]
