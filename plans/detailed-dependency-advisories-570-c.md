---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_lock_advisory_floors.py tests/test_python314_lock_wheels.py
    tests/test_parquet_export.py tests/test_structured_export_integration.py
    tests/test_structured_export_transformers.py
---

# Detailed plan: Lock pyarrow 23.0.1 (treesitter-chunker#570, part c)

## Task

**Outcome served:** The lock carries no pyarrow advisory match, and CI exercises the Parquet exporters on the pyarrow major that clears it.

Files owned: `uv.lock`, `tests/test_lock_advisory_floors.py`.

Depends on: part a (`plans/detailed-dependency-advisories-570-a.md`) merged; it creates `tests/test_lock_advisory_floors.py` and puts it on the pull-request smoke list.

Conflicts with: parts b, d, e and f of this issue (`uv.lock`, the floor test; land one at a time). treesitter-chunker#536 and treesitter-chunker#654 mention `uv.lock`. treesitter-chunker#679 owns the stale packaging templates that still name old pyarrow floors; this plan does not touch them.

Upgrade `pyarrow` 22.0.0 → 23.0.1 in `uv.lock` only. `pyproject.toml:47` stays `pyarrow>=22.0.0`.

## Research summary

Re-scanned on 2026-12-01 against the public OSV API. pyarrow 22.0.0 matches one advisory, GHSA-rgxp-2hwp-jwgg (CVE-2026-25087, high): a use-after-free in Arrow C++ 15.0.0 to 23.0.0 when an IPC **file** is read with pre-buffering enabled. Fixed in 23.0.1. The advisory text says the pre-buffering call "is not exposed in language bindings (Python, Ruby, C GLib), so these bindings are not vulnerable". The documented C++ pre-buffering precondition is absent from the Python exporters: no tracked file uses `pa.ipc`, Feather or `read_feather`; pyarrow is imported only by `chunker/exporters/parquet.py:9-11` and `chunker/export/formats/parquet.py:13-14`, which write Parquet (`pq.write_table`, `pq.write_to_dataset`, `pq.write_metadata`, `pq.ParquetWriter`) and read existing Parquet schema metadata from the caller’s output root with `pq.read_schema` (`chunker/exporters/parquet.py:128`, `:137`). `api/server.py` imports no pyarrow, so the REST contract is not involved.

The value of this part is therefore a clean scan and CI coverage closer to what users install (the floor `pyarrow>=22.0.0` has no cap, so a fresh install resolves 26.0.1 today). 23.0.1 and 26.0.1 both scan clean. Following `70f2ade7` (smallest version that fixes the advisory) the target is 23.0.1.

Lock trial on a scratch copy (uv 0.13.9):

```console
$ uv lock --upgrade-package pyarrow==23.0.1
Resolved 133 packages in 74ms
Updated pyarrow v22.0.0 -> v23.0.1
```

Only the `pyarrow` entry changes (32 lines). `tests/test_python314_lock_wheels.py` passes on the trial lock (4 passed): PyPI has `cp314` wheels for 23.0.1 on `manylinux_2_28_x86_64`, `macosx_12_0_arm64` and `win_amd64`.

Behaviour trial. The `cp314` manylinux wheel of 23.0.1 was unpacked to scratch (sha256 checked against PyPI) and put first on `PYTHONPATH`:

```console
$ .venv/bin/python -m pytest -q -p no:cacheprovider tests/test_parquet_export.py tests/test_structured_export_integration.py
49 passed in 8.16s          # locked 22.0.0
49 passed in 4.62s          # overlay: 23.0.1 in the parent, 22.0.0 in the -I child
```

The Linux overlay run used the installed 22.0.0 for `test_partitioned_export_under_file_descriptor_limit` because its child launches `sys.executable -I`. The three-file review run reported 97 passes under the same overlay limitation. Verify a synced candidate locally and require the three-OS full tier (step 4).

Existing behaviour tests, which read every export back with pyarrow and compare rows, schema and partition layout to the source chunks:

- `tests/test_parquet_export.py` (16 test functions, for example `test_basic_export`, `test_partitioned_string_paths_round_trip`, `test_partitioned_selected_schema_is_preserved`, `test_streaming_export`).
- `tests/test_structured_export_integration.py` (18, for example `test_end_to_end_parquet_export`, `test_parquet_named_partition_roots_and_sidecars`, `test_parquet_stream_batches_and_compression`).
- `tests/test_structured_export_transformers.py` writes with `StructuredParquetExporter` and checks the persisted payload with `pq.ParquetFile` in the Parquet cases of `test_serialized_payload`.

All three run in the full tier.

## Changes

### `uv.lock` (modify)

- `pyarrow` 22.0.0 → 23.0.1 — regenerate with `uv lock`, never hand-edit. No other package may change.

### `tests/test_lock_advisory_floors.py` (modify)

- `ADVISORY_FLOORS` — modify — add `"pyarrow": ("23.0.1", "GHSA-rgxp-2hwp-jwgg")`.

No change under `chunker/` or `api/`. If a Parquet test fails on 23.0.1, do not loosen it; stop and report the failing test and the pyarrow behaviour that changed.

## Documentation impact

The published minimum remains 22.0.0 and the candidate lock tests 23.0.1. The guide calls 21.0.0 the tested partition-formatting minimum (`docs/export-formats.md:486`). Identify it in the PR as historical feature compatibility and track clarification of that pre-existing wording separately.

## Dependencies & order

