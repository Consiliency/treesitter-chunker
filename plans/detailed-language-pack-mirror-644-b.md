# Detailed plan: use the published verified mirror in CI (treesitter-chunker#644, slice b)

Files owned: `.github/workflows/ci.yml`, `.github/workflows/language-pack-cache.yml`, `tests/test_ci_scope_policy.py`, `docs/development/cache-transaction-contract.md`, `docs/development/RELEASE_CHECKLIST.md`, `CONTRIBUTING.md`, `CHANGELOG.md`.

Depends on: treesitter-chunker#654 lands first, then treesitter-chunker#644 slice a merged, owner redistribution clearance, and executive publication/read-back of the pinned release. Require `gh release view language-pack-mirror-v1.20.0 --repo Consiliency/treesitter-chunker` to succeed before enabling the workflows.

Conflicts with: treesitter-chunker#643 slice c and treesitter-chunker#590 in the cache contract, treesitter-chunker#566 and treesitter-chunker#666 in CI/checklist, treesitter-chunker#666 and treesitter-chunker#657 in CI policy. Coordinate other contributor edits with treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#594, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#654, treesitter-chunker#657 and treesitter-chunker#666. Reconcile adjacent Unreleased entries.

## Task

**Outcome served:** CI with an evicted parser cache can use a repository-owned release without a token, check the bytes against the existing upstream identity pin, and fall back to the pinned upstream release if necessary. A separate genuinely cold check detects a broken mirror.

## Research summary

On the 8.0.0 source base, the CI `test` and `platform` jobs and the cache workflow's `warm` job restore native cache paths, retry upstream, then verify exact hits offline. Their policy test compares five named steps across the latter two jobs. The November 9 outage affected the upstream GitHub release. Two repositories on the same hosting service still share service-wide availability.

The pinned manifest authenticates 135,136,114 bytes across six archives while excluding archive URLs from its metadata hash. Slice a checks exact canonical release URLs and feeds those same validated bytes to the verified transport. On a genuine warm hit it need not open either endpoint. The upstream-only release validation and public parser defaults serve a different contract.

## Changes

### `.github/workflows/ci.yml` (modify)

- In jobs `test` and `platform`, update the comment above `Check language pack cache path`: verify restored manifest/archive each time; a cold cache tries mirror then upstream. Keep the existing native path checks, OS/arch cache keys, restore prefixes and conditional save.
- Immediately after `Restore language pack` add `Acquire verified language pack`, shell Bash, no condition or step env, running exactly `uv run --locked --all-extras python scripts/language_pack_mirror.py acquire`.
- Replace the old retry heredoc in `Prefetch language pack` with the existing whole-pack extraction using `prefetch(list(get_args(SupportedLanguage)))`. Always run it after verified acquisition. Give this step only the offline proxy settings: `HTTPS_PROXY`, `HTTP_PROXY`, `ALL_PROXY` all `http://127.0.0.1:9`, `NO_PROXY` empty. Update the output to describe verified offline extraction on either a hit or a miss. Remove the redundant `Verify exact language pack hit offline` step. Preserve fatal failures.
- In `platform` only, after `Save language pack`, add `Check language pack mirror cold`. Use `if: github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'`, `shell: bash`, and step-local `TREE_SITTER_LANGUAGE_PACK_CACHE_DIR: ${{ steps.pack-path.outputs.cache-root }}-mirror-check`. The run block below requires that path to be new or empty before invoking `--mirror-only`. A stale cache must never turn a scheduled mirror check green. The sibling cache stays outside the normal restore/save path and within the supported Windows profile.

```bash
uv run --locked --all-extras python - <<'PY'
import os
from pathlib import Path

root = Path(os.environ["TREE_SITTER_LANGUAGE_PACK_CACHE_DIR"])
if root.is_symlink() or (root.exists() and (not root.is_dir() or any(root.iterdir()))):
    raise SystemExit("cold mirror check requires an empty dedicated cache")
PY
uv run --locked --all-extras python scripts/language_pack_mirror.py acquire --mirror-only
```

- Keep the CI job/fork permissions, independent nightly failure issue and existing platform/coverage steps. The canonical repo is literal inside the script. Keep manifest URL overrides out of workflow/job/step env, including the full-suite environment. Release validation still exercises upstream.

