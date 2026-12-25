---
name: recovery-protocol
version: "1.0"
description: "Checkpoint and recovery contract for execute-lane and execute-phase runs."
applies-to:
  - commands/execution/execute-lane
  - commands/execution/execute-phase
---

# Recovery Contract

All execution commands MUST persist checkpoints to allow safe resumption and rollback. Checkpoints are stored in:

- Path: `.claude/ai-dev-kit/run-logs/checkpoints.json`
- Format: JSON array. Create the file with `[]` if it does not exist.
- Update strategy: replace the record matching `(run_id, phase, lane, stage)` to keep runs idempotent.

## Required Checkpoints

- **before_lane_start**: After preconditions pass, before creating or modifying any worktrees.
- **after_lane_start**: Immediately after lane worktree (and task worktrees if enabled) are created and branches checked out.
- **after_lane_tests**: After lane test suites execute, capturing the test command and exit code.
- **pre_pr**: Just before PR or merge actions, recording commit SHAs and target branch.

## Checkpoint Schema

- `run_id`: Stable identifier used across resume/rollback.
- `phase`: Phase identifier (e.g., `P1`).
- `lane`: Lane identifier (e.g., `SL-1`, or `-` for phase-level).
- `stage`: One of `before_lane_start|after_lane_start|after_lane_tests|pre_pr|retry_attempt`.
- `status`: `ready|in_progress|failed|blocked|complete|rolled_back|retrying`.
- `base_branch`: Integration branch for the run.
- `worktree_path`: Absolute path for the lane worktree.
- `log_path`: Absolute path to the JSONL run log.
- `timestamp`: ISO-8601 UTC timestamp of the checkpoint write.
- `notes`: Context for the stage. For `retry_attempt`, store the marker object below.
- `resume_hint`: Shell-friendly command showing how to resume with `--resume`.
- `rollback_hint`: Shell-friendly command showing how to rollback with `--rollback`.
- `retry_attempt`: (optional) Current retry attempt number (1-based).
- `max_retries`: (optional) Maximum retries for the individual task or lead.
- `failure_context`: (optional) Array of error messages from previous attempts.

## Resume and Rollback Expectations

- `--resume` MUST rehydrate state from the latest checkpoint for the `(run_id, phase, lane)` tuple and skip completed steps (idempotent re-entry).
- `--rollback` MUST reset the worktree/branch to the safest prior checkpoint stage, mark the checkpoint `rolled_back`, and surface the `rollback_hint`.
- On resume or rollback, commands MUST print a user prompt that includes:
  - current stage
  - checkpoint path
  - next actions for resume
  - how to rollback to `before_lane_start`

## Automatic Retry Behavior

The callers in `execute-lane` and `execute-phase` own all retries. Allow at most one retry per task ID
and one separate retry for the lane lead. `retries: 0` disables both. Do not increment a lane-wide counter
or start another retry from this protocol. A failed worker cannot consume the lead's retry.

1. Before dispatch or resume, read the lane's `retry_attempt` record even if another stage is newer.
   Check `notes.escalated_tasks` for a worker or `notes.lead_escalated` for the lead. Block on ambiguous
   state or missing evidence for a prior attempt. A missing record is fresh only for a lane with no retries.
2. Serialize the entire read, check and replacement of the shared checkpoint file. For an eligible
   escalation, set the relevant marker **before** launch, keeping every other marker and record.
   Set `status=retrying` and both retry fields to 1. Append the task ID or lead, error and last five
   log entries to `failure_context` and pass that context to the replacement.
3. Record each outcome with its identity and evidence. Preserve the markers even on success.
   Mark the retry stage complete when all retries succeeded, keep it retrying while others are active,
   and retain a failed or blocked outcome even if another task succeeds. On interruption, reconcile the
   recorded attempt before continuing. Never relaunch it on resume.

### Retry Checkpoint Example

```json
{
  "run_id": "P1-SL-AUTH-20251227",
  "phase": "P1",
  "lane": "SL-AUTH",
  "stage": "retry_attempt",
  "status": "retrying",
  "retry_attempt": 1,
  "max_retries": 1,
  "notes": {"escalated_tasks": ["T1", "T2"], "lead_escalated": false},
  "failure_context": [
    "T1 failed, then passed on retry at the recorded commit",
    "T2 failed AuthService.register, retry in progress"
  ],
  "timestamp": "2025-12-27T10:30:00Z"
}
```

## Failure Scenarios

- **Network failure**: Persist checkpoint with `status=failed`, include last attempted command, and prompt to rerun with `--resume` after connectivity returns or `--rollback` to revert to `before_lane_start`.
- **Test failure**: Record the command and exit code at `after_lane_tests`. Follow the caller's response rules. Only the owning task can use its remaining escalation. A kill, timeout imposed by the harness, or unresolved blocker stops the lane.
- **PR creation failure**: Persist checkpoint at `pre_pr` with merge target and head SHA, prompt to resume once permissions/network issues are resolved, or rollback the lane branch safely.
- **Retry exhausted**: Persist checkpoint with `status=failed`, `retry_attempt=max_retries`, and full `failure_context` array. Prompt for manual intervention.
