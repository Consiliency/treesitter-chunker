---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_lock_advisory_floors.py tests/test_python314_lock_wheels.py
    tests/test_release_hygiene_policy.py tests/test_supported_wheel_verification.py
---

# Detailed plan: Lock cryptography 50.0.0, setuptools 84.1.0, wheel 0.46.2 and pbr 7.0.0 (treesitter-chunker#570, part f)

## Task

**Outcome served:** Three packages that reach the lock only through developer tooling stop matching advisories, with no source change. Black is examined and left deferred, with the reason recorded.

Files owned: `uv.lock`, `tests/test_lock_advisory_floors.py`.

Depends on: part a (`plans/detailed-dependency-advisories-570-a.md`) merged; it creates the floor test.

Conflicts with: parts b, c, d and e of this issue (`uv.lock`, the floor test; land one at a time). treesitter-chunker#536 and treesitter-chunker#654 mention `uv.lock`. treesitter-chunker#566 owns the CI Black commands; this plan does not change Black.

Upgrade `cryptography` 45.0.5 → 50.0.0, `setuptools` 80.9.0 → 84.1.0 and `wheel` 0.45.1 → 0.46.2 in `uv.lock`. Move `pbr` 6.1.1 → 7.0.0 in the same lock step so PR smoke can still build the real project artifacts.

## Research summary

Re-scanned on 2026-12-01 against the public OSV API.

| Package (lock) | Advisories and fixed versions | How it reaches the lock | Reached? |
| --- | --- | --- | --- |
| cryptography 45.0.5 | 7: GHSA-r6ph-v2qm-q3c2 (46.0.5), GHSA-m959-cc7f-wv43 (46.0.6), GHSA-p423-j2cm-9vmq (46.0.7), GHSA-537c-gmf6-5ccf (bundled OpenSSL, 48.0.1), GHSA-jwv3-5hgf-82ww and GHSA-m2h6-j472-rp4c (49.0.0), GHSA-g6cj-pr64-35w5 (50.0.0) | `twine` → `keyring` → `secretstorage` (Linux only) | No. Nothing in the repository imports it; release runs only `twine check` (`.github/workflows/release.yml:180`), which opens no keyring. |
| setuptools 80.9.0 | 2: GHSA-h35f-9h28-mq5c (sdist `MANIFEST.in` bypass on macOS file systems, 83.0.0), GHSA-xmj3-9gf7-h52w (Windows path escape in legacy wheel install, 84.1.0) | `bandit` → `stevedore` → `pbr` | The PR smoke fixture in `tests/test_supported_wheel_verification.py:66` invokes the locked backend with `--no-isolation` for both direct and sdist-derived wheels. The release build uses an isolated backend. |
| wheel 0.45.1 | 1: GHSA-8rrh-rw8j-w5fx (`wheel unpack` path traversal, 0.46.2) | dev extra (`pyproject.toml:83`) | The no-isolation build uses the locked tooling. The custom builder imports `WheelFile` at `chunker/build/builder.py:581`. Neither path calls `wheel unpack`. |

Smallest versions with no match: cryptography 50.0.0 (49.0.0 still matches one), setuptools 84.1.0 (83.0.0 still matches one), wheel 0.46.2.

Lock trials on scratch copies (uv 0.13.9), one package at a time:

```console
$ uv lock --upgrade-package cryptography==50.0.0   ->  Updated cryptography v45.0.5 -> v50.0.0
$ uv lock --upgrade-package setuptools==84.1.0     ->  Updated setuptools v80.9.0 -> v84.1.0
$ uv lock --upgrade-package wheel==0.46.2          ->  Updated wheel v0.45.1 -> v0.46.2
```

cryptography 50.0.0 needs `cffi>=2.0.0`, which the lock already has. wheel 0.46.2 gains an edge to the locked `packaging`. The four checks in `tests/test_python314_lock_wheels.py` passed on each trial. They walk reachable edges per platform. The `keyring` edge to `secretstorage` has the marker `sys_platform == 'linux'`, so cryptography can be absent from clean macOS and Windows installs.

The combined four-package trial on the part-a lock retained revision 5. The original three-package trial left the `pbr.json` egg-info writer at pbr 6.1.1. setuptools 82 removed `pkg_resources`, which this writer imports through `pbr/git.py:28`. With setuptools 84.1.0 and its removed module absent, `python -m build --no-isolation --wheel` failed at writer loading with `ModuleNotFoundError: No module named 'pkg_resources'`. The pbr 7.0.0 writer loaded and a scratch wheel built. The review's corrected overlay passed all 350 artifact checks plus 116 release-hygiene checks. Verify both real artifact paths again in the synced implementation environment. [Setuptools 82 release notes](https://setuptools.pypa.io/en/stable/history.html#v82-0-0)

