---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_import_surface_oracle.py
    tests/test_lint_path_policy.py
---

# Detailed plan: Mark the remaining typing imports and enforce TC001/TC002 (treesitter-chunker#678, part e)

## Task

**Outcome served:** standalone: TC001 and TC002 are no longer in the global ruff ignore list, the canonical CI ruff command passes, and a test stops them from being switched off again. This part closes treesitter-chunker#678.

Files owned: `pyproject.toml`, `tests/test_lint_path_policy.py`, and 27 package files:
- `chunker/debug/visualization/chunk_visualizer.py`;
- `chunker/export/`: `database_exporter_base.py`, `formatters.py`, `graph_exporter_base.py`, `json_export.py`, `neo4j_exporter.py`;
- `chunker/fallback/`: `fallback_manager.py`, `intelligent_fallback.py`, `sliding_window_fallback.py`;
- `chunker/hierarchy/`: `builder.py`, `navigator.py`;
- `chunker/performance/enhanced_chunker.py`, `chunker/performance/optimization/batch.py`;
- `chunker/query_advanced.py`, `chunker/smart_context.py`, `chunker/repo/chunker_adapter.py`;
- `chunker/rules/`: `builtin.py`, `comment.py`, `custom.py`, `regex.py`;
- `chunker/semantic/analyzer.py`, `chunker/sliding_window/error_safe_adapter.py`;
- `chunker/strategies/`: `adaptive.py`, `composite.py`, `hierarchical.py`, `semantic.py`;
- `chunker/token/chunker.py`.

Depends on: parts a, b, c and d merged (`plans/detailed-ruff-tc-imports-678-a.md` to `-d.md`). Part a must register `tests/test_import_surface_oracle.py` in `CI_SMOKE_TESTS`. Parts b–d account for the other 88 findings.

Conflicts with: `pyproject.toml` is also edited by treesitter-chunker#570 (dependencies) and treesitter-chunker#643 (pytest markers). Rebase by table. Rebase the lint policy test with treesitter-chunker#566 and preserve its existing checks. The files of part b in `chunker/debug`, `chunker/performance` and `chunker/rules` are deliberately not in this list.

Three changes: add `# noqa: TC00x  # public signature` to the 32 remaining findings; delete the two ignore entries and their comment from `pyproject.toml`; add one parameterized effective-config test.

## Research summary

Measured on `6d169ec5`; the commands below were run on a `git archive` copy with the repository configuration and the path list from Changes:

```console
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --statistics $P
23	TC001	typing-only-first-party-import
 9	TC002	typing-only-third-party-import
Found 32 errors.
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --add-noqa $P
Added 32 noqa directives.
```

Each of the 32 names is needed by the signature of a public callable (part f). Three of the files define objects in `chunker.__all__`: `chunker/fallback/intelligent_fallback.py`, `chunker/query_advanced.py` and `chunker/smart_context.py` (`chunker/__init__.py:23`, `:60`, `:73`).

After the reason suffix and `black`, two single-name imports grow to 89 characters and are wrapped, which leaves the comment on the closing `)` line where ruff no longer honors it (2 findings return): `chunker/fallback/fallback_manager.py:6` and `chunker/fallback/sliding_window_fallback.py:18`. Apply the two exact wrapped forms below after Black.

End state, observed on a copy with parts b to e applied and the ignore entries deleted:

- `ruff check chunker/ chunker/build/ tests/` (no `--select`) passes and `black --check` leaves every file unchanged.
- 106 lines in 86 files carry a reason: 53 `TC001` and 52 `TC002` with `# public signature`, 1 with `# pytest signature`.
- `ruff check --select TC001,TC002 --ignore-noqa --statistics` reports 55 TC001 and 53 TC002: the 108 findings kept on purpose (120 measured minus 12 moved).
- The import-surface file has seven tests after part a. The new effective-config test has seven cases in the existing lint policy file (14 total there on the pinned base). The earlier run of the eight other part-b test paths passed 257 tests.

The ignore entries are `pyproject.toml:368` to `:373`: a four-line comment, then `"TC001"` and `"TC002"`. `"TC003"` at `:367` stays ignored; it is not part of this issue. `"TCH"` is selected at `pyproject.toml:282`.

## Changes

### The 27 package files above (modify)
- each flagged import line — modify — append `  # noqa: TC001  # public signature` or `  # noqa: TC002  # public signature`.

### `chunker/fallback/fallback_manager.py` and `chunker/fallback/sliding_window_fallback.py` (modify)
- the wrapped `chunker.interfaces.fallback` import — modify — final forms:

