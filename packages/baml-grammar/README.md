# BAML grammar companion for treesitter-chunker

This optional package provides a pinned Tree-sitter BAML grammar through a Python
`language()` capsule. It is separate from the universal `treesitter-chunker`
wheel so only projects that use BAML install it. To use it with Chunker, run
`pip install 'treesitter-chunker[baml]'`.

Version 0.2.0 pins BoundaryML's read-only `baml-treesitter` mirror at `7386a6a`.
It handles backtick prompts and function companions such as `Fn@parse(reply)`
and `Fn@spec(input)`. The newer `320b5f0` pin switches class and enum attributes
from postfix to prefix syntax and drops `@@` block attributes. The December 4
pin preserves the attribute syntax of 0.1.0.

`overlay.patch` adds assignment-style client declarations used by BAML 0.20.1.
For BAML v0 options, it reads unquoted model names with numeric dot segments
or colon tags (such as `llama3.2:3b` and `provider/model:preview`) and HTTP(S)
URLs with any scheme casing. A tagged model name starts with a letter or
underscore and has a letter, digit or underscore immediately after the colon.
Option values with `@` or model names that begin with digits need quotes.
Line and block comments can start immediately after an unquoted value. Quote
URLs that contain a comment opener after the scheme.

An external scanner reads the companion's `@` with optional horizontal space
while preserving other tokens' exact byte spans. It recognizes `type` in a
local type binding only when a binding name and `=` or `extends` follow.
Like upstream, the grammar treats intervening comments as extras, so a block
comment after a line break can hide that break before `@`. Use BoundaryML's
compiler for language validation.

As in 0.1.0, a line break does not end a statement: a next line that starts
with `(`, `[` or `-` is read as part of the statement before it. After a generic
function value such as `let g = Id<int>`, this happens with other statements
too. End the first statement with a semicolon to avoid this.

### Tree changes since 0.1.0

These are the main changes for upgrading consumers. Programs the BoundaryML
compiler rejects can produce additional differences.

- `spawn_expression` now exposes `modifier` in place of `options` and can have a
  task `name`. A call can have multiple spawn modifiers.
- A `null` in a type or pattern is wrapped in `literal_type`. A union involving
  a literal can be nested under a type pattern. The old `expr.as<T>` upcast
  syntax is treated as ordinary member or generic expression syntax. The
  compiler's current upcast syntax is `expr.upcast<T>()`.
- The grammar adds tuple nodes, `raw_quoted_string`, function specialization
  and companion expressions, and `let_type_declaration`. Ordinary bindings
  named `type` keep their existing tree. The contextual name `const` can
  expose an anonymous token under its identifier in expressions, patterns,
  types, parameter names, and named arguments. This can also happen with
  argument names `true` and `false`. `let const T = a` is one binding in the
  newer tree. A generic call with a type named `const` can now have a
  `call_expression` tree where the earlier grammar chose comparisons.
  A match arm written as `let const =>` now raises a parse error because
  BoundaryML reserves `const` as a binding name.
- A call argument written as `name = value` consistently uses `named_argument`
  with `name` and `value` fields. Earlier trees could give the first such
  argument an `assignment_expression` with `left` and `right` fields.
- A generic call such as `Id<int>(1)` uses `call_expression` with a
  `type_arguments` field. Earlier trees could read this as two comparisons.
  Explicit type arguments and a following argument list bind to the immediate
  operand, as in `-Id<int>(1)` and `total + Id<int>(1)`.
  Type arguments directly after a `catch` block are not read as a call. Put the
  `catch` expression in parentheses.
- Comparisons in a row, as in `a > b < c`, group from left to right. Earlier
  trees grouped some of them from the right.

```python
from tree_sitter import Language, Parser
from treesitter_chunker_baml_grammar import language

parser = Parser(Language(language()))
tree = parser.parse(b"function greet() -> string { prompt: `Hello` }")
assert not tree.root_node.has_error
```

Published 0.1.0 requires Python >=3.11 and has `cp311-abi3` wheels for Linux glibc
x86_64/aarch64, macOS x86_64/arm64, and Windows x86_64. Other platforms use the
source distribution, which needs a C compiler at installation time. The `baml`
extra pins this version.

The 0.2.0 source requires Python >=3.12. The wheel workflow builds `cp312-abi3`
wheels for the same five targets, tests each one during the Python 3.12 build,
and installs and tests it outside the checkout on Python 3.14.

```bash
# Offline: check the recorded hashes and reverse the overlay with Git
python scripts/check_baml_grammar.py

# Linux x86_64: also regenerate the parser and compare it byte for byte
npm ci
python scripts/check_baml_grammar.py --regenerate --cli node_modules/tree-sitter-cli/tree-sitter
```

## Feasibility evidence

The unmodified 0.2.0 pin accepts backtick `prompt:` values, including
interpolation. Tree-sitter CLI 0.25.10 generates an ABI-15 parser without a
conflict or warning. The 76 upstream corpus cases pass with three expected trees
updated locally: two for named arguments and one for a generic call. The
generated `src/parser.c` includes `scanner.c` so it can be compiled on its own.
`pin.json` records SHA-256 values for the upstream source, overlay, scanner,
generator executable, and generated output.

The fixtures check field names and original byte spans for prompts, companions,
client assignments, unquoted options, and multiline function types. The new
examples pass BoundaryML's BAML 0.28.0 compiler for companions and function
types, BAML 0.20.1 for client assignments, and BAML v0 0.226.3 for legacy options.

`implements_for_declaration` exposes `interface` and `target` fields but no
`name` field. `treesitter-chunker` builds the chunk name from those fields;
the grammar package preserves both spans.
