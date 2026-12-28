# Chunk identity

Each extracted chunk has four related identifiers with separate roles:

| Field | Role | Seed or linkage |
| --- | --- | --- |
| `definition_id` | Content-insensitive structural identity for a named definition. | `sha1("def:" + file_path + "|" + language + "|" + qualified_route)` |
| `node_id` | Content-addressed occurrence identity used by graph nodes and id-keyed chunk maps. | `sha1(file_path + "|" + language + "|" + qualified_route + "|" + byte_start + "|" + content_hash)` |
| `chunk_id` | Back-compatible chunk-map key. | Always aliases `node_id`; both are 40-character SHA-1 values. |
| `parent_chunk_id` | Parent-child linkage. | The parent chunk's `chunk_id`. |

`content_hash` is the first 16 hex digits of the SHA-1 of the content in UTF-8.
`qualified_route` includes definition names and is joined with `/`, such as
`class_definition:First/function_definition:__init__`. A definition without a
name gets `<node_type>:anon@<line>`, so its `definition_id` changes with its
line. The byte offset keeps otherwise identical anonymous siblings distinct in
`node_id`; on one line they share a `definition_id`. Changing content, moving a
chunk, or inserting text before it produces a new occurrence ID; a repeated
chunking run of unchanged source produces the same ID.

Incremental diffs match named definitions by `definition_id`, so a body-only
edit is a `MODIFIED` change rather than a delete-and-add pair. Chunks that share
a `definition_id` within a file, such as Java overloads, are matched by
`chunk_id` instead, so an edited one is a delete-and-add pair. Graph/export
maps use `chunk_id`/`node_id` (the same namespace). Boundary symbol indexes
also prefer the emitted `definition_id` contract when it is available.

In versions after 9.0.0, Lua gives a `function_declaration` chunk for each named
function, local functions and names such as `M.f` and `M:m` included. Function
expressions (`function_definition`) inside a named function now have it as their
parent, so their routes and IDs change. Other Lua chunks keep their IDs. Chunk Lua
files again when you upgrade.

## C and C++

In versions after 9.0.0, C and C++ functions have their name in `qualified_route`.
Before, most of them had their line, so their `definition_id` changed with it. Chunk C
and C++ files again when you upgrade.

| Code | Segment |
| --- | --- |
| `char *f(void) {`, `int A::f() {` | `function_definition:f`, `method_declaration:f` |
| Destructor, operator, conversion | `~A`, `operator==`, `operator bool` |
| `TEST(Suite, name) {`, `int FN(name)(int a) {` | The macro call: `TEST(Suite, name)`, `FN(name)` |
| Template | `template_declaration:anon@f`, with the name of what it declares |
| Typedef, member that only declares a nested class | `type_definition:anon@T`, `field_declaration:anon@B` |
| Unnamed namespace | `namespace_definition:anon@` |

`anon@` means that the chunk is no symbol of its own: `W.f` stays the
`qualified_name` of the method `f` in the class template `W`. Overloads, and
functions of one name in different `#if` branches or classes (`A::f` and `B::f`),
can share a `definition_id`; their `chunk_id` differs. A member declaration such as
`int a, f();` is one chunk and has the name of its first function. The spaces
and comments in the code do not change a name: `operator ==` is `operator==`. Members
that are arrays of data, unnamed structs, unions and enums, and functions that the
grammar cannot read still have their line. Without
macros, `X(void) {` is a function `X` without parameters, and `X(f(void)) {` a function
`f` that returns `X`, unless `f` is a template parameter. They have these names also if
`X` is a macro.

## PostgreSQL

In versions after 8.0.0, the language `postgres` turns a file into a flat list
with one chunk for each statement, in file order and without parents. The
semicolon is not part of the chunk. A routine body stays in the chunk of its
statement.

| Statement | `node_type` | Name in `qualified_route` |
| --- | --- | --- |
| `CREATE FUNCTION`, `CREATE PROCEDURE` | `create_function_statement`, `create_procedure_statement` | `app.f(integer, text)`, with the types of the input arguments |
| `CREATE TRIGGER`, `CREATE POLICY` | `create_trigger_statement`, `create_policy_statement` | `name ON app.orders`, because the name is unique only for its table |
| `CREATE` of a table, view, materialized view, type, domain or index | `create_<kind>_statement` | `app.orders` |
| `DO` block | `do_statement` | `anon@<line>` |
| Any other statement, or an index without a name | `statement`, `create_index_statement` | `anon@<line>` |

Names and types are copied as written. `integer` and `int`, or `App.F` and
`app.f`, therefore give different IDs. If a file defines the same function twice
with `CREATE OR REPLACE`, both chunks have one `definition_id` and different
`chunk_id` values.

Offsets are those of the original bytes, also if the file is not valid UTF-8. In
the content, invalid bytes become U+FFFD. Token-limited chunking splits a
statement that is over the limit, but not if U+FFFD is in it. It returns such a
statement whole, with `token_limit_exceeded` in its metadata.

