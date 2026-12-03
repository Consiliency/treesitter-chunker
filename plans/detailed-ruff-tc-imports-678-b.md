---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_import_surface_oracle.py
    tests/test_phase14_contract_compliance.py
    tests/test_phase15_contract_compliance.py
    tests/test_template_generator_contract_compliance.py
    tests/test_grammar_download.py
    tests/test_phase10_interface_compatibility.py
    tests/test_phase15_base_extractor.py
    tests/test_phase15_languages.py
    tests/integration/phase9
---

# Detailed plan: Move the 12 typing-only imports outside the audited runtime contract (treesitter-chunker#678, part b)

## Task

**Outcome served:** standalone: twelve imports move under `if TYPE_CHECKING:`. Declared exports, the audited public signatures and type-hint lookups, and pytest fixture collection remain usable. Introspection of a private helper can now raise `NameError`.

Files owned: `chunker/context/languages/javascript.py`, `chunker/debug/interactive/chunk_debugger.py`, `chunker/debug/interactive/node_explorer.py`, `chunker/debug/visualization/ast_visualizer.py`, `chunker/performance/optimization/incremental.py`, `chunker/rules/engine.py`, `tests/integration/phase9/base.py`, `tests/test_grammar_download.py`, `tests/test_phase10_interface_compatibility.py`, `tests/test_phase15_base_extractor.py`, `tests/test_phase15_languages.py`, `tests/fixtures/import_surface/tc678_ledger.json`, `CHANGELOG.md`.

Depends on: part a (`plans/detailed-ruff-tc-imports-678-a.md`) merged: the probe, smoke-listed oracle and both fixtures must exist.