1. After part a merges, use its Verification helpers in one shell. Run `audit_lock base` and the three Parquet files on 22.0.0. Seed the cross-version dataset below before syncing the candidate. The PR uses `Refs treesitter-chunker#570` without a closing keyword.
2. Generate with `uvx uv@0.13.9 lock --upgrade-package pyarrow==23.0.1` to retain revision 5. Check with `uvx uv@0.12.11 lock --check` and sync the implementation worktree with `uvx uv@0.12.11 sync --locked --all-extras`.
3. Run the Parquet tests and the floor test locally (Verification).
4. `[executive]` After the PR's smoke tier is green, dispatch the full tier once on the branch (`gh workflow run ci.yml --ref <branch>`); it runs the Parquet tests on Linux, macOS and Windows. Trigger: PR open and smoke green.

## Verification

Define this function in the shell with part a’s temporary `audit_dir`. Run `parquet_probe seed` on the base and `parquet_probe update` after syncing the candidate. This uses the actual exporter against one dataset across the two installs.

```bash
parquet_probe() {
    .venv/bin/python -I - "$audit_dir" "$1" <<'PY'
from dataclasses import replace
from pathlib import Path
import sys
import pyarrow as pa
import pyarrow.parquet as pq
from chunker.exporters import ParquetExporter
from chunker.types import CodeChunk

scratch, phase = Path(sys.argv[1]), sys.argv[2]
root = scratch / "partitioned"
sidecar = root / "_common_metadata"
saved = scratch / "schema-before"
writer = ParquetExporter(partition_by=["file_path"])
first = CodeChunk("python", "001", "function_definition", 1, 1, 0, 3, "", "old")
if phase == "seed":
    assert pa.__version__ == "22.0.0"
    writer.export([first, replace(first, file_path="1", content="retained")], root)
    saved.write_bytes(sidecar.read_bytes())
else:
    assert phase == "update" and pa.__version__ == "23.0.1"
    writer.export([replace(first, content="new")], root)
    assert sidecar.read_bytes() == saved.read_bytes()
    schema = pq.read_schema(sidecar)
    assert schema.field("file_path").type == pa.string()
    rows = pq.ParquetDataset(str(root), schema=schema).read().to_pylist()
    assert sorted((r["file_path"], r["content"]) for r in rows) == [("001", "new"), ("1", "retained")]
PY
}
```

```bash
uvx uv@0.12.11 lock --check
git diff origin/main -- uv.lock | grep -E '^[+-](name|version) '   # only the pyarrow version line
.venv/bin/python -c "import pyarrow; print(pyarrow.__version__); raise SystemExit(pyarrow.__version__ != '23.0.1')"
.venv/bin/python -I -c "import pyarrow; print(pyarrow.__version__); raise SystemExit(pyarrow.__version__ != '23.0.1')"
# control: on the unchanged lock (pyarrow 22.0.0) with PYTHONOPTIMIZE=1 exported, both version checks above must exit nonzero
parquet_probe update
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_lock_advisory_floors.py tests/test_python314_lock_wheels.py
.venv/bin/python -m pytest -q -rs -p no:cacheprovider tests/test_parquet_export.py tests/test_structured_export_integration.py tests/test_structured_export_transformers.py
.venv/bin/python -m ruff check tests/test_lock_advisory_floors.py
.venv/bin/python -m black --check tests/test_lock_advisory_floors.py
audit_lock candidate
check_row base pyarrow 22.0.0 present-any GHSA-rgxp-2hwp-jwgg PYSEC-2026-113 CVE-2026-25087
check_row candidate pyarrow 23.0.1 clean
```

At this revision the three Parquet files select 97 cases. On both locks expect 97 passes on Linux/macOS. On Windows expect 96 passes and only `test_partitioned_export_under_file_descriptor_limit` skipped with the existing reason `POSIX file-descriptor limit` (`tests/test_parquet_export.py:468`). Compare the base locally and the candidate in the full tier.

Named mutations. Apply each alone, confirm the failure, then revert:

| Mutation | Test that must fail |
| --- | --- |
| `git checkout origin/main -- uv.lock` (pyarrow back to 22.0.0) | `test_locked_versions_meet_advisory_floors[pyarrow]` |
| `chunker/exporters/parquet.py:238`: write `table.slice(0, 1)` instead of `table` in `pq.write_table(table, sink, compression=self.compression)` | `tests/test_parquet_export.py::test_basic_export` (`len(table) == 3`) |

The second mutation shows the read-back tests still discriminate under the new pyarrow; run it after the lock change.

## Acceptance criteria

- [ ] `uv.lock` differs from `origin/main` only in the `pyarrow` entry, now 23.0.1; `uvx uv@0.12.11 lock --check` exits 0.
- [ ] Both ordinary and isolated imports in the synced candidate print 23.0.1. The three files meet the platform-specific counts above. A dataset written with 22.0.0 retains the untouched partition and original sidecar bytes when the candidate replaces the other partition.
- [ ] The PR links its green Linux, macOS and Windows full-tier run before merge.
- [ ] `test_locked_versions_meet_advisory_floors[pyarrow]` passes, and fails when the lock is reverted.
- [ ] The actual base audit identifies the PyArrow advisory (alias `PYSEC-2026-113`). The audited 23.0.1 row has an empty vulnerability list.

## Owner decisions

None for this part. The consumer-floor question (`pyarrow>=22.0.0` versus `>=23.0.1`) is decision 1 in part a; under that default CI stops exercising the published 22.0.0 floor.
