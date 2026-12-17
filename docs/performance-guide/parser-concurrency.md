# Parser concurrency

Tree-sitter parser instances are mutable and must not be used by more than one
thread at a time. Tree-sitter Chunker enforces that boundary in two ways.

- `get_parser(language)` returns a parser owned by the calling thread. Repeated
  calls from that thread reuse its parser, while another thread receives a
  different instance.
- `acquire_parser(language)` returns a context-manager lease. The parser is
  removed from the shared idle cache and pool until the lease exits.

Use a lease for short-lived parsing work:

```python
from chunker.parser import acquire_parser

with acquire_parser("python") as parser:
    tree = parser.parse(source.encode())
```

Every lease return detaches ownership once and disables DOT graph tracing
(`parser.print_dot_graphs(None)`) outside the factory lock before discard
checks. That cleanup runs on normal returns, exceptional exits, configured
leases, parsers with changed ranges, language or logging callbacks, and leases
invalidated by `clear_cache()`. Before returning a reusable parser to the idle
cache or pool, the factory also resets unfinished parses (`parser.reset()`).
Configured, mutated, and stale parsers are discarded rather than reused, a
caller holding a lease can finish its work after `clear_cache()`, and each
lease hands its parser back at most once even when `release()` overlaps or
re-enters. Because native DOT shutdown flushes and closes its stream on the
returning thread, a slow or blocking destination can still block that thread
during lease exit.

Calling `parser.print_dot_graphs(...)` explicitly transfers ownership of the
supplied OS file descriptor to the native `tree-sitter` parser. The binding
accepts both integer descriptors and `fileno()` objects, cannot infer whether a
descriptor is borrowed, and closes the transferred descriptor when tracing is
disabled. Directly supplied file objects are not preserved on disable. When
enabling DOT tracing on a leased parser, pass a dedicated duplicate descriptor
reserved solely for transfer (for example,
`parser.print_dot_graphs(os.dup(trace_file.fileno()))`) while retaining your
separate original file handle to read, write, and close. Never reuse the
transferred duplicate or close it yourself after transfer, even if an exception
or interruption occurs, and expect lease exit (including invalidated and
exceptional exits) to close it.

Existing callers of `return_parser()` remain valid, but it is intentionally a
no-op for thread-owned parser instances. Use a lease when a parser must be
returned to the shared idle pool. Thread-local parsers returned by
`get_parser()` and raw `tree_sitter.Parser` instances are outside lease exit
cleanup; callers that enable DOT tracing on them must disable it explicitly
with `parser.print_dot_graphs(None)`.
