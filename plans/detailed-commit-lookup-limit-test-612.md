---
automation:
  suite_command: >-
    MAKEFLAGS=-j1 .venv/bin/python -m pytest -n 0 -p no:cacheprovider -q
    tests/test_cache_entry_transactions.py::test_aborted_commit_lookup_fails_the_install
    tests/test_cache_entry_transactions.py::test_failed_compiler_probe_still_installs
---

# Detailed plan: Detect a missing commit-lookup timeout in the installer test

## Task
**Outcome served:** A test run detects when the three-second override fails to reach the real `git rev-parse HEAD` run.

Files owned: `tests/test_cache_entry_transactions.py`

Depends on: None. The relevant installer and test code at `6d169ec5` matches `origin/main` at `3d66d91c`.

Conflicts with: treesitter-chunker#590 shares the file. The two plans own different functions.

For treesitter-chunker#612, strengthen the existing parametrized install-abort test.
Keep its real Git shim, build, process cleanup and publication assertions. The three-second
override belongs to the test fixture. The installer retains its production timeout policy.

## Research summary

At `tests/test_cache_entry_transactions.py:158-159`, the child assigns the requested timeout and immediately appends that same input to `commit_limits`.
At `chunker/grammar_management/core.py:1561`, the ordinary lookup requests `min(30, self._build_timeout)`, so deleting the assignment gives the lookup **30 seconds** when the build gets 120.
The real `GrammarInstaller._run_staged` forwards its timeout to `_transactions.run_in_staging` and raises on a timeout or unconfirmed group (`chunker/grammar_management/core.py:924`).
The parent already expects exactly one value, checks each abort reason and inspects both publication destinations (`tests/test_cache_entry_transactions.py:1223`).

**Scratch reproduction on Linux, Python 3.14.10.** From the repo root, the following commands ran the copied test modules against the checkout's installer and fixtures. For the three historical runs, `scratch612` held the directory containing the saved test copies. Verification step 2 sets it to a fresh directory.

```bash
set -o pipefail
repo612=$(git rev-parse --show-toplevel)
file612=test_cache_entry_transactions.py
case612=test_aborted_commit_lookup_fails_the_install
run612() {
    TMPDIR="$scratch612/tmp" MAKEFLAGS=-j1 PYTHONDONTWRITEBYTECODE=1 \
        PYTHONPATH="$repo612" PYTEST_ADDOPTS= "$repo612/.venv/bin/python" -B -m pytest \
        -c "$repo612/pyproject.toml" -p no:cacheprovider -p tests.conftest -n 0 -q --color=no "$@"
}

run612 "$scratch612/old-mutant/$file612::$case612" | tee "$scratch612/old-mutant.log"
run612 "$scratch612/proposed/$file612::$case612" \
    "$scratch612/proposed/$file612::test_failed_compiler_probe_still_installs" | tee "$scratch612/proposed.log"
run612 "$scratch612/proposed-mutant/$file612::${case612}[escape]" | tee "$scratch612/proposed-mutant.log"
```

| Scratch copy | Exact result | Exit |
| --- | --- | --- |
| Current test with just the assignment deleted | `2 passed in 54.05s` | 0 |
| Proposed observer with the assignment present | `3 passed in 30.87s` | 0 |
| Proposed observer with just the assignment deleted | `E   assert [30] == [3.0]`, `1 failed in 22.70s` | 1 |

The escape fixture leaves the output pipe open after the Git leader exits
(`tests/test_cache_entry_transactions.py:105`). It exercises the same timeout forwarding
without waiting for the ordinary 30-second lookup timeout to expire. The recorded durations
above are pytest output. Only the observed argument determines whether the limit assertion passes.

## Changes

### `tests/test_cache_entry_transactions.py` (modify)

- `INSTALL` — modify the observation inside the existing child-side instrumentation block.
  Add only `from unittest.mock import patch`; `tests/txn_barrier.py:39` already imports
  `_transactions` into every child. Save `real_run_in_staging = _transactions.run_in_staging`
  beside `run_staged`. Leave the `StagedRun` import and the compiler-probe branch unchanged.
- `INSTALL.record_commit_run` — add a small pass-through function in that block.
  Read the keyword-only `timeout` at the boundary the real installer calls. Match the
  actual argument vector for the lookup and forward every argument to the saved runner.

  ```python
  def record_commit_run(staging, argv, *, timeout, **kwargs):
      if argv[1:] == ["rev-parse", "HEAD"]:
          commit_limits.append(timeout)
      return real_run_in_staging(staging, argv, timeout=timeout, **kwargs)
  ```

