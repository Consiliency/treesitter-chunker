---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_vscode_extension_manifest.py tests/test_repo_hygiene.py
---

# Detailed plan: Remove the unused mocha devDependency from the VS Code extension (treesitter-chunker#570, part g)

## Task

**Outcome served:** `npm audit` on the VS Code extension's lock reports nothing, without taking mocha 12 and the minimatch advisory it would bring in.

Files owned: `ide/vscode/treesitter-chunker/package.json`, `ide/vscode/treesitter-chunker/package-lock.json`, `tests/test_vscode_extension_manifest.py` (new), `scripts/run_ci_smoke.py`.

Depends on: nothing. Independent of parts a to f.

Conflicts with: parts a and d and treesitter-chunker#69, treesitter-chunker#590, treesitter-chunker#670 and treesitter-chunker#679 share `scripts/run_ci_smoke.py`. Rebase the single list entry and retain the neighboring entries. No other wave-6 plan owns the extension manifests.

Remove `mocha` and `@types/mocha` from `devDependencies` and regenerate the lock. Do not upgrade mocha.

## Research summary

Re-scanned on 2026-12-01: all 121 packages in `ide/vscode/treesitter-chunker/package-lock.json` were sent by name and version to the public OSV API, and `npm audit --package-lock-only` (npm 12.2.1) was run on a scratch copy. Every package in the lock is a devDependency; `.vscodeignore` keeps `node_modules` out of the VSIX.

| Issue item | Now | Evidence |
| --- | --- | --- |
| `serialize-javascript` (high) via `mocha` 10 | **Still open, three advisories**: GHSA-5c6j-r48x-rmvq (high, fixed 7.0.3), GHSA-qj8w-gfj5-8c6v (fixed 7.0.5), GHSA-m5mm-p8h7-m29v (low, fixed 7.1.3). Locked: `serialize-javascript` 6.0.2 under `mocha` 10.8.2 | OSV; `npm audit`: "2 vulnerabilities (1 moderate, 1 high)" |
| `minimatch` <11.0.1 (GHSA-g3hv-75wg-m249) via `glob@^8` | **No longer matches.** The advisory was edited on 2026-11-04; its range is now `>=7.0.0, <11.0.1`. Locked `minimatch` is 5.1.8 | OSV record; `npm audit` does not list it |

The issue's proposed fix, mocha 12, makes the scan worse. A scratch lock with `"mocha": "^12.0.0"` resolved mocha 12.0.3 and a clean `serialize-javascript` 7.1.4, but also a nested `minimatch` 10.2.6 and `glob` 13.0.7 (GHSA-qxr8-q827-836c). The two minimatch ranges cover 7.0.0 up to 11.0.1 exclusive, and 7.4.0 through 11.0.7 inclusive (patched in 11.0.8). mocha 12 also needs Node `^20.19.0 || >=22.12.0`. [First minimatch advisory](https://github.com/advisories/GHSA-g3hv-75wg-m249) · [Second minimatch advisory](https://github.com/advisories/GHSA-c859-jr93-m5j4)

mocha is not used. The extension has one source file, `src/extension.ts`, and no test harness: `git ls-files ide/vscode` lists only `.vscodeignore`, `README.md`, `out/extension.js`, `out/extension.js.map`, `package-lock.json`, `package.json`, `src/extension.ts` and `tsconfig.json`. `package.json` still has `"test": "node ./out/test/runTest.js"`, which points at a file that does not exist, so `npm test` already fails. No workflow or script installs or tests the extension. `tsconfig.json` sets no `types` list, and no source references mocha or glob.

Trial on a scratch copy: delete the two lines from `package.json`, then

```console
$ npm install --package-lock-only --ignore-scripts --no-audit --no-fund
up to date in 423ms
$ npm audit --package-lock-only
found 0 vulnerabilities
```

The lock drops from 121 to 52 packages. No remaining package changes version (`typescript` stays 4.9.5, `glob` 8.1.0 and `minimatch` 5.1.8 stay, held by the direct `glob` devDependency). An OSV scan of the new lock finds nothing. Removing `glob` and `@types/glob` as well also gives a clean lock (42 packages), but they carry no advisory, so they are out of scope here.

