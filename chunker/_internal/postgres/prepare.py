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
from bisect import bisect_right
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

SkipKind = Literal["command", "variable", "copy_data", "alternative", "unterminated"]


@dataclass(frozen=True)
class SkippedSpan:
    """Bytes ``start`` to ``end`` of the original file, which are not read as SQL."""

    kind: SkipKind
    start: int
    end: int
    # For a `command`: its name, such as "i" for `\i other.sql`. For text that psql
    # does not run, the command that causes this.
    command: str | None = None


@dataclass(frozen=True, slots=True)
class SqlLiteral:
    """One string constant, or a psql variable or U&"..." name in its place."""

    # All of it: any prefix, every part of a string that goes on after a line
    # break, psql commands between the parts, and UESCAPE.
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
    # Every closed string constant and U&"..." name that was not skipped, by its
    # start. The grammar's node for it has the same start and end.
    literals: Mapping[int, SqlLiteral]
    # The start and end of each ":n" that is read as SQL, as in "a[1:n]", although
    # psql puts a value there if it has a variable of that name.
    maybe_variables: tuple[tuple[int, int], ...] = ()
    # The start and end of each place after which psql can read the file differently. It
    # depends on the branch of an "\if" that psql runs whether the lines after it are
    # COPY data, or a statement ends. Or a string ends elsewhere for the server.
    maybe_data: tuple[tuple[int, int], ...] = ()
    # Where each statement starts that can have a variable right before it, on any path
    # through an "\if". It is a part of the statement, and can hold any SQL.
    after_variable: frozenset[int] = frozenset()


