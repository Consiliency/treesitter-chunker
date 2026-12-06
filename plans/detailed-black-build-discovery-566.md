---
automation:
  suite_command: >-
    BLACK_NUM_WORKERS=1 RAYON_NUM_THREADS=1 .venv/bin/python -m pytest
    -q -p no:cacheprovider tests/test_lint_path_policy.py
---

# Detailed plan: Make CI Black check the tracked build package

## Task

**Outcome served:** A formatting violation in any tracked Python source covered by CI Black fails the check, including violations in `chunker/build/`.

Files owned: `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `CONTRIBUTING.md`, `docs/development/RELEASE_CHECKLIST.md`, `tests/test_lint_path_policy.py`.

Depends on: No open issue. Main at `6d169ec5` includes the Ruff coverage from treesitter-chunker#517 and the fixture policy from treesitter-chunker#682.

Conflicts with: treesitter-chunker#593, treesitter-chunker#610, treesitter-chunker#657 and treesitter-chunker#666 share contributor documentation. treesitter-chunker#666 shares CI YAML. Coordinate possible CI workflow edits with treesitter-chunker#644.

Resolve treesitter-chunker#566 by adding the four tracked build modules as literal Black file arguments. Keep the published directory and tool scope. A new tracked module or stub missed by discovery must fail the policy test and identify the missing path.

## Research summary

On `6d169ec5` (8.0.0), CI invokes Ruff and Black at `.github/workflows/ci.yml:214` and `.github/workflows/ci.yml:217`. Release repeats them at `.github/workflows/release.yml:72` and `:73`. Black 25.12.0 skips `build/` during recursion through three independent rules in `.gitignore:8`, `pyproject.toml:199` and Black's own `DEFAULT_EXCLUDES`. An explicit file bypasses all three, while `force-exclude` still protects the vendored serializer (`pyproject.toml:188`). The existing policy test compares the commands across four surfaces and measures Ruff directory discovery (`tests/test_lint_path_policy.py:74`, `:103`).

Reproduced from the repository root with the locked Python 3.14 interpreter. Final output lines are shown below. The verbose run reported `ignored: matches a .gitignore file content` for each of the four Python files.

```console
$ BLACK_NUM_WORKERS=1 .venv/bin/python -m black --check --no-cache -v chunker/build/
No Python files are present to be formatted. Nothing to do 😴
$ BLACK_NUM_WORKERS=1 .venv/bin/python -m black --check --no-cache chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py
4 files would be left unchanged.
```

Both exit codes were 0. Adding just the directory, negating only the Git ignore, or narrowing only the project's regex leaves a discovery gap. The remedy sketched in the issue (re-include in `.gitignore` plus an anchored `extend-exclude`) still exits 0, because Black's built-in default `--exclude` also lists `build` (`black/const.py:2`) and can only be replaced, not narrowed. Replacing it by setting `[tool.black] exclude` turns off `.gitignore` handling for the whole run (`black/__init__.py:750`, `:802`), so Black would then check every gitignored source under the listed roots. This plan therefore changes operands, not configuration. A fifth tracked build module is caught before merge by `test_every_tracked_ci_python_source_reaches_black` in the required `policy` job (`.github/workflows/ci.yml:48`, `:598`). Literal file arguments avoid shell expansion and exclude untracked siblings in the ignored package. Substituting the proposed operands in the read-only discovery audit selected 769 tracked sources for Black and 745 for Ruff.

**Complete tracked inventory at the base revision.** Git lists 1,082 `.py` files and zero `.pyi` files. Black selects 765 and skips 317. Ruff selects 745 and skips 337. Each directory entry below denotes every tracked Python source recursively under that prefix.

| Skipped by | Paths | Count | Policy |
| --- | --- | ---: | --- |
| Black only | `chunker/build/__init__.py`, `chunker/build/builder.py`, `chunker/build/platform.py`, `chunker/build/system.py` | 4 | Unintended. Include all four. Ruff already selects them. |
| Black only | `chunker/boundary/_canon.py` | 1 | Vendored serializer. Black force-exclusion is deliberate. |
| Ruff only | `scripts/` | 25 | Black-only directory in the published commands. |
| Both | `tests/fixtures/call_resolution/` | 119 | Byte-pinned inputs. See `tests/test_call_resolution_fixture_collection.py:3`. |
| Both | `.ai-dev-kit/` (31), `.claude/` (17), `api/` (3), `archive/` (69), `benchmarks/` (10), `docs/` (1), `examples/` (51), `packages/` (4), `profiling/` (1), `site/` (1), `spec_tests/` (4) | 192 | Outside the published path lists. |
| Both | `tools/governed_scope_commitment.py` | 1 | The fourth tool is outside the three named in `CONTRIBUTING.md:82`. |

The remaining 740 paths reach both commands. The following read-only audit prints **each skipped pathname** with its tool and the totals. Run it in the base checkout to reproduce this inventory. It reads the real CI arguments, captures Black's selected files just before formatting, and uses Ruff's file-list output.

```bash
PYTHONDONTWRITEBYTECODE=1 BLACK_NUM_WORKERS=1 RAYON_NUM_THREADS=1 .venv/bin/python - <<'PY'
import os
import shlex
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import black
from click.testing import CliRunner

