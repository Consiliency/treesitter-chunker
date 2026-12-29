"""Reading objects and routine bodies out of PostgreSQL files."""

from __future__ import annotations

import pytest

from chunker._internal.postgres import structure as reader
from chunker._internal.postgres.prepare import prepare_sql
from chunker._internal.postgres.structure import PgSpan, PgStructure


def read_structure(source: bytes) -> PgStructure:
    return reader.read_structure(prepare_sql(source))


def _read(sql: str) -> PgStructure:
    """Read SQL that the grammar accepts in full."""
    structure = read_structure(sql.encode())
    assert structure.errors == ()
    return structure


def _cut(sql: str, span: PgSpan | None) -> str:
    assert span is not None
    return sql.encode()[span.start : span.end].decode()


@pytest.mark.parametrize(
    ("sql", "kind", "schema", "name"),
    [
        ("CREATE TABLE app.t (id int)", "table", "app", "t"),
        ("CREATE TABLE IF NOT EXISTS t (id int)", "table", None, "t"),
        ("CREATE TABLE db.app.t (id int)", "table", "db.app", "t"),
        ("CREATE TEMP TABLE t (id int)", "table", None, "t"),
        ("CREATE TABLE t PARTITION OF app.p DEFAULT", "table", None, "t"),
        ("CREATE TABLE t OF app.row_type", "table", None, "t"),
        ("CREATE TABLE app.t AS SELECT 1", "table", "app", "t"),
        ("CREATE TABLE IF NOT EXISTS t AS SELECT 1", "table", None, "t"),
        ("CREATE TABLE t AS EXECUTE q(1)", "table", None, "t"),
        ("CREATE FOREIGN TABLE app.t (id int) SERVER s", "table", "app", "t"),
        ("CREATE OR REPLACE VIEW app.v AS SELECT 1", "view", "app", "v"),
        ("CREATE RECURSIVE VIEW v (a) AS SELECT 1", "view", None, "v"),
        (
            "CREATE MATERIALIZED VIEW IF NOT EXISTS app.m AS SELECT 1",
            "materialized_view",
            "app",
            "m",
        ),
        ("CREATE TYPE app.mood AS ENUM ('ok')", "type", "app", "mood"),
        ("CREATE TYPE pair AS (a int, b int)", "type", None, "pair"),
        ("CREATE TYPE r AS RANGE (subtype = int)", "type", None, "r"),
        ("CREATE TYPE b (input = b_in, output = b_out)", "type", None, "b"),
        ("CREATE DOMAIN app.d AS int CHECK (value > 0)", "domain", "app", "d"),
        ("CREATE INDEX i ON t (a)", "index", None, "i"),
        ("CREATE UNIQUE INDEX CONCURRENTLY i ON t (a)", "index", None, "i"),
        ("CREATE INDEX IF NOT EXISTS i ON t (a)", "index", None, "i"),
        ('CREATE TABLE "My App"."a.b" (id int)', "table", '"My App"', '"a.b"'),
        ("CREATE TABLE app . /* why */ t (id int)", "table", "app", "t"),
        ("CREATE TABLE größe.maß (id int)", "table", "größe", "maß"),
        # Letters that the grammar does not know.
        ("CREATE TABLE tα.таблица (id int)", "table", "tα", "таблица"),
        ("CREATE TABLE 表 (id int)", "table", None, "表"),
        # Keywords that are allowed as names.
        ("CREATE VIEW if AS SELECT 1", "view", None, "if"),
    ],
)
def test_names_and_spans(sql, kind, schema, name):
    # The leading text moves every offset and holds multi-byte characters.
    source = f"-- ünïcode\nSELECT 1; {sql}; SELECT 2;"
    (symbol,) = _read(source).symbols
    assert (symbol.kind, symbol.schema, symbol.name) == (kind, schema, name)
    assert _cut(source, symbol.span) == sql
    assert _cut(source, symbol.name_span) == name


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1 INTO t",
        "EXECUTE q(1)",
        "CREATE AGGREGATE a (int) (sfunc = f, stype = int)",
        "CREATE SEQUENCE s",
        "CREATE EVENT TRIGGER e ON ddl_command_end EXECUTE FUNCTION f()",
        # Creates nothing when the file runs.
        "EXPLAIN CREATE TABLE t AS SELECT 1",
        "SELECT 'CREATE TABLE t (id int)'",
        "/* CREATE TABLE t (id int); */",
    ],
)
def test_other_statements_are_not_symbols(sql):
    assert _read(sql + ";").symbols == ()


