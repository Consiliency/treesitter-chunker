---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -n 0 -p no:cacheprovider -q --timeout=60
    tests/test_cache_entry_transactions.py::test_interrupted_run_never_leaves_a_live_writer_without_its_staging
    tests/test_cache_entry_transactions.py::test_interrupt_at_interrupts_whatever_sigint_disposition_is_inherited
    tests/test_cache_entry_transactions.py::test_interrupt_that_does_not_arrive_fails_the_child_with_a_diagnostic
    tests/test_cache_entry_transactions.py::test_participants_report_each_child_when_the_block_fails
    tests/test_cache_entry_transactions.py::test_interrupted_run_is_interrupted_when_sigint_is_inherited_ignored
---

# Detailed plan: Make the barrier's interrupt independent of the inherited SIGINT disposition

## Task

**Outcome served:** The two POSIX interrupted-run cases deliver an unblocked SIGINT under both default and ignored launch dispositions. If raising SIGINT returns, the staged runner unwinds and the controller receives the failing seam point and handler.

Files owned: `tests/txn_barrier.py`, `tests/test_cache_entry_transactions.py` (one new block at the end of the file), `docs/development/cache-transaction-contract.md` (one paragraph in "Test seam").

Depends on: None. The affected source on `origin/main` at `3d66d91c` matches the reviewed base `6d169ec5` (8.0.0).

Conflicts with: treesitter-chunker#612 shares `tests/test_cache_entry_transactions.py` in disjoint hunks. treesitter-chunker#643 may add markers in that file. treesitter-chunker#643 and treesitter-chunker#644 edit the cache contract's network audit, separate from “Test seam.” Part B of treesitter-chunker#613 owns `tests/test_installation_rollback.py`, the third barrier importer. This plan only runs a test there.

treesitter-chunker#590 reports `Failed: Timeout (>60.0s) from pytest-timeout` for `test_interrupted_run_never_leaves_a_live_writer_without_its_staging[run.after_launch]` and `[run.waiting]` in two four-worker smoke runs. The original launch disposition and stalled phase are unknown.

## Research summary

**An inherited, unblocked, ignored SIGINT reproduces both timeouts.** Python preserves an inherited `SIG_IGN`. In that state `signal.raise_signal(signal.SIGINT)` returns at `tests/txn_barrier.py:70`. The installer continues into the clone's 300 s wait (`chunker/grammar_management/core.py:1009`, `_transactions.py:1278`) on a shim that sleeps 3600 s (`tests/test_cache_entry_transactions.py:99`). In the reproduction, the parent's `child.finish()` was still waiting when the smoke tier's 60 s timeout fired (`scripts/run_ci_smoke.py:139`), ahead of the harness's 240 s safeguard (`tests/txn_barrier.py:25`).

Recorded foreground reproduction on unmodified Linux code, Python 3.14.10 with gcc. The starting shell had default, unblocked SIGINT. The second command deliberately sets the ignored disposition.

```bash
T=tests/test_cache_entry_transactions.py::test_interrupted_run_never_leaves_a_live_writer_without_its_staging
.venv/bin/python -m pytest "$T" -p no:cacheprovider --timeout=60 -q
bash -c "trap '' INT; exec .venv/bin/python -m pytest '$T' -p no:cacheprovider --timeout=60 -q"
```

| Launch | Host load (1-min) | Result |
| --- | --- | --- |
| Default SIGINT | 19.5 to 21.0 | `2 passed in 3.19s` |
| SIGINT inherited ignored | 27.2 at start, 16.6 at end | `2 failed in 123.65s`, each `Failed: Timeout (>60.0s) from pytest-timeout.` |

An independent foreground replay of the ignored launch with `-n 0 --timeout=10` on unmodified main produced `2 failed in 20.74s`. Both cases reported `Failed: Timeout (>10.0s) from pytest-timeout.`

In this reproduction the parent's frames are `tests/test_cache_entry_transactions.py:1184` (`child.finish()`), `tests/txn_barrier.py:192`, `:141` (`self._events.get(timeout=SAFETY_TIMEOUT)`), then `waiter.acquire(True, timeout)`. The issue records only the last frame. The earlier `child.expect("ready")` at `tests/test_cache_entry_transactions.py:1182` also reaches it.

