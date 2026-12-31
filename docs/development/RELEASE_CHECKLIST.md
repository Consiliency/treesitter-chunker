# Release Checklist

> Maintainer/internal documentation. This page is intentionally omitted from
> public navigation and is linked from packaging and deployment guidance.

Use this checklist for a production PyPI release of the main `treesitter-chunker`
package. The grammar companions have their own workflows and tags; see
[packaging](../packaging.md#current-release-model).

## Before You Release

- the CI workflow is green on the exact release commit; start it manually, because
  a push to `main` does not run it
- choose one `TARGET_VERSION` in `X.Y.Z` form
- `pyproject.toml` has `TARGET_VERSION`
- the `chunker/__init__.py` fallback, `chunker/_version.py` mirrors, and
  project entry in `uv.lock` match `TARGET_VERSION`
- `_WHEEL_PAYLOAD_VERSION` in `chunker/build/builder.py` and the versions in
  `tests/test_supported_wheel_verification.py` match `TARGET_VERSION`
- the top `CHANGELOG.md` heading matches `TARGET_VERSION`; no workflow checks this
- no uncommitted local changes remain in the release branch

## Release Prep

```bash
TARGET_VERSION=X.Y.Z  # Use the version in pyproject.toml
uv run --locked --all-extras pytest tests/test_phase13_contracts.py -q
uv run --locked --all-extras python -m build --outdir "dist/phase9-release-check-${TARGET_VERSION}"
uv run --locked --all-extras python -m twine check "dist/phase9-release-check-${TARGET_VERSION}"/*
```

Confirm the fresh wheel and sdist filenames both contain `TARGET_VERSION`.

## Standard Tag Release

```bash
git checkout main
git pull --ff-only
git tag vX.Y.Z
git push origin vX.Y.Z
```

Expected behavior:

- `.github/workflows/release.yml` builds distributions once
- the workflow creates a GitHub Release
- the workflow publishes to PyPI using trusted publishing

## Manual Release Dispatch

Use `workflow_dispatch` only when you intentionally want a controlled release run.

- the entered version must match `pyproject.toml`
- the release prep commit and local validation should already be complete
- prerelease runs should be used only for prerelease artifacts and validation; they
  create a GitHub Release, skip the PyPI version check and do not publish to PyPI
- production publishing still follows the guarded release workflow

## Guards That Must Pass

- tag format is `vX.Y.Z`
- tag version matches `pyproject.toml`
- version does not already exist on PyPI
- build and package checks succeed
- the release workflow's Python 3.14 full validation succeeds
- the wheel installs from hashed locked requirements outside the source checkout
  on Python 3.14
- uploaded distribution checksums are present and verified before publication
- the main package remains PyPI-only in 11.0.1: native package tag/build/upload paths are absent and
  manual native dispatch fails with the suspension notice; re-enablement requires
  every native rebuild gate in `docs/packaging.md`
- wheel artifact workflow uploads artifacts only and does not publish to PyPI

## Release Hygiene Gates

- `uv run --locked --all-extras --with mkdocs --with mkdocs-material --with mkdocstrings-python mkdocs build --strict --site-dir "$(mktemp -d)"`
- `uv run --locked --all-extras pytest tests/test_release_hygiene_policy.py tests/test_auto.py tests/test_fallback_chunking.py tests/test_overlapping_fallback.py -q`
- no xpass results in focused tests or smoke validation; any xfail is listed in the capped `docs/development/xfail-inventory.md` with its clearing phase

## Registry Compatibility Gates

- `uv run --locked --all-extras pytest -W error::DeprecationWarning tests/test_registry_fallback.py tests/test_registry.py -q`
- `uv run --locked --all-extras pytest -W error::DeprecationWarning tests/test_factory.py tests/test_parser.py tests/test_chunking.py -q`
- `uv run --locked --all-extras pytest -W error::DeprecationWarning tests/test_cli.py tests/test_boundary_ir_golden_snapshots.py -q`

## Local-First Validation

- `uv run --locked --all-extras ruff check chunker/ chunker/build/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site`
- `uv run --locked --all-extras black --check chunker/ chunker/build/__init__.py chunker/build/builder.py chunker/build/platform.py chunker/build/system.py cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py`
- `uv run --locked --all-extras python scripts/mypy_gate.py`
- `uv run --locked --all-extras mypy --follow-imports=silent --allow-untyped-defs --allow-incomplete-defs --allow-untyped-calls --check-untyped-defs --no-pretty --no-error-summary --show-error-codes tools/sync_governed_test_transport.py`
- `uv run --locked --all-extras python scripts/run_ci_smoke.py`
- `uv run --locked --all-extras python scripts/run_platform_core.py --platform linux`
- `uv run --locked --all-extras python scripts/run_full_suite.py` (nightly tier; includes `spec_tests/`)
- `ssh win 'powershell -NoProfile -Command "cd $HOME\\code\\treesitter-chunker; git fetch origin; git checkout main; git pull --ff-only; uv run --locked --all-extras python scripts/run_windows_preflight.py"'`

Confirm `git status --short` is clean before creating or pushing the release tag. Ignored package artifacts under `dist/` may remain locally.

## After Release

- confirm the GitHub Release exists with expected artifacts
- confirm the new version is visible on PyPI
- test installation from PyPI in a clean environment
- check the installed version with
  `python -c "from importlib.metadata import version; print(version('treesitter-chunker'))"`
- run `treesitter-chunker --help` and chunk a real source file with
  `treesitter-chunker chunk example.py --lang python --json`

## If Release Fails

- tag/version mismatch: fix `pyproject.toml` or retag
- version already exists: bump version and retry with a new tag
- build issue: reproduce locally with `uv run --locked --all-extras python -m build` and `uv run --locked --all-extras python -m twine check dist/*.whl dist/*.tar.gz`


CI routing (Consiliency/treesitter-chunker#647): the CI workflow owns the
`test`, three platform checks, `controlled-linux`, `policy`, `docs`, and
`CI gate` checks. Branch protection requires only `CI gate`. PRs that change only
lightweight prose skip the test, platform and `controlled-linux` lanes; every
other PR runs them all.
Stacked code PRs run the full 3-OS matrix, even when only prose differs from
their parent. Unknown paths, executable documentation and deleted build inputs
run all lanes. The gate rejects failed, cancelled or unexpectedly skipped jobs.
`[skip ci]` leaves the gate pending, which blocks merge.

Manual CI dispatch runs the full `tests/` and `spec_tests/` suites on Linux,
macOS and Windows with Python 3.14. Require fresh release-specific full
evidence on the exact release candidate. The daily main check may cite a
successful scheduled full from the same repository, SHA, tree and workflow
revision. It verifies the expected jobs, reports and runner/tool inputs. The
full must have finished less than 48 hours before the tick. First and every
third tick on a SHA run full, as do input drift, prior failure or cancellation,
missing evidence and inconclusive authorization checks. Use a full run when
GitHub's twice-daily deployment record shows a rollout or is over 10 hours old.
A rollout can begin after the last refresh. A skip preserves the original
completion time. Hosted images and external tooling can change between samples,
so only a fresh full exercises today's environment. Check that the schedule
started and use manual full dispatch to recover a missed tick.
Interpreters stay fixed across events. Main publication builds its docs artifact
once for deployment; it does not run another test suite. Publication may coalesce
pending revisions while an active deploy finishes. A targeted three-OS cache
warmer and nightly maintain language-pack caches; eviction and a cold new key
can still require working upstream downloads.
