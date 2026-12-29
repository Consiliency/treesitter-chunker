from __future__ import annotations

import logging
import multiprocessing as mp
import os
import sqlite3
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures import TimeoutError as FutureTimeout
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import util as mp_util
from pathlib import Path
from typing import TYPE_CHECKING

from ._internal.cache import ASTCache, _identity_or_none
from .core import _chunk_file_snapshot, chunk_file, ensure_regular_file
from .streaming import (
    _can_snapshot_streaming,
    _streaming_snapshot,
    chunk_file_streaming,
)

if TYPE_CHECKING:
    from concurrent.futures import Future

    from .types import CodeChunk

logger = logging.getLogger(__name__)


def _report(message: str) -> None:
    """Print a per-file diagnostic that cannot fail on a narrow stdout encoding."""
    try:
        print(message)
    except UnicodeEncodeError:
        print(message.encode("ascii", "backslashreplace").decode("ascii"))


_AF_UNIX_PATH_MAX = 108 if sys.platform == "linux" else 104  # includes the NUL
_SOCKET_NAME_BYTES = 18  # "/sock-" + 12 hex == "/listener-" + 8 hex


def _pool_mp_context() -> mp.context.BaseContext:
    context = mp.get_context()
    if context.get_start_method() != "forkserver":
        return context
    try:
        socket_dir = mp_util.get_temp_dir()
    except OSError:
        socket_dir = None
    if (
        socket_dir is not None
        and len(os.fsencode(socket_dir)) + _SOCKET_NAME_BYTES < _AF_UNIX_PATH_MAX
    ):
        return context
    logger.debug(
        "Using spawn for the process pool: a forkserver socket under %s would "
        "exceed the AF_UNIX limit; forkserver preloads will not apply",
        socket_dir,
    )
    return mp.get_context("spawn")


