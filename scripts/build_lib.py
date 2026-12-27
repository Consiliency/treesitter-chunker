#!/usr/bin/env python3
"""Build the requested source grammars as individual shared libraries."""

import sys

from chunker.grammar.manager import TreeSitterGrammarManager
from chunker.grammar_management._local_grammar import native_library_suffix

if __package__:
    from .fetch_grammars import fetch_grammars, grammar_request
else:
    from fetch_grammars import fetch_grammars, grammar_request


def build_grammar(manager: TreeSitterGrammarManager, language: str) -> bool:
    artifact = manager.build_dir / f"{language}{native_library_suffix()}"
    previous_mtime = artifact.stat().st_mtime_ns if artifact.is_file() else None
    if not manager.build_grammar(language):
        print(f"Failed to build grammar {language!r}", file=sys.stderr)
        return False

    # A cached library cannot establish that this build produced an artifact.
    if artifact.is_file():
        info = artifact.stat()
        if info.st_size > 0 and info.st_mtime_ns != previous_mtime:
            return True
    print(
        f"Build of grammar {language!r} produced no library artifact at {artifact}",
        file=sys.stderr,
    )
    return False


def main() -> int:
    manager, languages = grammar_request()
    fetched = fetch_grammars(manager, languages)
    built = [language for language in fetched if build_grammar(manager, language)]
    if built != languages:
        return 1
    print("Built grammars:", languages, "to", manager.build_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