A separate probe of the same child and barrier recorded these events at load 18.

| Point | SIGINT | `ready` after | Events after release |
| --- | --- | --- | --- |
| `run.after_launch` | default | 0.32 s | `run.after_launch:git` 0.02 s, `done` 0.13 s |
| `run.after_launch` | ignored | 0.35 s | `run.after_launch:git`, `run.waiting:git` 0.04 s, then nothing in 8 s; pidfile exists |
| `run.waiting` | default | 0.56 s | `run.waiting:git` 0.00 s, `done` 0.08 s |
| `run.waiting` | ignored | 0.40 s | `run.waiting:git` 0.00 s, then nothing in 8 s; pidfile exists |

The pidfile poll (`tests/txn_barrier.py:68`) and the final `process.wait()` after the group kill (`_transactions.py:1284–1288`) have no deadline. The reproduction does not establish the effect of host load on the original runs.

Two limits matter for diagnostics. With SIGINT blocked in the signal mask, installing the handler leaves the signal pending. A staged-process probe observed exit 70 and worker termination after unwinding. For an outer timeout inside `participants()`, the locked pytest-timeout plugin's POSIX signal method calls `pytest.fail`, which unwinds through the context manager. Its thread method calls `os._exit(1)` and bypasses that report.

On Linux with gcc, the revised prototype returned `9 passed` under each step 1 and 2 launch. All nine mutations produced the failures in step 3. Letting the `finish()` assertion escape `participants()` reproduced exit −9 before the terminal wait and exit 70 with the wait. The worker was inactive in both runs. The preceding fold’s three neighbour commands passed 16, two and one cases respectively. Ruff and Black passed for both edited test files.

**Frozen vocabulary.** The contract's seam table (`docs/development/cache-transaction-contract.md:1104-1118`) lists the stable point names, including `:1112`: "`run.after_launch` / `run.waiting` | Private: the first statement inside the launch guard, and just before the guarded wait". This plan adds no seam point and does not edit `_transactions.py`. `harness.error` is an event written by the test harness child, never by `_seam`.

## Changes

### `tests/txn_barrier.py` (modify)

- `LAUNCHER` — add, after `SAFETY_TIMEOUT` (`:25`) — `LAUNCHER: Sequence[str] = ()`, with the comment "Argv prefix for every child. A test may set it to a launcher that fixes the child's inherited state and then execs the command (treesitter-chunker#590)."
- `Child.__init__` — modify — add `*LAUNCHER,` before `sys.executable` in the `Popen` argv (`:97-98`). Initialize `self.latest: dict[str, Any] | None = None` after `self.seen` (`:93`).
- `Child._read_events` (`:125`) — modify — decode each line into `item`, assign `self.latest = item`, then call `self._events.put(item)`. This preserves the latest received event and its context fields even while it is waiting for the controller.
- `PRELUDE` imports — add — `import atexit`, before `import json`.
- `PRELUDE`, after `ARGS = sys.argv[3:]` — add — a child that has a `sigint` rule takes Python's own handler before anything else runs:

  ```python
  if any(rule.get("action") == "sigint" for rule in PAUSES):
      # The ``sigint`` action needs Python's own handler. A launcher can hand
      # down an ignored SIGINT (a shell ``&`` job without job control does), and
      # ``raise_signal`` is then a silent no-op (treesitter-chunker#590).
      signal.signal(signal.SIGINT, signal.default_int_handler)
  ```

  Children without a `sigint` rule keep today's behavior.
- `PRELUDE._harness_failure(message)` — add, above `_barrier`:

  ```python
  def _harness_failure(message):
      # Unwind first: the guarded shutdown in ``run_in_staging`` must run. The
      # event goes out as the interpreter exits, so the parent cannot kill
      # this child while it is still unwinding.
      atexit.register(emit, "harness.error", message=message)
      raise SystemExit(70)
  ```

  `os._exit` here would skip the group kill and reap in `_run_posix`'s `finally` (`_transactions.py:1280-1288`) and leave the staged process running. The prelude already uses exit codes 3 and 17 (`tests/txn_barrier.py:54`, `:64`).