root = Path.cwd().resolve()
lines = (root / ".github/workflows/ci.yml").read_text(encoding="utf-8").splitlines()
def args(tool):
    prefix = f"uv run --locked --all-extras {tool} "
    (line,) = [line for line in lines if prefix in line]
    return shlex.split(line.split(prefix, 1)[1])

raw = subprocess.check_output(["git", "ls-files", "-z"])
tracked = {os.fsdecode(p) for p in raw.split(b"\0") if p.endswith((b".py", b".pyi"))}
def rel(p):
    return Path(p).absolute().relative_to(root).as_posix()

with patch("black.concurrency.reformat_many") as dispatch:
    result = CliRunner().invoke(black.main, args("black"), catch_exceptions=False)
    assert result.exit_code == 0, result.output
    dispatch.assert_called_once()
    black_seen = {rel(p) for p in dispatch.call_args.kwargs["sources"]}
listing = subprocess.check_output(
    [sys.executable, "-m", "ruff", *args("ruff"), "--show-files", "--no-cache"],
    text=True,
)
ruff_seen = {rel(p) for p in listing.splitlines()}
for tool, seen in (("Black", black_seen), ("Ruff", ruff_seen)):
    missing = sorted(tracked - seen)
    print(tool, "checked", len(tracked & seen), "skipped", len(missing))
    for path in missing:
        print(tool, path)
