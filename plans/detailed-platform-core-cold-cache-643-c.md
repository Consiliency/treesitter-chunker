# Detailed plan: run both platform-core partitions and preserve their results (treesitter-chunker#643, slice c)

Files owned: `scripts/run_platform_core.py` (runner and bundle check), `tests/test_platform_core_pack_partition.py`, `tests/test_pytest_skip_report.py`, `docs/development/cache-transaction-contract.md`, `CONTRIBUTING.md`, `CHANGELOG.md`. Correct a platform-specific marker in an audited test file only with native evidence and an updated slice b inventory.

Depends on: treesitter-chunker#654 and its recorded follow-up timing disposition, treesitter-chunker#643 slices a and b, and treesitter-chunker#644 slice b following mirror publication.

Conflicts with: treesitter-chunker#654 in the runner, sentinel tests and adjacent contributor paragraph. Rebase the contract and changelog on treesitter-chunker#644 slice b. Coordinate other contract edits with treesitter-chunker#590 and contributor edits with treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#594, treesitter-chunker#623, treesitter-chunker#657 and treesitter-chunker#666. Preserve selector additions from treesitter-chunker#69.

## Task

**Outcome served:** the platform-core runner returns actual wheel-only regression failures on a cold cache, verifies bundle availability once, then runs the complete remaining selection. CI still receives one combined skip report and Linux coverage result.

## Research summary

At the 8.0.0 source base `scripts/run_platform_core.py` selects one serial pytest child with `-xq -rfEs`, a skip plugin and Linux coverage. The offline reproduction had at least 1,127 failures before later validator/cache-cleanup discoveries. The existing CI prefetch step is fatal and precedes the runner. The new local runner contract applies whenever the runner starts. A hosted outage can still fail earlier in the verified CI acquisition step.

`chunker.prewarm.prewarm(deadline=300)` checks cached manifest metadata and archive size/hash before reuse. Its successful result is a content-addressed **archive**. Some tests read an extracted Python library by pathname. The existing native prefetch can materialize libraries from a verified archive offline. CI already does whole-pack extraction.

treesitter-chunker#654 measures one CPU line and every setup/call/teardown of at least one second on Linux. Its sentinel deliberately returns nonzero from the first child. The observed 8.0.0 Linux collection includes duplicate factory IDs. Preserve each original occurrence and report both collections' cost.

## Changes

### `scripts/run_platform_core.py` (modify)

- Define `PACK_UNAVAILABLE = 10`. Print the selector list once, in its existing order. On Linux print `linux_cpu_summary()` once before the first pytest child. Flush phase labels before starting work and record monotonic wall seconds for the hermetic run, bundle check and pack run separately.
- Give both pytest children the same native `tests_for_platform(platform)` vector. Keep `-xq -rfEs -p scripts.pytest_skip_report`, add phase options **before** the selectors, and put Linux-only coverage flags and `--durations=0 --durations-min=1.0` **after** the selectors. Continue to pass options directly to these children. Keep the two invocations serial.
- Hermetic run: enter slice a's `hermetic_env()`, remove any inherited `CHUNKER_PYTEST_SKIP_REPORT_APPEND` from its child copy, and run with `-p scripts.pytest_pack_gate -m "not pack"`. Use the usual Linux `--cov=chunker --cov-report=xml`. Return the supervised `finish(returncode)` if nonzero. Do not attempt the bundle check after a failed first run.
- Bundle check: `pack_bundle_error() -> str | None` uses the **caller's** actual cache configuration after closing the denied context. Call the existing verified prewarm with a finite 300 s deadline. Ensure path-only consumers can find their libraries even on a cache that initially holds only the verified archive. Use the native offline prefetch recipe for the required extracted images established in slice b (at least Python), in an isolated child with external proxies denied. Bound the extraction wait and reap it. A normal verified cache needs no external network to extract. Keep verification and extraction errors visible, including timeouts. A successful prewarm alone cannot prove extraction.
- On bundle unavailability, emit exactly one actionable line beginning `language-pack bundle unavailable`, including the sanitized cause, that the marked tests did not run, and `treesitter-chunker setup prewarm`. Return 10. Never convert a pytest assertion, fixture failure or an empty production selection to 10.
- Pack run: use `-m pack`, the original cache and manifest variables, and `CHUNKER_PYTEST_SKIP_REPORT_APPEND=1`. On Linux pass `--cov=chunker --cov-append --cov-report=xml --durations=0 --durations-min=1.0`. Return the second pytest exit code, including 1 and 5. The first run can leave a partial report on failure. No new CI job, duplicated run of an occurrence, or global pytest options.

### `tests/test_platform_core_pack_partition.py` (modify)

Add runner tests with a recording fake for the pytest launcher and a fake bundle check. Run them on the existing three-platform selector:

