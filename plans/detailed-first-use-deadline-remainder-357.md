# Detailed plan: Configure the first-use grammar download deadline (treesitter-chunker#357)

## Task

**Outcome served:** A consumer on a slow connection can budget an ordinary first grammar acquisition, recover from expiry, and
prewarm a verified bundle before going offline.

Files owned: now — `chunker/_internal/language_pack.py`, `chunker/_internal/factory.py`, `tests/test_verified_prewarm.py`, `docs/troubleshooting.md`, `docs/getting-started.md`, `docs/index.md`, `docs/performance-guide.md`, `CHANGELOG.md`. Adoption also uses `chunker/grammar/registry.py`, `chunker/parallel.py`, `docs/packaging.md`, `README.md`.

Depends on: ADMIT SL-reg landed in treesitter-chunker#558. D1 in `docs/development/backlog-decisions-v4.md:20` requires verified prewarm and a configurable first-use deadline. Enforcing that deadline inside the native getter needs a qualifying release of xberg-io/tree-sitter-language-pack#233. The owner can choose a weaker prewarm composition on the current lock.

Conflicts with: treesitter-chunker#543 shares the adapter, timeout injections in `tests/test_verified_prewarm.py`, performance guide and changelog. Serialize those edits. Coordinate cold-cache fixtures with treesitter-chunker#643 and mirror documentation with treesitter-chunker#644.

## Research summary

`$PROBES` below is the private planning evidence folder. Those probe commands are historical evidence; implementation does not need them.

