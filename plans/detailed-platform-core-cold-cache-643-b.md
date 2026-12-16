# Detailed plan: classify every platform-core case by real pack use (treesitter-chunker#643, slice b)

Files owned: the 19 `tests/test_*.py` files in the Changes table and any additional platform-core test file identified by the native audit before the marker patch is frozen. The only assertion change is in `tests/test_registry_fallback.py`.

Depends on: treesitter-chunker#654 first. Use the treesitter-chunker#643 slice a marker registration and denial harness for verification. Include concurrently enrolled selectors, including treesitter-chunker#644 slice a, in the implementation-base inventory.

Conflicts with: marker locations in treesitter-chunker#543 (parallel cache identity), treesitter-chunker#69 (supported wheel and trusted artifacts, also new selectors), treesitter-chunker#609 (compiled grammar analysis, native probe cleanup, grammar integrity), treesitter-chunker#611 and treesitter-chunker#613 (native policy, native grammar library, registry admission), treesitter-chunker#590 and treesitter-chunker#612 (cache entry transactions), treesitter-chunker#594 (mypy gate) and treesitter-chunker#812 (Tier 2 Python). Reconcile overlapping files only where the audit identifies a pack case.

## Task

**Outcome served:** each collected instance runs in the earliest phase that can exercise its real assertions. A cold unavailable bundle leaves parser-free and official-wheel regressions visible.

Add `pytest.mark.pack` to confirmed cases. Production still invokes pytest once until slice c. Use the complete current selector vectors as the independent workload oracle.

## Research summary

The offline reproduction at the 8.0.0 source base (`6d169ec5`) ran `.venv/bin/python -m pytest -q -p no:cacheprovider tests/<file>` per file against a cold cache with downloads denied. The seven files from treesitter-chunker#643 produced 297 failures (its table sums to 297). Seven later files contributed another 830. Those 1,127 failures are a floor. The validator alone had five additional failing cases and a passing case which asked for an unavailable language. All five cache-cleanup variants directly request the pack's Python parser.

At `6d169ec5`, `tests_for_platform` returned 95 selectors per OS covering 88 Linux files and 89 Windows/macOS files. At `d06590bf` it returned 97 selectors covering 90 and 91 files respectively. Use the actual implementation base for the audit. Windows and macOS include `test_export_integration_advanced.py`. Linux selects the full factory module and two individual methods. The original Linux inventory contained 8,750 occurrences of 8,738 distinct IDs. Pytest 9.0.3 collected each of the 32 factory cases once at `d06590bf`. Preserve overlapping selectors exactly and compare the multiplicities pytest actually collects.

The Go limits, step-budget and BOM cases use no parser. Mutating the BOM assertion produced a real failure and zero wrapper calls. A whole-module mark would have hidden it. Conversely, `test_validation_cache_rechecks_replaced_local_grammar` explicitly gets the pack's Python binary. The registry fallback loop catches its own assertions: returning `None` for every language passed on the base.

## Changes

Treat the following table as the confirmed starting locations and the audit boundary below as the full population. Resolve candidates by collected ID. Use `pytest.param(..., marks=pytest.mark.pack)` on the affected rows of mixed tables, retaining values, marks, order and IDs. When dependence varies across a product of arguments, mark the exact combinations and prove the same base IDs/order with the collection check. Mark a whole function, class or module only when **every** collected case needs it. Preserve platform skips, xfails, fixture setup and all existing oracles.

