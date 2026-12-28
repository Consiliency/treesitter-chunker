# Tree-sitter Chunker — Phase Plan v5 (Close Every Open Issue, 2026-12-01)

> How to use this document: run `/claude-plan-phase <ALIAS>` to produce the lane-level plan for each phase (→ `plans/phase-plan-v5-<ALIAS>.md`), then `/claude-execute-phase <alias>` to build it. (Up to 2026-12-26 no such file was written: the landed lanes followed their detailed plans directly, and their evidence is in the pull requests and issues.) The detailed plans linked under **Lane Plans** are the lane plans: a phase plan links them and adds only ordering, gates and an effective `automation.suite_command`. `claude-phase-loop` can drive the DAG; it stops at the owner and external gates named in Execution Notes.

---

## Context

On 2026-12-01 `Consiliency/treesitter-chunker` had 26 open issues on main at 8.0.0 (`6d169ec5`). This roadmap schedules all of them to closure or to a recorded, dated disposition. It is a new roadmap, not an append to v4. `specs/phase-plans-v4.md` stays a historical input and its phases are not edited. Where a lane plan cites a v4 record (goal `EC-FOLLOWUP-2`, decision D1 in `docs/development/backlog-decisions-v4.md`), that record remains the acceptance source.

**Status on 2026-12-26.** This roadmap is largely carried out. The checkboxes and the start order below show the plan and were not updated.

- **Closed (13 of 26):** treesitter-chunker#536, treesitter-chunker#566, treesitter-chunker#590, treesitter-chunker#594, treesitter-chunker#609, treesitter-chunker#610, treesitter-chunker#611, treesitter-chunker#612, treesitter-chunker#654, treesitter-chunker#657, treesitter-chunker#670, treesitter-chunker#679 and treesitter-chunker#812.
- **Landed lanes (23 of 41):** SL-812, SL-536, SL-612, SL-590, SL-609, SL-654, SL-643a, SL-644a, SL-570a to SL-570g, SL-670, SL-657, SL-666, SL-610, SL-566, SL-594, SL-679 and SL-611.
- **Held:** SL-815 is open in treesitter-chunker#831 and waits for 9.0 (D-815). Its CI has not run since SL-594 merged.
- **Not landed:** SL-643b, SL-643c, SL-644b, SL-593, SL-678a to SL-678e, SL-613A, SL-613B, SL-69s15, SL-69s17, SL-357, SL-543, SL-623 and SL-481.
- **Gates met:** the owner decided D-815, D-679 and D-666 on 2026-12-06. The follow-up disposition that SL-643c needs was recorded on treesitter-chunker#654 on 2026-12-17.

Every issue already has a detailed plan in `plans/` (43 files: 41 executable lanes and two reference appendices). Those plans verified each issue against main, name exact files, tests, mutations and commands, and carry their own owner decisions. This roadmap does not restate them. It adds what no single plan can see:

- the order of work by priority;
- the real dependency graph, computed from the final plans’ `Depends on`, `Conflicts with` and `Files owned` sections (35 files have two or more executable lanes as writers, including the named marker edits);
- the merge order for each shared file;
- the gates that let lanes start against a contract instead of waiting for a merge;
- a merge and heavy-run schedule that keeps one heavy run per project at a time;
- one table of owner decisions and one table of owner, executive and external steps.

The issues fall into six priority classes:

1. **Product correctness:** treesitter-chunker#815 (streaming and regular chunking differ for Scala, Clojure and SQL) and treesitter-chunker#812 (a Python lexical call proof survives in a file the analyzer could have misread).
2. **CI and test reliability:** treesitter-chunker#536, treesitter-chunker#612, treesitter-chunker#590, treesitter-chunker#609, treesitter-chunker#654, treesitter-chunker#643, treesitter-chunker#644.
3. **Security and policy:** treesitter-chunker#570, treesitter-chunker#670, treesitter-chunker#610, treesitter-chunker#657, treesitter-chunker#666.
4. **Gates and tooling:** treesitter-chunker#566, treesitter-chunker#594, treesitter-chunker#593, treesitter-chunker#678, treesitter-chunker#611, treesitter-chunker#613, treesitter-chunker#679.
5. **Coverage:** treesitter-chunker#69.
6. **Externally gated:** treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#623, treesitter-chunker#481.

Most lanes touch disjoint code. The contention is in a few shared files: `CONTRIBUTING.md` (12 lanes), `CHANGELOG.md` (11), `uv.lock` and `tests/test_lock_advisory_floors.py` (6 each), and `scripts/run_ci_smoke.py` (5). Almost every dependency is between two lanes, not two phases, so the phases are parallel roots and the ordering lives in the serialization table.

---

## First Working Outcome

