---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_import_surface_oracle.py
---

# Detailed plan: Classification rule and import-surface oracle for ruff TC001/TC002 (treesitter-chunker#678, part a)

## Task

**Outcome served:** contributors can classify each typing-only import against runtime consumers. Pull-request smoke tests protect the audited bindings, exports, signatures and type hints.

Files owned: `tests/import_surface_probe.py`, `tests/test_import_surface_oracle.py`, `tests/fixtures/import_surface/tc678_ledger.json`, `tests/fixtures/import_surface/tc678_witnesses.txt`, `CONTRIBUTING.md`, `scripts/run_ci_smoke.py`.

Depends on: no implementation part. Use the reference data in parts f and g. The pre-series source is 8.0.0 (`6d169ec5ce56a3046f0639d43a51808ccaf74204`).

Conflicts with: `CONTRIBUTING.md` is shared with treesitter-chunker#481, treesitter-chunker#566, treesitter-chunker#593, treesitter-chunker#594, treesitter-chunker#610, treesitter-chunker#623, treesitter-chunker#643, treesitter-chunker#644, treesitter-chunker#654, treesitter-chunker#657 and treesitter-chunker#666. Rebase by heading: treesitter-chunker#593 inserts at the same point and treesitter-chunker#481 edits “Verification scratch”. Keep the smoke-list additions from treesitter-chunker#570 and treesitter-chunker#644.

treesitter-chunker#678 asks to remove TC001 and TC002 from the global ruff ignore list, with every finding either moved under `TYPE_CHECKING` or kept at runtime for a stated reason. This part adds the rule and the tooling and changes no product code. The series:

| Part | Content | Files |
|---|---|---|
| a (this) | Rule, probe, oracle, binding and witness fixtures, smoke registration | 4 new, 1 doc, 1 smoke list |
| b | The 12 moves (8 package, 4 test) and the keeps in the same files; CHANGELOG | 11 + ledger + CHANGELOG |
| c | Keeps in `chunker/interfaces`, `chunker/contracts` | 23 |
| d | Keeps in `chunker/metadata`, `languages`, `context`, `analysis` | 31 |
| e | Remaining keeps; remove the global ignore; effective-config test | 27 + 2 |
| f | Appendix: classification table and identity checks (reference only) | none |
| g | Appendix: exact probe and test source, with extraction command (reference only) | none |

## Research summary

**The issue reproduces exactly.** On `6d169ec5`, from the repository root:

```console
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --ignore-noqa --statistics chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
61	TC002	typing-only-third-party-import
59	TC001	typing-only-first-party-import
Found 120 errors.
```

120 findings in 92 files: 115 in 87 files under `chunker/`, 5 in 5 files under `tests/`, none in `cli/` or the three tools. The same run without `--ignore-noqa` gives the same 120, so no ignore comment exists yet. A whole-repository run adds 3 (`examples/custom_plugin_example.py`, `examples/test_config_processor_demo.py`, `scripts/pytest_skip_report.py`); those paths are outside the CI ruff command (`.github/workflows/ci.yml:214`) and are out of scope. Examples and scripts carry 14 other findings across those directories. The three named files are clean under the base configuration and each gains one finding after part e. The ignore entries are `pyproject.toml:368` to `:373`; the target is `pyproject.toml:221`.

**Moving these imports changes runtime behavior on Python 3.14.** None of the 92 files uses `from __future__ import annotations`. Annotations are therefore evaluated lazily (PEP 649), and a name that exists only under `TYPE_CHECKING` raises when they are evaluated. Measured with `.venv/bin/python` 3.14.10 on a module that guards `from tree_sitter import Node`:

```console
FAIL inspect.signature(f): NameError: name 'Node' is not defined
OK   inspect.signature(f, FORWARDREF): (a: Node) -> Node | None
FAIL get_type_hints(f): NameError: name 'Node' is not defined
FAIL inspect.signature(D): NameError: name 'Node' is not defined      # D is a dataclass with a Node field
OK   create_autospec(f)
```

pytest 8.4.1 has the same dependency: a fixture annotated with a guarded name fails collection with `NameError`, raised from `signature(function)` at `_pytest/compat.py:125`.

**Size of the effect.** The original walker reported 341 modules and 3,502 callables. It missed three tracked source files in implicit namespace packages. Running `.venv/bin/python -B tests/import_surface_probe.py --source-root .` on the pinned tree now imports all 344 applicable modules (345 source files minus the CLI entry point), checks 3,503 distinct public callables/classes and finds zero signature `NameError`s. Eight objects already have unsupported signatures (`TypeError` or `ValueError`). Of the 3,503 objects, 214 already raise when `get_type_hints` runs, including `chunker.graph.xref.build_xref` (`CodeChunk`). Its signature still resolves. Compare each operation with its own before-state.

