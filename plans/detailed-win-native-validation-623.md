# Detailed plan: post-restart Windows validation for treesitter-chunker#623

Files owned: `docs/development/windows-validation-host.md` (new), `mkdocs.yml`, `tests/test_release_hygiene_policy.py`, `CONTRIBUTING.md`.
Depends on: the owner’s restart notice, the private comparison sample, a destination-wide reservation and sufficient WIN headroom.
Conflicts with: treesitter-chunker#536, treesitter-chunker#610 and treesitter-chunker#679 share the policy test. treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#593, treesitter-chunker#594, treesitter-chunker#610, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#657, treesitter-chunker#666 and treesitter-chunker#678 share the contributor guide.

## Task

**Outcome served:** A maintainer can validate the exact Windows candidate after a restart, publish a reproducible host record, and distinguish the verified criteria from the owner’s outstanding decisions.

The four public repository edits follow a successful attempt. All actions on WIN, including recovery, are `[owner]` or `[executive]` steps. The appendices below are operator inputs. Extract them privately. No controller, fixture, private input or log is added to the product or workflow.

## Research summary

- Compared the issue, both reviews and the retained campaigns with `origin/main` at `3d66d91c`. Changes since the review base `6d169ec5` are plans only. Product containment and the `policy_blocked` guidance already exist (`docs/troubleshooting.md:109`). The 30-second default is documented at `docs/development/native-validation-contract.md:1110`. Lines 1124–1135, added by `a99647ed` on 2026-11-01, describe delayed successful loads and establish no September rule identity.
- The last documented complete four-DLL and cold-cache campaign ran on 2026-11-30 at `2f8112ee`. Eight installed copies matched, 371 grammars were prefetched, 384 smoke/pin tests passed, preflight reported 269 passed and 21 skipped, and the wheel checks passed. The retained driver ran direct fresh-cache loads only when an installed copy was missing. The later standing preflight at `4b28ce88` was accepted in R5-RELEASE-3. There is no qualifying new boot sample in this evidence.
- R5-WIN-1 accepts WIN as a test machine. R5-WIN-2 requires the owner’s restart notice. Neither disposes of the historical enforcement, provenance or scoped-trust criteria. The November report asks for a maintainer disposition. A later successful load cannot identify the rule that denied the September load.
- `uv.lock:1553` resolves 1.20.0. `docs/packaging.md:89` distinguishes downloaded manifest hashes from independent release metadata. `docs/packaging.md:116` describes verified prewarm and `chunker/prewarm.py` pins the canonical release metadata. `tests/test_language_smoke.py:95` excludes unsafe grammars from the positive parametrization. The committed language report contains 371 names, 370 loads and one expected load failure.
- Local reproduction on the locked interpreter: `.venv/bin/python -c 'from typing import get_args; from tree_sitter_language_pack import SupportedLanguage; from importlib.metadata import version; print(version("tree-sitter-language-pack"), version("tree-sitter"), len(get_args(SupportedLanguage)))'` prints `1.20.0 0.26.0 371`. The candidate release workflow contains two tracked Python installed-wheel probes (`.github/workflows/release.yml:233` and `:256`). The original wrapper accepted missing installed DLLs, ignored event/cleanup exits and regenerated recovery verdicts from text. The September denial and Windows PowerShell execution remain unverified.
- Linux replay of the prior controller’s four disputed inputs yielded UNVERIFIED/2 for a finished skipped smoke run, a zero-pass smoke run and a receipted no-restart gate. Finalizing the empty attempt raised `FileNotFoundError`. The extraction command below now passes 238 offline checks, including parent-confirmed SIGKILL at 14 named boundaries. The wrong expectation exits 1 on `pass` alone. A scratch export of the reviewed main with the four proposed edits passed all 118 release-hygiene tests, Ruff and Black. Each of M1–M5 failed its named policy test.

## Changes

### `docs/development/windows-validation-host.md` (create)

Copy the filled page appendix after a qualifying pass. The host roles, cold-cache procedure, recovery and dated acceptance record belong together. `not_in_nav` still publishes this page.

### `mkdocs.yml` (modify)

Insert `  /development/windows-validation-host.md` immediately after `  /development/safeload-verification.md` in `not_in_nav`.

### `tests/test_release_hygiene_policy.py` (modify)

Insert `    "development/windows-validation-host.md",` into `INTERNAL_DOCS`. Insert the complete `tests-insert.py` appendix before `def test_public_boundary_docs_are_linked_from_docs_index` with two blank lines between definitions. The incident table is the independent hash oracle. Each named script must exist. The current nav test requires exact set equality (`tests/test_release_hygiene_policy.py:141`), and the existing notice test requires both notice strings within the first six lines (`:156–162`).

### `CONTRIBUTING.md` (modify)

Immediately after the standing preflight command at `CONTRIBUTING.md:211`, add one paragraph:

> WIN is the standing Windows validation host. Its role, the cold-cache language-pack gate and the recovery steps are in the [Windows validation host record](docs/development/windows-validation-host.md).

## Documentation impact

The new maintainer page, its registration and the contributor pointer are the documentation changes. The product API, release workflow, changelog, language oracle, parser pins and Boundary IR goldens need no edits.

## Dependencies & order

1. Extract the six appendices and run the local offline verification below. The plan supplies the page, status comment, policy-test insertion, complete controller and stage bodies, synthetic driver and privacy check. It reads no earlier scripts or logs as executable input.
2. `[owner]` Restart WIN and notify the executive when it is available. `[executive]` After that notice, obtain the previous campaign’s end time and the expected policy sample privately. Read them at run time. The comparison must use the recorded campaign endpoint.
3. `[executive]` Obtain and record the destination coordinator’s exclusive, cross-account reservation for `github.com/consiliency/treesitter-chunker`. Verify it covers the host, owner, candidate command and process tree. The evidence reviewed names no established WIN-wide mechanism. **Defer if a reliable grant is unavailable.** A local lock, process scan or self-assigned reference cannot issue a grant. Keep the live reservation until the coordinator confirms all descendants exited on WIN, even if SSH or the local controller dies. Record the job handle, admission, private logs, interruptions and release privately.
4. `[executive]` Under that reservation, recheck headroom and execute the attempt below with the compatible OpenSSH/Windows PowerShell, Git and uv available. The gate checks physical and commit headroom, CPU, scratch disk, contention, restart and telemetry. Use the tracked background launcher with a private transcript and a budget longer than the controller’s 30-minute limit. Keep the returned job handle. The controller targets a fresh, private, hash-bound clone of main. No reboot or host policy change is part of the controller.
5. Only after `PASS`, apply the four listed repo changes on current main. Fill the page and comment from the same attempt and verify the complete publication set. `[executive]` Open the PR with `Refs Consiliency/treesitter-chunker#623`. After merge, post the reviewed status comment, adjust each status for any separately verified private evidence, and confirm the issue remains open for every unmet criterion.
6. `[owner]` Decide each remaining exception in writing. `[executive]` Close only after *each* item has evidence or an explicit, linked owner disposition, including the remedy-dependent part of criterion 5. If all criteria are resolved after the documentation PR, close the issue separately and cite the dispositions in that record.

## Verification

### Local extraction and offline proof

Use the locked Python 3.14 interpreter and a new private directory under inherited disk `TMPDIR`. Shell blocks use Bash. Keep the extraction directory for the session, then remove your disposable extraction. Keep real attempt evidence in the separate private evidence store.

```bash
set -eu
umask 077
: "${TMPDIR:?inherited disk TMPDIR required}"
PLAN=plans/detailed-win-native-validation-623.md
PY="$PWD/.venv/bin/python"
BUNDLE=$(mktemp -d)
"$PY" -B - "$PLAN" "$BUNDLE" <<'PY'
import re, sys
from pathlib import Path
plan, destination = map(Path, sys.argv[1:])
want = {"controller.py", "offline.py", "privacy.py", "windows-validation-host.md", "tests-insert.py", "status-comment.md"}
pattern = r"^### Appendix file `([a-z0-9.-]+)`\n\n````\w+\n(.*?)^````$"
blocks = re.findall(pattern, plan.read_text(encoding="utf-8"), re.M | re.S)
if any(destination.iterdir()) or {n for n, _ in blocks} != want or len(blocks) != len(want):
    raise SystemExit("incorrect appendix set or destination")
for name, body in blocks:
    with (destination / name).open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(body)
PY
"$PY" -B "$BUNDLE/offline.py" >"$BUNDLE/offline.log"
cat "$BUNDLE/offline.log"
test "$(grep -c '^ok   ' "$BUNDLE/offline.log")" -eq 238
if "$PY" -B "$BUNDLE/offline.py" --expect pass=FAIL >"$BUNDLE/negative.log"; then exit 1; else test "$?" -eq 1; fi
grep -q '^BAD  pass:' "$BUNDLE/negative.log"
test "$(grep -c '^BAD  ' "$BUNDLE/negative.log")" -eq 1
```

The offline driver substitutes a local recording transport. `SCENARIOS` specifies stage order and expected verdict, with a separate literal exit-code oracle. Each normally returned row also replays the same saved inputs at the final rename boundary, including timeouts and disconnects. `KILLS` binds each interruption row to a specific write boundary. A parent kills and reaps the child there, then checks both provisional supplement refusals, lock identity and exclusion, repeatable local finalization and immutable original evidence. Separate input tables exercise the actual DLL bodies with a recording loader, the public gate with a fake uv, and all combinations of failure, stop and gap in both orders. The wrong-verdict control must identify `pass` alone.

### Reserved host run — `[executive]` only

Set `WIN_ALIAS`, `PREVIOUS_END_UTC`, `EXPECTED_STATE` and `EXPECTED_REGISTRY` from the approved private inputs. `LOCK_FILE` is the agreed coordinator-side project lock in a verified owner-only directory. `GRANT` is the reference to the active destination-wide reservation. `ATTEMPT` must name a **nonexistent** child of the private evidence directory. The initial gate fails closed if its event channel cannot provide a readable bookmark. Do not launch without the restart notice and destination reservation.

```bash
"$PY" -B "$BUNDLE/controller.py" run --attempt "$ATTEMPT" --host "$WIN_ALIAS" \
  --after "$PREVIOUS_END_UTC" --expected-state "$EXPECTED_STATE" --expected-registry "$EXPECTED_REGISTRY" \
  --lock "$LOCK_FILE" --grant "$GRANT"
```

### Verdict decision table

`finalize` runs under the launcher’s original project lock. Normal completion, stage timeout, SSH disconnect and local replay after confirmed controller exit all call it. `collect` reads the committed state, original stage logs and transcript, then emits one list of `(kind, stage, detail)` observations. The validated lock and initialized state also contribute observations. Each receipt must match the attempt, stage, indexed exit and SHA-256 of the bytes the checker parses. A stage earns a `positive` only with a valid zero receipt and all of its required output. Read explicit negative records even when a receipt is absent or invalid. Missing records produce `gap` observations.

`decide` uses the first matching row **after collecting every stage**. Shuffling observations leaves the verdict unchanged.

| Priority | Predicate on the complete observation list | Verdict / exit |
|---|---|---|
| 1 | Any `failure`, including a recorded product exit, failed pytest node or hook, complete smoke summary reporting skips or zero passes, failed DLL check, or attributable enforcement event | **FAIL / 1** |
| 2 | A `stop` from a valid gate exit-80 receipt | **STOP / 3** |
| 3 | Any `gap`, or a missing `positive` for the original lock, initialized state or any of the ten required stages | **UNVERIFIED / 2** |
| 4 | The lock, state and all ten stages have positive evidence, with every preceding predicate false | **PASS / 0** |

The launcher records the absolute attempt path and held lock identity privately before creating the attempt directory. `state.json` is atomically published before the first dispatch. If the controller dies before this write, the launcher supplies the original `--lock`. Under that lock the checker verifies the launch record and checks every directory entry against the bootstrap allowlist. An empty directory or an unpublished initial state temporary establishes a pre-dispatch gap. Replaying an interrupted local verdict write also permits its reasons and verdict temporaries. A stage artifact prevents a pre-dispatch claim. Read surviving stage logs even if state became unreadable. An uninitialized attempt refuses both supplements.

The original log and receipt files remain immutable. The checker writes reasons and any derived fields, then atomically renames `verdict.txt` last. A repeated finalization returns the committed word and exit. Exit 75 defers admission and exit 64 refuses invalid input, a reused path, a wrong lock or an ineligible supplement. Neither publishes an attempt verdict.

**Observation limits**

- Only locally retained bytes count. Unflushed output, lost transport data, a remote exit never recorded locally, and an unfinished record without a recognizable outcome leave a gap. A printed zero exit or a passing pytest node supplies no receipt. A fully recorded pass can be recovered after loss of the controller before the final rename.
- The checker recognizes the stage records, pytest output formats and structured telemetry specified here. Unrecognized diagnostics, rolled-over events, ambiguous process identities and missing historical artifacts cannot establish product success or a historical policy rule. A complete current window describes that attempt only.
- The launcher and evidence directory are trusted. The lock and hashes bind local records. They cannot attest host-wide admission, remote descendant exit, deliberate evidence replacement, or durability after loss of the evidence volume. The tracked launcher confirms local writer exit, and the destination coordinator confirms remote process-tree exit before releasing its reservation.

| Stage | Required evidence from the same attempt |
|---|---|
| gate | Positive restart comparison, expected policy baseline, 6 GiB physical and commit headroom each, 25 GiB disk, CPU below 80%, no busy run and an enabled, readable channel with a bookmark. |
| setup | Exclusive private root and secret marker, identical HEAD/origin main commit, Python 3.14, both the exact lock and installed pack at 1.20.0. A lock move requires a new plan. |
| prefetch | Empty fresh cache under private local app data, verified prewarm in that cache, pinned manifest identity and actual source, verified platform source/size/hash, 371 exact names and extracted hashes. The four fresh identities match the issue before any diagnostic load. |
| dll-installed / dll-fresh | PASS requires eight distinct historical (version, grammar) rows and four fresh rows with matching sizes, hashes and successful direct loads. Installed-stage exit 90 records missing historical DLLs. List each unavailable pair. Missing pairs alone yield UNVERIFIED/2. A digest mismatch or native-load failure returns FAIL/1 even with other pairs missing. Reject changed bytes before calling the loader. |
| smoke / preflight | Smoke must finish with a positive pass count and zero skips. The standing preflight records its own counts and exit. Both stages emit flushed pytest node outcomes. A reported failure or hook error survives a later timeout or disconnect. Keep pytest serial and uv/build workers bounded. |
| wheel | Build the candidate wheel, export locked hashes, wheel-only download, offline install, pip check and both Python/CLI probes from the candidate’s tracked release workflow outside the checkout. The final success line follows the last probe. Reconcile the commands if that workflow changes. |
| events | Bind the timezone-aware interval to the original gate start and require a later end, including for zero events. Retain the channel bookmark and verify channel access and query counts. For an exact installed DLL, a process in this attempt’s private root is attributable. A distinct attempt’s private interpreter identifies a foreign loader. A basename or shared interpreter leaves enforcement unattributed and the attempt UNVERIFIED. Count audit events separately. September attribution requires corroborating file identity, incident time, policy and rule. |
| cleanup | Require the exclusive root, matching secret marker, safe parent, no root reparse point and no active process using it. Never follow a reparse point into another tree. A rejected collision cannot dispatch destructive cleanup. |

**Recovery.** `[executive]` Keep the original attempt. On no restart, wait for the owner. On a policy-state discrepancy or missing admission, stop before product work. On missing cache pairs, record what was unavailable. On an identity mismatch, retain both digests, stop loading and report the artifact discrepancy. On a product failure or correlated denial, retain the failure and the original window. New enforcement is evidence about this run. Historical cause requires its own evidence. Publish only the status, the unmet criterion and the next responsible party.

`[executive]` If the controller stops before publishing its verdict, use the tracked job handle to confirm the local controller and its SSH log writers have exited. Then run this local command before reading the result or attempting a supplement. It acquires the attempt’s original lock and sends nothing to WIN.

```bash
"$PY" -B "$BUNDLE/controller.py" finalize --attempt "$ATTEMPT" --lock "$LOCK_FILE"
```

Use the original private attempt directory and lock path from the launch record, including when `state.json` is absent. Keep the original stage records and the launch record for repeat finalization. Confirm remote process-tree exit with the host coordinator before cleanup or release. After restoring access, an initialized attempt with a committed verdict may use these optional supplements. An event supplement requires the original endpoint. Supplement files have distinct names and cannot change the original judgment. One deliberate retry after an infrastructure interruption requires a diagnosed cause, fresh admission and headroom. Stop after a second interruption. Retain product failures.

```bash
"$PY" -B "$BUNDLE/controller.py" events --attempt "$ATTEMPT" --host "$WIN_ALIAS" --lock "$LOCK_FILE" --grant "$GRANT"
"$PY" -B "$BUNDLE/controller.py" cleanup --attempt "$ATTEMPT" --host "$WIN_ALIAS" --lock "$LOCK_FILE" --grant "$GRANT"
```

### Documentation and publication checks

After a qualifying pass, copy the appendix page to its owned doc path and the comment to private staging. `controller.py fill` rechecks the saved receipts. Populate `PR_TEXT` and `ISSUE_TEXT` privately. The public allowlist comprises the host roles, project-relative procedures, tested commit and software versions, public artifact hashes, dates and counts, verified post-restart result and the outstanding criteria. Review every factual statement against that allowlist. Raw evidence, account and network identifiers, actual configuration, locations, boot instants and machine-specific event/policy details stay private.

```bash
cp "$BUNDLE/windows-validation-host.md" docs/development/windows-validation-host.md
cp "$BUNDLE/status-comment.md" "$ISSUE_TEXT"
"$PY" -B "$BUNDLE/controller.py" fill --attempt "$ATTEMPT" docs/development/windows-validation-host.md "$ISSUE_TEXT"
if grep -nE '<[A-Z][A-Z0-9_]*>' docs/development/windows-validation-host.md "$ISSUE_TEXT" "$PR_TEXT"; then exit 1; else test "$?" -eq 1; fi
"$PY" -B -m pytest -o addopts= -p no:cacheprovider -q tests/test_release_hygiene_policy.py
.venv/bin/ruff check --no-cache tests/test_release_hygiene_policy.py
.venv/bin/black --check --workers 1 tests/test_release_hygiene_policy.py
git diff --check
```

