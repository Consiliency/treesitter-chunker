---
automation:
  suite_command: ".venv/bin/python -m pytest -q -n 0 -p no:cacheprovider tests/test_ci_scope_policy.py"
---

# Detailed plan: Explain a deleted PR fork in the changes job

## Task

**Outcome served:** A contributor can tell why CI blocked a PR after its head fork was deleted and how to submit the same commits for classification.

Files owned: `scripts/ci_changes.py`, `tests/test_ci_scope_policy.py`, `CONTRIBUTING.md`.

Depends on: None. The routing code, tests and guide at `6d169ec5` match `origin/main` at `3d66d91c`.

Conflicts with: treesitter-chunker#666 adds a coverage test to `tests/test_ci_scope_policy.py` and coverage guidance alongside CI routing in `CONTRIBUTING.md`. treesitter-chunker#644 slice b also shares both files. treesitter-chunker#566 edits the guide's validation commands. Other plans sharing the guide are treesitter-chunker#481, treesitter-chunker#593, treesitter-chunker#594, treesitter-chunker#610, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#654 and treesitter-chunker#678.

For treesitter-chunker#657, document the recovery and put it in the failing
`changes` step's log. Keep a missing head repository fatal. Only a successful
classification of the real PR diff may produce routing outputs.

## Research summary

At `6d169ec5`, `pr_changes` validates the SHAs, fetches the base, then passes a null head repository to `repo_url`, which indexes `repo["full_name"]` (`scripts/ci_changes.py:98–104,122–129`).
The failure already propagates through `detect` and `main` before either Actions file is written (`scripts/ci_changes.py:158–160,172–188`).
The workflow runs this script directly, and its always-run Phase C gate requires a successful `changes` result (`.github/workflows/ci.yml:31–46,596–615`, `scripts/ci_gate.py:25–31`).
The routing guide describes rejected jobs at `CONTRIBUTING.md:248–257` but gives no remedy for a deleted fork.
The guard diagnoses an explicit `head.repo: null`. If a rerun's payload still names the deleted fork, a successful base fetch leads to a failed head fetch. The offline missing-remote probe reported `CalledProcessError` with Git exit 128. The wrapper captures Git's stderr (`scripts/ci_changes.py:81–95`). GitHub documents reuse of the original SHA and ref. The probe used synthetic repository metadata. [GitHub rerun documentation](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/re-run-workflows-and-jobs)

Reproduced from the checkout root with a synthetic PR payload. The stub stands
in for a successful base fetch. Event handling and URL validation are real.

```bash
PYTHONPATH=scripts .venv/bin/python -B - <<'PY'
from unittest.mock import patch
from ci_changes import detect

event = {
    "repository": {"default_branch": "main"},
    "pull_request": {
        "base": {"sha": "a" * 40, "ref": "main", "repo": {"full_name": "org/base"}},
        "head": {"sha": "b" * 40, "repo": None},
    },
}
with patch("ci_changes.fetch_object"):
    try:
        detect("pull_request", event)
    except Exception as exc:
        raise SystemExit(f"{type(exc).__name__}: {exc}") from None
PY
```

The command exited 1 and printed

```text
TypeError: 'NoneType' object is not subscriptable
```

## Changes

### `scripts/ci_changes.py` (modify)

- `pr_changes` — modify the input check between `base_url = repo_url(base["repo"])` and the first `fetch_object`. Read `head_repo = head["repo"]`. If `head_repo is None`, raise `ValueError("The PR head repository no longer exists. Open a new PR from a live branch.")`. Use `repo_url(head_repo)` for the existing head fetch.
- Use the explicit JSON null as the discriminator. A missing key, an empty repository object, a malformed name, a bad SHA and an ordinary Git failure retain their own validation paths. Putting the guard before the base fetch makes the remedy visible even if the runner cannot contact the base.
- Propagate the exception through the script entry point. Returning an empty list would invoke `classify([])` and emit a successful light route (`scripts/ci_changes.py:40–42,72–78`). Substituting a ref, emitting default flags, or bypassing classification would likewise violate the PR routing contract.
- Keep the existing success protocol. The gate reads `"schema"`, `"policy"`, `"code"`, `"docs"` and `"full"`, and checks `outputs["schema"] != "1" or outputs["policy"] != "true"` (`scripts/ci_gate.py:29–34`). The new text belongs only in the failure diagnostic.