Conflicts with: `CHANGELOG.md` is edited by most open plans (treesitter-chunker#815, treesitter-chunker#812, treesitter-chunker#643, treesitter-chunker#543, treesitter-chunker#357 among them); rebase the `## [Unreleased]` block. treesitter-chunker#69 may touch the same test files. Parts c, d and e touch none of these files.

Apply the decisions from part f for the six package files and five test files assigned to this part: 8 package names and 4 test names go under `if TYPE_CHECKING:`; the 5 other findings in those files stay at runtime with a reason comment. Record the 8 package names in the ledger and the CHANGELOG.

## Research summary

Measured on `6d169ec5` (see part a for the method). In these eleven files ruff reports 17 findings:

| File:line | Import | Decision | Why |
|---|---|---|---|
| `chunker/context/languages/javascript.py:3` | `tree_sitter.Node` | move | 35 name references in private methods and their nested functions |
| `chunker/debug/interactive/chunk_debugger.py:11` | `tree_sitter.Node` | move | private methods only |
| `chunker/debug/interactive/chunk_debugger.py:15` | `chunker.types.CodeChunk` | move | private methods only |
| `chunker/debug/interactive/node_explorer.py:14` | `tree_sitter.Tree` | move | one use: `self.current_tree: Tree \| None` at line 46, never evaluated |
| `chunker/debug/interactive/node_explorer.py:14` | `tree_sitter.Node` | keep | field of dataclass `NodeInfo` (line 24); `inspect.signature(NodeInfo)` needs it |
| `chunker/debug/visualization/ast_visualizer.py:17` | `tree_sitter.Node` | move | private methods only |
| `chunker/debug/visualization/ast_visualizer.py:21` | `chunker.types.CodeChunk` | keep | `ASTVisualizer.visualize_file` |
| `chunker/performance/optimization/incremental.py:6` | `tree_sitter.Parser` | move | one private method |
| `chunker/performance/optimization/incremental.py:6` | `tree_sitter.Tree` | keep | `IncrementalParser.parse_incremental` |
| `chunker/rules/engine.py:7` | `tree_sitter.Node` | move | two private methods |
| `chunker/rules/engine.py:7` | `tree_sitter.Tree` | keep | `DefaultRuleEngine.apply_rules` |
| `chunker/rules/engine.py:12` | `.custom.BaseRegexRule` | move | one private method |
| `tests/integration/phase9/base.py:14` | `chunker.types.CodeChunk` | move | static helper methods at lines 480, 492, 507; not fixtures or tests |
| `tests/test_grammar_download.py:9` | `...download_contract.DownloadProgress` | move | nested function at line 115 |
| `tests/test_phase15_base_extractor.py:6` | `tree_sitter.Node` | move | methods of helper class `SimpleMetadataExtractor` |
| `tests/test_phase15_languages.py:6` | `tree_sitter.Node` | move | same helper class |
| `tests/test_phase10_interface_compatibility.py:30` | `chunker.types.CodeChunk` | keep | return annotation of fixture `sample_chunks` (line 38) |

Evidence, all from `git archive` copies in scratch:

- With the edits below applied, `ruff check --select TC001,TC002` and the full `ruff check` pass on the eleven files and `black --check` leaves them unchanged.
- On the end-state copy of the series (these edits plus the comments of parts c to e): exactly the 8 package names below leave their module namespaces, no `__all__` changes, the original 341-module walker recorded 3,502 callables with zero signature `NameError`s; the complete 344-module comparison in part a checks 3,503 and adds zero signature or type-hint failures, and the suite command passes (257 tests outside the oracle file).
- Moving the kept test import instead fails collection: `ERROR tests/test_phase10_interface_compatibility.py::TestPhase10InterfaceCompatibility` with `NameError: name 'CodeChunk' is not defined`.
- No tracked file imports one of the 8 names through these modules. The imports that do exist (`DefaultRuleEngine`, `NodeExplorer`, `Prompt`, `ASTVisualizer`, `IncrementalParser`, the JavaScript context classes) are untouched.

The reviewer ran the module tests listed under Verification on a copy with these edits, including the debug REPL contract: 114 passed.

## Changes

Reason comment text is fixed: `  # noqa: TC00x  # public signature` or `  # noqa: TC001  # pytest signature`. Put each `if TYPE_CHECKING:` block after the last module-level import, separated by one blank line.

### `chunker/context/languages/javascript.py` (modify)
- line 3 `from tree_sitter import Node` — modify — replace with `from typing import TYPE_CHECKING`.
- after line 9 (`from chunker.interfaces.context import ContextItem, ContextType`) — add — `if TYPE_CHECKING:` / `    from tree_sitter import Node`.

### `chunker/debug/interactive/chunk_debugger.py` (modify)
- line 6 — modify — `from typing import TYPE_CHECKING, Any`.
- line 11 `from tree_sitter import Node` and line 15 `from chunker.types import CodeChunk` — delete.
- after `from chunker.parser import get_parser` — add — `if TYPE_CHECKING:` / `    from tree_sitter import Node` / blank / `    from chunker.types import CodeChunk`.

### `chunker/debug/interactive/node_explorer.py` (modify)
- after line 6 (`from pathlib import Path`) — add — `from typing import TYPE_CHECKING`.
- line 14 — modify — `from tree_sitter import Node  # noqa: TC002  # public signature`.
- after `from chunker.parser import get_parser` — add — `if TYPE_CHECKING:` / `    from tree_sitter import Tree`.

### `chunker/debug/visualization/ast_visualizer.py` (modify)
- line 7 — modify — `from typing import TYPE_CHECKING, Any`.
- line 17 `from tree_sitter import Node` — delete.
- line 21 — modify — `from chunker.types import CodeChunk  # noqa: TC001  # public signature`.
- after line 21 — add — `if TYPE_CHECKING:` / `    from tree_sitter import Node`.

### `chunker/performance/optimization/incremental.py` (modify)
- after line 4 (`import logging`) — add — `from typing import TYPE_CHECKING`.
- line 6 — modify — `from tree_sitter import Tree  # noqa: TC002  # public signature`.
- after line 12 (`from chunker.types import CodeChunk`) — add — `if TYPE_CHECKING:` / `    from tree_sitter import Parser`.

### `chunker/rules/engine.py` (modify)
- line 5 — modify — `from typing import TYPE_CHECKING, Any`.
- line 7 — modify — `from tree_sitter import Tree  # noqa: TC002  # public signature`.
- line 12 `from .custom import BaseRegexRule` — modify — replace with `if TYPE_CHECKING:` / `    from tree_sitter import Node` / blank / `    from .custom import BaseRegexRule`.

### `tests/integration/phase9/base.py` (modify)
- line 6 — modify — `from typing import TYPE_CHECKING, Any`.
- line 14 `from chunker.types import CodeChunk` — modify — replace with a blank line, then `if TYPE_CHECKING:` / `    from chunker.types import CodeChunk`.

### `tests/test_grammar_download.py` (modify)
- after line 4 (`from pathlib import Path`) — add — `from typing import TYPE_CHECKING`.
- line 9 (the `DownloadProgress` import) — delete.
- after the `from chunker.grammar.download import ...` line — add — `if TYPE_CHECKING:` / `    from chunker.contracts.download_contract import DownloadProgress`.

### `tests/test_phase15_base_extractor.py` and `tests/test_phase15_languages.py` (modify)
- line 3 — modify — `from typing import TYPE_CHECKING, Any`.
- line 6 `from tree_sitter import Node` — delete.
- after `from chunker.parser import get_parser` — add — `if TYPE_CHECKING:` / `    from tree_sitter import Node`.

### `tests/test_phase10_interface_compatibility.py` (modify)
- line 30 — modify — `from chunker.types import CodeChunk  # noqa: TC001  # pytest signature`.

### `tests/fixtures/import_surface/tc678_ledger.json` (modify)
- `kept` / `moved` — modify — move these 8 entries from `kept` to `moved` (keep both lists sorted; 107 and 8 afterwards):
  `chunker.context.languages.javascript:Node`, `chunker.debug.interactive.chunk_debugger:CodeChunk`, `chunker.debug.interactive.chunk_debugger:Node`, `chunker.debug.interactive.node_explorer:Tree`, `chunker.debug.visualization.ast_visualizer:Node`, `chunker.performance.optimization.incremental:Parser`, `chunker.rules.engine:BaseRegexRule`, `chunker.rules.engine:Node`.
  Expected SHA-256 after the edit (`json.dumps(..., indent=1)` plus newline): `93663a57d607f602b81afadd341f3e7c55f943818360a522930608648285cf03`.

## Documentation impact

- `CHANGELOG.md` — add — a `## [Unreleased]` heading above `## [8.0.0] - 2026-12-01` if absent, with under `### Changed`:

```markdown
- Eight annotation-only imports now sit under `if TYPE_CHECKING:`
  (treesitter-chunker#678), so these names are no longer attributes of the
  modules that imported them. Import `Node`, `Tree` and `Parser` from
  `tree_sitter`, `CodeChunk` from `chunker.types` and `BaseRegexRule` from
  `chunker.rules.custom`. Affected: `chunker.context.languages.javascript`
  (`Node`), `chunker.debug.interactive.chunk_debugger` (`Node`, `CodeChunk`),
  `chunker.debug.interactive.node_explorer` (`Tree`),
  `chunker.debug.visualization.ast_visualizer` (`Node`),
  `chunker.performance.optimization.incremental` (`Parser`) and
  `chunker.rules.engine` (`Node`, `BaseRegexRule`). Declared exports and the audited public
  callable signatures are preserved. Introspection of private helpers
  annotated with a moved name can now raise `NameError`.
```

`tests/test_call_resolution_surface.py:357` reads the `## [8.0.0]` section by name, so a heading above it is safe.

## Dependencies & order

Part a first. Source edits and the ledger edit must be in the same commit: the ledger test fails if either is missing. Independent of parts c and d. Part e needs this part.

## Verification

Check headroom first (`free -h`, `/proc/loadavg`). Run serially.

```bash
B="chunker/context/languages/javascript.py chunker/debug/interactive/chunk_debugger.py chunker/debug/interactive/node_explorer.py chunker/debug/visualization/ast_visualizer.py chunker/performance/optimization/incremental.py chunker/rules/engine.py tests/integration/phase9/base.py tests/test_grammar_download.py tests/test_phase10_interface_compatibility.py tests/test_phase15_base_extractor.py tests/test_phase15_languages.py"
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 $B          # All checks passed!
RAYON_NUM_THREADS=2 .venv/bin/ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
BLACK_NUM_WORKERS=1 .venv/bin/black --check $B                             # 11 files would be left unchanged.
# suite command (front matter): all pass
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_custom_rules.py tests/test_debug_tools.py tests/test_node_explorer_contract.py tests/unit/context/test_context_factory.py tests/test_perf_incremental_language.py tests/test_performance_features.py tests/test_debug_repl_contract.py
.venv/bin/python scripts/mypy_gate.py                                      # no new errors
```

Rebuild the pre-series comparison independently in each branch. Run from the repository root with inherited disk `TMPDIR`. The pinned revision predates the moves even when rebuilding for part e. Both subprocesses verify the loaded package's source root.

```bash
(
set -eu -o pipefail
scratch="$(mktemp -d)"
trap 'rm -rf -- "$scratch"' EXIT
mkdir "$scratch/base"
git archive 6d169ec5ce56a3046f0639d43a51808ccaf74204 chunker | tar -x -C "$scratch/base"
.venv/bin/python -B tests/import_surface_probe.py --source-root "$scratch/base" > "$scratch/before.json"
.venv/bin/python -B tests/import_surface_probe.py --source-root . > "$scratch/after.json"
.venv/bin/python -B tests/import_surface_probe.py --diff "$scratch/before.json" "$scratch/after.json" > "$scratch/diff.json"
.venv/bin/python -B - "$scratch/diff.json" <<'PY'
import json, sys
from pathlib import Path
diff = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
ledger = json.loads(Path("tests/fixtures/import_surface/tc678_ledger.json").read_text(encoding="utf-8"))
added = sorted({entry.split(":")[0] + ":TYPE_CHECKING" for entry in ledger["moved"]})
assert len(ledger["moved"]) == 8 and len(added) == 6
assert diff == {"removed": ledger["moved"], "added": added, "all_changed": [],
                "new_signature_errors": [], "new_hint_errors": []}, diff
PY
)
```

If other package changes have landed since 8.0.0, keep the pinned comparison and identify their delta separately by running the same probe on the implementation branch's base. Require the b-only diff to match the eight reviewed removals and six additions exactly. Never absorb an unrelated difference into the migration ledger.

Discriminating mutations (apply, run, confirm, `git restore`):

| # | Mutation | Must fail |
|---|---|---|
| 1 | `chunker/performance/optimization/incremental.py`: change the runtime import back to `from tree_sitter import Parser, Tree  # noqa: TC002  # public signature` | `test_moved_names_are_type_checking_only` (lists `chunker.performance.optimization.incremental:Parser`) |
| 2 | `chunker/rules/engine.py`: delete the runtime `Tree` import and write `from tree_sitter import Node, Tree` in the `TYPE_CHECKING` block | `test_public_signatures_resolve` and `test_public_type_hints_resolve` (both list `chunker.rules.engine:DefaultRuleEngine.apply_rules`), plus `test_kept_names_stay_importable` (lists `chunker.rules.engine:Tree`) |
| 3 | `chunker/rules/engine.py`: delete the comment on the runtime `Tree` import | `ruff check --select TC001,TC002 chunker/rules/engine.py` reports TC002 for `tree_sitter.Tree` |
| 4 | `tests/test_phase10_interface_compatibility.py`: move the `CodeChunk` import under `TYPE_CHECKING` | collection of that file errors with `NameError: name 'CodeChunk' is not defined` |
| 5 | `tests/test_phase10_interface_compatibility.py` line 30: delete the trailing `  # pytest signature` while keeping the TC001 directive | `test_tc_noqa_carries_reason` |

The original scratch run confirmed the moved-name, kept-name, signature, Ruff and collection failures. With the focused oracle, mutation 2 also loses a previously resolvable type hint. Run the five checks independently.

## Acceptance criteria

- [ ] `ruff check --select TC001,TC002` on the eleven files reports no finding, and the canonical CI ruff and black commands pass.
- [ ] The probe diff shows exactly the 8 listed names removed, no `__all__` change and no new signature or type-hint error.
- [ ] The suite command passes, including `test_moved_names_are_type_checking_only` with 8 `moved` and 107 `kept` ledger entries.
- [ ] `CHANGELOG.md` names every removed attribute under `## [Unreleased]` / `### Changed`.
- [ ] Mutations 1 to 5 each fail as stated.

## Owner decisions

1. **Removing 8 incidental module attributes in an 8.x release.** Default (designed in): move them, with the CHANGELOG entry above. Alternative: keep them at runtime with a local backward-compatibility reason for each retained attribute; then this part edits only comments in the six package files, the ledger stays at 115 `kept`, no CHANGELOG entry is needed, and the test-file edits are unchanged. Consequence of the default: `from chunker.rules.engine import Node` and the seven like it raise `ImportError`; no tracked code or document does that.

Decision 1 of part a governs the four package keeps. The fifth keep is required for fixture collection.

## Execution Policy

- execute: effort=low, reason=eleven small import edits fixed by this plan, one fixture edit, one changelog entry
