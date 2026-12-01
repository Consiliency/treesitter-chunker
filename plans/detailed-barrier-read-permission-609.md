# Detailed plan: Read published native-probe barriers on Windows

## Task

**Outcome served:** The worker-lifetime tests can observe cleanup and return on Windows, including when a newly published record briefly denies an open. An unreadable record still fails the test with its OS error.

Files owned: `tests/native_barrier.py` (new), `tests/test_compiled_grammar_analysis_contract.py`, `tests/test_native_probe_fixture_cleanup.py`, `tests/test_grammar_integrity.py`

Depends on: None. Base is `origin/main` at `6d169ec5` (8.0.0).

Conflicts with: treesitter-chunker#613 edits helper-child policy records in the same native test drivers. Serialize or rebase at `_CLEANUP_DRIVER` and the Windows fixture driver. treesitter-chunker#611 and treesitter-chunker#623 are related policy work with no required code dependency.

Plan for treesitter-chunker#609. Make publication completion explicit. A bounded retry is sound **only for opening an acknowledged, immutable, test-owned payload**, with the original observation time and OS evidence preserved. A retry of the whole wait, parse, probe or test would lose that distinction.

## Research summary

On WIN, run 32 of 60 at `b9bccaa7` failed reading `returned` in the stdout-overflow case. The retained report records errno 13 without a WinError and normal worker cleanup. Current main still closes a temporary file and calls `pending.replace(path)`, then the consumer opens the destination on visibility (`tests/test_compiled_grammar_analysis_contract.py:1106`, `:1327`, `:1344`). One plausible explanation is that the reader saw the new name while the publisher's `MoveFileExW` still held its delete-access handle. A denial after the completion signal falls outside that window and warrants separate investigation. The incident trace identifies no holder. [CPython’s Windows rename](https://github.com/python/cpython/blob/v3.14.10/Modules/posixmodule.c#L5563-L5569) and [Microsoft’s account of the sharing window](https://devblogs.microsoft.com/oldnewthing/20211022-00/?p=105822).

**Reader inventory on this base.** Search both for `_wait_for_file` and for independent publish, visibility, size, open and payload-read sites under `tests/`. Paths in this table are relative to `tests/`.

| File and lines | Payload and observation | Disposition |
| --- | --- | --- |
| `test_compiled_grammar_analysis_contract.py:1176–1184` | No-entry driver waits for `returned`, then directly opens both `cleanup` and `returned`. | Gate **both** reads. Preserve prompt failure/policy delivery without a cleanup release. |
| Same file, 1327–1348 | Native worker test races `cleanup` against `returned`, optionally opens `cleanup`, releases the driver, then opens `returned`. Three fault parameters use this code. | Gate both reads. Sample worker liveness at each observed phase before any retry. |
| Same file, 997–1030 | Exit-race control publishes `returned` during `poll()` and reopens it directly. | Exercise the completion signal and payload together. Preserve recheck on controller exit. |
| Same file, 1228–1244 and 1313–1324 | `opened` PID/path already has the separate `opened-published` signal from treesitter-chunker#574. The following snapshot hash and product `.native-probe-worker.json` read occur after native entry and START. | Keep the C handshake. Apply the open helper to `opened`. The snapshot and product registration are separate integrity oracles. |
| `test_native_probe_fixture_cleanup.py:35–43`, 69–75 | In a venv, reached only under the old-fixture mutation. Windows `actual-worker` PID/PPID JSON is renamed, then read on nonzero size. | Add the same completion signal and bounded open. Bind the observer while the worker waits for release. |
| Same file, 277–323, 329–343, 409–418, 434–456 | One control deliberately opens a locked `opened` and later reopens it during teardown. The `descendant` PID reader already checks a separate, **empty** `descendant-published` touch, then reads again after discovery. | Keep the intentional denied open. Use bounded open for teardown after the exclusive owner is gone. Use the existing presence-only descendant signal and retain the first successful PID for the later assertion. |
| `test_grammar_integrity.py:1412–1424`, 1435–1452, 1479–1495 | Pre-ready worker writes its PID to the final name. Parent reads after a nonzero-size wait, then reopens it for assertions/diagnostics. | Publish complete PID text, signal, read once, retain the PID and identity-bound observer. |
| `test_cli_integration_advanced.py:323–324`, 347–350, 375–382 | `parsed.json` is read on visibility. | POSIX-only SIGINT test. Its Windows skip precedes this code. |
| `txn_barrier.py:57–72`, `test_cache_entry_transactions.py:91–97`, 325–330, 1135–1141, 1154–1179 | POSIX shim's PID file gates SIGINT. The exception path reads it after interruption. Other PID readers run after participant completion or during emergency cleanup (531, 614, 678). | Separate transaction protocol, including the post-exit Windows job-object check at 661–685. treesitter-chunker#590 owns the POSIX interruption wait. |
| `test_native_policy_contract.py:914–929`, `test_native_probe_fixture_cleanup.py:179–199`, `test_verified_prewarm.py:482–504` | Unpublished marker/exit classification, mapped-DLL readiness and prewarm handshakes. | Presence-only signals. The driver's `trigger`, `release` and `return-observed` likewise carry no payload. |