**Outcome:** a consumer of either scoped call-resolution mode can tell a Python binding the analyzer proved from a same-name candidate in a file it could have misread (treesitter-chunker#812 merged on main).

**Observation proving it:** the focused suite in [plans/detailed-unparsed-tier1-withholding-812.md](../plans/detailed-unparsed-tier1-withholding-812.md) passes on main, the Python fact version reads 47, and the eight-root comparison is attached to the PR. *Note 2026-12-26:* SL-812 landed with version 47. Later work (treesitter-chunker#879, treesitter-chunker#890) raised it to 49.

**Carrying criteria:** EC-CORRECT-3 and EC-CORRECT-4.

**Deliberately rough in the first slice:** treesitter-chunker#815 is implemented and reviewed but, under its plan default, held for 9.0 (decision D-815). The CI reliability lanes are still in flight. No owner or external gate has been met. (State at planning; see the status in Context.)

---

## Assumptions (fail-loud if wrong)

1. The plans were audited against main `6d169ec5` (8.0.0). Later commits on the planning branch add only plan files. Each lane re-reproduces on current main before any product edit (VB-1).
2. All 26 issues were read on 2026-12-01. An issue that has changed state when its phase is planned is re-read and re-placed, not executed from this snapshot.
3. The schedule incorporates the reviewed lane plans. Each phase plan re-reads the `Files owned`, `Depends on`, `Conflicts with` and `Owner decisions` sections of its lanes and reruns the overlap script below. Where a lane plan and this roadmap differ, the lane plan wins and this roadmap is amended.
4. The pinned stack stays Tree-sitter 0.26 with language-pack `>=1.20,<1.21` (1.20.0 locked). No phase changes parser pins or hand-edits Boundary IR goldens. The four hashes and the grammar count in the treesitter-chunker#623 plan belong to 1.20.0. *Note 2026-12-26:* TypeScript and TSX now load from `treesitter-chunker-typescript-grammar==0.1.0`, no longer from the language pack (treesitter-chunker#1034).
5. Branch protection on main requires only the `CI gate` check, and no merge-queue ruleset is active (read 2026-12-01). If "require branches to be up to date" is on, every merge forces every open PR to rebase, and the merge trains below become strictly serial. *Note 2026-12-26:* it is on.
6. The scheduled nightly full run keeps running and is the only full run after merge. The merge schedule relies on it instead of extra manual full runs.
7. The owner answers blocking decisions (D-815, D-679) and performs owner steps on their own schedule. No lane guesses an answer. A lane with a plan default proceeds on the default only where its plan says the default ships without an answer.

---

## Non-Goals

- Restating, rewriting or re-reviewing the lane plans. A defect in a lane plan is fixed in that plan.
- Publishing a release (8.x or 9.0), dispatching the release workflow, or changing repository settings, secrets or branch protection by an agent. The one publication in scope is the CI mirror release in the treesitter-chunker#644 plan, an `[executive]` step.
- Changing the language-pack or Tree-sitter pin inside a treesitter-chunker#357 or treesitter-chunker#543 lane. A new dependency pair is its own compatibility change (IF-0-EXTGATE-1).
- Raising `pyproject.toml` dependency floors (D-570-1 default) and upgrading Black (deferred in the treesitter-chunker#570 part f plan).
- Coverage percentage gates. treesitter-chunker#69 stays behavior-and-mutation slices.
- A speed fix for treesitter-chunker#654. That lane measures; a fix needs a named culprit and is a follow-up.
- Implementing follow-ups found on the way (other streaming differences, the Windows-view mypy finding, other SIGINT-driven tests, the in-checkout `TMPDIR` hazard). They are filed as issues.
- Changing security settings on the Windows validation host. Agents never restart it.

---

## Cross-Cutting Principles

1. **Lane plans are authoritative.** Each exit criterion names the observable that proves a lane's outcome and points at its plan. The plan's `## Acceptance criteria` are the full test.
2. **Verification bar (unchanged from v4; cited as VB-1 to VB-4).**
   - **VB-1 — Reproduction first.** Reproduce on unchanged main before any product edit. Record the main SHA, command and output in the PR. If it no longer reproduces, stop and report.
   - **VB-2 — Regression that fails on old code.** Each new test fails on unchanged code or under the plan's named mutation, then passes on the fix. Record both runs.
   - **VB-3 — Repository checks.** Narrow tests first, then the CONTRIBUTING.md local validation block on Python 3.14. Hosted Linux, macOS and Windows CI is green at the exact head. Run the standing Windows preflight where the plan calls for it.
   - **VB-4 — Two-reviewer panel.** Two independent reviewers approve the exact head. At most three review rounds per PR; after that a reviewed successor is required.
3. **Standing gates.** Never hand-edit Boundary IR goldens. Never change a parser pin to pass a gate. Never loosen a test, raise a timeout or retry to get a pass. `call_resolution="name"` stays byte-identical to off. Bump the fact version when recorded Python or JS/TS scope facts change. Ruff, Black and `scripts/mypy_gate.py` stay clean on every PR.
4. **Shared compute.**
   - One heavy run per project per shared host at a time, across worktrees and delegates. Heavy means a full or multi-package suite, a workspace or release build, a multi-worker end-to-end suite or a version matrix. The heavy runs in this roadmap are listed in the ledger under **Merge Batching and Heavy Runs**.
   - Before any run, check that at least 6 GiB of memory is available and that load is below the available core count. Narrow, serial, single-file tests are the default during iteration. Cap pytest at `-n 2` (`-n 4` only with confirmed headroom, never `-n auto`).
   - After an external kill, a tool timeout or an overload interruption, do not relaunch automatically. An unclear interruption is unverified, never passing.
   - At most three phases execute at once.
5. **Scratch.** Scratch goes under the inherited disk `TMPDIR` through `tempfile`, never a literal system temp root. Run pytest with `TMPDIR` outside the checkout: a temp directory inside the checkout makes CLI tests load the repository's own `.chunkerrc` (treesitter-chunker#481 plan).
6. **Use the lane plan’s PR boundaries.** A PR that delivers only part of an issue carries no closing keyword. A PR that finishes an issue uses a closing form GitHub honors (for example, `Closes Consiliency/treesitter-chunker#69`), and the executive confirms the closure after merge. Defects found on the way are filed separately.
7. **Single-writer files.** Shared files follow the serialization table. A **hard** edge requires the predecessor or its evidence. Where edits must be serialized, use one merge window at a time. A **soft** order is a tie-break for edits that can be reconciled by heading, entry or symbol: the first PR that is ready merges and the others rebase. A ready PR never waits for an unready soft predecessor.
8. **Owner decisions are never guessed.** A lane whose plan needs an owner act before it may proceed stops with `human_required=true` and `blocker_class=product_decision_missing` (or `admin_approval` for a host, secret or setting), naming the decision ID. The issue stays open with a dated comment.
9. **Pack marker.** After IF-0-PACKCI-1 merges, a lane that adds or changes a test in the platform-core list runs it under the denial harness from the treesitter-chunker#643 slice a plan and applies the marker rule of slice b.
10. **Public records.** Tracked files and issue comments carry no user name, address or home path. Issue and PR references are qualified with the repository, for example `treesitter-chunker#69`.

---

## Priority Order

Work is admitted in this order when the three-phase cap or a shared file forces a choice. Within a class, the order is the order listed.

| Priority | Class | Issues | Phases |
|---|---|---|---|
| P1 | Product correctness | treesitter-chunker#815, treesitter-chunker#812 | CORRECT |
| P2 | CI and test reliability | treesitter-chunker#536, treesitter-chunker#612, treesitter-chunker#590, treesitter-chunker#609, treesitter-chunker#654, treesitter-chunker#643, treesitter-chunker#644 | TESTREL, PACKCI |
| P3 | Security and policy | treesitter-chunker#570, treesitter-chunker#670, treesitter-chunker#610, treesitter-chunker#657, treesitter-chunker#666 | DEPS, WFPOL |
| P4 | Gates and tooling | treesitter-chunker#566, treesitter-chunker#594, treesitter-chunker#593, treesitter-chunker#678, treesitter-chunker#611, treesitter-chunker#613, treesitter-chunker#679 | GATES, TCIMPORT, NATPOL |
| P5 | Coverage | treesitter-chunker#69 | COVER |
| P6 | Externally gated | treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#623, treesitter-chunker#481 | EXTGATE |

Owner asks are sent on day one whatever their class, because their lead time is the owner's (see **Owner, Executive and External Steps**).

---

## Lane Plans

One row per executable lane plan. "Closes" says whether the lane’s finishing PR may carry a closing keyword. The last column includes hard merge predecessors, chosen single-writer order and external gates. Soft preferences appear in the serialization table.

| Lane | Issue | Plan | Phase | Closes | Gate before merge |
|---|---|---|---|---|---|
| SL-815 | treesitter-chunker#815 | [detailed-streaming-language-parity-815.md](../plans/detailed-streaming-language-parity-815.md) | CORRECT | yes | `[owner]` D-815 (decided 2026-12-06: hold for 9.0) |
| SL-812 | treesitter-chunker#812 | [detailed-unparsed-tier1-withholding-812.md](../plans/detailed-unparsed-tier1-withholding-812.md) | CORRECT | yes | `[executive]` eight-root measurement |
| SL-536 | treesitter-chunker#536 | [detailed-baml-macos-runner-536.md](../plans/detailed-baml-macos-runner-536.md) | TESTREL | yes | `[executive]` Windows preflight, verified workflow run |
| SL-612 | treesitter-chunker#612 | [detailed-commit-lookup-limit-test-612.md](../plans/detailed-commit-lookup-limit-test-612.md) | TESTREL | yes | none |
| SL-590 | treesitter-chunker#590 | [detailed-interrupted-run-timeout-590.md](../plans/detailed-interrupted-run-timeout-590.md) | TESTREL | yes | none |
| SL-609 | treesitter-chunker#609 | [detailed-barrier-read-permission-609.md](../plans/detailed-barrier-read-permission-609.md) | TESTREL | yes | `[executive]` Windows nodes and preflight |
| SL-654 | treesitter-chunker#654 | [detailed-platform-core-duration-654.md](../plans/detailed-platform-core-duration-654.md) | PACKCI | no | No implementation prerequisites. Preserve the original five attempts and their inconclusive result. Record the follow-up disposition on treesitter-chunker#654 before SL-643c. |
| SL-643a | treesitter-chunker#643 | [detailed-platform-core-cold-cache-643-a.md](../plans/detailed-platform-core-cold-cache-643-a.md) | PACKCI | no | SL-654 |
| SL-643b | treesitter-chunker#643 | [detailed-platform-core-cold-cache-643-b.md](../plans/detailed-platform-core-cold-cache-643-b.md) | PACKCI | no | SL-654, SL-643a; native audit on each OS |
| SL-643c | treesitter-chunker#643 | [detailed-platform-core-cold-cache-643-c.md](../plans/detailed-platform-core-cold-cache-643-c.md) | PACKCI | yes | SL-654, SL-643a, SL-643b and SL-644b. `[executive]` records the follow-up disposition on treesitter-chunker#654, even if inconclusive. |
| SL-644a | treesitter-chunker#644 | [detailed-language-pack-mirror-644-a.md](../plans/detailed-language-pack-mirror-644-a.md) | PACKCI | no | SL-654 |
| SL-644b | treesitter-chunker#644 | [detailed-language-pack-mirror-644-b.md](../plans/detailed-language-pack-mirror-644-b.md) | PACKCI | yes | SL-654, SL-644a; `[owner]` D-644-4 clearance before publication; `[executive]` release read-back and three hosted cold checks |
| SL-570a | treesitter-chunker#570 | [detailed-dependency-advisories-570-a.md](../plans/detailed-dependency-advisories-570-a.md) | DEPS | no | `[executive]` three-OS full tier |
| SL-570b | treesitter-chunker#570 | [detailed-dependency-advisories-570-b.md](../plans/detailed-dependency-advisories-570-b.md) | DEPS | no | SL-570a; `[executive]` full-tier dispatch |
| SL-570c | treesitter-chunker#570 | [detailed-dependency-advisories-570-c.md](../plans/detailed-dependency-advisories-570-c.md) | DEPS | no | SL-570a; lock window after SL-570b; `[executive]` full-tier dispatch |
| SL-570d | treesitter-chunker#570 | [detailed-dependency-advisories-570-d.md](../plans/detailed-dependency-advisories-570-d.md) | DEPS | no | SL-570a; lock window after SL-570c; `[executive]` full-tier dispatch |
| SL-570e | treesitter-chunker#570 | [detailed-dependency-advisories-570-e.md](../plans/detailed-dependency-advisories-570-e.md) | DEPS | no | SL-570a, SL-536; lock window after SL-570d; `[executive]` matched exact-base and candidate full-tier evidence, passing BAML jobs including macOS arm64 |
| SL-570f | treesitter-chunker#570 | [detailed-dependency-advisories-570-f.md](../plans/detailed-dependency-advisories-570-f.md) | DEPS | no | SL-570a; lock window after SL-570e |
| SL-570g | treesitter-chunker#570 | [detailed-dependency-advisories-570-g.md](../plans/detailed-dependency-advisories-570-g.md) | DEPS | no | none |
| SL-670 | treesitter-chunker#670 | [detailed-checkout-policy-670.md](../plans/detailed-checkout-policy-670.md) | WFPOL | yes | none (D-670 default ships) |
| SL-657 | treesitter-chunker#657 | [detailed-deleted-fork-error-657.md](../plans/detailed-deleted-fork-error-657.md) | WFPOL | yes | none |
| SL-666 | treesitter-chunker#666 | [detailed-codecov-base-reports-666.md](../plans/detailed-codecov-base-reports-666.md) | WFPOL | no | wiring: none; live check: `[owner]` D-666 (decided 2026-12-06: Alternative A) |
| SL-610 | treesitter-chunker#610 | [detailed-interpreter-scan-followups-610.md](../plans/detailed-interpreter-scan-followups-610.md) | WFPOL | final group | groups 1 and 2 merged before the closing docs PR (default) |
| SL-566 | treesitter-chunker#566 | [detailed-black-build-discovery-566.md](../plans/detailed-black-build-discovery-566.md) | GATES | yes | `[executive]` full-tier dispatch |
| SL-594 | treesitter-chunker#594 | [detailed-mypy-signature-counts-594.md](../plans/detailed-mypy-signature-counts-594.md) | GATES | yes | migration remeasured on current accepted main; pending source PRs rechecked |
| SL-593 | treesitter-chunker#593 | [detailed-mypy-baseline-reseed-593.md](../plans/detailed-mypy-baseline-reseed-593.md) | GATES | yes | SL-594 merged before branching |
| SL-679 | treesitter-chunker#679 | [detailed-stale-package-templates-679.md](../plans/detailed-stale-package-templates-679.md) | GATES | yes | `[owner]` D-679 approval of the four paths (given 2026-12-06) |
| SL-678a | treesitter-chunker#678 | [detailed-ruff-tc-imports-678-a.md](../plans/detailed-ruff-tc-imports-678-a.md) | TCIMPORT | no | no executable predecessor; uses reference parts f and g |
| SL-678b | treesitter-chunker#678 | [detailed-ruff-tc-imports-678-b.md](../plans/detailed-ruff-tc-imports-678-b.md) | TCIMPORT | no | SL-678a |
| SL-678c | treesitter-chunker#678 | [detailed-ruff-tc-imports-678-c.md](../plans/detailed-ruff-tc-imports-678-c.md) | TCIMPORT | no | SL-678a |
| SL-678d | treesitter-chunker#678 | [detailed-ruff-tc-imports-678-d.md](../plans/detailed-ruff-tc-imports-678-d.md) | TCIMPORT | no | SL-678a |
| SL-678e | treesitter-chunker#678 | [detailed-ruff-tc-imports-678-e.md](../plans/detailed-ruff-tc-imports-678-e.md) | TCIMPORT | yes | SL-678a, SL-678b, SL-678c, SL-678d |
| SL-611 | treesitter-chunker#611 | [detailed-policy-winerror-type-611.md](../plans/detailed-policy-winerror-type-611.md) | NATPOL | yes | none |
| SL-613A | treesitter-chunker#613 | [detailed-policy-record-identity-613.md](../plans/detailed-policy-record-identity-613.md) | NATPOL | no | SL-611 |
| SL-613B | treesitter-chunker#613 | [detailed-policy-record-identity-613-b.md](../plans/detailed-policy-record-identity-613-b.md) | NATPOL | yes | SL-611, SL-613A; serialize active SL-609 driver work first; `[owner]` Windows runs |
| SL-69s15 | treesitter-chunker#69 | [detailed-coverage-slice-missing-artifact-69.md](../plans/detailed-coverage-slice-missing-artifact-69.md) | COVER | no | none |
| SL-69s17 | treesitter-chunker#69 | [detailed-coverage-slice-pinned-grammar-commands-69.md](../plans/detailed-coverage-slice-pinned-grammar-commands-69.md) | COVER | no | none |
| SL-357 | treesitter-chunker#357 | [detailed-first-use-deadline-remainder-357.md](../plans/detailed-first-use-deadline-remainder-357.md) | EXTGATE | no (local slice) | adoption: upstream release |
| SL-543 | treesitter-chunker#543 | [detailed-grammar-identity-remainder-543.md](../plans/detailed-grammar-identity-remainder-543.md) | EXTGATE | no (local slice) | adoption: upstream release |
| SL-623 | treesitter-chunker#623 | [detailed-win-native-validation-623.md](../plans/detailed-win-native-validation-623.md) | EXTGATE | no (docs PR) | restart notice, private comparison inputs, destination-wide reservation, WIN headroom and live `PASS`; separate issue dispositions |
| SL-481 | treesitter-chunker#481 | [detailed-scratch-tmpdir-closure-481.md](../plans/detailed-scratch-tmpdir-closure-481.md) | EXTGATE | no (repo part) | closure: harness and dotfiles evidence |

Reference only, not executed: [detailed-ruff-tc-imports-678-f.md](../plans/detailed-ruff-tc-imports-678-f.md) (the per-finding table for SL-678b to SL-678e). Also reference only: [detailed-ruff-tc-imports-678-g.md](../plans/detailed-ruff-tc-imports-678-g.md) (the exact text of the two test-support files SL-678a creates, checked by SHA-256). The treesitter-chunker#69 campaign ledger, measurement and closure rule are in the SL-69s15 plan.

---

## File Ownership and Serialization

### How the graph was computed

The script reads the ownership headers of the plans for the 26 issues in Context. It expands directory lists and the 19 files named in the SL-643b Changes table, counts each writer once per path, and includes adoption work. Rerun it from the repository root before planning a phase.

```bash
.venv/bin/python - <<'PY'
import collections
import pathlib
import re

ISSUES = {69, 357, 481, 536, 543, 566, 570, 590, 593, 594, 609, 610, 611,
          612, 613, 623, 643, 644, 654, 657, 666, 670, 678, 679, 812, 815}
owners = collections.defaultdict(set)
issue_plans = collections.defaultdict(list)
references = []
for plan in sorted(pathlib.Path("plans").glob("detailed-*.md")):
    match = re.search(r"-(\d+)(?:-[a-z])?\.md$", plan.name)
    if not match or int(match[1]) not in ISSUES:
        continue
    body = plan.read_text(encoding="utf-8")
    issue_plans[int(match[1])].append(plan)
    header = re.search(r"^Files owned: (.*(?:\n\n?- .*)*)", body, re.M)
    assert header, plan
    if header[1].startswith("none."):
        references.append(plan)
        continue
    for line in header[1].splitlines():
        root = base = pathlib.Path()
        for token in re.findall(r"`([^`\s]+)`", line):
            if token.endswith("/"):
                if pathlib.Path(token).is_dir():
                    root = base = pathlib.Path(token)
                else:
                    base = root / token
            elif "*" not in token and pathlib.Path(token).suffix:
                owners[str(base / token)].add(plan.stem)
    if plan.name.endswith("-643-b.md"):
        table = re.findall(r"^\| `(test_\w+\.py)` \|", body, re.M)
        assert len(table) == 19
        for test in table:
            owners["tests/" + test].add(plan.stem)

assert set(issue_plans) == ISSUES
shared = sorted(((p, v) for p, v in owners.items() if len(v) > 1),
                key=lambda row: (-len(row[1]), row[0]))
total = sum(map(len, issue_plans.values()))
print(f"{len(ISSUES)} issues, {total} plans, {total - len(references)} lanes, "
      f"{len(references)} references, {len(shared)} shared files")
for path, writers in shared:
    print(len(writers), path, *sorted(writers))
PY
```

The 35 shared files include `tests/test_parallel_cache_identity.py` (SL-643b and SL-543). SL-643b audits the other 70 base files and any selectors enrolled by implementation time, on each applicable OS. Additional marker edits need that evidence before they enter the table. Coordinate with SL-609, SL-611, SL-613A/B, SL-590, SL-612, SL-594, SL-812 and both coverage slices when their files are affected. The two coverage plans themselves change no selectors. HR-1 shares compute, not a file.

### Lane dependency graph

Required predecessors and evidence gates are shown below. The lock parts and the native drivers also need single-writer merge windows, listed in the table. A soft merge preference creates no dependency.

```
SL-570a ─► each of SL-570b, SL-570c, SL-570d, SL-570e, SL-570f   floor test and smoke registration
SL-536 ─► SL-570e                                                passing BAML jobs on macOS arm64
SL-570a through SL-570g merged or explicitly declined + D-570-1 ─► executive closure
SL-594 ─► SL-593                                                 counted baseline before reseed work starts
SL-611 ─► SL-613A ─► SL-613B                                     v2 reader before v1 retirement
SL-654 ─► SL-643a ─► SL-643b ──────────────────────────────┐      register marker and audit on each OS
      └─► SL-644a ─► clearance + verified release ─► SL-644b ├─► SL-643c
SL-654 recorded follow-up disposition ─────────────────────┘      one measured pytest child until then
SL-678a ─► (SL-678b, SL-678c, SL-678d) ─► SL-678e               parts f and g are reference data
SL-610 group 1 ─► group 2 ─► group 3                             only the final group closes
(SL-69s15, SL-69s17) ─► measurement ─► D-69-1 and D-69-2
SL-357 local + admitted deadline ─► SL-357 adoption
SL-543 local + admitted identity ─► SL-543 adoption
D-815 ─► SL-815 merge      D-679 ─► SL-679 start
restart + private sample + WIN reservation/headroom ─► live PASS ─► SL-623 docs
SL-623 merged status + evidence or linked owner disposition for every criterion ─► executive closure
```

### Serialization order per shared file

Order reads left to right. **Hard** orders are binding. **Soft** orders are tie-breaks (principle 7). A file mentioned as a test input or an optional alternative is counted only when the default plan writes it.

| Shared file | Order | Kind | Note |
|---|---|---|---|
| `uv.lock`, `tests/test_lock_advisory_floors.py` | SL-570a → SL-570b → SL-570c → SL-570d → SL-570e → SL-570f | hard | One lock PR in its merge window at a time. Part a creates the floor test. Parts b to f use the listed merge windows, regenerating revision 5 with uv 0.13.9 and checking and syncing with CI’s uv 0.12.11. |
| `tests/test_api_rest_contract.py` | SL-570a → SL-570b | hard | Part b extends part a's contract test. |
| `scripts/run_ci_smoke.py` | SL-644a → SL-570a → SL-570d → SL-570g → SL-678a | soft, except SL-570a → SL-570d (hard) | Five writers append selectors. Rebase by entry and retain every enrolled test. SL-570g can land before SL-570a. |
| `.github/workflows/baml-grammar-wheels.yml` | SL-536 → SL-570e | hard | SL-570e needs the repaired macOS arm64 jobs to run its grammar tests at the new pin. |
| `scripts/run_platform_core.py` | SL-654 → (SL-643a, SL-644a) → SL-643c | hard | Every PACKCI slice names SL-654 first. SL-643a adds a helper and one selector. SL-644a adds one selector. Both leave `main()` on one pytest child. SL-643c changes `main()` last, after the follow-up disposition is recorded on treesitter-chunker#654. |
| `tests/test_pytest_skip_report.py` | SL-654 → SL-643c | hard | SL-643c edits the test SL-654 adds. |
| `tests/test_platform_core_pack_partition.py` | SL-643a → SL-643c | hard | Created by slice a, extended by slice c. |
| `docs/development/cache-transaction-contract.md` | SL-590 → SL-644b → SL-643c | hard for SL-644b → SL-643c | SL-590 adds near line 1078 and is independent. SL-644b rewrites the CI cache paragraph and keeps the network inventory in place; SL-643c then moves the inventory and rebases on SL-644b. |
| `.github/workflows/ci.yml` | SL-644b → SL-666 → SL-566 | soft | Three different steps. SL-644b waits for D-644-4, so the other two never wait for it. SL-666 changes only the `Upload coverage` step (IF-0-WFPOL-1, amended 2026-12-06; the upload is tokenless and has no ordering rule). SL-644b places its cold check directly after `Save language pack` (IF-0-PACKCI-2). SL-610's two mutation anchors sit in the `platform` job; a PR that moves them updates the anchor. |
| `tests/test_ci_scope_policy.py` | SL-657 → SL-644b → SL-666 | soft | Different tests. Neither SL-657 nor SL-666 waits for the mirror release. |
| `.github/workflows/release.yml` | SL-566 → SL-610 | soft | Different jobs (`release-validation`, `build-distributions`). |
| `docs/development/RELEASE_CHECKLIST.md` | SL-644b → SL-566 | soft | Separate checklist entries. Either ready PR can merge first. |
| `tests/test_release_hygiene_policy.py` | SL-679 → SL-536 → SL-610 → SL-623 | soft | Four disjoint hunks. SL-623 adds internal-doc checks, SL-610 edits the interpreter scan. SL-610 prefers to merge after SL-679 and after every workflow-editing PR (SL-536, SL-644b, SL-666, SL-566, SL-570e), because its rules read every workflow line. SL-679, SL-644b and SL-623 are owner-gated: nobody waits for them, and whichever PR merges later reruns the SL-610 suite. |
| `CONTRIBUTING.md` | SL-654 → SL-657 → SL-644b → SL-643c → SL-666 → SL-566 → SL-610 → SL-594 → SL-593 → SL-678a → SL-481 → SL-623 | soft, except SL-594 → SL-593, SL-654 → SL-643c and SL-644b → SL-643c (hard) | Twelve writers, mostly in different sections. SL-643c edits the paragraph next to SL-654's sentence. SL-593 and SL-678a insert before the same `Verification scratch` heading, which SL-481 edits. Serialize those insertions and preserve both subsections on rebase. |
| `CHANGELOG.md` | SL-812 → SL-644b → SL-643c → SL-570b → SL-679 → SL-594 → SL-593 → SL-678b → SL-357 → SL-543 → SL-815 | soft, except SL-594 → SL-593 and SL-644b → SL-643c (hard) | The first to merge creates the single `## [Unreleased]` heading (IF-0-CORRECT-1). Every later writer rebases immediately before merge and adds under it. SL-815 is last under the D-815 default and first-ready if the owner picks 8.x. |
| `scripts/mypy_gate.py`, `tests/test_type_gate_policy.py`, `tests/test_mypy_gate.py` | SL-594 → SL-593 | hard | SL-593 is written against SL-594's result. |
| `docs/development/mypy-baseline.txt` | SL-594 only | hard | Generated, never hand-edited. Remeasure on any accepted SHA change, including lock, config or source edits. Recheck pending source PRs that passed the old set gate, including a held SL-815. SL-593 leaves the file unchanged. |
| `docs/development/xfail-inventory.md` | SL-594 → SL-593; SL-815 separate | hard for the pair | SL-815 edits lines 126-131, the pair edits lines 22-24. |
| `tests/test_native_policy_contract.py` | SL-611 → SL-613A → SL-613B | hard | SL-613B forward-ports SL-611’s float node to a v2 record. |
| `tests/native_policy.py` | SL-613A → SL-613B | hard | SL-611 exercises the predicate without editing this module. |
| `tests/test_compiled_grammar_analysis_contract.py`, `tests/test_native_probe_fixture_cleanup.py` | SL-609 → SL-613B | hard single writer when both edits are active | Same cleanup driver and marker waits. SL-69s17 imports `FIXTURE` from the compiled-grammar module and re-points its import if the symbol moves. |
| `tests/test_cache_entry_transactions.py` | SL-612 → SL-590 | soft | Different functions; apply by symbol. |
| `docs/development/traceability-matrix.md` | SL-69s15 → SL-69s17; SL-815 separate | soft | The two slices reconcile the coverage lead and their rows on rebase. SL-815 edits a different table. |
| `plans/detailed-coverage-contract-slices-20261001.md` | SL-69s15 → SL-69s17 | soft | Either slice can land first. The second rebases the shared status paragraph. |
| `tests/fixtures/import_surface/tc678_ledger.json` | SL-678a → SL-678b | hard | Part a creates the ledger. Part b moves eight entries in the same commit as their imports. |
| `tests/test_lint_path_policy.py` | SL-566 → SL-678e | soft | Rebase the effective-config test by function and preserve the Black discovery checks. |
| `pyproject.toml` | SL-643a → SL-678e | soft | Different tables (pytest markers, Ruff ignore list). |
| `chunker/_internal/language_pack.py`, `tests/test_verified_prewarm.py`, `docs/performance-guide.md` | SL-357 local → SL-357 adoption; serialize with SL-543 adoption | hard single writer, soft adoption order | Land qualified capabilities as they become available. SL-543 local shares none of these paths. |
| `tests/test_parallel_cache_identity.py` | SL-643b → SL-543 | soft | Marker lines and one new test. The new test carries the pack marker if it needs a pack grammar. |
| `docs/packaging.md` | SL-679 → SL-357 (adoption) | soft | |
| `chunker/interfaces/stubs.py` | SL-678c; D-69-1 | note | SL-678c adds a comment to this file. The retirement alternative of D-69-1 would delete it; that needs its own issue and happens after SL-678c or drops that row. |

---

## Merge Batching and Heavy Runs

### Rules

1. **One heavy run at a time per place.** The team host, the Windows validation host and hosted manual dispatches are three places. Each runs one heavy job of this project at a time, after its ledger trigger. Hosted manual dispatches never overlap the nightly run.
2. **Push once.** A PR is pushed for hosted gates when every hard predecessor in its chains has merged. Until then the lane develops locally on narrow tests. Each code PR then needs one run of the PR gates, plus one per review round.
3. **Rebase only in the merge window.** The merge window of a PR starts at its final rebase and ends at its merge. Nothing else in the same hard chain merges inside it. A candidate dispatch required by a plan runs after the final rebase, on the final candidate SHA, and the PR merges as soon as it is green. A dispatch on a SHA that is later rebased is wasted.
4. **No stacked PRs.** A stacked code PR runs the full three-OS matrix even when only prose differs from its parent. Branch every lane from main.
5. **The nightly is the batch check.** At most one batch of merges lands between two nightlies. A red nightly, or an open nightly-failure issue from the previous batch, stops merges that touch workflows, `uv.lock` or the runners until it is triaged. No extra manual full run is dispatched to "confirm" a batch.
6. **No retries for a pass.** An interrupted or cancelled run is unverified. One deliberate retry is allowed after rechecking headroom; a second interruption is reported, not retried.

### Merge trains

Trains run concurrently. Inside a train, PRs merge left to right; a group in parentheses can proceed in either order, rebasing shared entries before merge.

| Train | Order | Cross-train tie-breaks |
|---|---|---|
| CORRECT | (SL-812, SL-815 held per D-815) | SL-812 creates `## [Unreleased]` if it merges first |
| TESTREL | (SL-536, SL-612, SL-590, SL-609) | SL-612 first if both cache-transaction patches are ready; SL-536 before SL-570e (hard) and SL-610 (soft) |
| PACKCI | SL-654 → (SL-643a → SL-643b, SL-644a → SL-644b) → SL-643c | SL-644b after D-644-4 and release read-back. SL-643c waits for both branches and the follow-up disposition recorded on treesitter-chunker#654. |
| DEPS | SL-570a → SL-570b → SL-570c → SL-570d → SL-570e → SL-570f; SL-570g independent | Parts a to e each require a candidate full tier. SL-570e also needs SL-536 and a matched base run. |
| WFPOL | (SL-670, SL-657, SL-666, SL-610) | Prefer SL-657 before SL-666, and SL-610 after SL-679 and the ready workflow edits. Keep SL-610’s three groups in order. |
| GATES | SL-566; SL-594 → SL-593; SL-679 on approval | SL-594 in a quiet window; SL-566's dispatch after the DEPS dispatches or between two of them |
| TCIMPORT | SL-678a → (SL-678b, SL-678c, SL-678d) → SL-678e | parts b to e open after SL-594 merges, or rerun CI after it |
| NATPOL | SL-611 → SL-613A → SL-613B | Reconcile active SL-609 work before the part B driver edits. |
| COVER | (SL-69s15, SL-69s17) → measurement | Measurement follows both merged slices under team-host admission. |
| EXTGATE | (SL-357 local, SL-543 local, SL-481 repo part); SL-623 docs after live `PASS` | SL-543’s new test after SL-643b if both are ready. Serialize overlapping pack adoption work. |

### Heavy-run ledger

| ID | Run | Lane | Place | Who | Trigger |
|---|---|---|---|---|---|
| HR-1 | Base and candidate measurement on the eight frozen roots, both scoped modes, one root and mode at a time | SL-812 | team host | `[executive]` | base before implementation; candidate on the final head |
| HR-2 | Denied-pack audit of the full platform-core selector list in a checkout with no compiled grammar on native Linux, macOS and Windows, one serial run at a time across all venues and OSes, subject to each place limit and outside the nightly run | SL-643b | admitted native host or separately reviewed and admitted native hosted CI route outside `ci.yml` for Linux, macOS and Windows | lane under admission, or `[executive]` on hosted CI | SL-643a's harness available, outside the nightly window |
| HR-3 | Pre-push smoke batch where a plan calls for admission | SL-536 and others | team host | lane, under admission | before first push |
| HR-4 | Representative coverage measurement over `tests` and `spec_tests`, serial | COVER | team host | `[executive]` | both slices merged |
| HR-5 | Standing Windows preflight | SL-536, SL-357, SL-543 | Windows host | `[executive]` | focused checks pass |
| HR-6 | Affected Windows nodes and preflight | SL-609 | Windows host | `[executive]` | narrow checks pass |
| HR-7 | Locked-interpreter fixture selections and the `report_launcher_pid` mutation | SL-613B | Windows host | `[owner]` | part B available on the host |
| HR-8 | Post-restart check (one tracked, serial attempt) | SL-623 | Windows host | `[executive]` | restart notice, private inputs, destination-wide grant and verified headroom |
| HR-9 | BAML grammar wheels, first attempt on the final SHA | SL-536 | hosted | `[executive]` | PR opened (path filter) or one dispatch |
| HR-10 | `language-pack-cache.yml` dispatch on the reviewed branch: three cold mirror checks | SL-644b | hosted | `[executive]` | mirror published and read back |
| HR-10a | Candidate full tier on three OSes | SL-570a | hosted | `[executive]` | PR smoke green on the final candidate |
| HR-11 to HR-14 | Candidate full tier; SL-570e also needs a successful exact-base full tier on matching runners/configuration | SL-570b, SL-570c, SL-570d, SL-570e | hosted | `[executive]` | PR open, smoke green, final rebase done; dispatch the base separately only if the qualifying run is missing |
| HR-15 | BAML grammar wheels with the new pytest pin | SL-570e | hosted | `[executive]` | candidate PR trigger; dispatch on that branch only if the PR did not trigger the workflow |
| HR-16 | Full tier, once on the final candidate SHA | SL-566 | hosted | `[executive]` | PR gates green |

No other lane dispatches a full run. SL-654 and SL-666 use naturally occurring traffic only. SL-570f is exercised by the next release run.

---

## Owner, Executive and External Steps

Steps an agent lane cannot perform. The lane plan holds the exact command and evidence format.

### Owner steps

| Step | Lane | When | Effect while pending |
|---|---|---|---|
| Choose the release treatment (D-815, decided 2026-12-06: hold for 9.0) | SL-815 | before the merge is scheduled | PR stays ready and unmerged until 9.0 |
| Approve the exact four-path deletion set, or choose regeneration (D-679, decided 2026-12-06: retire the four templates) | SL-679 | before implementation | none: the files are deleted |
| Clear public redistribution of the pinned upstream release and bundled grammars (D-644-4). Supply the source, licence links and required notices. Cleared in principle on 2026-12-06; the owner still has to approve the exact release notes | SL-644b | before any upload | retain upstream-only acquisition; SL-644b and SL-643c wait |
| Record the consumer-floor choice on treesitter-chunker#570 (D-570-1) | DEPS | at release planning | lock PRs may land; executive closure waits |
| Restart WIN and notify the executive; decide any remaining historical evidence or scoped-trust exceptions individually in writing (D-623-2) | SL-623 | notice before the live attempt; dispositions before issue closure | keep host posture private (D-623-1); a passing candidate may be documented while criteria remain open |
| Set the organization's Codecov setting so that token authentication is not required for public repositories (D-666, decided 2026-12-06: Alternative A, tokenless; no `CODECOV_TOKEN` secret) | SL-666 | when ready for hosted verification | none: a scheduled main run uploaded without a token on 2026-12-08, and the live base check was recorded on 2026-12-16 |
| Pick the document-only alternative for local actions (D-670), if wanted | SL-670 | before execution starts | none: the default ships |
| Run the locked-interpreter selections and the `report_launcher_pid` mutation on the Windows host; keep event 3077 evidence when a real denial occurs | SL-613B | part B available on the host | portable acceptance can pass; the Windows assertion stays unrecorded |
| Record any change of scope, weaker bound or exception (D-357-1, D-357-2, D-357-3, D-543-1, D-543-2) | SL-357, SL-543 | before the alternative is offered | defaults apply |
| Send the two prompts in the plan's appendices to the harness and dotfiles owners | SL-481 | now | closure evidence cannot start |
| Install phase-loop-runtime 0.7.49 or later on the team host | SL-481 | after the interim rule is applied | harness criteria unmet |
| Dotfiles transport acceptance for both team users; quota rollout after its own approval (D-481-2 default) | SL-481 | attended windows | dotfiles criteria unmet |
| Record decisions D-69-1 and D-69-2 after the new measurement | COVER | measurement published | treesitter-chunker#69 stays open |
| Choose alternatives for D-812-1, D-812-2, D-644-1 to D-644-3, D-570-2 to D-570-4, D-678-1, D-678-2, if wanted | several | before the lane's PR merges | none: defaults ship |

### Executive steps

| Step | Lane | Trigger |
|---|---|---|
| Admit and record HR-1; attach the 16 comparisons | SL-812 | admission and headroom available |
| File a follow-up issue for the streaming differences left out of scope (filed: treesitter-chunker#838); confirm closure after merge | SL-815 | plan accepted; merge |
| Run HR-5 and HR-9; record run URL, attempt, SHA and filenames; close the issue | SL-536 | pre-push gates pass |
| File the follow-up for other SIGINT-driven tests (filed: treesitter-chunker#837) and ask the reporter how the original runs were launched | SL-590 | implementation PR opens |
| Run HR-6; keep reports with the candidate SHA | SL-609 | narrow checks pass |
| Land SL-654 first and preserve the measured one-child runner through the follow-up disposition | PACKCI | before the partition or mirror helpers land |
| Preserve the original five instrumented Linux platform attempts and their inconclusive result (two comparable) | SL-654 | original instrumented sample |
| Follow the [timing follow-up plan](../plans/detailed-platform-core-duration-654.md#follow-up-cohort) and record its disposition on treesitter-chunker#654, even if inconclusive | SL-654 | before SL-643c merges |
| Publish or verify `language-pack-mirror-v1.20.0` and read back the target, notices and all seven assets. Run HR-10 before adopting the mirror | SL-644b | SL-644a merged, inputs verified and D-644-4 clearance recorded |
| Run HR-10a and HR-11 to HR-15. Compare SL-570e’s six skip artifacts with its exact merge base. Close separately after all seven parts merge or are explicitly declined and the owner records D-570-1 | DEPS | per part, after the final rebase; issue closure after the dispositions |
| Open the PRs with the body statements the plans require | SL-670, SL-610, SL-678e | lanes ready |
| Verify the same-repository upload and an accepted upload from a scheduled or manual main run; complete the live base check when a qualifying PR exists; record the readback | SL-666 | SL-666 merged; the main-run part after the owner applies the D-666 organization setting |
| Run HR-16; record run ID and SHA | SL-566 | PR gates green |
| Merge SL-594 in a quiet window or rerun CI on open `chunker/` and `cli/` PRs; file the Windows-view finding as its own issue (filed: treesitter-chunker#938) | SL-594 | review done |
| Investigate a red Mypy step. Use a dedicated reseed PR only for a fully explained checker, config or type-stub migration on accepted sources | SL-593, DEPS | a diagnostic change is observed |
| Attach the decision reference; run the committed-lane check; record both SHAs, the deletion list and the guard verdict | SL-679 | owner approval recorded |
| Attach Windows artifacts in a runner-stamped amendment before claiming a live join | SL-613B | a real denial is observed |
| Open the slice PRs without a closing keyword; run HR-4; publish the top-12 view; reconcile tracker, matrix and issue body | COVER | gates pass; both slices merged |
| File or link the SL-357 unsafe-language fallback gap and assign the deployment-guide examples. Complete both downstream records under EC-EXTGATE-8 before adoption and attach qualification evidence at adoption | SL-357, SL-543 | SL-357 requires compatibility and runtime checks. SL-543 keeps the pack bypass pending selected-image evidence. |
| Obtain the private comparison sample and WIN-wide reservation, recheck headroom and run HR-8. After `PASS`, submit the four-file docs PR by reference. After merge, post the six-item status and close separately only when every item has evidence or a linked owner disposition | SL-623 | owner’s restart notice and destination admission; same-attempt evidence for publication |
| File the follow-up issue for the in-checkout `TMPDIR` hazard (filed: treesitter-chunker#934); apply the interim `TMPDIR` rule to every governed brief; run the runbook and close | SL-481 | now; now; after the owner steps |

### External parties

| Dependency | Needed by | State at planning |
|---|---|---|
| [xberg-io/tree-sitter-language-pack#233](https://github.com/xberg-io/tree-sitter-language-pack/issues/233) for a deadline inside the native getter | SL-357 adoption | Closed as completed. The 2026-12-03 reply names 1.29.0 and static Linux x86-64 wheel inspection found global deadline and cache-only functions. The inspected 2.2.0 wheel provides pack methods. Its declared public Python exports omit both global wrappers, `get_parser` and `LanguageRegistry`. Verify shared global acquisition state before considering a handle. |
| [xberg-io/tree-sitter-language-pack#234](https://github.com/xberg-io/tree-sitter-language-pack/issues/234) for selected-image identity | SL-543 adoption | Closed as completed through [xberg-io/tree-sitter-language-pack#250](https://github.com/xberg-io/tree-sitter-language-pack/pull/250). That change embeds the source and query hashes at build time. The inspected Linux x86-64 2.2.0 wheel declares no selected-image digest in `GrammarSource`. |
| agent-harness#1220: fix released in phase-loop-runtime 0.7.49; not installed on the team host | SL-481 closure | released, not installed |
| dotfiles#34 (transport acceptance) and dotfiles#158 (quota rollout) | SL-481 closure | open |
| Codecov organization setup for tokenless uploads (no token) | SL-666 live check | uploads rejected on 2026-12-01; tokenless PR-head uploads accepted on 2026-12-06 and a main snapshot on 2026-12-08 |
| GitHub-hosted `macos-15` arm64 and `macos-15-intel` runners | SL-536 | available |
| The Windows validation host and its destination coordinator | SL-623 live check; shared host for SL-609, SL-613B and HR-5 | SL-623 awaits a qualifying restart and an exclusive cross-account grant through process-tree exit; defer if the grant or headroom is unavailable |

**EC-EXTGATE-8 owner revision, 2026-12-17 UTC.** For these two requests only, the owner accepts the
upstream member’s 2026-12-02 edits together with the dated decisions as amendment evidence.

- For treesitter-chunker#357, record the edit to [xberg-io/tree-sitter-language-pack#233](https://github.com/xberg-io/tree-sitter-language-pack/issues/233),
  the [December 2 form response](https://github.com/xberg-io/tree-sitter-language-pack/issues/233#issuecomment-7351563869)
  and the [December 3 deadline decision](https://github.com/xberg-io/tree-sitter-language-pack/issues/233#issuecomment-7373020153).
- For treesitter-chunker#543, record both edits to [xberg-io/tree-sitter-language-pack#234](https://github.com/xberg-io/tree-sitter-language-pack/issues/234),
  the [December 2 form response](https://github.com/xberg-io/tree-sitter-language-pack/issues/234#issuecomment-7351564467)
  and the December 4 merge of [xberg-io/tree-sitter-language-pack#250](https://github.com/xberg-io/tree-sitter-language-pack/pull/250).

The upstream decisions retired the
2027-01-05 17:00 UTC no-answer checkpoint. Use the December 3 reply for EC-EXTGATE-2 and the December 4 merge for EC-EXTGATE-4.
The inspected 2.2.0 Linux x86-64 wheel is tagged `manylinux_2_38`. The other two are tagged `manylinux_2_34`.
A separate compatibility change must follow the DEPS single-writer rule for `uv.lock`. Check the deployment floor,
the pinned CI assertion, `chunker/prewarm.py` and the type gate coordinated with SL-594. Recheck the SL-644 mirror
and D-644-4 clearance for the proposed version. Re-plan SL-623 if the Windows oracle changes before the live attempt.
Both newer releases are outside language-pack `>=1.20,<1.21`, and the locked 1.20.0 wheel lacks the new interfaces.
The detailed plans record the published wheels and signatures. The downstream evidence was recorded on both issues on 2026-12-17.
Compatibility admission and runtime proof remain pending. Keep verified prewarm, current native defaults and the bypass for unidentified selections.

---

## Owner Decisions

Copied from the `## Owner decisions` section of each plan. The plan text governs. Lanes not listed have no owner decision.

| ID | Issue | Decision | Default | Alternative | Consequence |
|---|---|---|---|---|---|
| D-815 (decided 2026-12-06: hold for 9.0) | treesitter-chunker#815 | Release treatment of the streaming identity change; the owner chooses before the merge is scheduled | Hold for 9.0 (conservative default): keep existing streaming IDs throughout 8.x; merge the classification change and migration note for 9.0 | Ship in 8.x: publish the same fix and migration note in the next 8.x release. Or pin the difference: preserve the 8.x streaming kinds and IDs indefinitely and replace the relabelling with tests and docs that pin both sets of results | Default: consumers rechunk affected streamed collections and refresh stored retrieval records at the major upgrade. Ship in 8.x: the project's first documented rechunk outside a major release; affected streaming consumers must migrate on that update. Pin: VFS can still switch kinds and IDs when a file grows past 10 MiB |
| D-812-1 | treesitter-chunker#812 | Withholding rule for a flagged caller in the two experimental scoped modes | Unconditional withholding; supersedes the unparsed-caller portion of R5-X1-4 | Retain the old conditional taint check | Default can remove valid edges in benign files such as a Latin-1 module; the eight-root comparison quantifies its cost. Alternative preserves those resolutions and the demonstrated incorrect target |
| D-812-2 | treesitter-chunker#812 | A flagged file hiding a write to a clean package initializer, or a clean caller that mentions `__path__` | Leave and document, pinned by a test (follows R5-X1-4's treatment of an evaluator elsewhere) | `py_modules.tier1_reason` returns `run-tainted:unparsed-file` for a `keep_local_taints` caller whenever that cause applies to it | Default: the clean package can still resolve `t()` to its own declaration even when CPython calls `other.t`. Alternative: a flagged production file would withhold package-local `imports` proofs across the root, including valid ones; structural would still resolve the clean caller; it requires measuring those clean-caller losses separately on all eight roots |
| D-644-1 | treesitter-chunker#644 | Hosting of the mirror | Release assets on this repository (no cost, no new service, anonymous read for forks) | Object storage or another host | Default: the mirror shares GitHub's release infrastructure with upstream, so it covers an upstream repository that is renamed, deleted, re-published or individually failing, but not a GitHub-wide release outage. Alternative: independent of GitHub, but costs money and adds an account to maintain |
| D-644-2 | treesitter-chunker#644 | Audience of the mirror | CI only; user documentation does not mention the mirror, so it can be moved or removed | Advertise the URL in `docs/packaging.md` | Alternative: users start to depend on it and it becomes a published asset that cannot be dropped freely |
| D-644-3 | treesitter-chunker#644 | Retention of mirror tags | Keep every published mirror tag (about 129 MiB each) | Delete tags older than the supported release | Alternative: older commits then fall back to upstream on a cold cache |
| D-644-4 (cleared in principle 2026-12-06; release notes still need approval) | treesitter-chunker#644 | Permission to redistribute the pinned upstream binaries and bundled grammars | Hold publication and CI adoption until the owner records clearance, source, licences and required attribution | Use a private store only if permitted | Without permission, retain upstream-only acquisition and leave the issue open. A private store needs credentials and cannot serve fork PRs anonymously. |
| D-570-1 | treesitter-chunker#570 (part a) | Consumer floors in `pyproject.toml` | Leave every floor as it is and fix advisories in the lock only | Raise floors to the fixed versions in a release | Default: a consumer may still install a version with a known advisory. Alternative: installs that pin older versions fail to resolve; it changes the published dependency contract and belongs in a release note |
| D-570-2 | treesitter-chunker#570 (part b) | Accept the `/openapi.json` change | Accept: the `ValidationError` schema gains two optional properties that describe fields already sent | Stay on starlette 0.49.1 and keep five open advisories, one of which is observable | Default: generated clients see two new optional fields. Alternative: the deployment lock keeps a known redirect-poisoning path |
| D-570-3 | treesitter-chunker#570 (part b) | How far to go on Starlette 1.x | 1.3.1 with fastapi 0.133.0 (smallest fix, no new package, no header change) | The newest pair (fastapi 0.165.0, starlette 1.10.0), which also adds `opentelemetry-api` to the `api` environment and `Vary: Origin` on every response | Default: a later bump past starlette 1.6.0 or fastapi 0.141.1 needs its own contract review. Alternative: a wire-visible header change and a new runtime package now |
| D-570-4 | treesitter-chunker#570 (part b) | Test client transport | Keep `httpx` in the dev extra and live with one deprecation warning | Add `httpx2` to the dev extra | Default: a future Starlette release that drops the `httpx` fallback will need `httpx2` then. Alternative: a new dev dependency now (not trialled against the tests) |
| D-670 | treesitter-chunker#670 | Local-action rule for write jobs (issue item 3) | Enforce the empty allow-list: a job that holds a write scope may not use an action from this repository by a local form | Document only: ship items 1 and 2 and state the gap | Default: no workflow changes today; a later PR that needs a wrapper in a write job fails the `policy` lane until a reviewed change adds the one-level traversal. Alternative: `release.yml:create-release` and any future write job outside the two allow-listed groups accept a local wrapper whose checkout the policy cannot see; enforcement then needs a follow-up issue |
| D-666 (decision made 2026-12-06: Alternative A, tokenless uploads) | treesitter-chunker#666 | Whether and how to publish coverage to Codecov | Repository-scoped `CODECOV_TOKEN` stored as a repository Actions secret | A: tokenless uploads. B: OIDC in a separate plan. C: retire external reporting | Default: limits upload authority to this repository; fork PRs do not receive the secret; authentication keeps failing open until provisioning. A: stores no GitHub credential and allows anyone to submit coverage for the organization's public repositories. B: needs `id-token: write`, an environment-protected job and permissions-policy changes; avoids a stored upload credential. C: removes the upload and badge, closes the issue on the documented contract and gives up hosted PR comparisons |
| D-679 (decided 2026-12-06: retire) | treesitter-chunker#679 | Retire or regenerate the Homebrew formulas and the conda recipe | Recommended: retire the four tracked templates; the owner approves the exact deletion set before implementation | Regenerate and maintain the templates; hold the deletions and replace the implementation plan | Default: removes broken source-checkout installation inputs and the need to maintain their floor declarations; contents remain available at the planning SHA; distribution stays PyPI-only. Alternative: incurs ongoing release work; publication or a tap or channel would require a separate owner decision |
| D-678-1 | treesitter-chunker#678 (part a) | Public introspection contract | Preserve audited public signatures and previously successful affected type-hint lookups; move eight package bindings and keep 107 | A: keep `top` and `exported` plus the phase-14 registry binding. B: keep `top`, the registry binding and both phase-19 `Node` bindings. C: retain the global ignores | Before A or B, remeasure removals and failures, rerun both compliance tests and revise the oracle, parts b to e and the public contract. C requires an owner change to the issue’s acceptance criteria. |
| D-678-2 | treesitter-chunker#678 (part b) | Removing 8 incidental module attributes in an 8.x release | Move them and list them under `### Changed` | Keep them at runtime with the same reason comment | Default: `from chunker.rules.engine import Node` and the seven like it raise `ImportError`; no tracked code or document does that. Alternative: no attribute changes at all; part b shrinks to comments and the test-file edits |
| D-69-1 | treesitter-chunker#69 | Support for `chunker/interfaces/stubs.py` (ships in the wheel; no importer found); the owner confirms its consumer contract after the new measurement | Keep the published scaffold; if it has no supported consumer, document that disposition and retain it in coverage reporting | Supported consumer: keep the module and cover the confirmed behavior in a separate reviewed slice. Or retirement | Retirement removes a published module and requires a separate issue, changelog and release decision, plus an updated frozen wheel inventory and hash |
| D-69-2 | treesitter-chunker#69 | When the issue closes | The issue's per-behavior-cluster acceptance: every remaining supported cluster needs reviewed real-fixture and mutation evidence | Bounded five-point alternative: the owner amends the acceptance to the top-12 rule | Default: a supported cluster held by a defect keeps the issue open. Alternative: a High-risk row can be discharged by existing tests or a linked open defect, Medium and Low rows need only a reason, work outside the top 12 may remain, and the campaign could close without another slice after measurement |
| D-357-1 | treesitter-chunker#357 | Scope of D1 | Retain D1 and ordinary native defaults; add only opt-in settings for capabilities proven on the supported pack | Explicitly narrow D1 to verified prewarm if propagation is declined | Default preserves callers' existing acquisition behavior. Alternative: consumers would still have to prewarm on a slow connection; record that tradeoff and the revised closure reason |
| D-357-2 | treesitter-chunker#357 | Where the first-use deadline is enforced | Wait for a deadline inside the native getter; D1 stays open until the release qualifies | On the current lock, when the deadline setting is present and the pack language is absent, invoke `prewarm(deadline=<setting>)` once, then perform ordinary lookup | Alternative adds a cold-path subprocess and prewarm's cache-custody checks; eviction between listing, prewarm and lookup can still start a native 60-second download; the owner records acceptance of this weaker bound and its closure implications before it is offered |
| D-357-3 | treesitter-chunker#357 | Strict offline lookup | Keep strict offline lookup out of D1 and ship the verified prewarm workflow | Approve a separate public cache-only setting once the binding can guarantee zero network connections on a hit or miss | Alternative adds a public setting outside D1 |
| D-543-1 | treesitter-chunker#543 | Guarantee for providers without reliable evidence | Keep the published bypass for every unproven provider and leave the all-language issue open | Accept a narrower public guarantee covering only providers that can supply reliable evidence, close the narrowed issue explicitly and track the named exceptions | Default trades repeat extraction for correct results. Both choices retain the no-read, no-write behavior for unidentified selections |
| D-543-2 | treesitter-chunker#543 | BAML companion identity | Keep the companion on the bypass until a build identity follows its loaded capsule | Publish `companion:treesitter-chunker-baml-grammar@0.1.0` at selection, using the distribution and version rule already used for official Python and JS | Default preserves isolation across same-version rebuilds. Alternative: BAML becomes cacheable on the current lock, but a same-version rebuild could serve chunks from the previous build; the owner records acceptance of that exception first |
| D-623-1 | treesitter-chunker#623 | Host configuration disclosure | Publish the validated result and host roles only. Keep the posture and raw telemetry private | Owner separately authorizes broader disclosure | Broader disclosure reveals operational security information. |
| D-623-2 | treesitter-chunker#623 | Historical attribution, provenance, scoped trust and reboot persistence | Keep each unmet criterion open after a live `PASS` | Owner explicitly accepts specified gaps or the current configuration in a linked written disposition, including the consequence for persistence | R5-WIN-1 and R5-WIN-2 authorize no waiver. Close separately only when all six criteria have evidence or an explicit disposition. |
| D-481-1 | treesitter-chunker#481 | How to make verification safe for an in-checkout `TMPDIR` | Request a short per-run leaf on approved disk outside the checkout and home, preserving the CLI config contract; use the per-run interim override until then | Isolate fixtures in the follow-up, change the config lookup boundary (treesitter-chunker#397), or remove the tracked `.chunkerrc` | Fixture isolation preserves the public behavior; changing lookup or removing the config changes CLI behavior in a clone. Any choice must address window coverage, home checkout scope and the remaining runbook checks |
| D-481-2 | treesitter-chunker#481 | Dotfiles deployment required for closure | Wait for both-user transport evidence and the separately approved, verified quota rollout (dotfiles#34 and dotfiles#158) | Explicitly accept merged dotfiles#68 plus the transport check for the executing user | Alternative: closure can follow the remaining repo and harness proofs while the second-user checks and live cap stay tracked in dotfiles#34; this choice does not authorize quota activation |

---

## Phase Dependency DAG

```
Roots (admitted in priority order; at most three phases execute at once):

  P1  CORRECT   SL-812 | SL-815 [owner: D-815]
  P2  TESTREL   SL-536 | SL-612 | SL-590 | SL-609
  P2  PACKCI    SL-654 → (SL-643a → SL-643b | SL-644a → SL-644b) → SL-643c
  P3  DEPS      SL-570a → b → c → d → e → f (lock windows) | SL-570g
  P3  WFPOL     SL-670 | SL-657 | SL-666 | SL-610 groups 1 → 2 → 3
  P4  GATES     SL-566 | SL-594 → SL-593 | SL-679 [owner: D-679]
  P4  TCIMPORT  SL-678a → (SL-678b | SL-678c | SL-678d) → SL-678e
  P4  NATPOL    SL-611 → SL-613A → SL-613B
  P5  COVER     (SL-69s15 | SL-69s17) → measurement [owner: D-69-1, D-69-2]
  P6  EXTGATE   SL-357 | SL-543 | SL-623 | SL-481               (local slices now; the rest gated)

  CORRECT, TESTREL, PACKCI, DEPS, WFPOL, GATES, TCIMPORT, NATPOL, COVER ──► CLOSEOUT

  parallel after start: CORRECT, TESTREL, PACKCI, DEPS, WFPOL, GATES, TCIMPORT, NATPOL, COVER, EXTGATE
  CLOSEOUT is terminal; it does not wait for EXTGATE or for any owner-gated lane.
```

Edges: CORRECT→CLOSEOUT; TESTREL→CLOSEOUT; PACKCI→CLOSEOUT; DEPS→CLOSEOUT; WFPOL→CLOSEOUT; GATES→CLOSEOUT; TCIMPORT→CLOSEOUT; NATPOL→CLOSEOUT; COVER→CLOSEOUT.

Non-DAG gates (one lane each, so they are not phase edges):

- DEPS lane SL-570e requires SL-536 on main (IF-0-TESTREL-2). Parts a to d, f and g have no dependency on TESTREL.
- NATPOL lane SL-613B reconciles active SL-609 cleanup-driver work before merge (IF-0-TESTREL-1). SL-611 and SL-613A can proceed independently of TESTREL.
- TCIMPORT lanes SL-678b to SL-678e open after IF-0-GATES-1 is on main, or rerun CI after it merges.
- A red DEPS Mypy step triggers investigation. A justified checker, config or stub migration uses IF-0-GATES-2 in its own PR. A runtime regression requires its own fix or debt review.
- WFPOL lane SL-610 prefers to merge after IF-0-TESTREL-2, SL-679, SL-570e, IF-0-PACKCI-2, IF-0-WFPOL-1 and IF-0-GATES-3; whichever PR merges later reruns the SL-610 suite.
- EXTGATE lane SL-543 adds its test under IF-0-PACKCI-1 if PACKCI has merged it.
- COVER lane SL-69s17 imports helpers frozen by IF-0-TESTREL-1 and IF-0-NATPOL-1 and re-points the import if either moves.

---

## Top Interface-Freeze Gates

1. **IF-0-CORRECT-1** — The single `## [Unreleased]` section of `CHANGELOG.md`, directly above `## [8.0.0] - 2026-12-01`. The first changelog-writing PR to merge creates it. Every later writer adds its bullet under the matching Keep a Changelog subsection (`### Security`, `### Added`, `### Changed`, `### Fixed`) and never adds a second heading. `tests/test_call_resolution_surface.py` reads the `## [8.0.0]` section by name, so a heading above it is safe.
2. **IF-0-CORRECT-2** — Python scoped fact version 47 in `CALL_RESOLUTION_FACT_VERSIONS` (JS stays 33) with regenerated Python entries in `tests/fixtures/call_resolution/scope_facts_digests.json`. No other lane in this roadmap changes recorded scope facts, so no other lane bumps a fact version or regenerates these digests. *Note 2026-12-26:* SL-812 landed with these versions. Work outside this roadmap raised them; main now has Python 49 and JS 34.
3. **IF-0-TESTREL-1** — `tests/native_barrier.py`: a publisher that exposes complete bytes and then signals completion, and a bounded open for an acknowledged, immutable, test-owned payload. With it, the reworked cleanup driver and Windows fixture driver in `tests/test_native_probe_fixture_cleanup.py` and `tests/test_compiled_grammar_analysis_contract.py`. NATPOL lane SL-613B builds on it.
4. **IF-0-TESTREL-2** — The BAML wheel workflow matrix after treesitter-chunker#536: both `macos-arm64` rows on `runner: macos-15`, the Intel rows on `macos-15-intel`, the `CIBW_ENVIRONMENT_MACOS` deployment-target entry, and the existing step names and mutation anchors unchanged. SL-570e and SL-610 edit and scan this file afterwards.
5. **IF-0-PACKCI-1** — The platform-core runner contract in `scripts/run_platform_core.py`: a hermetic phase (`-m "not pack"` with `-p scripts.pytest_pack_gate` and the pack denied), a bundle check, then a pack phase (`-m pack`); exit status 10 when the bundle is unavailable; the `pack` marker registered in `pyproject.toml`; on Linux the CPU line and `--durations=0 --durations-min=1.0` in both phases.
6. **IF-0-PACKCI-2** — The mirror contract: tag `language-pack-mirror-v<pinned release>` on this repository, `chunker.prewarm._METADATA_SHA256` as the only trust root, the step `Acquire verified language pack` directly after `Restore language pack` in jobs `test`, `platform` and `warm`, the step `Check language pack mirror cold` directly after `Save language pack` in `platform` and `warm`, and no `TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL` in any workflow, job or step `env`.
7. **IF-0-DEPS-1** — `tests/test_lock_advisory_floors.py` (one parametrized row per fixed package) and `tests/test_api_rest_contract.py`, both on the pull-request smoke list. Later lock parts extend the floor test. Part b preserves all existing REST cases and extends the contract.
8. **IF-0-WFPOL-1** — The Codecov step shape: exactly one `codecov/codecov-action` step, last in the Linux `platform` job, with `token: ${{ secrets.CODECOV_TOKEN }}` and `disable_search: true`, and exactly one `secrets.CODECOV_TOKEN` occurrence in the workflow. No lane appends a step after it. *Amended 2026-12-06:* this shape, including the last-step rule and the rule that no step follows it, is withdrawn; the upload is tokenless. The frozen shape is now: exactly one `codecov/codecov-action` step, in the Linux `platform` job, at the exact SHA `fb8b3582c8e4def4969c97caa2f19720cb33a72f`, named `Upload coverage`, with `continue-on-error: true`, `timeout-minutes: 5`, no `env`, and `with` of exactly `files: ./coverage.xml`, `disable_search: true`, `disable_telem: true`, `fail_ci_if_error: true` and `verbose: false`; and no `secrets` reference anywhere in the workflow file. See the amendment in [detailed-codecov-base-reports-666.md](../plans/detailed-codecov-base-reports-666.md).
9. **IF-0-WFPOL-2** — The workflow interpreter scan after treesitter-chunker#610: the text rules and parsed checks in `tests/test_release_hygiene_policy.py`, listed one for one in `CONTRIBUTING.md`. Every later workflow edit must pass them.
10. **IF-0-GATES-1** — The mypy baseline form: one line per accepted error instance in `docs/development/mypy-baseline.txt`, compared by count, with the helpers `_read_baseline`, `_format_baseline` and `_total` in `scripts/mypy_gate.py`. `--update` only removes lines.
11. **IF-0-GATES-2** — `python scripts/mypy_gate.py --reseed <base-commit>` and the `### Reseed the mypy baseline` procedure in `CONTRIBUTING.md`. On Linux it measures accepted sources and allows changes only to the reviewed lock, configuration and generated baseline. Each positive delta requires evidence.
12. **IF-0-GATES-3** — The canonical Black command with the four tracked `chunker/build` modules as literal operands, mirrored in `ci.yml`, `release.yml`, `CONTRIBUTING.md`, `docs/development/RELEASE_CHECKLIST.md` and `BLACK_PATHS`. A new tracked build module is added to all five.
13. **IF-0-TCIMPORT-1** — The classification rule (`### Typing-only imports` in `CONTRIBUTING.md`), the probe `tests/import_surface_probe.py`, the oracle `tests/test_import_surface_oracle.py`, the binding ledger `tests/fixtures/import_surface/tc678_ledger.json` and the fixed witness list `tests/fixtures/import_surface/tc678_witnesses.txt`. Part a registers the oracle in smoke. Part b alone updates the ledger with the corresponding moves.
14. **IF-0-NATPOL-1** — The v2 policy record reader and reporter in `tests/native_policy.py`: four-field shapes and the exact ` path=<json.dumps(path)> worker_pid=<decimal>` suffix. v1 stays confined to the callers that existed before part A until part B retires it.
15. **IF-0-EXTGATE-1** — The admitted upstream release record: for each of xberg-io/tree-sitter-language-pack#233 and xberg-io/tree-sitter-language-pack#234, the reply, tagged wheel, actual signature and guarantee, recorded on the downstream issue. A release outside the supported pin is admitted first by its own compatibility change (pin, prewarm integrity, Boundary IR review). An API promise, an arbitrary newer install or a pin changed to satisfy a test does not open the gate.

---

## Phases

### Phase 1 — Product correctness (CORRECT)

**Objective**
Make streaming chunk kinds match regular chunking for Scala, Clojure and SQL (treesitter-chunker#815), and withhold Python lexical call proofs that originate in a file the analyzer could have misread (treesitter-chunker#812).

**Exit criteria**
- [ ] EC-CORRECT-1 — treesitter-chunker#815: on the PR head, `chunk_file_streaming`, VFS streaming and `ParallelChunker(use_streaming=True)` report the same kinds, routes and IDs as `chunk_file` for the three languages, the new tests fail with base `chunker/core.py` restored, and regular records for the smoke samples and Boundary IR fixture repos are identical before and after. No golden, parser pin or fact version changes.
- [ ] EC-CORRECT-2 — treesitter-chunker#815 release treatment: the PR is review-approved and green, and is either merged under the owner's recorded choice or held unmerged under the D-815 default with the hold recorded on the issue. The fix and its migration note merge together.
- [ ] EC-CORRECT-3 — treesitter-chunker#812: both scoped modes withhold every Tier 1 local proof that originates in a Python file meeting `parse_hazard`; clean same-file positives still resolve; the Python fact version is 47 and JS stays 33 (IF-0-CORRECT-2); `call_resolution="name"` output is byte-identical to off; no Boundary IR golden is regenerated.
- [ ] EC-CORRECT-4 — treesitter-chunker#812 cost: base and candidate measurements exit zero on all eight checksum-matched roots, the 16 scoped comparisons are attached with both revisions, the observed loss is recorded (including zero) and every changed site is explained before counts are published (HR-1).
- [ ] EC-CORRECT-5 — `CHANGELOG.md` has exactly one `## [Unreleased]` heading above the 8.0.0 section (IF-0-CORRECT-1), and it carries an entry for each merged lane.
- [ ] EC-CORRECT-6 — Each merged lane's issue is confirmed closed, the follow-up issue for the streaming differences left out of scope is filed, and every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into two lanes sharing only the changelog:
  - **SL-815** owns `chunker/core.py`, `tests/test_streaming_languages.py` and its four docs.
  - **SL-812** owns `chunker/call_resolution/py_scope.py`, `chunker/call_resolution/facts.py`, its two test files, the digest fixture and its docs.
- Both write `CHANGELOG.md`. SL-812 is expected to merge first and create the heading. If the owner picks the 8.x option of D-815 early, the first ready lane creates it.
- SL-815 stops at "ready" under the default. A held PR that touches `chunker/` reruns CI after SL-594 merges (serialization table).
- HR-1 is the phase's heavy run: one process, one root and mode at a time, under admission. The base measurement precedes implementation.

**Non-goals**
- The other streaming differences found during research (Haskell, C++, Julia, Go, R, MATLAB, Vue, Svelte, Dart). The clean-package limit of D-812-2. Any release.

**Key files**
- `chunker/core.py`
- `chunker/call_resolution/py_scope.py`
- `chunker/call_resolution/facts.py`
- `tests/test_streaming_languages.py`
- `tests/test_call_resolution_tier2_py.py`
- `tests/fixtures/call_resolution/scope_facts_digests.json`
- `CHANGELOG.md`

**Depends on**
- (none)

**Produces**
- IF-0-CORRECT-1
- IF-0-CORRECT-2

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `docs/call-resolution.md`, `docs/interface-boundary-spec.md`, `docs/cli-reference.md`, `docs/chunk-identity.md`, `CHANGELOG.md`
- evidence paths: `plans/phase-plan-v5-CORRECT.md`, PR verification logs, the eight-root comparison
- redaction posture: `metadata_only`
- human input required: D-815 (`blocker_class=product_decision_missing`) before SL-815 merges
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 2 — Test and workflow reliability (TESTREL)

**Objective**
Restore the native macOS arm64 BAML wheel jobs (treesitter-chunker#536) and remove three false or blind test results: a commit-lookup limit test that passes without the limit (treesitter-chunker#612), an interrupt that depends on the inherited SIGINT disposition (treesitter-chunker#590), and a Windows read of a freshly published barrier file (treesitter-chunker#609).

**Exit criteria**
- [ ] EC-TESTREL-1 — treesitter-chunker#536: both halves of the BAML wheel workflow use a standard `macos-15` arm64 runner; one first-attempt run on the final SHA has 11 successful jobs; the sdist and five wheels verify with the same macOS minimum and the same five targets; the run URL, attempt, SHA and filenames are recorded and the issue is closed (IF-0-TESTREL-2, HR-9).
- [ ] EC-TESTREL-2 — treesitter-chunker#612: the install-abort test passes with one observed timeout of `3.0`, and the plan's scratch mutation fails at the limit assertion. The installer's production timeout policy is unchanged.
- [ ] EC-TESTREL-3 — treesitter-chunker#590: the two interrupted-run cases pass with SIGINT inherited ignored and `--timeout=60` unchanged; a stalled child reports what it last did; each of the nine named mutations fails its tests; `chunker/` is untouched.
- [ ] EC-TESTREL-4 — treesitter-chunker#609: the worker-lifetime tests observe cleanup and return on Windows; an allowed open error recovers with a log and a matching warning; a persistent denial reaches the fixed deadline with the final OS error intact; the Windows log and report pairs exist for the tested SHA (IF-0-TESTREL-1, HR-6).
- [ ] EC-TESTREL-5 — No timeout value is raised and no test is loosened in this phase, and every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into four lanes with disjoint files, except one shared test file:
  - **SL-536** owns `.github/workflows/baml-grammar-wheels.yml` and the BAML tests in `tests/test_release_hygiene_policy.py`.
  - **SL-612** owns the `INSTALL` child instrumentation and the commit-lookup commentary in `tests/test_cache_entry_transactions.py`.
  - **SL-590** owns `tests/txn_barrier.py`, one new block at the end of the same test file and one paragraph of the contract doc. It merges after SL-612 or rebases by symbol.
  - **SL-609** owns `tests/native_barrier.py` (new) and the three native test modules.
- SL-609 publishes IF-0-TESTREL-1 for the SL-613B driver edits. SL-611 and SL-613A can start earlier.
- SL-536 and SL-609 each need a run on the Windows validation host (HR-5, HR-6); those runs are serialized.

**Non-goals**
- Migrating the Intel runner label. Other SIGINT-driven tests outside the smoke selection. Any change under `chunker/`.

**Key files**
- `.github/workflows/baml-grammar-wheels.yml`
- `tests/test_release_hygiene_policy.py`
- `tests/test_cache_entry_transactions.py`
- `tests/txn_barrier.py`
- `tests/native_barrier.py`
- `tests/test_compiled_grammar_analysis_contract.py`
- `tests/test_native_probe_fixture_cleanup.py`
- `tests/test_grammar_integrity.py`
- `docs/development/cache-transaction-contract.md`

**Depends on**
- (none)

**Produces**
- IF-0-TESTREL-1
- IF-0-TESTREL-2

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `docs/development/cache-transaction-contract.md` ("Test seam" paragraph)
- evidence paths: `plans/phase-plan-v5-TESTREL.md`, PR logs, the BAML run record, the Windows reports
- redaction posture: `metadata_only`
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 3 — Platform-core and language-pack CI (PACKCI)

**Objective**
Show where Linux platform-core spends its time (treesitter-chunker#654), make platform core run without a live language pack until a verified bundle is present (treesitter-chunker#643), and serve cold CI caches from a verified mirror on this repository (treesitter-chunker#644).

**Exit criteria**
- [ ] EC-PACKCI-1 — treesitter-chunker#654 instrumentation: on Linux the runner prints the CPU model and usable logical CPU count where available and each pytest phase that takes at least one second; selectors, coverage flags and both time budgets are unchanged.
- [ ] EC-PACKCI-2 — Preserve the original five instrumented Linux platform attempts, including their conclusions and the inconclusive result with two comparable workloads. Apply the follow-up plan's closing rule and record the follow-up disposition on treesitter-chunker#654 before SL-643c merges, even if inconclusive.
- [ ] EC-PACKCI-3 — treesitter-chunker#643: with an empty home and unreachable proxies, `scripts/run_platform_core.py --platform linux` exits 10 with one `language-pack bundle unavailable` line and no `FAILED` line; the hermetic audit is clean; hosted platform core passes on Linux, Windows and macOS; the audited test edits preserve collected cases and strengthen the swallowed registry fallback assertion (IF-0-PACKCI-1, HR-2).
- [ ] EC-PACKCI-4 — treesitter-chunker#644: redistribution clearance, approved notices and read-back at the reviewed tag target are recorded; the release `language-pack-mirror-v1.20.0` lists `parsers.json` and six platform archives and is not marked latest; a dispatched cache workflow run passes the cold mirror check on three OSes; no workflow gains a write grant (IF-0-PACKCI-2, HR-10).
- [ ] EC-PACKCI-5 — The runner carries both changes: the duration options appear in both phases and the runner test expects two pytest children on success and one on a first-child failure.
- [ ] EC-PACKCI-6 — Every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into six lanes. SL-654 lands first with the runner observations and tests. Two branches can then proceed:
  - **SL-643a** adds the denial harness, marker and selector. **SL-643b** uses it to classify all selected cases on each applicable OS, including concurrently enrolled selectors, and repairs the swallowed registry fallback assertion.
  - **SL-644a** adds the mirror script and offline tests to smoke and platform core. **SL-644b** adopts it in CI after owner clearance, publication and read-back.
- **SL-643c** changes the runner last, after both branches and the follow-up disposition recorded on treesitter-chunker#654. The helper and selector additions leave the measured single pytest invocation intact. Both successful Linux phases retain the duration flags. A first-child failure still returns immediately.
- SL-643's audit runs in a checkout without a locally built Rust grammar. A test that fails there for a reason other than a missing grammar is a finding, not something to mark.
- SL-644b needs the cleared mirror release published and verified before wiring the workflows. Its cold check goes directly after `Save language pack` (IF-0-PACKCI-2).

**Non-goals**
- A runtime speed fix. Offering the mirror to users (D-644-2). Mirror hosting outside this repository (D-644-1).

**Key files**
- `scripts/run_platform_core.py`
- `scripts/pytest_pack_gate.py`
- `scripts/pytest_skip_report.py`
- `scripts/language_pack_mirror.py`
- `tests/test_platform_core_pack_partition.py`
- `tests/test_pytest_skip_report.py`
- `tests/test_language_pack_mirror.py`
- `tests/test_ci_scope_policy.py`
- `.github/workflows/ci.yml`
- `.github/workflows/language-pack-cache.yml`
- `pyproject.toml`
- `docs/development/cache-transaction-contract.md`

**Depends on**
- (none)

**Produces**
- IF-0-PACKCI-1
- IF-0-PACKCI-2

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `docs/development/cache-transaction-contract.md`, `CONTRIBUTING.md`, `docs/development/RELEASE_CHECKLIST.md`
- evidence paths: `plans/phase-plan-v5-PACKCI.md`, PR logs, the original five job logs and their disposition, the recorded follow-up disposition on treesitter-chunker#654, owner clearance, release read-back and hosted cold checks
- redaction posture: `metadata_only`
- human input required: owner redistribution clearance (D-644-4) before publication, SL-644b and SL-643c
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 4 — Dependency advisories (DEPS)

**Objective**
Clear the deferred dependency advisories of treesitter-chunker#570 from the lock and from the VS Code extension, one independently landable upgrade at a time, behind a REST contract test and a lock floor test.

**Exit criteria**
- [ ] EC-DEPS-1 — Part a: the REST contract test passes unchanged on the old lock and on the new lock; the lock differs only in the packages the plan names; a fresh advisory scan no longer lists GHSA-7f5h-v6xp-fcq8 on the upgraded Starlette row, and the candidate full tier passes (IF-0-DEPS-1, HR-10a).
- [ ] EC-DEPS-2 — Part b: the lock carries starlette 1.3.1 and fastapi 0.133.0; every part a contract case passes without edits; the two new tests fail when the lock is reverted; the audit includes clean rows for both exact pins (HR-11).
- [ ] EC-DEPS-3 — Parts c, d and f: the lock carries pyarrow 23.0.1, filelock 4.2.1 with virtualenv 21.14.13, and cryptography 50.0.0 with setuptools 84.1.0, wheel 0.46.2 and pbr 7.0.0; each floor row fails when its lock entry is reverted; the audits report no findings for the upgraded packages; the `black` rows remain and are recorded as deferred (HR-12, HR-13). *Note 2026-12-26:* the lock carries filelock 4.3.0, because newer advisories match 4.2.1 (decision of 2026-12-09 in the part d plan).
- [ ] EC-DEPS-4 — Part e: pytest is 9.0.3 in the lock and in every workflow pin; the three-OS full tier passes and each changed skip is explained against the exact merge base on matching runners; the BAML source, five build and five installed-wheel jobs pass with the new pin (HR-14, HR-15).
- [ ] EC-DEPS-5 — Part g: an online npm lock audit including dev dependencies reports zero findings in the extension directory. Both the compiled `out/extension.js` and its source map match the tracked bytes under each lock. *Note 2026-12-28:* the owner retired the extension (treesitter-chunker#1046), so its directory and its test are gone and this criterion needs no further check.
- [ ] EC-DEPS-6 — For every lock PR: the lock check exits 0 with the uv version CI installs, the diff is limited to the named packages, and no `pyproject.toml` floor changes (D-570-1 default).
- [ ] EC-DEPS-7 — Every part uses a reference and meets VB-1 to VB-4. The executive closes treesitter-chunker#570 separately with the scan summary and Black deferral only after all seven parts merge or are explicitly declined and the owner records D-570-1. Otherwise record the pending disposition.

**Scope notes**
- Decompose into seven lanes, one per plan part:
  - **SL-570a** starts the lock chain. It creates the floor test that parts b to f extend and the REST contract that part b extends.
  - **SL-570b** to **SL-570f** each own `uv.lock` and the floor test in turn. They partition by package and merge strictly one at a time, in the order b, c, d, e, f.
  - **SL-570g** owns the extension manifest, its lock, a new test and its smoke-list entry. It is independent of the lock chain.
- `uv.lock` is single-writer. A later part re-resolves on rebase with uv 0.13.9 and checks revision 5 with CI’s uv 0.12.11; if the resolver moves any package the plan does not name, the lane stops and reports.
- Parts a through e each carry a candidate full-tier dispatch. Part e also dispatches its exact merge base if no matching successful base run exists. Dispatch after the final rebase and merge on green, before the next part rebases (merge rule 3). Never run two at once.
- SL-570e merges after SL-536 on the BAML workflow.
- Investigate any red Mypy step on unchanged sources. Only an explained diagnostic migration belongs in a dedicated reseed PR under IF-0-GATES-2.

**Non-goals**
- Raising published floors. Upgrading Black. Upgrading mocha. Any change to `api/server.py`.

**Key files**
- `uv.lock`
- `tests/test_lock_advisory_floors.py`
- `tests/test_api_rest_contract.py`
- `tests/test_user_grammar_checkout_lock.py`
- `tests/test_vscode_extension_manifest.py`
- `scripts/run_ci_smoke.py`
- `.github/workflows/baml-grammar-wheels.yml`
- `ide/vscode/treesitter-chunker/package.json`
- `ide/vscode/treesitter-chunker/package-lock.json`

**Depends on**
- (none at phase start; SL-570e requires SL-536 for macOS arm64)

**Produces**
- IF-0-DEPS-1

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `no_spec_delta`
- target surfaces: issue acceptance for treesitter-chunker#570
- evidence paths: `plans/phase-plan-v5-DEPS.md`, PR logs, advisory scan summaries, full-tier run IDs and the D-570-1 issue record
- redaction posture: `metadata_only`
- human input required: D-570-1 for issue closure
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 5 — Workflow and CI policy (WFPOL)

**Objective**
Harden the write-checkout policy (treesitter-chunker#670), explain a deleted PR fork in the changes job (treesitter-chunker#657), repair and document Codecov reporting (treesitter-chunker#666), and close the workflow interpreter scan follow-ups (treesitter-chunker#610).

**Exit criteria**
- [ ] EC-WFPOL-1 — treesitter-chunker#670: the policy matches `actions/checkout` whatever its spelling, covers every step, and applies the local-action rule chosen under D-670; the base policy fails exactly the cases the plan names; each named mutation fails; only `tests/test_workflow_permissions_policy.py` changes.
- [ ] EC-WFPOL-2 — treesitter-chunker#657: a null head repository exits nonzero, explains the cause and the remedy, and publishes no routing outputs or success summary; malformed non-null metadata keeps its own diagnostic; the contributor guide carries the recovery paragraph.
- [ ] EC-WFPOL-3 — treesitter-chunker#666 wiring: the workflow diff changes only the existing upload step, to the tokenless shape in IF-0-WFPOL-1 as amended on 2026-12-06; `CI gate` stays the sole required check; the `Coverage reporting` paragraph is in `CONTRIBUTING.md` (IF-0-WFPOL-1).
- [ ] EC-WFPOL-4 — treesitter-chunker#666 live check: after the owner applies D-666, the readback shows processed uploads and a classified comparison for a PR whose base landed strictly between two nightly reports; or the missing evidence is recorded on the issue and the verification stays open. No extra full run is launched for this.
- [ ] EC-WFPOL-5 — treesitter-chunker#610: `tests/test_release_hygiene_policy.py` passes with the new text rules, parsed checks and mutations; no existing test is removed or loosened; no workflow step names python, pip or pytest before its job's setup-python step; `CONTRIBUTING.md` lists every rule and claims no more than the code does (IF-0-WFPOL-2).
- [ ] EC-WFPOL-6 — Every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into four lanes:
  - **SL-670** owns `tests/test_workflow_permissions_policy.py` and shares no file.
  - **SL-657** owns `scripts/ci_changes.py`, its tests in `tests/test_ci_scope_policy.py` and its `CONTRIBUTING.md` paragraph.
  - **SL-666** owns the upload step of `ci.yml`, the Codecov test and the step-timeout rule of `assert_topology` in `tests/test_ci_scope_policy.py`, its `CONTRIBUTING.md` paragraph, its plan and its roadmap rows. Prefer SL-657 first on the shared test file and rebase by function.
  - **SL-610** owns the scan block of the hygiene test (base lines 570 to 1195), the `build-distributions` job of `release.yml` and its `CONTRIBUTING.md` lines. It also updates the current-policy pointer and two historical lines in `plans/phase-plan-v4-PY314.md`. The default is three ordered PRs. Only the docs PR closes the issue after the first two merge. The plan also permits three commits in one PR.
- SL-610 merges last among workflow-editing PRs when they are ready (soft). In any order, the PR that merges later rebases and reruns the SL-610 suite.
- SL-666's wiring needs no token (D-666 Alternative A). Publication of main snapshots is claimed only after an accepted upload from a scheduled or manual main run.

**Non-goals**
- Extending the checkout rule to read-only jobs. OIDC upload (alternative B of D-666 is a separate plan). Promising a nightly success, a bot comment or an exact coverage delta.

**Key files**
- `tests/test_workflow_permissions_policy.py`
- `scripts/ci_changes.py`
- `tests/test_ci_scope_policy.py`
- `.github/workflows/ci.yml`
- `.github/workflows/release.yml`
- `tests/test_release_hygiene_policy.py`
- `CONTRIBUTING.md`
- `plans/phase-plan-v4-PY314.md`

**Depends on**
- (none)

**Produces**
- IF-0-WFPOL-1
- IF-0-WFPOL-2

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `CONTRIBUTING.md` (interpreter rules, CI routing recovery, coverage reporting)
- evidence paths: `plans/phase-plan-v5-WFPOL.md`, PR logs, the Codecov readback record
- redaction posture: `metadata_only` (no secret value in evidence)
- human input required: D-666 (`blocker_class=admin_approval`) for EC-WFPOL-4 only
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 6 — Lint, type and packaging gates (GATES)

**Objective**
Make CI Black check the tracked build package (treesitter-chunker#566), count mypy error instances per signature (treesitter-chunker#594), add a guarded baseline reseed (treesitter-chunker#593), and retire the stale Homebrew and conda templates if the owner approves (treesitter-chunker#679).

**Exit criteria**
- [ ] EC-GATES-1 — treesitter-chunker#566: the Black command on all four surfaces names the four tracked build modules; a formatting violation in a tracked build module fails the check; a new tracked module missed by discovery fails the policy test and names the path; the full-suite steps succeed on Windows and macOS at the final candidate SHA and neither skip artifact lists `tests/test_lint_path_policy.py` (IF-0-GATES-3, HR-16).
- [ ] EC-GATES-2 — treesitter-chunker#594: a new duplicate error fails the gate and `--update` only lowers counts. The migrated bytes equal the independent reconstruction from accepted main, with identical `chunker/`, `cli/`, lock and config; on Linux 3.14 the gate exits 0 and `--update` leaves the file byte-identical (IF-0-GATES-1).
- [ ] EC-GATES-3 — treesitter-chunker#594 merge moment: when it merged, no green, unmerged PR touched `chunker/` or `cli/`, or CI was rerun on each such PR afterwards. The Windows-view finding is filed as its own issue.
- [ ] EC-GATES-4 — treesitter-chunker#593: one command rewrites the baseline and prints every added and removed instance; it refuses when checked sources differ from the named base; `--update` stays remove-only; no workflow reseeds or updates; the PR leaves the baseline file unchanged (IF-0-GATES-2).
- [ ] EC-GATES-5 — treesitter-chunker#679: with the owner's recorded approval naming all four paths, the staged deletion list matches it exactly with zero additions and the hygiene tests pass; without it, no file is deleted and the pending decision D-679 is recorded on the issue.
- [ ] EC-GATES-6 — Every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into four lanes:
  - **SL-566** owns the Black lines of `ci.yml`, `release.yml`, `CONTRIBUTING.md` and the release checklist, and `tests/test_lint_path_policy.py`.
  - **SL-594** owns `scripts/mypy_gate.py`, its two test files and the generated baseline.
  - **SL-593** owns the same script and tests after SL-594, and the reseed procedure text.
  - **SL-679** owns the four template files, two tests in the hygiene module and the packaging docs.
- SL-594 then SL-593 is a hard order. The `CONTRIBUTING.md` reseed block and its pin land in one commit.
- SL-594 merges in a quiet window (serialization table). If the accepted SHA moves before merge, rebase and remeasure from a fresh export and empty cache, including after lock or configuration changes.
- SL-679 does not start without D-679. It removes exactly the approved files with a nonrecursive, unforced removal and never disables a hook.
- SL-566's full-tier dispatch is serialized with the DEPS dispatches.

**Non-goals**
- A release worker bound. Fixing the mypy errors the baseline records. Regenerating the templates (the alternative of D-679 replaces the plan). The Windows-view mypy difference.

**Key files**
- `.github/workflows/ci.yml`
- `.github/workflows/release.yml`
- `tests/test_lint_path_policy.py`
- `scripts/mypy_gate.py`
- `tests/test_type_gate_policy.py`
- `tests/test_mypy_gate.py`
- `docs/development/mypy-baseline.txt`
- `docs/development/RELEASE_CHECKLIST.md`
- `conda/meta.yaml` (removed by SL-679)
- `docs/packaging.md`
- `tests/test_release_hygiene_policy.py`
- `CONTRIBUTING.md`

**Depends on**
- (none)

**Produces**
- IF-0-GATES-1
- IF-0-GATES-2
- IF-0-GATES-3

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `CONTRIBUTING.md` (validation commands, type gate, reseed), `docs/development/RELEASE_CHECKLIST.md`, `docs/packaging.md`
- evidence paths: `plans/phase-plan-v5-GATES.md`, PR logs, the full-tier run ID, the owner decision reference for treesitter-chunker#679
- redaction posture: `metadata_only`
- human input required: D-679 (`blocker_class=product_decision_missing`) for SL-679 only
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 7 — Typing-only import classification (TCIMPORT)

**Objective**
Remove TC001 and TC002 from the global Ruff ignore list (treesitter-chunker#678) with every finding either moved under `TYPE_CHECKING` or kept at runtime for a stated reason, without changing what `chunker` exposes to `inspect.signature`.

**Exit criteria**
- [ ] EC-TCIMPORT-1 — Part a: the oracle test passes; the ledger holds the plan's `kept` entries and an empty `moved` list; the probe, oracle and two fixtures are present, and `scripts/run_ci_smoke.py` enrolls the oracle; `CONTRIBUTING.md` has the `### Typing-only imports` subsection (IF-0-TCIMPORT-1).
- [ ] EC-TCIMPORT-2 — Part b: the eleven files report no TC001 or TC002 finding; the probe diff shows exactly the 8 listed names removed, no `__all__` change and no new signature error; `CHANGELOG.md` names every removed attribute.
- [ ] EC-TCIMPORT-3 — Parts c and d: the listed files report no finding; a syntax-tree check shows comments and layout only; the ledger is unchanged.
- [ ] EC-TCIMPORT-4 — Part e: `pyproject.toml` contains neither `"TC001"` nor `"TC002"`; the canonical CI Ruff and Black commands pass; every suppression line carries one of the two allowed reasons; a config test stops the rules from being switched off again; treesitter-chunker#678 is closed by this PR.
- [ ] EC-TCIMPORT-5 — At every part, public signature results and previously successful affected type-hint lookups match the 8.0.0 reference, and every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into five lanes: **SL-678a** first; **SL-678b**, **SL-678c** and **SL-678d** in any order after it, on disjoint file sets (11, 23 and 31 files); **SL-678e** last (27 package files, `pyproject.toml` and the effective-config cases in `tests/test_lint_path_policy.py`).
- Until part e, the two rules stay in the global ignore list; parts b to d check their own files with an explicit `--select`.
- Parts b to e touch `chunker/`. Open them after SL-594 merges, or rerun CI on them after it does (IF-0-GATES-1). The mypy gate ignores line numbers, so comment and import edits do not disturb the baseline.
- The package edits share no path with CORRECT or EXTGATE. Coordinate the changelog and contributor-guide entries separately.
- Parts f and g supply the classification table and the exact part-a probe and oracle source. Neither is an executable lane. D-678-1 governs every keep list; under its alternatives, parts c to e are redone from that table.

**Non-goals**
- The three findings outside the CI Ruff paths. Adding `from __future__ import annotations`. Any Ruff setting such as `runtime-evaluated-decorators`.

**Key files**
- `tests/import_surface_probe.py`
- `tests/test_import_surface_oracle.py`
- `tests/fixtures/import_surface/tc678_ledger.json`
- `pyproject.toml`
- `chunker/interfaces/base.py`
- `chunker/contracts/registry_contract.py`
- `chunker/metadata/extractor.py`
- `chunker/rules/engine.py`
- `CONTRIBUTING.md`
- `CHANGELOG.md`

**Depends on**
- (none)

**Produces**
- IF-0-TCIMPORT-1

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `CONTRIBUTING.md` (`### Typing-only imports`), `CHANGELOG.md`
- evidence paths: `plans/phase-plan-v5-TCIMPORT.md`, PR logs, probe diffs
- redaction posture: `metadata_only`
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 8 — Native policy records (NATPOL)

**Objective**
Cover the integer type check on a driver's WinError (treesitter-chunker#611) and make helper-child policy records carry the verified library path and loading PID (treesitter-chunker#613), so a Windows campaign can match a skip to a Code Integrity event.

**Exit criteria**
- [ ] EC-NATPOL-1 — treesitter-chunker#611: integer 4551 triggers the expected skip inside the positive control, floating-point 4551.0 returns normally inside the negative control, and the `accept_non_int_winerror` mutation is killed by the exact float node. Only `tests/test_native_policy_contract.py` changes.
- [ ] EC-NATPOL-2 — treesitter-chunker#613 part A: the v2 reader and reporter exist; direct-load identity checks and a genuine worker denial match an independently observed path and PID; both denial-stage counterexamples produce an ordinary failure and no accepted record; the v1 positive and the float negative still pass (IF-0-NATPOL-1).
- [ ] EC-NATPOL-3 — treesitter-chunker#613 part B: every remaining producer and its reader are migrated and v1 classification is deleted in the same PR; the float node is forward-ported to a v2 record; nested outer and inner skip rows keep the identical verified path and PID; each portable mutation fails its named test.
- [ ] EC-NATPOL-4 — Windows evidence: the owner's fixture selections and the separate `report_launcher_pid` assertion are recorded (HR-7). A capability skip does not count as a mutation kill. A claimed real 3077 join has the runner-stamped evidence; a campaign without an observed event is reported as unverified.
- [ ] EC-NATPOL-5 — Every PR meets VB-1 to VB-4.

**Scope notes**
- Decompose into three lanes that run in sequence on shared files: **SL-611**, then **SL-613A** (the reader, the reporter and the isolated BAML, sentinel and registry drivers), then **SL-613B** (the remaining producers and v1 retirement).
- SL-613B edits the cleanup driver and marker waits that SL-609 reworks. Reconcile the active SL-609 work at IF-0-TESTREL-1 before landing part B.
- Product `native_probe.v1`, registration, the result vocabulary and public docs keep their contracts; only the private test record changes.

**Non-goals**
- Host remediation (treesitter-chunker#623). Any change to the product probe or its result format.

**Key files**
- `tests/native_policy.py`
- `tests/test_native_policy_contract.py`
- `tests/test_native_grammar_library_contract.py`
- `tests/test_registry_admission_contract.py`
- `tests/test_user_grammar_publication.py`
- `tests/test_installation_rollback.py`
- `tests/test_compiled_grammar_analysis_contract.py`
- `tests/test_native_probe_fixture_cleanup.py`

**Depends on**
- (none at phase start; SL-613B serializes its driver edits with SL-609)

**Produces**
- IF-0-NATPOL-1

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `no_spec_delta`
- target surfaces: issue acceptance for treesitter-chunker#611 and treesitter-chunker#613
- evidence paths: `plans/phase-plan-v5-NATPOL.md`, PR logs, the Windows run record
- redaction posture: `metadata_only`
- human input required: the owner's Windows runs for EC-NATPOL-4 (`blocker_class=admin_approval`)
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 9 — Coverage contract slices (COVER)

**Objective**
Land the two held behavior-contract slices of treesitter-chunker#69 (slice 15, a removed wheel is reported absent; slice 17, the public list and validate commands follow the command's pins), then take one representative measurement and apply the recorded closure policy.

**Exit criteria**
- [ ] EC-COVER-1 — Slice 15: the copied real wheel verifies valid, then the removed path is reported invalid with the single error `Artifact does not exist` through both build-system entry points; both named mutations fail; only the test file and the two tracker documents change.
- [ ] EC-COVER-2 — Slice 17: `list` and `validate` apply the caller's pin file to a real compiled grammar through the real entry point; each named mutation fails; the PR states which mutation an existing test already killed.
- [ ] EC-COVER-3 — Neither PR uses a closing keyword, changes production code or CI enrollment, and `grep -rnE 'fail[-_]under' pyproject.toml .github scripts` prints nothing.
- [ ] EC-COVER-4 — Measurement: on clean main containing both slices, one serial coverage run under admission is recorded with its commit, test counts, statement totals and report digest, and the dated top-12 view is published in the plan and on the issue (HR-4).
- [ ] EC-COVER-5 — Closure: decisions D-69-1 and D-69-2 are recorded by the owner; the plan status paragraph, the matrix lead and the issue body agree with the merged PRs and the measurement; treesitter-chunker#69 is closed only under the recorded policy, and otherwise stays open with its ledger current.

**Scope notes**
- Decompose into two lanes with disjoint test files: **SL-69s15** owns `tests/test_supported_wheel_verification.py`; **SL-69s17** owns `tests/test_trusted_artifacts_contract.py`. Both edit their own row and the same two lead paragraphs of the tracker documents; the second rebases.
- The measurement and closure are executive steps after both slices merge. No `--cov` is added to nightly CI for this.
- If a product defect appears, the lane stops that assertion, a separate issue is filed, and `chunker/` is not repaired in the slice PR.
- SL-69s17 imports helpers from modules that SL-609 and SL-613A or SL-613B edit; it re-points the import if a symbol moves.

**Non-goals**
- A coverage percentage gate. Slices numbered 70 or later before the new measurement. Retiring `chunker/interfaces/stubs.py`.

**Key files**
- `tests/test_supported_wheel_verification.py`
- `tests/test_trusted_artifacts_contract.py`
- `plans/detailed-coverage-contract-slices-20261001.md`
- `docs/development/traceability-matrix.md`

**Depends on**
- (none)

**Produces**
- (none)

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `canonical_spec_update`
- target surfaces: `docs/development/traceability-matrix.md`, `plans/detailed-coverage-contract-slices-20261001.md`
- evidence paths: `plans/phase-plan-v5-COVER.md`, PR mutation outputs, the measurement record
- redaction posture: `metadata_only`
- human input required: D-69-1 and D-69-2 (`blocker_class=product_decision_missing`) for EC-COVER-5 only
- missing or malformed evidence: `blocker_class=contract_bug`

---

### Phase 10 — Externally gated closures (EXTGATE)

**Objective**
Deliver the parts of treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#623 and treesitter-chunker#481 that need nothing external now, and carry each issue to closure or to a dated, recorded disposition when its upstream release, host restart or deployment evidence arrives.

**Exit criteria**
- [ ] EC-EXTGATE-1 — treesitter-chunker#357 local slice: on the current lock, local recovery preserves the ABI failure type, gives an actionable artifact-specific command on expiry and leaves unrelated errors distinguishable; the first-use guide corrections are published; the issue stays open.
- [ ] EC-EXTGATE-2 — treesitter-chunker#357 adoption: on an admitted release, v4 goal `EC-FOLLOWUP-2` passes with the release and evidence attached and the issue is closed; or the dated upstream decision is recorded and the dependency is parked with the local recovery retained.
- [ ] EC-EXTGATE-3 — treesitter-chunker#543 local slice: the held-handle test passes on language-pack 1.20 with no source published, and the pack-version mutation fails.
- [ ] EC-EXTGATE-4 — treesitter-chunker#543 adoption: on a qualified provider, two independently hashed builds produce distinct, isolated cache results and unidentified selections bypass both cache operations; or the dated reply is recorded, the bypass stays, and the per-provider residuals are listed on the issue.
- [ ] EC-EXTGATE-5 — treesitter-chunker#623: after the owner’s restart notice, private comparison and destination admission, the live candidate earns `PASS` with all ten stage receipts. Only then may the four-file host record merge, using reference-only wording and the private disclosure default. Post the six-item status after merge. Keep historical attribution, provenance, scoped trust and remedy persistence open pending evidence or explicit linked owner dispositions. Record `FAIL`, `STOP` or `UNVERIFIED` without publishing the host record.
- [ ] EC-EXTGATE-6 — treesitter-chunker#481 repo part: the scratch-root policy tests pass on main, agent guidance Markdown no longer names the system temp root, and both mutations fail their named test.
- [ ] EC-EXTGATE-7 — treesitter-chunker#481 closure: the runbook results are posted on the issue (harness installed and verified on this repository without a `TMPDIR` override, plus the dotfiles evidence chosen under D-481-2), the follow-up issue for the in-checkout `TMPDIR` hazard is resolved, seat scratch and cleanup are verified, and the issue is closed.
- [ ] EC-EXTGATE-8 — [executive] Record the 2026-12-17 owner revision and the URL and date of each upstream edit, form response and decision on the corresponding downstream issue. Keep this criterion open and adoption blocked until both records are complete. Adoption still requires IF-0-EXTGATE-1, compatibility checks, native deadline tests for SL-357 and selected-image tests for SL-543. No further supplier contact is authorized. No pin is changed to open a gate. *Note 2026-12-26:* both records were posted on 2026-12-17.

**Scope notes**
- Decompose into four lanes, each with a local slice that starts now and a gated remainder:
  - **SL-357** owns `chunker/_internal/language_pack.py`, `chunker/_internal/factory.py`, `tests/test_verified_prewarm.py` and the first-use docs.
  - **SL-543** owns `tests/test_parallel_cache_identity.py` now; at adoption it also needs the loader, the registry and the performance guide.
  - **SL-623** owns the host record, `mkdocs.yml`, one additive hunk of the hygiene test and one `CONTRIBUTING.md` sentence, all after a `PASS`.
  - **SL-481** owns `tests/test_scratch_root_policy.py`, the agent guidance Markdown and its `CONTRIBUTING.md` section, and cleanup in `scripts/test_packaging.sh`.
- The pack adapter is single-writer. SL-357 and SL-543 serialize overlapping adoption edits in the order their respective capabilities qualify.
- The local slices are ordinary PRs and follow the merge trains. The gated remainders are not on the automated critical path.
- Re-plan SL-623 if the candidate’s locked stack or the 1.20.0 hash and grammar-count oracle changes before the live attempt.
- Until the harness criteria pass, every governed brief and verification command in this repository runs pytest with `TMPDIR` outside the checkout.

**Non-goals**
- Any heuristic that replaces the upstream capability (a background native call, a retry loop, a path or hash guess, a vendored fork). Quota activation. Changing host security settings.

**Key files**
- `chunker/_internal/language_pack.py`
- `chunker/_internal/factory.py`
- `chunker/_internal/registry.py`
- `tests/test_verified_prewarm.py`
- `tests/test_parallel_cache_identity.py`
- `docs/troubleshooting.md`
- `docs/performance-guide.md`
- `docs/development/windows-validation-host.md`
- `mkdocs.yml`
- `tests/test_scratch_root_policy.py`
- `tests/test_release_hygiene_policy.py`

**Depends on**
- (none)

**Produces**
- IF-0-EXTGATE-1

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `human_source_judgment_required`
- target surfaces: `docs/development/windows-validation-host.md`, `docs/troubleshooting.md`, `docs/performance-guide.md`, the four downstream issues
- evidence paths: `plans/phase-plan-v5-EXTGATE.md`, upstream issue links, the host check logs, the runbook output
- redaction posture: `metadata_only` (no user name, address or home path)
- human input required: the owner’s host restart, private comparison, WIN-wide reservation and deployment steps (`blocker_class=admin_approval`); D-623-2 for unresolved WIN criteria, D-357-1 to D-357-3, D-543-1, D-543-2, D-481-1, D-481-2 (`blocker_class=product_decision_missing`)
- proxy evidence: needs a runner-stamped roadmap amendment before it counts as a gate verdict

---

### Phase 11 — Closure audit (CLOSEOUT)

**Objective**
Confirm that each of the 26 issues is closed with evidence or carries a dated disposition that names its gate, that the follow-ups are filed, and that main passes the roadmap's verification.

**Exit criteria**
- [ ] EC-CLOSEOUT-1 — For each of the 26 issues, a read of the issue shows its closing PR or separate executive closure record, or a dated comment naming the pending decision ID, owner step or external dependency.
- [ ] EC-CLOSEOUT-2 — Every follow-up named by a lane plan is filed as its own issue: the streaming differences outside treesitter-chunker#815, the Windows-view mypy finding, the other SIGINT-driven tests, the SL-357 unsafe-language fallback gap, the in-checkout `TMPDIR` hazard, and any defect a coverage slice found. *Note 2026-12-26:* filed as treesitter-chunker#838 (streaming), treesitter-chunker#938 (Windows view), treesitter-chunker#837 (SIGINT) and treesitter-chunker#934 (`TMPDIR`); no issue was found for the SL-357 gap.
- [ ] EC-CLOSEOUT-3 — `CHANGELOG.md` has one `## [Unreleased]` section with an entry for every merged lane whose plan requires one.
- [ ] EC-CLOSEOUT-4 — The applicable commands under **Verification** pass on main, one heavy command at a time. Record commands still awaiting a named gate against that lane’s dated disposition.
- [ ] EC-CLOSEOUT-5 — The owner-gate table is current: every pending row names who acts next and what it unblocks.

**Scope notes**
- Single lane, justified: one read-only audit by the executive with no product code.
- This phase does not wait for EXTGATE or for a lane held at an owner gate (SL-815 under D-815, SL-679 under D-679, the live check of SL-666, the Windows evidence of SL-613B, the closure of treesitter-chunker#69, D-570-1, or SL-644b and SL-643c while mirror clearance is pending). It records them as pending.
- Issue reads are small and read-only; no polling.

**Non-goals**
- Implementing anything. Closing an issue whose acceptance is unmet. Publishing a release.

**Key files**
- `specs/phase-plans-v5.md`
- `CHANGELOG.md`

**Depends on**
- CORRECT
- TESTREL
- PACKCI
- DEPS
- WFPOL
- GATES
- TCIMPORT
- NATPOL
- COVER

**Produces**
- (none)

**Spec closeout policy**
- schema: `spec_delta_closeout.v1`
- decision: `no_spec_delta`
- target surfaces: the 26 issues (not files)
- evidence paths: `plans/phase-plan-v5-CLOSEOUT.md`, the audit table
- redaction posture: `metadata_only`
- missing or malformed evidence: `blocker_class=contract_bug`

---

## Execution Notes

These notes are the plan of 2026-12-01. For what has landed since, see the status in **Context**. In CORRECT only the held merge of SL-815 is left.

- **Next phase:** CORRECT — Product correctness. **Next command:** `/claude-plan-phase CORRECT`.
- **Day one:** send the owner asks in **Owner, Executive and External Steps** (D-815, D-679, D-644-4 redistribution clearance before upload, the WIN restart, the Codecov organization setting for tokenless uploads (D-666), and the two prompts for treesitter-chunker#481). Request the D-570-1 consumer-floor record at release planning. The `[executive]` files the follow-up issue for the in-checkout `TMPDIR` hazard and applies the interim `TMPDIR` rule.
- **Planning order (priority, within the three-phase cap):**
  1. CORRECT, TESTREL, PACKCI;
  2. DEPS and WFPOL as slots free up (DEPS first: its chain is the longest);
  3. NATPOL, GATES and TCIMPORT as slots free up;
  4. COVER;
  5. EXTGATE local slices whenever a slot is free; CLOSEOUT last.
- **Concurrently plannable:** all ten implementation phases. CLOSEOUT follows the automated work or its dated dispositions. Because each lane plan already exists, a phase plan is short: it links the lanes, fixes the order from the serialization table and supplies an effective `automation.suite_command`.
- **First lanes to start:** SL-812 (with HR-1 base measurement), SL-815 (to "ready"), SL-536, SL-612, SL-609, SL-654. SL-590 can start independently. SL-643a and SL-644a follow SL-654, and SL-570a starts when DEPS is admitted.
- **Execution:** `/claude-execute-phase <alias>` after each plan is approved. At most three phases execute at once.
- **Critical path (automated):** SL-570a → SL-570b → SL-570c → SL-570d → SL-570e → SL-570f → CLOSEOUT. It has six serial lock merges, five candidate full tiers and an extra base run only if SL-570e lacks a matching one. SL-536 must land before SL-570e. Start SL-570a as soon as a slot is free. **Other chains:** SL-611 → SL-613A → SL-613B, with SL-609 reconciled at part B; SL-594 → SL-593; SL-678a → (SL-678b, SL-678c, SL-678d) → SL-678e. Pending source PRs that passed the old mypy gate are rechecked after SL-594.
- **Human and external gates:** PACKCI needs owner clearance and executive release read-back before SL-644b, then three hosted cold checks. SL-623 needs a live post-restart WIN attempt with private comparison inputs, a destination-wide reservation and headroom. Only a `PASS` permits its docs PR. Keep the issue open until each criterion has evidence or a linked owner disposition, including historical attribution, provenance, scoped trust and remedy persistence. Other gates include D-815, D-679, D-570-1, the Codecov organization setting for tokenless uploads (D-666), the Windows fixture evidence, the coverage closure decisions, the scratch-harness and dotfiles evidence, and the remaining supplier evidence and qualification gates in IF-0-EXTGATE-1.
- **Loop stop points:**
  - **CORRECT** at SL-815's merge (`product_decision_missing`, D-815);
  - **PACKCI** waits for D-644-4 before mirror publication and for executive read-back before CI adoption. SL-643c waits for SL-644b and the follow-up disposition recorded on treesitter-chunker#654.
  - **DEPS** at issue closure until every part has merged or been explicitly declined and D-570-1 is recorded;
  - **GATES** at SL-679's start (`product_decision_missing`, D-679);
  - **WFPOL** at EC-WFPOL-4 (`admin_approval`, D-666);
  - **NATPOL** at EC-NATPOL-4 (`admin_approval`, the owner's Windows runs);
  - **COVER** at EC-COVER-5 (`product_decision_missing`, D-69-1 and D-69-2);
  - **EXTGATE** at every gated remainder, including SL-623 on missing live prerequisites or any `FAIL`, `STOP` or `UNVERIFIED` verdict, and at closure for unresolved criteria (D-623-2);
  - any lane, if its issue no longer reproduces on main (VB-1) or a lock resolve moves an unnamed package.
- **Cross-phase single-writer files:** see **Serialization order per shared file**. The five with the most writers are `CONTRIBUTING.md`, `CHANGELOG.md`, `uv.lock`, `tests/test_lock_advisory_floors.py` and `scripts/run_ci_smoke.py`.
- **Lane plans without `automation.suite_command` in front matter:** SL-815, SL-812, SL-609, SL-654, SL-643a/b/c, SL-644a/b, SL-666, SL-594, SL-593, SL-679, SL-611, SL-613A/B, SL-357, SL-543, SL-623 and SL-481. Use the effective command in the plan body or supply one from Verification. SL-623’s offline check verifies the controller only.

---

## Acceptance Criteria

- [ ] Each of the 26 issues open on 2026-12-01 is closed with evidence by its lane, or is open with a dated disposition that names its decision ID, owner step or external dependency.
- [ ] Streaming and regular chunking agree for Scala, Clojure and SQL on the release line the owner chose under D-815, and both scoped call-resolution modes withhold lexical proofs in a flagged Python file.
- [ ] The Python lock audit records clean rows for the upgraded packages and identifies remaining Black findings as deferred. The online extension-lock audit includes dev dependencies and reports zero findings.
- [ ] Platform core runs every non-pack test with the pack denied and stops with one clear line when the bundle is unavailable; a cold CI cache is served from the verified mirror first.
- [ ] The type gate counts instances, the reseed exists and is documented, CI Black checks the tracked build package, and TC001 and TC002 are enforced.
- [ ] No Boundary IR golden was hand-edited, no parser pin changed, no test was loosened, and no more than one heavy run of this project ran in one place at a time.
- [ ] Every merged PR records VB-1 to VB-4 evidence.

---

## Verification

Run on main after the last automated phase merges, one heavy command at a time, on Python 3.14 with `TMPDIR` outside the checkout. Apply each lane’s checks after its hard gates have cleared, and record any held checks at CLOSEOUT:

```bash
# Repository checks (CONTRIBUTING.md; the Black line is the one IF-0-GATES-3 fixed)
uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
uv run --locked --all-extras black --check chunker/ chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras python scripts/mypy_gate.py
uv run --locked --with toml --all-extras python scripts/run_ci_smoke.py

# TC001 and TC002 are enforced, and no coverage percentage gate exists
grep -nE '"TC00[12]"' pyproject.toml || echo "TC rules not ignored"
grep -rnE 'fail[-_]under' pyproject.toml .github scripts || echo "no percentage gate"

# Policy and gate suites touched by this roadmap (narrow, serial).
# Leave out tests/test_import_surface_oracle.py until SL-678a has landed: pytest runs nothing if a named file is missing.
uv run --locked --all-extras python -m pytest -q -n 0 -p no:cacheprovider \
  tests/test_release_hygiene_policy.py tests/test_workflow_permissions_policy.py \
  tests/test_ci_scope_policy.py tests/test_lint_path_policy.py \
  tests/test_type_gate_policy.py tests/test_mypy_gate.py \
  tests/test_lock_advisory_floors.py tests/test_api_rest_contract.py \
  tests/test_import_surface_oracle.py tests/test_scratch_root_policy.py

# Correctness lanes (SL-815 only on the line that carries it)
uv run --locked --all-extras python -m pytest -q -n 0 -p no:cacheprovider \
  tests/test_streaming_languages.py tests/test_call_resolution_tier2_py.py tests/test_call_resolution_engine.py

# Platform core: two phases, then one heavy run under admission
uv run --locked --with toml --all-extras python scripts/run_platform_core.py --platform linux

# Mirror release and lock
# After D-644-4 and adoption, check the read-back record from SL-644b.
gh release view language-pack-mirror-v1.20.0 --repo Consiliency/treesitter-chunker --json assets,isDraft,tagName
latest=$(gh api repos/Consiliency/treesitter-chunker/releases/latest --jq .tag_name) &&
  test -n "$latest" && test "$latest" != language-pack-mirror-v1.20.0

# One changelog section, and the state of the 26 issues (read-only, once)
grep -c '^## \[Unreleased\]' CHANGELOG.md
for n in 69 357 481 536 543 566 570 590 593 594 609 610 611 612 613 623 643 644 654 657 666 670 678 679 812 815; do
  gh issue view "$n" --repo Consiliency/treesitter-chunker --json number,state,title --jq '[.number, .state, .title] | @tsv'
done
```

The nightly full run on main is the full-suite check; do not dispatch another for this section. Run the standing Windows preflight from CONTRIBUTING.md once on the final main.

Downstream phase plans must give focused, machine-checkable commands and an effective `automation.suite_command` per lane, taken from the lane plan. Operational evidence that cannot be machine-checked (an owner decision, a secret, a host restart, a Windows run, an upstream release, a hosted run record) must name its artifact. Proxy evidence needs a runner-stamped roadmap amendment before it counts as a gate verdict.