The pytest command is the effective `automation.suite_command`. Check headroom first. Use the strict MkDocs command from `docs/development/RELEASE_CHECKLIST.md:70` with an exclusively created private site directory at the implementation gate. Keep shared compute admission and worker caps for any heavy gate.

`[executive]` Before publication, stage the intended four changes in the implementation branch and inspect the full PR diff including the new page. Use the *actual* proposed PR body and issue comment, a complete private list of host/attempt literals (`TERMS`), the entire plan, and every extracted appendix. Repeat with final committed PR content and bodies if edited.

```bash
git diff --binary "$(git merge-base origin/main HEAD)" -- > "$BUNDLE/change.diff"
"$PY" -B "$BUNDLE/privacy.py" --terms "$TERMS" "$PLAN" \
  "$BUNDLE/"*.py "$BUNDLE/windows-validation-host.md" "$BUNDLE/status-comment.md" \
  docs/development/windows-validation-host.md "$BUNDLE/change.diff" "$PR_TEXT" "$ISSUE_TEXT"
```

**Discriminating mutations.** Restore each scratch mutation after the named test fails.

| Mutation | Required failure |
|---|---|
| M1 rename the standing preflight path in the page | `test_windows_validation_host_doc_names_runnable_gates` |
| M2 alter one nibble in the page’s `roc` digest | `test_windows_validation_host_doc_names_runnable_gates` |
| M3 remove just the new `not_in_nav` entry | `test_mkdocs_tracks_every_phase7_doc_explicitly` |
| M4 remove the contributor pointer | `test_contributing_links_windows_validation_host_doc` |
| M5 remove the first-six-line notice | `test_internal_phase7_docs_keep_maintainer_notices` |
| Override the expected clean verdict to FAIL; remove a required exit/receipt, provenance row or installed pair; change a fresh digest; inject late event/wheel/cleanup failures | `offline.py` rejects the false expectation, and the affected scenario cannot pass the candidate. |
| Substitute an unrelated 3077, a history audit or an event missing rule identity | Current unrelated events leave the clean verdict intact; the historical criterion stays unresolved. |
| Substitute a pre-existing root, replace a DLL name without changing count, or fail smoke before successful disposal | The foreign root survives and the affected gate with a bad DLL or smoke failure exits nonzero. |
| RC1 return 1 for missing historical files alone, or let a missing file override a changed or unloadable file | `body:installed_one_version_absent` requires stage exit 90. `installed_one_version_absent` requires UNVERIFIED/2 and its four missing pairs. `body:installed_missing_and_changed` and `body:installed_missing_and_denied` require exit 1. `installed_missing_and_mismatch` requires FAIL/1 even with a missing-only stage exit. |
| RC2 read only the final pytest summary or omit verbose per-node reporting from the quiet preflight | `smoke_node_then_timeout` and `preflight_hook_then_disconnect` require FAIL/1 before any summary. Their recovery checks preserve the original evidence. The preflight transport stub checks its pytest reporting options. `timeout_at_smoke` requires UNVERIFIED/2 with no failure record. |
| RC3 trust a printed window end, or count every nonempty process outside the attempt as foreign | `events_reversed`, `events_equal`, `events_wrong_start`, `events_naive_start` and `events_naive_end` require UNVERIFIED/2 and refuse an event supplement. `installed_basename_process` and `installed_shared_process` require UNVERIFIED/2. `same_installed_file_other_process` still passes. |
| RC4 accept zero passes or skips, reject the parenthesized duration, or raise before printing smoke output | `smoke_zero_exit0`, `smoke_skip_exit0` and their page gate cases refuse acceptance. `smoke_long` and `gate:smoke_long` accept the 61-second summary and reach preflight. `gate:smoke_fail` requires the captured failure detail. |
| RC5 skip final judgment after a controller kill, require a receipt to inspect a DLL row, or allow recovery while provisional | `killed_after_pytest_failure` and `killed_after_dll_denial` require FAIL/1 and the recorded cause. `killed_after_wheel_exit` retains the earlier failure. `controller_killed` and `killed_during_dll_row` require UNVERIFIED/2. Each refuses provisional recovery, defers finalization under a held lock and preserves the original evidence through finalization and cleanup. |
| RC6 suppress complete smoke summaries until a receipt exists | After `smoke exit 0` but before its receipt, `killed_after_smoke_skip` and `killed_after_smoke_zero` both require FAIL/1. `killed_after_clean_smoke` requires UNVERIFIED/2. |
| RC6 demote a valid stop to a gap, trust a transcript-only stop, or consult stop before failure | `killed_after_gate80` requires STOP/3 with nine stages absent. `killed_before_gate80_receipt`, `observed:wrong-receipt-digest` and `observed:missing-gate-log` require UNVERIFIED/2. `observed:stop-and-failure` requires FAIL/1. |
| RC6 require published state to finalize, skip checking the bootstrap allowlist, or admit bootstrap supplements | `killed_before_first_state` and `killed_during_first_state` require UNVERIFIED/2, a pre-dispatch reason, zero dispatches and exit 64 from both supplements. Their held-lock and wrong-lock controls must leave all original files intact. `observed:orphan-stage-log` requires the recorded failure and forbids a pre-dispatch conclusion. |
| RC6 add an unconditional gap after a controller kill or remove a required positive from the decision table | `killed_after_all_receipts` requires PASS/0 with complete publication fields. Each `positive-required` row removes exactly one positive and requires UNVERIFIED/2. The `precedence` rows cover all eight combinations of failure, stop and gap. |

## Acceptance criteria

- [ ] Fresh extraction passes all 238 offline checks, including 14 real local controller-kill rows. The deliberately wrong expectation exits 1 for the named case.
- [ ] `offline.py` verifies RC1–RC6 against the decision and mutation tables, including normal completion, timeout, disconnect and post-kill replay. Incomplete prewarm or inventory evidence alone yields UNVERIFIED/2. A recorded mismatch or failure wins even alongside a valid stop. A validated gate-80 receipt survives missing later stages. Both kinds of bad smoke summary survive loss of the receipt. Recovery under the original lock identifies a pre-state kill, preserves the evidence on repeat and refuses both supplements. Only ten positive stages authorize publication.

- [ ] `[executive]` With restart notice and destination admission, one attempt returns 0, all ten receipts match, eight installed and four fresh direct loads match, all 371 verified DLLs are present and the candidate checks and telemetry pass. Preserve the private evidence and reservation’s completion entry.
- [ ] The four-file doc change passes the policy suite, Ruff, Black, strict docs build and M1–M5; each public surface passes affirmative privacy checks and the allowlist review.
- [ ] The merged record names WIN and Leno’s roles. The issue status accounts for all six criteria, cites later dispositions individually, and leaves unresolved items open.

## Owner decisions

- **Historical attribution, provenance and scoped trust.** Default: keep each unmet criterion open; the validated candidate can still be documented. Alternative: `[owner]` explicitly accepts specified historical evidence gaps and/or the existing configuration instead of a scoped remedy, with the consequence for reboot persistence stated. Only that written disposition can waive the corresponding items. A scoped signing/trust project requires its own owner decision.
- **Host configuration disclosure.** Default: publish the result and host roles only and keep the posture and raw telemetry private. The owner could authorize broader disclosure separately; that would reveal operational security information. This plan uses the private default.

## Execution Policy

- execute: effort=medium, reason=one owner-gated validation campaign and four documentation/policy edits.

## Executable appendices

The exact extraction names below define the operator inputs. All live transport and all stage scripts are `[executive]` steps under the prerequisites above. Values in the offline driver are synthetic.

### Appendix file `windows-validation-host.md`

````markdown
# Windows validation host

> Maintainer/internal documentation. This page is intentionally omitted from public navigation.

WIN is the standing native Windows validation host. Leno is an opportunistic alternate when available. The standing preflight runs `scripts/run_windows_preflight.py` on the locked Python 3.14 candidate. Hosted Windows CI supplies the platform matrix. A successful native run exercises the permitted-load path. `tests/test_native_policy_contract.py` covers an explicit denial and [troubleshooting](../troubleshooting.md) documents the result.

## Language-pack gate

[executive] After a pack or runtime pin change, oracle regeneration, OS reinstall or feature update, reserve WIN for this project through the host coordinator. Hold the reservation through process-tree exit and guarded cleanup. Defer if reservation or headroom is unavailable. Use a quiet host below 80% CPU with at least 6 GiB each of physical and commit headroom and 25 GiB free on the private scratch volume. Keep pytest serial. From the candidate checkout, run the block below as a file with `uv run --locked --all-extras python <file>`. Supply an inherited private disk `TMPDIR` beneath `LOCALAPPDATA`. The cache override is confined to child processes.

```python
"""Run with the candidate's locked Python 3.14 from the checkout root."""
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

base = Path(os.environ["TMPDIR"]).resolve(strict=True)
if not base.is_relative_to(Path(os.environ["LOCALAPPDATA"]).resolve(strict=True)):
    sys.exit("Set private TMPDIR beneath LOCALAPPDATA for verified prewarm")
cache = Path(tempfile.mkdtemp(prefix="pack-gate-", dir=base))
owned = cache.lstat()
env = dict(os.environ, TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=str(cache), PYTEST_ADDOPTS="",
           UV_CONCURRENT_DOWNLOADS="2", UV_CONCURRENT_INSTALLS="2", UV_CONCURRENT_BUILDS="1",
           CARGO_BUILD_JOBS="2", CMAKE_BUILD_PARALLEL_LEVEL="2", RAYON_NUM_THREADS="2", MAKEFLAGS="-j2")
env.pop("PYTHONOPTIMIZE", None)
uv = ["uv", "run", "--locked", "--all-extras"]
prefetch = """
import hashlib, json, os
from pathlib import Path
from typing import get_args
from chunker.prewarm import prewarm
from tree_sitter_language_pack import SupportedLanguage, cache_dir, prefetch
base = Path(os.environ['TREE_SITTER_LANGUAGE_PACK_CACHE_DIR']).resolve()
libs = Path(cache_dir()).resolve()
assert libs.is_relative_to(base)
assert not any(p.is_file() or p.is_symlink() or p.is_junction() for p in base.rglob('*'))
report = json.loads(Path('docs/language-coverage.json').read_text(encoding='utf-8'))
names = list(get_args(SupportedLanguage))
assert len(names) == report['summary']['pack_total'] and set(names) == set(report['languages'])
archive = prewarm(deadline=600)
manifest = (libs.parent / 'manifest.json').read_bytes()
platform = archive.name.rsplit('-', 1)[0]
entry = json.loads(manifest)['platforms'][platform]
with archive.open('rb') as stream:
    digest = hashlib.file_digest(stream, 'sha256').hexdigest()
assert (archive.stat().st_size, digest) == (entry['size'], entry['sha256'])
print('private manifest SHA-256', hashlib.sha256(manifest).hexdigest(), 'platform', platform,
      'bundle source', entry['url'], 'bytes', entry['size'], 'SHA-256', digest)
prefetch(names)
assert {p.name for p in libs.glob('*.dll')} == {f'tree_sitter_{name}.dll' for name in names}
for dll in sorted(libs.glob('*.dll')):
    with dll.open('rb') as stream: print(dll.name, hashlib.file_digest(stream, 'sha256').hexdigest())
print('prefetched', len(names))
"""
try:
    if any(cache.iterdir()):
        sys.exit("cache must begin empty")
    subprocess.run([*uv, "python", "-c", prefetch], env=env, check=True)
    smoke = subprocess.run(
        [*uv, "pytest", "-q", "-rs", "--color=no", "-o", "addopts=", "tests/test_language_smoke.py", "tests/test_pack_pin_drift.py"],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    print(smoke.stdout, end="", flush=True)
    if smoke.returncode:
        sys.exit(smoke.returncode)
    summary = r"[1-9]\d* passed(?:, \d+ warnings?)? in \d+(?:\.\d+)?s(?: \(\d+:\d\d:\d\d\))?"
    if not re.fullmatch(summary, smoke.stdout.rstrip().rsplit("\n", 1)[-1].strip()):
        sys.exit("smoke/pin summary did not confirm every collected test passed")
    subprocess.run([*uv, "--with", "toml", "python", "scripts/run_windows_preflight.py"], env=env, check=True)
finally:
    if cache.is_symlink() or cache.is_junction() or not os.path.samestat(owned, cache.lstat()) or not stat.S_ISDIR(owned.st_mode):
        raise RuntimeError("cache identity changed; retain for owner inspection")
    shutil.rmtree(cache)
print("language-pack gate passed")
```

For 1.20.0 the acceptance statement is “371 prefetched, then smoke/pin results matched the committed oracle.” The oracle records 370 loads and one expected load failure. The checks keep the unsafe-grammar exclusions and must finish with zero test skips. For a new pin, review the candidate’s independently verified release metadata and matching coverage oracle before running the gate. Keep the release manifest identity, bundle source, size and digest, extracted hashes, candidate commit and command exits privately. See [packaging](../packaging.md).

## Recovery

[executive] On an unexpected denial, retain the failing attempt, verified artifact identity and structured Code Integrity evidence privately. Record the failed stage and the next responsible party. Keep parser pins, the coverage oracle and product containment intact. Hosted CI continues to cover Windows. A Leno run can supply additional evidence when available.

[owner] On host replacement, restore the approved host configuration and operator access privately. [executive] After the owner makes the host available and grants a validation window, prepare Git, uv and the locked Python environment and run the standing preflight, the cold-cache gate and the candidate’s installed-wheel checks. Keep machine configuration and raw evidence in the private run record.

## Validation record

The four historical artifacts in treesitter-chunker#623 have these identities in pack versions 1.17.0 and 1.20.0.

| Grammar | Bytes | SHA-256 |
|---|---:|---|
| `poe_filter` | 103936 | `1c26fcfa8661eded7980fb6489d6828b3d0b87fc53cb6b1b5f98da50106453ae` |
| `roc` | 1304576 | `e066fafdbf977b3cf795fd1307b4405a77e868368fd234d60d7d83bce2a1f254` |
| `rtf` | 146432 | `a9972eb4ccb50423a87d905f19d017905bb8f6041e3146505ca85b6d6eafaca9` |
| `teal` | 451584 | `5c487a7c9f5bf77097dd2ac3d6b8eb076ed504530879b7c4a894ccd9bedc556f` |

| Date (UTC) | Candidate | Result |
|---|---|---|
| 2026-11-30 | `2f8112ee` | Eight installed-cache loads, 371 prefetched, 384 smoke/pin passes, preflight 269 passed and 21 skipped. Installed-wheel checks passed. Direct loads from the fresh cache were not recorded. |
| <CHECK_DATE> | `<COMMIT>` | Post-restart Windows validation passed. Eight installed-cache and four fresh-cache loads matched the identities above. 371 prefetched, then smoke/pin results matched the committed oracle. <SMOKE_PASSED> smoke/pin passes, preflight <PREFLIGHT_SUMMARY>. Installed-wheel checks passed for `<WHEEL_NAME>` (SHA-256 `<WHEEL_SHA256>`). |

Historical policy attribution and trust-remedy disposition are recorded separately in treesitter-chunker#623.
````

### Appendix file `status-comment.md`

````markdown
Post-restart Windows validation passed for `<COMMIT>`. Historical policy attribution and trust-remedy disposition are recorded separately.

| treesitter-chunker#623 criterion | Status on <CHECK_DATE> (UTC) |
|---|---|
| 1. Historical policy and rule | Unresolved pending maintainer review. <CRITERION_1> |
| 2. Provenance and scoped trust | Current release manifest, bundle and four extracted artifact identities verified. Historical provenance and scoped trust-remedy disposition remain open pending separate evidence or a written waiver. |
| 3. Native grammar gates | Verified on CPython <PYTHON_VERSION>, pack 1.20.0. Eight installed and four fresh copies loaded. 371 prefetched, then smoke/pin results matched the committed oracle. <SMOKE_PASSED> tests passed without skips. |
| 4. Candidate preflight and wheel | Verified. Preflight <PREFLIGHT_SUMMARY>. Installed-wheel checks passed, SHA-256 `<WHEEL_SHA256>`. |
| 5. Persistence | Post-restart fresh-cache validation verified. The merged host record specifies the future-release gate. Persistence of a scoped remedy remains unresolved with criterion 2. |
| 6. Host record | Verified at merge. WIN is the standing host and Leno is an opportunistic alternate. |

The issue remains open for the outstanding criteria.
````

### Appendix file `tests-insert.py`

````python
WINDOWS_HOST_DOC = DOCS / "development/windows-validation-host.md"
# The four grammar libraries Windows refused in treesitter-chunker#623, as the
# issue records them.
BLOCKED_GRAMMARS_623 = {
    "poe_filter": "1c26fcfa8661eded7980fb6489d6828b3d0b87fc53cb6b1b5f98da50106453ae",
    "roc": "e066fafdbf977b3cf795fd1307b4405a77e868368fd234d60d7d83bce2a1f254",
    "rtf": "a9972eb4ccb50423a87d905f19d017905bb8f6041e3146505ca85b6d6eafaca9",
    "teal": "5c487a7c9f5bf77097dd2ac3d6b8eb076ed504530879b7c4a894ccd9bedc556f",
}


def test_windows_validation_host_doc_names_runnable_gates():
    """The host runbook names gates that exist and keeps the incident record."""
    text = WINDOWS_HOST_DOC.read_text(encoding="utf-8")
    named = set(re.findall(r"\b((?:tests|scripts)/[\w/]+\.py)\b", text))

    assert named >= {
        "tests/test_language_smoke.py",
        "tests/test_pack_pin_drift.py",
        "scripts/run_windows_preflight.py",
    }
    assert not [path for path in sorted(named) if not (ROOT / path).is_file()]
    assert "TREE_SITTER_LANGUAGE_PACK_CACHE_DIR" in text
    for grammar, digest in BLOCKED_GRAMMARS_623.items():
        assert re.search(rf"\| `{grammar}` \|[^\n]*`{digest}`", text), grammar


