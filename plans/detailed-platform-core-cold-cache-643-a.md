# Detailed plan: record pack access during a denied pytest run (treesitter-chunker#643, slice a)

Files owned: `pyproject.toml` (pytest markers), `scripts/pytest_pack_gate.py` (new), `scripts/pytest_skip_report.py`, `scripts/run_platform_core.py` (denial helper and one `COMMON_TESTS` entry), `tests/test_platform_core_pack_partition.py` (new).

Depends on: treesitter-chunker#654 lands first. The helpers can land during its follow-up timing window.

Conflicts with: treesitter-chunker#644 slice a and treesitter-chunker#69 in the selector list, treesitter-chunker#654 in the runner file, and other marker-table edits. Preserve the measured invocation in `main()`.

## Task

**Outcome served:** a developer can run selected pytest cases against an empty pack cache and detect a dependency even when a child catches the download error. The runner will use this facility in slice c.

Register the marker, supply the denial harness and support merging two skip reports. Enrol their tests in the existing platform lane. Production selection and the number of pytest children change in slice c.

## Research summary

On the 8.0.0 code base (`6d169ec5`), pytest uses strict markers. The platform runner passes explicit selectors to one child. The skip reporter writes a sorted array of unique `(nodeid, reason)` pairs and overwrites its destination at session finish. The full runner uses the same plugin.

The pack re-exports functions from `tree_sitter_language_pack.api`. A module wrapper in pytest cannot see an independent interpreter, including workers created by `chunker.parallel._pool_mp_context`. A reviewed passing registry test swallowed three pack calls. An independent Linux probe gave this result with separate fresh interpreters, an empty cache, a listener on `127.0.0.1` and a 404 response:

| Child operation | Child status | Manifest requests |
|---|---:|---|
| Parse Python and JavaScript via `chunker.parser.get_parser` | 0 | none |
| Call `tree_sitter_language_pack.api.get_language("go")` and catch `DownloadError` | 0 | one GET of `/parsers.json` |

The listener observes requests made to the configured endpoint. A helper that explicitly substitutes a different endpoint or a preconfigured cache can bypass that observation. The audit in slice b also inspects cases that use local binary paths.

## Changes

### `pyproject.toml` (modify)

- Register `pack: exercises the real language-pack provider or needs a grammar or binary from its bundle on a checkout without compiled grammars`. Include direct pack Python and JavaScript lookups. Calls to test doubles and parses through the official wheels stay eligible for the denied run.

### `scripts/run_platform_core.py` (modify)

- Add a context manager `hermetic_env()` used by tests, the audit and later by `main`. Yield a handle with a child environment `env` and `finish(pytest_status)`. Copy the caller environment. Allocate a unique private directory under inherited `TMPDIR` with `TemporaryDirectory`, an initially empty cache subdirectory and a separate request ledger. The server runs in the supervising process, outside the interpreter doing native reads.
- Bind an HTTP server to `127.0.0.1`, port zero. Publish its actual manifest URL and the cache subdirectory as `TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL` and `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR`. Pass the ledger location to the plugin in a private child env key. Ensure both cases of the proxy bypass variable include the loopback address while retaining existing entries.
- Respond to a manifest request with a denial, recording the request **before** replying. Keep the listener up from before pytest starts through child exit. Observe requests from imports, fixture setup/teardown, nested interpreters and process pools sharing that environment. Own and join the server thread and close its socket before removing scratch, including on interruptions.
- `finish` checks the ledger after the pytest process and its test-owned descendants have completed. A request makes an otherwise green run return 1. Preserve an existing nonzero pytest status. If a late request missed pytest reporting, print a run-level `PACK` diagnostic with the observed path. Fail closed on recorder setup/read errors. The supervised run must reap its children.
- Append `tests/test_platform_core_pack_partition.py` to `COMMON_TESTS`. No call to `hermetic_env` from production in this slice.

### `scripts/pytest_pack_gate.py` (create)

- Register a serial plugin before collection. Refuse an active xdist run explicitly. Register once in the actual pytest process. Standalone invocations in the audit always use the supervising helper.
- Wrap the real acquiring functions `get_language`, `get_parser`, `prefetch`, `download`, `download_all`, `download_group` and `init` in both the public module and its `api` namespace. Preserve originals, results and exceptions, and restore bindings on teardown. Do not count installed fakes, cache-path queries or ordinary wheel APIs as real calls.
- Use the active pytest node ID across setup, call and teardown to attribute wrapped calls. At session end combine these with the request ledger. For unattributed requests print a run-level entry even if no wrapper fired. Record collection/teardown accesses without guessing a test. Print the section `language pack used without the pack marker` and `PACK <nodeid or scope> :: <observation>` only when evidence exists.
- Fail a green pytest session with status 1 for any recorded access, even when its terminal outcomes are all passes. Preserve existing failures, collection errors and interrupts. Keep a clean session silent.