```python
from chunker.interfaces.fallback import (
    FallbackReason,  # noqa: TC001  # public signature
)
```

```python
from chunker.interfaces.fallback import (
    FallbackConfig,  # noqa: TC001  # public signature
)
```

### `pyproject.toml` (modify)
- `[tool.ruff.lint] ignore` — delete — lines 368 to 373 (the `# TC001/TC002 fire across ~90 modules ...` comment and the `"TC001"`, `"TC002"` entries). Add nothing in their place.

### `tests/test_lint_path_policy.py` (modify)

Add keyword `source: str | None = None` after `cwd: Path` to `_ruff`, and add `input=source,` immediately after `check=False,` in its `subprocess.run` call. Append the following function after two blank lines. Each CI root has a representative filename and each individually listed tool has its own case. The effective Ruff config must produce both diagnostic identities with no selection override. The existing discovery test covers the actual tracked file list.

```python
@pytest.mark.parametrize(
    "filename",
    [
        "chunker/interfaces/base.py",
        "chunker/build/builder.py",
        "cli/main.py",
        "tests/test_phase10_interface_compatibility.py",
        *GOVERNED_TOOLS,
    ],
)
def test_tc_rules_are_enforced(filename: str) -> None:
    source = (
        "from tree_sitter import Node\n\n"
        "from chunker.types import CodeChunk\n\n\n"
        "def convert(node: Node) -> CodeChunk:\n"
        '    """Convert a syntax node."""\n'
        "    raise NotImplementedError\n"
    )
    result = _ruff(
        "check",
        "--no-cache",
        "--output-format",
        "json",
        "--stdin-filename",
        filename,
        "-",
        cwd=ROOT,
        source=source,
    )
    assert result.returncode == 1, result.stderr
    pairs = sorted(
        (item["code"], item["message"].split("`")[1])
        for item in json.loads(result.stdout)
    )
    assert pairs == [
        ("TC001", "chunker.types.CodeChunk"),
        ("TC002", "tree_sitter.Node"),
    ]
```

With the pinned base file and Black formatting, `sha256sum tests/test_lint_path_policy.py` gives `4e591b3a7e870772569a843689b38f7562657e5e1003fc220a09858cb0672c38`. Rebase by function if another approved change touched that file. The oracle source remains exactly as extracted in part a.

Steps (Bash). Define `tc_files` from part f's “Preflight and diff checks” block in this shell. Match the 32 expected (repository-relative file, rule, qualified import) tuples before editing. Stop and reclassify any missing or unexpected tuple even when totals match.

```bash
P="$(tc_files e before)" || exit 1
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 --add-noqa $P
.venv/bin/python -B - $P <<'PY'                                                   # expect 27 paths printed
import re, sys
from pathlib import Path

for path in map(Path, sys.argv[1:]):
    text = path.read_text(encoding="utf-8")
    new = re.sub(r"(# noqa: TC00[12])$", r"\1  # public signature", text, flags=re.M)
    if new != text:
        path.write_text(new, encoding="utf-8")
        print(path)
PY
BLACK_NUM_WORKERS=1 .venv/bin/black -q $P
# Apply the two exact wrapped imports above after Black, then remove the two ignores and add the policy test.
```

## Documentation impact

- `pyproject.toml` — delete — the comment that defers the rules to treesitter-chunker#678.
- `CONTRIBUTING.md` — none; part a already states the rule. `CHANGELOG.md` — none; part b records the only user-visible change.

## Dependencies & order

Parts a to d first. Within this part, mark the 27 files before deleting the ignore entries, in one commit or one pull request, so no commit on `main` fails lint.

- `[executive]` Put `Closes Consiliency/treesitter-chunker#678` in the part-e pull request body, and confirm after merge that treesitter-chunker#678 closed. Trigger: part e ready to merge.

## Verification

Check headroom first (`free -h`, `/proc/loadavg`). Run serially.

```bash
CI="chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site"
RAYON_NUM_THREADS=2 .venv/bin/ruff check $CI                                             # All checks passed!
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 --ignore-noqa --statistics $CI   # 55 TC001, 53 TC002, Found 108 errors.
BLACK_NUM_WORKERS=1 .venv/bin/black --check chunker/ cli/ tests/ scripts/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py
grep -rh "noqa: TC00" chunker cli tests --include=*.py --exclude=test_import_surface_oracle.py | sed 's/.*# noqa/# noqa/' | sort | uniq -c   # 53, 1, 52 as in Research summary
.venv/bin/python scripts/mypy_gate.py                                                    # no new errors
# suite command (front matter): 7 import-surface and 14 lint-policy cases on the pinned base
```

