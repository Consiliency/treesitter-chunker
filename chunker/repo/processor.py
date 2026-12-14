"""Repository processor implementation with Git awareness."""

import json
import logging
import os
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from configparser import NoOptionError
from datetime import datetime
from pathlib import Path
from typing import Any

import pathspec
from tqdm import tqdm

from chunker.exceptions import ChunkerError
from chunker._internal.registry import baml_companion_available
from chunker.exceptions import ParsingError
from chunker.interfaces.repo import (
    FileChunkResult,
    GitAwareProcessor,
    RepoChunkResult,
    RepoFileError,
)
from chunker.interfaces.repo import RepoProcessor as RepoProcessorInterface

from .chunker_adapter import Chunker

logger = logging.getLogger(__name__)


class RepoProcessor(RepoProcessorInterface):
    """Process entire repositories efficiently."""

    def __init__(
        self,
        chunker: Chunker | None = None,
        max_workers: int = 4,
        show_progress: bool = True,
        traversal_strategy: str = "depth-first",
    ):
        """
        Initialize repository processor.

        Args:
            chunker: Chunker instance to use (creates default if None)
            max_workers: Maximum number of parallel workers
            show_progress: Whether to show progress bar
            traversal_strategy: "depth-first" or "breadth-first"
        """
        self.chunker = chunker or Chunker()
        self.max_workers = max_workers
        self.show_progress = show_progress
        self.traversal_strategy = traversal_strategy
        self._git = None
        self._language_extensions = self._build_language_extension_map()

    @property
    def git(self):
        """Lazy import of git module to avoid circular imports."""
        if self._git is None:
            import git

            self._git = git
        return self._git

    @staticmethod
    def _build_language_extension_map() -> dict[str, str]:
        """Build map of file extensions to language names."""
        extension_map = {
            ".py": "python",
            ".js": "javascript",
            ".jsx": "javascript",
            ".ts": "typescript",
            ".tsx": "tsx",
            ".c": "c",
            ".h": "c",
            ".cpp": "cpp",
            ".cc": "cpp",
            ".cxx": "cpp",
            ".hpp": "cpp",
            ".hxx": "cpp",
            ".rs": "rust",
            ".go": "go",
            ".java": "java",
            ".rb": "ruby",
        }
        if baml_companion_available():
            extension_map[".baml"] = "baml"
        return extension_map

    def process_repository(
        self,
        repo_path: str,
        incremental: bool = True,
        file_pattern: str | None = None,
        exclude_patterns: list[str] | None = None,
        max_workers: int | None = None,
        *,
        on_result: Callable[[RepoChunkResult], None] | None = None,
    ) -> RepoChunkResult:
        """
        Process all files in a repository.

        Args:
            repo_path: Path to repository root
            incremental: Only process changed files since last run
            file_pattern: Glob pattern for files to include
            exclude_patterns: List of glob patterns to exclude
            max_workers: Maximum number of parallel workers (overrides instance setting)
            on_result: Optional consumer for complete or partial results.
                If it raises, the checkpoint is left in place.

        Returns:
            Repository processing result
        """
        start_time = time.time()
        repo_root = Path(repo_path).resolve()
        if not repo_root.exists():
            raise ChunkerError(f"Repository path does not exist: {repo_root}")
        checkpoint_commit = None
        if incremental and hasattr(self, "save_incremental_state"):
            try:
                # Record the candidate revision before scanning files.
                with self.git.Repo(repo_root) as repo:
                    if repo.head.is_valid():
                        checkpoint_commit = repo.head.commit.hexsha
            except (OSError, self.git.InvalidGitRepositoryError):
                pass
        files_to_process = self.get_processable_files(
            str(repo_root),
            file_pattern,
            exclude_patterns,
        )
        if incremental and hasattr(self, "get_changed_files"):
            state = self.load_incremental_state(str(repo_root))
            if state and "last_commit" in state:
                try:
                    changed_files = self.get_changed_files(
                        str(repo_root),
                        since_commit=state["last_commit"],
                    )
                except (self.git.BadName, ValueError):
                    # Stale/nonexistent last_commit: a rewritten-away SHA raises
                    # ValueError while a vanished ref name raises BadName. Either
                    # way, fall back to a full scan instead of crashing.
                    changed_files = None
                if changed_files is not None:
                    changed_paths = {repo_root / f for f in changed_files}
                    files_to_process = [
                        f for f in files_to_process if f in changed_paths
                    ]
        # Process files in parallel
        processing_result = self._process_files_parallel(
            files_to_process,
            repo_root,
            max_workers,
        )

        result = RepoChunkResult(
            repo_path=str(repo_root),
            file_results=processing_result["file_results"],
            total_chunks=processing_result["total_chunks"],
            total_files=len(files_to_process),
            skipped_files=processing_result["skipped_files"],
            errors=processing_result["errors"],
            processing_time=time.time() - start_time,
            metadata={
                "traversal_strategy": self.traversal_strategy,
                "max_workers": self.max_workers,
                "incremental": incremental,
            },
        )
        # Decide before the consumer runs: it may mutate result.errors.
        scan_succeeded = not result.errors
        if on_result is not None:
            on_result(result)
        if (
            checkpoint_commit is not None
            and scan_succeeded
            and hasattr(self, "save_incremental_state")
        ):
            try:
                self.save_incremental_state(
                    result.repo_path,
                    {
                        "last_commit": checkpoint_commit,
                        "processed_at": datetime.now().isoformat(),
                        "total_files": len(result.file_results),
                        "total_chunks": result.total_chunks,
                    },
                )
            except (AttributeError, OSError, self.git.InvalidGitRepositoryError):
                pass
        return result

    def process_files_iterator(
        self,
        repo_path: str,
        file_pattern: str | None = None,
        exclude_patterns: list[str] | None = None,
    ) -> Iterator[FileChunkResult]:
        """
        Process repository files as an iterator for memory efficiency.

        Args:
            repo_path: Path to repository root
            file_pattern: Glob pattern for files to include
            exclude_patterns: List of glob patterns to exclude

        Yields:
            File processing results one at a time
        """
        repo_path = Path(repo_path).resolve()
        files_to_process = self.get_processable_files(
            str(repo_path),
            file_pattern,
            exclude_patterns,
        )
        for file_path in files_to_process:
            result = self._process_single_file(file_path, repo_path)
            if result:
                yield result

    def estimate_processing_time(self, repo_path: str) -> float:
        """
        Estimate time to process repository.

        Args:
            repo_path: Path to repository root

        Returns:
            Estimated seconds
        """
        files = self.get_processable_files(repo_path)
        total_size = 0
        language_counts = {}
        for file_path in files:
            # Use LBYL pattern to avoid try-except in loop
            if file_path.exists():
                try:
                    stat_info = file_path.stat()
                    total_size += stat_info.st_size
                    ext = file_path.suffix.lower()
                    if ext in self._language_extensions:
                        lang = self._language_extensions[ext]
                        language_counts[lang] = language_counts.get(lang, 0) + 1
                except (AttributeError, OSError):
                    # Handle rare cases where file is deleted between exists() and stat()
                    pass
        base_time = total_size / (1024 * 1024)
        file_overhead = len(files) * 0.1
        return base_time + file_overhead

    def get_processable_files(
        self,
        repo_path: str,
        file_pattern: str | None = None,
        exclude_patterns: list[str] | None = None,
    ) -> list[Path]:
        """
        Get list of files that would be processed.

        Args:
            repo_path: Path to repository root
            file_pattern: Glob pattern for files to include
            exclude_patterns: List of glob patterns to exclude

        Returns:
            List of file paths
        """
        repo_path = Path(repo_path).resolve()
        default_excludes = [
            "__pycache__",
            "*.pyc",
            ".git",
            ".svn",
            ".hg",
            "node_modules",
            "venv",
            ".venv",
            "env",
            ".env",
            "*.egg-info",
            "dist",
            "build",
            ".idea",
            ".vscode",
            "*.so",
            "*.dylib",
            "*.dll",
            "*.exe",
        ]
        if exclude_patterns:
            all_excludes = default_excludes + exclude_patterns
        else:
            all_excludes = default_excludes
        exclude_spec = pathspec.PathSpec.from_lines("gitwildmatch", all_excludes)
        files = []
        if self.traversal_strategy == "breadth-first":
            files = self._traverse_breadth_first(repo_path, exclude_spec, file_pattern)
        else:
            files = self._traverse_depth_first(repo_path, exclude_spec, file_pattern)
        return sorted(files)

    def _process_files_parallel(
        self,
        files_to_process: list[Path],
        repo_path: Path,
        max_workers: int | None = None,
    ) -> dict[str, Any]:
        """Process files in parallel and return results."""
        file_results = []
        errors: list[RepoFileError] = []
        skipped_files = []
        total_chunks = 0

        if self.show_progress:
            pbar = tqdm(total=len(files_to_process), desc="Processing files")

        effective_max_workers = (
            max_workers if max_workers is not None else self.max_workers
        )
        with ThreadPoolExecutor(max_workers=effective_max_workers) as executor:
            futures = {
                executor.submit(
                    self._process_single_file,
                    file_path,
                    repo_path,
                ): file_path
                for file_path in files_to_process
            }

            for future in as_completed(futures):
                file_path = futures[future]
                rel_path = file_path.relative_to(repo_path)

                try:
                    result = future.result()
                    if result:
                        file_results.append(result)
                        if result.error:
                            errors.append(
                                {
                                    "file": rel_path.as_posix(),
                                    "error": str(result.error),
                                    "type": type(result.error).__name__,
                                }
                            )
                        else:
                            total_chunks += len(result.chunks)
                    else:
                        skipped_files.append(rel_path.as_posix())
                except Exception as e:
                    errors.append(
                        {
                            "file": rel_path.as_posix(),
                            "error": str(e),
                            "type": type(e).__name__,
                        },
                    )

                if self.show_progress:
                    pbar.update(1)

        if self.show_progress:
            pbar.close()

        return {
            "file_results": file_results,
            "errors": errors,
            "skipped_files": skipped_files,
            "total_chunks": total_chunks,
        }

    def _should_process_file(
        self,
        file_path: Path,
        file_pattern: str | None,
    ) -> bool:
        """Check if file should be processed based on extension and pattern."""
        if file_pattern and not file_path.match(file_pattern):
            return False
        ext = file_path.suffix.lower()
        return ext in self._language_extensions

    def _process_single_file(
        self,
        file_path: Path,
        repo_path: Path,
    ) -> FileChunkResult | None:
        """Process a single file and return results."""
        start_time = time.time()
        rel_path = file_path.relative_to(repo_path)
        try:
            ext = file_path.suffix.lower()
            language = self._language_extensions.get(ext)
            if not language:
                return None
            content = (
                file_path.read_bytes().decode("utf-8")
                if language == "baml"
                else RepoProcessor._read_file_with_fallback_encoding(
                    file_path, rel_path, start_time
                )
            )
            if isinstance(content, FileChunkResult):
                return content
            # Chunking (and thus parser acquisition) is delegated to the Chunker
            # adapter, which routes through the frozen thread-local get_parser
            # API; this processor never caches a shared Parser itself.
            default_chunk = getattr(Chunker.chunk, "__func__", None)
            if (
                default_chunk is not None
                and getattr(self.chunker.chunk, "__func__", None) is default_chunk
            ):
                chunks = self.chunker.chunk(
                    content, language=language, identity_path=rel_path.as_posix()
                )
            else:
                # Preserve the two-argument interface of caller-supplied adapters.
                chunks = self.chunker.chunk(content, language=language)
            for chunk in chunks:
                if not chunk.metadata:
                    chunk.metadata = {}
                chunk.metadata["file_path"] = rel_path.as_posix()
                chunk.metadata["repo_path"] = str(repo_path)
            return FileChunkResult(
                file_path=rel_path.as_posix(),
                chunks=chunks,
                processing_time=time.time() - start_time,
            )
        except (
            FileNotFoundError,
            IndexError,
            KeyError,
            ParsingError,
            UnicodeDecodeError,
        ) as e:
            return FileChunkResult(
                file_path=rel_path.as_posix(),
                chunks=[],
                error=e,
                processing_time=time.time() - start_time,
            )

    def _traverse_breadth_first(
        self,
        repo_path: Path,
        exclude_spec: pathspec.PathSpec,
        file_pattern: str | None,
    ) -> list[Path]:
        """Traverse directory tree breadth-first."""
        files = []
        dirs_to_process = [repo_path]

        while dirs_to_process:
            current_dir = dirs_to_process.pop(0)
            items = RepoProcessor._get_directory_items(current_dir)

            for item in items:
                if item.is_dir():
                    if RepoProcessor._should_include_directory(
                        item,
                        repo_path,
                        exclude_spec,
                    ):
                        dirs_to_process.append(item)
                elif item.is_file() and self._should_include_file(
                    item,
                    repo_path,
                    exclude_spec,
                    file_pattern,
                ):
                    files.append(item)

        return files

    def _traverse_depth_first(
        self,
        repo_path: Path,
        exclude_spec: pathspec.PathSpec,
        file_pattern: str | None,
    ) -> list[Path]:
        """Traverse directory tree depth-first."""
        files = []

        for root, dirs, filenames in os.walk(repo_path):
            root_path = Path(root)
            rel_root = root_path.relative_to(repo_path)

            # Filter directories in-place
            dirs[:] = [
                d for d in dirs if not exclude_spec.match_file(str(rel_root / d))
            ]

            # Process files
            for filename in filenames:
                file_path = root_path / filename
                # os.walk lists FIFOs, devices and sockets as files; only
                # regular files (or symlinks to them) are safe to open
                # (treesitter-chunker#435).
                if file_path.is_file() and self._should_include_file(
                    file_path,
                    repo_path,
                    exclude_spec,
                    file_pattern,
                ):
                    files.append(file_path)

        return files

    @staticmethod
    def _get_directory_items(directory: Path) -> list[Path]:
        """Get directory items, handling permission errors."""
        try:
            return list(directory.iterdir())
        except PermissionError:
            return []

    @staticmethod
    def _should_include_directory(
        directory: Path,
        repo_path: Path,
        exclude_spec: pathspec.PathSpec,
    ) -> bool:
        """Check if directory should be included in traversal."""
        rel_path = directory.relative_to(repo_path)
        return not exclude_spec.match_file(rel_path.as_posix())

    def _should_include_file(
        self,
        file_path: Path,
        repo_path: Path,
        exclude_spec: pathspec.PathSpec,
        file_pattern: str | None,
    ) -> bool:
        """Check if file should be included in processing."""
        rel_path = file_path.relative_to(repo_path)
        return not exclude_spec.match_file(
            rel_path.as_posix()
        ) and self._should_process_file(
            file_path,
            file_pattern,
        )

    @staticmethod
    def _read_file_with_fallback_encoding(
        file_path: Path,
        rel_path: Path,
        start_time: float,
    ) -> str | FileChunkResult:
        """Read file with fallback encoding support."""
        try:
            return file_path.read_text(encoding="utf-8", newline="")
        except UnicodeDecodeError:
            pass

        # Try fallback encodings
        for encoding in ["latin-1", "cp1252"]:
            try:
                return file_path.read_text(encoding=encoding, newline="")
            except (OSError, FileNotFoundError, IndexError):
                continue

        # Unable to decode file
        return FileChunkResult(
            file_path=rel_path.as_posix(),
            chunks=[],
            error=ChunkerError(f"Unable to decode file: {rel_path}"),
            processing_time=time.time() - start_time,
        )

    @staticmethod
    def read_ignore_patterns(file_path: Path) -> list[str]:
        """Read ignore patterns from a file.

        Missing files yield no patterns. A non-regular ignore file (for example
        a FIFO named ``.gitignore``) is skipped with a warning instead of being
        opened, because opening a FIFO blocks (treesitter-chunker#435).
        """
        patterns: list[str] = []
        try:
            if not file_path.is_file():
                if file_path.exists():
                    logger.warning(
                        "Skipping ignore file %s: not a regular file", file_path
                    )
                return patterns
            with file_path.open("r", encoding="utf-8") as f:
                for line in f:
                    stripped_line = line.strip()
                    if stripped_line and not stripped_line.startswith("#"):
                        patterns.append(stripped_line)
        except (OSError, FileNotFoundError, IndexError):
            pass
        return patterns


