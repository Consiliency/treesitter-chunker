---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_user_grammar_checkout_lock.py tests/test_lock_advisory_floors.py
    tests/test_python314_lock_wheels.py tests/test_supported_wheel_verification.py
    tests/test_canon_vectors.py
---

# Detailed plan: Lock filelock 4.2.1 and virtualenv 21.14.13 (treesitter-chunker#570, part d)

## Task

**Outcome served:** The lock carries no filelock or virtualenv advisory match, and the grammar-checkout lock, which now ships in the base runtime, has a direct test.

Files owned: `uv.lock`, `tests/test_user_grammar_checkout_lock.py` (new), `tests/test_lock_advisory_floors.py`, `scripts/run_ci_smoke.py`.

Depends on: part a (`plans/detailed-dependency-advisories-570-a.md`) merged; it creates the floor test.

Conflicts with: parts b, c, e and f of this issue (`uv.lock`, the floor test; land one at a time). treesitter-chunker#536 and treesitter-chunker#654 mention `uv.lock`. treesitter-chunker#69, treesitter-chunker#590, treesitter-chunker#670 and treesitter-chunker#679 mention `scripts/run_ci_smoke.py` (one list entry here). No open plan found that edits `chunker/_internal/user_grammar_tools.py`; this plan only reads it.

Upgrade `filelock` 3.20.3 → 4.2.1 and `virtualenv` 20.36.1 → 21.14.13 together in `uv.lock`. They cannot move separately. No `pyproject.toml` change.

## Research summary

Re-scanned on 2026-12-01 against the public OSV API.

**filelock 3.20.3: two advisories, both fixed in 4.2.1.** Do not stop at 4.0.x to 4.2.0: 4.2.0 matches 17 advisories.

| Advisory | What | Reached here? |
| --- | --- | --- |
| GHSA-69hj-f68j-2879 (Unix) | unsafe truncation of a file at the lock path | Only if another local user can write to the lock directory. See below. |
| GHSA-8mx5-7m5m-r77g (Windows) | the `mode` argument is ignored; the lock file inherits the directory ACL | No `mode` is passed and the lock file holds no data. Not reached. |

The issue classed filelock as dev-only. That changed: commit `354d763b` (2026-11-24) made it a base runtime dependency (`pyproject.toml:53`). `chunker/_internal/user_grammar_tools.py:58-70` defines `_lock_checkout(stack, git, checkout)`, which resolves the checkout's git directory and enters `FileLock(directory / "treesitter-chunker.lock", timeout=0)`, turning `Timeout` into `RuntimeError("Grammar checkout is busy: ...")`. It is called at lines 418, 463 and 626. So the Unix advisory is reached when a grammar checkout's git directory is writable by a second local account. A single-user checkout is not exposed.

The published base requirement `filelock>=3.12.0` admits 4.x and can retain an installed 3.20.3. CI currently tests 3.20.3. The release decision belongs to part a.

This function locks a checkout’s Git directory. The cache transaction protocol uses a separate persistent `<cache_dir>/.txn.lock` with `fcntl.flock` or `msvcrt.locking`. `UserGrammarTools` is outside that protocol (`docs/development/cache-transaction-contract.md:54` and `:109`, `chunker/grammar_management/_transactions.py:432`).

No test covers `_lock_checkout` directly (no test matches `Grammar checkout is busy`). `tests/test_governed_group.py:13,61-75` uses `FileLock(str(path))`, `.acquire(timeout=...)`, `.release()` and `Timeout`, nothing else.

**virtualenv 20.36.1: 20 advisories** (19 GHSA plus CVE-2026-113713; the issue said 15 and lists no ids). They cover activation-script quoting, seed-wheel integrity and file handling during environment creation. virtualenv is in the lock only through `pre-commit` 4.2.0 (dev extra). No workflow runs pre-commit, so CI does not reach them; a contributor who runs pre-commit does. Smallest version with no match: **21.14.13** (21.14.9 to 21.14.12 still match GHSA-cx6f-vjhg-g3cc or CVE-2026-113713).

**Coupling.** virtualenv 20.36.1 requires `filelock<4`. virtualenv 21.14.13 requires `filelock<5,>=3.24.2`, `packaging>=26.3`, `distlib>=0.4.3`, `platformdirs<5,>=4.4` and the new `python-discovery>=1.6.1` (PyPI metadata). `packaging` is a base runtime dependency (`pyproject.toml:41`), imported by `chunker/build/builder.py:21-25` (`Requirement`, `SpecifierSet`, `Tag`, `parse_tag`, `canonicalize_name`, `parse_wheel_filename`, `Version`).

