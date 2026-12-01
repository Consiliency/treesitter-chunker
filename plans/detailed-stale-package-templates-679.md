# Detailed plan: Retire the three Homebrew formulas and the conda recipe (treesitter-chunker#679)

## Task

**Outcome served:** A developer checking out the main package can identify PyPI as its supported distribution channel without mistaking an obsolete recipe for an installation method.

Files owned: `conda/meta.yaml`, `homebrew/treesitter-chunker.rb`, `packaging/homebrew/treesitter-chunker.rb`, `treesitter-chunker.rb`, `tests/test_release_hygiene_policy.py`, `docs/packaging.md`, `packaging/README.md`, `chunker/build/README.md`, `examples/build_demo.py`, `CHANGELOG.md`.

Depends on: [owner] approval to retire the four named tracked files. No issue dependency.

Conflicts with: treesitter-chunker#536, treesitter-chunker#610 and treesitter-chunker#623 share the release-hygiene test module. treesitter-chunker#357 shares the packaging guide and changelog. treesitter-chunker#543, treesitter-chunker#644, treesitter-chunker#570, treesitter-chunker#593, treesitter-chunker#594, treesitter-chunker#643, treesitter-chunker#812 and treesitter-chunker#815 also own the changelog. Merge unreleased entries by hunk.

Base: `6d169ec5ce56a3046f0639d43a51808ccaf74204` (8.0.0). The 2026-09-11 decision covers distribution. Obtain the separate source-file disposition below before applying this plan.

## Research summary

All four templates have a placeholder source checksum, although their Python declarations already say 3.14. The long Homebrew formula targets 0.1.0, pins tree-sitter 0.20.4 and pyarrow 14.0.1, and runs the grammar scripts from site-packages (`homebrew/treesitter-chunker.rb:6`, `:18`, `:33`, `:61`).
Both 1.0.0 formulas test a `chunker` executable (`treesitter-chunker.rb:21`, `packaging/homebrew/treesitter-chunker.rb:21`), while the project exposes `treesitter-chunker` and `tsc` (`pyproject.toml:105`).
The conda recipe names 0.1.0 and runs the scripts relative to its source directory (`conda/meta.yaml:2`, `:8`, `:18`).
The source oracle is 8.0.0, Python >=3.14, tree-sitter >=0.26,<0.27 and pyarrow >=22.0.0 (`pyproject.toml:3`, `:6`, `:37`, `:47`).

Read-only reproduction on the planning base, with exact output:

```console
$ git grep -c -F PLACEHOLDER_SHA256 HEAD -- conda/meta.yaml homebrew/treesitter-chunker.rb packaging/homebrew/treesitter-chunker.rb treesitter-chunker.rb
HEAD:conda/meta.yaml:1
HEAD:homebrew/treesitter-chunker.rb:9
HEAD:packaging/homebrew/treesitter-chunker.rb:1
HEAD:treesitter-chunker.rb:1
```

This reproduces stale release inputs. Native compilation, installation and publication were not exercised.

**Reference inventory at the planning base**

