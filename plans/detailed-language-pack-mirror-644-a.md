# Detailed plan: build and acquire a verified language-pack mirror (treesitter-chunker#644, slice a)

Files owned: `scripts/language_pack_mirror.py` (new), `tests/test_language_pack_mirror.py` (new), `scripts/run_ci_smoke.py` and `scripts/run_platform_core.py` (one selector each).

Depends on: treesitter-chunker#654 lands first. No mirror publication or live upstream download is needed for this patch.

Conflicts with: treesitter-chunker#643 slice a and treesitter-chunker#69 in explicit selectors, treesitter-chunker#654 in the runner file. Append the selector without changing its measured runner.

## Task

**Outcome served:** the executive can produce all seven release assets from authenticated upstream data. A cold CI consumer can prove the mirror actually supplied a correctly routed manifest before following any archive URL.

Install the script and its offline tests first. Slice b connects it to acquisition in CI after publication.

## Research summary

The official fixture `tests/fixtures/prewarm/parsers-v1.20.0.json` has raw SHA-256 `bad1eec2b1406c9d1359d53991249e99940dbfc5f36fd1bc7070874ca5d86a0f`. After removing just archive URLs, `_entry` authenticates its remaining metadata against `chunker.prewarm._METADATA_SHA256`. All six archive sizes and digests are pinned. Rewriting all six URLs preserved this identity; changing a size failed with `Manifest metadata differs from the pinned release`. Total archive size is 135,136,114 bytes.

The verified transport prefers a valid cached manifest and archive. On a cold cache it follows the URL inside the selected manifest. A local two-source reproduction read the mirror manifest and an upstream archive and succeeded. An invalid cached manifest failed with zero source requests. Pointing the manifest environment variable at the mirror cannot by itself establish mirror-only acquisition.

The script is for CI. All code under `chunker/`, the public prewarm API, pins and native coordinator retain their existing contracts. `scripts/run_ci_smoke.py` selects tests explicitly with two workers. Platform core also uses an explicit list on all three OSes.

## Changes

### `scripts/language_pack_mirror.py` (create)

**Names and trust root**

- `mirror_tag()`, `mirror_base_url()`, `mirror_manifest_url()` derive the release at call time from `chunker.prewarm._RELEASE` and literal repository `Consiliency/treesitter-chunker`. The tag is `language-pack-mirror-v1.20.0`. The base is `https://github.com/Consiliency/treesitter-chunker/releases/download/<tag>`. Use the existing `prewarm_transport._RELEASE_URL` for upstream.
- Declare the 1.20.0 required keys independently of downloaded input: `linux-aarch64`, `linux-x86_64`, `macos-arm64`, `macos-x86_64`, `windows-aarch64`, `windows-x86_64`. The build works regardless of the builder's native key.
- `verified_entries(raw, identity)` first calls `_entry(raw, "linux-x86_64", identity)`, even on empty input. Parse with duplicate-key rejection; require exact set equality with those six keys. Authenticate every entry with `_entry`. Return the six URLs, sizes and SHA-256s. Reject a missing or additional key before any asset write. The metadata digest in the checked-in code is the trust root.

**Build**

- `build(out, *, base_url, source_url, identity=None)`: create `out` if absent; require it to be empty. Use the verified transport's bounded manifest reader and HTTP(S) redirect rules. Permit file sources for local fixtures under the same scheme rule as the existing downloader. Resolve production defaults at call time.
- After authenticating all entries, fetch `parsers-<key>.tar.zst` for each key via `_download` with the pinned size/digest. Use a private staging directory and clean incomplete work. Check archive size and digest even if a file of the expected length exists.
- `rewrite_manifest(raw, base_url)` changes only the six URL fields, to exactly `<base_url>/parsers-<key>.tar.zst`. Serialize to UTF-8, authenticate the rewritten bytes against all six keys again, and compare all six exact URLs. Publish `parsers.json` into the output **last**. Print asset names, lengths and SHA-256s. On failure there is no completed manifest. A successful build has exactly seven regular files.

**Acquire**