### `tests/test_ci_scope_policy.py` (modify)

- Add a small `pr_event` fixture with default branch `main`, base ref `main`, distinct 40-character lowercase hex SHAs (`"a" * 40` and `"b" * 40`; `oid` rejects uppercase) and two valid `full_name` values. Each test receives a fresh dictionary.
- Add `test_deleted_head_fork_fails_changes_without_outputs`. Set just `pull_request.head.repo` to `None`. Serialize the payload to a UTF-8 JSON file under `tmp_path`. Preseed two files with distinct known bytes so a partial append or truncation is observable.
- Run `[sys.executable, str(ROOT / "scripts/ci_changes.py")]` with `subprocess.run`, `cwd=tmp_path`, captured text streams and `check=False`. Pass the inherited environment plus `GITHUB_EVENT_NAME=pull_request`, `GITHUB_EVENT_PATH`, `GITHUB_OUTPUT`, `GITHUB_STEP_SUMMARY`, `GIT_ALLOW_PROTOCOL=""` and `PYTHON_COLORS=0` (so an inherited `FORCE_COLOR` cannot color the traceback). This exercises the workflow command offline.
- Require a nonzero process status, empty stdout, and both preseeded files byte-for-byte intact. Assert the final stderr line equals the independent literal `ValueError: The PR head repository no longer exists. Open a new PR from a live branch.`
- Add `test_malformed_pr_repository_is_not_a_deleted_fork`. Parameterize an absent head `repo` key, a head repo of `{}`, and an invalid non-null head `full_name` of `"bad name"`. Stub only `changes.fetch_object` to avoid Git I/O. Call `changes.detect("pull_request", pr_event)` and require respectively `KeyError("repo")`, `KeyError("full_name")`, and `ValueError("invalid repository")` using the exception type and `.args`.
- Reuse `test_real_pr_graph_and_force_push` and `test_non_default_base_diff_joins_the_union` as live-head controls. They derive expected routes from known commits (`tests/test_ci_scope_policy.py:299–328,352–369`). Existing `test_gate_rejects_nonpassing_results` and `test_gate_skip_contract_and_mutations` cover a failed or skipped `changes` job (`tests/test_ci_scope_policy.py:404–422`).

- Add `test_live_pr_fetches_head_sha_from_fork`. Use the valid `pr_event` fixture with base `org/base` at `"a" * 40` and head `fork/head` at `"b" * 40`. Record `changes.fetch_object(url, sha)` calls and raise a test-local exception on the second call. Call `changes.pr_changes(pr_event)` under `pytest.raises` for that exception. Assert the entire call list equals `[("https://github.com/org/base.git", "a" * 40), ("https://github.com/fork/head.git", "b" * 40)]`. The real-Git controls cannot see this: they create the head commit in the working repository.

### `CONTRIBUTING.md` (modify)

- Add this paragraph after the PR routing paragraph ending in `[skip ci]` and before the nightly paragraph.

  > If the head fork was deleted, `changes` cannot classify the PR and `CI gate` blocks the merge. When the event reports a missing head repository, the changes log says the PR head repository no longer exists. If an older run still names the fork, its rerun can fail fetching the head commit. Push the commits to a live branch and open a new PR from that branch.

## Documentation impact

The contributor guide is the recovery reference. “Open a new PR” gives a
concrete action even when the original fork and branch have disappeared.
This affects a contributor-facing CI diagnostic only.

## Dependencies & order