| Test | Oracle |
|---|---|
| `test_hermetic_phase_deselects_pack_tests_and_denies_the_pack` | Assert exact selection, gate, active loopback URL, initially empty private cache and first-write mode. On macOS the targets are the final arguments. |
| `test_pack_phase_follows_a_green_hermetic_phase_and_a_ready_bundle` | Events in order: first pytest, bundle check with the caller's settings, second pytest. The second child gets its correct marker, caller pack configuration and append flag. |
| `test_hermetic_failure_returns_before_the_bundle_check` | Nonzero sentinel propagated, exactly one pytest child, no bundle check. |
| `test_missing_bundle_is_one_clear_failure` | Green first child plus check returning a diagnostic gives one pytest child, one actionable line and status 10. |
| `test_pack_phase_status_is_the_exit_status` | Return 1 and 5 independently from the second child and preserve each result. |
| `test_linux_pack_phase_appends_coverage` | First and second child both have Linux coverage and the complete duration flags, only the second has append. Neither non-Linux child gains coverage/timing flags. CPU line exactly once on Linux. |
| `test_bundle_check_prepares_path_only_consumers` | Given a synthetic verified archive staged via the existing prewarm test pattern, start with empty `libs`, extract a real parser library offline and assert its path and bytes. Also check a failed verification never initiates extraction. |
| `test_bundle_check_acquires_from_empty_caller_cache` | Import the `mirror` and `cache_parent` fixtures and the `SOURCE` and `_compile_probe_fixture` helpers (from `tests.test_verified_prewarm` and `tests.test_compiled_grammar_analysis_contract`). Build a platform-named native library exporting `tree_sitter_python`, plus one for every other extraction language slice b requires, and archive them. After `mirror.install`, set the synthetic manifest's `languages` and `groups` to exactly those archive members, recompute the test-only identity with platform URLs omitted, patch the prewarm identity and serve that manifest. Start with an empty private caller cache and invoke the real `pack_bundle_error()`. Require `None`, exactly one manifest request and one archive request, cached archive bytes equal to the served archive, and the extracted Python library's bytes. (The TypeScript-only recipe in `test_fresh_chunk_and_concurrent_native_getter` cannot satisfy the Python extraction.) |

Use tiny **real pytest** sessions for selection, failure precedence and skip accounting. Patch only the target vector and bundle-check boundary, and use a delegating subprocess spy to record each child's status, stdout and args. Reuse the private child cwd, independent report destinations, encoding, plugin loading and timeout discipline from the existing fixture.

- `test_two_phases_run_every_test_once_with_real_pytest`: register `pack` in the temporary ini. Use four node IDs: a plain pass/skip and a marked pass/skip with different reasons. On macOS-shaped argv require status 0, two terminal summaries each showing `1 passed, 1 skipped, 2 deselected`, exactly one execution per node and exactly two skip rows with the expected IDs and reasons.
- `test_two_phase_real_assertion_status`: a retained-case assertion fails before any bundle check. Separately fail a marked assertion after a green first run and successful check. Each path must return 1 and name the failing ID. With an empty selection in either complete production phase, require 5.
- `test_two_phase_coverage_contains_both_sources`: in a private Linux-shaped fixture instrument distinct executed lines from each child. Read the final coverage data/XML and assert the union. Keep outer skip JSON, coverage database, XML and `COV_CORE_*` safe from child writes.

### `tests/test_pytest_skip_report.py` (modify)

- Give `run_tiny_suite` and treesitter-chunker#654's fake/delegating run functions an `env=None` keyword. Forward the supplied child environment, including denial settings, plus fixture-specific UTF-8/isolation overrides. The full-suite caller may omit `env`. Preserve all skip assertions and parent-report sentinels.
- In `test_platform_core_duration_argv_and_exit`, expect the gate plugin and `-m "not pack"` before the targets. Its nonzero sentinel still gives exactly one child. Preserve pure Linux telemetry tests and the real failing-node assertion in `test_linux_platform_core_emits_named_duration`. Preserve the full threshold reports in both successful Linux children and the one-child failure path.

## Documentation impact

- `docs/development/cache-transaction-contract.md`: remove the obsolete forward reference at base lines 1403–1405. Keep the historical `TestParserCaching.test_multiple_languages` fix (1407–1411) with treesitter-chunker#635. Move the inventory at 1413–1452 to a dedicated `## Pack-dependent platform-core tests (treesitter-chunker#643)` section. Retain the smoke Boundary IR, language-smoke and Rust distinctions, fix the registry swallowing description, and document the completed audit, marker granularity, child observations and their scope, three labelled steps, status 10 and recovery. Preserve the cache paragraph and mirror refresh procedure from treesitter-chunker#644 under CI cache documentation.
- `CONTRIBUTING.md`: update local platform validation and report paragraphs. Use “hermetic run” and “pack run”. Keep “pytest phase” for setup/call/teardown and the treesitter-chunker#654 CPU observation. Describe skip aggregation, failure precedence and the cold-cache remedy.
- `CHANGELOG.md`: add one testing entry under Unreleased. Preserve adjacent CI/mirror entries. Parser pins, fact versions, Boundary IR goldens, `call_resolution="name"` behavior and workflow budgets stay intact.

