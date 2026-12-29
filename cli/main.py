from __future__ import annotations

import csv
import fnmatch
import io
import json
import os
import sys
import tomllib
from enum import Enum
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from rich.console import Console
from rich.progress import BarColumn, MofNCompleteColumn, Progress, TimeRemainingColumn
from rich.table import Table

# Ensure language configs are loaded
from chunker import chunk_file, chunk_text
from chunker._internal.sql_setting import SqlSetting
from chunker.boundary import dumps_boundary_ir, extract_boundary_ir
from chunker.core import ensure_regular_file
from chunker.exceptions import (
    ConfigurationError,
    IncrementalCachePlacementError,
    NonRegularFileError,
)
from chunker.export import write_boundary_ir
from chunker.parser import list_languages
from chunker.symbol_graph import normalize_include_dirs

# Import debug commands conditionally
try:
    from .debug import commands as debug_commands

    HAS_DEBUG = True
except ImportError as e:
    if "graphviz" in str(e):
        HAS_DEBUG = False
        DEBUG_ERROR = "graphviz"
    else:
        HAS_DEBUG = False
        DEBUG_ERROR = "unknown"

# Import repo commands
from .repo_command import app as repo_app

# Import setup commands
from .setup_command import app as setup_app

app = typer.Typer(help="Tree-sitter-based code-chunker CLI")
console = Console()
stderr_console = Console(stderr=True)


class ResolutionModeOption(str, Enum):
    strict = "strict"
    permissive = "permissive"


class CallResolutionOption(str, Enum):
    name = "name"
    structural = "structural"
    imports = "imports"


if HAS_DEBUG:
    app.add_typer(
        debug_commands.app, name="debug", help="Debug and visualization tools"
    )
else:

    @app.command()
    def debug() -> None:
        """Debug and visualization tools (requires graphviz dependency)"""
        if DEBUG_ERROR == "graphviz":
            console.print(
                "[yellow]Debug commands require the 'viz' extra: pip install treesitter-chunker[viz][/yellow]"
            )
            console.print("[blue]Or install graphviz system package:[/blue]")
            console.print("  Ubuntu/Debian: sudo apt-get install graphviz")
            console.print("  macOS: brew install graphviz")
            console.print("  Windows: choco install graphviz")
        else:
            console.print(f"[red]Debug commands failed to load: {DEBUG_ERROR}[/red]")
        raise typer.Exit(1)


if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

app.add_typer(repo_app, name="repo", help="Repository processing commands")
app.add_typer(setup_app, name="setup", help="Grammar setup and management")


def _validate_boundary_include_dirs(names: list[str] | None) -> list[str]:
    names = names or []
    try:
        normalize_include_dirs(names)
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    return names


