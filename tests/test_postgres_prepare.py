"""SQL is prepared for the grammar without moving a byte (treesitter-chunker#1019)."""

from __future__ import annotations

import itertools
import random
import time

import pytest
from tree_sitter_language_pack import get_parser

from chunker._internal.postgres.prepare import (
    PreparedSql,
    SkippedSpan,
    SqlLiteral,
    prepare_sql,
)


def _mask(source: bytes) -> PreparedSql:
    """Mask, and check what must hold for every input."""
    masked = prepare_sql(source)
    assert masked.source == source
    assert len(masked.text) == len(source)
    assert masked.text.isascii()
    for newline in (b"\n", b"\r"):
        assert _positions(masked.text, newline) == _positions(source, newline)
    end = 0
    for span in masked.spans:
        assert end <= span.start < span.end <= len(source)
        end = span.end
    end = 0
    for start, literal in sorted(masked.literals.items()):
        assert end <= start == literal.start < literal.content_start
        assert literal.content_start <= literal.content_end < literal.end
        if literal.exact:
            content = source[literal.content_start : literal.content_end]
            assert literal.value == content
        end = literal.end
    return masked


def _positions(text: bytes, byte: bytes) -> list[int]:
    return [index for index, value in enumerate(text) if value == byte[0]]


def _skipped(source: bytes) -> list[tuple[str, bytes]]:
    return [(s.kind, source[s.start : s.end]) for s in _mask(source).spans]


def _has_error(text: bytes) -> bool:
    return get_parser("postgres").parse(text).root_node.has_error


def _tables(text: bytes) -> list[bytes]:
    found = []
    nodes = [get_parser("postgres").parse(text).root_node]
    while nodes:
        node = nodes.pop()
        if node.type == "CreateStmt":
            found.append(node.text)
        nodes.extend(reversed(node.children))
    return found


@pytest.mark.parametrize(
    "source",
    [
        b"",
        b"\n",
        b"SELECT 1;\r\nSELECT 2;\r\n",
        b"SELECT a::text, b[1:n], b[:n], b[lo:hi], f(x := 1) FROM t;",
        b"SELECT JSON_OBJECT('a':b, 'c':1);",
        # psql leaves quoted text and function bodies alone.
        b"""SELECT ':a \\g', ":b \\g" FROM t;""",
        b"""SELECT E'its :a', N':b', B'1', X'f';""",
        # These strings do not continue: no newline, or something in between.
        b"SELECT 'a' 'b', 'a',\n'b', 'a'\nE'b';",
        rb"SELECT 'ends in a backslash\', ':a';",
        b"SELECT 'it''s :a', \"a\"\" :b\";",
        b"DO $$$$;",
        # "$" can be part of a name, and then opens no quote.
        b"SELECT a$$b, c$$ FROM t;",
        b"SELECT 1$$$$;",
        # A name after a dot is not a keyword, and a colon can follow a value.
        b"SELECT JSON_OBJECT(t.value:'a', value:'b', 'c':d) FROM t;",
        b"SELECT JSON_OBJECT(NOT value:'no', a OR value:'or') FROM t;",
        b"SELECT JSON_OBJECT(escape:'a', between:'b', a BETWEEN 1 AND 2:'c') FROM t;",
        b"SELECT t.array[1:n];",
        b"SELECT escape[1:n], between[1:n] FROM t;",
    ],
)
def test_sql_without_psql_syntax_is_unchanged(source: bytes) -> None:
    prepared = _mask(source)
    assert (prepared.text, prepared.spans) == (source, ())


@pytest.mark.parametrize(
    ("source", "text", "commands"),
    [
        (b"\\set a 1\nSELECT 1;", b"        \nSELECT 1;", [b"\\set a 1"]),
        (b"\\echo a\r\nSELECT 1;", b"       \r\nSELECT 1;", [b"\\echo a"]),
        # "\\" ends a command, but not inside its quotes.
        (
            rb"\echo 'a \\ b' \\ SELECT 1;",
            rb"                  SELECT 1;",
            [rb"\echo 'a \\ b' \\"],
        ),
        # An open quote ends with the line.
        (b"\\echo 'a \\\\ b\nSELECT 1;", b"             \nSELECT 1;", None),
        (b'\\echo "a \\\\ b\nSELECT 1;', b"             \nSELECT 1;", None),
        # These read the whole line, or pass it to a program.
        (b"\\! ls \\\\ x\nSELECT 1;", b"          \nSELECT 1;", None),
        (b"SELECT 1 \\g |cat \\\\ x\n;", b"SELECT 1 ;           \n;", None),
        (b"SELECT 1 \\g (a=')') | \\\\ x\n;", b"SELECT 1 ;" + b" " * 16 + b"\n;", None),
        # A command ends where the next one starts.
        (b"\\a \\t on\n", b"        \n", [b"\\a ", b"\\t on"]),
        (
            b"SELECT $1 \\bind 'a' \\g\n",
            b"SELECT $1           ; \n",
            [b"\\bind 'a' ", b"\\g"],
        ),
        # "\;" and "\:" put a plain character in the query.
        (b"SELECT 1\\; SELECT 2;", b"SELECT 1 ; SELECT 2;", [b"\\;"]),
        (b"SELECT 'a'\\:\\:text;", b"SELECT 'a'  ::text;", [b"\\:\\:"]),
        (b"\\", b" ", [b"\\"]),
    ],
)
def test_backslash_commands(
    source: bytes,
    text: bytes,
    commands: list[bytes] | None,
) -> None:
    masked = _mask(source)
    assert masked.text == text
    assert {span.kind for span in masked.spans} == {"command"}
    if commands is not None:
        assert [source[s.start : s.end] for s in masked.spans] == commands
    if len(source) > 1:
        assert not _has_error(masked.text)


@pytest.mark.parametrize(
    "command",
    [
        *(rb"\g", rb"\gx", rb"\g out.txt", rb"\g (format=csv) out.txt"),
        *(rb"\gset", rb"\gset p_", rb"\gexec", rb"\crosstabview a b"),
        *(rb"\watch 2", rb"\parse s"),
    ],
)
def test_commands_that_send_the_statement_end_it(command: bytes) -> None:
    source = b"SELECT 1 AS a " + command + b"\nSELECT 2;"
    masked = _mask(source)
    blank = b" " * (len(command) - 1)
    assert masked.text == b"SELECT 1 AS a ;" + blank + b"\nSELECT 2;"
    name = command[1:].split()[0].decode()
    assert masked.spans == (SkippedSpan("command", 14, 14 + len(command), name),)
    assert not _has_error(masked.text)


@pytest.mark.parametrize("command", [b"\\r", b"\\reset", b"\\ef f", b"\\ev"])
def test_a_reset_drops_the_text_that_was_not_sent(command: bytes) -> None:
    dropped = b"CREATE TABLE a ()\\; SELECT\n'b', :c " + command
    source = b"SELECT 1;\n" + dropped + b"\nSELECT 2;"
    masked = _mask(source)
    assert masked.text.split() == b"SELECT 1; SELECT 2;".split()
    name = command[1:].split()[0].decode()
    assert masked.spans == (SkippedSpan("command", 10, 10 + len(dropped), name),)
    assert masked.literals == {}


def test_a_reset_in_one_branch_keeps_the_text_of_the_other() -> None:
    source = b"CREATE TABLE a ()\n\\if x\n\\r\n\\endif\n;SELECT 1;"
    masked = _mask(source)
    assert _tables(masked.text) == [b"CREATE TABLE a ()"]
    assert not _has_error(masked.text)


