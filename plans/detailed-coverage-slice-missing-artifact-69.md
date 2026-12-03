---
automation:
  suite_command: 'uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_supported_wheel_verification.py -k "artifact_presence or real_wheel_matches_trusted_source" && uv run --locked --all-extras ruff check tests/test_supported_wheel_verification.py && uv run --locked --all-extras black --check tests/test_supported_wheel_verification.py'
---

# Detailed plan: slice 15 of treesitter-chunker#69, a removed wheel is reported absent

## Task

**Outcome served:** standalone: the public build verifier is proven to report a vanished artifact as a failure, and the held slice 15 of treesitter-chunker#69 gets its reviewed, mutation-killing test.

Files owned: `tests/test_supported_wheel_verification.py`, `plans/detailed-coverage-contract-slices-20261001.md` (status paragraph and row 15), `docs/development/traceability-matrix.md` (coverage lead and row 15).

Depends on: nothing open. treesitter-chunker#506 is merged; treesitter-chunker#155 and treesitter-chunker#182 to treesitter-chunker#185 are closed.

Conflicts with: treesitter-chunker#815 (its plan adds rows to another table of `docs/development/traceability-matrix.md`, lines 53-58; no overlap with row 106). The sibling plan `plans/detailed-coverage-slice-pinned-grammar-commands-69.md` edits row 17 of the same two documents and uses the same two lead paragraphs. treesitter-chunker#566 may change the lint paths used for verification. treesitter-chunker#566, treesitter-chunker#570 and treesitter-chunker#679 may move lines in `chunker/build/`; this plan changes no production file and its mutation helper matches text, not line numbers.

Add one test-only behavior contract. A real built wheel verifies as valid. After that same file is removed, the same path is reported invalid with the single error `Artifact does not exist`, through both `BuildSystem` and `BuildSystemImpl`. Record the result in the two tracker documents. No production change, no coverage percentage gate, no CI enrollment change.

## Research summary

`$PROBES` is the private planning evidence folder. Commands and files under it are historical evidence; implementation does not need them.

Base `6d169ec5` (8.0.0). All line numbers below were read on that commit.