Post-process sentinel comparisons (for example `test_grammar_self_test_workflow.py:279–304`) read results after the operation has returned. Thread/process barriers and the cache harness's pipe events perform no fresh payload-file open. Product `chunker/grammar/integrity.py:323–351` also distinguishes open failures from stream failures, but owns a different registration protocol.

**Linux reproduction.** This runs the checked-in exit-race control and its actual wait helper from the base tree. The publisher closes and replaces a real file in scratch. One injected reader exception substitutes for the unavailable Windows lock. Run from the checkout root on the stated base.

```bash
mkdir -p -m 700 /mnt/workspace/users/viperjuice/evidence/treesitter-chunker/wave6-plans/scratch/609
.venv/bin/python -B - <<'PY'
import ast, errno, json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
source = Path("tests/test_compiled_grammar_analysis_contract.py")
tree = ast.parse(source.read_text(encoding="utf-8"))
control = "test_native_marker_published_at_controller_exit_is_observed"
tree.body = [n for n in tree.body if getattr(n, "name", "") in {"_wait_for_file", control}]
ns = {"json": json}
exec(compile(tree, str(source), "exec"), ns)
scratch = "/mnt/workspace/users/viperjuice/evidence/treesitter-chunker/wave6-plans/scratch/609"
with TemporaryDirectory(dir=scratch) as directory:
    path = Path(directory) / "returned"
    denial = PermissionError(errno.EACCES, "Permission denied", path.name)
    with patch.object(Path, "read_text", side_effect=denial) as read:
        try:
            ns[control](path.parent)
        except PermissionError as error:
            print(f"{error}; size={path.stat().st_size}; read_attempts={read.call_count}")
    print(f"after removing injected denial: {path.read_text(encoding='utf-8')}")
PY
```

Observed output:

```text
[Errno 13] Permission denied: 'returned'; size=18; read_attempts=1
after removing injected denial: {"complete": true}
```

## Changes

### `tests/native_barrier.py` (create)

- `publish_text(path, text)` — add a small standard-library-only publisher. Write UTF-8 to the sibling `<name>.tmp`, close, replace the final path, then write one byte to `<name>-published`. Fresh test directories and a single publication per name prevent stale acknowledgments. A failed write/close/replace must propagate before the signal. Use a small path helper for the shared signal name.
- `read_published_text(path, *, deadline)` — add a reader for a payload whose publisher has completed. Open once with `path.open("r", encoding="utf-8")` on the normal path. Put **only** the open in the exception handler. Once open succeeds, read and close that stream once, and let the caller parse those same bytes as text.
- Restrict retry to Windows. CPython's `_wopen` failure path reports errno. Accept `PermissionError` with `errno == errno.EACCES` when `getattr(error, "winerror", None)` is None. Defensively accept explicit integer 5 (access denied) or 32 (sharing violation) at open. Any other explicit code takes precedence over errno 13. Code 33 describes a byte-range lock and must propagate, including on the first stream read. POSIX denials, EPERM alone, missing acknowledged files, other I/O, close, decoding and JSON failures also propagate immediately. [CPython FileIO](https://github.com/python/cpython/blob/v3.14.10/Modules/_io/fileio.c#L382-L400) and [Windows byte-range locks](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-lockfileex).
- Fix the monotonic cutoff once at the earlier of the caller's deadline and one second from the first open. If the phase already expired, raise `AssertionError` naming the path with zero open attempts. After an eligible denial, sleep for at most `min(0.01, remaining)`. Recheck the cutoff after sleeping and before each retry. Reraise the last original denial at expiry, including its filename, errno and winerror, with a note giving attempt count and elapsed time. A suspended sleeper must never trigger a late retry.
- On recovery, emit one WARNING log record and one `warnings.warn(message, RuntimeWarning, stacklevel=2)`. Use the same text beginning with `recovered barrier open` and include path, first OS error, denial count and elapsed time. Default pytest output shows the warning on a passing run, and the campaign saves the log. Use module-local clock, sleeper and Windows detection bindings that Linux tests can replace without altering global time, pathlib or subprocess platform detection.

