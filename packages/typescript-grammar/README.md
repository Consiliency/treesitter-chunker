# TypeScript grammar companion for treesitter-chunker

This package provides pinned Tree-sitter grammars for TypeScript and TSX. They
are the upstream grammars plus two fixes that upstream has not released and an
addition of our own (treesitter-chunker#1017). It is separate from the universal
`treesitter-chunker` wheel because it is a native extension.

Versions of `treesitter-chunker` after 8.0.0 require this package and load both
dialects from it, so you need no separate installation. To use the grammars
directly, run `pip install treesitter-chunker-typescript-grammar`.

```python
from tree_sitter import Language, Parser
from treesitter_chunker_typescript_grammar import language_tsx, language_typescript

parser = Parser(Language(language_typescript()))
tree = parser.parse(b'const a = f<typeof import("x")>();')
assert not tree.root_node.has_error
```

## What the overlay changes

`overlay.patch` changes one file, `grammar/common/define-grammar.js`:

- **Import types as the first type argument of a call.** `f<typeof import("x")>()`
  and `f<import("x").T>()` now parse. The change comes from
  [tree-sitter-typescript 383](https://github.com/tree-sitter/tree-sitter-typescript/pull/383).
- **The same calls with arguments.** `f<typeof import("x")>("y")` parsed without an
  error, but as the comparison `(f < ...) > ("y")`. It is now a `call_expression`.
  This package gives an import type the dynamic precedence that 382 gives
  `call_expression`. It also ranks forms that TypeScript does not allow in a type
  below the comparison, so `a < import(path()) > (b)` and
  `` a < b && c > `d` `` stay comparisons. Neither upstream proposal contains this.
- **Type arguments on a tagged template.** ``tx<Row[]>`select 1` `` now parses.
  ``tx<Row>`select 1` `` already parsed, but as the comparison `(tx < Row) > ...`.
  It is now a `call_expression` with `type_arguments`. The change comes from
  [tree-sitter-typescript 382](https://github.com/tree-sitter/tree-sitter-typescript/pull/382).

Some valid TypeScript still fails to parse, as it does upstream: arrays of an
import type (`import("x").T[]`), type arguments on one (`import("x").T<U>`) and
`export type * from "x"`.

Some forms parse without an error but are misread. Upstream misreads these too:

- `f<import("x").T<U>>("y")` is a call that reads as a comparison.
- `a < typeof f(x) > (b)` is a comparison that reads as a call. The same comparison
  with a template, `` a < typeof f(x) > `b` ``, is an error upstream.
- `await f<T>(x)` reads as `(await f)<T>(x)`, and `!f<T>(x)` as `(!f)<T>(x)`.

This package also misreads some code that upstream reads correctly. Known kinds:

- **Some comparisons with an import between `<` and `>`.** `f<import("x")>(b)` is a
  call, but `a++ < import("x") > (b)`, `a as number < import("x") > (b)` and
  `a < typeof import("x").T<U> & y > -b;` are comparisons. This package reads type
  arguments in all of them. These are examples, not a complete list. Upstream makes
  the same mistake with other types, as in `a as number < U > (b)`. Real code should
  rarely compare an import with `<`, because the result has no use.
- **Some comparisons with a template after `>`.** TypeScript reads
  ``f(a < b[0], c > `d`)`` as one tagged template with type arguments. With a line
  break before `[0]`, it reads two comparisons. This package reads a tagged template
  in both.
- **Type arguments without a call, before `/` or before `[` on the next line.**
  `f<T> / b / (c);` reads as a comparison with a regular expression, and `f<T>`
  followed by a line that starts with `[` reads as a comparison with an array.

Retire this package once a `tree-sitter-language-pack` release that
`treesitter-chunker` adopts reads all of these forms.

## Provenance

`pin.json` records the upstream commit, the two proposed fixes, the generator and
the SHA-256 of every file under `grammar/` and `tests/corpus/`, plus the license
files and `overlay.patch`. The parsers keep ABI 14, as in the language pack.
`tests/corpus` is the upstream corpus with the cases that both fixes add.

```bash
# Offline: check the recorded hashes, and that the grammar without the overlay is upstream's
python scripts/check_typescript_grammar.py

# Linux x86_64: also regenerate both parsers and compare them byte for byte
npm ci --ignore-scripts
(cd node_modules/tree-sitter-cli && node install.js)
python scripts/check_typescript_grammar.py --regenerate node_modules
```

## Licenses

`LICENSE` covers the upstream TypeScript grammar. The generated parsers also contain
C headers from the Tree-sitter CLI (`LICENSE.tree-sitter`) and rules from
tree-sitter-javascript (`LICENSE.tree-sitter-javascript`). All three are MIT.

## Builds

The workflow builds `cp314-abi3` wheels for Linux glibc x86_64 and aarch64, macOS
x86_64 and arm64, and Windows x86_64. It then installs and tests each one outside
the checkout. Other platforms build the source distribution, which needs a C
compiler. The package needs Python 3.14 or later, like `treesitter-chunker`.