def test_contributing_links_windows_validation_host_doc():
    """The standing preflight paragraph leads to the host record."""
    text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")

    assert "(docs/development/windows-validation-host.md)" in text
````

### Appendix file `controller.py`

````python
#!/usr/bin/env python3
"""Private attempt runner for treesitter-chunker#623. Run only under destination admission."""
import argparse
from typing import NamedTuple
from datetime import datetime, timezone
import ntpath
import base64
import fcntl
import gzip
import hashlib
import json
import os
import pathlib
import re
import secrets
import stat
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

HERE = pathlib.Path(__file__).resolve().parent
PACK = "1.20.0"  # the four digests and the count below belong to this pack version
TOTAL = 371
VERSIONS = ("1.17.0", "1.20.0")  # installed caches the issue names
GRAMMARS = {  # name: (bytes, SHA-256), from the issue body
    "poe_filter": (103936, "1c26fcfa8661eded7980fb6489d6828b3d0b87fc53cb6b1b5f98da50106453ae"),
    "roc": (1304576, "e066fafdbf977b3cf795fd1307b4405a77e868368fd234d60d7d83bce2a1f254"),
    "rtf": (146432, "a9972eb4ccb50423a87d905f19d017905bb8f6041e3146505ca85b6d6eafaca9"),
    "teal": (451584, "5c487a7c9f5bf77097dd2ac3d6b8eb076ed504530879b7c4a894ccd9bedc556f"),
}
INCIDENT_DATE = "2026-09-19"
MAX_COMMAND = 8000  # leave room below the Windows command-line limit
ORDER = ["gate", "setup", "prefetch", "dll-installed", "dll-fresh", "smoke", "preflight", "wheel", "events", "cleanup"]
PRODUCT = ORDER[1:8]  # a non-zero exit here is a failed check unless it is an infrastructure code
CAP = {"gate": 120, "setup": 900, "dll-installed": 120, "prefetch": 600, "dll-fresh": 120, "smoke": 600,
       "preflight": 900, "wheel": 900, "events": 180, "cleanup": 300}  # seconds per stage
EXIT = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 2, "STOP": 3}
INSTALLED_UNAVAILABLE = 90  # reserved for missing-only historical files in dll-installed
SMOKE_SUMMARY = re.compile(
    r"^=+ ([1-9]\d*) passed(?:, \d+ warnings?)? in \d+(?:\.\d+)?s(?: \(\d+:\d\d:\d\d\))? =+$"
)
INFRA = {  # exits that say nothing about the product
    83: "low memory, commit or disk on the host",
    84: "the Code Integrity log is disabled or unreadable",
    87: "a directory with this attempt's root name already exists",
    88: "another test or build run, or an earlier attempt's root, is on the host",
    124: "timed out",
    255: "ssh failed",
}
MEANING = {85: "the locked language pack is not " + PACK + "; stop and re-plan", 86: "the root is not this attempt's",
           89: "a process is still using the root"}

# ---------------------------------------------------------------- stage text

GATE = r"""$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'
$channel='Microsoft-Windows-CodeIntegrity/Operational'
$os=Get-CimInstance Win32_OperatingSystem
$boot=$os.LastBootUpTime.ToUniversalTime()
$reg=(Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Control\CI\Policy' -ErrorAction SilentlyContinue).VerifiedAndReputablePolicyState
$sac=try{[string](Get-MpComputerStatus).SmartAppControlState}catch{'unknown'}
$dg=try{Get-CimInstance -Namespace root\Microsoft\Windows\DeviceGuard -ClassName Win32_DeviceGuard}catch{$null}
$free=$os.FreePhysicalMemory/1MB; $commit=$os.FreeVirtualMemory/1MB; $disk=(Get-Item -LiteralPath $env:LOCALAPPDATA).PSDrive.Free/1GB
$samples=@((Get-CimInstance Win32_Processor).LoadPercentage | Where-Object { $null -ne $_ -and $_ -ge 0 })
if (-not $samples.Count) {exit 83}
$cpu=($samples | Measure-Object -Average).Average
$log=try{Get-WinEvent -ListLog $channel}catch{$null}
$anchor=try{Get-WinEvent -LogName $channel -MaxEvents 1 -ErrorAction Stop}catch{$null}
$read=if ($anchor) {1} else {-1}
if ($anchor) { "anchor=$($anchor.RecordId) $($anchor.TimeCreated.ToUniversalTime().ToString('o'))" }
$busy=@(Get-CimInstance Win32_Process | Where-Object {$_.ProcessId -ne $PID -and $_.CommandLine -match 'pytest|run_windows_preflight|\buv(\.exe)?"?\s+(run|sync|build)\b'}).Count
$roots=@(Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Directory -Filter '<<PREFIX>>*').Count
"utc=$([datetime]::UtcNow.ToString('o')) host=$env:COMPUTERNAME build=$($os.BuildNumber) boot=$($boot.ToString('o')) freeGiB=$free commitGiB=$commit cpu=$cpu diskGiB=$disk"
"sac=$sac sacRegistry=$reg codeIntegrity=$($dg.CodeIntegrityPolicyEnforcementStatus) userMode=$($dg.UsermodeCodeIntegrityPolicyEnforcementStatus) busy=$busy otherRoots=$roots"
"channel=$($log.IsEnabled) channelRead=$read"
if ($boot -le [datetime]::Parse('<<AFTER>>').ToUniversalTime()) {'gate=not_restarted'; exit 80}
if (-not $log -or -not $log.IsEnabled -or $read -lt 0) {'gate=telemetry'; exit 84}
if ($busy -or $roots) {'gate=busy'; exit 88}
if ($free -lt 6 -or $commit -lt 6 -or $disk -lt 25 -or $cpu -ge 80) {'gate=capacity'; exit 83}
if ("$reg" -ne '<<REG>>' -or $sac -ne '<<SAC>>') {'gate=policy_state'; exit 81}
'gate=ok'; exit 0
"""

PRE = r"""
$ProgressPreference='SilentlyContinue'
$ErrorActionPreference='Stop'
$r=Join-Path $env:LOCALAPPDATA '<<ROOT>>'
(Get-Process -Id $PID).PriorityClass='BelowNormal'
$os=Get-CimInstance Win32_OperatingSystem
$free=$os.FreePhysicalMemory/1MB
$commit=$os.FreeVirtualMemory/1MB
$disk=(Get-Item -LiteralPath $env:LOCALAPPDATA).PSDrive.Free/1GB
$samples=@((Get-CimInstance Win32_Processor).LoadPercentage | Where-Object { $null -ne $_ -and $_ -ge 0 })
if (-not $samples.Count) {exit 83}
$cpu=($samples | Measure-Object -Average).Average
"utc=$([datetime]::UtcNow.ToString('o')) host=$env:COMPUTERNAME freeGiB=$free commitGiB=$commit cpu=$cpu diskGiB=$disk"
if ($free -lt 6 -or $commit -lt 6 -or $disk -lt 25 -or $cpu -ge 80) {'headroom=low'; exit 83}
"""

ENV = r"""
$env:ROUND_ROOT=$r
$env:TEMP="$r\tmp"
$env:TMP=$env:TEMP
$env:TMPDIR=$env:TEMP
$env:UV_CACHE_DIR="$r\uv"
$env:UV_PYTHON_INSTALL_DIR="$r\python"
$env:UV_PYTHON_BIN_DIR="$r\bin"
$env:UV_PYTHON='3.14'
$env:UV_PROJECT_ENVIRONMENT="$r\v"
$env:TREE_SITTER_LANGUAGE_PACK_CACHE_DIR="$r\pack"
$env:UV_CONCURRENT_BUILDS='1'
$env:UV_CONCURRENT_DOWNLOADS='2'
$env:UV_CONCURRENT_INSTALLS='2'
$env:CARGO_BUILD_JOBS='2'
$env:CMAKE_BUILD_PARALLEL_LEVEL='2'
$env:MAKEFLAGS='-j2'
$env:RAYON_NUM_THREADS='2'
$env:TOKIO_WORKER_THREADS='2'
$env:PYTEST_ADDOPTS='-o addopts='
$env:PYTHONUTF8='1'
Remove-Item Env:PYTHONOPTIMIZE,Env:PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONUNBUFFERED='1'
$env:PIP_CACHE_DIR="$r\pip"
$env:XDG_CACHE_HOME="$r\cache"
"""

# The root is created once, by this script, and marked with this attempt's secret.
SETUP = r"""
if (Test-Path -LiteralPath $r) {'setup=collision'; exit 87}
New-Item -ItemType Directory -Path $r | Out-Null
Set-Content -LiteralPath "$r\.attempt-owner" -Value '<<TOKEN>>' -Encoding ASCII
'root_created=<<ROOT>>'
New-Item -ItemType Directory -Path "$r\tmp" | Out-Null
<<ENV>>
git clone --depth 1 --branch main <<REPO>> "$r\src"
if ($LASTEXITCODE) {exit $LASTEXITCODE}
Set-Location "$r\src"
git rev-parse HEAD origin/main
if ($LASTEXITCODE) {exit $LASTEXITCODE}
uv --version
if ($LASTEXITCODE) {exit $LASTEXITCODE}
uv sync --locked --all-extras
if ($LASTEXITCODE) {exit $LASTEXITCODE}
& "$r\v\Scripts\python.exe" -VV
if ($LASTEXITCODE) {exit $LASTEXITCODE}
& "$r\v\Scripts\python.exe" -c "import tomllib; from importlib.metadata import version; v=version('tree-sitter-language-pack'); pins=[p['version'] for p in tomllib.load(open('uv.lock','rb'))['package'] if p['name']=='tree-sitter-language-pack']; print('pack_version',v); print('locked_pack',*pins); raise SystemExit(pins!=['<<PACK>>'] or v!='<<PACK>>')"
if ($LASTEXITCODE) {'setup=pack_version'; exit 85}
exit 0
"""

# Size and digest are checked first. Bytes that differ are never handed to the loader.
LOADS = r"""
import ctypes,hashlib,os
from pathlib import Path
WANT=<<WANT>>
MODE='<<MODE>>'
<<PLACES>>
bad=missing=0
def say(*a): print('LOAD',MODE,*a)
for where,folder in places:
    for name,(size,digest) in WANT.items():
        p=folder/('tree_sitter_'+name+'.dll')
        try: data=p.read_bytes()
        except FileNotFoundError: missing+=1; say(where,name,'-','-','unavailable'); continue
        got=hashlib.sha256(data).hexdigest()
        if (len(data),got)!=(size,digest): bad+=1; say(where,name,len(data),got,'mismatch'); continue
        try: ctypes.WinDLL(str(p)); say(where,name,len(data),got,'loaded')
        except OSError as exc: bad+=1; say(where,name,len(data),got,'loadfail',getattr(exc,'winerror',None))
print('loads_done',MODE,'bad',bad+missing)
if bad or (missing and MODE=='FRESH'): raise SystemExit(1)
raise SystemExit(<<MISSING_EXIT>> if missing else 0)
"""

# Empty cache first, then the repository's verified prewarm, then the full prefetch.
PREFETCH = r"""
import hashlib,json,os
from pathlib import Path
from typing import get_args
from tree_sitter_language_pack import SupportedLanguage,cache_dir,prefetch
from chunker.prewarm import prewarm, _platform_key, _METADATA_SHA256
from chunker._internal.prewarm_transport import _entry, _RELEASE_URL
import importlib.metadata as md
top=Path(os.environ['TREE_SITTER_LANGUAGE_PACK_CACHE_DIR']).resolve()
cache=Path(cache_dir()).resolve()
assert cache.is_relative_to(top),cache
files=[p for p in top.rglob('*') if not p.is_dir() or p.is_symlink() or p.is_junction()]
print('cache_initial_files',len(files),flush=True)
assert not files
archive=Path(prewarm(deadline=600))
with open(archive,'rb') as f: print('prewarm_bundle',archive.name,archive.stat().st_size,hashlib.file_digest(f,'sha256').hexdigest(),flush=True)
assert archive.resolve().is_relative_to(top)
raw=(cache.parent/'manifest.json').read_bytes()
source,size,digest=_entry(raw,_platform_key(),_METADATA_SHA256)
with archive.open('rb') as f: assert (archive.stat().st_size,hashlib.file_digest(f,'sha256').hexdigest())==(size,digest)
print('provenance',json.dumps(dict(manifest=hashlib.sha256(raw).hexdigest(),identity=_METADATA_SHA256,
      manifest_source=os.environ.get('TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL') or _RELEASE_URL,
      platform=_platform_key(),bundle_source=source,bytes=size,sha256=digest)),flush=True)
langs=list(get_args(SupportedLanguage))
report=json.loads(Path('docs/language-coverage.json').read_text(encoding='utf-8'))
oracle=report['summary']['pack_total']
assert set(langs)==set(report['languages']) and len(langs)==oracle==371
assert report['pins']['tree_sitter_language_pack']=='=='+md.version('tree-sitter-language-pack')
prefetch(langs)
dlls=sorted(cache.glob('*.dll'))
print('languages',json.dumps(sorted(langs)))
expected={f'tree_sitter_{name}.dll' for name in langs}
assert {p.name for p in dlls}==expected
want=<<WANT>>
for p in dlls:
    size,digest=p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest()
    print('DLL',p.name,size,digest)
    name=p.stem.removeprefix('tree_sitter_')
    if name in want: assert (size,digest)==want[name], ('mismatch',name)
print('exact_dll_set',len(expected))
print('prefetch_done requested',len(langs),'dlls',len(dlls),'oracle',oracle,flush=True)
raise SystemExit(not(len(langs)==len(dlls)==oracle))
"""

PLACES = {  # where each mode looks: the private cache just filled, or the long-lived installed caches
    "FRESH": """from tree_sitter_language_pack import cache_dir
cache=Path(cache_dir()).resolve()
assert cache.is_relative_to(Path(os.environ['TREE_SITTER_LANGUAGE_PACK_CACHE_DIR']).resolve()),cache
places=[('fresh',cache)]""",
    "INSTALLED": """base=Path(os.environ['LOCALAPPDATA'])/'tree-sitter-language-pack'
places=[(v,base/('v'+v)/'libs') for v in <<VERSIONS>>]""",
}

SMOKE = "uv run --locked --all-extras pytest -vv --color=no --tb=long -rs -o addopts= tests/test_language_smoke.py tests/test_pack_pin_drift.py\nexit $LASTEXITCODE\n"
# The standing script runs pytest -q. Pytest flushes each named test/fixture outcome
# at this verbosity while retaining its quiet final summary.
PREFLIGHT = ("$env:PYTEST_ADDOPTS='-o addopts= --color=no -o verbosity_test_cases=2'\n"
             "uv run --locked --with toml --all-extras python scripts/run_windows_preflight.py\nexit $LASTEXITCODE\n")

# The last line is printed only after every installed-wheel step has passed.
WHEEL = r"""
import hashlib,os,re,subprocess,sys,textwrap
from pathlib import Path
r=Path(os.environ['ROUND_ROOT'])
def call(*args,**kw):
    print('COMMAND',args,kw.get('cwd'),flush=True)
    subprocess.run(args,check=True,**kw)
call('uv','build','--wheel','--out-dir',str(r/'dist'))
wheel,=(r/'dist').glob('*.whl')
digest=hashlib.sha256(wheel.read_bytes()).hexdigest()
print('wheel',wheel.name,digest)
req=r/'locked.txt'
call('uv','export','--locked','--no-dev','--no-emit-project','--format','requirements-txt','-o',str(req))
with req.open('a',encoding='utf-8') as f: f.write('\n'+wheel.as_uri()+' --hash=sha256:'+digest+'\n')
call(sys.executable,'-m','venv',r/'release-venv')
exe=r/'release-venv/Scripts/python.exe'
call(exe,'-m','pip','download','--only-binary=:all:','--require-hashes','-r',req,'--dest',r/'wheelhouse',cwd=r)
call(exe,'-m','pip','install','--no-index','--find-links',r/'wheelhouse','--only-binary=:all:','--require-hashes','-r',req,cwd=r)
call(exe,'-m','pip','check',cwd=r)
(r/'answer.py').write_text('def answer():\n    return 42\n')
workflow=Path('.github/workflows/release.yml').read_text(encoding='utf-8').split('  verify-installed-wheel:',1)[1].split('\n  create-release:',1)[0]
if hashlib.sha256(workflow.encode()).hexdigest() != "9fb26d48983c8a34fd3e823dd721dc4e3eae0e7d3e335f5ce6aa30290fe7f00f":
    raise RuntimeError('candidate wheel job changed; reconcile every Windows adaptation')
checks=re.findall(r'\x22\$RUNNER_TEMP/release-venv/bin/python\x22 - <<\x27PY\x27\n(.*?)\n        PY\n',workflow,re.S)
assert len(checks)==2,len(checks)
for check in checks:
    check=textwrap.dedent(check).replace('release-venv/bin/treesitter-chunker','release-venv/Scripts/treesitter-chunker.exe')
    print(check,flush=True)
    call(exe,'-c',check,cwd=r)
print('wheel_checks_ok',wheel.name,digest,flush=True)
"""

