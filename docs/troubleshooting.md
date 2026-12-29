# Troubleshooting

## Confirm the Environment

```bash
python -c "from importlib.metadata import version; print(version('treesitter-chunker')); print(version('tree-sitter')); print(version('tree-sitter-language-pack'))"
python -m pip check  # in a uv environment: uv pip check
treesitter-chunker --help
```

Use the same interpreter/environment for installation and execution. The
current stack requires Python 3.14 or newer and pins Tree-sitter 0.26.1 and
language-pack 1.20. On Python 3.11 to 3.13, pip can only select version 6.0.0 or
older. In a source checkout, restore the locked environment with
`uv sync --locked --all-extras`; do not install py-tree-sitter from Git to work
around an ABI mismatch. Linux parser wheels require glibc 2.34 or newer. See
[packaging](packaging.md).

## Import Errors

These imports are supported:

```python
from chunker import ASTCache, CodeChunk, chunk_file, chunk_text
from chunker.parallel import chunk_files_parallel, chunk_directory_parallel
from chunker.streaming import StreamingChunker
from chunker.auto import ZeroConfigAPI
```

`chunker.cache`, `chunker.factory` and `chunker.registry` do not exist; importing
them raises `ModuleNotFoundError`. Import public names such as `ASTCache`,
`get_parser` and `clear_cache` from `chunker`. `chunker.chunker` contains token
helpers, not `chunk_file`. `ZeroConfigAPI` requires a registry; it is not a
top-level export or a universal no-argument grammar installer. See
[Zero-Config API](zero_config_api.md).

## No Chunks Returned

A loadable grammar is not a promise of verified semantic extraction. Check
[language coverage](language-coverage.md), input content, selected node types
and size filters. There is no default rule that excludes all test files.
Inspect the nearest `.chunkerrc` and any explicit `--include`/`--exclude` flags.

```bash
treesitter-chunker chunk example.py --lang python --min-size 1 --json
treesitter-chunker batch src/ --lang python --include '*.py' --quiet --output-format jsonl
```

For Python, verify that the file contains a function or class; a file of only
assignments may correctly produce no semantic chunks. The CLI's size limits
filter chunks; they do not split large chunks into smaller ones.

If a readable file gives no chunks, `chunk` exits 1 with its default table, but 0
with `--quiet` or with JSON, JSONL or minimal output. `batch` exits 0. Status 0
therefore does not prove that chunks were found.

## Parser or Grammar Failures

Python and JavaScript, and in versions after 8.0.0 also TypeScript and TSX, load from
grammar packages that are installed with Chunker, not from the language pack. If one
fails to load, reinstall the package and version that the error names; prefetching does
not help.

Most other languages come from the language pack, which downloads parsers on
first use with a fixed 60-second limit. If that fails or times out, cache the
verified bundle for your platform while online:

```bash
treesitter-chunker setup prewarm --deadline 600
```

