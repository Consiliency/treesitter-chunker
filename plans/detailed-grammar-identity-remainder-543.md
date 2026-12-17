# Detailed plan: Bind the pack cache identity to the selected parser image (treesitter-chunker#543)

## Task

**Outcome served:** A repeated extraction can reuse chunks from the same grammar build. Changing the selected build forces
fresh extraction, including for aliases and already-loaded languages.

Files owned: now — `tests/test_parallel_cache_identity.py`. Adoption also uses `chunker/_internal/language_pack.py`, `chunker/_internal/registry.py`, `tests/test_verified_prewarm.py` (native error injections), `docs/performance-guide.md`, `CHANGELOG.md`.

Depends on: ADMIT SL-reg (treesitter-chunker#558) and treesitter-chunker#814 have landed. Publishing pack identities requires an admitted release that binds the selected image to the returned language handle. The BAML companion comes from this repository's `packages/baml-grammar` and releases separately (0.1.0 on PyPI). Local library cases have separate platform requirements in step 7.

Conflicts with: treesitter-chunker#357 shares the pack adapter, timeout injections in `tests/test_verified_prewarm.py`, performance guide and changelog. Serialize those edits. Use one writer for the loader/registry. Coordinate cold-pack tests with treesitter-chunker#643. treesitter-chunker#536 affects a possible companion wheel release and treesitter-chunker#623 affects native Windows validation.

## Research summary

`$PROBES` below is the private planning evidence folder. Those probe commands are historical evidence; implementation does not need them.

At main `6d169ec5`, loaders return a `(Language, source)` pair, and `_select` validates the parser and publishes metadata
under a lock (`chunker/_internal/registry.py:103`, `chunker/_internal/registry.py:591`).
treesitter-chunker#814 already proved positive cache reuse and build isolation for eligible private compiled images, including
the C# alias (`tests/test_registry_admission_contract.py:798`).
The native pack binding returns a bare language, and a BAML 0.1.0 capsule also carries no build digest
(`chunker/_internal/registry.py:930`, `chunker/_internal/registry.py:975`, `packages/baml-grammar/src/binding.c`).
`chunk_cache_identity` already uses the metadata's source and bypasses unidentified grammars
(`chunker/_internal/cache.py:182`).
As of 2026-12-16, [xberg-io/tree-sitter-language-pack#234](https://github.com/xberg-io/tree-sitter-language-pack/issues/234)
is closed as completed through [xberg-io/tree-sitter-language-pack#250](https://github.com/xberg-io/tree-sitter-language-pack/pull/250).
The feature-form details were supplied on 2026-12-02. The
[PyPI 2.2.0 wheel](https://pypi.org/project/tree-sitter-language-pack/2.2.0/#files) declares
`language_source(name: str) -> GrammarSource` and `Pack.language_source(self, name: str) -> GrammarSource`.
The embedded metadata records patched grammar sources and queries through `source_hash` and `queries_hash`.
A name-based source record can be shared by different binary builds and supplies no digest bound to the image behind
a retained language handle. Keep the bypass for unproven selections and require the two-image control before publishing
selected-image identities.

The supported pair is Tree-sitter `>=0.26,<0.27` and language-pack `>=1.20,<1.21`. The locked
[PyPI 1.20.0 wheel](https://pypi.org/project/tree-sitter-language-pack/1.20.0/#files) lacks the source interface.
The 2.2.0 release falls outside the supported pack range. The observations cover static wrapper and stub inspection
of one published Linux x86-64 wheel per release. Runtime semantics and other platforms remain unverified.

**Reproduction.** The saved probe reads the installed Rust image, prepares two private mode-0700 pack caches, forbids remote
downloads with a local manifest URI, and starts one locked interpreter per build. It prints the ABI, node count, parsed node
type, SHA-256 prefix of fixture bytes, selected source and chunk-cache identity.

```bash
PYTHONPATH=. .venv/bin/python -B $PROBES/357/selected_rust.py
```

```text
14 355 function_item fe0ef376 None None
14 355 function_demo b5bcb9cc None None
```

An initial 0775 cache directory was refused by the pack. The recorded run uses umask 077. The two prefixes distinguish the
fixtures. Use all 32 digest bytes in a production identity. A repo-only reproduction is
`tests/test_parallel_cache_identity.py::test_pack_cache_with_different_rust_images_stays_unidentified` on Linux with Rust
prewarmed.

A second Linux probe replaced the file by rename while A was loaded. The retained parser and a *new* global lookup both parsed
with A while the path contained B.

```bash
.venv/bin/python -B $PROBES/357/reuse.py
```

```text
function_item b5bcb9cc
function_item b5bcb9cc
```

Through chunker's own registries, `PYTHONPATH=. .venv/bin/python -B $PROBES/357-fold/held_handle_proto.py`
gave `function_item` for retained A and the second registry, and `function_demo` in the fresh B process. Each reported
source `None`. The worker produced `function_item` with cache reads and writes forbidden.

| Selection on 8.0.0 | What the current code can establish |
| --- | --- |
| Official Python/JavaScript or their supported custom overrides | Existing `official:tree-sitter-<name>@<version>` or `custom:sha256:<digest>`. Preserve the published behavior for these languages. |
| Pinned private local image on Linux or macOS | Digest of admitted bytes when the export and returned table belong to that image and declared dependencies qualify. A real two-build test already proves stale chunks are missed. |
| Other local libraries | In-place wheel/combined loads may reuse an old mapping of the same path. PE/Windows ownership, external dependencies, unreadable image metadata, and macOS universal slices can be ambiguous. See `chunker/_internal/registry.py:279`, `chunker/_internal/registry.py:313`, `chunker/_internal/registry.py:583` and `docs/development/cache-transaction-contract.md:1313`. |
| Pack | ABI, node count, pack distribution/version, manifest or enclosing bundle do not identify which extracted parser image a process reused. The receipt must follow the result across alias resolution and a cache replacement. [Upstream request and two-image evidence](https://github.com/xberg-io/tree-sitter-language-pack/issues/234) |
| BAML companion | `pyproject.toml:68` pins the distribution. Its imported extension supplies a capsule. Its version, source pin and on-disk RECORD cannot distinguish a rebuilt or already-mapped native image by themselves. |

## Changes

### Available now on 1.20.0 — document held-handle behavior in a regression test

- In `tests/test_parallel_cache_identity.py` add `test_held_pack_language_keeps_identity_across_cache_replacement`.
  Today's Rust regression starts two fresh processes. The new test replaces a private cache file while a parser is live.
- Use `_compile_probe_fixture` at `tests/test_compiled_grammar_analysis_contract.py:44` and its vendored parser directory
  (`SOURCE`, line 36). Reuse the two C# node labels and source in `tests/test_registry_admission_contract.py:804`.
  Build a pair for the pack's C# export. On the locked Linux pack, name `csharp` resolves to `libtree_sitter_c_sharp.so`
  exporting `tree_sitter_c_sharp`. The compiled fixture pair produced `class_declaration` from the held and second
  registry selections, and `struct_declaration` from a fresh interpreter after replacement on Linux.
  Install the images only in the private pack cache using the native platform suffix.
  Leave chunker grammar directories and trust pins empty. Point the manifest at a missing private file to make accidental
  acquisition fail. The expected digests come from fixture bytes saved **before** publication. Verify the same ABI/node count
  and distinguish the two parses by their named node type.
- On POSIX run the entire held-handle sequence in one fresh child. Pack configuration and loaded grammars persist for the
  process lifetime. Select A, retain parser and registry, then atomically rename B over its file. Assert the path hashes to B.
  Parse with retained A and with a second chunker registry using the same native global state. Assert both emit A's node
  on 1.20. In a separate fresh interpreter require B's node. Assert all three selections lack `grammar_source` and cache
  identity. Forbid worker reads and writes. On Windows use separate private roots and fresh processes for the A/B controls.
  This adds the observed supplier reuse behavior. The existing two-image Rust regression already detects a fabricated version identity.

### After upstream adoption — selected-image receipts and chunk-cache isolation

#### `tests/test_parallel_cache_identity.py`

- Record each fixture's expected eligibility from the admitted provider's documented loading rules **before lookup**. Use
  that expectation in the held-handle case, both existing Rust cases and the positive path below. Hand-installed fixtures
  may be ineligible even when release images qualify. Require two independently hashed, known-eligible builds with
  observably different parses for the positive gate. If no such pair is available, record the gate as blocked. For an
  ineligible fixture require absent source and no cache access, even with a partial provider. Never use the returned receipt
  or a skip to select the expected outcome.
- Repeat the unwrapped real-provider held-handle test. Retained A must still parse as A. A subsequent lookup may reuse A
  or select B. Match the metadata to the fixture identified by its parsed node and known eligibility. The fresh B control
  must parse as B. Keep separate-process Windows controls.
- Add POSIX `test_pack_receipt_survives_replacement_before_publication` in a fresh helper process. Wrap the **actual**
  native selection once for publication: call it with eligible A visible, keep the returned result/receipt (or immutable
  handle), atomically rename B over A's path, and only then return that original result to chunker. Use a direct selecting
  metadata lookup in a fresh registry so no preliminary factory probe consumes the hook. Require the hook ran, independently
  hash the visible file to B, parse A's node with the committed grammar, and require public `grammar_source` exactly
  `pack:sha256:<full A digest>`. This forces replacement before publication even on a provider that would reload B on
  the next lookup.
- **Positive path after adoption:** add `test_pack_selected_image_controls_persisted_chunks`. Use one shared chunk cache, one
  source path with identical bytes, one-worker `ParallelChunker("c_sharp", ...)` and two private pack roots. Seed chunks from
  A, open a fresh worker on A and make `_chunk_file_snapshot` fail if called: a warm read must return A. In a B process
  require a cache miss *before* writing, then B-specific chunks equal to fresh uncached extraction. Repeat a warm B read with
  extraction forbidden. Assert public `get_language_info("c_sharp")` and `get_language_info("csharp")` both identify the
  selected C# parser.
- **Unknown receipts:** add `test_missing_pack_digest_bypasses_seeded_entries`. Through the adapter return a real compatible
  language and absent/malformed evidence. Seed an identified row for the same file, then forbid the worker's `_lookup` and
  `_store`. Two calls must still produce the fresh parser's chunks, leave the row intact and expose no `grammar_source`.
  Include invalid hex/length, a failed eligibility probe and an attempt to alter a caller-owned metadata snapshot. Add the
  incompatible-local case with a real compatible fallback parser: assert its expected parse result and forbid both cache
  operations when no receipt binds the parser that performed the extraction.
- Preserve `test_grammar_without_identity_is_never_served_from_cache` and the BAML negative control from
  `test_unidentified_provider_bypasses_worker_cache`. Update that test's Rust case and the child assertions in
  `test_pack_cache_with_different_rust_images_stays_unidentified` (`scripts/run_platform_core.py:17` runs this file).
  Keep both real Rust images and their distinct syntax. For eligible selections require matching full fixture SHA-256 and
  parse, and no reuse of chunks across differing builds in a shared cache. Keep 1.20, documented ineligible fixtures and an
  explicit unavailable-receipt parameter on the zero-read/zero-write path.

#### `chunker/_internal/language_pack.py`

- Add `load_pack_grammar(name: str) -> tuple[Language, str | None] | None`. Call the released global-registry loader
  once for each ordinary pack selection. Accept an atomic result pair
  or a documented query on an immutable result handle. A second name lookup, filesystem scan, or cache directory snapshot
  cannot bind evidence to this result.
- Map the specified upstream SHA-256 representation to exactly 64 lowercase hexadecimal digits. Format `pack:sha256:<hex>`
  only when the provider binds it to the parser image producing the language. A digest of a wrapper whose grammar table comes
  from another library, an ambiguous container slice, a bundle checksum, a version or an unrelated handle is insufficient. On
  missing/invalid evidence return the **same successfully loaded language** with source `None`.
- `get_language_from_pack(name)` unwraps the pair when present and returns `None` on a miss. This also preserves
  `LanguagePackProvider.get_language`. For Python/JS the shared loader uses the existing wheel branch, returning
  `(language, None)` on success. The registry formats the official source. Preserve wheel failure behavior, the adapter's
  COBOL exclusion and ordinary pack timeout/miss diagnostics. If treesitter-chunker#357 lands first, acquire once through
  its policy-aware call and use the receipt from that call.

#### `chunker/_internal/registry.py`

- In `_try_load_from_language_pack`, continue using the existing official-wheel path for Python/JS, including its source
  formatting and `get_language_from_pack` test seam. For the remaining pack languages call `load_pack_grammar` and forward the pair without
  reconstructing an identity. Retain the thread-local acquisition failure handling.
- Publish the source alongside the compatible grammar only in `_select`. Keep discarded `has_language` probes and
  discovery placeholders from overwriting committed metadata. Keep the per-language lock and defensive copies for readers.
- The factory's direct incompatible-ABI recovery can return a parser different from the registry's rejected language
  (`chunker/_internal/factory.py:219`). Retain its cache bypass unless the registry can publish evidence for the actual
  replacement parser. Do not label it from the failed selection. Count this path in the residual ownership table at closure.
- No change to ASTCache queries, SQLite schema, configuration fingerprint, chunk identities for Python/JS, Boundary IR
  serialization, scope facts or parser pins. The cache already incorporates `grammar_source` in its payload
  (`chunker/_internal/cache.py:193`).

#### `tests/test_verified_prewarm.py`

- In `test_first_use_timeout_preserves_public_error_and_cli_recovery`, inject expiry and HTTP 503 at the actual native
  selection call used by the adapter. Keep `pack.get_language` as the seam if the binding extends it in place. Match the
  admitted signature/error type, assert each injection ran on the TypeScript request, and retain the fresh registry, public
  diagnostics, recovery command and 503 control. Coordinate with treesitter-chunker#357 whichever lands first.

#### `docs/performance-guide.md`

- After positive evidence, update the provider list at line 130 to distinguish identified pack results, optional/missing
  digests, eligible local images, and the still-unidentified BAML/in-place/platform cases.

#### `CHANGELOG.md`

- At adoption create `## [Unreleased]` above the latest release heading if absent. Add the consumer-visible cache change there.

## Documentation impact

The current guide describes the current bypass correctly. The held-handle test alone needs no public contract change. On
adoption include an example source string and explain which operations still parse every time. Version-only, pathname and
whole-bundle identities would mislead users of a shared chunk cache.

## Dependencies & order

1. Land the local held-handle test on the current lock. Preserve the compiled positive, private-digest ownership/dependency
   checks and the BAML negative case. There is no safe pack identity to publish on 1.20.0.
2. **[executive]** Record the [2026-12-02 form details](https://github.com/xberg-io/tree-sitter-language-pack/issues/234#issuecomment-7351564467)
   and the upstream decision on treesitter-chunker#543. The issue body retains the two-image example.
   Step 4 applies to the inspected 2.2.0 interface. The closed request covers source identity and leaves selected-image
   identity unresolved. Keep the pack bypass and leave treesitter-chunker#543 open. A future provider must bind the
   image digest to the returned language and cover alias, reuse, cache eviction and unknown origin. Only the owner
   can narrow the guarantee under D-543-1 or authorize a new upstream request.
3. **Accepted:** [executive] record the reply, tagged wheel, actual function signature, digest format and guarantee for
   retained handles. A proposed or merged API awaits publication. If the wheel needs another parser pairing, admit it in a
   separate compatibility change through the existing pin, prewarm-integrity and Boundary IR review. On the admitted lock, run
   the adapter and real-provider tests above. Two distinct identified fixture builds must be possible: use documented fixture
   loading, or two eligible verified provider images with independently recorded hashes. Allow missing evidence for other
   individual results.
4. **Partial or weaker API:** publish only receipts that identify the selected result. If it only supplies a
   manifest/path/version or a name-based query that can resolve a newer selection, keep the pack bypass. If it only covers
   some providers or cache states, record that exact subset and exercise both positive and bypass tests. An instance-local
   registry with different cache or alias semantics requires separate adoption evidence.
5. **Rejected:** [executive] record the rationale, current admitted version, two-build evidence and continued
   zero-read/zero-write policy on treesitter-chunker#543. Keep the pack portion open as blocked unless the owner explicitly
   changes scope. No alternative path/hash heuristic or vendored fork is required.
6. The December 2026 technical response retired the no-answer checkpoint for 2027-01-05 17:00 UTC.
   Record the actual response. No January check is due under this contingency.
7. **Local providers independent of that date:** [executive] retain explicit residuals on treesitter-chunker#543 or link
   separately owned work. A companion change can be designed here: a future wheel needs a build identity bound to the actual
   loaded capsule, demonstrated with two same-version/different-parser builds and old-handle reuse. Coordinate companion
   publication/qualification with treesitter-chunker#536 before consuming it. For in-place wheel/combined loads, first prove
   custody of the exact mapped image (e.g. a separately qualified immutable private load). For PE, universal slices and
   dependency-supplied data, prove the selected image/slice and contributing dependencies with a positive and collision
   fixture for each. Until such work lands, retain the shipped bypass. None of these providers gains evidence from a pack API.
8. **[executive] At merge/release:** attach the qualified tag and wheel, matching digests and parse outputs, warm/cold worker
   results, mutation failures and the per-provider disposition to the downstream issue. For a narrowed goal, record the owner
   decision and a runner-stamped amendment to the issue's acceptance contract before closing on the narrower evidence.

## Verification

Use the locked Python 3.14 environment, headroom checks and serial pytest. Implementation needs the existing native-fixture
compiler. The first command is the effective `automation.suite_command` for the current slice. At adoption repeat it and
run all adoption selectors below. Run each file separately and review any skips against the platform being claimed. For existing tests
requiring official Rust or the optional companion, use the verified private pack cache and the locked all-extras installation.

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_parallel_cache_identity.py::test_held_pack_language_keeps_identity_across_cache_replacement
# Adoption gates
.venv/bin/python -m pytest -q -p no:cacheprovider \
  tests/test_parallel_cache_identity.py::test_pack_selected_image_controls_persisted_chunks \
  tests/test_parallel_cache_identity.py::test_pack_receipt_survives_replacement_before_publication \
  tests/test_parallel_cache_identity.py::test_pack_cache_with_different_rust_images_stays_unidentified \
  tests/test_parallel_cache_identity.py::test_missing_pack_digest_bypasses_seeded_entries \
  tests/test_parallel_cache_identity.py::test_unidentified_provider_bypasses_worker_cache \
  tests/test_parallel_cache_identity.py::test_grammar_without_identity_is_never_served_from_cache
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_verified_prewarm.py::test_first_use_timeout_preserves_public_error_and_cli_recovery
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_registry_admission_contract.py -k 'admitted_build_cache_reuses or unlisted_selection_survives or dependency_owned_grammar or linked_data or unknown_image_provenance'
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_registry_fallback.py -k local_construction_failure
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_language_pack.py -k 492_unicode_grammar_bytes
.venv/bin/ruff check chunker/_internal/language_pack.py chunker/_internal/registry.py tests/test_parallel_cache_identity.py tests/test_verified_prewarm.py
.venv/bin/black --workers 1 --check chunker/_internal/language_pack.py chunker/_internal/registry.py tests/test_parallel_cache_identity.py tests/test_verified_prewarm.py
.venv/bin/python scripts/mypy_gate.py
```

Run the existing Boundary IR determinism and snapshot gates on the admitted pair, with the CONTRIBUTING gates on admitted
compute. Preserve the exact pin assertions and goldens. **[executive]** Obtain the prescribed Windows preflight for
fallback/loader changes. Record any blocked DLL load as missing Windows evidence.

| Mutation in disposable source | Test that must fail |
| --- | --- |
| On 1.20 publish the installed pack version for any real language | Existing two-image Rust regression and `test_held_pack_language_keeps_identity_across_cache_replacement`, unsupported source published |
| Drop the proven pack source before `_select` | `test_pack_selected_image_controls_persisted_chunks`, no persisted warm A hit |
| Use the same pack-version source for both images | `test_pack_selected_image_controls_persisted_chunks`, B reads A's row |
| Hash the current cache file after native selection or on metadata access | `test_pack_receipt_survives_replacement_before_publication`, A's public source fails exact equality with `pack:sha256:<A>` because the adapter read B |
| Lose the timeout translation on the receipt getter | `test_first_use_timeout_preserves_public_error_and_cli_recovery`, injected expiry loses the artifact or recovery command |
| Manufacture a source for an absent or malformed receipt | `test_missing_pack_digest_bypasses_seeded_entries`, forbidden cache access or nonempty source |
| Assign the rejected local candidate's source to ABI fallback | ABI-fallback parameter of `test_missing_pack_digest_bypasses_seeded_entries`, unexpected cache access |

## Acceptance criteria

- [ ] On POSIX/1.20, the held parser and second registry parse A while the visible file hashes to B. A fresh child parses B.
  All three lack a source and cache identity, and the worker bypasses reads and writes. The held-handle command records
  this supplier behavior. The pack-version mutation also fails the existing Rust regression.
- [ ] On a qualified provider, independently hashed identified A and B produce the expected distinct syntax and exact
  metadata. A warm A read avoids extraction. B misses A and later hits B. Proven by
  `test_pack_selected_image_controls_persisted_chunks` and the held-handle command. The replacement-before-publication
  test must kill the path-hash mutation and the persisted-chunks test must kill the drop-source mutation.
- [ ] Malformed, absent and mismatched-provider evidence leaves ordinary parsing available while bypassing both cache
  operations. Existing official/custom identities remain correct. Proven by the negative, admission, fallback and Unicode
  selectors, including the existing two-image Rust gate with expectations set before lookup. The timeout/503 selector
  exercises the admitted loader and preserves public recovery.
- [ ] **[executive]** Close as fully implemented only when pack, compiled/in-place, companion and parser-fallback paths each
  have selected-image evidence plus build-change isolation on the claimed platforms. A successful pack adoption closes only
  its portion while other providers bypass. To close with exceptions, link their dispositions and the owner's explicit scope
  decision.

## Owner decisions

- **Default.** keep the published bypass for every unproven provider and leave the all-language issue open. This trades repeat
  extraction for correct results. **Alternative.** accept a narrower public guarantee covering only providers that can supply
  reliable evidence, close the narrowed issue explicitly, and track the named exceptions. Both choices retain the
  no-read/no-write behavior for unidentified selections.
- **BAML default.** Keep the companion on the bypass until a build identity follows its loaded capsule (step 7).
  This preserves isolation across same-version rebuilds. **Alternative.** Publish
  `companion:treesitter-chunker-baml-grammar@0.1.0` at selection, using the distribution/version rule already used for
  official Python/JS. BAML becomes cacheable on the current lock and meets the issue's companion distribution/version
  request. A same-version rebuild could serve chunks from the previous build. **[owner]** Record acceptance of that
  exception to byte-change isolation before revising the BAML worker control, guide and acceptance contract.