# Read-only. Events are printed whole, one per line; the controller classifies them.
EVENTS = r"""$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'
$channel='Microsoft-Windows-CodeIntegrity/Operational'
function Q($f) { try { @(Get-WinEvent -FilterHashtable $f -ErrorAction Stop) } catch {
  if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { @() } else { exit 84 } } }
function Show($kind, $e) { "EVENT $kind $($e.Id) $($e.TimeCreated.ToUniversalTime().ToString('o')) $([Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($e.ToXml())))" }
$start=[datetimeoffset]::Parse('<<START>>').LocalDateTime
$end=<<END>>
"window_start=$($start.ToUniversalTime().ToString('o')) window_end=$($end.ToUniversalTime().ToString('o')) channel=$((Get-WinEvent -ListLog $channel).IsEnabled)"
if (-not (Get-WinEvent -ListLog $channel).IsEnabled) {exit 84}
$checkpoint="*[System[EventRecordID=<<ANCHOR>>]]"
$anchor=Get-WinEvent -LogName $channel -FilterXPath $checkpoint -MaxEvents 1
if ($anchor.TimeCreated.ToUniversalTime().ToString('o') -ne '<<STAMP>>') {exit 84}
'anchor_retained=1'
Add-Type -Name Volume -Namespace Native -MemberDefinition @'
[System.Runtime.InteropServices.DllImport("kernel32.dll", CharSet=System.Runtime.InteropServices.CharSet.Unicode)]
public static extern uint QueryDosDevice(string drive, System.Text.StringBuilder target, int length);
'@
$dos=[IO.Path]::GetPathRoot($env:LOCALAPPDATA).TrimEnd('\')
$buf=New-Object System.Text.StringBuilder 4096
if (-not [Native.Volume]::QueryDosDevice($dos,$buf,$buf.Capacity)) {exit 84}
$nt=$buf.ToString().Split([char]0)[0]+$env:LOCALAPPDATA.Substring($dos.Length)
'locations='+(@($env:LOCALAPPDATA,$nt) | ConvertTo-Json -Compress)
$ev=@(Q @{LogName=$channel;Id=3076,3077;StartTime=$start;EndTime=$end})
"events_in_window=$($ev.Count)"
foreach ($e in $ev) { Show 'window' $e }
$incident=[datetimeoffset]::Parse('<<DAY>>T00:00:00Z')
$hist=@(Q @{LogName=$channel;Id=3076,3077;StartTime=$incident.AddDays(-1).LocalDateTime;EndTime=$incident.AddDays(2).LocalDateTime})
"history_matches=$($hist.Count)"
foreach ($e in $hist) { Show 'history' $e }
if (-not (Get-WinEvent -ListLog $channel).IsEnabled) {exit 84}
'events=done'; exit 0
"""


# Removes one directory, and only when it carries this attempt's secret marker.
CLEANUP = r"""$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'
$r=Join-Path $env:LOCALAPPDATA '<<ROOT>>'
"cleanup_utc=$([datetime]::UtcNow.ToString('o'))"
if (-not (Test-Path -LiteralPath $r)) {'cleanup=absent exists=False'; exit 0}
$dir=Get-Item -LiteralPath $r -Force
if ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'unexpected scratch reparse point'}
if ($dir.Parent.FullName -ne $env:LOCALAPPDATA -or $dir.Name -ne '<<ROOT>>') {throw 'unexpected path'}
$mark=Join-Path $r '.attempt-owner'
if (-not (Test-Path -LiteralPath $mark -PathType Leaf) -or ((Get-Item -Force -LiteralPath $mark).Attributes -band [IO.FileAttributes]::ReparsePoint) -or (Get-Content -LiteralPath $mark -Raw).Trim() -ne '<<TOKEN>>') {'cleanup=refused not_ours'; exit 86}
$active=@(Get-CimInstance Win32_Process | Where-Object {
    $_.ProcessId -ne $PID -and ($_.ExecutablePath -like "$r\*" -or $_.CommandLine -like "*$r\*")
})
if ($active.Count) { $active | Select-Object Name,ProcessId; "cleanup=refused active=$($active.Count)"; exit 89 }
$env:TMP="$r\tmp"
$env:TEMP=$env:TMP
Add-Type -TypeDefinition @'
using System.IO;
public static class ScratchCleanup {
    public static void Remove(string path) {
        var a=File.GetAttributes(path);
        bool directory=(a & FileAttributes.Directory)!=0;
        if ((a & FileAttributes.ReparsePoint)==0) {
            if (directory) {
                foreach (string child in Directory.EnumerateFileSystemEntries(path)) Remove(child);
            }
            if ((a & FileAttributes.ReadOnly)!=0) File.SetAttributes(path, a & ~FileAttributes.ReadOnly);
        }
        if (directory) Directory.Delete(path, false); else File.Delete(path);
    }
}
'@
[ScratchCleanup]::Remove($r)
"cleanup=removed exists=$(Test-Path -LiteralPath $r)"
if (Test-Path -LiteralPath $r) {exit 1}
exit 0
"""


def fill(template, **values):
    for key, value in values.items():
        template = template.replace(f"<<{key}>>", str(value))
    left = re.findall(r"<<[A-Z_]+>>", template)
    if left:
        raise ValueError(f"unfilled {left}")
    return template


def python_stage(code):  # pipe a Python body to the private environment's interpreter
    return "@'\n" + code + "\n'@ | & \"$r\\v\\Scripts\\python.exe\" -u -\nexit $LASTEXITCODE\n"


def loads_body(mode, want=None, versions=VERSIONS):
    return fill(LOADS, WANT=repr(GRAMMARS if want is None else want).replace(" ", ""), MODE=mode,
                PLACES=PLACES[mode], VERSIONS=repr(tuple(versions)), MISSING_EXIT=INSTALLED_UNAVAILABLE)


def script(name, state, host):
    """The exact text sent to the host for one stage."""
    root, token = state["root"], state["token"]
    pre = fill(PRE, ROOT=root)
    inside = pre + ENV + 'Set-Location "$r\\src"\n'
    if name == "gate":
        return fill(GATE, PREFIX=host["root_prefix"], AFTER=host["restart_after_utc"],
                    REG=host["expected_policy_registry"], SAC=host["expected_policy_state"])
    if name == "setup":
        return pre + fill(SETUP, TOKEN=token, ROOT=root, ENV=ENV, REPO=host["repo_url"], PACK=PACK)
    if name == "events":
        end = "[datetimeoffset]::Parse('" + state["window_end"] + "').LocalDateTime" if state.get("window_end") else "Get-Date"
        return fill(EVENTS, START=state["window_start"], END=end, ANCHOR=state["anchor"], STAMP=state["anchor_stamp"], DAY=INCIDENT_DATE)
    if name == "cleanup":
        return fill(CLEANUP, ROOT=root, TOKEN=token)
    body = {
        "dll-installed": lambda: python_stage(loads_body("INSTALLED")),
        "prefetch": lambda: python_stage(fill(PREFETCH, WANT=repr(GRAMMARS))),
        "dll-fresh": lambda: python_stage(loads_body("FRESH")),
        "smoke": lambda: SMOKE,
        "preflight": lambda: PREFLIGHT,
        "wheel": lambda: python_stage(WHEEL),
    }[name]()
    return inside + body


# ---------------------------------------------------------------- attempt files

def write_atomic(path, text):
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def save(adir, state):
    write_atomic(adir / "state.json", json.dumps(state, indent=1) + "\n")


def progress(adir, text):
    line = f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {text}"
    with (adir / "transcript.log").open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    print(line, file=sys.stderr, flush=True)


def read_log(adir, name):
    path = adir / f"{name}.log"
    return path.read_text(errors="replace").replace("\r\n", "\n") if path.exists() else ""


def encode():
    # Send the body on stdin so the fixed command fits the Windows command-line limit.
    wrapper = ("$ErrorActionPreference='Stop'; [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); "
               "$m=[IO.MemoryStream]::new([Convert]::FromBase64String([Console]::In.ReadToEnd().Trim())); "
               "$g=[IO.Compression.GZipStream]::new($m,[IO.Compression.CompressionMode]::Decompress); "
               "$s=[IO.StreamReader]::new($g); & ([ScriptBlock]::Create($s.ReadToEnd())); exit $LASTEXITCODE")
    return base64.b64encode(wrapper.encode("utf-16le")).decode()


def send(adir, host, name, text, seconds, log_name=None):
    """Run one script on the host. The script and its output are kept; a log is never overwritten."""
    log_name = log_name or name
    with (adir / f"{log_name}.ps1").open("x", encoding="utf-8") as f:
        f.write(text)
    command = encode()
    payload = base64.b64encode(gzip.compress(text.encode('utf-8')))
    if len(command) > MAX_COMMAND:
        raise RuntimeError(f"{name}: encoded command is {len(command)} characters (limit {MAX_COMMAND})")
    argv = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=20", "-o", "ServerAliveInterval=15",
            "-o", "ServerAliveCountMax=4", "--", host["ssh_alias"],
            "powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", command]
    with (adir / f"{log_name}.log").open("xb") as handle:
        try:
            code = subprocess.run(argv, input=payload, stdout=handle, stderr=subprocess.STDOUT,
                                  timeout=max(1, seconds)).returncode
        except subprocess.TimeoutExpired:
            code = 124
    if log_name == name:
        progress(adir, f"{name} exit {code}")
    else:
        print(f"{log_name} exit {code}", file=sys.stderr, flush=True)
    return code


def admit(host):
    """Hold the project's local lock for the life of this process, or defer."""
    path = pathlib.Path(os.path.expanduser(host["local_lock"]))
    info = path.parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        print(f"admission: {path.parent} is not a private directory of this user", file=sys.stderr)
        raise SystemExit(75)
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        os.close(fd)
        raise SystemExit(75)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("admission: another run of this project holds the local lock; deferred, nothing was sent",
              file=sys.stderr)
        raise SystemExit(75) from None
    return fd


# ---------------------------------------------------------------- judgement

def load_problems(text, mode, places):
    """Every expected (place, grammar) pair must appear once, loaded, with the issue's bytes."""
    status_field = r"(loaded|loadfail|mismatch|unavailable)"
    rows = re.findall(r"^LOAD (\S+) (\S+) (\S+) (\S+) (\S+) " + status_field + r"(?: (\S+))?$", text, re.M)
    expect = {(where, name) for where in places for name in GRAMMARS}
    seen, problems, unavailable = {}, [], []
    for row_mode, where, name, size, digest, status, extra in rows:
        key = (where, name)
        if row_mode != mode or key not in expect or key in seen:
            problems.append(f"unexpected or repeated result {row_mode} {where} {name}")
            continue
        seen[key] = (size, digest, status, extra)
    for where, name in sorted(expect):
        if (where, name) not in seen:
            unavailable.append(f"{where} {name}: no result")
            continue
        size, digest, status, extra = seen[(where, name)]
        if mode == "INSTALLED" and (size, digest, status, extra) == ("-", "-", "unavailable", ""):
            unavailable.append(f"{where} {name}: historical DLL unavailable")
        elif status == "loadfail":
            policy = " (application-control block)" if extra in ("4551", "1260") else ""
            problems.append(f"{where} {name}: load failed, WinError {extra}{policy}")
        elif status != "loaded":
            problems.append(f"{where} {name}: {status}")
        elif (size, digest) != (str(GRAMMARS[name][0]), GRAMMARS[name][1]):
            problems.append(f"{where} {name}: loaded bytes are not the issue's")
    if mode == "FRESH" and re.search(r"^loads_done FRESH bad [1-9]\d*\b", text, re.M):
        problems.append("fresh summary reports failed checks")
    if not re.search(rf"^loads_done {mode} bad 0$", text, re.M):
        unavailable.append("no clean summary line")
    return problems, unavailable


def prefetch_observations(text):
    """Independently record missing proof and contradictions, including in partial output."""
    rows = []
    def one(label):
        values = re.findall(rf"^{label} (.+)$", text, re.M)
        if len(values) != 1:
            rows.append(("gap", f"need one {label} record"))
            return ""
        return values[0]

    # Numeric/text records without a delimiter may be torn. Stage emitters end records with LF.
    text = "".join(line for line in text.splitlines(keepends=True) if line.endswith("\n"))
    for label, expected in (("cache_initial_files", "0"), ("exact_dll_set", str(TOTAL)),
                            ("prefetch_done", f"requested {TOTAL} dlls {TOTAL} oracle {TOTAL}")):
        value = one(label)
        if value and value != expected:
            rows.append(("failure", f"{label} differs from the required value"))
    try:
        manifest = json.loads(one("provenance"))
        if not all(re.fullmatch(r"[0-9a-f]{64}", manifest[key]) for key in ("manifest", "identity", "sha256")):
            raise ValueError
        if not all(manifest[key] for key in ("platform", "bundle_source", "manifest_source")):
            raise ValueError
        name, size, digest = one("prewarm_bundle").split()
        if ((int(size), digest) != (manifest["bytes"], manifest["sha256"]) or int(size) <= 0 or
                name != f"{manifest['platform']}-{digest}.tar.zst"):
            rows.append(("failure", "prewarm archive conflicts with platform bundle identity"))
    except (ValueError, TypeError, KeyError):
        rows.append(("gap", "incomplete archive provenance"))
    try:
        names = json.loads(one("languages"))
        if not isinstance(names, list) or not all(isinstance(n, str) and n.isidentifier() for n in names):
            raise ValueError
        expected = {f"tree_sitter_{n}.dll" for n in names}
        if len(expected) != TOTAL or len(names) != TOTAL:
            rows.append(("failure", "language set differs from the oracle"))
    except (ValueError, TypeError):
        expected = None
        rows.append(("gap", "missing language inventory"))
    recorded = re.findall(r"^DLL (\S+) (\d+) ([0-9a-f]{64})$", text, re.M)
    seen = set()
    incident = {f"tree_sitter_{g}.dll": pair for g, pair in GRAMMARS.items()}
    for name, size, sha in recorded:
        if name in seen or (expected is not None and name not in expected):
            rows.append(("failure", f"unexpected or duplicate DLL {name}"))
        if int(size) == 0 or (name in incident and (int(size), sha) != incident[name]):
            rows.append(("failure", f"DLL identity mismatch for {name}"))
        seen.add(name)
    if seen != expected:
        rows.append(("gap", "need the entire extracted inventory"))
    return rows


def event_fields(encoded):
    xml = base64.b64decode(encoded, validate=True).decode("utf-8")
    return {el.get("Name"): (el.text or "") for el in ET.fromstring(xml).iter() if el.tag.endswith("}Data") and el.get("Name")}


def event_path(value):
    path=ntpath.normcase(value)
    for prefix in ("\\\\?\\", "\\??\\"):
        if path.startswith(prefix):
            return path[len(prefix):]
    return path


def instant(stamp):
    value = datetime.fromisoformat(stamp)
    if value.utcoffset() is None:
        raise ValueError("timestamp needs a timezone")
    return value


def event_window(text, gate_start):
    headers = re.findall(r"^window_start=(\S+) window_end=(\S+) channel=(?:True|False)$", text, re.M)
    if len(headers) == 1:
        start, end = headers[0]
        try:
            if start == gate_start and instant(start) < instant(end):
                return start, end
        except ValueError:
            pass
    return None


def classify(text, root, window):
    """Sort Code Integrity events into this attempt's, other runs', audit-only and unreadable."""
    locations = re.search(r"^locations=(.+)$", text, re.M)
    try:
        bases = [ntpath.normcase(p) for p in json.loads(locations[1])]
        assert len(bases) == 2 and ntpath.isabs(bases[0]) and bases[1].startswith(chr(92)+"device"+chr(92))
    except (TypeError, ValueError, AssertionError):
        bases = []
    span = re.search(r"^window_start=(\S+) window_end=(\S+) channel=True$", text, re.M)
    out = dict(channel_enabled=bool(span), declared_window=None, declared_history=None, window_lines=0,
               history_lines=0, enforced_ours=0, enforced_other=0, audit_in_window=0,
               unclassified=int(not bases), history_enforced_incident_identified=0, history_audit=0,
               history_other=0)
    roots = [ntpath.join(b, root.lower()) + "\\" for b in bases] if isinstance(root, str) and root else []
    installed = {ntpath.join(b,"tree-sitter-language-pack","v"+v,"libs","tree_sitter_"+g+".dll"):g
                 for b in bases for v in VERSIONS for g in GRAMMARS}
    for key, label in (("declared_window", "events_in_window"), ("declared_history", "history_matches")):
        found = re.search(rf"^{label}=(\d+)$", text, re.M)
        out[key] = int(found[1]) if found else None
    for line in re.findall(r"^EVENT .*$", text, re.M):
        parts = line.split(" ")
        kind = parts[1] if len(parts) > 1 else ""
        if kind in ("window", "history"):
            out[f"{kind}_lines"] += 1
        try:
            _, kind, event_id, when, encoded = parts
            fields = event_fields(encoded)
            file_name = event_path(fields.get("File Name") or fields.get("FileName") or "")
            process = event_path(fields.get("Process Name") or fields.get("ProcessName") or "")
            assert ntpath.isabs(file_name) or file_name.startswith("\\device\\")
            assert kind in ("window", "history") and event_id in ("3076", "3077")
            stamp = instant(when)
            if kind == "window":
                assert window and instant(window[0]) <= stamp <= instant(window[1])
        except Exception:
            out["unclassified"] += 1
            continue
        grammar = installed.get(file_name)
        own_process = any(process.startswith(prefix) for prefix in roots)
        own_file = any(file_name.startswith(prefix) for prefix in roots)
        flat = fields.get("SHA256 Flat Hash", "").lower()
        if kind == "window":
            if event_id == "3076":
                out["audit_in_window"] += 1
            elif own_file or (grammar and own_process):
                out["enforced_ours"] += 1
            elif grammar:
                # A shared/base interpreter or a bare image name can belong to this run.
                # The private venv path of a distinct attempt identifies a foreign loader.
                foreign = any(re.fullmatch(
                    re.escape(b + "\\chunker-623-") + r"[0-9a-f]{12}\\v\\scripts\\python\.exe", process
                ) for b in bases)
                out["enforced_other" if foreign else "unclassified"] += 1
            else:
                out["enforced_other"] += 1
            continue
        matched = grammar and flat == GRAMMARS[grammar][1]
        rule = fields.get("RuleId") or fields.get("RuleID") or fields.get("RuleName")
        policy = fields.get("PolicyGUID") or fields.get("PolicyID")
        if event_id == "3076":
            out["history_audit"] += 1
        elif stamp.astimezone(timezone.utc).date().isoformat() == INCIDENT_DATE and matched and rule and policy and fields.get("PolicyName"):
            out["history_enforced_incident_identified"] += 1
        else:
            out["history_other"] += 1
    return out