The Linux pip-audit comparison scanned 130 packages in each export. On the part-a base the cryptography, setuptools and wheel rows listed 13, 3 and 1 findings respectively, including duplicates under aliases. All three candidate rows were clean. pbr was clean on both sides and Black retained four entries.

The issue warned that "wheel 0.46 changes modules `chunker/build/builder.py` imports". The 0.46.2 wheel still supplies `wheel/wheelfile.py`. A scratch comparison of `WheelFile(path, "w")`, `.write` and `.writestr` produced the same archive members as 0.45.1. With the candidate first on `PYTHONPATH`:

```console
$ .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_release_hygiene_policy.py -k wheel_builder
3 passed, 113 deselected in 0.75s      # locked 0.45.1
3 passed, 113 deselected in 0.69s      # 0.46.2
```

Those tests are `test_wheel_builder_wheel_path_writes_requires_python` and `test_wheel_builder_zip_fallback_writes_requires_python` (`tests/test_release_hygiene_policy.py:287-298`); the file is on the pull-request smoke list. The 0.46.2 wheel no longer has a `wheel.cli` package (it ships `wheel._commands`); nothing here imports it.

`api/` imports none of these packages; the REST contract is not involved.

**Black stays deferred.** black 25.12.0 matches three advisories: GHSA-3936-cmfr-pm3m (the `--python-cell-magics` value is used unsanitised in a cache file name; fixed 26.3.1), and GHSA-cg8m-r9f2-5wm2 and CVE-2026-31900 (the GitHub Action bundled with Black installs an unvalidated version from `pyproject.toml`; fixed 26.10.1 and 26.3.0). None applies: CI runs `black --check` on fixed paths with no cell-magics option (`.github/workflows/ci.yml:217`), the `psf/black` Action is not used by any workflow, and `[tool.black]` sets no `required-version` (`pyproject.toml:180-208`). An upgrade is not a lock-only step:

- the pin is exact (`black==25.12.0`, `pyproject.toml:74`), so it needs a `pyproject.toml` change;
- a trial lock with `black==26.10.1` also moves `pathspec` 0.12.1 → 1.1.1 and `pytokens` 0.3.0 → 0.4.1, and `pathspec` is a **base runtime** dependency (`pyproject.toml:54`), so the formatter upgrade would move a runtime library across a major version in CI;
- Black 26 reformats files under its new stable style (extent not measured; a whole-tree Black run was too heavy for the planning host).

Trigger to plan it: a Black advisory that applies to how this repository runs Black, or a separate decision to test `pathspec` 1.x.

## Changes

### `uv.lock` (modify)

- Regenerate the four records for `cryptography` 50.0.0, `pbr` 7.0.0, `setuptools` 84.1.0 and `wheel` 0.46.2. Review the complete diff against the rebased parent.

### `tests/test_lock_advisory_floors.py` (modify)

- `ADVISORY_FLOORS` — modify — add `"cryptography": ("50.0.0", "GHSA-g6cj-pr64-35w5 and six earlier, see treesitter-chunker#570")`, `"setuptools": ("84.1.0", "GHSA-h35f-9h28-mq5c, GHSA-xmj3-9gf7-h52w")`, `"wheel": ("0.46.2", "GHSA-8rrh-rw8j-w5fx")`.

No change under `chunker/`, `api/`, or to Black, `.pre-commit-config.yaml` or `pyproject.toml`.

## Documentation impact

None — developer-tooling lock change with no source, contract or published-floor change.

## Dependencies & order

1. Start from a rebased parent containing part a. Use `Refs treesitter-chunker#570` in the PR. In one Linux Bash session load the setup and the `audit_lock` and `check_row` functions from part a's Verification. Before editing, set `base_sha=$(git merge-base origin/main HEAD)`, run `audit_lock base` and the four base checks below. Save the IDs and aliases on all four rows and record Black separately.
2. Generate with `uvx uv@0.13.9 lock --upgrade-package cryptography==50.0.0 --upgrade-package setuptools==84.1.0 --upgrade-package wheel==0.46.2 --upgrade-package pbr==7.0.0`. This generator preserves revision 5. Check with `uvx uv@0.12.11 lock --check`, then `uvx uv@0.12.11 sync --locked --all-extras` in the implementation worktree. Stop on unrelated record or header changes.
3. Add the three advisory rows in the same commit. pbr is a build compatibility dependency. Its oracle is the artifact fixture. Repeat the Linux audit on the actual candidate and repeat the pair after a rebase.
4. [executive] Once the candidate is pushed, retain the PR smoke result for the no-isolation artifacts. At the next planned release the separate isolated `python -m build` and `twine check` run as usual (`.github/workflows/release.yml:177-180`).

