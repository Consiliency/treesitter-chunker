#!/usr/bin/env python3
"""Fetch the requested source grammars."""

import os
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from chunker.grammar import manager as grammar_manager

REPOSITORIES = {
    "python": "https://github.com/tree-sitter/tree-sitter-python",
    "javascript": "https://github.com/tree-sitter/tree-sitter-javascript",
    "rust": "https://github.com/tree-sitter/tree-sitter-rust",
}
FETCH_MAX_ATTEMPTS = 3
FETCH_BACKOFF_DELAYS = (1.0, 2.0)
# Recognised Git messages, in lowercase, for failures not worth retrying.
PERMANENT_GIT_ERRORS = (
    "repository not found",
    "could not read username",
    "authentication failed",
    "permission denied",
    "no space left on device",
    "read-only file system",
    "not possible to fast-forward",
    "divergent branches",
    "would be overwritten by merge",
)


def grammar_request() -> tuple[grammar_manager.TreeSitterGrammarManager, list[str]]:
    root = Path(__file__).resolve().parents[1]
    # Allow CI to direct builds into an in-package directory for wheels.
    build_override = os.getenv("CHUNKER_GRAMMAR_BUILD_DIR")
    build = Path(build_override) if build_override else root / "build"
    languages = os.getenv("CHUNKER_WHEEL_LANGS", "python,javascript,rust").split(",")
    manager = grammar_manager.TreeSitterGrammarManager(
        grammars_dir=root / "grammars", build_dir=build
    )
    return manager, languages


def _last_error(
    manager: grammar_manager.TreeSitterGrammarManager, language: str
) -> str:
    info = manager.get_grammar_info(language)
    return (info.error if info else None) or ""


def _may_recover(error: str) -> bool:
    """Return whether a fetch failed in a way worth retrying."""
    return error.startswith(("Git clone failed:", "Git pull failed:")) and not any(
        message in error.lower() for message in PERMANENT_GIT_ERRORS
    )


def fetch_grammars(
    manager: grammar_manager.TreeSitterGrammarManager,
    languages: list[str],
    *,
    backoff_delays: Sequence[float] = FETCH_BACKOFF_DELAYS,
    sleep: Callable[[float], None] | None = None,
) -> list[str]:
    """Fetch each language, retrying after each delay up to the attempt limit."""
    delays = backoff_delays[: FETCH_MAX_ATTEMPTS - 1]
    fetched = []
    for language in languages:
        url = REPOSITORIES.get(language)
        if url is None:
            print(f"Unknown grammar language: {language!r}", file=sys.stderr)
            continue
        manager.add_grammar(language, url)
        attempt = 1
        while not (success := manager.fetch_grammar(language, strict_pull=True)):
            error = _last_error(manager, language)
            if attempt > len(delays) or not _may_recover(error):
                break
            delay = delays[attempt - 1]
            print(
                f"Fetch attempt {attempt} failed for grammar {language!r}; "
                f"retrying in {delay:g}s",
                file=sys.stderr,
            )
            (sleep or time.sleep)(delay)
            # A failed clone leaves nothing here, so a checkout that appeared since
            # belongs to another process. Another attempt would update it.
            if (
                error.startswith("Git clone failed:")
                and (manager.grammars_dir / f"tree-sitter-{language}").exists()
            ):
                break
            attempt += 1
        if success:
            fetched.append(language)
        else:
            print(
                f"Failed to fetch grammar {language!r} (attempts: {attempt})",
                file=sys.stderr,
            )
    return fetched


def main() -> int:
    manager, languages = grammar_request()
    if fetch_grammars(manager, languages) != languages:
        return 1
    print("Fetched grammars:", languages, "into", manager.grammars_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