PY
```

## Changes

### `.github/workflows/ci.yml` (modify)

- `Black` step — add four literal operands immediately after `chunker/`. Use the following canonical command on all four surfaces. CI already caps Black at two workers (`.github/workflows/ci.yml:20`).

```bash
uv run --locked --all-extras black --check chunker/ chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
```

### `.github/workflows/release.yml` (modify)

- `release-validation` / `Validate source and full test tier` — use the canonical Black line above. Leave the step's `env` unchanged. A release worker bound is outside this issue.

### `CONTRIBUTING.md` (modify)

- Local validation block and explanation at `CONTRIBUTING.md:64` and `:70` — update the Black line and document why Ruff accepts the directory and Black needs file operands. Adding a tracked build module or stub requires listing it wherever the command is mirrored.

### `docs/development/RELEASE_CHECKLIST.md` (modify)

- Local-First Validation at `docs/development/RELEASE_CHECKLIST.md:83` — mirror the canonical Black line.

### `tests/test_lint_path_policy.py` (modify)

- Module docstring and `BLACK_PATHS` — describe both discovery policies and add the four file operands in canonical order. Retain `test_lint_and_format_commands_match_canonical_list` and its four command-file cases.
- `OWNED_ROOTS` and `OWNED_TOOL_FILES` (new constants) and `_expected_sources(tool)` (new helper) — `OWNED_ROOTS = {"black": ("chunker/", "cli/", "tests/", "scripts/"), "ruff": ("chunker/", "cli/", "tests/")}`. `OWNED_TOOL_FILES` spells the three tool paths as its own string literals. It must not reference `GOVERNED_TOOLS`, `BLACK_PATHS` or `RUFF_PATHS`. `_expected_sources` inventories the index with the existing NUL-delimited `_tracked()` and keeps `.py` and `.pyi`. In `_tracked()`, decode each entry with `os.fsdecode` in place of the whole-output UTF-8 decode at `tests/test_lint_path_policy.py:100`. The expected scope stays independent of the command operands and tool configuration. Exempt only `tests/fixtures/call_resolution/` for both tools and exactly `chunker/boundary/_canon.py` for Black. Use component-delimited prefixes. Keep this oracle independent even if someone edits both workflows and the canonical command constants together.
- `test_every_tracked_ci_python_source_reaches_black` — add a test that runs the pinned Black CLI from `ROOT` (`monkeypatch.chdir(ROOT)`, since the call is in-process through `click.testing.CliRunner`) with the actual arguments parsed from the single CI Black line using `_command_lines` and `shlex.split`. Intercept only the final multi-file formatting call, as in the verified audit above. Require exit 0, exactly one dispatch, and equality of `seen & tracked` and the expected set. Report sorted missing and extra paths. The failure message says to add each missing path to the Black command in the four `COMMAND_FILES` and to `BLACK_PATHS`. This exercises argument parsing, Git ignores, all Black exclusions and file selection without reformatting hundreds of files in the policy job.
- `test_every_tracked_python_source_under_listed_roots_reaches_ruff` — use the same independent oracle with Ruff's scope and its real `check --show-files` output. Keep the existing positive build and negative fixture assertions. Include the three individual tool paths in the comparison. A missing CLI directory or named tool must be observable even when all command mirrors match.
- `test_violation_in_tracked_build_module_fails_ci_black` — add a real subprocess check, using `sys.executable -m black` and the CI arguments, in the disposable repository from `_probe_repository`. Create its empty `scripts/` input. Give the child a private `BLACK_CACHE_DIR` under `tmp_path`, `BLACK_NUM_WORKERS=1`, and a bounded timeout. Keep the existing Ruff F401 test.
- In the Black test, **after** the fixture helper has force-tracked the package, put the legal but misformatted line `ci_format_probe=  1\n` into untracked `build/lib/generated.py`, `chunker/example/build/lib/generated.py` and `chunker/build/local_only.py`. The second file is under a traversed root. Assert from `_tracked(cwd=root)` that these three are absent and `chunker/build/builder.py` is present. The clean tracked tree must exit 0. Append a blank line and the same bad assignment to the tracked builder. Require exit 1. Read the `would reformat ` records from stderr. Black prints a command-line file relative to the child's working directory and a discovered file absolute, so normalize each record with `(root / record).resolve().relative_to(root.resolve()).as_posix()`. Require the set to equal `{"chunker/build/builder.py"}`. Cache isolation and the changed file length make the bad line observable.

## Documentation impact

The contributor guide and release checklist publish the commands developers run. The issue changes CI discovery only. It needs no consumer changelog, public API, Boundary IR, scope-fact version, parser pin or golden update.

## Dependencies & order

1. Add the independent coverage tests and disposable Black violation test. On the base revision, the Black inventory must identify the four build paths, and the violation test must observe the erroneous exit 0. Ruff coverage should pass.
2. Update both workflows, both documentation commands and `BLACK_PATHS` together. The pinned base requires no formatting edits to the four sources.
3. Run the verification commands in an isolated implementation checkout with the locked 3.14 environment. Rebase shared workflow or documentation hunks before final verification.
4. [executive] After local validation, push the candidate branch and use the normal PR gates. The standing Windows preflight (`CONTRIBUTING.md:206`) is not required. Every entry of its batch (`scripts/run_windows_preflight.py:10`) is already in the batch the PR's `windows-2025` job runs (`scripts/run_platform_core.py:11`, `:111`), and none is a file this plan changes.
5. [executive] No PR job runs `tests/test_lint_path_policy.py` on Windows. The `policy` job is Ubuntu (`.github/workflows/ci.yml:52`) and the platform-core batch omits the file. The hosted full tier runs all of `tests/` on `windows-2025` and `macos-latest` (`.github/workflows/ci.yml:514`, `scripts/run_full_suite.py:19`). Once the PR gates pass on the final candidate SHA, dispatch that tier once with `gh workflow run ci.yml --ref <candidate branch>`. Record the dispatch run ID and verify its head SHA equals the final candidate. On both `windows-2025` and `macos-latest` require the `Full suite on primary Python` step to have conclusion `success`. Read the corresponding `full-suite-skips-windows` and `full-suite-skips-macos` artifacts and require no skipped module or node ID from `tests/test_lint_path_policy.py`. Record the run ID and SHA in the PR before merge. No WIN-host run is needed. It would repeat this hosted run.

## Verification

Effective `automation.suite_command` for this change:

```bash
BLACK_NUM_WORKERS=1 RAYON_NUM_THREADS=1 .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_lint_path_policy.py
```

Run the following separately, with headroom and the project's admission rules for closeout gates:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_call_resolution_fixture_collection.py -k 'black_excludes or ruff_excludes'
RAYON_NUM_THREADS=2 .venv/bin/python -m ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
BLACK_NUM_WORKERS=2 .venv/bin/python -m black --check chunker/ chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
.venv/bin/python scripts/mypy_gate.py
.venv/bin/python -m mypy --follow-imports=silent --allow-untyped-defs --allow-incomplete-defs --allow-untyped-calls --check-untyped-defs --no-pretty --no-error-summary --show-error-codes tools/sync_governed_test_transport.py
BLACK_NUM_WORKERS=1 RAYON_NUM_THREADS=1 .venv/bin/python scripts/run_ci_smoke.py
git diff --check
```