@app.command("boundary")
def boundary(
    path: Path = typer.Argument(..., exists=True, readable=True),
    *,
    language: str | None = typer.Option(
        None,
        "--lang",
        "-l",
        help="Language name (auto-detect if not specified)",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Write Boundary IR JSON to this file",
    ),
    pretty: bool = typer.Option(
        False,
        "--pretty",
        help="Pretty-print Boundary IR JSON",
    ),
    resolution_mode: ResolutionModeOption = typer.Option(
        ResolutionModeOption.strict,
        "--resolution-mode",
        help="Relationship resolution policy",
    ),
    call_resolution: CallResolutionOption = typer.Option(
        CallResolutionOption.name,
        "--call-resolution",
        help=(
            "Experimental call modes. All modes require receiver evidence for Python "
            "and JS/TS members. Other languages report ., :: and -> chains as unresolved. "
            "Import statements are unresolved observations. "
            "'name' uses heuristic bare names. 'structural' adds lexical proofs "
            "and 'imports' follows supported import bindings for bare calls. "
            "See docs/call-resolution.md for details."
        ),
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress non-essential output",
    ),
    fail_fast: bool = typer.Option(
        False,
        "--fail-fast",
        help="Stop on the first Boundary IR extraction failure",
    ),
    include_timings: bool = typer.Option(
        False,
        "--include-timings",
        help="Include measured stage timings in Boundary IR JSON",
    ),
    include_dir: list[str] | None = typer.Option(
        None,
        "--include-dir",
        metavar="NAME",
        callback=_validate_boundary_include_dirs,
        help="Read directories named archive, build, or dist (repeatable)",
    ),
    incremental: bool = typer.Option(
        False,
        "--incremental",
        help="Use the persistent incremental Boundary IR cache",
    ),
    cache_dir: Path | None = typer.Option(
        None,
        "--cache-dir",
        help="Directory for incremental Boundary IR cache files",
    ),
    force_rebuild: bool = typer.Option(
        False,
        "--force-rebuild",
        help="Ignore valid incremental cache records and refresh them",
    ),
    summary: bool = typer.Option(
        False,
        "--summary",
        help="Print a Boundary IR run summary to stderr/stdout console output",
    ),
) -> None:
    """Generate canonical Boundary IR for a file or repository."""
    if not path.is_dir():
        # Repositories are directories; any other input must be a regular
        # file. Never open FIFOs or devices (treesitter-chunker#435).
        input_error = _non_regular_input_error(path)
        if input_error:
            _print_input_error(input_error)
            raise typer.Exit(1)
    try:
        ir = extract_boundary_ir(
            path,
            language,
            canonical=True,
            resolution_mode=resolution_mode.value,
            call_resolution=call_resolution.value,
            fail_fast=fail_fast,
            include_timings=include_timings,
            incremental=incremental,
            cache_dir=cache_dir,
            force_rebuild=force_rebuild,
            include_dirs=tuple(include_dir or ()),
        )
    except (ConfigurationError, IncrementalCachePlacementError) as exc:
        # Escape controls before Click can strip ANSI sequences from a path.
        message = "".join(
            char if char.isprintable() else repr(char)[1:-1] for char in str(exc)
        )
        typer.echo(message, err=True)
        raise typer.Exit(1) from exc
    summary_text = _format_boundary_summary(ir)
    if output is None:
        print(dumps_boundary_ir(ir, pretty=pretty), end="")
        if summary:
            stderr_console.print(summary_text)
        return

    write_boundary_ir(ir, output, pretty=pretty)
    if not quiet:
        console.print(f"Boundary IR written to {output}")
        console.print(summary_text)


def _format_boundary_summary(ir: dict[str, Any]) -> str:
    metrics = ir["metrics"]
    lines = [
        "Boundary IR summary",
        f"  files processed: {metrics['files_processed']}",
        f"  files skipped: {metrics['files_skipped']}",
        f"  files failed: {metrics['files_failed']}",
        f"  parse failures: {metrics['parse_failures']}",
        f"  ambiguous edges: {metrics['ambiguous_edges']}",
        f"  unresolved edges: {metrics['unresolved_edges']}",
        f"  nodes: {metrics['nodes_total']}",
        f"  edges: {metrics['edges_total']}",
        f"  diagnostics: {metrics['diagnostics_total']}",
    ]
    failure_buckets = metrics.get("failure_buckets", {})
    if failure_buckets:
        lines.append("  failure buckets:")
        for code in sorted(failure_buckets):
            lines.append(f"    {code}: {failure_buckets[code]}")
    return "\n".join(lines)


