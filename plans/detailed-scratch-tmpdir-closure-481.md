# Detailed plan: Close out treesitter-chunker#481 (verification scratch off the RAM-backed temp root)

## Task

**Outcome served:** standalone: the executive can close treesitter-chunker#481 on recorded evidence, and governed verification stays truthful when the new harness release lands.

Files owned: `tests/test_scratch_root_policy.py`, `scripts/test_packaging.sh`, `CONTRIBUTING.md` ("Verification scratch" only), `.ai-dev-kit/skills/orchestration/native-invoke/SKILL.md`, `.ai-dev-kit/skills/spawn/agent/SKILL.md`, `.ai-dev-kit/skills/spawn/agent/prompts/fork-summary-user-prompt.md`, `.ai-dev-kit/skills/model-discovery/SKILL.md`, `.ai-dev-kit/agents/documentation/docs-discover-llmstxt.md`, `.ai-dev-kit/agents/documentation/docs-discover-github.md`, `.ai-dev-kit/dev-tools/observability/EVENT-FORMAT.md`.

Depends on: none for step 1. Issue closure requires the installed harness (agent-harness#1220), verification of the checkout hazard and seat scratch, and the owner's chosen dotfiles evidence (default: dotfiles#34 transport acceptance and dotfiles#158 quota rollout).

Conflicts with: treesitter-chunker#593 inserts a subsection immediately above "Verification scratch". Plans for treesitter-chunker#536, treesitter-chunker#566, treesitter-chunker#590, treesitter-chunker#594, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#657, treesitter-chunker#666, treesitter-chunker#670 and treesitter-chunker#69 also edit `CONTRIBUTING.md` in other sections. Rebase by heading. treesitter-chunker#566 names `.ai-dev-kit/` for lint paths.

treesitter-chunker#572 (merge c4736655) landed the script guard. Step 1 extends the guidance and closes a packaging cleanup gap. R1–R6 govern issue closure and impose no PR gate on step 1.

## Research summary

State on 2026-12-01 at origin/main 6d169ec5. "System temp root" below means the literal `/tmp`.

**External parts (read-only `gh`).**
- agent-harness#1220: OPEN. Fix merged as agent-harness#2384 (c956525d, 2026-11-30) and released in phase-loop-runtime v0.7.49 (2026-12-01T06:32Z); `gh api repos/Consiliency/agent-harness/compare/v0.7.49...c956525d` returns `status=behind ahead_by=0`, so the tag contains it. The issue stays open until installed and runtime-verified.
- dotfiles#68: MERGED 2026-10-07 (f8f581ad), source only. dotfiles#34: OPEN, last updated 2026-10-08, waiting on real SSH, cron and service acceptance. The 3 GiB cap is opt-in (`install-maintenance --enable-tmp-quotas`) and held behind dotfiles#158 (OPEN), per dotfiles `docs/maintenance.md:1614-1641` at main d9e9d6e4. dotfiles#37 (aging) is OPEN and report-only.

**Team host, uid 1000, read-only.**
- `phase-loop --version` prints `0.7.48`; importing `phase_loop_runtime.run_scratch` from its interpreter fails with `ModuleNotFoundError`. The fix is not installed. `consiliency-tools-update.service` last exited 1 at 2026-12-01 04:12 EST; its timer next fires 2026-12-02 04:06 EST. Whether that unit is what promotes phase-loop-runtime is unverified.
- Routing is active for this session and the user manager: `TMPDIR=/mnt/workspace/users/<user>/tmp` (ext4), `tempfile.gettempdir()` agrees, `systemctl --user show-environment` carries `TMPDIR` and `PHASE_LOOP_SCRATCH_DIR`, `/etc/pam.d/sshd` and `/etc/pam.d/cron` reference the managed policy, and `/etc/security/consiliency-team-env.conf` exists. SSH and cron were not exercised.
- The cap is not active: `quotactl_fd` on the system temp root reports a hard limit of 12566422 KiB (11.98 GiB, the native default) with 1.03 GiB used; no `consiliency-tmp-quota` unit exists.
- At 15:21 EST, 7,706 top-level `pl-seat-front-*` directories belonged to uid 1000 on the system temp root. Of these, 198 had a December 1 mtime. The `pytest-of-<user>` tree was updated at 11:37 and contained test names absent from this repo. This inventory does not establish which run wrote an entry.
- In v0.7.49, `seat_egress_proxy.py:317-323,1386-1402` launches Node with `PATH`, `LANG` and optional `HOME`. `seat_egress/proxy.mjs:459-463` creates a directory for its socket using Node's `tmpdir()`. On this host, `env -i PATH="$PATH" "$(command -v node)" -p 'require("node:os").tmpdir()'` prints `/tmp`.

**Repo re-audit since treesitter-chunker#572** (811 commits, 157 scannable files changed).
- `.venv/bin/python -m pytest tests/test_scratch_root_policy.py tests/test_fork_terminal_scratch.py -p no:cacheprovider -q` gives `7 passed`. The guard runs in CI smoke (`scripts/run_ci_smoke.py:107-108`). No new literal root exists in scripts, tools or tests; `archive/` has no change since the merge.
- The audited verification launchers introduce no unconditional override of the inherited temp root. Fixtures deliberately override temp state: `tests/test_non_regular_inputs.py:560` sets a child's `TMPDIR` and `tests/test_fork_terminal_scratch.py:42` patches `tempfile.tempdir`. The three new scratch-using scripts use `tempfile.TemporaryDirectory`.
- **Gap 1, older than the merge and outside the guard.** The guard scans scripts only (`tests/test_scratch_root_policy.py:37-38`). Agent guidance Markdown under `.ai-dev-kit/` (a copy of kit 1.0.1 synced 2026-01-02; the plugin is enabled in `.claude/settings.json`) still tells agents to use the system temp root: 14 lines in 7 files, including a whole git worktree (`native-invoke/SKILL.md:128,131,142`). The issue asked for "workflow guidance" to be fixed. `.claude/` has 3 Markdown files and no hit.
- **Packaging gap.** `scripts/test_packaging.sh:37-64` allocates a disposable environment under the disk parent. With `set -e`, any failing install or test bypasses its last-line cleanup.
- **Home checkout.** `chunker/grammar_management/testing.py:60-74` uses the system temp root on POSIX when the selected parent resolves under home (treesitter-chunker#177). The session's disk root avoids this branch. A v0.7.49 run rooted in this host's main clone under `$HOME/code` takes it for default grammar self-tests.

**Hazard reproduced: `TMPDIR` inside the checkout.** v0.7.49 puts the per-run temp directory at `<repo>/.phase-loop/runs/<run_id>/tmp`, or `<repo>/.phase-loop/tmp/<run_id>` with `--no-observe` (`run_scratch.py:682-721`), and exports `TMPDIR`, `TEMP` and `TMP` to verification commands (`verification_evidence.py:3761-3784`). Without explicit config, file chunking searches from its input, batch from its first explicit path when supplied, and stdin chunking from cwd (`cli/main.py:232-261,472-539,694-703`). The tracked root `.chunkerrc:11` excludes `*test*`. Emulated in scratch, without a real 0.7.49 run:

```bash
E="$(mktemp -d)"; cp .chunkerrc "$E/"; L="$E/.phase-loop/runs/probe-481/tmp"; mkdir -p -m 700 "$L"
TMPDIR="$L" TEMP="$L" TMP="$L" .venv/bin/python -m pytest tests/test_cli.py -p no:cacheprovider -q
```

- Inherited `TMPDIR`: `85 passed`. Equally long `TMPDIR` (138 bytes) with no config above it: `85 passed`. With the copied `.chunkerrc` above it: `33 failed, 52 passed` (for example `tests/test_cli.py:492`, `assert 0 == 1`).
- Path length alone costs coverage: `tests/test_non_regular_inputs.py::test_parallel_chunking_with_tmpdir[window]` (treesitter-chunker#624) passes under the inherited `TMPDIR` and skips at 138 bytes (`:524`); `[short]` skips in both.
- Not verified: git parent discovery from temp paths. `.phase-loop/` is ignored here only by the clone's `.git/info/exclude`, not by the tracked `.gitignore`. Lint is unaffected because its commands name explicit paths (`CONTRIBUTING.md:63-65`).
- Interim remedy in the released code: a leading literal `TMPDIR=<path>` on a verification command is kept (`verification_evidence.py:3773-3783`, `:4078-4092`). The value is not shell-expanded.

## Changes

Use the inherited disk temp root in agent guidance, extend the existing guard to cover it, and clean the disposable packaging environment on exit.

### `tests/test_scratch_root_policy.py` (modify)
- module docstring — modify — include tracked Markdown guidance and Markdown templates under `.ai-dev-kit/` and `.claude/`.
- `GUIDANCE_PREFIXES = (".ai-dev-kit/", ".claude/")` and `GUIDANCE_SUFFIXES = (".md", ".md.template")` — add — scope of the new scan.
- `_tracked_files()` — add — holds the existing `git ls-files -z` call from `_tracked_sources` (`:96-110`).
- `_tracked_sources()` — modify — filter `_tracked_files()`; same result as today.
- `_tracked_guidance()` — add — sorted tracked paths that start with `GUIDANCE_PREFIXES` and end with `GUIDANCE_SUFFIXES`.
- `test_scan_covers_agent_guidance` — add — asserts `.ai-dev-kit/skills/orchestration/native-invoke/SKILL.md`, `.ai-dev-kit/agents/documentation/docs-discover-llmstxt.md`, `.ai-dev-kit/templates/AGENTS.md.template` and `.claude/commands/prime.md` are in `_tracked_guidance()`.
- `test_no_agent_guidance_names_system_temp_root` — add — `sorted(_root_references(_tracked_guidance()).elements()) == []`, no allowance list, same failure message as the script test.

Add the tests first. Before the Markdown edits the new test must fail with exactly 14 lines in 7 files (the per-file counts are in Verification).

### `.ai-dev-kit/skills/orchestration/native-invoke/SKILL.md` (modify)
- Bash block at `:126-144` — allocate `SCRATCH="$(mktemp -d)"` under the inherited disk `TMPDIR` and set `WORKSPACE="$SCRATCH/agent-workspace"`. Add the branch and worktree from the designated target worktree. Run the agent in `( cd "$WORKSPACE" && <agent-command> )`. From the caller inspect `git -C "$WORKSPACE" status --short`, the staged and unstaged diffs and the branch commits. Merge approved commits in the designated target worktree. After disposition remove the clean worktree through Git, then its empty scratch parent with `rmdir`. Retain and report the branch and path on dirty, unreviewed or failed work. Remove the empty parent if allocation of the worktree failed.

### `scripts/test_packaging.sh` (modify)
- Immediately after successful `TEMP_DIR=$(mktemp -d)`, register `trap 'rm -rf -- "$TEMP_DIR"' EXIT`. Remove the success-only `rm -rf "$TEMP_DIR"` at the end. The trap owns that single newly allocated directory. Keep the install, CLI checks, exit status and caller-owned paths intact.

### `.ai-dev-kit/skills/spawn/agent/SKILL.md` and `prompts/fork-summary-user-prompt.md` (modify)
- table rows at `SKILL.md:138-139` and the sentence at `fork-summary-user-prompt.md:13` — modify — `$TMPDIR/fork-agent-*.json` and `$TMPDIR/fork-debug-*.txt`, which is what `.ai-dev-kit/skills/spawn/agent/fork_terminal.py:23-27` writes.

### `.ai-dev-kit/skills/model-discovery/SKILL.md` (modify)
- At `:231-232` capture output in the conditional, `if ! NEW_MODELS="$(uv run python scripts/check_new_models.py --json 2>&1)"; then printf '%s\n' "$NEW_MODELS"; fi`. This preserves diagnostics and creates zero files on either branch.

### `.ai-dev-kit/agents/documentation/docs-discover-llmstxt.md` and `docs-discover-github.md` (modify)
- `docs-discover-llmstxt.md:39-40,63,109` — for each URL in step 2, allocate `CONTENT="$(mktemp)"`, fetch with `curl -fsSL "$url" -o "$CONTENT"`, and hash those bytes. Emit a JSON fragment with `jq -n --arg k "$key" --arg p "$CONTENT" --arg h "$hash" '{files:{($k):{content_path:$p,new_hash:$h}}}'` (`key` is `llms_txt` or `llms_full_txt`). The fetch block emits this fragment on stdout and removes its own file if fetch, hash or serialization fails. Carry the fragment across shell calls. In steps 4–5 read back the actual path for that key and parse the same file. In whole-file output merge those actual string values into the existing report. Use a concrete disk path in the example. On handoff the final consumer unlinks that exact file after its last read, including downstream errors. The discovery agent disposes of paths it does not hand off (unchanged, page-extraction or aborted discovery).
- `docs-discover-github.md:32` — stream `curl -fsSL "$NAV_URL"` to stdout. Step 2 parses the navigation content returned by step 1. No file or shell variable has to survive a call boundary.

### `.ai-dev-kit/dev-tools/observability/EVENT-FORMAT.md` (modify)
- example at `:83` — use a concrete absolute disk path, e.g. `"worktree_path": "/srv/agent-scratch/run.J3B9ka/worktree-auth-core"`.

The existing event fields and skill parameters retain their names. If a kit re-sync restores a literal root, the guidance test fails.

## Documentation impact
- `CONTRIBUTING.md` — modify the `### Verification scratch` subsection. Include tracked `.md` and `.md.template` guidance under both roots. Keep verification scratch outside the checkout. Explain that without explicit config, file chunking starts lookup at the input, batch at the first explicit path when present, and stdin chunking at cwd. Isolated tests can override temp state for their fixtures.
- `CHANGELOG.md` — none; treesitter-chunker#572 added no entry for this rule.

## Dependencies & order

1. Land the repo change after the local repo checks below. No deployment, upstream issue, owner decision or governed run is a prerequisite.
2. `[executive]` File the follow-up issue (Appendix C). Trigger: now.
3. `[executive]` Before the upgrade, have each governed workflow allocate one short private child with `mktemp -d -- "$TMPDIR/r.XXXXXX"` under its verified external disk parent. Insert its expanded absolute name as literal leading `TMPDIR=… TEMP=… TMP=…` assignments on verification commands. Confirm the R4 window case passes there. The workflow owns this child through evidence collection, then removes just that child on completion. Preserve and report it if needed for failure evidence.
4. `[owner]` Send Appendices A and B to the respective owners. Trigger: now. Recount seat directories on the day of sending.
5. `[owner]` Install phase-loop-runtime 0.7.49 or later on the team host. Trigger: step 3 done.
6. `[owner]` Dotfiles: real SSH, cron and service acceptance for both team users. Trigger: an attended window.
7. `[owner]` Default deployment path only: after dotfiles#158 is resolved, obtain separate maintainer deployment approval. In an attended window, check every eligible user's usage against their proposed limit, capture prior limits and both quota units' prior bytes and state, then enable the opt-in policy. Preserve stricter limits and verify R3.
8. `[executive]` Gather R1–R5 evidence as each prerequisite lands. Post the results and close treesitter-chunker#481 when step 1 is on main, the step 2 hazard is resolved, R4 passes, and the chosen dotfiles bar is met.

Closure does not wait for agent-harness#1220 or dotfiles#34 to be closed upstream; it waits for the observable results below. Criterion 3 must pass without a `TMPDIR=` override, so the interim rule in step 3 does not count toward closure.

## Verification

Check headroom first (`free -h` at least 6 GiB available, load below the core count). Narrow, serial, Python 3.14 only.

### Repo change

```bash
uv run --locked --all-extras pytest tests/test_scratch_root_policy.py tests/test_fork_terminal_scratch.py -q
uv run --locked --all-extras ruff check tests/test_scratch_root_policy.py
uv run --locked --all-extras black --check tests/test_scratch_root_policy.py
uv run --locked --all-extras python scripts/mypy_gate.py
git diff --check
```

- Red first: with the tests added and no Markdown edit, `test_no_agent_guidance_names_system_temp_root` fails on 14 lines: `docs-discover-github.md` 1, `docs-discover-llmstxt.md` 4, `EVENT-FORMAT.md` 1, `model-discovery/SKILL.md` 2, `native-invoke/SKILL.md` 3, `spawn/agent/SKILL.md` 2, `fork-summary-user-prompt.md` 1.
- Green: `9 passed` (7 today plus 2).
- Independent oracle, sharing no code with the test; it must print nothing and exit 1 (today: 14 lines, 7 files):

```bash
git grep -n -I -E '(^|[^[:alnum:]_$.~])(/tmp|/dev/shm)([^[:alnum:]_-]|$)' -- '.ai-dev-kit/*.md' '.claude/*.md' '.ai-dev-kit/*.md.template' '.claude/*.md.template'
```

- Mutation `M481-guidance`: in `native-invoke/SKILL.md`, put back the original `git worktree add /tmp/agent-workspace-<id> -b agent/<provider>-<task>` line. `test_no_agent_guidance_names_system_temp_root` must fail. Revert.
- Mutation `M481-guidance-scope`: set `GUIDANCE_PREFIXES = (".claude/",)`. `test_scan_covers_agent_guidance` must fail. Revert.
- Mutation `M481-template`: drop `".md.template"` from `GUIDANCE_SUFFIXES`. The same coverage test must fail on `AGENTS.md.template`.

Run the two offline probes below in a disposable shell. For each trial, including mutations, start with a fresh `P="$(mktemp -d)"`, export `P`, and run `mkdir -m 700 "$P/temp files"; export TMPDIR="$P/temp files"`. Remove just that trial's `"$P"` after collecting results.

```bash
# P481-packaging: copy the real allocation and its immediately registered handler.
sed -n '/^TEMP_DIR=/,/^cd /{ /^cd /!p; }' scripts/test_packaging.sh > "$P/fail.sh"
cat >> "$P/fail.sh" <<'SH'
mkdir "$TEMP_DIR/test_env"
printf '%s\n' "$TEMP_DIR" > "$P/allocated"
bash -c 'exit 23'
SH
touch "$TMPDIR/sentinel"
rc=0
bash -e "$P/fail.sh" || rc=$?
test "$rc" = 23 && test -s "$P/allocated" && test ! -e "$(cat "$P/allocated")" && test -f "$TMPDIR/sentinel"
```

`M481-packaging`: remove only the trap, repeat `P481-packaging`. The recorded leaf and its `test_env` survive, so the absence assertion must fail.

For `P481-content` run the edited step 2 Bash fence itself against a local file, then act as the final consumer in a fresh process. Require the producer to emit the keyed fragment described above.

```bash
guide=.ai-dev-kit/agents/documentation/docs-discover-llmstxt.md
awk '/^### 2\. Fetch and Hash/{s=1; next} s && /^```bash$/{b=1; next} b && /^```$/{exit} b' "$guide" > "$P/fetch.sh"
printf '# fixture\nhttps://example.org/docs/test\n' > "$P/source"
url="$(.venv/bin/python -c 'import sys; from pathlib import Path; print(Path(sys.argv[1]).as_uri())' "$P/source")"
key=llms_txt url="$url" bash -e -o pipefail "$P/fetch.sh" > "$P/result.json"
.venv/bin/python - "$P" <<'PY'
import hashlib, json, os, sys
from pathlib import Path
root = Path(sys.argv[1])
row = json.loads((root / "result.json").read_text())["files"]["llms_txt"]
path = Path(row["content_path"])
assert path.is_absolute() and path.parent == Path(os.environ["TMPDIR"])
try:
    data = path.read_bytes()
    assert data == (root / "source").read_bytes()
    assert hashlib.sha256(data).hexdigest() == row["new_hash"]
finally:
    path.unlink()
assert not path.exists()
PY
```

`M481-content`: serialize a literal `$CONTENT` in place of the actual path and repeat `P481-content`. The fresh consumer must fail its absolute-path assertion. Restore each mutation.

### Runbook (after the external parts land; run on the team host, in the executive's own worktree)

R1. Harness installed. Expect `phase-loop 0.7.49` or later and `('TMPDIR', 'TEMP', 'TMP', 'CLAUDE_CODE_TMPDIR')`. Today: `0.7.48` and `ModuleNotFoundError`.

```bash
phase-loop --version
"$(dirname "$(readlink -f "$(command -v phase-loop)")")/python" -c "import phase_loop_runtime.run_scratch as m; print(m.RUN_TMP_ENV_VARS)"
```

R2. `[owner]` Check both users' actual sessions, non-interactive SSH, one-shot cron and user service on the team host. Use the same Python probe in each transport (an absolute interpreter path for cron). Record its output and exit status. In the logged-in session also inspect the manager and mount:

```bash
printenv TMPDIR PHASE_LOOP_SCRATCH_DIR
findmnt -no TARGET,SOURCE,FSTYPE,MAJ:MIN -T "$TMPDIR"
systemctl --user show-environment | grep -E '^(TMPDIR|PHASE_LOOP_SCRATCH_DIR)='
probe='import os,pwd,stat,tempfile; from pathlib import Path; u=os.geteuid(); p=Path(tempfile.gettempdir()).resolve(); e=Path(os.environ["TMPDIR"]).resolve(); w=Path("/mnt/workspace"); expected=w/"users"/pwd.getpwuid(u).pw_name/"tmp"; print(e,p); assert e==p==expected and not p.is_relative_to(Path.home().resolve()); st=p.stat(); assert (st.st_dev,st.st_uid,stat.S_IMODE(st.st_mode))==(w.stat().st_dev,u,0o700)'
/usr/bin/python3 -c "$probe"
systemd-run --user --wait --pipe --quiet /usr/bin/python3 -c "$probe"
```

Expect the private disk root, approved workspace mount, and the site's `PHASE_LOOP_SCRATCH_DIR` under the disk root. Record SSH, cron and service evidence on dotfiles#34. Owner decision 2 defines the reduced evidence if explicitly selected.

R3. `[owner]` For the default deployment bar, save the output of the report-only `sudo /usr/bin/python3 /usr/local/lib/consiliency/maintenance-source/lib/team_scratch.py quota` before step 7 and again afterwards as `prior.json` and `after.json` in private evidence. For both quota units retain the effective unit contents, drop-ins, enablement and activity (including absence) before activation. Check every eligible uid against its captured prior limit:

```bash
/usr/bin/python3 - prior.json after.json <<'PY'
import json, sys
def limits(path):
    with open(path) as stream:
        return {r["uid"]: r["hard_limit_kib"] for r in json.load(stream)["users"]}
prior, after = map(limits, sys.argv[1:])
assert prior and after == {u: min(hard or 3145728, 3145728) for u, hard in prior.items()}
PY
systemctl is-enabled consiliency-tmp-quota.path
systemctl is-active consiliency-tmp-quota.path
```

Expect `enabled` and `active`. A prior 2 GiB limit must remain 2 GiB. Today uid 1000 has 12566422 KiB and the unit is absent. The rule and report fields are in dotfiles `lib/team_scratch.py:144-163` at d9e9d6e4.

R4. `[executive]` Use the first suitable routinely dispatched **observed** lane after step 5. Add the commands below to its verification list before dispatch. Keep interim overrides on ordinary work pending the fix. For the R4 probes remove all temp prefixes, `--basetemp` and equivalent overrides. Record the dispatch's run ID, commit, and worktree. `RUN_DIR=<repo>/.phase-loop/runs/<run_id>`. The files are `$RUN_DIR/launch.json`, `$RUN_DIR/verification.json` and `$RUN_DIR/verification.log` (v0.7.49 `runtime_paths.py:218-226`, `observability.py:98-105,208-217`, `runner.py:10680,10704-10705` and `verification_evidence.py:34`). Capture them before archival and collect the final cleanup record after closeout.

Before the lane, at that same commit and with the same locked interpreter, run the pytest commands below as a control with a clean short disk root from step 3. Save the control log outside the disposable leaf. In the lane, run the metadata probe and the identical pytest commands, serially:

```bash
uv run --locked --all-extras python -c "import json,os,stat,tempfile; from pathlib import Path; p=Path(tempfile.gettempdir()).resolve(); s=p.stat(); print('SCRATCH481',json.dumps(dict(env=[os.environ[k] for k in ('TMPDIR','TEMP','TMP')],path=str(p),uid=os.geteuid(),owner=s.st_uid,mode=stat.S_IMODE(s.st_mode),dev=s.st_dev,under_home=p.is_relative_to(Path.home().resolve()))))"
uv run --locked --all-extras pytest tests/test_scratch_root_policy.py tests/test_fork_terminal_scratch.py -q
uv run --locked --all-extras pytest tests/test_cli.py -v -rs
uv run --locked --all-extras pytest tests/test_non_regular_inputs.py -k 'test_parallel_chunking_with_tmpdir and window' -q -rs
```

The file-plus-`-k` spelling selects the single `[window]` case and passes v0.7.49's literal path preflight (`verification_evidence.py:4044-4068,4103-4126`). On this host require **one passed** for that case in both logs. Require matching successful CLI node outcomes with no lost coverage (85 passed at 6d169ec5) and green guards. Save every command's verdict. A skip, config-induced failure, missing command or interrupted run leaves R4 open.

Immediately before dispatch and after closeout, snapshot **all** top-level non-socket names on the RAM root and the executing user's children under its existing pytest root. Save outside the run leaf in a private external evidence directory `E`. Use the same shell function for both snapshots:

```bash
set -o pipefail
snapshot_481() {
  local who
  who=$(id -un) || return 1
  { find /tmp -mindepth 1 -maxdepth 1 ! -type s -printf '%P\0' || return 1
    if test -d "/tmp/pytest-of-$who"; then
      find "/tmp/pytest-of-$who" -mindepth 1 -maxdepth 1 -printf "pytest-of-$who/%f\0" || return 1
    fi
  } | LC_ALL=C sort -zu
}
snapshot_481 > "$E/before" || exit 1
# After the lane and closeout:
snapshot_481 > "$E/after" || exit 1
LC_ALL=C comm -z -13 "$E/before" "$E/after" > "$E/new"
```

Keep the complete NUL-delimited difference. For each new pytest child, record its listing, compare fixture names against the R4 tests and correlate with run logs. For **every** new entry, including `pl-seat-front-*` and unknown names, require independent producer evidence to attribute it to a concurrent job. Run-owned entries fail R4. An unresolved attribution or unreadable snapshot leaves it unverified. Seat-enabled evidence from this run or a linked same-release run must show the proxy's actual front directory belonged to its run on workspace disk and was cleaned; before/after snapshots alone cannot show transient use.

After ordinary successful closeout, check the live child's recorded paths and metadata against this same run's launch and cleanup outcome. Run on the executing host under its uid with `RUN_DIR` set from dispatch:

```bash
.venv/bin/python - "$RUN_DIR" <<'PY'
import json, os, sys
from pathlib import Path
run = Path(sys.argv[1]).resolve()
launch = json.loads((run / "launch.json").read_text())
assert Path(launch["run_root"]).resolve() == run
leaf = Path(launch["tmp_dir"])
prefix = "SCRATCH481 "
rows = [json.loads(line[len(prefix):]) for line in (run / "verification.log").read_text(errors="replace").splitlines() if line.startswith(prefix)]
row, = rows
paths = [Path(p) for p in (*row["env"], row["path"])]
assert leaf.is_absolute() and len(paths) == 4 and all(p.is_absolute() and p.resolve() == leaf for p in paths)
assert row["uid"] == row["owner"] == os.geteuid() and row["mode"] == 0o700
assert row["dev"] == Path("/mnt/workspace").stat().st_dev and row["under_home"] is False
tokens, outcomes = set(), []
with (run.parents[1] / "events.jsonl").open() as ledger:
    for line in ledger:
        event = json.loads(line)
        m = event.get("metadata") or {}
        direct = (m.get("artifacts") or {}).get("root") == str(run)
        handle = m.get("run_scratch") or {}
        if direct and handle.get("tmp_dir") == str(leaf):
            tokens.add(handle["scratch_token"])
        resolved = event.get("action") == "run_scratch_resolved" and m.get("scratch_token") in tokens
        if (direct or resolved) and m.get("run_tmp_cleanup"):
            outcomes.append(m["run_tmp_cleanup"]["retained"])
assert outcomes and outcomes[-1] is False and not os.path.lexists(leaf)
PY
```

The cleanup result is in event metadata. Direct launch events carry the artifact root. For split closeout, match the launch handle to the resolution event by scratch token (v0.7.49 `runner.py:4989-4991,5053-5090,7614-7630`). Confirm the reference volume with `findmnt -no TARGET,SOURCE,FSTYPE,MAJ:MIN -T /mnt/workspace`. For the separate failure/`--keep-run-tmp` branch link same-release evidence: the matching event's `run_tmp_cleanup.retained` is true, `retained_path` equals that run's `launch.json.tmp_dir` and the directory exists after closeout (`run_scratch.py:831-849,1050-1058`). Preserve it. If governed lanes can use the home clone, collect R4 there too or explicitly limit governed runs to the validated worktrees outside home.

R5. Confirm the step 1 repo checks passed on main.

R6. `[executive]` Post run IDs, measured metadata, verdicts, disposition of new entries, linked retention/seat evidence and the chosen dotfiles evidence on treesitter-chunker#481. Keep raw logs in private evidence. Close on verified criteria; an interrupted or ambiguous check remains open.

## Acceptance criteria
- [ ] Step 1 can land independently: on Linux the two targeted test files give `9 passed`, the Markdown/template oracle has zero hits, both offline probes pass and each named mutation fails its specified check.
- [ ] R1 reports the installed release and its four launcher temp variable names.
- [ ] R4 passes without overrides. The child uses this run's uid-owned 0700 leaf on workspace disk outside home, CLI matches the same-commit control, and `[window]` passes in both. Verify deletion of that exact leaf, separate retained-path evidence, seat scratch and a fully attributed delta including nested pytest entries. Record checkout coverage.
- [ ] Default R2: session, user manager/service, non-interactive SSH and cron route to the private disk root for both team users.
- [ ] Default R3: after separate approval and capture of prior limits and unit bytes/state, each eligible uid has `min(prior_hard_limit_kib or 3145728, 3145728)` and the path unit is enabled and active. If owner decision 2 selects the alternative, record its narrower R2 evidence, merged dotfiles#68 and the outstanding dotfiles#34 deployment work explicitly.

## Owner decisions

1. How to make verification safe for an in-checkout `TMPDIR`. Default: request a short per-run leaf on approved disk outside the checkout and home, preserving the CLI config contract. Use the per-run interim override until R4 passes unmodified. Alternative: isolate fixtures in the follow-up, change the config lookup boundary (treesitter-chunker#397), or remove the tracked `.chunkerrc`. Fixture isolation preserves the public behavior; changing lookup or removing the config changes CLI behavior in a clone. Any choice must address window coverage, home checkout scope and the remaining R4 checks.
2. Dotfiles deployment required for closure. Default: wait for both-user transport evidence and the separately approved, verified quota rollout (R2/R3, dotfiles#34 and dotfiles#158). Alternative: explicitly accept merged dotfiles#68 plus R2 for the executing user, matching the source milestone at `specs/phase-plans-v4.md:411`. Closure can follow the remaining repo/harness proofs while the second-user checks and live cap stay tracked in dotfiles#34; this choice does not authorize quota activation.

## Appendix A: prompt for the Harness owner

```text
Context: treesitter-chunker#481 waits on agent-harness#1220. The fix (agent-harness#2384, c956525d) is in
phase-loop-runtime v0.7.49. The team host still runs 0.7.48 (no phase_loop_runtime.run_scratch) as of 2026-12-01.

Please:
1. Confirm the release and installation path for agent-harness#1220 and link its runtime evidence.
2. Consider a short private run leaf on workspace disk outside the checkout and home, owned and cleaned per run.
   Without explicit config, treesitter-chunker looks for .chunkerrc from the input for file chunking, the first
   explicit path for batch, and cwd for stdin chunking. An emulated in-checkout leaf loads our tracked config.
   tests/test_cli.py goes from 85 passed to 33 failed, 52 passed. An equally long clean disk path passes all 85.
   A checkout under home also puts the v0.7.49 leaf under home; our default grammar self-test helper then
   uses the system temp root (chunker/grammar_management/testing.py:60-74).
3. The Linux test_parallel_chunking_with_tmpdir[window] skips when its target-length fixture cannot fit below
   the effective temp root. This happens before the socket probe. Please exercise a short leaf.
4. Confirm that a leading literal TMPDIR=<path> on a verification command is a supported override
   (verification_evidence.py, _run_process and _process_env_and_argv at v0.7.49), and whether executor
   sessions have an equivalent.
5. On December 1 at 15:21 EST uid 1000 owned 7,706 top-level pl-seat-front-* directories, 198 with today's
   mtime. Recount before sending. Inventory alone cannot identify the producing run. At v0.7.49 the seat proxy
   drops the temp variables before Node creates its front-socket directory. Exercise a seat-enabled launch;
   link evidence that the directory belongs to this run on disk and is cleaned, or link the outstanding fix.
The audited verification launchers introduce no unconditional temp-root override. Individual test fixtures set
child TMPDIR or patch tempfile.tempdir. Reply on agent-harness#1220.
```

## Appendix B: prompt for the Dotfiles owner

```text
Context: treesitter-chunker#481 waits on dotfiles#34 (dotfiles#68 is merged). Read-only checks on the team host,
uid 1000, 2026-12-01: session and user-manager TMPDIR point at the private disk scratch; PAM files for sshd
and cron are present; SSH and cron were not exercised. The /tmp hard limit is 12566422 KiB (native default),
1.03 GiB used; no consiliency-tmp-quota unit exists.

Please:
1. Record real non-interactive SSH and cron TMPDIR results for both team users on dotfiles#34, plus the
   outstanding second-user PMCP restart check.
2. When dotfiles#158 is resolved, seek separate maintainer deployment approval for install-maintenance
   --enable-tmp-quotas. Before activation check every eligible user's usage, capture prior limits and both
   quota units' prior bytes and state. Verify min(prior_hard_limit_kib or 3145728, 3145728) for each uid and
   confirm the path unit is enabled and active. Stricter existing limits stay in force.
3. Keep each user's TMPDIR outside $HOME. treesitter-chunker's grammar self-test helper
   (chunker/grammar_management/testing.py:60-74) moves its scratch to /tmp when the temp directory is under home.
4. phase-loop-runtime is 0.7.48 on the host; v0.7.49 carries the agent-harness#1220 fix.
   consiliency-tools-update.service last exited 1 at 2026-12-01 04:12 EST. Is that the unit that promotes it?
   Before it promotes 0.7.49, note that its per-run TMPDIR sits inside the checkout and causes false failures
   in treesitter-chunker CLI tests. Our interim verification prefix uses a unique short disk child per run.
5. The system pytest root was updated December 1 at 11:37 and contains test names absent from this repo.
   Can you identify its producer from launch evidence?
Reply on dotfiles#34.
```

## Appendix C: follow-up issue for the executive to file

Title: `CLI tests load the repository's own .chunkerrc when TMPDIR is inside the checkout`

Body: phase-loop-runtime 0.7.49 sets `TMPDIR` to `<repo>/.phase-loop/runs/<run_id>/tmp` for observed verification. Without explicit config, file chunking searches from its input, batch from its first explicit path when present, and stdin chunking from cwd. The tracked root `.chunkerrc` excludes `*test*`. Include the two-command reproducer from “Hazard reproduced” in `plans/detailed-scratch-tmpdir-closure-481.md`. It gives `33 failed, 52 passed` against `85 passed` in `tests/test_cli.py`. The `[window]` case skips if its target-length fixture cannot fit under the effective temp root. In a checkout under home, the default grammar self-test helper sends scratch to the system temp root (`chunker/grammar_management/testing.py:60-74`). Decide between a short external run leaf, hermetic tests, removing the tracked root `.chunkerrc` or a lookup boundary (treesitter-chunker#397). Assess git parent discovery from temp paths. Blocks issue closure for treesitter-chunker#481. Step 1 can land independently.