| File under `tests/` | Entities and evidence to classify |
|---|---|
| `test_go_version_hints_contract.py` | Mark Go-parser cases. Keep `test_large_build_expressions_are_bounded`, `test_build_expression_search_has_a_step_budget` and all three `test_leading_byte_order_mark_is_skipped` parameters in the first run. |
| `test_cpp_version_hints_contract.py` | All 74 observed cases failed without the real C++ parser. A module mark requires that every collected case on the implementation base still needs it. |
| `test_java_version_hints_contract.py` | Add `import pytest`; mark `test_gradle_target_precedes_source_feature_hint`, the sole case. |
| `test_rust_version_hints_contract.py` | Mark `test_cargo_rust_version_precedes_source_rustc_hint`. |
| `test_call_reference_guard.py` | Add `import pytest`; mark `CallReferenceGuard.test_c_and_cpp_pointer_members_keep_simple_resolution` and `test_scope_and_multiline_simple_chains_keep_resolution`. |
| `test_language_pack.py` | Mark the actual TypeScript and invalid lookup cases in `TestLanguagePackProvider`. Preserve mocked and official-wheel cases. |
| `test_registry_fallback.py` | Inspect `test_registry_has_language_with_fallback`, `test_492_real_custom_grammar_takes_priority`, `test_492_invalid_individual_does_not_poison_valid_combined`, `test_registry_fallback_preserves_language_not_found_error` and `test_multiple_languages_from_fallback`. Mark confirmed lookups including direct Python/JS pack binaries and expected-error probes. |
| `test_boundary_ir_incremental_runtime.py` | Mark confirmed cases of `test_492_incremental_tracks_actual_official_and_custom_sources`, `test_492_provider_failure_preserves_cache_and_mixed_file_continuation`, `test_492_known_version_incompatible_custom_fails_before_cache_identity` and `test_492_null_custom_export_is_typed_and_preserves_mixed_cache`. They copy pack libraries or parse a real Go file. |
| `test_call_resolution_tier2_js.py` | Mark only IDs whose fixture/resolution route uses a real pack grammar. Keep `test_string_literals_decode_exactly`, `test_string_literals_that_do_not_decode_fail_closed`, constant comparisons and wheel-only routes in the first run. The base file also had 100 passing cases and one skipped under denial. |
| `test_call_resolution_identity.py` | Audit rows of `test_imports_mutation_bases_pass_unmutated`, `test_imports_mutation_fails_its_checks`, `test_isolated_mutation_fails_exactly_one_rule`, `test_mutation_fails_its_checks` and `test_mutation_m13_off_mode_byte_fails_check_10` against their actual fixture languages. |
| `test_cr_only_source_lines.py` | Audit `test_anonymous_identity_keeps_parser_row`, `test_dart_declaration_includes_body_on_remapped_input`, `test_julia_grouping_uses_parser_rows`, `test_language_fixture_rows`, `test_language_literals`, `test_matlab_script_ends_at_exclusive_cursor`, `test_multibyte_template_call`, `test_ruby_uses_raw_grammar`, `test_source_definitions_and_calls`, `test_svelte_synthetic_source_rows_and_identity_offsets` by actual language. |
| `test_js_outer_call_sites.py` | In the shared `LANGUAGES` table mark TypeScript and TSX. Leave JavaScript unmarked for chunk metadata, graph/IR and Annex B. |
| `test_parallel_cache_identity.py` | Mark the Rust row of `test_unidentified_provider_bypasses_worker_cache` and `test_pack_cache_with_different_rust_images_stays_unidentified`. Preserve the BAML companion row and its skip. |
| `test_fallback_chunking.py` | Mark the Markdown lookup in `test_zero_config_crlf_windows_at_unicode_path`. |
| `test_core_grammar_cache_cleanup.py` | All five `test_remove_grammar_respects_cache_option` cases call the real pack Python parser. |
| `test_public_grammar_validator.py` | Direct pack cases: `test_appearing_grammar_stat_failure_keeps_requested_invalid_result`, `test_validation_cache_rechecks_replaced_local_grammar`, `test_extensive_validation_reports_metrics_after_local_grammar_parse`, `test_extensive_validation_uses_selected_grammar_for_all_parse_checks`, `test_extensive_validation_rechecks_legacy_cached_result`; also the tolerated actual lookup in `test_parse_samples_reports_unavailable_language`. |
| `test_grammar_compatibility_contract.py` | `test_compatibility_helpers_confine_cache_roots` copies the binary after calling the aliased pack parser. The Python/JS cases of `test_supported_fixture_parsers_accept_real_source` use the wheel route. |
| `test_grammar_management.py` | Of the two runner selectors, `test_real_grammar_mtimes_do_not_invent_compilation_dates` calls the pack's Python parser. Audit `TestSmartGrammarManager.test_diagnose_grammar_healthy` with its local compiled fixture. |
| `test_grammar_self_test_workflow.py` | Inspect `test_registry_benchmark_does_not_load_copied_grammar_in_parent`, `test_cross_component_observation_does_not_load_registered_native_fixture`, `test_relative_caller_root_runs_real_worker_fixture` and the three `build/`-then-cache readers: `test_complete_suite_native_fixture_and_owned_cleanup`, `test_isolated_workflow_parses_fixture_and_rejects_missing_grammar`, `test_health_report_distinguishes_parseable_and_broken_local_grammars`. A missing library can produce an assertion without a GET. |

