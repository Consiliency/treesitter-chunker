"""The `[sql]` table of `.chunkerrc`, which says what dialect `.sql` files have.

A file name does not tell the dialect. So `.sql` files have the language `sql`, unless
the nearest `.chunkerrc` with a `[sql]` table says that they are PostgreSQL.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from fnmatch import fnmatchcase
from itertools import accumulate
from operator import or_
from pathlib import Path
from threading import Lock
from typing import Any

from chunker.exceptions import ConfigurationError

LANGUAGES = {"generic": "sql", "postgres": "postgres"}

# Finds the table in a file that is not valid TOML, also after a byte order mark.
_SQL_LINE = re.compile(
    rb"""(?:^|[\r\n])[\xef\xbb\xbf\xff\xfe \t]*\[+[ \t]*["']?sql["']?[ \t]*(?:[\].\r\n]|$)"""
)


@dataclass(frozen=True)
class _SqlTable:
    file: Path
    language: str
    overrides: tuple[tuple[list[str], str], ...]

    def language_of(self, path: Path) -> str:
        if not self.overrides:
            return self.language
        parts = path.relative_to(self.file.parent).parts
        for pattern, language in reversed(self.overrides):
            if _matches(parts, pattern):
                return language
        return self.language


class SqlSetting:
    """Decides the language of `.sql` files. Use one object for a whole run.

    It looks at each folder once, from the folder of the file up to the first one with
    `.git`, but never above `scan_root`. With a `dialect` it does not search.
    """

    def __init__(
        self, scan_root: str | Path | None = None, dialect: str | None = None
    ) -> None:
        if dialect is not None and dialect not in LANGUAGES:
            msg = f"Unsupported sql_dialect: {dialect}"
            raise ValueError(msg)
        self.dialect = dialect
        self._scan_root = None if scan_root is None else Path(scan_root).resolve()
        self._resolved: dict[Path, Path] = {}
        # A wrong file is kept as its error, so that it is not read again.
        self._tables: dict[Path, _SqlTable | ConfigurationError | None] = {}
        self._used: set[Path] = set()
        self._lock = Lock()

    def language(self, path: str | Path) -> str:
        """Return `sql` or `postgres` for a `.sql` file.

        Raises `ConfigurationError` if the `.chunkerrc` that decides is wrong.
        """
        if self.dialect is not None:
            return LANGUAGES[self.dialect]
        path = Path(path)
        with self._lock:
            folder = self._resolved.get(path.parent)
            if folder is None:
                folder = self._resolved[path.parent] = path.parent.resolve()
            table = self._find(folder)
            if table is None:
                return LANGUAGES["generic"]
            if isinstance(table, ConfigurationError):
                raise table.with_traceback(None)
            self._used.add(table.file)
        return table.language_of(folder / path.name)

    def run_field(self) -> dict[str, Any]:
        """Return the `run` field of Boundary IR that says what decided."""
        if self.dialect is not None:
            return {"sql": {"source": "explicit", "dialect": self.dialect}}
        if not self._used or self._scan_root is None:
            return {}
        files = sorted(
            file.relative_to(self._scan_root).as_posix() for file in self._used
        )
        return {"sql": {"source": "config", "files": files}}

    def _find(self, folder: Path) -> _SqlTable | ConfigurationError | None:
        if self._scan_root and not folder.is_relative_to(self._scan_root):
            return None
        passed = []
        while folder not in self._tables:
            passed.append(folder)
            table: _SqlTable | ConfigurationError | None
            try:
                table = _read_table(folder / ".chunkerrc")
            except ConfigurationError as exc:
                table = exc
            if (
                table is not None
                or folder in (self._scan_root, folder.parent)
                or os.path.lexists(folder / ".git")
            ):
                self._tables[folder] = table
            else:
                folder = folder.parent
        found = self._tables[folder]
        self._tables.update(dict.fromkeys(passed, found))
        return found


def sql_language(path: str | Path, scan_root: str | Path | None = None) -> str:
    """Return the language of one `.sql` file. For more files, share a `SqlSetting`."""
    return SqlSetting(scan_root).language(path)


def _read_table(file: Path) -> _SqlTable | None:
    if not file.is_file():
        return None
    try:
        data = file.read_bytes()
    except OSError as exc:
        msg = f"Cannot read the file: {exc.strerror}"
        raise ConfigurationError(msg, str(file)) from exc
    try:
        config = tomllib.loads(data.decode())
    except (ValueError, RecursionError) as exc:
        # Without the table this is no error, as it was before the table existed. Some
        # editors on Windows write UTF-16, which has a zero byte after each letter.
        if not _SQL_LINE.search(data.replace(b"\0", b"")):
            return None
        msg = f"The file has a [sql] table but is not valid TOML: {exc}"
        raise ConfigurationError(msg, str(file)) from exc
    if "sql" not in config:
        return None
    try:
        return _parse_table(file, config["sql"])
    except ValueError as exc:
        raise ConfigurationError(str(exc), str(file)) from exc


def _parse_table(file: Path, table: Any) -> _SqlTable:
    _check_keys(table, "[sql]", {"dialect", "overrides"})
    overrides = table.get("overrides", [])
    if not isinstance(overrides, list):
        msg = "overrides in [sql] must be a list"
        raise ValueError(msg)
    parsed = []
    for number, override in enumerate(overrides, 1):
        where = f"override {number} in [sql]"
        _check_keys(override, where, {"path", "dialect"})
        for key in ("path", "dialect"):
            if key not in override:
                msg = f"{where} has no {key}"
                raise ValueError(msg)
        parsed.append(
            (
                _parse_pattern(override["path"], where),
                _parse_dialect(override["dialect"], where),
            )
        )
    language = _parse_dialect(table.get("dialect", "generic"), "[sql]")
    return _SqlTable(file, language, tuple(parsed))


def _check_keys(table: Any, where: str, known: set[str]) -> None:
    if not isinstance(table, dict):
        msg = f"{where} must be a table"
        raise ValueError(msg)
    unknown = sorted(table.keys() - known)
    if unknown:
        msg = f"{where} has the unknown key {unknown[0]!r:.60}"
        raise ValueError(msg)


def _parse_dialect(value: Any, where: str) -> str:
    if not isinstance(value, str) or value not in LANGUAGES:
        msg = f'dialect of {where} must be "postgres" or "generic", not {value!r:.60}'
        raise ValueError(msg)
    return LANGUAGES[value]


def _parse_pattern(value: Any, where: str) -> list[str]:
    """Split a pattern at its slashes. Refuse one that could never match as meant."""
    if isinstance(value, str) and "\\" not in value:
        pattern = value.split("/")
        if not any(
            segment in ("", ".", "..") or ("**" in segment and segment != "**")
            for segment in pattern
        ):
            # At the end, `**` stands for files, so for at least one name.
            return [*pattern, "*"] if pattern[-1] == "**" else pattern
    msg = (
        f"path of {where} must be relative to the folder of this file, with / between "
        f'names and ** only as a whole name, as in "old/**", not {value!r:.60}'
    )
    raise ValueError(msg)


def _matches(parts: Sequence[str], pattern: list[str]) -> bool:
    """Match a path. `**` is any number of names, and the rest is as in `fnmatch`.

    `PurePath.full_match` is not used, because a pattern with many `*` in one name can
    keep it busy for years, and the pattern can come from an unknown repository.
    """
    # Item i says whether the pattern so far matches the first i names.
    reached = [True] + [False] * len(parts)
    for segment in pattern:
        if segment == "**":
            reached = list(accumulate(reached, or_))
        else:
            reached = [False] + [
                before and fnmatchcase(part, segment)
                for before, part in zip(reached, parts, strict=False)
            ]
    return reached[-1]
