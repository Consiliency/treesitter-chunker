#!/usr/bin/env python3
"""Fetch the requested source grammars."""

import math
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
FETCH_BACKOFF_DELAYS: tuple[float, ...] = (1.0, 2.0)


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


def _validate_retry_policy(
    max_attempts: int, backoff_delays: Sequence[float]
) -> tuple[float, ...]:
    if (
        isinstance(max_attempts, bool)
        or not isinstance(max_attempts, int)
        or not 1 <= max_attempts <= FETCH_MAX_ATTEMPTS
    ):
        raise ValueError(
            f"max_attempts must be an integer from 1 to {FETCH_MAX_ATTEMPTS}"
        )
    delays: list[float] = []
    for delay in backoff_delays:
        if (
            isinstance(delay, bool)
            or not isinstance(delay, (int, float))
            or not math.isfinite(delay)
            or delay < 0
        ):
            raise ValueError(f"Invalid backoff delay: {delay!r}")
        delays.append(float(delay))
    if max_attempts > 1 and not delays:
        raise ValueError("backoff_delays must not be empty when max_attempts > 1")
    return tuple(delays)


def _fetch_grammar_with_retries(
    manager: grammar_manager.TreeSitterGrammarManager,
    language: str,
    *,
    max_attempts: int,
    delays: tuple[float, ...],
    sleep_fn: Callable[[float], None],
) -> bool:
    for attempt in range(1, max_attempts + 1):
        result = manager.fetch_grammar(language, strict_pull=True)
        if result is True:
            return True
        if result is not False:
            raise TypeError(
                f"fetch_grammar({language!r}) must return bool, "
                f"got {type(result).__name__}"
            )
        if attempt < max_attempts:
            delay = delays[min(attempt - 1, len(delays) - 1)]
            print(
                f"Fetch attempt {attempt}/{max_attempts} failed for grammar "
                f"{language!r}; retrying in {delay:g}s",
                file=sys.stderr,
            )
            sleep_fn(delay)
    return False


def fetch_grammars(
    manager: grammar_manager.TreeSitterGrammarManager,
    languages: list[str],
    *,
    max_attempts: int = FETCH_MAX_ATTEMPTS,
    backoff_delays: Sequence[float] = FETCH_BACKOFF_DELAYS,
    sleep: Callable[[float], None] | None = None,
) -> list[str]:
    delays = _validate_retry_policy(max_attempts, backoff_delays)
    sleep_fn = time.sleep if sleep is None else sleep
    fetched = []
    for language in languages:
        url = REPOSITORIES.get(language)
        if url is None:
            print(f"Unknown grammar language: {language!r}", file=sys.stderr)
            continue
        manager.add_grammar(language, url)
        if _fetch_grammar_with_retries(
            manager,
            language,
            max_attempts=max_attempts,
            delays=delays,
            sleep_fn=sleep_fn,
        ):
            fetched.append(language)
        else:
            unit = "attempt" if max_attempts == 1 else "attempts"
            print(
                f"Failed to fetch grammar {language!r} after {max_attempts} {unit}",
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