def runner_failed(name, text):
    if name not in ("smoke", "preflight"):
        return False
    return bool(re.search(
        r"^(?:[^\r\n]+\.py::[^\r\n]+ (?:FAILED|ERROR)[ \t]*(?:\[[ \t]*\d{0,3}(?:%\]?)?)?[ \t]*$|"
        r"FAILED |(?:_+ )?ERROR (?:at |collecting |[^ ]+\.py\b)|INTERNALERROR>|"
        r"(?:=+ )?(?:\d+ [a-z]+, )*[1-9]\d* (?:failed|errors?)\b|collected .* / [1-9]\d* errors?\b)",
        text, re.M,
    ))


def installed_unavailable(name, code):
    return name == "dll-installed" and code == INSTALLED_UNAVAILABLE


# ---------------------------------------------------------------- observations and verdict

class Observation(NamedTuple):
    kind: str  # failure, stop, gap or positive
    stage: str
    detail: str


REQUIRED = frozenset([*ORDER, "lock", "state"])


def decide(observations):
    """One ordered table for every completion path. Receipt order cannot change the answer."""
    kinds, positive = set(), set()
    for obs in observations:
        kinds.add(obs.kind)
        if obs.kind == "positive":
            positive.add(obs.stage)
    for word, matches in (
        ("FAIL", "failure" in kinds),
        ("STOP", "stop" in kinds),
        ("UNVERIFIED", "gap" in kinds or not REQUIRED <= positive),
        ("PASS", REQUIRED <= positive),
    ):
        if matches:
            return word
    raise AssertionError("incomplete decision table")


SMOKE_TOTAL = re.compile(
    r"^(?:=+ )?(?P<counts>\d+ [a-z]+(?:, \d+ [a-z]+)*|no tests ran) in "
    r"\d+(?:\.\d+)?s(?: \(\d+:\d\d:\d\d\))?(?: =+)?$", re.M
)


def exit_observation(name, code, source, valid):
    if code == 0:
        return []
    kind = "gap"
    note = INFRA.get(code) or MEANING.get(code) or source
    if name == "gate" and code == 80 and valid:
        kind, note = "stop", "no restart since the recorded instant"
    elif installed_unavailable(name, code):
        note = "historical DLL evidence unavailable"
    elif name in PRODUCT and code > 0 and code not in INFRA:
        kind = "failure"
    return [Observation(kind, name, f"exit {code} ({note})")]


def stage_evidence(name, text, state, gate_text, facts):
    """Decode what is present, even in an unreceipted log. Absent proof is a gap."""
    rows = []

    def note(kind, detail):
        rows.append(Observation(kind, name, detail))

    def require(pattern):
        match = re.search(pattern, text, re.M)
        if not match:
            note("gap", f"output lacks /{pattern}/")
        return match

    events = None
    if name == "gate":
        stamp = require(r"^utc=(\S+) ")
        if stamp:
            try:
                start = instant(stamp[1])
                facts["CHECK_DATE"] = start.astimezone(timezone.utc).date().isoformat()
            except ValueError:
                note("gap", "gate timestamp needs a timezone-aware instant")
        require(r"^channel=True channelRead=1$")
        anchor = require(r"^anchor=(\d+) (\S+)$")
        require(r"^gate=ok$")
        if stamp and anchor and (stamp[1], *anchor.groups()) != (
                state.get("window_start"), state.get("anchor"), state.get("anchor_stamp")):
            note("gap", "state does not bind the gate start and bookmark")
    elif name == "setup":
        root = state.get("root")
        if isinstance(root, str):
            require(rf"^root_created={re.escape(root)}$")
        for key in ("pack_version", "locked_pack"):
            versions = re.findall(rf"^{key} ([^\n]*)\n", text, re.M)
            if versions != [PACK]:
                if any(version != PACK for version in versions):
                    note("failure", f"{key} differs from the incident pack")
                else:
                    note("gap", f"need one complete {key} record")
        python = require(r"^Python (3\.14\.\d+)\b")
        if python:
            facts["PYTHON_VERSION"] = python[1]
        if any(version != "3.14" for version in re.findall(r"^Python (\d+\.\d+)\.\d+\b", text, re.M)):
            note("failure", "candidate interpreter differs from Python 3.14")
        commits = re.findall(r"^[0-9a-f]{40}$", text, re.M)
        if len(set(commits)) > 1:
            note("failure", "HEAD differs from origin/main")
        elif len(commits) != 2:
            note("gap", "need both candidate commit records")
        else:
            facts["COMMIT"] = commits[0]
            facts["COMMIT_SHORT"] = commits[0][:8]
    elif name == "prefetch":
        for kind, detail in prefetch_observations(text):
            note(kind, detail)
    elif name in ("dll-installed", "dll-fresh"):
        mode, places = ("INSTALLED", VERSIONS) if name == "dll-installed" else ("FRESH", ("fresh",))
        problems, missing = load_problems(text, mode, places)
        for problem in problems:
            note("failure", problem)
        for gap in missing:
            note("gap", gap)
    elif name in ("smoke", "preflight"):
        if runner_failed(name, text):
            note("failure", "runner reported a failure")
        if name == "smoke":
            if re.search(r"^[^\n]+\.py::[^\n]+ SKIPPED(?: \([^\n]*\))?[ \t]*(?:\[ *\d+%\])?[ \t]*$", text, re.M):
                note("failure", "smoke runner reported a skipped node")
            for summary in SMOKE_TOTAL.finditer(text):
                counts = {label: int(n) for n, label in re.findall(r"(\d+) ([a-z]+)", summary["counts"])}
                if counts.get("skipped", 0) or not counts.get("passed", 0):
                    note("failure", "complete smoke summary reports skips or zero passes")
            last = SMOKE_SUMMARY.fullmatch(text.rstrip().rsplit("\n", 1)[-1].strip())
            if last:
                facts["SMOKE_PASSED"] = last[1]
            else:
                note("gap", "need final positive zero-skip smoke summary")
        else:
            summary = require(r"^(\d+ passed(?:, \d+ skipped)?)(?:, \d+ warnings?)? in [\d.]+s")
            if summary:
                facts["PREFLIGHT_SUMMARY"] = summary[1]
    elif name == "wheel":
        wheel = require(r"^wheel_checks_ok (treesitter_chunker-[A-Za-z0-9._+-]+\.whl) ([0-9a-f]{64})$")
        if wheel:
            facts["WHEEL_NAME"], facts["WHEEL_SHA256"] = wheel.groups()
    elif name == "events":
        require(r"^anchor_retained=1$")
        require(r"^events=done$")
        gate = re.search(r"^utc=(\S+) ", gate_text, re.M)
        window = event_window(text, gate[1]) if gate else None
        events = classify(text, state.get("root"), window)
        if events["enforced_ours"]:
            note("failure", "Code Integrity enforcement attributed to this attempt")
        if not window or window != (state.get("window_start"), state.get("window_end")):
            note("gap", "need the original gate start and a later timezone-aware end")
        if not events["channel_enabled"] or events["unclassified"]:
            note("gap", "disabled channel or unclassified event")
        for key in ("window", "history"):
            if events[f"declared_{key}"] != events[f"{key}_lines"]:
                note("gap", f"{key} events do not match the declared count")
        facts["CRITERION_1"] = (
            "An enforcement event for one of these files from September 2026 is retained. "
            "Its details are held privately for the owner." if events["history_enforced_incident_identified"] else
            "No identifying evidence was established for the September incident in this query."
        )
    elif name == "cleanup":
        require(r"^cleanup=removed exists=False$")
    if name in ("prefetch", "dll-installed", "dll-fresh", "wheel") and re.search(
            r"^(?:AssertionError\b|subprocess\.CalledProcessError: .* returned non-zero exit status \d+)", text, re.M):
        note("failure", "stage reported an assertion or failed command")
    return rows, events


def read_state(adir):
    try:
        state = json.loads((adir / "state.json").read_bytes())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def collect(adir, state, lock_proof):
    observations = [lock_proof]
    exits = state.get("exits")
    stages = state.get("stages")
    identity = state.get("attempt")
    if (isinstance(exits, dict) and isinstance(stages, dict) and
            all(isinstance(state.get(k), str) and state[k] for k in ("attempt", "root", "token", "host"))):
        observations.append(Observation("positive", "state", "recorded attempt identity"))
    else:
        bootstrap = {"state.json.tmp", "verdict.txt", "verdict.txt.tmp", "reasons.txt", "reasons.txt.tmp"}
        predispatch = not (adir / "state.json").exists() and all(
            p.name in bootstrap and stat.S_ISREG(p.lstat().st_mode) for p in adir.iterdir())
        reason = ("before first state write; no stage was dispatched" if predispatch else
                  "attempt state incomplete; dispatch cannot be excluded")
        observations.append(Observation("gap", "state", reason))
    exits = exits if isinstance(exits, dict) else {}
    stages = stages if isinstance(stages, dict) else {}
    # Read each original log once. Digest and parse the same bytes. Supplements and
    # unrenamed state temporaries never authorize a successful stage or a stop.
    logs = {}
    for name in [*ORDER, "transcript"]:
        try:
            logs[name] = (adir / (name + ".log")).read_bytes()
        except OSError:
            logs[name] = None
    texts = {name: (data or b"").decode("utf-8", "replace").replace("\r\n", "\n") for name, data in logs.items()}
    reported = re.findall(r"^\S+ (\S+) exit (-?\d+)$", texts["transcript"], re.M)
    facts, events = {}, None
    for name in ORDER:
        receipt = stages.get(name)
        bound = (isinstance(receipt, dict) and isinstance(identity, str) and
                 receipt.get("attempt") == identity and receipt.get("stage") == name)
        rc = exits.get(name)
        valid = (bound and type(rc) is int and type(receipt.get("exit")) is int and logs[name] is not None and
                 receipt == dict(attempt=identity, stage=name, exit=rc, log_sha256=hashlib.sha256(logs[name]).hexdigest()))
        rows = []
        if not valid:
            rows.append(Observation("gap", name, "missing or invalid attempt receipt"))
        codes = {int(value) for stage, value in reported if stage == name}
        if type(rc) is int:
            codes.add(rc)
        if bound and type(receipt.get("exit")) is int:
            codes.add(receipt["exit"])
        for code in sorted(codes):
            rows.extend(exit_observation(name, code, "recorded status", valid and code == rc))
        if len(codes) > 1:
            rows.append(Observation("gap", name, "recorded exit statuses disagree"))
        if logs[name] is not None:
            evidence, classification = stage_evidence(name, texts[name], state, texts["gate"], facts)
            rows.extend(evidence)
            if classification is not None:
                events = classification
        if valid and rc == 0 and not rows:
            rows.append(Observation("positive", name, "validated exit, digest and required output"))
        observations.extend(rows)
    return observations, facts, events


def judge(adir, lock_proof):
    observations, facts, events = collect(adir, read_state(adir), lock_proof)
    reasons = [f"{row.stage}: {row.detail}" for row in observations if row.kind != "positive"]
    return decide(observations), reasons, facts, events


# ---------------------------------------------------------------- modes

def run(adir, host, proof):
    os.mkdir(adir, 0o700)  # exclusive: an existing directory is never reused
    state = {"host": host["ssh_alias"], "grant": host["grant"], "attempt": secrets.token_hex(8), "root": host["root_prefix"] + secrets.token_hex(6),
             "token": secrets.token_hex(16), "launch_registered": True, "local_lock": str(pathlib.Path(host["local_lock"]).expanduser().absolute()),
             "exits": {}, "stages": {}}
    save(adir, state)
    write_atomic(adir / "verdict.txt", "PROVISIONAL\n")
    end = time.monotonic() + host.get("deadline_seconds", 1800)

    def stage(name):
        remaining = int(end - time.monotonic())
        if remaining <= 0:
            with (adir / (name + ".log")).open("x", encoding="utf-8") as log:
                log.write("controller deadline expired before dispatch\n")
            code = 124
        else:
            code = send(adir, host, name, script(name, state, host), min(CAP[name],remaining))
        state["stages"][name] = dict(attempt=state["attempt"],stage=name,exit=code,
                                     log_sha256=hashlib.sha256((adir/(name+".log")).read_bytes()).hexdigest())
        state["exits"][name] = code
        if name == "events":
            window = event_window(read_log(adir, name), state["window_start"])
            if window:
                state["window_end"] = window[1]
        save(adir, state)
        return code

    code = stage("gate")
    if code == 0 and re.search(r"^channel=True channelRead=1$",read_log(adir,"gate"),re.M):
        start = re.search(r"^utc=(\S+)", read_log(adir, "gate"), re.M)
        match = re.search(r"^anchor=(\d+) (\S+)$", read_log(adir, "gate"), re.M)
        if start and match:
            state["window_start"] = start[1]
            state["anchor"], state["anchor_stamp"] = match.groups()
            save(adir, state)
            for name in PRODUCT:
                code = stage(name)
                if code or (name=="prefetch" and prefetch_observations(read_log(adir,name))):
                    break
            created = bool(re.search(rf"^root_created={re.escape(state['root'])}$", read_log(adir, "setup"), re.M))
            if created and code not in (124, 255):  # the host answers and a root of ours exists
                if stage("events") not in (124,255):
                    stage("cleanup")
            elif created:
                progress(adir, "the root may remain on the host; once it answers, run the cleanup mode")
    return finalize(adir, proof)


def record_result(adir, proof):
    word, reasons, facts, events = judge(adir, proof)
    if events is not None:
        write_atomic(adir / "events-summary.json", json.dumps(events, indent=1) + "\n")
    if word == "PASS":
        write_atomic(adir / "public-fields.json", json.dumps(facts, indent=1) + "\n")
    else:
        (adir / "public-fields.json").unlink(missing_ok=True)  # a killed PASS writer may have staged these
    write_atomic(adir / "reasons.txt", "\n".join(reasons or ["every stage exited 0 and showed its required output"]) + "\n")
    # Commit last under the original lock. Readers require this terminal word
    # before using the reasons or any other derived files.
    write_atomic(adir / "verdict.txt", word + "\n")
    print(word)
    return EXIT[word]


def launch_record(adir, lock_path, fd):
    """An exclusive private launcher record binds even an empty attempt to this lock inode."""
    key = hashlib.sha256(os.fsencode(adir)).hexdigest()
    entry = lock_path.with_name(f"{lock_path.name}.{key}.launch")
    info = os.fstat(fd)
    binding = json.dumps([str(adir), str(lock_path), info.st_dev, info.st_ino]) + "\n"
    return entry, binding


def finalize(adir, proof):
    """All writers have exited and the launcher lock is held. Last rename commits the result."""
    verdict = adir / "verdict.txt"
    word = verdict.read_text().strip() if verdict.exists() else "PROVISIONAL"
    if word in EXIT:
        print(word)
        return EXIT[word]
    if word != "PROVISIONAL":
        return 64
    return record_result(adir, proof)


def recovery(adir, host, stage):
    """The caller holds the launch lock; supplements never enter original observations."""
    verdict = adir / "verdict.txt"
    state = read_state(adir)
    if not verdict.exists() or verdict.read_text().strip() not in EXIT:
        return 64
    if (state.get("host") != host["ssh_alias"] or not state.get("root") or not state.get("token")
            or not isinstance(state.get("exits"), dict) or state["exits"].get("setup") == 87):
        return 64
    if stage == "events" and not state.get("window_end"):
        return 64
    label = stage + ".supplement-" + secrets.token_hex(6)
    rc = send(adir, host, stage, script(stage, state, host), CAP[stage], log_name=label)
    write_atomic(adir / (label + ".json"),json.dumps(dict(attempt=state["attempt"],exit=rc))+"\n")
    return rc


def fill_public(adir, files, proof):
    if (adir / "verdict.txt").read_text().strip() != "PASS":
        print("refused: this attempt is not a PASS", file=sys.stderr)
        return 64
    word, _, fields, _ = judge(adir, proof)
    if word != "PASS" or fields != json.loads((adir/"public-fields.json").read_text()):
        return 64
    for name in files:
        path = pathlib.Path(name)
        text = path.read_text(encoding="utf-8")
        for key, value in fields.items():
            text = text.replace(f"<{key}>", value)
        left = sorted(set(re.findall(r"<[A-Z][A-Z0-9_]*>", text)))
        if left:
            print(f"{name}: unfilled {left}", file=sys.stderr)
            return 64
        path.write_text(text, encoding="utf-8")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["run", "finalize", "cleanup", "events", "fill"])
    parser.add_argument("--attempt", required=True, type=pathlib.Path)
    parser.add_argument("--host")
    parser.add_argument("--after")
    parser.add_argument("--expected-state")
    parser.add_argument("--expected-registry")
    parser.add_argument("--lock")
    parser.add_argument("--grant", help="active destination-wide reservation reference, obtained from the coordinator")
    parser.add_argument("files", nargs="*")
    args = parser.parse_intermixed_args(argv)
    if sys.flags.optimize:
        parser.error("assertions must be enabled")
    os.umask(0o077)
    adir = args.attempt.resolve()
    local = args.mode in ("finalize", "fill")
    if not local and not (args.grant or "").strip():
        return 75
    if not local and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", args.host or ""):
        return 64
    # State can supply a lock path for existing attempts. The launcher supplies
    # --lock when initialization may be incomplete. Read authoritative state only under lock.
    candidate = args.lock or (read_state(adir).get("local_lock") if local else None)
    if not isinstance(candidate, str) or not candidate:
        return 64 if local else 75
    lock_path = pathlib.Path(candidate).expanduser().absolute()
    host = dict(ssh_alias=args.host, grant=args.grant, local_lock=str(lock_path), root_prefix="chunker-623-",
                repo_url="https://github.com/Consiliency/treesitter-chunker.git")
    if args.mode == "run":
        if not re.fullmatch(r"[A-Za-z]+",args.expected_state or "") or not re.fullmatch(r"[0-9]+",args.expected_registry or ""):
            return 64
        try:
            when = instant(args.after)
        except (ValueError, TypeError):
            return 64
        host.update(restart_after_utc=when.astimezone(timezone.utc).isoformat(),
                    expected_policy_state=args.expected_state,expected_policy_registry=args.expected_registry)
    with os.fdopen(admit(host), "r+b") as held:
        entry, binding = launch_record(adir, lock_path, held.fileno())
        proof = Observation("positive", "lock", "held original project lock")
        if args.mode == "run":
            if adir.exists():
                return 64
            try:
                with entry.open("x", encoding="utf-8") as writer:
                    writer.write(binding)
                    writer.flush()
                    os.fsync(writer.fileno())
            except FileExistsError:
                return 64
            return run(adir, host, proof)
        if not adir.is_dir():
            return 64
        state = read_state(adir)
        if entry.exists():
            if entry.read_text(encoding="utf-8") != binding:
                return 64
        elif state.get("launch_registered") or state.get("local_lock") != str(lock_path):
            return 64  # older initialized attempts bind the original lock in their state
        if state.get("local_lock", str(lock_path)) != str(lock_path):
            return 64
        if args.mode == "finalize":
            return finalize(adir, proof)
        if args.mode == "fill":
            return fill_public(adir, args.files, proof)
        return recovery(adir, host, args.mode)


