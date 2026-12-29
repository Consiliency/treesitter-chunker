# TypeScript grammar companion for treesitter-chunker

This package provides pinned Tree-sitter grammars for TypeScript and TSX. It adds
fixes to the upstream grammars for Consiliency/treesitter-chunker#1017,
Consiliency/treesitter-chunker#1092 and Consiliency/treesitter-chunker#1077.
It is separate from the universal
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

`overlay.patch` changes the common grammar and scanner sources:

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
- **Import types in arrays and other type expressions.** `import("x").T[]`,
  `keyof import("x").T`, and `import("x").T["name"]` now parse.
  `import("x").T<U>` also works, including inside calls and generic defaults.
  Based on [tree-sitter-typescript 384](https://github.com/tree-sitter/tree-sitter-typescript/pull/384),
  the new positions use the string-literal import form with optional attributes
  and a dotted name. The grammar keeps its existing recovery for other calls in
  type annotations. A generic import type is a `generic_type`, with the import
  call or member chain as its `name`. Under `typeof`, it uses the existing
  `instantiation_expression` shape. TypeScript 5.9.3 accepts empty import type
  argument lists and numeric import attribute values. The overlay requires a
  nonempty argument list and string attribute values.
- **Type-only star re-exports.** `export type * from "x"` and
  `export type * as Types from "x"` now parse as `export_statement`, using the
  existing source field and namespace node. The change comes from
  [tree-sitter-typescript 358](https://github.com/tree-sitter/tree-sitter-typescript/pull/358).
  Re-export attributes and `interface I extends import("m").T {}` remain
  unsupported. TypeScript parses attributes on a type-only re-export, then
  rejects them during checking.
- **Bare ampersands in TSX.** `<b>A & B</b>` and `<b url="?q=a&view=b" />` now
  parse. The text scanner follows
  [tree-sitter-typescript 371](https://github.com/tree-sitter/tree-sitter-typescript/pull/371).
  Both quote styles use the same character-reference rules as JSX text.
  References such as `&amp;`, `&#38;` and `&#x26;` keep their
  `html_character_reference` nodes. Chunker uses the separate
  `tree-sitter-javascript` 0.25.0 grammar for JSX in JavaScript, where both bare
  ampersand cases still produce errors.
- **Non-null assertions in constructors.** `new f!(x)` constructs `f!`, and
  `new a!.b(x)` constructs `a!.b`. A non-null assertion after a complete
  constructor call, as in `new f(x)!`, still applies to the result
  (Consiliency/treesitter-chunker#1077).

Some forms parse without an error but are misread. Upstream misreads these too:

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
- **Comparisons with a newly supported import lookup type.**
  `f<import("x").T[0]>(b)` is a call on one line. TypeScript reads it as a
  comparison if a line break comes before `[0]`. The grammar can read a call
  in both cases because its array and lookup rules allow whitespace before
  `[`. Likewise, `g(a++ < import("x").T[0], c > (b))` can read as a single
  argument with type arguments. In both cases the new type alternative competes
  with the expression reading. The generic import rule checks LF, CR, CRLF and
  the Unicode line and paragraph separators before `<`, including around and
  inside comments. The inherited `typeof` type-query fallback can still accept
  a break in a type alias where TypeScript reports an error. The inherited
  semicolon scanner can still require an explicit semicolon after an import
  type when the only line break is a bare CR, a Unicode separator, or inside a
  block comment.
  After `satisfies import("x").T`, the grammar can also read `[1]` on the next
  line as part of the type, as it does after other types.
- **Some comparisons with a template after `>`.** TypeScript reads
  ``f(a < b[0], c > `d`)`` as one tagged template with type arguments. With a line
  break before `[0]`, it reads two comparisons. This package reads a tagged template
  in both.
- **Type arguments without a call, before `/` or before `[` on the next line.**
  `f<T> / b / (c);` reads as a comparison with a regular expression, and `f<T>`
  followed by a line that starts with `[` reads as a comparison with an array.
- **A non-null assertion after a line break.** After a bare CR, a Unicode line
  or paragraph separator, or a line break inside a block comment,
  `new a` and `!(x)` can read as one constructor.
- **Nested constructors.** `new new a()(x)` can still assign the last
  arguments to the wrong expression, including in some forms that use `!`.

The shared expression and type rules can also build instantiations in
syntactically invalid expressions such as `f<import("x").T[]> - b`. The compiler
remains the authority for syntax diagnostics and type checking.

Retire this package once a `tree-sitter-language-pack` release that
`treesitter-chunker` adopts reads all of the supported forms.

## Provenance

`pin.json` records the upstream commit, the proposals, the generator and
the SHA-256 of every file under `grammar/` and `tests/corpus/`, plus the license
files and `overlay.patch`. The parsers keep ABI 14, as in the language pack.
`tests/corpus` includes the upstream corpus and cases for the overlay.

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