Reproduce **both** comparisons. First run part b's complete comparison, archiving `6d169ec5ce56a3046f0639d43a51808ccaf74204` as the pre-series source root and passing the working tree as the second root. It measures the series change (eight removed, six `TYPE_CHECKING` additions, no export, signature or type-hint regressions). Attribute any unrelated intervening delta as described in b. Then isolate e's effect against its own merge base, which already includes b–d:

```bash
(
set -eu -o pipefail
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
mkdir "$scratch/base"
git archive "$(git merge-base HEAD origin/main)" chunker | tar -x -C "$scratch/base"
.venv/bin/python -B tests/import_surface_probe.py --source-root "$scratch/base" > "$scratch/before-e.json"
.venv/bin/python -B tests/import_surface_probe.py --source-root . > "$scratch/after-e.json"
.venv/bin/python -B tests/import_surface_probe.py --diff "$scratch/before-e.json" "$scratch/after-e.json" > "$scratch/diff.json"
.venv/bin/python -B - "$scratch/diff.json" <<'PY'
import json, sys
from pathlib import Path
diff = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert all(value == [] for value in diff.values()), diff
PY
)
```

Independent oracle: from the same shell, run `tc_files e after`. It requires the exact changed path set and AST equality for all 27 package files, then prints `27 files: comments and layout only`.

Discriminating mutations (apply, run, confirm, `git restore`):

| # | Mutation | Must fail |
|---|---|---|
| 1 | `pyproject.toml`: add the prefix `"TC00",` to global `ignore` | `test_tc_rules_are_enforced` fails all seven cases |
| 2 | `pyproject.toml`: add `"chunker/interfaces/*.py" = ["ALL"]` under `per-file-ignores` | `test_tc_rules_are_enforced[chunker/interfaces/base.py]` |
| 3 | `chunker/strategies/semantic.py`: delete the comment on `from tree_sitter import Node` | the canonical CI ruff command reports TC002, with no `--select` |
| 4 | `chunker/token/chunker.py`: add `from typing import TYPE_CHECKING` and put `import tree_sitter` under `if TYPE_CHECKING:` | `test_public_signatures_resolve` (lists `chunker.token.chunker:TreeSitterTokenAwareChunker.chunk`) and `test_public_type_hints_resolve`, plus `test_kept_names_stay_importable` |
| 5 | `chunker/fallback/fallback_manager.py`: move the comment to the closing `)` line | the canonical CI ruff command reports TC001 for `FallbackReason` |

Control: change the effective selector from `"TCH"` to `"TC"` while preserving the rest of the clean config. All seven behavior cases still pass. The global-prefix mutation fails all seven, and the per-file `ALL` mutation fails the interface case alone. The lost-comment and signature mutations exercise the existing Ruff and import-surface checks.

## Acceptance criteria

- [ ] `pyproject.toml` contains neither `"TC001"` nor `"TC002"`, and the canonical CI ruff and black commands pass.
- [ ] `ruff check --select TC001,TC002 --ignore-noqa --statistics` on the CI paths reports exactly 55 TC001 and 53 TC002, and the reviewed lines carry the public-signature or fixture reason recorded in f (`test_tc_noqa_carries_reason` passes).
- [ ] The syntax-tree check prints `27 files: comments and layout only`, and the e-only probe diff is empty in every list. The pinned cumulative comparison accounts for the eight part-b removals.
- [ ] The oracle reports seven passes. The seven `test_tc_rules_are_enforced` cases pass in the policy and smoke test file.
- [ ] treesitter-chunker#678 is closed by the merged pull request.

## Owner decisions

None new. Decision 1 of part a governs this keep list: under its alternative A the rows marked `public-name` in part f (`chunker/export/database_exporter_base.py`, `formatters.py`, `graph_exporter_base.py`, `neo4j_exporter.py`, `chunker/fallback/fallback_manager.py`, `chunker/performance/enhanced_chunker.py`, `chunker/repo/chunker_adapter.py`) would move instead; under alternative B only `chunker/fallback/intelligent_fallback.py`, `chunker/query_advanced.py` and `chunker/smart_context.py` would keep their imports. Under alternative C of that decision this part is not executed.

## Execution Policy

- execute: effort=low, reason=generated comment-only change, a six-line config deletion and one small test
