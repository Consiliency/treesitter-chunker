---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -rfEs -p no:cacheprovider
    -p scripts.pytest_skip_report
    tests/test_lock_advisory_floors.py tests/test_release_hygiene_policy.py
    tests/test_scratch_root_policy.py tests/test_registry.py
    tests/test_registry_fallback.py tests/test_api_rest_contract.py
    tests/test_pytest_skip_report.py tests/test_call_resolution_fixture_collection.py
    tests/test_native_policy_contract.py tests/test_ci_scope_policy.py
    tests/test_cross_module_errors.py
---

# Detailed plan: Move the test runner to pytest 9.0.3 (treesitter-chunker#570, part e)

## Task

**Outcome served:** No lock entry or workflow pin installs a pytest release affected by GHSA-6w46-j5rx-g56g, and the suite runs unchanged on pytest 9.

Files owned: `uv.lock`, `tests/test_lock_advisory_floors.py`, `.github/workflows/baml-grammar-wheels.yml`.

Depends on: part a (`plans/detailed-dependency-advisories-570-a.md`) creates the smoke-listed floor test. Land after the BAML runner repair in treesitter-chunker#536 so the macOS arm64 jobs can supply their test results.

Conflicts with: parts b, c, d and f of this issue (`uv.lock`, the floor test; land one at a time). treesitter-chunker#536 plans edits to `.github/workflows/baml-grammar-wheels.yml` and treesitter-chunker#670 mentions it; this plan changes only the three `pytest==8.4.2` tokens. treesitter-chunker#654 mentions `uv.lock`.

Upgrade `pytest` 8.4.1 → 9.0.3 in `uv.lock`, and the three `pytest==8.4.2` pins in the BAML wheel workflow to `pytest==9.0.3`. `pyproject.toml:70` stays `pytest>=7.4.0`.

## Research summary

The 2026-12-01 OSV scan matched pytest 8.4.1 to GHSA-6w46-j5rx-g56g (CVE-2025-71176, moderate). Through 9.0.2, predictable `pytest-of-{user}` directories in a shared UNIX temporary directory can expose one user's test run to interference by another. The repository uses a private `TMPDIR` (`CONTRIBUTING.md:165-172`). The smallest fixed release is 9.0.3. Its PyPI advisory row was clean at fold time.

Pins found (repository-wide search for `pytest==`, `pytest>=`, `pytest<`):

- `uv.lock`: pytest 8.4.1; plugins pytest-cov 6.2.1, pytest-xdist 3.8.0, pytest-timeout 2.4.0.
- `pyproject.toml:70`: `pytest>=7.4.0` (floor only).
- `.github/workflows/baml-grammar-wheels.yml:50`, `:98`, `:144`: `pytest==8.4.2`, also inside the affected range and outside the lock.
- `examples/configs/pyproject.toml:38,46`: a sample configuration for users, not an environment this repository installs. Left alone.

Lock trial on a scratch copy (uv 0.13.9):

```console
$ uv lock --upgrade-package pytest==9.0.3
Resolved 133 packages in 130ms
Updated pytest v8.4.1 -> v9.0.3
```

Only the `pytest` entry changes (6 lines); the three plugins and `pluggy` 1.6.0, `iniconfig` 2.1.0 and `packaging` 25.0 already satisfy 9.0.3. `tests/test_python314_lock_wheels.py` passes on the trial lock.

On the part-a lock, the Linux export and pip-audit commands in Verification scanned 130 packages on each side. Both baseline pytest findings identified the same advisory by ID or alias. The candidate still contained a pytest row, now at 9.0.3 with zero findings.

Compatibility survey of the tree (read-only search, not a full collection):

- One conftest hook, `pytest_ignore_collect(collection_path: Path)` (`tests/conftest.py:23`), already uses the pathlib argument. No hook takes `path`, `fspath` or `startdir`.
- `scripts/pytest_skip_report.py` (loaded by `scripts/run_full_suite.py` and `scripts/run_platform_core.py`) implements `pytest_runtest_logreport`, `pytest_collectreport`, `pytest_sessionfinish` and `pytest_configure`, and reads the skip reason from `report.longrepr` (`scripts/pytest_skip_report.py:26`).
- No use found of features pytest 9 removed: marks on fixtures, `pytest.warns(None)`, yield tests, nose-style `setup`/`teardown`, node `.fspath`, `tmpdir` fixtures, `--strict`, `pytest.Instance`, `msg=` arguments.
- 17 `pytest.importorskip` calls, none with `exc_type=`. From pytest 9.1 an installed module that fails to import raises instead of skipping; 9.0.3 still warns.
- No `filterwarnings` configuration (the policy test forbids it in `pyproject.toml` and conftest, `tests/test_release_hygiene_policy.py:106,113`). `tests/test_registry.py` and `tests/test_registry_fallback.py` mark tests `filterwarnings("error::DeprecationWarning")`, so a deprecation raised inside pytest 9 would fail them.

