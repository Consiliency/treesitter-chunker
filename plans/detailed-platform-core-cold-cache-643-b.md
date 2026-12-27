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

## Documentation impact

The completed inventory feeds the contract documentation in slice c. Keep the operational audit with the implementation evidence.

## Dependencies & order

Land treesitter-chunker#654 first. Use slice a for the before/after observations. Slices a and b leave `main` on one pytest invocation throughout the follow-up timing window. Slice c waits for this audit and treesitter-chunker#644 slice b. Record the follow-up timing disposition on treesitter-chunker#654 before merging slice c, even if inconclusive.

## Verification

HR-2 requires the slice a harness and native Linux, macOS and Windows.
Use admitted native capacity or a separately reviewed and admitted hosted
route outside `ci.yml`. The lane owns native admission and the executive owns
hosted execution. Run one HR-2 audit at a time across all venues and OSes,
within the heavy-run limit for each place and outside the nightly window.
The treesitter-chunker#654 follow-up selects ordinary `ci.yml` Linux attempts
by metadata, including manual runs. Keep HR-2 outside that cohort. The
initial 2/5 comparable attempts leave the slice c timing dependency open.

### Native setup and commands

Use private disk scratch outside the checkout and set `TMPDIR` explicitly.
On Windows set `TMPDIR`, `TEMP` and `TMP` to native absolute paths. Isolate the
effective home, user config, pins and cache lookups, including `USERPROFILE`
and `APPDATA` on Windows, `~/Library/Application Support` on macOS, and XDG
config/cache roots and home fallbacks. Keep native compilers, SDKs and
checked-in source fixtures available. Run `native_preflight` below before
collection on each checkout. Reject inherited grammar overrides and prebuilt
grammar libraries in either build root.

Scrub inherited `PYTEST_*`, `CHUNKER_PYTEST_SKIP_REPORT*`, `COV_CORE_*`,
`COVERAGE_*`, `TREE_SITTER_LANGUAGE_PACK_*` and `_CHUNKER_PYTEST_PACK_LEDGER`
before constructing phase environments. Set `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1`
and `PYTHONIOENCODING=utf-8`. Use a controlled `PYTHONPATH` for the checkout
and reviewed plugins. Preserve the repository configuration and required
plugins, loading any required external plugins explicitly. Record the
effective arguments and environment controls.

Invoke from the checkout root with the locked Python 3.14 environment
(`.venv/bin/python` or `.venv/Scripts/python.exe`) and
`-B -m pytest -q -p no:cacheprovider -p <passive-recorder-module>`.
Append `--collect-only` for inventory children or `-rfEs` for execution.
Pass the exact selector arguments last. Use serial pytest with no xdist or
fail-fast. Use no marker filter for originals and comparisons, then
`-m "not pack"` and `-m pack` for the two post-edit selections.

For each collection or denied child, start with an empty denial cache in a
fresh slice a `scripts.run_platform_core.hermetic_env()`. Pass its environment
and `-p scripts.pytest_pack_gate`. Set finite per-child deadlines before the run,
including for acquisition, extraction and isolated reruns. Supervise the
native process tree (a process group on POSIX, a job object or equivalent on
Windows). On timeout or interruption terminate and reap the entire tree
within a bounded cleanup window. Call `gate.finish(raw_status)` only after
pytest and its descendants have exited. Save the raw and supervised statuses,
wrapped calls, request ledger, reported count and diagnostics before the
denial context closes. Ledger or recorder errors invalidate the invocation
even with status 0 or 1.

Point `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR` at the separate private ready
cache for comparisons and warm proofs. Before each ready pass verify it with
`chunker.prewarm.prewarm(deadline=300)` and extract the whole pack offline with
`prefetch(list(get_args(SupportedLanguage)))` from `tree_sitter_language_pack`
using `typing.get_args`. Require bounded successful extraction with external
access denied and verify the extracted library paths used by binary readers.
The version directory passed to verified prewarm's worker is `cache.parent`.
On Windows its `root.parent.parent` must be under the actual `LOCALAPPDATA`,
satisfy `base.resolve() == base` for that base, and pass native path checks.
On POSIX retain the existing ownership and trusted-ancestor checks. Bundle
verification or extraction failure blocks proof. Record the verified bundle
identity, archive hash and extraction evidence before both ready passes.

### Phase protocol

