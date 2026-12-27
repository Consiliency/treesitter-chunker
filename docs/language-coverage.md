# Language coverage

Honest, machine-verified per-language coverage across the **entire** [tree-sitter-language-pack](https://github.com/xberg-io/tree-sitter-language-pack). `scripts/regenerate_language_coverage.py` generates this page and [language-coverage.json](language-coverage.json). The smoke-tier gate (`tests/test_language_smoke.py`) checks the JSON against a live run, not this page. The BAML and PostgreSQL sections are written by hand; the script overwrites the whole page, so restore them after a run.

Measured with `tree_sitter >=0.26,<0.27` + `tree-sitter-language-pack ==1.20.0`, the locked pack version. The package accepts `tree-sitter-language-pack >=1.20,<1.21`; the results are checked for 1.20.0 only. Extraction for `python`, `javascript`, `typescript` and `tsx` uses the separate `tree-sitter-python ==0.25.0`, `tree-sitter-javascript ==0.25.0` and `treesitter-chunker-typescript-grammar ==0.1.0` grammars. (The 8.0.0 release on PyPI still takes `typescript` and `tsx` from the language pack.)

## Optional BAML grammar

BAML is outside this 371-language pack census and the 12-language Boundary IR
golden contract. Install `treesitter-chunker[baml]` to add the pinned
`treesitter-chunker-baml-grammar==0.1.0` companion. It chunks named class,
enum, interface, implementation, function, client, generator, retry policy,
template string, type alias, test, and testset declarations. Nested function
chunks intentionally overlap their parent declaration and carry a distinct
qualified route. File content and byte spans preserve CRLF and Unicode source.
Malformed BAML raises `ParsingError` before emitting chunks from that file;
repository scans report a file error and continue. Without the extra,
`chunk_file` and `chunk_text` with the language `baml` raise
`BamlExtraRequiredError`, and `tsc chunk` and `tsc batch` give install guidance
and status 1 for `.baml` inputs. `tsc boundary` skips `.baml` files with status
0, or with `--lang baml` puts the guidance in the JSON diagnostics; there only
`--fail-fast` gives status 1. Implicit ZeroConfigAPI file chunking falls back to
text; RepoProcessor and automatic symbol/Boundary scans skip `.baml`. With the
extra, those scans parse BAML structurally, without extending the
twelve-language golden contract or the pack census.

The companion uses BoundaryML's pinned official grammar plus a one-rule
temporary overlay for BAML 0.20.1 backtick prompts. The companion distribution
remains necessary until a reviewed language-pack migration includes BAML.

## TypeScript and TSX

The census below loads every grammar from the language pack. Chunker itself does
not use the pack's `typescript` and `tsx` grammars: it loads both from the
required `treesitter-chunker-typescript-grammar==0.1.0`
(treesitter-chunker#1017). The extraction result for `typescript` comes from that
package.

## PostgreSQL

Name the language `postgres` to chunk a PostgreSQL file by statement, for
example `tsc chunk schema.sql --lang postgres`.
[Chunk identity](chunk-identity.md#postgresql) describes the chunks. `.sql` files
without a named language use the generic `sql` grammar, unless a
[`[sql]` table in `.chunkerrc`](configuration.md#sql-dialect) says that they are
PostgreSQL.

`tsc boundary --lang postgres` also lists which tables and functions the bodies of
functions, procedures and `DO` blocks use, and says what it did not read. The
[Boundary IR specification](interface-boundary-spec.md#postgresql-extension) describes
this. PL/pgSQL bodies need the package `treesitter-chunker-plpgsql-grammar`, which
`pip install 'treesitter-chunker[postgres]'` adds. Without it, the output lacks the
tables and functions that they use, and has a `boundary.sql_unread` diagnostic for each
of them. If its reason is `grammar_missing`, its message has this command.

## Headline

- **370 / 371** pack languages **LOAD** (grammar loads + parses a trivial input under the pinned runtime); **1** fail to load.
- **21 RICH** (>= 2 distinct boundary kinds) + **8 SPARSE** (exactly 1 kind) extraction-verified on a curated valid sample.
- **17 EMPTY** (parse clean, 0 boundaries) and **1 EXTRACTION-GAP** (chunker maps the extension but has no safe parser; see `cobol` below).
- **324 LOAD-ONLY** -- the long tail with no curated sample, so this sweep does *not* test their extraction. Chunking can still work: `dockerfile`, `haskell`, `svelte`, `toml`, `tsx` and `vue`, for example, give structural chunks.

## Honest tiers

1. **12 deep golden** -- byte-level golden conformance (`tests/test_boundary_ir_golden_snapshots.py`) + non-empty extraction gate (`tests/test_boundary_ir_determinism.py`): `c`, `cpp`, `csharp`, `go`, `java`, `javascript`, `kotlin`, `php`, `python`, `ruby`, `swift`, `typescript`.
2. **Extraction-verified** -- RICH + SPARSE above: a real boundary surface on a valid sample, kind-set asserted by the smoke gate.
3. **370 load-verified** -- every pack grammar loads under the pin except explicitly documented unsafe native parsers; forward ABI drift fails the smoke gate loudly.

## Named broken / sparse / gap languages (no inflation)

**EXTRACTION-GAP (no safe backing parser):** `cobol`. chunker's `EXTENSION_MAP` routes these file types to a language the parser layer cannot safely resolve; the IR records `boundary.parse_error` ("Language 'X' not found") and emits 0 nodes. The pack grammar for `cobol` is disabled because it hangs on malformed input. The JSON `load_error` distinguishes name-mapping gaps from grammars disabled after a bounded malformed-input probe.

**EMPTY -- genuine extraction gaps (code that parses but yields no boundaries):** `asm`, `erlang`, `fortran`, `fsharp`, `lua`, `nim`, `pascal`, `perl`, `powershell`, `verilog`, `vhdl`. These are real source languages whose grammar loads and parses cleanly, but chunker emits no boundary nodes for their samples today. In Lua, function expressions such as `M.f = function() end` do give a node; function declarations do not.

**EMPTY -- expected (data/markup, no function/type surface):** `css`, `html`, `json`, `latex`, `markdown`, `rst`. 0 boundaries is correct for these formats.

**SPARSE (1 kind -- thin surface):** `bash`, `elisp`, `julia`, `matlab`, `r`, `vim`, `xml`, `zig`. This is the result for one small sample per language, not a ceiling: `julia`, `matlab`, `r` and `zig` give more kinds for files with more than functions, for example structs, classes or tests.

## Full per-language table

| language | loads | extraction | nodes | kinds |
| --- | --- | --- | --- | --- |
| `abl` | yes | load_only | - | - |
| `abnf` | yes | load_only | - | - |
| `actionscript` | yes | load_only | - | - |
| `ada` | yes | load_only | - | - |
| `agda` | yes | load_only | - | - |
| `aiken` | yes | load_only | - | - |
| `al` | yes | load_only | - | - |
| `angular` | yes | load_only | - | - |
| `apex` | yes | load_only | - | - |
| `applescript` | yes | load_only | - | - |
| `arduino` | yes | load_only | - | - |
| `asciidoc` | yes | load_only | - | - |
| `asm` | yes | empty | 0 | - |
| `astro` | yes | load_only | - | - |
| `avro` | yes | load_only | - | - |
| `awk` | yes | load_only | - | - |
| `ballerina` | yes | load_only | - | - |
| `bash` | yes | sparse | 2 | `function` |
| `bass` | yes | load_only | - | - |
| `batch` | yes | load_only | - | - |
| `beancount` | yes | load_only | - | - |
| `bibtex` | yes | load_only | - | - |
| `bicep` | yes | load_only | - | - |
| `bitbake` | yes | load_only | - | - |
| `blade` | yes | load_only | - | - |
| `bpftrace` | yes | load_only | - | - |
| `brightscript` | yes | load_only | - | - |
| `bsl` | yes | load_only | - | - |
| `c` | yes | rich | 4 | `function`, `struct` |
| `c3` | yes | load_only | - | - |
| `caddy` | yes | load_only | - | - |
| `cairo` | yes | load_only | - | - |
| `capnp` | yes | load_only | - | - |
| `cedar` | yes | load_only | - | - |
| `cedarschema` | yes | load_only | - | - |
| `cel` | yes | load_only | - | - |
| `cfml` | yes | load_only | - | - |
| `chatito` | yes | load_only | - | - |
| `chuck` | yes | load_only | - | - |
| `circom` | yes | load_only | - | - |
| `clarity` | yes | load_only | - | - |
| `clojure` | yes | rich | 4 | `defn`, `list_lit` |
| `cmake` | yes | load_only | - | - |
| `cobol` | **NO** | extraction_gap | 0 | - |
| `comment` | yes | load_only | - | - |
| `commonlisp` | yes | load_only | - | - |
| `cooklang` | yes | load_only | - | - |
| `corn` | yes | load_only | - | - |
| `cpon` | yes | load_only | - | - |
| `cpp` | yes | rich | 6 | `class`, `enum`, `field_declaration`, `function`, `method` |
| `crystal` | yes | load_only | - | - |
| `csharp` | yes | rich | 8 | `class`, `constructor`, `enum`, `field_declaration`, `interface`, `method` |
| `css` | yes | empty | 0 | - |
| `cst` | yes | load_only | - | - |
| `csv` | yes | load_only | - | - |
| `cuda` | yes | load_only | - | - |
| `cue` | yes | load_only | - | - |
| `cylc` | yes | load_only | - | - |
| `cypher` | yes | load_only | - | - |
| `cython` | yes | load_only | - | - |
| `d` | yes | load_only | - | - |
| `d2` | yes | load_only | - | - |
| `dart` | yes | rich | 4 | `class`, `function`, `method` |
| `desktop` | yes | load_only | - | - |
| `devicetree` | yes | load_only | - | - |
| `dhall` | yes | load_only | - | - |
| `diff` | yes | load_only | - | - |
| `djot` | yes | load_only | - | - |
| `dockerfile` | yes | load_only | - | - |
| `dot` | yes | load_only | - | - |
| `dotenv` | yes | load_only | - | - |
| `doxygen` | yes | load_only | - | - |
| `dtd` | yes | load_only | - | - |
| `earthfile` | yes | load_only | - | - |
| `ebnf` | yes | load_only | - | - |
| `editorconfig` | yes | load_only | - | - |
| `edoc` | yes | load_only | - | - |
| `eds` | yes | load_only | - | - |
| `eex` | yes | load_only | - | - |
| `eiffel` | yes | load_only | - | - |
| `elisp` | yes | sparse | 2 | `function` |
| `elixir` | yes | rich | 5 | `call`, `function`, `module` |
| `elm` | yes | load_only | - | - |
| `elsa` | yes | load_only | - | - |
| `elvish` | yes | load_only | - | - |
| `embeddedtemplate` | yes | load_only | - | - |
| `enforce` | yes | load_only | - | - |
| `erlang` | yes | empty | 0 | - |
| `facility` | yes | load_only | - | - |
| `faust` | yes | load_only | - | - |
| `fennel` | yes | load_only | - | - |
| `fidl` | yes | load_only | - | - |
| `firrtl` | yes | load_only | - | - |
| `fish` | yes | load_only | - | - |
| `flatbuffers` | yes | load_only | - | - |
| `fluent` | yes | load_only | - | - |
| `foam` | yes | load_only | - | - |
| `forth` | yes | load_only | - | - |
| `fortran` | yes | empty | 0 | - |
| `fsharp` | yes | empty | 0 | - |
| `fsharp_signature` | yes | load_only | - | - |
| `func` | yes | load_only | - | - |
| `fusion` | yes | load_only | - | - |
| `gap` | yes | load_only | - | - |
| `gcode` | yes | load_only | - | - |
| `gdscript` | yes | load_only | - | - |
| `gdshader` | yes | load_only | - | - |
| `gherkin` | yes | load_only | - | - |
| `git_config` | yes | load_only | - | - |
| `git_rebase` | yes | load_only | - | - |
| `gitattributes` | yes | load_only | - | - |
| `gitcommit` | yes | load_only | - | - |
| `gitignore` | yes | load_only | - | - |
| `gleam` | yes | load_only | - | - |
| `glimmer` | yes | load_only | - | - |
| `glsl` | yes | load_only | - | - |
| `gn` | yes | load_only | - | - |
| `gnuplot` | yes | load_only | - | - |
| `go` | yes | rich | 6 | `function`, `struct` |
| `godot_resource` | yes | load_only | - | - |
| `gomod` | yes | load_only | - | - |
| `gosum` | yes | load_only | - | - |
| `gotmpl` | yes | load_only | - | - |
| `gowork` | yes | load_only | - | - |
| `gpg` | yes | load_only | - | - |
| `graphql` | yes | load_only | - | - |
| `gren` | yes | load_only | - | - |
| `groovy` | yes | load_only | - | - |
| `gstlaunch` | yes | load_only | - | - |
| `hack` | yes | load_only | - | - |
| `haml` | yes | load_only | - | - |
| `hare` | yes | load_only | - | - |
| `haskell` | yes | load_only | - | - |
| `haskell_persistent` | yes | load_only | - | - |
| `haxe` | yes | load_only | - | - |
| `hcl` | yes | load_only | - | - |
| `heex` | yes | load_only | - | - |
| `hjson` | yes | load_only | - | - |
| `hlsl` | yes | load_only | - | - |
| `hocon` | yes | load_only | - | - |
| `hoon` | yes | load_only | - | - |
| `html` | yes | empty | 0 | - |
| `htmldjango` | yes | load_only | - | - |
| `http` | yes | load_only | - | - |
| `hurl` | yes | load_only | - | - |
| `hyprlang` | yes | load_only | - | - |
| `idl` | yes | load_only | - | - |
| `idris` | yes | load_only | - | - |
| `ini` | yes | load_only | - | - |
| `ispc` | yes | load_only | - | - |
| `jai` | yes | load_only | - | - |
| `janet` | yes | load_only | - | - |
| `java` | yes | rich | 6 | `class`, `constructor`, `enum`, `field_declaration`, `method` |
| `javadoc` | yes | load_only | - | - |
| `javascript` | yes | rich | 14 | `class`, `export_statement`, `function`, `import_statement`, `method`, `variable_declarator` |
| `jinja2` | yes | load_only | - | - |
| `jjdescription` | yes | load_only | - | - |
| `jq` | yes | load_only | - | - |
| `jsdoc` | yes | load_only | - | - |
| `json` | yes | empty | 0 | - |
| `json5` | yes | load_only | - | - |
| `jsonnet` | yes | load_only | - | - |
| `julia` | yes | sparse | 2 | `function` |
| `just` | yes | load_only | - | - |
| `kcl` | yes | load_only | - | - |
| `kconfig` | yes | load_only | - | - |
| `kdl` | yes | load_only | - | - |
| `kitty` | yes | load_only | - | - |
| `koka` | yes | load_only | - | - |
| `kotlin` | yes | rich | 4 | `class`, `function`, `method` |
| `koto` | yes | load_only | - | - |
| `kusto` | yes | load_only | - | - |
| `lalrpop` | yes | load_only | - | - |
| `latex` | yes | empty | 0 | - |
| `lean` | yes | load_only | - | - |
| `ledger` | yes | load_only | - | - |
| `leo` | yes | load_only | - | - |
| `less` | yes | load_only | - | - |
| `linkerscript` | yes | load_only | - | - |
| `liquid` | yes | load_only | - | - |
| `llvm` | yes | load_only | - | - |
| `llvm_mir` | yes | load_only | - | - |
| `lua` | yes | empty | 0 | - |
| `luadoc` | yes | load_only | - | - |
| `luap` | yes | load_only | - | - |
| `luau` | yes | load_only | - | - |
| `m68k` | yes | load_only | - | - |
| `magik` | yes | load_only | - | - |
| `make` | yes | load_only | - | - |
| `markdown` | yes | empty | 0 | - |
| `markdown_inline` | yes | load_only | - | - |
| `matlab` | yes | sparse | 2 | `function` |
| `menhir` | yes | load_only | - | - |
| `mermaid` | yes | load_only | - | - |
| `meson` | yes | load_only | - | - |
| `mlir` | yes | load_only | - | - |
| `mojo` | yes | load_only | - | - |
| `moonbit` | yes | load_only | - | - |
| `motoko` | yes | load_only | - | - |
| `move` | yes | load_only | - | - |
| `nasm` | yes | load_only | - | - |
| `netlinx` | yes | load_only | - | - |
| `nginx` | yes | load_only | - | - |
| `nickel` | yes | load_only | - | - |
| `nim` | yes | empty | 0 | - |
| `ninja` | yes | load_only | - | - |
| `nix` | yes | load_only | - | - |
| `norg` | yes | load_only | - | - |
| `norg_meta` | yes | load_only | - | - |
| `nqc` | yes | load_only | - | - |
| `nushell` | yes | load_only | - | - |
| `objc` | yes | load_only | - | - |
| `ocaml` | yes | rich | 4 | `let_binding`, `value_definition` |
| `ocaml_interface` | yes | load_only | - | - |
| `ocamllex` | yes | load_only | - | - |
| `odin` | yes | load_only | - | - |
| `openscad` | yes | load_only | - | - |
| `org` | yes | load_only | - | - |
| `pascal` | yes | empty | 0 | - |
| `pem` | yes | load_only | - | - |
| `penrose` | yes | load_only | - | - |
| `perl` | yes | empty | 0 | - |
| `pgn` | yes | load_only | - | - |
| `php` | yes | rich | 5 | `class`, `function`, `method`, `property_declaration` |
| `phpdoc` | yes | load_only | - | - |
| `picat` | yes | load_only | - | - |
| `pkl` | yes | load_only | - | - |
| `plantuml` | yes | load_only | - | - |
| `po` | yes | load_only | - | - |
| `poe_filter` | yes | load_only | - | - |
| `pony` | yes | load_only | - | - |
| `postgres` | yes | rich | 8 | `do_statement`, `function`, `index`, `statement`, `table`, `trigger`, `type`, `view` |
| `postscript` | yes | load_only | - | - |
| `powershell` | yes | empty | 0 | - |
| `printf` | yes | load_only | - | - |
| `prisma` | yes | load_only | - | - |
| `prolog` | yes | load_only | - | - |
| `promela` | yes | load_only | - | - |
| `promql` | yes | load_only | - | - |
| `properties` | yes | load_only | - | - |
| `proto` | yes | load_only | - | - |
| `prql` | yes | load_only | - | - |
| `psv` | yes | load_only | - | - |
| `pug` | yes | load_only | - | - |
| `puppet` | yes | load_only | - | - |
| `purescript` | yes | load_only | - | - |
| `pymanifest` | yes | load_only | - | - |
| `python` | yes | rich | 6 | `class`, `function`, `method` |
| `ql` | yes | load_only | - | - |
| `qmldir` | yes | load_only | - | - |
| `qmljs` | yes | load_only | - | - |
| `query` | yes | load_only | - | - |
| `r` | yes | sparse | 2 | `function` |
| `racket` | yes | load_only | - | - |
| `rasi` | yes | load_only | - | - |
| `razor` | yes | load_only | - | - |
| `rbs` | yes | load_only | - | - |
| `re2c` | yes | load_only | - | - |
| `readline` | yes | load_only | - | - |
| `reason` | yes | load_only | - | - |
| `regex` | yes | load_only | - | - |
| `rego` | yes | load_only | - | - |
| `requirements` | yes | load_only | - | - |
| `rescript` | yes | load_only | - | - |
| `robot` | yes | load_only | - | - |
| `roc` | yes | load_only | - | - |
| `ron` | yes | load_only | - | - |
| `rshtml` | yes | load_only | - | - |
| `rst` | yes | empty | 0 | - |
| `rtf` | yes | load_only | - | - |
| `ruby` | yes | rich | 4 | `class`, `method` |
| `rust` | yes | rich | 4 | `function`, `impl_item`, `struct` |
| `sas` | yes | load_only | - | - |
| `scala` | yes | rich | 3 | `method`, `object_definition` |
| `scfg` | yes | load_only | - | - |
| `scheme` | yes | load_only | - | - |
| `scss` | yes | load_only | - | - |
| `sflog` | yes | load_only | - | - |
| `slang` | yes | load_only | - | - |
| `slim` | yes | load_only | - | - |
| `slint` | yes | load_only | - | - |
| `smali` | yes | load_only | - | - |
| `smalltalk` | yes | load_only | - | - |
| `smithy` | yes | load_only | - | - |
| `sml` | yes | load_only | - | - |
| `snakemake` | yes | load_only | - | - |
| `snl` | yes | load_only | - | - |
| `solidity` | yes | load_only | - | - |
| `soql` | yes | load_only | - | - |
| `sosl` | yes | load_only | - | - |
| `souffle` | yes | load_only | - | - |
| `sourcepawn` | yes | load_only | - | - |
| `sparql` | yes | load_only | - | - |
| `spicedb` | yes | load_only | - | - |
| `sql` | yes | rich | 4 | `create_table_statement`, `select_statement`, `statement` |
| `sql_bigquery` | yes | load_only | - | - |
| `squirrel` | yes | load_only | - | - |
| `ssh_config` | yes | load_only | - | - |
| `stan` | yes | load_only | - | - |
| `starlark` | yes | load_only | - | - |
| `strace` | yes | load_only | - | - |
| `styled` | yes | load_only | - | - |
| `superhtml` | yes | load_only | - | - |
| `svelte` | yes | load_only | - | - |
| `sway` | yes | load_only | - | - |
| `swift` | yes | rich | 5 | `class`, `function`, `method`, `property_declaration` |
| `sxhkdrc` | yes | load_only | - | - |
| `sysml` | yes | load_only | - | - |
| `systemtap` | yes | load_only | - | - |
| `systemverilog` | yes | load_only | - | - |
| `t32` | yes | load_only | - | - |
| `tablegen` | yes | load_only | - | - |
| `tact` | yes | load_only | - | - |
| `task` | yes | load_only | - | - |
| `tcl` | yes | load_only | - | - |
| `teal` | yes | load_only | - | - |
| `templ` | yes | load_only | - | - |
| `tera` | yes | load_only | - | - |
| `terraform` | yes | load_only | - | - |
| `test` | yes | load_only | - | - |
| `textproto` | yes | load_only | - | - |
| `thrift` | yes | load_only | - | - |
| `tlaplus` | yes | load_only | - | - |
| `tmux` | yes | load_only | - | - |
| `todotxt` | yes | load_only | - | - |
| `toml` | yes | load_only | - | - |
| `tsql` | yes | load_only | - | - |
| `tsv` | yes | load_only | - | - |
| `tsx` | yes | load_only | - | - |
| `turtle` | yes | load_only | - | - |
| `twig` | yes | load_only | - | - |
| `typescript` | yes | rich | 18 | `class`, `export_statement`, `function`, `import_statement`, `interface`, `method`, `variable_declarator` |
| `typespec` | yes | load_only | - | - |
| `typoscript` | yes | load_only | - | - |
| `typst` | yes | load_only | - | - |
| `udev` | yes | load_only | - | - |
| `ungrammar` | yes | load_only | - | - |
| `unison` | yes | load_only | - | - |
| `uxntal` | yes | load_only | - | - |
| `v` | yes | load_only | - | - |
| `vala` | yes | load_only | - | - |
| `vb` | yes | load_only | - | - |
| `vento` | yes | load_only | - | - |
| `verilog` | yes | empty | 0 | - |
| `vhdl` | yes | empty | 0 | - |
| `vhs` | yes | load_only | - | - |
| `vim` | yes | sparse | 2 | `function` |
| `vimdoc` | yes | load_only | - | - |
| `vrl` | yes | load_only | - | - |
| `vue` | yes | load_only | - | - |
| `wast` | yes | load_only | - | - |
| `wat` | yes | load_only | - | - |
| `wdl` | yes | load_only | - | - |
| `wgsl` | yes | load_only | - | - |
| `wgsl_bevy` | yes | load_only | - | - |
| `wit` | yes | load_only | - | - |
| `wolfram` | yes | load_only | - | - |
| `x86asm` | yes | load_only | - | - |
| `xcompose` | yes | load_only | - | - |
| `xit` | yes | load_only | - | - |
| `xml` | yes | sparse | 3 | `element` |
| `xquery` | yes | load_only | - | - |
| `xresources` | yes | load_only | - | - |
| `yaml` | yes | rich | 7 | `block_mapping`, `block_mapping_pair`, `block_sequence` |
| `yang` | yes | load_only | - | - |
| `yuck` | yes | load_only | - | - |
| `yul` | yes | load_only | - | - |
| `zig` | yes | sparse | 2 | `Decl` |
| `ziggy` | yes | load_only | - | - |
| `ziggy_schema` | yes | load_only | - | - |
| `zsh` | yes | load_only | - | - |