@pytest.mark.parametrize(
    ("source", "tables"),
    [
        # A comment before the \\if is also text that psql has not sent.
        ("/* a */\n\\if x\nCREATE TABLE p ()\n\\r\n\\endif\n", []),
        ("SELECT 1\\;\n\\if x\nCREATE TABLE p ()\n\\r\n\\endif\n;", []),
        # Only the text of its own branch is dropped.
        (
            "/* a */\n\\if x\nCREATE TABLE a ();\n\\else\nCREATE TABLE p ()\n\\r\n"
            "\\endif\n",
            ["a"],
        ),
        ("SELECT 'a'\n\\if x\n'b'\n\\r\n\\endif\n;", []),
        # The branch has sent its text before the \\r.
        (
            "SELECT 1\\;\n\\if x\nCREATE TABLE a ();\n\\else\n\\endif\nSELECT 2\n\\r\n",
            ["a"],
        ),
        # psql describes these, and runs them only if a later command says so.
        ("CREATE TABLE p () \\gdesc\n", []),
        ("CREATE TABLE p () \\gdesc\n\\gdesc\n;", []),
        ("CREATE TABLE p () \\gdesc\nSELECT 'b' \\g\n\\g\n", []),
        ("CREATE TABLE a () \\gdesc\n\\g\n", ["a"]),
        ("CREATE TABLE a () \\gdesc\nSELECT 1 \\watch 1\n\\g\n", ["a"]),
        # Each branch starts with the statement described before the \\if.
        (
            "CREATE TABLE a () \\gdesc\n\\if x\nSELECT 1;\n\\else\n\\g\n\\endif\n",
            ["a"],
        ),
        ("CREATE TABLE a () \\gdesc\n\\if x\nSELECT 1;\n\\endif\n\\g\n", ["a"]),
        # Any branch can be the one that psql reads.
        (
            "\\if x\nCREATE TABLE a () \\gdesc\n\\else\nCREATE TABLE b ();\n"
            "\\endif\n\\g\n",
            ["a", "b"],
        ),
        (
            "\\if x\nCREATE TABLE a () \\gdesc\n\\elif y\nCREATE TABLE b () \\gdesc\n"
            "\\endif\n\\g\n",
            ["a", "b"],
        ),
        (
            "CREATE TABLE p () \\gdesc\n\\if x\nSELECT 1;\n\\else\nSELECT 2;\n"
            "\\endif\n\\g\n",
            [],
        ),
        # psql has no text to send if it skips the branch.
        (
            "CREATE TABLE a () \\gdesc\n\\if x\nCREATE TABLE b ()\n\\endif\n\\g\n",
            ["a", "b"],
        ),
        (
            "CREATE TABLE a () \\gdesc\n\\if x\nCREATE TABLE b ()\n\\else\n\\endif\n\\g\n",
            ["a", "b"],
        ),
        (
            "CREATE TABLE p () \\gdesc\n\\if x\n\\q\n\\else\nCREATE TABLE b ()\n"
            "\\endif\n\\g\n",
            ["b"],
        ),
        (
            "CREATE TABLE p () \\gdesc\n\\if x\nSELECT\n\\endif\n1 \\g\n",
            [],
        ),
        # On no path does the described statement run.
        (
            "CREATE TABLE p () \\gdesc\n\\if x\nSELECT 1;\n\\else\nCREATE TABLE b ()\n"
            "\\endif\n\\g\n",
            ["b"],
        ),
        (
            "CREATE TABLE p () \\gdesc\n\\if x\nCREATE TABLE b ()\n\\else\n\\q\n"
            "\\endif\n\\g\n",
            ["b"],
        ),
        # If psql skips the branch, it describes the first statement twice.
        (
            "CREATE TABLE a () \\gdesc\n\\if x\nCREATE TABLE b ()\n\\endif\n\\gdesc\n\\g\n",
            ["a", "b"],
        ),
        (
            "CREATE TABLE a () \\gdesc\n\\if x\nSELECT 1\n\\endif\n\\r\n\\g\n",
            ["a"],
        ),
        # Before psql quits, it sends the text that it has read.
        ("CREATE TABLE a ()\n\\if x\n\\q\n\\endif\n\\r\n", ["a"]),
        (
            "\\if x\nCREATE TABLE a ()\n\\q\n\\else\nCREATE TABLE b ();\n\\endif\n"
            "SELECT 1 \\r\n",
            ["a", "b"],
        ),
        # Nothing after a branch that quits follows it.
        (
            "\\if x\nCREATE TABLE p () \\gdesc\n\\q\n\\else\nSELECT 1;\n\\endif\n\\g\n",
            [],
        ),
        # The first string goes on in the branch.
        ("SELECT 'a'\n\\if x\n'b', 'c' \\gdesc\n\\endif\n", []),
        ("SELECT 'a'\n\\if x\n'b', 'c' \\r\n\\endif\n;", []),
        ("\\if x\nSELECT 'a'\n\\else\nSELECT 1;\n\\endif\n'b' \\gdesc\n", []),
        ("SELECT U&'a'\n\\if x\nUESCAPE '!' \\gdesc\n\\endif\n;", []),
        ("SELECT U&'a'\n\\if x\nUESCAPE '!' \\r\n\\endif\n;", []),
        (
            "SELECT 'a'\n\\if x\n'b'\\; CREATE TABLE p () \\r\n\\endif\n;",
            [],
        ),
        ("/* a */\n\\if x\nCREATE TABLE p ()\n\\gdesc\n\\endif\n", []),
    ],
)
def test_text_that_psql_never_runs_is_not_read(source: str, tables: list[str]) -> None:
    masked = _mask(f"{source}CREATE TABLE ok ();".encode())
    names = [name.split()[2].decode() for name in _tables(masked.text)]
    assert names == [*tables, "ok"]
    assert not _has_error(masked.text)


def test_a_branch_without_sql_does_not_hide_the_next() -> None:
    source = (
        "CREATE TABLE a ()\n\\if x\n\\if y\n\\echo z\n\\endif\n\\else\n"
        "WITH (fillfactor = 80);\nCREATE TABLE b ();\n\\endif\n;"
    )
    masked = _mask(source.encode())
    assert len(_tables(masked.text)) == 2
    assert {span.kind for span in masked.spans} == {"command"}


def test_nothing_of_an_alternative_is_read_after_it_quits() -> None:
    source = b"SELECT 1\n\\if x\n, 2;\n\\else\n, 3\n\\q\n;CREATE TABLE a ();\n\\endif\n"
    masked = _mask(source)
    assert _tables(masked.text) == []
    assert [s.kind for s in masked.spans if s.kind != "command"] == ["alternative"]


def test_only_the_branch_that_quits_is_not_read() -> None:
    source = (
        b"SELECT 1\n\\if x\n\\gset\n\\else\n\\if y\n\\q\n;CREATE TABLE p ();\n\\endif\n"
        b"\\gx\nCREATE TABLE a ();\n\\endif\n"
    )
    masked = _mask(source)
    assert _tables(masked.text) == [b"CREATE TABLE a ()"]
    assert [s.kind for s in masked.spans if s.kind != "command"] == ["alternative"]


def test_text_that_is_only_described_is_part_of_the_spans() -> None:
    source = b"SELECT 'a', :b \\gdesc\nSELECT 'c';"
    masked = _mask(source)
    assert masked.text == b"               ;     \nSELECT 'c';"
    assert masked.spans == (
        SkippedSpan("command", 0, 15, "gdesc"),
        SkippedSpan("command", 15, 21, "gdesc"),
    )
    assert list(masked.literals) == [29]


@pytest.mark.parametrize(
    "source",
    [
        b"SELECT\n\\if x\n1\n\\else\n2 \\gdesc\nCREATE TABLE a ();\n\\endif\n;",
        b"\\if x\nSELECT 1\n\\else\nCREATE TABLE a ();\n\\endif\n\\r\n",
        b"SELECT\n\\if x\n1\n\\else\n2 \\r\nCREATE TABLE a ();\n\\endif\n;",
        b"\\if x\nSELECT 1\n\\else\nCREATE TABLE a ();\n\\endif\n\\gdesc\n",
    ],
)
def test_text_that_never_runs_does_not_hide_an_alternative(source: bytes) -> None:
    (skipped,) = (s for s in _mask(source).spans if s.kind == "alternative")
    assert b"CREATE TABLE a ();" in source[skipped.start : skipped.end]


@pytest.mark.parametrize(
    ("source", "commands"),
    [
        (b"\\i other.sql\n\\ir a\\\\ SELECT 1;", ["i", "ir"]),
        (b"\\COPY t FROM 'f'\n\\quit\nSELECT 1;", ["copy", "quit"]),
        (b"SELECT 1\\; SELECT 2\\:\\:int \\gset p_", [";", ":", "gset"]),
        (b"\\if :x\nSELECT :y;\n\\endif", ["if", None, "endif"]),
        (b"\\\xe9\n\\", ["\ufffd", ""]),
        (b"SELECT 1\n\\if x\n, 2 \\r\n\\endif\n;", ["if", "r", "endif"]),
    ],
)
def test_a_skipped_command_has_its_name(
    source: bytes, commands: list[str | None]
) -> None:
    assert [span.command for span in _mask(source).spans] == commands