def test_arguments_that_tell_overloads_apart():
    sql = """
    CREATE FUNCTION f(a int, IN b numeric(3, 2)[] DEFAULT 1, INOUT c "Odd"."T",
        IN OUT d text, e IN bool, OUT f date, VARIADIC g text[])
        RETURNS SETOF app.row LANGUAGE sql AS 'SELECT 1';
    CREATE FUNCTION f(double precision, app.t.id%TYPE) RETURNS TABLE (a int, b text)
        LANGUAGE sql AS 'SELECT 1';
    CREATE PROCEDURE p() LANGUAGE sql AS 'SELECT 1';
    """
    first, second, procedure = _read(sql).symbols
    assert first.argument_types == (
        "int",
        "numeric(3, 2)[]",
        '"Odd"."T"',
        "text",
        "bool",
        "text[]",
    )
    assert first.return_type == "SETOF app.row"
    assert second.argument_types == ("double precision", "app.t.id%TYPE")
    assert second.return_type == "TABLE (a int, b text)"
    assert (procedure.kind, procedure.argument_types) == ("procedure", ())
    assert procedure.return_type is None


def test_triggers_policies_and_indexes_record_their_table():
    trigger, policy, only, unnamed = _read(
        "CREATE OR REPLACE TRIGGER tr AFTER INSERT ON app.t FOR EACH ROW"
        " EXECUTE FUNCTION app.log('x');"
        'CREATE POLICY "my policy" ON "T" USING (true);'
        "CREATE INDEX i ON ONLY app.t USING gin (a);"
        "CREATE INDEX ON t (a);"
    ).symbols
    assert (trigger.name, trigger.table, trigger.function) == ("tr", "app.t", "app.log")
    assert (policy.name, policy.table) == ('"my policy"', '"T"')
    assert (only.name, only.table) == ("i", "app.t")
    assert (unnamed.kind, unnamed.name, unnamed.name_span) == ("index", None, None)
    assert unnamed.table == "t"


def test_objects_inside_create_schema():
    symbols = _read(
        "CREATE SCHEMA app CREATE TABLE t (id int) CREATE VIEW v AS SELECT 1;"
    ).symbols
    assert [(s.kind, s.schema, s.name) for s in symbols] == [
        ("table", None, "t"),
        ("view", None, "v"),
    ]