## Dependencies & order

1. treesitter-chunker#654 lands first. Slices a and b and treesitter-chunker#644 slice a are preparatory. They can add selectors during the follow-up timing window while keeping one pytest child.
2. [owner] Resolve mirror redistribution before publication. [executive] Publish and verify the mirror, then land treesitter-chunker#644 slice b.
3. [executive] Follow [step 1 of the timing follow-up](detailed-platform-core-duration-654.md#follow-up-cohort). Preserve the original five attempts and their inconclusive disposition. Record the follow-up disposition on [treesitter-chunker#654](https://github.com/Consiliency/treesitter-chunker/issues/654) before merging slice c, even if inconclusive. Land slice c last, rebased onto the timing assertions and mirror documentation. Compare only like layouts, selectors, counts and cache states.

   If the split has landed at the anchor, collect nothing. If it lands before the disposition, stop at the split and preserve earlier slots. In either case record the interruption on treesitter-chunker#654, leave the issue open and require a reviewed amendment before any new sample.

## Verification

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_platform_core_pack_partition.py`

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pytest_skip_report.py
.venv/bin/ruff check scripts/run_platform_core.py tests/test_platform_core_pack_partition.py tests/test_pytest_skip_report.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check scripts/run_platform_core.py tests/test_platform_core_pack_partition.py tests/test_pytest_skip_report.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

Admit one serial Linux platform run on a suitable host for the cold check. Use an empty cache under inherited disk scratch, retaining the caller's HOME and ordinary network settings for unrelated tests:

```bash
set -eu
d=$(mktemp -d "${TMPDIR:?}/core-cold.XXXXXXXX")
trap 'rm -rf -- "$d"' EXIT
rc=0
TREE_SITTER_LANGUAGE_PACK_CACHE_DIR="$d/cache" \
  TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL=http://127.0.0.1:9/parsers.json \
  .venv/bin/python scripts/run_platform_core.py --platform linux >"$d/run.log" 2>&1 || rc=$?
test "$rc" -eq 10
test "$(rg -c '^language-pack bundle unavailable' "$d/run.log")" = 1
rg '^language-pack bundle unavailable.*setup prewarm' "$d/run.log"
! rg '^FAILED ' "$d/run.log"
```

| Mutation | Required failure |
|---|---|
| M1: pass the parent env in the first run | Denial/cache assertions in `test_hermetic_phase_deselects_pack_tests_and_denies_the_pack` fail. |
| M2: ignore the bundle error or check before the first child | The one-line/one-child oracle or real retained-assertion test fails. |
| M7: remove `--cov-append` | Linux argv test and two-source coverage check fail. |
| M8: stop after the green bundle check, or run `not pack` twice | The four-ID real pytest test loses marked outcomes or duplicates plain ones. |
| Swallow a pytest failure in either phase | `test_two_phase_real_assertion_status` fails for that case. |
| Replace full threshold timing with a top-20 report or print the CPU line twice | The Linux argv/CPU tests fail. |
| Skip required extraction on an archive-only cache | The path-only consumer test fails its library check. |
| Return an error before prewarm whenever the cached archive is absent | `test_bundle_check_acquires_from_empty_caller_cache` fails: no requests are made and no library is extracted. |

## Acceptance criteria

- [ ] The suite command, existing skip/timing tests and each named mutation establish both real execution paths. The cold command returns 10 only after the hermetic run passes. Both cold outcomes hold: an empty caller cache is acquired, verified and extracted, and an archive-only cache is extracted.
- [ ] On each hosted OS, attach the full collection and both selected ID multisets, the two terminal summaries, original conclusions and uploaded skip rows. Match slice b's oracle. Compare Linux total passed to the comparable base plus actual added passing cases; compare exact skip rows, reconciling only documented additions or platform changes. Missing phases or nonzero execution are partial evidence.
- [ ] Record wall time for each run and the bundle check separately on Linux, macOS and Windows. Sum the two pytest times and outcome counts, retain both Linux threshold tables and the single CPU line. Distinguish the extra collection cost from bundle time. Keep PR budgets (90 minutes Linux, 45 Windows/macOS).
- [ ] [executive] Record the native evidence with checkout and job links as a runner-stamped amendment. Complete the documentation move and preserve the mirror refresh paragraph. The pre-merge three-OS evidence and recorded follow-up timing disposition on treesitter-chunker#654 support closure.

## Owner decisions

None for the partition. Mirror redistribution belongs to treesitter-chunker#644.

Closes Consiliency/treesitter-chunker#643