| Surface | Use and disposition |
| --- | --- |
| Release policy | `docs/packaging.md:47` records the owner decision. `.github/workflows/packages.yml:6` has manual dispatch only, one job without token scopes, an error notice and `exit 1`. Conda has no publishing job either. `README.md:39` and `specs/active/release-process-spec.md:38` accurately describe the suspension. |
| Release checklist | `docs/development/RELEASE_CHECKLIST.md:6`, `:63`, `:71` already cover production PyPI releases, the native rebuild gates and the release-hygiene tests. There is no recipe-refresh step to remove or add for retirement. |
| Source packaging and scripts | `MANIFEST.in:12` includes the grammar scripts. Its Ruby wildcard at line 31 is scoped to test fixtures. No directive names or includes the four recipes. `scripts/package.py:51` and `scripts/test_packaging.sh:16` use `scripts/fetch_grammars.py` and `scripts/build_lib.py` for local grammar and Python distribution builds. The reference runs from recipes to scripts. Keep the scripts and their manifest entries. |
| Runtime reader | `BuildSystem.create_conda_package` probes conda-build, resolves the checkout-relative recipe, and returns `(False, Path())` if it is absent (`chunker/build/builder.py:695`, `:710`). `chunker/build/system.py:61` delegates. The build contract explicitly requires a configured recipe (`chunker/contracts/build_contract.py:84`). The helper can still serve a locally supplied recipe. The demo and component docs currently advertise creating one with the stock checkout. |
| Other conda/Homebrew APIs | `chunker/contracts/{build_contract,build_stub,distribution_contract,distribution_stub}.py` declare or stub the two creation methods. `tests/test_phase13_contracts.py:97` and `:117` name the methods checked for availability. `tests/test_phase15_integration.py:196` uses a distribution stub and its own output path. `docs/development/mypy-baseline.txt:98` and `:108` record existing signatures. Preserve these interfaces. |
| Artifact verification | `chunker/build/builder.py:773` and `:1279` verify caller-provided conda archives, including an archive member named `info/recipe/meta.yaml`. `tests/test_tarfile_safe_extract.py:79`, `:117`, `:155` exercise artifact payloads and platforms independently of the repository recipe. |
| Policy consumers | Only `tests/test_release_hygiene_policy.py:223` and `:231` open the tracked templates to check the floor. Its separate suspension test at line 1360 asserts the actual workflow configuration. CI policy and smoke already run this file (`.github/workflows/ci.yml:66`, `scripts/run_ci_smoke.py:106`). |
| CI path classification | `tests/test_ci_scope_policy.py:64` and `:76` use synthetic path strings. The test calls `classify` without opening files. Preserve the cases so a future native build input still routes to code CI. |
| Historical and incidental references | Earlier entries in `CHANGELOG.md`, `specs/phase-plans-v4.md`, `specs/archive/ROADMAP.md`, old plans, `archive/` docs and archived phase-build/distribution tests describe earlier work. The generated `site/` is historical. Homebrew GCC in `tests/test_reproducible_grammar_build.py` and Graphviz installation in `cli/main.py`, `examples/debug/README.md` and `examples/dependency_visualization.py` concern third-party tools. |

To enumerate individual tracked hits, including archived paths, rerun:

```bash
git grep -nIiE 'homebrew|\bconda\b|create_conda_package|meta\.yaml|treesitter-chunker\.rb|brew (install|tap)|packages\.yml' 6d169ec5 -- .
```

## Changes

### `conda/meta.yaml` (delete)

- Delete the 0.1.0 conda recipe, including its placeholder SHA and grammar build step.

### `homebrew/treesitter-chunker.rb` (delete)

- Delete the 0.1.0 formula with its obsolete Python resources and grammar installation commands.

### `packaging/homebrew/treesitter-chunker.rb` (delete)

- Delete the 1.0.0 formula under the native packaging directory.

### `treesitter-chunker.rb` (delete)

- Delete the separate 1.0.0 formula at the repository root. Git history retains all four sources.

### `tests/test_release_hygiene_policy.py` (modify)

- Add `import subprocess` after `import re`.
- Replace `test_conda_recipe_respects_python_floor` and `test_homebrew_formulas_respect_python_floor` with `test_retired_native_package_template_is_untracked(path)`. Parameterize over the four exact deletion paths above. Use each path as its pytest ID.
- Query `subprocess.run(["git", "ls-files", "-z", "--", path], cwd=ROOT, check=True, capture_output=True).stdout` and assert it equals `b""`, reporting the path on failure. This follows the tracked-file policy in `tests/test_repo_hygiene.py:27`. A locally supplied, untracked conda recipe is outside the release policy.
- Keep the independent project, Docker, wheel, BAML and workflow floor checks, the native suspension test and the publication test. The replacement assertion must fail even if a reintroduced file has a valid SHA and Python floor.

### `docs/packaging.md` (modify)