@pytest.mark.parametrize(
    ("clauses", "language", "body", "delimiter", "exact"),
    [
        ("LANGUAGE plpgsql AS $$ é $$", "plpgsql", " é ", "dollar", True),
        ("AS $x$ $$ '' $$ $x$ LANGUAGE sql", "sql", " $$ '' $$ ", "dollar", True),
        # PostgreSQL looks up a quoted name in its own case.
        ("STABLE LANGUAGE 'PLpgSQL' AS $é$b$é$", "PLpgSQL", "b", "dollar", True),
        ('LANGUAGE "A""b" AS $$b$$', 'A"b', "b", "dollar", True),
        ("LANGUAGE PLpgSQL AS $$b$$", "plpgsql", "b", "dollar", True),
        ('LANGUAGE "plv8" AS $$$$', "plv8", "", "dollar", True),
        ("LANGUAGE E'sql' AS $α$ $β$ $β$ $α$", "sql", " $β$ $β$ ", "dollar", True),
        ("LANGUAGE $$sql$$ AS $$b$$", "sql", "b", "dollar", True),
        ("LANGUAGE sql AS 'SELECT 1'", "sql", "SELECT 1", "quoted", True),
        ("LANGUAGE sql AS ''", "sql", "", "quoted", True),
        ("LANGUAGE sql AS 'a''b'", "sql", "a''b", "quoted", False),
        # A backslash is an escape only after E.
        (r"LANGUAGE sql AS 'a\b'", "sql", r"a\b", "quoted", True),
        (r"LANGUAGE sql AS E'a\nb'", "sql", r"a\nb", "quoted", False),
        # The grammar has no U& strings.
        (r"LANGUAGE sql AS U&'\0061'", "sql", r"\0061", "quoted", False),
        ("AS u&'!0061' UESCAPE '!' LANGUAGE sql", "sql", "!0061", "quoted", False),
        ("LANGUAGE sql AS e'ab'", "sql", "ab", "quoted", True),
        ("LANGUAGE c AS 'lib', 'symbol'", "c", "lib", "quoted", True),
        ("AS 'SELECT 1'", None, "SELECT 1", "quoted", True),
        (
            "LANGUAGE sql BEGIN ATOMIC SELECT 1; SELECT 2; END",
            "sql",
            " SELECT 1; SELECT 2; ",
            "atomic",
            True,
        ),
        ("BEGIN ATOMIC END", "sql", " ", "atomic", True),
        ("RETURN a + 1", "sql", "a + 1", "atomic", True),
    ],
)
def test_routine_bodies(clauses, language, body, delimiter, exact):
    sql = f"SELECT 'é'; CREATE FUNCTION f(a int) RETURNS int {clauses}; SELECT 1;"
    structure = _read(sql)
    (symbol,), (found,) = structure.symbols, structure.bodies
    assert found.symbol is symbol
    assert found.language == language
    assert _cut(sql, found.span) == body
    assert (found.delimiter, found.exact) == (delimiter, exact)
    declared = language if "LANGUAGE" in clauses else None
    assert symbol.language == declared


def test_do_blocks_have_no_symbol_and_default_to_plpgsql():
    sql = "DO $$ a $$; DO LANGUAGE 'plv8' $b$b$b$; DO 'c' LANGUAGE PLPERL;"
    structure = _read(sql)
    assert structure.symbols == ()
    assert [(b.symbol, b.language, _cut(sql, b.span)) for b in structure.bodies] == [
        (None, "plpgsql", " a "),
        (None, "plv8", "b"),
        (None, "plperl", "c"),
    ]


@pytest.mark.parametrize(
    ("clauses", "body"),
    [
        ("LANGUAGE sql AS 'a'\n'b'", "a'\n'b"),
        ("LANGUAGE sql AS 'a' -- it's\n -- more\n'b'\n'c'", None),
        ("AS E'a'\n'\\b' LANGUAGE sql", "a'\n'\\b"),
    ],
)
@pytest.mark.parametrize("start", ["CREATE FUNCTION f() RETURNS int", "DO"])
def test_a_body_in_several_strings_is_whole_but_not_exact(start, clauses, body):
    if start == "DO":
        clauses = clauses.replace("AS ", "")
    sql = f"{start} {clauses}; SELECT 1;"
    (found,) = _read(sql).bodies
    assert (found.language, found.exact) == ("sql", False)
    assert _cut(sql, found.span) == (body or "a' -- it's\n -- more\n'b'\n'c")


def test_a_language_in_several_strings_is_not_the_body():
    sql = "DO LANGUAGE 'plpg'\n'sql' $$ a $$; DO LANGUAGE 'plv8' 'b';"
    assert [(b.language, _cut(sql, b.span), b.exact) for b in _read(sql).bodies] == [
        ("plpgsql", " a ", True),
        # Without a newline between them, these are two strings.
        ("plv8", "b", True),
    ]