def load_config(
    config_path: Path | None = None,
    *,
    for_path: Path | None = None,
) -> dict[str, Any]:
    """Load configuration from a `.chunkerrc` file.

    Preference order:
    1) Explicit `config_path` if provided
    2) Nearest `.chunkerrc` found by walking up from `for_path` (file or directory)
    3) Fallback to current working directory, then home directory
    """
    config: dict[str, Any] = {}

    # 1) Explicit path always wins
    if config_path:
        config_files = [config_path]
    else:
        # 2) Determine search roots
        search_roots: list[Path] = []
        if for_path is not None:
            root = for_path if for_path.is_dir() else for_path.parent
            # Walk up to filesystem root
            current = root.resolve()
            while True:
                search_roots.append(current)
                if current.parent == current:
                    break
                current = current.parent
        # 3) Fallbacks
        if not search_roots:
            search_roots = [Path.cwd()]

        config_files = [p / ".chunkerrc" for p in search_roots] + [
            Path.home() / ".chunkerrc",
        ]

    for config_file in config_files:
        if config_file.exists():
            try:
                with Path(config_file).open("rb") as f:
                    config = tomllib.load(f)
                break
            except (
                OSError,
                FileNotFoundError,
                IndexError,
                RecursionError,
                UnicodeDecodeError,
                tomllib.TOMLDecodeError,
            ) as e:
                if not os.environ.get("CHUNKER_QUIET"):
                    stderr_console.print(
                        f"Warning: Failed to load config from {config_file}: {e}",
                        style="yellow",
                        markup=False,
                        highlight=False,
                        soft_wrap=True,
                    )

    return config


def _non_regular_input_error(path: Path) -> str | None:
    """Return an error message if ``path`` is not a regular file.

    Checks with ``os.stat`` only, never opening the path: opening a FIFO for
    reading blocks, and the read cannot reliably be interrupted by SIGINT
    (treesitter-chunker#435). Symlinks to regular files are accepted.
    """
    try:
        ensure_regular_file(path)
    except NonRegularFileError as exc:
        return str(exc)
    return None


def _print_input_error(message: str) -> None:
    stderr_console.print(
        f"Error: {message}",
        style="red",
        markup=False,
        highlight=False,
        soft_wrap=True,
    )


def get_files_from_patterns(
    patterns: list[str],
    base_path: Path | None = None,
) -> Iterator[Path]:
    """Get regular files matching patterns relative to the given base or cwd."""
    if base_path is None:
        base_path = Path.cwd()
    for pattern in patterns:
        for path in base_path.glob(pattern):
            if path.is_file():
                yield path


def should_include_file(
    file_path: Path,
    include_patterns: list[str] | None = None,
    exclude_patterns: list[str] | None = None,
) -> bool:
    """Check if file_path should be included based on patterns."""
    file_str = str(file_path)

    # If include patterns specified, file_path must match at least one
    if include_patterns and not any(
        fnmatch.fnmatch(file_str, pattern) for pattern in include_patterns
    ):
        return False

    # If exclude patterns specified, file_path must not match any
    return not (
        exclude_patterns
        and any(fnmatch.fnmatch(file_str, pattern) for pattern in exclude_patterns)
    )


def process_file(
    file_path: Path,
    language: str | None,
    chunk_types: list[str] | None = None,
    min_size: int | None = None,
    max_size: int | None = None,
    *,
    sql: SqlSetting | None = None,
) -> list[dict[str, Any]]:
    """Process a single file_path and return chunks."""
    # Auto-detect language if not specified. Use the ONE canonical
    # extension→language map (ZeroConfigAPI.EXTENSION_MAP) shared with the API
    # `/chunk/file` endpoint, Boundary IR extraction and the symbol graph,
    # rather than a divergent CLI-local copy — the old inline map mis-resolved
    # `.ts` to "javascript" (it is "typescript") and covered only 10 extensions
    # (IFACE: single shared detection map).
    if not language:
        from chunker.auto import ZeroConfigAPI

        ext = file_path.suffix.lower()
        language = ZeroConfigAPI.EXTENSION_MAP.get(ext)
        if not language:
            # Unknown extension: WARN rather than silently returning [] (which
            # reads as "file has no chunks" and hides the real cause).
            print(
                f"warning: no language mapping for extension {ext or '(none)'!r} "
                f"({file_path}); skipping. Pass --language to override.",
                file=sys.stderr,
            )
            return []
        if language == "sql":
            language = (sql or SqlSetting()).language(file_path)

    chunks = chunk_file(file_path, language)
    results = []

    for chunk in chunks:
        # Apply chunk type filter
        if chunk_types and chunk.node_type not in chunk_types:
            continue

        # Apply size filters
        chunk_size = chunk.end_line - chunk.start_line + 1
        if min_size and chunk_size < min_size:
            continue
        if max_size and chunk_size > max_size:
            continue

        results.append(
            {
                "file_path": str(file_path),
                "language": language,
                "node_type": chunk.node_type,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "size": chunk_size,
                "parent_context": chunk.parent_context,
                "content": chunk.content,
            },
        )

    return results


