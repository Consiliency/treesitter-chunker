# Detailed plan: Verify Codecov PR bases and repair rejected uploads

## Task

**Outcome served:** Maintainers can tell which commits a coverage comparison measures and whether a missing comparison affects merge eligibility.

Files owned: `.github/workflows/ci.yml`, `tests/test_ci_scope_policy.py`, `CONTRIBUTING.md`.

Depends on: Phase C of treesitter-chunker#647, landed in treesitter-chunker#663. Live verification of the default also needs an owner-provisioned repository upload token.

Conflicts with: treesitter-chunker#657 (CI routing docs and scope tests), treesitter-chunker#566 (CI lint and contributor instructions), treesitter-chunker#610 (contributor instructions). Coordinate possible workflow edits with treesitter-chunker#644 and treesitter-chunker#654. None blocks the reporting change.

For [treesitter-chunker#666](https://github.com/Consiliency/treesitter-chunker/issues/666), send only the Linux platform-core XML and wire the existing upload step to an owner-provisioned repository token. With the secret unset, authentication stays on the observed tokenless path. Document what reviewers can infer when a base falls between uploads. Keep `CI gate` as the sole required check and retain Phase C scheduling.

## Research summary

At `6d169ec5`, Phase C already runs PR, merge-group, scheduled and manual CI, with the nightly scheduled at 03:17 UTC (`.github/workflows/ci.yml:6–17`). Linux platform-core writes `coverage.xml` for `chunker` (`scripts/run_platform_core.py:147–163`), and its Linux-only upload has `fail_ci_if_error: false` and no token input (`.github/workflows/ci.yml:491–496`, `:524–530`). On 2026-12-01, the sampled PR heads and both nightlies bracketing the base of treesitter-chunker#813 showed an **upload authentication failure**. There was no visible PR comparison, and the public API could not establish an exact or substitute base. The passing nightly makes the upload error independently reproducible even with all required jobs green.

**Observed, UTC**

| Event | Main SHA or Git base → PR head | What the evidence shows |
| --- | --- | --- |
| Nov 30 03:25:47 scheduled CI | `d0afb3db` | Overall failure. Linux wrote XML and Codecov rejected the upload at 03:45:24. [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46347014995/job/141611630930) |
| Nov 30 16:53:45 main merge | `045ed7b4` | This became the base tested on treesitter-chunker#813, strictly between the scheduled runs. [Base commit](https://github.com/Consiliency/treesitter-chunker/commit/045ed7b4607ba345f27875c01f80c41849861a81) |
| Dec 1 02:32:16 PR CI | `045ed7b4 → 064d6b0c` | Checkout named both SHAs. Linux produced XML and submitted the PR head. Codecov returned HTTP 400 at 02:54:21. The final required gate passed. [treesitter-chunker#813](https://github.com/Consiliency/treesitter-chunker/pull/813) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46561827976/job/142351216942) · [gate](https://github.com/Consiliency/treesitter-chunker/actions/runs/46561827976/job/142360202553) |
| Dec 1 03:32:06 scheduled CI | `c216b020` | Overall success. Linux wrote XML and Codecov rejected the upload at 03:51:12. [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46569229821/job/142375979508) |
| Subsequent PR CI | `6b049777 → 7b33eee4` and `4b28ce88 → 3a835093` | Same HTTP 400 after XML generation on both heads. [treesitter-chunker#819](https://github.com/Consiliency/treesitter-chunker/pull/819) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46583411012/job/142423605010) · [treesitter-chunker#820](https://github.com/Consiliency/treesitter-chunker/pull/820) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/46599163047/job/142475826707) |

Each of the three PRs had 12 entries in its final check rollup, a successful required `CI gate`, zero Codecov checks and zero Codecov comments in the completed conversation read. The legacy commit-status endpoint for the treesitter-chunker#813 head also returned zero contexts. The earlier failed gate for that head belongs to a different run from the linked passing gate.

**Read-only reproduction.** Run from the checkout with `gh` read access to public Actions logs. The first two commands establish the base independently from Git and the tested checkout.

```bash
repo=Consiliency/treesitter-chunker
base=045ed7b4607ba345f27875c01f80c41849861a81
head_sha=064d6b0c2cde3406e6148fa54e6b98c59b265c78
git merge-base c216b020^1 c216b020^2
gh api --allow-escape-sequences "repos/$repo/actions/jobs/142351216942/logs" |
  rg 'HEAD is now at .* Merge [0-9a-f]{40} into [0-9a-f]{40}|Coverage XML written| -- Upload queued for processing failed'
gh api "repos/$repo/commits/$head_sha/check-runs?per_page=100" \
  --jq '[.check_runs[] | select((.app.slug + " " + .name) | test("codecov"; "i"))] | length'
gh api "repos/$repo/commits/$head_sha/status" --jq '.total_count'
gh api "repos/$repo/issues/813/comments?per_page=100" \
  --jq '[.[] | select((.user.login + " " + .body) | test("codecov"; "i"))] | length'
cc="https://api.codecov.io/api/v2/github/Consiliency/repos/treesitter-chunker"
for endpoint in "commits/$base" "commits/$head_sha" "pulls/813" "compare/?pullid=813"; do
  curl -sSL --max-time 15 --write-out ' HTTP %{http_code}\n' "$cc/$endpoint"
done
```

Git returned `045ed7b4607ba345f27875c01f80c41849861a81`. GitHub tested synthetic merge `9c48061e64c9402f5d50f33d2f56750d628c9575`. For this PR the target tip equaled the merge base, and the uploader identified `064d6b0c` as the report commit. The job printed `Coverage XML written to file coverage.xml`, then `Upload queued for processing failed: {"message":"Token required - not valid tokenless upload"}`. GitHub marked the upload step successful. The three GitHub API counts each returned `0`.

The treesitter-chunker#813 and Dec 1 nightly Linux logs both reported `Found 2 coverage files to report` and listed `coverage.xml` and `docs/language-coverage.json`. The latter records language load and extraction support. The logs establish file discovery and rejection before processing. The pinned action adds `files` to its search results unless `disable_search` is enabled. [Pinned file selection inputs](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/action.yml#L26-L53)

All four Codecov requests printed `{"detail":"No Owner matches the given query."} HTTP 404`. The two nightly SHA lookups and the base, head and PR comparison lookups for treesitter-chunker#819 and treesitter-chunker#820 returned the same result. Even a separate repository lookup (directory URL without trailing slash) returned a provider rate-limit 403, while the same lookup for `codecov/codecov-action` returned 200. The upload logs identify the rejection. These owner-level responses cannot distinguish an individual missing report from an inaccessible repository. [PR comparison API](https://docs.codecov.com/reference/repos_compare_retrieve)

This establishes a PR base between **scheduled upload attempts**. A comparison between two **accepted** nightly uploads is still unverified. Codecov documents that it may use a substitute ancestor when the exact Git base lacks coverage. Its choice for this repository requires a processed PR head and comparison evidence. [Codecov comparison rules](https://docs.codecov.com/docs/comparing-commits)

## Changes

### `.github/workflows/ci.yml` (modify)

- Add `token: ${{ secrets.CODECOV_TOKEN }}` and `disable_search: true` to `jobs.platform`'s `Upload coverage` step under `with`. The uploader then selects only `./coverage.xml`. [Pinned token input](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/action.yml#L141-L143)
- Pass the secret only through `with.token`. Keep the upload last in the Linux platform job because the action exports `CC_TOKEN` to subsequent steps. Ordinary same-repository PRs, scheduled and manual runs can use the configured secret. GitHub withholds it from public fork `pull_request` runs, where the action uses the `owner:branch` head label for a tokenless attempt. Delivery from a fork remains unverified here. Preserve the Linux condition, XML path, fail-open reporting, permissions, dependencies and triggers. A prose-only PR can skip the platform job. [Pinned action behavior](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/action.yml#L247-L281) · [GitHub fork PR events](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflows-in-forked-repositories)

### `tests/test_ci_scope_policy.py` (modify)

- `test_codecov_upload_uses_repository_token_without_gating_ci` — use `workflow()` at line 40. Require exactly one `codecov/codecov-action@` step in `jobs.platform.steps` and require it to be last. Check the Linux filter, `files == "./coverage.xml"`, literal repository secret input, `disable_search is True`, `fail_ci_if_error is False` and absence of `use_oidc`. Use keyed access for the booleans.
- In the same test, exclude `pull_request_target` from the parsed triggers (`ci.get("on", ci.get(True))`), require exactly one `secrets.CODECOV_TOKEN` occurrence in the raw workflow and exclude the `CODECOV_TOKEN` key from every workflow, job and step `env` mapping. Reuse `test_topology_and_mutations` for Phase C push routing and gate dependencies, and the existing CI permissions and pinning tests for their respective policies.

### `CONTRIBUTING.md` (modify)

- Add a **Coverage reporting** paragraph alongside CI routing. Linux platform-core measures its selected tests against `chunker`. On PRs it measures the synthetic merge checkout and the uploader attributes that report to the PR head SHA. State that on 2026-12-01 every sampled upload was rejected with `Token required - not valid tokenless upload` while the upload step reported success. Treat publication as unverified until a maintainer provisions `CODECOV_TOKEN` and confirms an accepted upload. `CI gate` remains the sole required check.
- State when to expect data: eligible code PRs attempt a head upload, and scheduled runs or manual dispatches on main can publish main snapshots. Merges between those snapshots can lack a measured base. A service-reported substitute makes a comparison approximate. Absent evidence means the delta is unavailable. Identify a different or undisclosed base when quoting a delta. A missing result carries no numerical value and does not block merge.
- Give reviewers the short diagnostic sequence: open the Linux upload log, inspect the PR head and Git base in Codecov, then check the PR comparison and its displayed SHAs. Link the dated treesitter-chunker#813 example and the official comparison rules. Avoid promising a nightly success, a bot comment on each PR, or an exact delta.

## Documentation impact

`CONTRIBUTING.md:248–272` owns the reporting and routing contract. `README.md:133–136` already directs contributors there and qualifies the badge. The report measures the Linux platform-core selection. Full-suite coverage rankings under treesitter-chunker#69 have a different source. This repair changes neither the package API nor the release notes.

## Dependencies & order

1. Add the offline regression test with the token assertion first among the upload inputs. Confirm the unmodified workflow fails on the absent `token`. Add the two workflow inputs, then update the contributor paragraph.
2. [owner] When ready for hosted verification, apply the reporting choice under Owner decisions. For the default, check the organization's Codecov setup if the API still returns `No Owner matches the given query`. Sign in and authorize repository access if needed, then set the repository Actions secret `CODECOV_TOKEN` to this repository's upload token. Confirm publication with a processed upload. Exclude secret values from evidence.
3. [executive] Once the secret is provisioned, verify the implementation PR's ordinary same-repository upload, or the next eligible same-repository PR if provisioning follows merge. Use naturally scheduled main runs. Leave the existing schedule, branch protection and Phase C routing in place.
4. [executive] Once there are two processed nightly main reports and a code PR with a base that landed strictly between them, complete the live check below on that PR. If no qualifying case has occurred or access still fails, record the missing evidence in treesitter-chunker#666 and leave that verification open. An ordinary merge should never launch an extra full suite for this check.

## Verification

**Local regression.** After checking shared-host headroom, use the locked Python 3.14 environment. Use serial pytest and the candidate workflow's real YAML. The new test requires both upload inputs and checks their scope without a credential.

```yaml
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_ci_scope_policy.py::test_codecov_upload_uses_repository_token_without_gating_ci
    tests/test_ci_scope_policy.py::test_topology_and_mutations &&
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_workflow_permissions_policy.py::test_ci_read_permissions_and_nightly_issue_isolation
```

```bash
.venv/bin/ruff check tests/test_ci_scope_policy.py
BLACK_NUM_WORKERS=2 .venv/bin/black --check tests/test_ci_scope_policy.py
git diff --check
git diff -- .github/workflows/ci.yml CONTRIBUTING.md tests/test_ci_scope_policy.py
```

**Discriminating mutations.** Apply each separately to an implementation scratch copy and run the named node from the suite command.

| Mutation | Required failing node and observation |
| --- | --- |
| Remove `with.token` | New Codecov test rejects the original tokenless configuration. |
| Remove `disable_search` | New Codecov test rejects automatic report discovery. |
| Add a `pull_request_target` trigger | New Codecov test rejects the additional privileged PR trigger. |
| Append a platform step after `Upload coverage` | New Codecov test rejects exposing the exported token to another step. |
| Also pass `${{ secrets.CODECOV_TOKEN }}` in job `env`, add a literal `CODECOV_TOKEN` key in step `env`, or set `use_oidc: true` | New Codecov test rejects each mutation independently. |
| Set `fail_ci_if_error: true` | New Codecov test rejects making service failures block CI. |
| Change the path to `./missing.xml` or switch the upload to Windows | New Codecov test rejects the wrong producer or report path. |
| Restore a `push` trigger under Phase C, or remove `platform` from `ci-gate.needs` | Existing `test_topology_and_mutations` rejects each change independently. |

**Hosted evidence.** From the checkout, set `cc` as above and `evidence` to an existing private directory for this sample. Record `before` and `after` from the two scheduled main runs. From the selected PR's Linux checkout log, record the full synthetic checkout SHA, target tip (`target_tip`), PR head (`head_sha`) and PR number (`pr`). Use the Git merge base for the interval, its main landing time, the Codecov lookup and classification. With treesitter-chunker#780, for example, `git merge-base bbaeebd8^1 bbaeebd8^2` gives `aa9cc179`, while the target tip was `4f62b9a7`.

```bash
set -o pipefail
base=$(git merge-base "$target_tip" "$head_sha") || exit 1
test "$before" != "$base" && test "$after" != "$base" || exit 1
git merge-base --is-ancestor "$before" "$base" || exit 1
git merge-base --is-ancestor "$base" "$after" || exit 1
for sha in "$before" "$after" "$head_sha"; do
  curl -fsSL --max-time 20 "$cc/commits/$sha" -o "$evidence/$sha-commit.json" || exit 1
  jq -e --arg sha "$sha" '.commitid == $sha and .state == "complete" and
    (.totals.coverage | type == "number")' "$evidence/$sha-commit.json" || exit 1
done
```

For each of `before`, `after` and `head_sha`, set `sha` to that SHA. Get `build_url` and `upload_name` from that Linux uploader's log (`build_url` and `name`), and `attempt_start` and `attempt_end` from that specific job attempt's UTC timestamps. Record its event, run URL, job URL and attempt number. After processing, run this block once per SHA. Paging by number keeps requests on the configured HTTPS endpoint. A complete commit can contain uploads from multiple runs. [Commit detail API](https://docs.codecov.com/reference/repos_commits_retrieve) · [Commit uploads API](https://docs.codecov.com/reference/repos_commits_uploads_list)

```bash
.venv/bin/python - "$cc" "$evidence" "$sha" "$build_url" "$upload_name" "$attempt_start" "$attempt_end" <<'PY' || exit 1
import json
import sys
from datetime import datetime
from itertools import count
from pathlib import Path
from urllib.request import urlopen

cc, evidence, sha, build_url, name, start, end = sys.argv[1:]
matches = []
start_time, end_time = map(datetime.fromisoformat, (start, end))
for page in count(1):
    with urlopen(f"{cc}/commits/{sha}/uploads/?page={page}", timeout=20) as response:
        data = json.load(response)
    for upload in data["results"]:
        if (
            upload["provider"] == "github-actions"
            and upload["build_url"] == build_url
            and upload["name"] == name
            and upload["state"] in {"processed", "merged"}
            and start_time <= datetime.fromisoformat(upload["created_at"]) <= end_time
        ):
            matches.append(upload)
    if data["next"] is None:
        break
if len(matches) != 1:
    raise SystemExit(f"{sha}: {len(matches)} matching uploads; run attribution unverified")
(Path(evidence) / f"{sha}-upload.json").write_text(json.dumps(matches[0], indent=2), encoding="utf-8")
PY
```

Set `landed_at` to GitHub's UTC timestamp for the event that brought the computed merge base onto main. Verify strict ordering using the two selected upload records. Save the exact-base response and the PR-number comparison with their HTTP statuses. A PR-number query lets Codecov select the base and can follow a later PR head.

```bash
.venv/bin/python - "$evidence" "$before" "$landed_at" "$after" <<'PY' || exit 1
import json
import sys
from datetime import datetime
from pathlib import Path

directory, before, landed_at, after = sys.argv[1:]

def uploaded(sha):
    record = json.loads((Path(directory) / f"{sha}-upload.json").read_text(encoding="utf-8"))
    return datetime.fromisoformat(record["created_at"])

if not uploaded(before) < datetime.fromisoformat(landed_at) < uploaded(after):
    raise SystemExit("Git base did not land strictly between the selected uploads")
PY
curl -sSL --max-time 20 -o "$evidence/base.json" -w '%{http_code}\n' \
  "$cc/commits/$base" > "$evidence/base.status" || exit 1
curl -sSL --max-time 20 -o "$evidence/comparison.json" -w '%{http_code}\n' \
  "$cc/compare/?pullid=$pr" > "$evidence/comparison.status" || exit 1
if [ "$(cat "$evidence/comparison.status")" = 200 ]; then
  jq -e --arg head "$head_sha" '.head_commit == $head' "$evidence/comparison.json" || exit 1
fi
```

- Require all three matching upload records. For an HTTP 200 comparison, require the head check above before assigning an exact or substitute base. On mismatch, record expected and returned SHAs and leave this sample unverified. A new sample for the returned head must qualify independently. [Comparison API](https://docs.codecov.com/reference/repos_compare_retrieve)
- Record the PR URL, check/comment links or absence, SHAs, UTC timestamps, HTTP statuses and reported totals. Classify an exact comparison only when both `base_commit` and the complete numeric base report's `commitid` equal the computed merge base. Record an explicitly reported substitute SHA and identify any ambiguity in baseline provenance. Record an unavailable delta when the service confirms no comparison. Pending processing, an inaccessible service or an owner-level 404 leaves the observation unverified.
- Check the readback predicates on copies. Changing a completed commit's state to `error` must fail the commit check. Replacing the matched upload's run URL with another run on that SHA must fail attempt attribution. Substituting an upload timestamp equal to the main landing time must fail strict ordering. Replacing the comparison's `head_commit` with a later head on the same base must fail the head check.
- [executive] Record the dated readback as `codecov-base-readback.json` in execution evidence and link the run/job URLs and findings in treesitter-chunker#666. When executing under a governed runner, attach the artifact path, SHA-256, checked SHAs and UTC stamp via its operational-evidence plan amendment before marking live verification complete.

## Acceptance criteria

- [ ] The read-only reproduction identifies the tested base between the two historical scheduled runs, token rejection and absent public comparison. The dated log excerpts and job IDs preserve the observation if the hosted logs expire.
- [ ] The local `automation.suite_command` passes on the candidate. Each mutation fails its designated node. The workflow diff adds only `token` and `disable_search` under the existing step's `with`.
- [ ] `rg -n 'Coverage reporting' CONTRIBUTING.md` locates the paragraph. It contains `platform-core`, `CODECOV_TOKEN`, `substitute`, `unavailable`, `CI gate`, the dated 2026-12-01 rejection and a link to treesitter-chunker#813. It identifies the synthetic checkout, head attribution and main snapshot cadence.
- [ ] [executive] The readback contains complete numeric reports and three processed or merged upload records matching the two nightly attempts and the selected PR attempt. The computed merge base landed strictly between the two upload timestamps. Every exact or substitute classification has an HTTP 200 comparison for that precise PR head and records the service-selected base. A confirmed unavailable delta is a valid outcome. Missing run attribution, a mismatched head or an inconclusive service response leaves live verification open.

## Owner decisions

**Whether and how to publish coverage to Codecov.** The default plan uses the current Linux upload step. The owner chooses the authentication and publication policy. [Codecov token settings](https://docs.codecov.com/docs/codecov-tokens)

- **Default — repository-scoped `CODECOV_TOKEN`.** [owner] When ready to enable publication, confirm the organization's Codecov access, sign in and authorize the GitHub App for this repository if needed. Store its repository upload token as the repository Actions secret `CODECOV_TOKEN`. This limits upload authority to this repository. The Linux job runs repository tests and third-party code before the upload, so that job is within the credential's trust boundary. Fork PRs do not receive the secret. [executive] If the owner has yet to choose when the implementation PR is ready, the default wiring and unprovisioned-state documentation can merge through the ordinary gate. Under the observed settings, authentication continues failing open until provisioning. Claim publication only after confirming an accepted upload.
- **Alternative A — tokenless uploads.** [owner] If accepting unauthenticated reports is preferable, sign in to Codecov and set *Settings → Global Upload Token → token authentication for public repositories* to *Not required*. Omit `with.token` and its assertion, retain XML-only selection and verify delivery. This stores no GitHub credential and allows anyone to submit coverage for the organization's public repositories, including this one.
- **Alternative B — OIDC.** [owner] If short-lived identity is required, commission a separate plan for `use_oidc: true`. It needs `id-token: write`. The permissions test for `platform` requires `contents: read` alone, `WRITE_GRANTS` excludes Codecov, and `test_oidc_publishing_runs_only_behind_an_environment` restricts job environment, actions and run steps. Isolate upload in an environment-protected job with an artifact handoff and explicit permissions-policy changes. This avoids a stored upload credential.
- **Alternative C — retire external reporting.** [owner] If choosing CI-only measurement, authorize removal of the upload and published badge (`README.md:6`), revise the badge claim (`README.md:133–136`), and document in `CONTRIBUTING.md` that coverage is measured locally in CI. This alternative also owns `README.md`. It closes treesitter-chunker#666 on the documented contract and gives up hosted PR comparisons.

## Amendment, 2026-12-06

The text above is kept as reviewed at `6d169ec5`. This section records what changed on main afterwards and replaces the parts named below. Where the two differ, this section governs.

### What changed on main since `6d169ec5`

- **The upload is no longer the last step of the `platform` job.** treesitter-chunker#825 (`46238bd9`) added `Record nightly tools` and `Upload nightly tool evidence` after `Upload coverage`. `Record nightly tools` runs `scripts/ci_nightly_inputs.py linux`, which hashes the `codecov` binary that the upload step downloads, so it cannot move before the upload. Both steps run on Linux only when the event is `schedule`.
- **A `with.token` would reach those steps.** With `with.token` set, the pinned action writes `CC_TOKEN` to `$GITHUB_ENV`, which every later step of the job inherits. [Pinned action steps](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/action.yml#L247-L270)
- **Owner decision D-666 was revised on 2026-12-06 to Alternative A, tokenless uploads.** The default (a repository token) was chosen first that day and a `CODECOV_TOKEN` secret was stored. After the review findings below, the owner chose Alternative A and the secret was deleted. The decision is recorded on treesitter-chunker#666.
- **PR-head uploads are accepted without a token; main snapshots are not yet observed.** Read on 2026-12-06 from the Linux `platform` job logs:

| Event, UTC | Result | Evidence |
| --- | --- | --- |
| Dec 4 03:44 scheduled, `3d66d91c` | HTTP 400, `Token required - not valid tokenless upload` | [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47258817037/job/144792933766) |
| Dec 5 03:45 scheduled, `cfb5677c` | Same rejection | [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47472831425/job/145525346734) |
| Dec 6 03:40 scheduled, `cfb5677c` | Same rejection | [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47602962997/job/145935252123) |
| Dec 6 06:05 PR CI, `cfb5677c → 345ebedc` | Same rejection | [treesitter-chunker#827](https://github.com/Consiliency/treesitter-chunker/pull/827) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47614336088/job/145970978598) |
| Dec 6 18:34 PR CI, `9420a3a9 → d80c109c` | `Upload queued for processing complete`, `status_code=200` | [treesitter-chunker#829](https://github.com/Consiliency/treesitter-chunker/pull/829) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47684248583/job/146192161698) |
| Dec 6 18:35 PR CI, `9420a3a9 → b4180bc8` | Accepted | [treesitter-chunker#830](https://github.com/Consiliency/treesitter-chunker/pull/830) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47684431688/job/146192722853) |
| Dec 6 18:40 PR CI, `9420a3a9 → d134e1ee` | Accepted | [treesitter-chunker#834](https://github.com/Consiliency/treesitter-chunker/pull/834) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47684882086/job/146194115691) |
| Dec 6 19:20 PR CI, `9420a3a9 → 400dc012` | Accepted | [treesitter-chunker#836](https://github.com/Consiliency/treesitter-chunker/pull/836) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47688341562/job/146204971391) |
| Dec 6 19:27 PR CI, `9420a3a9 → cf9a3866` | Accepted | [treesitter-chunker#839](https://github.com/Consiliency/treesitter-chunker/pull/839) · [Linux job](https://github.com/Consiliency/treesitter-chunker/actions/runs/47689357797/job/146208257520) |

  Every one of these uploads still reported `Found 2 coverage files to report`. Codecov commented on each PR whose upload it accepted and posted a `codecov/patch` check run on the PR head. The comments carry patch coverage only. No scheduled or manual main run has uploaded since the app was installed, so an accepted main snapshot is still unobserved. The GitHub half of the read-only reproduction returned the same values as above on 2026-12-06. The four `api.codecov.io` requests were not repeated that day.

### Why D-666 moved to Alternative A

Two token-based designs were implemented in treesitter-chunker#843 and withdrawn in review. That PR is closed and superseded.

- **Scrub design (head `b1fecee7`).** It passed `with.token` and added a step that wrote empty values for the exported names to `$GITHUB_ENV`. Each step has its own command file, which the runner removes only when the job completes, so the token stayed readable by later steps. With `fail_ci_if_error: false` an uploader that failed its integrity check still received the token.
- **Step-environment design (head `533c5fef`).** It passed the token in the step's own `env` through the wrapper's `CC_TOKEN_VAR` indirection, so nothing reached `$GITHUB_ENV`. Review then found three things:
  - **The CLI's telemetry carried the token.** The wrapper puts the token on the CLI's command line as `-t <token>`. Codecov CLI v11.3.2 (`codecov/codecov-cli` at `2f512128`) calls `sentry_sdk.init` with `enable_tracing=True` ([`opentelemetry.py:39-53`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/opentelemetry.py#L39-L53)). Its lock file pins `sentry-sdk` 2.20.0, whose default `ArgvIntegration` copies `sys.argv` into each event it sends ([`argv.py:22-29`](https://github.com/getsentry/sentry-python/blob/2.20.0/sentry_sdk/integrations/argv.py#L22-L29)). The token was therefore treated as exposed in both runs of that PR.
  - **A helper process could outlive the step.** `gpg --import` inside the action can start a `gpg-agent` that inherits the step environment.
  - **"The upload can never fail CI" had two exceptions.** If GitHub cannot fetch the action, job set-up fails before `continue-on-error` applies. A stalled transfer had no deadline.

With no Codecov credential in the workflow, the first two findings have nothing to expose. The third is handled by a step timeout and by stating the two remaining exceptions.

### Tokenless design

Only the `Upload coverage` step changes:

```yaml
- name: Upload coverage
  if: runner.os == 'Linux'
  continue-on-error: true
  timeout-minutes: 5
  uses: codecov/codecov-action@fb8b3582c8e4def4969c97caa2f19720cb33a72f
  with:
    files: ./coverage.xml
    disable_search: true
    disable_telem: true
    fail_ci_if_error: true
    verbose: false
```

- **No Codecov credential.** The Codecov CLI receives no Codecov credential and requests no OIDC token. The action's inner `actions/github-script` step still receives the job's default `GITHUB_TOKEN` (read-only here: `contents: read`) and the Actions runtime token that every JavaScript action gets; the uploader step receives neither. The zero-`secrets` scan shows that the workflow file references no repository secret; it does not show a credential-free workflow. The step has no `token` input and no `env`, and the repository has no `CODECOV_TOKEN` secret.
- **Verbose off.** With `verbose: true`, as on main, the CLI logs the whole Codecov response at debug level ([`upload_sender.py:125-128`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/services/upload/upload_sender.py#L125-L128)). That response includes `raw_upload_location`, a short-lived signed storage URL that authorises a write to the upload object, and job logs are public. With `verbose: false` the wrapper still prints the integrity result, the token length and the command line with `--disable-telem`, and the CLI still reports the file count and the transfer outcome at info level.
- **Telemetry off.** The input becomes `CC_DISABLE_TELEM` ([`action.yml:324`](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/action.yml#L324)), which the wrapper turns into `--disable-telem` ([`codecov.sh:162`](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/dist/codecov.sh#L162)). The CLI stores the flag ([`main.py:73`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/main.py#L73)) and `init_telem` returns before `sentry_sdk.init` ([`opentelemetry.py:39-41`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/opentelemetry.py#L39-L41)).
- **A verified uploader or none.** With `fail_ci_if_error: true` the wrapper exits when the signature or checksum check of the downloaded CLI fails ([`codecov.sh:131-138`](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/dist/codecov.sh#L131-L138)).
- **The step cannot fail the job, with two exceptions.** If GitHub cannot fetch the pinned action at all, job set-up fails, as for every pinned action in the job. And the five-minute step limit holds only while the job has time left: if the `platform` job's own timeout expires during the upload, the runner cancels the job instead of failing and continuing the step, and `CI gate` fails. Otherwise `continue-on-error: true` turns a failed step into a continued one. A step that exceeds `timeout-minutes` is recorded as failed, not cancelled ([`StepsRunner.cs:322-329`](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/StepsRunner.cs#L322-L329)), and continue-on-error is applied after that ([`StepsRunner.cs:353`](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/StepsRunner.cs#L353), [`ExecutionContext.cs:1422-1446`](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/ExecutionContext.cs#L1422-L1446)). The inner steps of a composite action receive the remaining time ([`ExecutionContext.cs:500`](https://github.com/actions/runner/blob/v2.338.2/src/Runner.Worker/ExecutionContext.cs#L500)).
- **Five minutes.** The upload step took 2 to 3 seconds in each of nine Linux jobs sampled between 2026-12-01 and 2026-12-06. Five minutes leaves room for the wrapper's download retries and is far below the job's smallest bound of 45 minutes.
- **No ordering constraint.** The two nightly steps after the upload are unchanged, and `scripts/ci_nightly_inputs.py` still finds the downloaded `codecov` binary.

**Limits.**

- Anyone can submit coverage for the organization's public repositories. The published numbers are informational.
- Acceptance of a tokenless upload from `main` depends on the organization's Codecov setting that makes token authentication not required for public repositories. The owner is changing it. Main snapshots stay unverified until a scheduled or manual main run shows an accepted upload.
- The action downloads the `latest` CLI binary. The telemetry path was read at v11.3.2 and can change in a later release without a change here.
- If the storage upload still fails after the CLI's retries, the CLI raises `Request failed after too many retries. URL: …` with the signed storage URL ([`upload_sender.py:134`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/services/upload/upload_sender.py#L134) passes it positionally; [`request.py:82`](https://github.com/codecov/codecov-cli/blob/v11.3.2/codecov_cli/helpers/request.py#L82) prints it). That URL may still be valid when printed. We do not scrub it.
- The wrapper downloads and runs the CLI in the shared job workspace. A file left there that still passes verification could run after a failed download.
- A scheduled run whose upload step reaches its five-minute limit before the CLI download begins leaves no `codecov` file, so `Record nightly tools` prints that the full job cannot supply reuse evidence and emits no marker. If the limit is reached partway through the download, the partial file stays under that name, because the wrapper downloads straight into it ([`codecov.sh:104`](https://github.com/codecov/codecov-action/blob/fb8b3582c8e4def4969c97caa2f19720cb33a72f/dist/codecov.sh#L104)). The recorder hashes those bytes as `codecov_sha256` and can still emit a marker, but a later tick accepts the Linux marker only if it equals the one built from the checksum published at `https://cli.codecov.io/api/linux/latest`, which the digest of a partial file does not match. In both cases the run cannot supply nightly-reuse evidence, and neither case fails the job. A download that completed leaves the whole file, whether or not it passed verification, and its marker can match only if its digest equals that published checksum.
- The step timeout needed one exception to an existing rule. `assert_topology` keeps main's loop: a step may set `timeout-minutes` only in a job whose own timeout is an integer literal, and the step bound must not exceed it. One guard skips a step only when all of these hold: the job key is `platform`; the step's `name` is `Upload coverage`; its `uses` is `codecov/codecov-action@fb8b3582c8e4def4969c97caa2f19720cb33a72f`; and its `timeout-minutes` is the integer 5. Exactly one step must match. The test also asserts the complete `platform` timeout expression, `${{ needs.changes.outputs.full == 'true' && 120 || matrix.pr-timeout }}`.

### Revised `tests/test_ci_scope_policy.py` contract

`test_codecov_upload_is_tokenless_bounded_and_never_gates_ci` replaces the token test and requires all of the following.

- No `pull_request_target` trigger.
- No occurrence of `secrets` in the raw workflow, matched without regard to case, and none of `CODECOV_TOKEN`, `CODECOV_UPLOAD_TOKEN`, `CC_TOKEN` or `CC_TOKEN_VAR`.
- Exactly one `codecov/codecov-action` use in the workflow, and it is in `jobs.platform.steps`.
- That step has exactly the keys `name`, `if`, `continue-on-error`, `timeout-minutes`, `uses` and `with`, so no `env`. Each equals the literal above, compared by type as well as value: the name, the Linux condition, `continue-on-error: true`, `timeout-minutes: 5`, the exact action SHA, and `with` equal to exactly `files`, `disable_search`, `disable_telem`, `fail_ci_if_error` and `verbose` with the values shown.

### Revised mutation list

Each is applied alone to the candidate workflow. The rows up to the Windows row must fail the new Codecov test. The rows after it must fail `test_topology_and_mutations`.

| Mutation | Expected rejection |
| --- | --- |
| Add `with.token` | A Codecov token input. |
| Add a step `env` holding a secret | A credential in the step environment. |
| Add `secrets.` elsewhere; separately as `SECRETS.` | Any secret in the workflow. |
| Set `disable_telem: false`; separately remove it | Telemetry on. |
| Set `fail_ci_if_error: false` | An unverified uploader runs. |
| Remove `continue-on-error` | Upload failure fails the job. |
| Change `timeout-minutes`; separately remove it | An unbounded or different bound. |
| Add `skip_validation: true`; separately `binary:`, `use_pypi: true`, `version:` | Integrity check bypassed or a different uploader. |
| Add `url:` | Upload sent elsewhere. |
| Set `use_oidc: true` | OIDC path. |
| Change the action SHA; separately reference the action by tag | Unreviewed action. |
| Add a second upload step | More than one upload. |
| Set `verbose: true` | Signed storage URL printed at debug level. |
| Rename the step | The documented step name. |
| Remove `disable_search` | Automatic report discovery. |
| Add a `pull_request_target` trigger | Privileged PR trigger. |
| Change the path to `./missing.xml`; separately switch the upload to Windows | Wrong report path or producer. |
| Put `timeout-minutes: 46` on the first `platform` step; separately `timeout-minutes: 1` on the first `test` step | A step bound in a job without a literal bound. |
| Put `timeout-minutes: 1` on the `platform` checkout step | A step bound in a job without a literal bound. |
| Change the `platform` job timeout to end `&& 120 \|\| 1` | The exact job timeout expression. |
| Keep the name `Upload coverage` and change its `uses` to `codecov/codecov-action@v5` | The exception needs the pinned `uses`. Also fails the new Codecov test. |
| Move the upload step, timeout 5, into the `test` job | The exception applies in `platform` only. Also fails the new Codecov test. |
| Add a second copy of the upload step to `platform` | Exactly one step may match. Also fails the new Codecov test. |
| Restore a `push` trigger under Phase C; separately remove `platform` from `ci-gate.needs` | Existing `test_topology_and_mutations`. |

### Revised acceptance wording

- The second criterion's last sentence becomes: the workflow diff changes only the `Upload coverage` step, to the shape above, and adds the comment above it.
- The third criterion keeps its required terms. The paragraph names `CODECOV_TOKEN` only to say that no such secret exists. It keeps the dated 2026-12-01 rejection as history and adds the dated observations of 2026-12-04 to 2026-12-06. It states that uploads are tokenless and what that means for trust. It treats publication of main snapshots as unverified until a scheduled or manual main run shows an accepted upload. It reports the current comment and `codecov/patch` check as observed and promises neither.
- Files owned for this lane become: `.github/workflows/ci.yml`, `tests/test_ci_scope_policy.py`, `CONTRIBUTING.md`, this plan and `specs/phase-plans-v5.md`.
- Step 1 of "Dependencies & order" becomes: add `test_codecov_upload_is_tokenless_bounded_and_never_gates_ci` first and confirm it fails on main's workflow; then change the step.
- Step 2 changes: the owner's step is the organization setting for tokenless uploads, not a repository secret.
- Step 3 becomes: [executive] After merge, verify this PR's same-repository upload; after the owner applies the organization setting, confirm an accepted upload from a scheduled or manual main run.
- The executive also checks that the first scheduled run after merge still records `codecov_sha256`. Only scheduled runs execute `Record nightly tools`, so a manual run cannot show it.
- Step 4 and the fourth criterion stay with the executive.
- The lead sentence of "Local regression" in "Verification" ("The new test requires both upload inputs and checks their scope without a credential") is replaced by the revised test contract above.
- The suite command in "Verification" names the removed token test. The revised command is:

```yaml
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_ci_scope_policy.py::test_codecov_upload_is_tokenless_bounded_and_never_gates_ci
    tests/test_ci_scope_policy.py::test_topology_and_mutations &&
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_workflow_permissions_policy.py::test_ci_read_permissions_and_nightly_issue_isolation
```

- Hosted evidence from the implementation PR's Linux `platform` job: `CLI integrity verified`; `Token length: 0` or no such line; the command line showing `--disable-telem`; one coverage file; `Upload queued for processing complete` with no `Upload queued for processing failed:` line after it; the step's outcome `success`; and no signed storage URL in the step's log (`raw_upload_location`, `X-Goog-Signature`, `X-Amz-Signature`, `Signature=`). With verbose off, `status_code=200` no longer appears.