def test_objects_in_a_body_with_a_non_ascii_tag_belong_to_the_body():
    sql = "DO $α$ BEGIN CREATE TABLE inner_t (id int); END; $α$; CREATE TABLE t ();"
    structure = _read(sql)
    assert [symbol.name for symbol in structure.symbols] == ["t"]
    assert len(structure.bodies) == 1


def test_objects_created_inside_a_body_belong_to_the_body():
    structure = _read(
        "CREATE FUNCTION f() RETURNS void LANGUAGE sql"
        " BEGIN ATOMIC CREATE TABLE inner_t (id int); END;"
        " DO $$ BEGIN CREATE TABLE inner_t (id int); END $$;"
    )
    assert [symbol.name for symbol in structure.symbols] == ["f"]


def test_statements_around_an_error_are_kept():
    sql = (
        "CREATE TABLE a (id int); SELEC 1; CREATE TABLE b (id int);\n"
        "\\gexec\n"
        "CREATE VIEW c AS SELECT 1;"
    )
    structure = read_structure(sql.encode())
    assert [symbol.name for symbol in structure.symbols] == ["a", "b", "c"]
    assert any(_cut(sql, error).startswith("SELEC 1") for error in structure.errors)


def test_missing_tokens_are_reported_as_empty_spans():
    structure = read_structure(b"CREATE TABLE a (id int CREATE TABLE b (id int);")
    assert structure.errors
    unclosed = read_structure(b"CREATE TABLE a (id int")
    assert [symbol.name for symbol in unclosed.symbols] == ["a"]
    assert unclosed.errors == (PgSpan(22, 22),)


@pytest.mark.parametrize(
    "sql",
    [
        "CREATE TABLE (id int);",
        "CREATE FUNCTION () RETURNS int LANGUAGE sql AS $$SELECT 1$$;",
    ],
)
def test_a_missing_name_gives_no_symbol(sql):
    structure = read_structure(sql.encode())
    assert (structure.symbols, structure.bodies) == ((), ())
    assert structure.errors


@pytest.mark.parametrize("quote", ["$$", "$tag$", "'", "E'"])
def test_an_unterminated_body_is_an_error_not_a_body(quote):
    sql = f"CREATE FUNCTION f() RETURNS int LANGUAGE sql AS {quote} SELECT 1"
    structure = read_structure(sql.encode())
    assert structure.bodies == ()
    assert structure.errors


@pytest.mark.parametrize(
    "sql",
    [
        "DO;",
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS;",
        # At the end of the file the grammar invents an empty string here.
        "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS",
    ],
)
def test_a_missing_body_is_not_a_body(sql):
    structure = read_structure(sql.encode())
    assert structure.bodies == ()
    assert structure.errors


def test_a_statement_inside_an_error_is_kept():
    # Here the grammar puts the whole file, view included, in one ERROR node.
    sql = "'x' ) CREATE VIEW v AS SELECT 1; procedure p() 'y' table t as"
    structure = read_structure(sql.encode())
    assert structure.errors[0] == PgSpan(0, len(sql))
    assert [symbol.name for symbol in structure.symbols] == ["v"]


@pytest.mark.parametrize("source", [b"", b" \r\n\t", b"-- only a comment", b";;"])
def test_files_without_statements(source):
    assert read_structure(source) == PgStructure((), (), (), ())


def test_bytes_that_are_not_text():
    # A byte order mark still counts towards offsets.
    marked = read_structure(b"\xef\xbb\xbfCREATE TABLE t (id int);")
    assert marked.symbols[0].span == PgSpan(3, 26)

    nul = read_structure(b"CREATE TABLE a (id int);\0CREATE TABLE b (id int);")
    assert [symbol.name for symbol in nul.symbols] == ["a", "b"]
    assert nul.errors

    source = b'DO $$ \xff $$; CREATE TABLE "b\xff" (id int);'
    invalid = read_structure(source)
    assert invalid.bodies[0].span == PgSpan(5, 8)
    (symbol,) = invalid.symbols
    assert symbol.name == '"b\N{REPLACEMENT CHARACTER}"'
    assert symbol.name_span == PgSpan(25, 29)
    assert source[25:29] == b'"b\xff"'

    # PostgreSQL refuses NUL, so a body holding one is an error here too.
    nul_body = read_structure(b"DO $$ \0 $$; CREATE TABLE t (id int);")
    assert nul_body.bodies == ()
    assert nul_body.errors
    assert [symbol.name for symbol in nul_body.symbols] == ["t"]