@app.command()
def chunk(
    file_path: Path | None = typer.Argument(None, exists=True, readable=True),
    *,
    language: str | None = typer.Option(
        None,
        "--lang",
        "-l",
        help="Language name (auto-detect if not specified)",
    ),
    json_out: bool = typer.Option(
        False,
        "--json",
        help="Output JSON instead of Rich table",
    ),
    output_format: str = typer.Option(
        "table",
        "--output-format",
        "-o",
        help="Output format: table, json, jsonl, minimal",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Quiet mode - suppress all non-essential output",
    ),
    chunk_types: str | None = typer.Option(
        None,
        "--types",
        "-t",
        help="Comma-separated list of chunk types to include",
    ),
    min_size: int | None = typer.Option(
        None,
        "--min-size",
        help="Minimum chunk size in lines",
    ),
    max_size: int | None = typer.Option(
        None,
        "--max-size",
        help="Maximum chunk size in lines",
    ),
    config: Path | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to config file_path",
    ),
    stdin: bool = typer.Option(
        False,
        "--stdin",
        help="Read source code from stdin instead of file",
    ),
) -> None:
    """Chunk a single source file or stdin input."""
    results: list[dict[str, Any]] = []
    failed = False
    # Check input source
    if stdin:
        if not language:
            stderr_console.print(
                "[red]Error: --lang is required when reading from stdin[/red]",
            )
            sys.exit(1)

        # Use chunk_text from the simplified API
        try:
            content = sys.stdin.read()
            chunks = chunk_text(content, language)
            results = []
            # Apply filters
            cfg = load_config(config, for_path=Path.cwd())
            types_list = None
            if chunk_types:
                types_list = [t.strip() for t in chunk_types.split(",")]
            elif "chunk_types" in cfg:
                types_list = cfg["chunk_types"]

            # Get size limits from config if not specified
            if min_size is None and "min_chunk_size" in cfg:
                min_size = cfg["min_chunk_size"]
            if max_size is None and "max_chunk_size" in cfg:
                max_size = cfg["max_chunk_size"]

            for chunk in chunks:
                chunk_size = chunk.end_line - chunk.start_line + 1
                if types_list and chunk.node_type not in types_list:
                    continue
                if min_size and chunk_size < min_size:
                    continue
                if max_size and chunk_size > max_size:
                    continue
                results.append(
                    {
                        "file_path": "<stdin>",
                        "language": language,
                        "node_type": chunk.node_type,
                        "start_line": chunk.start_line,
                        "end_line": chunk.end_line,
                        "size": chunk_size,
                        "parent_context": chunk.parent_context,
                        "content": chunk.content,
                    },
                )
        except Exception as e:
            stderr_console.print(
                f"Error processing stdin: {e}",
                style="red",
                markup=False,
                highlight=False,
                soft_wrap=True,
            )
            results = []
            failed = True
    else:
        # Process from file
        if not file_path:
            stderr_console.print(
                "[red]Error: Either provide a file path or use --stdin[/red]",
            )
            sys.exit(1)

        # Reject FIFOs, devices, sockets and directories before anything
        # opens the path (treesitter-chunker#435). Like other failures, this
        # still emits structured stdout and exits 1.
        input_error = _non_regular_input_error(file_path)
        if input_error:
            _print_input_error(input_error)
            failed = True
        else:
            # Load config
            # Load config relative to the file being processed
            cfg = load_config(config, for_path=file_path)

            # Parse chunk types
            types_list = None
            if chunk_types:
                types_list = [t.strip() for t in chunk_types.split(",")]
            elif "chunk_types" in cfg:
                types_list = cfg["chunk_types"]

            # Get size limits from config if not specified
            if min_size is None and "min_chunk_size" in cfg:
                min_size = cfg["min_chunk_size"]
            if max_size is None and "max_chunk_size" in cfg:
                max_size = cfg["max_chunk_size"]

            try:
                results = process_file(
                    file_path, language, types_list, min_size, max_size
                )
            except Exception as e:
                stderr_console.print(
                    f"Error processing {file_path}: {e}",
                    style="red",
                    markup=False,
                    highlight=False,
                    soft_wrap=True,
                )
                failed = True

    # Handle output format
    if json_out or output_format == "json":
        print(json.dumps(results, indent=2))
    elif output_format == "jsonl":
        for result in results:
            print(json.dumps(result, separators=(",", ":")))
    elif output_format == "minimal":
        # Minimal format for easy parsing by other tools
        for chunk in results:
            print(
                f"{chunk['file_path']}:{chunk['start_line']}-{chunk['end_line']}:{chunk['node_type']}",
            )
    elif not quiet:
        # Table format (default)
        tbl = Table(title=f"Chunks in {file_path}")
        tbl.add_column("#", justify="right")
        tbl.add_column("Node")
        tbl.add_column("Lines")
        tbl.add_column("Size", justify="right")
        tbl.add_column("Parent")
        for i, chunk in enumerate(results, 1):
            tbl.add_row(
                str(i),
                chunk["node_type"],
                f"{chunk['start_line']}-{chunk['end_line']}",
                str(chunk["size"]),
                chunk["parent_context"],
            )
        console.print(tbl)

    # Exit with appropriate code
    if failed:
        raise typer.Exit(1)
    # For machine-readable outputs (json/jsonl/minimal), do not treat
    # empty results as an error to allow chaining
    if not results and not quiet:
        if not (json_out or output_format in {"json", "jsonl", "minimal"}):
            console.print("[yellow]No chunks found[/yellow]")
            sys.exit(1)


