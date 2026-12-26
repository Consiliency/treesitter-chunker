# TypeScript grammar companion for treesitter-chunker

This package provides pinned Tree-sitter grammars for TypeScript and TSX. They
are the upstream grammars plus two fixes that upstream has not released
(treesitter-chunker#1017). It is separate from the universal
`treesitter-chunker` wheel because it is a native extension.

```python
from tree_sitter import Language, Parser
from treesitter_chunker_typescript_grammar import language_tsx, language_typescript

parser = Parser(Language(language_typescript()))
tree = parser.parse(b'const a = f<typeof import("x")>();')
assert not tree.root_node.has_error
```

## What the overlay changes

`overlay.patch` changes one file, `common/define-grammar.js`:

- **Import types as the first type argument of a call.** `f<typeof import("x")>()`
  and `f<import("x").T>()` now parse. The change comes from
  [tree-sitter-typescript 383](https://github.com/tree-sitter/tree-sitter-typescript/pull/383).
- **The same calls with arguments.** `f<typeof import("x")>("y")` parsed without an
  error, but as the comparison `(f < ...) > ("y")`. It is now a `call_expression`.
  This addition gives both type-side call rules the dynamic precedence that 382
  gives `call_expression`. Neither upstream proposal contains it.
- **Type arguments on a tagged template.** ``tx<Row[]>`select 1` `` now parses.
  ``tx<Row>`select 1` `` already parsed, but as the comparison `(tx < Row) > ...`.
  It is now a `call_expression` with `type_arguments`. The change comes from
  [tree-sitter-typescript 382](https://github.com/tree-sitter/tree-sitter-typescript/pull/382).

Some valid TypeScript still fails to parse, as it does upstream: arrays of an
import type (`import("x").T[]`) and `export type * from "x"`.

Retire this package once a `tree-sitter-language-pack` release that
`treesitter-chunker` adopts contains both fixes.

## Provenance

`pin.json` records the upstream commit, the two proposed fixes, the generator and
the SHA-256 of every vendored and generated file. The parsers keep ABI 14, as in
the language pack. `tests/corpus` is the upstream corpus with the cases that both
fixes add.

```bash
# Offline: check every hash, and that the grammar without the overlay is upstream's
python scripts/check_typescript_grammar.py

# Linux x86_64: also regenerate both parsers and compare them byte for byte
npm ci --ignore-scripts
node node_modules/tree-sitter-cli/install.js
python scripts/check_typescript_grammar.py --regenerate node_modules
```

## Builds

The workflow builds `cp314-abi3` wheels for Linux glibc x86_64 and aarch64, macOS
x86_64 and arm64, and Windows x86_64. It then installs and tests each one outside
the checkout. Other platforms build the source distribution, which needs a C
compiler. The package needs Python 3.14 or later, like `treesitter-chunker`.
