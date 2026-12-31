# Interface Boundary Specification

This document is the canonical implementation-facing Boundary IR contract for
`treesitter-chunker`. Current syntax-only output uses `schema_version == "3.0"`,
and opt-in semantic output uses `"3.1"`. The 3.x boundary makes canonical
definition-derived occurrence IDs authoritative across symbol graphs and
Boundary IR relationship ownership. Consumers of earlier documents must
re-extract, re-index, and rebuild ID-based joins and incremental caches.

The repository already implements additional Boundary IR capabilities beyond the
original Phase 0 boundary. Those later contracts remain documented here only as
clearly labeled additive downstream extensions. They are not prerequisites for
completing `SCHEMA`.

## Scope

Phase 0 owns the base data contract for:

- the required top-level Boundary IR object keys;
- stable node identity precedence;
- canonical JSON serialization rules; and
- backward-compatibility policy for downstream consumers.

Boundary IR is a deterministic, language-neutral representation of source
inputs, file records, structural code nodes, relationships, diagnostics,
metrics, and run metadata. The Phase 0 baseline is intentionally syntax-first
and policy-neutral.

## Non-goals

Phase 0 does not require this repository to introduce:

- new adapter behavior;
- relationship-resolution runtime changes;
- observability runtime changes;
- incremental recomputation changes;
- semantic resolver integrations; or
- ownership, authorization, or policy enforcement workflows.

Those concerns live in downstream phases or in external orchestrators.

## Phase 0 Baseline

The current syntax-only Boundary IR schema version is `3.0`. Its live constant
is `BOUNDARY_IR_SCHEMA_VERSION` in `chunker.boundary`. The original Phase 0
key and identity vocabulary remains applicable across the 3.x migration.

Consumers import from `chunker.boundary` only. It also has
`load_boundary_ir_schema()`, which returns the JSON Schema. Its submodules, some of
which this document names, are internal.

The Phase 0 top-level Boundary IR object keys are frozen as:

- `schema_version`
- `source`
- `files`
- `nodes`
- `edges`
- `diagnostics`
- `metrics`
- `run`

These keys match the live `TOP_LEVEL_KEYS` constant in
`chunker.boundary.types`.

`source` identifies the input repository or source root. `files`, `nodes`,
`edges`, and `diagnostics` are arrays. `metrics` and `run` are objects.

File records use status `parsed`, `skipped`, or `error`. An unmapped file given as
the input path is `skipped`; its unknown `language` and `parser` values are null. For
a directory, unmapped files and files below an excluded directory have no file
record. Parsed and error records require a string `language`, and a supplied
`parser` must be a string. Null metadata is allowed only for skipped files.
Node languages remain strings.

The directory name filter applies below the selected root. Boundary IR skips
`archive`, `build` and `dist` by default. Pass `include_dirs=("build", "dist")`
to the Python API or repeat `--include-dir` on the CLI to scan directories with
those exact names. Other names and paths are invalid. Exclusions for directories
such as `.git` and `node_modules` still apply, even inside an included directory.
Included files use their normal root-relative paths and IDs, and the Python
and JS/TS call resolvers use the same selection. The optional
`run.options.include_dirs` array records the sorted, distinct requested names.
Incremental cache keys include this array when present.

## Identity Precedence

Stable node identity precedence is frozen exactly as:

1. `definition_id`
2. `module + qualified_name`
3. `node_id`

The selected source must be recorded in `node.identity.source` as
`definition_id`, `module + qualified_name`, or `node_id`.

When `definition_id` is available, `node.id` uses it. When it is absent and
`module + qualified_name` is available, `node.id` uses that composed value.
When multiple chunks select the same base identity, the first keeps the base as
its ID and the later ones add stable `#1`, `#2`, and later suffixes in extraction
order, with the base in `node.identity.disambiguated_from`.
Occurrences are counted across all extracted chunks before symbol-graph kind
filtering. Exact occurrence IDs are indexed before qualified-name and symbol
aliases, so aliases cannot steal exact graph or Boundary edge ownership.
When neither structural identity is available, `node.id` falls back to
`node_id`.

This matches the live identity-selection behavior in
`chunker.boundary.identity.select_node_identity()`.

