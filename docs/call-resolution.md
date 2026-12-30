# Call resolution

Use `--call-resolution` with `treesitter-chunker boundary` or
`python -m chunker.cli symbols extract`. The Python
APIs `extract_boundary_ir` and `extract_symbol_graph` take the same values
through `call_resolution`. An extraction run is the set of files the tool
collects under the selected root and filters.

For JS/TS, use `boundary` without `--lang` or the Python APIs without a
language. `symbols extract` always applies `--language` (default `python`).
A language filter leaves other JS/TS extensions uncollected, so proofs across
files are withheld when such a file could also match the import. With
`typescript`, for example, imports of `./svc` and `./svc.js` are not proven.
With `javascript`, `./svc.js` still is.

## What a resolved call means

In every mode, Python and JS/TS dotted calls and member-derived dependencies
need evidence for the receiver at the source occurrence. Python follows a
visible in-run module binding through supported package members and re-exports.
For example, `from pkg import app as a` can resolve `a.serve()` to
`pkg/app.py::serve`. A guarded relative ES namespace import can prove `ns.f`
in JavaScript, JSX, TypeScript and TSX. Unknown variants, external imports,
computed members and unsupported chains yield empty candidates.

Python also recognizes a direct method of a preceding local, module-level or
imported class. This requires a unique class binding, implicit bases, a simple
class body and a direct plain method or unshadowed builtin class/static method.
Rebinding, visible escape of the class object and possible writes to the
member withhold the proof.
The local class escape check includes reflective access such as
`C.__mro__`, `type(instance)` or `instance.__class__` for instances traced to
the class, and handoffs through a classmethod or `__new__` receiver, a bound
classmethod, `__class__` or zero-argument `super()`. Instances are traced
through direct construction (including `cls()` and `__class__()`), simple
assignment and a method's receiver. The check does not trace computed
`getattr` names or aliases of `type` or `super`.
A computed name passed to an attribute writer can affect any method.

Passing an instance alone to other code leaves an otherwise eligible method
target in place. For example, after `external(C())`, `C.f()` can still resolve
to the declaration of a static method `f` on `C`. Outside code can reach the
class through the instance and replace `f` at runtime.

Private methods can resolve by their explicit runtime spelling, such as
`C._C__f`. Qualified private names that require mangling at the use site are
unresolved.
`self.f()`, `cls.f()`, inferred instances and inherited methods can lose
plausible targets. In languages without a qualifier resolver, including Go,
Rust and C++, a call or dependency qualified with `.`, `::` or `->` keeps
its original spelling, has no candidates and is `unresolved`. This also
applies to mixed chains such as `a::b.one`.

After `import asyncio`, `asyncio.wait_for()` cannot select a project's
unrelated `wait_for`. An import statement inside a chunk, such as a function
body, is an unresolved observation in every language. The endpoint of
`from pkg import app` is the literal statement. An import outside every chunk,
as at the top of most files, has no import edge. A dependency combines its
eligible reads in that chunk. If a function contains both `env.get()` and a
bare `get()`, the latter can still supply its dependency on `get`. A chain head is also a bare read. Bare names
remain heuristic, including `wait_for()` after `from asyncio import wait_for`.

A bare name is only looked up in the language of the file, or in a related one:
JavaScript, TypeScript and TSX are one group, and C and C++ are another. A Go call
`load()` is `unresolved` if only a Python file has a function `load`. A Rust call of a C
function through a foreign interface is therefore `unresolved` as well.

