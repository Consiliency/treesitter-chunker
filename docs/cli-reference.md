# CLI Reference

This page summarizes the command-line interface for Tree-sitter Chunker.

For packaging and release operations, see `docs/packaging.md` and `docs/development/RELEASE_CHECKLIST.md`.

## Installation

Install the CLI from PyPI (Python 3.14 or newer):

```bash
# Install the latest stable version
pip install treesitter-chunker

# With visualization tools (the Python graphviz package)
pip install "treesitter-chunker[viz]"

# With the BAML grammar
pip install "treesitter-chunker[baml]"

# With the PL/pgSQL grammar for PostgreSQL files (versions after 8.0.0)
pip install "treesitter-chunker[postgres]"

# With all other optional dependencies, including the development tools
pip install "treesitter-chunker[all]"
```

`treesitter-chunker` and `tsc` start the same CLI. The commands for symbols,
clustering and grammar management run as `python -m chunker.cli`.

## Commands

### Chunk a single file

```bash
treesitter-chunker chunk example.py -l python
# Output options
treesitter-chunker chunk example.py -l python --json > chunks.json
```

Source paths must be regular files; symlinks to regular files work. `chunk`,
`batch`, `boundary` and the `debug` commands reject FIFOs, devices and sockets
without opening them, print `<path> is not a regular file (...)` and exit 1.
`chunk` and the `debug` commands also reject a directory; `batch` and `boundary`
walk directories and skip non-regular entries. `batch` applies `--include` and
`--exclude` first, so an excluded path is never reported.
To chunk piped input, use `chunk --stdin --lang <language>` or save it to a
file first.

### Batch input selection

```bash
treesitter-chunker batch src/ --recursive
treesitter-chunker batch --pattern "src/**/*.py"
# Include / exclude patterns
treesitter-chunker batch src/ --include "**/*.py" --exclude "**/tests/**,**/*.tmp"
```

Positional directories are walked recursively by default. Use `--no-recursive`
for their immediate children. With no positional paths, `--pattern` selects
matching files relative to the invocation directory. `batch --stdin` takes
precedence and reads one path per line, skipping blank lines and directories.
Include and exclude filters apply to discovered files and explicit file names.
They are shell patterns (`fnmatch`) for the whole path as given, not globs like
`--pattern`: `*` also matches `/`. `*.py` selects files at every depth, but with
`batch .` the pattern `**/*.py` misses top-level files, and `**/tests/**` does
not match paths that begin with `tests/`.

### Automatic language detection

`chunk` and `batch` detect language from file paths when `--lang` is omitted:

```bash
treesitter-chunker chunk example.py --json
treesitter-chunker batch src/ --quiet --output-format jsonl
```

For `chunk --stdin` source text, pass `--lang` explicitly. With `batch --stdin`,
language detection uses each file name. Detection is not a promise of text fallback
for every unknown extension; see [language coverage](language-coverage.md).
`batch --parallel N` (`-j N`) sets the number of worker threads. The default is
`parallel_workers` from the [configuration](configuration.md), or the CPU count.

There are no `auto-chunk` or `auto-batch` commands.