class GitAwareRepoProcessor(RepoProcessor, GitAwareProcessor):
    """Repository processor with Git awareness."""

    def __init__(self, *args, **kwargs):
        """Initialize Git-aware processor."""
        super().__init__(*args, **kwargs)
        self._incremental_state_file = ".chunker_state.json"

    def get_changed_files(
        self,
        repo_path: str,
        since_commit: str | None = None,
        branch: str | None = None,
    ) -> list[str]:
        """
        Get files changed since a commit or between branches.

        Args:
            repo_path: Path to repository root
            since_commit: Commit hash or reference (defaults to HEAD~1)
            branch: Branch to compare against (default: current branch)

        Returns:
            List of changed file paths relative to repo root
        """
        try:
            # One Repo per call, released via the context manager, rather than
            # a leaked handle. BadName from an unknown ``since_commit`` is left
            # to propagate so callers can fall back to a full scan.
            with self.git.Repo(repo_path) as repo:
                if branch:
                    diff = repo.head.commit.diff(branch)
                elif since_commit:
                    diff = repo.commit(since_commit).diff(repo.head.commit)
                elif repo.head.is_valid():
                    try:
                        diff = repo.commit("HEAD~1").diff(repo.head.commit)
                    except (self.git.BadName, self.git.GitCommandError):
                        # No previous commit (initial commit scenario)
                        return []
                else:
                    return []
                changed_files = []
                for item in diff:
                    path = item.b_path if item.b_path else item.a_path
                    if path and Path(repo_path, path).exists():
                        changed_files.append(path)
                return changed_files
        except self.git.InvalidGitRepositoryError:
            # Not a git repository, return empty list
            return []
        except self.git.GitCommandError as e:
            raise ChunkerError(f"Git error: {e}") from e

    def should_process_file(self, file_path: str, repo_path: str) -> bool:
        """
        Check if file should be processed based on git status and .gitignore.

        Args:
            file_path: Path to file
            repo_path: Path to repository root

        Returns:
            True if file should be processed
        """
        try:
            with self.git.Repo(repo_path) as repo:
                try:
                    repo.git.check_ignore(file_path)
                    return False
                except self.git.GitCommandError:
                    pass
                rel_path = Path(file_path).relative_to(repo_path)
                tracked_files = {path for path, _stage in repo.index.entries.keys()}
                if rel_path.as_posix() not in tracked_files:
                    return rel_path.as_posix() in repo.untracked_files
                return True
        except (FileNotFoundError, IndexError, KeyError):
            return True

    def get_file_history(
        self,
        file_path: str,
        repo_path: str,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """
        Get commit history for a file.

        Args:
            file_path: Path to file
            repo_path: Path to repository root
            limit: Maximum number of commits

        Returns:
            List of commit info dicts with hash, author, date, message
        """
        try:
            with self.git.Repo(repo_path) as repo:
                rel_path = Path(file_path).relative_to(repo_path)
                commits = list(
                    repo.iter_commits(paths=rel_path.as_posix(), max_count=limit)
                )
            history = [
                {
                    "hash": commit.hexsha,
                    "author": str(commit.author),
                    "date": commit.committed_datetime.isoformat(),
                    "message": commit.message.strip(),
                }
                for commit in commits
            ]
            return history
        except (FileNotFoundError, IndexError, KeyError) as e:
            raise ChunkerError(f"Error getting file history: {e}") from e

    def load_gitignore_patterns(self, repo_path: str) -> list[str]:
        """
        Load and parse .gitignore patterns.

        Args:
            repo_path: Path to repository root

        Returns:
            List of gitignore patterns
        """
        patterns = []

        # Load patterns from .gitignore file
        gitignore_path = Path(repo_path) / ".gitignore"
        if gitignore_path.exists():
            # read_ignore_patterns skips non-regular files without opening them.
            patterns.extend(RepoProcessor.read_ignore_patterns(gitignore_path))

        # Load patterns from global excludes file
        excludes_path = self._get_global_excludes_path(repo_path)
        if excludes_path and excludes_path.exists():
            patterns.extend(RepoProcessor.read_ignore_patterns(excludes_path))

        return patterns

    def _get_global_excludes_path(self, repo_path: str) -> Path | None:
        """Get the path to the global excludes file."""
        try:
            with self.git.Repo(repo_path) as repo:
                # Check if repository is bare
                if repo.bare:
                    return None
                config_reader = repo.config_reader()
                try:
                    excludes_file = config_reader.get_value("core", "excludesfile")
                    if excludes_file:
                        return Path(excludes_file).expanduser()
                except (KeyError, AttributeError, NoOptionError):
                    # No excludesfile configured, which is normal
                    pass
        except (
            OSError,
            FileNotFoundError,
            IndexError,
            self.git.InvalidGitRepositoryError,
        ):
            pass
        return None

    def save_incremental_state(
        self,
        repo_path: str,
        state: dict[str, Any],
    ) -> None:
        """
        Save incremental processing state.

        Args:
            repo_path: Path to repository root
            state: State to save (last commit, file hashes, etc.)
        """
        state_path = Path(repo_path) / self._incremental_state_file
        try:
            with Path(state_path).open("w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
        except (OSError, FileNotFoundError, IndexError):
            pass

    def load_incremental_state(self, repo_path: str) -> dict[str, Any] | None:
        """
        Load incremental processing state.

        Args:
            repo_path: Path to repository root

        Returns:
            Saved state or None
        """
        state_path = Path(repo_path) / self._incremental_state_file
        if state_path.exists():
            try:
                with Path(state_path).open("r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, FileNotFoundError, IndexError):
                pass
        return None

    def get_processable_files(
        self,
        repo_path: str,
        file_pattern: str | None = None,
        exclude_patterns: list[str] | None = None,
    ) -> list[Path]:
        """
        Override to use gitignore patterns.

        Args:
            repo_path: Path to repository root
            file_pattern: Glob pattern for files to include
            exclude_patterns: List of glob patterns to exclude

        Returns:
            List of file paths
        """
        files = super().get_processable_files(repo_path, file_pattern, exclude_patterns)
        resolved_root = Path(repo_path).resolve()
        try:
            # One Repo for the whole batch (released via the context manager),
            # rather than a fresh git.Repo per file.
            with self.git.Repo(repo_path) as repo:
                # Check if repository is bare
                if repo.bare:
                    raise ChunkerError(
                        f"Cannot process bare repository: {repo_path}. "
                        "Bare repositories have no working tree to process.",
                    )
                gitignore_patterns = self.load_gitignore_patterns(repo_path)
                if gitignore_patterns:
                    gitignore_spec = pathspec.PathSpec.from_lines(
                        "gitwildmatch",
                        gitignore_patterns,
                    )
                    gitignore_path = Path(repo_path) / ".gitignore"
                    if gitignore_path.exists() and not gitignore_path.is_file():
                        # git opens .gitignore itself and blocks on a FIFO, so
                        # the git-backed filter below would hang. Apply only
                        # the patterns read here (treesitter-chunker#435).
                        logger.warning(
                            "Skipping git ignore checks for %s: %s is not a "
                            "regular file",
                            repo_path,
                            gitignore_path,
                        )
                        return [
                            f
                            for f in files
                            if not gitignore_spec.match_file(
                                f.relative_to(resolved_root).as_posix()
                            )
                        ]
                    return self._filter_tracked_files(
                        repo,
                        resolved_root,
                        files,
                        gitignore_spec,
                    )
        except (
            FileNotFoundError,
            IndexError,
            KeyError,
            self.git.InvalidGitRepositoryError,
        ):
            pass
        return files

    def _filter_tracked_files(
        self,
        repo,
        resolved_root: Path,
        files: list[Path],
        gitignore_spec: pathspec.PathSpec,
    ) -> list[Path]:
        """Filter ``files`` down to tracked/untracked, non-ignored paths.

        The git-ignore membership is resolved with a *single* batched
        ``git check-ignore`` invocation (``Repo.ignored``) for the whole file
        set instead of spawning one ``check-ignore`` subprocess per file.
        """
        rel_paths = [f.relative_to(resolved_root).as_posix() for f in files]

        ignored: set[str] = set()
        # Batch the check-ignore query so a huge file set (tens of thousands of
        # paths, e.g. an unfiltered node_modules) cannot exceed the OS ARG_MAX
        # command-line limit — which would raise OSError from subprocess and
        # bypass the GitCommandError handler entirely (Gemini panel finding).
        # This still spawns O(files/BATCH) subprocesses, not one-per-file.
        _IGNORE_BATCH = 1000
        for i in range(0, len(rel_paths), _IGNORE_BATCH):
            batch = rel_paths[i : i + _IGNORE_BATCH]
            try:
                ignored.update(repo.ignored(*batch))
            except (self.git.GitCommandError, OSError):
                # OSError covers ARG_MAX/E2BIG on pathological batches; skip the
                # ignore filter for that batch rather than crashing the scan.
                continue

        tracked = {path for path, _stage in repo.index.entries.keys()}
        untracked = set(repo.untracked_files)

        filtered: list[Path] = []
        for file_path, rel_path in zip(files, rel_paths, strict=False):
            if gitignore_spec.match_file(rel_path):
                continue
            if rel_path in ignored:
                continue
            if rel_path in tracked or rel_path in untracked:
                filtered.append(file_path)
        return filtered

    def watch_repository(
        self,
        repo_path: str,
        on_update,
        poll_interval: float = 1.0,
        stop_event: threading.Event | None = None,
        max_iterations: int | None = None,
    ) -> None:
        """
        Watch a repository for changes and emit deltas via callback.

        on_update signature: (deltas: dict) -> None
        deltas keys: nodes_added, nodes_updated, nodes_removed, edges, spans

        The loop is bounded so it never spins unattended:

        * ``stop_event`` — when supplied, the loop checks it before each poll
          and uses it as an interruptible sleep, so callers can stop the watch
          cleanly from another thread.
        * ``max_iterations`` — hard cap on the number of poll iterations.
        * A non-git ``repo_path`` has no commit cursor to advance, so it is
          scanned exactly once rather than being busy-looped forever.
        """
        repo_root = Path(repo_path).resolve()
        if not repo_root.exists():
            raise ChunkerError(f"Repository path does not exist: {repo_root}")

        last_state = self.load_incremental_state(str(repo_root)) or {}
        last_commit = last_state.get("last_commit")

        try:
            repo = self.git.Repo(repo_root)
        except Exception:
            repo = None

        known_ids: set[str] = set()
        iterations = 0
        try:
            while True:
                if stop_event is not None and stop_event.is_set():
                    break

                changed_files = self._collect_watch_changes(
                    repo, repo_root, last_commit
                )
                deltas = self._build_watch_deltas(repo_root, changed_files, known_ids)
                try:
                    on_update(deltas)
                except Exception:
                    pass

                # Update last_commit cursor.
                try:
                    if repo and repo.head.is_valid():
                        last_commit = repo.head.commit.hexsha
                        self.save_incremental_state(
                            str(repo_root),
                            {"last_commit": last_commit},
                        )
                except Exception:
                    pass

                iterations += 1
                if max_iterations is not None and iterations >= max_iterations:
                    break
                if repo is None:
                    # Non-git directory: nothing to poll for incrementally, so
                    # do not busy-loop — one scan is all we can do.
                    break
                if stop_event is not None:
                    # Interruptible sleep; returns True as soon as it is set.
                    if stop_event.wait(poll_interval):
                        break
                else:
                    from time import sleep

                    sleep(poll_interval)
        finally:
            if repo is not None:
                repo.close()

    def _collect_watch_changes(
        self,
        repo,
        repo_root: Path,
        last_commit: str | None,
    ) -> list[str]:
        """Return the relative paths to (re)chunk for one watch iteration."""
        if repo is not None:
            try:
                if last_commit:
                    return self.get_changed_files(
                        str(repo_root),
                        since_commit=last_commit,
                    )
                # First run against a git repo: process everything.
                return [
                    str(p.relative_to(repo_root))
                    for p in self.get_processable_files(str(repo_root))
                ]
            except Exception:
                # A stale/rewritten last_commit makes get_changed_files raise
                # (BadName/ValueError). Returning [] here would skip every file
                # AND the caller would still advance last_commit to HEAD, so all
                # updates since the stale commit are lost forever (Gemini panel
                # finding). Fall back to a FULL scan — mirroring the batch path's
                # `changed_files = None` behaviour — so nothing is dropped.
                try:
                    return [
                        str(p.relative_to(repo_root))
                        for p in self.get_processable_files(str(repo_root))
                    ]
                except Exception:
                    return []
        # Non-git directory fallback: process all files.
        return [
            str(p.relative_to(repo_root))
            for p in self.get_processable_files(str(repo_root))
        ]

    def _build_watch_deltas(
        self,
        repo_root: Path,
        changed_files: list[str],
        known_ids: set[str],
    ) -> dict[str, Any]:
        """Chunk the changed files and assemble the delta payload."""
        from chunker.core import chunk_text
        from chunker.graph.xref import build_xref

        nodes_added: list[dict] = []
        nodes_updated: list[dict] = []
        nodes_removed: list[str] = []
        errors: list[dict[str, str]] = []
        all_chunks = []
        for rel in changed_files:
            path = repo_root / rel
            ext = path.suffix.lower()
            language = self._language_extensions.get(ext)
            # is_file() also skips FIFOs and devices, which would block on
            # open (treesitter-chunker#435).
            if not language or not path.is_file():
                continue
            try:
                content = path.read_bytes().decode("utf-8")
            except UnicodeDecodeError as exc:
                errors.append(
                    {"file": rel, "error": str(exc), "type": type(exc).__name__}
                )
                continue
            except Exception:
                continue
            # Parsing is delegated to chunk_text, which acquires parsers through
            # the frozen thread-local ``get_parser`` API (chunker.parser); this
            # module never holds a shared cached Parser of its own.
            try:
                chunks = chunk_text(content, language, str(path))
            except ParsingError as exc:
                errors.append(
                    {"file": rel, "error": str(exc), "type": type(exc).__name__}
                )
                continue
            all_chunks.extend(chunks)
            for c in chunks:
                node = {
                    "id": c.node_id or c.chunk_id,
                    "file": c.file_path,
                    "lang": c.language,
                    "symbol": c.symbol_id,
                    "kind": c.node_type,
                    "attrs": c.metadata or {},
                }
                if node["id"] in known_ids:
                    nodes_updated.append(node)
                else:
                    nodes_added.append(node)
                    known_ids.add(node["id"])

        _nodes, edges = build_xref(all_chunks)
        spans = [
            {
                "file_id": getattr(c, "file_id", ""),
                "symbol_id": getattr(c, "symbol_id", None),
                "start_byte": getattr(c, "byte_start", 0),
                "end_byte": getattr(c, "byte_end", 0),
            }
            for c in all_chunks
        ]

        return {
            "nodes_added": nodes_added,
            "nodes_updated": nodes_updated,
            "nodes_removed": nodes_removed,
            "edges": edges,
            "spans": spans,
            "errors": errors,
        }