- `PRELUDE._barrier`, `sigint` branch (`:65-71`) — modify — replace the `break` after `signal.raise_signal(signal.SIGINT)` with:

  ```python
  _harness_failure(
      f"SIGINT at {point} did not raise KeyboardInterrupt "
      f"(handler {signal.getsignal(signal.SIGINT)!r})"
  )
  ```

  `raise_signal` raises `KeyboardInterrupt` from inside the call when the handler is installed and the signal is not blocked, so this line runs only when the interrupt was lost.
- `Child._refuse_harness_error(item)` — add — return on ordinary events. For the terminal `harness.error`, form `message = f"child harness error: {item['message']}; seen {[e['event'] for e in self.seen]}"`. Call `self.process.wait(timeout=20)` before raising. The exit callback has written its event, but the child may still be alive when `Child.close()` runs. On `subprocess.TimeoutExpired`, raise `AssertionError(f"{message}; child exit timed out")` from that exception. For a return code other than 70, raise `AssertionError(f"{message}; unexpected exit {self.process.returncode}")`. On 70, raise `AssertionError(message)`. Each path preserves the seam and handler.
- `Child.expect` and `Child._next` — modify — call `self._refuse_harness_error(item)` directly after `self.seen.append(item)` (`:154`, `:181`).
- `Child.describe()` — add — return `f"txn child pid={self.process.pid} returncode={self.process.poll()} seen {[e['event'] for e in self.seen]} latest {self.latest!r}\n{self.stderr[-4000:]}"`.
- `participants()` (`:215-223`) — modify — add, between `try` and `finally`, a branch that writes each child's report before the children are killed:

  ```python
  except BaseException:
      # Without this an outer limit (pytest-timeout) hides what each child
      # last reported (treesitter-chunker#590).
      for child in children:
          sys.stderr.write(child.describe() + "\n")
      raise
  ```

  Catch `BaseException` so the POSIX signal timeout's `pytest.fail.Exception` reaches the report.
- `interrupt_at` docstring (`:237`) — modify — add: "The child takes Python's default SIGINT handler first. An interrupt that does not raise ends the child with exit status 70 and ``harness.error``."

Unchanged: `SAFETY_TIMEOUT`, the pidfile poll, every seam point, every existing test.

### `tests/test_cache_entry_transactions.py` (modify)

Append one block after `test_confirmed_later_run_does_not_clear_prior_staging_marks`. The module already imports the required helpers. In every `participants()` block, append each new `Child` to the yielded list before waiting for its first event.

- `INTERRUPT_PROBE` — add — child body:

  ```python
  emit("ready")
  wait()
  try:
      _transactions._seam("run.waiting", {"program": "probe"})
      emit("done", interrupted=False)
  except KeyboardInterrupt:
      emit("done", interrupted=True)
  ```

- `UNDELIVERED_INTERRUPT` — add — store the following child body as a raw triple-quoted string so the worker's source retains its newline escapes. Pass the cache root and pidfile as `ARGS`.

  ```python
  from pathlib import Path

  root, pidfile = Path(ARGS[0]), ARGS[1]
  worker = (
      "import os, sys, time\n"
      "with open(sys.argv[1] + '.tmp', 'w', encoding='utf-8') as handle:\n"
      "    handle.write(str(os.getpid()))\n"
      "os.replace(sys.argv[1] + '.tmp', sys.argv[1])\n"
      "time.sleep(3600)\n"
  )
  root.mkdir()
  staging = _transactions.create_staging(root)
  signal.signal(signal.SIGINT, signal.SIG_IGN)  # the interrupt cannot arrive
  emit("ready")
  wait()
  run = _transactions.run_in_staging(
      staging,
      [sys.executable, "-c", worker, pidfile],
      cwd=staging.path("builds"),
      timeout=2,  # reached only by a harness that carries on after a lost interrupt
  )
  emit("done", timed_out=run.timed_out)
  ```