if __name__ == "__main__":
    sys.exit(main())
````

### Appendix file `offline.py`

````python
#!/usr/bin/env python3
"""Offline proof for controller.py and for the gate block in the plan. Nothing leaves this machine.

  offline.py [--expect NAME=VERDICT ...]

The SSH transport is replaced by a stub that decodes each command and answers
with synthetic output. Every scenario states the verdict and the stages it
must produce. Any difference makes this command exit 1. --expect overrides one
expectation, to show that a wrong expectation is caught.
"""
import argparse
import base64
import contextlib
import fcntl
import gzip
import multiprocessing
import signal
import ntpath
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import types

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import controller as c  # noqa: E402

def fixture_instants():
    from datetime import datetime,timezone
    parts = {'@time_1_1_0_0@': (1, 1, 0, 0), '@time_9_1_12_0@': (9, 1, 12, 0), '@time_9_19_12_0@': (9, 19, 12, 0), '@time_11_10_12_0@': (11, 10, 12, 0), '@time_12_5_9_0@': (12, 5, 9, 0), '@time_12_5_9_59@': (12, 5, 9, 59), '@time_12_5_10_0@': (12, 5, 10, 0), '@time_12_5_10_1@': (12, 5, 10, 1), '@time_12_5_10_3@': (12, 5, 10, 3), '@time_12_5_10_7@': (12, 5, 10, 7)}
    return {key:datetime(2026,*value,tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.0000000Z")
            for key,value in parts.items()}

TIMES=fixture_instants()
SHA = "ab" * 20
WHEEL = "treesitter_chunker-8.0.0-py3-none-any.whl " + "cd" * 32
HEAD = "utc=@time_12_5_10_1@ host=STUB freeGiB=9.1 commitGiB=12.5 cpu=7 diskGiB=800\r\n"
NS = "http://schemas.microsoft.com/win/2004/08/events/event"
ROC = c.GRAMMARS["roc"][1]


def decode(argv, payload):
    wrapper = base64.b64decode(argv[-1]).decode("utf-16le")
    assert "[Console]::In.ReadToEnd()" in wrapper
    return gzip.decompress(base64.b64decode(payload,validate=True)).decode()


def loads(mode, places, status=None):
    status = status or {}
    lines = []
    for where in places:
        for name, (size, digest) in c.GRAMMARS.items():
            lines.append(f"LOAD {mode} {where} {name} " + status.get((where, name), f"{size} {digest} loaded"))
    return HEAD + "\r\n".join(lines) + f"\r\nloads_done {mode} bad {len(status)}\r\n"


def event(kind, event_id, when, **data):
    fields = "".join(f"<Data Name='{key.replace('_', ' ')}'>{value}</Data>" for key, value in data.items())
    xml = f"<Event xmlns='{NS}'><System><EventID>{event_id}</EventID></System><EventData>{fields}</EventData></Event>"
    return f"EVENT {kind} {event_id} {when} {base64.b64encode(xml.encode()).decode()}"


DOS = r"X:\fixture"
NT = r"\Device\MockVolume\fixture"
INSTALLED = ntpath.join(NT,"tree-sitter-language-pack","v1.20.0","libs","tree_sitter_roc.dll")

def events(window=(), history=(), declared=None):
    return ("window_start=@time_12_5_10_0@ window_end=@time_12_5_10_7@ channel=True\r\n"
            "anchor_retained=1\r\n" + "locations=" + json.dumps([DOS,NT]) + "\r\n"
            f"events_in_window={len(window) if declared is None else declared}\r\n" + "".join(e + "\r\n" for e in window)
            + f"history_matches={len(history)}\r\n" + "".join(e + "\r\n" for e in history)
            + "events=done\r\n")


def inventory():
    names = list(c.GRAMMARS) + [f"fixture{i}" for i in range(367)]
    sha = "ef" * 32
    meta = dict(manifest="ab"*32,identity="12"*32,sha256=sha,platform="windows-x86_64",bytes=22000000,
                manifest_source="https://fixture.invalid/manifest",bundle_source="https://fixture.invalid/bundle")
    rows = []
    for name in names:
        size,digest = c.GRAMMARS.get(name,(1,"00"*32))
        rows.append(f"DLL tree_sitter_{name}.dll {size} {digest}")
    return (HEAD + "cache_initial_files 0\r\n" + f"prewarm_bundle windows-x86_64-{sha}.tar.zst 22000000 {sha}\r\n"
            + "exact_dll_set 371\r\nprovenance " + json.dumps(meta) + "\r\nlanguages " + json.dumps(names)
            + "\r\n" + "\r\n".join(rows) + "\r\nprefetch_done requested 371 dlls 371 oracle 371\r\n")


def good(stage, root):
    return {
        "gate": ("utc=@time_12_5_10_0@ host=STUB build=1 boot=@time_12_5_9_0@ freeGiB=9.1 "
                 "commitGiB=12.5 cpu=7 diskGiB=800\r\nsac=Fixture sacRegistry=7 codeIntegrity=7 userMode=7 busy=0 otherRoots=0\r\n"
                 "anchor=123 @time_12_5_9_59@\r\nchannel=True channelRead=1\r\ngate=ok\r\n"),
        "setup": HEAD + f"root_created={root}\r\nCloning into 'src'...\r\n{SHA}\r\n{SHA}\r\nuv 0.0.0\r\n"
                        "Python 3.14.10 (stub)\r\npack_version 1.20.0\r\nlocked_pack 1.20.0\r\n",
        "dll-installed": loads("INSTALLED", c.VERSIONS),
        "prefetch": inventory(),
        "dll-fresh": loads("FRESH", ("fresh",)),
        "smoke": HEAD + "tests/test_language_smoke.py::test_x PASSED\r\n"
                 "============================ 384 passed in 45.46s =============================\r\n",
        "preflight": HEAD + "....\r\n269 passed, 21 skipped in 58.69s\r\n",
        "wheel": HEAD + f"wheel {WHEEL}\r\nCOMMAND pip check\r\nwheel_checks_ok {WHEEL}\r\n",
        "events": events(),
        "cleanup": "cleanup_utc=@time_12_5_10_7@\r\ncleanup=removed exists=False\r\n",
    }[stage]


def rep(old, new):
    def change(text, root):
        assert old in text, old
        return text.replace(old, new)
    return change


def const(text):
    return lambda _text, root: text.replace("ROOT", root)


class Stub:
    """Stands in for the controller's subprocess module. It can only record and answer."""
    DEVNULL = STDOUT = None
    TimeoutExpired = subprocess.TimeoutExpired

    def __init__(self, over):
        self.over, self.calls, self.longest = over, [], 0

    def run(self, argv, input=None, stdout=None, stderr=None, timeout=None):
        assert argv[0] == "ssh" and "offline-stub" in argv and timeout and timeout > 0, argv[:9]
        log = pathlib.Path(stdout.name)
        text = decode(argv,input)
        assert log.with_suffix(".ps1").read_text() == text and "<<" not in text.replace("<<\\x27", "")
        if log.stem == "preflight":
            assert "--color=no -o verbosity_test_cases=2" in text
        self.longest = max(self.longest, len(argv[-1]))
        if log.stem.startswith("events.supplement-"):
            state=json.loads((log.parent/"state.json").read_text())
            assert state["window_start"] in text and state["window_end"] in text
        self.calls.append(log.stem)
        root = json.loads((log.parent / "state.json").read_text())["root"]
        action = self.over.get(log.stem)
        if action == "timeout":
            raise self.TimeoutExpired(argv, timeout)
        if action == "interrupt":
            raise KeyboardInterrupt
        code, out = 0, good(log.stem.split(".")[0], root)
        if action:
            code, out = action[0], action[1](out, root)
        for key,value in TIMES.items(): out=out.replace(key,value)
        stdout.write(out.encode())
        if code == "interrupt":
            stdout.flush()
            raise KeyboardInterrupt
        return types.SimpleNamespace(returncode=code)


def attempt(adir, host_file, over, mode="run", extra=()):
    stub = Stub(over)
    c.subprocess = stub
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        try:
            params=["--lock", str(host_file), *extra] if mode == "finalize" else ["--host","offline-stub","--after",TIMES["@time_1_1_0_0@"],"--expected-state","Fixture",
                    "--expected-registry","7","--grant","fixture-grant","--lock",str(host_file), *extra]
            code = c.main([mode, "--attempt", str(adir), *params])
        except SystemExit as stop:
            code = stop.code
        except KeyboardInterrupt:
            code = "killed"
    verdict = (adir / "verdict.txt").read_text().strip() if (adir / "verdict.txt").exists() else None
    return code, verdict, stub


ALL = ["gate", "setup", "prefetch", "dll-installed", "dll-fresh", "smoke", "preflight", "wheel", "events", "cleanup"]
UNTIL = lambda name: ALL[:ALL.index(name) + 1]  # noqa: E731
STOPPED = lambda name: UNTIL(name) + ["events", "cleanup"]  # noqa: E731
def OURS(root):
    return ntpath.join(NT,root,"pack","tree-sitter-language-pack","v1.20.0","libs","tree_sitter_roc.dll")
ELSEWHERE = ntpath.join(NT,"other-run","libs","tree_sitter_roc.dll")
POLICY = {"PolicyName":"Fixture", "PolicyID":"fixture-policy", "RuleID":"fixture-rule","SHA256_Flat_Hash":ROC}


def window_event(event_id, file_name=None, process=None, **data):
    def change(_text, root):
        name = OURS(root) if file_name is None else file_name
        foreign_root = "chunker-623-" + ("1" * 12 if root.endswith("0" * 12) else "0" * 12)
        return events(window=[event("window", event_id, "@time_12_5_10_3@", File_Name=name,
                                    Process_Name=process if process is not None else ntpath.join(
                                        NT, foreign_root, "v", "Scripts", "python.exe"), **data)])
    return change


def history_events(*rows):
    return lambda _text, root: events(history=[event("history", event_id, when, File_Name=INSTALLED, **data)
                                               for event_id, when, data in rows])


# name: (overrides by log name, expected verdict, expected stage list, source finding)
SCENARIOS = {
    "pass": ({}, "PASS", ALL, "baseline"),
    "not_restarted": ({"gate": (80, rep("gate=ok", "gate=not_restarted"))}, "STOP", ["gate"], "baseline"),
    "gate_capacity": ({"gate": (83, rep("gate=ok", "gate=capacity"))}, "UNVERIFIED", ["gate"], "B9"),
    "gate_channel_off": ({"gate": (84, rep("channel=True", "channel=False"))}, "UNVERIFIED", ["gate"], "A6"),
    "gate_channel_off_but_exit0": ({"gate": (0, rep("channel=True", "channel=False"))}, "UNVERIFIED", ["gate"], "A6 false PASS"),
    "gate_busy": ({"gate": (88, rep("gate=ok", "gate=busy"))}, "UNVERIFIED", ["gate"], "A7"),
    "policy_state_changed": ({"gate": (81, rep("gate=ok", "gate=policy_state"))}, "UNVERIFIED", ["gate"], "baseline"),
    "setup_collision": ({"setup": (87, const(HEAD + "setup=collision\r\n"))}, "UNVERIFIED", ["gate", "setup"], "A7 false cleanup"),
    "setup_pack_moved": ({"setup": (85, rep("pack_version 1.20.0", "pack_version 1.20.1\r\nsetup=pack_version"))},
                         "FAIL", STOPPED("setup"), "A4 B4"),
    "installed_absent_exit0": ({"dll-installed": (0, const(loads("INSTALLED", c.VERSIONS, {
        (v, g): "- - unavailable" for v in c.VERSIONS for g in c.GRAMMARS}).replace("bad 8", "bad 0")))},
        "UNVERIFIED", ALL, "RC1 explicit unavailable rows despite zero exit"),
    "installed_one_pair_missing_exit0": ({"dll-installed": (0,rep(f"LOAD INSTALLED 1.17.0 roc 1304576 {ROC} loaded", "absent"))}, "UNVERIFIED", ALL, "RC1 missing receipt row"),
    "installed_one_version_absent": ({"dll-installed": (90, const(loads("INSTALLED", c.VERSIONS, {
        ("1.17.0", g): "- - unavailable" for g in c.GRAMMARS})))}, "UNVERIFIED", STOPPED("dll-installed"), "RC1"),
    "installed_changed_copy": ({"dll-installed": (1, const(loads("INSTALLED", c.VERSIONS, {
        ("1.20.0", "rtf"): "146432 " + "11" * 32 + " mismatch"})))}, "FAIL", STOPPED("dll-installed"), "A4"),
    "installed_missing_and_mismatch": ({"dll-installed": (90, const(loads("INSTALLED", c.VERSIONS, {
        ("1.17.0", "teal"): "- - unavailable", ("1.20.0", "rtf"): "146432 " + "11"*32 + " mismatch"})))},
        "FAIL", STOPPED("dll-installed"), "RC1 changed bytes override even a missing-only exit"),
    "installed_loader_denied": ({"dll-installed": (1, const(loads("INSTALLED", c.VERSIONS, {
        ("1.20.0", "roc"): f"1304576 {ROC} loadfail 4551"})))}, "FAIL", STOPPED("dll-installed"), "RC1"),
    "extracted_row_lost": ({"prefetch":(0,rep("DLL tree_sitter_fixture1.dll","absent"))},"UNVERIFIED",STOPPED("prefetch"),"A4 missing inventory row"),
    "prefetch_short": ({"prefetch": (1, rep("dlls 371", "dlls 370"))}, "FAIL", STOPPED("prefetch"), "baseline"),
    "prefetch_without_prewarm": ({"prefetch": (0, rep("prewarm_bundle", "bundle_not_verified"))}, "UNVERIFIED", STOPPED("prefetch"), "A4 missing prewarm record"),
    "fresh_changed_bytes": ({"dll-fresh": (1, const(loads("FRESH", ("fresh",), {
        ("fresh", "roc"): "1304576 " + "22" * 32 + " mismatch"})))}, "FAIL", STOPPED("dll-fresh"), "A4"),
    "fresh_policy_block": ({"dll-fresh": (1, const(loads("FRESH", ("fresh",), {
        ("fresh", "roc"): f"1304576 {ROC} loadfail 4551"})))}, "FAIL", STOPPED("dll-fresh"), "baseline"),
    "smoke_fail": ({"smoke": (1, rep("384 passed in", "1 failed, 383 passed in"))}, "FAIL", STOPPED("smoke"), "baseline"),
    "smoke_skip_exit0": ({"smoke": (0, rep("384 passed in", "383 passed, 1 skipped in"))}, "FAIL", ALL, "A8"),
    "smoke_zero_exit0": ({"smoke": (0, rep("384 passed in", "0 passed in"))}, "FAIL", ALL, "RC4"),
    "smoke_long": ({"smoke": (0, rep("45.46s", "61.00s (0:01:01)"))}, "PASS", ALL, "RC4"),
    "smoke_node_then_timeout": ({"smoke": (124, const(HEAD + "tests/test_language_smoke.py::test_x FAILED   [ 33%]"))},
                                "FAIL", UNTIL("smoke"), "RC2 before summary"),
    "smoke_pass_then_timeout": ({"smoke": (124, const(HEAD + "tests/test_language_smoke.py::test_x[1 error] PASSED   [ 33%]"))},
                                "UNVERIFIED", UNTIL("smoke"), "RC2 no reported failure"),
    "preflight_hook_then_disconnect": ({"preflight": (255, const(HEAD + "tests/test_config.py::test_x ERROR   [ 66%]"))},
                                      "FAIL", UNTIL("preflight"), "RC2 before summary"),
    "preflight_internalerror_then_timeout": ({"preflight": (124, const(HEAD + "INTERNALERROR> RuntimeError: hook failure"))},
                                            "FAIL", UNTIL("preflight"), "RC2 before summary"),
    "wheel_late_failure": ({"wheel": (1, rep(f"wheel_checks_ok {WHEEL}", "CalledProcessError: pip check"))},
                           "FAIL", ALL, "A5 B2 false PASS"),
    "wheel_fail_events_error": ({"wheel": (1, rep(f"wheel_checks_ok {WHEEL}", "CalledProcessError")),
                                 "events": (1, const("ParserError: Missing closing '}'\r\n"))}, "FAIL", ALL, "B2 false PASS"),
    "events_query_fails_late": ({"events": (84, const(events().split("history_matches")[0] + "event_query=failed x\r\n"))},
                                "UNVERIFIED", ALL, "A5 B2 false PASS"),
    "events_body_error": ({"events": (1, const("ParserError: Missing closing '}'\r\n"))}, "UNVERIFIED", ALL, "B2"),
    "event_names_our_file": ({"events": (0, window_event("3077"))}, "FAIL", ALL, "A6"),
    "event_names_our_bytes": ({"events": (0, window_event("3077", ELSEWHERE, SHA256_Flat_Hash=ROC.upper()))}, "PASS", ALL, "A6"),
    "event_unrelated_same_package": ({"events": (0, window_event("3077", ELSEWHERE))}, "PASS", ALL, "A6 false FAIL"),
    "event_audit_only_in_window": ({"events": (0, window_event("3076"))}, "PASS", ALL, "A6"),
    "event_unreadable": ({"events": (0, const(events(window=["EVENT window 3077 @time_12_5_10_3@ not-base64!"])))},
                         "UNVERIFIED", ALL, "A6"),
    "event_list_short": ({"events": (0, const(events(declared=2)))}, "UNVERIFIED", ALL, "A6"),
    "events_reversed": ({"events": (0, rep("@time_12_5_10_7@", "@time_12_5_9_59@"))}, "UNVERIFIED", ALL, "RC3 empty window"),
    "events_equal": ({"events": (0, rep("@time_12_5_10_7@", "@time_12_5_10_0@"))}, "UNVERIFIED", ALL, "RC3"),
    "events_wrong_start": ({"events": (0, rep("@time_12_5_10_0@", "@time_12_5_10_1@"))}, "UNVERIFIED", ALL, "RC3"),
    "events_naive_start": ({stage: (0, rep("@time_12_5_10_0@", TIMES["@time_12_5_10_0@"][:-1]))
                            for stage in ("gate", "events")}, "UNVERIFIED", ALL, "RC3"),
    "events_naive_end": ({"events": (0, rep("@time_12_5_10_7@", TIMES["@time_12_5_10_7@"][:-1]))}, "UNVERIFIED", ALL, "RC3"),
    "history_audit_and_later_only": ({"events": (0, history_events(
        ("3076", "@time_9_19_12_0@", POLICY), ("3077", "@time_11_10_12_0@", POLICY)))},
        "PASS", ALL, "A6"),
    "history_incident_identified": ({"events": (0, history_events(("3077", "@time_9_19_12_0@", POLICY)))},
                                    "PASS", ALL, "A6"),
    "history_incident_without_policy": ({"events": (0, history_events(("3077", "@time_9_19_12_0@", {})))},
                                        "PASS", ALL, "A6"),
    "same_installed_file_other_process": ({"events": (0, window_event("3077", INSTALLED))}, "PASS", ALL, "A6"),
    "installed_basename_process": ({"events": (0, window_event("3077", INSTALLED, "python.exe"))}, "UNVERIFIED", ALL, "RC3"),
    "installed_shared_process": ({"events": (0, window_event("3077", INSTALLED, ntpath.join(DOS, "shared", "python.exe")))},
                                 "UNVERIFIED", ALL, "RC3"),
    "installed_our_process": ({"events": (0,lambda _,root: events(window=[event("window",3077,"@time_12_5_10_3@",
          File_Name=INSTALLED, Process_Name=ntpath.join(NT,root,"v","Scripts","python.exe"))]))}, "FAIL", ALL, "A6"),
    "history_rule_missing": ({"events": (0,history_events(("3077","@time_9_19_12_0@",
          {k:v for k,v in POLICY.items() if k!="RuleID"})))}, "PASS", ALL, "A6"),
    "history_same_file_wrong_date": ({"events": (0,history_events(("3077","@time_9_1_12_0@", POLICY)))}, "PASS", ALL, "A6"),
    "lost_anchor": ({"events": (0,rep("anchor_retained=1","anchor_missing"))}, "UNVERIFIED", ALL, "A6"),
    "duplicate_installed": ({"dll-installed": (0,rep("loads_done","LOAD INSTALLED 1.20.0 roc 1304576 "+ROC+" loaded\r\nloads_done"))}, "FAIL", ALL, "A4"),
    "cleanup_fails": ({"cleanup": (1, rep("exists=False", "exists=True"))}, "UNVERIFIED", ALL, "A5"),
    "cleanup_refused_not_ours": ({"cleanup": (86, const("cleanup_utc=x\r\ncleanup=refused not_ours\r\n"))},
                                 "UNVERIFIED", ALL, "A7"),
    "ssh_lost_at_prefetch": ({"prefetch": (255, const(""))}, "UNVERIFIED", UNTIL("prefetch"), "B6"),
    "timeout_at_smoke": ({"smoke": "timeout"}, "UNVERIFIED", UNTIL("smoke"), "B6"),
    "capacity_at_smoke": ({"smoke": (83, const(HEAD + "headroom=low\r\n"))}, "UNVERIFIED", STOPPED("smoke"), "B9"),
    "controller_killed": ({"smoke": "interrupt"}, "UNVERIFIED", UNTIL("smoke"), "B6"),
    "killed_after_pytest_failure": ({"smoke": ("interrupt", const(HEAD + "test_outcome.py::test_product FAILED   [ 33%]\r\n"))},
                                   "FAIL", UNTIL("smoke"), "RC5"),
    "killed_after_dll_denial": ({"dll-installed": ("interrupt", const(HEAD + f"LOAD INSTALLED 1.20.0 roc 1304576 {ROC} loadfail 4551\r\n"))},
                               "FAIL", UNTIL("dll-installed"), "RC5"),
    "killed_after_wheel_exit": ({"wheel": (1, const(HEAD)), "events": "interrupt"}, "FAIL", UNTIL("events"), "RC5 earlier receipt"),
    "killed_during_dll_row": ({"dll-fresh": ("interrupt", const(HEAD + f"LOAD FRESH fresh roc 1304576 {ROC} loa"))},
                              "UNVERIFIED", UNTIL("dll-fresh"), "RC5 torn row"),
}
FACTS = {"history_rule_missing":"No identifying","history_same_file_wrong_date":"No identifying","history_audit_and_later_only": "No identifying", "history_incident_identified": "is retained",
         "history_incident_without_policy": "No identifying", "pass": "No identifying"}
# Actual local process deaths. The child signals readiness only after reaching the
# named durable boundary; the parent kills and reaps it before invoking the CLI.
KILLS = {
    # name: (boundary, stage, expected committed reason)
    "controller_killed": ("partial", "smoke", "smoke: missing or invalid attempt receipt"),
    "killed_after_pytest_failure": ("partial", "smoke", "smoke: runner reported a failure"),
    "killed_after_dll_denial": ("partial", "dll-installed", "dll-installed: 1.20.0 roc: load failed, WinError 4551"),
    "killed_after_wheel_exit": ("partial", "events", "wheel: exit 1"),
    "killed_during_dll_row": ("partial", "dll-fresh", "dll-fresh: missing or invalid attempt receipt"),
    "killed_after_smoke_skip": ("exit", "smoke", "complete smoke summary reports skips or zero passes"),
    "killed_after_smoke_zero": ("exit", "smoke", "complete smoke summary reports skips or zero passes"),
    "killed_after_clean_smoke": ("exit", "smoke", "smoke: missing or invalid attempt receipt"),
    "killed_after_gate80": ("receipt", "gate", "no restart since the recorded instant"),
    "killed_before_gate80_receipt": ("exit", "gate", "gate: missing or invalid attempt receipt"),
    "killed_before_first_state": ("bootstrap", None, "before first state write; no stage was dispatched"),
    "killed_during_first_state": ("bootstrap_tmp", None, "before first state write; no stage was dispatched"),
    "killed_after_all_receipts": ("receipt", "cleanup", "every stage exited 0"),
    "killed_before_wheel_receipt": ("exit", "wheel", "wheel: exit 1"),
}
SCENARIOS.update({
    "partial_setup_wrong_pack": ({"setup": (255, const(HEAD + "pack_version 1.20.1\r\n"))},
                                 "FAIL", UNTIL("setup"), "RC6 observed pack mismatch before disconnect"),
    "partial_setup_torn_pack": ({"setup": (255, const(HEAD + "pack_version 1.2"))},
                                "UNVERIFIED", UNTIL("setup"), "RC6 torn version"),
    "partial_prefetch_changed_bytes": ({"prefetch": (124, const("DLL tree_sitter_roc.dll 1304576 " + "ab"*32 + "\r\n"))},
                                       "FAIL", UNTIL("prefetch"), "RC6 observed inventory mismatch"),
    "partial_fresh_bad_summary": ({"dll-fresh": (255, const("loads_done FRESH bad 1\r\n"))},
                                  "FAIL", UNTIL("dll-fresh"), "RC6 positive bad count"),
    "partial_wheel_error": ({"wheel": (255, const("subprocess.CalledProcessError: fixture returned non-zero exit status 1.\r\n"))},
                            "FAIL", UNTIL("wheel"), "RC6 observed command failure"),
    "empty_smoke_exit0": ({"smoke": (0, const(""))}, "UNVERIFIED", ALL, "RC6 absent evidence alone"),
    "skipped_node_then_timeout": ({"smoke": (124, const(HEAD + "test_product.py::test_product SKIPPED [ 50%]\r\n"))},
                                  "FAIL", UNTIL("smoke"), "RC6 recorded zero-skip violation"),
    "killed_after_smoke_skip": ({"smoke": (0, rep("384 passed in", "1 passed, 1 skipped in"))}, "FAIL", UNTIL("smoke"), "RC6"),
    "killed_after_smoke_zero": (SCENARIOS["smoke_zero_exit0"][0], "FAIL", UNTIL("smoke"), "RC6"),
    "killed_after_clean_smoke": ({}, "UNVERIFIED", UNTIL("smoke"), "RC6 zero exit alone"),
    "killed_after_gate80": (SCENARIOS["not_restarted"][0], "STOP", ["gate"], "RC6"),
    "killed_before_gate80_receipt": (SCENARIOS["not_restarted"][0], "UNVERIFIED", ["gate"], "RC6 unbound stop"),
    "killed_before_first_state": ({}, "UNVERIFIED", [], "RC6"),
    "killed_during_first_state": ({}, "UNVERIFIED", [], "RC6 temporary state is unpublished"),
    "killed_after_all_receipts": ({}, "PASS", ALL, "RC6"),
    "killed_before_wheel_receipt": ({"wheel": (1, const(HEAD))}, "FAIL", UNTIL("wheel"), "RC6 transcript exit"),
})
RECOVERY = ("wheel_late_failure", "wheel_fail_events_error", "ssh_lost_at_prefetch",
            "smoke_node_then_timeout", "preflight_hook_then_disconnect", "controller_killed",
            "killed_after_pytest_failure", "killed_after_dll_denial", "killed_after_wheel_exit",
            "killed_during_dll_row")


def kill_child(conn, adir, host_file, over, boundary, stage):
    stub = Stub(over)
    c.subprocess = stub
    def ready():
        conn.send((stub.calls, stub.longest))
        signal.pause()
        raise AssertionError("child woke before SIGKILL")

    transport, progress, save, replace = stub.run, c.progress, c.save, os.replace
    def output(*args, **kwargs):
        try:
            return transport(*args, **kwargs)
        except KeyboardInterrupt:
            assert boundary == "partial" and stub.calls[-1] == stage
            kwargs["stdout"].flush()
            ready()

    def report(path, message):
        progress(path, message)
        if boundary == "exit" and message.startswith(f"{stage} exit "):
            ready()

    def checkpoint(path, state):
        if boundary == "bootstrap" and not state["exits"]:
            ready()
        save(path, state)
        if boundary == "receipt" and stage in state["stages"]:
            ready()

    def rename(src, dst):
        if boundary == "bootstrap_tmp" and dst == adir / "state.json":
            ready()
        replace(src, dst)

    stub.run, c.progress, c.save, os.replace = output, report, checkpoint, rename
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        c.main(["run", "--attempt", str(adir), "--host", "offline-stub", "--after", TIMES["@time_1_1_0_0@"],
                "--expected-state", "Fixture", "--expected-registry", "7", "--grant", "fixture-grant",
                "--lock", str(host_file)])
    raise AssertionError("controller missed the named kill point")


def killed_attempt(adir, host_file, over, boundary, stage):
    ctx = multiprocessing.get_context("fork")  # coordinator uses POSIX flock
    reader, writer = ctx.Pipe(duplex=False)
    proc = ctx.Process(target=kill_child, args=(writer, adir, host_file, over, boundary, stage))
    proc.start()
    writer.close()
    try:
        if not reader.poll(15):
            raise AssertionError(f"child did not reach {boundary} for {stage}")
        calls, longest = reader.recv()
    finally:
        proc.kill()
        proc.join(10)
        reader.close()
    assert proc.exitcode == -signal.SIGKILL
    proc.close()
    return types.SimpleNamespace(calls=calls, longest=longest)


def controller_cases(tmp, expect):
    bad, longest = [], 0
    lock_dir = tmp / "lock"
    lock_dir.mkdir(mode=0o700)
    host_file = lock_dir / "project.lock"

    def check(name, ok, detail):
        print(f"{'ok  ' if ok else 'BAD '} {name}: {detail}")
        if not ok:
            bad.append(name)

    for name, (over, word, stages, source) in SCENARIOS.items():
        word = expect.get(name, word)
        adir = tmp / name
        if name == "setup_collision":
            foreign = tmp / "preexisting"
            foreign.mkdir()
            (foreign / "keep").write_text("owned by another attempt")
        if name in KILLS:
            boundary, stage, reason = KILLS[name]
            stub = killed_attempt(adir, host_file, over, boundary, stage)
            bootstrap = boundary.startswith("bootstrap")
            pending = None if bootstrap else "PROVISIONAL"
            state = c.read_state(adir)
            assert (stage in state.get("stages", {})) == (boundary == "receipt")
            if bootstrap:
                assert not stub.calls and not state
            if boundary == "exit":
                assert f"{stage} exit " in c.read_log(adir, "transcript")
            originals = {p: p.read_bytes() for p in adir.iterdir() if p.name != "verdict.txt"}
            for mode in ("cleanup", "events"):
                rc, word_before, supplement = attempt(adir, host_file, {}, mode=mode)
                assert (rc, word_before, supplement.calls) == (64, pending, [])
            with host_file.open("r+b") as held:
                fcntl.flock(held, fcntl.LOCK_EX)
                rc, word_before, local = attempt(adir, host_file, {}, mode="finalize")
                assert (rc, word_before, local.calls) == (75, pending, [])
            rc, word_before, local = attempt(adir, host_file.with_name("wrong.lock"), {}, mode="finalize")
            assert (rc, word_before, local.calls) == (64, pending, [])
            code, verdict, local = attempt(adir, host_file, {}, mode="finalize")
            reasons = (adir / "reasons.txt").read_text()
            assert not local.calls and reason in reasons, (name, reasons)
            assert all(p.read_bytes() == data for p, data in originals.items())
            committed = {p: p.read_bytes() for p in adir.iterdir()}
            rc, repeated, local = attempt(adir, host_file, {}, mode="finalize")
            check(name + ":finalize", (rc, repeated, local.calls) == (code, verdict, [])
                  and committed == {p: p.read_bytes() for p in adir.iterdir()},
                  f"confirmed SIGKILL, original lock, repeatable result; {reason}")
            if bootstrap:
                for mode in ("events", "cleanup"):
                    rc, word_after, local = attempt(adir, host_file, {}, mode=mode)
                    check(name + ":" + mode, (rc, word_after, local.calls) == (64, "UNVERIFIED", [])
                          and committed == {p: p.read_bytes() for p in adir.iterdir()},
                          "bootstrap supplement refused; zero dispatch")
        else:
            code, verdict, stub = attempt(adir, host_file, over)
        if name == "setup_collision":
            refused,_,supp=attempt(adir,host_file,{},mode="cleanup")
            assert refused==64 and not supp.calls
            assert "cleanup" not in stub.calls and (foreign / "keep").read_text() == "owned by another attempt"
        longest = max(longest, stub.longest)
        want_code = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 2, "STOP": 3}[word]
        ok = (verdict, code, stub.calls) == (word, want_code, stages)
        check(name, ok, f"{verdict} exit {code}, {len(stub.calls)} stage(s) [{source}]"
              + ("" if ok else f"; expected {word} exit {want_code} {stages}, got {stub.calls}"))
        if name not in KILLS:
            # Replay the identical saved inputs at the final rename boundary, including
            # normal timeouts and disconnects. Only undo the synthetic commit marker.
            marker = adir / "verdict.txt"
            original = {p: p.read_bytes() for p in adir.iterdir() if p != marker}
            marker.write_text("PROVISIONAL\n")
            replay_rc, replay_word, local = attempt(adir, host_file, {}, mode="finalize")
            check("replay:" + name, (replay_rc, replay_word) == (code, verdict) and not local.calls
                  and original == {p: p.read_bytes() for p in adir.iterdir() if p != marker},
                  "same original evidence, verdict, reasons and publication fields")
        fields = adir / "public-fields.json"
        if fields.exists() != (verdict == "PASS"):
            check(name + ":fields", False, "public-fields.json must exist for PASS only")
        if name in FACTS and fields.exists():
            text = json.loads(fields.read_text())["CRITERION_1"]
            check(name + ":criterion-1", FACTS[name] in text, text[:48])
        if name == "installed_one_version_absent":
            reported = re.findall(r"^dll-installed: (\S+) (\S+): historical DLL unavailable$",
                                  (adir / "reasons.txt").read_text(), re.M)
            check(name + ":missing-pairs", sorted(reported) == sorted(("1.17.0", g) for g in c.GRAMMARS),
                  "all four absent pairs identified")
        if name in ("events_reversed", "events_equal", "events_wrong_start", "events_naive_start", "events_naive_end"):
            rc, _, supplement = attempt(adir, host_file, {}, mode="events")
            check(name + ":requery", rc == 64 and not supplement.calls, "invalid window cannot be reused")
        if name in RECOVERY:  # the recovery mode must send one cleanup and leave the verdict alone
            before = {p: p.read_bytes() for p in adir.iterdir()}
            rc, after, again = attempt(adir, host_file, {}, mode="cleanup")
            same = after == verdict and all(p.read_bytes() == data for p, data in before.items())
            check(name + ":recovery", rc == 0 and same and len(again.calls)==1 and again.calls[0].startswith("cleanup.supplement-") and after != "PASS",
                  f"verdict still {after} after the cleanup mode")

        if name == "wheel_late_failure":
            before={p.name:p.read_bytes() for p in adir.iterdir()}
            code,word,extra=attempt(adir,host_file,{},mode="events")
            ok=code==0 and word=="FAIL" and len(extra.calls)==1 and extra.calls[0].startswith("events.supplement-")
            check("read_only_requery",ok and all((adir/k).read_bytes()==v for k,v in before.items()),"original failed attempt and window preserved")

    # The word and numeric code are an independent oracle. Exercise the real decision
    # function with each combination, both input orders and each absent positive.
    positives = [c.Observation("positive", stage, "fixture") for stage in
                 ("lock", "state", "gate", "setup", "prefetch", "dll-installed", "dll-fresh",
                  "smoke", "preflight", "wheel", "events", "cleanup")]
    for kinds, want in [
        ((), "PASS"), (("gap",), "UNVERIFIED"), (("stop",), "STOP"), (("failure",), "FAIL"),
        (("stop", "gap"), "STOP"), (("failure", "gap"), "FAIL"),
        (("failure", "stop"), "FAIL"), (("gap", "stop", "failure"), "FAIL"),
    ]:
        data = positives + [c.Observation(kind, "gate", "fixture") for kind in kinds]
        check("precedence:" + ("+".join(kinds) or "all-positive"),
              c.decide(data) == c.decide(reversed(data)) == want, want)
    for row in positives:
        check("positive-required:" + row.stage, c.decide([r for r in positives if r != row]) == "UNVERIFIED",
              "one required positive absent")

    # Mix real on-disk inputs under the actual launcher lock, using a provisional
    # copy of the stop boundary in the original fixture directory. Restore it per row.
    stop = tmp / "killed_after_gate80"
    state_path, gate_path = stop / "state.json", stop / "gate.log"
    state_bytes, gate_bytes = state_path.read_bytes(), gate_path.read_bytes()
    for label, change, expected in [
        ("stop-and-failure", "failure", (1, "FAIL")),
        ("wrong-receipt-digest", "digest", (2, "UNVERIFIED")),
        ("missing-gate-log", "missing", (2, "UNVERIFIED")),
        ("orphan-stage-log", "orphan", (1, "FAIL")),
    ]:
        (stop / "verdict.txt").write_text("PROVISIONAL\n")
        if change in ("failure", "orphan"):
            (stop / "smoke.log").write_text("test_product.py::test_product FAILED [ 33%]\n")
        if change == "orphan":
            state_path.unlink()
        elif change == "digest":
            gate_path.write_bytes(gate_bytes + b"changed\n")
        elif change == "missing":
            gate_path.unlink()
        rc, verdict, local = attempt(stop, host_file, {}, mode="finalize")
        reason = (stop / "reasons.txt").read_text()
        check("observed:" + label, (rc, verdict) == expected and not local.calls and
              (change != "orphan" or "dispatch cannot be excluded" in reason), f"{verdict}/{rc}")
        state_path.write_bytes(state_bytes)
        gate_path.write_bytes(gate_bytes)
        (stop / "smoke.log").unlink(missing_ok=True)

    code,word,stub=attempt(tmp / "no-grant",host_file,{},extra=["--grant",""])
    check("destination_not_reserved",(code,word,stub.calls)==(75,None,[]),"exit 75, no transport")
    # Public text is filled from a PASS only, and nothing private reaches it.
    public = tmp / "public.md"
    public.write_text("<CHECK_DATE> <COMMIT> <COMMIT_SHORT> <PYTHON_VERSION> <SMOKE_PASSED> <PREFLIGHT_SUMMARY> "
                      "<WHEEL_NAME> <WHEEL_SHA256> <CRITERION_1>\n")
    code, _, _ = attempt(tmp / "pass", host_file, {}, mode="fill", extra=[str(public)])
    text = public.read_text()
    check("fill_from_pass", code == 0 and text.startswith(f"2026-12-05 {SHA} {SHA[:8]} 3.14.10 384 269 passed, 21 skipped ")
          and not re.search(r"<[A-Z_0-9]+>|STUB|stub-root|10:0", text), text[:60])
    public.write_text("<CHECK_DATE>\n")
    code, _, _ = attempt(tmp / "smoke_fail", host_file, {}, mode="fill", extra=[str(public)])
    check("fill_refused_for_fail", code == 64 and public.read_text() == "<CHECK_DATE>\n", f"exit {code}")
    public.write_text("<CHECK_DATE> <BOOT_UTC>\n")
    code, _, _ = attempt(tmp / "pass", host_file, {}, mode="fill", extra=[str(public)])
    check("fill_refuses_unknown_placeholder", code == 64 and "<BOOT_UTC>" in public.read_text(), f"exit {code}")

    # Admission and exclusivity: nothing is sent when either refuses.
    held = os.open(lock_dir / "project.lock", os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(held, fcntl.LOCK_EX)
    code, verdict, stub = attempt(tmp / "locked", host_file, {})
    os.close(held)
    check("local_lock_busy", (code, verdict, stub.calls, (tmp / "locked").exists()) == (75, None, [], False), f"exit {code}")
    code, verdict, stub = attempt(tmp / "pass", host_file, {})
    check("attempt_directory_reused", (code, verdict, stub.calls) == (64, "PASS", []), f"exit {code}, nothing sent")
    check("command_length", 0 < longest <= c.MAX_COMMAND, f"longest encoded command {longest} of {c.MAX_COMMAND}")
    return bad


def load_body_cases(tmp):
    """Run the real stage body with a recording loader: changed bytes must never reach it."""
    import ctypes
    import hashlib
    bad = []
    content = {name: f"bytes of {name}".encode() for name in c.GRAMMARS}
    want = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in content.items()}

    def body(label, mode, write, refuse=()):
        base = tmp / label
        fresh = base / "private" / "tree-sitter-language-pack" / "v1.20.0" / "libs"
        for where, files in write.items():
            folder = fresh if where == "fresh" else base / "local" / "tree-sitter-language-pack" / f"v{where}" / "libs"
            folder.mkdir(parents=True)
            for name, data in files.items():
                (folder / f"tree_sitter_{name}.dll").write_bytes(data)
        calls = []

        def loader(path):
            calls.append(pathlib.Path(path).stem.removeprefix("tree_sitter_"))
            if calls[-1] in refuse:
                error = OSError("An Application Control policy has blocked this file")
                error.winerror = 4551
                raise error

        pack = types.ModuleType("tree_sitter_language_pack")
        pack.cache_dir = lambda: str(fresh)
        saved = dict(os.environ), c.GRAMMARS
        sys.modules["tree_sitter_language_pack"], ctypes.WinDLL = pack, loader
        os.environ.update(TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=str(base / "private"), LOCALAPPDATA=str(base / "local"))
        out, code = io.StringIO(), 0
        try:
            with contextlib.redirect_stdout(out):
                exec(compile(c.loads_body(mode, want=want), "stage body", "exec"), {"__name__": "stage"})
        except SystemExit as stop:
            code = int(stop.code)
        finally:
            os.environ.clear()
            os.environ.update(saved[0])
            del sys.modules["tree_sitter_language_pack"], ctypes.WinDLL
        c.GRAMMARS = want
        try:
            places = ("fresh",) if mode == "FRESH" else c.VERSIONS
            problems, missing = c.load_problems(out.getvalue(), mode, places)
        finally:
            c.GRAMMARS = saved[1]
        return code, calls, problems + missing

    changed = {name: data + b"!" for name, data in content.items()}
    cases = {
        "fresh_all_match": (body("a", "FRESH", {"fresh": content}), (0, 4, 0)),
        "fresh_one_changed_not_loaded": (body("b", "FRESH", {"fresh": {**content, "roc": changed["roc"]}}), (1, 3, 1)),
        "fresh_all_changed_no_loader_call": (body("c", "FRESH", {"fresh": changed}), (1, 0, 4)),
        "fresh_one_absent": (body("d", "FRESH", {"fresh": {k: v for k, v in content.items() if k != "teal"}}), (1, 3, 1)),
        "fresh_loader_refuses": (body("e", "FRESH", {"fresh": content}, refuse=("teal",)), (1, 4, 1)),
        "installed_both_versions": (body("f", "INSTALLED", {"1.17.0": content, "1.20.0": content}), (0, 8, 0)),
        "installed_one_pair_absent": (body("i","INSTALLED",{"1.17.0":content,"1.20.0":{k:v for k,v in content.items() if k!="rtf"}}), (90,7,1)),
        "installed_one_version_absent": (body("g", "INSTALLED", {"1.20.0": content}), (90, 4, 4)),
        "installed_one_changed_not_loaded": (body("h", "INSTALLED", {"1.17.0": content, "1.20.0": {**content, "rtf": changed["rtf"]}}),
                                             (1, 7, 1)),
        "installed_missing_and_changed": (body("j", "INSTALLED", {"1.20.0": {**content, "rtf": changed["rtf"]}}), (1, 3, 5)),
        "installed_missing_and_denied": (body("k", "INSTALLED", {"1.20.0": content}, refuse=("roc",)), (1, 4, 5)),
    }
    for name, ((code, calls, problems), (want_code, want_calls, want_problems)) in cases.items():
        got = (code, len(calls), len([p for p in problems if "summary" not in p]))
        ok = got == (want_code, want_calls, want_problems) and not (name == "fresh_one_changed_not_loaded" and "roc" in calls)
        print(f"{'ok  ' if ok else 'BAD '} body:{name}: exit {code}, {len(calls)} loader call(s), {got[2]} problem(s)")
        if not ok:
            bad.append("body:" + name)
    return bad