@pytest.mark.parametrize("end", ["r", "gdesc"])
def test_a_file_that_runs_inside_dropped_text_keeps_its_span(end: str) -> None:
    source = (
        f"SELECT 1\n\\i a.sql\n+ \\echo x\n\\ir b.sql\n2 \\{end}\nSELECT 3;".encode()
    )
    masked = _mask(source)
    drop = source.index(f"\\{end}".encode())
    first, second = source.index(b"\\i "), source.index(b"\\ir ")
    files = [(first, first + 8, "i"), (second, second + 9, "ir")]
    places = [(span.start, span.end, span.command) for span in masked.spans]
    assert [place for place in places if place[2] != end] == files
    # The rest is as before: all of the text, in order and without gaps.
    assert places[0][0] == 0
    assert places[-1][1] == drop + len(end) + 1
    assert all(a[1] == b[0] and b[0] < b[1] for a, b in itertools.pairwise(places))
    assert masked.text.replace(b";", b" ").split() == [b"SELECT", b"3"]


@pytest.mark.parametrize("dropped", ["", "SELECT 1\n", "SELECT 1 + ("])
@pytest.mark.parametrize("end", ["", "\\r\n", ";\n", "\\gdesc\n", "\\g\n"])
def test_no_file_runs_after_quit_in_a_branch(dropped: str, end: str) -> None:
    dead = f"{dropped}\\i a.sql\n\\if y\n\\ir a.sql\n\\else\n\\q\n\\i a.sql\n\\endif\n{end}"
    sql = f"\\if x\n\\quit\n{dead}\\i a.sql\n\\else\n\\i b.sql\n\\endif\n\\i c.sql\n"
    source = sql.encode()
    spans = _mask(source).spans
    files = [span for span in spans if span.command in {"i", "ir"}]
    assert [source[span.start : span.end] for span in files] == [
        b"\\i b.sql",
        b"\\i c.sql",
    ]
    # Each command that does not run has the name of the one that is why.
    names = {span.command for span in spans if span.end <= sql.index("\\else\n\\i b")}
    assert names <= {"if", "quit", None}


@pytest.mark.parametrize("end", ["\\r", "\\gdesc", ";"])
def test_a_file_that_runs_beside_an_alternative_keeps_its_span(end: str) -> None:
    source = (
        "SELECT 1\n\\i a.sql\n\\if x\n+ 3\n\\else\n"
        f"+ 2 \\i b.sql\n \\ir c.sql\n + 4\n\\endif\n{end}\n"
    ).encode()
    spans = _mask(source).spans
    assert [span.command for span in spans if span.command in {"i", "ir"}] == [
        "i",
        "i",
        "ir",
    ]
    skipped = b"".join(
        source[span.start : span.end] for span in spans if span.kind == "alternative"
    )
    assert b"+ 2" in skipped
    assert b"+ 4" in skipped
    assert all(a.end <= b.start for a, b in itertools.pairwise(spans))
    assert all(source[span.start : span.end].strip() for span in spans)


def test_a_file_can_run_where_two_skipped_texts_meet() -> None:
    source = b"SELECT 1 \\if x\n+ 1\n\\else\n+ 2 ; \\i a.sql\n\\endif\n+ 2 \\r\n"
    spans = _mask(source).spans
    assert all(a.end <= b.start for a, b in itertools.pairwise(spans))
    assert b"\\i a.sql" in [source[s.start : s.end] for s in spans if s.command == "i"]


def test_nothing_runs_after_quit() -> None:
    source = b"CREATE TABLE a ()\n\\q\nCREATE TABLE fake (); '"
    masked = _mask(source)
    assert masked.spans == (SkippedSpan("command", 18, len(source), "q"),)
    assert _tables(masked.text) == [b"CREATE TABLE a ()"]

    branch = b"\\if x\n\\q\nCREATE TABLE fake ();\n\\else\nCREATE TABLE a ();\n\\endif"
    masked = _mask(branch + b"\nCREATE TABLE b ();")
    assert _tables(masked.text) == [b"CREATE TABLE a ()", b"CREATE TABLE b ()"]
    assert ("alternative", b"CREATE TABLE fake ();") in _skipped(branch)


@pytest.mark.parametrize(
    ("source", "tables"),
    [
        # The text before and after the command are one word to the server.
        (b"SELECT a\\echo x\\\\b;", None),
        (b"DO 'a'\\echo x\\\\'b; CREATE TABLE fake ();';", None),
        # Here the server gets two strings, because psql leaves out the newline.
        (b"DO 'a'\n\\echo x\\\\ 'b';", []),
        (b"SELECT 1 \\echo x \\\\ + 2;", []),
        (b"\\echo x\\\\CREATE TABLE a ();", [b"CREATE TABLE a ()"]),
    ],
)
def test_sql_on_the_same_line_after_a_command(
    source: bytes,
    tables: list[bytes] | None,
) -> None:
    text = _mask(source).text
    assert _has_error(text) is (tables is None)
    assert _tables(text) == (tables or [])
    assert len(_mask(source).literals) == source.count(b"'") // 2


def test_both_sides_of_a_condition_stay_readable() -> None:
    source = b"""\\if :{?fast}
CREATE TABLE a (x int);
\\elif false
CREATE TABLE b (x int);
\\else
CREATE TABLE c (x int);
\\endif
"""
    masked = _mask(source)
    assert len(_tables(masked.text)) == 3
    assert not _has_error(masked.text)


def test_each_branch_continues_the_text_before_the_condition() -> None:
    # Without this, the second "(" would look unclosed and hide the COPY.
    source = b"SELECT\n\\if a\n(1\n\\else\n(2\n\\endif\n);COPY t FROM STDIN;\n1\n\\.\n"
    assert ("copy_data", b"1\n\\.") in _skipped(source)