### `scripts/pytest_skip_report.py` (modify)

- In `SkipReport.pytest_sessionfinish`, when `CHUNKER_PYTEST_SKIP_REPORT_APPEND=1` and the destination exists, load the previous rows, union the pairs with this phase's skips and write the existing ordered UTF-8 JSON schema. Preserve overwrite by default and controller-only ownership. Propagate malformed input or write failures. The two runners using append must write serially.

### `tests/test_platform_core_pack_partition.py` (create)

Use tiny child suites in private scratch, independent of the outer skip/coverage destinations. Isolate `PYTEST_ADDOPTS`, plugin autoload, `CHUNKER_PYTEST_SKIP_REPORT*`, `COV_CORE_*`, coverage data and working directory. Set the checkout on child `PYTHONPATH` for explicit plugins, use UTF-8 and bounded subprocess waits. Intentional denial tests get their **own** listener and cache so their requests never count against the enclosing platform job.

| New test | Oracle |
|---|---|
| `test_pack_marker_is_registered_for_strict_markers` | A tiny marked example collects with the project config and strict markers. |
| `test_deny_environment_blocks_the_pack_but_not_wheel_grammars` | A fresh child parses valid source with `chunker.parser.get_parser("python")` and `chunker.parser.get_parser("javascript")`; a separate direct pack call for Go raises the native error and hits this test's listener. Check the actual cache path is private and the caller environment is restored. |
| `test_gate_reports_a_passing_test_that_calls_the_pack` | Real pytest catches the error from a direct call and from an alias imported from `tree_sitter_language_pack.api`; the pytest case passes, the harness returns 1 and names the node. A control node is absent from the report. |
| `test_gate_records_a_swallowed_child_denial` | A fresh interpreter imports the binding independently, catches the actual exception and exits 0. Its parent case passes. The endpoint records a request and the supervised status is 1. Parametrize a CLI child and a single spawned worker. No wrapper in the pytest process may supply the evidence. |
| `test_gate_is_silent_when_no_test_calls_the_pack` | Wheel-only control using the same topology exits 0 with no request and no section. A clean sibling fixture can use its own local HTTP server. |
| `test_gate_preserves_failure_status` | An existing nonzero status propagates through `finish` even when a request was observed. |
| `test_append_mode_keeps_rows_from_an_earlier_phase` | Two real sessions write distinct skips and one common collection skip to one file. Check exactly the union, deduplication and order. Repeat without append and check only the latest rows. |

## Documentation impact

The contributor contract and the network audit move with the production runner in slice c. The marker registration supplies `pytest --markers` help immediately.

## Dependencies & order

1. Land treesitter-chunker#654. Slices a and b and treesitter-chunker#644 slice a share the preparatory landing window. Slice b's denied audit uses this helper, brought into a dependent verification checkout if its marker edits are prepared concurrently.
2. Implement the helpers and append mode, exercise the real children, then enrol the test file. This adds selectors to the measurement window. Record counts for each checkout.
3. Slice c integrates these helpers after mirror publication and treesitter-chunker#644 slice b. Record the follow-up timing disposition on treesitter-chunker#654 before merging slice c, even if inconclusive.

## Verification

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_platform_core_pack_partition.py`

Use the locked Python 3.14 environment, serial pytest, and available headroom. Then run:

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_pytest_skip_report.py
.venv/bin/ruff check scripts/pytest_pack_gate.py scripts/pytest_skip_report.py scripts/run_platform_core.py tests/test_platform_core_pack_partition.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check scripts/pytest_pack_gate.py scripts/pytest_skip_report.py scripts/run_platform_core.py tests/test_platform_core_pack_partition.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

Apply each mutation separately in a disposable implementation checkout and require its named assertion to fail:

- Remove the marker registration. The strict collection test fails.
- Point the child at an unused port while retaining the listener. The real swallowed-child denial test loses its observed request. A failure from an unhandled child exception is a different result.
- Disable in-process attribution only. The direct/alias test loses the node ID even though the request remains visible.
- Ignore recorded calls and requests in both verdict paths (M5). The passing-call and swallowed-child tests see status 0. Attribute all nodes instead and the clean control assertion fails.
- Omit the private cache override. The deny-environment test fails the cache-path check.
- Delete the skip union (M6). The earlier unique skip disappears. Make union unconditional and the overwrite check fails.

## Acceptance criteria

- [ ] The suite command distinguishes an actual child request from a wheel-only control on Linux, macOS and Windows. The node-attribution and final-status assertions pass.
- [ ] The real two-session report test proves append and overwrite, including a common collection skip. The existing skip-report test passes.
- [ ] Each mutation fails its named assertion. The platform runner still launches one production pytest invocation with the treesitter-chunker#654 arguments and one CPU line on Linux.

## Owner decisions

None.

Use a reference in this slice's PR. The issue-closing line belongs to slice c:

Closes Consiliency/treesitter-chunker#643