The last two Python commands complete the pre-push list at `CONTRIBUTING.md:60`. The smoke tier is a two-worker batch (`scripts/run_ci_smoke.py:137`) that includes the changed policy file (`scripts/run_ci_smoke.py:101`). Run it once, before push, and record both outcomes.

Apply each discriminator separately to a disposable implementation checkout and run the indicated test with the suite command's pytest options:

| Mutation | Required failing test and diagnostic |
| --- | --- |
| **Directory-only Black** — replace the four file operands with `chunker/build/` on all surfaces including `BLACK_PATHS`. | `test_every_tracked_ci_python_source_reaches_black` lists all four omissions. `test_violation_in_tracked_build_module_fails_ci_black` gets exit 0 for the broken builder. |
| **Single silent skip** — add `chunker/_internal/cache\.py` as an alternative in Black's force-exclude regex. | The Black inventory flags exactly `chunker/_internal/cache.py`. The four build files still reach Black. |
| **Lost named tool** — delete `tools/governed_scope.py` from `GOVERNED_TOOLS` and from the Ruff and Black commands in all four mirrors. | `test_lint_and_format_commands_match_canonical_list` still passes. Both discovery tests name the omitted tool, because `OWNED_TOOL_FILES` still lists it. |
| **New tracked stub** — create `chunker/build/new_probe.pyi` containing `field: int` and a final newline. Force-add only that file to the disposable checkout's index. | `test_every_tracked_ci_python_source_reaches_black` reports `chunker/build/new_probe.pyi` as its only missing path. After the path is added as a literal operand in all four mirrors and `BLACK_PATHS`, the policy suite passes. |
| **Generated input admitted** — add `chunker/build/local_only.py` to the Black argv in the disposable violation test. | The clean-control assertion in `test_violation_in_tracked_build_module_fails_ci_black` receives exit 1 and identifies the untracked sibling. |
| **Protected input admitted** — clear Black's force-exclude for the vendored serializer. | The Black inventory reports `chunker/boundary/_canon.py` as an extra selected path, regardless of its formatting. |
| **Release drift** — remove just `chunker/build/system.py` from release validation. | `test_lint_and_format_commands_match_canonical_list` fails its release workflow case. |

## Acceptance criteria

- [ ] The policy suite passes with all four command mirrors matching. The single-file and directory-only mutations fail with the specified paths. The new-stub mutation fails with only `chunker/build/new_probe.pyi` and passes once that path is listed.
- [ ] The real Black subprocess passes the generated-file controls and fails solely on the tracked builder probe. The existing Ruff F401 discriminator still passes. Both are proven by the suite command.
- [ ] The inventory command on the base plus only these edits shows 769 tracked sources selected by Black and 745 by Ruff. The four build modules account for the entire delta. The policy tests compute expected paths from Git on each run so later source additions are covered.
- [ ] The fixture-policy, canonical Ruff, canonical Black, mypy gate, governed-tool mypy, smoke-tier and whitespace commands above exit 0.
- [ ] The dispatched full-tier run's head SHA equals the final candidate. On `windows-2025` and `macos-latest` the `Full suite on primary Python` step concluded `success`, and neither `full-suite-skips-windows` nor `full-suite-skips-macos` lists a skipped module or node ID from `tests/test_lint_path_policy.py`. The PR records the run ID.

## Owner decisions

None.