@pytest.mark.parametrize(
    ("source", "tables", "alternatives"),
    [
        # A statement goes on into the branches. Another branch can still hold
        # whole statements after the end of that one.
        (b"DO\n\\if a\n'b'\n\\else\n'c'\n\\endif\n;", [], [b"'c'"]),
        (
            b"SELECT 1\n\\if a\n, 2;\nCREATE TABLE b ();\n\\elif c\n, 3; CREATE TABLE d ();"
            b"\n\\else\n\\echo x\n , :e \\g\nCREATE TABLE f ();\n\\endif",
            [b"CREATE TABLE b ()", b"CREATE TABLE d ()", b"CREATE TABLE f ()"],
            [b", 3;", b", :e"],
        ),
        # A statement goes on after the branches.
        (
            b"\\if a\nCREATE TABLE b ()\n\\else\nCREATE TABLE c ()\n\\endif\n;",
            [b"CREATE TABLE b ()"],
            [b"CREATE TABLE c ()"],
        ),
        (
            b"\\if a\nSELECT 1;\n\\else\nCREATE TABLE b ()\n\\endif\n;",
            [b"CREATE TABLE b ()"],
            [],
        ),
        # The first branch adds nothing, so the second can be read.
        (b"DO\n\\if a\n\\echo b\n\\else\n'c'\n\\endif\n;", [], []),
        # Branches in a branch that is not read, with COPY data in it.
        (
            b"SELECT 1\n\\if a\n, 2\n\\else\n, 3;\n\\if b\nCOPY t FROM STDIN;\n'\n\\.\n"
            b"\\else\nCREATE TABLE c ();\n\\endif\n\\endif\n; CREATE TABLE d ();",
            [b"CREATE TABLE d ()"],
            [
                b", 3;\n\\if b\nCOPY t FROM STDIN;\n'\n\\.\n"
                b"\\else\nCREATE TABLE c ();\n\\endif"
            ],
        ),
        (
            b"SELECT 1\n\\if a\n, 2\n\\else\n, 3\n\\if b\n, 4\n\\else\n, 5\n\\endif\n\\endif\n;",
            [],
            [b", 3\n\\if b\n, 4\n\\else\n, 5\n\\endif"],
        ),
        (b"SELECT 1\n\\if a\n, 2\n\\else\n, 3;", [], [b", 3;"]),
        (b"SELECT 1\n\\if a\n, 2\n\\else\n, 3; '", [], [b", 3;"]),
    ],
)
def test_text_that_only_fits_another_branch_is_reported(
    source: bytes,
    tables: list[bytes],
    alternatives: list[bytes],
) -> None:
    masked = _mask(source)
    assert _tables(masked.text) == tables
    assert not _has_error(masked.text)
    skipped = _skipped(source)
    assert [text for kind, text in skipped if kind == "alternative"] == alternatives
    for literal in masked.literals:
        assert masked.text[literal : literal + 1] == b"'"


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (b"SELECT :a, :'b', :\"c\";", b"SELECT _a, ':b', \":c\";"),
        (b"SELECT :{?a}, :{?abc};", b"SELECT true , true   ;"),
        # A variable can stand for a keyword-like name or part of a name.
        (b"SELECT * FROM :s.:table;", b"SELECT * FROM _s._table;"),
        (b"SELECT * FROM t_:n;", b"SELECT * FROM t__n;"),
        (b"SELECT x:::t;", b"SELECT x::_t;"),
        (b"SELECT f(a := :v);", b"SELECT f(a := _v);"),
        (b"SELECT :\xff\xc3\xa9;", b"SELECT ____;"),
        # Only a number fits here.
        (b"SELECT 1 LIMIT :n OFFSET 2;", b"SELECT 1 LIMIT 11 OFFSET 2;"),
        (b"ALTER SEQUENCE s RESTART WITH :n;", b"ALTER SEQUENCE s RESTART WITH 11;"),
        (b"ALTER ROLE r CONNECTION LIMIT :n;", b"ALTER ROLE r CONNECTION LIMIT 11;"),
        (
            b"CREATE TABLE t (a varchar(:n), b numeric(:p,:s));",
            b"CREATE TABLE t (a varchar(11), b numeric(11,11));",
        ),
        # Only a string fits here.
        (b"ALTER ROLE r PASSWORD :pw;", b"ALTER ROLE r PASSWORD 'x';"),
        (b"COMMENT ON TABLE t IS :txt;", b"COMMENT ON TABLE t IS 'xx';"),
        # A "$" would belong to the name.
        (b"SELECT :v$$a$$;", b"SELECT _ $$ $$;"),
        (b"SELECT x.limit = :n;", b"SELECT x.limit = _n;"),
        # A statement does not start with a name.
        (b":explain SELECT 1;\n:query;", b"         SELECT 1;\n      ;"),
        # These colons cannot belong to a slice or a JSON key.
        (b"SELECT a[1:n + :m];", b"SELECT a[1:n + _m];"),
        (b"SELECT a[f(:n)];", b"SELECT a[f(_n)];"),
        (b"SELECT ARRAY[:a, :b], ARRAY[[:c]];", b"SELECT ARRAY[_a, _b], ARRAY[[_c]];"),
        (b"SELECT JSON_OBJECT(:'k':v);", b"SELECT JSON_OBJECT(':k':v);"),
        (b"SELECT JSON_OBJECT('k' VALUE :v);", b"SELECT JSON_OBJECT('k' VALUE _v);"),
        (
            b"SELECT JSON_OBJECT(escape VALUE NOT :v, between VALUE :v) FROM t;",
            b"SELECT JSON_OBJECT(escape VALUE NOT _v, between VALUE _v) FROM t;",
        ),
        (
            b"SELECT JSON_OBJECT('k' VALUE a NOT BETWEEN :v AND :w);",
            b"SELECT JSON_OBJECT('k' VALUE a NOT BETWEEN _v AND _w);",
        ),
    ],
)
def test_variables_become_sql_that_parses(source: bytes, text: bytes) -> None:
    assert _has_error(source)
    masked = _mask(source)
    assert masked.text == text
    assert {span.kind for span in masked.spans} == {"variable"}
    assert not _has_error(masked.text)


@pytest.mark.parametrize(
    ("source", "found"),
    [
        (
            b"SELECT a[1:n], a[:n], a[:'n'], a[:\"n\"()], a[1:2], a[f(1):n];",
            [b":n", b":n", b":'n'", b':"n"', b":2", b":n"],
        ),
        (b"SELECT JSON_OBJECT('k':v), JSON_OBJECTAGG(k:f());", [b":v", b":f"]),
        # Always a variable, or never one.
        (b"SELECT :v, a[1:n + :m], ARRAY[:v];", [b":n"]),
        (b"SELECT a[1: n], a[:], a[1::n], a[1\\:n], 'a[:n]' /* a[:n] */;", []),
        # psql does not run the text around it.
        (b"SELECT a[:n]\n\\r\nSELECT 1;", []),
        (b"SELECT 1;\n\\q\nSELECT a[:n];", []),
        (b"SELECT a[:n] \\gdesc\n", []),
        (b"SELECT 1\n\\if x\n;\n\\else\n+ a[:n];\n\\endif\nSELECT 2;", []),
    ],
)
def test_places_that_can_be_a_variable_or_sql_are_listed(
    source: bytes, found: list[bytes]
) -> None:
    prepared = _mask(source)
    assert [source[start:end] for start, end in prepared.maybe_variables] == found
    assert prepare_sql(source, psql=False).maybe_variables == ()