@app.command()
def batch(
    paths: list[Path] | None = typer.Argument(
        None,
        help="Files or directories to process",
    ),
    *,
    pattern: str | None = typer.Option(
        None,
        "--pattern",
        "-p",
        help="Glob pattern for files",
    ),
    language: str | None = typer.Option(
        None,
        "--lang",
        "-l",
        help="Language name (auto-detect if not specified)",
    ),
    json_out: bool = typer.Option(False, "--json", help="Output JSON/JSONL"),
    jsonl: bool = typer.Option(
        False,
        "--jsonl",
        help="Output as JSONL (one JSON per line)",
    ),
    output_format: str = typer.Option(
        "summary",
        "--output-format",
        "-o",
        help="Output format: summary, json, jsonl, minimal, csv",
    ),
    chunk_types: str | None = typer.Option(
        None,
        "--types",
        "-t",
        help="Comma-separated list of chunk types",
    ),
    min_size: int | None = typer.Option(
        None,
        "--min-size",
        help="Minimum chunk size in lines",
    ),
    max_size: int | None = typer.Option(
        None,
        "--max-size",
        help="Maximum chunk size in lines",
    ),
    include: str | None = typer.Option(
        None,
        "--include",
        "-i",
        help="Include file_path patterns (comma-separated)",
    ),
    exclude: str | None = typer.Option(
        None,
        "--exclude",
        "-e",
        help="Exclude file_path patterns (comma-separated)",
    ),
    recursive: bool = typer.Option(
        True,
        "--recursive/--no-recursive",
        "-r/-R",
        help="Recursively process directories",
    ),
    parallel: int | None = typer.Option(
        None,
        "--parallel",
        "-j",
        help="Number of parallel workers",
    ),
    config: Path | None = typer.Option(
        None,
        "--config",
        "-c",
        help="Path to config file_path",
    ),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="Suppress progress output"),
    from_stdin: bool = typer.Option(
        False,
        "--stdin",
        help="Read file_path paths from stdin",
    ),
) -> None:
    """Process multiple files with batch operations."""
    # Load config
    # For batch, prefer configs relative to provided paths if any
    prefer_path = None
    if paths and len(paths) > 0:
        # Use the first path as the reference for discovering config
        prefer_path = paths[0]
    elif pattern:
        # Use the current working directory for pattern-based discovery
        prefer_path = Path.cwd()
    cfg = load_config(config, for_path=prefer_path)

    # Parse options
    types_list = None
    if chunk_types:
        types_list = [t.strip() for t in chunk_types.split(",")]
    elif "chunk_types" in cfg:
        types_list = cfg["chunk_types"]

    include_patterns = None
    if include:
        include_patterns = [p.strip() for p in include.split(",")]
    elif "include_patterns" in cfg:
        include_patterns = cfg["include_patterns"]

    exclude_patterns = None
    if exclude:
        exclude_patterns = [p.strip() for p in exclude.split(",")]
    elif "exclude_patterns" in cfg:
        exclude_patterns = cfg["exclude_patterns"]

    # Get size limits
    if min_size is None and "min_chunk_size" in cfg:
        min_size = cfg["min_chunk_size"]
    if max_size is None and "max_chunk_size" in cfg:
        max_size = cfg["max_chunk_size"]

    # Get parallel workers
    if parallel is None:
        parallel = cfg.get("parallel_workers", os.cpu_count() or 1)

    # Collect files to process
    files_to_process = []
    rejected_inputs = False

    def admit_explicit_file(path: Path) -> None:
        nonlocal rejected_inputs
        if not should_include_file(path, include_patterns, exclude_patterns):
            return
        try:
            error = _non_regular_input_error(path)
        except FileNotFoundError:
            error = f"{path}: file not found"
        except OSError as exc:
            error = f"{path}: {exc.strerror or exc}"
        except ValueError as exc:
            # A stdin path can contain a NUL, which stat rejects before the OS call.
            error = f"{path}: {exc}"
        if error:
            # Rich expands tabs and removes carriage returns from file names.
            print(f"Error: {error}", file=sys.stderr)
            rejected_inputs = True
        else:
            files_to_process.append(path)

    if from_stdin:
        for line in sys.stdin:
            name = line.strip()
            if name:
                path = Path(name)
                if not path.is_dir():
                    admit_explicit_file(path)
    elif not paths and pattern:
        # Use pattern to find files
        files_to_process.extend(
            file_path
            for file_path in get_files_from_patterns([pattern])
            if should_include_file(file_path, include_patterns, exclude_patterns)
        )
    elif paths:
        # Process provided paths
        for path in paths:
            if path.is_dir():
                entries = path.rglob("*") if recursive else path.iterdir()
                files_to_process.extend(
                    entry
                    for entry in entries
                    if entry.is_file()
                    and should_include_file(entry, include_patterns, exclude_patterns)
                )
            else:
                admit_explicit_file(path)
    else:
        stderr_console.print(
            "[red]Error: No files specified. Use paths, --pattern, or --stdin[/red]",
        )
        raise typer.Exit(1)

    if not files_to_process and not quiet:
        stderr_console.print("[yellow]No files to process[/yellow]")

    # Process files
    all_results = []
    failed = rejected_inputs
    sql = SqlSetting()

    def process_with_progress(file_path: Path) -> list[dict[str, Any]]:
        return process_file(
            file_path, language, types_list, min_size, max_size, sql=sql
        )

    if quiet:
        # Process without progress bar
        with ThreadPoolExecutor(max_workers=parallel) as executor:
            futures = {
                executor.submit(process_with_progress, f): f for f in files_to_process
            }
            for future in as_completed(futures):
                try:
                    all_results.extend(future.result())
                except Exception as e:
                    stderr_console.print(
                        f"Error processing {futures[future]}: {e}",
                        style="red",
                        markup=False,
                        highlight=False,
                        soft_wrap=True,
                    )
                    failed = True
    else:
        # Process with progress bar
        with Progress(
            "[progress.description]{task.description}",
            BarColumn(),
            MofNCompleteColumn(),
            TimeRemainingColumn(),
            console=stderr_console,
        ) as progress:
            task = progress.add_task(
                "[cyan]Processing files...",
                total=len(files_to_process),
            )

            with ThreadPoolExecutor(max_workers=parallel) as executor:
                futures = {
                    executor.submit(process_with_progress, f): f
                    for f in files_to_process
                }
                for future in as_completed(futures):
                    try:
                        all_results.extend(future.result())
                    except Exception as e:
                        stderr_console.print(
                            f"Error processing {futures[future]}: {e}",
                            style="red",
                            markup=False,
                            highlight=False,
                            soft_wrap=True,
                        )
                        failed = True
                    progress.advance(task)

    # Output results based on format
    if jsonl or output_format == "jsonl":
        for result in all_results:
            print(json.dumps(result, separators=(",", ":")))
    elif json_out or output_format == "json":
        print(json.dumps(all_results, indent=2))
    elif output_format == "minimal":
        # Minimal format for easy parsing
        for result in all_results:
            print(
                f"{result['file_path']}:{result['start_line']}-{result['end_line']}:{result['node_type']}",
            )
    elif output_format == "csv":
        if all_results:
            fields = (
                "file_path",
                "language",
                "node_type",
                "start_line",
                "end_line",
                "size",
                "parent_context",
            )
            # The CSV dialect quotes both CR and LF. Let stdout supply the
            # platform newline after each complete record, as for other formats.
            record = io.StringIO(newline="")
            writer = csv.writer(record)

            def write_row(values: Iterable[object]) -> None:
                writer.writerow(values)
                print(record.getvalue().removesuffix("\r\n"))
                record.seek(0)
                record.truncate()

            write_row(fields)
            for result in all_results:
                write_row(result[field] for field in fields)
    else:
        # Summary table (default). Quiet suppresses progress only.
        summary: dict[str, int] = {}
        total_chunks = len(all_results)

        for result in all_results:
            lang = result["language"]
            node_type = result["node_type"]
            key = f"{lang}:{node_type}"
            summary[key] = summary.get(key, 0) + 1

        tbl = Table(
            title=f"Chunk Summary ({total_chunks} total chunks from {len(files_to_process)} files)",
        )
        tbl.add_column("Language", style="cyan")
        tbl.add_column("Node Type", style="green")
        tbl.add_column("Count", justify="right", style="yellow")

        for key in sorted(summary.keys()):
            lang, node_type = key.split(":", 1)
            tbl.add_row(lang, node_type, str(summary[key]))

        console.print(tbl)

    if failed:
        raise typer.Exit(1)


@app.command()
def languages() -> None:
    """List available languages."""
    try:
        langs = list_languages()
        tbl = Table(title="Available Languages")
        tbl.add_column("Language", style="cyan")
        tbl.add_column("Status", style="green")

        for lang in sorted(langs):
            tbl.add_row(lang, "✓ Available")

        console.print(tbl)
    except (IndexError, KeyError, TypeError) as e:
        console.print(f"[red]Error listing languages: {e}[/red]")


if __name__ == "__main__":
    app()