With `NODE_ENV=production`, an audit can omit the vulnerable dev graph. The explicit `npm audit --package-lock-only --include=dev --json` trial reported 121 dev packages and two findings on the base, then 52 dev packages and zero findings on the candidate. In the compile trial (Node 24.22.3, npm 12.2.1, TypeScript 4.9.5), both compilers recreated the tracked JavaScript and source map byte for byte.

No Python package, `api/` file or REST behaviour is involved.

## Changes

### `ide/vscode/treesitter-chunker/package.json` (modify)

- `devDependencies["mocha"]` (`"^10.0.0"`) — delete — unused; the only path to `serialize-javascript`.
- `devDependencies["@types/mocha"]` (`"^10.0.0"`) — delete — types for the removed package.
- Leave `scripts.test`, `scripts.pretest`, `glob`, `@types/glob` and `@vscode/test-electron` as they are. The dead `test` script predates this change and is not an advisory.

### `ide/vscode/treesitter-chunker/package-lock.json` (modify)

- Regenerate in the extension directory with `npm install --package-lock-only --include=dev --ignore-scripts --no-audit --no-fund`. Expect 52 non-root records and the same version for every surviving package.

### `tests/test_vscode_extension_manifest.py` (create)

Read both JSON files with the Python standard library. For each target package, match its complete `node_modules/<name>` path components at any depth. Compare numeric major, minor and patch as integers. Ignore SemVer build metadata and order a prerelease below the final release with the same numeric triple. All comparison bounds here are final releases.