### `tests/test_registry_fallback.py` (modify)

Remove the blanket exception handler in `TestRegistryFallback.test_multiple_languages_from_fallback`. With a ready bundle require each of Python, JavaScript, TypeScript, Rust and Go to return a usable language. Construct a parser and parse a minimal valid snippet of its language, checking a nonempty root and no syntax error. Keep the same test ID and contextual language in failure output.

### Complete the native audit before freezing the patch

On each applicable OS use a clean implementation checkout with **no compiled grammar** under `build/` (including `.so`, `.dylib`, `.dll`). Keep compilers and checked-in source fixtures available. Do not remove build outputs from someone else's checkout. Use the exact selector list for that OS, including platform-only selectors, overlapping selectors, and new tests.

The other 70 files from the base union are listed below by basename stem (each is `tests/test_<stem>.py`). They also require a recorded disposition. A name here is an audit target, not evidence that it needs a marker.

```text
analyzer_admission_contract benchmark_examples boundary_cache_key boundary_physical_row_cache
cache_entry_transactions call_resolution_tier2_py cli cli_integration_advanced
compatibility_database_reload compatibility_schema_json_contract compatibility_schema_version_boundaries
compiled_grammar_analysis_contract config config_advanced_scenarios core_span_consistency cr_only_python_lines
debug_repl_contract env_config exceptions export_integration_advanced factory file_reader_offsets
git_aware_contract git_aware_linked_worktree grammar_candidate_attribution grammar_candidate_compatibility
grammar_compatibility_cleanup_contract grammar_global_constraints grammar_info_exit_contract
grammar_installer_language_safety grammar_integrity grammar_sample_evidence graphml_caller_label_import
graphml_exporter graphml_yed_export_contract installation_rollback javascript_reference_oracle_contract
javascript_version_hints_contract language_compatibility_records_contract legacy_admission_contract mypy_gate
native_grammar_library_contract native_policy_contract native_probe_fixture_cleanup node_explorer_contract
package_graphml_whitespace parallel parser performance_advanced phase12_integration platform_support_contract
plugin_system public_grammar_cli public_grammar_config public_grammar_registry python_outer_call_sites
python_reference_oracle_contract python_version_hints_contract reference_fixture_oracle registry_admission_contract
remaining_builder_contract repo_ignore_scope reproducible_grammar_build sqlite_export_contract streaming
supported_wheel_verification trusted_artifacts_contract user_grammar_publication validation_cache_transactions
validator_admission_contract
```

1. Before editing markers, collect and save the full ordered baseline. Run each file's **selected targets** with the slice a harness, without `-x` or marker exclusion, in a fresh empty cache for that group. Separate logged calls/requests, binary-copy failures, fixture errors, pre-existing assertion failures, skips, xfails, unexpected passes (`XPASS`) and timeouts. Compare to the same selected IDs with the verified ready bundle. A failure alone is insufficient evidence. On hosted runners, use a passive recorder for every outcome, including subtests. Reconcile the records with the collected cases and the pytest summary. Retain unexpected passes and any difference between collection and execution order for explicit disposition before acceptance.
2. Attribute ambiguous worker requests by rerunning the suspect ID alone. Trace cache-only readers and transitive helpers. For a composite test mark only the collected case that actually traverses the dependency. A skipped ID needs inspection on the OS where it executes. Record evidence by selector, including the selectors with zero hits.
3. Apply the table and the verified additions. Before freezing, replace candidate rows in the implementation's evidence with the exhaustive file/ID disposition, OS, exact selector, outcome/reason, pack evidence and baseline/selected multiplicities. Attach this as a runner-stamped audit amendment to the slice PR. An unclassified file or an unaudited applicable OS blocks completion.
4. Recollect and run the two selections against the verified original pre-edit baseline on each OS, preserving exact selectors, collection order and multiplicities. Require disjoint node IDs and equality of **multisets** to that pre-edit baseline on each OS. Each full production selection must be nonempty. An individual file can return 5 only if its own nonempty baseline is entirely present in the complementary selection. Investigate changed skips, unexpected passes and unrelated failures separately.

## Documentation impact