- In “Native package status”, replace the generic recipe-retention sentence with “The Debian and RPM recipes under `packaging/` remain available for repair. The three Homebrew formulas and the conda recipe were retired (treesitter-chunker#679).” Keep the dated PyPI decision and current workflow behavior.
- In “Native distribution rebuild backlog”, replace the obsolete Homebrew bullet with “**Homebrew and conda:** build any future recipe from a published release with a verified source URL, version and checksum. Verify hashes and complete Python 3.14-compatible runtime dependencies, and exercise both `treesitter-chunker` and `tsc`.” Change “**All three:**” to “**All formats:**” so the existing clean-install, platform, CLI/parser and offline-cache checks apply to all four formats. Preserve the heading and publication gate.

### `packaging/README.md` (modify)

- Identify Debian and RPM as the remaining repair inputs. State that the Homebrew and conda templates were retired under treesitter-chunker#679, and retain the link to the rebuild gates.

### `chunker/build/README.md` (modify)

- Correct the overview, `BuildSystem` bullet and optional dependency at lines 10, 20 and 153. Explain that the legacy local conda builder requires conda-build and a caller-supplied `conda/meta.yaml` at the root of a source checkout. An installed wheel contains no recipe. Keep the artifact-verification guidance.

### `examples/build_demo.py` (modify)

- Remove lines 105–117, including the blank line before the fifth demonstration step. Leave one blank line before the final “Demo Complete” print. A stock checkout can demonstrate wheel creation and verification.

### `CHANGELOG.md` (modify)

- Insert `## [Unreleased]` followed by a blank line above `## [8.0.0] - 2026-12-01`, or reuse the unreleased section if a peer added it. Under `### Removed` (create or reuse), add one entry naming `homebrew/treesitter-chunker.rb`, `packaging/homebrew/treesitter-chunker.rb`, `treesitter-chunker.rb` and `conda/meta.yaml` as retired source templates. Point readers to PyPI, link `docs/packaging.md` and cite treesitter-chunker#679. Preserve the dated release records.

## Documentation impact

Document the retirement where users choose a package, inspect the old repair inputs, or run the build example. The PyPI release checklist already delegates re-enablement to the packaging guide. Debian/RPM packaging, the separate BAML wheel release, grammar compilation and conda artifact verification each retain their existing scope.

## Dependencies & order

1. [owner] Record the choice for treesitter-chunker#679, including the four literal paths if approving retirement. [executive] Attach the decision reference to the implementation assignment. For a phase-runner handoff, record the approval receipt in a runner-stamped plan amendment before the deletion step consumes it.
2. In the implementation worktree, capture the clean starting revision as `base=$(git rev-parse HEAD)`. Run `git status --short -- conda/meta.yaml homebrew/treesitter-chunker.rb packaging/homebrew/treesitter-chunker.rb treesitter-chunker.rb` and `git diff --exit-code 6d169ec5 -- conda/meta.yaml homebrew/treesitter-chunker.rb packaging/homebrew/treesitter-chunker.rb treesitter-chunker.rb`. Reconcile any intervening edits to those files before deleting them.
3. Add the replacement policy test and run `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py::test_retired_native_package_template_is_untracked` against the intact index. Expect four assertion failures reporting the tracked paths.
4. Satisfy the file-deletion guard with the approved, exact file list. The repository's `.claude/settings.json:62` registers `.claude/hooks/pre_tool_use.py`, which checks dangerous recursive removals at lines 105–115. With the hook active, remove and stage just the four named files using a nonrecursive, unforced `git rm --` with the literal paths. Do not delete whole directories, use globs or disable a hook. If the active executor requires an additional deletion approval, present the owner decision and exact paths through its normal approval mechanism. A denial stops the deletion.
5. Apply the documentation and demo edits. Run the checks below. Integrate peer changes by hunk in the release-hygiene module, packaging guide and changelog.
6. [executive] Once the candidate is committed and the integration target is known, run the committed-lane check in Verification. Record the owner decision reference, both resolved SHAs, the actual deletion list and guard verdict before integrating that pair. Repeat the check if either tip changes.

## Verification

Use the existing locked 3.14 environment from the implementation worktree root. Check available memory, load, effective limits and pressure before testing. Run these focused checks serially. Use the project's normal admission and capped workers for required broader gates.

`automation.suite_command` = `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py`

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_ci_scope_policy.py -k test_code_paths
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_phase13_contracts.py -k 'build_contracts_have_required_methods or distribution_contracts_have_required_methods'
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_tarfile_safe_extract.py -k build_verifier
.venv/bin/ruff check tests/test_release_hygiene_policy.py
.venv/bin/black --check --workers 1 tests/test_release_hygiene_policy.py examples/build_demo.py
git diff --check "$base"
```

Run `.venv/bin/python scripts/mypy_gate.py` at the normal project type gate. It covers `chunker/` and `cli/`. The workflow suspension test and M679-native-tag below cover the standing release policy.

Verify the fully staged candidate against the four paths in the owner decision using Bash and the starting `base` from step 2. Preserve the sorted manifest outside the disposable mutation tree until the executive records the receipt, then remove it. All ten owned paths already exist on the base, so this retirement must add zero files, including rename destinations. The zero-additions check applies to this change only.

```bash
approved=$(mktemp "${TMPDIR:?}/679-approved.XXXXXX")
cat > "$approved" <<'PATHS'
conda/meta.yaml
homebrew/treesitter-chunker.rb
packaging/homebrew/treesitter-chunker.rb
treesitter-chunker.rb
PATHS
diff -u "$approved" <(git diff --cached --no-renames --diff-filter=D --name-only "$base" -- | LC_ALL=C sort)
git diff --cached --no-renames --diff-filter=A --exit-code "$base" --
git diff --exit-code "$base" -- MANIFEST.in scripts/ .github/workflows/packages.yml .github/workflows/release.yml packaging/debian/ packaging/rpm/ chunker/build/builder.py chunker/build/system.py chunker/contracts/
git diff "$base" -- docs/packaging.md packaging/README.md chunker/build/README.md examples/build_demo.py CHANGELOG.md
```

Review the last diff against the named sections above. Check the active code/config references against the expected builder lookup, synthetic CI input and four policy-test parameters. The comparison includes the matching lines so a surviving file reader fails.

```bash
diff -u - <(git grep --threads=1 -IE '(conda/meta\.yaml|treesitter-chunker\.rb|"conda" */ *"meta\.yaml")' -- '*.py' '*.yml' '*.yaml' '*.toml' '*.in' '*.sh' '*.cfg' '*.json' ':!archive' | sed -E 's/^([^:]+):[[:space:]]*/\1:/' | LC_ALL=C sort) <<'READERS'
chunker/build/builder.py:meta_path = Path(__file__).parent.parent.parent / "conda" / "meta.yaml"
tests/test_ci_scope_policy.py:"treesitter-chunker.rb",
tests/test_release_hygiene_policy.py:"conda/meta.yaml",
tests/test_release_hygiene_policy.py:"homebrew/treesitter-chunker.rb",
tests/test_release_hygiene_policy.py:"packaging/homebrew/treesitter-chunker.rb",
tests/test_release_hygiene_policy.py:"treesitter-chunker.rb",
READERS
```

Check the demo, retirement text and both references to the rebuild gates. Run the block from the implementation worktree in Bash.

```bash
check_demo() {
    .venv/bin/python - "$1" <<'PY'
import ast
import sys
from pathlib import Path

tree = ast.parse(Path(sys.argv[1]).read_text(encoding="utf-8"))
calls = {node.func.attr for node in ast.walk(tree)
         if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
assert {"build_wheel", "verify_build"} <= calls
assert "create_conda_package" not in calls, "demo still calls create_conda_package"
PY
}
check_demo examples/build_demo.py
(
set -eu
rg -n '^## \[Unreleased\]$' CHANGELOG.md
for doc in CHANGELOG.md docs/packaging.md packaging/README.md; do
    rg -nF 'treesitter-chunker#679' "$doc"
done
rg -nF 'The Debian and RPM recipes under' docs/packaging.md
rg -nF 'The main package is published on PyPI' docs/packaging.md
rg -nF '**Homebrew and conda:**' docs/packaging.md
rg -nF '**All formats:**' docs/packaging.md
rg -nF 'conda/meta.yaml' chunker/build/README.md
if rg -ni 'Homebrew recipes in this directory|\*\*All three:\*\*|^- Conda package creation$|Builds distribution packages \(wheels, conda\)' docs/packaging.md packaging/README.md chunker/build/README.md; then exit 1; fi
rg -n '^### Native distribution rebuild backlog$' docs/packaging.md
rg -nF 'every native rebuild gate in `docs/packaging.md`' docs/development/RELEASE_CHECKLIST.md
rg -nF '(../docs/packaging.md#native-distribution-rebuild-backlog)' packaging/README.md
)
```

**Discriminating mutations.** Step 3 exercises all four template cases in the real implementation worktree. Each `tests/test_release_hygiene_policy.py::test_retired_native_package_template_is_untracked[PATH]` must fail with `AssertionError: PATH` while that path is tracked. Rerun the same selector after step 4 and require four passes. A plain copy lacks the Git index this test reads.

| Mutation | PATH |
| --- | --- |
| M679-conda | `conda/meta.yaml` |
| M679-brew-long | `homebrew/treesitter-chunker.rb` |
| M679-brew-packaging | `packaging/homebrew/treesitter-chunker.rb` |
| M679-brew-root | `treesitter-chunker.rb` |

For M679-native-tag and M679-demo, check that each failure is the expected assertion. For M679-relocate, start with the fully staged candidate, then add the base formula under `Formula/` in a disposable copy of the candidate index. The four path tests must still pass, the deletion list must still match, and the additions check must fail on the relocated path. Run from the same Bash session as `check_demo`.

```bash
(
set -euo pipefail
probe=$(mktemp -d "${TMPDIR:?}/679-mutants.XXXXXX")
trap '.venv/bin/python -c "import shutil, sys; shutil.rmtree(sys.argv[1])" "$probe"' EXIT
mkdir -p "$probe/tests" "$probe/.github/workflows"
cp tests/test_release_hygiene_policy.py "$probe/tests/"
sed '/^  workflow_dispatch:/a\  push: {tags: ["v*"]}' .github/workflows/packages.yml > "$probe/.github/workflows/packages.yml"
if .venv/bin/python -m pytest -q -p no:cacheprovider "$probe/tests/test_release_hygiene_policy.py::test_native_distribution_stays_suspended" >"$probe/native.log" 2>&1; then exit 1; else test "$?" -eq 1; fi
rg -F "'push'" "$probe/native.log"
git show "$base:examples/build_demo.py" > "$probe/old_demo.py"
if check_demo "$probe/old_demo.py" >"$probe/demo.log" 2>&1; then exit 1; else test "$?" -eq 1; fi
rg -Fx 'AssertionError: demo still calls create_conda_package' "$probe/demo.log"

cp "$(git rev-parse --git-path index)" "$probe/index"
export GIT_INDEX_FILE="$probe/index"
blob=$(git rev-parse --verify "$base:homebrew/treesitter-chunker.rb")
git update-index --add --cacheinfo "100644,$blob,Formula/treesitter-chunker.rb"
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py::test_retired_native_package_template_is_untracked
diff -u "$approved" <(git diff --cached --no-renames --diff-filter=D --name-only "$base" -- | LC_ALL=C sort)
if git diff --cached --no-renames --diff-filter=A --name-only --exit-code "$base" -- >"$probe/added"; then exit 1; else test "$?" -eq 1; fi
test "$(<"$probe/added")" = Formula/treesitter-chunker.rb
)
```

**Committed-lane check.** [executive] Set `lane_ref` and `target_ref` to the proposed lane and integration target, and `approved` to the retained manifest. Run from the repository root. Resolve both commits and check their merge base before calling the installed guard. Its exit status alone accepts every verdict. For M679-missing-target, substitute a nonexistent target ref and require failure at target resolution, before invoking the guard. Only the real, successful run supplies a receipt.

```bash
(
set -euo pipefail
guard="$HOME/.codex/skills/codex-execute-phase/scripts/pre_merge_destructiveness_check.sh"
lane=$(git rev-parse --verify --end-of-options "${lane_ref}^{commit}")
target=$(git rev-parse --verify --end-of-options "${target_ref}^{commit}")
ancestor=$(git merge-base "$target" "$lane")
actual=$(git diff --no-renames --diff-filter=D --name-only "$ancestor" "$lane" -- | LC_ALL=C sort)
diff -u "$approved" <(printf '%s\n' "$actual")
git diff --no-renames --diff-filter=A --exit-code "$ancestor" "$lane" --
verdict=$(bash "$guard" "$lane" "$target" "$approved")
printf 'lane=%s\ntarget=%s\ndeletions:\n%s\nverdict=%s\n' "$lane" "$target" "$actual" "$verdict"
test "$verdict" = SAFE
)
```

## Acceptance criteria

- [ ] The owner decision names all four paths. The staged deletion list matches exactly, the staged additions check is empty, and the four template tests fail before removal and pass afterward. M679-relocate fails the additions check on `Formula/treesitter-chunker.rb` with all four tests green.
- [ ] The full release-hygiene test module passes, including `test_publication_requires_full_validation_and_verified_artifacts` and `test_native_distribution_stays_suspended`. M679-native-tag fails the latter.
- [ ] The six-line source/config inventory comparison passes, as do the targeted contract, verifier and CI path tests. The protected-file `git diff --exit-code` above is empty.
- [ ] The demo and documentation checks pass. The release checklist names the rebuild gates in `docs/packaging.md`, and the packaging README links to the checked heading. M679-demo fails on the old conda call.
- [ ] Ruff, Black, the baseline mypy gate and `git diff --check "$base"` pass. M679-missing-target stops at ref resolution. [executive] Record both verified commit IDs, the exact committed deletion list, zero additions, the owner decision reference and the `SAFE` verdict for those commits.

## Owner decisions

- **Recommended default — retire the four tracked templates.** [owner] Approve the exact deletion set before implementation. This removes broken source-checkout installation inputs and the need to maintain their floor declarations. Their contents remain available at the planning SHA. Main-package distribution stays PyPI-only.
- **Alternative — regenerate and maintain the templates.** [owner] If this is selected, hold the deletions and replace this implementation plan. Choose a published release as the source, verify its real sdist and dependency hashes, provide complete Python 3.14-compatible resources and conda dependencies, and exercise clean installs plus CLI/parser checks on the proposed platforms. Add the refresh, checksum and install receipts to the release checklist and retain floor checks for the maintained recipes. This incurs ongoing release work. Publication or a tap/channel would require a separate owner decision after the rebuild gates pass.