- `test_extension_serialize_javascript_meets_the_advisory_floor` — every resolved `serialize-javascript` must reach 7.1.3, the highest of the three fixes. Report each offending lock path and version. An absent package passes. [Serialize JavaScript advisory](https://github.com/advisories/GHSA-m5mm-p8h7-m29v)
- `test_extension_minimatch_stays_out_of_the_advisory_range` — reject a resolved `minimatch` in either public range above, including nested copies. The direct glob's 5.1.8 passes.
- `test_extension_lock_matches_manifest` — for each of `dependencies`, `devDependencies`, `optionalDependencies` and `peerDependencies`, compare the manifest mapping with the root entry `packages[""]`, defaulting missing fields to empty mappings.

### `scripts/run_ci_smoke.py` (modify)

- Add `"tests/test_vscode_extension_manifest.py"` once to `CI_SMOKE_TESTS` in the policy-test block near `"tests/test_python314_lock_wheels.py"`. Keep part a's adjacent floor and REST contract entries together when rebasing. Pull-request CI runs these three offline tests.

## Documentation impact

None — the extension README does not describe running tests, and no packaged file changes.

## Dependencies & order

1. Use `Refs treesitter-chunker#570` in the PR. On the rebased parent run the baseline audit below **before editing**. Save the audit result and dev count.
2. Remove the two manifest entries, regenerate the lock with the command under Changes, add the offline tests and their PR smoke entry. Run the candidate audit. Commit the four files together.
3. Run the two clean scratch compilations below against the actual parent and committed candidate. Save both audit summaries and both comparison results in the PR.

## Verification

In one Bash session, use the same registry and npm version for both scans. An audit service error or a scan omitting dev packages provides no baseline.

```bash
set -eu -o pipefail
scratch=$(mktemp -d "${TMPDIR:?}/extension-advisories.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
base_sha=$(git merge-base origin/main HEAD)
ext=ide/vscode/treesitter-chunker
audit_extension() {
    local stage=$1 rc=0
    ( cd "$ext" && npm audit --package-lock-only --include=dev --offline=false --audit-level=info --json ) \
        > "$scratch/$stage.json" || rc=$?
    .venv/bin/python -I - "$scratch/$stage.json" "$stage" "$rc" <<'PY'
import json, sys
from pathlib import Path

path, stage, rc = sys.argv[1:]
report = json.loads(Path(path).read_bytes())
assert "error" not in report
findings = report["vulnerabilities"]
total = report["metadata"]["vulnerabilities"]["total"]
dev = report["metadata"]["dependencies"]["dev"]
assert dev > 0 and int(rc) == int(total > 0)
if stage == "base":
    assert {"mocha", "serialize-javascript"} <= findings.keys() and total >= 2
else:
    assert total == 0 and findings == {}
print(stage, dev, "dev packages,", total, "findings")
PY
}
audit_extension base       # before the manifest or lock change
# Apply step 2, then use the same shell:
audit_extension candidate

git diff --stat "$base_sha" -- "$ext"       # package.json and package-lock.json
git diff "$base_sha" -- "$ext/package.json" # exactly two deleted lines
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_vscode_extension_manifest.py tests/test_repo_hygiene.py
.venv/bin/python -c 'from scripts.run_ci_smoke import CI_SMOKE_TESTS; assert CI_SMOKE_TESTS.count("tests/test_vscode_extension_manifest.py") == 1'
.venv/bin/python -m ruff check tests/test_vscode_extension_manifest.py scripts/run_ci_smoke.py
.venv/bin/python -m black --check tests/test_vscode_extension_manifest.py scripts/run_ci_smoke.py
```

After committing the candidate, compile one copy at a time. Moving the tracked `out` directory aside requires the local compiler to recreate both files before they can compare equal.

```bash
for stage in base candidate; do
    rev=$base_sha
    if test "$stage" = candidate; then rev=HEAD; fi
    dest="$scratch/$stage"
    mkdir "$dest"
    git archive "$rev" "$ext" | tar -x -C "$dest" --strip-components=3
    ( cd "$dest" && mv out out-tracked &&
        npm ci --include=dev --ignore-scripts --no-audit --no-fund &&
        test -x node_modules/.bin/tsc && npm run compile )
done
.venv/bin/python -I - "$scratch/base/package-lock.json" "$scratch/candidate/package-lock.json" <<'PY'
import json, sys
from pathlib import Path

old, new = (json.loads(Path(path).read_bytes()) for path in sys.argv[1:])
assert old["lockfileVersion"] == new["lockfileVersion"] == 3
before, after = old["packages"], new["packages"]
assert len(after) - 1 == 52
for path, record in after.items():
    if path:
        assert record["dev"] is True and record["version"] == before[path]["version"], path
        name = path.rsplit("node_modules/", 1)[-1]
        assert name not in {"@types/mocha", "mocha", "serialize-javascript"}, path
PY
for file in extension.js extension.js.map; do
    cmp "$scratch/base/out/$file" "$scratch/candidate/out/$file"
    cmp "$scratch/base/out/$file" "$scratch/base/out-tracked/$file"
    cmp "$scratch/candidate/out/$file" "$scratch/candidate/out-tracked/$file"
done
```

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| substitute the parent's lock, keeping the candidate manifest in scratch | `test_extension_serialize_javascript_meets_the_advisory_floor` (6.0.2) and `test_extension_lock_matches_manifest` |
| insert `packages["node_modules/example/node_modules/minimatch"] = {"version": "10.2.6", "dev": true}` into a disposable copy of the candidate lock | `test_extension_minimatch_stays_out_of_the_advisory_range` fails. Change that version to 11.0.1 and it must still fail on the second range, then to 11.0.8 and it must pass. No registry resolution is involved. |
| restore `"mocha": "^10.0.0"` in `package.json` only | `test_extension_lock_matches_manifest` |

## Acceptance criteria

- [ ] Both audits run online with development dependencies included. The pre-edit audit reports mocha and serialize-javascript. The candidate audit covers 52 dev packages and reports zero findings.
- [ ] The manifest loses exactly its direct `mocha` and `@types/mocha` entries. The regenerated v3 lock has 52 non-root records, all marked `dev: true`, with neither mocha package nor serialize-javascript anywhere. Each surviving lock path keeps its parent's version. These counts and removals are acceptance checks for this change.
- [ ] Both scratch builds use the local TypeScript compiler. Both emitted files are byte-identical across locks and to their tracked counterparts.
- [ ] PR smoke includes the three new passing tests. Each named mutation has the specified outcome, and a nested safe release passes.

## Owner decisions

None. The VSIX excludes these unused test dependencies. A future extension test harness can use mocha with advisory-clean resolved versions of serialize-javascript and minimatch.