FAKE_UV = r'''#!/usr/bin/env python3
import json, os, pathlib, subprocess, sys
args, case = sys.argv[1:], os.environ["FAKE_CASE"]
cache = pathlib.Path(os.environ["TREE_SITTER_LANGUAGE_PACK_CACHE_DIR"])
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps({"args": args, "cache": str(cache), "entries": sorted(p.name for p in cache.iterdir())}) + "\n")
if "pytest" in args:
    print({"smoke_fail": "1 failed, 383 passed in 1.00s", "smoke_skip": "383 passed, 1 skipped in 1.00s",
           "smoke_long": "384 passed in 61.00s (0:01:01)", "smoke_zero": "0 passed in 1.00s"}.get(case, "384 passed in 1.00s"))
    if case == "smoke_fail":
        print("fixture diagnostic", file=sys.stderr)
        sys.exit(1)
    sys.exit(0)
if "scripts/run_windows_preflight.py" in args:
    sys.exit(case == "preflight_fail")
if "-c" in args:  # run the gate's own child code against a stand-in pack
    env = dict(os.environ, PYTHONPATH=os.environ["FAKE_MODULES"])
    sys.exit(subprocess.run([sys.executable, "-c", args[args.index("-c") + 1]], env=env).returncode)
sys.exit(2)
'''
FAKE_PACK = r'''import os, pathlib
from typing import Literal
SupportedLanguage = Literal[tuple(f"lang{i}" for i in range(371))]
def cache_dir():
    return pathlib.Path(os.environ["TREE_SITTER_LANGUAGE_PACK_CACHE_DIR"]) / "tree-sitter-language-pack" / "v1.20.0" / "libs"
def prefetch(langs):
    libs = cache_dir()
    libs.mkdir(parents=True,exist_ok=True)
    for name in list(langs)[: len(langs) - (os.environ["FAKE_CASE"] == "count_mismatch")]:
        if os.environ["FAKE_CASE"] == "wrong_name" and name == "lang1": name = "unlisted"
        (libs / f"tree_sitter_{name}.dll").write_bytes(b"x")
'''
FAKE_PREWARM = r'''import os, pathlib
def prewarm(deadline):
    if os.environ["FAKE_CASE"] == "prewarm_fail":
        raise RuntimeError("Could not prewarm")
    import hashlib, json
    from tree_sitter_language_pack import cache_dir
    version = cache_dir().parent
    version.mkdir(parents=True)
    digest = hashlib.sha256(b"x").hexdigest()
    bundle=version / ("windows-x86_64-"+digest+".tar.zst")
    bundle.write_bytes(b"x")
    manifest={"platforms":{"windows-x86_64":{"size":1,"sha256":digest,"url":"https://fixture.invalid/bundle"}}}
    (version / "manifest.json").write_text(json.dumps(manifest))
    return bundle
'''
GATE_CASES = {  # case: (must pass, number of uv calls)
    "pass": (True, 3), "wrong_name": (False,1), "count_mismatch": (False, 1), "prewarm_fail": (False, 1), "smoke_fail": (False, 2),
    "smoke_skip": (False, 2), "smoke_zero": (False, 2), "smoke_long": (True, 3), "preflight_fail": (False, 3),
}