| Tree | Package bindings removed | Declared exports removed | Public signatures raising `NameError` |
|---|---|---|---|
| 8.0.0 | 0 | 0 | 0 |
| All findings moved on an archive copy | 115 | 0 | 376 |
| Reviewed moves | 8 | 0 | 0 |

The reviewed moves introduce zero new type-hint errors in the comprehensive comparison. The 107 package keeps have 98 distinct named runtime witnesses in part f, including two dataclass constructors. A focused run checks only these objects for introspection regressions. Both `inspect.signature` and `get_type_hints` succeed for all 98 on the pinned tree.

With every finding moved, all modules still import, but `tests/test_phase14_contract_compliance.py::TestRegistryCompliance::test_registry_stub_compliance` fails with `NameError: name 'tree_sitter' is not defined`, because it compares `inspect.signature` of contract and stub methods (`tests/test_phase14_contract_compliance.py:34`).

**No finding is a re-export.** None of the 115 names is in the importing module's `__all__`. A scan of `chunker`, `cli`, `api`, `tests`, `examples`, `scripts`, `benchmarks`, `tools`, `profiling`, `packages`, `spec_tests`, `docs/**/*.md` and `README.md` found no import of one of these names through the flagged module and no dotted string naming one.

**Classification** (full table in part f). For every package keep, removing the binding makes `inspect.signature` raise for the public object named in that row. Result: 107 keep, 8 move in `chunker/`; 1 keep (a fixture annotation), 4 move in `tests/`. The 8 package moves are names used only by private helpers or by one local annotation.

**Ruff configuration measurements.** On the pinned CI paths, the default is `strict=false`. Setting `strict=true` gives 107 TC001 and 64 TC002 (51 extra). Ignoring TC002 for `chunker/rules/engine.py` hides both `Tree` (keep) and `Node` (move) and masks future TC002s there. Exempting `tree_sitter` and `chunker.types` alongside `typing` leaves only 16 TC001 and hides ten planned moves.

- Configuring `dataclasses.dataclass` as runtime-evaluated removes 11 findings including movable `node_explorer.Tree`, and creates four TC004s (two in `chunker/boundary/semantic.py`, one in `chunker/clustering/hierarchy.py` and one in `tests/reference_oracle.py`).
- Configuring `abc.abstractmethod` and `pytest.fixture` clears 28 part-c keeps and the fixture keep but introduces three TC004s in `chunker/_internal/vfs.py`, `chunker/languages/normalizers.py` and `chunker/languages/plugin_base.py`. Configuring only `pytest.fixture` clears one finding and adds no TC004.
- Keep the 107 package bindings and one fixture binding with local reasons. These produce 106 directive lines in 86 files. The broad before/after scan is migration evidence. CI checks the named runtime witnesses.

## Changes

Run the extraction command in `plans/detailed-ruff-tc-imports-678-g.md` from the repository root. Its two listings are authoritative. It verifies both digests before writing either file.

### `tests/import_surface_probe.py` (create)

SHA-256 `bdff704233210075b95c6522d7e123e5d700764886ed631cf1d12edb1b5ee53a`. `collect` prepends the requested source root and verifies `chunker.__file__` against that tree. Discover modules from its Python files, normalize package initializers, skip `__main__.py`, import each module, then record names, declared exports, unresolved exports and import failures.

Without `--witnesses`, inspect public-named functions, classes and public methods reachable from public-named modules, including properties and wrapped methods. Record signature failures (including TypeError and ValueError) and type-hint failures separately. With `--witnesses FILE`, exercise only the supplied runtime objects. `--diff BEFORE AFTER` checks both inputs for import/export failures and reports removed/added names, changed exports, new signature failures and new type-hint failures.

### `tests/test_import_surface_oracle.py` (create)

SHA-256 `d29bee556e4e9a722259969d0560747e66f717d6c2553c4cb573d0273c643279`. The `surface` fixture runs the probe in a fresh process with an explicit source root and the focused witness file. The seven tests cover:

- `test_every_chunker_module_imports` checks for import failures and compares recorded names against the exact source-derived module set.
- `test_all_exports_resolve` requires every declared export to exist.
- `test_public_signatures_resolve` and `test_public_type_hints_resolve` check the operations independently on the 98 known-good witnesses.
- `test_kept_names_stay_importable` and `test_moved_names_are_type_checking_only` check the ledger partition and the actual module and export namespaces.
- `test_tc_noqa_carries_reason` requires a nonempty reason on a TC001/TC002 directive in the reviewed keep files. Review verifies that the explanation matches the binding and consumer.

