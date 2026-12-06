# Detailed plan: Count mypy error instances per signature in the baseline gate

## Task

**Outcome served:** standalone: a new mypy error that repeats an already-baselined message in the same file fails `scripts/mypy_gate.py`, and `--update` can lower an accepted count but never raise one.

Files owned: `scripts/mypy_gate.py`, `tests/test_type_gate_policy.py`, `tests/test_mypy_gate.py`, `docs/development/mypy-baseline.txt`, `CONTRIBUTING.md`, `docs/development/xfail-inventory.md`, `CHANGELOG.md`

Depends on: None. The research measurement is from `6d169ec5`. Resolve current `origin/main` again for the migration.

Conflicts with: treesitter-chunker#593 shares the gate, tests and docs and lands second. Remeasure if the accepted SHA moves. Source, lock or mypy config changes can move counts, including treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#570 (lock-changing parts), treesitter-chunker#678, treesitter-chunker#812 and treesitter-chunker#815. `CONTRIBUTING.md` is shared with treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#610, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#657, treesitter-chunker#666 and treesitter-chunker#678. `CHANGELOG.md` is shared with treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#570, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#678, treesitter-chunker#679, treesitter-chunker#812 and treesitter-chunker#815. treesitter-chunker#815 also shares `docs/development/xfail-inventory.md` and may shrink the baseline.

Implement treesitter-chunker#594: compare instance counts, not sets, and migrate the committed baseline to one line per accepted instance. No file under `chunker/` or `cli/` changes.

## Research summary

`scripts/mypy_gate.py:79-85` builds two sets and fails on `current - baseline`, so counts are ignored. `--update` at lines 101-113 writes `sorted(current)`. Reproduced on `6d169ec5` with the real gate logic and a fixed checker report (three instances, one baseline line):

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
import tempfile
from pathlib import Path
from scripts import mypy_gate

OLD = "chunker/a.py:10:5: error: Old debt  [misc]"
with tempfile.TemporaryDirectory() as tmp:
    mypy_gate.BASELINE = Path(tmp) / "baseline.txt"
    mypy_gate.BASELINE.write_text(mypy_gate._signature(OLD) + "\n", encoding="utf-8")
    mypy_gate._run_mypy = lambda: [OLD, OLD.replace(":10:5:", ":99:1:"), OLD.replace(":10:5:", ":120:")]
    print("check exit:", mypy_gate.main([]))
    print("update exit:", mypy_gate.main(["--update"]))
    print("baseline lines:", mypy_gate.BASELINE.read_text(encoding="utf-8").splitlines())
