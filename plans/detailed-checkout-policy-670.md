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

## Amendment, 2026-12-06

Added during review of the pull request for this plan, at head `c759394b`. The text above is unchanged; where this section differs from it, this section governs.

### What the review found

The policy block above reads only the top-level entries of a job's `steps`. GitHub's workflow syntax also accepts a step entry `parallel:` whose members are `run` or `uses` steps. For such an entry the loop saw no `uses` on the wrapper, so in a write job a checkout with a persisted token, or a repository-local action, inside a group passed both rules. Those steps are written in the workflow file itself, so they fall under the issue's "every step" item, not under the composite-internals non-goal. The "Research summary" above did not list the step forms; that was the gap.

### Step forms

Source: `actions/languageservices` at `8e5973b4c9a14ebd526a44799823ac168dbcd291`, `workflow-parser/src/model/converter/steps.ts` (`convertStep`, lines 66-227) and the `steps-item` definition in `workflow-parser/src/workflow-v1.0.json`. Limit: source read only; no workflow was run, and the service-side parser is not public.

| Form | Key | Can carry `uses` | Policy |
|---|---|---|---|
| Run step | `run` | no | nothing to check |
| Action step | `uses` | yes | both rules |
| Background step | `background: true` on a run or action step | yes: it is a modifier, not a form of its own | both rules, through the step's own `uses` |
| Wait | `wait` (a step id or a list of ids) | no | accepted |
| Wait for all | `wait-all` (null or `true`) | no | accepted |
| Cancel | `cancel` (a step id) | no | accepted |
| Parallel group | `parallel` (a list of steps) | yes, in its members | both rules on every member |

Notes from the converter:

- It picks the form in a fixed order: `run`, `uses`, `wait`, `wait-all`, `cancel`, `parallel`. A step that has two of these keys is read as the first. The policy does not rely on that order: it reads `uses` on every step whatever other keys are present, and reads the members of `parallel` even when the step also has `run` or `uses`.
- Inside a group it rejects `background`, `wait`, `wait-all`, `cancel` and a nested `parallel` ("parallel blocks only allow run and uses steps").
- A step with none of the six keys is an error ("Expected one of uses, run, wait, wait-all, cancel, or parallel to be defined").

### Revised contract

In a job that holds a write scope:

1. Both rules (checkout credentials, no local action) apply to every entry of `steps` and to every member of a `parallel` group.
2. `parallel` must be a non-empty list. Each member must be a mapping with `run` or `uses` and without `parallel`. A member whose `uses` is not a string raises, as a direct step does.
3. A step entry with none of `run`, `uses`, `wait`, `wait-all`, `cancel` or `parallel` fails the policy; the message names the workflow, the job and the step index. A new step form must be taught to the policy before a write job may use it.

None of this rejects a step in the eight workflows: every step there has `run` or `uses`, and `test_write_jobs_do_not_persist_checkout_credentials` passes unchanged. Jobs without a write scope are still not inspected.

Known limit, not closed: a key in another case beside a valid `run` (`Uses:`, `PARALLEL:`) is not read. The converter matches keys exactly, so such a key is not a step form for it either. Alone in a step, such a key fails rule 3.

### Revised policy block

This replaces the "Policy block" above. `_action_repository` is unchanged. The per-step rules moved into `_assert_step_is_safe` so that a step and a group member share one implementation.