### `tests/fixtures/import_surface/tc678_ledger.json` and `tc678_witnesses.txt` (create)

Generate both from the pinned rows in part f. The ledger starts at 115 kept and zero moved. Part b changes only the binding partition. The separate witness fixture identifies the public functions/methods and annotated classes that must still resolve; it stays fixed through part e.

```bash
.venv/bin/python -B - <<'PY'
import hashlib, json, re
from pathlib import Path

table = Path("plans/detailed-ruff-tc-imports-678-f.md").read_text(encoding="utf-8")
pattern = r"^\| `(chunker/[^`]+\.py):\d+` \| TC00[12] \| `([^`]+)` \| [^|]+ \| (keep|move) \| ([^|]+) \|"
rows = re.findall(pattern, table, re.M)
entries, witnesses = set(), set()
for path, imported, decision, evidence in rows:
    module = path[:-3].replace("/", ".")
    entries.add(f"{module}:{imported.rsplit('.', 1)[-1]}")
    if decision == "keep":
        witness = re.match(r"`([^`]+)`", evidence).group(1)
        witnesses.add(f"{module}:{witness}")
assert len(rows) == len(entries) == 115 and len(witnesses) == 98
out = Path("tests/fixtures/import_surface")
out.mkdir(parents=True, exist_ok=True)
files = [
    ("tc678_ledger.json", json.dumps({"kept": sorted(entries), "moved": []}, indent=1) + "\n",
     "7a4a478c7e2de722a8894f604444e1a77d6d174d89b1fc8b600d55df6981ec85"),
    ("tc678_witnesses.txt", "\n".join(sorted(witnesses)) + "\n",
     "7a8da81eb2d6bb5c5a5d208b02ad0e44eecbe6fc6fbf58c8f518b03c809e3569"),
]
for name, body, digest in files:
    data = body.encode("utf-8")
    assert hashlib.sha256(data).hexdigest() == digest, name
    (out / name).write_bytes(data)
PY
```

### `CONTRIBUTING.md` (modify)

- New subsection `### Typing-only imports` — add — directly before `### Verification scratch` (around line 165). Text:

```markdown
### Typing-only imports

For a TC001 or TC002 finding, identify the imported binding, declared exports,
documented import paths and existing runtime consumers. Check the affected
public functions, methods, annotated classes and module annotations on the
unchanged tree. Inspect callable signatures and run `typing.get_type_hints`
on the affected functions, classes or modules separately:
quoted annotations and ordinary class fields can retain a working signature
while losing a previously successful type-hint lookup.

Try the move in a disposable copy. Repeat each previously successful operation,
exercise its existing consumers and collect any affected pytest fixtures. Run
the import-surface oracle and the affected module tests. Keep a binding that
a supported operation needs. Use the code Ruff reported (TC001 first-party,
TC002 third-party) on its import line and state the actual local reason, such
as a declared export, a type-hint consumer, a public signature or pytest
fixture collection. Document any changed public import path in the changelog.

`tests/fixtures/import_surface/tc678_ledger.json` records the 115 package
bindings measured on 8.0.0. For an intentional removal, move the entry from
`kept` to `moved` with the code and changelog in the same commit. Update the
named witness fixture and its consumer checks with any approved contract change.
```

### `scripts/run_ci_smoke.py` (modify)

Append `"tests/test_import_surface_oracle.py",` to `CI_SMOKE_TESTS` after the Tier 2 Python test. Preserve other concurrent entries. This runs the oracle on code pull requests; part e adds its separate Ruff behavior test to the existing lint-path policy file.

## Documentation impact

- `CONTRIBUTING.md` — add — the rule above.
- `CHANGELOG.md` — none in this part; no user-visible change. Part b adds the entry for the moved names.

## Dependencies & order

Land this part first. Parts b, c and d need only this part and touch disjoint files, so they may land in any order. Part e needs b, c and d. Until part e, TC001 and TC002 stay in the global ignore list; parts b to d check their own files with an explicit `--select`.

## Verification

Check headroom first (`free -h`, at least 6 GiB available; `/proc/loadavg`). `SCRATCH` is a private directory under the disk `TMPDIR` (see "Verification scratch" in `CONTRIBUTING.md`). The serial oracle command is the effective `automation.suite_command`:

```bash
SCRATCH="$(mktemp -d)"
trap 'rm -rf -- "$SCRATCH"' EXIT
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_import_surface_oracle.py      # 7 passed
.venv/bin/python -m pytest -n 2 --timeout=60 -q -p no:cacheprovider tests/test_import_surface_oracle.py  # smoke flags, 7 passed
RAYON_NUM_THREADS=2 .venv/bin/ruff check tests/import_surface_probe.py tests/test_import_surface_oracle.py
BLACK_NUM_WORKERS=1 .venv/bin/black --check scripts/run_ci_smoke.py tests/import_surface_probe.py tests/test_import_surface_oracle.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_lint_path_policy.py tests/test_scratch_root_policy.py tests/test_repo_hygiene.py tests/test_hygiene_reachability.py
.venv/bin/python -B tests/import_surface_probe.py --source-root . > "$SCRATCH/before.json"  # optional record; b and e regenerate independently
```

Discriminating mutations. Apply one, run the suite command, confirm the named failure, then `git restore` the file.

| # | Mutation | Must fail |
|---|---|---|
| 1 | `chunker/interfaces/base.py`: change line 8 to `from typing import TYPE_CHECKING, Any`, delete line 10 (`from tree_sitter import Node`), add `if TYPE_CHECKING:` / `    from tree_sitter import Node` after line 12 | `test_public_signatures_resolve` (lists `chunker.interfaces.base:ASTProcessor.process_node`) and `test_public_type_hints_resolve`, plus `test_kept_names_stay_importable` (lists `chunker.interfaces.base:Node`) |
| 2 | `chunker/rules/__init__.py`: add `"NoSuchExport",` to `__all__` | `test_all_exports_resolve` |
| 3 | `chunker/rules/comment.py` line 5: append `  # noqa: TC002` | `test_tc_noqa_carries_reason` |
| 4 | Ledger: move `"chunker.rules.engine:Node"` from `kept` to `moved` | `test_moved_names_are_type_checking_only` |
| 5 | `chunker/rules/comment.py`: add `import no_such_module_678` as the first import | `test_every_chunker_module_imports` (includes `chunker.rules`) and `test_kept_names_stay_importable` |
| 6 | In a disposable copy, move `semantic_query.py`'s `from .helpers.nearest_tests import nearest_tests` inside `find_candidate_tests` immediately before its use. Confirm the import test passes, then append `raise RuntimeError("namespace import sentinel")` to `chunker/helpers/nearest_tests.py` | `test_every_chunker_module_imports` reports `chunker.helpers.nearest_tests` even without the transitive startup import |
| 7 | In `chunker/interfaces/base.py`, quote `Node` on `ASTProcessor.process_node` and confirm both operations succeed. Then guard only the `Node` import (as in mutation 1) | `test_public_type_hints_resolve` names `ASTProcessor.process_node` although `inspect.signature` of that method still succeeds |

For mutation 5 the import and kept-name tests fail and five pass. Use fresh copies or revert only the disposable mutation between runs.

## Acceptance criteria

- [ ] `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_import_surface_oracle.py` reports 7 passed on the part-a branch.
- [ ] Each of the seven mutations fails the named test and passes again after `git restore`.
- [ ] `tests/fixtures/import_surface/tc678_ledger.json` holds 115 `kept` entries and an empty `moved` list.
- [ ] `git diff --stat origin/main` shows only the six owned files; no file under `chunker/` or `cli/` and not `pyproject.toml`.
- [ ] `CONTRIBUTING.md` contains `### Typing-only imports`, and `scripts/run_ci_smoke.py` includes the oracle in `CI_SMOKE_TESTS`.

## Owner decisions

1. **Public introspection contract.** Default: preserve the audited public signatures and every previously successful affected type-hint lookup. Keep 107 package bindings and move eight. Alternative A keeps `top` and `exported` plus the phase-14 registry binding. Alternative B keeps the 16 `top` rows plus at least the registry's `tree_sitter` and both `Node` bindings in the phase-19 language-plugin contract and stub. Each narrower option can break public introspection. Before offering it, run both compliance tests, remeasure actual removals and failures, revise the oracle and parts b–e, and document the changed contract. Alternative C leaves TC001/TC002 globally ignored: new findings go undetected and the owner must change the issue's acceptance criteria to close it.
2. **Eight incidental module attributes in an 8.x release.** Default: move them with the part-b changelog entry. Direct imports through those six modules cease to work, and private-helper introspection can raise. The alternative keeps all 115 package bindings for compatibility with importers; use that local reason for the eight, leave the ledger unchanged and keep the four test moves.

## Execution Policy

- execute: effort=low, reason=two extracted files, two generated fixtures, contributor guidance and a smoke-list entry