Lock trial on a scratch copy (uv 0.13.9). Upgrading filelock alone picks virtualenv 21.14.5, which is still vulnerable, so every moved package is named with its smallest admissible version:

```console
$ uv lock --upgrade-package filelock==4.2.1 --upgrade-package virtualenv==21.14.13 \
    --upgrade-package packaging==26.3 --upgrade-package distlib==0.4.3 \
    --upgrade-package platformdirs==4.4.0 --upgrade-package python-discovery==1.6.1
Resolved 134 packages in 586ms
Updated distlib v0.4.0 -> v0.4.3
Updated filelock v3.20.3 -> v4.2.1
Updated packaging v25.0 -> v26.3
Updated platformdirs v4.3.8 -> v4.4.0
Added python-discovery v1.6.1
Updated virtualenv v20.36.1 -> v21.14.13
```

All six scan clean in OSV. `tests/test_python314_lock_wheels.py` passes on the trial lock (4 passed).

Behavior of the same two-object lock probe on Linux, with a private umask:

```console
filelock 3.20.3 | second acquire while held: Timeout | lock file exists while held: True | after release: True | mode: 0o644
filelock 4.2.1 | second acquire while held: Timeout | lock file exists while held: True | after release: True | mode: 0o600
```

On fresh POSIX files the candidate uses mode 0666 filtered by the umask and default ACLs. On the reviewer’s filesystem umasks 002, 022 and 077 produced 0664, 0644 and 0600 respectively on 4.2.1, and 0644 each time on 3.20.3. Both versions excluded a same-user process while held and allowed it after release. Cross-account behavior depends on the actual directory permissions, existing lock, ACLs and filesystem. These trials establish same-user exclusion only.

Test trial with filelock 4.2.1 and packaging 26.3 unpacked to scratch and put first on `PYTHONPATH`. The three-test prototype used same-process contenders. The cross-process test below strengthens that coverage.

```console
3 passed in 0.34s              # prototype, locked filelock 3.20.3
357 passed in 115.98s          # prototype + tests/test_supported_wheel_verification.py + tests/test_python314_lock_wheels.py, filelock 4.2.1 + packaging 26.3
3 passed, 113 deselected       # tests/test_release_hygiene_policy.py -k wheel_builder, same pair
```

Not verified by the planner: Windows behaviour of filelock 4.2.1, virtualenv 21.14.13 itself (pre-commit was not run), and `tests/test_governed_group.py` on the new pair. `api/` imports none of these packages; the REST contract is not involved.

## Changes

### `tests/test_user_grammar_checkout_lock.py` (create)

Each test makes a real repository with `git init` in `tmp_path` and uses `shutil.which("git")` (skip with a reason if git is absent).

- `test_second_lock_on_same_checkout_reports_busy` — add — hold `_lock_checkout(first, git, repo)` on a parent `ExitStack`. Run a fresh same-user `sys.executable -c` child, passing the Git executable and repo as arguments. It calls the same function in its own `ExitStack`, prints `acquired` on success or the message on `RuntimeError`, and lets other exceptions propagate. Use `subprocess.run(..., check=True, capture_output=True, text=True, timeout=30)`. While held, stdout must start with `Grammar checkout is busy:` and contain that path. After release, repeat in another child and require exactly `acquired`.
- `test_lock_file_is_inside_the_git_directory` — add — while held, `repo / ".git" / "treesitter-chunker.lock"` exists and `git -C repo status --porcelain` is empty (the lock does not dirty the work tree).
- `test_linked_worktree_has_its_own_lock` — add — create one commit with `git -C repo -c user.name=t -c user.email=t@example.invalid -c commit.gpgsign=false commit -q --allow-empty -m init`. Add the second tree with `git -C repo worktree add --detach <linked> HEAD`; holding the lock for the main checkout does not block `_lock_checkout` for the linked worktree (per the comment at `user_grammar_tools.py:59`).

The oracle is the function's stated behaviour (`user_grammar_tools.py:58-70`), not a filelock version. The file must pass on 3.20.3 before the lock changes.

### `scripts/run_ci_smoke.py` (modify)

- `CI_SMOKE_TESTS` — modify — insert `"tests/test_user_grammar_checkout_lock.py"` just after `"tests/test_git_aware_contract.py"` so pull-request CI runs it on the new lock.

### `uv.lock` (modify)

