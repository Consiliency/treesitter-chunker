# Detailed plan: Verify the blocked library and loader PID (treesitter-chunker#613, part A)

## Task

**Outcome served:** A trusted test driver can report the actual library path and loading PID for a direct denial or a denied probe whose worker and snapshot cleanup were verified.

Files owned: `tests/native_policy.py`, `tests/test_native_policy_contract.py`, `tests/test_native_grammar_library_contract.py`, `tests/test_registry_admission_contract.py`

Depends on: Land treesitter-chunker#611 first. Base examined: `6d169ec5`.
Conflicts with: treesitter-chunker#611 and part B share the driver predicate tests. Land A before `plans/detailed-policy-record-identity-613-b.md`.

Introduce the v2 reader and reporter and migrate the isolated BAML, sentinel and registry drivers with their readers. Keep v1 confined to the pre-existing callers until B migrates them. This first landing proves both kinds of denial. B completes the campaign coverage.

## Research summary

On main, `tests/native_policy.py:88-155` accepts two exact v1 shapes and prints an exception record without the path or PID. The command below reproduces the missing fields on the locked Linux interpreter.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
import json, subprocess, sys
from pathlib import Path
import pytest
from tests.native_policy import policy_aware_native_driver, skip_policy_subprocess

body = "error = NativePolicyBlockedError('injected'); error.winerror = 4551; raise error"
run = subprocess.run([sys.executable, "-I", "-B", "-c", policy_aware_native_driver(body), str(Path.cwd())],
                     capture_output=True, timeout=15, check=False)
record = json.loads(run.stdout)
try:
    skip_policy_subprocess(run)
except pytest.skip.Exception as exc:
    print(run.returncode, record, "skip", "worker_pid=" in str(exc), "path=" in str(exc))
