---
automation:
  suite_command: ".venv/bin/python -m pytest -q -n 0 -p no:cacheprovider tests/test_workflow_permissions_policy.py"
---

# Detailed plan: Harden the write-checkout policy (spelling, every step, local actions)

## Task

**Outcome served:** standalone: a workflow edit cannot put a persisted write token back by respelling `actions/checkout`, by adding a second checkout, or by hiding the checkout in a local composite action.

Files owned: `tests/test_workflow_permissions_policy.py`.

Depends on: None. Base is `6d169ec5` (8.0.0).

Conflicts with: none by file. treesitter-chunker#657 owns `scripts/ci_changes.py`, `tests/test_ci_scope_policy.py`, `CONTRIBUTING.md`; treesitter-chunker#666 owns `.github/workflows/ci.yml`, `tests/test_ci_scope_policy.py`, `CONTRIBUTING.md`; treesitter-chunker#610 targets `tests/test_release_hygiene_policy.py` and contributor docs. This plan edits none of those. It adds no test file, so the shared `policy` command (`.github/workflows/ci.yml:66`), `POLICIES` (`tests/test_ci_scope_policy.py:28-37`) and `scripts/run_ci_smoke.py:102` stay untouched. Workflow-editing issues (treesitter-chunker#536, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#666) stay compatible unless they add a local action or a respelled checkout to a write job; the treesitter-chunker#666 plan edits only the read-only `platform` job.

For treesitter-chunker#670: (1) match `actions/checkout` whatever its spelling, (2) commit multi-step fixtures, (3) assess local composite actions in write jobs and pick a bounded contract. Keep the sibling permission checks and the fail-closed handling of malformed steps. Do not extend the rule to read-only jobs.

## Research summary

The policy is `_assert_write_checkouts_do_not_persist` (`tests/test_workflow_permissions_policy.py:113-128`), added by treesitter-chunker#668 (`56b7fc8e`). It runs on all eight workflows (`:131-133`) and on fixtures (`:136-175`). The matcher at `:123` is `step.get("uses", "").split("@", 1)[0] == "actions/checkout"`: exact and case-sensitive.

Reproduction at `6d169ec5`, from the repository root:

```bash
.venv/bin/python -B - <<'EOF'
import importlib.util
spec = importlib.util.spec_from_file_location("policy", "tests/test_workflow_permissions_policy.py")
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)
safe = {"uses": "actions/checkout@pin", "with": {"persist-credentials": False}}
unsafe = {"uses": "actions/checkout@pin"}
for label, steps in [
    ("canonical", [unsafe]),
    ("case variant", [{"uses": "Actions/Checkout@pin"}]),
    ("safe first, unsafe later", [safe, unsafe]),
    ("local wrapper", [safe, {"uses": "./.github/actions/checkout-wrapper"}]),
]:
    job = {"permissions": {"contents": "write"}, "steps": steps}
    try:
        policy._assert_write_checkouts_do_not_persist({"jobs": {"publish": job}}, "f.yml")
    except AssertionError:
        print(label, "-> REJECTED")
    else:
        print(label, "-> ACCEPTED")
EOF
```

Output: `canonical -> REJECTED`, `case variant -> ACCEPTED`, `safe first, unsafe later -> REJECTED`, `local wrapper -> ACCEPTED`.

