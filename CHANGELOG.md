# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [11.0.2] - 2027-01-01

Boundary IR and its digest need much less memory for large repositories. All results are
the same as with 11.0.1, except for the tool version that Boundary IR records. That
version isn't part of the digest. No function or option was removed.

As after every upgrade, the first incremental run of Boundary IR reads all files again.
`DefaultChunkCache` ignores entries from earlier versions and cannot import a nonempty
backup from one. Rebuild those caches from source.

### Fixed

- `parity_digest` and `extract_boundary_ir` need much less memory for a large repository.
  The digest hashes the parity view one top-level list item at a time, such as a node or
  an edge, instead of its whole canonical text at once. Extraction holds two copies of
  the IR at its end, instead of up to four. In a test with 929,892 edges, peak memory
  fell from 12.1 to 3.7 GB for the digest, and from 5.7 to 3.7 GB for the extraction.
  Digests and results are the same.
  (Consiliency/treesitter-chunker#1133)

## [11.0.1] - 2026-12-31

Large files are read faster, and files with very deeply nested code are read in full.
No function or option was removed.

Chunk deeply nested files again. Rebuild stored symbol graphs and Boundary IR for
projects containing them, because calls and dependencies in other files can also resolve
differently.

The first incremental run of Boundary IR after the upgrade reads all files again.
`DefaultChunkCache` ignores entries from earlier versions and cannot import a nonempty
backup from one. Rebuild those caches from source.

### Fixed

- Chunker now reads deeply nested code that previously triggered line-based fallback at
  about 900 syntax-tree levels, such as a sum of 900 strings. Boundary IR could lose
  declarations and calls or assign calls to the wrong owner without a warning. Streaming
  could also fail with `RecursionError`. The results for these files change. In languages
  without chunk rules, such as JSON, `chunk_file` returns no chunks for such a file, as
  for any other. The automatic mode still splits it into lines. If chunk extraction still
  exceeds Python's recursion limit, Boundary IR now has a `boundary.code_unread` warning
  with the reason `nested_too_deep`, and the chunks have `fallback_reason` in their
  metadata. If only the calls outside functions cannot be read because of the recursion
  limit, the symbol graph and Boundary IR report an error naming the file. With
  `fail_fast=True`, extraction raises `RecursionError` instead.
  (Consiliency/treesitter-chunker#1125)
- Boundary IR reuses the symbol graph's chunks and syntax tree for nodes and diagnostics.
  This removes two full-file parses in most languages. Without a cache, the content hash
  also comes from the same bytes when graph extraction succeeds. PostgreSQL handling and
  retries after graph extraction failures are unchanged.
  (Consiliency/treesitter-chunker#1123)
- Metadata extraction is faster for nested chunks, especially in bundled or minified
  JavaScript. The extractor and complexity analyzer share the results of several
  syntax-tree walks across nested chunks. Python, JavaScript and TypeScript also reuse
  call information where possible. All chunks of 2,967 compared files are the same as
  before.
  (Consiliency/treesitter-chunker#1127)
- Large JavaScript and TypeScript files with many declarations, such as those from API
  generators, are read faster. The metadata no longer needs a search through all
  declarations of a file, class or block for each of them. Inside a syntax error in
  TypeScript, one such search remains. The results are the same.
  (Consiliency/treesitter-chunker#1122)

## [11.0.0] - 2026-12-31

The map of calls has the calls that it missed before, most of all those outside
functions, such as `const A = make(1)`. This is a new major version because the results
change for most projects. No function or option was removed.

Before upgrading, note these changes:

- **Extract stored graphs again:** symbol graphs and Boundary IR of Python, JavaScript,
  TypeScript, TSX, C, C++, Rust and Go have more calls, and a new node `<module>` for each
  parsed file with code. In symbol graphs, `symbol_lookup` also has new entries for other
  chunks that own calls, such as variables. None of the new entries is in `symbols` or in
  the result of `find_symbols`. The nodes and calls from before keep their IDs. Totals,
  clusters and digests that you computed from them change. The Boundary IR schema versions
  do not change.
- **A name no longer means a function in another language:** if your graphs hold more
  than one language, some calls and dependencies become `unresolved`, get fewer
  candidates, or resolve to a function in their own language instead. In Boundary IR,
  the ID of a dependency contains its target, so the ID of such a dependency changes too.
  If the only candidate that is left is the symbol itself, the dependency is gone. With
  `call_resolution` `structural` or `imports`, the provenance of a call no longer has the
  rule `t1.family`. If that was its only rule, the call has no `call_rules` and no
  `call_resolution` there, even if its candidates are the same.
- **Chunk again** if you store `calls` or `call_spans` of chunks: they have more entries,
  and a call of a private method such as `obj.#load()` has the name `obj.#load`, not `obj`.
  Chunks and their IDs do not change.
- **Caches:** the first incremental run of Boundary IR after the upgrade reads all files
  again. `DefaultChunkCache` ignores entries from an earlier version, and cannot import a
  nonempty backup from one.

### Added

- Calls outside functions and classes have an edge. Its source is the innermost type or
  namespace around the call, or else the smallest chunk, such as the variable, or else the
  new node of the file. That node has the name `<module>`. In the languages above, every
  parsed file with code has one, whether it owns a call or not. Its ID depends only on the
  path and the language. See
  [Owners of calls](docs/interface-boundary-spec.md#owners-of-calls-and-the-node-of-a-file).
  (Consiliency/treesitter-chunker#1025)
- More forms of calls are read. The
  [list of forms](docs/metadata-extraction.md#calls) names all.
  (Consiliency/treesitter-chunker#1025)
  - Python, JavaScript and TypeScript: `(make)(3)`, and decorators without parentheses,
    such as `@make`, with the kind `decorator`.
  - JavaScript and TypeScript: `this.#load()`.
  - TypeScript: `(make as any)(3)`, `(make<string>)(3)` and other type syntax around the
    name.
  - C++: `make<int>()`, `obj.template make<int>()`, and `new X()`, `new X` and `X{1}` with
    the kind `constructor`.
  - Rust: `make::<i32>(1)`, `(self.callback)(1)`, and calls in the arguments of macros of
    the standard library, such as `println!("{}", make())`.
  - Go: `F[int](1)`, if `F` is a generic function of the file, or if the index can only be
    a type.

### Fixed

- A call or a dependency such as `load` in a TypeScript or Go file no longer links to a
  Python function with the same name. Bare names are looked up only in the same language,
  or in a related one: JavaScript with TypeScript, and C with C++. This also applies to
  languages that are made to be called from others: a Rust call of a C function through a
  foreign interface is `unresolved` now, and so is a Python or TypeScript call of a bare
  name that is only a BAML function. A call through the generated BAML client, such as
  `b.Pick(x)`, had no link before either.
  (Consiliency/treesitter-chunker#1113)
- With `call_resolution` `structural` or `imports`, the names in a decorator of a
  JavaScript or TypeScript class are looked up outside of the class, and those in a
  decorator of a TypeScript parameter outside of the method. A parameter no longer hides
  the function that decorates it. An assignment in such a decorator can also change which
  other calls of the name resolve.
  (Consiliency/treesitter-chunker#1025)
- C and C++ attributes such as `__attribute__((format(printf, 1, 2)))` are no longer calls
  of a function `format`. (Consiliency/treesitter-chunker#1025)

## [10.1.0] - 2026-12-30

This release reads more valid TypeScript, BAML and PostgreSQL, and Boundary IR can scan
folders that it normally skips.

Before upgrading, note these changes:

- **Chunk again:** TypeScript, TSX, BAML and PostgreSQL files that use the syntax listed
  under **Fixed**. The way that IDs are calculated does not change, but a file that had a
  syntax error can get other chunks.
- **Extract stored graphs again:** symbol graphs and Boundary IR can have more or
  corrected calls and edges for these languages. The Boundary IR schema versions do not
  change.
- **Dependencies:** the package requires `tree_sitter` 0.26.1 or newer (below 0.27) and
  version 0.2.0 of its TypeScript grammar. The extra `baml` requires version 0.2.0 of the
  BAML grammar.
- **Chunk cache:** `DefaultChunkCache` ignores entries from an earlier version, and cannot
  import a nonempty backup from one.

### Added

- Boundary IR can scan directories named `archive`, `build` and `dist` with
  `include_dirs` in Python or repeatable `--include-dir` flags on the CLI. The
  scan includes them in call resolution and records the selection in its output
  (Consiliency/treesitter-chunker#1094).

### Fixed

- A new installation includes `click` again. Recent versions of `typer` do not install it,
  so `import chunker.grammar_management`, `chunker.grammar`, `chunker.build` and
  `python -m chunker.grammar_management.cli` failed with `ModuleNotFoundError`. `requests`
  is declared as a dependency too.
- Tree-sitter 0.26.1 fixes a crash when code reads large row or column numbers
  from a parser's `Point` repeatedly (Consiliency/treesitter-chunker#1104). In a
  file with a syntax error, the chunks next to the error can differ.
- **Chunk again:** TypeScript and TSX use grammar 0.2.0. Affected files can
  gain declarations and calls when they use arrays or other types built from
  `import("x").T`, type-only star re-exports, or bare ampersands in TSX text
  and attributes. They can also lose false ones: after such a syntax error,
  function types were recorded as functions and some declarations as calls.
  Where TypeScript reads `<` as a comparison, as in `f<A>-b` or with a line
  break before `[0]` in `f<A[0]>(b)`, no call has a type list. Calls such as
  `new a!.b(x)` now report the full constructor reference and byte span in call
  lists and Boundary IR edges. A line break before `!` ends the constructor,
  and a method after completed nested constructors is reported as a method
  (Consiliency/treesitter-chunker#1092, Consiliency/treesitter-chunker#1077).
- **Chunk again:** PostgreSQL reads more `ANY`, `ALL` and `SOME` subqueries,
  `MERGE` branches without a condition, and comparisons with `= NOT`.
  Affected files can have new statement chunks and more Boundary IR edges in
  routine bodies (Consiliency/treesitter-chunker#1093).
- **Chunk again:** the BAML extra uses grammar 0.2.0. Files that previously
  gave text or a parse error can now yield chunks when they use
  `Fn@parse(...)` or `Fn@spec(...)`, assignment-style clients, unquoted model
  names with numbers after dots or with colon tags, or unquoted HTTP(S) URLs.
  So can files with tuples, function values such as `let g = Id<int>;`, raw
  quoted arguments such as `f(r"hi")`, or `spawn` with a name or several
  modifiers. The grammar keeps identifiers named `type` and comments next to
  unquoted values, handles named arguments consistently, and reads `Id<int>(1)`
  as a call. A match arm `let const =>` is now a parse error, because `const`
  is a reserved name there (Consiliency/treesitter-chunker#1023).
- **Chunk again:** in TypeScript and TSX, a line that starts with `(` after a line
  that ends with a cast, as in `const p = a as T`, is a statement of its own. The
  reference and byte span of a call there no longer start at the cast. A mock of a
  module there, as in `(jest as any).mock("./one")`, now counts, so calls into that
  module are no longer linked.
- Call resolution no longer takes an import type, as in `x is import("./a").T`,
  or an `import type` of a module such as `node:module` for an import that runs.
  More calls in TypeScript projects are linked to their target.
- `DefaultChunkCache` skips chunks made with another installed version of
  Chunker, Tree-sitter, the language pack or a grammar package. A nonempty
  backup from an earlier version cannot be imported. Build the cache again
  from the source files.

## [10.0.0] - 2026-12-29

This major release fixes silent wrong results: missing functions and calls, IDs that
changed with the line number, and processors that lost text or gave wrong positions.

Before upgrading, note these changes:

- **Chunk again:** C, C++ and Lua files, and the files that you read with
  `MarkdownProcessor`, `ConfigProcessor` or `LogProcessor`.
  - Nearly all C and C++ files get new IDs, as functions are now identified by their
    names. A named function keeps its `definition_id` when only its line changes and its
    qualified route stays the same. Its `chunk_id` and `node_id` change when its byte
    offset changes.
  - Lua files get chunks for named functions, and new IDs for function expressions in them.
  - The three processors give different chunks and positions for many files. Markdown and
    configuration `CodeChunk` IDs also change where the text or start offset changes.
    `MarkdownProcessor` now splits long sections between their paragraphs.
  - R Markdown files, if you chunked them with streaming or `VFSChunker`. Lines and byte
    offsets now count from the start of each code block, as with `chunk_file()`.
- **Extract stored graphs again:** symbol graphs and Boundary IR have more call edges for
  TypeScript and TSX, complete parameters in signatures, and the new C, C++ and Lua IDs.
  `build_xref()` gives `INHERITS` edges. The Boundary IR schema versions do not change.
- **New warnings:** Boundary IR has a `boundary.syntax_error` warning for files that the
  parser cannot read cleanly, and `boundary.code_unread` for TypeScript and TSX code that
  it hides.
- **VS Code extension:** it is removed; see **Removed**.

### Removed

- The VS Code extension under `ide/vscode/treesitter-chunker`. Its commands to chunk and
  export did not work with current releases, and it was not part of the Python package.
  Use the command line instead: `treesitter-chunker chunk FILE --json`
  (Consiliency/treesitter-chunker#1046).

### Fixed

- The check whether a file such as `sdk` or `SDK` shadows the TypeScript or JavaScript
  import `./sdk` no longer depends on unrelated files. In 9.0.0, the text `rootDirs` in
  any file, a file over 4 MiB, or a filename with a backslash, also in `dist/` or
  `.venv/`, could change how the import resolves (Consiliency/treesitter-chunker#1064).
- Lua: named functions, such as `function f()`, `local function g()`, `function M.f()`
  and `function M:m()`, give chunks and Boundary IR nodes. Before, they were missing
  without an error. A function expression inside a named function now has it as its
  parent, so its ID changes. Chunk Lua files again (Consiliency/treesitter-chunker#1049).
- C and C++: `qualified_route` has the name of each function, such as
  `function_definition:f`. Before, most functions had their line there, so a line added
  above them changed their `definition_id`, and `symbol` and `qualified_name` of some
  methods were those of the class. Destructors, operators and functions that a macro
  such as `TEST(Suite, name)` defines have a name too. Functions in templates, unnamed
  namespaces and nested classes no longer depend on the line either.
  **Chunk again:** nearly all C and C++ files get new IDs. See
  [C and C++](docs/chunk-identity.md#c-and-c) (Consiliency/treesitter-chunker#1049).
- `EnhancedChunker.chunk_file_incremental()` gives the same chunks as a new parse of the
  file. Before, it could miss new functions, cut chunks or keep old positions after an
  edit, and it cached that result (Consiliency/treesitter-chunker#1039).
- `EnhancedChunker` no longer returns the cached chunks of another language if a file is
  read again with a different `language` (Consiliency/treesitter-chunker#1039).
- `EnhancedChunker` gives correct line numbers for Python files in which a lone CR ends
  the lines (Consiliency/treesitter-chunker#1039).
- `IncrementalParserImpl` in `chunker.performance` gives the right tree after several edits
  in one step. Before, some nodes could be wrong. `update_chunks()` also moves a chunk that
  starts where text was inserted, and keeps all fields of the chunks that it moves
  (Consiliency/treesitter-chunker#1039).
- The batch processor in `chunker.performance` reads `.ts` and `.tsx` files with the
  TypeScript and TSX grammars. Before, it used JavaScript and missed declarations such as
  interfaces (Consiliency/treesitter-chunker#1039).
- `CacheManager.invalidate_file()` in `chunker.performance` takes the path literally.
  Before, it left the entries of files such as `[slug].py` in the cache
  (Consiliency/treesitter-chunker#1039).
- `chunker.performance` (Consiliency/treesitter-chunker#1039):
  - `PerformanceManager` rates only percentages. Before, it took sizes, CPU frequencies
    and load averages for percentages, so `overall_health` was `critical` on practically
    every machine, and `optimize_system()` changed settings of the process without need.
    The metrics now have correct units.
  - The memory optimization no longer turns on the garbage collection statistics on
    stderr.
  - `OptimizationEngine.validate_optimization()` uses the newest result of a strategy. An
    exception in a strategy is recorded as a failure.
  - `PerformanceUtils.get_function_performance_stats()` finds the times and the memory use
    of a function that has both decorators.
  - `MemoryPool` can give out and take back `byte_buffer` and `chunk_list`. Before, both
    raised a `TypeError`. `get_stats()` includes parsers.
  - `PerformanceMonitor` no longer keeps a record of every operation.
- `MarkdownProcessor` no longer loses or cuts text: a code block or table directly after
  front matter, a code block directly after a table, table rows without a line break or
  with spaces at the end, text of one or two characters, elements with CRLF line ends,
  and code fences that are indented, unclosed, made of `~~~` or longer than three marks.
  The written-out characters `\n\n` no longer split text
  (Consiliency/treesitter-chunker#1040).
- `MarkdownProcessor` splits a section with more than `chunk_size` words (default: 50)
  between its paragraphs. Before, a long section stayed one chunk. Paragraphs and lists
  stay whole, and headers stay with the text after them. The metadata `header` and
  `header_level` name the section also in its later parts
  (Consiliency/treesitter-chunker#1040).
- `MarkdownProcessor` takes `---` lines for front matter only if the file starts with one
  (Consiliency/treesitter-chunker#1040).
- The chunks of `MarkdownProcessor` have byte offsets in UTF-8 bytes, not characters, and
  `end_line` is the last line of the chunk (Consiliency/treesitter-chunker#1040).
- **Chunk again:** the IDs of Markdown chunks depend on the content and the start offset.
  They change where the chunks themselves change, so in most files with long sections, and
  where a character outside ASCII comes before the chunk
  (Consiliency/treesitter-chunker#1040).
- `MarkdownProcessor.process_file()` reads the file. Before, it chunked the file name
  (Consiliency/treesitter-chunker#1040).
- `process_stream()` of `MarkdownProcessor` and `ConfigProcessor` returns the chunks.
  Before, it returned nothing (Consiliency/treesitter-chunker#1040).
- `ConfigProcessor.process_file()` no longer takes a file name with `=`, `:` or a bracket
  for the content (Consiliency/treesitter-chunker#1040).
- `MarkdownProcessor` accepts `overlap_size` in `format_specific`. Before, it raised a
  `TypeError`. Settings given to `process_file()` apply to that call only
  (Consiliency/treesitter-chunker#1040).
- `ConfigProcessor` no longer loses, repeats or merges text
  (Consiliency/treesitter-chunker#1040):
  - INI: repeated sections and headers with a comment after them are separate chunks, and
    a group of related sections contains each section between them once.
  - TOML: each `[[array.table]]` is a chunk, a header can have a comment or a `]` in quotes,
    and comments before the first table stay. The `toml` package is no longer needed.
  - YAML: the chunk of a block section ends before the next top-level entry. Consecutive
    root values share a chunk. Dashed and quoted keys, lists at the top level, several
    documents and custom tags work.
  - Files without a known extension: assignments with a URL are read as INI, and text in
    an unknown format is one chunk.
- The chunks of `ConfigProcessor` have the right line and byte positions, also those of
  split JSON files, which now keep the text as written. `process_file()` keeps CRLF
  (Consiliency/treesitter-chunker#1040).
- **Chunk again:** the IDs of config chunks change where their text or start changes, as in
  most YAML files and split JSON files (Consiliency/treesitter-chunker#1040).
- `LogProcessor` no longer loses or repeats lines (Consiliency/treesitter-chunker#1040):
  - The lines around an error group stay, in chunks of their own. Before, they were
    dropped. The metadata describes the entries of the chunk.
  - With `chunk_by="level"`, only entries that follow each other are grouped, so the
    chunks keep the order of the file.
  - Timestamps such as `2024-01-01 12:00:00`, also with an offset, are read, so time
    windows split such logs. A text that only looks like a timestamp, such as
    `JOB 42 12:00:00 done`, is no longer an error.
- The chunks of `LogProcessor` have the right line and byte positions and keep the line
  ends of the file. `can_process()` accepts a string (Consiliency/treesitter-chunker#1040).
- TypeScript and TSX: a call with type arguments after an operator, such as
  `await api.get<User>("/me")`, `!isUser<T>(x)` or `x + size<T>(y)`, is in the `calls`
  metadata, the symbol graph and the Boundary IR call edges. Previously, some such calls
  were missing without an error, and a following call, such as `.c()` in
  `await a.b<T>().c()`, began at the operator. The outer call of `(await f<T>())()` is no
  longer recorded, as for `(await f())()` (Consiliency/treesitter-chunker#1037).
  With `call_resolution`, such a call is now checked as a call, not as a value that is
  read (Consiliency/treesitter-chunker#1068).
- TypeScript and TSX: a call whose callee ends with `!`, such as `this.onClose!(x)`, is in
  the `calls` metadata, the symbol graph and the Boundary IR call edges. Previously, such
  calls were missing without an error. A callee such as `b!.c` in `a + b!.c(x)` or
  `<T>b!.c(x)` no longer begins at the operator or the type
  (Consiliency/treesitter-chunker#1075). `new a!.b(x)` is no longer recorded as a call of
  the method `b`: TypeScript constructs `a!.b`. Constructor calls with `!` are still
  recorded only up to the first `!` (Consiliency/treesitter-chunker#1077).
- Boundary IR warns about TypeScript code that the parser hides. TypeScript reads
  `f<T> / b() / (x)` as two divisions, but the parser reads the regular expression
  `/ b() /`, so the call `b()` is missing. The file now has a `boundary.code_unread`
  warning for each detected place, and `call_resolution` treats the file like one with a
  syntax error (Consiliency/treesitter-chunker#1063).
- Boundary IR has a `boundary.syntax_error` warning for each file that the parser cannot
  read cleanly, with the first such place. Before, nothing said that code can be missing.
  The file still counts as `parsed`. PostgreSQL and BAML files have their own reports
  instead. Older records of the incremental cache are read again
  (Consiliency/treesitter-chunker#1049).
- `build_xref()` and `/graph/xref` give `INHERITS` edges. Before, there were none, because no
  chunk had `metadata["inherits"]`. The chunks of classes, interfaces, structs and similar
  declarations of ten languages now have this list of base types
  (Consiliency/treesitter-chunker#1049).
- Signatures contain every parameter (Consiliency/treesitter-chunker#1049):
  - Python: `*args: int` and `**kw: str` are no longer missing. `signature_text` keeps `/`
    and `*`, and a parameter that is only positional or only a keyword has `kind`.
  - JavaScript and TypeScript: rest parameters and the parameter of `x => x` are no longer
    missing. In TypeScript, neither are destructured parameters, `this`, default values
    and return types such as `x is T`.
- Streaming and `VFSChunker` read the R code blocks of R Markdown files, like
  `chunk_file()`. Before, they could give no chunks, or chunks from outside the code blocks
  (Consiliency/treesitter-chunker#1049).
- With `include_retrieval_metadata=True`, `chunk_file_streaming()` sets `symbol_id` for
  chunks with a name of their own. Before, it was `None` for most files
  (Consiliency/treesitter-chunker#1049).

## [9.0.0] - 2026-12-28

This major release reads PostgreSQL files, parses more TypeScript and TSX calls, gives
streamed Scala, Clojure and SQL chunks the regular kinds, and fixes security defects in
the PostgreSQL exports.

Before upgrading, note these changes:

- **Chunk again:** some TypeScript and TSX files get new chunk IDs and spans. Streamed
  Scala, Clojure and SQL chunks get new kinds and IDs; so do those of files over 10 MiB
  in the virtual file system. The `parent_context` values of several language plugins
  change.
- **Extract stored graphs again:** in symbol graphs and Boundary IR, more dotted calls and
  dependencies are now unresolved, because they need evidence for their receiver. Refresh
  parity digests, module pairs and clustering weights too. The Boundary IR schema versions
  stay 3.0 for syntax-only output and 3.1 with semantic enrichment.
- **PostgreSQL exports:** some exporters in `chunker.export` wrote text from the scanned
  files so that it could run as SQL. If you do not trust the scanned files, write older
  scripts and `COPY` files again; see **Security**. With `format="copy"`, the data is now
  in `<name>_chunks.copy`, in the text format of `COPY`. An old `<name>_chunks.csv` stays
  where it is. `get_copy_data()` returns escaped strings; see **Changed**.
- **New required dependency:** `treesitter-chunker-typescript-grammar==0.1.0`. Platforms
  without a wheel for it, such as musl Linux and Windows arm64, need a C compiler.
- **Exit status:** `tsc repo process` exits with status 1 after a partial failure.
- **SQL:** `.sql` files without a named language still use the generic `sql` grammar.
  They are read as PostgreSQL only if you name it or set it in `.chunkerrc`. Finding the
  language of a `.sql` file now reads `.chunkerrc`, and fails if that file cannot be read
  or its `[sql]` table is wrong.
- **Python API:** `process_mixed_file()` of the multi-language processor now has the
  parameter `primary_language` instead of `_primary_language`.

### Security

- The locked API server stack moves to FastAPI 0.133.0 and Starlette 1.3.1,
  which clears six Starlette advisories. A trailing-slash redirect falls back
  to the ASGI server address when the host is rejected. `/openapi.json` now
  lists the `input` and `ctx` fields that validation errors already returned.
  Applies to source-checkout deployments run with `uv run --locked`.
- `chunker.export.PostgreSQLExporter` now writes every string in the SQL script as a
  correct literal. Before, it escaped only the quotes in the content and the parent
  context. So a file with a crafted name could run its own SQL when the script was
  loaded. Do not load older scripts of this class if you do not trust the scanned
  files; write them again. The CLI and the REST API do not use this class.
- The SQL files of `chunker.export.postgres_spec_exporter`, which `/export/postgres`
  uses, and of `chunker.export.postgres_exporter` now have the same literals. They no
  longer depend on the quoting mode or the client encoding of the database session.
- `chunker.export.postgres_exporter` with `format="copy"` now writes data that no source
  text can end early. Before, `psql` up to version 17 took a source line with only `\.`
  as the end of the data. The load then failed, and if the import file and the data were
  joined into one `psql` input, the rest of the source text ran as SQL. Do not load older
  exports that way if you do not trust the scanned files; write them again.
- The lock file also moves PyArrow to 23.0.1, which clears GHSA-rgxp-2hwp-jwgg,
  and filelock to 4.3.0, which clears the advisories that matched 3.20.3. The
  minimum versions in the package metadata do not change, so a `pip` upgrade can
  keep older versions of both (treesitter-chunker#570).

### Added

- PostgreSQL files can be chunked by statement: name the language `postgres`, as
  in `tsc chunk schema.sql --lang postgres` or `chunk_file(path, "postgres")`.
  Each function, table, trigger, `DO` block or other statement is one chunk.
  [PostgreSQL chunks](docs/chunk-identity.md#postgresql) lists the chunk types
  and the exception for `CREATE SCHEMA`.
  Before, this language gave no chunks (treesitter-chunker#1019).
- Boundary IR reads PostgreSQL files with `tsc boundary --lang postgres` or
  `extract_boundary_ir(path, "postgres")`. It lists the statements, and which tables
  and functions the bodies of functions, procedures and `DO` blocks use.
  `metadata.sql.named_only` tells for each use whether the statement only names the
  object, as in `DROP FUNCTION f`, or can use it, as in `SELECT f()`. What was not
  read is a `boundary.sql_unread` diagnostic, and `metadata.sql.references_read` tells
  for each statement whether its list is complete. PL/pgSQL bodies need the new
  extra: `pip install 'treesitter-chunker[postgres]'`. See the
  [specification](docs/interface-boundary-spec.md#postgresql-extension)
  (treesitter-chunker#1019).
- A `[sql]` table with `dialect = "postgres"` in `.chunkerrc` makes `.sql` files
  PostgreSQL wherever the language of a file is found: `chunk`, `batch`, `boundary`, the
  symbol graph, the REST API and the Python API. `overrides` sets the dialect of single
  folders. Without the table, `.sql` files still use the generic `sql` grammar.
  `extract_boundary_ir()` has the new parameter `sql_dialect`, which sets the dialect
  without a `.chunkerrc`, and `run.sql` says what decided. A `.chunkerrc` that is a
  symbolic link does not count for this table. See
  [Configuration](docs/configuration.md#sql-dialect) (treesitter-chunker#1019).

### Changed

- TypeScript and TSX now load from the new required dependency
  `treesitter-chunker-typescript-grammar==0.1.0` instead of the language pack.
  A missing or broken package is an error; only `ZeroConfigAPI` still returns
  the text in line chunks, with `fallback_reason="tree_sitter_failed"`. Platforms
  without a wheel for the package, such as musl Linux and Windows arm64, need a C
  compiler to install chunker. A custom compiled grammar with an approved pin
  still takes priority. If its file loads but the grammar in it is then
  rejected, for example for its ABI version, that is now an error too. The first
  incremental Boundary IR run re-extracts TypeScript and TSX files. The parallel
  chunk cache now also stores chunks for both dialects
  (treesitter-chunker#1017, part of treesitter-chunker#543).
- `chunker.export.postgres_exporter` with `format="copy"` writes the data to
  `<name>_chunks.copy` in the text format of `COPY`, no longer to `<name>_chunks.csv`.
  `get_copy_data()` returns the matching command, and rows with escaped strings: a data
  line is `"\t".join(row) + "\n"`.
- For contributors: `scripts/mypy_gate.py` now fails when a file has more
  instances of a type error than the baseline accepts. The baseline holds one
  line per accepted error, and `--update` still only removes lines
  (treesitter-chunker#594).

### Removed

- Retired the stale Homebrew and conda source templates
  `homebrew/treesitter-chunker.rb`, `packaging/homebrew/treesitter-chunker.rb`,
  `treesitter-chunker.rb` and `conda/meta.yaml`. They carried placeholder
  checksums and outdated versions and have not been a supported way to install
  since 5.0.0.
  Install the main package from PyPI; see [docs/packaging.md](docs/packaging.md)
  for the native package status (treesitter-chunker#679).

### Fixed

- `process_mixed_file()` of the multi-language processor now honors a primary language
  that is not empty for `.sql` files. Before, it ignored the parameter, which is now
  named `primary_language` as in the interface.
- `chunk` and `batch` show a warning for a `.chunkerrc` that is not UTF-8 or is nested
  too deeply, as for other broken files, and no longer end with a traceback.
- A value that is exactly `\N` is no longer loaded as NULL from the `COPY` files of
  `chunker.export.postgres_exporter`.
- The SQL script of `chunker.export.postgres_exporter` no longer doubles backslashes in
  the stored text. It now loads without an error: a double quote in the metadata of a
  chunk made the JSON invalid, and one index statement was not valid SQL.
- `chunker.export.PostgreSQLExporter` writes `NULL` for a chunk without a parent context
  instead of the text `NULL`.
- TypeScript and TSX files with an import type as the first type argument of a
  call, as in `f<typeof import("x")>()` or `f<import("x").T>()`, or with type
  arguments on a tagged template, as in ``tx<Row[]>`select 1` ``, now parse
  without an error. Both forms are read as calls. In a function declaration, as in
  `function g() { return f<typeof import("x")>(); }`, the chunk's `calls` metadata
  and the Boundary IR call edges now include them. In `await f<T>()` and
  `await f<typeof import("x")>()`, the call to `f` is still absent from chunk
  metadata and Boundary IR call edges. An import type with its own type arguments,
  as in `f<import("x").T<number>>()`, and an array of an import type still give an
  error. An arrow function whose body is such a template, as in
  ``(tx) => tx<Row[]>`select 1` ``, used to end before the template, also in files
  that parsed without an error. Its chunk ID and span change, and so do its
  Boundary IR span and call edges (treesitter-chunker#1017).
- `list_languages()` and `get_language_info()` now know the required grammars
  (Python, JavaScript, TypeScript and TSX) also when the language pack cannot be
  imported. A language pack that raises an error other than `ImportError` on
  import is now treated like a missing one, with a warning in the log. Damaged
  metadata of the required packages, or metadata without a valid version, is now a
  `ParserInitError` instead of another exception or a wrong cache identity
  (treesitter-chunker#1017).
- A type assertion to a qualified generic type, as in `x as a.b.C<D>`, no longer
  loses the type's own name from chunk `dependencies`
  (treesitter-chunker#1017).
- `TypeScriptMetadataExtractor.extract_signature` now reads `method_signature`
  nodes in interfaces, classes and object types. Only interface methods receive
  the `interface_method` modifier. Abstract method signatures remain
  unsupported. Chunk output, chunk IDs and Boundary IR do not change
  (Consiliency/treesitter-chunker#936).
- `GrammarDownloadManager` now requires compiled version and digest proof before
  reusing a cached `.so` artifact, stages builds before replacing the cached
  library, and fails closed on legacy metadata lacking compiled version proof
  (Consiliency/treesitter-chunker#930).
- Parser leases now clear unfinished parses before reuse and disable DOT graph
  tracing on every lease return, including configured, invalidated, mutated
  and exceptional exits. Disabling an active trace closes its descriptor.
  Pass a dedicated duplicate of a writable file to keep your file open.
  The factory discards parsers with changed ranges, language or logging
  callbacks and leases held across `clear_cache()`
  (treesitter-chunker#900, treesitter-chunker#972).
- `tsc boundary --incremental` reports invalid cache placement in one line on
  stderr and exits before writing Boundary IR or cache files
  (treesitter-chunker#916).
- JavaScript and TypeScript plugins emit directly exported declarations once,
  preserving their chunk IDs and spans and deriving parent context from the
  enclosing chunk (treesitter-chunker#931).
- The C, C++, JavaScript, Julia, MATLAB, OCaml, Python, Rust and TypeScript
  plugins now give nested chunks the same `parent_context` wherever the parent
  starts in the file. Before, the parent's name was read at the wrong offset
  unless the parent started at the first byte, so the context could be empty,
  generic or a source fragment. `parent_context` values from these plugins
  change; chunk IDs and spans do not (treesitter-chunker#1002).
- Plugins generated from `templates/language_plugin.py.j2` now read recognized
  parent names at the correct byte offsets when building `parent_context`.
  Previously generated plugins need to be regenerated or updated manually
  (treesitter-chunker#1008).
- The source grammar fetch and build scripts now exit unsuccessfully for an
  unknown language, a failed fetch or build, or a build that produces no
  library (treesitter-chunker#896).
- The source grammar fetch and build scripts now make up to three attempts per
  requested download, waiting 1 and then 2 seconds. They stop early for
  recognised permanent errors. The grammar manager clones into a temporary
  staging directory and moves it into place only after the clone succeeds. It
  attempts to remove the staging directory and logs a warning if it cannot
  (treesitter-chunker#904).
- Python call resolution withholds method targets when reflective access, a
  classmethod or `__new__` receiver, a bound classmethod, or an implicit class
  cell can expose a local class (treesitter-chunker#890). Python scoped caches
  refill once at fact version 49.
- `tsc repo process --output` writes valid JSON with chunk names and structured
  file errors. A partial failure exits with status 1 after writing the results.
  The incremental checkpoint advances only after a successful scan and any
  requested JSON output has been written. In Python,
  `process_repository(..., on_result=callback)` passes the results to the
  callback before the checkpoint is saved; if the callback raises, the
  checkpoint stays in place (treesitter-chunker#898).
- Parallel chunking reports parser errors for the affected file and preserves
  the rest of the batch. The timeout budget includes submission time, and
  results that become available during timeout cleanup are collected. VFS
  directory chunking returns materialized lists for large files and skips
  malformed files (treesitter-chunker#897).
- `ParallelChunker.chunk_files_parallel` now handles `BrokenProcessPool` raised
  during task submission instead of aborting the batch. Already-accepted futures
  are still collected under the caller's deadline, completed results are
  preserved, and requested paths with no completed result get empty chunk lists
  (Consiliency/treesitter-chunker#948).
- Boundary IR and symbol graphs apply the fixed source exclusions below the
  selected root (treesitter-chunker#899). Incremental Boundary extraction omits
  the configured in-tree cache by path, including dot-prefixed cache
  directories, and rejects a cache directory equal to the source root.
  Incremental semantic resolvers receive files and nodes in cold extraction
  order. Existing warm output can change if it included cache files or depended
  on the previous incremental order.
- Python and JS/TS dotted calls and member dependencies now require receiver
  evidence in default symbol graphs and Boundary IR (treesitter-chunker#879).
  Guarded module members and direct Python class methods can resolve. Implicit
  `self` and `cls` calls can lose plausible targets. Import statements in all
  languages are unresolved observations. In languages without a qualifier
  resolver, calls and dependencies qualified with `.`, `::` or `->` keep
  their raw reference and become unresolved. Cache v4 rebuilds older records.
  Re-extract stored graphs and
  refresh parity digests, module pairs and clustering weights. Compare calls
  by site ID. A changed non-call endpoint can change its edge ID.
- Python `structural` and `imports` call resolution withholds lexical proofs
  from callers with uncertain parsing, including function-local lookups
  (treesitter-chunker#812). Refresh stored Python scoped graphs and Boundary
  IR.
- Scheduled CI reads the public runner-image deployment record anonymously.
  When an evidence lookup fails, the decision log identifies the lookup and
  reports the available HTTP status and rate-limit information before running
  the full suite (Consiliency/treesitter-chunker#825).
- `chunk_file_streaming`, VFS streaming (including files over 10 MiB) and
  `ParallelChunker(use_streaming=True)` classify Scala, Clojure and SQL chunks
  as regular chunking does. Scala methods and case classes, Clojure defining
  forms such as `defn` and `def`, and SQL statements such as
  `select_statement` and `create_table_statement` get the regular kinds. So
  does `CREATE PROCEDURE` and `CREATE FUNCTION` text the SQL grammar rejects
  (Consiliency/treesitter-chunker#815).

  This change is for 9.0.0. Streaming output in 8.x keeps the earlier kinds
  and IDs. Apply the following when adopting 9.0.0.

  Relabelled chunks get new kinds. Their routes, definition IDs and occurrence
  IDs change, as do those of their descendants. Children of chunks whose IDs
  change get updated parent links. With retrieval metadata enabled, a changed
  normalized kind also updates `metadata["kind"]` and
  `metadata["semantic_text"]`. Rechunk affected streamed Scala, Clojure and SQL
  collections and refresh stored retrieval records. Spans, content, lines and
  regular output are preserved. See
  [Chunk identity](docs/chunk-identity.md#streaming-kinds-for-scala-clojure-and-sql).

## [8.0.0] - 2026-12-01

This major release hardens grammar installs, adds experimental scope-aware call
resolution (off by default) and a verified grammar download command, and fixes
many chunking, export and cache defects.

Before upgrading, note these changes:

- **Grammar install and update** skip npm lifecycle scripts by default, publish
  only a library they compile themselves, and need a C compiler when they
  build. See **Security**.
- **New runtime dependencies:** `truststore`, `certifi` and `filelock`.
- **Incremental cache backups** without a version must be rebuilt from source.
- **Partitioned structured Parquet exports** write chunks under
  `<base>_chunks/`.
- **Stricter input:** token budgets must be positive, `/graph/cut` rejects
  negative bounds, `/graph/xref` returns HTTP 400 for unknown extensions, and
  `batch` returns status 1 for a missing explicit path.
- **Changed records:** JS/TS symbol graphs and Boundary IR list one more
  unresolved call for each `f()()` expression, so edge counts and parity digests
  can change. Files with lone CR line endings and token-limited chunks can get
  new rows, spans, edge IDs or occurrence IDs, so rechunk them. Streaming
  results change for Dart, R, Elixir, Svelte and Dockerfile. Existing
  chunk-cache entries refresh on first use. The Boundary IR schema version is
  unchanged (3.0).
- **Detection:** `.raku` is no longer detected, and `.rst`, `.asm` and `.s` use
  the names `rst` and `asm`.
- Scope-aware call resolution stays off by default.

### Security

- Grammar install and update (`python -m chunker.cli grammar install`/`update`
  and the Python API) no longer run npm lifecycle scripts from the cloned grammar
  or its dependencies by default. They now run `npm install --ignore-scripts`.
  For a grammar you trust, `--allow-npm-scripts` (or `allow_npm_scripts=True`)
  removes the checkout's `node_modules` and runs one ordinary install with
  scripts enabled, so dependencies may download again. npm 12 still requires
  per-dependency approval, and blocked hooks are reported. A failed update
  stays retryable at the same revision, and overlapping operations on one
  checkout are refused. The trusted retry also clears `node_modules` in npm
  workspaces. (Consiliency/treesitter-chunker#641,
  Consiliency/treesitter-chunker#790)
- Grammar install and update now compile the grammar's C sources and publish
  only that fresh build, after its approved SHA-256 check. A library committed
  to the grammar repository is never published. These commands need a C
  compiler when they build. (Consiliency/treesitter-chunker#642)

### Added

- **Experimental**, `call_resolution="imports"`: renamed JS/TS imports
  (`import { save as store } from './db'; store()`) can resolve to the proven
  export, recorded as `t2.import_alias`. Only relative specifiers are
  eligible. Substitution is withheld whenever the target file or export could
  differ, for example competing `.js`/`.ts` sources, look-alike suffix
  siblings, decorators, `rootDirs`/`moduleSuffixes` settings or unreadable
  paths. Python is intentionally excluded. On the reference corpora, graphbase
  gains 4 resolved calls and every other root is unchanged. Refresh persisted
  imports-mode results. (Consiliency/treesitter-chunker#684)
- **Experimental**, `call_resolution="imports"`: a bare call to a function's
  own nested helper in JS, TS, TSX or Python resolves to that nested
  declaration (`t2.nested_local`), even where it previously resolved to an
  unrelated same-name symbol. Static rebinding withholds substitution, as does
  any analysis uncertainty: `nonlocal`/`global`, reassignment, `del`,
  duplicate or conditional definitions, direct `eval`, decorators in the body,
  and `arguments` aliasing. Across the 16 reference roots, 183 resolved calls
  move to the correct declaration and 840 more calls resolve. The roots
  overlap, so some calls are counted more than once. Scope fact
  versions advance to Python 45 and JS-family 31. Two shared corrections come
  with it in all modes:
  - `(/* note */ eval)(src)` is recognised as a direct eval, so some lexical
    edges become ambiguous.
  - `export default f<T>` exports `f`.

  (Consiliency/treesitter-chunker#685)

- **Experimental**, Python `call_resolution="imports"`: an ordinary module's
  same-file calls keep the target that `structural` proves, even when another
  file writes or exposes that module. Package initializers, files that mention
  `__path__`, and files with uncertain parsing or a local evaluator keep the
  previous checks. Across eight overlapping Python roots, 1,504 more calls
  resolve and none changes target. Python scope-fact version 46 refreshes
  persisted facts. (Consiliency/treesitter-chunker#706, Consiliency/treesitter-chunker#725, Consiliency/treesitter-chunker#783, Consiliency/treesitter-chunker#784)
- JavaScript, TypeScript and TSX callable-return expressions such as `f()()`
  report the outer call as its own unresolved call site. Existing call IDs and
  edges are unchanged, and JS-family scope-fact version 32 refreshes persisted
  facts. (Consiliency/treesitter-chunker#602)
- `GrammarAnalyzer` capabilities and JSON exports include `symbol_analysis`,
  and reports print its status, so an expired `nm` deadline is distinguishable
  from an empty symbol table. (Consiliency/treesitter-chunker#575)
- Python symbol lookup can return the single plain, unconditional `global`
  write that creates a module name. The function may never run. (Consiliency/treesitter-chunker#779)
- **Experimental**, JS/TS `call_resolution="imports"`: an ordinary named import
  can resolve when use of Node's module system is the only run-wide concern.
  Unreadable static dependencies, ambiguous source files, CommonJS taints and
  every other check still withhold. Across the 16 overlapping reference roots,
  472 more calls resolve and none is lost or changes target. JS-family
  scope-fact version 33 refreshes persisted facts.
- `treesitter-chunker setup prewarm --deadline 600` and the Python
  `chunker.prewarm.prewarm()` API download the language-pack bundle ahead of
  time, with their own time limit (300 seconds by default), and verify its size
  and SHA-256. An ordinary cold first use still has the pack's 60-second limit,
  and its timeout error now names the artifact and this command. On Windows the
  cache must be under `LOCALAPPDATA`. Adds `truststore` and `certifi` as
  runtime dependencies. (Consiliency/treesitter-chunker#357)
- The parallel chunk cache can now store results for a pinned Linux or macOS
  compiled grammar that owns its export and language table and depends only on
  recognized system runtime libraries. Universal macOS binaries, grammars with
  other linked libraries, Windows DLLs, pack grammars and the BAML companion
  still parse without that cache. Python and JavaScript cache identities are
  unchanged. Grammar metadata for `c_sharp` follows the parser's `csharp`
  selection. (Consiliency/treesitter-chunker#543)
- **Experimental:** opt-in scope-aware call resolution, `call_resolution`
  (treesitter-chunker#682). It is a keyword-only option on
  `extract_symbol_graph`, `extract_symbol_facts_for_file`,
  `assemble_symbol_graph` and `extract_boundary_ir`, and the
  `--call-resolution` flag on `symbols extract` and `boundary`. It is
  orthogonal to `resolution_mode`. `assemble_symbol_graph` also gains
  `language_filter`, the run's `language` argument. What each value does,
  before the refinements listed above:
  - `"name"` (the default) is today's name-only resolution. Output, cache keys
    and cache records are byte-identical to omitting the option.
  - `"structural"` narrows `ambiguous` call edges whose callee is a bare
    identifier in a Python, JavaScript, TypeScript or TSX file. In
    JavaScript, TypeScript and TSX files a per-file scope pass looks the
    callee up through the lexical scope chain (class bodies skipped,
    parameter scopes, function-expression self names, `let`/`const` across
    their whole block). An edge resolves only when that lookup proves one
    remaining candidate: a single definition (`t1.lexical`), the body of a
    TS overload set (`t1.ts_overload`), or, in plain JavaScript, the last of
    two or more function declarations directly in one function body or
    script top level (`t1.js_hoist`); other duplicate bodies narrow to the
    group and stay ambiguous. Parameters, locals, reassigned names,
    block-level functions (which also turn hoisting off), `eval`/`with`,
    ambient declarations (also inside `declare` blocks) and bodyless ones,
    enums and namespaces, and calls inside TS enum bodies never resolve.
    Neither do a name a body function shares with a parameter when the
    function uses `arguments`, nor an exported `const` in a TS namespace. A
    script-goal top level resolves only when no other file of the run may
    declare the name as a global (`script_globals`: other scripts'
    top-level names; implicit globals in any file; `window.x =`,
    `globalThis.x =`, `self.x =`, `global.x =`, `top`/`parent`/`frames`/
    `defaultView` writes, and `this.x =` or `super.x =` in functions and
    methods, in any file; `declare global`; a computed key, the global object used as a
    value, a code evaluator, a `constructor` call, a timer not given a
    function, an unsupported JS/TS file, or an HTML, XML or PHP file counts
    for every name). This holds within the run
    only: scripts outside it, and global writes no syntactic rule sees, are
    not tracked (plan risks R9 and R11). A lookup through a merged TS
    namespace body (another declaration, an exported namespace that module
    augmentation can extend, a dotted name, `declare module`/
    `declare global`, or any namespace in a script) never resolves.
    In Python files the scope pass follows LEGB: function, lambda, class,
    comprehension and PEP 695 type-parameter scopes, with class-body code
    (statements, method decorators, defaults and annotations) seeing its
    class while methods, lambdas and comprehension bodies skip it, and
    `global`/`nonlocal` redirects. A single unconditional `def` or `class`
    resolves (`t1.lexical`); **Python redefinitions never resolve**, they
    narrow to their group. Parameters, locals (every write form: assignment,
    augmented and annotated assignment, `for`/`with`/`except`/comprehension
    targets, walrus, `match` captures, `del`, `type`), imports, a single
    decorated or conditional definition, a module-level definition of a
    builtin name (which the name reaches until it runs), names a class body
    binds, any class-body lookup in a class with a base or keyword argument
    (a metaclass's `__prepare__` may supply any name), names written through
    `global` or `nonlocal` from another scope, and module-scope or
    class-body lookups in a file that may bind names at run time (`exec`,
    `eval`, `globals`, `vars`, `locals`, `__import__`, `builtins`,
    `importlib`, `sys.modules` or any `X.modules[__name__]`, `__main__`,
    `__globals__`, frame globals, those attribute names as constant strings,
    or any import, name or constant string that may name the file's own
    module, and submodule imports in `__init__.py`) or has a star import never
    resolve, nor does a module-level name that any receiver's attribute write
    (`x.name = v`, `setattr`, `__dict__.update`) may rebind, and neither does a
    private name (`__x`) looked up inside a class, which CPython mangles.
    A file that runs code from a string, a payload or an annotation
    (`exec`, `eval`, `compile`, `breakpoint()`, `cProfile`/`pdb`/`trace`/
    `timeit`/`doctest`-style helpers, `pickle` loads, `shelve`, `marshal`,
    loader `get_code`/`exec_module`, `runpy` with `init_globals`,
    `get_type_hints`, `singledispatch`, string annotations that call,
    `__annotations__` writes; a module-level variable of a code builtin's
    name, `compile = compile`, does not hide the builtin, and neither does a
    Python 2 form CPython 3 reads differently, such as `except A, exec:`;
    `code`, `trace` or `profile` imported from another package count unless
    every use reads a name the stdlib module lacks, so `from opentelemetry
    import trace` stays inert; a module named by any constant passed to
    `import_module`/`__import__`, its `package` argument and `globals`
    included, counts) resolves no call at all, function-local ones included, because such code
    can write its caller's locals through the frame; in `imports` mode it is
    also a run-wide `evaluator` cause, and any code-object source (`__code__`,
    `__closure__`, `FunctionType`, ...; reads included) a `module-object`
    cause (treesitter-chunker#699).
    A file that mentions `f_locals`, which writes function locals, resolves
    nothing. Monkeypatching from other modules is not tracked (plan risk
    R10). Wherever no binding proves a candidate, only
    the kind and family filters (`t1.kind`, `t1.family`) narrow, and only
    when two or more candidates remain. A file whose tree has syntax errors
    or a misparsed block, is too deeply nested for the scope pass, spells a
    name with a Unicode escape (JS/TS) or has a non-ASCII identifier
    (Python, whose identifiers are NFKC-normalized) or indentation that
    tree-sitter may read differently (Python: a space before a tab, a form
    feed, or a line starting with a backslash continuation), or whose
    analysis fails keeps exactly its off-mode edges. Narrowed edges carry
    `provenance.call_resolution` and `provenance.call_rules`, and
    `run.options.call_resolution` and symbol-graph
    `metadata.call_resolution` record the mode. On-mode `parity_digest`
    changes, and on-mode cache keys add the mode and a per-language-family
    fact version.
  - `"imports"` (Tier 2) does everything `"structural"` does and also
    resolves JavaScript, TypeScript and TSX calls whose callee is bound by a
    relative ES import: `import { t }`, a default import, or `ns.t()` on
    `import * as ns`. The specifier resolves in TypeScript's order to
    exactly one file of the run; **if more than one variant exists
    (`svc.ts` and `svc.tsx`, `p.js` and `p/index.ts`), the edge is left
    unchanged** (owner decision O-1). The exported name is then followed
    through the target's export table, up to three re-export or `export *`
    hops, to the one definition the target's own scope lookup proves
    (`t2.import`, `t2.namespace`). Specifiers and quoted names are compared
    by their exact string value; a literal that does not decode exactly
    fails closed. Bare specifiers, `node_modules`, path aliases,
    `package.json` fields, `.d.ts` targets, `.mjs`/`.cjs`/`.mts`/`.cts`,
    platform-suffixed siblings (`svc.ios.ts`), star conflicts, cycles,
    live bindings the exporter reassigns, default expressions, and CommonJS
    (a script-goal or `module`/`exports` module, `export =`, and any module
    another file may write through `require`, `import()` or an escaping
    namespace import or an import-binding write) never resolve. Neither does anything when some file of the run can
    rewrite any module's exports object (a code evaluator, a non-literal
    `require` or `import()`, `createRequire`, `mainModule`,
    `getBuiltinModule`, an import of `module`, the `module` object handed on,
    stack introspection through `caller`, `getFunction` or
    `Error.prepareStackTrace`, a `with` statement (treesitter-chunker#718),
    or an unparsed JS/TS file): Tier 2 records the cause and disables
    cross-module resolution for the affected callers. Identifiers spelled
    `caller` or `getFunction`, cooked string or template tokens equal to
    either name, and regex patterns containing either name trigger the
    cause, as do variable and parameter bindings with either name (a
    function's inferred `.name` and export keys expose them). JSX text
    containing either name, and JSX attribute strings equal to either
    name, match after HTML character references decode.
    Node evaluator loads and non-exempt `process` tokens also disable
    cross-module resolution (treesitter-chunker#702). The process rule
    allows specific static members and operand positions on the unbound
    global and checks the uses of aliases bound by a static import of the
    process module, in a file where no scope binds `require`; a `require`
    call of it always disables cross-module resolution, and so does a
    write to the CommonJS `require`, including a destructuring element,
    default or loop head such as `[require] = [f]`.
    Writes to those members, `on`/`once` other than a discarded call with
    arrow listeners, and loose equality other than against `null` still
    disable it, since each can hand `process` to user code.
    Causes confined to test files apply only to test callers (O-2). This
    holds within the run only (plan risk
    R12, treesitter-chunker#702).
    In Python files `"imports"` also resolves calls bound by an import:
    `from m import t`, relative forms, a function-local import, and member
    chains on an imported module (`m.t()`, `pkg.mod.t()` after `import
    pkg.mod`, `u.t()` after `import pkg.mod as u`). Module names are
    resolved one component at a time from the extraction root (the
    `sys.path` entry), a package before a module before a namespace
    directory at every component; the name is then followed through the
    target's module-scope bindings, up to three re-export hops (`__init__`
    re-exports included), to the definition the target's own scope lookup
    proves. Two or more imports of one name (`try`/`except` fallbacks)
    narrow to their group. A sibling in the importer's own directory
    (script-directory shadowing), a standard-library module name, relative
    imports leaving the root, a name that is also a submodule, a single
    conditional import, star imports, module `__getattr__`, and anything the
    target's own lookup does not prove never resolve. **Other files' writes
    to a module's globals are counted** (treesitter-chunker#697): an imported
    module object may only be read, called through, compared with `is`, or
    written by name (`m.t = f`, `del m.t`, `setattr(m, 't', f)`); a named
    write, a literal `mock.patch('m.t')` or `monkeypatch.setattr('m.t', f)`,
    makes that name unprovable, and any other use (passed to a function,
    aliased, returned, `m.__dict__`, `vars(m)`, a class-level import, a
    literal `importlib.import_module('m')`, `__import__('m')` or
    `sys.modules['m']`) makes the whole module, and every module it exposes
    (also through conditional or repeated imports), unprovable, in
    `"imports"` mode also for that module's own module-level `structural`
    proofs; a write to the importing module's own binding (`use.t = f`)
    blocks the import proof too. `import a.b as m` reads what package `a`
    binds as `b`, a package's module `__getattr__` makes its submodules
    unprovable, test files also see pytest's `rootdir` insertion, and a
    computed `mock.patch`/`monkeypatch.setattr` target turns Tier 2 off for
    test callers. Tier 2 is off for the run when a file may load or
    write any module (`exec`, `eval`, a non-literal
    `import_module` or `__import__`, other `importlib` uses, `runpy`,
    `sys.modules` other than a literal key, `sys.path`/`meta_path`/
    `path_hooks` changes, `__path__`, `__globals__`, frame globals,
    `builtins`, `__main__`) or cannot be parsed the same way by tree-sitter
    and CPython (a syntax error, a lone CR, a NUL or vertical-tab byte, a
    non-UTF-8 coding declaration, tab- and space-indented lines). Causes
    and taints from test files (`test_*.py`, `*_test.py`, `conftest.py`, or
    under `tests/` or `test/`) apply only to calls from test files, unless a
    production file imports the test file.

  IDs (`definition_id`, node IDs, `#N` suffixes and `call_site_id`) are
  identical with the option on and off. The option is experimental, and its
  behavior may change.

### Changed

- The call-resolution guide now states what a resolved edge means. It names
  the declaration that the call's name statically refers to. For JS/TS, that
  is the file selected by standard Node/TypeScript resolution of the source
  tree. Run-time replacement and build-tool remapping are out of scope.
  Existing edges already followed this contract. (Consiliency/treesitter-chunker#684)

- JS/TS `imports` mode withholds a cross-file proof when Node could load an
  extensionless file beside the selected one. Callers assembling stored facts
  must supply a complete filename inventory or the extensionless-sibling
  snapshot to prove these imports. Explicit paths such as `./svc.js` are
  unaffected. (Consiliency/treesitter-chunker#732)
- For Python, import-path settings outside the source (`PYTHONPATH`, `.pth`
  files, pytest path settings, plugins) are outside the call-resolution
  contract. Code that edits `sys.path` still withholds. (Consiliency/treesitter-chunker#734)
- Fresh canonical grammar compatibility checks report missing parse samples as
  `unknown` instead of `compatible`. (Consiliency/treesitter-chunker#588)

### Fixed

- Streaming matches regular chunking for Dart methods (signature plus body), R
  S4 declarations, Elixir module and function declarations, and Svelte
  template control-flow markers. A bodyless Dart declaration stops before the
  following function in both modes. (Consiliency/treesitter-chunker#804,
  Consiliency/treesitter-chunker#805, Consiliency/treesitter-chunker#806,
  Consiliency/treesitter-chunker#807)
- Dockerfile CRLF continuations keep whole instructions in mmap and VFS
  streaming, the Dockerfile plugin and enhanced chunking, with content and
  offsets on the physical bytes. (Consiliency/treesitter-chunker#661)
- The grammar registry and Click commands find `.dll` grammars on Windows and
  `.dylib` grammars on macOS, and still prefer existing `.so` selections.
  (Consiliency/treesitter-chunker#117)
- `grammar list` reports admitted health for each displayed library, so rows
  and summary counts agree. (Consiliency/treesitter-chunker#120)
- Grammar validation failures name the requested grammar symbol and the
  applicable trust or policy guidance. (Consiliency/treesitter-chunker#128)
- Restore keeps the publication failure in its message when a late link check
  refuses, and explains recovery for a linked grammar priority directory.
  (Consiliency/treesitter-chunker#637, Consiliency/treesitter-chunker#638)
- Svelte semantic each-block records include simple iterable and item names,
  including `$rows`, when the grammar exposes them. Each opener yields one
  record for LF, CRLF, CR and U+2028. Inline and multiline records carry the
  opener text. (Consiliency/treesitter-chunker#265)
- Call resolution, `"imports"` mode (experimental): a Python file in which any
  token spells a namespace-reaching name (`globals`, `locals`, `vars`,
  `f_globals`, `f_locals`, `f_builtins`, `__globals__`, `__import__`,
  `getmodule`, `getclosurevars`, `__loader__`, `__spec__`, `load_module`,
  `exec_module`, `get_field`, `builtins`, the annotation evaluators such as
  `typing.get_type_hints`), as a name, attribute, keyword or constant string, or
  that uses a bare `eval`/`exec` or imports `__main__`, now counts as handing
  out every module it imports, so another file writing through that namespace
  (`d["svc"].t = f`) makes the module's own calls unprovable instead of
  resolving them wrongly (treesitter-chunker#724). A package `__init__.py` hands
  out its submodules too, and a handed-out `sys`, `importlib` or `builtins`
  shuts off cross-file resolution like passing it on. Three uses are exempt
  because the object they apply to is provably not the file's own namespace:
  `exec(code, mod.__dict__)` and `spec.loader.exec_module(mod)` on a module the
  function itself creates with `types.ModuleType`, and `__import__` of a
  constant name that is not the file's own package or a module-system module
  such as `sys`; a file whose constants spell a listed name or the module
  factory as a word loses the exemptions. A loader can return the importer from
  `create_module`, so `module_from_spec` does not prove freshness. A write to
  `__class__` invalidates the fresh-module receiver proof. `inspect.getmembers`,
  `doctest.DocTestFinder` and `globs`, `rlcompleter`, `__builtins__`,
  `PyEval_GetGlobals`, a resolver given the file's own name
  (`pkgutil.resolve_name(__name__)`) and pytest's `request.module` count too.
  The Python fact version moves to 43.
- Python reference lookup excludes def splat parameters and
  assignment-expression targets while retaining reads of the same names
  (treesitter-chunker#544).
- JavaScript reference lookup excludes declared rest, renamed pattern, catch,
  loop and generator parameter bindings (treesitter-chunker#545).
- JavaScript parent context includes signatures of enclosing generator
  declarations and expressions in outer-to-inner order (treesitter-chunker#552).
- Python definition lookup returns the owning bindings for imports, unpacking,
  loops, with and exception aliases, splat parameters, and assignment
  expressions (treesitter-chunker#554).
- Python reference lookup excludes tuple and list unpacking targets and
  preserves reads in the assignment expression (treesitter-chunker#555).
- Missing-language guidance now gives the installed grammar build command and
  explains where to pin the compiled library's SHA-256 (treesitter-chunker#582).
- Fixed in-memory text fallback on Windows for languages without an installed
  grammar. When file type detection needs to inspect content, it now returns
  `UNKNOWN` for directories and other paths it cannot read (treesitter-chunker#585).
- Python chunk metadata and the complexity analyzer now recognize lone CR
  line endings in `lines_of_code` and `logical_lines` (treesitter-chunker#597).
- Non-Python chunks, call sites and Boundary IR report physical rows in files
  containing lone CR. Incremental Boundary extraction refreshes affected
  records (treesitter-chunker#601).
- yEd GraphML node labels now put the name on a separate line and show only
  the structural type when the name is empty or missing. NetworkX yEd imports
  expose the same label text (treesitter-chunker#603).
- `ZeroConfigAPI.auto_chunk_file` and `ZeroConfigAPI.chunk_text` now recover text
  with `fallback_reason="no_chunk_rules"` when the loaded grammar has no chunk
  rules. Languages with partial rules retain their empty structural results
  (treesitter-chunker#716).
- Default changed-file discovery returns a renamed file's current path when
  comparing HEAD with its first parent (treesitter-chunker#740).
- Graph cuts now retain edges between selected nodes when the source or target
  uses `source_id` or `target_id` (treesitter-chunker#741).
- Reloading a plugin configuration clears obsolete language filters and overrides.
  A failed reload preserves the last loaded settings (treesitter-chunker#742).
- HTTP `/graph/xref` uses the same language detection as `/chunk/file`,
  including JSX, and returns HTTP 400 for unknown extensions or unavailable
  parsers. `/graph/cut`
  honors zero radius and budget and rejects negative bounds (treesitter-chunker#743).
- Grammar fetch now reports an invalid existing destination as failed for that
  language and preserves its contents (treesitter-chunker#744).
- Zero-config file and text results now report the installed Tree-sitter runtime
  version after successful parsing (treesitter-chunker#745).
- The package's Documentation link now opens the project's GitHub Pages site
  (treesitter-chunker#746).
- Token-limited chunks preserve long literals, whitespace and class content in
  order and split oversized methods. Budgets must be positive. A Unicode
  scalar that alone exceeds the budget is preserved and flagged in chunk
  metadata (treesitter-chunker#747).
- Structured Parquet batch exports now isolate partitioned chunks under
  `<base>_chunks/`. Partition directory names longer than 255 encoded bytes
  use a SHA-256 digest, with original typed values preserved in the rows.
  Empty streaming exports now create or replace both schema-correct Parquet
  files (treesitter-chunker#749).
- A failed SQLite re-export preserves the previous snapshot. SQLite and PostgreSQL
  query helpers now return executable examples for their respective export schemas
  (treesitter-chunker#750).
- Parallel chunking caches the source revision it extracted. After an edit, the
  next call reads the updated content. Existing chunk-cache entries refresh on
  first use (treesitter-chunker#752).
- Incremental cache backups preserve byte spans, identities, timestamps and JSON-compatible metadata. Export rejects values that would lose their type in JSON. Rebuild unversioned backups from source (treesitter-chunker#753).
- Incremental searches return current occurrence IDs and line ranges after source shifts. Merging changes uses memory proportional to chunk and interval counts, including for long spans (treesitter-chunker#754).
- The repository ignore matcher applies nested `.gitignore` rules relative to
  their declaring directory and respects excluded parent directories. A rule
  `/generated.py` in `pkg/.gitignore` now excludes `pkg/generated.py` while
  leaving root and sibling copies eligible (treesitter-chunker#755).
- Token-limited file reads, standard VFS chunking and repository processing
  (including watch deltas) preserve source line endings. For valid UTF-8,
  contiguous source-backed chunk spans and content refer to the original bytes.
  Oversized functions retain LF, CRLF and lone CR across token splits.
  Standard VFS source decoding uses UTF-8 on all platforms. Rechunk affected
  files to refresh occurrence IDs and parent links (treesitter-chunker#758).
- Structured batch and streaming exports now apply registered transformers in
  registration order after filtering. Hooks can replace exported content,
  metadata and relationship types while preserving source IDs, spans and edge
  endpoints. Invalid hook results raise `ChunkerError`. A streaming writer may
  have emitted earlier records when a hook fails (treesitter-chunker#762).
- Batch recursive patterns now respect their directory prefix. A missing explicit
  path from arguments or stdin now returns status 1 after successful inputs are
  emitted, and its diagnostic appears on stderr even in quiet mode. Batch CSV
  now quotes fields containing delimiters, quotes or line breaks
  (treesitter-chunker#763).
- Pull requests containing a valid Git pathname with non-UTF-8 bytes now run all
  PR checks, including the three-platform matrix (treesitter-chunker#765).

- Python chunk metadata now lists each decorator call site once in `calls` and
  `call_spans` (treesitter-chunker#604).
- Python structural call resolution now treats a constant string as a
  `__main__` self-reference when a component split on format and attribute
  punctuation or whitespace (or a default `string.Template` identifier) is
  `__main__`, so templates stored in a variable and later formatted with
  `str.format`, `format_map`, `%`, `string.Template` or logging fail closed.
  An f-string or t-string counts when `__main__` occurs anywhere in its
  source text after escape decoding (literal parts, format specs,
  expressions, debug text and comments alike), so no difference in how
  tree-sitter and CPython split such a string can hide one; a part that is
  not UTF-8 fails closed (treesitter-chunker#698). `imports` mode uses the same rule
  for its run-wide `__main__` cause, so such a string in any run file shuts
  off Tier 2 as a plain `'__main__'` does. Escapes in string literals are
  decoded without `ast.literal_eval`, so call resolution facts no longer
  depend on the process warning filters (for example
  `-W error::SyntaxWarning`).
- Python call resolution no longer trusts a patcher alias (`p = mock.patch`)
  or a pytest-mock `mocker` parameter local to a function whose locals can be
  read as a dict: `locals()` or a no-argument `vars()` in the function
  (comprehensions and nested functions included), `locals`/`vars` as a
  value, an attribute, an imported name or in any constant string anywhere
  in the file (`attrgetter('__self__.locals')`, `N = 'locals'`), or a frame's
  `f_locals`. Such a patcher can be handed out and patch a module from
  another file, so the run's Tier 2 proofs fail closed
  (treesitter-chunker#707).
- Python call resolution now fails closed on four more routes that can make
  a proven call run other code (treesitter-chunker#699):
  - `gc` used other than through its collector controls and counters
    (`collect`, `disable`, `get_count`, `set_debug`, `is_tracked`, ...),
    or `get_referents`, `get_referrers` or `get_objects` spelled anywhere,
    resolves no call in that file, function-local ones included, and is a
    run-wide `module-object` cause in `imports` mode;
  - `.patch` is a patcher on any receiver: `X.patch(...)` with a target that
    is not a constant string, `X.patch` handed on, and a constant `"patch"`
    naming a member by string (`getattr(X, "patch")`) fail closed, and in
    `imports` mode are an `unresolvable-writer` cause. So are:
    - a constant string exactly `"patch"` in any position: an argument, a
      list or tuple element, `__match_args__`, a mapping-pattern key, a
      comparison;
    - `unittest.mock`'s private patchers `_patch`, `_patch_multiple`,
      `_patch_object`, `_patch_dict` and their target resolver
      `_get_target`, spelled anywhere: a name, an attribute on any
      receiver (read or written), an import or alias name, a keyword, a
      class-pattern keyword, or a word of any constant string;
    - a name imported as `patch` from any module under any alias;
    - a re-export of `patch` under another name, followed through
      from-imports at any scope (module, function, class body, relative)
      and star imports only. A re-export read as a module attribute
      (`import compat; compat.pp(...)`) is not followed;
    - a match-statement class pattern that reads `patch` or a `MonkeyPatch`
      method (`case object(patch=p)`).

    `@router.patch("/items")` with a constant route is unaffected;
  - **cost in production code:** in a production file, any of these turns
    Python Tier 2 off for the whole run, not only for that file:
    - a `"patch"` string in any position;
    - a `.patch` call whose first argument is not a constant string;
    - a read or write of an attribute named like a private patcher, such
      as `self._patch.start()` or `self._patch = ...`.

    Examples are an argparse subcommand `sub.add_parser("patch")`, a semver
    field list `["major", "minor", "patch"]`, an HTTP method list
    `["get", "patch"]`, an HTTP call `requests.patch(f"…/{i}")` or
    `session.request(method="patch", url=u)`. In a test file the same
    spelling costs only the proofs of test callers. In `structural` mode a
    `"patch"` string or a private patcher name makes every lookup in that
    file prove nothing. On the four trees measured for this change the
    production cost is 0 resolved edges and the test cost is 26 edges (one
    pmcp test file holds `"FROM_PATCH": "patch"`);
  - in `imports` mode, any spelling of a frame's `f_locals` (reads
    included) or of the frame-locals proxies `getargvalues`,
    `getgeneratorlocals`, `getcoroutinelocals`, `getasyncgenlocals` and
    `curframe_locals`, `inspect.getclosurevars`, `locals` or `vars` used
    as a value, an attribute name, an imported name or a constant string,
    and a closure cell's `cell_contents` other than a plain read are
    run-wide `module-object` causes, so a file that
    reads another file's frame (`gi_frame`, `cr_frame`, `tb_frame`,
    `inspect.trace()`) and applies a patcher found there shuts off Tier 2.
- Symbol graph extraction orders source files by case-sensitive path components
  on every platform (treesitter-chunker#687).
- Automatic detection uses the language pack's `rst` and `asm` grammar
  names for `.rst`, `.asm`, and `.s` files (treesitter-chunker#692). These
  files now parse with their grammars instead of failing to load. Like
  Markdown, these grammars have no chunk rules: `chunk_file` returns no chunks,
  and `auto_chunk_file` returns the text with
  `fallback_reason="no_chunk_rules"`. `list_supported_extensions()`
  reports `rst` and `asm` instead of `restructuredtext` and `assembly`.
- `.raku` is no longer detected, because the pack has no Raku grammar:
  `list_supported_extensions()` drops `raku`, symbol graph directory scans
  skip `.raku` files, and `auto_chunk_file` treats them as unknown and uses
  the line-based fallback.

## [7.0.0] - 2026-11-19

This major release requires Python 3.14 (treesitter-chunker#599) and includes
the accumulated changes below. Published 6.0.0 keeps its original `>=3.11`
metadata, so environments on Python 3.12 or 3.13 stay on 6.x.

Before upgrading, read **Breaking**: grammar pins computed from earlier
controlled or installer builds can stop matching and fail closed with
`integrity_mismatch`; `grammar build` rejects C++ scanners and extra `.c`
files; `SmartSelector.select_multiple_grammars` rejects a nonempty
`global_constraints`; and GraphML readers that map by `attr.name` should read
caller `label` metadata as `caller_label`. Controlled C builds link with
`-z defs` on Linux, and `grammar build` no longer adds an implicit `-DNDEBUG`,
so grammar assertions are active.

### Breaking

- Python 3.14 is now required (`requires-python = ">=3.14"`); Python 3.12 and
  3.13 are no longer supported (treesitter-chunker#599). Published 6.0.0 keeps
  its original `>=3.11` metadata. The classifiers, `.python-version`, the wheel
  builder's `Requires-Python`, the conda recipe, the Homebrew formulas, the
  Dockerfiles and the macOS build script move to 3.14. The Linux platform-core
  CI entry moves from 3.12 to 3.14, and the 3.12 installed-wheel release check
  is removed; no jobs are added. `unicodedata2==16.0.0`
  stays a dependency for interpreters other than CPython 3.14, such as PyPy.
  The separate BAML companion keeps its own 3.12 minimum. This supersedes the
  interim 3.12-floor entries below (treesitter-chunker#493,
  treesitter-chunker#502): 7.0.0 requires 3.14, not 3.12.

- Controlled C grammar builds now use reproducible recipes
  (Consiliency/treesitter-chunker#630). Canonical C routes preserve public filenames but can change bytes and
  invalidate old pins. Combined builds omit unbuildable members and report those
  omissions; inspect errors even when the remaining library builds successfully. MSVC
  combined builds, C++/noncanonical compatibility routes, and whole-wheel archives are
  excluded from this guarantee.

- `grammar build` now rejects `scanner.cc` and `scanner.cpp` before any compiler
  process, with an actionable error; it previously could report success on a parser-only
  library. It also rejects grammars with extra `.c` files. It no longer regenerates an
  existing `src/parser.c`. When generation is necessary, it uses parent-resolved
  `tree-sitter` from PATH, not `npx tree-sitter`.

- Every new controlled C route uses Linux `-Wl,-z,defs`. Undefined symbols, including
  libm functions when `-lm` is not linked, now cause failure; no `-lm` is added. In a
  combined build an accepted member's undefined symbol fails the complete link and every
  requested member is reported failed. macOS controlled combined builds no longer use
  `-undefined dynamic_lookup`.

- `grammar build` now compiles directly rather than through distutils/sysconfig: their
  implicit `-DNDEBUG` is not retained, so assertions become active. The CLI keeps
  explicit `-std=c99`; individual TreeSitterGrammarBuilder keeps `-std=c11`. Installer,
  downloader, GrammarManager, combined TreeSitterGrammarBuilder and PlatformBuilder add
  no `-std`. Legacy individual C++ still uses its existing `-std=c++17`; downloader's
  legacy C++ command is unchanged and uncontrolled. Compiler selection follows the
  documented per-builder table, which can change output bytes.

- Combined C++-scanner members are now left out before compilation and reported failed,
  while valid C peers are still built. Tree-sitter 0.26.0 has no
  `Language.build_library`; the formerly uncaught AttributeError in
  TreeSitterGrammarBuilder's combined route is replaced by supported C compilation and
  explicit failed-member reporting.

- Symlinked sources within the inclusive clone-to-build span fail closed for each
  grammar/member on the new controlled routes, with no legacy retry. Directories above
  the clone root, including the shared grammars directory itself, are not inspected.
  Installer behavior remains as in treesitter-chunker#636: its controlled decline can
  still reach make and tree-sitter fallbacks. PlatformBuilder declines unknown labels
  and label/host-family mismatches before any process. Labels choose artifact names,
  while link flags use the host platform.

- The CLI no longer requires Node independently or installs npm packages globally.
  Pre-generated parsers build without a Node or generator probe; generation when needed uses
  a parent-resolved tree-sitter executable, which may itself need a runtime. Internal
  UserGrammarTools npm install behavior is unchanged and can execute lifecycle scripts
  (Consiliency/treesitter-chunker#641); publishing a found shared library is tracked
  separately (Consiliency/treesitter-chunker#642).

- Installer controlled gcc/cc recipe bytes are unchanged. Existing pins for other
  changed builders can stop matching and fail closed; no digest normalization, automatic
  repinning, native_probe.v1 change, or parser-pin adjustment is introduced. Make can
  select a committed binary, and neither make nor tree-sitter fallback output carries a
  reproducibility guarantee.

- `GrammarInstaller` builds a grammar to the same bytes wherever the source is
  cloned or built (treesitter-chunker#621, treesitter-chunker#607). It runs the
  `gcc` found on `PATH` from the grammar's source root with relative `src/…`
  paths. On macOS it sets the install name to `@rpath/lib<language>.so`. On
  Windows (MinGW) it links with `--no-insert-timestamp` and
  `--disable-auto-image-base`. On Linux it links with `-z defs`. `gcc` now
  runs first, then `make`; the `tree-sitter build` CLI is the last fallback.

  Pins computed from earlier installer builds stop matching and fail closed
  with `integrity_mismatch`:
  - **macOS:** every grammar. The install name recorded the random staging
    path. The `assert` macro there records only the file name.
  - **Windows:** every grammar (link timestamp and image base). This includes
    grammars whose C sources keep their source path through a reachable
    `assert` or a direct `__FILE__`.
  - **Linux:** grammars whose C sources keep their source path the same way
    (such as bash, cpp, c-sharp and ruby), and grammars the `tree-sitter` CLI
    built on a host that also has `gcc`.

  Reproduce such a pin with the documented recipe ("Producing a pin for
  `GrammarInstaller`" in `docs/grammar_management.md`). Linux pins for other
  gcc-built grammars are unchanged.

  The `gcc` route no longer reports success for a grammar it cannot build
  completely. Grammars with a C++ scanner (`scanner.cc` or `.cpp`), and on
  Linux grammars that need an unlinked library such as `libm`, build only
  through `make` or the CLI, whose bytes are host-specific. Each
  installation's metadata records the build method and compiler
  (`metadata.build`).

- `SmartSelector.select_multiple_grammars` no longer accepts
  `global_constraints` and silently ignores them (treesitter-chunker#344). No
  cross-language constraint is supported, so a nonempty mapping now raises
  `ValueError`, naming its keys, before any selection runs. `None` and `{}` behave as
  before. Use `select_best_grammar(language, constraints=...)` for
  per-language constraints.
- The direct `chunker.export.graphml_exporter` and `graphml_yed_exporter`
  modules declare caller metadata named `label` with
  `attr.name="caller_label"`, so readers that map GraphML data by `attr.name`,
  such as NetworkX, see both labels (treesitter-chunker#453). `label` now holds
  only the structural label; before, a NetworkX import replaced the structural
  label with the caller value. To keep declared names distinct, a caller name
  such as `caller_label` is declared as `caller_caller_label`. Key IDs and
  values are unchanged, so consumers that select by key ID are unaffected.
  In a yEd import NetworkX still replaces `label` with the yEd graphics text,
  and `caller_label` is kept beside it. Name-keyed consumers should read
  caller `label` metadata as `caller_label` and regenerate GraphML output. See
  [caller label names](docs/graphml_export.md#caller-label-names-for-name-keyed-readers).
- *(Interim; superseded by treesitter-chunker#599.)* Require Python 3.12 or newer for the next main and BAML companion releases
  (treesitter-chunker#493). Published 6.0.0 and companion 0.1.0 keep their original
  metadata. CI uses Python 3.12 with installed-wheel checks on 3.12 and 3.14,
  retaining the existing platform coverage. Remove duplicate
  lint/type work, obsolete 3.11/3.13 jobs and duplicate main tag artifact builds.
  The companion source moves to `cp312-abi3`; its new release remains separate.

### Changed

- Route lightweight prose PRs through the policy and docs lanes as needed,
  retaining the required gate, nightly full validation and main docs publication;
  remove duplicate main-push validation (Consiliency/treesitter-chunker#647).

### Fixed

- Preserve interrupted output-reader ownership during staged subprocess
  cleanup. Uncertain readers retain staging without blocking on pipe closure;
  fully stopped readers allow confirmed cleanup while preserving the original
  interruption (Consiliency/treesitter-chunker#577).

- Preserve Dockerfile CRLF continuation chunks and physical byte spans, collect
  fallback process metrics on Windows, and repair full-suite platform fixtures
  and Graphviz provisioning (Consiliency/treesitter-chunker#647). CRLF
  Dockerfile chunks now match their LF chunks apart from the CR bytes. Without
  psutil, macOS `process_memory_peak` is now reported in bytes (it was 1024
  times too large), and the POSIX CPU fallback reads `os.times()`.

- Consolidate PR validation under a fail-closed `CI gate`, preserve legacy
  checks during migration, bound smoke workers, and add three-OS full nightly
  routing and cache warming (Consiliency/treesitter-chunker#647). Main docs
  publication still builds the artifact required for deployment.

- Saving installation metadata refuses a linked or non-regular library, or a
  linked parent, without hashing their targets or publishing metadata
  (treesitter-chunker#628).
- Restore gives recovery steps for a linked `grammars/` root and links found
  after artifact publication, without claiming nothing changed or suggesting
  an unhelpful install re-run (treesitter-chunker#627).
- Restore recovery errors link to a commit-pinned copy of the operator
  procedure, available to wheel-only users (treesitter-chunker#626).
- Decline the controlled installer route before starting any process when
  `src` or its inputs are symlinks, including linked headers and dangling
  links. Make and CLI fallbacks remain available, with pin admission unchanged
  (treesitter-chunker#632).
- The controlled installer build tries `cc` when `gcc` is missing, using the
  same recipe and recording the compiler's banner identity. GCC still wins
  when both are installed (treesitter-chunker#631).
- On Linux with the forkserver start method, multiprocessing creates its socket
  below TMPDIR. CPython's fallback to `/tmp` under-counts the socket
  name by 4 bytes in verified releases 3.13.15 and 3.14.5, so a TMPDIR of
  76–79 bytes fails with `AF_UNIX path too long`. Newer patch releases fix
  the miscount (verified 3.14.10). Runtimes without the
  fallback (3.12) fail at every TMPDIR of 76 bytes or more. Parallel chunking
  now uses a pool-local spawn context only when the forkserver socket would not
  fit (treesitter-chunker#624).
- `GrammarInstaller._save_installation_info` now hashes the grammar library in
  the same locked section that writes its metadata, so the recorded
  `artifact_sha256` always describes the library on disk when the metadata is
  published (treesitter-chunker#618).
- A rollback capture that fails part-way, for example on an I/O error while
  copying the previous library, now removes its incomplete
  `.txn/rollback/<operation-id>/` folder. Only a crash, or a cleanup failure
  (logged as a warning), leaves it behind (treesitter-chunker#619).
- When a grammar's library or metadata path is a link or other non-regular
  file, rollback recovery still refuses to follow or replace it, but the error
  now names the path to delete, the retained `rollback.json` to finish from,
  and, from `install_grammar`, the call to re-run (treesitter-chunker#620).
- Keep grammar subcommand help available with defective or missing pin files,
  while validating pins before command work (treesitter-chunker#562).
- Discard the affected native admission verdict and private copy when registry
  Language construction fails, so subsequent resolution probes again
  (treesitter-chunker#558).
- Reject explicit native-grammar pin files in tool-written directories, and
  keep matched wheel RECORD entries closed to user-pin admission when their
  contents cannot be verified (treesitter-chunker#556).

### Added

- Grammar commands accept approved native-grammar pins (treesitter-chunker#362).
  The argparse `grammar` group takes `--trusted-artifacts PATH` before the
  subcommand, and otherwise reads the user-config pin file
  `treesitter-chunker/trusted-artifacts.json` under `%APPDATA%`,
  `~/Library/Application Support` or `$XDG_CONFIG_HOME` (`~/.config`). Both use
  the strict `chunker.trusted_artifacts.v1` format and are never merged. With
  a pin, `grammar info`/`diagnose` report a real compiled grammar `healthy`
  and exit 0 again. Add `chunker.exceptions.TrustedArtifactsError` and the
  shared reader `chunker._internal.trusted_artifacts`.
- Add a trusted-controller reference producer of `scope_root_metadata.v2`
  (`tools/governed_scope_commitment.py`, treesitter-chunker#512) that reads only an
  independently identified bare Git store, never a working tree, with bounded Git I/O.
- Add an opt-in `governed_scope.v2` committed-boundary policy to the private governed
  scope driver (treesitter-chunker#512): boundary classification binds to trusted
  commit/tree/gitlink metadata, and uncommitted `.git` markers refuse unless a
  declaration transition ratifies them. File content is not committed-bound.
  `governed_scope.v1` behavior is unchanged.
- Add a private, input-only governed GROUP adapter over the existing clustering
  engine, with pinned profiles, canonical proposal identities and complete native
  fact accounting. Groups remain proposals and grant no architectural authority.
- Add an experimental stdlib snapshot selector for opt-in governed extraction. Excluded repositories, dependencies and symlinks remain opaque. Published parser APIs and Boundary IR bytes are unchanged.
- Keep unexpected selector failures on setup exit 2; test actual canonical bytes and receipt digests for Unicode and escaped paths.

### Fixed

- Python call extraction now records the outer call of a callable-return
  expression, such as `getattr(obj, 'audit')()`, `f()()` or `(f())()`, as its
  own call site (treesitter-chunker#516). Before, only the inner call
  (`getattr`) was observed. The outer site's raw callee is the inner call's
  exact source text, parentheses included (`getattr(obj, 'audit')`, `(f())`),
  with its byte span, the enclosing owner and a distinct `call_site_id`; the
  inner site and its ID are unchanged. Such complex callees stay unresolved
  and never bind a local definition by an incidental name. Chunk
  `calls`/`call_spans` metadata, symbol-graph `calls` relationships and
  `call_facts`, and Boundary IR `calls` edges gain one entry per outer site,
  so recapture graph/IR outputs and their derived counts and digests. The
  Python Boundary IR fixture now includes such a call, and its golden is
  regenerated. Other complex callees, such as subscripts (`h['a']()`) and
  parenthesized names, are unchanged, as is JavaScript
  (treesitter-chunker#602). See
  [the Boundary IR specification](docs/interface-boundary-spec.md).
- Go build-constraint version hints now interpret `&&`, `||`, `!` and
  parentheses in `//go:build` lines, and whitespace OR, comma AND and `!` in
  legacy `// +build` lines (treesitter-chunker#438). The hint is the lowest Go
  release at which the expression can hold. Non-release tags (GOOS, GOARCH,
  `cgo`, custom tags) are treated as independent. It is a necessary minimum,
  not a build evaluation. `//go:build go1.18 && !go1.21` and
  `//go:build go1.18 || go1.21` now report `1.18` instead of `1.21`.
  `// +build !go1.21` and `go1.18 || linux` imply no minimum.
  `GoVersionDetector.detect_version` adds `build_constraints_status`, one of
  `minimum`, `unconstrained`, `unknown` or `absent`. As in `go/build`, only
  the file header is read: blank lines and comments before the first other
  text, skipping `/* */` comments, with legacy lines counted only up to the
  header's last blank line. So a `//go:build` line in a string or function
  body no longer counts. More than one `//go:build` line, a bare
  `//go:build`, and a direct `!!` are rejected by Go and are `unknown` here.
  A release number longer than 9 digits is `unknown` rather than an error, and
  a leading UTF-8 byte-order mark is skipped, as `go/build` does.
  Malformed, unsatisfiable or oversized expressions are `unknown` and never
  become a version, so
  `go.mod` and feature-based hints keep their precedence. The new
  `GoVersionDetector.analyze_build_constraints` also returns the reason.
- CR-only Python source now parses and reports correct lines through
  `chunk_file`, `chunk_text`, `chunk_file_streaming` and VFS streaming
  (`VFSChunker.chunk_file(..., streaming=True)` and files over 10 MiB)
  (treesitter-chunker#471). Before, the pinned grammar reported a parse error
  for a file whose lines end in a lone CR, and every chunk reported line 1.
  Python containing a lone CR is now parsed from a copy in which each lone CR
  is replaced with LF. The replacement keeps every byte offset, so byte spans,
  chunk content and content-based IDs still refer to the physical bytes,
  including the CRs. Call-site lines in symbol-graph `calls` relationships,
  `call_facts` and Boundary IR call edges now count lone CR line endings too,
  so LF, CRLF and CR-only Python report the same lines. LF and CRLF files are
  parsed unchanged. Other languages are unchanged and still count only LF
  (treesitter-chunker#601), as do complexity line metrics
  (treesitter-chunker#597). See
  [raw file newlines](docs/chunk-identity.md#raw-file-newlines-and-the-600-migration).
- Go build-constraint version hints no longer drop earlier release tags from
  a legacy comma conjunction (treesitter-chunker#437). `// +build go1.10,go1.9`
  now reports `1.10` in either order, as `go1.10,go1.9,linux` and
  `go1.10,café,go1.9` do (tags follow Go's Unicode tag rule); before, only
  the last `goX.Y` tag on the line counted. OR (whitespace) and negated legacy
  terms are unchanged, and `//go:build` and `go.mod` precedence are unchanged.
- `SmartSelector` no longer gives every local artifact of a language the
  version and metadata of that language's single install record
  (treesitter-chunker#134). The record now describes only the artifact at its
  `install_path`, matched by file identity: the same file, or the same resolved
  location when the recorded path is missing. A corrupt recorded path matches
  nothing. Other USER or PACKAGE artifacts report version `unknown`
  with no metadata, so their performance, reliability and feature scores
  reflect what is known about them. Conflict resolution now groups candidates
  only when they share a known version, and `unknown` artifacts are no longer
  collapsed into one candidate.
- Local-candidate checks, `CompatibilityChecker.check_compatibility(...,
  grammar_path=...)` as `SmartSelector` uses them, no longer report a grammar as
  `DEGRADED` (score 0.7) only because the validator has no built-in samples for
  its language (treesitter-chunker#133). That warning is still reported, but it
  is now an evidence gap, not a performance finding. Caller-supplied
  `code_samples` parsed with the candidate decide the level, so a fully
  successful sample set gives `COMPATIBLE`. With the gap and no caller samples,
  nothing was parsed, so the level is `UNKNOWN` (score 0.3) whatever other
  warnings exist, and all warnings are kept. A warned artifact therefore no
  longer outranks a clean one in selection. Other validation warnings still give
  `DEGRADED` when there is parse evidence. The canonical check without
  `grammar_path=` is unchanged (treesitter-chunker#588).
- Language-version bounds on a compatibility `GrammarVersion` no longer let
  ES-style JavaScript versions through silently (treesitter-chunker#170).
  `ES3`, `ES5` and the year editions `ES2015` and later now compare in release
  order, so a grammar bounded `ES2020`–`ES2023` rejects `ES2015` and `ES2030`
  in `supports_language_version`, `get_compatibility_level` and
  `CompatibilitySchema.find_compatible_grammar`. A version that cannot be
  compared fails closed instead of comparing as equal: another ES-shaped value
  (`ES6`, `ESNext`), an ES edition against a dotted number, or any other
  unparseable text. Dotted numeric versions compare as before.
  `CompatibilityRule` version constraints use the same ordering, so an ES rule
  such as `ES2015-ES2019` or `>=ES2020` now applies to the editions it names.
  Before, a restrictive `INCOMPATIBLE` rule for those editions never matched.
- Compact files from the direct `chunker.export.graphml_exporter` and
  `graphml_yed_exporter` modules no longer double CRLF caller text leaves on
  Windows (treesitter-chunker#488). `export(path, pretty_print=False)` now
  writes exactly the UTF-8 bytes of `export_string(pretty_print=False)`
  without newline translation, so file and string output parse to the same
  XML text values on every platform, including the `use_yed=False` route. On Windows,
  compact files whose caller text contains LF now hold LF instead of CRLF.
  Pretty files are unchanged. See
  [the newline policy](docs/graphml_export.md#special-character-handling).
- The package-level `chunker.export.GraphMLExporter` no longer turns TAB, LF
  or CR in caller chunk IDs and relationship endpoints into spaces on Python
  3.12, which could merge distinct nodes and their edges
  (treesitter-chunker#489). It now serializes with ElementTree instead of
  reparsing through `xml.dom.minidom`. The declaration, metadata comment, keys,
  data values and text-leaf newline normalization (CRLF and lone CR become LF)
  are unchanged, and malformed caller values still raise before anything is
  written. Indentation is unchanged; empty-element layout (` />`) and text
  escaping (`"` instead of `&quot;`) may differ. Regenerate affected GraphML
  files. See
  [the package exporter notes](docs/graphml_export.md#package-level-structured-exporter).
- `GrammarAnalyzer.analyze_grammar_symbols` now reports why its symbol lists
  may be empty. The result has an `analysis` entry whose `status` is
  `complete`, `deadline_expired`, `unavailable` or `failed`, with
  `deadline_seconds` and a `detail` message. Before, an `nm` run killed at its
  five-second deadline under host load returned the same empty lists as a
  grammar with no symbols (treesitter-chunker#207). The deadline is unchanged,
  and the new keyword-only `timeout` defaults to it. Code that iterates every
  value of the result should skip the non-list `analysis` entry, as the
  analyzer's own symbol counting and feature detection already do.
- Python context lookup is truthful against the shared real-parser reference
  fixtures (`tests/fixtures/references/python/`). `find_symbol_definition` now
  finds module and nested functions, classes, assignments and parameters
  (including lambda parameters and lambda `*`/`**` splats), lets parameters
  and locals shadow outer names, and no longer matches class-body names, or a
  method's or class's own name, from inside it (treesitter-chunker#274).
  Reference lookup treats loop, `with`, `except` and lambda targets, including
  starred targets and lambda splat parameters, as bindings and
  default-parameter values as uses (treesitter-chunker#294). Assignment
  expressions bind in the nearest enclosing non-comprehension scope, and
  parameter defaults are evaluated in the scope that contains the function
  (treesitter-chunker#278).

- A failed grammar update now restores the previous installation instead of
  deleting its metadata while logging that it rolled back
  (treesitter-chunker#363). `GrammarInstaller.install_grammar` commits in one
  locked section: it captures a rollback point holding copies of the current
  library and metadata, publishes the new metadata, then publishes the staged
  library through the admitted, same-directory `publish_native_grammar`
  (treesitter-chunker#162) with the language's approved pin. If that fails, or
  the published metadata digest is not the intended one, the artifact and
  metadata are restored as a pair. A language without an approved pin is now
  refused before anything is cloned, built or validated; unsafe sources and
  versions keep their own messages. With only the new revision pinned, a
  restored previous revision is reported `incompatible` until its pin is
  returned. Metadata gains `artifact_sha256` (lower case) and is written
  canonically. `GrammarInstaller.remove_grammar` and
  `GrammarManager.remove_grammar` read and remove the artifact and metadata in
  one locked section, so a removal waits for an install still committing and
  removes metadata whose library is missing; removal refuses recorded paths
  outside `<cache_dir>/grammars`, and a non-regular file at the library path.
  For a language with no installation, `GrammarManager.remove_grammar` now
  returns the installer's "Grammar <language> is not installed" instead of
  "Grammar for <language> not found". Unreadable installation metadata no longer
  blocks a reinstall, which replaces it (removal still reports it as not
  installed). Removed and restored files are retired into
  a hidden `.txn-retired/` folder beside them before deletion, so a separately
  mounted `grammars/` keeps working. `GrammarDownloadManager.clean_cache`,
  whose default folder is that same `grammars/`, skips the hidden `.txn*`
  folders.

- `GrammarManager.cleanup_cache` can no longer delete a cache entry that an
  installer publishes while cleanup runs, and `bytes_freed` now counts only
  bytes actually deleted (treesitter-chunker#323). Installers clone and build
  in private staging inside each namespace (`downloads/.txn-staging/<id>/`,
  `builds/.txn-staging/<id>/`), kill and confirm the whole process group
  (POSIX) or job (Windows) of every `git`/build subprocess, also when
  interrupted, and publish `downloads/` and `builds/` entries only after the
  installation, by rename under the cache root lock. Cleanup re-checks each
  candidate under the lock, retires it into the namespace's `.txn-retired/`
  and deletes it from there; one unreadable entry is reported without
  stopping the rest. Because every rename stays inside its namespace, a
  separately mounted `downloads/` or `builds/` keeps working. Links and Windows
  junctions inside entries are removed as leaves and never followed. A build
  or `git rev-parse` that times out, or leaves processes behind, fails the
  install without falling back to another build method. Failure to publish a
  cache entry after a successful installation is a warning. A failed install
  no longer removes other installs' published cache entries.
  `GrammarInstaller.remove_grammar` removes cache entries the same way. The
  hidden `.txn-*` folders are skipped by grammar listing and the fallback
  cleanup.

- `GrammarValidator` no longer loses validation records written by another
  validator or process on the same cache root, and no longer follows a link at
  `validation_cache.json` (treesitter-chunker#370). Records are merged into a
  fresh read under the cache root lock (`<cache_dir>/.txn.lock`) and published
  with an atomic same-directory replace. `GrammarManager.cleanup_cache` prunes
  the file the same way, with the same expiration rule. A symlink, junction or
  other non-regular file at that name is now reported (a warning for the
  validator, an `errors` entry for cleanup) and its target is never read or
  written. The cache root gains `.txn.lock` and a `.txn/` control directory,
  which are safe to leave in place. The cache root must be writable: on a
  read-only root, records are not loaded or persisted (the validator keeps
  working with an in-memory cache). Nested cache roots are refused (see the
  cache transaction contract).

- The SQLite chunk cache (`ASTCache`, used by default by `ParallelChunker`,
  `chunk_files_parallel` and `chunk_directory_parallel`) no longer returns core
  chunks for a streaming request or the reverse, and no longer reuses entries
  across runtime/grammar upgrades (treesitter-chunker#358). Entries are keyed
  by an extraction identity: the mode (`extraction="core"` or `"streaming"` on
  `get_cached_chunks`/`cache_chunks`), the chunker, Tree-sitter and
  language-pack versions, the grammar's ABI, node-kind count, symbol and
  provenance, and the effective language configuration. Languages without a
  reliable identity (today, all except Python and JavaScript; see
  treesitter-chunker#543) bypass the cache, which previously could serve them
  stale chunks. `cache_chunks` now returns whether it stored the entry. The
  parallel helpers accept `cache_dir=` to keep the cache in a private
  directory. `CACHE_VERSION` is now `3.0`, and entries move to a new
  `chunk_cache_v3` table: entries from earlier releases are ignored, so each file
  is re-extracted once after upgrading. Delete `ast_cache.db` to reclaim their
  space once no older release shares it.

- `UserGrammarTools.install_grammar` and `update_grammar` no longer overwrite
  the installed grammar library in place, which could crash a process that had
  it loaded (treesitter-chunker#162). A new `publish_native_grammar` copies the
  library into a temporary file in the same directory, admits it with the
  caller's pin and moves it into place with `os.replace`; the old file is never
  truncated. The temporary `.<language>.so-<random>.staged` name is never
  listed or loaded; a crash leftover is safe to delete.
  - A library that fails admission, including one without a pin, is no longer
    copied. Install/update return `error` instead of `warning`, and the message
    names the reason. Pins come from the pin file added in
    treesitter-chunker#362.
  - The legacy `grammar install` and `grammar update` commands therefore exit 1
    for a new or changed library that is not admitted.
  - On Linux, an unpinned install no longer makes the grammar discoverable for
    chunking.

  Embedding callers can pass `trusted_artifacts`. Official and package-supplied
  grammars (the official Python/JavaScript wheels, language-pack grammars and
  the BAML companion) are unaffected. On Windows, updating a library that a
  running process has loaded returns `error` and leaves the file unchanged; run
  `install_grammar` again after closing those processes.
- `chunk`, `batch`, `boundary`, the `debug` commands, `chunk_file` and
  `ZeroConfigAPI.auto_chunk_file` now reject FIFOs, character and block devices,
  sockets and (for single-file inputs) directories with an `os.stat` check before
  opening the path (treesitter-chunker#435). The CLI prints
  `<path> is not a regular file (...)` and exits 1; `chunk_file` raises
  `NonRegularFileError`, which pickles, so `chunk_files_parallel` reports it per
  file. Opening a FIFO used to block, sometimes past SIGINT. Directory walks,
  including the repository processor's depth-first walk, watch deltas and
  ignore files, skip non-regular entries. `batch` applies `--include`/`--exclude`
  before reporting a rejected path. Symlinks to regular files and `chunk --stdin`
  are unchanged.
- The private governed GROUP adapter no longer prints a traceback or exits 1 or 120
  when stdout or stderr fails (treesitter-chunker#522). After `proposal.json` is
  published, a receipt that cannot be written now exits 3 (`group_report`, best
  effort on stderr). The proposal stays published and nothing is rolled back.
  A refusal or setup diagnostic that cannot be written keeps exit 1 or 2. The docs
  now say diagnostics are reason-only, with no offending IDs or paths, and list the
  output-location `group_schema` check first in the refusal order
  (treesitter-chunker#514 N5). A receipt counts as delivered only when every byte
  reaches stdout, so a full non-blocking pipe also exits 3.
- The private governed GROUP adapter now gives its worker the time left on the
  existing 120-second deadline to exit after sending its receipt, instead of a fixed
  1 second that produced false `group_compute` refusals under CPU load
  (treesitter-chunker#514 N2). There are no retries and the deadline is not extended.
- GROUP adapter identity after treesitter-chunker#530 and treesitter-chunker#531 is
  `tools/governed_group.py` SHA-256
  `a44f1d2cd98fa235e176460c3851f56997b71d619ba20ce01796921695110eeb`. Request,
  profile and proposal identities computed from the adapter change with it, and
  requests pinned to an earlier adapter refuse with `group_identity`; consumer
  owners requalify and repin.
- GROUP tests bound the wait for their shared serialization lock separately from
  the per-test computation timeout, and fail the remaining GROUP tests immediately
  after one lock-wait timeout (treesitter-chunker#514 N3). `filelock` is now a
  declared `dev` dependency, and the docs record the scope depth bounds and the
  empty-boundary and neutral-bucket behavior (treesitter-chunker#514 N8).
- Legacy grammar tools (`SmartGrammarManager`, `UserGrammarTools` and the
  `grammar` CLI) now diagnose, list, validate and remove `.dylib`/`.dll`
  libraries, preferring `<language><native>` whenever that entry exists and
  falling back to `<language>.so` only when it is absent; a failing native
  library is never rescued by the legacy file (treesitter-chunker#160).
  Selection grants no trust: pins are still required. Consumer notes: list
  totals count languages rather than files; previously omitted native files
  now appear and, without pins, are nonhealthy, so `grammar validate` can change
  from exit 0 to exit 1; language names must be one portable filename component;
  removal reports partial progress without rollback; and install/changed update
  refuse before copying a `.so` that an existing native library would shadow.
  Native-suffix installation remains open.

- Document that the private GROUP adapter's 16 MiB output budget is aggregate, not
  per file, with two separate limits: the encoded worker result is at most 16 MiB,
  and the byte sum of the five published files is at most 16 MiB. Exceeding either
  refuses `group_compute` without a proposal. `request.json` counts in that sum, so
  the separate 16 MiB request transport cap is not usable request capacity. Limits
  and adapter bytes are unchanged (treesitter-chunker#514).

- Keep unexpected private GROUP parent failures, such as malformed installed
  distribution metadata or denied child-memory sampling, on setup exit 2 instead of
  a traceback with exit 1 (treesitter-chunker#514).

- `python -m chunker.cli grammar info` and `grammar diagnose` now exit 1 when the
  requested grammar is missing, corrupted or incompatible, keeping the printed
  diagnosis (treesitter-chunker#156). A local grammar without an approved pin
  also exits 1 (treesitter-chunker#362); callers using these commands as success
  probes must handle a nonzero status.

- Keep complex raw callees unresolved instead of binding incidental identifiers
  from comments, computed members or expressions to local definitions. Preserve
  call-site tokens, UTF-8 spans, owners and repeated/self calls, along with the
  existing import/dependency resolver and bounded simple-qualified heuristic
  (including C/C++ `->`). Names outside the letter/underscore identifier subset,
  such as JavaScript `$`/Unicode names and parenthesized callees, remain unresolved
  (producer repair for Consiliency/jev-assembler#45). Affected graph/IR annotations
  and digests need source-matched consumer recapture; no release or adoption is implied.

- Repair public wheel structural verification with an independent source-profile
  payload inventory, unique installation destinations, exact console commands,
  parser metadata validation and universal native-filename rejection
  (treesitter-chunker#155, treesitter-chunker#174, treesitter-chunker#175,
  treesitter-chunker#176, treesitter-chunker#182, treesitter-chunker#183,
  treesitter-chunker#184, treesitter-chunker#185). Structural validity does not
  establish native safety or provenance; see the packaging guide for profile limits.
- Native grammar probes now distinguish explicit Windows application-control
  denials as `policy_blocked`, with guidance for signed or organization-approved
  builds. Blocked libraries remain unsupported and publish no admitted digest.
  Manager/analyzer diagnostics retain this guidance (treesitter-chunker#547).

- JavaScript context lookup is truthful against the shared real-parser
  reference fixtures (`tests/fixtures/references/javascript/`). A generator
  declaration, also when exported, now yields the same signature-only
  dependency context as an ordinary function instead of its whole body
  (treesitter-chunker#289). Reference lookup treats default-import,
  named function-expression, bare arrow-parameter, default-parameter and
  array-pattern identifiers as bindings, and finds the reference in a
  shorthand object property such as `{ value }` (treesitter-chunker#293).

### Changed

- **Retired (treesitter-chunker#362):**
  `GrammarMetadataExtractor.extract_from_dependencies` no longer runs `ldd` on a
  caller-supplied library; it returns `{"dependencies": [],
  "dependencies_status": "retired"}`. `GrammarAnalyzer` passes only the one-field
  `{"sha256": ...}` pin record to the probe, never probes a language without a
  `str` pin, and reuses its analysis only under its own inspector key within the
  process. An analysis whose `nm` run hit its deadline or failed is not reused;
  the next call re-inspects. RECORD-verified grammars of our own wheel need no
  pin, and one that differs from RECORD is `integrity_mismatch` even with a pin.
- **Retired (treesitter-chunker#400, treesitter-chunker#362):** the legacy
  `chunker.grammar.TreeSitterGrammarValidator`, whose constructor never worked,
  now raises `ValidationError` naming the replacement
  (`chunker.grammar_management.core.GrammarValidator(cache_dir,
  trusted_artifacts=...)` or `probe_native_grammar`). Its static
  `check_abi_compatibility` and `GrammarDownloadManager.validate_grammar` return
  `(False, <retirement message>)` and never load the file. The names stay
  importable until the next major version.
- **Behaviour change (treesitter-chunker#362):** the legacy
  `chunker.grammar_manager.GrammarManager` accepts keyword-only
  `trusted_artifacts`; `get_available_languages()` reports only pinned languages
  whose combined-library bytes pass `probe_native_grammar`, each on its own pin,
  without mapping the library in-process. Without pins it returns an empty set
  (configured or directory names are no longer reported).
- **Behaviour change (treesitter-chunker#362):** `GrammarValidator`,
  `GrammarInstaller`, `GrammarRegistry`, `GrammarManager` and
  `ComprehensiveGrammarCLI` accept keyword-only `trusted_artifacts` and forward it;
  the click `grammar` group takes `--trusted-artifacts PATH` (else the user-config
  pin file) and exits 2 on a defective file. Validation admits local grammars
  through `probe_native_grammar` and loads only admitted private copies, so an
  unpinned local grammar is no longer valid. `test_parse_samples` without a path
  uses the validator's own registry, never `chunker.parser`. `grammar build` no
  longer loads unpinned output (`built, not admitted`, exit 0) and probes pinned
  output; `grammar validate --fix` reports a rebuilt grammar valid only when it
  then passes admission. The validation cache is keyed by content, pin and environment, reused
  only after an admission in the same process, and failed results are not
  stored. `GrammarManager.get_admitted_health()` (IF-0-ADMIT-1) is the admitted
  health accessor. The grammar self-tests no longer reload the original library
  or load their corrupt fixture in-process, and `run_complete_test_suite` accepts
  `trusted_artifacts`.
- **Behaviour change (treesitter-chunker#362):** ordinary parsing reads the
  user-config pin file once per process. Local compiled grammars (the combined
  library, build directories, `~/.cache/treesitter-chunker/build`,
  `CHUNKER_GRAMMAR_BUILD_DIR`) are used only under an approved pin, loaded from a
  verified admitted copy, and admitted per language inside a combined library.
  RECORD-verified files of our own wheel's `chunker/data/grammars/build/` need
  no pin; a file that differs from RECORD is never loaded. Other local libraries
  are ignored and resolution continues to the official wheels, the language-pack
  and the BAML companion. A defective pin file grants no local trust, warns once
  and is named in `LanguageNotFoundError`. `LanguageRegistry` and
  `UniversalLanguageRegistry` accept keyword-only `trusted_artifacts`, and
  `chunker._internal.registry.default_library_path()` names the default combined
  library.
- **Behaviour change (treesitter-chunker#362):** the on-demand fetch-and-build in
  `get_parser`/`acquire_parser` is retired. A language no source provides raises
  `LanguageNotFoundError` instead of cloning and compiling a grammar into
  `grammars/` and `build/` under the current directory. Build deliberately with
  the grammar commands and pin the result.
- **Behaviour change (treesitter-chunker#362, maintainer decision 2026-11-01):**
  the automatic download-and-build in `UniversalLanguageRegistry.get_parser` and
  the zero-config API (`ZeroConfigAPI`) is retired too.
  - `get_parser` raises `LanguageNotFoundError` with the cause and guidance: build
    the grammar with the grammar commands, then pin it in `trusted-artifacts.json`
    or with `--trusted-artifacts`. Its list of available languages comes from the
    local registry (package-supplied, language-pack and admitted local
    grammars), so no discovery request is made.
  - `ensure_language` and `preload_languages` report availability and never
    install or update anything. A language counts as available only when the
    registry provides a parser for it; an install recorded in
    `registry_metadata.json` whose output has no pin does not count.
  - `get_chunker_for_language` no longer installs a missing grammar.
    `AutoChunkResult.grammar_downloaded` is always `False`.
  - The `auto_download` argument of `get_parser` and `get_chunker_for_language`
    is still accepted but has no effect, and passing it emits a
    `DeprecationWarning`. The registry and zero-config contracts and stubs
    follow suit.
  - The explicit `install_language`/`update_language` methods are unchanged.
- **Behaviour change (treesitter-chunker#362):** every `grammar` subcommand now
  resolves its pin source first. A missing or defective `--trusted-artifacts`
  file, or a present but defective user-config pin file, exits 2 naming the
  file and the defect, before any discovery, probe or native load. A local
  grammar without a pin is reported `untrusted` (status `incompatible`) and is
  never opened or probed, so an unpinned empty library now reports `untrusted`
  rather than `empty`. Only the one-field record `{"sha256": ...}` reaches the
  probe, and a positive admission is reused only within the same process,
  keyed by content, pin and environment, never by path or file times.
  A RECORD-verified grammar shipped in our own wheel needs no pin and reports
  `healthy`; one whose bytes differ from the installed RECORD reports
  `integrity_mismatch`, which no pin overrides (one trust rule with parsing).
  `UserGrammarTools` no longer stages or probes a library it has no pin for.
  It also refuses to publish over a grammar file listed in the installed
  package's RECORD (checked before any clone in install and update); a local
  link elsewhere that aliases a shipped grammar can still be replaced.
- The default admission deadline of `probe_native_grammar` and
  `publish_native_grammar` is now 30 seconds instead of 10. With Smart App
  Control enforced, Windows can hold the first load of a new unsigned grammar
  for about ten seconds while a stalled cloud trust check falls back, which
  made the probe report `timeout` or an empty acknowledgment
  (treesitter-chunker#547). The value is the new public constant
  `chunker.grammar.integrity.DEFAULT_PROBE_TIMEOUT`. An explicit `timeout` is
  used exactly. The verdict-reuse probe profile becomes `default-v2`.
- The full locked development environment now installs on CPython 3.14 from
  wheels alone (treesitter-chunker#502). In-range lock updates: `cffi` 2.0.0,
  `httptools` 0.7.1, `line-profiler` 5.0.1, `markupsafe` 3.0.3, `pydantic`
  2.12.0 with `pydantic-core` 2.41.1 (and the `typing-inspection` 0.4.2 it
  requires), `uvloop` 0.22.1 and `watchfiles` 1.1.1. Parser and runtime pins
  are unchanged. Python 3.14 is now the main version: CI (lint, type and smoke
  checks), the scheduled full tier, release validation and the distribution
  build run on it. The 3.12 minimum keeps only two main-package checks, Linux
  platform-core and the release installed-wheel check, plus the BAML companion
  workflow's `source` and `wheel` jobs on the companion's own 3.12 minimum, with
  no extra CI jobs. `requires-python` stays
  `>=3.12`, and `.python-version` keeps 3.12 as the default development
  interpreter (interim; 7.0.0 requires 3.14, treesitter-chunker#599).
- On Python 3.14, Linux starts multiprocessing workers with `forkserver` by
  default. Scripts that call `chunk_files_parallel`, `chunk_directory_parallel`
  or `ParallelChunker` need the `if __name__ == "__main__":` guard there, as on
  macOS and Windows. Without it, Python prints a bootstrapping `RuntimeError` to
  stderr, and the call then raises under forkserver or returns empty chunk lists
  under `spawn`; see
  [the parallel API](docs/api-reference.md#chunk_files_parallel)
  (treesitter-chunker#502).
- `scripts/mypy_gate.py --update` now only removes cleared signatures. When mypy
  reports a signature that is not in the baseline, it exits 1 and leaves
  `docs/development/mypy-baseline.txt` unchanged, so new errors can no longer be
  absorbed. Release validation now also runs the governed-tools body-type check
  that CI runs. Type-only annotations in `cli/` and 5 stale entries shrink the
  baseline from 1,353 to 1,340 signatures; CLI behavior is unchanged
  (treesitter-chunker#587).
- *(Interim; superseded by treesitter-chunker#599.)* Align the remaining Python version declarations with the 3.12 floor from
  treesitter-chunker#493: the release-process spec, getting-started, user guide,
  deployment, performance-core and VS Code docs, the conda recipe, all three
  Homebrew formulas (the stale `packaging/homebrew` formula is bumped rather than
  retired), the macOS build script (which now rejects older interpreters) and
  `Requires-Python` metadata on both wheel-builder paths. The BAML companion docs
  now describe its `cp312-abi3` wheels tested on Python 3.12 and 3.14, and
  release-hygiene tests derive the floor from `requires-python` and check these
  declarations, CI interpreters and docs against it. Published 6.0.0 still
  supports 3.11. A `.python-version` pin of 3.12 stops a plain
  `uv sync --locked --all-extras` from selecting 3.14 and failing to build `cffi`;
  3.14 development support remains tracked by treesitter-chunker#502.
- Add opt-in, bounded failure diagnostics for native grammar admission, retaining
  the original operation/error codes, startup state and cleanup outcome without
  logging source content or changing admission, retry or deadline behavior
  (treesitter-chunker#508, treesitter-chunker#509).

- Require independently approved artifact pins for local grammar analysis and
  legacy health checks. Probe private verified snapshots in a gated child,
  require actual-worker completion, and inspect only the admitted bytes.
  Reject unavailable status and retain unsafe roots after uncertain startup or
  shutdown (treesitter-chunker#389). Failed disposal of an unvalidated Windows
  worker handle or an opened ready-record stream no longer replaces the
  original cancellation, read, or validation error. Snapshot copying,
  verification, final hashing and source-descriptor cleanup likewise preserve
  the first operation exception while attempting every independently owned
  disposal once; a cleanup failure still propagates when the operation
  succeeded. A Windows sharing denial while opening the ready record is polled
  within the existing shared deadline; denial while reading or closing an
  opened record, and every non-Windows denial, remains an error. Persistent
  open denial retains the uncertain root and keeps the public `child_failed`
  result. Promote already locked psutil 7.0.0 to a
  runtime dependency.

- Retire the optional `scripts/build_wheels.py` helper and root platform-wheel
  recipes with obsolete Python targets (treesitter-chunker#503). Use
  `python -m build` for the main universal wheel and sdist; `scripts/package.py`
  no longer attempts additional cibuildwheel builds. Native BAML stays separate.

## [6.0.0] - 2026-10-21

This major release includes the 5.3.0 maintenance fixes
and the accumulated changes below. Some fixes listed below were already shipped
on the 5.x maintenance branch; the breaking migrations are new in 6.0.0.

Re-extract source files and rebuild graph indexes, ID-based joins and caches
when upgrading. Syntax Boundary IR is 3.0, semantic Boundary IR is 3.1, and
incremental records use cache v3. Review the
[chunk identity migrations](docs/chunk-identity.md),
[graph ID migrations](docs/graphml_export.md#graph-id-migration-for-600), and
[Boundary IR contract](docs/interface-boundary-spec.md) before adoption.
The separate parallel-cache identity issue remains tracked by
treesitter-chunker#358; use `use_cache=False` for that extraction path.

### ⚠️ BREAKING

- Symbol graph keys, relationship endpoints/candidates, and Boundary IR syntax
  ownership now use canonical definition-derived occurrence IDs instead of
  module-stem aliases. Colliding definitions retain stable `#N` occurrence
  suffixes counted across every extracted chunk before graph filtering. Syntax
  Boundary IR moves to 3.0, semantic Boundary IR to 3.1, and incremental cache
  records to version 3 under `boundary:v3:`. Consumers must re-extract,
  re-index, and rebuild graph joins and caches (treesitter-chunker#496).

- The direct DOT exporter encodes nonhex UTF-8 caller IDs in a distinct `tc_`
  namespace, preventing punctuation collisions and invalid quoted IDs while
  preserving hexadecimal IDs, labels and directed endpoints
  (treesitter-chunker#444). Regenerate DOT and update serialized-ID joins for
  6.0.0; raw graph/chunk IDs are unchanged. See
  [graph ID migration](docs/graphml_export.md#graph-id-migration-for-600).

- Streaming and VFS extraction in every language honor its configured
  ignored-subtree boundaries, excluding previously emitted descendant chunks
  while preserving visible chunks and ancestor source text (treesitter-chunker#466).
  This includes Python and Elixir strings, JavaScript/TypeScript template
  strings, Kotlin string literals, and other configured ignores. Regenerate
  affected streaming collections and indexes for 6.0.0 in every affected language.
  Existing cache payloads remain subject to treesitter-chunker#358;
  use `use_cache=False`. See
  [streaming ignore migration](docs/chunk-identity.md#streaming-ignored-subtree-migration-for-600).

- Regular and streaming Python extraction exclude erroneous keyword-only
  `lambda` chunks while retaining complete named expressions and their existing
  occurrence IDs (treesitter-chunker#446). Regenerate Python chunk collections
  and downstream indexes for 6.0.0. Use `use_cache=False` with parallel extraction
  until the separate cache identity repair in treesitter-chunker#358 is accepted.
  See [Python selection migration](docs/chunk-identity.md#python-selection-migration-for-600).

- Regular file parsing preserves valid UTF-8 CRLF source bytes instead of
  normalizing them to LF, correcting chunk content, byte spans and occurrence
  IDs (treesitter-chunker#464). Rechunk CRLF sources and rebuild ID-based joins
  and parent links for 6.0.0. R Markdown snippet pseudo paths and their
  path-based structural IDs can also change. LF identities and identity
  algorithms are unchanged; replacement decoding remains lossy. Lone CR is
  preserved too; CR-only Python parsing/line recovery remains unsupported by
  this contract (treesitter-chunker#471). See
  [raw newline migration](docs/chunk-identity.md#raw-file-newlines-and-the-600-migration).

- The direct `chunker.export.graphml_exporter` and `graphml_yed_exporter` modules
  use `node_label`/`edge_label` for structural labels. Caller `label` metadata
  retains `n_label`/`e_label`, preserving distinct declarations and values.
  Update key-ID consumers and regenerate outputs for 6.0.0; the package-level
  structured exporter is separate. See
  [label key migration](docs/graphml_export.md#structural-label-key-migration-for-600)
  (treesitter-chunker#169).

- The four direct graph exporter modules retain distinct same-span chunks using
  existing occurrence IDs instead of line-span IDs. Regenerate graph outputs and
  rebuild ID-based joins. Referenced ambiguous parent aliases now raise before
  edge insertion; unique legacy span aliases remain supported. See
  [graph ID migration](docs/graphml_export.md#graph-id-migration-for-600).
  These breaking migrations are included in 6.0.0 and were not shipped in 5.x.

### Fixed

- Symbol graph extraction now preserves one resolution-independent raw fact for
  every recognized call site, including repeated and self-resolved calls. Raw
  callee spelling, absolute half-open UTF-8 byte spans, actual line bounds and a
  deterministic `call:` ID flow through syntax call relationships and Boundary
  edges. This can increase call-edge counts and derived clustering weights;
  consumers must rebuild caches and indexes for 6.0.0
  (treesitter-chunker#496, treesitter-chunker#487).

- Symbol graph and Boundary IR preserve distinct normalized import and dependency
  references that share a resolved target. Calls now preserve every distinct
  source site, including repeated and qualified self calls, with site-derived
  IDs; additional call edges can change memberships, counts and derived
  clustering/dependency aggregates. Regenerate affected outputs for 6.0.0.
  Heuristic resolution remains unchanged. See the
  [resolution extension](docs/interface-boundary-spec.md#resolution-extension).

- Default Python and JavaScript parsing uses the exact official 0.25.0 grammar
  wheels instead of the language-pack 1.20 grammars that reject valid U+017F
  and U+212A in broad Unicode classes (treesitter-chunker#492). Explicit custom
  grammars retain priority after ABI validation. Boundary incremental keys now
  bind the selected official version or custom-library SHA-256, so existing
  Python/JavaScript cache records are re-extracted for the 6.0.0
  train. Source bytes, half-open UTF-8 spans, identity algorithms and IR schema
  vocabulary are unchanged. The standalone pack grammars remain affected;
  release and downstream corpus acceptance are separate pending gates.

- Direct DOT labels and tooltips preserve literal caller entity-looking text
  instead of decoding entities into characters or layout (treesitter-chunker#478).
  Serialized label/tooltip ampersands now become protective `&amp;`; consumers
  reading DOT text directly must account for the changed bytes. Callers relying
  on entity decoding must pass actual characters, including physical LF for
  line breaks. SVG proves visible text while compiled JSON retains protective
  encoding across the scoped node/cluster/relationship/tooltip fields, preserving
  IDs, styles, generated lines and caller escapes. Compiler qualification remains
  Linux Graphviz 14.1.2 and Windows 14.1.1; custom attributes and HTML-label APIs
  remain outside scope.

- Generated direct DOT node-label fields render on separate centered lines
  instead of visible backslash-n text (treesitter-chunker#479). This changes
  serialized node label bytes while preserving caller literal backslash-n
  versus physical LF, field order, node IDs and relationship endpoints.
  Actual Graphviz JSON/SVG covers flat/clustered string/file output; arbitrary
  controls, empty-line typography and other renderer versions are uncertified.

- The two direct GraphML modules deliberately reject malformed graph attribute
  names, invalid namespace bindings and silently rebound expanded names before
  output, preserving existing files and allowing corrected same-instance retry
  (treesitter-chunker#452). Parser-supported Unicode, qualified and expanded
  string names retain their values. Non-string keys, including ElementTree.QName
  objects, now raise ValueError; pass their expanded string form instead. See
  [graph attribute names](docs/graphml_export.md#graph-attribute-names).

- Pretty output from the two direct GraphML modules preserves physical TAB, LF
  and CR in caller IDs, directed endpoints and other attribute values on Python
  3.11/3.12, retaining the encoding-free XML declaration and existing pretty text
  newline normalization (treesitter-chunker#450). Indentation may differ.
  Deliberate graph attribute name validation is described above
  (treesitter-chunker#452).
  Compact Windows CRLF text transport and the separate package-level exporter
  remain tracked as treesitter-chunker#488 and treesitter-chunker#489.

- `.tsx` files are parsed with the `tsx` grammar and labelled `tsx` in chunk
  and Boundary IR output, in the canonical extension map used by
  `extract_boundary_ir`, `chunk_file` auto-detection, the CLI, VFS chunking
  and the intelligent fallback. The `typescript` grammar cannot parse JSX, so
  every `.tsx` file with JSX had syntax errors and could lose declarations,
  such as a class after a JSX-valued arrow function. The label follows the
  grammar, so a consumer that re-parses with `files[].language` gets a clean
  parse; `RepoProcessor` already used `tsx`. `.tsx` output now also contains
  the existing `tsx` chunk kinds `jsx_element` and `jsx_fragment`. `.ts` is
  unchanged, and `.jsx` was already parsed correctly by the `javascript`
  grammar. TypeScript signature and metadata extraction applies to `tsx`.
  The API `/chunk/file` endpoint now auto-detects with the same canonical map
  instead of its own copy, which still resolved `.tsx` to `typescript`.
  Language selection follows the new label: `extract_boundary_ir(...,
  language="typescript")` and other `collect_source_files` callers no longer
  pick up `.tsx` files; pass `language="tsx"` for them, or omit `language`
  to extract both.

- Java, C#, Kotlin, Swift, PHP and Ruby methods and functions have signature
  metadata (treesitter-chunker#354). Signature-only extractors cover Java
  methods and constructors, C# methods, Kotlin functions, Swift functions and
  protocol requirements, PHP methods and functions, and Ruby methods and
  singleton methods. Parameters keep their declared text; annotations and
  attributes are decorators; a Kotlin extension receiver or Ruby singleton
  object is `signature.receiver`. These languages still extract no
  docstrings, imports, exports, dependencies or call spans. Their Boundary IR
  goldens gain `signature` and `semantic_text` signature lines. Kotlin methods
  previously took the symbol `class_declaration`; they now take the
  function's name, which also changes their `symbol_id`, `qualified_name` and
  `semantic_path`. Top-level Kotlin functions such as `run` previously had no
  symbol; they now take the function's name, with the same derived fields. Boundary node ids are unchanged. Because these languages
  now have a registered extractor, `chunk_text`/`chunk_file` metadata for
  every chunk in them also carries `type` (the node type) and an empty
  `dependencies` list.

- C++ in-class member function declarations, such as
  `std::string dispatch(const std::string& id);`, have signature metadata.
  The return type is the declared type with any pointer or reference
  declarator, and `virtual`, `static`, trailing `const`, `override`/`final`,
  `noexcept` and a pure `= 0` are reported in `signature.modifiers`
  (treesitter-chunker#353). Data members, including function-pointer fields,
  stay unsigned. C++ parameters with default arguments and a trailing `...`
  are kept in `signature.parameters` for both declarations and definitions;
  definitions previously dropped them.

- Rust function and method signatures keep their `-> return` type, and a
  method's `self` parameter is also reported as `signature.receiver` while
  staying in `parameters`, for example `dispatch(&self, id: &str) -> String`
  (treesitter-chunker#367).

- Go methods have signature metadata: the name is read from the method's
  `field_identifier`, the receiver list is reported separately as
  `signature.receiver` instead of as arguments, and Go functions and methods
  keep their complete result text, such as `-> (string, error)`
  (treesitter-chunker#352). Go functions previously emitted no return type, so
  their Boundary IR `signature` and `semantic_text` gain `-> <result>`.

- Direct DOT node/cluster labels and compiled relationship tooltips retain
  physical tabs instead of turning them into literal `t` characters
  (treesitter-chunker#476). Parsed SVG tooltips normalize tabs to spaces.
  Literal entity-looking text is preserved separately (treesitter-chunker#478).

- Direct DOT relationship labels retain quotes, literal backslashes, Unicode,
  tabs and carriage returns through actual Graphviz compilation; physical LF
  produces centered label lines in string/file output (treesitter-chunker#473).
  Caller backslash escapes now render literally; use physical LF for lines.
  Literal entity-looking text is preserved separately (treesitter-chunker#478).
  Node/cluster label and tooltip tabs are fixed separately
  (treesitter-chunker#476).

- The direct Neo4j Cypher exporter writes the exact generated UTF-8 payload on
  Windows and Linux, preserving embedded LF, CR and CRLF in caller IDs and
  string properties (treesitter-chunker#458). This certifies file transport,
  not Cypher syntax or live database/server-version compatibility.

- The direct Neo4j import shell helper quotes complete node and relationship
  filename options as literal Bash arguments, preserving spaces, apostrophes,
  semicolons, dollar expansion syntax, backticks and Unicode
  (treesitter-chunker#460). This does not certify native CMD/PowerShell syntax or
  a live database import/server version.

- The direct Neo4j import shell helper retains LF shebang and line-continuation
  syntax when exported on Windows or Linux, with unchanged names, flags and
  supported executable mode (treesitter-chunker#457). Filename quoting is handled
  separately by treesitter-chunker#460; direct Cypher file newline fidelity is
  fixed separately by treesitter-chunker#458. This does not certify a live
  database import.

- The direct Neo4j CSV exporter writes UTF-8 node and relationship payloads
  without platform newline translation. Embedded LF, CR and CRLF in caller IDs,
  endpoints and string properties match generated strings on Linux and Windows
  (treesitter-chunker#454). The separate structured API and Cypher writes are
  unchanged; this does not certify a live Neo4j import.

- The direct Neo4j CSV generators remove only the final generated record
  delimiter, preserving leading caller-ID and trailing property whitespace in
  strings and files (treesitter-chunker#448). Windows CSV newline fidelity is
  fixed separately by treesitter-chunker#454, described above.

- The direct `chunker.export.graphml_exporter` and `graphml_yed_exporter` modules
  reject XML 1.0-invalid characters in element text, tail and attribute values
  before serialization with code-point/location diagnostics. Metadata names are
  checked as key attribute values; graph attribute names are separately validated
  (treesitter-chunker#452). File export rejected by these checks preserves existing
  output; removing invalid metadata names or values permits same-instance retry
  without poisoning cached key declarations (treesitter-chunker#168 and
  treesitter-chunker#451). The package-level structured exporter is separate.

- C++ nullptr, override, final, static_assert, concept and co_yield hints
  require complete keyword boundaries rather than matching identifier fragments.

- C++ `constexpr` hints require a keyword boundary, preserving feature-macro
  inference without treating identifier suffixes as standalone keywords.

- Go version hints retain every release tag in a column-zero, unparenthesized
  positive release-only `//go:build` conjunction, choosing the numeric maximum
  regardless of order.

- Type-checking preserves literal message values while normalizing only leading
  file locations, so colon-number and backslash changes cannot reuse old debt.

- Grammar validation returns actionable missing-file and directory diagnostics
  at every requested level before cache lookup or storage.
  Exceptions before requested validation completes retain an invalid result
  at that level.

- Large-file quality checks verify complete parsed/exported functions before
  timing. The existing wall-time targets run through an explicit controlled
  performance command; the isolated RSS budget remains checked by default.

- C++ standard hints use release chronology, so C++98 no longer outranks newer
  declared standards or feature-macro requirements.

- The POSIX CLI SIGINT quality check observes actual fixture parsing readiness,
  drains and reaps its child, avoiding startup guesses and early-completion skips.

- Rust version information can retain an explicit Cargo `rust_version` beside
  a source compiler hint, preserving legacy exports when the new field is omitted.

- Python version detection prefers declared PEP 621 `requires-python` constraints
  over broad project classifiers, preserving the constraint operators.

- Go build-version hints compare major/minor numbers, selecting 1.10 over 1.9
  across separately detected modern and legacy positive constraint lines.

- Type-checking compares complete diagnostic messages and error codes, preventing
  distinct new errors from being hidden by wrapped baseline headers.

- Compatibility sample checks retain independent validation incompatibility
  when some samples parse successfully, preserving counts, errors and scores.

- Legacy benchmark cache examples use supported imports and explicit isolated
  SQLite lookups/stores, report actual hits and preserve unrelated cache entries.

- Compatibility checks reach the existing very-slow metadata classification
  above five seconds, while preserving independent validation and sample
  failures. Moderate timing thresholds retain their existing behavior.

- Boundary IR's published schema allows null language/parser only for skipped
  files. Its guides describe existing 2.0/2.1 versions, migration from 1.x, and
  the further package 4.0.0 identity break.

- Language-compatibility database upserts refresh live metadata and selection
  order to match persisted records, including same-version replacements.

- Cached parallel quality checks verify real persisted chunks and warm cache
  reuse without a load-sensitive one-second timing limit.

- File-hash quality checks verify complete SHA-256 results across read sizes and
  changed inputs rather than comparing noisy individual wall-clock durations.

- The main CLI detects `.baml` files automatically with the optional BAML
  companion installed. Missing companions produce installation guidance and
  status 1; implicit ZeroConfigAPI detection retains its text fallback.
  Symbol/Boundary scans include structural BAML output with the extra and skip
  it automatically when the companion is missing or mismatched.

- Compatibility history replaces unspecified-version records consistently,
  prefers exact version reads and reports fallback versions truthfully. Legacy
  duplicates migrate transactionally with complete displaced rows preserved.
  Concrete checker requests evaluate instead of reusing unspecified cached results.

- Concurrent configuration quality checks exercise real fixture parsing and
  verify every worker result, avoiding noisy absolute timing/scaling gates.

- Chunk and batch extraction failures return status 1 with errors on stderr,
  including quiet mode. Structured stdout stays parseable; batches retain
  successful chunks when another selected input fails. Unmapped extensions
  continue to warn and skip. Configuration warnings, progress and usage errors
  use stderr; diagnostic input text does not interpret Rich markup.

- Compatibility breaking-change reports preserve independent findings when an
  old timing baseline is zero or unavailable. Percentage slowdown comparisons
  require a positive baseline.

- Parser configuration rejects unsupported timeout requests on the pinned runtime
  and non-`None` logger requests with `ParserConfigError`. Omit those options;
  supported ranges and Python application logging remain available independently.
  Invalid option types, negative timeouts and unsupported timeout/logger requests
  take precedence over factory language lookup.

- Default compatibility checker and grammar tester validators use their supplied
  manager's validation cache directory, avoiding additional home caches when that
  manager is isolated. An explicitly supplied validator retains its own chosen
  cache root; the manager's user grammar directory is configured separately.

- Successful plugin replacement evicts the prior cached instance, so subsequent
  parsing invokes the new plugin without requiring a fresh manager. Failed
  registration preserves the existing plugin.

- Grammar compatibility database operations close their SQLite connections on
  return or failure, allowing immediate file removal without garbage collection.
  Cleanup commits its deletions before vacuuming within the connection lifetime.

- The full benchmark runner uses supported sequential parsing calls and explicit
  SQLite cache reads/writes. Cached hit counts reflect actual lookups, with timings
  retained as informational observations.

- Programmatic `ComprehensiveGrammarCLI.remove_grammar` honors `clean_cache=False`
  for compiled build copies while removing installed user components and preserving
  packaged libraries. The Click command retains default cache cleanup.
- Auxiliary grammar self-tests use disposable roots and short-lived native
  workers, report unsupported simulations honestly, and return results without
  writing an implicit home report. Reports require an explicit caller path.
- Grammar downloads close the temporary archive's creation handle before
  downloading, verifying or extracting it, allowing Windows to reopen and
  remove the staging file after success or failure.

- In fallback mode, public grammar cleanup preserves entries with fresh
  descendants, reports linked entries without following them, and counts only
  completed removals. The public fallback remains importable when grammar core
  is unavailable. Core-mode cleanup still needs the treesitter-chunker#323 repair.
- `GrammarManager.remove_grammar` respects `clean_cache=False`, preserving
  associated download and build files while removing the installed library and
  metadata. `GrammarInstaller` exposes the same option as a keyword-only argument.

- Legacy grammar compatibility leaves compilation dates unknown when no
  authentic metadata exists; file modification time is not a compilation date.
  Unknown compilation dates no longer inflate compatibility scores.

- Repeated streaming is checked against parsed fixture content and bounds.
  Timing variance is informational benchmark data rather than a correctness gate.
- Grammar analysis no longer invents versions or release dates from file
  timestamps. A version that cannot be extracted is reported as `unknown`.
- Numeric compatibility rules reject versions they cannot compare instead of
  treating them as equal to the requested version.

## [5.3.0] - 2026-10-10

Published from the 5.x maintenance branch:
[release and complete notes](https://github.com/Consiliency/treesitter-chunker/releases/tag/v5.3.0).
It delivered Go/Rust/C++ and six-language signature fixes, `.tsx` grammar
selection, and canonical API file-language detection. Those fixes are retained
in 6.0.0; the graph, identity and extraction migrations reserved for 6.0.0
were not included in 5.3.0.

## [5.2.0] — Grammar management and context correctness

Published 2026-10-05. [Release](https://github.com/Consiliency/treesitter-chunker/releases/tag/v5.2.0).

- Correct Python and JavaScript scope lookup, import bindings, symbol references,
  and cache identity so context results follow the parsed source tree.
- Repair grammar management configuration, discovery, validation, compatibility
  history, and CLI error reporting. Improve cache cleanup and backup safety.
- Improve platform-aware grammar selection and source-build handling, including
  Linux aarch64 and versioned Conda artifact checks.
- Preserve GraphML and SQLite export contracts and improve diagnostics for
  parser, performance, and memory failures.
- Add real-fixture contract coverage across grammar management, context,
  packaging, and export behavior. Coverage work continues under
  treesitter-chunker#69.
- Remove the unsupported `chunker.build.cross_compile` placeholder. The main
  package continues to publish one universal wheel through the Release workflow.

## [5.1.1] — Python 3.14 wheel-only installation

Published 2026-10-01. [Release](https://github.com/Consiliency/treesitter-chunker/releases/tag/v5.1.1).

- CPython 3.14 uses its Unicode 16.0.0 standard-library tables for canon v1,
  removing the backport wheel gap from its runtime dependency closure. Other
  interpreters retain the pinned Unicode 16.0.0 backport. Canonical bytes,
  digests, and Boundary IR remain unchanged.
- PyArrow 22.0.0 and PyYAML 6.0.3 are the minimum releases with CPython 3.14
  wheels in the runtime dependency closure.
- Release validation installs the complete locked runtime closure from wheels
  with hashes on CPython 3.12 and 3.14, then checks the installed chunk CLI.

## [5.1.0] — Optional BAML structural chunking

Published 2026-09-29. [Release](https://github.com/Consiliency/treesitter-chunker/releases/tag/v5.1.0).

- Add optional BAML structural chunking through the pinned 0.1.0 companion
  grammar, including BAML 0.20.1 backtick prompts. The base wheel stays
  universal; malformed BAML files fail atomically, and base installs retain
  text fallback for implicit `.baml` files.

## [5.0.1] — First published v5 package

Published 2026-09-28. [Release](https://github.com/Consiliency/treesitter-chunker/releases/tag/v5.0.1).

This is the first published v5 package. It includes the Tree-sitter 0.26 supply
normalization and breaking changes documented under 5.0.0 below. The v5.0.0
tag did not produce a package because release validation lacked the Graphviz
`dot` executable; the release workflow now installs it before the full suite.

## [5.0.0] — Tree-sitter 0.26 supply normalization

Tree-sitter Chunker now uses `tree-sitter==0.26.0` with
`tree-sitter-language-pack==1.20.0`. The pack expands the audited grammar set
from 167 to 371. Eleven frozen Boundary IR fixtures remain byte-identical;
the Ruby correctness repair below intentionally removes one false node.

### ⚠️ BREAKING

- **PyArrow 21.0.0 or newer is required.** Partition-directory validation uses
  `HivePartitioning.format`, which is absent from the previous minimum, PyArrow 15.

- **Partitioned Parquet readers must use the saved schema.** Exports write
  `_common_metadata`; pass `schema=pq.read_schema(root / "_common_metadata")`
  to `pq.ParquetDataset`. Unconfigured Hive inference still turns numeric-looking
  strings into integers and can collapse distinct paths such as `"001"` and `"1"`.
  Directories without this metadata need an explicit original schema or re-export.
  The reserved string `__HIVE_DEFAULT_PARTITION__` is rejected in partition
  columns before writing, because Hive would read it as null. It remains allowed
  in non-partition columns and non-partitioned exports.
- **Partitioned datasets keep a fixed ordered partition specification.** It is
  saved with `_common_metadata`; changing the columns or their order is rejected
  before replacement. Older datasets without this specification must be
  re-exported into a fresh directory before further writes.
- **Partition directory names follow consistent cross-platform restrictions.**
  Case-insensitive aliases are rejected across the incoming batch and existing
  directories, including empty directories and parent partition components.
  Encoded names ending in a period or space are rejected, since Windows strips
  those characters. These checks apply on every platform; the data values remain
  supported in non-partition columns and flat exports.
- **Parser delivery is now cache-backed.** Language-pack 1.20 downloads parser
  libraries on first use into a versioned cache. Offline images and deployments
  must prefetch their required languages while network access is available.
  A warm cache works offline. For a cold offline cache the pack raises
  `DownloadError`; Chunker logs that cause and its public parser API raises
  `LanguageNotFoundError`.
- **The supported dependency range moves to Tree-sitter 0.26 and language-pack
  1.20.** Downstream constraints that intentionally held the 4.x parser stack
  must opt into this release and rerun their Boundary IR acceptance gates.
- **Linux wheels now require glibc 2.34 or newer.** This follows the published
  language-pack 1.20 wheel baseline; older Linux images cannot use its wheel.

### 🔒 Native-parser containment

- Every language-pack load smoke runs behind an OS-process deadline, so a
  native grammar loop cannot hang CI.
- The 1.20 COBOL grammar still loops on malformed input. Chunker therefore does
  not advertise or load that pack grammar; the coverage report records it as an
  explicit extraction gap until an upstream release fixes the parser.

### Correctness repairs

- Windows parallel worker counts are capped at the process pool's supported
  maximum of 61, including explicit requests and defaults on high-core hosts.
- Completed parallel batches without an opt-in deadline now join their worker
  cleanup before returning, preventing repeated calls from forking while the
  previous pool's shutdown locks are held. Deadline calls keep nonblocking
  shutdown; they still do not guarantee worker termination.
- Clojure call metadata excludes special-form heads (including `letfn*`) and
  quoted or discarded data,
  while retaining evaluated calls inside syntax-quote unquotes, including quote
  forms themselves being constructed as data and explicitly qualified unquote
  forms with or without symbol metadata. Unevaluated reference-symbol and call
  annotations and metadata on core function parameters or let/loop binding patterns
  do not create call candidates; function pre/postconditions, collection values,
  initializers, destructuring defaults and declaration metadata remain traversable.
  Explicit function condition maps override parameter-metadata conditions; only
  their predicate forms are traversed, not the condition container or its annotations.
  Empty-list metadata,
  annotation overrides and syntax-quote metadata omission have explicit reader
  regressions. This is syntax analysis, not macro expansion, execution counts
  or runtime name resolution. Reader-injected metadata is not modeled: stacked
  sequence annotations can retain a candidate that Clojure's file reader removes
  through implicit line/column overrides, while `read-string` evaluates it.
- Incremental move matching uses stable source order for ambiguous candidates.
  Matching remains greedy; it does not infer globally optimal logical identity.
- Incremental Boundary IR retries cached extraction errors, so an unchanged file
  can recover after a transient parser-download or metadata failure.
- Partitioned Parquet exports replace the partitions supplied by each export and
  retain other partitions, including exports above 1,024 partitions. Repeated exports
  do not append duplicate rows. The writer keeps at most 64 data files open,
  avoiding Arrow's stall when its default budget exhausts a 1,024-file process
  limit. PyArrow
  controls physical filenames; partition columns must exist in the selected schema.
- Repository processing uses stable repository-relative identity paths instead of
  temporary files, and selects TypeScript or TSX grammars for their file types. Windows Git filtering uses
  the same slash-separated paths as Git's index. Caller-supplied two-argument
  chunker adapters retain their existing interface; subclasses that inherit the
  default adapter retain repository identity paths.
- Incremental diffs retain overloaded definitions by using occurrence identities
  where definition routes collide. Public definition IDs are unchanged; ambiguous
  overload edits may appear as removal/addition instead of a guessed match.
  Move matching reserves each target once and preserves complete-input collision
  context, leaving ambiguous overload groups as removal/addition. Applying a diff
  preserves source order for declarations sharing a line.
  Applying diffs removes previous occurrences and refreshes unchanged positions.
- Directory chunking derives extensions from the existing language map and
  registered configurations, including Go, Ruby and Java. Languages without known
  extensions require an explicit extension list instead of silently matching none.
- Registry discovery includes pack languages without eagerly downloading grammars;
  individual metadata requests validate the loaded grammar's ABI and node count.
  Undetermined scanner/compatibility capabilities remain explicitly unknown.
- Partitioned Parquet exports retain exact string partition values when read
  through the standard dataset reader with their saved schema. Nonempty exports
  reject a schema change before replacing existing partitions.
- Call extraction recognizes the current grammar shapes for the extended language
  set. Property reads and PHP `echo` statements are not reported as explicit calls.
- Ruby chunking ignores unnamed keyword tokens and includes brace blocks. Its
  Boundary IR fixture loses only the false `class` keyword node at bytes 0–5
  (`definition_id` `5903643579d7686c6fb23f3c2144bbaf977d1009`); the four retained
  nodes, their identities, and all edges are unchanged. Consumers with Ruby
  snapshots must review this intentional correction before adoption.
- Zig semantic and public/streaming chunking recognize the pack's declaration
  grammar. System metrics restore CPU-frequency and optional resource fallbacks.
- Large flat files no longer rescan sibling lists and copy source prefixes for
  every chunk when finding comments and line numbers.
- Grammar updates stop if the validated remote cannot be set, before any pull.
- Custom plugin discovery caches classes by resolved file path, so repeated
  discovery and loading do not lose plugins when temporary Path objects reuse IDs.
- Boundary IR uses portable root and relationship paths on Windows, preserving
  the same edge identities and committed golden output as Unix.

### ✅ Verification

- The committed coverage oracle now records 370/371 load-safe grammars, with
  20 rich and 8 sparse extraction-verified languages.
- CI installs the exact parser pair and prefetches the pack before parallel
  tests. The release workflow no longer installs an unbounded GitHub head of
  py-tree-sitter. v5 distribution is PyPI-only; native-package publication is
  suspended pending the rebuild gates in `docs/packaging.md`.

## [4.0.0] - 2026-07-12 — v3.2.2 remediation

A comprehensive correctness/security/determinism remediation driven by the
`archive/CODE_REVIEW_v3.2.2.md` cross-vendor board review. All CRITICAL (C1–C7) and
MAJOR findings are fixed; see `docs/development/traceability-matrix.md` for the
finding→phase→test mapping.

**Major version bump (3.2.2 → 4.0.0):** the chunk-identity recomputation and the
Boundary IR byte-output change are backward-incompatible for any consumer that
persists `chunk_id`/`node_id`/`definition_id` or asserts Boundary-IR
byte-reproducibility. Bumping to 4.0.0 (not 3.x) makes the `>=3.1.0,<4` pins in
downstream consumers (Code-Index-MCP, greenfield) *protective* — they will not
silently pull the break — and trips `spec`'s exact-version guard. Downstream
impact filed: Consiliency/spec#105, ViperJuice/Code-Index-MCP#76,
ViperJuice/greenfield#10, ViperJuice/semantic-lens#14, Consiliency/codegraph-de#21.

### ⚠️ BREAKING

- **Chunk identities are recomputed.** `chunk_id`, `node_id`, and `definition_id`
  are now collision-free and content+position-seeded (IDENTITY phase), so they
  no longer silently drop chunks — but their **values differ** from prior
  releases. Any consumer persisting these IDs as stable keys (DB/cache/graph)
  must **force a full re-index**. Downstream impact filed:
  ViperJuice/Code-Index-MCP#76 (CRITICAL), ViperJuice/semantic-lens#14 (HIGH),
  Consiliency/codegraph-de#21 (deferred).
- **Public `chunk_text()` chunks in memory.** It no longer round-trips through a
  temp file, so its returned `node_id`/`chunk_id` are now **deterministic across
  calls** (they were random per-call before). Values differ from prior releases.

### 🔒 Security

- FastAPI endpoints now require auth; file access is confined to a canonical
  root (path/symlink confinement), closing the arbitrary-file-read + SSRF hole
  (C5, APISAFE). Grammar download now has an integrity gate before execution.

### 🐛 Fixes (correctness)

- **Thread safety:** no code path shares a tree-sitter `Parser` across threads;
  every holder acquires a thread-local parser — closes the segfault/UB class
  (C1, PARSER + SCALE).
- **Mixed-language + VFS:** `process_mixed_file` works (was TypeError on every
  file); VFS large-file streaming yields non-duplicated, file-relative,
  confined offsets (C3/C4, SCALE). Multibyte-safe offsets + recomputed node_ids.
- **Streaming per-language:** streaming derives chunkable node types per language
  (Rust/Go/JS/… no longer silently empty), staying lazy (SCALE).
- **Determinism:** boundary serializer rejects non-finite floats (no bare `NaN`);
  Leiden clustering seeded; graph cut tie-order + xref edge order deterministic;
  xref is index-based (was O(n²)) (BOUNDARYFIX, SCALE).
- **Fallback robustness:** invalid-UTF-8 files chunk via `errors="replace"`;
  grammar-load failure falls back instead of crashing (COREFIX).
- **Repo processing:** git handles closed (no fd leak); batched (ARG_MAX-safe)
  ignore query; stale-commit → full scan (no crash, no silent data loss);
  bounded watch loop (SCALE).
- **Exporters:** `StructuredJSONExporter(compress=True)` works (`gzip.Path` →
  `gzip.open`) (IFACE).

### ✅ Quality gates

- ruff F-rules enforced; mypy is a **blocking, baseline-relative** gate
  (`scripts/mypy_gate.py`), so new type errors fail CI while tracked debt is
  paid down (GATES). Determinism pin-mirror drift closed (C6, SUPPLY).
- Language-detection uses one canonical extension map (`.ts`→typescript
  everywhere; unknown extensions warn, not silent `[]`); version single-sourced
  (IFACE).

### 📝 Notes

- Version bumped to **4.0.0** (from 3.2.2) — major, per the breaking
  chunk-identity + Boundary-IR change. The git tag / PyPI publish remains the
  separate maintainer release workflow.
- Tracked residuals (not silent gaps) are in `docs/development/xfail-inventory.md`.

## [3.2.2] - 2026-07-03

### 🐛 Bug Fixes

- **metadata**: Keep type annotation on TS/JS optional parameters (#87)



### 📚 Documentation

- **changelog**: Update for v3.2.1


## [3.2.1] - 2026-06-25

### ✨ Features

- Language-coverage smoke sweep + smoke-tier CI check (honest per-language coverage across the pack) (#83)



### 🐛 Bug Fixes

- **ci**: Revert smoke-tier gate out of the CI batch (60-min timeout) — green main, fix-forward (#84)


- **ci**: Re-land smoke gate working + pin pack 0.9.0 + cap <0.10 (release 3.2.1) (#86)



### 📚 Documentation

- **changelog**: Update for v3.2.0



## [3.2.0] - 2026-06-24

### ✨ Features

- Boundary-IR determinism gate (golden coverage for all languages + non-empty & pin guards) (#79)


- Tree-sitter 0.25 runtime (additive) — turnkey C# + future-proof ABI (3.2.0) (#80)



### 📚 Documentation

- **changelog**: Update for v3.1.0


- **changelog**: Correct 3.2.0 mechanism — byte-stability is from holding pack 0.9.0, not a docstring fix (#82)



## [3.1.0] - 2026-06-23

### 🐛 Bug Fixes

- **cpp**: Register CppConfig + complete C++ boundary mapping (C# blocked on grammar ABI, deferred) (#77)



### 📚 Documentation

- **changelog**: Update for v3.0.0


- **changelog**: Update for v3.0.0



### 🧪 Testing

- Drop @classmethod over @pytest.fixture across suite (#76)



## [3.0.0] - 2026-06-21

### 🐛 Bug Fixes

- Probe language pack fallback languages


- Avoid eager language pack loads while listing



### 📚 Documentation

- **changelog**: Update for v2.2.23



### 🔧 CI/CD

- Update GitHub Actions runtimes


- Update codecov action runtime


- Report nonblocking mypy as warnings


- Use bash for mypy warning wrapper


- Pin ruff to the locked 0.12.5 (fix unpinned-ruff drift reddening main) (#72)



### 🔧 Maintenance

- Update lockfile for v2.2.23


- Gitignore .dev-skills/ (phase-loop v18 handoff layout)



### 🧪 Testing

- Release traversal memory before assertion



## [2.2.23] - 2026-04-23

### ✨ Features

- Add Backstage catalog registration and repo standard layout


- Add Consiliency maintenance worker trigger workflow



### 📚 Documentation

- **changelog**: Update for v2.2.22


- Update for v2.2.22 — platform fixes, badges, version refs


- Add interface boundary spec and delivery roadmap


- Move interface boundary spec to Greenfield



### 🔧 Maintenance

- Transfer repo ownership to ViperJuice


- Update all Consiliency→ViperJuice references post-transfer


- Prepare v2.2.23 release



## [2.2.22] - 2026-04-03

### 🎨 Style

- **test**: Apply Black formatting to test_config_advanced_scenarios.py


- **tests**: Apply Black formatting to fix CI lint failures


- **tests**: Replace delattr() with del statement (ruff B043)


- **tests**: Reformat with Black 25.12.0 (matches pinned CI version)


- Run black formatter on cli.py and multi_language.py



### 🐛 Bug Fixes

- **grammar**: Re-clone when .git is a submodule file, not a real repo


- **grammar**: Detect empty submodule placeholders and reclone


- **types**: Add missing type annotations in patterns.py


- **ci**: Pin py-tree-sitter, fix ctypes Windows, re-enable coverage


- **types**: Clean up mypy errors in vfs.py


- **types**: Clean up mypy errors in top 4 error-count files


- **registry**: Use platform-native lib extension when scanning for grammars


- **tests**: Use platform-native lib extension in registry fallback tests



### 📚 Documentation

- **changelog**: Update for v2.2.20


- **changelog**: Update for v2.2.21



### 🔧 CI/CD

- Update stale action versions to v4/v5



### 🔧 Maintenance

- Remove orphaned submodule gitlinks and ignore grammars/



### 🧪 Testing

- **registry**: Mark 4 language-pack tests as xfail (API break in v1.x)


- **cli**: Xfail test_languages_command on macOS (pre-existing grammar discovery issue)


- **cli**: Extend xfail to Windows (same grammar discovery issue)



## [2.2.21] - 2026-03-13

### 🐛 Bug Fixes

- **registry**: Downgrade spurious WARNING/ERROR logs to DEBUG (closes #66)



## [2.2.20] - 2026-03-13

### 🐛 Bug Fixes

- **ci**: Use orhun/git-cliff-action instead of manual curl install



## [2.2.19] - 2026-03-13

### 📚 Documentation

- **changelog**: Catch up CHANGELOG and automate with git-cliff



## [2.2.5] - 2026-03-13

### ✨ Features

- Add symbol extraction and import resolution to Python extractor


- **clustering**: Add hierarchical clustering module with Leiden algorithm


- **cli**: Add CLI module with symbol extraction and clustering commands


- **retrieval**: Enrich chunk output for code search


- **symbols**: Add metadata-driven graph and stabilize CI



### 🎨 Style

- Apply Black formatting to cross-file tests


- Fix Ruff linting error in test_cache.py (use elif)


- Apply Black formatting to test_cache.py


- **ci**: Apply Black formatting


- **ci**: Apply Black formatting fixes


- **test**: Apply Black formatting



### 🐛 Bug Fixes

- Mark phase9 metadata tests as integration tests


- **tests**: Resolve Windows file permission errors in test_auto.py


- **tests**: Resolve Windows cache cleanup permission errors


- **tests**: Add integration markers to 7 test files


- **tests**: Move parallel and recovery tests to integration suite


- **tests**: Move performance framework tests to integration suite


- **ci**: Increase pytest timeout to 60 minutes for integration-heavy suite


- **export**: Auto-extract relationships in SemanticLensExporter


- **ci**: Ignore Ruff init-module rule


- **ci**: Align Ruff config across environments


- **cli**: Keep batch summary output in quiet mode


- **test**: Handle parser config and path edge cases


- **test**: Harden cross-platform parser and temp-file assertions


- **test**: Stabilize platform-specific parser and tooling checks


- **test**: Relax environment-specific compatibility assertions


- **test**: Stabilize config path and queue IPC checks


- **test**: Allow platform-specific grammar metadata


- **test**: Handle config reload and path separators


- **debug**: Avoid unicode-only match markers


- **test**: Relax contention and Windows temp-file checks


- **test**: Tolerate platform timing and encoding defaults


- **test**: Normalize circular include paths in TOML


- **test**: Normalize env-expanded plugin paths


- **registry**: Detect dev build grammars


- **test**: Guard zero-time config overhead baseline



### 📚 Documentation

- **repo**: Capture local-first CI workflow



### 🔧 CI/CD

- Increase pytest timeout from 20 to 30 minutes


- Increase pytest timeout to 40 minutes



### 🔧 Maintenance

- Add clustering dependencies and export Python extractor symbols


- Ignore .stow-symbols.json data file


- **repo**: Archive stale artifacts and align release docs


- **repo**: Refresh grammar pointers and package metadata



## [2.2.4] - 2026-03-08

### 🐛 Bug Fixes

- **build**: Update cibuildwheel test configuration


- **release**: Publish only distribution files to PyPI


- **release**: Publish on manual non-prerelease runs


- **release**: Remove checksums before PyPI publish


- **registry**: Soften missing combined library fallback logs



## [2.2.3] - 2026-03-08

### 🎨 Style

- **test**: Apply Black formatting


- **test**: Apply Black formatting


- **validation**: Apply Black formatting



### 🐛 Bug Fixes

- **test**: Guard zero-time config overhead baseline


- **registry**: Detect dev build grammars


- **test**: Normalize complex env plugin paths


- **test**: Floor tiny timing baselines in overhead checks


- **test**: Normalize library error path assertions


- **test**: Normalize extraction path assertions


- **test**: Stabilize export performance comparison


- **test**: Close temp file before fallback detection cleanup


- **test**: Harden fallback temp-file cleanup on Windows


- **ci**: Narrow quick pytest suite and remove random load errors


- **ci**: Reduce GitHub workflow to smoke coverage


- **ci**: Focus Test Suite on platform core coverage



## [2.2.2] - 2026-01-04

### 🐛 Bug Fixes

- Resolve all flaky integration test issues


- Enable cross-file relationship detection in ASTRelationshipTracker



### 🔧 Maintenance

- Bump version to 2.2.2



## [2.2.1] - 2026-01-04

### 🎨 Style

- Format conf.py with black


- Fix isort import ordering in affected files



### 🐛 Bug Fixes

- **tests**: Update test expectations for new error messages and behavior


- **export**: Convert signature dict to string and flatten complexity in SemanticLensExporter


- **ci**: Resolve ruff linting errors for CI/CD pipeline


- **ci**: Format with black and fix sphinx docs


- **docs**: Simplify sphinx index to only include existing docs


- **docs**: Switch to alabaster theme for sphinx 9 compatibility


- **ci**: Pin black version to 25.12.0 for consistent formatting


- **ci**: Update uv.lock to use black 25.12.0


- **ci**: Disable ruff auto-fix in CI


- **ci**: Fix Python 3.11 compatibility and trailing comma lint


- Python 3.11 compatibility for LRUCache generic syntax


- **ci**: Scope linting checks to project directories only


- **ci**: Remove isort check, use ruff for import sorting


- **ci**: Allow mypy to continue on error until type issues resolved


- **ci**: Install all required optional dependencies for tests


- **ci**: Skip broken tests and install all test dependencies


- **ci**: Add pytest timeout and skip slow/integration tests


- **ci**: Skip all integration tests in main CI workflow


- **ci**: Add parallel test execution and skip slow tests


- **ci**: Remove coverage from CI for faster test execution


- **ci**: Make CI resilient to infrastructure failures


- **ci**: Isolate git operations and increase timeouts


- Fallback to tree-sitter-language-pack for ABI compatibility + CI fixes



### 🔧 Maintenance

- Bump version to 2.2.1



## [2.2.0] - 2026-01-02

### ✨ Features

- **roadmap**: Add Phase 20 for PyPI install fix (#51)


- **P20-SL-DEPS**: Add tree-sitter-language-pack dependency


- **P20-SL-REGISTRY**: Add language pack integration for fallback language loading


- **P20-SL-ERRORS**: Improve error messages with actionable guidance



### 🐛 Bug Fixes

- **settings**: Correct tool name casing for Claude Code validation



### 🔧 Maintenance

- Add ai-dev-kit plugin assets (v3)


- **P20-SL-DEPS**: Scaffold test file for dependency validation


- **P20-SL-DEPS**: Update uv.lock for tree-sitter-language-pack


- Ignore phase execution artifacts


- Release 2.2.0



### 🧪 Testing

- **P20-SL-VERIFY**: Add fresh install verification tests



## [2.1.0] - 2026-01-02

### ✨ Features

- **export**: Add SemanticGraphBundle export format for semantic-lens



### 🔧 Maintenance

- Prepare release 2.1.0



## [2.0.4] - 2025-12-27

### ✨ Features

- REQ-TSC-008 - reconcile dependencies vs references for REFERENCES edges


- **types**: Add content-insensitive definition_id for REQ-TSC-011



### 🔧 Maintenance

- Prepare release 2.0.4



## [2.0.3] - 2025-11-28

### 🐛 Bug Fixes

- Add missing ConfigurationError class to exceptions.py



## [2.0.2] - 2025-11-28

### 🐛 Bug Fixes

- **ci**: Fix PyPI publishing workflow


- **ci**: Add contents:read permission and make artifact download optional


- **ci**: Remove submodules:recursive from checkout (stale submodule refs)


- **ci**: Install package before building and remove grammar fetch steps


- Make toml import optional to fix ImportError in v2.0.1



### 📚 Documentation

- Add migration guide for v2.0.0 → v2.0.1


- Update README.md version references to 2.0.1



## [2.0.1] - 2025-11-27

### ✨ Features

- Implement V3 consistency completion (JSON/decode/graph rationalization)


- Add CLI setup command for grammar management



### 🐛 Bug Fixes

- Implement Phase 1 critical fixes from code review


- Implement Phase 2 high-priority fixes from code review


- Implement Phase 3 medium-priority fixes from code review


- Implement Phase 4 low-priority improvements from code review


- Update dependency version constraints (Phase 5)


- Implement v4 pre-production finalization (safe decode & JSON consistency)



### 📚 Documentation

- Add comprehensive code review report



### 🔧 Maintenance

- Bump version to 2.0.1 for PyPI release



## [2.0.0] - 2025-08-20

### ✨ Features

- **cli**: Enhance grammar management CLI with complete Phase 1.8 functionality



### 📚 Documentation

- Update CHANGELOG.md and README.md for production release 1.0.9; add PyPI installation instructions and no-local-builds feature


- Comprehensive update for production release; update installation instructions, CLI commands, and remove development references



## [1.0.9] - 2025-08-15

### 🐛 Bug Fixes

- Dynamic version from package metadata; graceful graphviz handling in CLI debug commands



## [1.0.8] - 2025-08-15

### 🐛 Bug Fixes

- **cli**: Make debug commands truly optional; graceful handling of missing graphviz



## [1.0.7] - 2025-08-15

### 🔧 CI/CD

- **wheels**: Package prebuilt grammars; set packaged build dir; cibuildwheel env; version 1.0.7


- **wheels**: Ensure tree_sitter present in build env before building grammars



### 🔧 Maintenance

- **gitignore**: Ignore env files; remove committed env files



## [1.0.6] - 2025-08-14

### ✨ Features

- **core,types,api**: Stable node_id/file_id/symbol_id with parent_route; add xref builder; token claude-3.5; update exporters to prefer node_id; API endpoints for xref/export placeholders; fix streaming + lint; add spec file


- **spec**: Stable IDs + parent_route; streaming parity; pack_hint; GraphCut; Postgres spec exporter + API endpoints; nearest-tests; repo watch; tests and fixes.\n\n- Update CodeChunk model and traversal\n- Streaming walker IDs/routes\n- Token pack_hint\n- GraphCut and nearest-tests\n- Postgres spec exporter and API wiring\n- Watch mode in RepoProcessor\n- Tests: packing_hint; adjust types tests\n- Fix memory pool and fallback regex default\n- Adjust Postgres exporter for copy format files



### 🎨 Style

- Auto-lint chunker/ (black, isort, ruff --fix)



### 🐛 Bug Fixes

- Resolve all G004 logging f-string linting errors


- Additional formatting and import fixes from pre-commit hooks


- Resolve all CI/CD linting issues that prevented clean commits


- Summary of all linting fixes in this session


- Replace f-strings in logging statements with % formatting (G004)


- Resolve merge conflicts in api and internal modules


- Resolve all merge conflicts across the codebase


- Resolve linting errors and modernize codebase


- Resolve linting errors blocking CI/CD pipeline


- Apply linting and formatting fixes to resolve CI/CD issues


- Resolve test failures and add C/Rust support ⚠️ **BREAKING**


- Resolve remaining test failures


- Resolve final test failures



### 📚 Documentation

- Add PyPI publishing guide and update Dockerfile


- Clarify language support in README


- Refresh README with Quick Start, incremental/query/streaming examples, build flags, and API summary


- Add GraphML/Neo4j walkthroughs, zero-config CLI section, and MkDocs config for API docs


- Streamline index (remove phase labels), fix MkDocs nav to use relative filenames


- Add CLI reference, fix configuration link, clean nav warnings


- Add Configuration and CLI Reference to nav



### 🔧 CI/CD

- Add PyPI publishing to release workflow


- Update linting configuration for more focused checks


- Update linting configuration to use project defaults


- Update linting configuration for more focused checks


- Add cibuildwheel workflow to ship prebuilt grammars; docs: explain no-local-build option



### 🔧 Maintenance

- Apply linter formatting to test files


- Checkpoint progress across exporters, fallback, plugin mapping, registry, types [skip ci]


- Checkpoint progress; structured export edges, equality semantics, fallback fixes [skip ci]



## [1.0.0] - 2025-07-31

### ✨ Features

- Implement Language Configuration Framework (Phase 2.1) (#6)


- Add plugin architecture for extensible language support (Phase 1.2) (#5)


- Integrate all parallel development features (v2) (#8)


- Complete Phase 6.2 Documentation (#docs) (#9)


- Add Phase 8 interface definitions for parallel development


- Add token counting with tiktoken support (#18)


- Implement chunk hierarchy building and navigation (#19)


- Define Phase 10 interfaces and update documentation


- Add Phase 9 integration tests and Phase 10 setup


- Implement SmartContextProvider for Phase 10 (#27)


- Implement advanced query system for Phase 10 (#28)


- Implement config file processor for INI/TOML/YAML/JSON


- Integrate config file processor for INI/TOML/YAML/JSON


- Implement Markdown processor with structure-aware chunking


- Implement log file processor with multi-format support


- Integrate sliding window system with fallback chunker


- Integrate sliding window fallback system


- Phase 11 integration - 4 of 6 components complete


- Define Phase 12 component contracts for graph and database export


- Phase 12 interfaces and integration tests for Graph & Database Export


- Implement GraphML export for code chunk visualization


- Integrate GraphML export for code visualization


- Integrate Neo4j export with CSV and Cypher formats


- Implement Neo4j export functionality for Phase 12


- Integrate DOT export for Graphviz visualization


- Implement SQLite export with normalized schema and FTS5


- Integrate SQLite export with FTS5 and normalized schema


- Implement PostgreSQL exporter with advanced features


- Integrate PostgreSQL export with JSONB and advanced features


- Implement comprehensive Phase 2.1 config tests


- Define Phase 13 contracts for parallel development


- Implement debug tools for Phase 13


- Implement Development Environment component for Phase 13


- Implement Phase 13 Development Environment & Quality Assurance contracts


- Implement Phase 13 Build System component


- Add build system implementation modules


- Define Phase 13 contracts for parallel development


- Define Phase 14 component contracts and stub implementations


- **phase14**: Implement GrammarDiscoveryService with GitHub API integration


- Integrate Grammar Discovery Service for Phase 14


- **phase14**: Implement GrammarDownloadManager for universal language support


- Integrate Grammar Download Manager for Phase 14


- **registry**: Implement UniversalLanguageRegistry with auto-download capabilities


- Integrate Universal Language Registry for Phase 14


- **phase14**: Implement zero-configuration API for automatic chunking


- Integrate Zero-Config API for Phase 14 - Universal Language Support


- Define Phase 15 contracts and stub implementations


- Implement DeveloperToolingImpl for Phase 15


- Implement CI/CD pipeline component for Phase 15


- **debug**: Implement Debug & Visualization Tools contracts


- Implement BuildSystemImpl and PlatformSupportImpl for Phase 15


- Implement distribution component for Phase 15


- **contracts**: Add Phase 19 contracts for language expansion


- Implement GrammarManager for Phase 19


- **languages**: Implement Tier 2 language plugins for Phase 19


- Implement Tier 3 language plugins for Phase 19


- **languages**: Implement Tier 4 language plugins (Assembly/Low-level) for Phase 19


- **phase19**: Implement TemplateGeneratorContract for Template Team


- Prepare for v1.0.0 release - Major refactoring and improvements



### 🎨 Style

- Improve code formatting in workflow validator



### 🐛 Bug Fixes

- Fix Phase 10 interface imports and add integration status


- Resolve merge conflicts for Markdown processor integration


- Resolve merge conflicts for log processor integration


- Update DOT exporter for CodeChunk compatibility


- Update DOT exporter test to check for shape instead of text


- Update Phase 11 tests for compatibility with Phase 12


- Update test_config_advanced_scenarios.py to fix all failing tests


- Update debug tools for improved reliability and test coverage


- Update build system tests for cross-platform compatibility


- Remove .gitmodules file causing CI failures


- Resolve type annotation and test issues in Phase 14 contracts


- Add linting suppressions for type annotation compatibility


- Phase 3 and 4 - Fix PTH123 path operations and BLE001 blind except errors


- Fix majority of linting errors for CI/CD pipeline


- Reduce linting errors from 5200+ to 1208


- Further reduce linting errors from 1176 to 799


- Resolve all syntax errors in codebase


- Phase 2/3 linting fixes - PERF401, PTH123, SIM102, B904


- Phase 3 - Additional PERF401 fixes


- Phase 3 - More linting fixes


- Phase 3 - Fixed more PERF401 errors in multi_language.py


- Phase 3/4 - Mixed linting fixes


- Critical bug fixes - circular imports and syntax errors


- Summary of all linting fixes in this session



### 📚 Documentation

- Add Phase 10 status report


- Add Neo4j export implementation summary


- Add comprehensive implementation summary for PostgreSQL exporter


- Update ROADMAP.md for Phase 12 completion


- Update documentation for Phase 11 and 12 completion


- Update roadmap for phase 13 progress


- Update documentation to reflect Phase 15 completion


- Update CHANGELOG for v1.0.0 release



### 🔧 Maintenance

- Ignore __pycache__ directories



### 🧪 Testing

- Add comprehensive test for PostgreSQL advanced features



---