PY
```

```text
mypy gate OK: no new errors. Tracked debt: 1
check exit: 0
mypy baseline updated: 1 signatures (0 cleared)
update exit: 0
baseline lines: ['chunker/a.py: error: Old debt  [misc]']
```

Measured on `6d169ec5` (Linux, Python 3.14.10, locked mypy 1.17.0, the gate's own `MYPY_CMD`, cache in scratch): **1,994 error lines in 1,313 signatures**. 267 signatures have more than one instance, so 681 instances are invisible to the set comparison (largest count 25). The issue's example, the `no-untyped-def` signature in `cli/debug/commands.py`, has 9 instances. The baseline has 1,331 lines; mypy reports none absent from it, and 18 of its lines are no longer reported (cleared by code changes, `--update` not rerun). A warm-cache rerun gave identical lines.

Existing tests: `tests/test_type_gate_policy.py:88-95` (`test_update_removes_only_cleared_signatures`) reports two instances against one baseline line and expects exit 0, so it encodes the defect. `_assert_committed_form` at lines 109-116 requires `lines == sorted(set(lines))`. `tests/test_mypy_gate.py:13-21` (`_accept_current_errors`) seeds fixtures through a set. `tests/test_type_gate_policy.py` runs on Linux only (`.github/workflows/ci.yml:66`, `scripts/run_ci_smoke.py:103`); `tests/test_mypy_gate.py` runs on Linux, macOS and Windows (`scripts/run_platform_core.py:14`).

Platform facts: `.gitattributes:5` forces LF on the baseline; `_signature` (`scripts/mypy_gate.py:51-54`) turns `\` into `/` in the leading path only; `pyproject.toml:458` pins `python_version = "3.14"`. With `--platform darwin` mypy reports exactly the Linux lines. With `--platform win32` it reports 31 more instances in 21 signatures, all absent from the baseline (for example `Module has no attribute "flock"` in `chunker/grammar_management/_transactions.py`), so the simulated Windows view already exceeds the baseline. Native Windows was not measured. That is a separate, pre-existing defect and is not changed here.

In the original prototype, the five new policy tests and the new real-checker test fail on the `6d169ec5` gate and pass on the prototype. The plan text is authoritative; reformat with black.

## Changes

Design fixed by this plan:

- **Format: one line per accepted instance.** N identical lines accept N instances of that signature. Lines are sorted by code point, LF-terminated; the file is empty at zero debt. A count column (`<count>\t<signature>`) is rejected: it rewrites all 1,331 lines, adds parse failure states, and turns a lowered count into an added line. With repeated lines every existing line stays valid, the migration adds repeated accepted lines and removes cleared signatures, and `--update` stays literally remove-only: its diff has deletions only. After this plan, an added line in the baseline diff always means a reseed (treesitter-chunker#593).
- **Check:** fail when any signature has more current instances than baseline lines. Fewer instances still pass with the "newly cleared" note (unchanged).
- **`--update`:** refuse with exit 1 and an untouched file when any count is exceeded; otherwise write the current counts. It can remove lines and nothing else.
- **Determinism:** the written bytes depend only on the multiset of signatures: Python `sorted()` (code point, no locale), `newline="\n"`, `/` separators. Counts are authoritative for the view CI checks: Linux, locked environment, `python_version = "3.14"`. A platform difference cannot loosen the gate: the check fails only on an excess, and `--update` only removes, so an `--update` on a view with fewer instances makes CI fail closed. `MYPY_CMD` is not changed.

### `scripts/mypy_gate.py` (modify)

- module docstring — modify — describe instance counting and the line-per-instance file; keep the treesitter-chunker#587 sentence.
- `from collections import Counter` — add.
- `_read_baseline() -> Counter[str]` — add — one stripped non-empty line per accepted instance (same tolerant read as lines 80-84).
- `_format_baseline(counts: Counter[str]) -> str` — add — committed form.
- `_total(counts: Counter[str]) -> str` — add — `"{instances} instance(s) in {signatures} signature(s)"`.
- `main` — modify — as below. `_signature`, `_run_mypy`, `MYPY_CMD`, `BASELINE` and the missing-baseline check stay unchanged.

```python
def _format_baseline(counts: Counter[str]) -> str:
    return "".join(f"{s}\n" for s in sorted(counts.elements()))