### `tests/test_compiled_grammar_analysis_contract.py` (modify)

- `_CLEANUP_DRIVER.publish` — use the shared publisher for `cleanup` and `returned` after serializing each existing JSON object. The child already inserts the checkout root on its import path. Keep the unlock order at lines 1116–1122 and 1134–1137 and the one-line final stdout record. In particular, the typed policy path at lines 1130–1132 is currently `{"schema": "native_test.policy_result.v1", "reason": result.reason}` followed by exit 77. This plan adds no policy or probe record vocabulary.
- `_wait_for_file` — preserve its callers, 45-second default and nonempty-marker rule. Accept an absolute monotonic deadline for marker waits and payload opens. Clip wait sleeps to the remainder. Check controller exit and recheck marker visibility before asserting the deadline. Once the controller exits with the marker still absent, keep the separate `communicate(timeout=5)` drain for `skip_policy_subprocess` and ordinary early-exit stderr diagnostics. A zero-byte presence-only marker uses its existing presence check.
- `test_cleanup_driver_reports_probe_without_native_entry_unreleased` — wait for `returned-published` with controller supervision, confirm the preceding `cleanup-published`, then read both records against that observation deadline. Keep release untouched through the assertions, the `load_failed`/null digest check, the stdout equality check and teardown.
- `test_native_probe_worker_exits_before_snapshot_cleanup` — retain the existing cleanup-or-return race. On seeing a nonempty `cleanup`, save `observer.alive()` immediately, then await `cleanup-published` and open the payload with the same cleanup deadline. A missing cleanup still takes the existing missing-observation path and fails its final assertion. Release only after this observation.
- For the return phase, wait for the visible nonempty `returned`, save `observer.alive()` **before** waiting for `returned-published` or opening its payload, then acknowledge with `return-observed`. Share one 45-second deadline across this phase. Factor the “sample, await completion, read” sequence used by cleanup and return into one private helper (`_observe_driver_record`) so its order can be tested. Preserve independent handle/PID identity, digest, launcher reaping, result equality and finally-block cleanup.
- Read `opened` with the bounded open after the existing nonempty `opened-published` wait, using the same deadline. Keep the wait call interceptable by the existing real-Windows exclusive-handle test.
- `test_native_marker_published_at_controller_exit_is_observed` — make the fake controller publish the complete record and signal during `poll()`. Verify the returned content against a literal. Add the deterministic cases listed under Verification in this existing smoke/platform-core module.

### `tests/test_native_probe_fixture_cleanup.py` (modify)

- `test_invalid_registration_fixture_owns_its_directory_holder` — leave the `popen` match at line 53 unchanged. The three nested exercises launch `sys._base_executable` (`tests/test_grammar_integrity.py:654`, `:1373`, `:1541`), which differs from `sys.executable` in a venv. This hook and its `actual-worker` read therefore run only when a nested launch is reverted to `sys.executable`. That is the old-fixture mutation this control exists to fail (commit `0d0c96ba`), and it must keep failing. Have the isolated child write one byte to `actual-worker-published` after replace. Await that signal, read and parse under the same 10-second phase budget, and check parent/PID identity. Require a bound observer only when `captured["root"]` is set and no barrier error was saved.
- In `discover`, save the first exception from the signal wait, payload read or parse and immediately re-raise it. Product stop catches discovery OS errors (`chunker/grammar/integrity.py:498–501`) and the outer probe converts OS and value errors to results (`:963–971`). Always signal release in the outer `finally`, even without an observer. Give the saved exception precedence after teardown whether the nested exercise returned or raised. Attach marker, root and any secondary cleanup failure as notes to that same object. Retain a root whose safe removal cannot be confirmed.
- `test_native_marker_consumer_waits_for_publication_completion` — forward the absolute deadline through its wait wrapper, capping its held-handle wait by that deadline. Keep the deliberate raw `read_bytes()` denial at line 315. Its finally-block read can use the bounded reader after the owner has exited.
- `test_discovered_descendant_outliving_noop_stop_is_named` — on first visibility of `descendant-published`, pass `deadline=time.monotonic() + 1` to the bounded open and save the PID. Use it for subsequent discovery checks and post-return assertions. Keep the independently discovered process identity and the release in `finally`.

