"""Exercise the scheduled decision with Actions-shaped records and zero network."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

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


def decide(nightly, records):
    def read(path):
        if "head_sha=" in path:
            return records["ticks"]
        if "created=" in path:
            return records["recent"]
        if "/artifacts?" in path:
            return records["artifacts"]
        if "/attempts/1/jobs?" in path:
            return records["jobs"]
        pytest.fail(f"unexpected API request {path}")

    return nightly.decide(read, REVISION, REPO_ID, 22, lambda: records["tools"])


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
        "48h",
        "older",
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
        "truncated",
    ],
)
def test_ineligible_runs_full(nightly, records, change):
    jobs = records["jobs"]["jobs"]
    artifacts = records["artifacts"]["artifacts"]
    prior = records["ticks"]["workflow_runs"][1]
    if change in {"48h", "older"}:
        for job in jobs:
            job["completed_at"] = (
                NOW - timedelta(hours=48, seconds=int(change == "older"))
            ).isoformat()
    elif change == "third":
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
    elif change == "truncated":
        records["recent"]["total_count"] += 1
    with pytest.raises(ValueError):
        decide(nightly, records)


def test_api_error_requests_full(nightly, monkeypatch, tmp_path):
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
    assert destination.read_text() == ""


def test_measure_after_job_completion(nightly, records, monkeypatch, tmp_path):
    from io import BytesIO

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
        "urlopen",
        lambda *_a, **_kw: BytesIO(json.dumps(response("jobs", [job])).encode()),
    )
    assert nightly.route("success", json.dumps(receipt)) == receipt
    assert '"decision_runner_minutes": 0.75' in summary.read_text()
    job["status"] = "in_progress"
    assert nightly.route("success", json.dumps(receipt)) is None


def test_skipped_tick_cannot_renew_or_replace_source(nightly, records):
    from copy import deepcopy

    # Tick 3 was full, 4 reused it, 5 can cite only the original full.
    current, full = records["ticks"]["workflow_runs"]
    full["run_started_at"] = full["created_at"] = (NOW - timedelta(days=2)).isoformat()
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
            return response("workflow_runs", history)
        if "/17/" in path:
            if "/artifacts?" in path:
                return response("artifacts", artifacts)
            return response("jobs", skipped_jobs)
        return records["artifacts" if "/artifacts?" in path else "jobs"]

    def decision():
        return nightly.decide(read, REVISION, REPO_ID, 22, lambda: records["tools"])

    receipt = decision()
    assert receipt["run_id"] == full["id"]
    assert receipt["age_seconds"] == 48 * 3600 - 1
    artifacts[0]["name"] = "nightly-reuse-9"
    with pytest.raises(ValueError, match="different full"):
        decision()
    artifacts[0]["name"] = "nightly-reuse-11"
    full["updated_at"] = (completed - timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError, match="stale"):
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
    from io import BytesIO

    import ci_nightly_inputs as inputs

    index = (
        "| Ubuntu [badge](https://img.shields.io/endpoint?url=https%3A%2F%2F"
        "gist.githubusercontent.com%2Fhosted-runners-images-bot%2Fabc123%2Fraw%2Fubuntu26.json)"
        " | x64 | `ubuntu-latest` or `ubuntu-26.04` | [ubuntu-26.04] |\n"
        "[ubuntu-26.04]: https://github.com/actions/runner-images/blob/main/images/ubuntu/Ubuntu2604-Readme.md"
    )
    base = "https://raw.githubusercontent.com/actions/runner-images/main"
    replies = {
        f"{base}/images/ubuntu/Ubuntu2604-Readme.md": b"- Image Version: 20261122.9.1\n",
        "https://gist.githubusercontent.com/hosted-runners-images-bot/abc123/raw/ubuntu26.json": json.dumps(
            {"message": status, "schemaVersion": 1, "label": deployed}
        ).encode(),
    }
    monkeypatch.setattr(inputs, "urlopen", lambda url, **_: BytesIO(replies[url]))
    if eligible:
        assert "20261122.9.1" in inputs.image_catalog("ubuntu-latest", index, base)
    else:
        with pytest.raises(ValueError):
            inputs.image_catalog("ubuntu-latest", index, base)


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