@pytest.mark.parametrize(
    "source",
    [
        b"\xff\xfe\0\x01" * 50,
        b"'",
        b'"',
        b"$$",
        b"$a$ $b$",
        b"/* open",
        b"CREATE",
        b"(",
    ],
)
def test_broken_input_reports_errors_without_raising(source):
    structure = read_structure(source)
    assert (structure.symbols, structure.bodies) == ((), ())
    assert structure.errors


@pytest.mark.parametrize("tag", ["é", "α", "ϱ", "", "_P", "t" * 70])
def test_text_in_a_body_does_not_end_it(tag):
    # In ASCII, "$_P$" and "$é$" can look the same.
    sql = (
        f"DO ${tag}$BEGIN PERFORM '$_Q$; CREATE TABLE fake ();'; END${tag}$;"
        " CREATE TABLE ok ();"
    )
    if tag in ("é", "α", "ϱ"):
        sql = sql.replace("_Q", "_P")
    structure = _read(sql)
    assert [symbol.name for symbol in structure.symbols] == ["ok"]
    (body,) = structure.bodies
    text = _cut(sql, body.span)
    assert text.startswith("BEGIN PERFORM")
    assert text.endswith("; END")
    assert (body.language, body.exact) == ("plpgsql", True)


@pytest.mark.parametrize("prefix", ["", "E", "U&"])
@pytest.mark.parametrize("parts", [2, 3])
def test_every_part_of_a_body_belongs_to_its_statement(prefix, parts):
    text = ["'SELECT 1'", "'; CREATE TABLE fake ();'", "'+3'"]
    body = "\n".join(text[:parts])
    sql = f"CREATE FUNCTION f() RETURNS int LANGUAGE sql AS {prefix}{body}"
    structure = _read(f"{sql}; CREATE TABLE ok ();")
    function, table = structure.symbols
    assert (function.name, table.name) == ("f", "ok")
    assert _cut(sql, function.span) == sql
    (found,) = structure.bodies
    assert _cut(sql, found.span) == body[1:-1]
    assert found.exact is False


def test_text_in_a_comment_or_string_is_not_a_prefix():
    sql = (
        "-- U&'\nCREATE FUNCTION f() RETURNS int LANGUAGE C AS 'UESCAPE','f';"
        "SELECT 'U&'' UESCAPE ', $$ U&' $$;"
    )
    structure = _read(sql)
    assert [symbol.name for symbol in structure.symbols] == ["f"]
    (body,) = structure.bodies
    assert (_cut(sql, body.span), body.language, body.exact) == ("UESCAPE", "c", True)


@pytest.mark.parametrize(
    "language",
    [
        "U&'plpgsql' /*c*/ UESCAPE '!'",
        "U&'plpgsql' -- it's\n UESCAPE '!'",
        "U&'plpg!0073ql' UESCAPE '!'",
        r"U&'plpg\0073ql'",
        r"E'plpg\x73ql'",
        "'plpg'\n'sql'",
        "$l$plpgsql$l$",
        r'U&"plpg\0073ql"',
    ],
)
def test_the_language_is_the_value_of_its_string(language):
    sql = f"DO LANGUAGE {language} $$BEGIN END$$;"
    (body,) = _read(sql).bodies
    assert (body.language, _cut(sql, body.span)) == ("plpgsql", "BEGIN END")