Test trial with the pytest 9.0.3 wheel unpacked to scratch and put first on `PYTHONPATH` (plugins from the locked environment):

```console
$ .venv/bin/python -m pytest -q -rfEs -p no:cacheprovider -p scripts.pytest_skip_report tests/test_api_security.py tests/test_registry.py tests/test_registry_fallback.py tests/test_scratch_root_policy.py tests/test_release_hygiene_policy.py
158 passed, 9 warnings in 38.48s        # locked 8.4.1
158 passed, 9 warnings in 54.92s        # 9.0.3
$ .venv/bin/python -m pytest -n 2 --timeout=60 -q -p no:cacheprovider tests/test_api_security.py tests/test_api_tsx_autodetect.py
6 passed, 18 warnings in 2.69s          # 9.0.3 with pytest-xdist 3.8.0 and pytest-timeout 2.4.0
```

With the same 9.0.3 overlay, `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pytest_skip_report.py` gave `3 passed`. Its tiny child suites exercise collection, setup and runtime skips through both runner entry points. The four selected compatibility files named in the suite command gave `318 passed, 1 skipped` on Linux in review. The skip report for the Windows indirect fault launcher matched the 8.4.1 report byte for byte. The full three-platform suite and BAML wheel jobs remain candidate gates.

## Changes

### `uv.lock` (modify)

- `pytest` 8.4.1 → 9.0.3 — regenerate with `uv lock`, never hand-edit. No other package may change.

### `.github/workflows/baml-grammar-wheels.yml` (modify)

- line 50, `python -m pip install ... pytest==8.4.2` — modify — `pytest==9.0.3`.
- line 98, `CIBW_TEST_REQUIRES: pytest==8.4.2` — modify — `pytest==9.0.3`.
- line 144, `python -m pip install ... pytest==8.4.2` — modify — `pytest==9.0.3`.

Change nothing else in the file. If treesitter-chunker#536 has moved these lines, find them with `grep -n 'pytest==' .github/workflows/baml-grammar-wheels.yml`.

### `tests/test_lock_advisory_floors.py` (modify)

- `ADVISORY_FLOORS` — modify — add `"pytest": ("9.0.3", "GHSA-6w46-j5rx-g56g")`.
- `test_workflow_pytest_pins_meet_the_floor` — add one test. Load both `.github/workflows/*.yml` and `*.yaml` with `yaml.safe_load`, as in `tests/test_release_hygiene_policy.py:310`. Inspect requirement arguments in package-install commands in step `run` fields and the effective `CIBW_TEST_REQUIRES` for the cibuildwheel step. Tokenize shell commands with quoting, comments and continuations respected. Ignore YAML comments, shell comments, step names and output such as `echo 'pytest==8.4.2'`. Check every active exact pytest pin against the floor with `packaging.version.Version`.
- Require an exact pytest pin in **each** of the BAML `source` and `test-wheel` jobs' pip install commands and the `wheel` job's cibuildwheel test requirements. Report the workflow, job and field on failure. An extra matching token elsewhere cannot satisfy a missing site.

### `tests/test_call_resolution_tier2_py.py` (no change)

The comments at lines 3163 and 3504 record which pytest printed the fixture strings. Preserve both.

## Documentation impact

None — contributor tooling only; `CONTRIBUTING.md` names no pytest version, and the published `dev` extra floor is unchanged.

## Dependencies & order

1. Start from the rebased parent containing part a. Use `Refs treesitter-chunker#570` in the PR. In one Bash session load just the setup and the two functions `audit_lock` and `check_row` from part a's Verification. Before editing, set `base_sha=$(git merge-base origin/main HEAD)`, run `audit_lock base`, then `check_row base pytest 8.4.1 present-any GHSA-6w46-j5rx-g56g CVE-2025-71176 PYSEC-2026-1845`. Retain the complete baseline report.
2. Generate with `uvx uv@0.13.9 lock --upgrade-package pytest==9.0.3`. This preserves the revision-5 header and all other package records on the part-a lock. CI's uv 0.12.11 writes revision 3 when regenerating. Validate with `uvx uv@0.12.11 lock --check` and sync the implementation worktree with `uvx uv@0.12.11 sync --locked --all-extras`.
3. Edit the three workflow pins and the floor test in the same commit. Run Verification and repeat both audits if the parent changes.
4. [executive] When PR smoke passes, run `gh workflow run ci.yml --ref "$candidate_branch"` at the candidate SHA. Compare the full-suite and platform-core skip artifacts for Linux, macOS and Windows with a successful full-tier run at the **exact merge-base SHA** on matching runners and configuration. If no such run exists, dispatch CI on a branch pointing at that base. Record both run IDs, SHAs and runner configurations. Investigate changed skip reasons, skips that appeared or disappeared, and failures on pre-existing cases. Account for runner-specific paths from the underlying logs.
5. [executive] The BAML PR path filter includes the workflow itself. Save the PR's `source`, five `wheel` and five `test-wheel` job results, each with a positive pytest pass count from `test_grammar.py`. Dispatch `gh workflow run baml-grammar-wheels.yml --ref "$candidate_branch"` only if the PR did not trigger it. On the old `macos-14` runner a wheel job can fail before starting and block the dependent test matrix. Record that blocker against treesitter-chunker#536 and obtain completed jobs on the rebased candidate.

