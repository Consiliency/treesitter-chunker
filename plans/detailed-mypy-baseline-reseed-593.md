# Detailed plan: Add a guarded, reviewable mypy baseline reseed (`--reseed <base>`)

## Task

**Outcome served:** standalone: after a mypy upgrade that rewords diagnostics on unchanged code, one documented command rewrites the baseline and prints every added and removed instance; it requires accepted project sources at the named base commit, and `--update` stays remove-only.

Files owned: `scripts/mypy_gate.py`, `tests/test_type_gate_policy.py`, `tests/test_mypy_gate.py`, `CONTRIBUTING.md`, `docs/development/xfail-inventory.md`, `CHANGELOG.md`

Depends on: treesitter-chunker#594 merged (`plans/detailed-mypy-signature-counts-594.md`). This plan uses its `_read_baseline`, `_format_baseline`, `_total`, the `Counter` comparison and the line-per-instance baseline. It does not touch `docs/development/mypy-baseline.txt`.

Conflicts with: treesitter-chunker#594 shares the gate, tests and docs and lands first. `CONTRIBUTING.md` is shared with treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#610, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#657, treesitter-chunker#666 and treesitter-chunker#678. `CHANGELOG.md` is shared with treesitter-chunker#357, treesitter-chunker#543, treesitter-chunker#570, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#678, treesitter-chunker#679, treesitter-chunker#812 and treesitter-chunker#815. treesitter-chunker#815 also shares `docs/development/xfail-inventory.md` and may shrink the baseline.

Implement treesitter-chunker#593 as `python scripts/mypy_gate.py --reseed <base-commit>`, with the procedure in `CONTRIBUTING.md`.

## Research summary

