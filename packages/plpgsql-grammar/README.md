# PL/pgSQL grammar companion for treesitter-chunker

This package provides a pinned Tree-sitter grammar for PL/pgSQL, the language of
most PostgreSQL function bodies (treesitter-chunker#1019). The language pack has
the matching `postgres` grammar for SQL files, but reads a function body as one
string. This package is separate from the universal `treesitter-chunker` wheel
because it is a native extension.

Versions of `treesitter-chunker` after 8.0.0 use this package, if it is installed, to
read PL/pgSQL bodies for Boundary IR (`boundary --lang postgres`). It does not change
the chunks. To install it, run `pip install treesitter-chunker-plpgsql-grammar`.

```python
from tree_sitter import Language, Parser
from treesitter_chunker_plpgsql_grammar import language_plpgsql

parser = Parser(Language(language_plpgsql()))
tree = parser.parse(b"BEGIN RETURN 1; END;")
assert not tree.root_node.has_error
```

Pass the text between the dollar quotes, not the whole `CREATE FUNCTION`
statement. Spans are byte offsets into that text.

## Limits

- **SQL is captured, not checked.** The SQL in a body becomes `sql_expression`
  nodes without any structure, so `SELEC 1` parses without an error. The `postgres`
  grammar can check these nodes after some preparation: an expression such as `1`
  must become `SELECT 1`, and PL/pgSQL `INTO` targets must be removed.
- **Escape strings are not supported.** In `E'it\'s'`, the grammar ends the string at
  the first `'` after `it`. Valid code can then give an error, but it can also parse
  without one, with statements joined or text from the string read as code.
  `RAISE NOTICE E'hi'` is always an error.
- **Nested comments can end too early.** A comment such as `/* /* */ */` ends at the
  first `*/`, unless some text of an `sql_expression` comes before it. The rest of
  the comment can then be read as code, sometimes without an error.
- **A `CASE` expression in a condition can be cut short.** In
  `IF CASE WHEN a THEN b ELSE c END THEN`, the condition ends at the first `THEN`,
  often without an error. The same can happen after `ELSIF`, and after `CASE` or
  `WHEN` in a `CASE` statement. With parentheses around the `CASE` expression, it is
  read correctly.
- **Some bodies take very long.** After a syntax error, the time can grow with the
  square of the length. 64 KB of `#` followed by `BEGIN RETURN 1; END;` can take
  10 seconds or more. Valid bodies with nested comments can be slow too. Limit the
  size or the time when parsing untrusted input.

To avoid wrong results from strings and comments, first replace each string with a
plain `'...'` string of spaces and each comment with spaces, all of the same length.
Then check each `sql_expression` by its place in the body, because many hold only part
of a statement. For example, `PERFORM 1 FROM t` holds `1 FROM t`, which needs a
`SELECT` in front, and `WHEN 1, 2 THEN` in a `CASE` holds a list.

Retire this package once a `tree-sitter-language-pack` release that
`treesitter-chunker` adopts contains this grammar.

## Provenance

The grammar is the `plpgsql` half of
[gmr/tree-sitter-postgres](https://github.com/gmr/tree-sitter-postgres) v19.0.0,
without changes. `pin.json` records the upstream commit, the generator, and the
SHA-256 of every file under `grammar/` and `tests/corpus/` and of the three
third-party license files. The parser uses ABI 15, as upstream does.

```bash
# Offline: check the recorded hashes
python scripts/check_plpgsql_grammar.py

# Linux x86_64: also regenerate the parser and compare it byte for byte
npm ci --ignore-scripts
(cd node_modules/tree-sitter-cli && node install.js)
python scripts/check_plpgsql_grammar.py --regenerate node_modules
```

## Licenses

- `LICENSE` (MIT) covers the Python binding and the scripts.
- `LICENSE.tree-sitter-postgres` (BSD-3-Clause) covers the upstream grammar, its
  scanner and its test corpus.
- `LICENSE.postgresql` (PostgreSQL License) is included because upstream wrote the
  grammar from PostgreSQL's own `pl_gram.y` and generated its keywords from
  PostgreSQL's keyword lists. Upstream does not ship this notice; it comes from
  PostgreSQL 19.0.
- `LICENSE.tree-sitter` (MIT) covers the C headers and parser code that the
  Tree-sitter CLI generates.

## Builds

The workflow builds `cp314-abi3` wheels for Linux glibc x86_64 and aarch64, macOS
x86_64 and arm64, and Windows x86_64. It then installs and tests each one outside
the checkout. Other platforms build the source distribution, which needs a C
compiler. The package needs Python 3.14 or later, like `treesitter-chunker`.

To build locally, name the interpreter, for example `uv build --python 3.14`.
Otherwise `uv` may pick a different Python, and the extension may not load.