1. Add the tests and confirm that the deleted-fork case fails on the baseline.
2. Add the guard in `pr_changes` and rerun the focused tests.
3. Add the recovery paragraph and run the routing, documentation and quality checks below.

## Verification

Use the locked Python 3.14 environment. Check headroom before each run and run one command at a time. The regression needs no hosted PR or fork deletion.

```bash
.venv/bin/python -m pytest -q -n 0 -p no:cacheprovider tests/test_ci_scope_policy.py -k 'deleted_head_fork or malformed_pr_repository or live_pr_fetches_head_sha_from_fork'
.venv/bin/python -m pytest -q -n 0 -p no:cacheprovider tests/test_ci_scope_policy.py
.venv/bin/python -B - <<'PY'
from pathlib import Path

guide = " ".join(Path("CONTRIBUTING.md").read_text(encoding="utf-8").split())
routing = guide.split("CI routing (", 1)[1].split("Nightly and manual", 1)[0]
assert "head fork was deleted" in routing and "`CI gate` blocks the merge" in routing
assert "rerun can fail fetching the head commit" in routing
assert "live branch and open a new PR from that branch" in routing
PY
.venv/bin/ruff check tests/test_ci_scope_policy.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check scripts/ci_changes.py tests/test_ci_scope_policy.py
git diff --check -- scripts/ci_changes.py tests/test_ci_scope_policy.py CONTRIBUTING.md
```

At implementation closeout, run `.venv/bin/python scripts/mypy_gate.py` once. It checks `chunker/` and `cli/`. [executive] After verification passes, use `Closes Consiliency/treesitter-chunker#657` in the implementation PR.

Apply each mutation separately in a disposable copy of the candidate. Run the focused pytest command for code mutations and the contributor-guide check for the prose mutation. Restore the candidate between runs.

| Mutation | Edit | Required failure |
| --- | --- | --- |
| Remove the diagnostic | Delete the explicit null guard. | `test_deleted_head_fork_fails_changes_without_outputs` loses the final stderr diagnosis. |
| Fabricate an empty diff | Replace the null-case raise with `return []`. | The same test sees exit 0 and routing outputs. |
| Skip classification | In `detect`, return successful all-lane flags for a null PR head repo. | The same test rejects the successful exit and emitted flags even though every lane was requested. |
| Publish before failure | Append `code=false` to `GITHUB_OUTPUT` before raising the correct error. | The same test detects the changed output bytes even with the expected stderr and exit status. |
| Print a success summary before failure | Print a routing summary to stdout immediately before raising the correct error. | The same test fails its empty-stdout assertion with both seeded files intact. |
| Treat malformed metadata as deletion | Use `head.get("repo")` or replace `is None` with a falsiness check. | The missing-key or empty-object case of `test_malformed_pr_repository_is_not_a_deleted_fork` receives the deletion message. |
| Fetch the wrong commit | Replace `head_sha` with `base_sha` in the head fetch. | `test_live_pr_fetches_head_sha_from_fork` fails on the second recorded pair. |
| Lose the recovery step | Remove the sentence directing the contributor to a new PR. | The contributor-guide assertion above fails. |

## Acceptance criteria

- [ ] The focused pytest command proves that a null head repository exits nonzero, explains the cause and remedy, and publishes no routing outputs or success summary.
- [ ] The same command proves that missing or malformed non-null metadata retains its own diagnostic.
- [ ] The live-head test records the base URL and SHA first and the fork URL and head SHA second. Substituting the base SHA for the head SHA fails that test.
- [ ] The complete routing test file passes with its real-Git, failed-job, skipped-job and workflow topology cases.
- [ ] The contributor-guide check finds the blocked gate, the older run's possible head-fetch failure and the live-branch remedy together in the PR routing section.
- [ ] The named mutations fail their corresponding checks. Ruff, Black, the mypy gate and the scoped diff check exit zero on the candidate.

## Owner decisions

None.