```python
# Write-checkout policy (treesitter-chunker#576, treesitter-chunker#670). In
# every job that holds a write scope it reads each step the workflow file
# declares: the entries of ``steps`` and the members of a ``parallel`` group.
# It does not open the actions those steps call. Three rules follow:
#
# * every checkout step sets ``persist-credentials: false``, at any position
#   in the job, inside or outside a group, and however ``actions/checkout``
#   is spelled;
# * no step uses an action from this repository by a local form (``./...``,
#   ``.\...`` or ``$/...``). A local composite action could check out with a
#   persisted token where this policy cannot see it, so a wrapper stays
#   rejected until a reviewed change teaches the policy to read it;
# * a step entry the policy does not understand fails. The step forms are
#   those of the workflow parser (``actions/languageservices`` at
#   ``8e5973b4``, ``workflow-parser/src/model/converter/steps.ts``): a
#   ``run`` or ``uses`` step, the control steps ``wait``, ``wait-all`` and
#   ``cancel`` (they name step ids and run nothing), and a ``parallel`` group
#   whose members are ``run`` or ``uses`` steps. A new form must be taught to
#   this policy before a write job may use it.
#
# Not covered: what a remote action does internally (that includes an action
# of this repository named as ``owner/repo/path@ref``), and jobs without a
# write scope. This is not a recursive trust boundary and not a guarantee
# against token exfiltration.
CHECKOUT_ACTION = "actions/checkout"
# Step forms that cannot carry ``uses`` or ``run``.
CONTROL_STEP_KEYS = ("wait", "wait-all", "cancel")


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


def _assert_step_is_safe(step: dict, where: str) -> None:
    # No coercion: a step that is not a mapping, or a ``uses`` that is not a
    # string, raises and so fails the policy. ``uses`` is read whatever other
    # keys the step has (``background``, ``wait``, ``parallel``, ...).
    uses = step.get("uses", "")
    # A value starting with a dot (``./``, ``.\``) or a dollar sign (``$/``)
    # is treated as an action from this repository.
    assert not uses.strip().startswith(
        (".", "$")
    ), f"{where}: local action {uses!r} in a write job"
    if _action_repository(uses) == CHECKOUT_ACTION:
        assert (step.get("with") or {}).get(
            "persist-credentials"
        ) is False, f"{where}: checkout must set persist-credentials: false"


def _assert_write_checkouts_do_not_persist(workflow: dict, where: str) -> None:
    for name, job in workflow["jobs"].items():
        # A job mapping replaces the workflow mapping, including an empty one.
        permissions = job.get("permissions", workflow.get("permissions", {}))
        holds_write = permissions == "write-all" or (
            isinstance(permissions, dict) and "write" in permissions.values()
        )
        if not holds_write:
            continue
        for index, step in enumerate(job.get("steps", [])):
            at = f"{where}:{name}"
            _assert_step_is_safe(step, at)
            if "parallel" in step:
                # Checked even when the step also has ``run`` or ``uses``.
                members = step["parallel"]
                assert (
                    isinstance(members, list) and members
                ), f"{at}: step {index}: parallel must be a non-empty list"
                for member in members:
                    assert isinstance(
                        member, dict
                    ), f"{at}: step {index}: parallel member must be a mapping"
                    assert (
                        "parallel" not in member
                    ), f"{at}: step {index}: nested parallel group"
                    assert (
                        "run" in member or "uses" in member
                    ), f"{at}: step {index}: parallel member needs run or uses"
                    _assert_step_is_safe(member, at)
            else:
                assert any(
                    key in step for key in ("run", "uses", *CONTROL_STEP_KEYS)
                ), f"{at}: step {index}: unknown step form {list(step)}"
```

### Added tests

Inserted after `test_write_checkout_policy_fails_closed_on_malformed_steps`. The "Tests block" above stays as it is.

```python
def _group(*members: object) -> dict:
    return {"parallel": list(members)}


LOCAL_USES = [
    "./.github/actions/checkout-wrapper",
    ".\\windows",
    "$/.github/actions/checkout-wrapper",
]