- `SIGINT_STATE` — add — an independent Python child program. Print `ignored` for `signal.SIG_IGN` and `default` for `signal.default_int_handler`. Raise on any other value.
- `SIGINT_LAUNCHER` — add — a program that sets SIGINT to `signal.SIG_IGN` when `sys.argv[1] == "ignored"`, else `signal.SIG_DFL`, then calls `os.execv(sys.argv[2], sys.argv[2:])`. The process ID stays the child's.
- `POSIX_SIGINT` — add — `pytest.mark.skipif(sys.platform == "win32", reason="POSIX children inherit an ignored SIGINT")`.
- `_launched_with_sigint(inherited)` — add — return `[sys.executable, "-I", "-c", SIGINT_LAUNCHER, inherited]`.
- `_sigint_state(launcher)` — add — run `[*launcher, sys.executable, "-I", "-c", SIGINT_STATE]` with `check=True`, `capture_output=True`, `text=True` and `timeout=SAFETY_TIMEOUT`. Return its stripped stdout.
- `test_interrupt_at_interrupts_whatever_sigint_disposition_is_inherited[default|ignored]` — add, `@POSIX_SIGINT`, parameters `(monkeypatch, inherited)` — `launcher = _launched_with_sigint(inherited)`; `monkeypatch.setattr("tests.txn_barrier.LAUNCHER", launcher)`; assert `_sigint_state(launcher) == inherited` for both parameters. Then inside `participants()` start `Child(INTERRUPT_PROBE, [], pauses=[interrupt_at("run.waiting", program="probe")])`, `expect("ready")`, `release()`, `finish()`. Assert `done["interrupted"] is True`. Oracle: a separate process started through the same launcher, not the harness, proves each disposition, however pytest was launched.
- `test_interrupt_that_does_not_arrive_fails_the_child_with_a_diagnostic[expect|expect_any]` — add, `@POSIX_SIGINT`, parameters `(tmp_path, read)` — `pidfile = tmp_path / "worker.pid"`. Inside `try` and `participants()`: start `Child(UNDELIVERED_INTERRUPT, [tmp_path / "cache", pidfile], pauses=[interrupt_at("run.waiting", await_file=str(pidfile))])`, `expect("ready")`, `release()`. `child.finish()` (for `expect`) or `child.expect_any("done")` (for `expect_any`) must raise `AssertionError` matching `SIGINT at run.waiting did not raise KeyboardInterrupt`. Immediately after the caught assertion, before either test calls `poll` or `wait` or leaves the context, assert `child.process.returncode == 70`. Then assert no `done` in `child.seen` and `_gone(int(pidfile.read_text(encoding="utf-8")))`. Only after these, in `finally`, `_kill_pidfile(pidfile)`. Oracles: the operating system's exit status and process table. `finish` reads through `expect`; `expect_any` reads through `_next`.
- `test_participants_report_each_child_when_the_block_fails(capsys, monkeypatch)` — add on all platforms. Enter `pytest.raises(pytest.fail.Exception, match="boom")` around `participants()`. Register two children, each of which emits `ready` and blocks. Consume `ready` from both. On release, only the second emits `emit("ahead", phase="held")` and blocks again.
  Before releasing it, wrap **that child's** queue `put` with `monkeypatch`. Call the saved `put(item)` first, then set a `threading.Event` when `item` is the `ahead` event. Release the child, assert `queued.wait(SAFETY_TIMEOUT)`, leave the event queued, and call `pytest.fail("boom")`. This raises the same class as the plugin's signal timeout.
  Read `capsys.readouterr().err` once. Require a report for each actual PID with `returncode=None` and consumed history `['ready']`. Assert the first report ends its header with `latest {'event': 'ready'}` and the second with `latest {'event': 'ahead', 'phase': 'held'}`.
- `test_interrupted_run_is_interrupted_when_sigint_is_inherited_ignored[run.after_launch|run.waiting]` — add, `@POSIX_SHIM`, parameters `(tmp_path, shim, monkeypatch, point)` — `launcher = _launched_with_sigint("ignored")`; `monkeypatch.setattr("tests.txn_barrier.LAUNCHER", launcher)`; assert `_sigint_state(launcher) == "ignored"`; call `test_interrupted_run_never_leaves_a_live_writer_without_its_staging(tmp_path, shim, point)`. This runs the issue's cases with an installer child that inherits an ignored SIGINT; on main each fails after 60 s.

