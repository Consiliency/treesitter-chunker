"""Hide psql script syntax so that a SQL grammar can read the file.

Many ``.sql`` files are scripts for the ``psql`` client. They hold backslash
commands, ``:name`` variables and inline COPY data, none of which is SQL.
:func:`mask_psql` overwrites each of them with the same number of bytes, so
every offset in the masked text is also an offset in the original file.

The rules follow psql's own scanners in the PostgreSQL 18 source,
``psqlscan.l`` for SQL and ``psqlscanslash.l`` for backslash commands. Like
psql by default, they assume ``standard_conforming_strings`` is on, so a
backslash is an ordinary character in a plain ``'...'`` string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, NamedTuple

SkipKind = Literal["command", "variable", "copy_data", "unterminated"]


@dataclass(frozen=True)
class SkippedSpan:
    """Bytes ``start`` to ``end`` of the original file, which are not SQL."""

    kind: SkipKind
    start: int
    end: int


@dataclass(frozen=True)
class MaskedSource:
    """Masked text, as long as the original, and what was masked in it."""

    text: bytes
    spans: tuple[SkippedSpan, ...]


# In every pattern a repeat that could backtrack is possessive ("++", "*+"),
# which keeps the scan linear on hostile input.
_TOKEN = re.compile(
    rb"""
      (?P<space>(?:\s++|--[^\r\n]*+)++)
    | (?P<comment>/\*)
    | (?P<string>[bBeEnNxX]?'|[uU]&')
    | (?P<quoted_name>(?:[uU]&)?")
    | (?P<dollar>\$(?:[A-Za-z_\x80-\xff][\w\x80-\xff]*+)?\$)
    # Letters and "$" right after a number belong to it, as in "1a$$".
    | (?P<number>\$?[0-9]++(?:[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)?)
    | (?P<word>[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)
    | (?P<colons>::|:=)
    | (?P<variable>:(?:
          [\w\x80-\xff]++
        | '[\w\x80-\xff]++'
        | "[\w\x80-\xff]++"
        | \{\?[\w\x80-\xff]++\}
      ))
    | (?P<escaped>(?:\\:)++|\\;)
    | (?P<command>\\[^\s\\]*+)
    | (?P<other>.)
    """,
    re.VERBOSE | re.DOTALL,
)

# What can end a quoted token, or look as if it did.
_PLAIN_STRING_STOP = re.compile(rb"''|'")
_ESCAPE_STRING_STOP = re.compile(rb"\\.|''|'", re.DOTALL)
_QUOTED_NAME_STOP = re.compile(rb'""|"')
_COMMENT_MARKER = re.compile(rb"/\*|\*/")
# A string goes on after its closing quote if only whitespace holding a newline
# separates it from the next quote.
_STRING_CONTINUES = re.compile(
    rb"[ \t\f\v]*+(?:--[^\r\n]*+)?+[\r\n](?:\s++|--[^\r\n]*+[\r\n])*+'",
)

# The arguments of a backslash command: up to the next backslash outside
# quotes. The match is limited to one line, which also ends an open quote.
_ARGUMENTS = re.compile(
    rb"""(?:
        [^\\'"`]++
      | '(?:[^'\\]++|\\.?|'')*+(?:'|\Z)
      | "[^"]*+(?:"|\Z)
      | `[^`]*+(?:`|\Z)
    )*+""",
    re.VERBOSE | re.DOTALL,
)
# "\g |program" and the like pass the rest of the line to the shell.
_PIPE = re.compile(rb"\s*+(?:\([^)]*+\)\s*+)?+\|")
_PIPE_COMMANDS = frozenset({b"g", b"gx", b"o", b"out", b"w", b"write"})
_WHOLE_LINE_COMMANDS = frozenset(
    {b"!", b"copy", b"ef", b"ev", b"h", b"help", b"sf", b"sf+", b"sv", b"sv+"}
    | {b"unrestrict"},
)
# Commands after which psql starts a new statement: it sends the text read so
# far, or drops it if there is nothing to send it for.
_SENDING_COMMANDS = frozenset(
    {b"g", b"gx", b"gset", b"gexec", b"gdesc", b"crosstabview", b"watch"}
    | {b"parse", b"close_prepared", b"sendpipeline", b"startpipeline"}
    | {b"syncpipeline", b"endpipeline", b"flush", b"flushrequest", b"getresults"},
)

_COPY_COMMAND_FROM_STDIN = re.compile(
    rb"""\s*+(?:binary\s++)?
    (?:(?:"[^"]*+")++|[^\s.,()"]++)\s*+
    (?:\.\s*+(?:(?:"[^"]*+")++|[^\s.,()"]++)\s*+)?+
    (?:\((?:"[^"]*+"|[^")])*+\)\s*+)?+
    from\s++(?:stdin|stdout)(?:[\s;]|\Z)""",
    re.VERBOSE | re.IGNORECASE,
)
# psql stops at the first such line in every format. In CSV that holds even
# inside a quoted field.
_COPY_END = re.compile(rb"^\\\.(?=\r?(?:\n|\Z))", re.MULTILINE)

# The grammar takes only a number after these words, or in the parentheses
# after these types. It takes only a string after _STRING_AFTER.
_NUMBER_AFTER = frozenset(
    {b"absolute", b"backward", b"cache", b"cost", b"fetch", b"forward"}
    | {b"increment", b"limit", b"maxvalue", b"minvalue", b"modulus", b"move"}
    | {b"relative", b"remainder", b"restart", b"rows", b"start", b"statistics"}
    | {b"sysid"},
)
_NUMBER_IN = frozenset(
    {b"bit", b"char", b"character", b"decimal", b"float", b"interval", b"nchar"}
    | {b"numeric", b"second", b"time", b"timestamp", b"varchar", b"varying"}
    | {b"current_time", b"current_timestamp", b"localtime", b"localtimestamp"},
)
_STRING_AFTER = frozenset({b"password", b"until"})
_JSON_OBJECT = frozenset({b"json_object", b"json_objectagg"})

_BLANK = bytes(byte if byte in b"\r\n" else 0x20 for byte in range(256))
# The bytes of a variable name may not be valid UTF-8, which the grammar needs.
_ASCII = bytes(byte if byte < 0x80 else 0x5F for byte in range(256))

# Stands for any token that can end an expression, such as a number or string.
_OPERAND = b"0"
# psql looks at no more than this many words to recognize a statement.
_LEADING_WORDS = 8


class _Bracket(NamedTuple):
    """An open bracket, linked to the one around it."""

    kind: Literal["(", "[", "number(", "json(", "subscript["]
    # How many of the open brackets, this one included, are "(".
    parens: int
    outer: _Bracket | None


class _Statement(NamedTuple):
    """What the scan knows about the statement it is in."""

    bracket: _Bracket | None = None
    # The last token: a word in lower case, _OPERAND or one punctuation byte.
    # Empty at the start of a statement.
    previous: bytes = b""
    # The first words outside parentheses, in lower case.
    words: tuple[bytes, ...] = ()
    # Open BEGIN and CASE blocks in the body of a CREATE FUNCTION.
    blocks: int = 0


class _Masker:
    """One pass over the file. All positions are byte offsets into it."""

    def __init__(self, source: bytes) -> None:
        self.text = bytearray(source)
        self.spans: list[SkippedSpan] = []
        self.statement = _Statement()
        # The statement as it was at each open \if.
        self.conditions: list[_Statement] = []
        # COPY ... FROM STDIN statements waiting to be sent.
        self.copies = 0
        # Where the line after the last COPY data starts.
        self.copy_end = 0
        # The newline that ends the current line, or the end of the file. Kept
        # so that many commands on one long line do not each search for it.
        self.newline = -1

    def run(self) -> MaskedSource:
        text = self.text
        # psql skips a UTF-8 byte order mark.
        position = 3 if text.startswith(b"\xef\xbb\xbf") else 0
        while token := _TOKEN.match(text, position):
            kind = token.lastgroup
            start, position = token.span()
            if kind == "space":
                continue
            if kind == "word":
                self.word(token.group().lower())
            elif kind == "variable":
                self.variable(start, token.group())
            elif kind == "command":
                position = self.command(start, position)
            elif kind == "escaped":
                self.escaped(start, position)
            elif kind == "other":
                self.punctuation(token.group(), position)
            elif kind == "number":
                self.remember(_OPERAND)
            elif kind == "colons":
                self.remember(b":")
            else:
                end = self.quoted(kind, token.group(), position)
                if end is None:
                    # The server cannot read this text, so it is not SQL. Data
                    # of an earlier COPY on the same line can lie inside it.
                    self.spans = [span for span in self.spans if span.start < start]
                    self.skip("unterminated", start, len(text))
                    break
                position = end
        self.spans.sort(key=lambda span: span.start)
        return MaskedSource(bytes(text), tuple(self.spans))

    def skip(
        self,
        kind: SkipKind,
        start: int,
        end: int,
        replacement: bytes | None = None,
    ) -> None:
        """Record a span and blank it, or put equally long text in its place."""
        if replacement is None:
            replacement = bytes(self.text[start:end].translate(_BLANK))
        self.text[start:end] = replacement
        self.spans.append(SkippedSpan(kind, start, end))

    def remember(self, token: bytes) -> None:
        self.statement = self.statement._replace(previous=token)

    # Quoted text

    def quoted(self, kind: str | None, opener: bytes, position: int) -> int | None:
        """Return the end of the quoted text or comment, or None if it is open."""
        if kind == "comment":
            return self.comment(position)
        self.remember(_OPERAND)
        if kind == "dollar":
            found = self.text.find(opener, position)
            return None if found < 0 else found + len(opener)
        if kind == "quoted_name":
            return self.closing_quote(_QUOTED_NAME_STOP, position)
        if opener[0] not in b"eE":
            return self.closing_quote(_PLAIN_STRING_STOP, position)
        # psql scans line by line and forgets on the next line that this was an
        # E string. The server does not. Follow the server: a file that depends
        # on the difference does not work in psql anyway.
        while (end := self.closing_quote(_ESCAPE_STRING_STOP, position)) is not None:
            more = _STRING_CONTINUES.match(self.text, end)
            if more is None:
                return end
            position = more.end()
        return None

    def closing_quote(self, stop: re.Pattern[bytes], position: int) -> int | None:
        for found in stop.finditer(self.text, position):
            if len(found.group()) == 1:
                return found.end()
        return None

    def comment(self, position: int) -> int | None:
        """Blank the markers of nested comments, which the grammar cannot read."""
        depth = 1
        for marker in _COMMENT_MARKER.finditer(self.text, position):
            depth += 1 if marker.group() == b"/*" else -1
            if depth == 0:
                return marker.end()
            self.text[marker.start() : marker.end()] = b"  "
        return None

    # SQL tokens

    def word(self, word: bytes) -> None:
        bracket, previous, words, blocks = self.statement
        if bracket is None or not bracket.parens:
            if len(words) < _LEADING_WORDS:
                words = (*words, word)
            if _creates_routine(words):
                # Semicolons in a BEGIN ATOMIC body do not end the statement.
                if word == b"begin" or (word == b"case" and blocks):
                    blocks += 1
                elif word == b"end" and blocks:
                    blocks -= 1
        # Read "RESTART WITH" and "INCREMENT BY" like "RESTART" and "INCREMENT".
        if word not in {b"with", b"by"} or previous not in {
            b"start",
            b"restart",
            b"increment",
        }:
            previous = word
        self.statement = _Statement(bracket, previous, words, blocks)

    def punctuation(self, char: bytes, position: int) -> None:
        bracket = self.statement.bracket
        parens = bracket.parens if bracket else 0
        previous = self.statement.previous
        if char == b";":
            self.remember(b"")
            if not parens and not self.statement.blocks:
                self.count_copy()
                self.send(position)
            return
        if char == b"(":
            kind: Literal["(", "number(", "json("] = "("
            if previous in _NUMBER_IN:
                kind = "number("
            elif previous in _JSON_OBJECT:
                kind = "json("
            bracket = _Bracket(kind, parens + 1, bracket)
        elif char == b"[":
            # After a value this is a subscript. Otherwise it is ARRAY[...] or
            # a list inside one.
            subscript = _ends_expression(previous) and previous != b"array"
            bracket = _Bracket("subscript[" if subscript else "[", parens, bracket)
        elif char == b")" and parens:
            while bracket and bracket.parens == parens:
                bracket = bracket.outer
        elif char == b"]" and bracket and bracket.kind in {"[", "subscript["}:
            bracket = bracket.outer
        self.statement = self.statement._replace(bracket=bracket, previous=char)

    def count_copy(self) -> None:
        """Note a COPY ... FROM STDIN at the end of its statement.

        psql 18 also counts an empty statement that follows a COPY, and then
        swallows SQL as data. That is a slip in psql, so it is not copied here.
        """
        words = self.statement.words
        if words[:1] == (b"copy",) and b"from" in words[1:-1]:
            source = words[words.index(b"from", 1) + 1]
            # The server reads "FROM STDOUT" as "FROM STDIN".
            self.copies += source in {b"stdin", b"stdout"}

    def variable(self, start: int, reference: bytes) -> None:
        bracket, previous, words, _ = self.statement
        kind = bracket.kind if bracket else ""
        # psql reads the ":n" in "a[1:n]" as a variable only when n is set, and
        # a file does not say which variables are set. Leave it: it is a slice
        # far more often. The same goes for "a[:n]" and JSON_OBJECT('k':v).
        # In "a[1:n + :m]" the ":m" cannot be a slice, so it is a variable.
        after_value = _ends_expression(previous)
        if (kind == "subscript[" and (after_value or previous == b"[")) or (
            kind == "json(" and after_value and previous != b"value"
        ):
            self.remember(b":")
            return
        name = reference.translate(_ASCII)
        size = len(name)
        if name[1:2] in {b"'", b'"'}:
            # :'name' becomes ':name', and :"name" becomes ":name".
            masked = name[1:2] + b":" + name[2:]
        elif name[1:2] == b"{":
            # psql puts TRUE or FALSE here.
            masked = b"true".ljust(size)
        elif not previous:
            # No statement starts with a name. The variable holds a prefix such
            # as EXPLAIN or a whole statement, so leave a gap.
            self.skip("variable", start, start + size)
            return
        elif previous in _NUMBER_AFTER or kind == "number(":
            masked = b"1" * size
        elif previous in _STRING_AFTER or (
            previous == b"is" and words[:1] == (b"comment",)
        ):
            masked = b"'" + b"x" * (size - 2) + b"'"
        else:
            # The underscore also keeps :table from becoming a keyword.
            masked = b"_" + name[1:]
        self.skip("variable", start, start + size, masked)
        self.remember(_OPERAND)

    # psql commands

    def escaped(self, start: int, end: int) -> None:
        r"""Handle ``\;`` and ``\:``, which put a plain ";" or ":" in the query."""
        count = (end - start) // 2
        char = self.text[start + 1 : start + 2]
        # Keep the colons of "\:\:" together, because they are a cast.
        self.skip("command", start, end, b" " * count + bytes(char) * count)
        if char == b":":
            self.remember(b":")
            return
        self.remember(b"")
        bracket = self.statement.bracket
        if not (bracket and bracket.parens) and not self.statement.blocks:
            self.count_copy()
            self.statement = _Statement()

    def command(self, start: int, position: int) -> int:
        """Mask one backslash command and return where the SQL goes on."""
        text = self.text
        line_end = self.next_newline(position)
        if text.endswith(b"\r", position, line_end):
            line_end -= 1
        name = bytes(text[start + 1 : position])
        # psql ignores case only for \copy.
        if name.lower() == b"copy":
            name = b"copy"
        if name in _WHOLE_LINE_COMMANDS or (
            name in _PIPE_COMMANDS and _PIPE.match(text, position, line_end)
        ):
            end = line_end
        else:
            # psql drops the rest of the line after a command it does not know.
            # Commands differ between versions, so treat all of them as known.
            arguments = _ARGUMENTS.match(text, position, line_end)
            end = arguments.end() if arguments else line_end
            if text.startswith(b"\\\\", end):
                end += 2
        reads_data = name == b"copy" and _COPY_COMMAND_FROM_STDIN.match(
            text,
            position,
            line_end,
        )
        sends = name in _SENDING_COMMANDS
        blank = text[start:end].translate(_BLANK)
        self.skip("command", start, end, b";" + bytes(blank[1:]) if sends else None)
        if sends:
            self.count_copy()
            self.send(end)
        elif reads_data:
            self.copy_data(end)
        elif name in {b"r", b"reset"}:
            self.copies = 0
            self.statement = _Statement()
        elif name == b"if":
            self.conditions.append(self.statement)
        elif name in {b"elif", b"else"} and self.conditions:
            # Both branches continue the text before the \if.
            self.statement = self.conditions[-1]
        elif name == b"endif" and self.conditions:
            self.conditions.pop()
        return end

    def next_newline(self, position: int) -> int:
        if self.newline < position:
            found = self.text.find(b"\n", position)
            self.newline = len(self.text) if found < 0 else found
        return self.newline

    def send(self, position: int) -> None:
        """End the statement and mask the data of each COPY in it."""
        for _ in range(self.copies):
            self.copy_data(position)
        self.copies = 0
        self.statement = _Statement()

    def copy_data(self, position: int) -> None:
        r"""Mask the lines after this one, up to and including ``\.``.

        psql reads the data as soon as it sends the COPY, before it goes on
        with the rest of the line. So a second COPY on the line finds its data
        after that of the first.
        """
        text = self.text
        start = max(self.next_newline(position) + 1, self.copy_end)
        marker = _COPY_END.search(text, start)
        end = marker.end() if marker else len(text)
        if start < end:
            self.skip("copy_data", start, end)
        newline = text.find(b"\n", end)
        self.copy_end = len(text) if newline < 0 else newline + 1


def _creates_routine(words: tuple[bytes, ...]) -> bool:
    if words[1:3] == (b"or", b"replace"):
        words = (words[0], *words[3:])
    return words[:2] in {(b"create", b"function"), (b"create", b"procedure")}


def _ends_expression(token: bytes) -> bool:
    """Say whether a value can end with this token: a word, _OPERAND, ) or ]."""
    first = token[:1]
    return first.isalnum() or first in {b"_", b")", b"]"} or first >= b"\x80"


def mask_psql(source: bytes) -> MaskedSource:
    r"""Replace psql syntax in ``source`` with SQL or spaces of the same length.

    The text keeps its length and every newline. ``spans`` lists what was
    masked, in order and without overlaps:

    - ``command``: a backslash command with its arguments. One that sends the
      statement, such as ``\gset``, leaves a ``;``. Both sides of an ``\if``
      stay readable.
    - ``variable``: ``:name``, ``:'name'``, ``:"name"`` or ``:{?name}``. A name,
      string or number stands in for it, or spaces at the start of a statement.
    - ``copy_data``: the lines a ``COPY ... FROM STDIN`` or ``\copy ... from
      stdin`` reads from the script, with the closing ``\.``.
    - ``unterminated``: everything from a quote, dollar quote or block comment
      that is never closed to the end of the file.

    Input without psql syntax comes back unchanged, with two exceptions. Open
    quotes and comments are masked as above. And the markers of a comment
    nested in another are blanked, because PostgreSQL nests comments and the
    grammar does not. That records no span, since a comment holds no SQL.
    """
    return _Masker(source).run()