def gate_block_cases(tmp, doc_file):
    """Run the gate block exactly as the plan's doc text carries it, against a stand-in uv."""
    doc = pathlib.Path(doc_file).read_text(encoding="utf-8")
    block = re.search(r"^```python\n(.*?)^```$", doc, re.S | re.M)[1]
    bad = []
    modules = tmp / "modules"
    (modules / "chunker").mkdir(parents=True)
    (modules / "tree_sitter_language_pack.py").write_text(FAKE_PACK)
    (modules / "chunker" / "__init__.py").write_text("")
    (modules / "chunker" / "prewarm.py").write_text(FAKE_PREWARM)
    (tmp / "bin").mkdir()
    (tmp / "bin" / "uv").write_text(FAKE_UV.replace("/usr/bin/env python3",sys.executable,1))
    (tmp / "bin" / "uv").chmod(0o700)
    checkout = tmp / "checkout"
    (checkout / "docs").mkdir(parents=True)
    (checkout / "docs" / "language-coverage.json").write_text(json.dumps({"summary": {"pack_total": 371},"languages":{f"lang{i}":{} for i in range(371)}}))
    for case, (must_pass, uv_calls) in GATE_CASES.items():
        temp = tmp / f"temp-{case}"
        decoy = temp / "pack-gate-earlier-run"
        decoy.mkdir(parents=True)
        (decoy / "keep").write_text("an earlier run's directory")
        log = tmp / f"uv-{case}.log"
        env = dict(os.environ, PATH=f"{tmp / 'bin'}{os.pathsep}{os.environ['PATH']}", TMPDIR=str(temp), LOCALAPPDATA=str(temp), FAKE_CASE=case,
                   FAKE_LOG=str(log), FAKE_MODULES=str(modules), TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=str(decoy))
        done = subprocess.run([sys.executable, "-c", block], cwd=checkout, env=env, capture_output=True, text=True)
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        caches = {call["cache"] for call in calls}
        ok = ((done.returncode == 0) == must_pass and ("language-pack gate passed" in done.stdout) == must_pass
              and len(calls) == uv_calls and len(caches) == 1 and calls[0]["entries"] == []
              and any("scripts/run_windows_preflight.py" in call["args"] for call in calls) == (uv_calls == 3)
              and (case != "smoke_fail" or (done.returncode == 1 and "1 failed, 383 passed in 1.00s" in done.stdout
                                            and "fixture diagnostic" in done.stdout))
              and pathlib.Path(calls[0]["cache"]).parent == temp.resolve() and str(decoy) not in caches
              and not pathlib.Path(calls[0]["cache"]).exists()  # this run's directory is gone, pass or fail
              and (decoy / "keep").read_text() == "an earlier run's directory" and sorted(p.name for p in temp.iterdir()) == [decoy.name])
        print(f"{'ok  ' if ok else 'BAD '} gate:{case}: exit {done.returncode}, {len(calls)} uv call(s), run directory removed, earlier directory kept [A8]")
        if not ok:
            bad.append("gate:" + case)
            print(done.stdout[-400:], done.stderr[-400:])
    return bad


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    if sys.flags.optimize: parser.error("offline checks require assertions")
    parser.add_argument("--expect", action="append", default=[], metavar="NAME=VERDICT")
    args = parser.parse_args()
    expect = dict(item.split("=", 1) for item in args.expect)
    if set(expect)-SCENARIOS.keys(): parser.error("unknown scenario")
    real = c.subprocess
    with tempfile.TemporaryDirectory(prefix="offline-623-") as name:
        tmp = pathlib.Path(name).resolve()
        (tmp / "c").mkdir()
        (tmp / "l").mkdir()
        (tmp / "g").mkdir()
        try:
            bad = controller_cases(tmp / "c", expect)
        finally:
            c.subprocess = real
        bad += load_body_cases(tmp / "l")
        bad += gate_block_cases(tmp / "g",HERE / "windows-validation-host.md")
    print(f"{'FAILED: ' + ', '.join(bad) if bad else 'all offline cases passed'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
````

### Appendix file `privacy.py`

````python
"""Screen proposed public material with private terms supplied at review time."""
import argparse
import pathlib
import re

parser = argparse.ArgumentParser()
parser.add_argument("--terms", required=True, type=pathlib.Path)
parser.add_argument("files", nargs="+", type=pathlib.Path)
args = parser.parse_args()
terms = [v.casefold() for raw in args.terms.read_text(encoding="utf-8").splitlines()
         if (v := raw.strip()) and not v.startswith("#")]
if not terms:
    parser.error("supply the private literals for this host and attempt")
patterns = [
    r"(?i)(?:[a-z]:[\\/]+users[\\/]|/(?:home|mnt|Users)/)[^\s]+",
    r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])",
    r"(?i)\b[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
    r"(?i)\bS-1-5-21-(?:\d+-){2,}\d+",
    r"(?i)<Event\s+xmlns=[\"']http",
    r"(?i)\b(?:SmartAppControlState|VerifiedAndReputablePolicyState|SAC)\s*[:=]\s*(?:off|on|evaluation)\b",
    r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d",
]
hits = []
for path in args.files:
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if any(v in line.casefold() for v in terms) or any(re.search(r, line) for r in patterns):
            hits.append((path.name, number))
for name, number in hits:
    print(f"{name} line {number} contains a restricted literal")
raise SystemExit(int(bool(hits)))
````
