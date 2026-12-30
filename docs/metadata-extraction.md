# Metadata Extraction

`chunk_file()` and `chunk_text()` add metadata by default. Streaming does not
add it: chunks from `chunk_file_streaming()`, and from `VFSChunker` with
`streaming=True` or for files over 10 MiB, have no signature, docstring,
complexity or call spans. Only PostgreSQL and R Markdown chunks have the same metadata in both.
Fields depend on the language, node type and extractor: do not assume every
chunk has a signature, docstring, complexity record or import list. Call spans
describe syntax, not resolved runtime targets or a complete call graph.

## Basic Usage

```python
from chunker import chunk_text

code = 'def hello(name: str):\n    """Say hello."""\n    return print(name)\n'
chunks = chunk_text(code, "python")
for chunk in chunks:
    print(chunk.metadata.get("signature", {}))
    print(chunk.metadata.get("complexity", {}))
    print(chunk.metadata.get("docstring"))
    print(chunk.metadata.get("call_spans", []))
```

Disable optional metadata extraction when the consumer does not need it:

```python
chunks = chunk_text(code, "python", extract_metadata=False)
```

Chunk identity and extraction bookkeeping are separate from these optional
fields. See [chunk identity](chunk-identity.md).

## Signature Metadata

A `signature` record has `name`, `parameters`, `return_type`, `decorators` and
`modifiers`. `parameters` lists what is declared inside the parameter list, in
source order: as dicts with `name`, `type` and `default` for Python, JavaScript
and TypeScript, and as source text such as `a int` for the other languages.
The name includes `*`, `**` or `...` of a parameter that takes the rest, and the `?` of
an optional one. A destructured parameter has its source text as the name. A Python
parameter before `/` has `kind` `"positional_only"`. An ordinary parameter after `*` or
`*args` has `kind` `"keyword_only"`. `*args` and `**kw` have no `kind` key.
PostgreSQL functions and procedures have only `name`, `parameters` (the types of
the input arguments) and `return_type`. TypeScript method declarations without a
body, as in an interface, have no `signature`. A method whose grammar declares a
receiver also carries `receiver`: the Go receiver list (`g *Gateway`), which is
never repeated in `parameters`; the Rust `self` parameter (`&self`), which stays
in `parameters` because it is written there; a Kotlin extension receiver type;
or a Ruby singleton-method object (`self`). The key is absent when there is no
receiver. Retrieval metadata (`include_retrieval_metadata=True`, off by default)
formats the record as `signature_text`, `name(parameters) -> return_type`, with
the return type text kept whole, such as Go's `(string, error)`. Without a
return type it is `name(parameters)`.

## Base Types

`inherits` is the list of the types that a class, interface, struct or similar declaration
names as its bases, in source order: `["Base", "models.Mixin"]` for
`class A(Base, models.Mixin[T])` in Python. Implemented interfaces and protocols are in it
too. Type arguments and comments are left out, and each name is in the list once, also for
`class A : I<B>, I<C>`. An expression that is not a name is not in it, such as the call in
`class A(make_base())`. In Python, `Base[T]` counts as a type with a type argument unless
the item is a number, has a sign or is a slice, as in `bases[0]`, `bases[-1]` and
`bases[:1]`. Python, JavaScript, TypeScript, C++, Java, C#, Kotlin, Swift, PHP and Ruby have
the list. The key is absent without bases.

`chunker.graph.xref.build_xref()` and the HTTP route `/graph/xref` make an `INHERITS` edge
to each class, struct, interface or protocol declaration with the same last name (`Mixin` for
`models.Mixin`) in the same language, where JavaScript and TypeScript count as one. A class in
`const A = class { ... }` has the name of the constant. If the class is in parentheses, it
gets edges only if its own chunk has `inherits`. That is a heuristic: it does not follow
imports. Kotlin classes get no such edges, because their chunks have no name.

## Call Span Contract

