#!/usr/bin/env python3
"""Run the standing cross-platform core pytest batch."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread


COMMON_TESTS = [
    "tests/test_performance_advanced.py::TestScalabilityLimits::test_very_large_file_handling",
    "tests/test_cli_integration_advanced.py::TestSignalHandling::test_sigint_handling",
    "tests/test_mypy_gate.py",
    "tests/test_benchmark_examples.py",
    "tests/test_parallel.py::TestWorkerPoolSizing::test_io_bound_sizing",
    "tests/test_parallel.py::TestBrokenProcessPoolSubmission",
    "tests/test_parallel_cache_identity.py",
    "tests/test_plugin_parent_context.py",
    "tests/test_plugin_system.py::test_replacing_warm_plugin_invokes_new_hook",
    "tests/test_plugin_system.py::test_failed_replacement_preserves_warm_plugin",
    "tests/test_plugin_system.py::test_warm_plugin_lookup_survives_replacement_interleaving",
    "tests/test_streaming.py::test_full_benchmark_runner_observes_real_cache_and_chunk_counts",
    "tests/test_grammar_integrity.py",
    "tests/test_native_probe_fixture_cleanup.py",
    "tests/test_native_policy_contract.py",
    "tests/test_grammar_management.py::TestSmartGrammarManager::test_diagnose_grammar_healthy",
    "tests/test_grammar_management.py::test_real_grammar_mtimes_do_not_invent_compilation_dates",
    "tests/test_streaming.py::TestBufferOptimization::test_repeated_streaming_preserves_eager_fixture_chunks",
    "tests/test_streaming.py::TestBufferOptimization::test_file_hash_matches_sha256_for_chunk_sizes",
    "tests/test_cr_only_python_lines.py",
    "tests/test_cr_only_source_lines.py",
    "tests/test_boundary_physical_row_cache.py",
    "tests/test_file_reader_offsets.py",
    "tests/test_config.py",
    "tests/test_env_config.py",
    "tests/test_config_advanced_scenarios.py",
    "tests/test_cli.py",
    "tests/test_node_explorer_contract.py",
    "tests/test_debug_repl_contract.py",
    "tests/test_public_grammar_validator.py",
    "tests/test_grammar_self_test_workflow.py",
    "tests/test_core_grammar_cache_cleanup.py",
    "tests/test_validation_cache_transactions.py",
    "tests/test_cache_entry_transactions.py",
    "tests/test_installation_rollback.py",
    "tests/test_reproducible_grammar_build.py",
    "tests/test_remaining_builder_contract.py",
    "tests/test_grammar_installer_language_safety.py",
    "tests/test_public_grammar_registry.py",
    "tests/test_public_grammar_cli.py",
    "tests/test_public_grammar_config.py",
    "tests/test_grammar_info_exit_contract.py",
    "tests/test_trusted_artifacts_contract.py",
    "tests/test_legacy_admission_contract.py",
    "tests/test_registry_admission_contract.py",
    "tests/test_validator_admission_contract.py",
    "tests/test_analyzer_admission_contract.py",
    "tests/test_grammar_candidate_compatibility.py",
    "tests/test_grammar_candidate_attribution.py",
    "tests/test_grammar_compatibility_contract.py",
    "tests/test_grammar_global_constraints.py",
    "tests/test_grammar_sample_evidence.py",
    "tests/test_grammar_compatibility_cleanup_contract.py",
    "tests/test_compatibility_database_reload.py",
    "tests/test_language_compatibility_records_contract.py",
    "tests/test_compatibility_schema_json_contract.py",
    "tests/test_compatibility_schema_version_boundaries.py",
    "tests/test_compiled_grammar_analysis_contract.py",
    "tests/test_native_grammar_library_contract.py",
    "tests/test_user_grammar_publication.py",
    "tests/test_git_aware_linked_worktree.py",
    "tests/test_git_aware_contract.py",
    "tests/test_repo_ignore_scope.py",
    "tests/test_python_version_hints_contract.py",
    "tests/test_python_reference_oracle_contract.py",
    "tests/test_javascript_version_hints_contract.py",
    "tests/test_rust_version_hints_contract.py",
    "tests/test_go_version_hints_contract.py",
    "tests/test_java_version_hints_contract.py",
    "tests/test_cpp_version_hints_contract.py",
    "tests/test_javascript_reference_oracle_contract.py",
    "tests/test_graphml_exporter.py",
    "tests/test_graphml_yed_export_contract.py",
    "tests/test_graphml_caller_label_import.py",
    "tests/test_package_graphml_whitespace.py",
    "tests/test_sqlite_export_contract.py",
    "tests/test_phase12_integration.py::TestSQLiteExporter::test_live_publication",
    "tests/test_platform_support_contract.py",
    "tests/test_exceptions.py",
    "tests/test_fallback_chunking.py",
    "tests/test_registry_fallback.py",
    "tests/test_language_pack.py",
    "tests/test_typescript_grammar_package.py",
    "tests/test_parser.py",
    "tests/test_core_span_consistency.py",
    "tests/test_call_reference_guard.py",
    "tests/test_python_outer_call_sites.py",
    "tests/test_js_outer_call_sites.py",
    # Call-resolution identity harness: off/on identity on every OS
    # (treesitter-chunker#682, plan section 13.2).
    "tests/test_call_resolution_identity.py",
    # Tier 2 TS/JS: path-based module resolution on every OS (plan 13.2).
    "tests/test_call_resolution_tier2_js.py",
    "tests/test_call_resolution_tier2_py.py",
    "tests/test_reference_fixture_oracle.py",
    "tests/test_boundary_ir_incremental_runtime.py",
    "tests/test_boundary_cache_key.py",
    "tests/test_factory.py::TestParserFactory::test_492_incompatible_custom_never_uses_pack",
    "tests/test_factory.py::TestParserFactory::test_492_required_grammar_failure_never_uses_pack_or_build",
    "tests/test_supported_wheel_verification.py",
    "tests/test_platform_core_pack_partition.py",
    "tests/test_language_pack_mirror.py",
    "tests/test_postgres_export_safety.py",
    "tests/test_sql_setting.py",
    # PostgreSQL. The first two also need the compiled package of the extra "postgres",
    # which has a wheel of its own for each system.
    "tests/test_postgres_bodies.py",
    "tests/test_postgres_boundary.py",
    "tests/test_postgres_chunks.py",
    "tests/test_postgres_spec_exporter.py",
    "tests/test_postgres_structure.py",
]

WINDOWS_EXTRA_TESTS = [
    "tests/test_export_integration_advanced.py",
]

MACOS_EXTRA_TESTS = [
    "tests/test_export_integration_advanced.py",
]

LINUX_EXTRA_TESTS = [
    "tests/test_factory.py",
    # Slow, and only about text: it gives the same result on every system.
    "tests/test_postgres_prepare.py",
]


PACK_LEDGER = "_CHUNKER_PYTEST_PACK_LEDGER"


@dataclass
class PackDenial:
    env: dict[str, str]
    ledger: Path
    recorder_error: OSError | None = None

    def finish(self, pytest_status: int) -> int:
        """Check after the caller has waited for pytest and its children."""
        try:
            if self.recorder_error is not None:
                raise self.recorder_error
            requests = self.ledger.read_text(encoding="utf-8").splitlines()
            reported = int(self.ledger.with_suffix(".reported").read_text("ascii"))
            if not 0 <= reported <= len(requests):
                raise ValueError("invalid reported request count")
        except (OSError, ValueError) as error:
            print(f"PACK <run> :: request ledger error: {error}", flush=True)
            return pytest_status or 1

        for request in requests[reported:]:
            print(f"PACK <run> :: {request}", flush=True)
        return pytest_status or int(bool(requests))


@contextmanager
def hermetic_env() -> Iterator[PackDenial]:
    """Keep a private pack cache and a supervising manifest recorder alive."""
    with TemporaryDirectory(prefix="pack-denial-") as scratch:
        cache = Path(scratch) / "cache"
        cache.mkdir()
        ledger = Path(scratch) / "requests"
        ledger.touch(exist_ok=False)
        ledger.with_suffix(".reported").write_text("0", encoding="ascii")
        run = PackDenial(os.environ.copy(), ledger)

        class DenyManifest(BaseHTTPRequestHandler):
            # Bound shutdown even when a client connects and sends no headers.
            timeout = 5

            def parse_request(self) -> bool:
                if super().parse_request():
                    try:
                        with ledger.open("a", encoding="utf-8") as out:
                            out.write(f"{self.command} {self.path}\n")
                    except OSError as error:
                        run.recorder_error = error
                    self.send_error(404)
                # Every method has received its denial. Skip method dispatch.
                return False

            def log_message(self, format: str, *args: object) -> None:
                pass

        with HTTPServer(("127.0.0.1", 0), DenyManifest) as server:
            proxy_bypass = dict.fromkeys(
                entry.strip()
                for key in ("NO_PROXY", "no_proxy")
                for entry in run.env.get(key, "").split(",")
                if entry.strip()
            )
            proxy_bypass["127.0.0.1"] = None
            run.env.update(
                TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL=(
                    f"http://127.0.0.1:{server.server_port}/parsers.json"
                ),
                TREE_SITTER_LANGUAGE_PACK_CACHE_DIR=str(cache),
                NO_PROXY=",".join(proxy_bypass),
                no_proxy=",".join(proxy_bypass),
            )
            run.env[PACK_LEDGER] = str(ledger)
            thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05})
            thread.start()
            try:
                yield run
            finally:
                server.shutdown()
                thread.join()


def tests_for_platform(platform: str) -> list[str]:
    tests = list(COMMON_TESTS)
    if platform == "windows":
        tests.extend(WINDOWS_EXTRA_TESTS)
    elif platform == "macos":
        tests.extend(MACOS_EXTRA_TESTS)
    elif platform == "linux":
        tests.extend(LINUX_EXTRA_TESTS)
    else:
        raise ValueError(f"Unsupported platform: {platform}")
    return tests


def linux_cpu_summary(cpuinfo: Path = Path("/proc/cpuinfo")) -> str:
    model = "unknown"
    try:
        with cpuinfo.open(encoding="utf-8", errors="replace") as fields:
            for line in fields:
                key, sep, value = line.partition(":")
                if sep and key.strip() == "model name":
                    model = value.strip() or "unknown"
                    break
    except OSError:
        pass

    try:
        count = os.process_cpu_count()
    except OSError:
        count = None
    usable = count if count is not None else "unknown"
    return f"platform-core CPU model={model} usable_logical={usable}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--platform",
        required=True,
        choices=["linux", "windows", "macos"],
        help="Platform suite to run",
    )
    args = parser.parse_args()

    tests = tests_for_platform(args.platform)
    cmd = [
        sys.executable,
        "-m",
        "pytest",
        "-xq",
        "-rfEs",
        "-p",
        "scripts.pytest_skip_report",
        *tests,
    ]
    if args.platform == "linux":
        cmd += [
            "--cov=chunker",
            "--cov-report=xml",
            "--durations=0",
            "--durations-min=1.0",
        ]
        print(linux_cpu_summary(), flush=True)
    print(f"Running platform core batch for {args.platform}:")
    for test in tests:
        print(f"- {test}")
    return subprocess.run(cmd, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