1. **Originals.** On each OS pin a clean unpatched implementation commit and
   tree. Derive the exact ordered `tests_for_platform` vector and file groups
   by full repository-relative path with `group_targets`. Keep overlapping
   selectors, methods, platform-only selectors and concurrent enrolments.
   Collect and save the full vector and each group's nonempty ordered list.
   Validate collection reports, list and counts against the invocation's
   actual selected items. Stop on missing, failed, partial or inconsistent
   originals and withhold them from comparison.
2. **Discovery and unpatched comparison.** Run every original file group
   unfiltered in denial, then with the verified extracted bundle. Match both
   executions to that group's original inventory. An accounted discovery
   status 1 permits investigation and comparison with intact records. Keep
   the cause visible. Require 0 for each unpatched ready group. Isolate
   suspect IDs in bounded reruns with the same recording rules. A child
   request has run scope. Attribute it with an isolated rerun and supporting
   evidence. Trace transitive and cache-only or binary-only readers, record
   fixture failures and original skips, and retain every selector's
   disposition, including zero hits. Require affirmative pack evidence for
   every marked ID on an OS where it applies. Treat failures and silence
   alone as inconclusive.
3. **Candidate binding and assignments.** Review the full diff from the
   exact original commit and tree to the exact candidate commit and tree.
   Record both tree SHAs and the SHA-256 of
   `git diff --binary --full-index --no-ext-diff --no-textconv --no-renames`
   with the original and candidate SHAs as endpoints. Verify the binding
   before using the candidate. Allow only audited markers, necessary
   supporting edits and the specified registry assertion repair. Prepare the
   expected assignment ledger before patched collection. Review each ID
   individually, using original counts per invocation and a source-derived
   list of exact control IDs. Require Go limits, step
   budget and every BOM case, JavaScript wheel rows, Tier 2
   `test_string_literals_decode_exactly` and
   `test_string_literals_that_do_not_decode_fail_closed` and
   `test_copied_collection_constants_match_the_collector` offline. Require
   TypeScript and TSX rows of `test_js_outer_call_sites.py` in pack. Include
   all language rows for metadata, graph/IR and Annex B. Keep other
   verified wheel-only routes offline and classify Python/JS binary
   consumers by their actual provider.
4. **Patched proof.** Recollect full, offline and pack inventories for the
   vector and every group. Run `check_partition` and `check_assignments`
   before executing both selections for each file. Require 0 for nonempty
   executions. File status 5 is valid only for a genuinely empty filtered
   side with the complete nonempty ordered complement already proved,
   including an empty execution record. Require zero denied PACK calls and
   requests after editing, including on an empty side. Reserve full-vector
   execution for slice c because grouping changes pytest session lifetime.

On either venue load the same passive recorder for every invocation,
including collection, both original executions, isolated reruns and both
patched executions. Record collection reports, actual selected order, a
1-based occurrence index per node ID within each invocation, execution
order, applicable setup/call/teardown, subtests, final outcomes and reasons,
including xfail and XPASS. Match the records to the ordered inventory and
pytest's own totals. Compare by occurrence against that OS's original ready
run. Review every changed outcome, warm skip, XPASS, unrelated failure and
execution-order discrepancy. Preserve platform skips, require proof on
applicable OSes and give assertion credit only for execution. An unexplained
discrepancy, abnormal exit, timeout, interruption or missing evidence blocks
proof. Retain interrupted attempts as unverified.

On persistent and ephemeral hosts save a manifest and evidence outside
disposable scratch before cleanup, including on failure. Use unique run,
OS, phase, full-path group and rerun keys. Bind the source run and attempt
(or native equivalent), OS, architecture and image, locked toolchain,
exact selectors, plan and applicable workflow revisions, driver, plugin
and gate hashes, bundle identity and artifact hashes. Retain original and
patched inventories, logs including warm output, outcomes, statuses and
diagnostics. Before reusing originals verify their source, candidate binding
and matching inputs. Pin the source manifest SHA-256 independently of the
transfer and run `check_transfer` with a fresh SHA-256 of the restored
manifest and each restored artifact. Reject mixed evidence. On drift,
recollect at the unpatched implementation commit. A patched restore starts
at candidate verification with the preserved originals.

### Executable predicates

Extract this Python 3.14 block and call the predicates on the saved inputs.
Any exception fails the relevant transition. Run `check_collection` for
every invocation using pytest's total before marker deselection and its
independently reported deselected count. For `check_totals` supply one
terminal row per executed occurrence in selected order, keyed by node ID and
per-ID ordinal. Tally execution results from phase and subtest reports,
including multiple contributions when pytest counts them separately.
Compare to pytest's independently captured execution-result totals with
zero entries omitted. Preserve observed execution order separately.

