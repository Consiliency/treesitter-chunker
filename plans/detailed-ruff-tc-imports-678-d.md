---
automation:
  suite_command: >-
    .venv/bin/python -m pytest -q -p no:cacheprovider
    tests/test_import_surface_oracle.py
    tests/test_phase15_base_extractor.py
    tests/test_phase15_languages.py
---

# Detailed plan: Mark the runtime-required typing imports in metadata, languages, context and analysis (treesitter-chunker#678, part d)

## Task

**Outcome served:** standalone: the 31 files below report no TC001 or TC002 finding, every import in them stays at runtime, and each one carries the reason.

Files owned: the following 31 package files.

- `chunker/analysis/`: `complexity.py`, `coupling.py`, `semantics.py`.
- `chunker/context/`: `extractor.py`, `factory.py`, `filter.py`, `scope_analyzer.py`, `symbol_resolver.py`, `languages/python.py`.
- `chunker/languages/`: `go.py`, `go_plugin.py`, `java.py`, `java_plugin.py`, `ruby.py`, `ruby_plugin.py`.
- `chunker/metadata/`: `extractor.py`, `factory.py`, `metrics.py`, and in `languages/`: `c.py`, `csharp.py`, `go.py`, `java.py`, `javascript.py`, `kotlin.py`, `php.py`, `python.py`, `ruby.py`, `rust.py`, `signature_only.py`, `swift.py`, `typescript.py`.

Depends on: part a (`plans/detailed-ruff-tc-imports-678-a.md`) merged. Independent of parts b and c.

Conflicts with: `chunker/context/languages/javascript.py` belongs to part b and is deliberately not in this list. treesitter-chunker#815 works on language chunking but is not known to edit these import lines.

Add `# noqa: TC00x  # public signature` to the import lines behind the 39 findings in these files. Nothing moves: each name is needed by the signature of a public callable (part f lists one per finding). The change is comments, plus one import that black wraps.

## Research summary

Measured on `6d169ec5`; the commands below were run on a `git archive` copy with the repository configuration and the path list from Changes:

```console
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --statistics $P
29	TC002	typing-only-third-party-import
10	TC001	typing-only-first-party-import
Found 39 errors.
$ RAYON_NUM_THREADS=2 .venv/bin/ruff check --no-cache --select TC001,TC002 --add-noqa $P
Added 38 noqa directives.
```

An explicit `--select` overrides the global ignore at `pyproject.toml:372`. Twenty-nine of the findings are `from tree_sitter import Node` in extractor and analyzer classes whose public methods take a `Node` (for example `PythonMetadataExtractor.extract_calls`, `ComplexityAnalyzer.calculate_complexity`, `BaseContextExtractor.extract_dependencies`). For 33 of the 39 findings the callable belongs to a class exported through the `__all__` of `chunker.metadata`, `chunker.metadata.languages`, `chunker.context`, `chunker.context.languages`, `chunker.languages` or `chunker.analysis`; the other 6 (`chunker/languages/go.py`, `java.py`, `ruby.py`) are public classes without an `__all__` entry. With these imports moved, the probe from part a reports `NameError` from `inspect.signature` for their public methods. `tree_sitter` and `chunker.types` are loaded by `chunker` at import time anyway, so a move would save nothing.

Two formatting facts, observed after the reason suffix and `black`:

- `chunker/context/factory.py:5` to `:10` is already a parenthesized import of four names; `--add-noqa` puts the comment on each name's own line.
- `chunker/metadata/factory.py:5` (`from chunker.interfaces.metadata import ComplexityAnalyzer, MetadataExtractor`, 77 characters) grows past 88. Black wraps it and leaves the comment on the closing `)` line, where ruff no longer honors it, so ruff reports 2 findings again. Apply the exact wrapped form below after Black. No other file in this part is affected.

## Changes

### The 31 files above (modify)
- each flagged import line — modify — append `  # noqa: TC001  # public signature` or `  # noqa: TC002  # public signature`.

### `chunker/metadata/factory.py` (modify)
- the `chunker.interfaces.metadata` import — modify — final form, with one comment per name:

```python
from chunker.interfaces.metadata import (
    ComplexityAnalyzer,  # noqa: TC001  # public signature
    MetadataExtractor,  # noqa: TC001  # public signature
)
```

Steps (Bash). Define `tc_files` from part f's “Preflight and diff checks” block in this shell. Match the 39 expected (repository-relative file, rule, qualified import) tuples before editing. Stop and reclassify any missing or unexpected tuple even when totals match.

```bash
P="$(tc_files d before)" || exit 1
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 --add-noqa $P
.venv/bin/python -B - $P <<'PY'                                                   # expect 31 paths printed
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
# Apply the exact wrapped import shown above after Black, before the final checks.
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 $P                  # expect "All checks passed!"
BLACK_NUM_WORKERS=1 .venv/bin/black --check $P
```

Do not pass `chunker/context` as a directory: that would mark the `Node` import in `chunker/context/languages/javascript.py`, which part b moves.

## Documentation impact

None — comments only; the rule is documented by part a and the moved names by part b.

## Dependencies & order

Part a first. Any order relative to parts b and c. Part e needs this part.

## Verification

Check headroom first (`free -h`, `/proc/loadavg`). Run serially, with `P` as above.

```bash
RAYON_NUM_THREADS=2 .venv/bin/ruff check --select TC001,TC002 $P
RAYON_NUM_THREADS=2 .venv/bin/ruff check chunker/ chunker/build/ cli/ tests/ tools/governed_group.py tools/governed_scope.py tools/sync_governed_test_transport.py --exclude archive --exclude logs --exclude site
BLACK_NUM_WORKERS=1 .venv/bin/black --check $P
grep -Hc "noqa: TC00[12]  # public signature" $P | awk -F: '{n+=$2} END {print n}'   # 39
git status --short chunker/context/languages/javascript.py                          # no output
# suite command (front matter): all pass
```

Independent oracle: from the same shell, run `tc_files d after`. It requires the exact changed path set and AST equality for all 31 package files, then prints `31 files: comments and layout only`.

Discriminating mutations (apply, run, confirm, `git restore`):

| # | Mutation | Must fail |
|---|---|---|
| 1 | `chunker/metadata/factory.py`: move both comments to the closing `)` line (black's own output) | `ruff check --select TC001,TC002 chunker/metadata/factory.py` reports 2 TC001 findings |
| 2 | `chunker/metadata/languages/python.py`: add `from typing import TYPE_CHECKING` and put `from tree_sitter import Node` under `if TYPE_CHECKING:` | `test_public_signatures_resolve` (lists `chunker.metadata.languages.python:PythonMetadataExtractor.extract_calls`) and `test_public_type_hints_resolve`, plus `test_kept_names_stay_importable` (lists `chunker.metadata.languages.python:Node`) |
| 3 | `chunker/analysis/complexity.py`: delete only the trailing `  # public signature` | `test_tc_noqa_carries_reason` |
| 4 | `chunker/analysis/complexity.py`: add `_probe = 1` at module level | the syntax-tree check fails naming the file |
| 5 | Before generation, import `rich.text.Text` for a new private annotation-only helper in `complexity.py` and add `_NODE_TYPE = Node` at module scope | `tc_files d before` reports `tree_sitter.Node` missing and `rich.text.Text` unexpected, although the file still has one TC002 |

Mutation 1 was observed exactly. Mutation 2's signature and binding failures were observed on the copy with every finding moved; 3 on other files with the same code path; 4 follows from the script.

## Acceptance criteria

- [ ] `ruff check --select TC001,TC002` on the path list reports no finding; the canonical CI ruff and black commands pass.
- [ ] The syntax-tree check prints `31 files: comments and layout only`.
- [ ] Exactly 39 lines under the path list carry `# noqa: TC00x  # public signature`.
- [ ] `chunker/context/languages/javascript.py` is unchanged by this part; the suite command passes; the ledger is unchanged.

## Owner decisions

None. Decision 1 of part a governs this keep list: under its alternative A the rows marked `public-name` in part f (`chunker/languages/go.py`, `java.py`, `ruby.py`) would move instead; under alternative B every row of this part would move.

## Execution Policy

- execute: effort=low, reason=generated comment-only change with one hand-fixed import, checked by a syntax-tree comparison