# In every pattern a repeat that could backtrack is possessive ("++", "*+"),
# which keeps the scan linear on hostile input.
_SQL_TOKENS = rb"""
      (?P<space>\s++)
    | (?P<line_comment>--[^\r\n]*+)
    | (?P<comment>/\*)
    # N'...' is the word N and a plain string.
    | (?P<string>[bBeExX]?'|[uU]&['"])
    | (?P<quoted_name>")
    | (?P<dollar>\$(?:[A-Za-z_\x80-\xff][\w\x80-\xff]*+)?\$)
    | (?P<parameter>\$[0-9]++(?:[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)?)
    # Letters and "$" right after a number belong to it, as in "1a$$". A dot
    # does too, as in "1.", but not the two dots in "1..2".
    | (?P<number>[0-9]++(?:[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)?+
        (?:\.(?!\.)[0-9]*+(?:[A-Za-z_\x80-\xff][\w$\x80-\xff]*+)?+)?+)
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
_STRING_STOP = re.compile(rb"''|'")
_QUOTED_NAME_STOP = re.compile(rb'""|"')
_STRING_STOPS = {
    b"e": re.compile(rb"\\.|''|'", re.DOTALL),
    b'"': _QUOTED_NAME_STOP,
}
_COMMENT_MARKER = re.compile(rb"/\*|\*/")
_DOLLAR_QUOTE = re.compile(rb"\$(?:[A-Za-z_\x80-\xff][\w\x80-\xff]*+)?\$")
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
# "\g |program" and the like pass the rest of the line to the shell. The options
# of "\g (...)" end at a ")" with a space after it.
_PIPE = re.compile(rb"\s*+(?:\((?:[^)]++|\)(?!\s))*+\)\s*+)?+\|")
_PIPE_COMMANDS = frozenset({b"g", b"gx", b"o", b"out", b"w", b"write"})
_WHOLE_LINE_COMMANDS = frozenset(
    {b"!", b"copy", b"ef", b"ev", b"h", b"help", b"sf", b"sf+", b"sv", b"sv+"}
    | {b"unrestrict"},
)
# These send the text read since the last statement was sent. If there is none,
# they send the last statement again.
_SENDING_COMMANDS = frozenset(
    {b"g", b"gx", b"gset", b"gexec", b"crosstabview", b"watch"}
    | {b"parse", b"close_prepared", b"flushrequest"},
)
# These also end the statement, but no COPY in it reads data.
_ENDING_COMMANDS = frozenset(
    {b"gdesc", b"flush", b"getresults", b"sendpipeline", b"startpipeline"}
    | {b"syncpipeline", b"endpipeline", b"e", b"edit"},
)
# These drop the text read since the last statement was sent.
_DROPPING_COMMANDS = frozenset({b"r", b"reset", b"ef", b"ev"})
_BUFFER_COMMANDS = _SENDING_COMMANDS | _ENDING_COMMANDS | _DROPPING_COMMANDS
# With no text to send, these run the last statement again.
_REPEATING_COMMANDS = frozenset(
    {b"g", b"gx", b"gset", b"gexec", b"crosstabview", b"watch"}
)
_CONDITION_COMMANDS = frozenset({b"if", b"elif", b"else", b"endif"})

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
# After these tokens, a string can still be a part of the E'...' string before them. A
# variable can hold such a part.
_KEEPS_AFTER_E = frozenset({"string", "comment", "variable"})
# These run another file.
_FILE_COMMANDS = frozenset({"i", "include", "ir", "include_relative"})
# No expression ends with these words. The first two can also be names.
_OPERATORS = frozenset(
    {b"between", b"escape", b"and", b"case", b"distinct", b"else", b"from", b"ilike"}
    | {b"in", b"is", b"like", b"not", b"or", b"symmetric", b"then", b"to", b"when"},
)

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
# All of these are in every COPY ... FROM STDIN. The server takes STDOUT too.
_COPY_WORDS = {b"copy": 1, b"from": 2, b"stdin": 4, b"stdout": 4}
_ALL_COPY_WORDS = 7
# More words can turn these into the start of a routine.
_ROUTINE_STARTS = ((b"create",), (b"create", b"or"), (b"create", b"or", b"replace"))


class _Bracket(NamedTuple):
    """An open bracket, linked to the one around it."""

    kind: Literal["(", "[", "number(", "json(", "subscript["]
    # How many of the open brackets, this one included, are "(".
    parens: int
    outer: _Bracket | None
    # The innermost bracket that is still open after the next ")".
    after_paren: _Bracket | None


@dataclass(slots=True)
class _String:
    """A string constant or U&"..." name. Later tokens can still add to it."""

    # The first character of the opening quote, in lower case, or '"' for a name.
    kind: bytes
    start: int
    end: int
    content_start: int
    content_end: int
    # The text of each part, as in the file.
    parts: list[bytes]
    # False if psql fills in a part, or COPY data lies inside.
    known: bool = True
    # Whether a string on a later line can be the next part.
    can_go_on: bool = True
    # Whether the word UESCAPE follows, and then the string after that.
    uescape: bool = False
    escape: _String | None = None


class _Counts(NamedTuple):
    r"""How many COPY ... FROM STDIN a text has, at least and at most.

    The two differ if that depends on the branch of an ``\if`` that psql ran.
    """

    low: int = 0
    high: int = 0

    def or_counts(self, other: _Counts) -> _Counts:
        return _Counts(min(self.low, other.low), max(self.high, other.high))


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
    # The last token if it is a string, or if it is UESCAPE after this string.
    string: _String | None = None
    # psql collects text until it sends it, and "\;" puts several statements in
    # it. Where that text starts, or None if there is none yet.
    sent_from: int | None = None
    # The COPY ... FROM STDIN statements before this one in that text.
    copies: int = 0
    # The sum of the `_COPY_WORDS` that can be in that text.
    copy_words: int = 0
    # Whether that text depends on the branch that psql ran.
    mixed: bool = False
    # Whether there can be none, and whether only some branches make the statement a
    # CREATE FUNCTION.
    maybe_empty: bool = False
    maybe_routine: bool = False
    # Whether that text has what no other field shows: a statement before "\\;", or a
    # variable that can hold any SQL.
    more: bool = False
    # Whether the last token can be an E'...' string or a later part of one, on any path
    # to here.
    after_e: bool = False
    # Whether a variable can come before the first word of this statement, on any path.
    after_variable: bool = False

    @property
    def nested(self) -> bool:
        """Whether a semicolon here does not end the statement."""
        return bool(self.blocks or (self.bracket and self.bracket.parens))

    @property
    def begun(self) -> bool:
        return bool(self.previous or self.bracket or self.blocks)

    def depth(self) -> tuple[int, int]:
        """Return what decides whether the next semicolon ends the statement."""
        return self.bracket.parens if self.bracket else 0, self.blocks

    def routine(self) -> bool | tuple[bytes, ...]:
        """Say whether a BEGIN opens a block, or return the words that decide it."""
        if self.words in _ROUTINE_STARTS:
            return self.words
        return _creates_routine(self.words)

    def blank(self) -> bool:
        """Say whether there is no text to send, or only a comment."""
        return not (self.begun or self.more or self.mixed)


@dataclass(slots=True)
class _Described:
    r"""A statement that psql describes, or either of two.

    The branches of an ``\if`` can leave several. A new branch links to the ones
    before it, because copying them takes too long.
    """

    statement: SkippedSpan | None
    either: tuple[_Described, _Described] | None = None
    run: bool = False


class _Last(NamedTuple):
    r"""The last statement on every path to here, if psql has only described it.

    A command such as ``\g`` runs it if there is no other text to send.
    """

    # On the paths where there is no text to send.
    now: _Described | None = None
    # On the paths where there is some, for when that text is gone.
    later: _Described | None = None

    def either(self) -> _Described | None:
        return _either(self.now, self.later)

    def or_last(self, other: _Last) -> _Last:
        return _Last(_either(self.now, other.now), _either(self.later, other.later))


class _Paths(NamedTuple):
    r"""What the paths through an ``\if`` have after their branch."""

    sent: _Counts
    # Whether the text to send is another than before the condition.
    changed: bool
    # Whether every path has only a comment to send, or not even that, or some path.
    blank: bool
    empty: bool
    maybe_empty: bool
    copy_words: int
    # `_Statement.depth()`, or None if they differ.
    depth: tuple[int, int] | None
    routine: bool | tuple[bytes, ...]
    maybe_routine: bool
    after_e: bool
    after_variable: bool

    def or_paths(self, other: _Paths) -> _Paths:
        return _Paths(
            self.sent.or_counts(other.sent),
            self.changed or other.changed,
            self.blank and other.blank,
            self.empty and other.empty,
            self.maybe_empty or other.maybe_empty,
            self.copy_words | other.copy_words,
            self.depth if self.depth == other.depth else None,
            self.routine,
            self.maybe_routine or other.maybe_routine or self.routine != other.routine,
            self.after_e or other.after_e,
            self.after_variable or other.after_variable,
        )


class _Condition(NamedTuple):
    r"""An open ``\if``."""

    # The statement before it, which every branch continues.
    before: _Statement
    last: _Last
    # The same after each of the branches so far.
    last_after: _Last
    has_else: bool
    # Where the current branch starts, after its command.
    branch_start: int
    # `_Scan.sent` before it.
    sent: _Counts
    # Whether a string right before it can go on in a branch, and whether one of the
    # branches so far has a comment there, after which it cannot.
    can_go_on: bool
    commented: bool = False
    # After the branches so far, without those where psql quits.
    paths: _Paths | None = None
    # Whether a branch where it quits sent the text before the condition. The other
    # paths go on with that text, although it now ends there with a ";".
    cut: bool = False
    # `_Scan.after_comment` before it, and whether it was set after a branch so far.
    after_comment: bool = False
    comment_after: bool = False


class _Quit(NamedTuple):
    r"""A ``\q`` in a branch of an ``\if``. psql runs nothing after it there."""

    # As written, "q" or "quit".
    command: str
    # How many conditions are open.
    depth: int


class _Alternative(NamedTuple):
    r"""Text in a branch of an ``\if`` that is not read."""

    start: int
    # The statement at the end of the text read before.
    resume: _Statement
    # Whether it takes the whole branch, or stops where a statement ends.
    whole_branch: bool
    # How many conditions are open.
    depth: int


class _Scan:
    """One pass over the file. All positions are byte offsets into it."""

    def __init__(self, source: bytes, psql: bool) -> None:
        self.source = source
        self.psql = psql
        self.has_nul = b"\x00" in source
        self.text = bytearray(source)
        # In the order of their starts.
        self.strings: list[_String] = []
        self.spans: list[SkippedSpan] = []
        self.maybe_variables: list[tuple[int, int]] = []
        self.maybe_data: list[tuple[int, int]] = []
        self.after_variable: set[int] = set()
        self.statement = _Statement()
        self.conditions: list[_Condition] = []
        self.alternative: _Alternative | None = None
        # Until the branch with the first one ends.
        self.quit: _Quit | None = None
        # The COPY ... FROM STDIN statements in the text sent last.
        self.sent = _Counts()
        # Where psql finds the next command for a branch if it skips a branch with
        # COPY data, which it then reads like SQL. At most one.
        self.wakes: list[tuple[int, int]] = []
        # Whether that was looked up since the last command for a branch.
        self.looked_ahead = False
        # How many bytes were read to find those commands.
        self.read_ahead = 0
        # Whether the branches differ too much to say what is COPY data.
        self.lost = False
        # Every statement that psql describes, in order.
        self.described: list[_Described] = []
        self.last = _Last()
        # The end of the last command or ";" that sent or dropped text.
        self.sent_end = 0
        # Whether the text to send can end with a "--" comment, on any path to here.
        self.after_comment = False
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
            if kind == "space":
                continue
            if kind == "line_comment":
                self.blank(start, position, _BLANK_BUT_NUL)
                # psql drops a comment if there is no text before it.
                if self.has_text():
                    self.after_comment = True
                continue
            if kind == "command":
                position = self.command(start, position)
                continue
            self.after_comment = False
            if self.statement.sent_from is None:
                self.statement = self.statement._replace(sent_from=start)
            if self.statement.maybe_empty:
                self.statement = self.statement._replace(maybe_empty=False)
            if self.last.now:
                self.last = _Last(later=self.last.either())
            if self.statement.after_variable and not self.statement.begun:
                self.after_variable.add(start)
            if self.statement.after_e and kind not in _KEEPS_AFTER_E:
                self.statement = self.statement._replace(after_e=False)
            if kind == "word":
                self.word(token.group().lower(), start)
            elif kind == "variable":
                position = self.variable(start, token.group())
            elif kind == "escaped":
                self.escaped(start, position)
            elif kind == "other":
                self.punctuation(token.group(), position)
            elif kind in {"number", "parameter"}:
                self.remember(_OPERAND)
            elif kind == "colons":
                self.remember(b":")
            elif kind == "comment":
                position = self.comment(start)
            elif kind == "quoted_name":
                position = self.quoted_name(start)
            else:
                position = self.string(start, token.group())
        if self.alternative:
            self.end_alternative(self.alternative, len(text))
        self.pass_wakes(len(text) + 1)
        literals = {}
        not_run = [d.statement for d in self.described if d.statement and not d.run]
        for string in self.strings:
            literal = self.literal(string)
            if literal and not _is_inside(literal.start, not_run):
                literals[literal.start] = literal
        for span in not_run:
            self.blank(span.start, span.end)
        self.spans += not_run
        prepared = bytes(text.translate(_ASCII))
        return PreparedSql(
            self.source,
            prepared,
            self.outer_spans(),
            literals,
            tuple(m for m in self.maybe_variables if not _is_inside(m[0], not_run)),
            tuple(sorted(set(self.maybe_data))),
            frozenset(self.after_variable),
        )

    def outer_spans(self) -> tuple[SkippedSpan, ...]:
        r"""Put the spans in order, without the parts that lie inside another.

        Only a command such as ``\i`` stays. psql can run that file, even if it then
        drops the text before and after the command, or if that text is not read.
        """
        self.spans.sort(key=lambda span: (span.start, -span.end))
        files = [span for span in self.spans if span.command in _FILE_COMMANDS]
        spans: list[SkippedSpan] = []
        end = 0
        for span in self.spans:
            if span.end > end and span.command not in _FILE_COMMANDS:
                spans.append(replace(span, start=max(span.start, end)))
                end = span.end
        if not files:
            return tuple(spans)

        # Cut each of the files out of the span that it lies in, if any.
        cut: list[SkippedSpan] = []
        files.reverse()
        for span in spans:
            start = span.start
            while files and files[-1].end <= span.end:
                file = files.pop()
                if self.source[start : file.start].strip():
                    cut.append(replace(span, start=start, end=file.start))
                cut.append(file)
                start = max(start, file.end)
            if start == span.start or self.source[start : span.end].strip():
                cut.append(replace(span, start=start))
        return (*cut, *reversed(files))

    def skip(
        self,
        kind: SkipKind,
        start: int,
        end: int,
        replacement: bytes | None = None,
        command: str | None = None,
    ) -> None:
        """Record a span and blank it, or put equally long text in its place."""
        if replacement is None:
            self.blank(start, end)
            while self.strings and self.strings[-1].start >= start:
                self.strings.pop()
            while self.maybe_variables and self.maybe_variables[-1][0] >= start:
                self.maybe_variables.pop()
            if self.strings:
                # Only the clause after this string can lie in the span.
                last = self.strings[-1]
                if last.escape and last.escape.start >= start:
                    last.escape = None
        else:
            self.text[start:end] = replacement
        self.spans.append(SkippedSpan(kind, start, end, command))

    def unterminated(self, start: int) -> int:
        """Skip the rest of the file, which the server cannot read."""
        if self.alternative:
            self.end_alternative(self.alternative, start)
        self.skip("unterminated", start, len(self.text))
        return len(self.text)

    def blank(self, start: int, end: int, table: bytes = _BLANK) -> None:
        self.text[start:end] = self.text[start:end].translate(table)

    def has_nul_in(self, start: int, end: int) -> bool:
        return self.has_nul and self.source.find(b"\x00", start, end) >= 0

    def remember(self, token: bytes) -> None:
        self.statement = self.statement._replace(previous=token, string=None)

    # Quoted text. These return where to go on.

    def comment(self, start: int) -> int:
        """Blank a block comment.

        The grammar cannot read a comment in a comment, or one right after an
        operator.
        """
        if self.statement.string:
            self.statement.string.can_go_on = False
        end = _comment_end(self.text, start)
        if end is None:
            return self.unterminated(start)
        self.blank(start, end, _BLANK_BUT_NUL)
        return end

    def quoted_name(self, start: int) -> int:
        end = self.closing_quote(_QUOTED_NAME_STOP, start + 1)
        if end is None:
            return self.unterminated(start)
        if self.has_nul_in(start, end):
            # The grammar would stop at the NUL and read the rest as SQL.
            self.blank(start, end, _BLANK_BUT_NUL)
        self.remember(_OPERAND)
        return end

    def string(self, start: int, opener: bytes) -> int:
        """Read a string constant, a U&"..." name, or a part of one.

        psql scans line by line and forgets on the next line that a string began
        with E. The server does not. Follow the server: SQL that depends on the
        difference does not work in psql anyway. But then psql can run a command
        or a statement where the scan sees a string, so report such a part.
        """
        kind = b'"' if opener[-1:] == b'"' else opener[:1].lower()
        previous = self.statement.string
        is_escape = self.statement.previous == b"uescape"
        if (
            previous
            and previous.can_go_on
            and not is_escape
            and kind in {b"'", b":"}
            and self.goes_on(previous, start)
        ):
            return self.next_part(previous, start, opener)

        content_start = start + len(opener)
        if kind == b"$":
            content_end = self.text.find(opener, content_start)
            end = content_end + len(opener) if content_end >= 0 else None
        else:
            end = self.closing_quote(
                _STRING_STOPS.get(kind, _STRING_STOP), content_start
            )
            content_end = end - 1 if end else 0
        if end is None:
            return self.unterminated(start)
        after_e = kind in {b"'", b":"} and self.statement.after_e
        if after_e:
            # The server can read this as a part of a string with E.
            self.compare_ends(start, content_start, end, read_as_e=False)
        string = _String(
            kind=b"'" if kind == b":" else kind,
            start=start,
            end=end,
            content_start=content_start,
            content_end=content_end,
            parts=[self.source[content_start:content_end]],
            known=kind != b":" and not self.has_copy_data(start, end),
            can_go_on=kind not in {b"$", b'"'},
        )
        if kind == b"$":
            # The grammar limits the length of a tag, and can take text in the
            # content for the closing tag. An empty tag with no text avoids both.
            self.blank(start, end)
            self.text[start : start + 2] = self.text[end - 2 : end] = b"$$"
        if previous and is_escape and kind in {b"'", b"e", b"$", b":"}:
            previous.escape = string
        else:
            self.strings.append(string)
        self.statement = self.statement._replace(
            previous=_OPERAND, string=string, after_e=after_e or kind == b"e"
        )
        return end

    def compare_ends(
        self, start: int, content_start: int, end: int, *, read_as_e: bool
    ) -> None:
        """Report a string if it ends elsewhere with the other rule for backslashes."""
        other = _STRING_STOP if read_as_e else _STRING_STOPS[b"e"]
        if self.psql and _quote_end(self.source, other, content_start) != end:
            self.maybe_data.append((start, end))

    def goes_on(self, string: _String, start: int) -> bool:
        """Say whether the quote at ``start`` opens the next part of a string.

        There must be a newline between them, or nothing at all: a variable
        right after a string gives two quotes, which stand for one.
        """
        gap = self.text[string.end : start]
        return not gap or b"\n" in gap or b"\r" in gap

    def next_part(self, string: _String, start: int, opener: bytes) -> int:
        content_start = start + len(opener)
        stop = _STRING_STOPS.get(string.kind, _STRING_STOP)
        end = self.closing_quote(stop, content_start)
        if end is None:
            return self.unterminated(string.start)
        if opener != b"'" or self.has_copy_data(start, end):
            string.known = False
        if self.statement.after_e:
            read_as_e = string.kind == b"e"
            self.compare_ends(start, content_start, end, read_as_e=read_as_e)
        string.parts.append(self.source[content_start : end - 1])
        # The grammar reads each part as a string of its own.
        self.blank(string.end - 1, content_start)
        string.end = end
        string.content_end = end - 1
        # A new object, because condition() asks whether the statement changed.
        self.statement = self.statement._replace(previous=_OPERAND)
        return end

    def has_copy_data(self, start: int, end: int) -> bool:
        """Say whether a string is interrupted by the data of an earlier COPY."""
        return start < self.copy_start < end

    def closing_quote(self, stop: re.Pattern[bytes], position: int) -> int | None:
        for found in stop.finditer(self.text, position):
            if len(found.group()) == 1:
                return found.end()
            if found.group()[:1] == b"\\":
                # The grammar does not allow a backslash at the end of a line.
                # And after a syntax error it does not see that E is a prefix.
                self.blank(*found.span())
        return None

    def literal(self, string: _String) -> SqlLiteral | None:
        """Make a string one literal that the grammar knows."""
        start, content_start = string.start, string.content_start
        end = string.escape.end if string.escape else string.end
        if self.has_nul_in(start, end):
            # From the source, because the NUL can be blank by now.
            self.text[start:end] = self.source[start:end].translate(_BLANK_BUT_NUL)
            return None
        if string.kind in {b"u", b'"'} or (
            string.kind in {b"b", b"x"} and len(string.parts) > 1
        ):
            # The grammar has no U&, and allows no gap after B or X.
            quote = b'"' if string.kind == b'"' else b"'"
            self.text[start:content_start] = quote.ljust(content_start - start)
            self.blank(string.content_end, end)
            self.text[end - 1 : end] = quote
        value = _string_value(string)
        exact = len(string.parts) == 1 and value == string.parts[0]
        return SqlLiteral(start, end, content_start, string.content_end, exact, value)

    # SQL tokens

    def word(self, word: bytes, start: int) -> None:
        statement = self.statement
        bracket, previous, words, blocks, string, *_ = statement
        if (
            word == b"uescape"
            and string
            and string.kind in {b"u", b'"'}
            and not string.uescape
        ):
            string.uescape = True
            self.statement = statement._replace(previous=word)
            return
        if previous == b"." or (
            word in {b"value", b"between", b"escape"}
            and not _comes_after_value(previous)
            and not (word == b"between" and previous == b"not")
        ):
            # This is a name, and not the keyword FROM, LIMIT or VALUE.
            word = _OPERAND
        if bracket is None or not bracket.parens:
            if len(words) < _LEADING_WORDS:
                words = (*words, word)
            if bit := _COPY_WORDS.get(word, 0):
                statement = statement._replace(copy_words=statement.copy_words | bit)
            if word == b"begin" and statement.maybe_routine and not self.quit:
                self.lose(start, start + len(word))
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
        self.statement = statement._replace(
            bracket=bracket, previous=previous, words=words, blocks=blocks, string=None
        )

    def punctuation(self, char: bytes, position: int) -> None:
        statement = self.statement
        bracket, previous = statement.bracket, statement.previous
        parens = bracket.parens if bracket else 0
        if char == b";":
            if statement.nested:
                self.remember(b"")
            else:
                self.last = _Last()
                self.send(position, position, self.counts(_Counts()))
            return
        if char == b"(":
            kind: Literal["(", "number(", "json("] = "("
            if previous in _NUMBER_IN:
                kind = "number("
            elif previous in _JSON_OBJECT:
                kind = "json("
            bracket = _Bracket(kind, parens + 1, bracket, bracket)
        elif char == b"[":
            # After a value this is a subscript. Otherwise it is ARRAY[...] or
            # a list inside one.
            subscript = _ends_expression(previous) and previous != b"array"
            after_paren = bracket.after_paren if bracket else None
            bracket = _Bracket(
                "subscript[" if subscript else "[", parens, bracket, after_paren
            )
        elif char == b")" and bracket and parens:
            bracket = bracket.after_paren
        elif char == b"]" and bracket and bracket.kind in {"[", "subscript["}:
            bracket = bracket.outer
        self.statement = statement._replace(bracket=bracket, previous=char, string=None)

    def copies(self) -> int:
        """Count the COPY ... FROM STDIN statements in the text to send.

        psql 18 also counts a statement without words that follows a COPY, such
        as a lone ";", and then swallows SQL as data. That is a slip in psql, so
        it is not copied here.
        """
        words = self.statement.words
        if words[:1] == (b"copy",) and b"from" in words[1:-1]:
            source = words[words.index(b"from", 1) + 1]
            # The server reads "FROM STDOUT" as "FROM STDIN".
            return self.statement.copies + (source in {b"stdin", b"stdout"})
        return self.statement.copies

    def counts(self, if_empty: _Counts) -> _Counts:
        """Do the same on every path to here."""
        statement = self.statement
        copies = self.copies()
        counts = _Counts(copies, copies)
        if statement.mixed:
            # Even if each path has a COPY, the server can refuse one of them. Then
            # psql reads its data or not, depending on the version of psql.
            counts = _Counts(0, int(statement.copy_words == _ALL_COPY_WORDS))
        elif statement.sent_from is None and not statement.maybe_empty:
            return if_empty
        return counts.or_counts(if_empty) if statement.maybe_empty else counts

    def quoted_variable(self, start: int, reference: bytes) -> None:
        """Turn :'name' into ':name', and :"name" into ":name"."""
        masked = reference[1:2] + b":" + reference[2:]
        self.skip("variable", start, start + len(reference), masked)

    def variable(self, start: int, reference: bytes) -> int:
        """Mask one variable and return where to go on."""
        statement = self.statement
        previous = statement.previous
        kind = statement.bracket.kind if statement.bracket else ""
        # psql reads the ":n" in "a[1:n]" as a variable only when n is set, and
        # a file does not say which variables are set. Leave it: it is a slice
        # far more often. The same goes for "a[:n]" and JSON_OBJECT('k':v). As
        # the value can hold any SQL, say that this can be wrong.
        # In "a[1:n + :m]" the ":m" cannot be a slice, so it is a variable.
        after_value = _comes_after_value(previous)
        if (kind == "subscript[" and (after_value or previous == b"[")) or (
            kind == "json(" and after_value and previous != b"value"
        ):
            self.maybe_variables.append((start, start + len(reference)))
            self.remember(b":")
            return start + 1
        size = len(reference)
        end = start + size
        if reference[1:2] in {b"'", b'"'}:
            self.quoted_variable(start, reference)
            if reference[1:2] == b"'":
                # The string that psql puts here can go on like any other.
                return self.string(start, b":'")
            self.remember(_OPERAND)
            return end
        if reference[1:2] == b"{":
            # psql puts TRUE or FALSE here.
            masked = b"true".ljust(size)
        elif not previous:
            # No statement starts with a name. The variable holds a prefix such
            # as EXPLAIN or a whole statement, so leave a gap.
            self.skip("variable", start, end, b" " * size)
            self.statement = statement._replace(more=True, after_variable=True)
            return end
        elif previous in _NUMBER_AFTER or kind == "number(":
            masked = b"1" * size
        elif previous in _STRING_AFTER or (
            previous == b"is" and statement.words[:1] == (b"comment",)
        ):
            masked = b"'" + b"x" * (size - 2) + b"'"
        else:
            # The underscore also keeps :table from becoming a keyword.
            masked = b"_" + reference[1:]
            if _DOLLAR_QUOTE.match(self.text, end):
                # A "$" right after a name is part of the name.
                masked = masked[:-1] + b" "
        self.skip("variable", start, end, masked)
        if previous == b"uescape" and statement.string:
            statement.string.escape = _String(b"'", start, end, end, end, [], False)
        self.remember(_OPERAND)
        return end

    # psql commands

    def escaped(self, start: int, end: int) -> None:
        r"""Handle ``\;`` and ``\:``, which put a plain ";" or ":" in the query."""
        count = (end - start) // 2
        char = bytes(self.text[start + 1 : start + 2])
        # Keep the colons of "\:\:" together, because they are a cast.
        self.skip(
            "command", start, end, b" " * count + char * count, command=char.decode()
        )
        if char == b":":
            self.remember(b":")
        elif self.statement.nested:
            self.remember(b"")
        else:
            copies, statement = self.copies(), self.statement
            self.end_statement(end)
            self.statement = _Statement(
                sent_from=statement.sent_from,
                copies=copies,
                copy_words=statement.copy_words,
                mixed=statement.mixed,
                maybe_routine=statement.maybe_routine,
                more=True,
            )

    def command(self, start: int, position: int) -> int:
        """Mask one backslash command and return where the SQL goes on."""
        text = self.text
        self.pass_wakes(start)
        name, end, line_end = self.read_command(start, position)
        shown = name.decode(errors="replace")
        ends_branch = name in _CONDITION_COMMANDS and name != b"if"
        if self.quit and not (ends_branch and self.quit.depth == len(self.conditions)):
            shown = self.quit.command
        if name in {b"q", b"quit"} and not self.conditions:
            # psql sends what it has read and stops.
            self.skip("command", start, len(text), command=shown)
            return len(text)
        reads_data = name == b"copy" and _COPY_COMMAND_FROM_STDIN.match(
            text,
            position,
            line_end,
        )
        if text.startswith(b"\\\\", end, line_end):
            end += 2
            self.sql_after_command(name, start, end, shown)
        else:
            self.skip("command", start, end, command=shown)

        if name in _BUFFER_COMMANDS:
            self.after_comment = False
        if name in _SENDING_COMMANDS or name in _ENDING_COMMANDS:
            again = self.statement.sent_from is None
            counts, sent = self.counts(self.sent), self.sent
            if self.statement.nested:
                # The server refuses this text.
                counts = _Counts()
            if name in _REPEATING_COMMANDS:
                self.run_described()
            if name == b"watch":
                # After \watch, psql still repeats the statement before it.
                self.last = _Last(self.last.either())
            elif not again:
                described = None
                # The text of an alternative is not read anyway.
                if name == b"gdesc" and not self.alternative:
                    described = _Described(self.own_text(start, shown))
                    self.described.append(described)
                self.last = _Last(_either(self.last.now, described))
            self.send(start, end, counts if name in _SENDING_COMMANDS else _Counts())
            self.sent = sent if name == b"watch" else counts
            text[start : start + 1] = b";"
        elif name in _DROPPING_COMMANDS:
            self.drop_statement(start, end, shown)
        elif name in _CONDITION_COMMANDS:
            self.condition(name, start, end)
        elif name in {b"q", b"quit"}:
            self.quit_branch(start, end, shown)
        elif reads_data:
            self.copy_data(start, end)
        return end

    def read_command(self, start: int, position: int) -> tuple[bytes, int, int]:
        """Return the name of a command, and the ends of its arguments and line."""
        text = self.text
        line_end = self.next_newline(position)
        if text.endswith(b"\r", position, line_end):
            line_end -= 1
        name = bytes(text[start + 1 : position])
        # psql ignores case only for \copy.
        if name.lower() == b"copy":
            name = b"copy"
        # psql drops the rest of the line after a command it does not know, such as
        # a lone "\\". Commands differ between versions, so treat all others as known.
        if not name or name in _WHOLE_LINE_COMMANDS:
            return name, line_end, line_end
        arguments = _ARGUMENTS.match(text, position, line_end)
        end = arguments.end() if arguments else line_end
        if name in _PIPE_COMMANDS and _PIPE.match(text, position, end):
            end = line_end
        return name, end, line_end

    def sql_after_command(self, name: bytes, start: int, end: int, shown: str) -> None:
        r"""Mask a command that ``\\`` ends, with more text on its line.

        psql joins the text before and after it without the line break.
        """
        self.skip("command", start, end, command=shown)
        after = self.source[end : end + 1]
        if after in {b"", b"\r", b"\n"} or name in _BUFFER_COMMANDS:
            return
        after_comment, has_text = self.after_comment, self.has_text()
        if self.conditions and name in _CONDITION_COMMANDS and name != b"if":
            # The text on another path to here can be the one before this.
            condition = self.conditions[-1]
            after_comment |= condition.after_comment or condition.comment_after
            has_text = True
        if after_comment:
            # The server gets the rest of the line as part of the comment, but psql
            # reads it like SQL. So a quote in it can hide the statements after it.
            self.lose(start, end)
        if not has_text:
            return
        self.statement = self.statement._replace(string=None)
        if not after.isspace() and after != b"\\":
            # In "a\echo\\b" this gives the server the name "ab". It can also open a
            # comment or a string there that psql does not see. Nobody writes that, so
            # leave a syntax error instead of reading two names.
            self.text[end - 2 : end] = b"\\\\"
            self.lose(start, end)

    def has_text(self) -> bool:
        """Say whether psql can have text to send, on any path to here."""
        return (
            self.statement.sent_from is not None
            or self.statement.mixed
            or self.statement.maybe_empty
        )

    def next_newline(self, position: int) -> int:
        if self.newline < position:
            found = self.text.find(b"\n", position)
            self.newline = len(self.text) if found < 0 else found
        return self.newline

    def send(self, end: int, position: int, counts: _Counts) -> None:
        """End the statement at ``end`` and mask the data of each COPY in it."""
        self.end_statement(end)
        if self.psql:
            # The command, or the ";".
            command = min(end, position - 1)
            if counts.low != counts.high and not self.quit:
                self.maybe_data.append((command, position))
            for _ in range(counts.low):
                if self.copy_end >= len(self.text) or not self.copy_data(
                    command, position
                ):
                    break
        self.sent = counts
        self.sent_end = position
        self.statement = _Statement()

    def quit_branch(self, start: int, end: int, command: str) -> None:
        r"""Handle ``\q``, after which psql reads nothing of this branch."""
        if not self.alternative:
            condition = self.conditions[-1]
            if self.statement is not condition.before:
                self.conditions[-1] = condition._replace(cut=True)
                # psql sends the text that it has read in the branch.
                self.send(start, end, _Counts())
                self.text[start : start + 1] = b";"
            self.skip_branch(end, self.statement, whole=True)
        if not self.quit:
            self.quit = _Quit(command, len(self.conditions))
        # Text from before the branch was sent too, so nothing later can drop it.
        self.sent_end = end
        # No path leads from here to the \endif.
        self.last = _Last()

    def drop_statement(self, start: int, end: int, command: str) -> None:
        r"""Handle ``\r``, after which psql never sends the text before it."""
        self.end_statement(start)
        self.last = _Last(self.last.either())
        dropped = self.statement.sent_from
        own = self.own_text(end, command)
        self.sent_end = end
        self.statement = _Statement()
        if own:
            self.skip(own.kind, own.start, own.end, command=own.command)
        if dropped is not None and not (own and own.start == dropped):
            # Another branch can still send the text before the \if.
            self.text[start : start + 1] = b";"

    def run_described(self) -> None:
        """Note that psql runs the last statement if it has no text to send."""
        todo = [self.last.now] if self.last.now else []
        while todo:
            described = todo.pop()
            if not described.run:
                described.run = True
                todo.extend(described.either or ())

    def own_text(self, end: int, command: str) -> SkippedSpan | None:
        r"""Return the text to send up to ``end``, without what other branches share.

        ``command`` is the one that keeps psql from running that text.
        """
        start = self.statement.sent_from
        if start is None:
            return None
        if self.conditions and self.conditions[-1].before.sent_from == start:
            start = self.conditions[-1].branch_start
        # After an \endif, a branch can already have sent some of the text.
        start = max(start, self.sent_end)
        # A string from before that point can go on after it.
        for string in reversed(self.strings):
            if string.start < start:
                start = max(start, (string.escape or string).end)
                break
        for span in reversed(self.spans):
            if span.start < start:
                break
            if span.kind == "alternative":
                # Do not hide that text of another branch was not read.
                return SkippedSpan("alternative", start, end)
        return SkippedSpan("command", start, end, command)

    def condition(self, name: bytes, start: int, end: int) -> None:
        r"""Follow ``\if``, ``\elif``, ``\else`` and ``\endif``.

        psql reads one branch, and the scan reads all of them if they hold whole
        statements. Otherwise two branches would run into each other. Then the
        scan reads the first, and skips what does not fit after it.
        """
        if self.wakes:
            # If psql skips this text, a quote in COPY data hides this command from
            # it. Then it can run any of the text after its next one.
            self.wakes.clear()
            self.lose(start, start + 1 + len(name))
        self.looked_ahead = False
        if name == b"if":
            string = self.statement.string
            self.conditions.append(
                _Condition(
                    self.statement,
                    self.last,
                    _Last(),
                    False,
                    end,
                    self.sent,
                    bool(string and string.can_go_on),
                    after_comment=self.after_comment,
                )
            )
            return
        if not self.conditions:
            return
        open_condition = self.conditions[-1]
        before, last, last_after, has_else, *_ = open_condition
        inside = self.alternative and self.alternative.depth < len(self.conditions)
        if self.quit and self.quit.depth == len(self.conditions):
            # psql never gets from here to the \endif.
            self.quit = None
        else:
            open_condition = self.add_path(open_condition, self.statement, self.sent)
        if self.alternative and not inside:
            self.statement = self.end_alternative(self.alternative, start)
        last_after = last_after.or_last(self.last)
        self.last = last
        comment_after = open_condition.comment_after or self.after_comment
        self.after_comment = open_condition.after_comment
        if string := before.string:
            commented = open_condition.commented or not string.can_go_on
            open_condition = open_condition._replace(commented=commented)
            string.can_go_on = open_condition.can_go_on and not (
                commented and name == b"endif"
            )
        if name == b"endif":
            self.conditions.pop()
            # Without an \else, psql can have skipped every branch.
            self.last = last_after if has_else else last_after.or_last(last)
            self.after_comment = comment_after or (self.after_comment and not has_else)
            if not has_else or not open_condition.paths:
                open_condition = self.add_path(
                    open_condition, before, open_condition.sent
                )
            if paths := open_condition.paths:
                self.sent = paths.sent
                if paths.changed:
                    self.statement = self.statement._replace(
                        after_e=paths.after_e, after_variable=paths.after_variable
                    )
                if paths.depth != self.statement.depth() and not self.quit:
                    # Where the statement ends depends on the branch.
                    self.lose(start, start + len(b"\\endif"))
                changed = paths.changed or open_condition.cut
                if changed and paths.blank and not paths.empty:
                    # The scan can go on with no text although there is a comment.
                    maybe_empty = paths.maybe_empty or self.statement.sent_from is None
                    self.statement = self.statement._replace(maybe_empty=maybe_empty)
                elif changed and not paths.empty:
                    self.statement = self.statement._replace(
                        copy_words=paths.copy_words,
                        mixed=True,
                        maybe_empty=paths.maybe_empty,
                        maybe_routine=paths.maybe_routine,
                    )
            return
        self.sent = open_condition.sent
        has_else = name == b"else"
        self.conditions[-1] = open_condition._replace(
            last_after=last_after,
            has_else=has_else,
            branch_start=end,
            comment_after=comment_after,
        )
        read = self.statement
        # Every branch continues the text before the \if.
        self.statement = before
        if inside or read is before:
            return
        if read.begun or before.begun:
            self.skip_branch(end, read, whole=read.begun)

    def lose(self, start: int, end: int) -> None:
        """Report that from here on the scan can take SQL for COPY data."""
        self.lost = True
        self.maybe_data.append((start, end))

    def add_path(
        self, condition: _Condition, statement: _Statement, sent: _Counts
    ) -> _Condition:
        """Add a path that ends with this statement."""
        empty = statement.sent_from is None
        paths = _Paths(
            sent,
            statement is not condition.before,
            statement.blank(),
            empty and not (statement.mixed or statement.maybe_empty),
            empty or statement.maybe_empty,
            statement.copy_words,
            statement.depth(),
            statement.routine(),
            statement.maybe_routine,
            statement.after_e,
            statement.after_variable,
        )
        if condition.paths:
            paths = condition.paths.or_paths(paths)
        return condition._replace(paths=paths)

    def skip_branch(self, start: int, resume: _Statement, *, whole: bool) -> None:
        depth = len(self.conditions)
        self.alternative = _Alternative(start, resume, whole, depth)
        # A string in the text read before cannot go on here.
        self.statement = self.statement._replace(string=None)

    def end_statement(self, end: int) -> None:
        """Read on after a statement, if only the rest of it was to be skipped."""
        if self.alternative and not self.alternative.whole_branch and not self.quit:
            self.end_alternative(self.alternative, end)

    def end_alternative(self, alternative: _Alternative, end: int) -> _Statement:
        self.alternative = None
        # Commands, comments and COPY data are blank by now.
        text = self.text[alternative.start : end]
        if left := text.lstrip():
            start = end - len(left)
            end = start + len(self.source[start:end].rstrip())
            self.skip("alternative", start, end)
        return alternative.resume

    def copy_data(self, command: int, position: int) -> bool:
        r"""Mask the lines after this one, up to and including ``\.``.

        psql reads the data as soon as it sends the COPY, before it goes on
        with the rest of the line. So a second COPY on the line finds its data
        after that of the first.

        Return False if this can be wrong. If psql does not run this branch, it
        reads the data like SQL and does run a command for a branch in it. Then the
        rest of the file must not be hidden, so go on at that command.
        """
        if self.quit:
            # psql never sends this COPY.
            return False
        text = self.text
        if self.conditions and not (self.looked_ahead or self.lost):
            self.looked_ahead = True
            if wake := self.next_wake(position):
                self.wakes.append(wake)
        if self.lost:
            self.maybe_data.append((command, position))
            return False
        start = max(self.next_newline(position) + 1, self.copy_end)
        # Look no further than that command, to keep the time linear.
        limit = self.wakes[0][1] if self.wakes else len(text)
        marker = _COPY_END.search(text, start, limit)
        end = marker.end() if marker else len(text)
        if self.wakes and self.wakes[0][0] < end:
            wake = self.wakes.pop()
            self.maybe_data.append(wake)
            self.copy_end = max(start, wake[0])
            if start < wake[0]:
                self.skip_data(start, wake[0])
            return False
        if start < end:
            self.skip_data(start, end)
        newline = text.find(b"\n", end)
        self.copy_end = len(text) if newline < 0 else newline + 1
        return True

    def skip_data(self, start: int, end: int) -> None:
        self.blank(start, end)
        self.spans.append(SkippedSpan("copy_data", start, end))
        self.copy_start = start

    def pass_wakes(self, start: int) -> None:
        """Report a command before ``start`` that only a skipping psql sees."""
        if self.wakes and self.wakes[0][0] <= start:
            wake = self.wakes.pop()
            if wake[0] < start:
                self.lose(*wake)

    def next_wake(self, position: int) -> tuple[int, int] | None:
        """Find the next command for a branch if psql skips the text from here on.

        It still reads comments, quotes and commands then, but sends no COPY.
        """
        first, newline = position, self.newline
        wake = None
        text = self.text
        while token := _PSQL_TOKEN.match(text, position):
            kind = token.lastgroup
            start, position = token.span()
            end: int | None = position
            if kind == "command":
                name, end, line_end = self.read_command(start, position)
                if name in _CONDITION_COMMANDS:
                    wake = (start, position)
                    break
                if text.startswith(b"\\\\", end, line_end):
                    end += 2
            elif kind == "comment":
                end = _comment_end(text, start)
            elif kind == "quoted_name":
                end = _quote_end(text, _QUOTED_NAME_STOP, position)
            elif kind == "dollar":
                end = text.find(token.group(), position) + position - start
                end = end if end >= position else None
            elif kind == "string":
                opener = token.group()
                quote = b'"' if opener[-1:] == b'"' else opener[:1].lower()
                stop = _STRING_STOPS.get(quote, _STRING_STOP)
                end = _quote_end(text, stop, position)
            if end is None:
                position = len(text)
                break
            position = end
        self.newline = newline
        self.read_ahead += position - first
        if self.read_ahead > 8 * len(text):
            # Only odd quotes in the data of many branches get here.
            self.lost = True
        return wake


def _comment_end(text: bytearray, start: int) -> int | None:
    depth = 0
    for marker in _COMMENT_MARKER.finditer(text, start):
        depth += 1 if marker.group() == b"/*" else -1
        if depth == 0:
            return marker.end()
    return None


def _quote_end(
    text: bytes | bytearray, stop: re.Pattern[bytes], position: int
) -> int | None:
    for found in stop.finditer(text, position):
        if len(found.group()) == 1:
            return found.end()
    return None


def _string_value(string: _String) -> bytes | None:
    if not string.known:
        return None
    text = b"".join(string.parts)
    if string.kind == b"e":
        return _decode_escapes(string.parts)
    if string.kind == b"'":
        return text.replace(b"''", b"'")
    if string.kind not in {b"u", b'"'}:
        return text
    escape: bytes | None = b"\\"
    if string.uescape:
        escape = _string_value(string.escape) if string.escape else None
        if escape is None or len(escape) != 1 or escape[0] in _NOT_UESCAPE:
            return None
    quote = b'"' if string.kind == b'"' else b"'"
    return _decode_unicode(text.replace(quote * 2, quote), escape)


def _either(a: _Described | None, b: _Described | None) -> _Described | None:
    return _Described(None, (a, b)) if a and b and a is not b else a or b


def _is_inside(position: int, spans: list[SkippedSpan]) -> bool:
    """Say whether one of the spans, which are in order, covers the position."""
    index = bisect_right(spans, position, key=lambda span: span.start)
    return index > 0 and position < spans[index - 1].end


def _creates_routine(words: tuple[bytes, ...]) -> bool:
    if words[1:3] == (b"or", b"replace"):
        words = (words[0], *words[3:])
    return words[:2] in {(b"create", b"function"), (b"create", b"procedure")}


def _comes_after_value(previous: bytes) -> bool:
    """Say whether an expression ends with this token, so not with an operator."""
    return previous not in _OPERATORS and _ends_expression(previous)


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

    ``spans`` lists what is not read as SQL. The first three kinds are normal in
    a psql script. The last two mean that SQL in the file was not read:

    - ``command``: a backslash command with its arguments. One that sends the
      statement, such as ``\gset``, leaves a ``;``. ``\r`` takes the text that it
      drops with it, ``\gdesc`` a statement that is described but never run, and
      ``\q`` the rest of the file.
    - ``variable``: ``:name``, ``:'name'``, ``:"name"`` or ``:{?name}``. A name,
      string or number stands in for it, or spaces at the start of a statement.
    - ``copy_data``: the lines a ``COPY ... FROM STDIN`` or ``\copy ... from
      stdin`` reads from the script, with the closing ``\.``.
    - ``alternative``: text in a branch of an ``\if`` that is not read. If a
      statement goes on into or out of the branches, the first branch with text
      is read, and what would run into it from another is skipped. Branches that
      hold whole statements are all read. Text after a ``\q`` in a branch is not.
    - ``unterminated``: everything from a quote, dollar quote or block comment
      that is never closed to the end of the file.

    With an ``\if``, some text is read although psql never runs it. On each path
    psql skips that text, drops it, only describes it, or quits before it.

    These are rewritten without a span:

    - Comments are blanked.
    - A string that goes on after a line break, and ``U&`` strings and names
      with their ``UESCAPE``, become one plain literal.
    - The content of a dollar-quoted string is blanked, and its tag left out.
    - The escapes in an ``E'...'`` string are blanked.
    - Every byte above 127 becomes ``_``, and a byte order mark becomes spaces.
    - A string, name or comment with a NUL in it is blanked except for the NUL,
      which stays a syntax error.

    The file does not say what a variable holds. The scan takes it for one name
    or value, so SQL that needs an operator, a clause or ``STDIN`` from a
    variable can be misread. In ``a[1:n]`` and ``JSON_OBJECT('k':v)`` the colon is
    read as SQL. In ``:v$$...$$`` the string is read as one, although the server can
    take ``$$`` for a part of the name before it. A statement for ``\parse`` is read
    as if ``\bind_named`` ran it. A command that psql would refuse, for example for
    a missing argument, is read as if it worked. Only a lone ``\\`` takes the rest of
    its line with it, as in psql.
    """
    return _Scan(source, psql).run()
