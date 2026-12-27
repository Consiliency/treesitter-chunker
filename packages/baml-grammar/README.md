# BAML grammar companion for treesitter-chunker

This optional package provides a pinned Tree-sitter BAML grammar through a Python
`language()` capsule. It is separate from the universal `treesitter-chunker`
wheel so only projects that use BAML install it. To use it with Chunker, run
`pip install 'treesitter-chunker[baml]'`.

The grammar comes from BoundaryML's read-only `baml-treesitter` mirror at the
commit recorded in `pin.json`. `overlay.patch` makes one source change:
`prompt_field` accepts the grammar's existing `backtick_string` production as
well as `raw_string`. This preserves the original source bytes, including
interpolation and line endings. The overlay is temporary until the upstream
BAML grammar accepts this prompt form. The package still needs a separate
distribution until `treesitter-chunker` deliberately adopts an upstream BAML
grammar in its pinned language pack.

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

The source in this folder is not released yet. It requires Python >=3.12 and needs
a new version number before a release. The wheel workflow builds `cp312-abi3`
wheels for the same five targets, tests each one during the Python 3.12 build, and
installs and tests it outside the checkout on Python 3.14.

```bash
# Offline: check the recorded hashes
python scripts/check_baml_grammar.py

# Linux x86_64: also regenerate the parser and compare it byte for byte
npm ci
python scripts/check_baml_grammar.py --regenerate --cli node_modules/tree-sitter-cli/tree-sitter
```

## Feasibility evidence

At the pinned mirror commit, the unmodified grammar rejected the BAML 0.20.1
backtick `prompt:` form. The one-rule overlay generated an ABI-15 parser with
Tree-sitter CLI 0.25.10 without a conflict or warning. All 65 upstream corpus
cases passed. The focused fixtures cover the release example, old raw prompts,
multiline and block interpolation, adjacent declarations, bigints, generics,
Unicode, CRLF, and the 12 declaration kinds that `treesitter-chunker` chunks, but
not a top-level `let`. They parse without `ERROR` or `MISSING` nodes. Tests check
original byte spans for prompt delimiters, interpolations, and CRLF declarations.
`pin.json` records the upstream source, overlay, generator executable, and
generated output SHA-256 values.

`implements_for_declaration` exposes `interface` and `target` fields but no
`name` field. `treesitter-chunker` builds the chunk name from those fields;
the grammar package preserves both spans.