On main `6d169ec5`, treesitter-chunker#817 shipped `prewarm(deadline=300)`, its CLI, SHA-256 and size verification, effective
cache selection and a single monotonic budget (`chunker/prewarm.py:36`, `cli/setup_command.py:109`, `docs/packaging.md:97`).
The ordinary pack call still takes only a name, and its timeout translation names the artifact, 60-second ceiling and recovery
command (`chunker/_internal/language_pack.py:134`).
Default Python and JavaScript use official wheels, so the original 5.2.0 Python smoke cannot demonstrate a cold pack fetch on
8.0.0.
One recovery gap is local: ABI fallback uses the pack's separate parser getter and wraps the raw error in `ParserInitError`
(`chunker/_internal/factory.py:219`).
From the repo root, `PYTHONPATH=. .venv/bin/python -B $PROBES/357-fold/abi_fallback_repro.py`
exercises both ABI forms without network I/O. The recognized range ends in the raw `timeout: global`. The unrecognized
range drops the pack error. Neither supplies a recovery command. The COBOL control reaches the direct pack parser getter.
As of 2026-12-16, [xberg-io/tree-sitter-language-pack#233](https://github.com/xberg-io/tree-sitter-language-pack/issues/233)
is closed as completed. The feature-form details were supplied on 2026-12-02, and the 2026-12-03 reply names 1.29.0.
The [PyPI 1.29.0 wheel](https://pypi.org/project/tree-sitter-language-pack/1.29.0/#files) exposes the global Python
wrappers `get_language_with_deadline(name: str, deadline_secs: float) -> Language` and
`get_language_cache_only(name: str) -> Language`. The
[PyPI 2.2.0 wheel](https://pypi.org/project/tree-sitter-language-pack/2.2.0/#files) declares
`Pack.language_with_deadline(self, name: str, deadline_secs: float) -> Any` and
`Pack.language_cache_only(self, name: str) -> Any` on a pack handle. The inspected 2.2.0 wheel retains
`get_language` but drops the two global wrappers above, `LanguageRegistry` and the top-level `get_parser` that
`chunker/_internal/factory.py` imports for ABI fallback. A compatibility change must address that fallback.
A handle qualifies only with proof that it shares global resolution, bundle extraction, locks and cache state,
and that native expiry and recovery work. An independent registry falls under step 5. Keep verified prewarm and
the current native defaults pending qualification.

The supported pair is Tree-sitter `>=0.26,<0.27` and language-pack `>=1.20,<1.21`. The locked
[PyPI 1.20.0 wheel](https://pypi.org/project/tree-sitter-language-pack/1.20.0/#files) lacks these new interfaces.
Both newer releases fall outside the supported pack range. The observations cover static wrapper and stub inspection
of one published Linux x86-64 wheel per release. Runtime semantics and other platforms remain unverified.

**Reproduction on the locked Linux environment.** From the repo root, run the saved probe. It starts an independent loopback
server, gives a fresh process an empty private cache, rewrites the official platform URL to loopback, and stalls after the
first bundle byte.

```bash
.venv/bin/python -B $PROBES/357/slow_native.py
```

```text
DownloadError: Download error: Failed to read download body: timeout: global (64.6s)
GET /manifest /bundle
```

This measured the native expiry on a stalled body. The controlled healthy-transfer case below exercises a separate success
condition. The installed 1.20.0 signature is `get_language(name: str) -> tree_sitter.Language`. Its `PackConfig` fields are
`cache_dir`, `languages`, `groups`.
The supplier report also observed a new manifest GET after a cache listing followed by cleanup. A listing cannot make the next
lookup offline. [Supplier reproduction](https://github.com/xberg-io/tree-sitter-language-pack/issues/233)

On 1.20.0 the Python instance registries `LanguageRegistry.new()` and `.default()` already offer local lookup. With
an unreachable manifest, both miss on an empty cache (`LanguageNotFoundError`) and can load extracted Rust and TypeScript
images when `TREE_SITTER_LANGUAGE_PACK_LIBS_DIR` names the warm libs directory before construction. Reproduce with
`.venv/bin/python -B $PROBES/357-fold/instance_registry_probe.py`.
These instances have separate loader state, take the directory from process environment, and cannot extract a prewarmed
bundle. In the v1.20.0 core, the global getter performs extraction. Its global `has_parser` is absent from the Python API.

With a recording getter, `PYTHONPATH=. .venv/bin/python -B $PROBES/357-fold/probe.py`
reported `[call('typescript'), call('typescript')]` both for a successful universal parser request and for a single
cache-enabled worker file whose metadata and extraction encountered the same injected expiry.

## Changes

### Available now on 1.20.0 — ABI fallback recovery and first-use docs

- In `chunker/_internal/language_pack.py` add `_pack_timeout_message(exc: BaseException) -> str | None`. Recognize only a
  pack `DownloadError` ending in `": timeout: global"`. Return the existing sentence at lines 138–155, preserving both manifest
  prefixes and the `_platform_key()` fallback. Return `None` for other errors, including an unavailable pack import.
  In `get_language_from_pack`, raise `PackAcquisitionTimeoutError(message) from exc` for a match.
- In the `except Exception as pack_error` branch of `ParserFactory._create_parser` use that message in place of the raw
  timeout in the version-range diagnostic. For an unrecognized ABI range, append the same fallback context and message to
  `str(e)` on timeout. Raise `ParserInitError` from the original ABI `ValueError` in both forms. Preserve successful fallback
  and the existing handling of every other error (503 appears in the range diagnostic and is omitted in the other form).
- In `tests/test_verified_prewarm.py` add `test_abi_fallback_pack_timeout_names_artifact_and_recovery`. Use a fresh
  `ParserFactory` and a registry reporting TypeScript available but raising an injected incompatible-language `ValueError`
  on selection. Make the actual pack parser getter raise its native `DownloadError`. Cross both ABI forms with manifest and
  bundle expiry and a 503. Assert the ABI context and that `ParserInitError.__cause__` is the injected error. For expiry,
  require `60-second`, `parsers-{KEY}.tar.zst` (wrapped by `parsers.json (manifest for ...)` for manifest expiry), and
  `treesitter-chunker setup prewarm --deadline 300`. For 503, require the existing reason in each form and no recovery command.
- In `docs/troubleshooting.md:51` give the verified prewarm command, a pack-backed TypeScript retry and private-cache
  guidance. In `docs/getting-started.md:57`, `docs/index.md:124` and `docs/performance-guide.md:80` replace the stale
  prefetch lines with `treesitter-chunker setup prewarm --deadline 600`, retaining any `uv run --locked` prefix. Explain
  that this verifies and caches the pack bundle online. Python/JS load from their wheels. Remove the matching Python
  prefetch instruction at `docs/performance-guide.md:34`. **[executive]** Assign the
  equivalent deployment examples at `docs/development/DEPLOYMENT.md:28` and `:80` with that guide's older version pins.
- In `CHANGELOG.md` create `## [Unreleased]` above the latest release (currently 8.0.0) if absent. Record local recovery.

### After upstream adoption — configurable native deadline

- In `chunker/_internal/language_pack.py` map the admitted global-registry Python call. Record the release tag, import,
  signature, units, default and native error types in the implementation PR.
- Offer `CHUNKER_GRAMMAR_DOWNLOAD_DEADLINE_SECONDS` for ordinary acquisitions. Unset inherits the release default (60 s
  today). Before native I/O raise `ParserConfigError("CHUNKER_GRAMMAR_DOWNLOAD_DEADLINE_SECONDS", raw_value,
  "must be a finite positive number of seconds")` on invalid input. Preserve its type through the public factory, including
  direct ABI fallback. Validate outside the adapter's broad exception-to-miss handler.
- Classify the admitted binding's documented acquisition-expiry exception. Report the caller's overall budget, the affected
  manifest or platform bundle, and the verified prewarm command. Keep the legacy 60-second diagnostic on 1.20.0. Report
  cache misses, HTTP failures and integrity errors through their respective paths.
- Only read acquisition options for a pack-backed load. Explicitly unsupported options on an older *supported* binding must
  report the missing capability and the shipped prewarm route. Do not silently drop them. Configuration must not mutate the
  shared native registry or reconfigure its cache directory.

- In `chunker/_internal/factory.py` cover `get_parser` and `acquire_parser` from the availability probe through parser creation.
  `_validate_request` calls `has_language` and creation can load again (`chunker/_internal/factory.py:298`,
  `chunker/_internal/registry.py:1053`). Snapshot the caller's acquisition settings once per operation. Start one monotonic
  expiry at the first pack acquisition and pass the remaining seconds to each subsequent native load. Isolate this scope
  across concurrent requests and clear it on every exit. Reuse the current scope inside nested calls. Standalone
  metadata/provider lookups start their own. Once expired, return the acquisition diagnostic before any further native call.
- Extend this scope around `UniversalLanguageRegistry.get_parser` in `chunker/grammar/registry.py:129` (probe then
  selection) and `ParallelChunker._process_single_file` in `chunker/parallel.py:94` (metadata then extraction).
  `_identity_or_none` absorbs metadata lookup failures, so remember expiry through extraction. An ordinary unidentified
  grammar still parses with no chunk-cache reads or writes.
- Route incompatible-local fallback through the same policy-aware global lookup: use a policy-aware parser getter if upstream
  provides equivalent guarantees, otherwise construct `tree_sitter.Parser` from the language returned by the policy-aware
  getter. On a miss or expiry, propagate that result. Preserve provider order and Python/JS/BAML failure contracts. The
  direct fallback at `chunker/_internal/factory.py:228` currently permits COBOL. Applying `UNSAFE_PACK_LANGUAGES` here is a
  behavior change. **[executive]** File or link a separate issue for this gap now and coordinate its fix with adoption.
- In `tests/test_verified_prewarm.py` retain the fresh registry in `test_first_use_timeout_preserves_public_error_and_cli_recovery`
  from treesitter-chunker#820. Adapt expiry/503 injections in that test and the ABI fallback regression to the actual
  selected getter and error family. Assert the injections ran and use the admitted default for the unset setting.
- **Native deadline** add `test_first_use_budget_covers_native_acquisition`. Use a fresh child, private cache, separate
  loopback server process or parent thread, and the loadable test archive from
  `test_fresh_chunk_and_concurrent_native_getter`. Use short budgets in routine tests. For lock coverage use an independent
  process holding the native download lock and a server barrier showing whether any request began. Allow suite watchdogs to
  reap children without treating a watchdog kill as policy expiry. Delay successive manifest/redirect/body stages so each fits
  separately but their sum exceeds the short budget. Assert a typed public failure with the configured budget, followed by
  nonempty expected fixture chunks in a fresh run with a larger budget. The independent server log and parsed node are the
  oracles. Check a held native download lock also expires, then releases cleanly.
- Add `test_real_first_use_expiry_recovers_via_reported_prewarm`. Expire a real cold TypeScript lookup on the loopback
  fixture with a short budget. Take the recovery argv from its public error and invoke the root CLI with those arguments
  in the same effective cache. Use the loadable archive above and the fixture metadata pin inside the CLI child (as at
  `tests/test_verified_prewarm.py:162`). Independently hash the published archive against the original fixture bytes.
  After prewarm, disable serving artifacts but leave the mirror recording attempted requests. Retry the original input in
  a fresh child and require its expected node/chunks with no further requests. Retain `test_failed_acquisition_preserves_cache[digest]`
  for incorrect bytes.
- Add `test_first_use_policy_reaches_probe_selection_and_abi_fallback` with a recording native getter and controlled clock.
  Require decreasing budgets on probe/selection/fallback and isolation across requests. Cover direct metadata lookup, normal
  and leased parser entries, invalid input (exact `ParserConfigError` and no I/O), older supported bindings and wheel
  controls. For a rejected local COBOL ABI require the documented failure and zero calls to either pack getter.
- In that test use two fresh pack-backed factories, one fixed acquisition setting, and two different valid
  `ParserConfig(timeout_ms=...)` values. On 0.26, `ParserConfig.validate` checks support before lookup. For the
  propagation case substitute a timeout-capable Parser double at the factory's runtime seam and record the native budget
  from the public `get_parser` calls. Assert identical starting seconds and distinct applied parse timeouts. On the unpatched
  locked runtime assert the unsupported-option `ParserConfigError` and zero native calls. Keep the direct config control.
- Add `test_first_use_budget_survives_nested_lookups` with IDs `universal` and `parallel-worker`. Exercise the actual
  outer entries, including one cache-enabled worker. With a recording getter, advance a controlled clock during the first
  call. For the worker, a recoverable metadata miss forces extraction to consult the provider again. Assert the second
  budget is the remainder. Repeat after exhausting the first budget, requiring the expiry diagnostic and zero further
  native calls. For the universal entry let the probe succeed as it consumes the last second, so selection must check expiry.
- **Release evidence** add `test_native_first_use_healthy_transfer_beyond_sixty_seconds` for the admitted binding. Serve a
  valid fixture archive in periodically flushed blocks spanning at least 65 seconds inside a 120-second budget. Keep
  each inter-block delay well below 60 seconds. Assert chunk contents and completed server transfer, including timestamps
  of the first and last body bytes. Run this opt-in on a controlled lane at adoption, with a generous outer watchdog. The scaled
  prewarm test at `tests/test_verified_prewarm.py:293` exercises a different clock.

- On adoption update the fixed-limit sentence in `README.md`, the first-use instructions in `docs/packaging.md` and the
  Unreleased entry in `CHANGELOG.md`. Give units, default, unsupported-version error, recovery and the effect of eviction.

### Optional cache-only adoption — separate owner decision, outside D1

- Only after approval and an admitted global-registry cache-only primitive, offer `CHUNKER_GRAMMAR_CACHE_ONLY=1`. Unset
  or `0` permits ordinary acquisition. Reject other values before native I/O. On a miss, name the language and the verified
  command to run while online. Apply at every pack call including probe, metadata, worker retry and direct ABI fallback.
- In `tests/test_verified_prewarm.py` add `test_first_use_cache_only_after_eviction_makes_zero_connections`. With a
  reachable loopback mirror counting socket accepts, warm a private cache, then measure from just before a fresh child's
  lookup through child exit. Require the expected parsed node on a hit. For a miss, synchronize a second process to clean
  the cache after the warm listing and before the lookup. Start the measurement after setup traffic and before releasing
  the lookup barrier. Require the diagnostic, **zero new connections** in each window, and reap all children. Exercise a
  parser fallback with ordinary getters forbidden. Run this selector on a cache-only release with no deadline option.
  Document the offline setting and cache eviction in packaging and the changelog only after this test passes.

## Documentation impact

Publish the troubleshooting and first-use guide corrections independently. Only publish native settings and guarantees after the corresponding
real-binding tests pass. Keep the verified prewarm CLI/API contract, source-independent release-metadata verification and
size/hash rejection.

## Dependencies & order

1. Deliver the local recovery and documentation fixes on the current lock. Keep treesitter-chunker#357 open.
2. **[executive]** Record the [2026-12-02 form details](https://github.com/xberg-io/tree-sitter-language-pack/issues/233#issuecomment-7351563869)
   and [2026-12-03 reply](https://github.com/xberg-io/tree-sitter-language-pack/issues/233#issuecomment-7373020153)
   on treesitter-chunker#357. The reply names `AcquisitionTimeout` and `CacheMiss`. Verify how the admitted Python
   binding reports each failure before relying on either name. Step 3 applies to both newer versions.
3. **Accepted, unreleased or outside the supported pair:** [executive] record the upstream decision and wait for a wheel with
   the documented semantics. If a new dependency pair is required, qualify it separately, including the verified prewarm
   release/manifest/layout, wheel compatibility, platform fixtures and Boundary IR gates. Start the adapter against the
   admitted locked pair. An API promise, an arbitrary newer install, or a pin changed to satisfy a test cannot unblock it.
4. **Deadline available:** implement and verify that capability independently, including when both capabilities ship.
   **[executive]** Close D1 once verified prewarm and the native deadline pass EC-FOLLOWUP-2. A release offering only
   cache-only lookup leaves D1 open. If the owner approves the separate offline contract, verify that slice independently.
   The prewarm composition on the current lock is a separate public-contract choice below.
5. **Rejected or technically insufficient** (e.g. socket-read timeout, new independent registry only, or per-stage reset):
   [executive] link the decision and credit only the supported subcase above. Retain the current verified prewarm/default
   native behavior for the rest. No background native call left running, retry loop, cache-list heuristic, or automatic
   download on an offline miss.
6. The December 2026 technical response retired the no-answer checkpoint for 2027-01-05 17:00 UTC.
   Record the actual response. No January check is due under this contingency.
7. **[executive] At adoption**, attach the release URL, wheel version, command output, request transcript and approved
   platform/Windows preflight results to treesitter-chunker#357. Record any change to D1 or use of proxy evidence as a
   runner-stamped amendment to EC-FOLLOWUP-2 before relying on it.

## Verification

Run from an isolated implementation checkout with the locked Python 3.14 environment. Check headroom and use serial pytest,
one file at a time. For the current slice, the effective `automation.suite_command` is the first command below. For each
adopted capability append its named selectors from this section.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_verified_prewarm.py::test_abi_fallback_pack_timeout_names_artifact_and_recovery \
  tests/test_verified_prewarm.py::test_first_use_timeout_preserves_public_error_and_cli_recovery \
  tests/test_verified_prewarm.py::test_release_identity \
  tests/test_verified_prewarm.py::test_failed_acquisition_preserves_cache
# Native deadline adoption
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_verified_prewarm.py::test_first_use_budget_covers_native_acquisition \
  tests/test_verified_prewarm.py::test_real_first_use_expiry_recovers_via_reported_prewarm \
  'tests/test_verified_prewarm.py::test_first_use_budget_survives_nested_lookups[universal]' \
  'tests/test_verified_prewarm.py::test_first_use_budget_survives_nested_lookups[parallel-worker]' \
  tests/test_verified_prewarm.py::test_first_use_policy_reaches_probe_selection_and_abi_fallback
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_factory.py::TestParserFactory::test_parser_config_application
CHUNKER_RUN_SLOW_ACQUISITION=1 .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_verified_prewarm.py::test_native_first_use_healthy_transfer_beyond_sixty_seconds
# Optional cache-only adoption (independent)
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_verified_prewarm.py::test_first_use_cache_only_after_eviction_makes_zero_connections
# Code gates for the changed Python files
.venv/bin/ruff check chunker/_internal/language_pack.py chunker/_internal/factory.py chunker/grammar/registry.py chunker/parallel.py tests/test_verified_prewarm.py
.venv/bin/black --workers 1 --check chunker/_internal/language_pack.py chunker/_internal/factory.py chunker/grammar/registry.py chunker/parallel.py tests/test_verified_prewarm.py
.venv/bin/python scripts/mypy_gate.py
```

In the long test require the exact opt-in value `1` and otherwise deselect or skip that case. In controlled execution require
a passing result for the named node ID. A skip earns no release evidence. Run the CONTRIBUTING gates on admitted compute.
**[executive]** Run the prescribed Windows preflight for configuration/fallback changes at the candidate head. Use the current
pin assertions and existing Boundary IR goldens as the oracle on a separately admitted dependency change.

| Mutation in disposable source | Test that must fail |
| --- | --- |
| Restore raw pack error in the incompatible-grammar branch | `test_abi_fallback_pack_timeout_names_artifact_and_recovery`, missing command/artifact |
| Replace configured seconds with 60 | `test_first_use_budget_covers_native_acquisition`, short-budget transfer succeeds |
| Clamp configured seconds to at most 60 | `test_native_first_use_healthy_transfer_beyond_sixty_seconds`, cold parse fails |
| Treat a nonnumeric deadline as unset | `test_first_use_policy_reaches_probe_selection_and_abi_fallback`, invalid setting reaches the native getter |
| Give the selection a new full budget after the availability probe | `test_first_use_policy_reaches_probe_selection_and_abi_fallback`, second recorded budget |
| Remove the universal or worker outer scope separately | Corresponding `test_first_use_budget_survives_nested_lookups` parameter, budget restarts or post-expiry getter runs |
| Substitute parse milliseconds divided by 1000 for acquisition seconds | `test_first_use_policy_reaches_probe_selection_and_abi_fallback`, recorded budgets differ from fixed setting |
| Bypass the unsafe-language check in ABI fallback | COBOL case of `test_first_use_policy_reaches_probe_selection_and_abi_fallback`, native getter called |
| Publish recovery archive into a sibling private cache | `test_real_first_use_expiry_recovers_via_reported_prewarm`, original retry cannot parse offline |
| Add a best-effort HEAD to the mirror before returning the same cache-only hit or miss | `test_first_use_cache_only_after_eviction_makes_zero_connections`, accepted connection |
| Accept correct-size, wrong-SHA bytes | Existing `test_failed_acquisition_preserves_cache[digest]`, corrupt publication |

## Acceptance criteria

- [ ] Local recovery preserves the ABI failure type, gives an actionable artifact-specific command on expiry, and leaves
  unrelated errors distinguishable. Proven by the current-slice suite command. The four current guides point to verified
  prewarm for pack grammars and distinguish Python/JS wheel initialization.
- [ ] EC-FOLLOWUP-2 — native expiry and a healthy transfer beyond 60 seconds, one budget across nested lookups, independent
  parse settings, and recovery via the reported CLI into the original cache. The fresh offline retry returns the expected
  chunk after verified publication. A wrong SHA is rejected. Require the deadline adoption and prewarm integrity selectors.
- [ ] Optional, outside D1 — any strict offline claim requires the separate zero-connection hit/eviction gate on the
  adopted binding. Record its disposition separately.
- [ ] **[executive]** Close as implemented with the release and evidence attached. A rejection or elapsed checkpoint leaves
  the unmet requirement open unless the owner explicitly revises D1 and records closure as a scope decision.

## Owner decisions

- **Default.** retain D1 and ordinary native defaults. Add only opt-in settings for capabilities proven on the supported pack.
  This preserves callers' existing acquisition behavior. **Alternative.** explicitly narrow D1 to verified prewarm if
  propagation is declined. Consumers would still have to prewarm on a slow connection. Record that tradeoff and the revised
  closure reason.
- **Default.** Wait for a deadline inside the native getter. D1 stays open until the release qualifies. **Alternative.**
  On the current lock, when the deadline setting is present and the pack language is absent from `downloaded_languages()`,
  invoke `prewarm(deadline=<setting>)` once, then perform ordinary lookup. The warm bundle serves that lookup without a
  second download (`tests/test_verified_prewarm.py:509`). This adds a cold-path subprocess and prewarm's cache-custody
  checks. Eviction between listing, prewarm and lookup can still start a native 60-second download. **[owner]** Record
  acceptance of this weaker bound and its closure implications on treesitter-chunker#357 before offering it.
- **Default.** Keep strict offline lookup out of D1 and ship the verified prewarm workflow. **Alternative.** **[owner]**
  approve a separate public cache-only setting once the binding can guarantee zero network connections on a hit or miss.