The completed inventory feeds the contract documentation in slice c. Keep the operational audit with the implementation evidence.

## Dependencies & order

Land treesitter-chunker#654 first. Use slice a for the before/after observations. Slices a and b leave `main` on one pytest invocation throughout the observation window. Slice c waits for this audit, treesitter-chunker#644 slice b and the five-job disposition.

## Verification

Run the following from the repository root on each native OS with the locked Python 3.14 interpreter. The example shell is Bash (Git Bash on Windows, use `.venv/Scripts/python.exe` there). Use isolated home, cache and private disk `TMPDIR` roots, and keep the empty `build/` check and production pack-denial harness intact. Platform-wide auditing is a heavy run, even when executed file by file. Use native hosted CI or admitted native capacity for Linux, macOS and Windows, one serial run at a time, never overlapping the nightly run. Bound discovery runs separately from production timing budgets, record interruptions as unverified, and never use discovery timings in treesitter-chunker#654.

```bash
set -eu
audit=$(mktemp -d "${TMPDIR:?}/core-audit.XXXXXXXX")
export audit
trap 'rm -rf -- "$audit"' EXIT
cat > "$audit/inventory_plugin.py" <<'PY'
import json
import os
from pathlib import Path

def pytest_collection_finish(session):
    Path(os.environ["INVENTORY"]).write_text(
        json.dumps([item.nodeid for item in session.items]), encoding="utf-8"
    )
PY
cat > "$audit/audit.py" <<'PY'
from collections import Counter, defaultdict
from contextlib import redirect_stderr, redirect_stdout
import json
import os
from pathlib import Path
import subprocess
import sys
from scripts.run_platform_core import hermetic_env, tests_for_platform

work = Path(os.environ["audit"])
family = {"linux": "linux", "darwin": "macos", "win32": "windows"}[sys.platform]
targets = tests_for_platform(family)
groups = defaultdict(list)
for target in targets:
    groups[target.partition("::")[0]].append(target)
assert not any(p.suffix.lower() in {".so", ".dylib", ".dll"} for p in Path("build").rglob("*"))
mode = sys.argv[1]
assert mode in {"before", "discover", "after"}
env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(work), str(Path.cwd())]))
env.pop("PYTEST_ADDOPTS", None)
cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

def collect(label, selected, args):
    loc = work / (label + ".json")
    loc.unlink(missing_ok=True)
    call = [*cmd, "--collect-only", "-p", "inventory_plugin", *args, *selected]
    ret = subprocess.run(call, env=dict(env, INVENTORY=str(loc))).returncode
    ids = json.loads(loc.read_text(encoding="utf-8"))
    assert ret == (0 if ids else 5), (selected, ret)
    return ids

def denied(selected, args, log):
    with hermetic_env() as gate, log.open("w", encoding="utf-8") as out:
        child_env = dict(gate.env, PYTHONPATH=env["PYTHONPATH"])
        child_env.pop("PYTEST_ADDOPTS", None)
        result = subprocess.run([*cmd, "-rfEs", "-p", "scripts.pytest_pack_gate",
                                 *args, *selected], env=child_env, stdout=out,
                                stderr=subprocess.STDOUT)
        with redirect_stdout(out), redirect_stderr(out):
            return gate.finish(result.returncode)

for label, selected in [("vector", targets), *groups.items()]:
    prefix = Path(label).name
    ref = work / (prefix + "-baseline.json")
    if mode == "before":
        assert collect(prefix + "-baseline", selected, [])
        continue
    if mode == "discover":
        if label != "vector":
            status = denied(selected, [], work / (prefix + "-discovery.log"))
            print("DISCOVERY", label, status, flush=True)
        continue
    base = json.loads(ref.read_text(encoding="utf-8"))
    assert base and collect(prefix + "-all", selected, []) == base
    left = Counter(collect(prefix + "-offline", selected, ["-m", "not pack"]))
    right = Counter(collect(prefix + "-pack", selected, ["-m", "pack"]))
    assert not (left & right) and left + right == Counter(base), label
    if label == "vector":
        assert left and right
        continue
    if label == "tests/test_go_version_hints_contract.py":
        controls = ("::test_large_build_expressions_are_bounded",
                    "::test_build_expression_search_has_a_step_budget",
                    "::test_leading_byte_order_mark_is_skipped")
        for control in controls:
            expected = Counter(i for i in base if control in i)
            assert expected and not (expected - left), control
    if label == "tests/test_js_outer_call_sites.py":
        wheel = Counter(i for i in base if "javascript-js" in i)
        assert wheel and not (wheel - left)
    if label == "tests/test_call_resolution_tier2_js.py":
        pure = Counter(i for i in base if "::test_string_literals_" in i)
        assert pure and not (pure - left)
    log = work / (prefix + "-offline.log")
    status = denied(selected, ["-m", "not pack"], log)
    assert status == (0 if left else 5), (label, status)
    assert not any(line.startswith("PACK ") for line in
                   log.read_text(encoding="utf-8", errors="replace").splitlines()), label
    warm = subprocess.run([*cmd, "-rfEs", "-m", "pack", *selected], env=env)
    assert warm.returncode == (0 if right else 5), (label, warm.returncode)
PY
py=.venv/bin/python
if [ -x .venv/Scripts/python.exe ]; then py=.venv/Scripts/python.exe; fi
export PYTHONPATH="$PWD"
"$py" -B "$audit/audit.py" before
"$py" -B "$audit/audit.py" discover
```