## Verification

For the first build check after syncing, run `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_supported_wheel_verification.py::test_real_wheel_matches_trusted_source`. The full verifier in the candidate command also checks the remaining artifact contracts.

```bash
# After audit_lock base, before regeneration
check_row base cryptography 45.0.5 present GHSA-g6cj-pr64-35w5 GHSA-537c-gmf6-5ccf GHSA-jwv3-5hgf-82ww GHSA-m2h6-j472-rp4c GHSA-p423-j2cm-9vmq GHSA-m959-cc7f-wv43 GHSA-r6ph-v2qm-q3c2
check_row base setuptools 80.9.0 present GHSA-h35f-9h28-mq5c GHSA-xmj3-9gf7-h52w
check_row base wheel 0.45.1 present GHSA-8rrh-rw8j-w5fx
check_row base pbr 6.1.1 clean

# On the synced candidate
uvx uv@0.12.11 lock --check
git diff "$base_sha" -- uv.lock
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_lock_advisory_floors.py tests/test_python314_lock_wheels.py tests/test_release_hygiene_policy.py tests/test_supported_wheel_verification.py
.venv/bin/python -c "from importlib.metadata import version; assert [version(n) for n in ('setuptools','wheel','pbr')] == ['84.1.0','0.46.2','7.0.0']"
.venv/bin/python -m twine --version
.venv/bin/python -m ruff check tests/test_lock_advisory_floors.py
.venv/bin/python -m black --check tests/test_lock_advisory_floors.py
audit_lock candidate
check_row candidate cryptography 50.0.0 clean
check_row candidate setuptools 84.1.0 clean
check_row candidate wheel 0.46.2 clean
check_row candidate pbr 7.0.0 clean
```

Check the three installed build-tool versions with the synced interpreter on each supported platform (on Windows use `.venv/Scripts/python.exe`). The cryptography **lock** floor applies everywhere. On Linux x86-64 also exercise the marker-selected imports:

```bash
.venv/bin/python -W error -c "from importlib.metadata import version; assert version('cryptography') == '50.0.0'; import secretstorage.dhcrypto, keyring.backends.SecretService"
```

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| substitute the rebased parent's lock in a disposable copy | `test_locked_versions_meet_advisory_floors[cryptography]`, `[setuptools]` and `[wheel]` |
| `chunker/build/builder.py:619`: delete the `Requires-Python: {_WHEEL_REQUIRES_PYTHON}` line of the `WheelFile` branch | `test_wheel_builder_wheel_path_writes_requires_python` fails while `test_wheel_builder_zip_fallback_writes_requires_python` passes, which shows the `wheel` 0.46.2 path is the one taken |
| in a disposable implementation checkout keep the candidate versions and regenerate with `uvx uv@0.13.9 lock --upgrade-package pbr==6.1.1`, then sync a clean private environment from that lock with CI's uv | `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_supported_wheel_verification.py::test_real_wheel_matches_trusted_source` errors in `artifacts` when the old writer imports `pkg_resources`. The same node passes with pbr 7.0.0. |

## Acceptance criteria

- [ ] The complete diff from the rebased parent changes only cryptography 50.0.0, pbr 7.0.0, setuptools 84.1.0 and wheel 0.46.2, including wheel's `packaging` edge. Revision 5 passes the CI-version lock check.
- [ ] `tests/test_release_hygiene_policy.py` passes in full, including both wheel-builder tests, with no skip of `test_wheel_builder_wheel_path_writes_requires_python`.
- [ ] The PR smoke suite passes and the synced candidate passes the complete real-wheel verifier (350 cases on the reviewed Linux base), including `test_real_wheel_matches_trusted_source`. All three mutations produce their specified failures.
- [ ] The platform-aware installed-version and Linux SecretStorage checks pass. The base and candidate Linux audits cover all four packages. The three affected rows clear their findings and pbr remains clean. Record any remaining Black matches separately.

## Owner decisions

None. Leaving Black deferred keeps the status quo the issue already records. Build-time floors for consumers (`setuptools>=61.0`, `wheel` in `[build-system]`) fall under decision 1 in part a.

Future maintenance: stevedore 5.4.1 supplies the edge to pbr, which brings in setuptools. Stevedore 5.5.0 drops that edge. Before a later upgrade removes the last path, declare setuptools in the dev extra so the no-isolation fixture still has its backend and retain the setuptools floor row. That metadata change belongs to the later upgrade. [Stevedore 5.5.0 release metadata](https://pypi.org/pypi/stevedore/5.5.0/json)
