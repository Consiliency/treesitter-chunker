# Detailed plan: Carry verified load identity through helper skips (treesitter-chunker#613, part B)

## Task

**Outcome served:** A Windows campaign can match a helper-process pytest skip to a Code Integrity 3077 event using the reported library path and loading PID, including skips forwarded by an installer event or a nested pytest run.

Files owned: `tests/native_policy.py`, `tests/test_native_policy_contract.py`, `tests/test_user_grammar_publication.py`, `tests/test_installation_rollback.py`, `tests/test_compiled_grammar_analysis_contract.py`, `tests/test_native_probe_fixture_cleanup.py`

Depends on: treesitter-chunker#611, then `plans/detailed-policy-record-identity-613.md` (part A). Use A's reader, embedded reporter and verified probe evidence.
Conflicts with: Serialize with treesitter-chunker#609 in the cleanup driver, marker waits and their tests. treesitter-chunker#623 host remediation is independent of portable injected-denial coverage.

Migrate the remaining producers and their own readers together. Retire v1 in this landing. Both old schemas, even with path and PID added, must fail the live classifier.

## Research summary

On `6d169ec5` the registry, publication, rollback, cleanup-controller and mapped-file scripts emit v1. The Windows installer's `PROBE_EVENTS` emits the probe reason over `tests/txn_barrier.py`'s JSON-lines stream. `_skip_on_policy_probe` at three checkpoints skips on that reason alone. `require_injection_marker` can receive an identity-bearing prerequisite skip and reissue only the generic guidance. The registry's nested command omits the skip-report plugin.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -B - <<'PY'
from types import SimpleNamespace
import pytest
from chunker.grammar._native_policy import APPLICATION_CONTROL_MESSAGE as guidance
from tests.test_installation_rollback import _skip_on_policy_probe
from tests.test_native_policy_contract import require_injection_marker

reason = guidance + ' path="/fixture/snapshot.dll" worker_pid=123'
done = SimpleNamespace(returncode=0, stdout="1 skipped: " + reason, stderr="")
checks = [
    ("installer", _skip_on_policy_probe, [SimpleNamespace(seen=[{"event": "probe", "reason": "policy_blocked"}])]),
    ("nested", require_injection_marker, [SimpleNamespace(exists=lambda: False), "load", done]),
]
for name, reader, args in checks:
    try:
        reader(*args)
    except pytest.skip.Exception as exc:
        print(name, "guidance_only", str(exc) == guidance)