Calls outside functions and classes have edges too. For their owners, see
[Owners of calls](interface-boundary-spec.md#owners-of-calls-and-the-node-of-a-file).

Common baseline decisions carry syntax provenance. That field alone cannot
distinguish a receiver proof from a bare-name match. `is_internal`
(`metadata.is_internal` in Boundary IR) is true exactly when the row
resolves. False covers external and unknown receivers.
Compare calls by site ID across extracts. A changed non-call target changes
its edge ID. Recompute derived module pairs, clustering weights and digests
when upgrading a stored graph.

For JS/TS, the target is the implementation file and export that standard
Node/TypeScript module resolution selects from the source tree. Ambient or
type-only overlays such as `declare module` and `.d.ts` shims are outside the
set of call targets. Build-tool remapping is configuration, outside the
source, and an edge does not account for it. Examples are bundler aliases and
`browser` maps, `moduleSuffixes`, `paths`, and compiler options inherited from
installed packages. Renamed-import substitution still withholds where its
guards detect such settings.

The edge does not guarantee what runs. A decorator can return a different
callable, or code can replace one by monkeypatching, writing to a closure
cell or frame, or modifying an object recovered from an exception. Compiler
lowering and loader hooks can also change what runs.

The edge also does not say that the call succeeds. It names the declaration that the
name means in its scope, wherever the call is. A Python call or decorator before the
`def` or the import of its name fails with a `NameError`, and a JavaScript class that is
constructed before its declaration fails too, but their edges resolve to that declaration.

When both `svc.js` and `svc.ts` could supply a renamed import,
`imports` mode withholds alias substitution and keeps the existing result.
Ordinary imports follow the Tier 2 rules below.

## Choose a mode

| Mode | What it does |
| --- | --- |
| `name` (default) | Requires proof for qualified members and retains heuristic bare-name lookup. Explicitly choosing `name` produces the same output as omitting the option. |
| `structural` (experimental, Tier 1) | Uses scope to narrow ambiguous calls to bare names. For Python, a call can resolve to a single unconditional, undecorated `def` or `class` that the caller's scope selects. For JavaScript, TypeScript and TSX, a lexical declaration can prove the target. At the top level of a script, other files in the run must also be clear of possible declarations of the same global. |
| `imports` (experimental, Tier 2) | Also follows supported import bindings, for bare calls, including relative ES imports in JS/TS and `from m import f` in Python. The import must identify one file in the run and lead to one proven definition. |

A binding must prove a target before these modes can resolve an ambiguous
edge. A filter by the kind of symbol can also remove candidates while leaving the
edge ambiguous. A changed edge records the mode in `provenance.call_resolution`
and the applied rules in `provenance.call_rules`.

In JS/TS, `imports` mode can resolve a bare call outside its name candidates.
For example, `import { exp as alias } from './svc.js'` lets `alias()` resolve to the
exported definition when Tier 2 proves exactly one target. The edge records
`t2.import_alias`, `resolution: resolved` and a singleton `candidates` list.
Previously unresolved and ambiguous calls can resolve, and an unrelated
single name match can be replaced. The reference and `call_site_id` stay
stable. Consumers persisting imports-mode targets or counts should refresh
them and compare calls by site ID. Without this proof the existing lookup
result still applies, including a possible singleton name match.

JS/TS import alias substitution is withheld when a recorded loader path changes under URL
parsing (an embedded tab, LF or CR, or leading or trailing control characters
or spaces). Different loaders can then select different files, including on
a re-export or a path to a writer. A decorator anywhere in a module on the
export chain withholds substitution, including member and parameter
decorators on unrelated classes. Substitution is also withheld into namespace-call receivers. Under CommonJS emit a replacement constructor
or a downleveled class field can write to the receiver's exports. Substitution also requires a unique
source and a relative specifier (starting with `./` or `../`) at every hop. For example, either a lone `svc.js` or a lone `svc.ts`
can supply `./svc.js`, but siblings with the same stem, including declaration
files, make the target uncertain for both JS and TS importers. Substitution is withheld across a
run containing JSX or a module-scope binding named `require`, `module`,
`exports` or beginning with `__`. JSX can emit calls on the exports object,
CommonJS emit can use a shadowed loader, and TypeScript helpers such as
`__assign` can replace a source declaration. Taking or replacing `Object` or
`Reflect` methods can intercept generated calls on the exports object, so
only direct method calls on those names are accepted for substitution.
Callers assembling previously collected facts must supply the filename
inventory to `assemble_symbol_graph` to enable alias substitution.
`module_layout(root)` returns two values. Pass the first as
`directory_symlinks`; without it, every test file counts as production. Pass
the second, the inventory, as `variant_paths`. It includes
extensionless files, alternate source and declaration extensions, and directory
indexes. A package manifest at a possible directory target withholds substitution.
A JS/TS sibling whose filename starts with the selected file's stem also
withholds it, including `svc.test.ts`, `svc.ios.ts` and `svc-native.ts` beside
`svc.ts`. The extraction root is scanned for the text `rootDirs` and
`moduleSuffixes` in any letter case, regardless of filename. Either token, an
unreadable entry, a symlink or Windows junction, a `node_modules/@types`
directory, or a regular file larger than the 4 MiB scan limit withholds JS/TS
alias substitution throughout the root. Otherwise the scan skips `.git` and
`node_modules`. It includes build output such as `dist/`. TypeScript can
bind an export to a wildcard declaration such as `declare module "*.js"`
even when its resolver finds a physical JS file. A string-named module
declaration, or a TypeScript input without complete facts, therefore
withholds substitution across the run. This includes files that the run does
not collect, such as a `.mts` file or a `.d.ts` file in `dist/` under default
collection. Boundary IR can opt into collecting the latter with
`include_dirs=("dist",)` or `--include-dir dist`.

An import without an extension, such as `./sdk`, has its own check: for namespace
imports in all modes, and for named and default imports in `imports` mode. A file
`sdk` beside `sdk.ts` withholds the proof of the target, because Node would load
that file. A bare call can still resolve by its name. `SDK` counts too, on every
platform, because it is the same file as `sdk` on macOS and Windows: names are
compared after NFC normalization and case folding.
`extensionless_siblings(root, files)` lists these files. Pass the list as
`extensionless_paths`. The check reads no file contents and depends only on
files whose name can shadow a collected JS/TS file. If the name of
a collected JS/TS file or of its folder contains a backslash (possible on Linux and
macOS), the whole run gets no proof for these imports, because the displayed paths
are ambiguous. The same applies if a folder that could hold such a file cannot be
read. Substitution for renamed imports, and the exception for ordinary
named imports when `module-system` is the only cause, still need the full inventory.

Python is intentionally excluded from renamed-import substitution. A failed
`delattr` can expose the exporting module through `AttributeError.obj`, so
a handler can replace the function before the importer binds the alias.
Renamed imports gained no edges on the measured Python roots.

In JavaScript, TypeScript, TSX and Python, `imports` can also replace a bare
call's name candidates with a proven declaration in the same file. The edge
records `t2.nested_local`. JS/TS supports direct function declarations and
single local `const` declarations initialized with an arrow or function
expression. The call must occur in the same function or method body. A function
declaration is hoisted. A const initializer must finish before the call.
Python supports a direct, unconditional, undecorated nested function or class
in a function body. A nested function can call that helper when its definition
follows the helper. Competing assignments, deletion and ambiguous bindings
withhold substitution. A redirected write can veto an enclosing Python helper
even when an intervening scope has a possible binding. Python source-decoding
and parse hazards withhold substitution throughout the file. Parentheses, comments and erased TypeScript type arguments
preserve direct eval and its dynamic-scope veto. A failed proof retains the previous resolution, including
a possible unrelated singleton.

Greenfield and Code-Index-MCP should refresh stored
imports-mode edges, including already-resolved calls, and compare by
`call_site_id`. Local proofs do not require a module filename inventory.

In Python, `structural` skips module-scope and class-body proofs in files
that can bind names dynamically, for example through `globals()`,
`sys.modules` or a star import. Running code from a string with `exec`,
`eval` or `compile`, a mention of `f_locals`, or heap walking
with `gc` can rule out proofs throughout the file, including those for
function-local definitions. A `.patch` call on any
receiver with a computed target counts as a patcher. See the
[Boundary IR specification](interface-boundary-spec.md#call-resolution-extension-experimental)
for the exact rules.

In Python, a write such as `svc.t = replacement` in another file leaves
the lexical declaration of `t` inside an ordinary `svc.py` intact. In
`imports` mode, the call `t()` inside that file can therefore resolve to
its own declaration even when an importer calling `svc.t()` is withheld.
The same rule applies if another file returns an imported module, assigns
it to an alias, or exposes it through a namespace. Same-file rebinding,
dynamic scope, and unsupported files retain their existing checks.

For import proofs, a namespace handout such as `helper(globals())` can
expose every imported module. Namespace-reaching tokens such as
`f_locals` and `__spec__` count even in constant strings. A constant-key
frame lookup can limit exposure to one imported name. The resolver can
prove a fresh function-local module constructed with `types.ModuleType`.
A `module_from_spec` loader can return an existing module.

Package initializers (`__init__.py`) and files whose own source binds or
mentions `__path__` retain the previous checks for external writes, escapes
and package/submodule conflicts.
Loading a submodule binds its name in the package, and a resource-only
namespace directory or extended search path can supply a submodule absent
from the Python source inventory. An existing package proof can still miss
such a collision. Setting `mod.__path__` from another file to turn an
ordinary module into a package is runtime replacement.

Both `structural` and `imports` withhold every Python lexical proof that
originates in a file with a parse hazard, including calls to function-local
definitions. This supersedes the unparsed-caller clause of R5-X1-4. For
example, even a benign Latin-1 cookie flags a caller. A clean UTF-8 caller
can still prove its own declaration. If an evaluator cause does not rule out
the file's proofs as described above, such as an annotation that calls a
function-local `eval`, it keeps the existing external-write checks in
`imports` and prevents nested substitution. An otherwise proven
function-local binding can still resolve.

A flagged module cannot supply an incoming import proof. An edge already
resolved by name can still point into or originate in that file. Family and
kind filters can still narrow an ambiguous call to two or more candidates.
A clean package initializer, or a clean caller whose source mentions
`__path__`, can miss a write hidden in another flagged file. Its call can
therefore resolve to the package declaration even when Python calls the
replacement.

Python import lookup uses the source tree. Under R5-EDGE-3, external
`PYTHONPATH`, `.pth` files, pytest path settings, and configured plugins
are outside the declaration contract. Code that reads or edits `sys.path`
itself still withholds import proofs for the affected callers.

Python fact version 46 introduced the record of whether the source mentions
`__path__`. Version 47 omits withheld local callee spans in both scoped
modes. Version 48 and JS-family version 34 added receiver evidence for
qualified references in every mode. Version 49 withholds method targets when a
local class can escape. Python 50 and JS family 36 are the current versions.
Incremental Boundary IR cache keys include them in every mode, so older caches
refill once. Refresh stored symbol graphs and Boundary IR, including those
made in `name` mode. Compare rows by `call_site_id`. A former lexical target
can become ambiguous or recover additional candidates.

### Cost of withholding proofs in flagged callers

The eight frozen Python projections compare base `9420a3a9` with the
version 47 resolver in `9a62d152`. Each row compares complete call edges
by `call_site_id` within the same mode. The projections overlap.

| Python root | Call sites per mode | Unsupported files per mode | Changed structural edges | Changed imports edges |
| --- | ---: | ---: | ---: | ---: |
| spec | 39,514 | 1 | 0 | 0 |
| spec-src | 7,351 | 0 | 0 | 0 |
| Code-Index-MCP | 105,704 | 16 | 0 | 0 |
| cim-mcp2 | 31,851 | 1 | 0 | 0 |
| pmcp | 52,376 | 0 | 0 | 0 |
| pmcp-src | 10,349 | 0 | 0 | 0 |
| chunker-only | 24,694 | 0 | 0 | 0 |
| chunker | 73,099 | 4 | 0 | 0 |

Every supported caller in these projections passed the parse-hazard check.
No call lost a lexical resolution or regained candidates. The [change record](https://github.com/Consiliency/treesitter-chunker/issues/812)
links to the per-mode measurements and the exact tested revision.

### Reference corpus results

The resolved counts here and under
[Nested helper results](#nested-helper-results-on-the-reference-corpora)
were measured before treesitter-chunker#879 made qualified calls without
receiver evidence unresolved. They show the effect of each change. Current
totals can be lower.

With treesitter-chunker#706, which retains same-file proofs in ordinary
modules, `imports` resolved 106,244 calls on the eight overlapping Python
reference roots, up from 104,740 with nested helper substitution. The 1,504
gains comprise 1,333 production and 171 test observations. Every gain matched the
`structural` target for that call site and the declaration identified by
an independent CPython source census. The package exclusion cost zero
gains. The file-wide uncertainty checks covered 85 non-package file
observations and also cost zero gains. Counts include repeated files
and call sites from overlapping roots.

The next table is an earlier comparison, for renamed imports. These frozen reference roots use the previous gain-table filters. Each row compares the same call sites in `imports` mode before and after treesitter-chunker#684. The Python rows use the Python filter. The JS/TS projections use automatic language detection. Subroots overlap their parent roots.

| Reference root | Filter | Call sites | Resolved before | Resolved after | From unresolved | From ambiguous | Corrected singleton |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Code-Index-MCP | Python | 105,704 | 23,898 | 23,898 | 0 | 0 | 0 |
| treesitter-chunker package | Python | 24,694 | 7,904 | 7,904 | 0 | 0 | 0 |
| treesitter-chunker repository | Python | 73,099 | 25,865 | 25,865 | 0 | 0 | 0 |
| Code-Index-MCP server | Python | 31,851 | 8,196 | 8,196 | 0 | 0 | 0 |
| pmcp/src | Python | 10,349 | 4,101 | 4,101 | 0 | 0 | 0 |
| pmcp | Python | 52,376 | 19,385 | 19,385 | 0 | 0 | 0 |
| spec/src | Python | 7,351 | 2,720 | 2,720 | 0 | 0 | 0 |
| spec | Python | 39,514 | 12,605 | 12,605 | 0 | 0 | 0 |
| agent-toolkit | Auto (JS/TS projection) | 32,354 | 7,878 | 7,878 | 0 | 0 | 0 |
| avatar-client | Auto (JS/TS projection) | 29,951 | 10,700 | 10,700 | 0 | 0 | 0 |
| graph-studio | Auto (JS/TS projection) | 32,597 | 7,203 | 7,203 | 0 | 0 | 0 |
| graphbase | Auto (JS/TS projection) | 3,061 | 536 | 540 | 4 | 0 | 0 |
| message-board-ui | Auto (JS/TS projection) | 20,225 | 5,065 | 5,065 | 0 | 0 | 0 |
| omniagent-plus | Auto (JS/TS projection) | 18,058 | 3,901 | 3,901 | 0 | 0 | 0 |
| self-no-fixtures-no-site | Auto (JS/TS projection) | 938 | 78 | 78 | 0 | 0 | 0 |
| spec | Auto (JS/TS projection) | 10,680 | 3,731 | 3,731 | 0 | 0 | 0 |

## When import proofs are skipped

A run-wide cause indicates that a file can load or change a module whose
identity the tool cannot safely pin down, or that an unreadable file could do
so. The tool normally skips import proofs for affected callers of that
language. In every mode, including `name`, their calls to members of an
imported module or a Python class, such as `svc.t()`, `ns.f()` or `C.f()`, are
then unresolved too. A cause in another file leaves proofs of nested local
declarations in place.

The tool reports each cause at INFO level through the Python logger
`chunker.call_resolution`. The commands do not show these messages. To see
them, enable INFO logging and call the Python API. For example, Python logs
`call resolution: Python Tier 2 is off for this run (dynamic-loader in loader.py, production)`.
JS/TS messages have no language name, and for `module-system` they say
`Tier 2 requires an ordinary named import proof` instead.
The names in the table are the causes shown in the log. The exported graph
does not include these decisions. A write to an identifiable module can
invalidate proofs for just that module or a specific name.

For JS/TS, an ordinary named import can still prove its declaration when
`module-system` is the only cause that applies to the caller. For example,
`import { f } from './svc.js'` can resolve `f()` to `svc.js` even when
another file imports Node's loader registration API. Registering a loader
can change what runs. The edge identifies the statically imported declaration.

This exception requires a bare call with the same name as its imported value,
a complete filename inventory from `module_layout` and agreement on the implementation at every
re-export hop. An undecodable static dependency or URL-unstable dependency
path in the applicable scope still withholds the proof. This includes relative
paths with a query, hash, percent escape or backslash. Node can read these
differently as URLs and CommonJS filenames. CommonJS writes,
ambiguous files and all other binding and module checks still apply.
Default, namespace and renamed imports keep the run-wide veto.

| Cause | Example |
| --- | --- |
| `evaluator` | Running code with Python `exec` or JavaScript `new Function`, or loading Node's `vm`, `repl` or `inspector` modules. |
| `dynamic-loader` | Loading a path chosen at runtime, such as `require(path)` or Python `import_module(name)`. In JS/TS, replacing the CommonJS `require` counts too, including through a destructuring write such as `[require] = [f]`, because the replacement receives every later import's specifier. |
| `module-system` | Changing how modules are found or cached, such as reading or changing Python's `sys.path` (an `in` test does not count) or using Node's module machinery to change the module cache. In JS/TS, any mention of Node's `process` counts too, because `process.binding`, `process.mainModule` and a search of its keys reach the loader. A few safe uses of the global are exempt, such as reading `process.env` or `process.argv`. A default or namespace alias from a static import of `process` that is used the same way is exempt as well, unless the alias is itself named `process`: `import process from "node:process"` counts, while `import proc from "node:process"` can be exempt. Loading `process` through a `require` call always counts. |
| `module-object` | Exposing a writable namespace, such as accessing a Python function's `__globals__`, reading a frame's `f_locals`, reading closure contents with `inspect.getclosurevars`, walking the heap with `gc`, or handing the CommonJS `module` object to a helper. |
| `unparsed-file` | A collected file that the analyzer cannot read or parse safely. |
| `unresolvable-writer` | A patch or export write whose target cannot be located. In Python this includes:<br>• a `.patch` call on any receiver with a computed target;<br>• a constant string exactly `"patch"` in any position (an argument, a list element, `__match_args__`, a mapping-pattern key, a comparison);<br>• `unittest.mock`'s private patchers (`_patch`, `_patch_multiple`, `_patch_object`, `_patch_dict`) or `_get_target`, spelled anywhere, as a name, an attribute on any receiver or a word of a string;<br>• a name imported as `patch` from any module, when it is called with a computed target or handed on;<br>• a re-export of `patch` under another name. Only from-imports, at any scope, and star imports are followed; `compat.pp(...)` is not;<br>• a `case object(patch=p)` class pattern.<br>In a production file any of these turns Python Tier 2 off for the whole run. Examples: an argparse `sub.add_parser("patch")`, a semver list `["major", "minor", "patch"]`, an HTTP call `requests.patch(f"…/{i}")`, `session.request(method="patch", url=u)`, or `self._patch.start()`. In a test file it costs only test callers. |
| `dynamic-scope` | A JS/TS `with` statement, whose body can look names up on an object first. |

### Test scoping

A cause in production code affects production and test callers. A cause in a
test-only file affects test callers. The same scoping applies to tracked
module writes and escapes. The classifier uses fixed path patterns, such as
`test_*.py`, `*_test.py` and `conftest.py` in Python, or `.test.` and
`.spec.` in JS/TS. Both recognize `test/` and `tests/`, and JS/TS also
recognizes `__tests__/` and `__mocks__/`.

A test-named file reachable from production through recognized imports or
loads counts as production, including through intermediate files. A directory
symlink under the root can cause every test file to count as production. In
JS/TS, the tool also takes that precaution if a production file uses a path
it cannot locate, such as a `#` package import or a `file:` URL. A test entry
point loaded solely by external configuration can still be misclassified.
The [Boundary IR specification](interface-boundary-spec.md#call-resolution-extension-experimental)
describes the exact rules.

## Known limits

The proofs depend on the collected source and the binding and loading rules
the tool models. Runtime behavior outside those rules can change which
callable executes.

### Runtime behavior the source scan can miss

| Route | Example |
| --- | --- |
| Computed names and reflection | `getattr(obj, prefix + suffix)`, walking `dir(obj)` or `inspect.getmembers(obj)` to find a frame member, or finding a key such as `caller` with a pattern like `/^cal+er$/`. This also covers computed lookups for pytest fixture methods, ancestor packages and JS loader methods, a patcher name inside an f-string that also has a computed field, and the name `patch` passed along as a keyword or definition name that later code reads as data. |
| Code or names supplied as data | A third-party evaluator runs a downloaded string, a worker sends pickled data to a Python `Connection.recv()`, or a JS program reads `caller` or `getFunction` from JSON. Python bytes `%` templates, runtime-built templates and `string.Template` subclasses with a custom delimiter such as `#` can hide a `__main__` lookup. A formatting callback can also cut `__main__` out of a larger component or receive a name joined across a replacement field. |
| Writes inside a library | `functools.update_wrapper` writes to an object passed to it, or `argparse` populates a supplied namespace. A catch-all `__getattr__` can also supply an annotation hook to `update_wrapper`. Known Python module escapes are tracked in `imports`. |
| Capabilities obtained outside the run | An installed package can re-export Python's `builtins` under another name or hide access to Node's code evaluation APIs. Native extensions and startup hooks such as `sitecustomize` can also change bindings. |
| Patched built-in methods and prototypes | An `Object.prototype` getter named `send`, or a replacement for `EventEmitter.prototype.on`, `once` or `emit`, receives `process` as `this` when code checks `process.send`, calls `process.on(…)` or calls `process.exit()`. With `esModuleInterop`, a function stored as `Object.prototype.__importDefault` also receives `process` from a static import, because the emitted helper lookup `this.__importDefault` falls through to `Object.prototype`. The exempt `process` uses are safe unless a built-in prototype is patched. Node's own code makes the same inherited lookups without any `process` token, for example when `new Buffer()` reads `noDeprecation`. |
| `process` reached without its name | A reflective or destructuring lookup on `globalThis` finds `process` without spelling it: `Reflect.get(globalThis, k)`, a computed destructuring key such as `const { ["pro" + "cess"]: g } = globalThis`, or `Object.getOwnPropertyDescriptor(globalThis, k)` and `Object.values(globalThis)`. The same applies to keys read from data. A computed subscript such as `globalThis[k]` is already an `evaluator` cause. |
| Evaluators handed over by another file | Another file can re-export `exec` under a different name (`run_code = exec`), hand over a module such as `code` through its own attribute (`compat.code.X`), or proxy one through a module `__getattr__`. The tool checks each file's own spellings, so a name supplied this way from another file is not seen. |
| Replacement function bodies | After `f.__code__ = other.__code__`, the edge can still name `f`, the right definition, even though calling it runs different code. |
| Runtime and build flags | Node's `--require`, `--import` or `NODE_OPTIONS` can preload code. Babel plugins and macros can change the code before it runs. |
| Generated files collected as source | A build directory such as `.next/` can be scanned alongside the source. Point extraction at the source directories when analyzing the source program. |

### Routes that need configuration or more program context

| Route | Example |
| --- | --- |
| Python writes across files | Another module changes a closure cell through `cell_contents`, writes a caller's `f_locals` through a frame, or runs `exec(code, mod.__dict__)` against a module it found at runtime. Tier 1 edges can still stay resolved in either mode. |
| Python loading and rebinding | Importing `pkg.X` from another file can replace a binding on `pkg`. A sibling module can inject a builtin, a loader can choose a different module name, and a configured plugin can supply a module at runtime. Pytest path and import settings can also change what a test loads. |
| JS/TS aliases into the run | A bare specifier can refer back into the project through a package self-reference, a workspace symlink or tsconfig `paths`. |
| External resolution settings | A `package.json` `browser` or `exports` map, a bundler alias or extension list, or tsconfig `rootDirs` or `moduleSuffixes` can redirect a source import. A test runner can also supply a mock through its own module mappings. |
| Files missing from the run | A writer in an uncollected `.mjs`, `.cjs`, `.mts` or `.cts` file, or a file omitted by a language filter, can change a module the tool analyzed. For an extensionless JS/TS import, a cross-file proof requires a filename snapshot that rules out a competing extensionless file at the requested path (see `extensionless_siblings` above). |

For the edge format, binding rules and exact list of recognized triggers,
see the [Boundary IR specification](interface-boundary-spec.md#call-resolution-extension-experimental).

## Nested helper results on the reference corpora

The 16 frozen corpus projections overlap. The baseline is main at `181b5f68`, including treesitter-chunker#789. Correcting a singleton changes its target without increasing the resolved count.

Across 492,802 call-site observations, 183 previously resolved calls changed target and 840 additional calls resolved. All 1,023 changed targets matched the independent scope census.

| Frozen root | Calls | Resolved before | Resolved after | Corrected singletons | From ambiguous | From unresolved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| all-agent-toolkit | 32354 | 7878 | 8059 | 42 | 46 | 135 |
| all-avatar-client | 29951 | 10700 | 10836 | 11 | 14 | 122 |
| all-graph-studio | 32597 | 7203 | 7319 | 22 | 68 | 48 |
| all-graphbase | 3061 | 540 | 540 | 0 | 0 | 0 |
| all-message-board-ui | 20225 | 5065 | 5327 | 17 | 137 | 125 |
| all-omniagent-plus | 18058 | 3901 | 3936 | 7 | 4 | 31 |
| all-self-no-fixtures-no-site | 938 | 78 | 78 | 0 | 0 | 0 |
| all-spec | 10680 | 3731 | 3775 | 0 | 39 | 5 |
| python-Code-Index-MCP | 105704 | 23898 | 23925 | 12 | 27 | 0 |
| python-chunker-only | 24694 | 7904 | 7904 | 1 | 0 | 0 |
| python-chunker | 73099 | 25865 | 25889 | 14 | 24 | 0 |
| python-cim-mcp2 | 31851 | 8196 | 8196 | 1 | 0 | 0 |
| python-pmcp-src | 10349 | 4101 | 4101 | 0 | 0 | 0 |
| python-pmcp | 52376 | 19385 | 19395 | 54 | 10 | 0 |
| python-spec-src | 7351 | 2720 | 2720 | 0 | 0 | 0 |
| python-spec | 39514 | 12605 | 12610 | 2 | 5 | 0 |