- `acquire(*, sources=None, attempts=3, deadline=90, backoff=(10, 30), prewarm=None, sleep=time.sleep)`: resolve ordinary defaults inside the call, ordered mirror then pinned upstream. The injected `prewarm` is a source-attempt callable receiving the actual configured label, manifest URL and deadline; its production implementation invokes the existing `chunker.prewarm.prewarm`. Keep this injectable boundary independent of the CLI default source list.
- Use a script-local, on-demand **manifest** adapter for the real mirror attempt. Give the verified worker a one-use loopback manifest URL. Only when it asks for a manifest, fetch the configured mirror URL once with `_source` and `_read_manifest`. On that immutable byte string authenticate all entries and require **every** archive URL to equal its expected canonical mirror release-asset URL. For local tests inject a fixed mirror base independent of the manifest being tested. On success return exactly the validated bytes to the worker. On mismatch return an error and retain the sanitized validation diagnostic. Never expose unchecked bytes or refetch the manifest between validation and consumption.
- The worker opens the validated archive URL directly and follows ordinary HTTPS GitHub asset redirects under the existing transport rules. It retains its cache lock, digest/size checks, staging and atomic publication. Restrict the adapter to loopback and the per-attempt route. Use an independently reapable helper for the adapter, bound readiness, request I/O and teardown to the attempt's monotonic deadline. Always close/reap it, including after cancellation. Bypass proxies only for the helper's loopback address.
- The worker checks cached metadata and archive first. On a valid hit the adapter sees no request and neither remote endpoint is opened. A corrupt cached manifest or an installed-version error also occurs before either source is contacted. Keep local validation diagnostics visible. On a normal upstream fallback use the pinned upstream manifest URL with the existing verified prewarm. Restore the caller's manifest variable and any temporary proxy bypass values on success, failure and timeout, including initially unset values. Run the CLI acquisition in one process per job.
- Report `verified bundle ready` on success, label attempts by **configured** source, and print a warning on failed mirror attempt followed by verified fallback. On a verified warm hit report cache reuse only with evidence (successful verification and zero source requests); an existing pathname alone does not establish reuse because damaged bytes can be repaired. Distinguish “fallback attempt succeeded” from a claim about which endpoint served bytes. Include attempts made and final sanitized diagnostic on terminal failure. Do not expose URL credentials or infer a cold cache or service outage from every `RuntimeError`.
- Retry ordinary acquisition at most three rounds (mirror, upstream in each round), sleeping 10 and 30 seconds between rounds. Each try includes the bounded verifier and adapter in its 90-second budget. Report local/integrity errors even if a subsequent attempt is made. Never continue to an unverified downloader.
- CLI: `build --out DIR [--base-url URL] [--source-url URL]`; `acquire [--mirror-only] [--deadline SECONDS]`. `--mirror-only` uses exactly one mirror attempt and never falls back. Its failure diagnostic names only the mirror attempt and its cause. Resolve `chunker.prewarm.prewarm` at call time for CLI tests. Use long options and safe diagnostics. Set a finite build I/O timeout.

### `tests/test_language_pack_mirror.py` (create)

Create tiny synthetic six-platform manifests, distinct short archive bodies and an independently computed URL-free digest. Use `tmp_path` under inherited scratch. For the native verified cache use the `cache_parent` convention from `tests/test_verified_prewarm.py`, including a private `LOCALAPPDATA` child when Windows requires it. Use two independent local HTTP sources with separate request ledgers, an unavailable response and optional normal redirect. Block external requests. The built-in real v1.20.0 fixture supplies an independent oracle for all six official entries.

| New test | Proof |
|---|---|
| `test_mirror_urls_name_the_canonical_repository_and_pinned_release` | Assert the literal repository and release URL, then substitute a new pinned release and check dynamic tag generation. |
| `test_rewritten_real_manifest_keeps_pinned_identity` | Compare every rewritten entry's exact URL, size and digest to the official fixture and code pin. |
| `test_build_rejects_a_manifest_that_differs_from_the_pin` | Cover changed digest, empty map, missing known key, extra key and duplicate field. Also use a synthetic digest matching an incomplete/extra-key map to exercise the independent inventory check. No archive request or output asset on these failures. |
| `test_build_verifies_every_archive_and_writes_the_manifest_last` | Build into a nonexistent directory, require exactly seven files with expected bytes. Reject a nonempty directory without clobbering it. Corrupt each platform archive in turn with same-length bytes. On failure there is no published manifest; observe the output during the last download to pin publication order. |
| `test_built_mirror_feeds_the_verified_prewarm` | Cold native cache, upstream unavailable. Serve the built manifest at the mirror with six canonical test URLs. Require requests for mirror manifest and native archive (including a redirect case), zero upstream requests and verified bytes at the native content-addressed path. |
| `test_mirror_only_rejects_foreign_archive_urls` | Give the mirror valid pinned metadata containing an original upstream archive URL. Parametrize the native and a different key. Under mirror-only expect failure after a single mirror manifest request, zero archive requests anywhere and zero upstream requests. Also test a lookalike host/path and a second manifest response that changes after the first read. A successful attempt must read the manifest exactly once. |
| `test_failed_mirror_falls_back_only_in_normal_mode` | Cold native cache, mirror 404, upstream available. Assert exact ordered source request lists, verified fallback bytes and warning with the failed attempt. |
| `test_acquire_tries_mirror_then_upstream_each_round` | Call `acquire(prewarm=fake, sleep=spy)` **without sources**. Compare the observed URLs to independently written canonical mirror and upstream URLs for v1.20.0. Fail three tries, succeed on the fourth: M,U,M,U and one 10-second sleep. Verify restoration for initially set and unset environments, including real adapter failure. |
| `test_acquire_fails_closed_after_three_rounds` | Six calls, sleeps [10, 30], nonzero exit including attempted labels and final sanitized cause. |
| `test_mirror_only_never_asks_upstream` | Patch the runtime prewarm entry point with a failing fake, invoke `main(["acquire", "--mirror-only"])`; assert one attempt, mirror-only diagnostic and zero fallback. |
| `test_verified_cache_hit_and_invalid_cache_make_no_source_requests` | With endpoints unavailable, reuse a valid verified cache and expect cache reporting. Corrupt the cached manifest, reset ledgers, require a local verification error and zero endpoint requests. Exercise a wrong installed version and a damaged archive separately so neither is called a verified hit. |
| `test_blocked_manifest_adapter_is_reaped_on_deadline` | Stall a local response; require the attempt to time out, reap its child/helper and restore env/cache integrity. Use readiness events and a generous outer cleanup timeout. |