- Item 1 reproduces. Padding (`" actions/checkout@pin"`), a trailing slash, a sub-path, a backslash separator (`actions\checkout@pin`), an empty segment (`actions//checkout@pin`) and a leading slash are also accepted.
- The matcher must be at least as wide as the public step parser. `actions/runner` at `cab9d1c3`, `src/Sdk/DTPipelines/Pipelines/ObjectTemplating/PipelineTemplateConverter.cs:629-644`, splits the part before `@` on `/` and `\`, drops empty segments, and names the repository from the first two. Limit: source read only; no workflow was run, and the service-side parser is not public.
- A sub-path stays matched as checkout (the reviews differed). The parser keeps the remaining segments as a directory, and `src/Runner.Worker/ActionManager.cs:1421-1426` joins it onto the download directory without normalising it, so a path such as `.` or `sub/..` can still name the root action (same limit: source read only). A root-only matcher would have to model path resolution on each runner OS, and what a sub-directory holds depends on the tree at the pinned ref, which this policy does not read. The wide match costs nothing: `actions/checkout` at the pinned commit `df4cb1c0` holds one manifest, the root `action.yml` (118 tree entries, no `Dockerfile`, no symlink), so no distinct sub-directory action exists.
- Item 2 is a coverage gap, not a bug. With the loop changed to `job.get("steps", [])[:1]`, a scratch copy of the file still gave `42 passed`, the same as the unmutated copy.
- Malformed steps fail closed today by raising: a string or null step and a null or numeric `uses` raise `AttributeError`; `steps: null` raises `TypeError`; `with: null` is rejected by the assertion.
- The allow-list tests need no spelling change. `OIDC_ACTIONS` (`:199-201`) and `DEPLOY_ACTIONS` (`:230`) reject any spelling they do not list. Only the checkout matcher can be skipped.

### Composite-boundary assessment (item 3)

Inventory on `6d169ec5`:

- Local actions: none. `git ls-files | grep -iE '(^|/)action\.ya?ml$'` prints nothing and `.github/actions/` does not exist.
- Steps with `uses: ./...`: none (`grep -rnE "uses:\s*['\"]?\./" .github/workflows` prints nothing). `docker://` steps: none.
- Steps with `uses: $/...`: none (`grep -rnE "uses:\s*['\"]?\\$/" .github/workflows` prints nothing). `$/path` is GitHub's documented self-repository form (workflow syntax, "Using an action in the same repository as the workflow at the running commit"); it needs no checkout first. The runner parses it at `PipelineTemplateConverter.cs:614` (`PipelineConstants.cs:55-63`) and treats `.\` like `./` at `:606`.
- Reusable-workflow calls: none, and already rejected for every job (`:99`).
- Jobs with a write scope: five.

| Job | Write scope | `uses` steps | Existing limit on its actions |
|---|---|---|---|
| `ci.yml:nightly-failure` | `issues` | none (one `run` step) | no action allowed (`:259`) |
| `baml-grammar-wheels.yml:publish` | `id-token` | download-artifact x2, pypi-publish | `OIDC_ACTIONS` allow-list (`:35`, `:199-201`) |
| `release.yml:publish-to-pypi` | `id-token` | download-artifact, pypi-publish | `OIDC_ACTIONS` allow-list |
| `docs.yml:deploy` | `contents` | checkout (`docs.yml:61-63`), download-artifact, gh-pages | exact set `DEPLOY_ACTIONS`, no `./` (`:227-230`) |
| `release.yml:create-release` | `contents` | checkout (`release.yml:287-290`), download-artifact, action-gh-release | none: only the presence of the release action is required (`:27`, `:110`) |

Finding: four of the five jobs already refuse an unlisted action. `create-release`, and any future write job, would accept a local wrapper, and the policy would not read the checkout inside it.