Run `check_status` after reconciliation. Only pass `complete=True` when the
reports, inventory, totals and process-tree evidence agree. Use `empty_file=True`
only on a filtered file side that passed `check_partition` with its
complement. `cause` is a recorded, accounted discovery diagnosis. For denied
children, `ledger_ok` and the call and request counts come from verified
ledger and gate evidence.

```python
from collections import Counter
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def native_preflight(repo, inherited):
    def unreadable(error):
        raise error

    require("CHUNKER_GRAMMAR_BUILD_DIR" not in inherited, "inherited grammar override")
    for relative in ("build", "chunker/data/grammars/build"):
        root = Path(repo) / relative
        try:
            root.lstat()
        except FileNotFoundError:
            continue
        for directory, dirs, files in root.walk(on_error=unreadable):
            for path in (directory, *(directory / name for name in dirs + files)):
                require(not (path.is_symlink() or path.is_junction()), f"linked path: {path}")
            for name in files:
                lower = name.lower()
                compiled = lower.endswith((".so", ".dylib", ".dll", ".pyd")) or ".so." in lower
                require(not compiled, f"prebuilt grammar: {directory / name}")


def group_targets(targets):
    groups = {}
    for target in targets:
        path = target.partition("::")[0]
        groups.setdefault(path, []).append(target)
    return groups


def inventory(ids):
    require(isinstance(ids, list) and all(isinstance(i, str) and i for i in ids),
            "missing or invalid inventory")
    return ids


def check_transfer(source_manifest_digest, restored_manifest_digest, recorded, observed):
    require(source_manifest_digest and restored_manifest_digest == source_manifest_digest,
            "source manifest digest mismatch")
    require(recorded and observed == recorded, "missing or changed transfer artifacts")


def check_collection(selected, pytest_collected, pytest_deselected, *, filtered):
    require(type(pytest_collected) is int and type(pytest_deselected) is int,
            "invalid pytest collection counts")
    require(pytest_deselected >= 0 and (filtered or pytest_deselected == 0),
            "unexpected deselections")
    require(len(inventory(selected)) + pytest_deselected == pytest_collected,
            "pytest collection totals disagree")


def check_partition(original, full, offline, pack, *, vector):
    base = inventory(original)
    require(base, "empty original inventory")
    require(inventory(full) == base, "patched full inventory changed")
    left, right = Counter(inventory(offline)), Counter(inventory(pack))
    require(not left.keys() & right.keys(), "overlapping IDs")
    require(left + right == Counter(base), "occurrence counts changed")
    require(offline == [i for i in base if i in left], "offline order changed")
    require(pack == [i for i in base if i in right], "pack order changed")
    require(not vector or (offline and pack), "empty vector selection")


def check_assignments(selections, groups, expected, controls):
    # None denotes the vector. File keys are the original full paths.
    # expected: node ID -> (phase, original vector count, original file count).
    # controls: independently enumerated exact node ID -> required phase.
    require(selections.keys() == {None, *groups}, "incomplete invocation set")
    counts = {key: {"offline": Counter(), "pack": Counter()} for key in selections}
    require(controls, "missing independent controls")
    for node, phase in controls.items():
        require(node in expected, f"control missing from assignment ledger: {node}")
        assigned, vector_count, file_count = expected[node]
        require(assigned == phase and vector_count > 0 and file_count > 0,
                f"control assignment or original presence: {node}")
    for node, (phase, vector_count, file_count) in expected.items():
        path = node.partition("::")[0]
        require(path in groups and phase in ("offline", "pack"), f"invalid assignment: {node}")
        require(all(type(n) is int and n >= 0 for n in (vector_count, file_count))
                and (vector_count or file_count), f"invalid original counts: {node}")
        if vector_count:
            counts[None][phase][node] = vector_count
        if file_count:
            counts[path][phase][node] = file_count
    for key, (offline, pack) in selections.items():
        require(Counter(offline) == counts[key]["offline"], f"offline assignments: {key}")
        require(Counter(pack) == counts[key]["pack"], f"pack assignments: {key}")


def check_totals(selected, rows, pytest_totals):
    seen, observed = Counter(), Counter()
    require(len(rows) == len(selected), "missing or extra terminal outcomes")
    for node, (key, ordinal, outcome, tally) in zip(selected, rows, strict=True):
        seen[node] += 1
        require((key, ordinal) == (node, seen[node]), "occurrence identity or order")
        require(outcome in {"passed", "failed", "error", "skipped", "xfailed", "xpassed"},
                "missing or invalid terminal outcome")
        require(tally and all(type(n) is int and n > 0 for n in tally.values()),
                "missing or invalid result tally")
        observed.update(tally)
    require(dict(observed) == pytest_totals, "pytest totals disagree")


def check_status(selected, raw, supervised, *, complete, denied=False,
                 ledger_ok=None, calls=None, requests=None, discovery=False,
                 cause=None, empty_file=False):
    require(complete is True, "incomplete or interrupted invocation")
    require(type(raw) is int and type(supervised) is int, "missing exit status")
    if denied:
        require(ledger_ok is True, "invalid request ledger")
        require(all(type(n) is int and n >= 0 for n in (calls, requests)),
                "missing or invalid pack observations")
        require(discovery or (calls == requests == 0), "unexpected denied pack access")
    if not inventory(selected):
        require(empty_file and not discovery and raw == supervised == 5,
                "invalid empty selection status")
    elif discovery:
        require(denied and (raw, supervised) in {(0, 0), (0, 1), (1, 1)},
                "invalid discovery status")
        require(supervised == 1 or not (calls or requests), "unreflected pack evidence")
        require(supervised == 0 or cause, "unaccounted discovery failure")
    else:
        require(raw == supervised == 0, "nonempty proof failed")
```