### `.github/workflows/language-pack-cache.yml` (modify)

- Apply the same comment, acquire, offline prefetch, save and cold-check recipe to job `warm`. The cold step runs on dispatch here; the normal push warmer still acquires and extracts. Keep the shared step bodies byte-for-byte consistent after YAML parsing.
- Append `scripts/language_pack_mirror.py` to `on.push.paths`. Retain the existing uv lock, project config and workflow paths. Keep the three-OS matrix, existing budgets and `cancel-in-progress: false`.

### `tests/test_ci_scope_policy.py` (modify)

- `test_cache_recipe_and_event_scope`: extend the exact push list and compare the six named steps in order: check path, restore, acquire, offline prefetch, save, cold check. Compare entire step dictionaries for `platform` and `warm`. Retain current matrix/event/concurrency and forbidden-work assertions.
- Add `test_language_pack_acquisition_is_verified_and_token_free`. Check the exact acquire invocation, absence of a condition/env, placement before unconditional offline extraction with all four proxy values, and no legacy verification step in all three jobs. Reject secrets/tokens in acquisition and any workflow-wide, job-level or step-level `TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL`. The existing nightly issue job can still use its own token.
- Assert cold checks only in `platform` and `warm`, exact trigger expression, private sibling cache root, empty-directory precondition and exact `acquire --mirror-only`. Keep production acquisition on normal PR code lanes and cold checks out of ordinary PRs. Exercise the extracted empty-directory guard on temporary empty and nonempty directories so text alone cannot satisfy it.

## Documentation impact

- `docs/development/cache-transaction-contract.md`: replace the paragraph beginning “Both CI workflows restore...” with the verified cache → mirror → pinned upstream sequence, fatal terminal status with diagnostic, and offline whole-pack extraction. Distinguish archive verification from rechecking previously extracted libraries. Preserve the network inventory until treesitter-chunker#643 slice c moves it. Add `### Language-pack mirror (treesitter-chunker#644)` covering the seven assets, release tag, trust root, anonymous fork reads, same-host outage limit, cold probe and refresh procedure below.
- `docs/development/RELEASE_CHECKLIST.md` and `CONTRIBUTING.md`: update the existing matching cache sentences in both guides: “A cold cache tries the repository mirror first and the pinned upstream release second.” Link the refresh procedure from the checklist.
- `CHANGELOG.md`: record verified CI acquisition under Unreleased. The public `docs/packaging.md` keeps the supported user-facing upstream path.

### Publication and refresh procedure to document

1. For a version bump, update the dependency constraint in `pyproject.toml` as needed, `uv.lock`, the exact installed parser-stack assertion in `.github/workflows/ci.yml`, `chunker/prewarm.py` release and metadata digest, and `chunker/_internal/prewarm_transport.py` release URL. Refresh the independent six-key inventory if upstream changed it, the versioned fixture under `tests/fixtures/prewarm/`, its raw SHA-256 check, version/cache-layout expectations in `tests/test_verified_prewarm.py`, and the canonical URL expectations in slice a's tests. Compare upstream manifest identity with a fresh native manifest from the pinned wheel; inspect the platform inventory and each upstream archive digest. Do this only for a genuine reviewed release update.
2. Run the pin fixture tests, slice a's tests and the CI installed-version check **on the bump SHA before publication**. Record both identity derivations. For initial 1.20.0 publication the current pins already apply.
3. [owner] Once the inputs are pinned and before uploading, confirm redistribution rights for the upstream binaries and bundled grammar notices. Supply the versioned upstream release link, applicable licence links and any required attribution/notice text. If public redistribution is unapproved, hold publication and CI adoption.
4. [executive] Once slice a is merged, the inputs are verified and clearance is recorded, build in private disk scratch. Use the reviewed commit SHA as tag target. Supply owner-approved `MIRROR_NOTICES` as an existing text file. Build the expected assets and notes for both a new and an already existing release; create the release only when `git ls-remote --exit-code` reports the tag absent (status 2), go straight to read-back when it exists (status 0), and abort on any other status:

