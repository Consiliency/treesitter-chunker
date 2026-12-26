"""psql syntax is masked without moving a byte (treesitter-chunker#1019)."""

from __future__ import annotations

import random
import time

import pytest
from tree_sitter_language_pack import get_parser

from chunker._internal.postgres.psql import MaskedSource, SkippedSpan, mask_psql


def _mask(source: bytes) -> MaskedSource:
    """Mask, and check what must hold for every input."""
    masked = mask_psql(source)
    assert len(masked.text) == len(source)
    for newline in (b"\n", b"\r"):
        assert _positions(masked.text, newline) == _positions(source, newline)
    end = 0
    for span in masked.spans:
        assert end <= span.start < span.end <= len(source)
        end = span.end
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
        # psql leaves quoted text, comments and function bodies alone.
        b"""SELECT ':a \\g', ":b \\g" FROM t; -- :c \\g it's""",
        b"""SELECT E'it\\'s :a', U&'\\0041 :b', U&"\\0041 :c", B'1', X'f';""",
        b"SELECT E'a'\n  -- more\n  '\\' :a';",
        rb"SELECT 'ends in a backslash\', ':a';",
        b"SELECT 'it''s :a', \"a\"\" :b\";",
        rb"/* :a \g ' */ SELECT 1; /* **/",
        b"DO $$ BEGIN x := y[1:n]; END $$; SELECT $a$ $$ :b $b$ \\g $a$;",
        # "$" can be part of a name, and then opens no quote.
        b"SELECT a$$b, c$$ FROM t;",
        b"SELECT 1$$x;$$;",
        b"\xef\xbb\xbfSELECT 1;",
        b"SELECT '\xff\x00', \x00 \xff;",
    ],
)
def test_sql_without_psql_syntax_is_unchanged(source: bytes) -> None:
    assert _mask(source) == MaskedSource(source, ())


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
        *(rb"\gset", rb"\gset p_", rb"\gexec", rb"\gdesc", rb"\crosstabview a b"),
        *(rb"\watch 2", rb"\parse s"),
    ],
)
def test_commands_that_send_the_statement_end_it(command: bytes) -> None:
    source = b"SELECT 1 AS a " + command + b"\nSELECT 2;"
    masked = _mask(source)
    blank = b" " * (len(command) - 1)
    assert masked.text == b"SELECT 1 AS a ;" + blank + b"\nSELECT 2;"
    assert masked.spans == (SkippedSpan("command", 14, 14 + len(command)),)
    assert not _has_error(masked.text)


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
        # A statement does not start with a name.
        (b":explain SELECT 1;\n:query;", b"         SELECT 1;\n      ;"),
        # These colons cannot belong to a slice or a JSON key.
        (b"SELECT a[1:n + :m];", b"SELECT a[1:n + _m];"),
        (b"SELECT a[f(:n)];", b"SELECT a[f(_n)];"),
        (b"SELECT ARRAY[:a, :b], ARRAY[[:c]];", b"SELECT ARRAY[_a, _b], ARRAY[[_c]];"),
        (b"SELECT JSON_OBJECT(:'k':v);", b"SELECT JSON_OBJECT(':k':v);"),
        (b"SELECT JSON_OBJECT('k' VALUE :v);", b"SELECT JSON_OBJECT('k' VALUE _v);"),
    ],
)
def test_variables_become_sql_that_parses(source: bytes, text: bytes) -> None:
    assert _has_error(source)
    masked = _mask(source)
    assert masked.text == text
    assert {span.kind for span in masked.spans} == {"variable"}
    assert not _has_error(masked.text)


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


def test_nested_comments_become_one_comment() -> None:
    source = b"/* a /* b */ CREATE TABLE t (a int); /**/ */ SELECT 1;"
    assert _tables(source)
    masked = _mask(source)
    assert masked.text == b"/* a    b    CREATE TABLE t (a int);      */ SELECT 1;"
    assert masked.spans == ()
    assert _tables(masked.text) == []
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
        *(b":a ", b":'a", b"$a ", b"$a", b"([", b"''", b"E'a'\n", b"- ", b"\x00", b"a"),
        b"/* */ ",
    ],
)
def test_long_input_takes_linear_time(unit: bytes) -> None:
    # A quadratic scan of 400 KB takes minutes, so this bound has much slack.
    source = unit * (400_000 // len(unit))
    started = time.perf_counter()
    mask_psql(source)
    mask_psql(b"\\copy t" + b" " * 400_000 + source)
    assert time.perf_counter() - started < 10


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
        ),
        *(b"COPY t FROM STDIN;", b"(", b")", b"[", b"]", b"a", b"1", b"\x00", b"\xff"),
    ]
    chosen = random.Random(1019)
    for _ in range(3000):
        _mask(b"".join(chosen.choices(parts, k=chosen.randint(1, 20))))
