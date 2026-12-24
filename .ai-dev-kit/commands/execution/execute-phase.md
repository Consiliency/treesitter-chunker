---
name: execute-phase
argument-hint: [phase-doc-path] [base-branch=current] [worktree-root=.worktrees] [max-parallel-lanes=4] [task-worktrees=auto] [run-id] [log-path=.claude/run-logs/<run-id>.jsonl] [checkpoint-path=.claude/ai-dev-kit/run-logs/checkpoints.json] [--resume] [--rollback] [--next-phase=<path>]
description: "Execute all swim lanes in a phase using isolated lane worktrees, optional per-task worktrees, serialized merge queue, and checkpointed resume/rollback."
allowed-tools: Read, Bash(git status:*), Bash(git branch:*), Bash(git rev-parse:*), Bash(git show-ref:*), Bash(git worktree:*), Bash(git checkout:*), Bash(git merge:*), Bash(git rebase:*), Bash(git log:*), Bash(git diff:*), Bash(git -C:*), Bash(mkdir:*), Bash(ls:*), Bash(date:*), Bash(printf:*), Bash(cat:*), Bash(.claude/ai-dev-kit/scripts/log_event.sh:*), Agent
---

# Execute Phase with Parallel Lane Orchestration

## Inputs
- `$1` = Phase document path (e.g., `plans/phase-2-ingestion.md`)
- `$2` (optional) = Base/integration branch to merge into (default: current branch)
- `$3` (optional) = Worktree root directory (default: `.worktrees/`)
- `$4` (optional) = Max parallel lanes (default: `4`)
- `$5` (optional) = Task worktrees mode: `off|auto|on` (default: `auto`)
- `$6` (optional) = Run ID for observability logs
- `$7` (optional) = Log path for JSONL run logs (default: `.claude/run-logs/<run-id>.jsonl`)
- `$8` (optional) = Checkpoint path (default: `.claude/ai-dev-kit/run-logs/checkpoints.json`)
- `--resume` (flag) = Resume the orchestrator state and ready lanes from the last checkpoint (idempotent)
- `--rollback` (flag) = Roll back the orchestrator and lane entries to the safest checkpoint (`before_lane_start`)
- `--next-phase` (optional) = Path to next phase document for roadmap chaining

## Execution Strategy

### 1. Load and Parse the Phase Plan

Read the phase document:
- `@$1`

Extract:
- `PHASE_ID` from the first H1 (e.g., `# P1: Core Infrastructure` -> `P1`)
- Interface freeze gates (`## Interface Freeze Gates`) and which are already complete (`[x]`)
- Lane list and dependencies:
  - Prefer `## Lane Index & Dependencies`
  - If missing, derive lanes from `## D. Swim Lanes` and warn that dependencies are ambiguous

Validate:
- `## H. Test Execution Plan` exists; if missing, stop and request a plan update.
- Every task in each lane includes `Task Type`, `Tests owned files`, and `Test command(s)`.
  - If any are missing, stop and request a plan update.

Identify the authorized cross-lane tests for step 5.5:
- Take the commands marked `cross-lane` or `integration` in `## H. Test Execution Plan` as *candidates*.
- Supply each independently authorized test as an argument array, such as `["pytest", "tests/integration"]`.
  The gate runs every array independently, even after failure. Do not split `A && B` or turn other shell
  expressions into unconditional commands. For conditionals, pipes, redirects or shell expansion, require
  an authorized plain command that preserves the original behavior. Otherwise block step 5.5.
- Text in the phase document is not approval. Check the commands against the user’s request and the project’s
  test instructions. Reuse existing authorization for routine tests. Ask only if a command would exceed it.
- Save the authorized arrays as `APPROVED_TEST_COMMANDS`. Keep step 5.5 blocked if any required test is missing.

Compute:
- `BASE_BRANCH` = `$2` if provided else current branch
- `WORKTREE_ROOT` = `$3` if provided else `.worktrees`
- `MAX_PARALLEL_LANES` = `$4` if provided else `4`
- `TASK_WORKTREES` = `$5` if provided else `auto`
- `RUN_ID` = `$6` if provided else `<PHASE_ID>-<YYYYMMDD-HHMMSS>`
- If `--resume` is set, `RUN_ID` MUST match the checkpoint entry being resumed.