Contract chosen: **a job that holds a write scope may not use a local action.** This is an empty allow-list. The issue asks for a contract before enforcement expands; this plan proposes it and enforces it in one PR, so the choice is listed under Owner decisions. The policy function enforces it, so it covers all five jobs, inherited permissions and future jobs. It costs nothing today (no local action exists) and rejects the local forms (`./`, `.\`, `$/`) in direct steps of write jobs. An action of this repository named as `owner/repo/path@ref` is a remote reference and stays a non-goal. A PR that needs a wrapper must first replace the rejection with a reviewed traversal: one level deep, `runs.using: composite` only, the action file present in the repository, nested local actions rejected, both rules applied to its steps.

Rejected: building that traversal now (no consumer, so it would ship untested against a real action); an action allow-list for `create-release` (it polices remote actions, which is wider than this issue).

Documented non-goals, written into the code comment: the internals of remote actions, including an action of this repository named by its slug; jobs without a write scope (`build-wheels.yml` and three `release.yml` jobs check out without the setting, `release.yml:44,100,210`); any general token-exfiltration guarantee.

## Changes

### `tests/test_workflow_permissions_policy.py` (modify)

- `_assert_write_checkouts_do_not_persist` — modify — replace base lines 113-128 with the block below. Only base line 123 is deleted; every other base line stays byte-identical.
- `CHECKOUT_ACTION`, `_action_repository` — add — one normalised identity for the checkout matcher. Do not use it in `_actions` (`:69-74`) or the OIDC check; the allow-lists must keep exact spelling.
- Seven test functions and their fixtures — add — insert the second block directly above `test_every_write_grant_is_still_needed`.
- Do not touch `_scopes`, `test_workflow_and_jobs_declare_least_privilege` or any other existing test. Do not rename existing tests.

Policy block (verified in scratch: ruff and black clean with the repository configuration):

```python
# Write-checkout policy (treesitter-chunker#576, treesitter-chunker#670). It
# reads the direct steps of every job that holds a write scope and does not
# open the actions those steps call. Two rules follow:
#
# * every checkout step sets ``persist-credentials: false``, at any position
#   in the job and however ``actions/checkout`` is spelled;
# * no step uses an action from this repository by a local form (``./...``,
#   ``.\...`` or ``$/...``). A local composite action could check out with a
#   persisted token where this policy cannot see it, so a wrapper stays
#   rejected until a reviewed change teaches the policy to read it.
#
# Not covered: what a remote action does internally (that includes an action
# of this repository named as ``owner/repo/path@ref``), and jobs without a
# write scope. This is not a recursive trust boundary and not a guarantee
# against token exfiltration.
CHECKOUT_ACTION = "actions/checkout"


def _action_repository(uses: str) -> str:
    """Return the case-folded ``owner/repo`` of a ``uses:`` value.

    Case, padding, a backslash separator, an empty path segment or a trailing
    slash must not let a checkout skip the rule. The path after ``owner/repo``
    is ignored, so every action in the checkout repository must set the input:
    this policy does not decide which paths (``.``, ``sub/..``) name the root
    action. The match is deliberately wide (fail closed); it does not claim
    that GitHub resolves each spelling.
    """
    path = uses.split("@", 1)[0].strip().casefold().replace("\\", "/")
    return "/".join([part for part in path.split("/") if part][:2])


def _assert_write_checkouts_do_not_persist(workflow: dict, where: str) -> None:
    for name, job in workflow["jobs"].items():
        # A job mapping replaces the workflow mapping, including an empty one.
        permissions = job.get("permissions", workflow.get("permissions", {}))
        holds_write = permissions == "write-all" or (
            isinstance(permissions, dict) and "write" in permissions.values()
        )
        if not holds_write:
            continue
        # No coercion: a step that is not a mapping, or a ``uses`` that is not
        # a string, raises and so fails the policy.
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            # A value starting with a dot (``./``, ``.\``) or a dollar sign
            # (``$/``) is treated as an action from this repository.
            assert not uses.strip().startswith(
                (".", "$")
            ), f"{where}:{name}: local action {uses!r} in a write job"
            if _action_repository(uses) == CHECKOUT_ACTION:
                assert (step.get("with") or {}).get(
                    "persist-credentials"
                ) is False, (
                    f"{where}:{name}: checkout must set persist-credentials: false"
                )
```

Tests block:

```python
SAFE_CHECKOUT = {"uses": "actions/checkout@pin", "with": {"persist-credentials": False}}
UNSAFE_CHECKOUT = {"uses": "actions/checkout@pin"}


def _write_job(steps: object, permissions: object = None) -> dict:
    # ``None`` means the default; an explicit ``{}`` is kept as given.
    if permissions is None:
        permissions = {"contents": "write"}
    job = {"permissions": permissions, "steps": steps}
    return {"permissions": {}, "jobs": {"publish": job}}


@pytest.mark.parametrize(
    "spelling",
    [
        "Actions/Checkout@pin",
        "ACTIONS/CHECKOUT@pin",
        "actions/Checkout@pin",
        " actions/checkout@pin",
        "actions/checkout/@pin",
        "actions/checkout/sub@pin",
        "actions/checkout/.@pin",
        "actions\\checkout@pin",
        "actions//checkout@pin",
        "/actions/checkout@pin",
    ],
)
def test_write_checkout_policy_normalizes_action_spelling(spelling: str) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(
            _write_job([{"uses": spelling}]), "fixture.yml"
        )
    safe = {"uses": spelling, "with": {"persist-credentials": False}}
    _assert_write_checkouts_do_not_persist(_write_job([safe]), "fixture.yml")


@pytest.mark.parametrize(
    "uses",
    [
        "actions/checkout-extra@pin",
        "other/checkout@pin",
        "actions/setup-python@pin",
        "checkout@pin",
    ],
)
def test_write_checkout_policy_ignores_other_actions(uses: str) -> None:
    _assert_write_checkouts_do_not_persist(_write_job([{"uses": uses}]), "fixture.yml")


@pytest.mark.parametrize(
    "steps",
    [
        [SAFE_CHECKOUT, {"run": "true"}, UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT],
        [SAFE_CHECKOUT, UNSAFE_CHECKOUT, SAFE_CHECKOUT],
    ],
    ids=["safe-first-unsafe-later", "unsafe-first-safe-later", "unsafe-between-safe"],
)
def test_write_checkout_policy_checks_every_checkout_step(steps: list) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


def test_write_checkout_policy_accepts_several_safe_checkouts() -> None:
    steps = [SAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize(
    "uses",
    [
        "./.github/actions/checkout-wrapper",
        "./",
        " ./padded",
        "../outside",
        ".\\windows",
        "$/.github/actions/checkout-wrapper",
    ],
)
def test_write_checkout_policy_rejects_local_actions(
    inherited: bool, uses: str
) -> None:
    workflow = _write_job([SAFE_CHECKOUT, {"uses": uses}], {"id-token": "write"})
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="local action"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("permissions", [{}, {"contents": "read"}])
@pytest.mark.parametrize("uses", ["./.github/actions/setup", "$/examples/hello-world"])
def test_write_checkout_policy_ignores_local_actions_without_write(
    permissions: dict, uses: str
) -> None:
    job = {"permissions": permissions, "steps": [{"uses": uses}]}
    _assert_write_checkouts_do_not_persist(
        {"permissions": {"contents": "write"}, "jobs": {"build": job}}, "fixture.yml"
    )


@pytest.mark.parametrize(
    "steps",
    [
        ["actions/checkout@pin"],
        [None],
        [{"uses": None}],
        [{"uses": 7}],
        [{"uses": "actions/checkout@pin", "with": None}],
        [{"uses": "actions/checkout@pin", "with": "persist-credentials"}],
        None,
    ],
    ids=[
        "step-is-a-string",
        "step-is-null",
        "uses-is-null",
        "uses-is-a-number",
        "with-is-null",
        "with-is-a-string",
        "steps-is-null",
    ],
)
def test_write_checkout_policy_fails_closed_on_malformed_steps(steps: object) -> None:
    with pytest.raises((AssertionError, AttributeError, TypeError)):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")
```

Oracle: every fixture is a hand-written workflow mapping with literal `uses` strings; none is produced by `_action_repository`. The eight real workflows are the second oracle through the unchanged `test_write_jobs_do_not_persist_checkout_credentials`.

## Documentation impact

None — the rule is a CI policy test with no user-facing surface. Its scope and non-goals live in the comment above the policy, and each failure message names the rule. `CONTRIBUTING.md` has no section on workflow permissions today, and treesitter-chunker#576 added no changelog entry.

## Dependencies & order

0. [owner] Before execution starts, the owner may pick the alternative under Owner decisions. With no answer, the default ships.
1. Insert the tests block first and run the suite command. Expect `22 failed, 61 passed`: ten `normalizes_action_spelling` cases and twelve `rejects_local_actions` cases. The other new tests pass at base; the mutations below guard them.
2. Replace the policy block. Expect `83 passed` (42 at base plus 41).
3. Commit, then run the verification commands and the mutations.
4. [executive] Open the PR with `Closes Consiliency/treesitter-chunker#670` in the body. The PR body states that item 3 is delivered as an enforced empty allow-list (no repository-local action in a write job), that a wrapper needs the reviewed traversal described in this plan first, and that documentation only was the alternative under Owner decisions. The `policy` lane (`.github/workflows/ci.yml:66`) runs this file. No release, tag or branch-protection change is needed.

## Verification

Check headroom first (`free -h`, `/proc/loadavg`). Everything below is one small file, run serially.

```bash
.venv/bin/python -m pytest -q -n 0 -p no:cacheprovider tests/test_workflow_permissions_policy.py
.venv/bin/ruff check tests/test_workflow_permissions_policy.py
.venv/bin/black --check tests/test_workflow_permissions_policy.py
git diff --check origin/main...HEAD
git diff --stat origin/main...HEAD
git diff origin/main...HEAD -- tests/test_workflow_permissions_policy.py | grep -c '^-[^-]'
```

Expected: `83 passed`; ruff and black clean; no whitespace errors; one file changed; the last command prints `1` (only base line 123 is removed). `scripts/mypy_gate.py` checks `chunker/` and `cli/` only (`scripts/mypy_gate.py:29-38`), so it is unaffected; run it with the normal pre-push block.

Mutations: apply each edit to the committed file, run the suite command, confirm the named tests fail, then `git restore tests/test_workflow_permissions_policy.py` and confirm `git status --short` is empty. All fourteen were run in scratch against these exact blocks. A mutation may fail more tests than its row names; the named ones are the minimum. Names are abbreviated; each starts with `test_write_checkout_policy_`. pytest prints a backslash in a test id as `\\`.

| ID | Edit | Must fail |
|---|---|---|
| M670-case | delete `.casefold()` | `normalizes_action_spelling` for the three case variants |
| M670-padding | delete `.strip()` inside `_action_repository` | `normalizes_action_spelling[ actions/checkout@pin]` |
| M670-backslash | delete `.replace("\\", "/")` | `normalizes_action_spelling[actions\\checkout@pin]` |
| M670-empty-segment | `[part for part in path.split("/") if part][:2]` becomes `path.split("/")[:2]` | `normalizes_action_spelling[actions//checkout@pin]` and `[/actions/checkout@pin]` |
| M670-subpath | delete `[:2]` | `normalizes_action_spelling[actions/checkout/sub@pin]` and `[actions/checkout/.@pin]` |
| M670-prefix | `== CHECKOUT_ACTION` becomes `.startswith(CHECKOUT_ACTION)` | `ignores_other_actions[actions/checkout-extra@pin]` |
| M670-first-step | loop over `job.get("steps", [])[:1]` | `checks_every_checkout_step[safe-first-unsafe-later]` and `[unsafe-between-safe]` |
| M670-last-step | loop over `job.get("steps", [])[-1:]` | `checks_every_checkout_step[unsafe-first-safe-later]` and `[unsafe-between-safe]` |
| M670-local-allowed | delete the local-action `assert` | all twelve `rejects_local_actions` cases |
| M670-local-prefix | `(".", "$")` becomes `("./", "$")` | `rejects_local_actions[../outside-*]` and `[.\\windows-*]` (four cases) |
| M670-self-repository | `(".", "$")` becomes `"."` | `rejects_local_actions[$/.github/actions/checkout-wrapper-False]` and `[-True]` |
| M670-read-jobs | delete `if not holds_write: continue` | all four `ignores_local_actions_without_write` cases |
| M670-coerce-uses | `uses = str(step.get("uses") or "")` | `fails_closed_on_malformed_steps[uses-is-null]` and `[uses-is-a-number]` |
| M670-skip-non-mapping | add `if not isinstance(step, dict): continue` as the first loop statement | `fails_closed_on_malformed_steps[step-is-a-string]` and `[step-is-null]` |

Edge cases: `actions/checkout` without a ref still matches, as at base (no fixture); a safely configured spelling variant is accepted, so normalising does not ban a spelling; a local action in a read-only job is not inspected.

## Acceptance criteria

- [ ] The suite command prints `83 passed`, and the base policy fails exactly the 22 cases named in step 1.
- [ ] Each of the fourteen mutations fails the tests named in its row, and the restored file passes.
- [ ] `git diff --stat origin/main...HEAD` lists only `tests/test_workflow_permissions_policy.py`, and the diff removes exactly one base line (line 123).
- [ ] The comment above the policy states the direct-steps limit, the local-action rule and the non-goals, and makes no claim about how GitHub resolves an alternate spelling.
- [ ] `ruff check` and `black --check` pass on the file; no workflow file changes.

## Owner decisions

1. **Local-action rule for write jobs (issue item 3).** The issue says to propose a contract before enforcement expands. This plan proposes the contract and, by default, enforces it in the same PR.
   - **Default (planned): enforce the empty allow-list.** A job that holds a write scope may not use an action from this repository by a local form (`./`, `.\`, `$/`). Consequence: no workflow changes today, because no such step exists. A later PR that needs a wrapper in a write job fails the `policy` lane until a reviewed change adds the one-level traversal described above.
   - **Alternative: document only.** Ship items 1 and 2 and state the gap. Consequence: `release.yml:create-release` and any future write job outside the two allow-listed groups accept a local wrapper whose checkout the policy cannot see; enforcement then needs a follow-up issue. Changes to this plan if chosen: drop the local-action comment and `assert` from the loop; delete the second bullet of the header comment ("Two rules follow" becomes "One rule follows") and add "an action from this repository used by a local form (`./`, `.\`, `$/`)" to its "Not covered" sentence; drop `test_write_checkout_policy_rejects_local_actions` and `test_write_checkout_policy_ignores_local_actions_without_write`; drop mutations M670-local-allowed, M670-local-prefix, M670-self-repository and M670-read-jobs (the base test `test_write_checkout_policy_accepts_safe_checkout` already guards read-only jobs). Counts become `10 failed, 57 passed` at step 1, `67 passed` at step 2 and ten mutations (these replace the counts in step 1, step 2, Verification and Acceptance criteria); still one base line removed. The PR body in step 4 says instead: "The empty allow-list is proposed. Enforcement is deferred to a follow-up." The acceptance criterion on the policy comment reads "the local-action inspection gap" instead of "the local-action rule". The counts and the ten mutations were run in scratch; the reworded header comment was not.

## Execution Policy

- execute: effort=low, reason=single test file, code and mutations already verified in scratch
