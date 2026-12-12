#!/usr/bin/env python3
"""Fetch the requested source grammars."""

import os
import sys
from pathlib import Path

from chunker.grammar import manager as grammar_manager

REPOSITORIES = {
    "python": "https://github.com/tree-sitter/tree-sitter-python",
    "javascript": "https://github.com/tree-sitter/tree-sitter-javascript",
    "rust": "https://github.com/tree-sitter/tree-sitter-rust",
}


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


def fetch_grammars(
    manager: grammar_manager.TreeSitterGrammarManager, languages: list[str]
) -> list[str]:
    fetched = []
    for language in languages:
        url = REPOSITORIES.get(language)
        if url is None:
            print(f"Unknown grammar language: {language!r}", file=sys.stderr)
            continue
        manager.add_grammar(language, url)
        if manager.fetch_grammar(language, strict_pull=True):
            fetched.append(language)
        else:
            print(f"Failed to fetch grammar {language!r}", file=sys.stderr)
    return fetched


def main() -> int:
    manager, languages = grammar_request()
    if fetch_grammars(manager, languages) != languages:
        return 1
    print("Fetched grammars:", languages, "into", manager.grammars_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
