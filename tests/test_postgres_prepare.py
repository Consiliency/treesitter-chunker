"""SQL is prepared for the grammar without moving a byte (treesitter-chunker#1019)."""

from __future__ import annotations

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
        # psql leaves quoted text, comments and function bodies alone.
        b"""SELECT ':a \\g', ":b \\g" FROM t; -- :c \\g it's""",
        b"""SELECT E'it\\'s :a', N':b', B'1', X'f';""",
        # These strings do not continue: no newline, or something in between.
        b"SELECT 'a' 'b', 'a' /*\n*/ 'b', 'a',\n'b', 'a'\nE'b', 'a' -- '\n;",
        rb"SELECT 'ends in a backslash\', ':a';",
        b"SELECT 'it''s :a', \"a\"\" :b\";",
        rb"/* :a \g ' */ SELECT 1; /* **/",
        b"DO $$$$;",
        # "$" can be part of a name, and then opens no quote.
        b"SELECT a$$b, c$$ FROM t;",
        b"SELECT 1$$$$;",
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


@pytest.mark.parametrize("command", [b"\\r", b"\\reset"])
def test_a_reset_keeps_the_dropped_text_apart(command: bytes) -> None:
    masked = _mask(b"SELECT 1 " + command + b"\nSELECT 2;")
    blank = b" " * (len(command) - 1)
    assert masked.text == b"SELECT 1 ;" + blank + b"\nSELECT 2;"
    assert masked.spans == (SkippedSpan("command", 9, 9 + len(command)),)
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
        *(b"/* */ ", b"--''--\n", b"U&'a' ", b"U&'a' UESCAPE ", b"$a$ $a$ ", b"$a$"),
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
        (rb"E'a\'b\\'", rb"E'a\'b\\'", b"a'b\\"),
        (rb"E'\x41\101\u0041\U00000041'", None, b"AAAA"),
        (rb"E'\b\f\n\r\t\v\q\''", None, b"\b\f\n\r\t\vq'"),
        (rb"E'\xc3\251\ud83d\ude00'", None, "é😀".encode()),
        (b"e'a\\''\n'\\'b'", b"e'a\\' \n \\'b'", b"a''b"),
        # The grammar does not allow a backslash at the end of a line.
        (b"E'a\\\nb\\\\\nc'", b"E'a \nb\\\\\nc'", b"a\nb\\\nc"),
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
        (b"U&'ab'", b"ab", False),
        (b"U&'ab' UESCAPE '!'", b"ab", False),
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
        *(b":'a'", b"'a'\n:'b'", b":'a'\n'b'"),
    ],
)
def test_a_string_with_an_unknown_value_has_none(literal: bytes) -> None:
    found, _ = _only_literal(b"SELECT " + literal + b" ;")
    assert (found.start, found.end) == (7, 7 + len(literal))
    assert (found.value, found.exact) == (None, False)


def test_variables_can_be_parts_of_a_continued_string() -> None:
    source = b"SELECT :'a'\n'b'\n:'c'\n'd', :e, f[1:'g'\n'h'];"
    masked = _mask(source)
    assert masked.text == b"SELECT ':a \n b \n :c \n d', _e, f[1:'g \n h'];"
    assert _skipped(source) == [
        ("variable", b":'a'"),
        ("variable", b":'c'"),
        ("variable", b":e"),
    ]
    assert [literal.value for literal in masked.literals.values()] == [None, b"gh"]
    assert not _has_error(masked.text)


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
    assert prepared.text == b"SELECT t__.___, '__' FROM gr____e__x; -- __"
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


def test_without_psql_only_sql_is_prepared() -> None:
    source = (
        b"COPY t FROM STDIN;\nSELECT :a, b[:c], \\g :'d' \\;\n"
        b"/* /* */ */ SELECT U&'e'\n'f';\n\\.\n'"
    )
    prepared = prepare_sql(source, psql=False)
    assert prepared.text == (
        b"COPY t FROM STDIN;\nSELECT :a, b[:c], \\g :'d' \\;\n"
        b"/*       */ SELECT '  e \n f';\n\\.\n "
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
        ),
        *(b"COPY t FROM STDIN;", b"(", b")", b"[", b"]", b"a", b"1", b"\x00", b"\xff"),
    ]
    chosen = random.Random(1019)
    for _ in range(3000):
        source = b"".join(chosen.choices(parts, k=chosen.randint(1, 20)))
        _mask(source)
        kinds = {span.kind for span in prepare_sql(source, psql=False).spans}
        assert kinds <= {"unterminated"}