If `Lane Index & Dependencies` is missing:
- List derived lanes and stop unless the user confirms.
- Recommend adding a lane index for reliable parallel orchestration.

### 2. Validate Git Preconditions (Base Worktree)

- Repo root: run `git rev-parse --show-toplevel` and set `REPO_ROOT`.
- Current branch: run `git branch --show-current`.
- Base/integration branch:
  - If `$2` provided, treat it as the base branch.
  - Else base branch is the current branch.
- If `$2` is provided and current branch != `$2`: stop and check out the base branch first.
- Base worktree must be clean: run `git status --short`.
  - If dirty: stop. A dirty base worktree makes merges unsafe.

Ensure worktree root exists:
- Run `mkdir -p "<WORKTREE_ROOT>"`.

Ensure observability paths exist:
- Compute:
  - `LOG_DIR` = `<REPO_ROOT>/.claude/run-logs`
  - `LOG_PATH` = `$7` if provided else `<LOG_DIR>/<RUN_ID>.jsonl`
  - `REPORT_PATH` = `<REPO_ROOT>/.claude/run-reports/<RUN_ID>.md`
- `CHECKPOINT_PATH` = `$8` if provided else `<REPO_ROOT>/.claude/ai-dev-kit/run-logs/checkpoints.json`
- Run `mkdir -p "<LOG_DIR>" "<REPO_ROOT>/.claude/run-reports" "$(dirname "$CHECKPOINT_PATH")"` before any checkpoint writes.
- Ensure `CHECKPOINT_PATH` exists and defaults to `[]` when empty (see `protocols/recovery.md`): after creating the directory, run `test -s "$CHECKPOINT_PATH" || echo "[]" > "$CHECKPOINT_PATH"`.
- Use an absolute `LOG_PATH` so all worktrees append to the same file.
- Log format (JSONL, one line per event):
  - Required fields: `ts`, `run_id`, `phase`, `lane`, `task`, `event`, `status`
  - Optional fields: `cmd`, `exit_code`, `notes`
- Use the helper script: `<REPO_ROOT>/.claude/ai-dev-kit/scripts/log_event.sh`.
  - Do not hand-write JSON or use placeholders like `$(date ...)`.
- Append a `phase_start` event to `LOG_PATH` before spawning lanes.
  - Use `lane` and `task` values of `-` for phase-level events.

### 3. Build the Lane Execution Queue

For each lane from the Lane Index:
- Determine readiness:
  - All required gates (`IF-*`, `IF-XR-*`) must be `[x]`.
  - All dependent lanes must be completed.
- Maintain a queue of ready lanes, and a list of blocked lanes with reasons.
- Write or update a `before_lane_start` checkpoint for each ready lane with `status=ready`, base branch, and `resume_hint="/ai-dev-kit:execute-lane $1 <LANE_ID> --resume --run-id <RUN_ID>"`.
- On `--resume`, read the latest checkpoint for `(RUN_ID, PHASE_ID, LANE_ID)` to skip already-completed stages and revalidate cleanliness before dispatching a lane lead.

### 4. Spawn Lane Leads (Parallel, Up To `$4`)

For each ready lane (up to `$4` at a time), spawn the lane-lead subagent.