`call_spans` records have `name`, `start`, `end`, `raw_reference` (the text of
the callee as listed under [Calls](#calls)), `callee_start` and `callee_end` keys. `function_start`,
`function_end`, `arguments_start` and `arguments_end` are optional: JavaScript
and TypeScript records do not have them. `calls` is the list of the names alone.
Offsets refer to the UTF-8 bytes **actually parsed**; ends are exclusive.
`chunk_text()` encodes the supplied string directly, so reading UTF-8 bytes and
decoding them explicitly preserves CRLF for byte slicing. `chunk_file()` keeps
LF, CRLF and lone CR, so for valid UTF-8 the offsets are those of the on-disk
bytes. In the languages that have call spans, it replaces invalid UTF-8 with
U+FFFD, which can shift later offsets; in that case slice
`path.read_bytes().decode("utf-8", errors="replace").encode()`.
Slice bytes, not a Unicode string or a file with converted newlines. There is no
universal decoded argument list, call-type field or target binding. Nested
chunks may repeat a call; deduplicate by file and byte span for file counts. See
the [cookbook](cookbook.md#call-span-extraction-and-metadata-analysis).

### Calls

These forms are calls. The callee is `raw_reference` (`reference` in the symbol graph and
Boundary IR), which is the part of the source that `callee_start` and `callee_end` name
except where noted below. The kind is `call_kind` in the symbol graph.

| Language | Form | Callee | Kind |
| --- | --- | --- | --- |
| Python, C, C++, Rust, Go | `make(1)`, `obj.make(1)` | `make`, `obj.make` | `call` |
| JavaScript, TypeScript | `make(1)`, `(make)(1)` | `make` | `function` |
| TypeScript | `(make as any)(1)`, `(make<string>)(1)` | `make` | `function` |
| JavaScript, TypeScript | `obj.make(1)`, `(obj.make)(1)` | `obj.make` | `method` |
| JavaScript, TypeScript | `this.#make(1)` | `this.#make` | `method` |
| Python, Rust | `(make)(1)` | `make` | `call` |
| C, C++, Go | `(make)(1)`, `(obj.make)(1)` | `(make)`, `(obj.make)` | `call` |
| Python, JavaScript, TypeScript | `@make`, `@a.b` | `make`, `a.b` | `decorator` |
| JavaScript, TypeScript | `new X(1)`, `new X`, `new (X)(1)` | `X` | `constructor` |
| JavaScript, TypeScript | ``make`text` `` | `make` | `tagged_template` |
| Python | `make()(1)`, `(make())(1)`, the outer call | `make()`, `(make())` | `call` |
| JavaScript, TypeScript | `make()(1)`, `(make())(1)`, the outer call | `make()`, `(make())` | `function` |
| JavaScript, TypeScript | `super(1)` | `super` | `super` |
| C, C++ | `(*make)(1)`, `(&make)(1)` | `(*make)`, `(&make)` | `call` |
| C++ | `(obj.*make)(1)` | `(obj.*make)` | `call` |
| C++ | `make<int>(1)`, `obj.make<int>(1)` | `make`, `obj.make` | `call` |
| C++ | `obj.template make<int>(1)` | `obj.make` | `call` |
| C++ | `ns::make<int>(1)` | `ns::make<int>` | `call` |
| C++ | `T::template make<int>(1)` | `T::template make<int>` | `call` |
| C++ | `new X(1)`, `new X`, `X{1}` | `X` | `constructor` |
| C++ | `new typename T::template X<int>()` | `T::X` | `constructor` |
| Rust | `make::<i32>(1)`, `T::make::<i32>(1)` | `make`, `T::make` | `call` |
| Rust | `make!(1)` | `make` | `macro` |
| Go | `F[int](1)` | `F` | `call` |

- In all other forms, the callee must end in a name. What is before the name stays as
  written: `(a or b).make(1)` in Python is a call of `(a or b).make`. The text of a
  callee is the part of the source from `callee_start` to `callee_end`. Only where the
  table leaves out the C++ keyword `template`, the part of the source still has it. A `!`
  after the name in TypeScript is in neither.
- `@make(1)` is a call of `make`. That the result is called with the function below it
  has no record. A decorator without a call has one only if it is a name, with or without
  dots: `@(make)` and `@handlers[0]` have none.
- In C++, `X(1)` can be a constructor or a function, so it has the kind `call`, and
  `X z(1);` has no record. In the list before the body of a constructor, only a template
  such as `Base<int>(1)`, a name with `::`, and the name of the class itself, count as
  constructors: another name can be a field. `a < b || c > (d)` is a comparison, so a
  template argument with `||`, `&&` or `?:` must be in parentheses to be read.
- In C and C++, attributes such as `__attribute__((format(printf, 1, 2)))` are no calls.
  A file with syntax errors for the parser can lack calls outside functions.
- In Rust, the arguments of a macro are not code until the macro says so. Chunker reads
  the calls in the arguments of these macros of the standard library: `print`, `println`,
  `eprint`, `eprintln`, `format`, `write`, `writeln`, `panic`, `assert`, `assert_eq`,
  `assert_ne`, `debug_assert`, `debug_assert_eq`, `debug_assert_ne`, `vec`, `dbg`, `todo`,
  `unimplemented` and `unreachable`.
- In Go, `F[a](1)` can also call an element of a map or a slice, or convert to a type. It
  is a call of `F` only if the file shows it: `F` is a generic function of this file, or
  `a` can only be a type. A conversion to a type of another file, such as `IDs(x)` or
  `List[int](x)`, looks like a call, so it has a record too.

[Owners of calls](interface-boundary-spec.md#owners-of-calls-and-the-node-of-a-file)
lists the calls that have no edge.

## Extractors and Complexity Analyzers

The factory has specialized metadata extractors for Python, JavaScript,
TypeScript/JSX/TSX, Rust, Go and C/C++; specialized complexity analyzers cover
Python and JavaScript/TypeScript variants. Java, C#, Kotlin, Swift, PHP and Ruby
have signature-only extractors: their method and function chunks carry
`signature`, while docstrings, imports, exports, dependencies and call spans
stay empty. PostgreSQL has no registered extractor: its reader sets `symbol` for
named statements and `signature` for functions and procedures. Core call spans
require a registered extractor; branches for other languages in the abstract
base class do not register them automatically. Parser coverage and metadata
completeness are different questions. Inspect the registrations:

```python
from chunker.metadata import MetadataExtractorFactory

print(MetadataExtractorFactory.supported_languages())
extractor = MetadataExtractorFactory.create_extractor("python")
analyzer = MetadataExtractorFactory.create_analyzer("python")
```

Factory creation can return `None`. Extractor methods such as `extract_calls`
take `(tree_sitter.Node, source_bytes)`, not a `CodeChunk`. The abstract
`BaseMetadataExtractor` cannot be directly instantiated. For consumers, prefer
the metadata already attached to chunks.

Complexity metrics are static heuristics over syntax. They do not prove runtime
cost or behavior; the available measures and node handling vary by language.
Additional application classification should be tested on representative
fixtures and labeled as a heuristic.

## Extending Extraction

Implement the abstract extractor contracts, register the concrete class in
the existing factory, and use real parsing fixtures for signatures, docstrings,
calls and any optional fields you promise. Add a complexity analyzer only when
its separate contract is needed. Follow
[CONTRIBUTING.md](https://github.com/Consiliency/treesitter-chunker/blob/main/CONTRIBUTING.md).
