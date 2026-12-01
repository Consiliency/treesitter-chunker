---
automation:
  suite_command: ".venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py -k baml"
---

# Detailed plan: Restore native macOS arm64 BAML wheel builds and installs

## Task

**Outcome served:** A candidate change can build and install the BAML companion on Apple Silicon again, with the same minimum macOS and the same five native wheel targets.

Repair treesitter-chunker#536 on base `6d169ec5`. Use a standard `macos-15` arm64 runner for both halves of the workflow. [executive] Record the verified candidate run on the implementation PR and close treesitter-chunker#536 when that PR merges.

Files owned: `.github/workflows/baml-grammar-wheels.yml`, `tests/test_release_hygiene_policy.py`.

Depends on: None.

Conflicts with: treesitter-chunker#610 and potentially treesitter-chunker#679 share the policy test file. Their interpreter scanner and packaging-template checks are separate from the BAML tests.

## Research summary

The checked-in workflow still selects the retired image twice, and GitHub's check annotation identifies the configuration that failed before job startup. [Failed job](https://github.com/Consiliency/treesitter-chunker/actions/runs/42692038278/job/129413971325) · [GitHub's November 2 retirement and supported replacements](https://github.blog/changelog/2026-10-01-github-actions-macos-14-runner-image-retirement/)

```console
$ rg -n '^\s+runner: macos-14$' .github/workflows/baml-grammar-wheels.yml
80:            runner: macos-14
126:            runner: macos-14
$ gh api repos/Consiliency/treesitter-chunker/check-runs/129413971325/annotations --jq '.[].message'
The configuration 'macos-14-arm64-us-default' is not supported
```

Historical run `39613804737` supplies an independent oracle. I opened both artifact ZIPs, read the wheel filenames and internal `Tag:` headers, and checked the arm64 extension's Mach-O minimum. [Successful run](https://github.com/Consiliency/treesitter-chunker/actions/runs/39613804737)

| Target | Artifact ID | Filename suffix and matching internal tag |
| --- | --- | --- |
| Apple Silicon | `12350634459` | `cp312-abi3-macosx_11_0_arm64` |
| Intel | `12351767399` | `cp312-abi3-macosx_10_13_x86_64` |

The Apple Silicon binary has one macOS `LC_BUILD_VERSION` with `minos=11.0`. These are candidate-source baselines. Published 0.1.0 in `uv.lock:1772` and `uv.lock:1773` has the older `cp311-abi3` ABI and a 10.9 Intel tag. The companion's current 3.12 ABI is set in `packages/baml-grammar/setup.py:13` and `packages/baml-grammar/setup.py:20`. [Pinned cibuildwheel 4.2.1 deployment defaults](https://github.com/pypa/cibuildwheel/blob/v4.2.1/cibuildwheel/platforms/macos.py#L319-L367)

## Changes

### `.github/workflows/baml-grammar-wheels.yml` (modify)

- `jobs.wheel.strategy.matrix.include` at line 79 and `jobs.test-wheel.strategy.matrix.include` at line 125 — modify the `macos-arm64` rows to use `runner: macos-15`. Keep `arch: arm64` on the build row and `runs-on: ${{ matrix.runner }}` on both jobs.
- Existing cibuildwheel step at line 93 — add this single step-level env entry alongside `CIBW_ARCHS`. It pins the compiler target on the arm64 build. The empty macOS override preserves cibuildwheel's existing Intel default. Linux and Windows use their own platform settings.

  ```yaml
  CIBW_ENVIRONMENT_MACOS: ${{ matrix.target == 'macos-arm64' && 'MACOSX_DEPLOYMENT_TARGET=11.0' || '' }}
  ```

- Keep the Intel rows at lines 76 and 123 on `macos-15-intel`. It is still a standard x64 runner. GitHub announced availability of this label through August 2027 and now also lists `macos-26-intel`. Recheck both runner schedules before migration. For arm64, `macos-15` is older than `macos-26`, and GitHub starts deprecation with the oldest image after a new general release. A later migration needs its own native build and install evidence. [Intel label lifetime](https://github.com/actions/runner-images/issues/13045) · [Current runner architectures](https://docs.github.com/en/actions/how-tos/write-workflows/choose-where-workflows-run/choose-the-runner-for-a-job) · [Image deprecation policy](https://github.com/actions/runner-images#image-deprecation-policy)
- Reuse the existing Python 3.12 build and grammar smoke test, artifact upload, Python 3.14 wheel-only install and outside-checkout parse at lines 90–107 and 134–149. The workflow edit itself triggers the PR path filter at line 7.

### `tests/test_release_hygiene_policy.py` (modify)

- The existing `test_baml_companion_abi_floor_comes_from_its_build_config` at line 1219 checks the interpreter and ABI. No existing policy pins either BAML runner label. The `macos-latest` text mutation at line 950 targets `ci.yml`. Preserve the BAML step names and mutation anchors at lines 955–963 and 1201–1205.
- `test_baml_macos_runner_matrix` — add cases with pytest IDs `wheel` and `test-wheel`. Use the existing YAML reader `_workflow` at line 501. For each job assert the effective `runs-on` is the matrix runner, exactly one row per macOS target, and the literal mapping arm64 → `macos-15`, x86_64 → `macos-15-intel`. Assert each build row's matching `arch`, and each install target's presence exactly once on the actual test matrix axis. Use independent expected values, so identical errors in both jobs fail.
- `test_baml_arm64_build_pins_macos_deployment_target` — select the unique step invoking `python -m cibuildwheel` in `wheel`. Assert its parsed `step["env"]["CIBW_ENVIRONMENT_MACOS"]` equals the entire literal `${{ matrix.target == 'macos-arm64' && 'MACOSX_DEPLOYMENT_TARGET=11.0' || '' }}`. This catches an inverted condition and a pin moved to the install job.

## Documentation impact

None. The five targets, build and test interpreters, and separate release process are already documented in `packages/baml-grammar/README.md:25` and `docs/packaging.md:14`. This repair preserves those properties.

## Dependencies & order

1. Add the two policy tests first. On the base workflow the two arm64 runner cases and the missing build pin should fail. Apply the workflow edits, then run the local checks below.
2. Exercise each workflow mutation in the table independently in a disposable implementation checkout or scratch copy and restore the candidate between cases. Coordinate shared-file changes with treesitter-chunker#610 and treesitter-chunker#679.
3. Before pushing, run the repository-wide lint, format, both mypy checks and the smoke batch in `CONTRIBUTING.md:60–67` using the locked environment. Set `RAYON_NUM_THREADS=2` and `BLACK_NUM_WORKERS=1`. The smoke runner uses two pytest workers. Obtain shared-host admission for the batch or run it on an authorized host with capacity and admission. [executive] After the focused checks pass, run and record the standing WIN configuration preflight in `CONTRIBUTING.md:206–210` before pushing.
4. [executive] Once the pre-push gates pass, open the implementation PR. Its workflow edit triggers **BAML grammar wheels**. Use a successful first attempt on the final revision. If PR execution is unavailable or the PR run has been rerun, dispatch a fresh run against a branch at the same candidate SHA with `gh workflow run baml-grammar-wheels.yml -R Consiliency/treesitter-chunker --ref "$CANDIDATE_BRANCH"`. The branch ref keeps `publish` skipped.

## Verification

Use the locked 3.14 project environment for local checks. Check shared-host headroom first and run the two file-level pytest commands serially. Keep the companion's separate hosted 3.12 build and 3.14 install.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py -k baml
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py
.venv/bin/ruff check tests/test_release_hygiene_policy.py
.venv/bin/black --check --workers 1 tests/test_release_hygiene_policy.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

| Mutation | Single change | Required failing test from the first command |
| --- | --- | --- |
| `old_arm_builder` | Restore only the arm64 build row to `macos-14`. | `test_baml_macos_runner_matrix[wheel]` |
| `old_arm_installer` | Restore only the arm64 install row to `macos-14`. | `test_baml_macos_runner_matrix[test-wheel]` |
| `intel_on_arm` | Set the Intel build row's runner to `macos-15`. | `test_baml_macos_runner_matrix[wheel]` |
| `arm_build_on_host_floor` | Replace `11.0` with `15.0` in the build setting. | `test_baml_arm64_build_pins_macos_deployment_target` |
| `implicit_arm_floor` | Remove the new environment entry. The tool default could still emit an 11.0 wheel. | `test_baml_arm64_build_pins_macos_deployment_target` |
| `inverted_arm_condition` | Change `==` to `!=` in the build setting. | `test_baml_arm64_build_pins_macos_deployment_target` |

[executive] After completion, set `RUN_ID` to the qualifying GitHub run and `CANDIDATE_SHA` to the full PR head or dispatched branch commit. Capture the first attempt, its ten wheel job logs and its artifacts in a fresh directory. On run `41232512785`, attempt 2 included the successful Intel build and artifact from attempt 1. [Attempt 2](https://github.com/Consiliency/treesitter-chunker/actions/runs/41232512785/attempts/2)

```bash
set -eu
: "${RUN_ID:?set the candidate BAML run ID}" "${CANDIDATE_SHA:?set the candidate commit}"
repo=Consiliency/treesitter-chunker
evidence=$(mktemp -d "${TMPDIR:?}/baml-536.XXXXXX")
gh api "repos/$repo/actions/runs/$RUN_ID" > "$evidence/run.json"
attempt=$(jq -er '.run_attempt' "$evidence/run.json")
test "$attempt" = 1
gh api "repos/$repo/actions/runs/$RUN_ID/attempts/$attempt/jobs?per_page=100" > "$evidence/jobs.json"
mkdir "$evidence/logs"
jq -r '.jobs[] | select(.name | test("^(wheel|test-wheel) \\(")) | .id' "$evidence/jobs.json" > "$evidence/logs/ids"
while IFS= read -r id; do
    gh api --allow-escape-sequences "repos/$repo/actions/jobs/$id/logs" > "$evidence/logs/$id.log"
done < "$evidence/logs/ids"
gh run download "$RUN_ID" -R "$repo" --dir "$evidence/artifacts"
test "$(gh api "repos/$repo/actions/runs/$RUN_ID" --jq '.run_attempt')" = 1
export CANDIDATE_SHA
.venv/bin/python - "$evidence" <<'PY'
import json
import os
import re
import struct
import sys
from email.parser import BytesParser
from pathlib import Path
from zipfile import ZipFile

root = Path(sys.argv[1])
run = json.loads((root / "run.json").read_bytes())
assert run["path"] == ".github/workflows/baml-grammar-wheels.yml"
assert run["head_sha"] == os.environ["CANDIDATE_SHA"]
assert run["event"] in {"pull_request", "workflow_dispatch"}
assert (run["status"], run["conclusion"]) == ("completed", "success")
targets = {
    "linux-x86_64": ("ubuntu-24.04", "x86_64"),
    "linux-aarch64": ("ubuntu-24.04-arm", "aarch64"),
    "macos-x86_64": ("macos-15-intel", "x86_64"),
    "macos-arm64": ("macos-15", "arm64"),
    "windows-amd64": ("windows-2022", "AMD64"),
}
rows = json.loads((root / "jobs.json").read_bytes())["jobs"]
jobs = {row["name"]: row for row in rows}
required = {"source"}
for target, (runner, arch) in targets.items():
    build = f"wheel ({target}, {runner}, {arch})"
    install = f"test-wheel (3.14, {target})"
    for name, step in [(build, "Build and smoke-test cp312-abi3 wheel on Python 3.12"),
                       (install, "Install wheel and parse outside checkout")]:
        required.add(name)
        job = jobs[name]
        assert runner in job["labels"] and job["runner_name"], name
        assert any(s["name"] == step and s["conclusion"] == "success" for s in job["steps"]), name
        log = (root / "logs" / f"{job['id']}.log").read_text(encoding="utf-8-sig", errors="replace")
        log = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", log)
        if name == build:
            _, marker, log = log.partition("##[group]Testing wheel...")
            assert marker, name
            log = log.partition("##[endgroup]")[0]
        assert re.search(r"python -m pytest [^\n]*test_grammar\.py\b[^\n]*\n[\s\S]*?\b[1-9]\d* passed in ", log), name
assert len(rows) == 12 and set(jobs) == required | {"publish"}
assert all(jobs[name]["conclusion"] == "success" for name in required)
assert jobs["publish"]["conclusion"] == "skipped"

artifacts = root / "artifacts"
assert {p.name for p in artifacts.iterdir()} == {"baml-sdist", *(f"baml-wheel-{t}" for t in targets)}
sdist, = (artifacts / "baml-sdist").glob("*.tar.gz")
assert sdist.stat().st_size > 0
for target in targets:
    wheel, = (artifacts / f"baml-wheel-{target}").glob("*.whl")
    assert wheel.stat().st_size > 0
    if target not in {"macos-arm64", "macos-x86_64"}:
        continue
    platform = {"macos-arm64": "macosx_11_0_arm64", "macos-x86_64": "macosx_10_13_x86_64"}[target]
    tag = f"cp312-abi3-{platform}"
    assert wheel.name.startswith("treesitter_chunker_baml_grammar-") and wheel.name.endswith(f"-{tag}.whl")
    with ZipFile(wheel) as archive:
        metadata, = [p for p in archive.namelist() if p.endswith(".dist-info/WHEEL")]
        assert BytesParser().parsebytes(archive.read(metadata)).get_all("Tag") == [tag]
        if target == "macos-arm64":
            binary = archive.read("treesitter_chunker_baml_grammar/_binding.abi3.so")
            magic, cpu, _, _, count = struct.unpack_from("<5I", binary)
            assert (magic, cpu) == (0xFEEDFACF, 0x0100000C)  # thin 64-bit arm64 Mach-O
            offset, versions = 32, []
            for _ in range(count):
                command, size = struct.unpack_from("<2I", binary, offset)
                if command == 0x32:  # LC_BUILD_VERSION: platform and packed minimum OS
                    versions.append(struct.unpack_from("<2I", binary, offset + 8))
                offset += size
            assert versions == [(1, 11 << 16)], versions  # macOS 11.0.0
    print(wheel.name, tag)
print(run["html_url"], run["run_attempt"], run["head_sha"], "11 jobs passed, publish skipped")
PY
```

To check the log verifier locally, remove the build's `Testing wheel...` group from a copy of a passing arm64 job log (`missing_build_smoke`). The Python verifier must fail for that build even with a successful step and install log. Restore the log and confirm it passes.

This checks the artifacts from the candidate run against the historical values. Installing on macOS 15 alone would also accept a wheel with a raised minimum. [executive] Record the run URL, attempt, candidate SHA and verified filenames with the implementation PR and issue before closure. Preserve the two JSON records, ten job logs and artifacts with that evidence.

## Acceptance criteria

- [ ] The focused `automation.suite_command` passes with the new policy tests, fails for each workflow mutation in the table, and passes after restoration. The repository pre-push gates pass and the WIN preflight result is recorded.
- [ ] The candidate evidence command verifies 11 successful jobs on attempt 1. The source job passes. Each of the five Python 3.12 builds and five Python 3.14 installs logs the grammar-test command followed by a positive pytest pass count. The verifier rejects `missing_build_smoke`. Only the tag-gated publisher skips.
- [ ] The same command verifies the sdist and five wheels, both macOS filename and metadata tags, and the arm64 binary's 11.0 minimum. The implementation PR records the run URL, attempt, candidate SHA and verified filenames. The issue links to that evidence.
- [ ] [executive] Close treesitter-chunker#536 after the verified fix merges into the default branch.

## Owner decisions

None.