`INSTALL`, `INTERRUPTED`, the named test and `test_aborted_commit_lookup_fails_the_install` are not edited.

## Documentation impact

- `docs/development/cache-transaction-contract.md` — add one paragraph under “Test seam,” after “it never replaces behavior” (`:1078`). At `run.after_launch` or `run.waiting` the harness can raise SIGINT in the child's main thread once the named event file exists. The interrupt action installs Python's default handler and preserves the signal mask. If raising the signal returns, `SystemExit(70)` unwinds through staged-process shutdown. An exit callback then emits `harness.error`. The controller waits for the child's exit before raising the diagnostic. A timeout or status other than 70 is included in that diagnostic.
- `CHANGELOG.md`, `README.md`, `CONTRIBUTING.md` — none: test harness only, no user-visible behavior.

## Dependencies & order

Edit the barrier first, append the regression tests, then document the behavior and run Verification.

treesitter-chunker#612 edits the `INSTALL` child program and the commit-lookup regression starting at line 1199. This plan appends after `test_confirmed_later_run_does_not_clear_prior_staging_marks` (line 2317). Either can land first.

Related callers outside the smoke selection send SIGINT to ordinary Python children (`tests/test_cli_integration_advanced.py:310`, `:387` and `tests/test_verified_prewarm.py:595`). Static inspection shows the same dependency on delivery. `cli/main.py` installs no SIGINT handler and `scripts/run_platform_core.py:13` selects `TestSignalHandling::test_sigint_handling`. These tests were not run. When the implementation PR opens, `[executive]` file the follow-up and ask the reporter on treesitter-chunker#590 about the original launch conditions.

## Verification

Check shared headroom before each run. Use at least 6 GiB available memory and load below both 22 and the available core count. Inspect swap, memory pressure and effective cgroup limits. Run pytest serially in the foreground with the 60 s per-test limit. All counts below are for Linux with gcc. Without gcc the four installer cases skip. On Windows only the participant-report case runs.

1. Run the frontmatter's five node IDs under default, unblocked SIGINT. The POSIX wrapper sets the requested state before execing pytest so the mutation counts are reproducible from any parent disposition.

   ```bash
   run590() {
       local f=tests/test_cache_entry_transactions.py
       .venv/bin/python -I -c '
   import os, signal, sys
   handler = {"default": signal.SIG_DFL, "ignored": signal.SIG_IGN}[sys.argv[1]]
   signal.signal(signal.SIGINT, handler)
   signal.pthread_sigmask(signal.SIG_UNBLOCK, {signal.SIGINT})
   os.execv(sys.executable, [sys.executable, "-m", "pytest", *sys.argv[2:]])
   ' "$1" -n 0 -p no:cacheprovider -q --timeout=60 \
           "$f::test_interrupted_run_never_leaves_a_live_writer_without_its_staging" \
           "$f::test_interrupt_at_interrupts_whatever_sigint_disposition_is_inherited" \
           "$f::test_interrupt_that_does_not_arrive_fails_the_child_with_a_diagnostic" \
           "$f::test_participants_report_each_child_when_the_block_fails" \
           "$f::test_interrupted_run_is_interrupted_when_sigint_is_inherited_ignored"
   }
   run590 default
   ```

   Expect `9 passed`. Both disposition cases must assert the state of a separately execed probe before starting the barrier child.

2. Ignored-SIGINT reproduction. In the same foreground shell run `run590 ignored`. Expect `9 passed`, including both explicitly pinned disposition probes. On unmodified main the two original installer cases time out under this disposition.