### `tests/test_grammar_integrity.py` (modify)

- `test_native_pre_ready_uncertainty_retains_snapshot` — update the isolated `-I` worker to close a temp PID file, replace its destination and write a one-byte completion signal. Have it wait for a fixture release file with the existing 60-second upper bound. Wait for publication, open under the same 45-second deadline, parse once and reuse the PID. Require observer acquisition on success. Keep the scan before spawn, the live-worker and root-retention assertions, and the deliberate cancellation outside the barrier-error handler.
- Capture and re-raise the first wait/read/parse exception in the discovery hook. The `launcher_loss` case expects the very `child_failed` result that can hide it (`tests/test_grammar_integrity.py:1467`). Check the saved error before using the PID or asserting observer acquisition. Always release the worker on unwind, including before identity acquisition. Preserve the bound observer's kill/wait/close path and retain the root if removal is uncertain. After teardown re-raise the saved object with marker/root context, even if the probe, an assertion or teardown raised a secondary error. Never reread a PID for diagnostics or to signal a process.

## Documentation impact

None — the protocol is private to test fixtures. Keep its ordering beside the publisher and the observer.

## Dependencies & order

1. Implement the publisher and bounded open, then their portable fault controls.
2. Wire the cleanup driver and both consumers together. Update the two sibling native fixtures and the existing exclusive-handle control in the same change.
3. Run narrow checks serially in the locked Python 3.14 environment. [executive] After these pass, run the affected Windows nodes and the standing Windows preflight on an authorized host with capacity. Save the pytest reports and recovered-open diagnostics with the candidate SHA. Record any policy skips separately from tests that exercised native entry.

## Verification

Add these controls without OS skip decorators to the contract module except where a sibling file is named. Use real temporary payloads, path-specific open faults and literal oracles. Model Windows in the barrier helper alone. For retry timing, advance a module-local fake clock from the fake sleeper and bound attempts so mutants cannot spin. POSIX discards the fourth `OSError` constructor argument. Assign `error.winerror = code` and assert its value before injection for every explicit-code case. Exercise bare CRT errno separately.