@pytest.mark.parametrize(
    ("source", "found"),
    [
        # Only a CREATE FUNCTION goes on after the ";" in its body.
        (
            b"CREATE\n\\if x\nTABLE\n\\else\nFUNCTION\n\\endif\n"
            b"f() BEGIN ATOMIC SELECT 1; END;",
            [b"BEGIN"],
        ),
        (
            b"CREATE\n\\if x\nOR\n\\endif\nREPLACE FUNCTION f() BEGIN ATOMIC\n"
            b"SELECT 1; END;",
            [b"BEGIN"],
        ),
        (
            b"CREATE\n\\if x\nOR REPLACE\n\\endif\nFUNCTION f() RETURNS int\n"
            b"RETURN 1;\nCOPY t FROM STDIN;\n1\n\\.\n",
            [],
        ),
        # A comment does not change a COPY, but "\\g" sends it instead of the COPY.
        (b"\\if x\n/* a */\n\\endif\nCOPY t FROM STDIN;\n1\n\\.\n", []),
        (b"COPY t FROM STDIN;\n\\.\n\\if x\n/* a */\n\\endif\n\\g\n", [b"\\g"]),
        (
            b"COPY t FROM STDIN;\n\\.\n\\if x\n/* a */\n\\else\n\\q\n\\endif\n\\g\n",
            [b"\\g"],
        ),
        (
            b"COPY t FROM STDIN;\n\\.\n\\if x\n/* a */\n\\if x\nSELECT 1;\n\\endif\n"
            b"\\endif\n\\g\n",
            [b"\\g"],
        ),
        # A variable can hold any SQL.
        (b"\\if x\n:a\n\\endif\nCOPY t FROM STDIN;\n", [b";"]),
        # psql finds only the last command if it skips the first branch.
        (
            b"SELECT 1;\n\\if x\nCOPY t FROM STDIN;\n'\n\\.\n\\else\n"
            b"COPY t FROM STDIN;\n\\.\n-- '\n\\endif\n\\g\nSELECT 2;",
            [b"\\else", b";", b"\\g"],
        ),
        # The same if the branch ends with "\\q".
        (
            b"\\if x\nCOPY t FROM STDIN;\n'\n\\.\n\\q\n\\endif\n-- '\n\\endif\n"
            b"SELECT 1;",
            [b"\\endif"],
        ),
        # The second COPY is not in the branch, but psql can still skip its text.
        (
            b"\\if x\nCOPY t FROM STDIN;\nit's\n\\.\n\\endif\nCOPY t FROM STDIN;\n"
            b"'; \\endif\nSELECT 1;\n\\.\n",
            [b"\\endif", b";"],
        ),
        (
            b"CREATE\n\\if x\nUNLOGGED\n\\endif\nTABLE t (a int);\n"
            b"COPY t FROM STDIN;\n1\n\\.\n",
            [],
        ),
        # The two paths no longer agree where a statement starts.
        (
            b"SELECT (1\n\\if x\n)\n\\endif\n;\nCOPY t FROM STDIN;\n1\n\\.\n",
            [b"\\endif", b";"],
        ),
        # The same if psql quits in the branch that closes the bracket.
        (b"SELECT (1\n\\if x\n);\n\\q\n\\endif\n, 2;\nSELECT 1;", [b"\\endif"]),
        (
            b"CREATE FUNCTION f() RETURNS int BEGIN ATOMIC\n\\if x\nRETURN 1; END\n"
            b"\\q\n\\endif\nSELECT 1;",
            [b"\\endif"],
        ),
        # psql forgets the E on the next line, so it runs the \\endif.
        (
            b"\\if x\nSELECT E'a'\n'b\\' || '\n';\n\\endif\nSELECT 1;\n-- ';",
            [b"'b\\' || '"],
        ),
        (b"\\echo a\nSELECT E'a'\n'b\\'';\nSELECT 1; -- '", [b"'b\\''"]),
        (b"SELECT E'a'\n'b\\'';\nCOPY t FROM STDIN;\n1\n'", [b"'b\\''"]),
        # Also if the string has no end for psql.
        (b"\\echo a\nSELECT E'a'\n'b\\'';\nSELECT 1;", [b"'b\\''"]),
        # Such a part is no problem if both read the same.
        (b"\\echo a\nSELECT E'a'\n'b\\n''c';\nSELECT 1; -- '", []),
        # Also if the scan sees a command or a statement only as a part of a string.
        (
            b"SELECT E'a'\n'b\\' || ';\nSELECT '\n\\r\nCREATE TABLE t();\n-- ';\n",
            [b"'b\\' || '"],
        ),
        (
            b"SELECT E'a'\n'b\\' || ';\nSELECT ';\nCREATE TABLE t();\n-- ';\n",
            [b"'b\\' || '"],
        ),
        (b"SELECT E'a'\n'b\\'c';\nSELECT 1; -- '", [b"'b\\'c'"]),
        # A string can also be such a part on only some paths, or after a command.
        (
            b"SELECT E'a'\n\\if x\n/* c */\n\\endif\n'b\\' \\;\nSELECT 1; -- '",
            [b"'b\\'"],
        ),
        (
            b"SELECT E'a'\n\\if x\n'x';\n\\else\n'b\\' \\;\n\\endif\nSELECT 1; -- '",
            [b"'b\\'"],
        ),
        (
            b"SELECT\n\\if x\nE'a'\n\\else\n1,\n\\endif\n'b\\' \\;\nSELECT 1; -- '",
            [b"'b\\' \\;\nSELECT 1; -- '"],
        ),
        (b"SELECT E'a'\n  \\echo x\\\\ 'b\\' \\;\nSELECT 1; -- '", [b"'b\\'"]),
        (
            b"SELECT E'a'\n  \\echo x\\\\ 'b'\n'c\\' \\;\nSELECT 1; -- '",
            [b"'c\\'"],
        ),
        (b"SELECT E'a', 'b\\';\nSELECT 1; -- '", []),
        (b"SELECT E'a';\n\\if x\nSELECT\n'b\\';\n\\endif\nSELECT 1; -- '", []),
        # A command can join the text around it to a comment or a string.
        (b"SELECT 1 /\\echo x\\\\* \\;\nSELECT 1; -- */", [b"\\echo x\\\\"]),
        (
            b"SELECT 1 /\n\\if x\n;\n\\else\\\\* \\;\n\\endif\nSELECT 1; -- */",
            [b"\\else\\\\"],
        ),
        # Or to a "--" comment, also on only one path.
        (b"SELECT 1 -- c\n\\echo x\\\\ '\n; SELECT 2; -- '", [b"\\echo x\\\\"]),
        (b"SELECT 1 -- c\n\\echo x\\\\\\; SELECT '\n'; -- '", [b"\\echo x\\\\"]),
        (
            b"SELECT 1 -- c\n\\echo x\n\\echo y\\\\ '\n; SELECT 2; -- '",
            [b"\\echo y\\\\"],
        ),
        (
            b"SELECT 1 -- c\n\\if x\n+ 1\n\\endif\n\\echo x\\\\ '\n; SELECT 2; -- '",
            [b"\\echo x\\\\"],
        ),
        (
            b"SELECT 1\n\\if x\n-- c\n\\else\n+ 1\n\\endif\\\\ '\n; SELECT 2; -- '",
            [b"\\endif\\\\"],
        ),
        (
            b"SELECT 1 -- c\n\\if x\n+ 1\n\\else\\\\ '\n; SELECT 2; -- '\n\\endif\n;",
            [b"\\else\\\\"],
        ),
        (
            b"SELECT 1\n\\if x\n\\if y\n-- c\n\\endif\n\\endif\n\\echo x\\\\ '\n;-- '",
            [b"\\echo x\\\\"],
        ),
        (
            b"\\if x\nSELECT 1 \\; -- c\n\\else\n;\n\\endif\n"
            b"\\echo x\\\\ SELECT '\n; SELECT 2; -- '",
            [b"\\echo x\\\\"],
        ),
        # The text before it can be a block comment, also on only one path.
        *(
            (
                start + b"\n-- c\n\\echo x\\\\ SELECT '\n; SELECT 2; -- '",
                [b"\\echo x\\\\"],
            )
            for start in (
                b"/* c */",
                b"/* c */\n\\if x\n;\n\\endif",
                b"/* c */\n\\if x\n\\r\n\\endif",
                b"/* c */\n\\if x\nSELECT 1\n\\q\n\\endif",
                b"\\if x\n/* c */\n\\else\nSELECT 1;\n\\endif",
            )
        ),
        # But not if psql has sent or dropped the comment, or has no text before it.
        (b"-- c\n\\echo x\\\\ SELECT 2;", []),
        (b"SELECT 1; -- c\n\\echo x\\\\ SELECT 2;", []),
        (b"SELECT 1 -- c\n;\n\\echo x\\\\ SELECT 2;", []),
        (b"SELECT 1 -- c\n\\g\n\\echo x\\\\ SELECT 2;", []),
        (b"SELECT 1 -- c\n\\r\n\\echo x\\\\ SELECT 2;", []),
        (b"SELECT 1 -- c\n\\g\\\\ SELECT 2;", []),
        (b"SELECT 1 -- c\n+ 1 \\echo x\\\\ ;", []),
        (b"\\if x\nSELECT 1; -- c\n\\endif\n\\echo x\\\\ SELECT 2;", []),
        (b"\\if x\nSELECT 1 -- c\n;\n\\endif\n\\echo x\\\\ SELECT 2;", []),
        # A command at the start of a statement joins nothing, also in a branch.
        (b"\\if x\n\\echo x\\\\SELECT 1;\n\\endif", []),
        (b"\\if x\n:v\n\\else\n;\n\\endif\n\\echo x\\\\* \\;", [b"\\echo x\\\\"]),
        # A COPY can be put together from parts, or hold other words.
        (b"COPY t\n\\if x\n(a)\n\\endif\nFROM STDIN;\n", [b";"]),
        (b"COPY t\n\\if x\n(a)\n\\endif\nTO STDOUT;\n", []),
        (b"SELECT 1\n\\if x\n, 2\n\\endif\n;\n\\g\n", []),
    ],
)
def test_places_where_data_depends_on_a_branch_are_listed(
    source: bytes, found: list[bytes]
) -> None:
    assert [source[start:end] for start, end in _mask(source).maybe_data] == found


def test_a_comment_in_a_branch_does_not_end_a_string_in_the_next() -> None:
    masked = _mask(b"DO 'a'\n\\if x\n/* c */\n\\else\n'b'\n\\endif\n;")
    assert [literal.value for literal in masked.literals.values()] == [b"ab"]


def test_variable_spans_cover_the_whole_reference() -> None:
    assert _skipped(b"SELECT :a, :'b', :\"c\", :{?d}, :'e;") == [
        ("variable", b":a"),
        ("variable", b":'b'"),
        ("variable", b':"c"'),
        ("variable", b":{?d}"),
        # The name has no closing quote, so this is a colon and an open string.
        ("unterminated", b"'e;"),
    ]