3. Apply one mutation at a time to `tests/txn_barrier.py` in a disposable copy under inherited `TMPDIR` (use `mktemp -d` or `TemporaryDirectory`). For every row run `run590 default`, which exercises all five node IDs with unblocked SIGINT. Record the failing nodes, diagnostic and summary, then restore the unmutated copy before the next row.

   | Mutation | Edit | Failing cases and distinguishing evidence | Summary |
   | --- | --- | --- | --- |
   | `inherit_sigint_disposition` | Remove the prelude's handler installation. | Disposition probe `[ignored]` and both ignored-installer cases report `did not raise KeyboardInterrupt`. | `3 failed, 6 passed` |
   | `silent_undelivered_interrupt` | Restore `break` after `raise_signal`. | Both diagnostic readers get `done` and fail with `DID NOT RAISE`. | `2 failed, 7 passed` |
   | `exit_without_unwinding` | In `_harness_failure`, emit immediately and call `os._exit(70)`. | Both diagnostic readers see exit 70 but fail `_gone(worker_pid)` before fallback cleanup. | `2 failed, 7 passed` |
   | `drop_terminal_wait` | Replace only `self.process.wait(timeout=20)` in `_refuse_harness_error` with `pass`. | Both diagnostic readers fail the immediate `child.process.returncode == 70` assertion with `None == 70`. | `2 failed, 7 passed` |
   | `drop_participant_report` | Remove the report loop from `participants()`. | The participant-report test finds no PID header on stderr. | `1 failed, 8 passed` |
   | `report_only_exception` | Catch `Exception` instead of `BaseException`. | `pytest.fail("boom")` escapes reporting. The participant-report test finds no PID header. | `1 failed, 8 passed` |
   | `report_first_child_only` | Iterate over `children[:1]` in the report loop. | The participant-report test cannot find the second PID. | `1 failed, 8 passed` |
   | `report_consumed_events_only` | In `describe()`, substitute `self.seen[-1] if self.seen else None` for `self.latest`. | The second PID reports `ready`. The participant-report test expects `ahead` and its context. | `1 failed, 8 passed` |
   | `drop_next_refusal` | Remove the error check from `Child._next`. | Only diagnostic reader `[expect_any]` fails with `Regex pattern did not match` after reaching EOF. | `1 failed, 8 passed` |

   Under an ignored outer launch, removing the handler also breaks both original installer cases. That launch has its own expected failures and is outside the table's default-launch counts.

4. Run neighbouring barrier callers serially, one file per invocation.

   ```bash
   opts590=(-n 0 -p no:cacheprovider -q --timeout=60)
   .venv/bin/python -m pytest "${opts590[@]}" tests/test_validation_cache_transactions.py
   .venv/bin/python -m pytest "${opts590[@]}" \
       tests/test_cache_entry_transactions.py::test_grandchild_is_gone_before_publication \
       tests/test_cache_entry_transactions.py::test_parent_death_leaves_staging_unpublished_and_retained
   .venv/bin/python -m pytest "${opts590[@]}" \
       tests/test_installation_rollback.py::test_reader_waits_for_the_whole_commit
   ```

   The rollback reader exercises `expect_any("lock.contended", "lock.acquired")` on its ordinary success path.

5. Check formatting and the implementation diff.

   ```bash
   .venv/bin/ruff check --no-cache tests/txn_barrier.py tests/test_cache_entry_transactions.py
   .venv/bin/black --check --workers 1 tests/txn_barrier.py tests/test_cache_entry_transactions.py
   git diff --check
   git diff --stat
   ```

   `git diff --stat` lists exactly the three owned files. `scripts/mypy_gate.py` checks `chunker/` and `cli/`, which are unchanged; it still runs at PR closeout with the hosted smoke tier.

## Acceptance criteria

- [ ] On Linux with gcc, `run590 default` and `run590 ignored` each report `9 passed` for `automation.suite_command`'s cases with `--timeout=60`. Both state probes verify their named disposition in each run.
- [ ] Both diagnostic readers observe `child.process.returncode == 70` immediately after catching the assertion, before any test-side poll, wait or context cleanup. Both find the worker inactive before fallback cleanup. The participant-report case identifies both live child PIDs and the second child's queued event.
- [ ] Each of the nine mutations under `run590 default` produces the failing cases, text and count in step 3. The implementation PR records the passing and failing results.
- [ ] The three commands in step 4 pass, including the existing rollback reader.
- [ ] `git diff --stat` shows exactly the three owned files. The smoke timeout stays at 60 s and the barrier safety timeout stays at 240 s.
- [ ] Ruff, Black and `git diff --check` pass on the changed files.

## Owner decisions

None.

## Execution Policy

- execute: effort=medium, reason=small test-harness change in subprocess and signal code, with nine mutation runs

Closes Consiliency/treesitter-chunker#590
