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

`overlay.patch` adds assignment-style client declarations used by BAML 0.20.1
and unquoted model names with numeric dot segments and HTTP(S) endpoints used by
BAML v0. An external scanner reads the companion's `@` with optional horizontal
space while preserving other tokens' exact byte spans. Like upstream, the
grammar treats intervening comments as extras, so a block comment after a line
break can hide that break before `@`. This parser is for source structure.
Use BoundaryML's compiler for language validation.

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
conflict or warning. All 76 upstream corpus cases pass with the overlay. The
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