@pytest.mark.parametrize(
    "members",
    [
        [SAFE_CHECKOUT, {"run": "true"}, UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, {"run": "true"}, SAFE_CHECKOUT],
        [SAFE_CHECKOUT, UNSAFE_CHECKOUT, SAFE_CHECKOUT],
        [{"uses": "Actions\\Checkout@pin"}],
        [{"uses": "actions/checkout@pin", "with": {"persist-credentials": "false"}}],
    ],
    ids=[
        "unsafe-last-member",
        "unsafe-first-member",
        "unsafe-between-safe",
        "respelled",
        "string-false",
    ],
)
@pytest.mark.parametrize("inherited", [False, True])
def test_write_checkout_policy_checks_every_parallel_member(
    inherited: bool, members: list
) -> None:
    workflow = _write_job([_group(*members)])
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize(
    "steps",
    [
        [SAFE_CHECKOUT, {"run": "true"}, _group(UNSAFE_CHECKOUT)],
        [_group(UNSAFE_CHECKOUT), {"run": "true"}, SAFE_CHECKOUT],
        [_group(SAFE_CHECKOUT), UNSAFE_CHECKOUT],
        [UNSAFE_CHECKOUT, _group(SAFE_CHECKOUT)],
        [_group(SAFE_CHECKOUT), _group(UNSAFE_CHECKOUT)],
        [_group(UNSAFE_CHECKOUT), _group(SAFE_CHECKOUT)],
    ],
    ids=[
        "safe-direct-then-unsafe-group",
        "unsafe-group-then-safe-direct",
        "safe-group-then-unsafe-direct",
        "unsafe-direct-then-safe-group",
        "safe-group-then-unsafe-group",
        "unsafe-group-then-safe-group",
    ],
)
def test_write_checkout_policy_checks_groups_at_every_position(steps: list) -> None:
    with pytest.raises(AssertionError, match="checkout must set persist-credentials"):
        _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


def test_write_checkout_policy_accepts_safe_parallel_members() -> None:
    steps = [
        SAFE_CHECKOUT,
        _group(SAFE_CHECKOUT, {"run": "true"}, {"uses": "other/action@pin"}),
        _group(
            {"uses": "Actions/Checkout@pin", "with": {"persist-credentials": False}}
        ),
        SAFE_CHECKOUT,
    ]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize("inherited", [False, True])
@pytest.mark.parametrize("uses", LOCAL_USES)
@pytest.mark.parametrize("position", ["first", "last"])
def test_write_checkout_policy_rejects_local_actions_in_parallel_groups(
    position: str, uses: str, inherited: bool
) -> None:
    members = [{"run": "true"}, SAFE_CHECKOUT]
    members.insert(0 if position == "first" else len(members), {"uses": uses})
    workflow = _write_job([SAFE_CHECKOUT, _group(*members)], {"id-token": "write"})
    if inherited:
        workflow["permissions"] = workflow["jobs"]["publish"].pop("permissions")
    with pytest.raises(AssertionError, match="local action"):
        _assert_write_checkouts_do_not_persist(workflow, "fixture.yml")