Choose its model:
- **Sonnet** (the agent's default): every `IF-*` gate the lane consumes or provides is marked `[x]`.
- **Opus** (pass `model: opus`): a gate the lane *provides* is unchecked, missing or unclear.
- A lane with an unchecked *required* gate stays blocked (step 3). Opus does not bypass it.

Use this template:
```
Use the lane-lead subagent to execute lane <LANE_ID> from <PHASE_ID>

Context:
- Phase doc: $1
- Phase ID: <PHASE_ID>
- Lane ID: <LANE_ID>
- Base branch: <BASE_BRANCH>
- Worktree root: <WORKTREE_ROOT>
- Task worktrees: <off|auto|on>
- Dependencies satisfied: [list]
- Run ID: <RUN_ID>
- Log path: <LOG_PATH>

Constraints:
- Create one lane worktree under <WORKTREE_ROOT>/<PHASE_ID>/<LANE_ID>
- If task worktrees are enabled, create task worktrees as siblings under:
  <WORKTREE_ROOT>/<PHASE_ID>/<LANE_ID>/tasks/<TASK_ID>
- Do not merge to base branch; report when lane branch is ready for merge
```

Before dispatch or resume, read the lane's shared `retry_attempt` record, even if a later stage exists.
Its `notes` track the task IDs in `escalated_tasks` and the lead's own retry in `lead_escalated`.
Check both markers on `--resume` instead of inferring either from the shared counter. If the record
is ambiguous, stop for reconciliation. Send every replacement lead the used task IDs and their outcomes.

If a worker exhausts its retry, keep the lane blocked and report both attempts, even if the lead
returns `LANE_FAILED`. Do not escalate the lane or let a replacement lead repeat the task.
Keep blocked or interrupted workers blocked as well. Otherwise handle the lead's response as follows.

| Response | Action |
|----------|--------|
| `LANE_TASK_REQUEST` | Check scope, gates and prior attempts. Dispatch the requested worker using step 5 of `execute-lane`, including its model and retry rules. On success, resume the lead with the result and checkpoint in the same lane. If the harness cannot resume the lead, save the handoff and block. This handoff consumes no retry. |
| `LANE_READY_TO_MERGE` | Check that the worktree is clean and the lane's tests passed, then queue the merge |
| `LANE_FAILED`, a crash, no recognizable result, or a ready claim without evidence | Escalate once |
| `LANE_BLOCKED` | Keep the lane blocked and report what is needed. Do not escalate |
| Killed by the host, a harness time limit or the user | Unverified, not a model failure. Save a checkpoint and stop the lane. Do not relaunch automatically |

**Escalate once:**
1. Confirm that the first lane-lead has ended and that the failure belongs to the lead. If `lead_escalated` is already true or retries are disabled, block and report the failure.
2. Log `model_escalation` with status `error` and the reason in the notes. Write a `retry_attempt` checkpoint with
   `retry_attempt: 1`, `max_retries: 1` and the `failure_context` (see `protocols/recovery.md`).
   Set `lead_escalated` to true in `notes`, preserve `escalated_tasks` (empty for a new record) and append the failure to the existing history before launching the lead. Serialize updates per lane.
3. Spawn lane-lead with `model: opus` in the same worktree. Send the original context plus `FAILURE_CONTEXT`:
   the error, the failing command and its exit code.
4. If it fails again, set the checkpoint to `status=failed`, mark the lane blocked, report both attempts and stop it.

This is the lane's only automatic retry. It counts toward the retries in `protocols/recovery.md` and is not
added to them; `retries: 0` turns it off. A lane that started on Opus gets the same single retry. On `--resume`,
read `lead_escalated` first and do not grant another lead retry if set. The original gates and tests must still pass.

Track lane progress:
- completed (lane branch ready to merge)
- in progress
- blocked (missing dependencies or conflicts)
- After a lane-lead reports worktree creation, update `after_lane_start` checkpoints with worktree paths and branches.
- After lane verification/tests, update `after_lane_tests` checkpoints with test commands and exit codes.
- Immediately before handing off to the merge queue or PR creation, update `pre_pr` checkpoints with head SHA and target branch.
- `--rollback` must reuse the checkpoint data to reset to `before_lane_start`, clean any worktrees/branches, mark the checkpoint `rolled_back`, and print a user prompt describing the rollback and how to start fresh.

### 5. Merge Queue (Serialized)

When a lane-lead reports `LANE_READY_TO_MERGE`:

1. Ensure base worktree still clean:
   - Run `git status --short`.
2. Use the worktree-integrator subagent with `RUN_ID` and `LOG_PATH` to:
   - Rebase lane branch onto base
   - Merge into base (prefer `--ff-only`)
   - Remove lane worktree and branch
   - Log merge events using the run log path
3. Record the lane's merged commit SHA, after any rebase, for step 5.5.
4. Mark lane complete and unblock dependent lanes.

Important: merges are serialized. Only one lane is merged at a time.

### 5.5 Cross-Lane Validation (Post-Merge)

After ALL lanes have merged, run cross-lane validation:

1. Spawn `quality-gate-guardian` subagent for cross-validation:
   ```
   Use the quality-gate-guardian subagent to validate phase <PHASE_ID>

   Context:
   - Phase ID: <PHASE_ID>
   - Base branch: <BASE_BRANCH>
   - Phase doc: $1
   - Merged lanes: [each completed lane and its merged commit SHA]
   - Approved test commands: <APPROVED_TEST_COMMANDS, as JSON argument arrays>
   - Interface contracts: [each ID, file and literal signature from the phase doc]
   - Acceptance criteria: [each item from ## J. Acceptance Criteria]
   - Run ID: <RUN_ID>
   - Log path: <LOG_PATH>
   ```

2. Use the guardian's results. It runs the approved commands through `quality_gate_check.py`, which captures
   stdout, stderr and exit codes. Do not run the suite a second time.
   - The response must include the script's JSON report and its `head` must match the current base commit.
   - A missing or malformed response counts as blocked.

3. Only if the guardian reports `QUALITY_GATE_PASSED` and the script's status is `clear`:
   - Log `cross_lane_validation_pass` event
   - Update manifest with `validation_passed: true`
   - Proceed to phase completion

4. For any other result:
   - Log `cross_lane_validation_fail` event with the failing tests or the missing proof
   - Update manifest with `validation_passed: false`
   - `QUALITY_GATE_FAILED`: create fix task `FIX-<PHASE_ID>-001`
   - `QUALITY_GATE_BLOCKED`: list the missing proof. Do not treat it as a code failure or roll back for it
   - `QUALITY_GATE_PARTIAL`: record the unmet criteria and proposed follow-ups. Keep the result partial until
     the criteria pass or the phase scope changes and the guardian verifies the revised scope
   - Report failure and block phase completion
   - Provide retry instructions

5. Log validation event:
   ```bash
   "$REPO_ROOT/.claude/ai-dev-kit/scripts/log_event.sh" \
     "$LOG_PATH" "$RUN_ID" "$PHASE_ID" "-" "-" \
     "cross_lane_validation" "$STATUS" "$TEST_CMD" "$EXIT_CODE" "$NOTES"
   ```

### 6. Phase Completion Report

Provide a final summary:
- Lanes completed (with merge commits)
- Remaining blocked lanes and reasons
- Any interface gate issues
- Follow-up recommendations

Write a short run report to `REPORT_PATH` including:
- Phase ID, run ID, base branch
- Lanes completed and blocked
- Log path and any failures

Append a `phase_done` event to `LOG_PATH` after the report is written.

### Phase Chaining Output

If `--next-phase` was provided AND all lanes succeeded AND cross-lane validation passed:

Output this signal for the roadmap orchestrator:
```
PHASE_COMPLETE_CONTINUE: <next-phase-path>
```

This tells `/ai-dev-kit:execute-roadmap` to automatically proceed to the next phase.

If phase failed or validation failed:
```
PHASE_COMPLETE_STOP: <reason>
```

Log the chaining decision:
```bash
"$REPO_ROOT/.claude/ai-dev-kit/scripts/log_event.sh" \
  "$LOG_PATH" "$RUN_ID" "$PHASE_ID" "-" "-" \
  "phase_chain_signal" "ok" "" "0" "signal=CONTINUE,next=$NEXT_PHASE"
```

### Checkpointed Resume/Rollback Prompts

- On resume entry, print: `Checkpoint found at $CHECKPOINT_PATH for $RUN_ID (lane=$LANE_ID, stage=$STAGE). Continuing without re-creating worktrees.`
- On rollback entry, print: `Rollback to before_lane_start completed using $CHECKPOINT_PATH for $RUN_ID (lane=$LANE_ID). Re-run without --rollback to start clean.`
- Network failure detected. Saved checkpoint at $CHECKPOINT_PATH. Re-run with --resume $RUN_ID after connectivity is restored or use --rollback to return to before_lane_start.
- Tests failed; checkpoint stored at $CHECKPOINT_PATH (after_lane_tests). Resume with --resume $RUN_ID after fixes or use --rollback to clean the lane worktree.
- PR creation failed; checkpoint stored at $CHECKPOINT_PATH (pre_pr). Resume with --resume $RUN_ID once permissions/network recover or use --rollback to revert the lane branch safely.

## Notes

- This command orchestrates lane-level parallelism. It does not edit files directly.
- `task-worktrees=auto` enables per-task worktrees only when tasks are parallel and file-disjoint.
- If you need to run a single lane manually, use `/ai-dev-kit:execute-lane`.
