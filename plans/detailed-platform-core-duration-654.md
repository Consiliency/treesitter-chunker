# Detailed plan: Measure Linux platform-core duration on the existing CI lane

## Task

**Outcome served:** A maintainer can tell where Linux platform-core spent its time and decide whether a specific speed fix is warranted.

Files owned: `scripts/run_platform_core.py`, `tests/test_pytest_skip_report.py`, `CONTRIBUTING.md` (one sentence under local validation).

Depends on: None. Base is `6d169ec5` (8.0.0, Python 3.14).

Conflicts with: Coordinate runner and fixture changes with treesitter-chunker#643. This plan measures the single pytest invocation on its base. If the proposed partition lands first, reconcile the invocation and workload comparisons before implementation. Coordinate selector changes with treesitter-chunker#69 and the contributor note with treesitter-chunker#666 and other edits to that paragraph.

For [treesitter-chunker#654](https://github.com/Consiliency/treesitter-chunker/issues/654), add enough information to the existing Linux test log to distinguish a slow test phase from a generally slower runner. Keep the 90-minute Linux PR budget and 120-minute full-event platform budget in force.

## Research summary

The November 9 split reproduced from GitHub Actions records. In the closest pair, 1,524 of the 1,562 seconds of extra job time (97.6%) accrued in the platform-core step. Eleven recent Linux jobs took 16:40–23:19 end to end, with a median of 19:51. They provide a current baseline on a different interpreter, image revision and test inventory. The release job on the same SHA provides a separate full-suite measurement.

### Historical reproduction

The following command reads the saved responses to `gh api --method GET "repos/Consiliency/treesitter-chunker/actions/runs/$run_id/jobs?per_page=100"`. Output columns are run ID, Linux job seconds and core-step seconds. Job time starts at runner execution and excludes queue time.

```bash
: "${d:?directory holding the saved jobs-<run_id>.json responses}"
jq -rs 'def seconds: (.completed_at|fromdateiso8601)-(.started_at|fromdateiso8601);
  [.[] | .jobs[] | select(.name|endswith(", linux)"))] | sort_by(.run_id)[]
  | [.run_id, seconds, (.steps[]|select(.name=="Run platform core tests")|seconds)] | @tsv' "$d"/jobs-426*.json
```

```text
42651989254  3497  3348
42661858148  3556  3407
42669045192  3512  3379
42669704670  1950  1855
```

Each run link below opens the measured job. All times in the tables are seconds. “Pack” sums path check, restore, prefetch, save and offline verification where present. E = exact key, F = fallback key, M = miss, — = workflow had no pack-cache step. “Deps” gives dependency cache state. Pytest supplies the decimal suite time independently of the Actions step timestamps.

| November 9 run | Checkout | Job | Core step | Pytest | Fetch / build grammars | Controlled recipes | Deps / pack | Pack seconds |
|---|---|---:|---:|---:|---:|---:|---|---:|
| [42651989254](https://github.com/Consiliency/treesitter-chunker/actions/runs/42651989254/job/129280485929) | 699d3860 | 3497 | 3348 | 3346.36 | 44 / 9 | 74 | E / E | 3 |
| [42661858148](https://github.com/Consiliency/treesitter-chunker/actions/runs/42661858148/job/129315202808) | 041fbbde | 3556 | 3407 | 3405.00 | 41 / 8 | 74 | E / M | 5 |
| [42669045192](https://github.com/Consiliency/treesitter-chunker/actions/runs/42669045192/job/129340367120) | 4d37a234 | 3512 | 3379 | 3377.37 | 38 / 4 | 73 | E / — | — |
| [42669704670](https://github.com/Consiliency/treesitter-chunker/actions/runs/42669704670/job/129342670394) | 00766ae1 | 1950 | 1855 | 1851.48 | 37 / 4 | 40 | E / — | — |

All four used hosted Azure `ubuntu-latest`, image `ubuntu-26.04 / 20261101.186.1`, CPython 3.12.16 and the same exact dependency key. Cache restore took 2–5 seconds and install took 2–3 seconds. The first two runs each reported 3,261 passed and 1,722 skipped. The slow/fast pair ran four minutes apart in centralus and southcentralus, with 3,512/3,513 passed and 1,722 skipped in each. `git diff 4d37a234 00766ae1` shows a two-line parent-path guard and its new test in the child commit. The runner, workflow and lockfile were identical.

In that pair the quiet pytest progress intervals ending at 4%, 11% and 12% took 375/201, 542/313 and 554/283 seconds (slow/fast). The separate recipe suite also took 71.70/39.89 seconds inside pytest. These are several distinct intervals. A progress line covers multiple tests and provides no node ID.

### Recent comparison

Selection on December 1, 2026: one completed-run listing for `ci.yml`, newest first, taking the first eleven non-cancelled runs. All eleven Linux jobs succeeded on attempt 1. Run 46586673075 failed the workflow in other jobs, including full-suite tests. Its successful Linux platform-core observation does not change those failure outcomes.

| Run | Checkout | Job | Core step | Pytest | Fetch / build grammars | Controlled recipes | Deps / pack | Pack seconds |
|---|---|---:|---:|---:|---:|---:|---|---:|
| [46603057539](https://github.com/Consiliency/treesitter-chunker/actions/runs/46603057539/job/142488957405) | 6d169ec5 | 1230 | 1107 | 1104.29 | 36 / 3 | 66 | E / E | 2 |
| [46599163047](https://github.com/Consiliency/treesitter-chunker/actions/runs/46599163047/job/142475826707) | 2c63aa39 | 1040 | 943 | 937.88 | 31 / 3 | 45 | E / E | 2 |
| [46586673075](https://github.com/Consiliency/treesitter-chunker/actions/runs/46586673075/job/142434239954) | 4b28ce88 | 1000 | 891 | 888.75 | 30 / 5 | 53 | E / E | 1 |
| [46583411012](https://github.com/Consiliency/treesitter-chunker/actions/runs/46583411012/job/142423605010) | a322d8be | 1398 | 1235 | 1231.60 | 32 / 5 | 96 | F / E | 3 |
| [46569229821](https://github.com/Consiliency/treesitter-chunker/actions/runs/46569229821/job/142375979508) | c216b020 | 1133 | 1021 | 1017.40 | 33 / 3 | 57 | E / E | 2 |
| [46566069195](https://github.com/Consiliency/treesitter-chunker/actions/runs/46566069195/job/142365289354) | 596a3034 | 1399 | 1253 | 1250.25 | 34 / 5 | 80 | F / F | 4 |
| [46564319727](https://github.com/Consiliency/treesitter-chunker/actions/runs/46564319727/job/142359587474) | eb4c1b52 | 1138 | 1011 | 1007.52 | 40 / 4 | 58 | E / E | 3 |
| [46561827976](https://github.com/Consiliency/treesitter-chunker/actions/runs/46561827976/job/142351216942) | 9c48061e | 1286 | 1151 | 1146.54 | 34 / 6 | 69 | E / E | 2 |
| [46463090312](https://github.com/Consiliency/treesitter-chunker/actions/runs/46463090312/job/142004554415) | 18d887d9 | 1014 | 910 | 906.38 | 32 / 5 | 46 | E / E | 2 |
| [46457403366](https://github.com/Consiliency/treesitter-chunker/actions/runs/46457403366/job/141984163732) | aa0dbf98 | 1357 | 1195 | 1191.52 | 50 / 4 | 80 | E / E | 3 |
| [46451826375](https://github.com/Consiliency/treesitter-chunker/actions/runs/46451826375/job/141964309005) | 70554939 | 1191 | 1066 | 1061.86 | 36 / 4 | 59 | E / E | 2 |

All eleven used `ubuntu-26.04 / 20261122.9.1`, runner 2.338.2 and CPython 3.14.10. Ten logged Azure and one logged AWS (46586673075). The median core step was 1,066 seconds. Dependency restores took 2–5 seconds, installs 3–6 seconds. Ten exact pack hits passed the offline check. The fallback in 46566069195 restored the older pack before saving the new key. There was no entirely cold recent pack in this sample.

At `6d169ec5`, the saved Linux collection lists 8,750 node IDs. Job 142488957405 logged 72 outcomes per full progress line. Matching the lines to collection order gives these four intervals, totaling 569.3 of 1,107 core-step seconds. Positions are one-based. Each interval covers the group as a whole.

| Collected positions | Elapsed seconds | Files represented (under `tests/`) |
|---|---:|---|
| 145–216 | 77.70 | `test_grammar_integrity.py`, `test_native_probe_fixture_cleanup.py`, `test_native_policy_contract.py` |
| 649–720 | 95.09 | `test_public_grammar_validator.py`, `test_grammar_self_test_workflow.py`, `test_core_grammar_cache_cleanup.py`, `test_validation_cache_transactions.py`, `test_cache_entry_transactions.py` |
| 721–792 | 275.02 | `test_cache_entry_transactions.py`, `test_installation_rollback.py` |
| 1,513–1,584 | 121.47 | `test_language_compatibility_records_contract.py`, `test_compatibility_schema_json_contract.py`, `test_compatibility_schema_version_boundaries.py`, `test_compiled_grammar_analysis_contract.py` |

To replay the file mapping from the saved collection, run the command below with `d` from Historical reproduction. It prints the file names and counts for each group.

```bash
for span in 145,216 649,720 721,792 1513,1584; do
  sed -n "${span}p" "$d/../654-A/collect.txt" | cut -d: -f1 | uniq -c
done
```

The corresponding 721–792 interval took 235.62, 275.02 and 296.20 seconds in jobs 142434239954, 142488957405 and 142365289354 (core steps of 891, 1,107 and 1,253 seconds). A separate local run of the two full files reported 86 passed, 4 skipped in 303.90 seconds. Its 52 call phases of at least one second sum to 294.60 seconds. Limiting that report to 20 rows retains just 203.46 seconds (`$d/../654-A/line10-durations.txt`). Across the eleven hosted jobs the Pearson correlation between core and controlled-recipe step times is 0.93. The steps share two test files.

The main dispatch reported 7,026 passed and 1,724 skipped. On the same checkout the release validation job took 1,726 seconds: Graphviz 8, environment 4, grammar prefetch 5, combined lint/type/full-test step 1,701. Full pytest reported 16,594 passed, 24 skipped in 1,606.92 seconds. The release used the same image revision in Azure westus3, with no explicit Actions dependency or pack restore. Its scaling test reported two physical cores. This is the only positive core-count observation and belongs to a different VM and suite. [Release 46657152003](https://github.com/Consiliency/treesitter-chunker/actions/runs/46657152003/job/142676568519)

The platform jobs have x64 evidence in tool paths/cache keys. Their logs omit CPU model, usable CPU count and per-node setup/call/teardown durations. Raw step records and logs are in the scratch directory above as `jobs-<run>.json` and `log-<job>.txt`. To recover one log while retained, use `gh api --allow-escape-sequences --method GET "repos/Consiliency/treesitter-chunker/actions/jobs/$job_id/logs" > "$d/log-$job_id.txt"`. One jobs record and one selected job log per run suffice.

### Ranked explanations

1. **Different effective runner throughput.** Several widely separated pytest intervals and a second, partly overlapping test invocation slowed by similar factors on adjacent commits. Same image, interpreter and dependency key. CPU model, contention, filesystem and subprocess performance remain possible contributors. Region alone cannot distinguish them.
2. **Test or fixture work inside pytest.** Repeated builds, child-process startups or waits can amplify throughput differences. Coverage is active in the Linux runner. The historical log localizes the bulk of the time to pytest but cannot name a test, identify a compiler invocation inside it or measure coverage overhead. The recent sample crosses revisions and test inventories.
3. **Cache, prefetch or native build before pytest.** The historical fast/slow pair spent 4 seconds apiece building grammars. An exact pack hit and a confirmed miss both produced slow jobs on the other two revisions. These measured setup costs cannot account for the 25-minute gap. Cold-cache availability still belongs to treesitter-chunker#643 and treesitter-chunker#644.

## Changes

### `scripts/run_platform_core.py` (modify)

- In `main()`, append `--durations=0` and `--durations-min=1.0` after the two Linux coverage flags at line 159. Locked pytest prints every setup, call and teardown report taking at least one second with its node ID, and counts the shorter reports it hid. Pass both options directly to the existing pytest child so nested invocations keep their own options.
- Add `linux_cpu_summary(cpuinfo: Path = Path("/proc/cpuinfo")) -> str`. Read the first `model name` field and query the process-visible logical count with `os.process_cpu_count()`. Handle `OSError` independently for each lookup. Use `unknown` for an absent or unreadable model, or a count that raises or returns `None`. In the Linux branch of `main()`, print the returned line with `flush=True` before launching pytest, for example `platform-core CPU model=Example CPU usable_logical=2`. Either field can remain available when the other lookup fails.
- Keep the existing test order and selectors, skip-report plugin, coverage flags, `-xq -rfEs` and child return code (lines 124–163). The Actions logs already supply checkout, image, region, cache outcomes, compiler-step times and job wall time. The plan needs one pytest invocation and no new CI job or artifact upload.

### `tests/test_pytest_skip_report.py` (modify)

- Add `test_platform_core_duration_argv_and_exit`, parametrized over Linux, macOS and Windows. Substitute one fixed selector through `tests_for_platform`, record the child argv and return a sentinel nonzero status. Assert the ordered common flags and selector, then on Linux only `--cov=chunker`, `--cov-report=xml`, `--durations=0`, `--durations-min=1.0` in that order. Assert one invocation and exact status propagation. Check that the CPU line appears only for the Linux lane.
- Add `test_linux_cpu_summary_reports_available_fields`. Supply a cpuinfo fixture with two different model names. Assert the literal first model and a patched process count of 2, then repeat with a count of 1 against the same file. Cover a missing model and a `None` count independently. Exercise Linux `main()` with the cpuinfo read raising `OSError` and a known count, then with the first model readable and the count query raising `PermissionError`. In each case assert the exact line with just the unavailable field set to `unknown`, one pytest child and its sentinel exit status.
- Add `test_linux_platform_core_emits_named_duration`. Use the real subprocess pattern at lines 69–99 with one deliberate assertion failure. Patch `tests_for_platform` to return its file, retain the Linux flags after the target, then append `--durations-min=0` for this fixture only (last value wins). Use an empty temporary pytest config, disabled plugin autoload and explicit `-p pytest_cov.plugin`. Assert exit 1, the native `slowest durations` heading and a `call` row naming the failing node, independent of rank or elapsed time.
- In that fixture seed a parent skip JSON file and a valid `coverage.CoverageData` database with a known file and line under `tmp_path/parent`. Set their absolute paths in the parent test environment. Launch the child in `tmp_path/child` with the checkout root on `PYTHONPATH`. Remove `CHUNKER_PYTEST_SKIP_REPORT`, `PYTEST_ADDOPTS` and every `COV_CORE_*` key from the child environment, and set `COVERAGE_FILE` to an absolute file inside the child directory. XML uses the private cwd. After exit assert the parent JSON bytes and reopened coverage file/line data match what was seeded. CI and release supply absolute skip destinations, and pytest-cov can erase the inherited data file at startup. Preserve the existing skip-report assertions.

## Documentation impact

Add one sentence to the runner-output paragraph in `CONTRIBUTING.md` (lines 155–158 on the base). “On Linux, platform-core also prints the CPU model and usable logical CPU count where available, and each pytest phase that takes at least one second.” The evidence disposition belongs on treesitter-chunker#654.

## Dependencies & order

1. Implement the two runner observations and their narrow tests in the locked Python 3.14 environment. Run the checks below.
2. [executive] Once the measurement reaches ordinary CI, save the first five instrumented Linux platform job attempts from PR, nightly or dispatch traffic in start order, including failures and cancellations. Use one bounded retrospective read. Preserve the original job and step conclusions. A full core observation requires a successful core step, the expected selectors and terminal pytest counts for that checkout, and a complete timing summary. Mark fail-fast, timed-out, cancelled or missing core results as partial. A later step failure preserves both the successful core observation and the failed job outcome. Keep partial attempts in the denominator of five. Use naturally occurring traffic.
3. Prefer pairs on the same checkout. Otherwise match interpreter, image, selectors, terminal counts and cache states, and record the remaining confounders. For each full workload, divide the sum of listed setup/call/teardown seconds by terminal pytest seconds. Record the share and the remaining seconds. For each comparable pair:
   - Align rows by **node ID and phase**. Sum signed slow-minus-fast differences for matched rows and compare that sum with the core-step delta. Identify the share still unexplained, including short phases and time outside pytest.
   - For a unique phase known to have executed in both runs, absence from a complete threshold report puts that duration below 1.0 second. If only the slow side lists it at `s` seconds, its increase is at least `s - 0.005 - 1.0` seconds, allowing for display rounding. Record one-sided bounds separately from measured differences. Leave missing execution, changed skips, repeated node IDs or truncated logs unpaired.
   - Use controlled recipes as a secondary signal. Their step runs four files, two shared with core (`test_reproducible_grammar_build.py` and `test_remaining_builder_contract.py`). Check for shifts outside both files before attributing a broad slowdown to runner throughput.
4. [executive] Report the number of comparable full workloads out of five. If fewer than five qualify for the comparison, leave treesitter-chunker#654 open as inconclusive and identify what is missing. With five, report the median core seconds, maximum/median and matched slow/fast ratios. Flag a core step at least 1.6 times the median or a matched slow/fast pair at least 1.6 times apart (a majority of slow runs can move the median). The November pair was 1.82× and the recent eleven-job maximum/minimum was 1.41×. Also inspect any job reaching 56 minutes and attribute its time by step, including any later full-suite work. Close as historical only if neither a comparable 56-minute platform workload nor a relative slowdown recurs. If the threshold is reached, report the localized or broad shifts, retain the budgets and keep unresolved causes open. The thresholds guide this investigation only.
5. A runtime fix requires a reproducible expensive operation. If one phase's matched increase or conservative lower bound explains more than half of a comparable core-step gap, isolate it under the same Linux coverage command and instrument the suspected operation with a counter. For example, if setup repeatedly compiles identical immutable input, build that input once per compatible test scope and keep per-case writable state separate. Preserve the original behavior assertions and add a count oracle plus a changed-input invalidation case. Reverting reuse must fail the count test. Scope any such code edit to a follow-up with the measured file, node, operation and before/after evidence.

### Follow-up cohort

Only [two of the first five attempts](https://github.com/Consiliency/treesitter-chunker/issues/654#issuecomment-7473083667) were comparable. Preserve that inconclusive result and all five records. Evaluate the following sample separately.

1. **Freeze the window.** Use the merge of this amendment to `main` as the anchor if the platform runner still launches one pytest child. Record the SHA and merge time on treesitter-chunker#654 before inspecting any follow-up jobs. Use ordinary CI traffic only. Never request a dispatch or rerun for this investigation.

    Record the follow-up disposition on treesitter-chunker#654 before merging [treesitter-chunker#643 slice c](detailed-platform-core-cold-cache-643-c.md), even if the result is inconclusive. The original five attempts alone do not clear this timing dependency. All other split prerequisites still apply. This rule supersedes the restart instruction in slice c, step 3. If the split has already landed at the anchor, collect nothing. If it lands before the disposition, stop at the split and preserve the earlier slots. In either case record the interruption, leave treesitter-chunker#654 open and require a reviewed amendment before any new sample.

2. **Select from metadata.** Take the first 15 non-skipped Linux platform job attempts (`test (3.14, ubuntu-latest, linux)` in `ci.yml`) strictly after the anchor and strictly before the earlier of 14 elapsed days or a split merge. For both eligibility and ordering use the job start time in UTC. Use the job creation time only for a terminal job confirmed never to have started. Break ties by ascending numeric job ID. Include PR, merge group, scheduled and manual runs, including repeat attempts. A reused nightly with no platform job contributes nothing. Neither success nor a CPU line is required for selection.

    Follow every run and job page, including older runs with delayed jobs or reruns. [List jobs for each attempt](https://docs.github.com/en/rest/actions/workflow-jobs#list-jobs-for-a-workflow-run-attempt) from 1 through the latest. A run-wide job query needs `filter=all` and verified attempt membership. Count each job ID once under its original attempt. Freeze the slots only when coverage is complete through the cutoff, including ties, and no pending job could change membership. Report unresolved gaps as incomplete evidence.

3. **Keep every slot.** Once the window closes and those jobs finish, read the logs once. Record each attempt and its original conclusion, even if it never reached pytest. Verify ancestry on the actual checkout, including the test merge for a PR. A checkout missing the anchor or using a different runner shape stays in the table as unmatched. Never replace a slot or extend the window to reach five matches.

4. **Compare like workloads.** Before choosing a reference, exclude repeat attempts, unmatched workloads and superseded PR cancellations from the comparison. Record each reason. A superseded PR cancellation requires evidence that a newer run in the same PR concurrency group caused the cancellation. Timing alone is insufficient. Treat uncertain timing or cause as adverse.

    Use the earliest remaining complete first attempt (run attempt 1) containing the anchor, with a single child, the anchor's ordered Linux selectors and exact hits on both caches. Match other eligible first attempts on those conditions, CPython version, runner image revision, terminal pass and skip counts and both cache keys. Report CPU model, usable logical count and region without matching on them.

5. **Preserve adverse outcomes.** Any job or core failure or timeout blocks historical closure. So does every cancellation except a proven PR supersession. That exception applies only to the cancellation itself. Preserve a completed core observation and any later failure separately, including failures in changed tests. Missing, truncated or contradictory evidence needed for selection or classification also blocks closure. Preserve both sides of any discrepancy. Attribute every job reaching 56 minutes by step, including later full-suite work, and keep the issue open. Also flag any excluded attempt whose elapsed core step alone reached 1.6× the comparable core-step median.

6. **Report the result.** Report the comparable count over all selected attempts, exclusions and adverse outcomes. Apply steps 3 and 4 under Dependencies & order to all comparable workloads, including those after the fifth match, with the secondary comparison described below. With no reference, report zero matches and leave the median and ratios undefined. With fewer than five matches, identify the missing evidence and leave the issue open as inconclusive. With at least five matches and no interruption under step 1, close as historical only if there are no adverse outcomes or threshold flags. Limit that conclusion to this window. Another sample requires a reviewed amendment.

    After Consiliency/treesitter-chunker#942, the Linux platform job intentionally skips `Check controlled grammar recipes`. Record that planned skip as an unavailable secondary signal. Leave elapsed time blank and exclude the skip from timing calculations. Use recipe timings only from the same platform job. The planned skip does not block classification. Unexpected gaps in required evidence still block historical closure under step 5.

   Keep the node ID and phase comparisons and check for shifts outside both shared files (`test_reproducible_grammar_build.py` and `test_remaining_builder_contract.py`). Keep any attribution to runner throughput tentative and record the remaining confounders.

## Verification

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pytest_skip_report.py` (serial, one file). Run in the locked environment after the shared-host headroom check. For implementation closeout also use:

```bash
.venv/bin/ruff check scripts/run_platform_core.py tests/test_pytest_skip_report.py
.venv/bin/black --check scripts/run_platform_core.py tests/test_pytest_skip_report.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

Verify the workflows, parser pins and ordered selector lists against the clean base for the change under review. Set `base` to that commit's SHA before editing. The original implementation used `6d169ec5`. For a later amendment, use its own base. Both commands must exit zero.

```bash
git diff --exit-code "${base:?Set base to the pre-edit commit SHA}" -- .github/workflows/ci.yml .github/workflows/release.yml pyproject.toml uv.lock &&
.venv/bin/python -B - "$base" <<'PY'
import runpy
import subprocess
import sys
from types import ModuleType

path = "scripts/run_platform_core.py"
prior = sys.modules["prior_runner"] = ModuleType("prior_runner")
exec(subprocess.check_output(["git", "show", f"{sys.argv[1]}:{path}"]), vars(prior))
current = runpy.run_path(path)
for platform in ("linux", "macos", "windows"):
    assert current["tests_for_platform"](platform) == prior.tests_for_platform(platform), platform
PY
```

Discriminating mutations, each applied individually to a disposable copy:

| Mutation | Independent check that must fail |
|---|---|
| `M654-no-timings`: delete `--durations=0` and `--durations-min=1.0` | `test_linux_platform_core_emits_named_duration` loses the real pytest heading/phase row. |
| `M654-top-n`: replace both flags with `--durations=20` | The Linux case of `test_platform_core_duration_argv_and_exit` sees the wrong flags. |
| `M654-global-timings`: put the timing flags in the shared argv | Non-Linux cases of `test_platform_core_duration_argv_and_exit` see unexpected flags. |
| `M654-hide-failure`: return zero after the child | The sentinel status and real assertion-failure checks both fail. |
| `M654-guess-cpu`: substitute a fixed model or count from the cpuinfo record total | The supplied model and independent process-count cases in `test_linux_cpu_summary_reports_available_fields` must disagree. Include an affinity-limited count of 1 against the two-record fixture. |
| `M654-require-cpuinfo`: propagate the read error | The denied-read case cannot reach its pytest child. |
| `M654-require-affinity`: propagate the count error | The denied-count case of `test_linux_cpu_summary_reports_available_fields` fails before the child can return its sentinel. |
| `M654-inherit-reports`: restore the parent skip and coverage destinations in the real-child fixture | `test_linux_platform_core_emits_named_duration` detects overwritten parent data after pytest exits. Mutate each destination separately to exercise both sentinels. |

[executive] When the instrumented Linux job finishes, download its log using the command above. Set `logfile` to the output for the “Run platform core tests” step within that log and run:

```bash
rg 'platform-core CPU model=.+ usable_logical=([0-9]+|unknown)' "$logfile"
rg 'slowest durations' "$logfile"
rg '\([0-9]+ durations < 1s hidden\.\)' "$logfile"
rg '[0-9]+\.[0-9]+s (setup|call|teardown) +tests/[^ ]+::' "$logfile"
```

Record a runner-stamped evidence amendment on treesitter-chunker#654 with checkout SHA, run/attempt/job links, image/region, CPU line, both cache states, job/step and pytest seconds, terminal counts, original conclusions, reported phase coverage, deltas or bounds and the disposition. Identify missing data explicitly. Preserve original assertion failures, timeouts and cancellation outcomes.

If the evidence singles out one node, set `nodeid` to that exact pytest ID and `work` to an existing private disk scratch directory. Reproduce the candidate on the comparable Linux environment with `CHUNKER_PYTEST_SKIP_REPORT="$work/skips.json" COVERAGE_FILE="$work/.coverage" .venv/bin/python -m pytest -xq -rfEs -p no:cacheprovider -p scripts.pytest_skip_report --cov=chunker --cov-report="xml:$work/coverage.xml" --durations=0 --durations-min=1.0 "$nodeid"`. Check the proposed operation counter and the same behavior assertions before and after the change. Preserve a dependence on preceding setup/order if the node alone does not reproduce it.

## Acceptance criteria

- [ ] The historical reproduction command yields the four rows above. The release remains identified as a full-suite control. A claim of recurring 56–59 minute jobs on 8.0.0 requires new evidence.
- [ ] The suite command passes on the real pytest fixture and the three-platform argv cases. Each named mutation fails its stated oracle.
- [ ] All four log checks pass on a successful full Linux core step and the amendment identifies an actual node and phase. The workflow/pin diff and all three ordered selector comparisons exit zero. The suite command verifies the invocation and failure handling. The contributor note describes both Linux observations.
- [ ] The disposition preserves the first five attempts and their conclusions, reports comparable full workloads out of five, and applies the 56-minute and 1.6× rules in step 4. Partial or unmatched workloads cannot establish closure. Report the [follow-up cohort](#follow-up-cohort) separately with every selected attempt, exclusion and adverse outcome. A later failure retains its own outcome. Any proposed speed fix has a named culprit, independent correctness check, counterfactual mutation and comparable before/after timings. An insufficient sample or unexplained recurring slowdown stays open.

## Owner decisions

None.