```bash
set -eu
repo=Consiliency/treesitter-chunker
release=$(.venv/bin/python -c 'from chunker.prewarm import _RELEASE; print(_RELEASE)')
tag="language-pack-mirror-v$release"
target=$(git rev-parse HEAD)
scratch=$(mktemp -d "${TMPDIR:?}/pack-release.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
assets="$scratch/assets"
.venv/bin/python scripts/language_pack_mirror.py build --out "$assets"
test -s "${MIRROR_NOTICES:?owner-approved licence links and notices required}"
printf 'Verified CI mirror of tree-sitter-language-pack v%s.\nSource: https://github.com/xberg-io/tree-sitter-language-pack/releases/tag/v%s\n' "$release" "$release" > "$scratch/notes"
cat "$MIRROR_NOTICES" >> "$scratch/notes"
tag_status=0
git ls-remote --exit-code --refs "https://github.com/$repo.git" "refs/tags/$tag" > /dev/null || tag_status=$?
case $tag_status in
  2) gh release create "$tag" --repo "$repo" --target "$target" --latest=false \
       --title "Language pack mirror v$release" --notes-file "$scratch/notes" "$assets"/* ;;
  0) echo "tag $tag already exists; read-back decides adoption (a tag without a release stops there)" ;;
  *) echo "tag lookup failed with status $tag_status; aborting before any upload" >&2; exit 1 ;;
esac
```

5. [executive] On publication or an already existing tag, read the published release and download to a **different empty directory**. Compare exact names, sizes and SHA-256s for all six uploaded archives to the *official pinned fixture*. Compare the downloaded mirror manifest's six canonical URLs and pinned identity and its bytes to the locally built manifest. Verify published, accessible, non-latest status. Resolve the remote tag to its commit, peeling an annotated tag, and require it to equal the reviewed `$target`; `gh release create --target` only chooses the commit when it creates a missing tag. Require the published release body to equal the assembled notes, allowing only line-ending and final-newline differences. Record the verified commit and the published notices. Never replace an asset in place. If publication was interrupted inspect the existing tag and asset inventory before any further action; discrepancies block adoption.

```bash
set -e
gh release view "$tag" --repo "$repo" --json tagName,isDraft,assets,url,body > "$scratch/published.json"
tag_commit=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag^{}" | cut -f1)
[ -n "$tag_commit" ] || tag_commit=$(git ls-remote "https://github.com/$repo.git" "refs/tags/$tag" | cut -f1)
test "$tag_commit" = "$target"
echo "verified $tag -> $tag_commit"
latest=$(gh api "repos/$repo/releases/latest" --jq .tag_name)
test -n "$latest"
test "$latest" != "$tag"
mkdir "$scratch/readback"
gh release download "$tag" --repo "$repo" --dir "$scratch/readback"
.venv/bin/python -I - "$scratch" "$release" <<'PY'
import hashlib
import json
import sys
from pathlib import Path
from chunker.prewarm import _METADATA_SHA256
from chunker._internal.prewarm_transport import _entry

root, version = Path(sys.argv[1]), sys.argv[2]
tag = f"language-pack-mirror-v{version}"
base = f"https://github.com/Consiliency/treesitter-chunker/releases/download/{tag}"
official = Path(f"tests/fixtures/prewarm/parsers-v{version}.json").read_bytes()
keys = {"linux-aarch64", "linux-x86_64", "macos-arm64", "macos-x86_64",
        "windows-aarch64", "windows-x86_64"}
assert set(json.loads(official)["platforms"]) == keys
dest = root / "readback"
names = {"parsers.json"} | {f"parsers-{k}.tar.zst" for k in keys}
record = json.loads((root / "published.json").read_text(encoding="utf-8"))
assert record["tagName"] == tag and record["isDraft"] is False
def norm(text):
    return text.replace("\r\n", "\n").replace("\r", "\n").removesuffix("\n")
assert norm(record["body"]) == norm((root / "notes").read_text(encoding="utf-8"))
assert len(record["assets"]) == len(names)
assert {a["name"] for a in record["assets"]} == {p.name for p in dest.iterdir()} == names
mirror = (dest / "parsers.json").read_bytes()
assert mirror == (root / "assets" / "parsers.json").read_bytes()
for key in sorted(keys):
    name = f"parsers-{key}.tar.zst"
    _, size, digest = _entry(official, key, _METADATA_SHA256)
    assert _entry(mirror, key, _METADATA_SHA256) == (f"{base}/{name}", size, digest)
    assert (dest / name).stat().st_size == size
    with (dest / name).open("rb") as stream:
        assert hashlib.file_digest(stream, "sha256").hexdigest() == digest
    print(name, size, digest)
PY
```

