# Detailed plan: Reject a floating-point driver WinError in the policy contract test

## Task

**Outcome served:** A test fails if the driver-record predicate starts treating the JSON number `4551.0` as evidence for a policy skip.

Files owned: `tests/test_native_policy_contract.py`

Depends on: None. Base is `origin/main` at `6d169ec5`.

Conflicts with: treesitter-chunker#613 migrates this test and the predicate in `tests/native_policy.py`. Land treesitter-chunker#611 first.

Implement treesitter-chunker#611 as a single negative control in the existing parametrized test. The current predicate already rejects the value. The named mutation is an experiment against a disposable copy of the function.

## Research summary

`tests/native_policy.py:88-113` recognizes exit 77, a single duplicate-free JSON object, the exact driver schema and keys, an exact integer type, and an allowed code. The cases at `tests/test_native_policy_contract.py:781-805` exercise the other gates without isolating the type check. The boolean case at line 611 targets `skip_policy_error`, and the float case at line 1002 targets the sentinel, which has its own earlier type check in `tests/test_native_grammar_library_contract.py:769`. The negative oracle at `tests/test_native_policy_contract.py:569-574` converts an unexpected skip into a failure.

Reproduced on `6d169ec5` with the locked Python. This command exercises all six cases of the affected test and changes only an in-memory copy of the predicate.

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python - <<'PY'
from inspect import getsource
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from tests import native_policy as policy, test_native_policy_contract as contract

guard = '        and type(record["winerror"]) is int\n'
source = getsource(policy.skip_policy_subprocess)
assert source.count(guard) == 1
scope = dict(vars(policy))
exec(source.replace(guard, ""), scope)
sample = SimpleNamespace(returncode=77, stdout=b'{"schema":"native_test.policy.v1","winerror":4551.0}')
for name, predicate in (("main", policy.skip_policy_subprocess), ("mutant", scope["skip_policy_subprocess"])):
    with patch.object(policy, "skip_policy_subprocess", predicate):
        for fault in (None, "generic_exit", "generic_code", "duplicate", "text_only", "malformed"):
            contract.test_isolated_positive_control_requires_typed_policy_record(fault)
        try:
            contract.assert_not_policy_skip("float_code", predicate, sample)
        except pytest.fail.Exception:
            outcome = "unexpected skip caught"
        else:
            outcome = "rejected"
        print(f"{name}: 6 existing cases pass; float_code: {outcome}")
PY
```

```text
main: 6 existing cases pass; float_code: rejected
mutant: 6 existing cases pass; float_code: unexpected skip caught
```

## Changes

### `tests/test_native_policy_contract.py` (modify)

- `test_isolated_positive_control_requires_typed_policy_record` — add the parameter ID `float_code` next to `generic_code`.
- For that one case use the literal bytes `b'{"schema":"native_test.policy.v1","winerror":4551.0}'`. Leave the status at 77. Put the comment `# Mutation accept_non_int_winerror (drop the exact-int guard) fails this case.` above that branch.
- Use the existing `else: assert_not_policy_skip(fault, skip_policy_subprocess, result)` path. The required outcome is a normally returning predicate and a **passed** test.
- Keep the existing valid integer record as the positive control. The literal JSON input and caught pytest outcome are the oracle. Deriving an expectation from the classifier would defeat the test.

## Documentation impact

None. The accepted v1 record and the user-facing policy guidance already have the intended behavior. Record the `accept_non_int_winerror` mutation result with implementation evidence.

## Dependencies & order

1. Land the new parameter against the existing v1 reader.
2. Land treesitter-chunker#613 part A (the v2 reader and first drivers), then part B (the remaining drivers and v1 retirement). In B forward-port this same node ID to an opted-in v2 exception record with a valid absolute path and positive integer PID. Changing only `4551` to `4551.0` must still distinguish the type guard.
3. Keep a separate v1 rejection case in treesitter-chunker#613. Once v1 is retired, a v1 float alone cannot detect loss of the current-schema type check.

## Verification

Run from the implementation checkout in the locked Python 3.14 environment. Check host/cgroup headroom first. The selected file has serial pytest settings. Clear inherited worker options and disable the cache provider.

`automation.suite_command`:

```bash
PYTEST_ADDOPTS='' .venv/bin/python -B -m pytest -p no:cacheprovider -q \
  tests/test_native_policy_contract.py::test_isolated_positive_control_requires_typed_policy_record
```

Expect seven passes, zero skips. Run the named mutation against the new parameter. This command checks the specific failure message and pytest exit code. It neither edits the checkout nor requires a second pytest process.

```bash
PYTEST_ADDOPTS='' .venv/bin/python -B - <<'PY'
from inspect import getsource
from unittest.mock import patch
import pytest
from tests import native_policy as policy

guard = '        and type(record["winerror"]) is int\n'
source = getsource(policy.skip_policy_subprocess)
assert source.count(guard) == 1
scope = dict(vars(policy))
exec(source.replace(guard, ""), scope)
node = "tests/test_native_policy_contract.py::test_isolated_positive_control_requires_typed_policy_record[float_code]"
failures = []

class Evidence:
    def pytest_runtest_logreport(self, report):
        if report.when == "call" and report.failed:
            failures.append((report.nodeid, report.longreprtext))

with patch.object(policy, "skip_policy_subprocess", scope["skip_policy_subprocess"]):
    status = pytest.main(["-p", "no:cacheprovider", "-q", node], plugins=[Evidence()])
assert status == pytest.ExitCode.TESTS_FAILED
assert len(failures) == 1 and failures[0][0] == node
assert "float_code must stay a test failure, not a policy skip" in failures[0][1]
print("accept_non_int_winerror killed by", node)
PY
```

Run the file's style checks with `.venv/bin/ruff check tests/test_native_policy_contract.py` and `.venv/bin/black --check --workers 1 tests/test_native_policy_contract.py`. Use the standing `.venv/bin/python scripts/mypy_gate.py` at normal closeout under project compute admission.

## Acceptance criteria

- [ ] The suite command gives seven passes. Integer 4551 triggers the expected skip exception inside the positive control. Floating-point 4551.0 returns normally inside the negative control.
- [ ] The mutation command prints `accept_non_int_winerror killed by` and the exact `[float_code]` node. A suite-level skip, unrelated exception or collection failure fails this proof.
- [ ] After the implementation commit, `git diff --name-only 6d169ec5...HEAD` prints exactly `tests/test_native_policy_contract.py`. After a rebase, substitute the recorded implementation base for `6d169ec5`. The Ruff, Black and mypy commands above pass.

## Owner decisions

None.