@pytest.mark.parametrize("permissions", [{}, {"contents": "read"}])
@pytest.mark.parametrize(
    "step",
    [
        _group({"uses": "./.github/actions/setup"}),
        _group(UNSAFE_CHECKOUT),
        _group(_group(UNSAFE_CHECKOUT)),
        {"parallel": None},
        {"name": "no run and no uses"},
    ],
    ids=["local-action", "unsafe-checkout", "nested", "null-group", "unknown-form"],
)
def test_write_checkout_policy_ignores_groups_and_forms_without_write(
    permissions: dict, step: dict
) -> None:
    job = {"permissions": permissions, "steps": [step]}
    _assert_write_checkouts_do_not_persist(
        {"permissions": {"contents": "write"}, "jobs": {"build": job}}, "fixture.yml"
    )


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({"parallel": UNSAFE_CHECKOUT}, "parallel must be a non-empty list"),
        ({"parallel": "actions/checkout@pin"}, "parallel must be a non-empty list"),
        ({"parallel": None}, "parallel must be a non-empty list"),
        ({"parallel": []}, "parallel must be a non-empty list"),
        ({"parallel": 7}, "parallel must be a non-empty list"),
        (_group("actions/checkout@pin"), "parallel member must be a mapping"),
        (_group(None), "parallel member must be a mapping"),
        (_group([UNSAFE_CHECKOUT]), "parallel member must be a mapping"),
        (_group(SAFE_CHECKOUT, "run"), "parallel member must be a mapping"),
        (_group(_group(UNSAFE_CHECKOUT)), "nested parallel group"),
        (_group(_group({"run": "true"})), "nested parallel group"),
        (
            _group({"run": "true", "parallel": [UNSAFE_CHECKOUT]}),
            "nested parallel group",
        ),
        (
            _group({"uses": "other/action@pin", "parallel": [{"run": "true"}]}),
            "nested parallel group",
        ),
        (_group({"wait": "build"}), "parallel member needs run or uses"),
        (_group({"wait-all": True}), "parallel member needs run or uses"),
        (_group({"cancel": "build"}), "parallel member needs run or uses"),
        (_group({"name": "nothing"}), "parallel member needs run or uses"),
        (_group({}), "parallel member needs run or uses"),
        (_group({"run": "true"}, {"Uses": "x/y@pin"}), "parallel member needs run"),
    ],
    ids=[
        "group-is-a-mapping",
        "group-is-a-string",
        "group-is-null",
        "group-is-empty",
        "group-is-a-number",
        "member-is-a-string",
        "member-is-null",
        "member-is-a-list",
        "later-member-is-a-string",
        "nested-unsafe",
        "nested-harmless",
        "nested-beside-run",
        "nested-beside-uses",
        "member-is-wait",
        "member-is-wait-all",
        "member-is-cancel",
        "member-has-no-form",
        "member-is-empty",
        "member-key-case",
    ],
)
def test_write_checkout_policy_fails_closed_on_malformed_groups(
    step: dict, message: str
) -> None:
    with pytest.raises(AssertionError, match=f"fixture.yml:publish: step 1: {message}"):
        _assert_write_checkouts_do_not_persist(
            _write_job([SAFE_CHECKOUT, step]), "fixture.yml"
        )


@pytest.mark.parametrize(
    "member",
    [{"uses": None}, {"uses": 7}, {"uses": ["actions/checkout@pin"]}],
    ids=["uses-is-null", "uses-is-a-number", "uses-is-a-list"],
)
def test_write_checkout_policy_fails_closed_on_malformed_member_uses(
    member: dict,
) -> None:
    with pytest.raises(AttributeError):
        _assert_write_checkouts_do_not_persist(
            _write_job([_group(member)]), "fixture.yml"
        )


@pytest.mark.parametrize(
    "step",
    [
        {},
        {"name": "nothing to run"},
        {"with": {"persist-credentials": False}},
        {"Uses": "actions/checkout@pin"},
        {"background": True},
        {"steps": [UNSAFE_CHECKOUT]},
        {"group": [UNSAFE_CHECKOUT]},
    ],
    ids=[
        "empty",
        "name-only",
        "with-only",
        "key-case",
        "background-only",
        "steps-key",
        "invented-group-key",
    ],
)
def test_write_checkout_policy_rejects_unknown_step_forms(step: dict) -> None:
    with pytest.raises(
        AssertionError, match="fixture.yml:publish: step 2: unknown step form"
    ):
        _assert_write_checkouts_do_not_persist(
            _write_job([SAFE_CHECKOUT, {"run": "true"}, step]), "fixture.yml"
        )


def test_write_checkout_policy_accepts_every_known_step_form() -> None:
    steps = [
        {"run": "true", "id": "build", "background": True},
        {**SAFE_CHECKOUT, "id": "fetch", "background": True},
        {"wait": "build"},
        {"wait": ["build", "fetch"]},
        {"cancel": "fetch"},
        {"wait-all": True},
        {"wait-all": None},
        _group({"run": "true"}, SAFE_CHECKOUT),
    ]
    _assert_write_checkouts_do_not_persist(_write_job(steps), "fixture.yml")