PY
```

```text
77 {'schema': 'native_test.policy.v1', 'winerror': 4551} skip False False
```

The worker verifies the snapshot and imports and calls the loader inside one exception handler in `chunker/grammar/integrity.py` (`_native_probe_child`). A verification denial can therefore give the same ACK as a load denial. The registered worker comes from `_register_worker`. The snapshot and request nonce are `command[-5]` and `command[-1]`. The outer `OSError` handler can also return `policy_blocked` if `shutil.rmtree(snapshot_dir)` raises after a genuine worker denial. In a locked Linux probe with injected WinError 4551, all three cases produced an intact policy ACK and a registered worker. The verification fault left the loader marker absent. The loader fault created it and the root disappeared. A loader fault followed by a removal fault created the marker and left the root on disk. Part B covers the installer seam and nested skip-report readers in addition to stdout.

## Changes

### `tests/native_policy.py` (modify)

- Add `policy_record_reason(raw, *, schemas=(), expected_path=None, expected_pid=None)` for the trusted driver's bytes/text payload. Decode the entire input as one duplicate-free JSON object. Return its full reason on acceptance and `None` on rejection. Preserve pair counts, including duplicates with the same value. Reject arrays of pairs, trailing output, unknown schemas and missing, extra or mixed fields.
- Accept only schemas explicitly selected by the caller. Use these exact shapes:

  | Schema | Exact keys | Required value |
  | --- | --- | --- |
  | `native_test.policy.v2` | `schema, winerror, path, worker_pid` | `type(winerror) is int` and code 4551 or 1260 |
  | `native_test.policy_result.v2` | `schema, reason, path, worker_pid` | `reason == "policy_blocked"` |

- Require an absolute host-native path string without NUL and a positive exact integer PID. Preserve the path spelling even after removal. Match any supplied expected path/PID exactly. Append exactly ` path=<json.dumps(path)> worker_pid=<decimal>`, including the leading space and default ASCII escaping, to the existing guidance (including `WinError N: ` for the exception form). Document the shapes and suffix in the helper docstring.
- Extend `skip_policy_subprocess(completed, *, schemas=None, expected_path=None, expected_pid=None)`. For an explicit schema selection require an actual integer exit 77, then use `policy_record_reason` on stdout. Passing `schemas=()` never skips. Invalid input returns to the caller's ordinary failure assertion. For this landing alone the omitted argument invokes the unchanged v1 predicate for unmigrated callers. B removes that branch and makes `()` the default. Neither branch falls back to the other.
- Define `DRIVER_REPORTER` as source embedded in child scripts **after their checkout import path is set**. Its definitions use the standard library and the checkout's native-policy helpers. Children need no pytest or `tests` import. Expose `policy_load(loader, path, *args, **kwargs)` and `policy_probe(probe, *args, **kwargs)`. Use the existing trusted driver's channel.
- `policy_load` calls the real loader on its original argument. Immediately around that call, catch `NativePolicyBlockedError` from `load_compiled_grammar` only with the matching exact allowed code on its original `OSError` cause. The loader converts the cause's code to `int` in `chunker/grammar_management/core.py:149-158`. At raw `ctypes.CDLL` sites check the original OS error and exact integer code. On denial print one v2 exception record with that argument and `os.getpid()` and exit 77. Preserve success values and unrelated failures.
- `policy_probe` scopes its observations to one invocation of the supplied real probe in the single-threaded driver. Save the current `integrity._read_child` and removal function, delegate to each and restore both in `finally`. Compose with an existing fixture's reader/removal barrier. Return the real result and an optional verified v2 record so B can either emit it and exit 77 or send it over the installer's continuing event stream.
- Inside the reader, instrument the supervised worker's existing `-c` bootstrap. At the actual snapshot load, record only a qualifying OS policy refusal, then re-raise it for the worker's normal ACK. For example, wrap the real compiled loader, check its typed error and original CDLL cause, and write the argument, worker's own PID and request nonce to a fresh observation file in this probe directory. Read it after the delegated reader returns and before removal. A denial in verification/import, success or an arbitrary ACK supplies no load observation. Use a separate test oracle in the injected loader.
- Extract the exact, non-raising intact-policy-reply check from `skip_policy_reply` for reuse by the embedded reporter and keep the in-process and status-fault callers' semantics. Require exactly the expected ACK keys/values (schema, language, digest, nonce, failure), command nonce equal to the supplied nonce, both statuses 1, completed start and discovery, safe teardown, no forced exit, timeout, overflow or lifecycle error. Match the observation to the absolute snapshot directly under the current probe root and the registered `lifecycle.worker.pid`.
- Observe **successful return** of the existing removal function for that exact root. Record it only after delegating. Let any exception propagate and keep the cleanup driver's release/return barriers. Only after the same probe returns `supported is False`, `reason == "policy_blocked"` and `artifact_sha256 is None` may one matching load, ACK, registration and removal produce a result record. An unverified policy result must end the helper with ordinary non-77 failure, even in a body that catches `Exception`. Other results pass through. Nothing relies on parsing diagnostic text or extending worker stdout.
- `run_isolated_baml_parse` embeds the reporter, wraps only the load of `sys.argv[2]` and opts its reader into the exception schema for that path. Preserve the fixture parse, root and error checks, timeout, signature and completed-process return.

### `tests/test_registry_admission_contract.py` (modify)

- Prefix `PARSE_SCRIPT` with the reporter (the launcher supplies the checkout on `PYTHONPATH`). Wrap `real_probe` and the actual `real_load` CDLL argument. `_parse_in_process` opts into the two v2 schemas. Preserve per-language parse outcomes and update the injection anchors in the policy contract test alongside the script.

### `tests/test_native_grammar_library_contract.py` (modify)

- In `SENTINEL_CONTROL_SCRIPT` wrap the actual `ctypes.CDLL` call. Supply the helper-library path to `_check_sentinel_control`. Use the shared v2 reader with only the exception schema and expected path. Preserve exact integer status, `os.path.lexists` denial check (including dangling links) and exact success bytes. An exit-77 result record fails this control.

### `tests/test_native_policy_contract.py` (modify)

- Add `test_driver_policy_record_rejects_untrusted_fields`. Start with literal valid shapes and vary one field per rejection. Cover both v1 forms with/without identity, schemas not allowed at this site, missing/extra/duplicate keys, non-scalar schema/reason/code, float code, bool/float/string/zero/negative PID, and empty/relative/NUL/non-string paths. Cover arrays, malformed bytes, trailing output, stderr-only input, wrong status (including `77.0`), empty opt-in and mismatched expected path/PID. Use `assert_not_policy_skip` and verify normal bytes/text positives for both schemas. Leave treesitter-chunker#611's v1 node live until B.
- Add `test_probe_policy_record_requires_current_verified_worker`. Use real fixture bytes and worker registration. Inject at CDLL beneath the reporter and independently save its argument and `os.getpid()` outside the probe root. Expect a v2 result matching both, with the root already removed. Add `verify_denial` (WinError 4551 in worker verification, loader-entry marker absent) and `removal_denial` (genuine load denial and intact ACK, then removal raises WinError 4551). Both require ordinary failure and zero accepted records. Reclaim the deliberately retained directory in test teardown.
- Cover no registration, mismatched nonce, extra ACK key, unsafe teardown, timeout/overflow, incomplete start, unexpected worker status, fabricated result, stale observation and a later exception. Use existing reply factories for individual checks, including distinct launcher/worker PIDs. Exercise the real process for the three load/verification/removal outcomes.
- Add `test_driver_policy_identity_matches_load_site` with parameter IDs `isolated_baml`, `sentinel`, `registry_probe` and `registry_load`. Inject codes 4551 and 1260 across the cases and a generic-error control. Compare the entire parent skip reason with the guidance and suffix constructed from the independent loader marker. Include an absolute path with a space and Unicode. Update the sentinel and nested registry injection anchors. Put the registry denial below the new observer, at CDLL, so the real compiled loader preserves its OS cause. In the nested registry injection, retain the existing reached-site marker and separately write the path and PID at CDLL for B's report comparison. Check the private worker snapshot and its PID against the loader marker and independently observe the different registry helper PID.
- Port the three existing `_check_sentinel_control` callers to its path argument. In `test_sentinel_control_rejects_invalid_outcomes` rewrite each exit-77 row as the v2 exception record for that helper path with a positive integer PID, changing one thing per row: sentinel present with a fully valid record, duplicate key, extra key, `4551.0`, code 5, a different path. Add one valid `native_test.policy_result.v2` row and keep one v1 row. All must raise without skipping. Leave the status, text-only, malformed and exit-0 rows unchanged.

## Documentation impact

The test-helper docstring describes the private record. The frozen rule in `docs/development/native-validation-contract.md:1099-1103` says “Real-native tests may skip only a positively identified policy exception or an intact request-bound policy failure with confirmed worker status and cleanup.” The product's `native_probe.v1`, registration, result vocabulary and public docs retain their contracts.

## Dependencies & order

1. [executive] Once treesitter-chunker#611 lands, implement part A on its head.
2. Land the reader/reporter, isolated BAML, sentinel, registry and their tests together. Explicit v2 callers reject v1 immediately. Exercise an existing v1 positive and treesitter-chunker#611's negative on this head.
3. [executive] After A passes, land part B to retire the remaining v1 callers and complete treesitter-chunker#613.

## Verification

Use locked Python 3.14. Check host and cgroup headroom. Clear inherited worker options and run each selection serially.

`automation.suite_command`:

```bash
PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q -rs tests/test_native_policy_contract.py -k 'driver_policy_record or probe_policy_record or driver_policy_identity or isolated_positive_control or sentinel_control or sentinel_child_classifies'
```

Run the nested sentinel regression and in-process reply controls separately:

```bash
PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q tests/test_native_policy_contract.py -k 'sentinel_test_propagates or registry_child_distinguishes or status_fault_skip or test_skip_preserves'
```

Apply each mutation separately to a disposable implementation copy. Run its selector with the command below and record an assertion failure at the named test. A skip or collection error is inconclusive.

```bash
policy_case() { PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q "tests/test_native_policy_contract.py::$1"; }
```

| Named mutation | Single change | Selector for `policy_case` |
| --- | --- | --- |
| `allow_identity_free_v1` | Accept an old schema in the explicit v2 reader | `test_driver_policy_record_rejects_untrusted_fields` |
| `accept_duplicate_identity` | Discard duplicate counts | `test_driver_policy_record_rejects_untrusted_fields` |
| `relax_pid_type` / `allow_relative_path` | Accept a bool PID / relative path | `test_driver_policy_record_rejects_untrusted_fields` |
| `trust_reason_alone` / `trust_extended_ack` | Use a prior/default pair for a bare result / allow an extra ACK key | `test_probe_policy_record_requires_current_verified_worker` |
| `trust_ack_before_load` | Use the registered command pair without checking the load observation | `test_probe_policy_record_requires_current_verified_worker[verify_denial]` |
| `trust_teardown_before_removal` | Accept safe worker teardown without observing successful directory removal | `test_probe_policy_record_requires_current_verified_worker[removal_denial]` |
| `report_driver_pid` | Use the registry helper PID for a probe | `test_driver_policy_identity_matches_load_site[registry_probe]` |
| `omit_identity_from_reason` | Drop either field from the suffix | `test_driver_policy_identity_matches_load_site[isolated_baml]` |
| `drop_sentinel_exists_check` / `sentinel_accepts_result_record` | Delete the `os.path.lexists` requirement / also pass the result schema in `_check_sentinel_control` | `test_sentinel_control_rejects_invalid_outcomes` |

Run `.venv/bin/ruff check tests/native_policy.py tests/test_native_policy_contract.py tests/test_native_grammar_library_contract.py tests/test_registry_admission_contract.py`, `.venv/bin/black --check --workers 1 tests/native_policy.py tests/test_native_policy_contract.py tests/test_native_grammar_library_contract.py tests/test_registry_admission_contract.py` and the standing `.venv/bin/python scripts/mypy_gate.py` under project closeout admission.

## Acceptance criteria

- [ ] The portable suite passes the v2 records, direct-load identity checks and genuine worker denial against independently observed path/PID. The old v1 float and positive controls pass on the A head.
- [ ] Both denial-stage counterexamples produce ordinary failure and no accepted record. The suite exercises restoration of the composed hooks and successful cleanup of its own scratch.
- [ ] Each portable mutation fails its named test. The separate regression and style/type gates pass.

## Owner decisions

None.
