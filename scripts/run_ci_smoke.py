#!/usr/bin/env python3
"""Run the standing GitHub CI smoke pytest batch."""

from __future__ import annotations

import subprocess
import sys


CI_SMOKE_TESTS = [
    "tests/test_governed_group.py",
    "tests/test_governed_scope.py",
    "tests/test_governed_scope_committed.py",
    "tests/test_governed_scope_commitment.py",
    "tests/test_auto.py",
    "tests/test_chunking.py",
    "tests/test_cli.py",
    "tests/test_non_regular_inputs.py",
    "tests/test_cr_only_python_lines.py",
    "tests/test_cr_only_source_lines.py",
    "tests/test_boundary_physical_row_cache.py",
    "tests/test_node_explorer_contract.py",
    "tests/test_debug_repl_contract.py",
    "tests/test_public_grammar_validator.py",
    "tests/test_grammar_self_test_workflow.py",
    "tests/test_core_grammar_cache_cleanup.py",
    "tests/test_validation_cache_transactions.py",
    "tests/test_cache_entry_transactions.py",
    "tests/test_installation_rollback.py",
    "tests/test_reproducible_grammar_build.py",
    "tests/test_grammar_build_scripts.py",
    "tests/test_call_reference_guard.py",
    "tests/test_python_outer_call_sites.py",
    "tests/test_js_outer_call_sites.py",
    "tests/test_grammar_installer_language_safety.py",
    "tests/test_public_grammar_registry.py",
    "tests/test_public_grammar_cli.py",
    "tests/test_public_grammar_config.py",
    "tests/test_grammar_info_exit_contract.py",
    "tests/test_trusted_artifacts_contract.py",
    "tests/test_legacy_admission_contract.py",
    "tests/test_registry_admission_contract.py",
    "tests/test_grammar_dependencies.py",
    "tests/test_validator_admission_contract.py",
    "tests/test_analyzer_admission_contract.py",
    "tests/test_grammar_candidate_compatibility.py",
    "tests/test_grammar_candidate_attribution.py",
    "tests/test_grammar_compatibility_contract.py",
    "tests/test_grammar_global_constraints.py",
    "tests/test_grammar_sample_evidence.py",
    "tests/test_compatibility_database_reload.py",
    "tests/test_language_compatibility_records_contract.py",
    "tests/test_compatibility_schema_json_contract.py",
    "tests/test_compatibility_schema_version_boundaries.py",
    "tests/test_compiled_grammar_analysis_contract.py",
    "tests/test_native_probe_fixture_cleanup.py",
    "tests/test_native_policy_contract.py",
    "tests/test_native_grammar_library_contract.py",
    "tests/test_git_aware_linked_worktree.py",
    "tests/test_git_aware_contract.py",
    "tests/test_user_grammar_checkout_lock.py",
    "tests/test_python_version_hints_contract.py",
    "tests/test_javascript_version_hints_contract.py",
    "tests/test_rust_version_hints_contract.py",
    "tests/test_go_version_hints_contract.py",
    "tests/test_java_version_hints_contract.py",
    "tests/test_cpp_version_hints_contract.py",
    "tests/test_graphml_yed_export_contract.py",
    "tests/test_graphml_caller_label_import.py",
    "tests/test_package_graphml_whitespace.py",
    "tests/test_sqlite_export_contract.py",
    "tests/test_platform_support_contract.py",
    "tests/test_env_config.py",
    "tests/test_config.py",
    "tests/test_factory.py",
    "tests/test_registry_fallback.py",
    "tests/test_fallback_chunking.py",
    "tests/test_boundary_ir_golden_snapshots.py",
    "tests/test_boundary_ir_incremental_benchmark.py",
    "tests/test_canon_vectors.py",
    # Blocking determinism + parity + schema gates (P0/P1/P2). These guard the
    # Boundary-IR contract spec consumers hash against; they must be honestly
    # green in CI, not just present in the tree.
    "tests/test_boundary_determinism.py",
    "tests/test_boundary_parity_view.py",
    "tests/test_boundary_ir_schema.py",
    # Determinism gate: per-language golden non-empty guard + fail-closed
    # grammar/runtime pin assertion (the silent-{} and ABI-drift failure modes).
    "tests/test_boundary_ir_determinism.py",
    "tests/test_pack_pin_drift.py",
    # Smoke-tier coverage gate: comprehensive LOAD smoke across the ENTIRE pack
    # (every grammar must load under the pin -- forward ABI-drift tripwire) plus
    # per-language coverage diffed against the committed docs/language-coverage
    # .json oracle. Complements the deep 12-language golden gate above.
    #
    # The 0.13.0 pack's COBOL grammar previously infinite-looped inside native
    # code, beyond pytest-timeout's signal interrupt. The 1.20 gate therefore
    # includes an OS-subprocess probe that is killed and reaped at its deadline.
    # See .github/workflows/ci.yml for the exact pack install and prefetch.
    "tests/test_language_smoke.py",
    "tests/test_supported_wheel_verification.py",
    "tests/test_symbol_analysis_deadline.py",
    "tests/test_lint_path_policy.py",
    "tests/test_workflow_permissions_policy.py",
    "tests/test_type_gate_policy.py",
    "tests/test_python314_lock_wheels.py",
    "tests/test_lock_advisory_floors.py",
    "tests/test_api_rest_contract.py",
    "tests/test_vscode_extension_manifest.py",
    "tests/test_claude_hook_summaries.py",
    "tests/test_ai_dev_kit_policy.py",
    # Workflow and release policy assertions; previously full-tier only.
    "tests/test_release_hygiene_policy.py",
    "tests/test_scratch_root_policy.py",
    "tests/test_fork_terminal_scratch.py",
    # Call-resolution fixtures, provenance and off-mode baseline
    # (treesitter-chunker#682, PR 0).
    "tests/test_call_resolution_fixture_collection.py",
    "tests/test_call_resolution_fixture_provenance.py",
    "tests/test_call_resolution_today.py",
    # Call-resolution surface, engine, identity harness and failure modes
    # (treesitter-chunker#682, PR 1).
    "tests/test_call_resolution_surface.py",
    "tests/test_call_resolution_engine.py",
    "tests/test_call_resolution_identity.py",
    "tests/test_call_resolution_allowlist.py",
    "tests/test_call_resolution_cache.py",
    "tests/test_call_resolution_failure_modes.py",
    # Tier 1 JS/TS scope analysis (treesitter-chunker#682, PR 2).
    "tests/test_call_resolution_tier1_js.py",
    # Tier 1 Python scope analysis (treesitter-chunker#682, PR 4).
    "tests/test_call_resolution_tier1_py.py",
    # Tier 2 TS/JS import resolution (treesitter-chunker#682, PR 5).
    "tests/test_call_resolution_tier2_js.py",
    "tests/test_call_resolution_tier2_py.py",
    # Catch stale Tier 2 edits without running mutation campaigns (treesitter-chunker#935).
    "tests/test_call_resolution_tier2_mutation_reporting.py::test_every_mutation_applies_to_this_checkout",
    "tests/test_call_resolution_tier2_mutation_reporting.py::test_edit_check_names_each_bad_edit",
    # Resolution families missed by the PR gate and the qualified-change ledger
    # (treesitter-chunker#896, treesitter-chunker#886).
    "tests/test_boundary_ir_resolution_modes.py",
    "tests/test_symbol_graph_incremental_facts.py",
    "tests/test_symbol_graph_resolution.py",
    "tests/test_qualified_transition.py",
    "tests/test_language_pack_mirror.py",
]


def main() -> int:
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-n",
        "2",
        "--timeout=60",
        "-q",
        *CI_SMOKE_TESTS,
    ]
    print("Running CI smoke batch:")
    for test in CI_SMOKE_TESTS:
        print(f"- {test}")
    return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