See [packaging](packaging.md#prewarm-a-slow-or-offline-installation) for mirrors,
proxies and cache directories. To fetch only the grammars you need, prefetch them:

```bash
python -c "import tree_sitter_language_pack as p; p.prefetch(['rust', 'go'])"
```

COBOL is not available from the pack: Chunker refuses that grammar because it can
hang on malformed input.

BAML needs the companion extra:

```bash
python -m pip install 'treesitter-chunker[baml]'
```

Local grammar compilation is an auxiliary workflow. Check pinned provenance,
compiler availability and the recorded error before building. A compiled library
is not used until its SHA-256 is approved: `untrusted` usually means that this
pin is missing. See [approved pins](grammar_management.md#approved-pins). Do not delete
cache trees or replace a loaded native library as a generic recovery step.

## CLI Output and Subprocesses

`chunk` and `batch` detect the language from the file extension when `--lang` is
omitted. For an unknown extension they print a warning on stderr and return no
chunks; pass `--lang`. `chunk --stdin` always needs `--lang`. There are no
`auto-chunk` or `auto-batch` commands. Use `--help` on the installed command
rather than older examples. Use `--quiet --output-format json` (or `jsonl`) for
successful machine-readable output; always check the exit status and validate the
payload before parsing.

CLI JSON is an array of chunk objects. The source REST server wraps chunks in
an object containing `chunks`, `total_chunks` and `language`. These are
different response shapes; see [cross-language usage](cross-language-usage.md).

## Slow Processing or Large Exports

Direct `chunk_file()` does not automatically use the SQLite chunk cache.
See [performance](performance-guide.md) for explicit caching and correctly
configured process pools. Streaming saves chunk-list memory but still builds
a whole syntax tree. For `postgres` and R Markdown it builds all chunks before
it returns the first one.

```python
from chunker import chunk_file_streaming
from chunker.export import JSONLExporter

JSONLExporter().stream_export(
    chunk_file_streaming("example.py", "python"), "output.jsonl"
)
```

For `JSONExporter`/`JSONLExporter`, `compress=True` appends `.gz` to the supplied
filename; pass `output.json` rather than `output.json.gz`.

## Tests and Support

Follow [CONTRIBUTING.md](https://github.com/Consiliency/treesitter-chunker/blob/main/CONTRIBUTING.md)
for the locked test tiers. A new skip or xfail needs an explanation, rather
than being dismissed as an expected ABI mismatch. Include package versions,
platform, a small real fixture, the exact invocation and the error traceback in
this repository's [issue tracker](https://github.com/Consiliency/treesitter-chunker/issues).


## Windows application control blocks a native grammar

`policy_blocked` means Windows explicitly rejected the native load under its
application-control policy (WinError 4551 or 1260). Unsigned or newly compiled
DLLs, including private probe snapshots, may not yet be trusted by Smart App
Control or an organization's application-control policy. The library remains
unsupported; no admitted digest is published. Repeating a blocked load is not a
validation strategy.

Use a signed, organization-approved grammar build, or ask your administrator to
approve the library under the existing policy. Inspect the read-only
`Microsoft-Windows-CodeIntegrity/Operational` event log around the failed call;
event 3077 can identify the blocked path, process, hash and policy. Preserve that
record when reporting a problem. A generic `child_failed`, empty acknowledgment
or `PermissionError` alone does not prove an application-control denial.

The low-level loader raises `NativePolicyBlockedError` with the original OS code
and exception cause. `probe_native_grammar` returns `supported=False`,
`reason="policy_blocked"`, `artifact_sha256=None` and actionable guidance through
its `message` property. Manager diagnostics and analyzer reports/exports retain
that guidance. No Windows security setting needs to be disabled to diagnose the
failure.

## A new native grammar times out on Windows

With Smart App Control enforced, Windows asks Microsoft Defender for a cloud
verdict the first time it loads a new unsigned library. Usually the verdict
arrives in under a second. If the cloud check stalls, Windows waits about ten
seconds, then falls back to a local scan and loads the library. Later loads of
the same bytes are fast once a verdict has been recorded.

Native grammar admission therefore defaults to a 30-second deadline
(`chunker.grammar.integrity.DEFAULT_PROBE_TIMEOUT`), which outlasts that wait.
Only `probe_native_grammar` and `publish_native_grammar` accept a `timeout`.
If you pass a shorter one, it is used exactly, and a first-time load can then
report `reason="timeout"` even though nothing is wrong with the library.
`SmartGrammarManager`, `GrammarAnalyzer` and `UserGrammarTools` always use the
default and have no timeout option. If your administrator has lengthened
Defender's cloud check (`CloudExtendedTimeout`), call `probe_native_grammar` or
`publish_native_grammar` directly with a `timeout` longer than that check. A library that the policy rejects
reports `policy_blocked` instead, as described above. A `timeout` is never
treated as admission, and no Windows security setting needs to be changed.