| New test | Independent observation and discriminating mutation |
| --- | --- |
| `test_native_barrier_signals_only_after_replace_returns` | Wrap the real replace, inspect the full destination and absent signal *inside* the wrapper after the syscall and before return. After return the signal is nonempty. Inject replace failure and require that same exception and an absent signal. Moving the signal before replace or into a finally block fails. |
| `test_native_barrier_recovers_only_an_eligible_open` | Model Windows locally. Cover explicit 5 and 32 (use a non-EACCES errno to isolate the explicit-code branch) and bare CRT EACCES for both names. Give the bare `returned` case the pytest ID `returned-crt`. Deny one or two opens, then read known non-ASCII text. Assert text, attempt count, bounded sleeps, one WARNING log and one `RuntimeWarning` with identical path/error/count/elapsed evidence. Removing either code, the CRT fallback, or either diagnostic fails. |
| `test_native_barrier_persistent_denial_keeps_deadline_and_error` | An already-expired phase raises a path-naming `AssertionError` with zero attempts. Use distinct denials with 25 ms left, a long caller budget against the one-second cap, and a simulated oversleep. All attempts precede cutoff. The last error object and filename survive. Resetting the budget, opening after expiry, or replacing the final denial fails. |
| `test_native_barrier_propagates_other_failures` | Cover Linux EACCES, Windows EPERM without winerror, explicit unrelated code or 33 with errno 13, missing acknowledged file and EIO. Inject code 33 on stream read and an otherwise eligible denial during read and close. Check exception identity, one open and zero sleeps. Invalid UTF-8 and malformed JSON fail on first consumption. Catching all permission errors, including 33 in the retry set, or retrying the whole read/parse fails. |
| `test_native_barrier_classifies_exit_at_deadline` | Use a real piped Python child, wait for exit without draining, leave the marker absent and pass an expired deadline. For exit 77 with the trusted policy JSON require the existing pytest skip. For ordinary exit 1 require the literal stderr token in the assertion. Record and forward the real `communicate` timeout and assert it was 5 in both cases. Moving the deadline assertion ahead of exit classification or clipping the drain to the remainder fails. |
| `test_native_barrier_observes_worker_before_waiting_for_payload` | Parameterize cleanup/return. Start with a visible nonempty payload and withhold its completion signal. A fake controller publishes on a later poll. The path-specific open would raise EACCES before completion. Flip an independent fake worker from alive to dead during the wait. Require zero early opens, the original **alive** observation, exact payload, and the same phase deadline. Also withhold the signal permanently and require a bounded missing-signal failure with no payload open. Switching to payload visibility, moving the liveness sample after the read, or resetting the wait budget fails. |
| `test_native_barrier_driver_uses_both_published_records` | Run the existing no-entry and real `stdout_overflow` exercises. For each exact parent payload path require its signal, deny the first open, permit the next, and assert both recovery records and stdout equality. Restoring a raw read at 1178, 1179, 1339 or 1345 must fail. In the real worker case record actual `_NativeObserver.alive` samples, entry to `_wait_for_file` for each completion signal, and first payload opens. Start after observer construction and stop at `return-observed` before teardown. Require, in order, the cleanup sample, first cleanup-signal wait, first cleanup open, return sample, first return-signal wait, first return open. With the helper intact, inserting a completion wait just before its cleanup call, then separately before its return call, must fail. |
| `test_native_barrier_invalid_registration_keeps_denial` (fixture-cleanup module) and `test_native_barrier_pre_ready_keeps_denial` (grammar-integrity module) | Drive the actual fixture bodies for `invalid_registration` / `ppid_bool` and `launcher_loss`, respectively. The first control reverts the nested launch with `monkeypatch.setattr(sys, "_base_executable", sys.executable)` so the unchanged hook engages. Deny every open of the acknowledged `actual-worker` or `worker` in the parent, modeling Windows only in the barrier helper. The first case can use the real discovery/error path on POSIX as denial precedes HANDLE acquisition. For each, assert multiple attempts, propagated exception identity against the last injected object, exact filename, root/marker context and the release file's presence. Exercise both a swallowed hook error and a secondary teardown error after real cleanup. Removing either fixture's outer re-raise or its release must fail its control. |

Run from the checkout root. Check host and cgroup headroom first. Each pytest command targets one file, serially, with timeout protection.

```bash
PY=.venv/bin/python
contract=tests/test_compiled_grammar_analysis_contract.py
"$PY" -m pytest -q -n 0 -p no:cacheprovider --timeout=60 "$contract" -k 'native_barrier or native_marker_published_at_controller_exit or cleanup_driver_reports_probe_without_native_entry or native_probe_worker_exits_before_snapshot_cleanup'
"$PY" -m pytest -q -n 0 -p no:cacheprovider --timeout=60 tests/test_native_probe_fixture_cleanup.py -k 'invalid_registration_fixture_owns or native_barrier_invalid_registration_keeps_denial or native_marker_consumer_waits or discovered_descendant_outliving'
"$PY" -m pytest -q -n 0 -p no:cacheprovider --timeout=60 tests/test_grammar_integrity.py -k 'native_pre_ready_uncertainty_retains_snapshot or native_barrier_pre_ready_keeps_denial'
"$PY" -m pytest -q -n 0 -p no:cacheprovider --timeout=60 tests/test_native_policy_contract.py -k marker_wait_classifies_only_trusted_policy_result
files=(tests/native_barrier.py "$contract" tests/test_native_probe_fixture_cleanup.py tests/test_grammar_integrity.py)
"$PY" -m ruff check "${files[@]}"
"$PY" -m black --check --workers 1 "${files[@]}"
```

Effective `automation.suite_command` for the contract module's cross-platform controls:

