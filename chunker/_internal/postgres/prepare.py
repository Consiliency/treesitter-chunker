"""Prepare PostgreSQL text for the ``postgres`` grammar.

The grammar misreads some valid SQL, such as a string continued on the next
line. And many ``.sql`` files are scripts for the ``psql`` client, with
backslash commands, ``:name`` variables and inline COPY data, which are not SQL.
:func:`prepare_sql` overwrites all of these with the same number of bytes, so
every offset in the prepared text is also an offset in the original file.

This is the only place that decides where strings, names and comments start and
end. Rewriting the text with separate patterns goes wrong as soon as one of
them matches inside a string or comment.

The rules follow the scanners in the PostgreSQL 18 source: ``scan.l`` of the
server, ``psqlscan.l`` for SQL in psql and ``psqlscanslash.l`` for backslash
commands. Like PostgreSQL by default, they assume that
``standard_conforming_strings`` is on, so a backslash is an ordinary character
in a plain ``'...'`` string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

SkipKind = Literal["command", "variable", "copy_data", "unterminated"]


@dataclass(frozen=True)
class SkippedSpan:
    """Bytes ``start`` to ``end`` of the original file, which are not SQL."""

    kind: SkipKind
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class SqlLiteral:
    """One string constant, or a psql variable or U&"..." name in its place."""

    # All of it: any prefix, every part of a continued string, and UESCAPE.
    start: int
    end: int
    # From after the first opening quote to before the last closing quote.
    content_start: int
    content_end: int
    # Whether the bytes of the content are the string's value. They are not if
    # the string has escapes or doubled quotes, or goes on after a gap.
    exact: bool
    # The string's value, or None if PostgreSQL rejects an escape in it or psql
    # fills in a part. For B'...' and X'...', the digits.
    value: bytes | None


@dataclass(frozen=True, slots=True)
class PreparedSql:
    """Text for the grammar. Read names and strings from ``source`` instead."""

    source: bytes
    # As long as `source`, with the same line breaks, and ASCII only.
    text: bytes
    # What was skipped, in order and without overlaps.
    spans: tuple[SkippedSpan, ...]
    # Every closed string constant and U&"..." name, by its start. The grammar's
    # node for it has the same start and end.
    literals: Mapping[int, SqlLiteral]


# In every pattern a repeat that could backtrack is possessive ("++", "*+"),
# which keeps the scan linear on hostile input.
_SQL_TOKENS = rb"""
      (?P<space>(?:\s++|--[^\r\n]*+)++)
    | (?P<comment>/\*)
    # N'...' is the word N and a plain string.
    | (?P<string>[bBeExX]?'|[uU]&')
    | (?P<quoted_name>(?:[uU]&)?")
    | (?P<dollar>\$(?:[A-Za-z_\x80-\xff][\w\x80-\xff]*+)?\$)
    # Letters and "$" right after a number belong to it, as in "1a$$".
    | (?P<number>\$?[0-9]++(?:[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)?)
    | (?P<word>[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)
    | (?P<colons>::|:=)
"""
_PSQL_TOKENS = rb"""
    | (?P<variable>:(?:
          [\w\x80-\xff]++
        | '[\w\x80-\xff]++'
        | "[\w\x80-\xff]++"
        | \{\?[\w\x80-\xff]++\}
      ))
    | (?P<escaped>(?:\\:)++|\\;)
    | (?P<command>\\[^\s\\]*+)
"""
_OTHER_TOKEN = rb" | (?P<other>.)"
_SQL_TOKEN = re.compile(_SQL_TOKENS + _OTHER_TOKEN, re.VERBOSE | re.DOTALL)
_PSQL_TOKEN = re.compile(
    _SQL_TOKENS + _PSQL_TOKENS + _OTHER_TOKEN, re.VERBOSE | re.DOTALL
)

# What can end a quoted token, or look as if it did.
_PLAIN_STRING_STOP = re.compile(rb"''|'")
_ESCAPE_STRING_STOP = re.compile(rb"\\.|''|'", re.DOTALL)
_QUOTED_NAME_STOP = re.compile(rb'""|"')
_COMMENT_MARKER = re.compile(rb"/\*|\*/")
# A string goes on after its closing quote if only whitespace and "--" comments
# separate it from the next quote, with at least one newline among them.
_GAP = rb"[ \t\f\v]*+(?:--[^\r\n]*+)?+[\r\n](?:\s++|--[^\r\n]*+[\r\n])*+"
_STRING_CONTINUES = re.compile(_GAP + rb"'")
_VARIABLE_CONTINUES = re.compile(_GAP + rb"(:'[\w\x80-\xff]++')")

_SPACE = re.compile(rb"(?:\s++|--[^\r\n]*+)*+(/\*)?")
_UESCAPE = re.compile(rb"uescape(?![\w$\x80-\xff])", re.IGNORECASE)
_UESCAPE_VALUE = re.compile(rb"[eE]?'|\$(?:[A-Za-z_\x80-\xff][\w\x80-\xff]*+)?\$")
# PostgreSQL does not take these as the escape character of a U& string.
_NOT_UESCAPE = frozenset(b"0123456789abcdefABCDEF+'\" \t\n\r\f\v")

# Escapes in E'...'. A \u or \U without enough digits matches as `char`.
_E_ESCAPE = re.compile(
    rb"""\\(?:
        u(?P<short>[0-9A-Fa-f]{4}) | U(?P<long>[0-9A-Fa-f]{8})
      | x(?P<hex>[0-9A-Fa-f]{1,2}) | (?P<octal>[0-7]{1,3})
      | (?P<char>.)
    ) | '(?P<itself>')""",
    re.VERBOSE | re.DOTALL,
)
_CONTROL_CHARS = bytes.maketrans(b"bfnrtv", b"\b\f\n\r\t\v")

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
# PostgreSQL refuses NUL, and so does the grammar. Keep it, to get an error.
_BLANK_BUT_NUL = b"\x00" + _BLANK[1:]
# To PostgreSQL, every byte above 127 is a letter. The grammar knows only some
# letters, and splits a name at the others.
_ASCII = bytes(byte if byte < 0x80 else 0x5F for byte in range(256))
_BYTE_ORDER_MARK = b"\xef\xbb\xbf"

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


class _Scan:
    """One pass over the file. All positions are byte offsets into it."""

    def __init__(self, source: bytes, psql: bool) -> None:
        self.source = source
        self.psql = psql
        self.has_nul = b"\x00" in source
        self.text = bytearray(source)
        self.literals: dict[int, SqlLiteral] = {}
        self.spans: list[SkippedSpan] = []
        self.statement = _Statement()
        # The statement as it was at each open \if.
        self.conditions: list[_Statement] = []
        # COPY ... FROM STDIN statements waiting to be sent.
        self.copies = 0
        # Where the last COPY data starts, and the line after it.
        self.copy_start = 0
        self.copy_end = 0
        # The newline that ends the current line, or the end of the file. Kept
        # so that many commands on one long line do not each search for it.
        self.newline = -1

    def run(self) -> PreparedSql:
        text = self.text
        tokens = _PSQL_TOKEN if self.psql else _SQL_TOKEN
        position = 0
        if text.startswith(_BYTE_ORDER_MARK):
            position = len(_BYTE_ORDER_MARK)
            self.blank(0, position)
        while token := tokens.match(text, position):
            kind = token.lastgroup
            start, position = token.span()
            end: int | None = position
            if kind == "space":
                if self.has_nul:
                    self.drop_if_nul(start, position)
            elif kind == "word":
                self.word(token.group().lower())
            elif kind == "variable":
                end = self.variable(start, token.group())
            elif kind == "command":
                end = self.command(start, position)
            elif kind == "escaped":
                self.escaped(start, position)
            elif kind == "other":
                self.punctuation(token.group(), position)
            elif kind == "number":
                self.remember(_OPERAND)
            elif kind == "colons":
                self.remember(b":")
            else:
                end = self.quoted(kind, start, token.group())
                if end is not None and self.has_nul:
                    self.drop_if_nul(start, end)
            if end is None:
                # The server cannot read this text, so it is not SQL. Data of an
                # earlier COPY on the same line can lie inside it.
                self.spans = [span for span in self.spans if span.start < start]
                self.skip("unterminated", start, len(text))
                break
            position = end
        self.spans.sort(key=lambda span: span.start)
        prepared = bytes(text.translate(_ASCII))
        return PreparedSql(self.source, prepared, tuple(self.spans), self.literals)

    def skip(
        self,
        kind: SkipKind,
        start: int,
        end: int,
        replacement: bytes | None = None,
    ) -> None:
        """Record a span and blank it, or put equally long text in its place."""
        if replacement is None:
            self.blank(start, end)
        else:
            self.text[start:end] = replacement
        self.spans.append(SkippedSpan(kind, start, end))

    def blank(self, start: int, end: int, table: bytes = _BLANK) -> None:
        self.text[start:end] = self.text[start:end].translate(table)

    def drop_if_nul(self, start: int, end: int) -> None:
        """Blank a string, name or comment with a NUL in it.

        The grammar stops at the NUL and would read the rest as SQL.
        """
        if self.source.find(b"\x00", start, end) >= 0:
            self.blank(start, end, _BLANK_BUT_NUL)
            self.literals.pop(start, None)

    def remember(self, token: bytes) -> None:
        self.statement = self.statement._replace(previous=token)

    # Quoted text. These return the end of the text, or None if it is open.

    def quoted(self, kind: str | None, start: int, opener: bytes) -> int | None:
        if kind == "comment":
            return self.comment(start + len(opener))
        self.remember(_OPERAND)
        if kind == "quoted_name":
            return self.quoted_name(start, start + len(opener))
        literal = self.string(start, opener)
        if literal is None:
            return None
        self.literals[start] = literal
        return literal.end

    def quoted_name(self, start: int, content_start: int) -> int | None:
        end = self.closing_quote(_QUOTED_NAME_STOP, content_start)
        if end is None or content_start == start + 1:
            return end
        content_end = end - 1
        end, escape = self.unicode_escape(end)
        self.requote(start, content_start, content_end, end, b'"')
        content = self.source[content_start:content_end].replace(b'""', b'"')
        value = _decode_unicode(content, escape)
        self.literals[start] = SqlLiteral(
            start, end, content_start, content_end, False, value
        )
        return end

    def string(self, start: int, opener: bytes) -> SqlLiteral | None:
        """Read a string constant and rewrite it as one that the grammar knows.

        psql scans line by line and forgets on the next line that a string began
        with E. The server does not. Follow the server: a file that depends on
        the difference does not work in psql anyway.
        """
        kind = opener[:1].lower()
        if kind == b"$":
            return self.dollar_string(start, opener)
        known = opener != b":'"
        stop = _ESCAPE_STRING_STOP if kind == b"e" else _PLAIN_STRING_STOP
        content_start = position = start + len(opener)
        parts = []
        while True:
            end = self.closing_quote(stop, position)
            if end is None:
                return None
            parts.append(self.source[position : end - 1])
            if self.psql and (more := _VARIABLE_CONTINUES.match(self.text, end)):
                self.quoted_variable(more.start(1), more.group(1))
                known = False
            gap = _STRING_CONTINUES.match(self.text, end)
            if gap is None:
                break
            # The grammar reads each part as a string of its own.
            position = gap.end()
            self.blank(end - 1, position)

        content_end = end - 1
        value: bytes | None = b"".join(parts)
        if kind == b"u":
            end, escape = self.unicode_escape(end)
            value = _decode_unicode(b"".join(parts).replace(b"''", b"'"), escape)
        elif kind == b"e":
            value = _decode_escapes(parts)
        elif kind not in {b"b", b"x"}:
            value = b"".join(parts).replace(b"''", b"'")
        if kind == b"u" or (kind in {b"b", b"x"} and len(parts) > 1):
            # The grammar has no U&, and allows no gap after B or X.
            self.requote(start, content_start, content_end, end, b"'")
        if not known or self.has_copy_data(start, end):
            value = None
        exact = kind != b"u" and value == parts[0] and len(parts) == 1
        return SqlLiteral(start, end, content_start, content_end, exact, value)

    def dollar_string(self, start: int, tag: bytes) -> SqlLiteral | None:
        content_start = start + len(tag)
        content_end = self.text.find(tag, content_start)
        if content_end < 0:
            return None
        end = content_end + len(tag)
        # The grammar limits the length of a tag, and can take text in the
        # content for the closing tag. An empty tag with no text avoids both.
        self.blank(start, end)
        self.text[start : start + 2] = self.text[end - 2 : end] = b"$$"
        exact = not self.has_copy_data(start, end)
        value = self.source[content_start:content_end] if exact else None
        return SqlLiteral(start, end, content_start, content_end, exact, value)

    def has_copy_data(self, start: int, end: int) -> bool:
        """Say whether a string is interrupted by the data of an earlier COPY."""
        return start < self.copy_start < end

    def unicode_escape(self, end: int) -> tuple[int, bytes | None]:
        """Read the UESCAPE clause that can follow a U& string or name.

        Returns where the clause ends, or `end` if there is none, and the escape
        character, or None if PostgreSQL does not allow it.
        """
        position = self.skip_space(end)
        word = _UESCAPE.match(self.text, position)
        if word is None:
            return end, b"\\"
        position = self.skip_space(word.end())
        opener = _UESCAPE_VALUE.match(self.text, position)
        literal = self.string(position, opener.group()) if opener else None
        if literal is None:
            return end, b"\\"
        escape = literal.value
        if escape is None or len(escape) != 1 or escape[0] in _NOT_UESCAPE:
            escape = None
        return literal.end, escape

    def skip_space(self, position: int) -> int:
        """Return the end of the whitespace and closed comments from here."""
        while found := _SPACE.match(self.text, position):
            if not found[1]:
                return found.end()
            end = self.comment(found.end())
            if end is None:
                return found.start(1)
            position = end
        return position

    def requote(
        self, start: int, content_start: int, content_end: int, end: int, quote: bytes
    ) -> None:
        """Make one plain literal out of a prefix, its content and what follows."""
        self.text[start:content_start] = quote.ljust(content_start - start)
        self.blank(content_end, end)
        self.text[end - 1 : end] = quote

    def closing_quote(self, stop: re.Pattern[bytes], position: int) -> int | None:
        for found in stop.finditer(self.text, position):
            if len(found.group()) == 1:
                return found.end()
            if found.group()[1:] in {b"\n", b"\r"}:
                # The grammar does not allow a backslash at the end of a line.
                self.text[found.start() : found.start() + 1] = b" "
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

    def quoted_variable(self, start: int, reference: bytes) -> None:
        """Turn :'name' into ':name', and :"name" into ":name"."""
        masked = reference[1:2] + b":" + reference[2:]
        self.skip("variable", start, start + len(reference), masked)

    def variable(self, start: int, reference: bytes) -> int | None:
        """Mask one variable and return where to go on, as quoted() does."""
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
            return start + 1
        size = len(reference)
        end = start + size
        if reference[1:2] in {b"'", b'"'}:
            self.quoted_variable(start, reference)
            if reference[1:2] == b"'":
                # The string that psql puts here can go on like any other.
                return self.quoted("string", start, b":'")
            self.remember(_OPERAND)
            return end
        if reference[1:2] == b"{":
            # psql puts TRUE or FALSE here.
            masked = b"true".ljust(size)
        elif not previous:
            # No statement starts with a name. The variable holds a prefix such
            # as EXPLAIN or a whole statement, so leave a gap.
            self.skip("variable", start, end)
            return end
        elif previous in _NUMBER_AFTER or kind == "number(":
            masked = b"1" * size
        elif previous in _STRING_AFTER or (
            previous == b"is" and words[:1] == (b"comment",)
        ):
            masked = b"'" + b"x" * (size - 2) + b"'"
        else:
            # The underscore also keeps :table from becoming a keyword.
            masked = b"_" + reference[1:]
        self.skip("variable", start, end, masked)
        self.remember(_OPERAND)
        return end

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
        resets = name in {b"r", b"reset"}
        self.skip("command", start, end)
        if sends or resets:
            # A reset drops the text before it. The ";" keeps that text apart
            # from the next statement.
            text[start : start + 1] = b";"
        if sends:
            self.count_copy()
            self.send(end)
        elif reads_data:
            self.copy_data(end)
        elif resets:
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
        if self.psql:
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
            self.copy_start = start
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


def _decode_escapes(parts: Iterable[bytes]) -> bytes | None:
    """Decode the parts of an E'...' string. An escape cannot span two parts."""
    decoded = [_replace_escapes(part, _E_ESCAPE) for part in parts]
    known = [part for part in decoded if part is not None]
    return _checked(b"".join(known)) if len(known) == len(decoded) else None


def _decode_unicode(content: bytes, escape: bytes | None) -> bytes | None:
    if escape is None:
        return None
    pattern = re.compile(
        rb"%b(?:(?P<short>[0-9A-Fa-f]{4})|\+(?P<long>[0-9A-Fa-f]{6})|(?P<itself>%b))?"
        % (re.escape(escape), re.escape(escape)),
    )
    decoded = _replace_escapes(content, pattern)
    return None if decoded is None else _checked(decoded)


def _checked(value: bytes) -> bytes | None:
    """Return the value unless escapes made it something PostgreSQL rejects."""
    try:
        value.decode()
    except UnicodeDecodeError:
        return None
    return None if b"\x00" in value else value


def _replace_escapes(content: bytes, pattern: re.Pattern[bytes]) -> bytes | None:
    """Replace what the pattern matches, or return None if an escape is invalid."""
    decoded = []
    end = 0
    # The first half of a character written as two UTF-16 surrogates.
    high = 0
    for found in pattern.finditer(content):
        if high and found.start() > end:
            return None
        decoded.append(content[end : found.start()])
        end = found.end()
        groups = found.groupdict()
        digits = groups["short"] or groups["long"]
        if digits:
            code = int(digits, 16)
            if high:
                if not 0xDC00 <= code < 0xE000:
                    return None
                code = 0x10000 + ((high - 0xD800) << 10) + code - 0xDC00
                high = 0
            elif 0xD800 <= code < 0xDC00:
                high = code
                continue
            if 0xDC00 <= code < 0xE000 or not 0 < code <= 0x10FFFF:
                return None
            decoded.append(chr(code).encode())
            continue
        char = groups.get("char")
        if high or char in {b"u", b"U"}:
            return None
        if groups["itself"]:
            decoded.append(groups["itself"])
        elif char:
            decoded.append(char.translate(_CONTROL_CHARS))
        elif groups.get("hex"):
            decoded.append(bytes([int(groups["hex"], 16)]))
        elif groups.get("octal"):
            # PostgreSQL keeps the lowest eight bits.
            decoded.append(bytes([int(groups["octal"], 8) & 0xFF]))
        else:
            return None
    if high:
        return None
    decoded.append(content[end:])
    return b"".join(decoded)


def prepare_sql(source: bytes, *, psql: bool = True) -> PreparedSql:
    r"""Rewrite ``source`` so that the ``postgres`` grammar can read it.

    The text keeps its length and every line break. ``psql=False`` treats psql
    syntax as SQL, for text that psql does not read, such as a function body.

    ``spans`` lists what is not SQL and was skipped:

    - ``command``: a backslash command with its arguments. One that sends or
      drops the statement, such as ``\gset`` or ``\r``, leaves a ``;``. Both
      sides of an ``\if`` stay readable.
    - ``variable``: ``:name``, ``:'name'``, ``:"name"`` or ``:{?name}``. A name,
      string or number stands in for it, or spaces at the start of a statement.
    - ``copy_data``: the lines a ``COPY ... FROM STDIN`` or ``\copy ... from
      stdin`` reads from the script, with the closing ``\.``.
    - ``unterminated``: everything from a quote, dollar quote or block comment
      that is never closed to the end of the file.

    These are rewritten without a span, because they are read, not skipped:

    - A string that goes on after a line break, and ``U&`` strings and names
      with their ``UESCAPE``, become one plain literal.
    - The content of a dollar-quoted string is blanked, and its tag left out.
    - The markers of a comment nested in another are blanked.
    - Every byte above 127 becomes ``_``, and a byte order mark becomes spaces.
    - A string, name or comment with a NUL in it is blanked except for the NUL,
      which stays a syntax error.
    """
    return _Scan(source, psql).run()