@pytest.mark.parametrize(
    "language",
    [
        *(r"E'\u12'", ":'lang'", ':"lang"', ":lang", "pl:lang", ":lang/**/"),
        *("U&'plpg!0073ql' UESCAPE :'esc'", "U&'plpgsql' UESCAPE :esc"),
    ],
)
def test_a_language_without_a_value_is_unknown(language):
    # It must not become the default of a DO block.
    (body,) = _read(f"DO LANGUAGE {language} $$BEGIN END$$;").bodies
    assert body.language is None


@pytest.mark.parametrize("clause", ["RETURN 1", "BEGIN ATOMIC SELECT 1; END"])
def test_an_unknown_language_does_not_become_sql(clause):
    sql = f'CREATE FUNCTION f() RETURNS int LANGUAGE :"lang" {clause};'
    (body,) = _read(sql).bodies
    assert (body.symbol.language, body.language) == (None, None)


@pytest.mark.parametrize(
    ("schema", "name"),
    [
        ("app", r'U&"d\0061t"'),
        (r'u&"\0061pp"', '"T"'),
        ("app", 'U&"d!0061t" /*"*/ UESCAPE \'!\''),
        (":schema", ':"name"'),
    ],
)
def test_names_stay_as_written(schema, name):
    sql = f"CREATE TABLE {schema}.{name} (id int);"
    (symbol,) = _read(sql).symbols
    assert (symbol.schema, symbol.name) == (schema, name)
    assert _cut(sql, symbol.name_span) == name


def test_psql_syntax_is_not_an_error():
    sql = (
        "\\set lang plpgsql\n:x CREATE TABLE a (id int) \\g\n"
        "COPY a FROM STDIN;\n1'\n\\.\nDO :'body';\nCREATE TABLE b (id int);"
    )
    structure = _read(sql)
    assert [symbol.name for symbol in structure.symbols] == ["a", "b"]
    (body,) = structure.bodies
    assert (_cut(sql, body.span), body.exact) == ("body", False)


@pytest.mark.parametrize(
    ("sql", "names"),
    [
        ("SELECT 1+/*; CREATE TABLE fake ();*/2; CREATE TABLE ok ();", ["ok"]),
        ("SELECT 'a'||--'\n'b'; CREATE TABLE ok ();", ["ok"]),
        ("COPY t FROM STDIN;\n\\.\n\\g\nCREATE TABLE fake ();\n\\.", []),
        ("COPY public.from FROM STDIN;\nCREATE TABLE fake ();\n\\.", []),
        ("SELECT JSON_OBJECT(t.value:'a') FROM t; CREATE TABLE ok ();", ["ok"]),
        ("CREATE TABLE fake () \\r\nCREATE TABLE ok ();", ["ok"]),
    ],
)
def test_only_what_the_server_gets_is_read(sql, names):
    assert [symbol.name for symbol in _read(sql).symbols] == names


def test_a_body_goes_on_after_a_command():
    sql = "DO 'BEGIN '\n\\echo progress\n'NULL; END';"
    (body,) = _read(sql).bodies
    assert (_cut(sql, body.span), body.exact) == (sql[4:-2], False)


def test_a_body_that_was_not_read_is_an_error():
    sql = "DO\n\\if false\n'a'\n\\else\n'b'\n\\endif\n;"
    structure = read_structure(sql.encode())
    assert [_cut(sql, body.span) for body in structure.bodies] == ["a"]
    assert [_cut(sql, error) for error in structure.errors] == ["'b'"]

    # The grammar takes these, but only one string can be the body.
    for sql in ("DO 'a' 'b';", "DO 'a' /*\n*/ 'b';", "DO 'a' LANGUAGE sql $$b$$;"):
        structure = read_structure(sql.encode())
        assert [_cut(sql, body.span) for body in structure.bodies] == ["a"]
        assert [_cut(sql, error)[1:-1].strip("$") for error in structure.errors] == [
            "b"
        ]

    # Together with the variable, E starts a string that the scan did not see.
    structure = read_structure(b"DO E:'body';")
    assert (structure.bodies, structure.errors) == ((), (PgSpan(3, 11),))