### `scripts/run_ci_smoke.py` and `scripts/run_platform_core.py` (modify)

Append `tests/test_language_pack_mirror.py` to `CI_SMOKE_TESTS` and `COMMON_TESTS`. This exercises the default fallback oracle on ordinary PRs and native cache behavior on Windows/macOS. Use synthetic local sources and isolated caches so these tests can run in the treesitter-chunker#643 hermetic selection. Keep the existing smoke worker cap and platform runner shape.

## Documentation impact

The CLI provides help in this slice. The operational refresh procedure and contributor-facing CI behavior land in slice b with workflow adoption.

## Dependencies & order

1. After treesitter-chunker#654, land this slice alongside treesitter-chunker#643 slices a/b. No release action or workflow acquisition change occurs in this PR.
2. [owner] Before any public upload, confirm redistribution terms and applicable attribution for the release and bundled grammars. [executive] Once this slice is merged and approval recorded, use slice b's publication and read-back procedure. Only then may slice b adopt the mirror. Land treesitter-chunker#643 slice c last.

## Verification

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_language_pack_mirror.py`

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_verified_prewarm.py
.venv/bin/ruff check scripts/language_pack_mirror.py scripts/run_ci_smoke.py scripts/run_platform_core.py tests/test_language_pack_mirror.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check scripts/language_pack_mirror.py scripts/run_ci_smoke.py scripts/run_platform_core.py tests/test_language_pack_mirror.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

| Mutation | Required failure |
|---|---|
| M1: set a rewritten size to 0 | Real-fixture identity check fails. |
| M2: substitute an unchecked copy for `_download` | Corrupt same-size archive test fails. |
| M3: write the output manifest before the last download | Last-download observation fails. |
| Drive both verification loops from input keys only | Empty/incomplete/extra-map test accepts a bad release. |
| M4: swap normal default source order | Sources-omitted four-attempt test fails. |
| M5: leak the temporary manifest override | Environment restoration assertion fails. |
| Validate just the native URL or just its digest | Foreign URL test for the other key or the native key fails. Hand the original remote manifest URL to the verifier after separate prevalidation and the changing-response request count fails. |
| Add upstream fallback in mirror-only mode | CLI and two-ledger tests see an extra try/request. |
| Credit the first source on every success or say both sources are down on every failure | Warm, invalid-cache and mirror-only diagnostic tests fail. |

## Acceptance criteria

- [ ] The suite command verifies complete inventory, all six archives, manifest-last publication and real local warm/cold/fallback paths, with the required mutations failing independently.
- [ ] The two request ledgers prove which initial release URLs were consulted, including the wrong-URL case with **zero upstream contact**. Actual archive bytes match the independent oracle and the default source order is tested on normal PRs.
- [ ] Native Linux, macOS and Windows platform runs include the new tests. Existing verified prewarm tests and worker caps are preserved.

## Owner decisions

- **Redistribution.** Default to public release assets only after the owner verifies permission to redistribute the bundled binaries, any grammar-specific notices, and required attribution. Link the versioned upstream release and applicable licence(s) in the release notes. Without clearance, pause public upload. A permitted private CI store would require access controls and leave fork PRs using upstream. Slice b records the hosting, audience and retention decisions.

Use a reference in this slice's PR. Only slice b closes the issue:

Closes Consiliency/treesitter-chunker#644
