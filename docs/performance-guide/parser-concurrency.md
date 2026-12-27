# Parser concurrency

Tree-sitter parser instances are mutable and must not be used by more than one
thread at a time. Tree-sitter Chunker enforces that boundary in two ways.

- `get_parser(language)` returns a parser owned by the calling thread. Repeated
  calls from that thread reuse its parser until `clear_cache()`, while another
  thread receives a different instance. A call with a `config` always creates a
  new parser.
- `acquire_parser(language)` returns a context-manager lease. The parser is
  removed from the shared idle cache and pool until the lease exits.

Use a lease for short-lived parsing work:

```python
from chunker.parser import acquire_parser

source = "n = 1\n"
with acquire_parser("python") as parser:
    tree = parser.parse(source.encode())
```

Give each lease one owner. Finish parsing before you release it. Never call
`release()` from a parse callback or signal handler, and never use a retained
parser reference after release. The lease hands its parser back at most once,
even if calls to `release()` overlap or logging calls it again.

On normal and exceptional exits, the factory disables DOT tracing outside
the factory lock before it checks whether to reuse the parser. It discards
configured parsers and those that return with changed language, included
ranges or logging callbacks. A lease held across `clear_cache()` can finish
its work, but the factory discards its parser on return. The factory resets
any unfinished parse before putting a reusable parser in the idle cache or pool.

## DOT trace files

Use a writable regular file. On the tested Linux build, passing a read-only
descriptor produces no trace, raises no error and leaves the descriptor open.

Disabling an active trace closes the supplied descriptor. Avoid passing a
live file object directly. It still owns the descriptor and could later
close it again after the operating system has reused the number. To keep
your file open, pass a dedicated duplicate with
`parser.print_dot_graphs(os.dup(trace_file.fileno()))`. Never reuse or close
a transferred duplicate yourself.

Wait for the caller returning the parser to finish before using the original
handle. A second `release()` can return before the first finishes flushing.
On POSIX, a duplicate shares the file position and status flags. On Linux
with the tested tree-sitter 0.26.0 binding, tracing leaves the original in
append mode, so even a write after `seek(0)` goes to the end. Open the trace
path separately if you need independent positioning.

The thread returning the lease flushes the trace. On the tested Linux build
of CPython 3.14.10 with tree-sitter 0.26.0, the binding holds Python's GIL
during that flush. A slow destination can stall other Python threads. A full
pipe drained by another Python thread in the same interpreter can deadlock.

## Thread-owned parsers

Existing callers of `return_parser()` remain valid, but it is intentionally a
no-op for thread-owned parser instances. Use a lease when a parser must be
returned to the shared idle pool. Thread-local parsers returned by
`get_parser()` and raw `tree_sitter.Parser` instances are outside lease exit
cleanup; callers that enable DOT tracing on them must disable it explicitly
with `parser.print_dot_graphs(None)`.