```bash
.venv/bin/python -m pytest -q -n 0 -p no:cacheprovider --timeout=60 tests/test_compiled_grammar_analysis_contract.py -k native_barrier
```

[executive] On a Windows candidate with the locked venv and fixture compiler ready, run this PowerShell block. Each invocation saves a warning log and JUnit report under the candidate SHA. Verify the injected recovery belongs to its passing testcase. Confirm the native observations at lines 1349–1379 ran. If platform policy intervenes, retain the skip reason and run the native cases on an authorized Windows runner that permits the fixture. For persistent post-completion denial, retain the traceback and timestamps for holder tracing. Run `.venv/bin/python scripts/mypy_gate.py` and the repository CI quality gates under normal admission.

```powershell
$sha = git rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw "git rev-parse exited $LASTEXITCODE" }
$evidence = Join-Path $HOME "evidence\treesitter-chunker\609\$sha"
New-Item -ItemType Directory -Force -Path $evidence -ErrorAction Stop | Out-Null
$runs = @(
    @{ Name='contract'; File='tests/test_compiled_grammar_analysis_contract.py'; Select='native_barrier or native_marker_published_at_controller_exit or native_probe_worker_exits_before_snapshot_cleanup or cleanup_driver_reports_probe_without_native_entry' }
    @{ Name='fixture-cleanup'; File='tests/test_native_probe_fixture_cleanup.py'; Select='invalid_registration_fixture_owns or native_barrier_invalid_registration_keeps_denial or native_marker_consumer_waits or discovered_descendant_outliving' }
    @{ Name='grammar-integrity'; File='tests/test_grammar_integrity.py'; Select='native_pre_ready_uncertainty_retains_snapshot or native_barrier_pre_ready_keeps_denial' }
)
foreach ($run in $runs) {
    $stem = Join-Path $evidence $run.Name
    .\.venv\Scripts\python.exe -m pytest -q -rs -n 0 -p no:cacheprovider --timeout=60 --log-cli-level=WARNING "--log-file=$stem.log" --log-file-level=WARNING "--junitxml=$stem.xml" -o junit_logging=log $run.File -k $run.Select
    if ($LASTEXITCODE -ne 0) { throw "$($run.Name) pytest exited $LASTEXITCODE" }
}
[xml]$report = Get-Content -Raw -LiteralPath (Join-Path $evidence 'contract.xml') -ErrorAction Stop
$case = $report.SelectSingleNode("//testcase[@name='test_native_barrier_recovers_only_an_eligible_open[returned-crt]'][not(failure or error or skipped)]/system-out[contains(., 'recovered barrier open') and contains(., 'returned')]")
if ($null -eq $case) { throw "Missing recovery log for passing returned-crt case" }
```

## Acceptance criteria

- [ ] The publisher exposes complete bytes, then independently signals completion. A consumer encountering early visibility neither opens prematurely nor loses the original worker observation. Proven by the suite command with `-k 'signals_only_after_replace or observes_worker_before_waiting'` replacing its selector.
- [ ] Every allowed Windows open error recovers with a log and a matching warning. Persistent denial reaches the earlier fixed deadline with the final OS error intact. Other failures propagate. Use the contract command with `-k 'recovers_only_an_eligible_open or persistent_denial or propagates_other_failures'`. The three Windows log/XML pairs and the passing `returned-crt` XML check are present for the tested SHA.
- [ ] Both real worker call sites sample liveness before the first completion wait and payload open. The timeout and stdout/stderr overflow cases still enforce native identity, cleanup order, actual death, expected reason, null digest and stdout agreement. Proven by the first contract command and its Windows counterpart.
- [ ] Both discovery fixtures release their workers and propagate the identical final barrier error across the product and teardown handlers. A successful pre-ready run acquires the observer. The invalid-registration control binds one whenever its hook engaged without a barrier error. Verify with the two sibling-module commands and their named denial controls.
- [ ] Sibling PID/marker oracles, the Windows exclusive-handle control, exit-publication recheck and typed policy classification pass, including an already-exited controller at an expired marker deadline. Verify with the four narrow pytest commands and the listed Windows nodes.
- [ ] The changed files pass the listed Ruff/Black commands and the repository type gate. Run each named mutation separately in implementation scratch using its owning module's pytest command and the named test as the selector. Each mutation must fail that test.

## Owner decisions

None.