`.sql` files use the generic `sql` grammar, unless a
[`[sql]` table in `.chunkerrc`](configuration.md#sql-dialect) says that they are
PostgreSQL. Versions after 8.0.0 have this table, and chunk PostgreSQL files by
statement with `--lang postgres`; see [PostgreSQL chunks](chunk-identity.md#postgresql).

### List available languages

```bash
# List every language with an available parser
treesitter-chunker languages
```

Not every listed language yields chunks; see
[language coverage](language-coverage.md).

### Boundary IR

```bash
# Generate canonical Boundary IR; strict resolution is the default
treesitter-chunker boundary src/ --lang python --output boundary.json

# Preserve discovery-oriented relationship references
treesitter-chunker boundary src/ --lang python --resolution-mode permissive

# Stop on the first extraction failure
treesitter-chunker boundary src/ --lang python --fail-fast

# Include measured stage timings in JSON
treesitter-chunker boundary src/ --lang python --include-timings

# Print a concise run summary without polluting stdout JSON
treesitter-chunker boundary src/ --lang python --summary

# Reuse persisted per-file Boundary IR cache records on warm runs
treesitter-chunker boundary src/ --lang python --incremental --cache-dir .cache/boundary

# Ignore valid cache records and refresh the incremental cache
treesitter-chunker boundary src/ --lang python --incremental --force-rebuild

# Experimental: narrow ambiguous call edges (auto-detected languages, no filter)
treesitter-chunker boundary src/ --call-resolution structural
```

When `--output` is used, the boundary command prints the output path and summary
unless `--quiet` is set. Without `--output`, JSON is written to stdout; `--summary`
uses stderr so stdout remains parseable JSON.

`--incremental` keeps stdout JSON canonical and does not print cache stats.
`--cache-dir` selects the persistent Boundary IR cache directory. If the cache
is inside the source root, extraction omits that directory by path, including
a dot-prefixed cache such as `.boundary-cache`, and never follows links out of
it. If the cache directory equals the source root, the command reports a
single-line error on stderr and exits with status 1 before writing Boundary IR
or cache files. `--force-rebuild` bypasses cache reads and refreshes records
for the current snapshot. `--cache-dir` and `--force-rebuild` have no effect
without `--incremental`. The default cache directory is
`~/.cache/treesitter-chunker/boundary/<hash of the source root>`.

Boundary IR skips `archive/`, `build/` and `dist/` by default below the selected
source root. Use `--include-dir NAME` to scan directories with that exact name at
any depth. Repeat the option to include more than one name.

```bash
treesitter-chunker boundary . --include-dir build --include-dir archive
```

The option accepts `archive`, `build` and `dist`. A path or any other name is a
usage error. You can also select a directory with one of these names as the
source root or select a project inside it.

`--call-resolution` is experimental (treesitter-chunker#682). See
[Call resolution](call-resolution.md) for the modes, test scoping and known
limits. Every mode requires receiver evidence for members qualified with `.`, `::` or `->`, such as `m.t()` in Python or `ns.f()` in JavaScript and TypeScript. Languages without a qualifier resolver report these references as unresolved. In the default `name` mode, bare names retain heuristic lookup. Import-statement edges carry the raw statement as an unresolved target in every mode.
`structural` narrows `ambiguous`
call edges whose callee is a bare identifier in a Python, JavaScript, TypeScript
or TSX file. For JavaScript, TypeScript and TSX callers it resolves an edge
when a lexical binding in the caller's file proves its one target
(`t1.lexical`; `t1.ts_overload` for a TS overload set; `t1.js_hoist` for the
last of repeated plain-JavaScript function declarations). A script-goal top
level resolves only when no other file of the run may declare the name as a
global, and merged TS namespace bodies never resolve. For Python callers it
resolves an edge when the LEGB scope chain proves one unconditional,
undecorated definition (`t1.lexical`); redefinitions narrow to their group
and never resolve. Elsewhere only the symbol-kind and language-family filters
narrow. `imports` adds Tier 2 for bare calls: JavaScript, TypeScript and TSX
calls bound by a relative ES import resolve when the specifier names exactly one
file of the run and its exports lead to one proven definition (`t2.import`);
more than one file variant leaves the edge unchanged, unless a JavaScript
importer writes the extension. Python calls bound by an import
(`from m import t`) resolve when the module name resolves from
the extraction root to exactly one file and leads to one proven definition;
writes from other files can withhold imported bindings and same-file proofs
in packages or callers with an evaluator. Both scoped modes withhold local
proofs in a Python caller with a parse hazard. Incoming import proofs into
that file are also withheld. An edge already resolved by name can survive.
Clean callers can still prove local declarations. A caller with a direct `exec`,
`eval` or `compile` cannot; see [Call resolution](call-resolution.md).
A clean package can miss a write hidden in another flagged file. A production file that may load
or write any module (`exec`, `compile`, `pickle.loads`, a code object such
as `f.__code__`, heap walking with `gc`, a frame's `f_locals`, a `.patch`
call with a computed target, a non-literal `import_module`, `sys.path`
changes, ...) turns Python Tier 2 off; in a test file it affects only test
callers. `imports` can also change edges that were not ambiguous, for renamed
JS/TS imports (`t2.import_alias`) and nested local declarations
(`t2.nested_local`). Run `boundary` without
`--lang` for Tier 2, since a language filter leaves other variants uncollected.
Changed edges carry
`provenance.call_resolution`
and `provenance.call_rules`, and `run.options.call_resolution` records the mode
(the key is absent in `name` mode).
Use a separate `--cache-dir` per mode: switching modes on one cache directory is a
cold run.

### Symbol graph extraction

```bash
# Extract symbols and relationships; permissive resolution is the default
python -m chunker.cli symbols extract src/ --language python --output symbols.json

# Request strict relationship classification in symbol JSON
python -m chunker.cli symbols extract src/ --language python --resolution-mode strict

# Experimental: narrow ambiguous call edges, as for `boundary` above
python -m chunker.cli symbols extract src/ --language python --call-resolution structural
```

`symbols extract` always applies its `--language` (default `python`) to every
file, so it cannot run unfiltered.

### Module clustering

```bash
# Infer a module hierarchy from the symbol graph
python -m chunker.cli cluster infer src/ --language python --output hierarchy.json
```

### Repository processing

```bash
# Chunk a Git repository; later runs process only files in newer commits
treesitter-chunker repo process . --output chunks.json

# Process all files again
treesitter-chunker repo process . --no-incremental --output chunks.json

# Count the processable files and estimate the time
treesitter-chunker repo estimate .

# List files changed since a commit (default HEAD~1)
treesitter-chunker repo changed . --since HEAD~3
```

An incremental run stores its state in `.chunker_state.json` in the repository
root, and its output contains only the files of that run. After the first run,
use `--no-incremental` to include uncommitted changes. In 8.0.0, `--output` fails
when a file has chunks (treesitter-chunker#898).

### Parser setup

```bash
# Download and verify the parser bundle, for example before offline use
treesitter-chunker setup prewarm --deadline 600

# Fetch and compile a grammar locally, show the state, or list the sources
treesitter-chunker setup grammars rust
treesitter-chunker setup status
treesitter-chunker setup list-available

# Delete the build directory and everything in it (shows the path and asks first).
# It is ~/.cache/treesitter-chunker/build, or CHUNKER_GRAMMAR_BUILD_DIR if set
treesitter-chunker setup clean
```

See [Packaging](packaging.md#prewarm-a-slow-or-offline-installation) for prewarm.
Locally compiled grammars are used only under an
[approved pin](grammar_management.md#approved-pins).

### Debug and visualization

```bash
# Debug commands (install the [viz] extra)
treesitter-chunker debug --help

# AST visualization
treesitter-chunker debug ast example.py --lang python --fmt tree

# Draw the AST as ast.pdf (also needs the Graphviz program `dot`)
treesitter-chunker debug ast example.py --lang python --fmt graph --output ast
```

`--fmt graph --output` currently always writes a PDF and adds `.pdf` to the name.
`debug ast`, `debug chunks` and `debug validate` detect only `.py`, `.js`, `.c`,
`.cpp` and `.rs` files; pass `--lang` for others.

### Configuration

You can pass a configuration file to filter chunks by type and by size in lines.
Chunks outside the size limits are dropped, not split:

```bash
treesitter-chunker chunk example.py --config .chunkerrc --lang python
```

The `chunk`/`batch` CLI loader accepts TOML and ignores a missing file without a
message. Plugin configuration is a separate TOML/YAML/JSON interface; see
[Configuration](configuration.md).

`chunk`, `batch` and `boundary` read `.sql` files as generic SQL. To read them as
PostgreSQL, name the language with `--lang postgres`, or put this in a `.chunkerrc` in
the root of the repository:

```toml
[sql]
dialect = "postgres"
```

[SQL dialect](configuration.md#sql-dialect) describes patterns for single folders, which
file decides, and when `chunk` and `boundary` can differ.

### Grammar commands and approved pins

The `python -m chunker.cli grammar` command group and its
`--trusted-artifacts PATH` option, the user-config pin file, and the rule that
every grammar subcommand exits 2 on a missing or defective `PATH` or a defective
user-config pin file are documented in the
[Grammar Management Guide](grammar_management.md#approved-pins).

### Export helpers

Use exporters from Python for structured outputs (JSON, JSONL, Parquet, GraphML, Neo4j). See the Export Formats guide for examples.

## Output and installed version

`chunk` supports `table`, `json`, `jsonl` and `minimal`. `batch` supports
`summary`, `json`, `jsonl`, `minimal` and `csv`, and shows progress on stderr
unless `--quiet` is set. For both, an extraction failure returns status 1 and
reports its input/error on stderr, including with `--quiet`. Structured stdout
contains only chunks: JSON emits `[]` when none succeeded; JSONL emits no lines
in that case. A batch continues after individual failures, emits successful chunks, and returns 1 if
any selected input failed. Successful empty structured extraction returns 0; in
the default table format, `chunk` then prints `No chunks found` and returns 1
unless `--quiet` is set.
Each missing explicit file from arguments or stdin that passes the filters is
reported on stderr even with `--quiet` and contributes to the final status 1.
A pattern with no matches or a directory with no selected files succeeds.
CSV emits a header only when there are chunks, followed by records ordered as
`file_path,language,node_type,start_line,end_line,size,parent_context`. Fields
containing commas, double quotes or line breaks are quoted, embedded double
quotes are doubled, and an absent parent is an empty field.
Existing regular files with unmapped extensions still warn and skip.
`.baml` files select BAML automatically. Install `treesitter-chunker[baml]`
to parse them. Without this companion, `chunk` and `batch` print installation
guidance and return 1, and `boundary` skips `.baml` files in a directory.
Implicit ZeroConfigAPI detection separately retains its text fallback when the
companion is absent.
`chunk` takes one file;
use `batch` or `boundary` for a directory.

`boundary` returns 0 when files fail to extract. Check `metrics.files_failed` and
`diagnostics` in its JSON, or pass `--fail-fast` to stop with status 1.

Callers upgrading from the earlier per-file status/stdout behavior should check
the nonzero status while retaining useful partial-batch stdout. Validate the
decoded payload as usual.

```bash
python -c "from importlib.metadata import version; print(version('treesitter-chunker'))"
treesitter-chunker --help
treesitter-chunker batch --help
```

The installed CLI has no `--version` option. See
[Environment Variables](environment_variables.md) for the settings actually
consumed by each interface.