6. [executive] Once the workflow changes are on the reviewed branch and read-back passed, run `gh workflow run language-pack-cache.yml --repo Consiliency/treesitter-chunker --ref "$branch"` using that branch name. Require three successful named cold checks against the published release and green normal CI before merging. Attach the release link, read-back digest list, run/attempt/job links and checkout SHA as a runner-stamped amendment. For future bumps repeat on the bump branch before merge.

## Dependencies & order

1. Land treesitter-chunker#654. The preparatory window includes treesitter-chunker#643 slices a/b and treesitter-chunker#644 slice a.
2. [owner] Clear redistribution. [executive] Publish and verify all seven assets with slice a. A green fallback PR alone cannot satisfy this dependency.
3. Implement and verify this workflow/documentation patch. [executive] Record hosted cold and warm evidence, then land slice b. Rebase treesitter-chunker#643 slice c's network inventory afterward. Record the follow-up timing disposition on treesitter-chunker#654 before merging slice c, even if inconclusive.

## Verification

`automation.suite_command`: `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_ci_scope_policy.py`

```bash
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_workflow_permissions_policy.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_verified_prewarm.py::test_release_identity
.venv/bin/ruff check tests/test_ci_scope_policy.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check tests/test_ci_scope_policy.py
.venv/bin/python scripts/mypy_gate.py
git diff --check
```

- M6: remove the offline proxy env from platform prefetch. The acquisition policy test must fail.
- M7: set the manifest URL at workflow, job or step scope. The same test must fail for each scope.
- Remove `--mirror-only` or reuse the restored cache for the cold check. The cold-step contract must fail. Remove its empty-directory guard and the nonempty fixture must fail.
- Remove the warm workflow script push path or alter the shared recipe order. `test_cache_recipe_and_event_scope` must fail.
- In a disposable read-back copy change one byte in a non-native archive without changing its size. The six-key verifier must reject that archive. Substitute the same upstream URLs in both disposable manifest copies (downloaded and locally built) so the byte comparison passes; the canonical URL check must then fail. With all assets unchanged, a tag that resolves to a different commit must fail the tag check, and a published body missing a required notice must fail the notes comparison; each mismatch holds adoption. With a recording `gh` substitute, an existing tag at the wrong commit without a release, and a failed tag lookup, must each make zero `gh release create` calls. A CR-only or CRLF published body equal to the notes passes.

## Acceptance criteria

- [ ] Owner clearance, source/licence notes, non-latest tag and all seven independently checked published assets are recorded. The tag resolves to the reviewed commit and the published body equals the owner-approved notes, for a new or an already existing release. Every archive matches its official size and digest.
- [ ] The suite command, existing workflow permission and release hygiene policies pass. All named mutations fail. No new write grant or secret is needed by a fork PR.
- [ ] [executive] Normal CI on Linux, Windows and macOS verifies the native cache and offline extraction. On those same three OSes the dispatched empty-cache, mirror-only step succeeds. Record the actual cache state for each run.
- [ ] The contract includes the tested refresh procedure, both contributor guides describe cold fallback order, and the issue-closing PR links the hosted evidence.

## Owner decisions

1. **Hosting.** Default to public release assets on this repository. Forks can read them anonymously; mirror and upstream share GitHub infrastructure. Independent object storage adds another service, account and potential cost.
2. **Audience.** Default to CI-only use and keep the user-facing upstream defaults. Advertising a public mirror URL to users creates an ongoing compatibility and availability commitment.
3. **Retention.** Default to keeping published, immutable mirror tags, about 129 MiB per release. Removing older tags saves storage and makes older cold checkouts depend on upstream.
4. **Redistribution.** Default to public redistribution only after [owner] clearance for the upstream release and bundled grammar binaries, with licence links, source and required attribution in the notes. A private store, if permitted, needs credentials and cannot supply fork PRs anonymously. Without permission to redistribute, retain upstream-only acquisition and leave the issue open.

Closes Consiliency/treesitter-chunker#644