- `filelock` → 4.2.1, `virtualenv` → 21.14.13, `packaging` → 26.3, `distlib` → 0.4.3, `platformdirs` → 4.4.0, add `python-discovery` 1.6.1 — regenerate with the command above, never hand-edit. No other package may change.

### `tests/test_lock_advisory_floors.py` (modify)

- `ADVISORY_FLOORS` — modify — add `"filelock": ("4.2.1", "GHSA-69hj-f68j-2879, GHSA-8mx5-7m5m-r77g")` and `"virtualenv": ("21.14.13", "PYSEC-2026-4402 / GHSA-cx6f-vjhg-g3cc")`. That advisory affects intermediate versions through 21.14.12 and fixes the choice of 21.14.13. On 2026-12-01 the base release had 19 directly matched GHSA IDs plus CVE-2026-113713. Record all baseline IDs and aliases in the PR with the candidate results, reconciling the alias-bearing pip-audit report with the dated OSV list below. [Base release advisory records](https://pypi.org/pypi/virtualenv/20.36.1/json) · [Last affected intermediate release](https://pypi.org/pypi/virtualenv/21.14.12/json)

The 2026-12-01 OSV scan of 20.36.1 identified these 19 GHSA records plus CVE-2026-113713. PYSEC-2026-4372 and GHSA-4f8h-vr72-p32c are aliases for that CVE. The base pip-audit JSON included that GHSA alias and omitted the separate GHSA-43mp-35q3-x3fq record. Preserve the service and scan date with the list.

```text
GHSA-394h-qwmc-48pf  GHSA-43mp-35q3-x3fq  GHSA-494p-63j8-28p3  GHSA-558c-9hv2-4prj
GHSA-5vjq-rrrf-7h2q  GHSA-6w3r-xr62-4xcp  GHSA-8rjx-v5ww-45pp  GHSA-94p9-xgh2-xp45
GHSA-9h9j-4vrj-gf7g  GHSA-c947-3pg5-gm8q  GHSA-c978-59m8-c77v  GHSA-cw65-gx24-rc82
GHSA-cx28-75q4-x26q  GHSA-fc2g-4w5p-6whm  GHSA-hhxq-47xx-j5xx  GHSA-p58f-9548-mpm2
GHSA-qmx5-4p3x-wvqf  GHSA-vxj4-q4g9-crj7  GHSA-x78j-v8h9-3j2q  CVE-2026-113713
```

## Documentation impact

None — lock-only change; the published floor `filelock>=3.12.0` is unchanged and already admits 4.x.

## Dependencies & order

1. After part a merges, run its `audit_lock base` helper on this part’s actual starting lock. The PR uses `Refs treesitter-chunker#570` without a closing keyword.
2. Commit 1: the new test file and its smoke-list entry, on the unchanged lock. It must pass on filelock 3.20.3.
3. Commit 2 includes the lock and two floor rows. Generate with `uvx uv@0.13.9 lock` and the six exact `--upgrade-package` arguments in the trial above. Require revision 5. Validate with `uvx uv@0.12.11 lock --check` and sync the implementation worktree with `uvx uv@0.12.11 sync --locked --all-extras`.
4. [executive] When PR smoke is green, dispatch `gh workflow run ci.yml --ref <branch>`. PR smoke exercises the other filelock user, `tests/test_governed_group.py`, on Linux. Its module is skipped off Linux. The full tier runs the new checkout-lock test and packaging consumers on Windows and macOS as well as Linux.

## Verification

```bash
uvx uv@0.12.11 lock --check
git diff origin/main -- uv.lock | grep -E '^[+-](name|version) '   # only the six packages above
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_user_grammar_checkout_lock.py tests/test_lock_advisory_floors.py tests/test_python314_lock_wheels.py tests/test_supported_wheel_verification.py tests/test_canon_vectors.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py -k wheel_builder   # builder.py imports packaging
.venv/bin/python -m ruff check tests/test_user_grammar_checkout_lock.py tests/test_lock_advisory_floors.py scripts/run_ci_smoke.py
.venv/bin/python -m black --check tests/test_user_grammar_checkout_lock.py tests/test_lock_advisory_floors.py scripts/run_ci_smoke.py
.venv/bin/python scripts/mypy_gate.py
.venv/bin/python -c 'from importlib.metadata import version; assert version("virtualenv") == "21.14.13"'
audit_lock candidate
check_row base filelock 3.20.3 present GHSA-69hj-f68j-2879 GHSA-8mx5-7m5m-r77g
check_row base virtualenv 20.36.1 present CVE-2026-113713
check_row candidate filelock 4.2.1 clean
check_row candidate virtualenv 21.14.13 clean
```

In the synced candidate worktree, run this local Python hook twice. Pre-commit invokes its own interpreter’s `-mvirtualenv` to install a Python hook (`pre_commit/languages/python.py`). A fresh private cache and a marker beside the interpreter distinguish creation from reuse. This check needs one hook environment.

```bash
(
    set -eu
    probe=$(mktemp -d "${TMPDIR:?}/hook-probe.XXXXXXXX")
    trap 'rm -rf -- "$probe"' EXIT
    export PRE_COMMIT_HOME="$probe/cache" HOOK_PROBE="$probe/check.py"
    cat > "$HOOK_PROBE" <<'PY'
import json, os, secrets, sys
from pathlib import Path
assert sys.version_info[:2] == (3, 14) and sys.prefix != sys.base_prefix
assert Path(sys.prefix).resolve().is_relative_to(Path(os.environ["PRE_COMMIT_HOME"]).resolve())
marker = Path(sys.executable).with_name("hook-reuse-marker")
witness = Path(os.environ["HOOK_PROBE"]).with_name("witness.json")
if os.environ["HOOK_STAGE"] == "create":
    assert not marker.exists()
    token = secrets.token_hex(16)
    marker.write_text(token, encoding="ascii")
    witness.write_text(json.dumps([str(marker), token]), encoding="utf-8")
else:
    assert os.environ["HOOK_STAGE"] == "reuse"
    assert [str(marker), marker.read_text(encoding="ascii")] == json.loads(witness.read_bytes())
    witness.with_name("reused").write_text("yes", encoding="ascii")
PY
    cat > "$probe/config.yaml" <<'YAML'
repos:
  - repo: local
    hooks:
      - id: probe
        name: Check hook interpreter
        language: python
        entry: python -c 'import os, runpy; runpy.run_path(os.environ["HOOK_PROBE"])'
        always_run: true
        pass_filenames: false
YAML
    export SKIP=
    HOOK_STAGE=create .venv/bin/python -m pre_commit run --config "$probe/config.yaml" --all-files
    test -s "$probe/witness.json"
    HOOK_STAGE=reuse .venv/bin/python -m pre_commit run --config "$probe/config.yaml" --all-files
    test -s "$probe/reused"
)
```

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| `user_grammar_tools.py` `_lock_checkout`: replace the `stack.enter_context(FileLock(...))` statement with `pass` | `test_second_lock_on_same_checkout_reports_busy` sees `acquired` while the parent holds the stack |
| same function: raise `ValueError` instead of `RuntimeError` | same test |
| same function: lock `checkout / "treesitter-chunker.lock"` instead of the git directory | `test_lock_file_is_inside_the_git_directory` |
| same function: replace `"--absolute-git-dir"` with `"--path-format=absolute", "--git-common-dir"` | Both directory validations and the first lock succeed. Only `test_linked_worktree_has_its_own_lock` fails because the second valid checkout reports `Grammar checkout is busy` |
| `git checkout origin/main -- uv.lock` | `test_locked_versions_meet_advisory_floors[filelock]` and `[virtualenv]` |

## Acceptance criteria

- [ ] `tests/test_user_grammar_checkout_lock.py` passes on the unchanged lock (commit 1) and on the new lock (commit 2) without edits between them.
- [ ] `uv.lock` differs from `origin/main` only in the six packages listed; `uvx uv@0.12.11 lock --check` exits 0.
- [ ] Each of the five mutations fails its named test.
- [ ] Actual baseline and candidate audits identify both package versions and carry aliases. The PR records the dated baseline IDs and both candidate rows have empty vulnerability lists.
- [ ] The first pre-commit invocation creates a working CPython 3.14 hook using virtualenv 21.14.13. The second succeeds with the same interpreter marker and token.
- [ ] The PR links a green full-tier run on Linux, macOS and Windows before merge, including the same-user process exclusion and reacquisition checks.

## Owner decisions

None for this part. Whether to raise the published floor to `filelock>=4.2.1` is decision 1 in part a; the default there leaves it alone. Under that default a wheel can retain filelock 3.20.3. CI also stops testing packaging 25.0, the published floor of a base dependency, when the development tool moves the lock to 26.3. Report any observed permissions regression with the account, umask, ACL and filesystem conditions on treesitter-chunker#570.

## Amendment 2026-12-09 (re-scan before implementation)

The implementer re-scanned on 2026-12-09 (about 06:29 UTC) before editing: every PyPI release of the six packages from the locked version up was queried against the OSV API, and the pins were audited with `pip-audit --aliases on` and a fresh cache.

**What the re-scan found.**

- `filelock` 4.2.1 matched 30 advisory records. All 30 were published on 2026-12-04, after this plan's 2026-12-01 scan. Their CVE aliases lie between CVE-2026-144333 and CVE-2026-144405. 29 of them give 4.3.0 as the fixed version; GHSA-386w-3w6q-9c53 gives 4.2.12.
- 4.2.1 did not match GHSA-69hj-f68j-2879 or GHSA-8mx5-7m5m-r77g, the two advisories this plan set out to clear.
- The locked `filelock` 3.20.3 matched 29 records: those two, plus 27 of the 30 above (26 fixed in 4.3.0, and GHSA-386w-3w6q-9c53).
- Releases 4.2.2 to 4.2.12 matched 30 records each. 4.3.0 (uploaded 2026-11-22) was the first release with no match. 4.3.1, 4.3.2, 4.3.3, 4.4.0 and 4.4.1 also had none; the last two were uploaded on 2026-12-09.
- `virtualenv` 21.14.13 was still the first release with no match, and its metadata admits `filelock<5,>=3.24.2`. `packaging` 26.3, `distlib` 0.4.3, `platformdirs` 4.4.0 and `python-discovery` 1.6.1 had no match.

**Decision (executive, 2026-12-09).** Lock `filelock` 4.3.0, the smallest release with no match. `virtualenv` stays at 21.14.13.

**Plan items that read differently as a result.**

- Title and Task: `filelock` 3.20.3 → 4.3.0, not 4.2.1.
- Research summary: "both fixed in 4.2.1" still holds for the two advisories named there, but 4.2.1 is no longer a release without a match.
- The lock command takes `--upgrade-package filelock==4.3.0`. The other five `--upgrade-package` arguments are unchanged. Measured output on uv 0.13.9: `Resolved 135 packages`, `Updated filelock v3.20.3 -> v4.3.0`, and the other five lines as in the trial above. The starting lock has 134 package records and the result has 135.
- `uv.lock` change list: `filelock` → 4.3.0.
- Floor row: `"filelock": ("4.3.0", ...)`. Its advisory text names GHSA-69hj-f68j-2879, GHSA-8mx5-7m5m-r77g, GHSA-386w-3w6q-9c53 and GHSA-22wc-j8c9-7gxg as one of the 26 records fixed in 4.3.0. The re-scan data shows 3.20.3 matching each of the four and 4.3.0 matching none.
- Verification: `check_row candidate filelock 4.3.0 clean`.
- The behaviour probe was run again on 4.3.0, on Linux, with umasks 002, 022 and 077. In each case a second lock object and a second same-user process both got `Timeout` while the lock was held, the lock file existed while held and after release, and a second process acquired after release. The lock-file modes were 0664, 0644 and 0600. The planner's prototype runs and trial-lock runs on 4.2.1 are replaced by the implementation runs on 4.3.0 recorded in the pull request.
- Files owned: the four files named in Task, plus this plan file for this amendment.
- Owner decisions: the sentence there about raising the published floor to `filelock>=4.2.1` dates from the 2026-12-01 scan. In the 2026-12-09 re-scan every `filelock` release from 3.20.3 to 4.2.12 matched at least 29 records (4.2.1 to 4.2.12: 30 each), so a published floor of `filelock>=4.2.1` would still admit releases with matches. The smallest floor that excludes every release with a match is `filelock>=4.3.0`; that figure is recorded on treesitter-chunker#570 (comment of 2026-12-09). Part a's alternative for its decision 1 also names `filelock>=4.2.1`; that file is outside this part and is not changed here. The default for that decision (no floor change) is unaffected, and this part changes no published floor.
- Floor row text: "one of 26" counts the records published 2026-12-04 that match 3.20.3 and give 4.3.0 as the fixed version. 4.2.1 matches 29 records that give 4.3.0.
- Other statements from the 2026-12-01 scan that no longer hold: "4.2.0 matches 17 advisories" (the re-scan found 44), and "All six scan clean in OSV" (4.2.1 matched 30 records). Under "Not verified by the planner", Windows behaviour applies to `filelock` 4.3.0 as well; it rests on the full-tier run before merge.

The text above this section is unchanged. Where the two differ, this section governs.