- `INSTALL._run_staged` — keep the timeout assignment and replace
  `commit_limits.append(commit_timeout)` with the following scoped call, directly
  beneath the assignment in the existing Git lookup branch.

  ```python
  with patch.object(_transactions, "run_in_staging", record_commit_run):
      return run_staged(staging, argv, what=what, **kwargs)
  ```

  The observer records before the runner can abort. The context manager restores the
  original on return or exception. Clone and build still take the ordinary path,
  including `make` with its 120-second build allowance (`chunker/grammar_management/core.py:1294`).
- `test_aborted_commit_lookup_fails_the_install[timeout]` and `[escape]` — strengthen
  these existing cases through the new observation. Keep the literal parent oracle
  `assert done["commit_limits"] == [3.0]`. An absent, duplicate or wrong lookup
  observation fails it. Update the comment and docstring to name **drop the commit-lookup
  limit** alongside the existing `swallow_commit_abort` mutation. Keep the fault-specific
  errors, absent grammar and download paths, and `finally` cleanup. Leave the `:131` comment unchanged.
  Docstring: replace the `swallow_commit_abort` sentence with "Mutation ``swallow_commit_abort``
  reports success. Mutation "drop the commit-lookup limit" (delete the ``kwargs["timeout"]``
  assignment in ``INSTALL``) gives the staged runner the ordinary 30-second limit." Comment above
  the limit assertion: `# The staged runner received the short limit for the lookup, exactly once.`

## Documentation impact

None. The change concerns the evidence a test collects. The installer API, cache format
and user-visible behavior keep their existing contracts.

## Dependencies & order

Implement the child observer first, then update the test commentary and run the controls.
treesitter-chunker#590 plans to append barrier regression tests to the shared file
and update the barrier helper used by the interrupted-writer test.
treesitter-chunker#612 owns only the `INSTALL` instrumentation and the commit-lookup
test commentary. Either change can land first. Apply by symbol if line numbers move.

## Verification

1. On POSIX with `cc`, `gcc` and `make`, run the frontmatter's
   `automation.suite_command` using the locked Python 3.14 environment. Expect three
   passes, including the failed-compiler-probe install. Windows skips the POSIX shim.
2. From the implementation checkout, paste the Research summary block from
   `set -o pipefail` through the closing `}` of `run612` (not the three evidence runs),
   then run the block below in the same shell.
   Create a fresh scratch copy for **drop the commit-lookup limit**. Delete precisely
   the assignment, run the escape case and require the specific assertion failure.

   ```bash
   (
       set -eu
       scratch612=$(mktemp -d)
       trap 'find "$scratch612" -depth -delete' EXIT
       mkdir "$scratch612/tmp" "$scratch612/verify"
       proof612=$scratch612/verify
       source612="$repo612/tests/$file612"
       assignment612='            kwargs["timeout"] = commit_timeout'
       test "$(rg -Fxc "$assignment612" "$source612")" -eq 1
       awk -v assignment="$assignment612" '$0 != assignment' "$source612" > "$proof612/$file612"
       status612=0
       run612 "$proof612/$file612::${case612}[escape]" > "$proof612/result.log" 2>&1 || status612=$?
       test "$status612" -eq 1
       rg -F 'assert done["commit_limits"] == [3.0]' "$proof612/result.log"
       rg -F 'assert [30] == [3.0]' "$proof612/result.log"
   )
   ```

3. Run the affected-file style checks and inspect the implementation diff.

   ```bash
   .venv/bin/ruff check --no-cache tests/test_cache_entry_transactions.py
   .venv/bin/black --check --workers 1 tests/test_cache_entry_transactions.py
   git diff --check -- tests/test_cache_entry_transactions.py
   git diff -- tests/test_cache_entry_transactions.py
   ```

   The ordinary Ruff, Black and `scripts/mypy_gate.py` repository gates still apply at PR closeout.

4. [executive] Once verification passes, use `Closes Consiliency/treesitter-chunker#612` in the implementation PR.

## Acceptance criteria

- [ ] `automation.suite_command` passes both abort cases with one observed timeout of
  `3.0`, the existing error for each fault and neither publication destination present.
- [ ] The same command passes `test_failed_compiler_probe_still_installs` through the shared child helper.
- [ ] The scratch mutation command exits zero only after pytest exits one at the limit
  assertion with actual `[30]` and expected `[3.0]`. No duration threshold is needed.
- [ ] The affected-file style and whitespace commands pass. The implementation diff
  contains only the two treesitter-chunker#612 edit locations identified above.

## Owner decisions

None.