PY
```

```text
installer guidance_only True
nested guidance_only True
```

`scripts/pytest_skip_report.py` records the original skip reason and node ID and writes the report when its plugin is loaded and `CHUNKER_PYTEST_SKIP_REPORT` is set. Both the nested and campaign reports use this existing format.

## Changes

### `tests/native_policy.py` (modify)

- Finish `skip_policy_subprocess(completed, *, schemas=(), expected_path=None, expected_pid=None)`. Delete the legacy v1 branch. An empty selection cannot skip. For opted-in stdout callers require exact integer exit 77 and use A's `policy_record_reason` on the entire stdout.
- In `policy_aware_native_driver` embed `DRIVER_REPORTER` after setting the import path and remove the script-wide exception-to-skip conversion. Route only the actual load or probe at each site through `policy_load` or `policy_probe`. For an exit-77 probe driver, print the verified result record and exit 77. Return the normal result to its existing assertions. Give the installer its event form below.

### `tests/test_user_grammar_publication.py` (modify)

- `CHILD` uses the reporter for the real publication probe and its direct load. `_scenario` accepts either verified record kind. `LOAD` and `_fresh_load` accept only the direct record for the library passed to the fresh load. Preserve the real semantic-version, root and update assertions. For a staged denial report the probe's private snapshot.

### `tests/test_installation_rollback.py` (modify)

- `ADMITTED_PARSE` supplies a reporting probe via `admitted_private_copy(..., probe=...)` and wraps the direct load of the returned `copy`. `_admitted_parse` opts into both schemas. Preserve ordinary admission failure, semantic-version and real-root checks. A policy result without evidence from this invocation must fail.
- Compose `DRIVER_REPORTER` into `PROBE_EVENTS` after the transaction prelude. At both probe bindings use A's `policy_probe`. For a verified refusal send `emit("probe", reason="policy_blocked", policy_record=json.dumps(record))` and return the real result. The serialized inner object retains duplicate-key detection across the outer stream's ordinary `json.loads`. Ordinary probe reasons keep the existing event shape. Keep the participant running through its ready/done/exit protocol.
- At all three `_skip_on_policy_probe` checkpoints, validate the blocked event's exact envelope and decode its inner record with `policy_record_reason(..., schemas=("native_test.policy_result.v2",))`. Use the full reason. A reason-only, malformed or wrong-kind blocked event is a test failure even if a later event is valid. Non-probe events and normal probe reasons follow the usual assertions. Preserve existing process-exit assertions, ready/done barriers and `finally`/`participants()` reaping.

### `tests/test_compiled_grammar_analysis_contract.py` (modify)

- In `_CLEANUP_DRIVER` compose the reporter around the current probe, including the reader that sets `observed["state"]` and the removal callback that publishes and waits at the barrier. Report a denial only after that exact removal returns. Keep success, ordinary failure, return acknowledgement and late marker publication working.
- Make policy classification in `_wait_for_file` opt-in with a keyword-only `schemas=()`. Pass only the result schema on the three waits across the two cleanup-controller launches. Drain output on early exit, preserve timeout/reaping and recheck the published marker at controller exit. An unrelated launcher gets no opt-in.

### `tests/test_native_probe_fixture_cleanup.py` (modify)

- In `test_registered_fault_fixture_reaps_its_mapped_file_owner` embed the reporter after the mapping worker sets its import paths. Wrap the real `load_compiled_grammar(snapshot, ...)`. In `StartWriter.close` validate the exception schema, this command's snapshot path and the PID in `owned["worker"]` from successful registration. Missing registration is a failure. Preserve the forwarding launcher, worker lifetime checks and teardown.
- In `test_native_marker_consumer_waits_for_publication_completion` forward the `schemas` keyword in both calls through the wait wrapper. Preserve its exclusive-handle and release checks.

### `tests/test_native_policy_contract.py` (modify)

- Forward-port `test_isolated_positive_control_requires_typed_policy_record[float_code]` from treesitter-chunker#611. Use the v2 exception schema, a valid absolute path, a positive integer PID, exact exit 77 and explicit schema opt-in. Change only `4551` to `4551.0`. Keep the original negative oracle, the valid integer positive and the separate v1 rejection controls. Port `test_trusted_driver_policy_result_is_narrow` and `test_marker_wait_classifies_only_trusted_policy_result`. Check that a generic wait without opt-in fails on an otherwise valid record.
- Extend A's `test_driver_policy_identity_matches_load_site` with parameter IDs `publication_probe`, `publication_load`, `fresh_load`, `rollback_probe`, `rollback_copy`, `cleanup_probe` and `installer_probe`. Exercise the actual embedded entry points. Inject an OS denial at the real CDLL boundary, independently write its path argument and `os.getpid()` to a test-owned marker, and compare the **full parent skip reason**. Use an admitted revision where needed. Place a space and Unicode in a direct path or a child temp root. A probe snapshot differs from the input and has been removed by the time the parent reads the reason. Its worker PID differs from the helper's. Keep the generic-error and genuine success controls.
- For `installer_probe` run a portable `Child(PROBE_EVENTS + <one real probe of fixture bytes>, ...)`, including ready, release, done, clean exit and close. Compare the parent skip to the loader marker. Add `test_installer_probe_event_requires_verified_identity` covering reason alone, malformed record, duplicate inner key, wrong schema and malformed-before-valid ordering. Assert ordinary failure for each.
- Add `test_mapped_worker_policy_identity_matches_registered_worker` on Windows. Inject at the mapped load below A's reporter. Match the loader-side marker to the snapshot, registered worker and parent skip and independently observe a different launcher PID.
- Give every nested pytest invocation in this module its **own fresh** `CHUNKER_PYTEST_SKIP_REPORT` under its test directory and load `-p scripts.pytest_skip_report` in its command. In particular cover all three `require_injection_marker` callers (registry child, direct load and sentinel). Never inherit the outer campaign's output filename. Use the selected node ID, including parameter IDs, when checking a nested row. In `test_registry_child_distinguishes_worker_policy_denials`, compare the full inner reason on a reached worker or direct denial with the loader-side marker added in A.
- `require_injection_marker` takes the expected node and report path as well as the marker, expected value and completed run. If the injection marker is missing, require nested exit 0 and exactly one skip row for that node, with the canonical policy reason. Propagate its full text verbatim. Preserve existing legitimate in-process prerequisite guidance (plain guidance or its typed WinError form). For a helper suffix require the exact v2 reason format. Missing/malformed reports, unrelated nodes/reasons, multiple rows or a failed nested run stay failures. When the marker exists, check its value and keep the original return-code and outcome assertions.
- Extend `test_injection_marker_handles_only_verified_prerequisite_skip` with those negatives. In a new `test_nested_policy_prerequisite_preserves_skip_report_identity`, run the registry load case with a genuine observed probe denial **before** the intended direct injection, leave the direct marker absent, and record separate inner and outer skip reports. Compare both rows' node IDs to their respective expected tests and both complete reasons to the independent probe worker marker. Run these layers with distinct report files. Count this as prerequisite propagation. Use the reached-injection cases to prove the intended direct load.

## Documentation impact

A's test-helper docstring defines the v2 shapes and exact ` path=<json.dumps(path)> worker_pid=<decimal>` suffix. Update it to reflect final v1 retirement. The contract in `docs/development/native-validation-contract.md:1099-1103` requires “an intact request-bound policy failure with confirmed worker status and cleanup.” Keep product and historical report formats intact.

## Dependencies & order

1. [executive] Land treesitter-chunker#611, then treesitter-chunker#613 part A. Reconcile treesitter-chunker#609 first if its cleanup-fixture work is active.
2. Migrate all remaining callers, event readers, nested reports and tests on A's head, then delete v1 classification in the same PR. The accepted shapes each have four fields. Only negative examples exercise v1 thereafter.
3. Run portable acceptance and the owner Windows checks. Record real-event evidence when a campaign encounters a denial.

## Verification

Use the locked Python 3.14 checkout. Check host/cgroup headroom and run each selection serially. `automation.suite_command`:

```bash
PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q -rs tests/test_native_policy_contract.py -k 'isolated_positive_control or trusted_driver_policy_result or marker_wait_classifies or driver_policy_record or probe_policy_record or driver_policy_identity or installer_probe_event or injection_marker_handles or nested_policy_prerequisite'
```

Run the existing regressions separately:

```bash
export PYTEST_ADDOPTS='-p no:cacheprovider'
.venv/bin/python -B -m pytest -q tests/test_native_policy_contract.py -k 'registry_child_distinguishes or direct_load_distinguishes or sentinel_test_propagates or status_fault_skip'
.venv/bin/python -B -m pytest -q tests/test_compiled_grammar_analysis_contract.py -k 'marker_published_at_controller_exit or cleanup_driver_reports_probe'
.venv/bin/python -B -m pytest -q tests/test_user_grammar_publication.py -k update_publishes_new_revision_for_next_load
.venv/bin/python -B -m pytest -q tests/test_installation_rollback.py -k restore_with_previous_pin_returns_both_files
```

Apply each mutation separately to a disposable implementation copy. Run `policy_case '<selector>'` with the function below, then record the named assertion failure and discard the mutation.

```bash
policy_case() { PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q "tests/test_native_policy_contract.py::$1"; }
```

| Named mutation | Single change | Selector for `policy_case` |
| --- | --- | --- |
| `accept_non_int_winerror` | Drop the v2 exact-int WinError guard | `test_isolated_positive_control_requires_typed_policy_record[float_code]` |
| `report_candidate_path` | Report the staged input instead of the snapshot | `test_driver_policy_identity_matches_load_site[publication_probe]` |
| `report_install_target` | Report the installed target for a direct admitted-copy load | `test_driver_policy_identity_matches_load_site[rollback_copy]` |
| `trust_reason_event` | Skip from the outer event reason alone | `test_installer_probe_event_requires_verified_identity` |
| `drop_prerequisite_identity` | Reissue only generic guidance for the verified nested row | `test_nested_policy_prerequisite_preserves_skip_report_identity` |
| `report_launcher_pid` (Windows) | Report the forwarding launcher PID for the mapped worker | `test_mapped_worker_policy_identity_matches_registered_worker` |

Audit producers, consumers, installer events and outer skip reissues:

```bash
rg -n 'native_test\.policy(_result)?\.v[12]|skip_policy_subprocess|policy_aware_native_driver|PROBE_EVENTS|_skip_on_policy_probe|require_injection_marker|skip\(APPLICATION_CONTROL_MESSAGE\)' tests
```

Check that every live helper channel is accounted for, every v1 occurrence exercises rejection, and in-process skips retain their original scope. Run `.venv/bin/ruff check tests/`, `.venv/bin/black --check --workers 1 tests/` and the standing `.venv/bin/python scripts/mypy_gate.py` under project closeout admission.

[owner] When B is available on WIN, run the locked interpreter serially:

```powershell
$env:PYTEST_ADDOPTS = '-p no:cacheprovider'
.\.venv\Scripts\python.exe -m pytest -q -rs tests/test_native_policy_contract.py -k 'driver_policy_identity or mapped_worker_policy_identity or nested_policy_prerequisite'
.\.venv\Scripts\python.exe -m pytest -q -rs tests/test_native_probe_fixture_cleanup.py -k 'registered_fault_fixture_reaps or native_marker_consumer_waits'
.\.venv\Scripts\python.exe -m pytest -q -rs tests/test_installation_rollback.py -k test_windows_installer_failed_update_restores_previous_pair
```

[owner] On a disposable WIN copy apply `report_launcher_pid`, run `.\.venv\Scripts\python.exe -m pytest -q tests/test_native_policy_contract.py::test_mapped_worker_policy_identity_matches_registered_worker`, record the specific failing identity assertion and discard the mutation. A skip or an unrelated failure is inconclusive.

[owner] When a real helper denial occurs, retain the skip-report JSON and Code Integrity Operational event 3077 XML. Record the node ID, event record ID, complete paths and loading PID. Document the Windows drive-letter/device-path translation. [executive] Attach the artifacts in a dated, runner-stamped amendment to this plan before claiming a live join. Report a campaign without an observed event as unverified.

## Acceptance criteria

- [ ] The portable suite passes every migrated case, including treesitter-chunker#611's float node. The loader marker and full parent reason agree at each tested site. The installer's reason-only event fails.
- [ ] The nested prerequisite's outer and inner skip rows retain the identical verified path/PID. The missing direct marker distinguishes that case from an injected direct denial. All malformed-row and failed-run controls pass.
- [ ] Each portable named mutation fails its named test. The owner records the separate `report_launcher_pid` assertion on WIN. Capability skips do not count as mutation kills.
- [ ] The audit, separate regression commands, style/type gates and WIN fixture selections have recorded outcomes. A claimed real 3077 join has the runner-stamped evidence above.

## Owner decisions

None.
