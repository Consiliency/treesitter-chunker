"""Authorize scheduled full-suite reuse using a completed, first-attempt run on main."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode

from ci_nightly_inputs import (
    LABELS,
    REPOSITORY,
    WORKFLOW,
    command,
    expected,
    github_json,
    identity,
    lookup,
    marker,
)

WORKFLOW_RUNS = "actions/workflows/ci.yml/runs"
MATRIX_JOB = "test (${{ matrix.python-version }}, ${{ matrix.platform }}, ${{ matrix.platform-family }})"
CONTROL_JOBS = {
    "changes",
    "nightly-decision",
    "policy",
    "controlled-linux",
    "docs",
    "CI gate",
}
REPORTS = {"documentation"} | {
    f"{tier}-skips-{os_name}"
    for tier in ("platform-core", "full-suite")
    for os_name in LABELS
}
MAX_AGE = timedelta(hours=48)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def api(path):
    return github_json(f"repos/{REPOSITORY}/{path}")


def page(data, field):
    items = data[field]
    require(
        isinstance(items, list) and len(items) == data["total_count"],
        f"incomplete {field}",
    )
    return items


def timestamp(value):
    parsed = datetime.fromisoformat(value)
    require(parsed.utcoffset() == timedelta(0), "expected a UTC timestamp")
    return parsed


def validate_receipt(receipt, revision, tick_id):
    require(
        receipt["revision"] == revision,
        "different repository, commit, tree or workflow inputs",
    )
    require(
        receipt["tick_id"] == tick_id and 0 < receipt["run_id"] < tick_id,
        "wrong run identity",
    )
    require(
        receipt["tick"] > 1 and receipt["tick"] % 3 != 0, "fresh full due on this tick"
    )
    require(1 <= receipt["distance"] <= 2, "third tick since full")
    age = timestamp(receipt["tick_started_at"]) - timestamp(receipt["completed_at"])
    require(
        timedelta(0) <= age < MAX_AGE, "full run is stale or unfinished at tick start"
    )
    require(receipt["age_seconds"] == age.total_seconds(), "incorrect receipt age")


def check_run(run, revision, repo_id, workflow_id):
    require(
        all(
            run[key]["id"] == repo_id
            and run[key]["full_name"] == REPOSITORY
            and run[key]["fork"] is False
            for key in ("repository", "head_repository")
        ),
        "untrusted repository or fork",
    )
    require(
        run["head_branch"] == "main"
        and run["path"] == WORKFLOW
        and run["workflow_id"] == workflow_id,
        "wrong workflow or branch",
    )
    require(
        run["head_sha"] == run["head_commit"]["id"] == revision["sha"]
        and run["head_commit"]["tree_id"] == revision["tree"],
        "commit/tree mismatch",
    )
    require(run["run_attempt"] == 1, "rerun has ambiguous prior results")


def evidence(read, run, repo_id):
    run_id = run["id"]
    with lookup("run artifacts"):
        data = read(f"actions/runs/{run_id}/artifacts?per_page=100")
    items = page(data, "artifacts")
    names = set()
    for item in items:
        origin = item["workflow_run"]
        require(
            origin["id"] == run_id
            and origin["head_sha"] == run["head_sha"]
            and origin["repository_id"] == origin["head_repository_id"] == repo_id
            and origin["head_branch"] == "main",
            "artifact origin mismatch",
        )
        require(
            item["expired"] is False
            and item["size_in_bytes"] > 0
            and re.fullmatch(r"sha256:[0-9a-f]{64}", item["digest"]),
            "missing artifact data",
        )
        require(item["name"] not in names, "ambiguous artifact name")
        names.add(item["name"])
    return names


def job_results(read, run, reused):
    run_id = run["id"]
    with lookup("run jobs"):
        data = read(f"actions/runs/{run_id}/attempts/1/jobs?per_page=100")
    rows = page(data, "jobs")
    jobs = {job["name"]: job for job in rows}
    matrix = {
        f"test (3.14, {label}, {os_name})": label for os_name, label in LABELS.items()
    }
    required = dict.fromkeys(CONTROL_JOBS, "ubuntu-latest")
    skipped = {"nightly-failure"}
    if reused:
        skipped.update({"test", MATRIX_JOB})
    else:
        required.update(test="ubuntu-latest", **matrix)
    require(
        len(rows) == len(jobs) and set(jobs) == required.keys() | skipped,
        "missing or unexpected job",
    )
    for name, job in jobs.items():
        require(
            job["run_id"] == run_id
            and job["head_sha"] == run["head_sha"]
            and job["status"] == "completed",
            f"incomplete job {name}",
        )
        if name in skipped:
            require(job["conclusion"] == "skipped", f"unexpected result for {name}")
        else:
            require(
                job["conclusion"] == "success" and job["labels"] == [required[name]],
                f"job or runner mismatch: {name}",
            )
    if not reused:
        for name in ("test", *matrix):
            steps = {s["name"]: s["conclusion"] for s in jobs[name]["steps"]}
            suites = ["Pytest"] if name == "test" else ["Run platform core tests"]
            if name in matrix and matrix[name] != LABELS["linux"]:
                suites.append("Full suite on primary Python")
            require(
                all(steps.get(s) == "success" for s in suites),
                f"missing suite on {name}",
            )
    # updated_at can change after the run. A later metadata update cannot renew the receipt.
    return min(
        timestamp(run["updated_at"]),
        max(timestamp(jobs[n]["completed_at"]) for n in required),
    )


def interval_runs(read, cutoff):
    for event in ("schedule", "workflow_dispatch"):
        query = urlencode(
            {
                "branch": "main",
                "event": event,
                "created": ">=" + cutoff.isoformat(),
                "per_page": 100,
            }
        )
        seen = set()
        number = 1
        total = None
        while True:
            with lookup(f"{event} interval history"):
                data = read(f"{WORKFLOW_RUNS}?{query}&page={number}")
            if total is None:
                total = data["total_count"]
            batch = data["workflow_runs"]
            require(
                data["total_count"] == total
                and len(batch) == min(100, total - len(seen)),
                "incomplete interval history",
            )
            for run in batch:
                require(
                    run["event"] == event and run["id"] not in seen,
                    "inconsistent interval page",
                )
                seen.add(run["id"])
                yield run
            if len(seen) == total:
                break
            number += 1


def check_interval(read, source, runs, revision, repo_id):
    # Include manual runs which started before the source but failed after it.
    # Workflow runs can last 35 days. Partial history always selects full.
    cutoff = timestamp(source["created_at"]) - timedelta(days=35)
    scheduled = []
    for other in interval_runs(read, cutoff):
        before_source = timestamp(other["created_at"]) < timestamp(source["created_at"])
        if (
            before_source
            and other["status"] == "completed"
            and timestamp(other["updated_at"]) < timestamp(source["created_at"])
        ):
            continue
        check_run(other, revision, repo_id, source["workflow_id"])
        if other["event"] == "schedule" and not before_source:
            scheduled.append(other["id"])
        if other["id"] != runs[0]["id"]:
            require(
                other["status"] == "completed" and other["conclusion"] == "success",
                "intervening CI did not succeed",
            )
    require(scheduled == [r["id"] for r in runs], "inconsistent scheduled history")


def decide(read, revision, repo_id, tick_id, current_inputs):
    query = urlencode(
        {
            "branch": "main",
            "event": "schedule",
            "head_sha": revision["sha"],
            "per_page": 3,
        }
    )
    with lookup("scheduled tick history"):
        history = read(f"{WORKFLOW_RUNS}?{query}")
    runs = history["workflow_runs"]
    tick = history["total_count"]
    require(
        len(runs) == min(tick, 3) and runs and runs[0]["id"] == tick_id,
        "incomplete tick history",
    )
    current = runs[0]
    require(all(r["event"] == "schedule" for r in runs), "non-scheduled candidate")
    check_run(current, revision, repo_id, current["workflow_id"])
    require(tick > 1 and tick % 3 != 0, "first or third scheduled tick on this commit")
    started = timestamp(current["run_started_at"])
    reused_sources = []
    for distance, run in enumerate(runs[1:], 1):
        check_run(run, revision, repo_id, current["workflow_id"])
        require(
            run["status"] == "completed" and run["conclusion"] == "success",
            "prior tick did not succeed",
        )
        require(
            (started.date() - timestamp(run["run_started_at"]).date()).days == distance,
            "missing scheduled tick",
        )
        names = evidence(read, run, repo_id)
        references = [n for n in names if n.startswith("nightly-reuse-")]
        finished = job_results(read, run, bool(references))
        require(
            timestamp(run["run_started_at"]) <= finished
            and timestamp(run["updated_at"]) <= started,
            "full or reused run was unfinished at tick start or has inconsistent timestamps",
        )
        if references:
            require(
                len(references) == 1 and "documentation" in names,
                "missing skip evidence",
            )
            reused_sources.append(references[0])
            continue
        require(
            all(n == f"nightly-reuse-{run['id']}" for n in reused_sources),
            "skips cite different full run",
        )
        receipt = {
            "run_id": run["id"],
            "revision": revision,
            "tick_id": tick_id,
            "tick": tick,
            "distance": distance,
            "completed_at": finished.isoformat(),
            "tick_started_at": started.isoformat(),
            "age_seconds": int((started - finished).total_seconds()),
        }
        validate_receipt(receipt, revision, tick_id)
        require(names.issuperset(REPORTS), "missing full or platform report")

        check_interval(read, run, runs[: distance + 1], revision, repo_id)
        tools = current_inputs()
        require(set(tools) == {"test", *LABELS}, "missing current input observations")
        missing = []
        details = []
        for lane, values in tools.items():
            key = marker(lane, revision, values)
            present = key in names
            if not present:
                missing.append(lane)
            details.append(
                {"lane": lane, "marker": key, "present": present, "expected": values}
            )
        report = (
            "Expected nightly tool evidence\n\n```json\n"
            + json.dumps(details, indent=2)
            + "\n```\n"
        )
        print(report)
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as stream:
                stream.write(report)
        require(
            not missing, "missing or changed tool evidence for: " + ", ".join(missing)
        )
        return receipt
    raise ValueError("no full result in the two preceding ticks")


def decision():
    try:
        revision = identity()
        receipt = decide(
            api,
            revision,
            int(os.environ["GITHUB_REPOSITORY_ID"]),
            int(os.environ["GITHUB_RUN_ID"]),
            expected,
        )
    except Exception as error:
        print(f"Run all three OSes: {error}")
        return
    print("Verified full run: " + json.dumps(receipt, sort_keys=True))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        output.write("reuse=" + json.dumps(receipt) + "\n")


def decision_minutes(tick_id: int, attempt: int) -> float:
    path = f"repos/{REPOSITORY}/actions/runs/{tick_id}/attempts/{attempt}/jobs?per_page=100"
    try:
        data = github_json(path)
    except HTTPError as error:
        # The routing job has contents:read. If Actions denies its token, the
        # completed public job record is also available without credentials.
        if (
            error.code != 403
            or b"Resource not accessible by integration" not in error.read()
        ):
            raise
        data = github_json(path, authenticated=False)
    (job,) = [
        j
        for j in page(data, "jobs")
        if j["name"] == "nightly-decision" and j["run_id"] == tick_id
    ]
    require(job["status"] == "completed", "decision job is unfinished")
    seconds = (
        timestamp(job["completed_at"]) - timestamp(job["started_at"])
    ).total_seconds()
    require(seconds >= 0, "invalid decision job time")
    return seconds / 60


def route(result, raw):
    """Revalidate the receipt. Measure the completed decision job independently."""
    receipt = None
    tick_id = int(os.environ["GITHUB_RUN_ID"])
    if result == "success" and raw:
        try:
            candidate = json.loads(raw)
            validate_receipt(candidate, identity(), tick_id)
            receipt = candidate
        except Exception as error:
            print(f"Run all three OSes: {error}")
    timing_error = None
    try:
        minutes = decision_minutes(tick_id, int(os.environ["GITHUB_RUN_ATTEMPT"]))
    except Exception as error:
        minutes = None
        timing_error = str(error)
    measurement = {
        "tick_id": tick_id,
        "decision": "reuse" if receipt else "full",
        "sha": os.environ["GITHUB_SHA"],
        "tree": command("git", "rev-parse", "HEAD^{tree}"),
        "run_id": receipt["run_id"] if receipt else None,
        "completed_at": receipt["completed_at"] if receipt else None,
        "age_seconds": receipt["age_seconds"] if receipt else None,
        "decision_runner_minutes": minutes,
        "timing_error": timing_error,
        "timing_url": f"https://github.com/{REPOSITORY}/actions/runs/{tick_id}/attempts/{os.environ['GITHUB_RUN_ATTEMPT']}",
    }
    print(json.dumps(measurement))
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as summary:
        summary.write(f"Nightly measurement: `{json.dumps(measurement)}`\n")
    return receipt


if __name__ == "__main__":
    decision()