@pytest.mark.parametrize(
    ("clauses", "body", "errors"),
    [
        ("LANGUAGE sql AS 'a', 'b'", "a", ["'b'"]),
        ("AS 'a', $$b$$ LANGUAGE sql", "a", ["$$b$$"]),
        ("LANGUAGE sql AS 'a' RETURN g()", "a", ["g()"]),
        ("LANGUAGE sql AS 'a', 'b' RETURN 1", "a", ["'b'", "1"]),
        ("LANGUAGE sql AS 'a' BEGIN ATOMIC SELECT 1; END", "a", [" SELECT 1; "]),
        ("LANGUAGE c AS 'a', 'b'", "a", []),
        ("LANGUAGE c AS 'a', 'b' RETURN 1", "a", ["1"]),
        ("LANGUAGE internal AS 'a', 'b'", "a", ["'b'"]),
        ("LANGUAGE sql AS 'a'", "a", []),
        ("LANGUAGE sql RETURN g()", "g()", []),
    ],
)
def test_a_routine_has_one_body(clauses, body, errors):
    # The grammar takes all of these, but PostgreSQL only those without an error here.
    sql = f"CREATE FUNCTION f() RETURNS int {clauses};"
    structure = read_structure(sql.encode())
    assert [_cut(sql, found.span) for found in structure.bodies] == [body]
    assert [_cut(sql, error) for error in structure.errors] == errors


def test_two_languages_are_as_good_as_none():
    for clauses in ("sql LANGUAGE plpgsql", "sql LANGUAGE sql"):
        (body,) = _read(f"DO LANGUAGE {clauses} 'a';").bodies
        assert body.language is None


def test_a_variable_does_not_run_into_a_body():
    (body,) = _read("DO LANGUAGE :lang$$BEGIN END$$;").bodies
    assert (body.language, body.exact) == (None, True)


def test_long_input():
    # The grammar nests a list one level deeper for each item, so recursion
    # would fail here, and repeated scans would take minutes.
    count = 20_000
    arguments = ", ".join(["a int"] * count)
    (symbol,) = _read(
        f"CREATE FUNCTION f({arguments}) RETURNS int {'STABLE ' * count}"
        f"LANGUAGE sql AS '{'x' * 1_000_000}' {'-- ' * count}"
    ).symbols
    assert len(symbol.argument_types) == count
    assert symbol.language == "sql"

    many = _read("CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'x'; " * count)
    assert (len(many.symbols), len(many.bodies)) == (count, count)

    parts = "a." * count
    (dotted,) = _read(f"CREATE TABLE {parts}t (id int)").symbols
    assert (dotted.name, dotted.schema) == ("t", parts[:-1])

    # Continuing a string must not go over the text after it again and again.
    gaps = b"x" + b"--''--\n" * count + b"x"
    for source in (gaps, b"SELECT 'a'\n" + gaps, b"SELECT '" + gaps, b"'a'\n" * count):
        read_structure(source)


def test_other_statements_are_listed_once():
    sql = (
        "CREATE TABLE a (); GRANT x TO y; DO $$ x $$; CREATE EXTENSION e;"
        " CREATE SCHEMA s CREATE TABLE b (); CREATE SCHEMA empty; COMMIT"
    )
    structure = _read(sql)
    assert [symbol.name for symbol in structure.symbols] == ["a", "b"]
    assert [(_cut(sql, s.span), s.is_do_block) for s in structure.statements] == [
        ("GRANT x TO y", False),
        ("DO $$ x $$", True),
        ("CREATE EXTENSION e", False),
        ("CREATE SCHEMA empty", False),
        ("COMMIT", False),
    ]


@pytest.mark.parametrize("statement", ["EXPLAIN UPDATE x SET y=1", "UPDATE x SET y=1"])
def test_other_statements_inside_an_error_are_listed(statement):
    sql = f"bad\n{statement}\nGRANT T 1;"
    structure = read_structure(sql.encode())
    assert structure.errors
    assert [_cut(sql, s.span) for s in structure.statements] == [statement]