## Verification

```bash
uvx uv@0.12.11 lock --check
git diff "$base_sha" -- uv.lock   # inspect the whole diff, including header, artifacts and hashes
.venv/bin/python -m pytest --version                                # pytest 9.0.3
.venv/bin/python -m pytest -q -rfEs -p no:cacheprovider -p scripts.pytest_skip_report tests/test_lock_advisory_floors.py tests/test_release_hygiene_policy.py tests/test_scratch_root_policy.py tests/test_registry.py tests/test_registry_fallback.py tests/test_api_rest_contract.py tests/test_pytest_skip_report.py tests/test_call_resolution_fixture_collection.py tests/test_native_policy_contract.py tests/test_ci_scope_policy.py tests/test_cross_module_errors.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_workflow_permissions_policy.py
.venv/bin/python -m ruff check tests/test_lock_advisory_floors.py
.venv/bin/python -m black --check tests/test_lock_advisory_floors.py
audit_lock candidate
check_row candidate pytest 9.0.3 clean
```

Use the PR's capped smoke run when local admission is unavailable. To collect same-platform node IDs and outcomes at the base and candidate on admitted compute, save verbose logs from `PYTEST_ADDOPTS=-vv .venv/bin/python scripts/run_ci_smoke.py` at each revision (two workers). Compare by node ID, independent of worker order. For both the exact rebased parent and candidate, retain per-node outcomes from the actual same-platform smoke executions. Use the same `PYTEST_ADDOPTS=-vv .venv/bin/python scripts/run_ci_smoke.py` command on admitted compute when the PR logs are quiet. Compare by full node ID, require every parent outcome to match, and require precisely the two additions in Acceptance to pass. Keep this criterion pending until both execution records are available. The collection command below confirms both node-ID lists.

```bash
.venv/bin/python -c 'import pytest; from scripts.run_ci_smoke import CI_SMOKE_TESTS; raise SystemExit(pytest.main(["--collect-only", "-q", "-p", "no:cacheprovider", *CI_SMOKE_TESTS]))'
```

[executive] With the matched run IDs from step 4, download all six skip artifacts per run before comparing their JSON rows by node ID and reason. Save the relevant diffs and run links in the PR before scratch cleanup.

```bash
for run in "$base_run" "$candidate_run"; do
    for os in linux windows macos; do
        for tier in full-suite platform-core; do
            name="$tier-skips-$os"
            gh run download "$run" -n "$name" -D "$audit_dir/$run/$name"
        done
    done
done
diff -ru "$audit_dir/$base_run" "$audit_dir/$candidate_run"
```

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| substitute the rebased parent's lock in a disposable copy (pytest back to 8.4.1) | `test_locked_versions_meet_advisory_floors[pytest]` |
| restore `pytest==8.4.2` on one line of `baml-grammar-wheels.yml` | `test_workflow_pytest_pins_meet_the_floor` |
| remove the required pin from one BAML site, leaving an exact pin in a comment or an echo instead. Repeat independently for all three sites | `test_workflow_pytest_pins_meet_the_floor` identifies that site |
| add an active `python -m pip install pytest==8.4.2` step in a disposable `.github/workflows/old-pin.yaml` | `test_workflow_pytest_pins_meet_the_floor` identifies that workflow |

## Acceptance criteria

- [ ] The complete diff against the rebased parent changes only pytest's version, sdist and wheel lines. Revision 5 passes the CI-version lock check. The baseline audit finds the advisory and the complete candidate audit reports pytest 9.0.3 clean.
- [ ] The three active BAML install sites pin 9.0.3. The PR or fallback dispatch has passing source, build and installed-wheel grammar tests on every target, including macOS arm64.
- [ ] Candidate PR smoke passes. On the same platform all parent smoke IDs retain their outcomes. The only additions are `tests/test_lock_advisory_floors.py::test_locked_versions_meet_advisory_floors[pytest]` and `tests/test_lock_advisory_floors.py::test_workflow_pytest_pins_meet_the_floor`, and both pass.
- [ ] The skip-report fixture passes. The candidate full tier passes on all three platforms. Record the exact-base skip comparison and the explanation for each changed row. Any unexplained change or pytest-induced regression blocks acceptance.
- [ ] Each mutation fails its named test.

## Owner decisions

None. The upgrade changes contributor and CI tooling only; no published contract, cost or hosting changes.