@pytest.mark.parametrize(
    "copy",
    [
        b"COPY t FROM STDIN;",
        b"copy s.t (a, b) from stdin with (format csv);",
        b"""COPY "from" FROM STDIN; -- it's data""",
        b"COPY t FROM STDIN \\g",
        b"COPY public.from FROM STDIN;",
        b"COPY t FROM STDIN \\gexec",
        b"COPY t FROM STDIN;\n\\.\n\\g",
        b"COPY t FROM STDIN;\n\\.\nSELECT 1 \\watch 1\n-- a\n\\gx",
        b"COPY t FROM STDIN \\gdesc\n\\g",
        b"SELECT 1\\; COPY t FROM STDIN;",
        b"\\copy t from stdin",
        b'\\COPY "a b" . t (a, "c)") FROM STDIN csv',
        b"\xef\xbb\xbfCOPY t FROM STDIN;",
        b"CREATE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT CASE WHEN a THEN 1 END;"
        b" END; COPY t FROM STDIN;",
    ],
)
@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_copy_data(copy: bytes, newline: bytes) -> None:
    # In CSV too, psql stops at the first "\." line, even in a quoted field.
    data = newline.join([b"it's\t$$ :a", b'"/* \\. ', b"\\.x", b"\\."])
    source = newline.join([copy, data, b"SELECT 1;", b""])
    masked = _mask(source)
    start = len(copy + newline)
    end = start + len(data)
    assert SkippedSpan("copy_data", start, end) in masked.spans
    assert masked.text[start:end].split() == []
    assert masked.text[end:] == source[end:]
    assert not _has_error(masked.text)


@pytest.mark.parametrize(
    "source",
    [
        b"COPY t TO STDOUT;\nSELECT :a;",
        b"COPY t FROM 'stdin';\nSELECT :a;",
        b"COPY t FROM PROGRAM 'x';\nSELECT :a;",
        b"\\copy t to stdout\nSELECT :a;",
        b"\\copy t from pstdin\nSELECT :a;",
        b"\\copy (select a from stdin) to x\nSELECT :a;",
        b"SELECT 'COPY t FROM STDIN;';\nSELECT :a;",
        b"COPY t FROM STDIN \\r\nSELECT :a;",
        b"COPY t FROM STDIN \\gdesc\nSELECT :a;",
        b"COPY t FROM STDIN \\; SELECT ( \\g\nSELECT :a;",
        b"SELECT 1;\n\\g\nSELECT :a;",
        # The body of a function does not run here.
        b"CREATE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT 1; "
        b"COPY t FROM STDIN; END;\nSELECT :a;",
        b"COPY t FROM STDIN;",
        b"COPY t FROM STDIN;\n",
    ],
)
def test_no_copy_data(source: bytes) -> None:
    assert "copy_data" not in {span.kind for span in _mask(source).spans}


def test_copy_data_without_an_end_runs_to_the_end_of_the_file() -> None:
    source = b"COPY t FROM STDIN;\n1\nSELECT 1;\n"
    assert _skipped(source) == [("copy_data", b"1\nSELECT 1;\n")]
    assert _mask(source).text == b"COPY t FROM STDIN;\n \n         \n"


# "\;" sends both statements together, and psql still reads two blocks.
@pytest.mark.parametrize("separator", [b"; ", b"\\;"])
def test_two_copies_on_one_line_read_their_data_in_turn(separator: bytes) -> None:
    copies = b"COPY t FROM STDIN" + separator + b"COPY u FROM STDIN; SELECT '\n"
    source = copies + b"1\n\\.\n2\n\\.\n:a', :b;"
    assert [span for span in _skipped(source) if span[0] != "command"] == [
        ("copy_data", b"1\n\\."),
        ("copy_data", b"2\n\\."),
        ("variable", b":b"),
    ]


@pytest.mark.parametrize(
    "opener",
    [
        b"'",
        b"E'a\\'",
        b"E'a'\n'\\'",
        b"U&'",
        b'"',
        b'U&"',
        b"$$",
        b"$a$ $b$",
        b"/* /* */",
    ],
)
def test_unterminated_text_is_blanked(opener: bytes) -> None:
    source = b"SELECT 1; " + opener + b"\nCREATE TABLE t (a int);\n\\g :a\n"
    masked = _mask(source)
    assert masked.spans == (SkippedSpan("unterminated", 10, len(source)),)
    assert masked.text[:10] == b"SELECT 1; "
    assert masked.text[10:].split() == []
    assert _tables(masked.text) == []


def test_unterminated_text_replaces_spans_inside_it() -> None:
    source = b"COPY t FROM STDIN; SELECT :a, 'x\n1\n\\.\ny"
    assert _skipped(source) == [
        ("variable", b":a"),
        ("unterminated", b"'x\n1\n\\.\ny"),
    ]


@pytest.mark.parametrize(
    "statement",
    [
        # psql does not count brackets, so the statement ends at the semicolon.
        b"SELECT (a[[1);",
        # The dot belongs to the number, so END is not a name after a dot.
        b"CREATE FUNCTION f() BEGIN ATOMIC SELECT CASE WHEN a THEN 1. END; END;",
    ],
)
def test_the_scan_finds_the_end_of_a_statement(statement: bytes) -> None:
    source = statement + b"COPY t FROM STDIN;\n'\n\\.\n"
    assert _skipped(source) == [("copy_data", b"'\n\\.")]


def test_a_repeated_copy_reads_data_again() -> None:
    source = b"COPY t FROM STDIN;\n\\.\n\\g\nCREATE TABLE fake ();\n\\.\n\\g\n1\n\\.\n"
    assert _skipped(source) == [
        ("copy_data", b"\\."),
        ("command", b"\\g"),
        ("copy_data", b"CREATE TABLE fake ();\n\\."),
        ("command", b"\\g"),
        ("copy_data", b"1\n\\."),
    ]


@pytest.mark.parametrize(
    ("source", "text"),
    [
        (b"/* a /* ' */ :b \\g\n; /**/ */SELECT 1;", b"\nSELECT 1;"),
        # A comment can touch an operator, and a string can go on after it.
        (b"SELECT 1+/*; CREATE TABLE fake ();*/2;", b"SELECT 1+2;"),
        (b"SELECT 'a'||--'\n'b';", b"SELECT 'a'||\n'b';"),
        (b"SELECT 1 -- a\r, 2 /***/;-- it's", b"SELECT 1 \r, 2 ;"),
        # A block comment keeps two strings apart.
        (b"SELECT 'a'/*\n*/, 'b';", b"SELECT 'a'\n, 'b';"),
    ],
)
def test_comments_are_blanked(source: bytes, text: bytes) -> None:
    masked = _mask(source)
    assert masked.text.replace(b" ", b"") == text.replace(b" ", b"")
    assert masked.spans == ()
    assert not _has_error(masked.text)


@pytest.mark.parametrize(
    "source",
    [
        b" ".join(b"$a%d$" % number for number in range(25_000)),
        b"/*" * 100_000,
    ],
    ids=["dollar tags", "comments"],
)
def test_many_open_tokens_mask_and_parse_quickly(source: bytes) -> None:
    get_parser("postgres")
    started = time.perf_counter()
    masked = _mask(source)
    assert not _has_error(masked.text)
    assert time.perf_counter() - started < 1
    assert [span.kind for span in masked.spans] == ["unterminated"]