All three identity sources — `definition_id`, `module + qualified_name`, and
`node_id` — are **Tier-2 occurrence fingerprints** (deterministic hashes of
content and/or location, or the text `<module>:<qualified_name>`), **not**
refactor-stable Tier-1 logical identities. They
change on rename, move, or file-path change, so they identify a snapshot
occurrence, not a durable logical entity. Rename/move continuity (Tier-1) is owned
by the consuming orchestrator, not by Boundary IR. See
`docs/agent-interface-readiness.md` ("Identity model: precedence and
occurrence-vs-logical") for the full model.

## Canonical JSON

Canonical JSON for the Phase 0 baseline is frozen as:

- UTF-8 encoding, with non-ASCII characters written as JSON `\uXXXX` escapes.
- Lexicographic object-key ordering at every object level.
- Deterministic ordering for the four top-level arrays (`files`, `nodes`,
  `edges`, `diagnostics`) and for the explicit set-semantic nested-list
  allow-list below; all other lists preserve insertion order.
- Compact separators equivalent to `,` and `:` with no extra whitespace.
- Exactly one trailing newline for file output.

The canonical ordering rules are:

- `files` sort by `path`, then `id`.
- `nodes` sort by `id`, then `path`, then `span.start_line`.
- `edges` sort by `source`, then `target`, then `type`, then `id`.
- `diagnostics` sort by `path`, then `location.start_line`, then `code`, then
  `id`.

Beyond the four top-level arrays above, exactly three nested **lists** are
declared set-semantic and are sorted (lexicographically, by their string
elements) at construction time. This is the complete, frozen allow-list of
order-insensitive lists:

- `edges[].candidates`
- `nodes[].relationships`
- `files[].diagnostics`

In addition, `metrics.failure_buckets` is an object (a `code -> count` map), not
a list; its keys are emitted in sorted order at construction and are also
normalized by the lexicographic object-key ordering rule above, so its byte
representation is independent of insertion order.

**Every other list preserves insertion order.** Reordering any non-allow-listed
list (for example `params`, `metadata.imports`, `metadata.dependencies`,
`metadata.exports`) is a different logical value and MUST change the canonical
bytes. The serializer never content-sniffs a list to decide whether to sort it:
the only authorized list reorders are the four top-level array sorts and the
three set-semantic nested-list sorts named above.

This matches the live serializer contract in
`chunker.boundary.serialization.dumps_boundary_ir()` and
`canonicalize_boundary_ir()`, which applies the four top-level array sorts and
the three set-semantic nested-list sorts and otherwise preserves insertion order
via `_canonicalize_value`.

## Compatibility

The top-level `schema_version` field is required. Syntax-only output must use
`"3.0"`; explicit semantic enrichment uses `"3.1"`. The current published JSON
Schema rejects earlier documents. This major-version migration changes graph
keys, relationship endpoints and canonical bytes; consumers must re-extract and
re-index old documents.

Compatibility policy is frozen as:

- additive-compatible changes stay within the current major version;
- breaking changes require a major version bump; and
- downstream consumers may reject unknown major versions.

Examples of additive-compatible changes include new optional fields, new
diagnostic codes, or new deterministic metadata keys that consumers may ignore.
Examples of breaking changes include removing a required field, renaming a
frozen key, changing canonical ordering, or changing the meaning of an existing
field.

## Additive Downstream Extensions

The repository already contains implemented contracts beyond the Phase 0 base
contract. They remain valid, but they are additive downstream extensions rather
than `SCHEMA` prerequisites.

### Resolution extension

Relationship-resolution status values (`resolved`, `ambiguous`,
`unresolved`) and strict/permissive mode semantics are downstream of the Phase 0
baseline. They extend the frozen top-level schema rather than redefining it.

For call edges, see [What a resolved call means](call-resolution.md#what-a-resolved-call-means).

Imports and dependencies remain deduplicated by source, target, relationship
type and normalized reference. Calls instead preserve every recognized syntax
site. The public symbol graph exposes resolution-independent `call_facts`; each
fact contains its canonical caller and file, the text of the callee as defined in
[Calls](metadata-extraction.md#calls), full-call and callee half-open UTF-8 byte
spans, actual 1-based line bounds, call kind and deterministic full-SHA-1 `call:` ID.
The text is the exact source slice of the callee span, except where
[Calls](metadata-extraction.md#calls) leaves out the C++ keyword `template`: for
`o.template h<int>(1)`, the span covers `o.template h` and the text is `o.h`. Identical calls at different sites and calls
whose heuristic target is their own source both survive. The resolved target and
candidate set annotate a fact but do not participate in its identity.

Byte offsets and exact slices refer to the UTF-8 buffer parsed by core
extraction. For valid UTF-8 input this is the original file buffer, with line
endings preserved. If malformed UTF-8 triggers core replacement decoding, the
offsets and slices refer to the replacement-decoded UTF-8 buffer; they must not
be applied to the original undecodable bytes.

Each syntax `calls` Boundary edge reuses the raw fact ID as both `id` and
`call_site_id`, preserves the exact reference and location, and carries the
canonical source path in both top-level `file` and `metadata.file`. These fields
are required only for syntax call edges; non-call syntax edges and semantic call
edges keep their existing shapes. Default resolution uses heuristic bare-name matching. Python and
JS/TS member calls and dependency reads require a proven receiver. Supported
Python module chains and direct class methods, and relative ES namespace
members, can select their declaration even when another file defines the same
name. The owner's other read occurrences may independently supply a dependency.
A bare name can only mean a declaration in the same language, or in a related one:
JavaScript, TypeScript and TSX are one group, and C and C++ are another.
An import statement always has empty candidates and its literal reference as
target. A call or dependency qualified with `.`, `::` or `->` in a language
without a qualifier resolver has empty candidates and its original reference
as its unresolved target. The call
syntax guard preserves unsupported or complex expressions as raw unresolved
sites. Site IDs and byte anchors identify the same observations across modes.

Re-extract stored documents after upgrading. A changed non-call target changes
the edge ID and node membership. A formerly self-suppressed relationship can
become visible. Baseline syntax provenance covers receiver proofs and bare
guesses. The internal flag equals resolved status and cannot distinguish an
external receiver from an unknown one.

In Python and JavaScript/TypeScript, the outer call of a callable-return
expression is its own syntax `calls` fact (treesitter-chunker#516,
treesitter-chunker#602). This covers `getattr(obj, 'audit')()`,
`f()()()` (one fact per call level), and parenthesized calls such as
`(f())()`. JavaScript/TypeScript examples include `obj.make()()` and
`f()?.()`. The outer site's `reference` preserves the inner expression's
exact source bytes, with any parentheses or comments. `location` spans the
whole outer call. In the symbol-graph output (`calls` relationships and
`call_facts`), `callee_byte_start` and `callee_byte_end` span the callee
expression; Boundary IR `calls` edges carry `location` but not the callee byte
fields. It has its own `call:` site ID, owner and lines. The fact is always
unresolved: the guard above gives it no candidates, so it never binds a local
definition through an incidental name. The inner call's fact is unchanged,
including its ID. Consumers must recapture graph/IR outputs and the derived
counts, memberships, aggregates and digests, because one `calls` edge is added
per outer site. Other complex callees are not emitted as outer sites, for
example subscript callees (`h['a']()`), parenthesized `await` or conditional
expressions (`(await f())()`, `(a() if c else b())()`), and their JavaScript
equivalents. A name in parentheses, as in `(f)()`, is a call of `f`.

Per-site calls can increase edge counts, node memberships, clustering weights
and dependency aggregates. Regenerate affected graph/IR outputs and their
derived aggregates for 6.0.0. Incremental caches persist the raw facts and
reassemble resolution annotations on each run, so adding an unrelated callee
definition can change resolution without changing call-site IDs.

### Owners of calls and the node of a file

Every call that Chunker reads has an owner: the `source` of its edge, or `from` in the
symbol graph. It is the first of these that contains the whole call:

1. a function, method or constructor. If there are several, the innermost one;
2. a class or another declaration of a type, or a namespace. The innermost one;
3. another chunk, such as the variable in `const A = make(1)`, a Rust `static` or
   `const`, a Go `var` declaration or a TypeScript `export` statement. The innermost one;
4. the file itself.

A decorator, and a call in it, belongs to:

| Decorator of | Python | JavaScript | TypeScript |
| --- | --- | --- | --- |
| a function | the function | | |
| a method or accessor | the method | the method | the class |
| a field | | the class | the class |
| a parameter | | | the method |
| a class | the class | the class | the class |
| a class, before `export` | | the `export` statement | the `export` statement |
| a class expression, `const A = @make class {}` | | the variable | the variable |

In JavaScript and TypeScript, if the class is inside a function or method, that function
owns what the table gives to the class or the variable. In a TypeScript namespace, the
namespace owns what the table gives to the `export` statement or the variable. In Python,
a class inside a function still owns its own decorators.

The owner says where the call is in the source, not when it runs: a class owns the calls
in the default values of its fields.

For the last case, Boundary IR and `symbol_lookup` of the symbol graph have one node for
the file, whether it owns a call or not. It exists for every file with status `parsed`
that has code, in the languages whose calls are read: Python, JavaScript, TypeScript,
TSX, C, C++, Rust and Go. A file that is empty, or has only comments or a `#!` line, has
no such node.

| Field | Value |
| --- | --- |
| `kind` | `module`, as for a namespace |
| `symbol` (`name` in `symbol_lookup`), `qualified_name` | `<module>`. No declaration has this name, so test this field to find the node |
| `id`, `definition_id` | Depend only on the path and the language. They stay the same when the content changes |
| `node_id` | Changes with the content, as for every node |
| `span` | The whole file |
| `parent` | `null`. The node is also not the parent of others |
| `signature` | Empty |
| `metadata` | Empty. The text of the file is only in the nodes of its chunks |

`chunk_file` does not return this node, because it is not a chunk.

The owners of cases 3 and 4 are in `symbol_lookup` too, but they are never the target or
a candidate of an edge. They are also not in `symbols`, and `find_symbols` does not
return them. If such an owner has no name, `name` is empty in `symbol_lookup` and
`symbol` is `null` in Boundary IR.

The following calls have no edge:

- calls in other languages than those above, except the calls of functions in
  [PostgreSQL](#postgresql-extension);
- in JavaScript and TypeScript, JSX elements such as `<Button />`: React decides later
  whether to call the component;
- in Rust and Go, struct literals such as `Point { x: 1 }`, which call nothing;
- in Rust, calls in the arguments of macros that are not in the
  [list of macros](metadata-extraction.md#calls);
- in Go, `F[a](1)` if the file does not show that it is a call of a function `F`. The
  [forms of calls](metadata-extraction.md#calls) say when it does, and which conversions
  to a type look like a call and have an edge;
- calls whose callee does not end in a name, such as `handlers[0]()` or
  `(first or second)()`. The [forms of calls](metadata-extraction.md#calls) list some
  exceptions, such as `(*pointer)()` in C;
- in JavaScript and TypeScript, `import("./file.js")`, which loads a module.

In a file that is nested several hundred levels deep, calls outside functions and classes
can be missing, and in JavaScript and TypeScript also those in functions.

### Call resolution extension (experimental)

Qualified module members proved by the shared resolver carry baseline provenance. Older captures can identify the same endpoint with the opt-in `t2.namespace` rule.

For a guide to the modes, test scoping and known limits, see
[Call resolution](call-resolution.md).

`call_resolution` is an opt-in, experimental option on `extract_symbol_graph`,
`extract_boundary_ir` and the `python -m chunker.cli symbols extract` and
`treesitter-chunker boundary` commands (`--call-resolution`), orthogonal to `resolution_mode`
(treesitter-chunker#682). `"name"`, the default, is the heuristic above, and
its output, cache keys and cache records are byte-identical to runs that omit
the option. Unknown values raise `ValueError`; the commands exit with status 2.

With `"structural"`, a per-file scope pass narrows syntax `calls` edges that are
`ambiguous` today, when the caller's file is Python, JavaScript, TypeScript or
TSX and the callee is a bare identifier. The rules only remove candidates and
never empty the set, so an ambiguous edge keeps two or more candidates, all from
today's set. An edge becomes `resolved` only when its one remaining candidate is
proven by a lexical binding; filtering by symbol kind (`t1.kind`) never resolves an
edge by itself. (The filter by language, `t1.family`, no longer applies to files: other
languages are never candidates.) Resolved, unresolved and
member-call edges are never changed. Currently `"structural"` proves
bindings for JavaScript, TypeScript and TSX callers (`t1.lexical`;
`t1.ts_overload` for a TS overload set; `t1.js_hoist` for the last of two or
more plain-JavaScript function declarations in one function body or script
top level, unless a block-level declaration, an expression binding or a write
of the name exists there). A script-goal top level proves a binding only when
no other file of the run may declare that name as a global (an HTML, XML or PHP
file, or a JS/TS file the parser cannot read cleanly, counts as declaring every
name); this holds within
the run only, so scripts outside it and global writes no syntactic rule sees
are not tracked. A lookup through a merged TS namespace body proves nothing.
For Python callers it proves bindings through the LEGB scope chain
(`t1.lexical`): a single unconditional, undecorated `def` or `class`. Python
redefinitions narrow to their group and never resolve; module-scope and
class-body lookups in a file that may bind names at run time (`exec`,
`globals`, `sys.modules` and the like) or has a star import prove nothing, as
do module-level definitions of builtin names (and of the names
`gettext.install()` puts into `builtins`), class-body lookups in a class
with a base or keyword argument, and every lookup in a file that mentions
`f_locals` or runs code from a string, a payload or an annotation (`exec`,
`eval`, `compile`, `breakpoint()`, `cProfile`/`pdb`/`timeit`-style helpers,
`pickle.loads`, `shelve`, `marshal`, `get_type_hints`, string annotations
that call, `__annotations__` writes, `runpy` with `init_globals`, a loader's
`get_code`) or walks the heap (`gc` other than its collector controls and
counters, `get_referents`, `get_referrers` or `get_objects` anywhere). A
`.patch` call on any receiver with a target that is not a constant string,
`.patch` handed on, a constant string exactly `"patch"` in any position, a
name imported as `patch` from any module and applied to such a target, or a
private `unittest.mock` patcher (`_patch`, `_patch_multiple`,
`_patch_object`, `_patch_dict`) or `_get_target` spelled anywhere (any
identifier role or a word of a constant string) makes the file's lookups
prove nothing; monkeypatching from other modules is not tracked.

With `"imports"`, everything `"structural"` does applies, and a JavaScript,
TypeScript or TSX call whose callee a relative ES import binds (`import { t }`,
or a default import) resolves when the
specifier names exactly one file of the run, in TypeScript's candidate order,
and that module's export table leads, within three re-export or `export *`
hops, to one definition its own scope lookup proves (`t2.import`). More than one file variant, a `.d.ts` target, a bare or
non-relative specifier, a star conflict, a cycle, a reassigned export, and
CommonJS reach (a module whose exports object CommonJS code or another file
of the run may write) leave the edge unchanged. Specifiers and quoted names
are compared by their exact string value. A sibling `<stem>.<segment>.<ext>`
(a platform or module suffix such as `svc.ios.ts`) leaves the edge unchanged
unless the segment is on a closed list of names no resolver uses (`test`,
`spec`, `stories`, `types`, …). Some files can rewrite any module's exports
object: a code evaluator, a non-literal `require` or `import()`, a write to
the CommonJS wrapper's `require` (including a destructuring element, default
or `for…of`/`for…in` head, which declares nothing), `createRequire`,
`mainModule`, `getBuiltinModule` or an import of `module`, the CommonJS
`module` object handed on, a stack-introspection trigger, a `with` statement,
or an unparsed JS/TS file. Stack-introspection triggers include the global
`Error.prepareStackTrace` hook, identifier tokens spelled `caller` or
`getFunction` in any role, cooked string or template tokens equal to either
name, and regular-expression patterns containing either name. Variable and
parameter names count too, because a function's inferred `.name` and export
keys expose them. JSX text containing either name, and JSX attribute strings
equal to either name, match after HTML character references are decoded.

Node loads of `vm`, `repl`, `inspector`, and `inspector/promises` are
evaluator causes. A `process` identifier or property name, a cooked string
or template token equal to `process`, JSX text containing `process` or an
attribute value equal to it after entity decoding, or a regular-expression
pattern containing `process` is a module-system cause. This includes lexical
bindings, since anonymous functions and classes can infer their runtime name
from the binding. An unbound `process` identifier is exempt as an operand of
`typeof`, of `===` or `!==`, of `==` or `!=` against a `null` literal (other
loose comparisons call an inherited `valueOf` or `toString` on `process`),
as the left operand of `&&`, or as the receiver of a plain or optional dot
access to `argv`, `cwd`, `env`, `exit`, `on`, `once`, `platform`, or `send`.
`on` and `once` return `process` and call each listener with `this` set to
`process`, so they are exempt only in a call statement whose result is
discarded and whose listeners are all arrow functions. A write to any of
these members (assignment, compound or logical assignment, `++`/`--`,
`delete`, a `for…in`/`for…of` head, or a destructuring target) is a cause,
since a method installed there runs with `this` set to `process`.
Constructor access and dynamic indexing through these members can still
disable Tier 2. A load of `process` or `node:process` is a module-system
cause unless it is a static `import` whose bound names are used only in these
closed positions, in a file where no scope binds `require` (a CommonJS emit
calls the program-scope `require` with the specifier). A default or namespace
binding named `process` is not exempt: `import process from "node:process"`
is a cause, while `import proc from "node:process"` can be exempt. A `require` call or
`import … = require(…)` of either specifier is always a cause: in an ES
module a free `require` is a lookup on the global object, which another file
can set. The exempt members are safe unless a built-in prototype is patched:
`send` (outside an IPC child), `on`, `once` and `exit` reach `process` through
inherited lookups on `Object.prototype` or `EventEmitter.prototype`, which
Node's own code also performs with no `process` token, and with
`esModuleInterop` the emitted `this.__importDefault` helper lookup falls
through to `Object.prototype` and receives the static import's `process`
(plan risk R12).

A production cause is logged and applies to callers throughout the run.
In JS/TS, a sole applicable `module-system` cause allows an ordinary named
value import to prove its declaration for a bare call with the same name.
Each hop must select a unique implementation. An unreadable static dependency,
a URL-unstable dependency path in scope, uncertain file identity or a CommonJS
taint still withholds the proof. Other import forms keep the veto. Three uses are exempt by closed lists: an import of only
`builtinModules` or `isBuiltin` from `module`; `const r = createRequire(…)`
used only as `r('<literal>')` (which counts as a `require` of that path) or
`r.resolve('<literal>')`; and a `.constructor` read used only for `.name`, an
equality or `instanceof` comparison, or `typeof`. Such a file in test code (a basename with a `.test.` or `.spec.`
segment, or a `__tests__`, `__mocks__`, `test` or `tests` directory) affects
only calls made from test files. The same scope applies to module writes and
escapes spelled in test code. A test-named file that production code
imports, directly or transitively, counts as production. Every test file counts as
production when a directory symlink lies under the root, or when production
code uses a specifier that cannot be located (a `#` package import, an
absolute path, a `file:` or `data:` URL, a path through a directory that the scan
skips, `import.meta.glob`, or `createRequire` with a base other than the file
itself). A `createRequire` base counts as the
file itself only when it is an unwritten `import.meta.url`/`filename`, or an
unbound and unwritten `__filename` that no file of the run can redefine as a
global. A specifier using the exact spelling of an included directory can
resolve normally. The resolver otherwise treats possible skipped directories
case-insensitively and ignores a trailing dot or space. A path segment in the
8.3 short-name form or containing `:` also makes a target unlocatable. The
resolver strips surrounding whitespace and control characters when checking
URL schemes. `jest.mock`/`vi.mock` of a relative path
(also `doMock`, `jest.setMock` and `jest.unstable_mockModule`) counts as a write
to that module, scoped like any other: from test code it affects only test callers.
A JavaScript or TypeScript file the parser cannot read cleanly (including any
file with a lone carriage return, U+2028, U+2029 or an HTML-like comment,
including a JavaScript `<!--` or `-->` that the parser reads as code, and any
TypeScript file with a `boundary.code_unread` diagnostic, described below)
counts as rewriting any module (scoped like any other cause: test code affects only test
callers unless production code reaches it). For JavaScript and TypeScript
callers, wherever Tier 2 is off import proofs are withheld, but a proven same-file
nested declaration (`t2.nested_local`, below) still resolves.

For Python callers `"imports"` resolves a call bound by `from m import t`
(relative forms and function-local imports included) or a member chain on an
imported module (`m.t()`, `pkg.mod.t()`) when the module name resolves, one
component at a time from the root (a package before a module before a
namespace directory), to exactly one run file, and its module-scope binding
leads within three re-export hops to one definition its own scope lookup
proves (`t2.import` for bare imports; module members resolve like this in every
mode, with baseline syntax provenance). Two or more imports of one name narrow
to their group, and resolve only when all lead to the same definition. A sibling
in the importer's own directory (unless that is the root), a standard-library
module name, a relative import leaving the root, a name that is also a
submodule, a single conditional import, star imports and a name that a package
with a module `__getattr__` does not bind leave the edge unchanged. Other files' writes to a module's
globals are counted: an imported module object may only be read, called
through, compared with `is`, or written by name; a named write (or a constant
`mock.patch('m.t')`-style string) makes that name unprovable, and any other
use (passed to a function, aliased, returned, `__dict__`, `vars(m)`, a
literal `import_module('m')` or `sys.modules['m']`) makes the whole module,
and every module it exposes, unprovable for import lookup. The same write
checks apply to package-local proofs in initializers and files whose own source
mentions `__path__`, and to callers recording the `evaluator` shutoff.
A direct `exec`, `eval` or `compile` rules out the lexical proofs of its file. Any
other evaluator, such as an annotation that calls a function-local `eval`, withholds
nested substitution while allowing lexical proofs that pass those checks. Other clean modules retain their own lexical
proofs across external writes. A clean package can miss a write hidden in a
flagged file, leaving a package-local edge that differs from runtime.

Python fact version 46 introduced the own-source flag `mentions_package_path`.
Version 47 omits local callee spans in both `structural` and `imports` when
the caller meets `parse_hazard`, including function-local lookups. The
missing span yields `no-binding-fact`. Tier 2 also withholds import proofs
into a flagged target. A name-only singleton may survive. Family and kind
filters may still narrow to two or more candidates.

A Python file that may load or write
any module (`exec`, `eval`, `compile`, any of the string-code triggers
above, a code object or closure such as `f.__code__` (reads included), a
non-literal loader, other `importlib` uses (except `metadata`, `resources`, `abc`,
`invalidate_caches`, `util.find_spec` and `reload` of a plain name or attribute),
`runpy`, `sys.modules` other than a literal key, any use of `sys.path`,
`sys.meta_path`, `sys.path_hooks` or `sys.path_importer_cache` (reads included)
other than an `in` test, `__globals__`, frame globals,
any frame-locals spelling (`f_locals` reads included, `getargvalues`,
`getgeneratorlocals`, `getcoroutinelocals`, `getasyncgenlocals`,
`curframe_locals`, `getclosurevars`), `locals` or `vars` as a value, an
attribute name, an imported name or a constant string, a closure cell's
`cell_contents` other than a read, heap walking with `gc`, a `.patch` call
with a computed target on any receiver, a constant string exactly `"patch"`
in any position, a private `unittest.mock` patcher or `_get_target` spelled
anywhere, a name imported as `patch` from any module that is called with a computed
target or handed on, a re-export of `patch`
under another name reached by a from-import at any scope or a star import
(only those are followed; a module attribute read such as `compat.pp` is
not), a class-pattern keyword spelled `patch` or as a `MonkeyPatch` method,
`builtins`, `__main__`) or that tree-sitter and
CPython may read differently turns Python Tier 2 off, scoped like the
JavaScript causes (test files: `test_*.py`, `*_test.py`, `conftest.py`, or a
`tests` or `test` directory). On the real trees measured for
treesitter-chunker#682, Python import proofs resolved no additional calls: every tree
had such production code. Proofs within one file did add some later; see
[Reference corpus results](call-resolution.md#reference-corpus-results).

In imports mode, a bare JS/TS named import alias with a single proven export can
resolve outside its original candidate set (`t2.import_alias`). A bare call
in JS/TS, TSX or Python can select a proven same-file nested declaration
outside that set (`t2.nested_local`). This identifies the static declaration;
runtime replacement can change the invoked object. The
replacement updates previously unresolved, ambiguous or wrongly resolved
calls. See [Call resolution](call-resolution.md) for examples and proof limits.

A changed edge updates only `target`, `resolution`, `candidates` and
`metadata.is_internal`, and adds `provenance.call_resolution` (the mode) and
`provenance.call_rules` (the rule IDs that narrowed or substituted candidates, in application
order). A narrowed resolved edge has every field of a natively resolved edge
with its usual meaning. Unchanged edges keep their provenance exactly.
`run.options.call_resolution` records the mode. These keys are additive, so
`schema_version` stays `"3.0"` (`"3.1"` with semantic resolvers), and no key
appears when the mode is `"name"`.

Node IDs, `definition_id`s, `#N` suffixes, edge `id`s and `call_site_id`s are
byte-identical with the option on and off. Because `target` is a sort key, a
narrowed edge can move within `edges`; consumers key edges on `id`.
The resolved, ambiguous and unresolved metrics track the resulting status of
each edge. Their sum and `edges_total` stay constant. `parity_digest` changes for every
on-mode document, because `run.options` is part of the parity view. Semantic
resolvers run after syntax edges are built, so they see the narrowed edges.

Cache keys include Python fact version 50 or JS-family version 36, and
the collected-through-symlink input in every mode. Scoped keys also record
the mode. The cache stores file-local observations. Assembly reevaluates
targets against current files, exports, layouts and writers on every run.

### PostgreSQL extension

With the language `postgres`, `.sql` files are read as PostgreSQL. The fields below are
only in the output for such files, so `schema_version` stays `"3.0"`. Without a named
language, `.sql` files are read as generic `sql`, as before, unless a setting says that
they are PostgreSQL. Then a run can hold `postgres` files among those of other languages.

**Nodes.** Each statement is one node, with the kind `function`, `procedure`, `table`,
`view`, `materialized_view`, `trigger`, `policy`, `type`, `domain`, `index`,
`do_statement` or `statement`. The last is any statement that creates none of the
others, such as `INSERT` or `CREATE SEQUENCE`. So is one that creates a table in another
way than `CREATE TABLE`, such as `SELECT INTO`. `metadata.sql` has the fields `schema`,
`name`, `name_span` (start and end byte), `argument_types`, `return_type`, `language`,
`table` and `function`, but not for `do_statement` and `statement`. Names and types are
as written, with quotes and letter case.

**Edges.** What the body of a function, procedure or `DO` block uses is an edge from its
node. The body can be in the language `sql` or `plpgsql`.

| `type` | What is in the body |
| --- | --- |
| `reads` | The name of a table or view that is read |
| `writes` | The name of a table that is written, or of a table, view, sequence or index that a statement such as `ALTER` or `DROP` names |
| `calls` | The name of a function or procedure |
| `executes` | `EXECUTE` of a prepared statement, or of SQL that is not one plain string. `reference` is the name or the expression, and what that SQL uses is unknown |

These edges are always `unresolved`, and symbols of `postgres` files are never targets
of calls in other languages. `location` is the place of the name, for calls too.
`metadata.sql` has `schema` and `name` apart, because a quoted name can contain a dot.
It is not on `executes` edges. The symbol graph has the functions and types of
`postgres` files, but none of these edges.

**`metadata.sql.named_only`** is on every `reads`, `writes` and `calls` edge. It is
`false` if running the statement can read or change the rows, or call the function. It is
`true` if the statement only names the object or stores the name. If a body has a name
more than once, each edge has its own value.

| Statement | `named_only` |
| --- | --- |
| `SELECT`, `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `CALL`, and all expressions in PL/pgSQL | `false` |
| `TRUNCATE`, `COPY`, `SELECT INTO`, `CREATE TABLE ... AS`, `CREATE MATERIALIZED VIEW`, `REFRESH` | `false`: they remove, read or write rows |
| `VACUUM`, `ANALYZE`, `CLUSTER`, `REINDEX` | `false`: they read or rewrite the table |
| `EXPLAIN`, `PREPARE`, `DECLARE ... CURSOR` | `false`: with `ANALYZE` or later, their query runs |
| `GRANT`, `REVOKE`, `COMMENT`, `SECURITY LABEL`, `DROP` | `true` |
| `LOCK` | `true`: it neither reads nor changes a row |
| `ALTER`, `CREATE INDEX` | `true` for the object that they name. `false` for functions in the expressions of `ALTER TABLE`, `ALTER DOMAIN` and `CREATE INDEX`, and for the table after `REFERENCES` in `ALTER TABLE`, because PostgreSQL can use them for the rows that are already there |
| `CREATE TRIGGER`, `CREATE EVENT TRIGGER` | `true`, also for the function after `EXECUTE FUNCTION`: the statement does not call it. A later event does |
| `CREATE VIEW`, `CREATE RULE`, `CREATE POLICY`, `ALTER POLICY`, `ALTER PUBLICATION`, `CREATE TABLE`, `CREATE FOREIGN TABLE`, `CREATE DOMAIN`, and default values of parameters in `CREATE FUNCTION` | `true`: they store a query or expression and do not run it, but for the next two rows |
| In `CREATE TABLE` and `CREATE FOREIGN TABLE`: the bounds and the key of a partition, a generated column, and an `EXCLUDE` constraint with its `WHERE` | `false` for functions: PostgreSQL computes at once what is constant there, such as `f(1)` in `GENERATED ALWAYS AS (a + f(1)) STORED` |
| `TABLESAMPLE f(...)` in any query, also one that is only stored | `false` for `f`, because PostgreSQL calls it to read the query. Functions in its arguments are as in the rest of the query |
| Any other `CREATE` that names a table or function, and `IMPORT FOREIGN SCHEMA` | `true` |
| The body of a function, procedure or `DO` block inside the body | As in the rows above, for each statement in it |

`true` does not mean that a statement leaves the rows alone. `DROP TABLE t` removes them
with the table, `ALTER TABLE t` can rewrite them, `CREATE INDEX` reads them, and so can
`CREATE TABLE ... PARTITION OF t`. And what a statement stores can run later: look for
`true` too if you search for everything that depends on a function.

`false` does not mean that PostgreSQL always runs or reads it. Options and forms that make
it skip the work are not looked at, so the value stays `false`. Examples are `WITH NO
DATA`, `NOT VALID`, and `SET DEFAULT f()` in `ALTER TABLE`, `ALTER VIEW` and `ALTER
DOMAIN`, which only stores the default.

**`metadata.sql.references_read`** is on every node. It is `true` only if the edges of
the node list every use of the four kinds in the statement. That needs a function,
procedure or `DO` block whose whole body was read. Outside the body, nothing may be able
to call a function: a default value of a parameter must be a constant, `SUPPORT` and
`TRANSFORM` may not be there, and the modifiers of a type, as in `numeric(9, 2)`, must
be constants or names. `1::int` counts as a constant, but `-1` and `CAST(1 AS int)` do
not. It is also `false` if a syntax error or a `psql` command or variable touches the
statement, or a variable can come right before it, as in `:prefix CREATE FUNCTION`, also
on only one path through an `\if`, and in all of the file after a place where it depends
on a branch of an `\if` whether text is `COPY` data or whether a statement ends, or
after a string that ends elsewhere for `psql`, or nowhere, or after a command inside a
word or symbol, or after which `psql` adds text to a comment. For all other statements
it is `false`, also if they use nothing. So "no edge" means "not used" only for a node
with `true`.

Some uses are never an edge, also not with `true`:

- types, and a table that is named only as a type, as in `t%ROWTYPE`
- names in a string, as in `nextval('s')` or `'t'::regclass`
- functions behind an operator or cast, or called like a column, as in `t.f`
- syntax that never calls a function by its name, such as `COALESCE(a, b)`,
  `EXTRACT(year FROM d)`, `SUBSTRING(s FROM 1)` and `JSON_OBJECT(...)`. PostgreSQL
  always uses what is built in. This follows PostgreSQL 18: a server before version 16
  can call your own function `json_object`. `SUBSTRING` and `OVERLAY` with a plain list
  of arguments, as in `SUBSTRING(s, 1)`, are `calls`
- functions that a statement gives to an object that it defines or alters, as in
  `CREATE AGGREGATE a (int) (SFUNC = f, ...)`, `CREATE OPERATOR` or `HANDLER f`
- indexes in a statement about their table, as in `CREATE INDEX i ON t`
- new names after `RENAME TO` or `SEQUENCE NAME`, and the name of a function, procedure
  or aggregate that the body creates
- objects that a statement does not name, as in `DROP SCHEMA s CASCADE`

**Not read in full.** A file was read in full only if its `status` is `parsed` and its
`diagnostics` is empty. The grammar accepts some SQL that PostgreSQL rejects, such as
`a = b = c`, so a missing diagnostic does not mean that the SQL is valid.
A file that cannot be opened has the status `error`, an empty
`content_hash` and a `boundary.parse_error`. In a file that was read, each part that was
not read has a diagnostic with the code `boundary.sql_unread`, the severity `warning`,
and one of these in `details.reason`:

| `details.reason` | What was not read |
| --- | --- |
| `syntax_error` | Text that the grammar cannot read, a quote or comment that is never closed, a branch of an `\if` that does not fit after the first, or a second body of one routine. Also a place where it depends on the branch that `psql` runs whether a statement ends, or whether the lines after it are `COPY` data or SQL. And a later part of an `E'...'` string that ends elsewhere for `psql` than for the server, or nowhere, as in `E'a'` and `'b\'c'` on the next line, also if that is so in only one branch. And a command inside a word or symbol, as in `a\echo x\\b`, because `psql` then joins the text around it. And a command with more on its line after `\\`, if the statement before it can end in a `--` comment, because `psql` then adds that text to the comment |
| `unsupported_language` | A body in a language other than `sql` and `plpgsql`, or in an unknown one |
| `grammar_missing` | A PL/pgSQL body, because the package `treesitter-chunker-plpgsql-grammar` is not installed. `message` has the command that installs it, `pip install 'treesitter-chunker[postgres]'` |
| `body_missing` | A function, procedure or `DO` block without a body |
| `body_syntax_error`, `embedded_sql_error` | A body, or SQL in a PL/pgSQL body, that the grammar cannot read, or with a `psql` variable. In an `sql` body, a syntax error gives one `body_syntax_error` for the whole body. In a `plpgsql` body, SQL that the reader cannot parse gives an `embedded_sql_error` for that piece |
| `inexact_offsets` | A body in a string with escapes |
| `too_large` | Code in strings that lie in each other more than eight times |
| `schema_elements` | The rest of a `CREATE SCHEMA` in which a `CREATE` has a node of its own. Without such a `CREATE`, the whole statement is one `statement` node and has no `schema_elements` |
| `psql_variable` | A `psql` variable that can stand for a name or for a part of a statement. Also text that was read as SQL, but is a variable if `psql` knows one with that name: `:n` in `a[1:n]` and in `JSON_OBJECT('k':n)` |
| `psql_gexec` | `\gexec`, which runs the result of a query as SQL |
| `invalid_utf8` | Nothing, but names in the file can have bytes that are not UTF-8. They are U+FFFD in the output |
| `reader_failed` | All bodies of the file, because of an error in the reader, or because the PL/pgSQL package is installed but cannot be loaded. `details.exception` is the type of the error |

`details.owner` is the node of a body, and `details.language` its language.
`reader_failed` has no location.

`files[].skipped_spans` lists what is not SQL. An entry can have its own diagnostic for
`\gexec`, a variable under `psql_variable`, or a command where it depends on a branch
what is `COPY` data or where a statement ends, or that is inside a word or symbol, or
after which `psql` adds text to a comment. A
variable in a body can also be why that body has a `body_syntax_error` or
`inexact_offsets`, as in `BEGIN ATOMIC SELECT :v; END` and `AS :'body'`. The list has
the `psql` commands (`command`, with the name of the command in `command`, such as `"i"`
for `\i other.sql`), the `psql` variables (`variable`) and the data lines of `COPY`
(`copy_data`). Text that `psql` never runs, such as all after `\q` and the statement
before `\r`, is part of the span of its command. An `\i` before that `\r` can run, so it
keeps its own entry, and the span around it is split. In a branch of an `\if` that was
not read, only `\i` and similar commands and what comes before its first SQL keep their
own entries. A variable counts as a value if it is quoted as `:'name'` or stands alone
where a value can be, as in `WHERE id = :id`. Then it is only in this list, although it
can hold any SQL. In `ORDER BY`, `GROUP BY`, `PARTITION BY` and `DISTINCT ON` only the
quoted form counts as a value.

**Grammars.** `run.grammars.postgres` names the grammars and their versions, as in the
cache key. It ends the PL/pgSQL part with `plpgsql=missing` without that package. The
parity view leaves `run.grammars` out. A cached record is not used after the package is
added, removed or changes its version, nor if it has a `reader_failed`.

**Setting.** Without a named language, the `[sql]` table of a `.chunkerrc` can give
`.sql` files the language `postgres`. [Configuration](configuration.md#sql-dialect)
describes the table and which file decides. Boundary IR never looks above `source.path`,
or above its folder if that is a file. A wrong table ends the run with
`ConfigurationError`, also without `fail_fast`, because the language of the files is then
unknown. `extract_boundary_ir(path, sql_dialect="postgres")` or `"generic"` sets the
dialect of all `.sql` files instead, and no `.chunkerrc` is read.

`run.sql` says what decided. It is only there if something did, and the parity view leaves
it out:

| `source` | Other field |
| --- | --- |
| `config` | `files`: each `.chunkerrc` that decided for a `.sql` file, relative to the root of the run |
| `explicit` | `dialect`: the value of `sql_dialect` |

A cached record is used only for a file that still has the same language, so the cache
needs no rebuild when the setting changes.

### Files with syntax errors

The parser recovers from syntax errors, so a file that it cannot read cleanly still gives
nodes and edges, but some can be missing or wrong. Such a file has one diagnostic with the
code `boundary.syntax_error` and the severity `warning`. Its `location` is the first place
that the parser could not read, or where it missed something. For some missing parts,
such as a line end, the parser does not tell the place. The location is then the smallest
part of the file that it marks, or a later error. The `status` of the file stays `parsed`,
`metrics.parse_failures` does not count it, and `fail_fast` does not stop.

The code itself can be valid. The grammars do not know every form of a language, and a C
or C++ file is often only valid after the preprocessor has replaced its macros.

These have no such diagnostic:

- PostgreSQL files, which have `boundary.sql_unread` for each part that was not read.
- BAML files, where a syntax error is a `boundary.parse_error`.

### Unread TypeScript code

TypeScript reads `f<T> / b() / (x)` as two divisions. The parser reads the regular
expression `/ b() /` after a comparison, without an error. So everything between the two
slashes, such as the call `b()`, is missing from the nodes and edges. Each detected place
in a TypeScript or TSX file has a diagnostic with the code `boundary.code_unread`, the
severity `warning`, the `location` of the regular expression, and
`regex_after_type_arguments` in `details.reason`. The `status` of the file stays
`parsed`. With `call_resolution`, the file counts as one that cannot be analyzed, like a
file with a syntax error.

Chunker checks up to 20 candidates per file: regular expressions after the operator `>`,
`>>` or `>>>`, except those that start with `/=`. Later candidates are reported without a
check. The check is a heuristic. It can miss hidden code, and it can report a real regular
expression, also within the first 20 candidates.

### Files that are nested too deeply

The walk over the syntax tree has no fixed depth limit. If chunk extraction still exceeds
Python's recursion limit, Chunker splits the file into lines. The resulting chunks have
`fallback_reason: nested_too_deep` in their metadata. In Boundary IR, the corresponding
nodes have the kind `fallback_lines`. The file has a `boundary.code_unread` warning with
the whole file as `location` and `nested_too_deep` in `details.reason`. The `status` of the
file stays `parsed`.

If only the calls outside functions cannot be read for this reason, the document has a
`boundary.graph_error` that names the file. With `fail_fast`, the extraction stops there.

### Observability extension

Deterministic metrics keys, fixed `run.timings` keys, structured diagnostics,
and `fail_fast` runtime behavior are downstream observability contracts layered
on top of the Phase 0 baseline.

### Incremental extension

Incremental cache keys, warm-run invalidation rules, and impacted-neighbor
recompute behavior are downstream contracts. IR 3.x records use cache version
`4` and the `boundary:v4:` key namespace. Versions 1, 2 and 3 rebuild once.
Missing or malformed qualifier evidence causes a cache miss. Syntax schema
3.0 and semantic schema 3.1 keep their field meanings and ID formulas.

Records go to `cache_dir`, or by default to a directory per source root under
`~/.cache/treesitter-chunker/boundary/`. A cache directory inside the source root is
left out of the extraction. One that equals the source root raises
`IncrementalCachePlacementError`, a `ValueError`, before anything is written.

For non-Python sources containing lone CR, the key includes a physical-row
revision (treesitter-chunker#601). A legacy record misses once. Other files
retain their keys and existing dependency-impact recomputation rules. Re-extract
affected saved IR and refresh line-based joins, non-call edge IDs derived from
lines, and document digests. Node spans report the physical rows at the start
and exclusive end cursor. A call ends on the row of its last included byte.
CRLF advances after LF. Call-site identities retain their owner and byte anchors.
Boundary IR has no nodes for Svelte files; for the lines of their chunks, see
[Chunk identity](chunk-identity.md).

Each cache key includes the installed `tree-sitter-language-pack` and
`tree-sitter` runtime versions. Python, JavaScript, TypeScript and TSX keys
additionally bind the actual selected grammar source: either the exact required
distribution/version or the SHA-256 digest of the successfully loaded custom
library. A grammar-pack, runtime, required grammar, or selected custom-library
change therefore invalidates persisted per-file records instead of combining
stale records with new extraction output. Existing records for these languages
without that source identity are re-extracted. This changes cache eligibility
only: source bytes, half-open UTF-8 spans, node identities, schema vocabulary
and canonical output rules are unchanged.

If provider selection for one of these languages fails before key construction,
`fail_fast=true` raises the typed initialization error. Non-fail-fast extraction
returns the normal per-file structured diagnostics, continues unaffected files,
and does not use or mutate an incremental cache under an invented identity.

### Parity extension

Hash the parity view, not the canonical document, to compare checkouts or tool
versions. It leaves out `source.path`, `run.root`, `run.created_at`,
`run.tool_version`, `run.timings` and `run.grammars`. In `chunker.boundary`,
`canonicalize_for_parity()` returns the view, `canonicalize_for_parity_bytes()` its
bytes (raw UTF-8 instead of `\uXXXX` escapes, and no trailing newline) and
`parity_digest()` its digest. The digest is SHA-256 over a fixed domain prefix and
those bytes, so it differs from a plain SHA-256 of the bytes.

The parity view represents floats with the ECMAScript
`Number.prototype.toString` spelling before canon serialization: `1e-05` is
`"0.00001"`, `1e-07` is `"1e-7"`, and `-0.0` is `"0"`. Its byte view and
digest are checked against a committed cross-tool golden, so an in-process
agreement cannot silently redefine the contract.

### Semantic extension

Optional semantic resolvers are a downstream additive extension. When callers
explicitly supply semantic resolvers, enriched output may use the additive
semantic schema version `3.1`
(`BOUNDARY_IR_SEMANTIC_SCHEMA_VERSION`). Semantic enrichment remains opt-in and
must not redefine or replace the syntax-only `3.0` baseline.

## Minimal Baseline Example

This schema-valid output comes from a Python file containing only
`# A source file with no declarations.` followed by a newline. Volatile source
and run paths are shown as `empty.py`; the tool version is illustrative.

```json
{"diagnostics":[],"edges":[],"files":[{"content_hash":"sha1:7eb4e49617b13df62d2b7cc8f24b036e2493c7b3","diagnostics":[],"id":"62a603819930ab104a88fbe7f15a28da7ab28e86","language":"python","parser":"tree-sitter-python","path":"empty.py","status":"parsed"}],"metrics":{"ambiguous_edges":0,"diagnostics_total":0,"edges_total":0,"failure_buckets":{},"files_failed":0,"files_parsed":1,"files_processed":1,"files_skipped":0,"files_total":1,"graph_failures":0,"metadata_failures":0,"nodes_total":0,"parse_failures":0,"resolved_edges":0,"serialization_failures":0,"unresolved_edges":0},"nodes":[],"run":{"canonical":true,"created_at":null,"options":{"fail_fast":false,"include_retrieval_metadata":true,"include_timings":false,"language":"python","resolution_mode":"strict"},"root":"empty.py","timings":{"graph_assembly_ms":null,"metadata_normalization_ms":null,"parse_ms":null,"resolution_ms":null,"serialization_ms":null,"total_ms":null},"tool":"treesitter-chunker","tool_version":"5.2.0"},"schema_version":"3.0","source":{"kind":"file","path":"empty.py"}}
```

## Historical Phase 0 SCHEMA Contract Checklist

The checklist below records the original Phase 0 1.0 contract. It is historical
acceptance, not a claim that current emitters use 1.0 or a new IF approval.
The current version and migration requirements are described above.

- [x] IF-0-SCHEMA-1: `docs/interface-boundary-spec.md` is the canonical
  implementation-facing Boundary IR contract, and the Phase 0 base contract is
  frozen around syntax-only `schema_version == "1.0"`.
- [x] IF-0-SCHEMA-2: the base top-level Boundary IR object keys are frozen as
  `schema_version`, `source`, `files`, `nodes`, `edges`, `diagnostics`,
  `metrics`, and `run`, matching the live `TOP_LEVEL_KEYS` constant.
- [x] IF-0-SCHEMA-3: identity precedence is frozen exactly as
  `definition_id` -> `module + qualified_name` -> `node_id`, and the chosen
  source is documented as `node.identity.source`.
- [x] IF-0-SCHEMA-4: Canonical JSON rules are frozen and cross-checked against
  the live serializer contract: UTF-8 encoding, lexicographic object-key
  ordering, deterministic list ordering, compact separators, and exactly one
  trailing newline for file output.
- [x] IF-0-SCHEMA-5: Compatibility policy is frozen for downstream consumers:
  additive-compatible changes stay within the major version, breaking changes
  require a major version bump, and consumers may reject unknown major
  versions.
- [x] IF-0-SCHEMA-6: already-implemented later-phase contracts kept in the spec
  are clearly labeled additive downstream extensions, not Phase 0
  prerequisites.