Take `controls` from the reviewed test declarations and parameter products,
independent of either filtered inventory. Require each control in the
original vector and its original file inventory. Record the two actual
multiplicities separately in `expected` and check both against the assigned
side. Use the original per-invocation counts for every other reviewed ID
as well. A historic count is calibration evidence only.

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_registry_fallback.py::TestRegistryFallback::test_multiple_languages_from_fallback` on a verified/extracted cache. Run format, lint and type gates from CONTRIBUTING and `git diff --check`.

| Mutation | Required failure |
|---|---|
| M3: remove the Java marker | Its denied run fails on the real Java parser lookup. |
| M4: remove the registry loop's marker | Its denied run reports the real lookup and fails. The strengthened assertion may now also fail. The swallowed-call oracle in slice a isolates the recorder effect. |
| Return `None` or raise specifically for the real TypeScript lookup | The marked registry suite command fails on the warm path. Reinstating the blanket catch makes this mutant survive. |
| Mark the whole Go module or all JS language rows | An independent assertion of first-phase membership for each Go control and the JS rows fails. Mutate the BOM expected status in a disposable checkout: `-m "not pack" -k leading_byte_order_mark` must select it and report its assertion failure. |
| Drop one occurrence of a repeated factory ID from one selection. If pytest collected each ID once, use an isolated copy with a duplicate added to both the baseline and its selection before the deletion. Run `check_partition` directly on the copies before and after deletion. The intact control must pass. | The baseline `Counter` oracle fails even when distinct IDs are unchanged. |

## Acceptance criteria

- [ ] The runner-stamped amendment covers every original selector on each native OS. The manifests, inventories, reviewed full diff and phase evidence prove original-to-candidate continuity. The ordered partition, totals, statuses and assignment checks pass for the vector and groups as applicable.
- [ ] All original and patched executions, including isolated reruns, have reconciled per-occurrence outcomes and subtests. The evidence accounts for changed results, skips, XPASS, unrelated failures and order discrepancies. Each marked ID has applicable pack evidence. Both phases exercise their assigned assertions and post-edit denied runs show zero pack calls and requests.
- [ ] All named mutations fail their oracles. The marker diff preserves IDs, values, skips and order, with the specified registry assertion repair.
- [ ] Before a real audit, separately review and admit the driver, recorder, transfer, cleanup and any hosted route. Demonstrate failure propagation, repeated ID, fixture, subtest, skip and XPASS reconciliation and native isolation. Slice b acceptance requires the runner-stamped inventories, outcomes and mutation evidence from all three OSes.
- [ ] For this plan amendment, record fresh locked offline checks of the exact revised predicates and unchanged controls, scope, routing and whitespace. Require fresh reviews and CI at the exact revision before promotion.

## Owner decisions

None.

Use a reference in this slice's PR. Only slice c closes the issue:

Closes Consiliency/treesitter-chunker#643