- **Unblocked.** One read-only GraphQL query on 2026-12-01 returned treesitter-chunker#155, treesitter-chunker#182, treesitter-chunker#183, treesitter-chunker#184, treesitter-chunker#185 `CLOSED`; treesitter-chunker#506 `MERGED`; the old drafts treesitter-chunker#171 and treesitter-chunker#180 `CLOSED` unmerged. `docs/development/traceability-matrix.md:106` records the remaining acceptance: pair the exact missing-file assertion with the real-wheel control and kill **accept missing build artifact**.
- **Code under test.** `BuildSystem.verify_build` (`chunker/build/builder.py:741-776`) returns `(False, report)` with `"Artifact does not exist"` when `artifact_path.exists()` is false (`:765-767`). `BuildSystemImpl.verify_build` forwards to it (`chunker/build/system.py:78-93`). The abstract contract lists "Artifact exists" as a precondition (`chunker/contracts/build_contract.py:96-108`), so only this guard turns a missing file into a report.
- **Not covered today.** `grep -rn 'Artifact does not exist' tests spec_tests` finds nothing. Every `verify_build` call in the test suite receives an existing file: `tests/test_supported_wheel_verification.py:253,490,687,743,784,843,931` and `tests/test_tarfile_safe_extract.py:105,138,174`. `tests/test_phase15_integration.py:119` calls a stub class.
- **Not a repeat.** Slices 50 and 51 (treesitter-chunker#299, treesitter-chunker#301) cover tar extraction and Conda payload presence in `tests/test_tarfile_safe_extract.py`. Neither passes a missing path.
- **Reuse.** `artifacts` (module fixture, `tests/test_supported_wheel_verification.py:65-100`) builds the real wheel once per module and exposes `artifacts["wheel"]` and the tracked-source copy `artifacts["source"]`. `_check` (`:251-259`) asserts a verdict through both APIs. The file is already in `scripts/run_ci_smoke.py:99` and `scripts/run_platform_core.py:108`. `get_parser("python")` is already used by smoke-enrolled tests (`tests/test_public_grammar_validator.py:32`).
- **Independent oracle.** Presence and absence come from the filesystem (`os.path.lexists`, `Path.iterdir`). The present artifact is checked without the verifier: `zipfile` CRC test, byte equality of the member `chunker/build/builder.py` with the tracked source, and a parse of those bytes with the pinned Python parser.

**Planner evidence (scratch `$PROBES/69/`).** The planner may not run builds, so the test body below ran with `artifacts["wheel"]` replaced by an already built `treesitter_chunker-8.0.0-py3-none-any.whl` (sha256 `8d5cb8ce…4204d6`; `git diff c72705eb HEAD -- chunker cli` is empty). Command, from a `git archive HEAD chunker tests packages/baml-grammar pyproject.toml` copy:

```bash
( cd "$S/mut" && TMPDIR="$S/tmp" PYTHONPATH="$S/mut" "$R/.venv/bin/python" -m pytest -q -p no:cacheprovider --basetemp="$S/pt" tests/test_proto15_real.py )
```

| Source state | Result |
| --- | --- |
| unmutated | `1 passed in 0.62s` |
| **accept missing build artifact** | `1 failed`: `assert True is False` |
| **drop the missing-artifact guard** | `1 failed`: errors are `["Failed to read wheel: [Errno 2] No such file or directory: '…'"]`, not `['Artifact does not exist']` |
| accept mutation, existing `tests/test_tarfile_safe_extract.py` | `15 passed`: the mutant survives today |

Fold check on `6d169ec5` with the prebuilt wheel. The revised test passed before and after both mutations. Each mutant failed its designated assertion, and adding only `warnings: []` still passed. The proposed test file passed Ruff and Black. The fold's mutation and optional-report-field logs are kept with the review evidence. A one-test coverage rehearsal verified JSON retention, SHA-256 and scratch cleanup. The full measurement is due after both slice PRs merge.

## Changes

### `tests/test_supported_wheel_verification.py` (modify)

- import block (`:25`) — modify — add `from chunker import get_parser` on the line before `from chunker.build import BuildSystem, BuildSystemImpl`; it is the pinned-parser oracle.
- `test_wheel_verdict_follows_artifact_presence` — add — insert after `test_real_wheel_matches_trusted_source` (ends `:397`), before `test_supported_wheel_installs_outside_checkout`. Exact text:

```python
def test_wheel_verdict_follows_artifact_presence(artifacts, tmp_path):
    source = artifacts["wheel"]
    candidate = tmp_path / "dist" / source.name
    candidate.parent.mkdir()
    candidate.write_bytes(source.read_bytes())

    member = "chunker/build/builder.py"
    with ZipFile(candidate) as archive:
        assert archive.testzip() is None
        payload = archive.read(member)
    assert payload == (artifacts["source"] / member).read_bytes()
    assert not get_parser("python").parse(payload).root_node.has_error

    _check(candidate)

    candidate.unlink()
    assert not os.path.lexists(candidate)
    assert list(candidate.parent.iterdir()) == []
    for api in (BuildSystem, BuildSystemImpl):
        valid, report = api().verify_build(candidate, "linux")
        assert valid is False, report
        assert report["artifact"] == str(candidate)
        assert report["platform"] == "linux"
        assert report["valid"] is False
        assert report["components"] == {}
        assert report["missing"] == []
        assert report["errors"] == ["Artifact does not exist"]
    assert list(candidate.parent.iterdir()) == []
```

No other test, fixture or helper changes. Do not add a second build fixture.

### `plans/detailed-coverage-contract-slices-20261001.md` (modify)

- slice table row starting `| 15 — native build verification |` (`:681`) — modify — replace the whole row with:

```markdown
| 15 — build artifact presence | `build/builder.py` `BuildSystem.verify_build` and `build/system.py` `BuildSystemImpl.verify_build`: a real built universal wheel verifies as valid; after that same file is removed, the same path is invalid with the single error `Artifact does not exist`, an empty component map, and nothing created beside it. The supported wheel verifier from treesitter-chunker#506 replaces the original native-build wording. | Copy the wheel built by the module fixture, read `chunker/build/builder.py` from it, compare it with the tracked source and parse it with the pinned Python parser before verification. Mutations **accept missing build artifact** and **drop the missing-artifact guard** must fail. Extend `tests/test_supported_wheel_verification.py` without changing production code or adding a coverage gate. |
```

Replace the status paragraph (`:10`) with the following text. Both sibling slices specify the same two paragraph edits. Keep each paragraph as written if the sibling merged first.

```markdown
The production dependencies of slices 15 and 17 merged. Each lands as its own test-only PR, and its row in the slice table is rewritten when that PR merges. Slice 16 is retired. The [tracker reconciliation](../docs/development/traceability-matrix.md#coverage-tracker-disposition) names the covering test, or the acceptance that remains, for each. The measurements below retain their original baselines.
```

### `docs/development/traceability-matrix.md` (modify)

- "Coverage tracker disposition" row starting `| 15 · artifact verification |` (`:106`), third cell only — modify — replace the cell text with:

```markdown
Covered by `tests/test_supported_wheel_verification.py::test_wheel_verdict_follows_artifact_presence`: the real wheel verifies, the removed path reports only "Artifact does not exist", and the mutations **accept missing build artifact** and **drop the missing-artifact guard** both fail it. No acceptance remains for this slice.
```

Replace the lead paragraph (`:102`) with:

```markdown
**Keep Consiliency/treesitter-chunker#69 open.** The original dependency holds have cleared. Slices 15 and 17 land as separate test-only PRs. Each row below names the covering test once its PR has merged; until then it states the acceptance that remains. The issue stays open after both for a current-main measurement and re-ranking.
```

## Documentation impact

- `plans/detailed-coverage-contract-slices-20261001.md` — modify — the status paragraph tracks both PRs and row 15 states the contract that landed.
- `docs/development/traceability-matrix.md` — modify — the lead tracks both PRs and row 15 names the covering test.
- `CHANGELOG.md`, `README.md`, `CONTRIBUTING.md`: none. Test-only; no user-visible behavior, command or policy changes.

## Dependencies & order

1. Add the import and the test. Run the focused command. Commit.
2. Run the mutation protocol from that commit. Record its output for the PR description.
3. Update this slice's two rows and apply the shared lead paragraphs. Commit. [executive] Once the controls and local gates pass, open one PR that references treesitter-chunker#69 without a closing keyword.

Independent of the sibling slice 17 plan; either may merge first. If a product defect appears (for example the positive control fails), [executive] file a separate issue with the reproducer and hold the slice until its control passes.

## Verification

Check `free -h`, `/proc/loadavg`, `nproc`, swap, memory pressure and effective cgroup limits before testing. On the planner host require 6 GiB available and load below both 22 and the available core count. The module fixture runs `python -m build` twice; run everything serially.

```bash
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_supported_wheel_verification.py -k "artifact_presence or real_wheel_matches_trusted_source"
uv run --locked --all-extras pytest -q -p no:cacheprovider tests/test_supported_wheel_verification.py
RAYON_NUM_THREADS=2 uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
uv run --locked --all-extras black --workers 2 --check chunker/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
uv run --locked --all-extras python scripts/mypy_gate.py
uv run --locked --all-extras mypy --follow-imports=silent --allow-untyped-defs --allow-incomplete-defs --allow-untyped-calls --check-untyped-defs --no-pretty --no-error-summary --show-error-codes tools/sync_governed_test_transport.py
git diff --check
# After shared-host heavy-run admission, run the serial smoke gate.
uv run --locked --with toml --all-extras python scripts/run_ci_smoke.py
```

If treesitter-chunker#566 has merged, use the Ruff and Black paths and exclusions from the PR base's `.github/workflows/ci.yml`. Retain the two-worker caps.

Mutation protocol (disposable worktree; the build fixture needs `git ls-files`, so a plain copy will not do):

```bash
(
set -eu
umask 077
PY="$PWD/.venv/bin/python"
logs=$(mktemp -d "${EVIDENCE_DIR:?set to an existing private evidence directory}/mut15.XXXXXXXX")
dir=$(mktemp -d "${TMPDIR:?}/coverage-mutation.XXXXXXXX")
MUT="$dir/tree"
cleanup() {
  if test -e "$MUT/.git"; then git worktree remove --force "$MUT" || exit 1; fi
  find "$dir" -depth -delete || exit 1
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM
git worktree add --detach "$MUT" HEAD
export TMPDIR="$dir" PYTHONDONTWRITEBYTECODE=1 PYTEST_ADDOPTS=
focused() {
  ( cd "$MUT" && PYTHONPATH="$MUT" "$PY" -m pytest -q --color=no -p no:cacheprovider --basetemp="$dir/pytest" tests/test_supported_wheel_verification.py -k artifact_presence )
}
mutate() { "$PY" - "$MUT/chunker/build/builder.py" "$1" <<'EOF'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
guard = (
    "        if not artifact_path.exists():\n"
    '            report["errors"].append("Artifact does not exist")\n'
    "            return False, report\n"
)
assert text.count(guard) == 1
new = guard.replace("return False", "return True") if sys.argv[2] == "accept" else ""
path.write_text(text.replace(guard, new), encoding="utf-8")
EOF
}
( cd "$MUT" && PYTHONPATH="$MUT" "$PY" -c "import chunker, pathlib, sys; sys.exit(not pathlib.Path(chunker.__file__).is_relative_to(sys.argv[1]))" "$MUT" )
control() {
  focused >"$logs/$1.log" 2>&1
  grep -Eq '^1 passed(,| in )' "$logs/$1.log"
}
expect_failure() {
  mutate "$1"
  log="$logs/$1.log"
  if focused >"$log" 2>&1; then echo "Surviving mutant: $1" >&2; exit 1; else rc=$?; fi
  test "$rc" -eq 1
  grep -Eq '^1 failed(,| in )' "$log"
  grep -F -- "$2" "$log"
  git -C "$MUT" restore -- chunker/build/builder.py
}
control before
expect_failure accept 'assert True is False'
expect_failure drop 'assert report["errors"] == ["Artifact does not exist"]'
control restored
)
```

Run the block from the committed test root with Bash, under heavy-run admission. Allow at least 20 minutes or use a tracked job and retain its completion status. The four pytest calls invoke the real build fixture eight times in total. Keep the before, mutant and restored logs in `EVIDENCE_DIR` for review. The planner used a prebuilt wheel. The real build-fixture protocol remains an implementation gate.

## Acceptance criteria

- [ ] Both APIs accept the copied real wheel. After unlink, both return `False` and report the candidate path, Linux platform, false validity, an empty component map and an empty missing list, and exactly one error, `Artifact does not exist`. Additional report fields are compatible.
- [ ] **Accept missing build artifact** fails the verdict assertion. **Drop the missing-artifact guard** fails `assert report["errors"] == ["Artifact does not exist"]`. The PR records both failures and the passing before and restored controls.
- [ ] `git diff --stat origin/main...HEAD` lists only `tests/test_supported_wheel_verification.py`, `plans/detailed-coverage-contract-slices-20261001.md` and `docs/development/traceability-matrix.md`; `grep -rnE 'fail[-_]under' pyproject.toml .github scripts` prints nothing.
- [ ] Ruff, capped Black, both mypy commands, the admitted smoke run and `git diff --check` exit 0, and hosted CI is green on the PR head.

## Owner decisions

1. **Support for `chunker/interfaces/stubs.py`.** The pre-slice-69 report measured 137/137 missed. It ships in the wheel, and the repository search found no importer. After the new measurement, [owner] confirm its consumer contract and record its measured rank.
   - **Default.** Keep the published scaffold. If the owner confirms it has no supported consumer, document that disposition and retain it in coverage reporting.
   - **Supported consumer.** Keep the module and cover the confirmed consumer behavior in a separate reviewed real-fixture slice with a named mutation failure.
   - **Retirement.** Removing a published module requires a separate issue, changelog and release decision, plus an updated frozen wheel inventory and hash (`tests/test_supported_wheel_verification.py:326-334`).
2. **When treesitter-chunker#69 closes.** Neither decision blocks the slice 15 PR.
   - **Default.** Use the issue's per-behavior-cluster acceptance below. Every remaining supported cluster needs reviewed real-fixture and mutation evidence. A supported cluster held by a defect keeps the issue open.
   - **Bounded five-point alternative.** [owner] may explicitly amend the issue's acceptance to use the top-12 rule in step 4. A High-risk row can be discharged by existing tests or a linked open defect, and Medium and Low rows need only a reason. Work outside the top 12 may remain. The campaign could close without another slice after measurement.

## Campaign ledger and closure criterion (treesitter-chunker#69)

State at `6d169ec5`, from the issue comments and the plan table:

| State | Slices | Held by |
| --- | --- | --- |
| Completed | 1 to 5, 7 to 12, 14, 18 to 69 in their own PRs; 6 through treesitter-chunker#178; 13 through treesitter-chunker#154 | — |
| Retired | 16 (treesitter-chunker#193 under treesitter-chunker#158) | — |
| Ready | 15 (this plan); 17 (`plans/detailed-coverage-slice-pinned-grammar-commands-69.md`) | — |
| Blocked | Any slice numbered 70 or later | A current-main representative measurement. The last one is `f0106078` (74.5721%). Nightly CI runs `scripts/run_full_suite.py` without `--cov`; platform-core coverage is a subset. |
| Blocked | `interfaces/stubs.py` | Owner decision 1 above |

Seen while planning, not planned because the ranking must come first: `grammar health` (`chunker/cli/grammar_commands.py:462-534`) has no command-level behavior test.

After both slice PRs merge, use the default in decision 2 unless the owner explicitly records the alternative. Both policies require steps 1, 2, 3 and 5.

1. Slices 15 and 17 are merged, each with its mutation output in the PR and an independent review.
2. [executive] On clean current main containing both slices, obtain shared-host heavy-run admission and recheck headroom. Run serially on private disk. Set `EVIDENCE_DIR` to an existing private directory outside the disposable tree. Retain the log and JSON with the commit SHA, test counts, statement totals and JSON SHA-256.

   ```bash
   (
   set -eu
   umask 077
   evidence=$(mktemp -d "${EVIDENCE_DIR:?}/coverage-69.XXXXXXXX")
   report_dir=$(mktemp -d "${TMPDIR:?}/coverage-69.XXXXXXXX")
   trap 'find "$report_dir" -depth -delete' EXIT
   git rev-parse HEAD > "$evidence/commit"
   TMPDIR="$report_dir" COVERAGE_FILE="$report_dir/.coverage" PYTEST_ADDOPTS= \
     uv run --locked --with toml --all-extras pytest -q -p no:cacheprovider tests spec_tests \
     --cov=chunker --cov-report=term-missing --cov-report="json:$report_dir/coverage.json" > "$evidence/pytest.log" 2>&1
   cp "$report_dir/coverage.json" "$evidence/coverage.json"
   sha256sum "$evidence/coverage.json" > "$evidence/coverage.sha256"
   )
   ```

   Inventory the remaining supported behavior clusters across the full report. Rank large zero-covered areas first, then prioritize by uncovered lines and risk. Publish the dated measurement, counts, digest and top-12 prioritization view in the plan and issue comment. Link the full inventory so clusters below the top 12 remain visible. Nightly coverage policy belongs to treesitter-chunker#666.
3. [owner] Record decisions 1 and 2 in the plan and issue once the new inventory is available.
4. **Default.** For each outstanding supported cluster, link its separate merged, independently reviewed real-fixture PR and named mutation failure. Credit an already-covered cluster by linking its test, review and mutation evidence. Keep blocked supported clusters open. Record the owner's disposition for every unsupported or retired cluster. **If the owner selects the bounded five-point alternative**, apply this step only to the top-12 table. Each High-risk row needs a new merged behavior-contract PR with a named mutation failure, a note naming the merged tests that protect it, or a linked open defect. Give each Medium or Low row a one-line reason.
5. [executive] Reconcile the plan status paragraph, matrix lead and issue body from the merged PRs, the dated new measurement and outstanding holds at closeout. Include the merged dispositions of slices 15 and 17. Close only after satisfying the recorded policy. Check that `grep -rnE 'fail[-_]under' pyproject.toml .github scripts` prints nothing.

## Execution Policy

- execute: effort=low, reason=one test and the corresponding tracker entries