Comments, `psql` commands, the data lines of `COPY ... FROM stdin` and text that
the grammar cannot read get no chunk of their own. A chunk holds all text from the
start to the end of its statement, so it can include some of these. If a
`CREATE SCHEMA` creates objects of the kinds in the table, those objects are
chunks and the rest of the statement is not. Otherwise it is one `statement`.

A file without a readable statement gives an empty list, not an error.
`ZeroConfigAPI` returns the lines of such a file as plain text instead, unless it
is blank or has a NUL byte.

## Raw file newlines and the 6.0.0 migration

For valid UTF-8 files, regular `chunk_file` parsing preserves LF and CRLF bytes
instead of translating CRLF to LF. Byte spans and chunk content refer to that
source byte sequence. The existing identity algorithms are unchanged; LF chunk
identities remain unchanged. Previously normalized CRLF content and offsets
produce corrected occurrence IDs in 6.0.0. R Markdown snippet pseudo paths also
include source string offsets: CRLF preservation can change those paths and
their path-based structural IDs, including `definition_id`. Rechunk CRLF sources
and rebuild ID-based joins and parent links (treesitter-chunker#464).

Lone CR bytes are also preserved. Since 7.0.0, for Python, the regular
(`chunk_file`, `chunk_text`), streaming (`chunk_file_streaming`) and VFS
streaming (`VFSChunker.chunk_file(..., streaming=True)`, used automatically for
files over 10 MiB) entries parse a copy in which each lone CR (a CR not followed
by LF) is replaced with LF, because the pinned grammar does not treat a lone CR
as a line ending and Tree-sitter counts rows by LF (treesitter-chunker#471). The
copy is made only when a lone CR is present. The replacement is one byte for one
byte, so byte offsets map to the raw file unchanged: byte spans and chunk
content are the physical bytes, including each CR. Reported lines count every
LF, CRLF or lone CR line ending, as Python itself does. That covers chunk lines,
Boundary IR node spans and call-site locations (symbol-graph `calls`
relationships and `call_facts`, and Boundary IR call edges). LF and CRLF files
parse exactly as before. Since 8.0.0, Python complexity metadata uses the same
physical lines for `lines_of_code` and for scanning code in `logical_lines`
(treesitter-chunker#597).

Since 8.0.0, for non-Python files containing a lone CR, the regular, mmap and
VFS streaming chunkers report physical rows for nodes recognized by the existing
parser. LF, CRLF and lone CR each advance the row once, after their final byte.
This preserves grammar behavior, including regular Dockerfile continuation
repair. Chunk endpoints use the start and exclusive end cursors. Call end rows
describe the last included byte. Anonymous route anchors and Julia comment
grouping retain their parser-row semantics. On these files a grouped Julia
definition includes the original bytes between its comment and declaration, so
token-split parts span the same physical rows as their parent. Synthetic Svelte
template-control and reactive chunks report the source line that produced them.
Their legacy identity byte offsets can point earlier on mixed endings or after a
multibyte script tag.

Raw spans can end between CR and LF when the parser includes CR in a token, such
as a Python comment. Source slicing retains those exact bytes.

An explicit `identity_path` still determines regular chunk identities independently
of the physical read path. Regular file input outside BAML and PostgreSQL retains replacement
decoding, which is lossy and does not promise raw-byte roundtrips. BAML decoding
remains strict. Language-specific transformations, such as R Markdown extraction,
and regular/streaming selection differences are separate contracts; this change
does not establish global API parity. CLI stdin retains text-stream newline
handling and is not certified as raw-byte-equivalent to file input.

The SQLite parallel directory cache includes the installed package version in
its extraction identity. Refresh that cache or use `use_cache=False` when
upgrading between development builds with the same version.

## Token-limited files, standard VFS and repository readers

Since 8.0.0, these entries preserve LF, CRLF and lone CR
(treesitter-chunker#758). For valid UTF-8, a contiguous source-backed chunk's
half-open byte range slices back to its content. For an unsplit named definition
selected with the same path and route, the occurrence ID and parent link agree
with regular extraction. Rechunk previously translated files and rebuild their
occurrence-ID joins and parent links. Named structural IDs still depend on path
and route. On CR-only input, a language's raw grammar can also select different
declarations.

- Token splitting of oversized functions preserves the original line endings
  between parts. Joining the parts in order reproduces the function body,
  including its declaration and indentation. The `definition_id` and
  `qualified_route` of a part are empty. Its `parent_chunk_id` is the ID of the
  unsplit chunk, which is not in the result.
- Token-limited files replace invalid UTF-8 outside BAML and PostgreSQL. Offsets then refer
  to the decoded text re-encoded as UTF-8. BAML uses strict UTF-8.
- Standard VFS chunking obtains bytes from the backend and strictly decodes
  UTF-8, except for PostgreSQL. Custom backends supply source via the binary read. A text-only read
  override no longer transforms chunk input. On systems with a non-UTF-8
  locale, local files previously accepted in the locale encoding may now
  raise `UnicodeDecodeError`.
- Repository batch and iterator reads use UTF-8 first, then the existing
  legacy-encoding fallback outside BAML. Fallback offsets refer to the UTF-8
  representation of decoded text. The default adapter uses the relative POSIX
  path for identity. Custom adapters receive the original terminators through
  their existing two-argument interface and determine their own chunks.
- Watch uses strict UTF-8 and the absolute path for identity. A decode failure
  appears in the delta's errors while other files continue processing.

## Python selection migration for 6.0.0

Regular and streaming extraction select complete named Python lambda expressions
and exclude unnamed keyword leaves. Earlier versions also emitted keyword-only
`lambda` records. Regenerate Python chunk collections and remove those records
from downstream indexes when adopting 6.0.0 (treesitter-chunker#446). The identity
algorithm and IDs of retained chunks for the same source and file path are
unchanged. Regular extraction keeps its existing ignored-subtree rules.
Streaming honors those configured ignored-subtree boundaries too
(treesitter-chunker#466).

The two APIs preserve spans, contents, occurrence IDs, parents and routes for
the same-path Python lambda fixture. This does not certify all languages or
metadata fields. Regular extraction also renames, merges or adds chunks for some
languages, and streaming repeats only a part of that. Node types, spans and IDs
can therefore differ for C++, Dart, Haskell, Julia, MATLAB, R, Svelte and Vue: do
not join streaming IDs with regular IDs there. Before 9.0.0 node types and IDs
also differed for
[Scala, Clojure and SQL](#streaming-kinds-for-scala-clojure-and-sql).

## Streaming ignored-subtree migration for 6.0.0

Streaming traversal stops at the language configuration's ignored nodes, as
regular extraction does, in every language. The migration applies to all
configured ignores, including Elixir strings and Kotlin string literals.
Python strings and JavaScript/TypeScript template strings are representative
examples: they do not contribute nested lambda or arrow-expression chunks.
Their enclosing function or variable chunks still retain the full source text,
including the ignored string. Visible expressions outside ignored subtrees keep
their contents, spans, parents, routes and occurrence IDs for unchanged source
at the same path (treesitter-chunker#466).

Earlier streaming output included those nested expressions. Regenerate affected
streaming and VFS collections in every affected language and remove their extra
records from downstream indexes when adopting 6.0.0. Real fixture contracts
compare the declared tuples in both metadata modes for Python, JavaScript and
TypeScript; they do not certify every grammar, all metadata fields or
language-specific span transformations. Release 6.0.0 does not invalidate
existing cached payloads: use `use_cache=False` with its parallel helpers. Since
7.0.0, the cache keeps regular and streaming chunks apart and does not read
entries of earlier releases (treesitter-chunker#358).

## Streaming kinds for Scala, Clojure and SQL

`chunk_file_streaming`, VFS streaming (including files over 10 MiB) and
`ParallelChunker(use_streaming=True)` classify Scala, Clojure and SQL chunks as
regular chunking does (treesitter-chunker#815). Earlier streaming output used
the grammar's own node kinds:

| Language | Source | Earlier streaming kind | Kind in both modes now |
| --- | --- | --- | --- |
| Scala | function inside a class, trait, object or template body | `function_definition` | `method_definition` |
| Scala | `case class` | `class_definition` | `case_class_definition` |
| Clojure | list led by `defn`, `defn-`, `def`, `defmacro`, `defprotocol`, `deftype`, `defrecord`, `defmulti`, `defmethod`, `defonce` or `defstruct` | `list_lit` | the leading symbol, such as `defn` |
| SQL | `SELECT`, `INSERT`, `UPDATE` and `DELETE` | `select`, `insert`, `update`, `delete` | `select_statement`, `insert_statement`, `update_statement`, `delete_statement` |
| SQL | `CREATE` statements | `create_table`, `create_view` and other `create_` kinds | `create_table_statement`, `create_view_statement` and so on |
| SQL | rejected text containing `create procedure` or `create function` | `ERROR` | `create_procedure_statement`, `create_function_statement` |

This change is for 9.0.0. Streaming output in 8.x keeps the earlier kinds and
IDs. Apply the following when adopting 9.0.0.

Relabelled chunks get new kinds. Their routes, definition IDs and occurrence IDs
change, as do those of their descendants. Children of chunks whose IDs change
get updated parent links. With retrieval metadata enabled, a changed normalized
kind also updates `metadata["kind"]` and `metadata["semantic_text"]`. Rechunk
affected streamed Scala, Clojure and SQL collections and refresh stored
retrieval records. Spans, content, lines and regular output are preserved.

Real-parser fixtures in `tests/test_streaming_languages.py` compare complete
records from the three streaming entry points with regular chunking at the same
identity path, with metadata disabled. Other language-specific differences
are described in
[Streaming Large Files](performance-guide.md#streaming-large-files) and in the
[traceability matrix](development/traceability-matrix.md#confirmed-streaming-differences).