@pytest.mark.parametrize(
    ("step", "message"),
    [
        ({**UNSAFE_CHECKOUT, "background": True}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "wait": "build"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "wait-all": True}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "cancel": "build"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "run": "true"}, "checkout must set persist"),
        ({**UNSAFE_CHECKOUT, "parallel": [{"run": "true"}]}, "checkout must set"),
        ({"run": "true", "parallel": [UNSAFE_CHECKOUT]}, "checkout must set persist"),
        ({"wait": "build", "parallel": [UNSAFE_CHECKOUT]}, "checkout must set"),
        ({"uses": "./local", "background": True}, "local action"),
        ({"uses": "./local", "wait": "build"}, "local action"),
        ({"uses": "$/local", "cancel": "build"}, "local action"),
        ({"run": "true", "parallel": [{"uses": "./local"}]}, "local action"),
    ],
    ids=[
        "checkout-background",
        "checkout-beside-wait",
        "checkout-beside-wait-all",
        "checkout-beside-cancel",
        "checkout-beside-run",
        "checkout-beside-group",
        "group-beside-run",
        "group-beside-wait",
        "local-background",
        "local-beside-wait",
        "local-beside-cancel",
        "local-group-beside-run",
    ],
)
def test_write_checkout_policy_reads_uses_in_every_step_form(
    step: dict, message: str
) -> None:
    with pytest.raises(AssertionError, match=message):
        _assert_write_checkouts_do_not_persist(_write_job([step]), "fixture.yml")