On a persistent host, keep the same shell and scratch directory through marker application. On ephemeral hosts, save each OS's original unpatched inventories with a manifest of artifact hashes, run ID, attempt, commit and tree SHAs, exact selectors, toolchain versions and OS identity. Before `after`, verify the source run and attempt, every hash, the candidate's unpatched base and the runner environment against that manifest. Reject mixed evidence. Restore the original inventories and recollect the patched selections on the same native OS. If the base commit, tree or selectors change, collect a fresh unpatched baseline. Never replace it with a collection from the patched tree.

A failed, incomplete or missing baseline, a collection error, missing outcomes or unexplained discrepancies invalidate the audit. Fail the job and withhold inputs to the ready-bundle comparison. Discovery after a failed baseline may supply diagnostics only.

Before the warm proof run the existing verified prewarm and offline whole-pack prefetch recipe on the private native cache. Use `"$py" -B "$audit/audit.py" after` for the audit gate. Save its inventories, logs and original outcomes as the amendment before the trap runs. A partial discovery run is insufficient. Reconcile the full-vector **execution** in slice c too, since grouping by file changes session lifetime.

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_registry_fallback.py::TestRegistryFallback::test_multiple_languages_from_fallback` on a verified/extracted cache. Run format, lint and type gates from CONTRIBUTING and `git diff --check`.

| Mutation | Required failure |
|---|---|
| M3: remove the Java marker | Its denied run fails on the real Java parser lookup. |
| M4: remove the registry loop's marker | Its denied run reports the real lookup and fails. The strengthened assertion may now also fail. The swallowed-call oracle in slice a isolates the recorder effect. |
| Return `None` or raise specifically for the real TypeScript lookup | The marked registry suite command fails on the warm path. Reinstating the blanket catch makes this mutant survive. |
| Mark the whole Go module or all JS language rows | An independent assertion of first-phase membership for each Go control and the JS rows fails. Mutate the BOM expected status in a disposable checkout: `-m "not pack" -k leading_byte_order_mark` must select it and report its assertion failure. |
| Drop one occurrence of a repeated factory ID from one selection. If pytest collected each ID once, use an isolated copy with a duplicate added to both the baseline and its selection before the deletion. Keep the original inventory intact. | The plan's actual baseline `Counter` oracle fails even when distinct IDs are unchanged. |

## Acceptance criteria

- [ ] The amendment contains every implementation-base selector on its native OS, with verified original-baseline continuity (in one shell or via hashed transfer artifacts and manifest) and complete passive outcome recording (including subtests) on hosted discovery. The inventory script accepts both the vector and the file groups. The denied logs contain no real pack access after classification.
- [ ] The Go limits/BOM, string-decoding and all wheel-only JS controls are present in the first inventory. Pack-provided Python/JS binaries are classified by their provider. Both warm and denied assertions execute in their assigned phase.
- [ ] All mutations fail their named oracles. Review of the marker diff finds the original IDs, values, skips and order, plus the sole strengthened registry oracle. All other errors have independent dispositions.

## Owner decisions

None.

Use a reference in this slice's PR. Only slice c closes the issue:

Closes Consiliency/treesitter-chunker#643