class ParallelChunker:
    """Process multiple files in parallel using multiprocessing."""

    def __init__(
        self,
        language: str,
        num_workers: int | None = None,
        use_cache: bool = True,
        use_streaming: bool = False,
        timeout_seconds: float | None = None,
        cache_dir: str | Path | None = None,
    ):
        """Configure a process-pool chunker.

        With ``use_cache=True``, chunk lists are stored in ``ast_cache.db`` under
        ``cache_dir``, or ``~/.cache/treesitter-chunker`` when it is ``None``.
        Entries are kept apart by extraction mode and runtime/grammar pairing.
        """
        self.language = language
        self.num_workers = num_workers or mp.cpu_count()
        if sys.platform == "win32":
            # ProcessPoolExecutor rejects larger pools on Windows.
            self.num_workers = min(self.num_workers, 61)
        self.use_cache = use_cache
        self.use_streaming = use_streaming
        self.cache = (
            ASTCache(Path(cache_dir) if cache_dir is not None else None)
            if use_cache
            else None
        )
        # Optional wall-clock budget for collecting all results. When set, a
        # hung worker cannot exceed it without being cancelled and recorded as a
        # timeout. Default None = UNBOUNDED: a legitimate large file must not be
        # killed just for being slow — the timeout is an opt-in safety valve for
        # callers that need to bound a possibly-hung worker, not a global ceiling.
        self.timeout_seconds = timeout_seconds

    def _process_single_file(self, file_path: Path) -> tuple[Path, list[CodeChunk]]:
        """Process a single file, using cache if available."""
        extraction = "streaming" if self.use_streaming else "core"
        identity = _identity_or_none(self.language, extraction) if self.cache else None
        if self.cache is None or identity is None:
            if self.use_streaming:
                return file_path, list(chunk_file_streaming(file_path, self.language))
            return file_path, chunk_file(file_path, self.language)

        if self.use_streaming:
            if not _can_snapshot_streaming(file_path):
                return file_path, list(chunk_file_streaming(file_path, self.language))
        else:
            ensure_regular_file(file_path)

        try:
            cached_chunks = self.cache._lookup(file_path, self.language, identity)
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            logger.warning("Cache busy reading %s; parsing file", file_path)
            cached_chunks = None
        if cached_chunks is not None:
            return file_path, cached_chunks

        if self.use_streaming:
            snapshot = _streaming_snapshot(file_path, self.language)
            if snapshot is None:
                return file_path, list(chunk_file_streaming(file_path, self.language))
            chunks, metadata = snapshot
        else:
            chunks, metadata = _chunk_file_snapshot(file_path, self.language)
        if chunks:
            try:
                self.cache._store(metadata, self.language, extraction, identity, chunks)
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode not in (
                    sqlite3.SQLITE_BUSY,
                    sqlite3.SQLITE_LOCKED,
                ):
                    raise
                logger.warning(
                    "Cache busy writing %s; returning parsed chunks", file_path
                )

        return file_path, chunks

    def chunk_files_parallel(
        self,
        file_paths: list[Path],
    ) -> dict[Path, list[CodeChunk]]:
        """Process files in parallel, recording failures and timeouts as empty lists."""
        results: dict[Path, list[CodeChunk]] = {}
        timeout_seconds = self.timeout_seconds
        # A None timeout means UNBOUNDED — never impose a deadline on a slow but
        # legitimate worker. deadline stays None and every wait is unbounded.
        deadline = (
            time.monotonic() + timeout_seconds if timeout_seconds is not None else None
        )

        context = _pool_mp_context()

        # Join completed unbounded batches before another call can fork while
        # this pool's manager is still cleaning up. Deadline calls retain their
        # nonblocking shutdown so worker cleanup cannot exceed the caller budget.
        executor = ProcessPoolExecutor(max_workers=self.num_workers, mp_context=context)
        completed = False
        try:
            # Submit incrementally so a worker exiting mid-submission still
            # collects already-accepted futures and reports remaining paths.
            future_to_path: dict[Future[tuple[Path, list[CodeChunk]]], Path] = {}
            rejected_path: Path | None = None
            unsubmitted_paths: list[Path] = []
            submission_error: BrokenProcessPool | None = None
            path_iter = iter(file_paths)
            for path in path_iter:
                try:
                    future = executor.submit(self._process_single_file, path)
                except BrokenProcessPool as exc:
                    submission_error = exc
                    rejected_path = path
                    unsubmitted_paths = list(path_iter)
                    break
                future_to_path[future] = path
            unconsumed = set(future_to_path)

            def collect_result(future: Future[tuple[Path, list[CodeChunk]]]) -> None:
                path = future_to_path[future]
                try:
                    file_path, chunks = future.result()
                    results[file_path] = chunks
                except FutureTimeout:
                    future.cancel()
                    _report(f"Timeout processing {path}: exceeded {timeout_seconds}s")
                    results.setdefault(path, [])
                except (FileNotFoundError, IndexError, KeyError, PermissionError) as e:
                    _report(f"Error processing {path}: {e}")
                    results.setdefault(path, [])
                except Exception as e:
                    _report(f"Unexpected error processing {path}: {e}")
                    results.setdefault(path, [])

            try:
                remaining = (
                    max(0.0, deadline - time.monotonic())
                    if deadline is not None
                    else None
                )
                for future in as_completed(future_to_path, timeout=remaining):
                    unconsumed.remove(future)
                    collect_result(future)
                completed = True
            except FutureTimeout:
                # The wall-clock deadline elapsed while waiting on a worker that
                # never completed. We ABANDON it — record a timeout and stop
                # waiting so the CALL returns within budget. Note: a future that
                # is already running cannot truly be cancelled, and shutdown()
                # below does not join/kill the OS child, so a genuinely hung
                # worker process is orphaned (it exits on its own or with the
                # interpreter), not force-killed. That is the ProcessPoolExecutor
                # limitation; the contract here is "the caller is unblocked",
                # not "the child is terminated".
                for future in unconsumed:
                    # Completion can race with both the iterator and cancellation.
                    if future.done() or (not future.cancel() and future.done()):
                        collect_result(future)
                        continue
                    path = future_to_path[future]
                    results.setdefault(path, [])
                    _report(f"Timeout processing {path}: exceeded {timeout_seconds}s")

            if submission_error is not None:
                detail = str(submission_error) or type(submission_error).__name__
                if rejected_path is not None:
                    results.setdefault(rejected_path, [])
                    _report(
                        f"Unexpected error processing {rejected_path}: "
                        f"submission failed ({detail})"
                    )
                for path in unsubmitted_paths:
                    results.setdefault(path, [])
                    _report(
                        f"Unexpected error processing {path}: "
                        f"not submitted ({detail})"
                    )
        finally:
            executor.shutdown(
                wait=completed and timeout_seconds is None, cancel_futures=True
            )

        return results

    def chunk_directory_parallel(
        self,
        directory: Path,
        extensions: list[str] | None = None,
    ) -> dict[Path, list[CodeChunk]]:
        """Process all files in a directory in parallel."""
        if extensions is None:
            from .auto import ZeroConfigAPI
            from .languages import language_config_registry

            known_extensions = {
                ext
                for ext, language in ZeroConfigAPI.EXTENSION_MAP.items()
                if language == self.language
            }
            config = language_config_registry.get(self.language)
            if config is not None:
                known_extensions.update(config.file_extensions)
            # C and C++ share headers even though automatic detection picks C.
            if self.language == "cpp":
                known_extensions.add(".h")
            # Only the [sql] setting can give .sql files this language.
            if self.language == "postgres":
                known_extensions.add(".sql")
            if not known_extensions:
                raise ValueError(
                    f"No default extensions for {self.language!r}; supply extensions"
                )
            extensions = sorted(known_extensions)

        # Find all matching files
        file_paths = []
        for ext in extensions:
            file_paths.extend(directory.rglob(f"*{ext}"))

        return self.chunk_files_parallel(file_paths)


def chunk_files_parallel(
    file_paths: list[str | Path],
    language: str,
    num_workers: int | None = None,
    use_cache: bool = True,
    use_streaming: bool = False,
    cache_dir: str | Path | None = None,
) -> dict[Path, list[CodeChunk]]:
    """Convenience function to process multiple files in parallel."""
    chunker = ParallelChunker(
        language, num_workers, use_cache, use_streaming, cache_dir=cache_dir
    )
    paths = [Path(p) for p in file_paths]
    return chunker.chunk_files_parallel(paths)


def chunk_directory_parallel(
    directory: str | Path,
    language: str,
    extensions: list[str] | None = None,
    num_workers: int | None = None,
    use_cache: bool = True,
    use_streaming: bool = False,
    cache_dir: str | Path | None = None,
) -> dict[Path, list[CodeChunk]]:
    """Convenience function to process a directory in parallel."""
    chunker = ParallelChunker(
        language, num_workers, use_cache, use_streaming, cache_dir=cache_dir
    )
    return chunker.chunk_directory_parallel(Path(directory), extensions)