There is no reviewable way to add baseline lines. `--update` refuses any addition (`scripts/mypy_gate.py:95-100` at `6d169ec5`; treesitter-chunker#594 keeps the refusal per instance). `CONTRIBUTING.md:135-136` says to "measure and reconcile the baseline from unchanged accepted code" and names no tool. The only code that writes additions is the fixture helper `_accept_current_errors` (`tests/test_mypy_gate.py:13-21`). Shown on `6d169ec5` with the real gate and a fixed report in which one message is reworded:

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
import tempfile
from pathlib import Path
from scripts import mypy_gate

OLD = "chunker/a.py:10:5: error: Old debt  [misc]"
BEFORE = "chunker/b.py:3: error: Cleared debt  [misc]"
AFTER = "chunker/b.py:3: error: Cleared debt, reworded  [misc]"
with tempfile.TemporaryDirectory() as tmp:
    mypy_gate.BASELINE = Path(tmp) / "baseline.txt"
    accepted = "".join(mypy_gate._signature(line) + "\n" for line in (OLD, BEFORE))
    mypy_gate.BASELINE.write_text(accepted, encoding="utf-8")
    mypy_gate._run_mypy = lambda: [OLD, AFTER]
    for argv in ([], ["--update"], ["--reseed", "HEAD"]):
        code = mypy_gate.main(argv)
        same = mypy_gate.BASELINE.read_text(encoding="utf-8") == accepted
        print(argv, "exit:", code, "baseline unchanged:", same)
PY
```

```text
[] exit: 1 baseline unchanged: True
['--update'] exit: 1 baseline unchanged: True
['--reseed', 'HEAD'] exit: 1 baseline unchanged: True
```

(stderr omitted; today `--reseed` is an ignored argument, so the third row is a plain failing check.)

Facts the design rests on, all read at `6d169ec5`:

- The existing gate starts mypy on `chunker/` and `cli/` with relative arguments and inherited cwd (`scripts/mypy_gate.py:29-38,58-63`). The baseline has 1,319 package and 12 CLI lines. The checker can also read local config and imported stubs. On the recorded two-file fixture, an extra root `mypy.ini` swapped allowances (2, 1) to (1, 2) without changing either key or the total.
- The locked checker is mypy 1.17.0 (`uv.lock:657-659`; `pyproject.toml:76` allows `mypy>=1.9.0`). `pyproject.toml:458` pins `python_version = "3.14"`.
- The gate runs in CI once, on Linux (`.github/workflows/ci.yml:225`, `.github/workflows/release.yml:74`). Measured with the gate's own command: `--platform darwin` gives exactly the Linux lines; `--platform win32` gives 31 more instances in 21 signatures. A reseed on a Windows view would add lines CI never reports, which later hide real new Linux errors. So a reseed must run on Linux.
- `tests/test_type_gate_policy.py:191-197` (`test_type_commands_match_ci`) requires exactly one line containing `uv run --locked --all-extras python scripts/mypy_gate.py` in `CONTRIBUTING.md`. A documented reseed command is a second such line, so this plan pins it exactly instead of leaving the test to fail.
- `scripts/ci_changes.py:60` already routes a baseline change to the code tier, so a reseed PR gets the full CI type gate.

The original prototype reproduced two failure modes. A second run against the same base reported zero additions after its first write, and invoking the checker from another directory admitted diagnostics from that directory. The same prototype kept a CRLF working file when its counts matched and accepted a trailing `--dry-run` on a writing invocation.

## Changes

- Run `python scripts/mypy_gate.py --reseed <base>` on Linux. Read the old counts from that exact commit, check its accepted source with the reviewed lock/config, report both signed deltas and write the canonical output only if its bytes differ.
- A missing baseline, malformed reseed invocation, invalid or unaccepted base, candidate edit, or unusable lock/environment returns 2 before mypy checks sources. Preserve the working baseline on every refusal and checker failure. A checker crash raises the existing `RuntimeError`.
- A dedicated migration can change only `uv.lock`, `pyproject.toml` and the generated baseline. Compare tracked files throughout the repo, and refuse untracked or ignored project Python and stub files. The local accepted ref proves ancestry. Refresh it before the documented command to establish currency.
- Ordinary check and shrink-only update retain treesitter-chunker#594 semantics. Only the migration command writes accepted additions.

### `scripts/mypy_gate.py` (modify)

- Document the reseed. Define `ROOT = Path(__file__).resolve().parents[1]`, `BASELINE_REL = "docs/development/mypy-baseline.txt"`, `BASELINE = ROOT / BASELINE_REL`, `SOURCE_ROOTS = ("chunker/", "cli/")`, `ACCEPTED_REF = "origin/main"` and `RESEED_PLATFORM = "linux"`. Use `*SOURCE_ROOTS` for the gate's two existing checker arguments.
- In `main` keep the missing-baseline check first. Route any occurrence of the exact token `--reseed` or a token beginning `--reseed=` through strict parsing. Only `len(argv) == 2 and argv[0] == "--reseed" and argv[1] and not argv[1].startswith("-")` succeeds. Otherwise print `usage: mypy_gate.py [--update | --reseed <base-commit>]` to stderr and return 2 before Git, mypy or writing.
- Add `ReseedRefusedError`. Use one Git helper for every read, including exports and blob reads. Anchor it with `git -C ROOT`; drop inherited `GIT_*` variables (including `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR` and `GIT_INDEX_FILE`). Treat stdout as bytes. Decode only known UTF-8 blobs or ASCII SHAs. Distinguish status 1 of the ancestry check from Git failures. On refusal print `mypy baseline reseed refused: <reason>` to stderr.
- In `_reseed_precheck(base)`, require the Linux CI view. Resolve `git rev-parse --verify --quiet --end-of-options "<base>^{commit}"`; give the supplied name and “does not name a commit” on lookup failure. Require `git merge-base --is-ancestor <sha> origin/main`; report an unmerged base or an unavailable accepted ref before measurement.
- Collect the union of `git diff --no-renames --name-only -z <sha> HEAD --`, `git diff --cached --no-renames --name-only -z HEAD --` and `git diff --no-renames --name-only -z --`. Comparing each layer catches a staged change undone only in the working file. Also read `git ls-files -v -z`: Git hides edits to paths marked assume-unchanged (lowercase tag) or skip-worktree (`S`) from every diff above. For each such tracked path outside the allowlist, independently compare the working file type and Git-normalized contents (`git hash-object --path=<path> -- <path>`) with the accepted entry (`git rev-parse <sha>:<path>`, plus its mode). For an accepted symlink (Git mode `120000`), do not follow it: require the working path to be a symlink and compare `os.readlink(os.fsencode(path))` with the raw `git cat-file blob <sha>:<path>` bytes. Refuse a mismatch or a missing file before invoking mypy. Refuse paths outside the three allowed files, including docs and all Python outside the checked roots. A rename exposes both paths.
- Enumerate untracked paths with `git ls-files --others -z` across the repo, including ignored files. Exclude only known root install/cache material isolated from the export, e.g. the project's local `.venv/` and `.mypy_cache/`. Apply these exclusions only to untracked material. Split bytes on NUL and test `p.endswith((b".py", b".pyi"))` before decoding. Display ordinary UTF-8 names indented two spaces, escaping control and undecodable bytes so each path occupies one line. Report “files differ from <sha>” and “if these are upstream changes, rebase onto origin/main and retry”.
- Read both reviewed overlay files as regular-file bytes and keep that snapshot through measurement. Parse `[[package]]` for the mypy version in each lock with `tomllib`; fail clearly for an unusable lock. Read old counts from `git show <sha>:docs/development/mypy-baseline.txt` every time, by sharing a text-to-counts parser with treesitter-chunker#594’s `_read_baseline()`. The working baseline is only an output destination and byte-comparison target.
- In a `tempfile.TemporaryDirectory()` create an empty export directory, a sibling cache and a sibling environment. Extract `git archive --format=tar <sha>` into the export (Python 3.14 `tarfile`, data filter). Overlay only the captured `uv.lock` and `pyproject.toml`. Invoke `uv sync --project <export> --python 3.14 --locked --all-extras --no-install-project` with `UV_PROJECT_ENVIRONMENT=<private-env>`, cwd at the export. Build the child environment from the needed OS variables and inherited disk `TMPDIR`, omitting caller Python, mypy, virtualenv and uv overrides. Report sync failures before writing. Query the prepared interpreter with `-I -c 'import importlib.metadata as m; print(m.version("mypy"))'`; require the installed version to equal the overlaid lock.
- Extend `_run_mypy` with optional invocation arguments for the reseed. Run `<private-env>/bin/python -I -m mypy chunker/ cli/` with the ordinary gate flags, `--config-file <export>/pyproject.toml` and `--cache-dir <private-cache>`, explicit `cwd=<export>` and the clean environment. Preserve `_run_mypy()` for existing callers and retain its exit/stderr checks. The review must check any import-path or plugin change in the overlay against the export and its locked environment.
- After a successful checker run, compute `current = Counter(_signature(line) for line in lines)`, `added = current - base_counts` and `removed = base_counts - current`. Print each positive difference once per signature in sorted order, with its signed count and a tab. Print the resolved SHA and both lock versions in the format pinned below. If both locks name the same version print `mypy version: <version> (unchanged)`. Compare `_format_baseline(current).encode("utf-8")` with `BASELINE.read_bytes()`. Write only on a byte difference, including an unsorted/CRLF file with equal counts. Never write through the existing path: before the checker runs, `os.lstat(BASELINE)` must show a regular file, so refuse a symlink baseline with exit 2. On a byte difference write a same-directory temporary regular file, copy the baseline's permission bits, flush and `os.replace` it over the baseline; a hard-linked baseline therefore gets a fresh inode and the other link keeps its bytes. Return 0.

### `tests/test_type_gate_policy.py` (modify)

Use a disposable real Git repository under pytest's `tmp_path`. Its **accepted** commit includes a README, the new gate, `chunker/a.py`, `cli/main.py`, `notes.py`, a minimal `pyproject.toml`, a mypy 1.17.0 lock, the baseline at its real relative path (one `OLD`, one `CLEARED`) and an ignore rule for `chunker/_generated.py`. Record its SHA and local ref `accepted`. Patch `ROOT`, `BASELINE`, `ACCEPTED_REF` and the host guard for the fixture. Then bump the working lock to 1.18.0. Run **all** fixture Git calls, including init, with a clean Git environment, hooks disabled and signing off. Use the identity setup at `tests/test_git_aware_contract.py:20-27` and environment, hooks and signing precedent at `tests/fixtures/governed_scope/recipe.py:27-47`.

For policy tests stub only environment provisioning/version and the checker process as appropriate. The fixed report is `OLD`, `OLD` at `:99:1:`, and `chunker/b.py:3: error: Cleared debt, reworded  [misc]`. Adapt the fixture's `_report` stub to accept the optional reseed keywords. Refusals assert exact baseline bytes and make the checker raise if called. Usage cases also make Git raise if called.

- `test_reseed_reports_every_delta_and_writes_committed_form` — commit only the lock bump. Reseed twice against the original SHA. Both runs must print the same hand-written report (replace `<TAB>` with one tab), including when the output is already present:

```text
mypy baseline reseed on unchanged sources at <base>
mypy version: 1.17.0 -> 1.18.0
ADDED: 2 instance(s) in 2 signature(s)
  +1<TAB>chunker/a.py: error: Old debt  [misc]
  +1<TAB>chunker/b.py: error: Cleared debt, reworded  [misc]
REMOVED: 1 instance(s) in 1 signature(s)
  -1<TAB>chunker/b.py: error: Cleared debt  [misc]
Baseline: 2 instance(s) in 2 signature(s) -> 3 instance(s) in 2 signature(s)
```

  Expect the `chunker/a.py` line twice and the reworded `chunker/b.py` line once, sorted with final LF. Assert the second call skips the write (spy on the writer) and `main([]) == 0`. Only after committing the matching output and advancing the fixture's accepted ref to that commit, use its SHA to assert zero deltas and unchanged version.
- `test_reseed_canonicalizes_equal_working_counts` — prefill the three expected lines unsorted with CRLF. Assert the same base-relative report, canonical bytes and `_assert_committed_form`. With no reported debt assert zero bytes and signed removals against the committed base.
- `test_reseed_refuses_candidate_source_changes` — parametrize `edited` (CLI edit), `committed` (commit CLI edit), `staged-new`, `staged-undone` (index differs, worktree restored), `deleted`, `outside` (edit tracked `notes.py`), `root-stub` (untracked `tree_sitter.pyi`), `extra` (untracked `extra.py`), `unicode` (untracked `chunker/météo.py`), `ignored` (ignored generated Python), and `other-tracked` (commit a README change). Each returns 2, lists the offending path and preserves the bytes before mypy.
- `test_reseed_accepts_isolated_install_and_cache_material` — add untracked `.venv/lib/installed.py` and a compiled cache file. Record the cwd, arguments and environment for uv and the checker. At sync time verify both overlay files byte for byte, the private environment destination and absence of working-only files. At checker launch verify the export cwd, explicit config, fresh cache and absence of caller import paths.
- `test_reseed_checks_assume_unchanged_paths` — mark tracked `notes.py` assume-unchanged in the fixture. Clean, the reseed passes. After a local edit to `notes.py` it returns 2, names `notes.py`, skips the checker and preserves the baseline bytes. Repeat with a tracked symlink marked assume-unchanged: clean, the reseed passes; retargeted, it returns 2 and names the link.
- `test_reseed_never_writes_through_a_linked_baseline` — two cases. (1) The working baseline is a symlink to tracked fixture source: expect 2 before mypy runs, and the source bytes unchanged. (2) The working baseline is a regular file hard-linked to that source with different counts: expect the canonical baseline written, the baseline now a separate inode, and the source bytes unchanged.
- `test_reseed_refuses_a_base_that_is_not_accepted` — commit a candidate CLI edit and name its own `HEAD`. Expect 2 and the SHA and accepted ref in the reason. `test_reseed_refuses_an_unknown_base` requires `'no-such-ref' does not name a commit`.
- `test_reseed_ignores_an_ambient_git_location` — construct a second clean repo, set its `GIT_DIR`, `GIT_WORK_TREE`, `GIT_COMMON_DIR` and `GIT_INDEX_FILE` in the caller, and edit `cli/main.py` in the intended repo. Expect 2 and the intended path. Fixture Git operations also remain confined to their requested repository.
- `test_reseed_explains_advanced_main` — advance the accepted ref with a checked source edit on another fixture branch. From the older checkout, reseed against that advanced ref. Expect 2, the path and the rebase hint.
- `test_reseed_usage_errors_change_nothing` — cover missing/empty base, a dash-prefixed value, `--update` in either order, trailing `--dry-run`, repeated `--reseed`, extra positional, leading positional and `--reseed=HEAD`. All return 2 and print usage.
- `test_reseed_real_checker_uses_only_the_export` — use real locked mypy, substituting only the provisioning step with the test interpreter (use its actual locked version in this fixture). The accepted repo has an empty baseline, package markers for both roots, `chunker/a.py` below and `[tool.mypy] disallow_untyped_defs = false`. Enable that setting in the reviewed overlay. Invoke reseed from a second directory with matching roots. Assert the only added line and only baseline line is `chunker/a.py: error: Function is missing a return type annotation  [no-untyped-def]`.

  ```python
  from fold_input import value
  x: int = value
  def f():
      pass
  ```

  Use the gate's existing `--ignore-missing-imports`. For `cwd`, put `value: int = "foreign"` in the caller's `cli/foreign_marker.py`. For `config`, include a competing root `mypy.ini` with `disallow_untyped_defs = False` on the fixture's accepted base, and an untracked working-only config in the cwd case. For `stub`, point caller `MYPYPATH` and `PYTHONPATH` to an external `fold_input.pyi` declaring `value: str`. With real mypy the foreign cwd reports its marker, implicit config clears the expected finding, and the leaked stub adds an assignment error.
- `test_reseed_refuses_mypy_that_is_not_the_locked_version` — private interpreter reports 1.17.0 against the 1.18.0 lock. Expect 2 and both versions. `test_reseed_refuses_off_the_ci_platform` pins the default to `linux` and requires 2 on an unsupported host. `test_reseed_leaves_the_baseline_when_the_checker_crashes` requires the existing exception and unchanged bytes.
- `test_update_stays_remove_only_beside_reseed` — the same fixed report gives ordinary `--update` exit 1 and `Baseline not updated`. `test_gate_and_reseed_guard_name_the_same_trees` pins `SOURCE_ROOTS` and the two ordinary and reseed checker operands.
- `CANONICAL_RESEED = f"{CANONICAL_GATE} --reseed origin/main"` and `GATE_LINES = {"CONTRIBUTING.md": [CANONICAL_GATE, CANONICAL_RESEED]}` — add. `test_type_commands_match_ci` — modify — the gate-marker assertion compares with `GATE_LINES.get(relative, [CANONICAL_GATE])`. This is an exact pin, not a loosening: the two workflows and the release checklist still allow only the plain gate line, and `CONTRIBUTING.md` must hold exactly those two lines in that order, so a commented, suffixed or differently based reseed line fails.
- `test_workflows_only_check_the_baseline` — add — for `ci.yml` and `release.yml`: the text contains neither `--reseed` nor `mypy_gate.py --update`.

### `tests/test_mypy_gate.py` (modify)

- `test_missing_baseline_fails_before_mypy_without_creating_one` — modify — add `["--reseed", "HEAD"]` to the `argv` parameters (returns 2, creates nothing, mypy not run).

## Documentation impact

- `CONTRIBUTING.md` — modify — in the paragraph at lines 133-140 replace "For a diagnostic-format migration, measure and reconcile the baseline from unchanged accepted code before candidate edits." with "For a diagnostic-format migration, reseed the baseline as described below."
- Add `### Reseed the mypy baseline` before `### Verification scratch`. Start a dedicated PR from current accepted main. Change only the reviewed lock/config and generated baseline. Account for each positive delta on identical accepted sources with before/after evidence from the checker, configuration or changed type stubs. Pair rewordings with former signatures. When mypy's version is unchanged, name the actual config change or typed dependency and its versions. A runtime upgrade can expose an incompatible call. Fix it in the ordinary PR or track it separately for debt review.
- Document the command block below on Linux. If fetch advances main and the refusal lists files the contributor did not edit, rebase onto refreshed `origin/main` and rerun. Review the accepted SHA, three-file allowlist, signed counts and green Linux type gate with no “newly cleared” note.

```bash
git fetch origin
uv run --locked --all-extras python scripts/mypy_gate.py --reseed origin/main
```

- Include the full base-relative report in the PR body. If it exceeds the body limit, include its base/version lines and `ADDED:`, `REMOVED:` and `Baseline:` totals. Retain the full report in linked review evidence. The canonical baseline diff against that SHA shows every signed line change.

- `docs/development/xfail-inventory.md` — modify — after "Do NOT add to the baseline to silence a new error" add that baseline lines are added only by the reseed in `CONTRIBUTING.md`.
- `CHANGELOG.md` — add — under `## [Unreleased]` / `### Added` (create if absent): `scripts/mypy_gate.py --reseed <base>` and its guards (treesitter-chunker#593).

## Dependencies & order

1. Start only after treesitter-chunker#594 is merged; branch from that `origin/main`.
2. Script, then tests, then docs. The `CONTRIBUTING.md` block and the `GATE_LINES` pin must land in the same commit, or `test_type_commands_match_ci[CONTRIBUTING.md]` fails.
3. This PR does not reseed anything and must leave `docs/development/mypy-baseline.txt` unchanged.
4. [executive] Investigate a red “Mypy” step on unchanged sources, including a treesitter-chunker#570 dependency update. A legitimate checker/config/stub diagnostic migration with every addition accounted for may proceed in its dedicated PR. Keep runtime API regressions and unexplained increases in their ordinary fix or separate debt review. Use this closing line in the implementation PR.

```text
Closes Consiliency/treesitter-chunker#593
```

## Verification

```bash
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_type_gate_policy.py tests/test_mypy_gate.py
uv run --locked --all-extras python scripts/mypy_gate.py
BLACK_NUM_WORKERS=2 uv run --locked --all-extras black --check chunker/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
git diff --check
```

Rehearse in the disposable Git fixture, where the new gate is already on the accepted ref. Run these serially. The report test must exit 0 twice at the same SHA. The stale-main and edited-source cases assert refusal with status 2, path, reason and byte preservation. The real-checker case must measure the export when invoked from the foreign directory.

```bash
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_type_gate_policy.py -k 'reports_every_delta or explains_advanced_main or refuses_candidate_source_changes or real_checker_uses_only_the_export'
git diff --exit-code origin/main -- docs/development/mypy-baseline.txt
```

Apply each mutation individually in a disposable copy. Run its named test and require failure before restoring it.

| Mutation | Must fail |
|---|---|
| Drop tracked-path checks, restrict them to the two roots, or collapse index and worktree into a single diff | `test_reseed_refuses_candidate_source_changes` (respectively `committed`, `outside`, `staged-undone`) |
| Drop the `git ls-files -v` comparison | `test_reseed_checks_assume_unchanged_paths` (edited case) |
| Hash the symlink target instead of comparing link text | `test_reseed_checks_assume_unchanged_paths` (clean symlink case) |
| Drop the `lstat` symlink refusal, or restore an in-place writer | `test_reseed_never_writes_through_a_linked_baseline` (symlink case; hard-link case) |
| Drop named-base comparison or the rebase explanation | `test_reseed_explains_advanced_main` |
| Ignore ignored files, use quoted/newline Git output with a text suffix check, or select only `.py` | refusal ids `ignored`, `unicode`, `root-stub` respectively |
| Omit accepted-ref ancestry / explicit lookup error | `test_reseed_refuses_a_base_that_is_not_accepted` / `test_reseed_refuses_an_unknown_base` |
| Inherit Git repository or index variables | `test_reseed_ignores_an_ambient_git_location` |
| Launch mypy in caller cwd, use its import paths, or drop the explicit config | `test_reseed_real_checker_uses_only_the_export` (foreign marker, stub assignment, wrong config respectively) |
| Sync the active checkout, reuse the caller's cache, or ignore the reviewed config overlay | `test_reseed_accepts_isolated_install_and_cache_material` / `test_reseed_real_checker_uses_only_the_export` |
| Drop private interpreter's locked-version check / Linux guard | `test_reseed_refuses_mypy_that_is_not_the_locked_version` / `test_reseed_refuses_off_the_ci_platform` |
| Parse only the first base argument or silently accept `--reseed=HEAD` | `test_reseed_usage_errors_change_nothing` |
| Report relative to the working file or omit a signed delta | `test_reseed_reports_every_delta_and_writes_committed_form` (second report and prefilled case) |
| Write only when counts differ, always write, or never write | `test_reseed_canonicalizes_equal_working_counts` / `test_reseed_reports_every_delta_and_writes_committed_form` |
| Drop `cli/` from checker roots | `test_gate_and_reseed_guard_name_the_same_trees` |
| Let ordinary `--update` accept an excess | `test_update_stays_remove_only_beside_reseed`, `test_update_refuses_extra_instance_of_baselined_signature` |
| Remove the documented reseed line, change its base to HEAD, or put reseed in CI | `test_type_commands_match_ci` / `test_workflows_only_check_the_baseline` |

Independent oracles are Git fixture commits and exact SHAs, hand-written report and LF bytes, and real mypy diagnostics on distinguishable source/config/stub fixtures.

## Acceptance criteria

- [ ] `test_reseed_reports_every_delta_and_writes_committed_form` and `test_reseed_canonicalizes_equal_working_counts` pass. A prefilled file and repeated runs show identical signed deltas from the named SHA. Equal counts with noncanonical bytes are rewritten, and canonical bytes skip the write.
- [ ] `test_reseed_refuses_candidate_source_changes` passes for every id. `test_reseed_checks_assume_unchanged_paths` (file and symlink cases) and `test_reseed_never_writes_through_a_linked_baseline` pass, and tracked fixture source keeps its bytes in every case. Foreign Git settings, an unaccepted HEAD, stale base and malformed argv all exercise the planned guard outcomes. All refusals preserve the baseline and skip the checker. The foreign-cwd/config/stub rehearsal reports only the accepted export’s expected diagnostic.
- [ ] `test_update_stays_remove_only_beside_reseed` and every `--update` test from treesitter-chunker#587 and treesitter-chunker#594 pass with unchanged assertions.
- [ ] `test_type_commands_match_ci[CONTRIBUTING.md]` and `test_workflows_only_check_the_baseline` pass: `CONTRIBUTING.md` holds exactly the gate line and `uv run --locked --all-extras python scripts/mypy_gate.py --reseed origin/main`; no workflow reseeds or updates.
- [ ] Every mutation in the table fails its named test; ruff, black, the mypy gate and `git diff --check` are clean; `docs/development/mypy-baseline.txt` is unchanged by this PR.

## Owner decisions

None.