@pytest.mark.parametrize(
    "unit",
    [
        *(b"\\a ", b"\\;", b"\\echo '", b"\\if ( ", b"\\copy t from stdin\n"),
        *(b"COPY t FROM STDIN;", b"COPY t FROM STDIN;\n1\n\\.\n"),
        *(
            b":a ",
            b":'a",
            b"$a ",
            b"$a",
            b"([",
            b"''",
            b"E'a'\n",
            b"'a'\n",
            b"'\n",
            b"- ",
            b"\x00",
            b"a",
        ),
        *(
            b"\\g (",
            b"\\g ()|",
            b"\\r ",
            b"\\q ",
            b"a \\r ",
            b"a \\gdesc ",
            b"\\if a\nb \\gdesc\n\\endif\n",
            b":a$$",
            b"'a':'b'",
        ),
        *(
            b"'a'\n\\p\n",
            b"U&'a' /**/ ",
            b"COPY t FROM STDIN\\;",
            b"\\g\n",
            b"1.",
            b".",
        ),
        *(
            b"a\\if x\nb\n\\else\nc\n",
            b"a\\if x\n;\n\\else\n(\n",
            b"/* */ ",
            b"--''--\n",
            b"U&'a' ",
            b"U&'a' UESCAPE ",
            b"$a$ $a$ ",
            b"$a$",
        ),
        *(b"/*", b"E'\\\\u0061", b"'a'\n:'b'\n"),
    ],
)
def test_long_input_takes_linear_time(unit: bytes) -> None:
    # A quadratic scan of 200 KB takes minutes, so this bound has much slack.
    source = unit * (200_000 // len(unit))
    started = time.perf_counter()
    prepare_sql(source)
    for start in (b"\\copy t" + b" " * 200_000, b"SELECT U&'", b"SELECT E'", b"x"):
        prepare_sql(start + source)
    assert time.perf_counter() - started < 10


@pytest.mark.parametrize(
    "source",
    [
        b"(" + b"[" * 60_000 + b"\n\\if a\n" + b")\n\\elif a\n" * 60_000,
        b"(" + b"[" * 60_000 + b"\n\\if a\n" + b"b\n\\elif a\n" * 60_000,
        b"COPY t FROM STDIN\\;" * 20_000 + b"\\g\n" * 60_000,
        b"a" + b"\\if a\nb\n\\else\nc\n" * 20_000 + b"\\endif\n" * 20_000,
        b"DO" + b"\\if a\n'b'\n\\else\n'c'\n\\endif\n" * 20_000,
        b"U&'a'" + b"\n\\p\n" * 60_000 + b"'a'" + b" /**/" * 60_000 + b"UESCAPE",
        # COPY data that psql reads like SQL if it skips the branch.
        b"\\if a\nCOPY t FROM STDIN;\nit's\n\\.\n\\endif\n" * 20_000,
        b"\\if a \\\\ COPY t FROM STDIN; " * 20_000,
        b"\\if a\nCOPY t FROM STDIN;\n\\endif\n" * 20_000,
        b"".join(
            b"\\if a\nCOPY t FROM STDIN;\n$a%d$\n\\.\n\\endif\n" % number
            for number in range(20_000)
        ),
    ],
    ids=["brackets", "alternatives", "copies", "nested", "string", "clause"]
    + ["skipped quotes", "skipped line", "no data", "skipped dollar quotes"],
)
def test_repeated_states_take_linear_time(source: bytes) -> None:
    started = time.perf_counter()
    prepare_sql(source)
    assert time.perf_counter() - started < 5


def _only_literal(source: bytes) -> tuple[SqlLiteral, bytes]:
    """Return the one literal in ``SELECT <literal> ;`` and its prepared text."""
    prepared = _mask(source)
    (literal,) = prepared.literals.values()
    assert not _has_error(prepared.text)
    nodes = [get_parser("postgres").parse(prepared.text).root_node]
    spans = set()
    while nodes:
        node = nodes.pop()
        if node.type == "Sconst" or node.type.endswith("_literal"):
            spans.add((node.start_byte, node.end_byte))
        nodes.extend(node.children)
    assert spans == {(literal.start, literal.end)}
    return literal, prepared.text[literal.start : literal.end]


@pytest.mark.parametrize(
    ("literal", "text", "value"),
    [
        (rb"'a'", rb"'a'", b"a"),
        (rb"'a\nb'", rb"'a\nb'", rb"a\nb"),
        (rb"'a''b'", rb"'a''b'", b"a'b"),
        (b"'\xc3\xa9'", b"'__'", b"\xc3\xa9"),
        # A string goes on after a gap with a newline.
        (b"'a'\n'b'\r\n'c'", b"'a \n b \r\n c'", b"abc"),
        (b"'a' -- it's\n -- x\n 'b'", b"'a         \n     \n  b'", b"ab"),
        (b"'a'''\n'''b'", b"'a'' \n ''b'", b"a''b"),
        # "--''--" is a comment, and quotes in it do not count.
        (b"'a'\n--''--\n'b'", b"'a \n      \n b'", b"ab"),
        (rb"E'a\'b\\'", rb"E'a  b  '", b"a'b\\"),
        (rb"E'\x41\101\u0041\U00000041'", None, b"AAAA"),
        (rb"E'\b\f\n\r\t\v\q\''", None, b"\b\f\n\r\t\vq'"),
        (rb"E'\xc3\251\ud83d\ude00'", None, "é😀".encode()),
        (b"e'a\\''\n'\\'b'", b"e'a   \n   b'", b"a''b"),
        # The grammar does not allow a backslash at the end of a line.
        (b"E'a\\\nb\\\\\nc'", b"E'a \nb  \nc'", b"a\nb\\\nc"),
        (rb"U&'d\0061t\+000061\\'", rb"'  d\0061t\+000061\\'", b"data\\"),
        (rb"u&'\D83D\DE00'", None, "😀".encode()),
        # An escape in a U& string can lie in two parts.
        (b"U&'\\00'\n'61'''", b"'  \\00 \n 61'''", b"a'"),
        (b"U&'!0061' UESCAPE '!'", b"'  !0061            '", b"a"),
        (b"U&'n0061' /*'*/uescape--'\nE'n'", b"'  n0061                 \n   '", b"a"),
        (b"U&'!0061'UESCAPE $$!$$", b"'  !0061             '", b"a"),
        (b"B'01'\n'10'", b"' 01 \n 10'", b"0110"),
        (b"X'1f'\n'2e'", b"' 1f \n 2e'", b"1f2e"),
        (b"$$ it's /* $$", b"$$         $$", b" it's /* "),
        (b"$a$$b$ \n$a$", b"$$     \n $$", b"$b$ \n"),
        # The two tags look the same in ASCII.
        (b"$\xc3\xa9$$\xc3\xa8$$\xc3\xa9$", b"$$" + b" " * 8 + b"$$", b"$\xc3\xa8$"),
        # The grammar allows 63 letters in a tag.
        (b"$%b$a$%b$" % (b"t" * 64, b"t" * 64), None, b"a"),
    ],
)
def test_a_string_is_one_literal_with_its_value(
    literal: bytes,
    text: bytes | None,
    value: bytes,
) -> None:
    found, prepared = _only_literal(b"SELECT /* \xc3\xa9 */ " + literal + b" ;")
    assert (found.start, found.end) == (16, 16 + len(literal))
    assert found.value == value
    if text is not None:
        assert prepared == text


@pytest.mark.parametrize(
    ("literal", "content", "exact"),
    [
        (b"'ab'", b"ab", True),
        (b"''", b"", True),
        (b"'a''b'", b"a''b", False),
        (b"'a'\n'b'", b"a'\n'b", False),
        (b"E'ab'", b"ab", True),
        (rb"E'a\\b'", rb"a\\b", False),
        (b"U&'ab'", b"ab", True),
        (b"U&'ab' UESCAPE '!'", b"ab", True),
        (rb"U&'a\0062'", rb"a\0062", False),
        (b"U&'a''b'", b"a''b", False),
        (b"$x$ab$x$", b"ab", True),
    ],
)
def test_the_content_is_exact_only_if_it_is_the_value(
    literal: bytes,
    content: bytes,
    exact: bool,
) -> None:
    source = b"SELECT " + literal + b" ;"
    found, _ = _only_literal(source)
    assert source[found.content_start : found.content_end] == content
    assert found.exact is exact


@pytest.mark.parametrize(
    "literal",
    [
        *(rb"E'\u12'", rb"E'\U0000006'", rb"E'\ud83d'", rb"E'\ud83dx'", rb"E'\ude00'"),
        *(
            rb"E'\ud83d\u0061'",
            rb"E'\ud83d\n'",
            rb"E'\u0000'",
            rb"E'\000'",
            rb"E'\xff'",
        ),
        *(rb"E'\400'", rb"E'\U00110000'"),
        # An escape in an E string cannot lie in two parts.
        b"E'\\ud83d'\n'\\ude00'",
        *(rb"U&'\'", rb"U&'\6'", rb"U&'\+00006'", rb"U&'\D83D'", rb"U&'\DE00'"),
        *(rb"U&'\0000'", rb"U&'\+110000'", rb"U&'\D83Dx\DE00'"),
        *(b"U&'a' UESCAPE 'b'", b"U&'a' UESCAPE '+'", b"U&'a' UESCAPE ''"),
        *(b"U&'a' UESCAPE '!!'", b"U&'a' UESCAPE '\xc3\xa9'", b"U&'a' UESCAPE ' '"),
        # The file does not say what psql puts here.
        *(b":'a'", b"'a'\n:'b'", b":'a'\n'b'", b"'a':'b'", b":'a''b'"),
        *(b"U&'a' UESCAPE :'b'", b"U&'a' UESCAPE :b", b"U&'a' UESCAPE :'b'\n'c'"),
    ],
)
def test_a_string_with_an_unknown_value_has_none(literal: bytes) -> None:
    found, _ = _only_literal(b"SELECT " + literal + b" ;")
    assert (found.start, found.end) == (7, 7 + len(literal))
    assert (found.value, found.exact) == (None, False)


def test_variables_can_be_parts_of_a_continued_string() -> None:
    source = b"SELECT :'a'\n'b'\n:'c'\n'd', :e, f[1:'g'\n'h'];"
    masked = _mask(source)
    assert masked.text == b"SELECT ':a \n b \n  c \n d', _e, f[1:'g \n h'];"
    assert _skipped(source) == [
        ("variable", b":'a'"),
        ("variable", b":'c'"),
        ("variable", b":e"),
    ]
    assert [literal.value for literal in masked.literals.values()] == [None, b"gh"]
    assert not _has_error(masked.text)


@pytest.mark.parametrize(
    "gap",
    [
        *(
            b"\n\\echo it's\n",
            b" \\set a 1\n",
            b"\n\\p\n\\w f\n -- '\n",
            b"\n\\a \\t\n",
        ),
        *(b"\n\\if a\n\\endif\n", b"\n\\copy t from stdin\n'\n\\.\n"),
    ],
)
def test_a_string_goes_on_after_a_command(gap: bytes) -> None:
    source = b"DO 'a'" + gap + b"'b';"
    prepared = _mask(source)
    (literal,) = prepared.literals.values()
    assert (literal.start, literal.end) == (3, len(source) - 1)
    assert (literal.value, literal.exact) == (b"ab", False)
    assert {span.kind for span in prepared.spans} <= {"command", "copy_data"}
    assert not _has_error(prepared.text)


@pytest.mark.parametrize(
    "gap",
    [b" \\g\n", b"\n\\r\n", b" \\;\n", b"\n/* */\n", b" \n\\echo a \\\\ ", b" "],
)
def test_a_string_does_not_go_on_after_other_text(gap: bytes) -> None:
    literals = _mask(b"SELECT 1;SELECT 'a'" + gap + b"'b';").literals
    assert [literal.value for literal in literals.values()][-1] == b"b"


def test_a_string_goes_on_in_and_after_the_branch_that_is_read() -> None:
    source = b"DO 'a '\n\\if x\n'b '\n\\else\n'c '\n\\endif\n'd';"
    prepared = _mask(source)
    assert [literal.value for literal in prepared.literals.values()] == [b"a b d"]
    assert ("alternative", b"'c '") in _skipped(source)
    assert not _has_error(prepared.text)


def test_the_escape_character_can_come_after_a_command() -> None:
    source = b"SELECT U&'!0061'\n\\echo '\nUESCAPE /* ' */\n\\echo a\n'!', U&\"b\" uescape :c;"
    prepared = _mask(source)
    assert [literal.value for literal in prepared.literals.values()] == [b"a", None]
    assert ("variable", b":c") in _skipped(source)
    assert not _has_error(prepared.text)


@pytest.mark.parametrize("clause", [b"5", b"U&'!'", b"'!'\n'open"])
def test_a_clause_without_an_escape_character(clause: bytes) -> None:
    prepared = _mask(b"SELECT U&'a!0062' UESCAPE " + clause)
    assert prepared.literals[7].value is None
    assert prepared.literals[7].end == 17
    assert prepared.text.startswith(b"SELECT '  a!0062' UESCAPE")


def test_copy_data_inside_a_string_is_not_part_of_its_value() -> None:
    source = b"COPY t FROM STDIN; SELECT 'x\n1\n\\.\ny', 'z';"
    assert [literal.value for literal in _mask(source).literals.values()] == [
        None,
        b"z",
    ]


@pytest.mark.parametrize(
    ("name", "text", "value"),
    [
        (rb'U&"d\0061t"', rb'"  d\0061t"', b"dat"),
        (b'u&"d!0061""" UESCAPE \'!\'', b'"  d!0061""            "', b'da"'),
        (b'U&"a" /*"*/ UESCAPE\n\'!\'', b'"  a               \n  "', b"a"),
        (rb'U&"\6"', rb'"  \6"', None),
    ],
)
def test_unicode_names(name: bytes, text: bytes, value: bytes | None) -> None:
    prepared = _mask(b"CREATE TABLE app." + name + b" (id int);")
    assert prepared.text == b"CREATE TABLE app." + text + b" (id int);"
    (literal,) = prepared.literals.values()
    assert (literal.end, literal.value) == (17 + len(name), value)
    assert not _has_error(prepared.text)


def test_bytes_above_127_are_letters() -> None:
    source = "SELECT tα.表, 'é' FROM größe\u00a0x; -- é".encode()
    prepared = _mask(source)
    assert prepared.text == b"SELECT t__.___, '__' FROM gr____e__x;      "
    marked = _mask(b"\xef\xbb\xbfSELECT 1;")
    assert (marked.text, marked.spans) == (b"   SELECT 1;", ())


@pytest.mark.parametrize(
    "text",
    [
        *(b"'a%b'", b"E'a%b'", b'"a%b"', b"$$a%b$$", b"$x$a%b$x$", b"/*a%b*/"),
        *(b"--a%b\n", b"U&'%b'", b"'a'\n'%b'"),
    ],
)
def test_sql_after_a_nul_in_quotes_stays_hidden(text: bytes) -> None:
    source = b"SELECT 1, " + text % b"\x00; CREATE TABLE fake (); " + b";"
    source += b"\nCREATE TABLE ok ();"
    prepared = _mask(source)
    assert _tables(prepared.text) == [b"CREATE TABLE ok ()"]
    assert prepared.literals == {}
    assert _has_error(prepared.text)


@pytest.mark.parametrize(
    "text", [b"$$\x00$$", b"E'\\\x00'", b"'a'--\x00\n'b'", b"/*\x00*/"]
)
def test_a_nul_stays_an_error(text: bytes) -> None:
    prepared = _mask(b"SELECT 1 " + text + b";")
    assert prepared.text.count(b"\x00") == 1


def test_without_psql_only_sql_is_prepared() -> None:
    source = (
        b"COPY t FROM STDIN;\nSELECT :a, b[:c], \\g :'d' \\;\n"
        b"/* /* */ */ SELECT U&'e'\n'f';\n\\.\n'"
    )
    prepared = prepare_sql(source, psql=False)
    assert prepared.text == (
        b"COPY t FROM STDIN;\nSELECT :a, b[:c], \\g :'d' \\;\n"
        b"            SELECT '  e \n f';\n\\.\n "
    )
    assert [span.kind for span in prepared.spans] == ["unterminated"]
    assert [literal.value for literal in prepared.literals.values()] == [b"d", b"ef"]


def test_random_input_keeps_its_length_and_newlines() -> None:
    parts = [
        *(
            b"'",
            b'"',
            b"E'",
            b"U&'",
            b"$$",
            b"$a$",
            b"/*",
            b"*/",
            b"--",
            b"\\",
            b"\\\\",
        ),
        *(
            b"\n",
            b"\r\n",
            b" ",
            b";",
            b":",
            b":a",
            b":'a'",
            b':"a"',
            b":{?a}",
            b"\\.\n",
        ),
        *(
            b"\\g",
            b"\\if",
            b"\\else",
            b"\\endif",
            b"\\;",
            b"\\:",
            b"\\copy t from stdin",
            b"\\r",
            b"\\q",
            b"\\echo ",
            b"UESCAPE",
        ),
        *(b"COPY t FROM STDIN;", b"(", b")", b"[", b"]", b"a", b"1", b"\x00", b"\xff"),
    ]
    chosen = random.Random(1019)
    for _ in range(3000):
        source = b"".join(chosen.choices(parts, k=chosen.randint(1, 20)))
        _mask(source)
        kinds = {span.kind for span in prepare_sql(source, psql=False).spans}
        assert kinds <= {"unterminated"}