# in main(), after the missing-baseline check:
lines = _run_mypy()
current = Counter(_signature(ln) for ln in lines)
baseline = _read_baseline()
over = sorted(s for s, n in current.items() if n > baseline[s])
```

Output contract (tests assert these substrings):

- Failure, to stderr: the existing header line; then per signature in `over` the line `  {s}  ({current[s]} now, baseline accepts {baseline[s]})` followed by every raw mypy line with that signature, stripped and indented six spaces (the gate cannot tell which instance is new, so it lists all locations); then a blank line and `{extra} new error instance(s) in {len(over)} signature(s); baseline holds {_total(baseline)} of tracked debt.` where `extra` is the sum of the excesses. With `--update` also print `Baseline not updated: --update only removes cleared instances.` Return 1. Write nothing.
- `--update` success: write `_format_baseline(current)` with `encoding="utf-8", newline="\n"`; print `mypy baseline updated: {_total(current)} ({cleared} cleared)`, where `cleared` is baseline instances minus current instances.
- Check success: `mypy gate OK: no new errors. Tracked debt: {_total(current)}` plus ` ({cleared} baseline instance(s) newly cleared — run --update)` when `cleared` is positive.

### `tests/test_type_gate_policy.py` (modify)

`OLD`, `CLEARED`, `NEW`, the `gate` fixture and `_report` stay. `MOVED` below is `OLD.replace(":10:5:", ":99:1:")`.

- module docstring — modify — add a treesitter-chunker#594 paragraph.
- `test_update_removes_only_cleared_signatures` — replace with `test_update_removes_only_cleared_instances` — the old body is the defect. Seed the baseline with `sig(OLD)` three times and `sig(CLEARED)` once; report `OLD, MOVED`; `main(["--update"]) == 0`; bytes equal `sig(OLD)` twice.
- `test_check_fails_on_extra_instance_of_baselined_signature` — add — report `OLD, CLEARED, MOVED`; `main([]) == 1`; stderr contains `f"{sig(OLD)}  (2 now, baseline accepts 1)"`, both `OLD` and `MOVED`, and `1 new error instance(s) in 1 signature(s)`; stderr does not contain `sig(CLEARED)`; baseline bytes unchanged.
- `test_update_refuses_extra_instance_of_baselined_signature` — add — report `OLD, MOVED`; `main(["--update"]) == 1`; bytes unchanged; `Baseline not updated` in stderr.
- `test_check_passes_at_or_below_the_baselined_count` — add — baseline `sig(OLD)` three times; three instances give exit 0 without `newly cleared`; two give exit 0 with `(1 baseline instance(s) newly cleared`; bytes unchanged.
- `test_update_writes_code_point_order_and_lf_from_any_host_spelling` — add — seed CRLF, unsorted bytes: `a.py`, `_x.py`, `B.py`, `_x.py`, `B.py` (each `chunker/<name>: error: Debt  [misc]\r\n`). Report `chunker/a.py:1:`, `chunker\_x.py:9:2:` (backslash), `chunker/B.py:3:`, `chunker/_x.py:4:` with message `error: Debt  [misc]`. `--update` returns 0 and the file equals the hand-written bytes `B.py`, `_x.py`, `_x.py`, `a.py`, each LF-terminated.
- `_assert_committed_form` — modify — `lines == sorted(lines)`; docstring "Sorted LF-terminated lines, one per accepted instance; empty at zero debt." Every other assertion stays. Uniqueness is replaced by the multiplicity meaning; nothing else is relaxed.
- `test_committed_form_rejects_noncanonical_bytes` — add — parametrized; `_assert_committed_form` raises `AssertionError` for: unsorted, CRLF, no final LF, blank line, leading space, trailing space.
- `test_committed_form_accepts_repeated_instance_lines` — add — `b""` and `b"a: error: x  [misc]\na: error: x  [misc]\nb: error: y  [misc]\n"` pass.
- `test_committed_baseline_is_sorted_and_unique` — rename to `test_committed_baseline_is_sorted_instance_lines`.

### `tests/test_mypy_gate.py` (modify)

- `_accept_current_errors` — modify — `sorted(mypy_gate._signature(line) for line in mypy_gate._run_mypy())` (no set), docstring "one line per current error instance".
- `test_real_checker_counts_instances_of_one_signature` — add — same `MYPY_CMD` and strict `mypy.ini` fixture shape as `test_real_checker_keeps_literal_values_in_diagnostic_messages` (line 145). Fixture `first: int = "a"\n`; seed; one baseline line. Append `second: int = "b"\n`; `_run_mypy()` returns two lines with one signature; `main([]) == 1` and stderr contains both raw lines; `main(["--update"]) == 1`; bytes unchanged. Seed again (two lines); `main([]) == 0`. Rewrite the fixture as `"\n\n" + first line`; `main([]) == 0` with `(1 baseline instance(s) newly cleared` on stdout; `main(["--update"]) == 0`; bytes equal `(signature + "\n").encode("utf-8")`.

### `docs/development/mypy-baseline.txt` (modify, generated — never hand-edit)

Regenerate with the one-off in "Dependencies & order" step 3. Expected at `6d169ec5`: 1,994 lines, 1,313 distinct; `git diff --numstat` shows `681 18`.

## Documentation impact

- `CONTRIBUTING.md` — modify — in the paragraph at lines 133-140, replace the sentence starting "`--update` only removes cleared signatures" with: the baseline holds one line per accepted error instance; the gate fails when mypy reports more instances of a signature than the baseline holds lines for it (treesitter-chunker#594); `--update` only removes lines and fails, leaving the file unchanged, when any signature exceeds its count (treesitter-chunker#587); run `--update` on Linux in the locked environment, the view CI checks. Do not add a line containing the full `uv run --locked --all-extras python scripts/mypy_gate.py` command: `test_type_commands_match_ci` allows exactly one.
- `docs/development/xfail-inventory.md` — modify the full sentence after the historical counts at lines 21-24. “CI runs `scripts/mypy_gate.py`, a **baseline-relative** gate. It fails when a signature has more error instances than `docs/development/mypy-baseline.txt` holds lines for it (one line per accepted instance). Shrinking the baseline records cleared debt.”
- `CHANGELOG.md` — add — under `## [Unreleased]` / `### Changed` (create above `## [8.0.0]` if absent): the gate now counts instances, the baseline holds one line per accepted instance, `--update` still only removes lines, with the migrated totals (treesitter-chunker#594).
- `docs/development/traceability-matrix.md:71` — no change; it records the audited commit.

## Dependencies & order

1. Branch from current `origin/main`. Change the script and both test files. Both test files pass at this point (the committed-form test still reads the old file, which is also valid in the new form). The gate itself now fails on the old baseline (267 signatures over at `6d169ec5`); that is expected until step 3.
2. [executive] Refresh `origin/main` before measuring. From the implementation checkout root, run the following blocks in order in one Bash session on Linux with Python 3.14. Both Git comparisons and the measurement use the same SHA. Keep every checker input (including dependencies and mypy settings) out of this PR's diff. Only the seven owned files may change.
3. Create a private export of that SHA and install its locked dependencies into separate scratch. Capture raw diagnostics with the exported gate's checker arguments, explicit configuration and an empty cache. The checkout supplies neither checker sources nor import paths.

```bash
set -euo pipefail
clean=(env -i "HOME=$HOME" "PATH=$PATH" "TMPDIR=${TMPDIR:?}" LC_ALL=C.UTF-8)
base_git=("${clean[@]}" git -C "$PWD")
base_sha=$("${base_git[@]}" rev-parse --verify 'origin/main^{commit}')
"${base_git[@]}" diff --quiet "$base_sha" -- chunker cli uv.lock pyproject.toml
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/base"
printf '%s\n' "$base_sha" > "$work/base.sha"
"${base_git[@]}" archive "$base_sha" | tar -x -C "$work/base"
"${clean[@]}" UV_PROJECT_ENVIRONMENT="$work/env" uv sync --directory "$work/base" \
  --python 3.14 --locked --all-extras --no-install-project
"${clean[@]}" "$work/env/bin/python" -I - "$work" <<'PY'
import runpy, subprocess, sys
from pathlib import Path

assert sys.platform == "linux" and sys.version_info[:2] == (3, 14)
work = Path(sys.argv[1])
root = work / "base"
cmd = runpy.run_path(str(root / "scripts/mypy_gate.py"))["MYPY_CMD"]
proc = subprocess.run(
    [cmd[0], "-I", *cmd[1:], "--config-file", "pyproject.toml",
     "--cache-dir", str(work / "cache"), "--no-pretty", "--show-error-codes"],
    cwd=root, capture_output=True,
)
(work / "mypy.stdout").write_bytes(proc.stdout)
(work / "mypy.stderr").write_bytes(proc.stderr)
if proc.stderr or proc.returncode not in (0, 1) or (
    proc.returncode == 1 and not any(b" error:" in line for line in proc.stdout.splitlines())
):
    raise SystemExit(f"checker incomplete ({proc.returncode}): {proc.stderr!r}")
PY
```

Generate the candidate file from that saved stdout and the **exported** baseline. A signature absent at the accepted SHA stops the write.

```bash
"$work/env/bin/python" -I - "$work" <<'PY'
import runpy, sys
from collections import Counter
from pathlib import Path

work = Path(sys.argv[1])
gate = runpy.run_path("scripts/mypy_gate.py")
path = Path("docs/development/mypy-baseline.txt")
accepted = (work / "base" / path).read_text(encoding="utf-8").splitlines()
raw = (work / "mypy.stdout").read_text(encoding="utf-8").splitlines()
current = Counter(gate["_signature"](line) for line in raw if " error:" in line)
assert len(accepted) == len(set(accepted)), "base already migrated"
assert set(current) <= set(accepted), sorted(set(current) - set(accepted))
path.write_bytes(gate["_format_baseline"](current).encode("utf-8"))
for key in sorted(set(accepted) - set(current)):
    print("dropped (no longer reported):", key)
print(f"{current.total()} instances in {len(current)} signatures")
PY
```

4. Retain the base SHA and raw checker output with the review evidence. Include the SHA, generator totals, dropped signatures, diff size and independent byte comparison from Verification in the PR body.
5. [executive] Before merge, compare the latest accepted SHA with the recorded one. If it moved, rebase and repeat steps 2–4 from a fresh export and empty cache, including after a lock, config or source change. Read the “Mypy” step for the final CI merge against that SHA. Require the measured totals and no “newly cleared” note. Recheck pending source PRs against the counted gate when their earlier checks used the set gate.
6. [executive] At plan review, file the simulated Windows-view gap in its own issue using the recorded diagnostics. Native Windows verification belongs there.
7. treesitter-chunker#593 starts after this PR merges. Use this closing line in the implementation PR.

```text
Closes Consiliency/treesitter-chunker#594
```

## Verification

```bash
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_type_gate_policy.py tests/test_mypy_gate.py
uv run --locked --all-extras python scripts/mypy_gate.py
BLACK_NUM_WORKERS=2 uv run --locked --all-extras black --check chunker/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
git diff --check
```

Before the script change, the five new or replaced policy tests and the new real-checker test must fail on the `6d169ec5` gate (observed: 5 failed and 1 failed).

Check per-signature allowances independently in the same shell as step 3. This oracle examines the saved raw lines and uses no gate helpers. A one-instance transfer between two repeated signatures must fail the same comparison even though both aggregate counts are preserved.

```bash
"${base_git[@]}" diff --quiet "$base_sha" -- chunker cli uv.lock pyproject.toml
"${base_git[@]}" diff --numstat "$base_sha" -- docs/development/mypy-baseline.txt
"$work/env/bin/python" -I - "$work" <<'PY'
import re, sys
from collections import Counter
from pathlib import Path

work = Path(sys.argv[1])
counts = Counter()
for line in (work / "mypy.stdout").read_text(encoding="utf-8").splitlines():
    if " error:" not in line:
        continue
    prefix, separator, message = line.partition(": error:")
    match = re.fullmatch(r"(.+?):[0-9]+(?::[0-9]+)?", prefix)
    assert separator and match, line
    counts[match[1].replace("\\", "/") + separator + message] += 1

path = Path("docs/development/mypy-baseline.txt")
old = set((work / "base" / path).read_text(encoding="utf-8").splitlines())
assert counts.keys() <= old


def verify_instance_bytes(data):
    expected = "".join((key + "\n") * n for key, n in sorted(counts.items()))
    assert data == expected.encode("utf-8"), "per-signature allowance mismatch"


verify_instance_bytes(path.read_bytes())
print(counts.total(), "instances,", len(counts), "signatures,", len(old - counts.keys()), "dropped")
# Negative control on a copy. Keep both keys and the same number of lines.
repeated = [key for key, n in counts.items() if n > 1]
if len(repeated) >= 2:
    lines = path.read_bytes().decode("utf-8").splitlines()
    lines[lines.index(repeated[0])] = repeated[1]
    shifted = "".join(line + "\n" for line in sorted(lines)).encode("utf-8")
    try:
        verify_instance_bytes(shifted)
    except AssertionError:
        print("shifted allowance rejected")
    else:
        raise AssertionError("oracle accepted a shifted allowance")
PY
```

At `6d169ec5` the expected diff is 681 additions and 18 deletions, the totals are 1,994 instances in 1,313 signatures with 18 dropped, and the oracle rejects the shifted allowance. On the freshly measured SHA, use its own results. The candidate gate must print the measured totals with no “newly cleared” note. Compare `sha256sum docs/development/mypy-baseline.txt` before and after `uv run --locked --all-extras python scripts/mypy_gate.py --update`.

Discriminating mutations (apply one at a time to `scripts/mypy_gate.py`, run `tests/test_type_gate_policy.py`, revert). Each row was run against the prototype with that file. `test_real_checker_counts_instances_of_one_signature` covers the first row with real mypy; it was observed failing on the `6d169ec5` gate, which has that set comparison.

| Mutation | Must fail |
|---|---|
| `over = sorted(set(current) - set(baseline))` | `test_check_fails_on_extra_instance_of_baselined_signature`, `test_update_refuses_extra_instance_of_baselined_signature` |
| `_format_baseline` uses `sorted(counts)` | `test_update_removes_only_cleared_instances` |
| `--update` writes `_format_baseline(current \| baseline)` | `test_update_removes_only_cleared_instances`, `test_update_clearing_the_last_signature_leaves_an_empty_file` |
| `sorted(counts.elements(), key=str.lower)` | `test_update_writes_code_point_order_and_lf_from_any_host_spelling` |
| `_signature` drops `.replace("\\", "/")` | `test_update_writes_code_point_order_and_lf_from_any_host_spelling` |
| `newline="\r\n"` in the write | `test_update_writes_lf_terminated_sorted_lines` |
| failure branch prints no raw lines | `test_check_fails_on_extra_instance_of_baselined_signature` |
| test file: `_assert_committed_form` back to `sorted(set(lines))` | `test_committed_form_accepts_repeated_instance_lines`; also `test_committed_baseline_is_sorted_instance_lines` after the step 3 migration |

## Acceptance criteria

- [ ] `test_check_fails_on_extra_instance_of_baselined_signature` and `test_real_checker_counts_instances_of_one_signature` pass, and both fail against the `6d169ec5` gate.
- [ ] `test_update_removes_only_cleared_instances` and `test_update_refuses_extra_instance_of_baselined_signature` pass: `--update` lowers a count and never raises one.
- [ ] `test_committed_baseline_is_sorted_instance_lines` and `test_committed_form_rejects_noncanonical_bytes` pass on the migrated file, which must equal the independent reconstruction from the saved base diagnostics byte for byte. The shifted allowance fails. The base is still current and `git diff --quiet origin/main -- chunker cli uv.lock pyproject.toml` succeeds.
- [ ] On Linux 3.14 in the locked environment `python scripts/mypy_gate.py` exits 0 with no "newly cleared" note, and `--update` leaves the file byte-identical. The final Linux CI merge check reports the same exact counts with no “newly cleared” note.
- [ ] Every mutation in the table fails its named test; ruff, black and `git diff --check` are clean.

## Owner decisions

None.