```

### Revised counts and verification

- Suite command: `164 passed` (42 at base, 41 from the tests block above, 81 from this amendment).
- The added tests on the policy block above (head `c759394b`): `58 failed, 106 passed`. The 58 are `checks_every_parallel_member` (10), `checks_groups_at_every_position` (4: the four cases whose unsafe checkout is inside a group), `fails_closed_on_malformed_groups` (19), `fails_closed_on_malformed_member_uses` (3), `reads_uses_in_every_step_form` (3: `group-beside-run`, `group-beside-wait`, `local-group-beside-run`), `rejects_local_actions_in_parallel_groups` (12) and `rejects_unknown_step_forms` (7).
- The diff against main now removes seven base lines, not one: base lines 122-128, the loop header and the checkout check, which moved into `_assert_step_is_safe`. Base lines 113-121 stay byte-identical.
- Files owned: `tests/test_workflow_permissions_policy.py` and this plan file.

### Mutations

The fourteen mutations above still apply to the revised block and still fail the tests their rows name; most now fail grouped cases as well. Two edits are re-anchored because the loop header changed: M670-first-step and M670-last-step slice inside `enumerate(job.get("steps", [])...)`, and M670-skip-non-mapping inserts its line as the first statement of the loop. The rows below are added. Each is applied alone to the committed file.

| ID | Edit | Must fail |
|---|---|---|
| M670-second-checkout | reject a checkout at any step index above 0 | `accepts_several_safe_checkouts` (the review found that none of the fourteen fails this test) |
| M670-group-skipped | `continue` as the first statement under `if "parallel" in step:` (the behaviour at `c759394b`) | all of `checks_every_parallel_member`, `rejects_local_actions_in_parallel_groups`, `fails_closed_on_malformed_groups` and `fails_closed_on_malformed_member_uses`; the four grouped cases of `checks_groups_at_every_position` |
| M670-group-first-member | loop over `members[:1]` | `checks_every_parallel_member[*-unsafe-last-member]` and `[*-unsafe-between-safe]`; the six `rejects_local_actions_in_parallel_groups[last-*]` cases |
| M670-group-last-member | loop over `members[-1:]` | `checks_every_parallel_member[*-unsafe-first-member]` and `[*-unsafe-between-safe]`; the six `rejects_local_actions_in_parallel_groups[first-*]` cases |
| M670-group-checkout-only | replace the member call with the checkout check alone | all twelve `rejects_local_actions_in_parallel_groups` cases |
| M670-group-local-only | replace the member call with the local-action check alone | all ten `checks_every_parallel_member` cases |
| M670-unknown-form-accepted | delete the `else:` branch | all seven `rejects_unknown_step_forms` cases |
| M670-group-not-list | delete the `parallel must be a non-empty list` assert | `fails_closed_on_malformed_groups[group-is-*]` (five cases) |
| M670-group-empty | `isinstance(members, list) and members` becomes `isinstance(members, list)` | `fails_closed_on_malformed_groups[group-is-empty]` |
| M670-member-non-mapping | delete the `parallel member must be a mapping` assert | `fails_closed_on_malformed_groups[member-is-a-string]`, `[member-is-null]`, `[member-is-a-list]`, `[later-member-is-a-string]` |
| M670-nested-allowed | delete the `nested parallel group` assert | `fails_closed_on_malformed_groups[nested-*]` (four cases) |
| M670-member-form | delete the `parallel member needs run or uses` assert | `fails_closed_on_malformed_groups[member-is-wait]`, `[member-is-wait-all]`, `[member-is-cancel]`, `[member-has-no-form]`, `[member-is-empty]`, `[member-key-case]` |
| M670-group-beside-run | read the group only when the step has neither `run` nor `uses` | `reads_uses_in_every_step_form[group-beside-run]` and `[local-group-beside-run]` |
| M670-step-uses-skipped | delete the `_assert_step_is_safe(step, at)` call in the loop | `reads_uses_in_every_step_form`: the nine cases whose `uses` is on the step itself |

### Acceptance criteria (replacing the first to fourth above)

- [ ] The suite command prints `164 passed`; the base policy fails exactly the 22 cases named in step 1; the policy block above fails exactly the 58 added cases named in this section.
- [ ] Each of the fourteen mutations above and the fourteen added here fails the tests named in its row, and the restored file passes.
- [ ] `git diff --stat origin/main...HEAD` lists only `tests/test_workflow_permissions_policy.py` and this plan file.
- [ ] The comment above the policy states that it reads the declared steps and the members of `parallel` groups, the local-action rule, the unknown-form rule and the non-goals, and makes no claim about how GitHub resolves an alternate spelling.

### Round 3: strict loader

The second review found that the module's loader `_load` (`yaml.safe_load`, unchanged from main) can drop a whole job before any rule runs: PyYAML reads the job IDs `yes` and `true` (also `on`; `no`, `off` and `false`; `null` and `NULL`) as one Python key, keeps only the last of two keys that load as one, and never raises, while GitHub keeps such job IDs apart, so a write job with a persisted-credentials checkout or a local action could vanish and the policy would pass. `_load` now reads through `_UniqueKeyLoader`, a `yaml.SafeLoader` subclass whose `construct_mapping` raises `yaml.constructor.ConstructorError` ("two keys of this mapping load as one") when a mapping has fewer keys after loading than it has in the text; this holds at every mapping level, and a single `on:` still loads as `True`. The change reaches all six tests that read through `_load`: `test_write_jobs_do_not_persist_checkout_credentials`, `test_workflow_and_jobs_declare_least_privilege`, `test_every_write_grant_is_still_needed`, `test_oidc_publishing_runs_only_behind_an_environment`, `test_docs_build_never_holds_a_write_token` and `test_ci_read_permissions_and_nightly_issue_isolation`; none of them changes, and the eight workflows load exactly as `yaml.safe_load` loads them. `_load` is a helper, not a test, so the plan's "do not touch ... any other existing test" still holds. Four tests are added directly after `test_workflows_exist`, each reading YAML text through `_load`: `test_load_rejects_job_ids_that_load_as_one_key` (six pairs), `test_load_rejects_repeated_keys_in_nested_mappings`, `test_load_reads_a_parallel_group_from_yaml_text` and `test_load_reads_real_workflows_like_safe_load` (eight workflows). The suite command now prints `180 passed` (164 plus 16); this replaces `164 passed` in the counts and in the first acceptance criterion above. The diff against main now also removes base line 66, the body of `_load`. Three mutations are added, each applied alone: M-load-safe (put `yaml.safe_load` back) and M-load-nocheck (the length check becomes `if False:`) each fail seven tests, the six job-ID pairs and the nested case; M-load-shallow (check only mappings whose start column is 2 or less) fails only the nested case. The twenty-eight mutations above still fail the tests their rows name; four of them (M670-first-step, M670-group-skipped, M670-group-first-member and M670-group-local-only) now also fail `test_load_reads_a_parallel_group_from_yaml_text`. The policy and test code blocks in this amendment are unchanged and still match the committed file.
