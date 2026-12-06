---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_import_surface_oracle.py
    tests/test_phase14_contract_compliance.py
    tests/test_phase19_contract_compliance.py::test_language_plugin_contract_compliance
    tests/test_phase15_contract_compliance.py
    tests/test_phase10_interface_compatibility.py
---

# Detailed plan: Mark the runtime-required typing imports in interfaces and contracts (treesitter-chunker#678, part c)

## Task

**Outcome served:** standalone: `ruff check --select TC001,TC002 chunker/interfaces chunker/contracts` reports nothing, every import there stays at runtime, and each one carries the reason.

Files owned: `chunker/contracts/language_plugin_contract.py`, `chunker/contracts/language_plugin_stub.py`, `chunker/contracts/registry_contract.py`, and in `chunker/interfaces/`: `base.py`, `context.py`, `debug.py`, `export.py`, `fallback.py`, `fallback_overlap.py`, `hierarchy.py`, `incremental.py`, `metadata.py`, `multi_language.py`, `optimization.py`, `performance.py`, `query.py`, `query_advanced.py`, `repo.py`, `rules.py`, `semantic.py`, `smart_context.py`, `stubs.py`, `token.py`.

Depends on: part a (`plans/detailed-ruff-tc-imports-678-a.md`) merged. Independent of parts b and d.

Conflicts with: none of the listed open issues is known to edit these import lines. Any plan that edits one of these files only conflicts if it rewrites the same import line.

Add `# noqa: TC00x  # public signature` to the 30 import lines behind the 32 findings in these two packages. Nothing moves: every one of these names is needed by the signature of a public callable (part f lists one callable per finding). The change is comments only.

## Research summary

Measured on `6d169ec5`; the commands below were run on a `git archive` copy with the repository configuration:

```console
$ P="chunker/interfaces chunker/contracts"
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --statistics $P
20	TC001	typing-only-first-party-import
12	TC002	typing-only-third-party-import
Found 32 errors.
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --add-noqa $P
Added 30 noqa directives.
```

An explicit `--select` overrides the global ignore at `pyproject.toml:372`, so this works before part e. Two lines carry two findings each (`chunker/interfaces/debug.py:16`, `chunker/interfaces/rules.py:8`). After the reason suffix and `black`, ruff reports nothing and black changes no file in these packages: no line here grows past 88 characters.

Why keep: these are the abstract contracts that plugins implement. Seven of the modules feed `chunker.interfaces.__all__` (`chunker/interfaces/__init__.py:19` to `:26`). With all 32 imports moved, the probe from part a reports `NameError` from `inspect.signature` for their public methods, and `tests/test_phase14_contract_compliance.py::TestRegistryCompliance::test_registry_stub_compliance` fails with `NameError: name 'tree_sitter' is not defined` (observed on a copy with every finding moved). Eight of the findings are also field types of dataclasses (`ContextItem`, `ChunkChange`, `ChunkDiff`, `CacheEntry`, `CrossLanguageReference`, `ParseCache`, `QueryMatch`, `QueryResult`, `FileChunkResult`, `ChunkHierarchy`); a move would make `inspect.signature` of those classes raise.

## Changes

One mechanical change in all 23 files. Do not edit by hand except where a step says so.

### `chunker/interfaces/*.py` (20 files) and `chunker/contracts/*.py` (3 files) (modify)
- each flagged import line — modify — append `  # noqa: TC001  # public signature` or `  # noqa: TC002  # public signature`.

Steps (Bash). Define `tc_files` from part f's “Preflight and diff checks” block in this shell. Match the 32 expected (repository-relative file, rule, qualified import) tuples before editing. Stop and reclassify any missing or unexpected tuple even when totals match.

```bash
P="$(tc_files c before)" || exit 1
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 --add-noqa $P
.venv/bin/python -B - $P <<'PY'                                                   # expect 23 paths printed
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
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 $P                  # expect "All checks passed!"
```

If black moves a comment onto a closing `)` line, ruff will report that import again; move the comment back to the name's own line inside the parentheses.

## Documentation impact

None — comments only; the rule is documented by part a and the moved names by part b.

## Dependencies & order

Part a first. Any order relative to parts b and d. Part e needs this part.

## Verification

Check headroom first (`free -h`, `/proc/loadavg`). Run serially.

```bash
# Use the exact P from Changes in the same shell.
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 $P
RAYON_NUM_THREADS=2 .venv/bin/ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
BLACK_NUM_WORKERS=1 .venv/bin/black --check $P
grep -Hc "noqa: TC00[12]  # public signature" $P | awk -F: '{n+=$2} END {print n}'   # 30
# suite command (front matter): all pass
```

Independent oracle: from the same shell, run `tc_files c after`. It requires the exact changed path set and AST equality for all 23 package files, then prints `23 files: comments and layout only`.

Discriminating mutations (apply, run, confirm, `git restore`):

| # | Mutation | Must fail |
|---|---|---|
| 1 | `chunker/interfaces/base.py`: delete the comment on `from tree_sitter import Node` | `ruff check --select TC001,TC002 chunker/interfaces/base.py` reports TC002 |
| 2 | `chunker/contracts/registry_contract.py`: change line 4 to `from typing import TYPE_CHECKING, Any` and put `import tree_sitter` under `if TYPE_CHECKING:` | `test_public_signatures_resolve` (lists `chunker.contracts.registry_contract:UniversalRegistryContract.get_parser`), `test_public_type_hints_resolve`, `test_kept_names_stay_importable`, and `tests/test_phase14_contract_compliance.py::TestRegistryCompliance::test_registry_stub_compliance` |
| 3 | `chunker/interfaces/base.py`: delete only the trailing `  # public signature` from the `Node` directive | `test_tc_noqa_carries_reason` |
| 4 | `chunker/interfaces/base.py`: add `_probe = 1` at module level | the syntax-tree check fails naming the file |
| 5 | Guard only `Node` in `chunker/contracts/language_plugin_contract.py` | `test_language_plugin_contract_compliance` fails both parametrizations with `NameError: Node` |
| 6 | Guard only `Node` in `chunker/contracts/language_plugin_stub.py` | the stub parametrization fails on `Node` and the other passes |

The phase-19 control passed both cases. Mutations 5 and 6 were checked independently. Mutation 2's failures were observed on the copy with every finding moved; 1 and 3 were observed on other files with the same code path; 4 follows from the script.

## Acceptance criteria

- [ ] `ruff check --select TC001,TC002 chunker/interfaces chunker/contracts` reports no finding; the canonical CI ruff and black commands pass.
- [ ] The syntax-tree check prints `23 files: comments and layout only`.
- [ ] Exactly 30 lines in the two packages carry `# noqa: TC00x  # public signature`.
- [ ] The suite command passes; the ledger is unchanged.

## Owner decisions

None. Part a governs these rows. Alternative A retains the registry binding in addition to the exported and top witnesses. Alternative B retains the top witnesses, the registry binding, and `Node` in both the language-plugin contract and stub. Re-run the phase-14 and phase-19 tests and remeasure before offering either narrower contract.

## Execution Policy

- execute: effort=low, reason=generated comment-only change checked by a syntax-tree comparison
