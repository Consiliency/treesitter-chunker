"""Reading which tables and functions PostgreSQL routine bodies use."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import random
import sys
import time
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from chunker._internal.postgres import bodies
from chunker._internal.postgres.bodies import PgReferences, read_references
from chunker._internal.postgres.prepare import prepare_sql
from chunker._internal.postgres.structure import PgSpan, read_structure

needs_plpgsql = pytest.mark.skipif(
    importlib.util.find_spec("treesitter_chunker_plpgsql_grammar") is None,
    reason="the PL/pgSQL grammar package is not installed",
)


@pytest.mark.skipif(not os.environ.get("CI"), reason="only CI must have the package")
def test_ci_has_the_package_of_the_extra() -> None:
    """Without it, CI would skip the tests of PL/pgSQL bodies and stay green."""
    project = Path(__file__).parents[1] / "pyproject.toml"
    extras = tomllib.loads(project.read_text("utf-8"))["project"][
        "optional-dependencies"
    ]
    (requirement,) = extras["postgres"]
    name, _, version = requirement.partition("==")
    try:
        installed = importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        installed = "nothing"
    assert installed == version, f"CI must install {requirement}, as --all-extras does"
    assert bodies.plpgsql_language() is not None


def _read(source: str | bytes) -> PgReferences:
    source = source.encode() if isinstance(source, str) else source
    prepared = prepare_sql(source)
    return read_references(prepared, read_structure(prepared))


def _cut(source: str, span: PgSpan) -> str:
    return source.encode()[span.start : span.end].decode()


def _uses(source: str) -> list[str]:
    """Return "kind name" for each reference in a file that is read in full.

    A "~" before it means that the statement does no more than name it.
    """
    found = _read(source)
    assert found.unread == ()
    return _listed(source, found)


def _listed(source: str, found: PgReferences) -> list[str]:
    for reference in found.references:
        name = _cut(source, reference.span).replace("''", "'")
        assert name.endswith(reference.name)
        assert name.startswith(reference.schema or reference.name)
    return [
        f"{'~' if item.named_only else ''}{item.kind} {_cut(source, item.span)}"
        for item in found.references
    ]


def _unread(source: str) -> list[tuple[str, str]]:
    return [(item.reason, _cut(source, item.span)) for item in _read(source).unread]


def _sql(body: str) -> str:
    return f"CREATE FUNCTION x() RETURNS int LANGUAGE sql AS $body${body}$body$;"


def _plpgsql(body: str) -> str:
    return f"SELECT 'é';\nDO $body${body}$body$;"


@pytest.mark.parametrize("execute", [False, pytest.param(True, marks=needs_plpgsql)])
@pytest.mark.parametrize(
    ("statement", "references"),
    [
        ("SELECT x=ANY(SELECT f() FROM t)", ["call f", "read t"]),
        (
            "SELECT x != ANY ((SELECT array_agg(y) FROM t)::int[])::int",
            ["call array_agg", "read t"],
        ),
        (
            "SELECT x=ANY(SELECT f() FROM t)->'flag', y=ANY(ARRAY(SELECT g() FROM u))",
            ["call f", "read t", "call g", "read u"],
        ),
        (
            "SELECT x/**/=/**/ALL/**/(SELECT f() FROM t), "
            "y!=SOME((SELECT array_agg(z) FROM u)||ARRAY[1])::int, "
            "z=ANY(coalesce((SELECT h() FROM v), ARRAY[2]))",
            ["call f", "read t", "call array_agg", "read u", "call h", "read v"],
        ),
        (
            "MERGE INTO t USING u ON CASE WHEN matched THEN ready ELSE false END "
            "WHEN MATCHED/**/THEN UPDATE SET flag = "
            "u.flag=NOT t.flag AND t.key=ANY(SELECT key_for() FROM keys)",
            ["write t", "read u", "call key_for", "read keys"],
        ),
    ],
    ids=["compact", "array-cast", "array-fallback", "mixed", "merge-and-not"],
)
def test_quantified_queries_keep_their_body_references(
    execute: bool, statement: str, references: list[str]
) -> None:
    source = (
        _plpgsql(f"BEGIN EXECUTE $query${statement}$query$; END")
        if execute
        else _sql(statement)
    )
    assert _uses(source) == references


@pytest.mark.parametrize(
    "predicate",
    [
        "id=ANY(SELECT x FROM u)",
        "id=ANY (SELECT x FROM u)",
        "id= ANY (SELECT x FROM u)",
        "t.id=ANY (SELECT x FROM u)",
        "id>=ANY(SELECT x FROM u)",
    ],
)
@pytest.mark.parametrize("plpgsql", [False, pytest.param(True, marks=needs_plpgsql)])
def test_compact_quantified_predicates_in_functions(
    predicate: str, plpgsql: bool
) -> None:
    if plpgsql:
        source = (
            "CREATE FUNCTION reader() RETURNS void LANGUAGE plpgsql AS "
            f"$$ BEGIN PERFORM 1 FROM t WHERE {predicate}; END $$;"
        )
    else:
        source = _sql(f"SELECT 1 FROM t WHERE {predicate}")
    assert _uses(source) == ["read t", "read u"]


@needs_plpgsql
def test_compact_quantified_predicate_in_execute() -> None:
    command = "SELECT f(x) FROM t WHERE id=ANY(SELECT y FROM u)"
    assert _uses(_plpgsql(f"BEGIN EXECUTE '{command}'; END")) == [
        "call f",
        "read t",
        "read u",
    ]


def test_compact_quantified_predicate_in_sql_return() -> None:
    source = (
        "CREATE FUNCTION f() RETURNS bool LANGUAGE sql RETURN id=ANY (SELECT x FROM u);"
    )
    assert _uses(source) == ["read u"]


@pytest.mark.parametrize(
    "predicate",
    [
        "x -> ANY(SELECT f(x) FROM t)",
        "x | ANY(SELECT f(x) FROM t)",
        "x = ANY(SELECT f(x) FROM t) -> 'k'",
        "x = ANY(SELECT f(x) FROM t) | 1",
        "x %+ ANY(SELECT f(x) FROM t)",
        "x %- ANY(SELECT f(x) FROM t)",
        "x ~ ANY(SELECT f(x) FROM t)",
        "x OPERATOR(=) ANY(SELECT f(x) FROM t) -> 'k'",
    ],
)
def test_legacy_quantifier_spelling_keeps_custom_operator_references(
    predicate: str,
) -> None:
    assert _uses(_sql(f"SELECT {predicate}")) == ["call f", "read t"]


@pytest.mark.parametrize("operator", ["LIKE", "~", "OPERATOR(=)"])
def test_legacy_quantifier_spelling_keeps_array_expression_references(
    operator: str,
) -> None:
    assert _uses(
        _sql(f"SELECT x {operator} ANY ((SELECT array_agg(y) FROM t)::text[])::bool")
    ) == ["call array_agg", "read t"]


# SQL

CALLS_BY_NAME = "call SUBSTRING, call overlay, call f"
SQL = [
    # Tables that are read
    ("SELECT * FROM s.t AS x, ONLY u", "read s.t, read u"),
    ("SELECT * FROM t JOIN (u CROSS JOIN v) ON true", "read t, read u, read v"),
    ("SELECT (SELECT 1 FROM t), ARRAY(SELECT 1 FROM u)", "read t, read u"),
    ("SELECT 1 WHERE EXISTS (TABLE t)", "read t"),
    ("SELECT 1 FROM t LIMIT (SELECT 1 FROM u)", "read t, read u"),
    ("SELECT 1 FROM a UNION (SELECT 1 FROM b)", "read a, read b"),
    ("TABLE s.t", "read s.t"),
    ("COPY s.t (a) TO STDOUT", "read s.t"),
    ("COPY (SELECT 1 FROM t) TO STDOUT", "read t"),
    ('SELECT 1 FROM "My s" . "a.""b"', 'read "My s" . "a.""b"'),
    ("SELECT 1 FROM größe, db.s.t", "read größe, read db.s.t"),
    # Tables that are written
    ("INSERT INTO s.t AS x SELECT * FROM u", "write s.t, read u"),
    ("UPDATE ONLY t x SET a = 1 FROM u WHERE x.a = u.a", "write t, read u"),
    ("DELETE FROM t USING u", "write t, read u"),
    ("DELETE FROM t WHERE CURRENT OF c", "write t"),
    (
        "MERGE INTO t USING u ON true WHEN MATCHED AND true THEN DELETE",
        "write t, read u",
    ),
    ("TRUNCATE a, ONLY s.b", "write a, write s.b"),
    ("COPY t FROM '/x'", "write t"),
    ("SELECT a INTO TEMP TABLE n FROM t", "write n, read t"),
    # Functions
    ("SELECT f(s.g(1)) FROM t", "call f, call s.g, read t"),
    (
        "SELECT count(*) FILTER (WHERE f(a)) OVER (ORDER BY g(a))",
        "call count, call f, call g",
    ),
    ("SELECT * FROM f(1) x, ROWS FROM (g(2), h(3)) y", "call f, call g, call h"),
    ("SELECT * FROM t TABLESAMPLE m(1)", "read t, call m"),
    ("CALL s.p(f(1))", "call s.p, call f"),
    # Any other statement that names a table or function
    ("CREATE TABLE n AS SELECT * FROM t", "write n, read t"),
    ("CREATE TABLE n (LIKE t, a int REFERENCES u)", "~write n, ~read t, ~read u"),
    ("CREATE TABLE n (FOREIGN KEY (a) REFERENCES u)", "~write n, ~read u"),
    ("CREATE VIEW v AS SELECT f(1) FROM t", "~write v, ~call f, ~read t"),
    ("CREATE INDEX i ON s.t (f(a))", "~write s.t, call f"),
    ("ALTER TABLE t ADD a int DEFAULT f(1)", "~write t, call f"),
    ("ALTER SEQUENCE q OWNED BY s.t.c", "~write q, ~write s.t"),
    ("LOCK TABLE t", "~write t"),
    ("DROP TABLE IF EXISTS s.a, b", "~write s.a, ~write b"),
    ("DROP INDEX CONCURRENTLY IF EXISTS i", "~write i"),
    ("DROP SEQUENCE q", "~write q"),
    ("DROP MATERIALIZED VIEW v", "~write v"),
    ("DROP TRIGGER IF EXISTS g ON t", "~write t"),
    ("DROP FUNCTION f(int), s.g", "~call f, ~call s.g"),
    ("COMMENT ON COLUMN s.t.c IS 'x'", "~write s.t"),
    ("COMMENT ON TABLE t IS 'x'", "~write t"),
    ("GRANT SELECT ON a, b TO x", "~write a, ~write b"),
    ("GRANT EXECUTE ON FUNCTION f(int) TO x", "~call f"),
    ("CREATE PUBLICATION p FOR TABLE a, s.b", "~write a, ~write s.b"),
    (
        "CREATE TRIGGER g AFTER INSERT ON t FOR EACH ROW EXECUTE FUNCTION s.f()",
        "~write t, ~call s.f",
    ),
    (
        "CREATE RULE r AS ON INSERT TO a DO ALSO (DELETE FROM b; DELETE FROM c)",
        "~write a, ~write b, ~write c",
    ),
    # A name without a word of its own continues what is before it.
    (
        "CREATE PUBLICATION p FOR TABLES IN SCHEMA s, u, TABLE a, s.b, ONLY c",
        "~write a, ~write s.b, ~write c",
    ),
    ("ALTER PUBLICATION p ADD TABLE a, TABLES IN SCHEMA s, u", "~write a"),
    ("CREATE STATISTICS s ON a, b FROM t", "~read t"),
    ("PREPARE q AS SELECT * FROM t", "read t"),
    ("EXPLAIN SELECT * FROM t", "read t"),
    # In PL/pgSQL, DECLARE and EXECUTE mean something else.
    ("DECLARE c CURSOR FOR SELECT f(1) FROM t", "call f, read t"),
    ("EXECUTE q(f(1))", "call f"),
    # What looks like a table or function and is not
    ("SELECT x.a, f, 'FROM t', $$f(1)$$ FROM t AS x -- , u", "read t"),
    ("SELECT 1 FROM t /* /* */ , u */ FOR UPDATE OF t, x", "read t"),
    ("SELECT COALESCE(1, 2), CAST(a AS f), a::f, NULLIF(1, 2)", ""),
    ("SELECT date '2020-01-01', s.f 'x', f(1) 'x'", ""),
    (
        'SELECT 1 = ANY (a), 1 < all(f(2)), a LIKE SOME (b), 1 = "any"(3)',
        'call f, call "any"',
    ),
    # The grammar alone reads none of these right.
    ("SELECT 1 = ANY (SELECT a FROM t); SELECT f(1)", "read t, call f"),
    ("SELECT 1 = ANY (SELECT (f(1))), 'a' = SOME (SELECT 'a')", "call f"),
    ("SELECT 1 < all((TABLE t)), 1 = ANY (VALUES (f(1)))", "read t, call f"),
    (
        "SELECT 1 = ANY (WITH a AS (TABLE t) TABLE a) UNION ALL (TABLE u)",
        "read t, read u",
    ),
    ("SELECT 1 = ANY (TABLE t); GRANT ALL (values) ON u TO x", "read t, ~write u"),
    (
        "SELECT 1 = ANY (TABLE t); REVOKE GRANT OPTION FOR ALL (values) ON u FROM x",
        "read t, ~write u",
    ),
    ("SELECT 1 IN (1, 2) = ANY (SELECT (f(1)))", "call f"),
    ("CREATE TABLE éany (values int)", "~write éany"),
    ("INSERT INTO s . some (values) SELECT 1", "write s . some"),
    # Special syntax is never a call of a function by its name.
    ("SELECT EXTRACT(day FROM a), SUBSTRING('a' FROM 1), SUBSTRING(a FOR 1)", ""),
    ("SELECT SUBSTRING(a SIMILAR b ESCAPE c), OVERLAY(a PLACING b FROM 1)", ""),
    ("SELECT POSITION(a IN b), TRIM(a), NORMALIZE(a), CURRENT_USER", ""),
    ("SELECT JSON_OBJECT(a), JSON_OBJECT(a VALUE 1), JSON_ARRAY(1)", ""),
    # Without it, PostgreSQL looks for a function with this name.
    ("SELECT SUBSTRING(a, 1), overlay(a, f(b), 1)", CALLS_BY_NAME),
    ("SELECT substring(), overlay(x := 1)", "call substring, call overlay"),
    ('SELECT s.substring(a), "position"(a)', 'call s.substring, call "position"'),
    ("SELECT current_schema(), left(a, 1)", "call current_schema, call left"),
    ("SET CONSTRAINTS a, s.b DEFERRED", ""),
    ("DROP TYPE a", ""),
    # Functions given to an object, indexes of a named table, and new names
    ("CREATE AGGREGATE a(int) (sfunc = f, stype = int)", ""),
    ("CREATE TYPE a (input = f, output = g); ALTER TYPE a SET (receive = f)", ""),
    ("CREATE OPERATOR + (function = f); ALTER OPERATOR + (a, b) SET (join = f)", ""),
    ("CREATE TEXT SEARCH TEMPLATE a (lexize = f)", ""),
    ("CREATE TEXT SEARCH PARSER a (start = f, gettoken = g)", ""),
    ("CREATE PROCEDURE f() LANGUAGE sql AS 'TABLE t'", "read t"),
    ("ALTER MATERIALIZED VIEW v CLUSTER ON i", "~write v"),
    ("CREATE LANGUAGE a HANDLER f INLINE g VALIDATOR h", ""),
    ("CREATE FOREIGN DATA WRAPPER a HANDLER f VALIDATOR g", ""),
    ("CREATE ACCESS METHOD a TYPE INDEX HANDLER f", ""),
    ("CREATE CONVERSION a FOR 'UTF8' TO 'LATIN1' FROM f", ""),
    ("ALTER FUNCTION f(int) SUPPORT g", "~call f"),
    ("CLUSTER t USING i; CLUSTER i ON t", "write t, write t"),
    ("ALTER TABLE t CLUSTER ON i, REPLICA IDENTITY USING INDEX i", "~write t"),
    ("ALTER TABLE t ADD CONSTRAINT c PRIMARY KEY USING INDEX i", "~write t"),
    (
        "ALTER TABLE t RENAME TO u; ALTER FUNCTION f(int) RENAME TO g",
        "~write t, ~call f",
    ),
    (
        "CREATE TABLE t (a int GENERATED ALWAYS AS IDENTITY (SEQUENCE NAME q))",
        "~write t",
    ),
    ("COMMENT ON CONSTRAINT c ON DOMAIN d IS 'x'", ""),
    ("SELECT a COLLATE s.c", ""),
    ("INSERT INTO t VALUES (1) ON CONFLICT ON CONSTRAINT k DO NOTHING", "write t"),
    ("", ""),
    ("; ;", ""),
]


@pytest.mark.parametrize(("body", "expected"), SQL)
def test_references_in_sql(body: str, expected: str) -> None:
    assert ", ".join(_uses(_sql(body))) == expected


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("WITH a AS (SELECT * FROM t) SELECT * FROM a", "read t"),
        # Without RECURSIVE, a CTE is not in scope in its own query or before it.
        ("WITH t AS (SELECT * FROM t) SELECT * FROM t", "read t"),
        (
            "WITH a AS (SELECT * FROM b), b AS (SELECT * FROM a) SELECT * FROM b",
            "read b",
        ),
        ("WITH RECURSIVE a AS (SELECT * FROM a) SELECT * FROM a", ""),
        (
            "WITH RECURSIVE a AS (SELECT * FROM b), b AS (SELECT 1) SELECT * FROM a",
            "",
        ),
        # It is gone after its statement or parentheses.
        ("WITH a AS (SELECT 1) SELECT * FROM a; SELECT * FROM a", "read a"),
        ("SELECT * FROM (WITH a AS (SELECT 1) SELECT * FROM a) x, a", "read a"),
        (
            "WITH x AS (WITH a AS (SELECT 1) SELECT * FROM a) SELECT * FROM x, a",
            "read a",
        ),
        ("(WITH a AS (SELECT 1) SELECT * FROM a) UNION SELECT * FROM a", "read a"),
        # And in scope in everything inside.
        ("WITH a AS (SELECT 1) SELECT (SELECT 1 FROM a) ORDER BY (TABLE a)", ""),
        (
            "WITH a AS (SELECT 1), b AS (WITH a AS (TABLE a) TABLE a) TABLE a",
            "",
        ),
        # A name with a schema, a target and a function are never a CTE.
        ("WITH a AS (SELECT 1) SELECT a(1) FROM s.a, a(2)", "call a, read s.a, call a"),
        ("WITH s AS (SELECT 1) SELECT * FROM s.t", "read s.t"),
        ("WITH a AS (SELECT 1) INSERT INTO a SELECT * FROM a", "write a"),
        ("WITH a AS (SELECT 1) UPDATE a SET b = 1 FROM a x", "write a"),
        ("WITH a AS (SELECT 1) DELETE FROM a USING a x", "write a"),
        ("WITH a AS (INSERT INTO t VALUES (1) RETURNING b) TABLE a", "write t"),
        # Names are compared as PostgreSQL does.
        ('WITH Ab AS (SELECT 1) SELECT * FROM aB, "ab", "Ab"', 'read "Ab"'),
        ('WITH "a""b" AS (SELECT 1) SELECT * FROM U&"a\\0022b"', ""),
        # It cuts them to 63 bytes, but no character in two.
        (f"WITH {'a' * 64} AS (SELECT 1) TABLE {'a' * 63}", ""),
        (f"WITH {'a' * 62}é AS (SELECT 1) TABLE {'a' * 62}", ""),
        (f"WITH {'a' * 63} AS (SELECT 1) TABLE {'a' * 62}", f"read {'a' * 62}"),
    ],
)
def test_a_cte_is_not_a_table_where_it_is_in_scope(body: str, expected: str) -> None:
    assert ", ".join(_uses(_sql(body))) == expected


# At least one for each kind of statement that names a table or a function.
NAMING = [
    # The case that this is for: only the last one runs a function.
    ("REVOKE ALL ON FUNCTION a.f(int) FROM public", "~call a.f"),
    ("COMMENT ON FUNCTION a.g(int) IS NULL", "~call a.g"),
    ("DROP FUNCTION a.h(int)", "~call a.h"),
    ("CALL a.k(1)", "call a.k"),
    # Rights, comments and labels
    ("REVOKE SELECT ON t FROM x", "~write t"),
    ("GRANT EXECUTE ON FUNCTION f TO x; GRANT INSERT ON t TO x", "~call f, ~write t"),
    ("COMMENT ON AGGREGATE f(int) IS 'x'", "~call f"),
    ("COMMENT ON TRIGGER g ON t IS 'x'", "~write t"),
    ("SECURITY LABEL ON FUNCTION f(int) IS 'x'", "~call f"),
    ("SECURITY LABEL ON TABLE t IS 'x'", "~write t"),
    # DROP
    ("DROP PROCEDURE f; DROP ROUTINE g(int)", "~call f, ~call g"),
    ("DROP AGGREGATE f(int)", "~call f"),
    ("DROP TABLE t; DROP VIEW v; DROP INDEX i", "~write t, ~write v, ~write i"),
    ("DROP POLICY p ON t; DROP RULE r ON u", "~write t, ~write u"),
    # ALTER of something that has no rows, or not of its rows
    ("ALTER FUNCTION f(int) STABLE; ALTER PROCEDURE p SET a = 1", "~call f, ~call p"),
    ("ALTER FUNCTION f(int) OWNER TO x", "~call f"),
    ("ALTER FUNCTION f(int) SET SCHEMA s", "~call f"),
    ("ALTER FUNCTION f(int) DEPENDS ON EXTENSION e", "~call f"),
    ("ALTER FUNCTION f(int) RENAME TO g", "~call f"),
    ("ALTER SEQUENCE q RESTART", "~write q"),
    ("ALTER VIEW v OWNER TO x", "~write v"),
    ("ALTER INDEX i ATTACH PARTITION j", "~write i, ~write j"),
    ("ALTER EXTENSION e ADD FUNCTION f(int)", "~call f"),
    ("ALTER EXTENSION e DROP TABLE t", "~write t"),
    ("ALTER OPERATOR FAMILY o USING btree ADD FUNCTION 1 (a, a) f(a, a)", "~call f"),
    ("ALTER POLICY p ON t USING (f(a))", "~write t, ~call f"),
    ("ALTER PUBLICATION p SET TABLE t WHERE (f(a))", "~write t, ~call f"),
    ("ALTER PROPERTY GRAPH g ADD VERTEX TABLES (t KEY (a))", "~write g, ~write t"),
    # ALTER TABLE names the table, but its expressions run for the rows that exist, and
    # the table after REFERENCES is read to check them.
    ("ALTER TABLE t DROP a; ALTER TABLE t INHERIT u", "~write t, ~write t, ~write u"),
    ("ALTER TABLE t ADD a int DEFAULT f(1)", "~write t, call f"),
    ("ALTER TABLE t ADD a int REFERENCES u", "~write t, read u"),
    ("ALTER TABLE t ADD FOREIGN KEY (a) REFERENCES u", "~write t, read u"),
    ("ALTER TABLE t ADD CHECK (f(a)), DROP b", "~write t, call f"),
    ("ALTER TABLE t ADD EXCLUDE USING gist (f(a) WITH =)", "~write t, call f"),
    ("ALTER TABLE t ALTER a TYPE int USING f(a)", "~write t, call f"),
    ("ALTER TABLE t ALTER a SET EXPRESSION AS (f(a))", "~write t, call f"),
    (
        "ALTER TABLE t ADD a int GENERATED ALWAYS AS (f(b)) STORED",
        "~write t, call f",
    ),
    # An option that makes PostgreSQL skip the work makes no difference here.
    ("ALTER TABLE t ADD CHECK (f(a)) NOT VALID", "~write t, call f"),
    ("ALTER TABLE t ALTER a SET DEFAULT f(1)", "~write t, call f"),
    ("ALTER VIEW v ALTER a SET DEFAULT f(1)", "~write v, call f"),
    ("ALTER DOMAIN d SET DEFAULT f(1)", "call f"),
    ("CREATE TABLE n AS SELECT f(1) FROM t WITH NO DATA", "write n, call f, read t"),
    (
        "CREATE MATERIALIZED VIEW v AS SELECT f(1) FROM t WITH NO DATA",
        "write v, call f, read t",
    ),
    (
        "ALTER TABLE t ATTACH PARTITION u FOR VALUES FROM (f(1)) TO (2)",
        "~write t, ~write u, call f",
    ),
    ("ALTER DOMAIN d ADD CHECK (f(VALUE))", "call f"),
    # So do the expressions of an index.
    (
        "CREATE INDEX i ON t (f(a), (g(a) + 1)) WHERE h(a)",
        "~write t, call f, call g, call h",
    ),
    # Code that is only stored
    ("CREATE TABLE n (a int DEFAULT f(1) CHECK (g(a)))", "~write n, ~call f, ~call g"),
    ("CREATE TABLE n (a int REFERENCES u)", "~write n, ~read u"),
    ("CREATE FOREIGN TABLE n (a int DEFAULT f(1)) SERVER s", "~write n, ~call f"),
    # But PostgreSQL computes the bounds of a partition at once, and what is constant in
    # a partition key, a generated column or an exclusion constraint.
    (
        "CREATE TABLE n PARTITION OF t FOR VALUES FROM (f(1)) TO (2)",
        "~write n, ~write t, call f",
    ),
    (
        "CREATE TABLE n (a int DEFAULT f(1)) PARTITION BY RANGE (g(a), (a + h(1)))",
        "~write n, ~call f, call g, call h",
    ),
    (
        "CREATE TABLE n (a int GENERATED ALWAYS AS (f(1)) STORED CHECK (g(a)), "
        "b int GENERATED ALWAYS AS (h(1)) VIRTUAL DEFAULT i(1))",
        "~write n, call f, ~call g, call h, ~call i",
    ),
    (
        "CREATE TABLE n (EXCLUDE USING gist (f(a) WITH =, (a + g(1)) WITH =) "
        "WHERE (h(1)), CHECK (i(a)), FOREIGN KEY (a) REFERENCES u)",
        "~write n, call f, call g, call h, ~call i, ~read u",
    ),
    (
        "CREATE FOREIGN TABLE n (a int GENERATED ALWAYS AS (f(1)) STORED) SERVER s",
        "~write n, call f",
    ),
    (
        "CREATE FOREIGN TABLE n PARTITION OF t FOR VALUES IN (f(1)) SERVER s",
        "~write n, ~write t, call f",
    ),
    ("CREATE DOMAIN d AS int DEFAULT f(1) CHECK (g(VALUE))", "~call f, ~call g"),
    ("CREATE SEQUENCE q OWNED BY t.c", "~write q, ~write t"),
    ("CREATE VIEW v AS SELECT f(1) FROM t", "~write v, ~call f, ~read t"),
    (
        "CREATE VIEW v AS WITH a AS (SELECT f(1) FROM t) SELECT g(1) FROM a, u",
        "~write v, ~call f, ~read t, ~call g, ~read u",
    ),
    # The function after TABLESAMPLE is called to read the query, but not its arguments.
    (
        "CREATE VIEW v AS SELECT g(1) FROM t TABLESAMPLE m(f(1)) REPEATABLE (h(1))",
        "~write v, ~call g, ~read t, call m, ~call f, ~call h",
    ),
    (
        "CREATE POLICY p ON t USING (EXISTS (SELECT 1 FROM u TABLESAMPLE s.m(f(1))))",
        "~write t, ~read u, call s.m, ~call f",
    ),
    ("SELECT 1 FROM t TABLESAMPLE m(f(1))", "read t, call m, call f"),
    ("CREATE RULE r AS ON INSERT TO t DO SELECT f(1)", "~write t, ~call f"),
    (
        "CREATE POLICY p ON t USING (f(a) AND EXISTS (TABLE u))",
        "~write t, ~call f, ~read u",
    ),
    (
        "CREATE TRIGGER g AFTER INSERT ON t FOR EACH ROW WHEN (h(new.a)) "
        "EXECUTE FUNCTION f()",
        "~write t, ~call h, ~call f",
    ),
    ("CREATE EVENT TRIGGER e ON sql_drop EXECUTE FUNCTION f()", "~call f"),
    ("CREATE STATISTICS s ON (f(a)), b FROM t", "~call f, ~read t"),
    ("CREATE PUBLICATION p FOR TABLE t WHERE (f(a))", "~write t, ~call f"),
    ("CREATE PROPERTY GRAPH g VERTEX TABLES (t KEY (a))", "~write g, ~write t"),
    ("CREATE CAST (a AS b) WITH FUNCTION f(a)", "~call f"),
    ("CREATE OPERATOR CLASS o FOR TYPE a USING btree AS FUNCTION 1 f(a, a)", "~call f"),
    (
        "CREATE TRANSFORM FOR a LANGUAGE b (FROM SQL WITH FUNCTION f(internal))",
        "~call f",
    ),
    ("IMPORT FOREIGN SCHEMA s LIMIT TO (a) FROM SERVER v INTO c", "~write a"),
    (
        "CREATE SCHEMA s CREATE TABLE t (a int) CREATE VIEW v AS SELECT f(1) FROM t",
        "~write t, ~write v, ~call f, ~read t",
    ),
    # LOCK neither reads nor changes a row.
    ("LOCK TABLE t", "~write t"),
    # These read or change rows, or can run a function.
    ("SELECT f(1) FROM t FOR UPDATE", "call f, read t"),
    ("INSERT INTO t SELECT f(1) FROM u", "write t, call f, read u"),
    ("UPDATE t SET a = f(1)", "write t, call f"),
    ("DELETE FROM t WHERE f(a)", "write t, call f"),
    (
        "MERGE INTO t USING u ON f(1) WHEN MATCHED AND true THEN DELETE",
        "write t, read u, call f",
    ),
    ("TRUNCATE t", "write t"),
    ("COPY t FROM '/x' WHERE f(a); COPY t TO '/x'", "write t, call f, read t"),
    ("CREATE TABLE n AS SELECT f(1) FROM t", "write n, call f, read t"),
    ("CREATE MATERIALIZED VIEW v AS SELECT f(1) FROM t", "write v, call f, read t"),
    ("REFRESH MATERIALIZED VIEW v", "write v"),
    ("EXPLAIN ANALYZE DELETE FROM t WHERE f(a)", "write t, call f"),
    ("PREPARE q AS SELECT f(1) FROM t", "call f, read t"),
    ("CREATE TABLE n AS EXECUTE q(f(1))", "write n, call f"),
    ("CLUSTER t; REINDEX TABLE t", "write t, write t"),
    ("VACUUM t; ANALYZE t", "write t, write t"),
    # In a routine that the body creates, each statement counts by itself.
    (
        "CREATE FUNCTION g(a int DEFAULT f(1)) RETURNS int RETURN h(1)",
        "~call f, call h",
    ),
    (
        "CREATE FUNCTION g() RETURNS int LANGUAGE sql AS 'TABLE t; DROP TABLE u'",
        "read t, ~write u",
    ),
    ("DO LANGUAGE sql 'SELECT f(1); DROP FUNCTION f'", "call f, ~call f"),
    # Each place where a name stands has its own value, before and after others.
    (
        "GRANT SELECT ON t TO x; TABLE t; DROP TABLE t; DELETE FROM t; LOCK t",
        "~write t, read t, ~write t, write t, ~write t",
    ),
    ("SELECT f(1); DROP FUNCTION f; SELECT f(1)", "call f, ~call f, call f"),
]


@pytest.mark.parametrize(
    "wrap", [_sql, pytest.param(_plpgsql, marks=needs_plpgsql)], ids=["sql", "plpgsql"]
)
@pytest.mark.parametrize(("body", "expected"), NAMING)
def test_a_name_that_is_not_used_is_marked(
    wrap: Callable[[str], str], body: str, expected: str
) -> None:
    if wrap is _plpgsql:
        body = f"BEGIN {body}; END"
    assert ", ".join(_uses(wrap(body))) == expected


@pytest.mark.parametrize(
    "branch",
    [
        "MATCHED THEN DELETE",
        "NOT MATCHED BY SOURCE THEN DELETE",
        "NOT MATCHED THEN INSERT VALUES (1)",
        "NOT MATCHED BY TARGET THEN INSERT DEFAULT VALUES",
        "MATCHED THEN DO NOTHING",
    ],
)
def test_a_merge_branch_without_a_condition(branch: str) -> None:
    merge = f"MERGE INTO t USING u ON true WHEN {branch}"
    assert _uses(_sql(merge)) == ["write t", "read u"]


@needs_plpgsql
def test_a_merge_that_is_not_read_does_not_hide_the_rest() -> None:
    merge = "MERGE INTO t USING u ON true WHEN MATCHED THEN INSERT VALUES (1)"
    source = _plpgsql(f"BEGIN {merge}; PERFORM f(1); END")
    assert _unread(source) == [("embedded_sql_error", merge)]
    assert _listed(source, _read(source)) == ["call f"]


def test_reference_fields() -> None:
    source = _sql('SELECT 1 FROM db . "S" . T, u')
    found = _read(source)
    first, second = found.references
    assert (first.name, first.schema) == ("T", 'db . "S"')
    assert (second.name, second.schema) == ("u", None)
    assert _cut(source, first.span) == 'db . "S" . T'
    prepared = prepare_sql(source.encode())
    assert first.body == read_structure(prepared).bodies[0]


def test_references_are_in_file_order_with_their_body() -> None:
    source = _sql("SELECT 1 FROM a; SELECT f(1)") + _sql("DELETE FROM b")
    source = source.replace("x()", "y()", 1)
    found = _read(source)
    assert [
        (r.body.symbol.name if r.body.symbol else None, r.name)
        for r in found.references
    ] == [("y", "a"), ("y", "f"), ("x", "b")]


def test_a_prepared_statement_is_dynamic() -> None:
    source = _sql("EXECUTE q(f(1)); CREATE TABLE n AS EXECUTE r")
    assert _uses(source) == ["call f", "write n"]
    assert [_cut(source, item.span) for item in _read(source).dynamic] == ["q", "r"]


# Where a body can be


@pytest.mark.parametrize(
    ("routine", "expected"),
    [
        ("BEGIN ATOMIC SELECT f(1); DELETE FROM t; END", "call f, write t"),
        ("BEGIN ATOMIC RETURN f(1); END", "call f"),
        ("BEGIN ATOMIC SELECT CASE WHEN true THEN f(1) END; END", "call f"),
        ("BEGIN ATOMIC END", ""),
        ("RETURN f(1) + (SELECT 1 FROM t)", "call f, read t"),
        ("LANGUAGE sql AS 'SELECT f(1)'", "call f"),
        ("LANGUAGE sql AS E'SELECT f(1)'", "call f"),
        ("AS 'SELECT ''é'', f('''') FROM t' LANGUAGE sql", "call f, read t"),
        ("""LANGUAGE sql AS 'TABLE "a''''b".t'""", """read "a''''b".t"""),
    ],
)
def test_every_form_of_body(routine: str, expected: str) -> None:
    source = f"SELECT 'é'; CREATE FUNCTION x() RETURNS int {routine};"
    assert ", ".join(_uses(source)) == expected


@pytest.mark.parametrize(
    "string",
    [r"E'SELECT 1\nFROM t'", "'SELECT 1 '\n'FROM t'", r"U&'SELECT \0066(1)'", ":'v'"],
)
def test_a_body_with_escapes_is_not_read(string: str) -> None:
    source = f"CREATE FUNCTION x() RETURNS int LANGUAGE sql AS {string};"
    found = _read(source)
    assert [item.reason for item in found.unread] == ["inexact_offsets"]
    assert found.references == ()


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("DO LANGUAGE plpython3u 'import f';", ("unsupported_language", "import f")),
        (
            "CREATE FUNCTION x() RETURNS int LANGUAGE c AS 'a', 'b';",
            ("unsupported_language", "a"),
        ),
        (
            "CREATE FUNCTION x() RETURNS int AS 'SELECT 1';",
            ("unsupported_language", "SELECT 1"),
        ),
        (
            "CREATE FUNCTION x() RETURNS int LANGUAGE c BEGIN ATOMIC SELECT 1; END;",
            ("unsupported_language", " SELECT 1; "),
        ),
        (_sql("SELECT f(1); SELEC 1"), ("body_syntax_error", "SELECT f(1); SELEC 1")),
        (_sql("SELECT 1; 'a"), ("body_syntax_error", "SELECT 1; 'a")),
        (_sql("SELECT 1; /* a"), ("body_syntax_error", "SELECT 1; /* a")),
        (
            "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC 1 FROM t END;",
            ("body_syntax_error", " 1 FROM t"),
        ),
        (
            "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC SELECT :v FROM; END;",
            ("body_syntax_error", " SELECT :v FROM;"),
        ),
        (
            "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC SELECT 1 \x00; END;",
            ("body_syntax_error", " SELECT 1 \x00;"),
        ),
    ],
)
def test_what_is_not_read_is_listed(source: str, expected: tuple[str, str]) -> None:
    assert _unread(source) == [expected]
    assert _read(source).references == ()


def test_psql_leaves_gaps_in_an_atomic_body() -> None:
    source = (
        "SELECT :a;\n"
        "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC\nSELECT :v FROM t;\nEND;\n"
        "SELECT :b;"
    )
    assert _listed(source, _read(source)) == ["read t"]
    assert _unread(source) == [("body_syntax_error", ":v")]
    # A name with a variable in it is not reported.
    source = (
        "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC "
        "SELECT :f(1), g(:v) FROM :t, s:u, s.:w, t; EXECUTE :q; EXECUTE q; END;"
    )
    assert _listed(source, _read(source)) == ["call g", "read t"]
    assert [part for _, part in _unread(source)] == [":f", ":v", ":t", ":u", ":w", ":q"]
    assert [_cut(source, item.span) for item in _read(source).dynamic] == ["q"]
    source = (
        "CREATE FUNCTION x() RETURNS int BEGIN ATOMIC\n"
        "\\if :v\nSELECT 1 FROM a;\n\\else\nSELECT 1 FROM b;\n\\endif\nEND;"
    )
    assert _listed(source, _read(source)) == ["read a"]
    assert _unread(source) == [("body_syntax_error", "SELECT 1 FROM b;")]


def test_bytes_that_are_not_utf_8() -> None:
    source = _sql("SELECT 1 FROM t@, f('@')").encode().replace(b"@", b"\xff")
    table, function = _read(source).references
    assert table.name == "t\ufffd"
    assert source[table.span.start : table.span.end] == b"t\xff"
    assert function.name == "f"


def _remove_the_grammar(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "treesitter_chunker_plpgsql_grammar", None)
    monkeypatch.setattr(bodies, "distributions", lambda **_: iter(()))


def test_without_the_grammar_plpgsql_is_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _remove_the_grammar(monkeypatch)
    source = "DO 'BEGIN PERFORM f(1); END';" + _sql("SELECT g(1)")
    assert _unread(source) == [("grammar_missing", "BEGIN PERFORM f(1); END")]
    assert _listed(source, _read(source)) == ["call g"]


def _in_eight_functions(statement: str) -> str:
    for level in range(8):
        statement = (
            f"CREATE FUNCTION f{level}() RETURNS void LANGUAGE sql "
            f"AS $s{level}${statement}$s{level}$"
        )
    return statement


@pytest.mark.parametrize("installed", [False, pytest.param(True, marks=needs_plpgsql)])
@pytest.mark.parametrize(
    ("source", "reason"),
    [
        (r"DO E'BEGIN\n DELETE FROM t; END'", "inexact_offsets"),
        ("DO $$ BEGIN DELETE FROM t; /* END $$", "body_syntax_error"),
        ("DO $$ BEGIN 'unclosed $$;", "body_syntax_error"),
        (_in_eight_functions("DO $$ BEGIN PERFORM f(1); END $$"), "too_large"),
    ],
)
def test_a_body_that_the_grammar_would_not_help_keeps_its_reason(
    monkeypatch: pytest.MonkeyPatch, source: str, reason: str, installed: bool
) -> None:
    if not installed:
        _remove_the_grammar(monkeypatch)
    assert [found for found, _ in _unread(source)] == [reason]


# PL/pgSQL

# One for each kind of statement, with the references in it.
STATEMENTS = [
    ("v := f(1) FROM t", "call f, read t"),
    ('"V 2"=f(1)', "call f"),
    ("a[f(1)] := g(2)", "call f, call g"),
    ("r.a := f(1)", "call f"),
    (
        "IF f(1) THEN DELETE FROM t; ELSIF g(2) THEN CALL p(1); ELSE CALL q(1); END IF",
        "call f, write t, call g, call p, call q",
    ),
    ("IF count(*) > 0 FROM t THEN NULL; END IF", "call count, read t"),
    (
        "CASE f(1) WHEN g(1), h(2) THEN DELETE FROM t; ELSE NULL; END CASE",
        "call f, call g, call h, write t",
    ),
    ("CASE WHEN f(1) THEN NULL; END CASE", "call f"),
    ("LOOP EXIT WHEN f(1); CONTINUE x WHEN g(1); END LOOP", "call f, call g"),
    ("<<x>> WHILE f(1) LOOP DELETE FROM t; END LOOP x", "call f, write t"),
    ("FOR i IN f(1)..g(2) LOOP DELETE FROM t; END LOOP", "call f, call g, write t"),
    ("FOR i IN REVERSE 9..f(1) BY g(2) LOOP END LOOP", "call f, call g"),
    ("FOR r IN SELECT f(1) FROM t LOOP CALL p(1); END LOOP", "call f, read t, call p"),
    ("FOR r IN (SELECT 1 FROM t) LOOP END LOOP", "read t"),
    ("FOR r IN VALUES (f(1)) LOOP END LOOP", "call f"),
    ("FOR r IN DELETE FROM t RETURNING * LOOP END LOOP", "write t"),
    ("FOR r IN c LOOP END LOOP", ""),
    ("FOR r IN c(f(1), k := g(2)) LOOP END LOOP", "call f, call g"),
    ('FOR r IN "c" (f(1)) LOOP END LOOP', "call f"),
    (
        "FOR r IN EXECUTE 'TABLE t' USING f(1), g(2) LOOP END LOOP",
        "read t, call f, call g",
    ),
    ("FOREACH v SLICE 1 IN ARRAY f(1) LOOP END LOOP", "call f"),
    ("RETURN f(1) FROM t", "call f, read t"),
    ("RETURN", ""),
    ("RETURN NEXT f(1)", "call f"),
    ("RETURN QUERY SELECT f(1) FROM t", "call f, read t"),
    ("RETURN QUERY DELETE FROM t RETURNING *", "write t"),
    ("RETURN QUERY EXECUTE 'TABLE t' USING f(1)", "read t, call f"),
    (
        "RAISE EXCEPTION '%;%', f(1), g(2) USING hint = h(3), detail = i(4)",
        "call f, call g, call h, call i",
    ),
    ("RAISE NOTICE E'hi'", ""),
    ("ASSERT f(1) > 0, g('m')", "call f, call g"),
    ("PERFORM f(1) FROM t", "call f, read t"),
    ("PERFORM DISTINCT a FROM t", "read t"),
    ("CALL s.p(f(1))", "call s.p, call f"),
    ("CALL /* a */ p(1)", "call p"),
    ("GET STACKED DIAGNOSTICS v = MESSAGE_TEXT", ""),
    ("OPEN c FOR SELECT f(1) FROM t", "call f, read t"),
    ("OPEN c FOR EXECUTE 'TABLE t' USING f(1)", "read t, call f"),
    ("OPEN c(f(1), k := g(2))", "call f, call g"),
    ("FETCH ABSOLUTE f(1) FROM c INTO v", "call f"),
    ("MOVE c", ""),
    ("CLOSE c", ""),
    ("COMMIT", ""),
    ("ROLLBACK AND CHAIN", ""),
    ("NULL", ""),
    (
        "DECLARE z int := f(1); BEGIN CALL p(1); EXCEPTION WHEN others THEN CALL q(1); END",
        "call f, call p, call q",
    ),
    ("TRUNCATE t", "write t"),
    ("INSERT INTO t SELECT * FROM u", "write t, read u"),
    ("EXECUTE 'TABLE t' USING f(1)", "read t, call f"),
]


@needs_plpgsql
@pytest.mark.parametrize(("statement", "expected"), STATEMENTS)
def test_references_in_plpgsql(statement: str, expected: str) -> None:
    source = _plpgsql(f"BEGIN {statement}; END")
    assert ", ".join(_uses(source)) == expected
    assert _read(source).dynamic == ()


@needs_plpgsql
def test_declarations() -> None:
    source = _plpgsql(
        """
        DECLARE a int := f(1); b CONSTANT text DEFAULT g(2); "c d" t%ROWTYPE;
            e CURSOR (k int) FOR SELECT * FROM t WHERE a = h(k); i CURSOR IS TABLE u;
            j ALIAS FOR $1; l t.c%TYPE;
        BEGIN END"""
    )
    assert _uses(source) == ["call f", "call g", "read t", "call h", "read u"]


@needs_plpgsql
@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SELECT a INTO v FROM t", "read t"),
        ("SELECT INTO STRICT v a FROM t", "read t"),
        ('SELECT a INTO STRICT v, "V 2" FROM t', "read t"),
        ('SELECT a INTO "V 2"', ""),
        ("SELECT a FROM t INTO r . a", "read t"),
        ("SELECT a INTO $1 FROM t", "read t"),
        ("INSERT INTO t VALUES (1) RETURNING a INTO v", "write t"),
        (
            "WITH x AS (INSERT INTO t VALUES (1) RETURNING a) SELECT a INTO v FROM x",
            "write t",
        ),
        ("SELECT 'a into b' INTO v FROM t", "read t"),
        # PostgreSQL makes the table v here, because of the word before INTO.
        ("SELECT merge INTO v FROM t", "write v, read t"),
        ("SELECT t.merge INTO STRICT v FROM t", "read t"),
        ("INSERT INTO t VALUES (1) RETURNING t . insert INTO v", "write t"),
        ("SELECT éinsert INTO größe, v FROM t", "read t"),
        ("EXECUTE 'TABLE t' USING import INTO v", "read t"),
        ("EXECUTE 'TABLE t' USING (SELECT u.into FROM u) INTO v", "read t, read u"),
        (
            "EXECUTE 'TABLE t' USING a[(SELECT 1 AS into FROM u)] INTO v",
            "read t, read u",
        ),
        ("EXECUTE 'TABLE t' USING merge INTO STRICT v", "read t"),
        ('SELECT "into".a INTO v FROM t AS "into"', "read t"),
        ("EXECUTE 'TABLE t' INTO v USING f(1)", "read t, call f"),
        ("EXECUTE 'TABLE t' USING f(1) INTO STRICT v", "read t, call f"),
        # Here PL/pgSQL has no INTO of its own.
        ("EXECUTE 'SELECT 1 INTO n FROM t'", "write n, read t"),
        ("RETURN QUERY SELECT 1 INTO n FROM t", "write n, read t"),
        ("IMPORT FOREIGN SCHEMA a FROM SERVER b INTO c", ""),
        (
            "MERGE INTO t USING u ON true WHEN MATCHED AND true THEN DELETE",
            "write t, read u",
        ),
    ],
)
def test_the_into_of_plpgsql_is_not_a_table(statement: str, expected: str) -> None:
    assert ", ".join(_uses(_plpgsql(f"BEGIN {statement}; END"))) == expected


@needs_plpgsql
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        # The grammar would end these strings at the quote after the backslash.
        (
            r"BEGIN DELETE FROM t WHERE s = E'it\'s'; DELETE FROM u WHERE s = E'it\'s'; END;",
            "write t, write u",
        ),
        (
            "BEGIN\n  IF x = E'a\\' THEN PERFORM phantom(); ELSIF true --'\n"
            "  THEN RETURN f(2);\n  END IF;\nEND;",
            "call f",
        ),
        # And this comment at the first end.
        ("BEGIN /* a /* b */ c */ RETURN f(1); END;", "call f"),
        ("BEGIN RETURN (/* /* */ */ f(1)); END;", "call f"),
        # Quoted names and dollar signs can hide or fake the end of the SQL.
        ('BEGIN WHILE "a"loop PERFORM f(1); END LOOP; END', "call f"),
        ('BEGIN IF "x; then" THEN PERFORM f(1); END IF; END', "call f"),
        (
            "BEGIN IF a$then THEN PERFORM f$1(b$x$) FROM t$x$; END IF; END",
            "call f$1, read t$x$",
        ),
        ("BEGIN RETURN $a$ THEN $b$ ; $a$ || f(1); END", "call f"),
        ('BEGIN PERFORM "f g"(1); "x y" := "f"(1); END', 'call "f g", call "f"'),
        ("BEGIN\fIF\vf(1) THEN\fEND IF; END", "call f"),
        ("#variable_conflict use_column\nBEGIN PERFORM f(1); END;", "call f"),
        (
            "BEGIN IF (CASE WHEN f(1) THEN true ELSE g(2) END) THEN NULL; END IF; END;",
            "call f, call g",
        ),
    ],
)
def test_text_that_the_plpgsql_grammar_would_misread(body: str, expected: str) -> None:
    assert ", ".join(_uses(_plpgsql(body))) == expected


@needs_plpgsql
def test_two_statements_in_one_piece_are_not_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _plpgsql(
        r"BEGIN DELETE FROM t WHERE s = E'\''; DELETE FROM u WHERE s = E'\''; END"
    )
    assert _uses(source) == ["write t", "write u"]
    # What the grammar makes of it without any help is a single statement.
    monkeypatch.setattr(bodies, "_simplify", lambda prepared: prepared.source)
    assert [reason for reason, _ in _unread(source)] == ["embedded_sql_error"]
    assert _read(source).references == ()


@needs_plpgsql
def test_a_condition_that_is_cut_short_is_not_read() -> None:
    # PostgreSQL rejects this too, but the grammar does not.
    source = _plpgsql(
        "BEGIN IF CASE WHEN true THEN true ELSE false END THEN NULL; END IF; END;"
    )
    assert _unread(source) == [
        ("embedded_sql_error", "CASE WHEN true"),
        ("embedded_sql_error", "true ELSE false END THEN NULL"),
    ]


@needs_plpgsql
@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("BEGIN SELEC 1; PERFORM f(1); END", ("embedded_sql_error", "SELEC 1")),
        ("BEGIN EXECUTE 'SELEC 1'; END", ("embedded_sql_error", "SELEC 1")),
        ("BEGIN x := 1 2 3; END", ("embedded_sql_error", "1 2 3")),
        ("BEGIN f(1); END", ("embedded_sql_error", "f(1)")),
        ("BEGIN CALL p; END", ("embedded_sql_error", "CALL p")),
        (
            "BEGIN FOR r IN a + f(1) LOOP END LOOP; END",
            ("embedded_sql_error", "a + f(1)"),
        ),
        (r"BEGIN EXECUTE E'TABLE t\n'; END", ("inexact_offsets", r"TABLE t\n")),
        ("BEGIN PERFORM f(1) END", None),
        ("BEGIN PERFORM f(1); END; SELECT 1", None),
        ("BEGIN PERFORM f(1); END; /* a", None),
        ("BEGIN PERFORM f(1); END; 'a", None),
        ("SELECT 1", None),
        ("", None),
    ],
)
def test_what_is_not_read_in_plpgsql(
    body: str, expected: tuple[str, str] | None
) -> None:
    assert _unread(_plpgsql(body)) == [expected or ("body_syntax_error", body)]


@needs_plpgsql
@pytest.mark.parametrize(
    ("statement", "dynamic", "expected"),
    [
        ("EXECUTE q", "q", ""),
        (
            "EXECUTE 'TABLE ' || f(1) INTO v USING g(2)",
            "'TABLE ' || f(1)",
            "call f, call g",
        ),
        ("EXECUTE format('TABLE %I', a)", "format('TABLE %I', a)", "call format"),
        ("EXECUTE (SELECT s FROM t) /* a */", "(SELECT s FROM t)", "read t"),
        ('EXECUTE "TABLE a"', '"TABLE a"', ""),
        ('EXECUTE U&"TABLE a"', 'U&"TABLE a"', ""),
        ("OPEN c FOR EXECUTE q || 'x' USING f(1)", "q || 'x'", "call f"),
        ("FOR r IN EXECUTE q LOOP END LOOP", "q", ""),
        ("RETURN QUERY EXECUTE q USING f(1)", "q", "call f"),
    ],
)
def test_sql_built_at_run_time_is_dynamic(
    statement: str, dynamic: str, expected: str
) -> None:
    source = _plpgsql(f"BEGIN {statement}; END")
    found = _read(source)
    assert [_cut(source, item.span) for item in found.dynamic] == [dynamic]
    assert found.dynamic[0].body.language == "plpgsql"
    assert ", ".join(_uses(source)) == expected


@needs_plpgsql
def test_a_constant_string_for_execute_is_read() -> None:
    source = _plpgsql(
        """BEGIN
        EXECUTE $$ SELECT f(1); DELETE FROM t $$;
        EXECUTE 'SELECT ''é'', g(''a'') FROM "u"' INTO v;
        EXECUTE 'DO ''BEGIN PERFORM ''''é'''', h(1); END''';
    END"""
    )
    assert _uses(source) == ["call f", "write t", "call g", 'read "u"', "call h"]
    assert _read(source).dynamic == ()


@needs_plpgsql
def test_routines_inside_a_body_are_read() -> None:
    source = _plpgsql(
        """BEGIN
        DO $x$ BEGIN PERFORM f(1); END $x$;
        CREATE FUNCTION a(i int DEFAULT d(1)) RETURNS int LANGUAGE sql AS 'TABLE t';
        CREATE FUNCTION b() RETURNS int RETURN g(1);
        CREATE FUNCTION c() RETURNS int LANGUAGE c AS 'obj', 'sym';
        CREATE FUNCTION e() RETURNS int LANGUAGE sql;
    END"""
    )
    found = _read(source)
    assert _listed(source, found) == ["call f", "~call d", "read t", "call g"]
    assert _unread(source) == [
        ("unsupported_language", "obj"),
        ("embedded_sql_error", "CREATE FUNCTION e() RETURNS int LANGUAGE sql"),
    ]
    # All belong to the DO block, which is the only body in the structure.
    assert {item.body.symbol for item in (*found.references, *found.unread)} == {None}


@needs_plpgsql
def test_bodies_nested_too_deeply_are_not_read() -> None:
    def nested(levels: int) -> str:
        body = "BEGIN PERFORM f(1); END"
        for level in range(1, levels):
            body = f"BEGIN DO $b{level}${body}$b{level}$; END"
        return _plpgsql(body)

    assert _uses(nested(8)) == ["call f"]
    assert _unread(nested(9)) == [("too_large", "BEGIN PERFORM f(1); END")]
    assert _read(nested(9)).references == ()


@needs_plpgsql
@pytest.mark.parametrize("seed", range(40))
def test_random_bodies_keep_every_statement(seed: int) -> None:
    """No statement is lost or merged, whatever stands before and after it."""
    choose = random.Random(seed)
    texts = [r"E'it\'s'", "'; END'", "$q$ THEN ' $q$", "'''into'", '"then; loop"']
    gaps = [" ", "\n", " /* ; /* ' */ THEN */ ", " -- ' END;\n"]
    expected: list[str] = []

    def body(depth: int) -> str:
        return "".join(
            statement(depth) + choose.choice(["", *gaps]) + ";" + choose.choice(gaps)
            for _ in range(choose.randint(1, 4))
        )

    def statement(depth: int) -> str:
        name = f"n{len(expected)}"
        text, gap = choose.choice(texts), choose.choice(gaps)
        kind = choose.randrange(9 if depth else 5)
        if kind < 5:
            expected.append(f"{'write' if kind < 2 else 'call'} {name}")
        if kind == 0:
            return f"DELETE FROM{gap}{name} WHERE a = {text}"
        if kind == 1:
            return f"INSERT INTO {name} VALUES ({text}){gap}RETURNING a INTO v"
        if kind == 2:
            return f"PERFORM{gap}{name}({text})"
        if kind == 3:
            return f"RAISE NOTICE 'a',{gap}{name}({text})"
        if kind == 4:
            return f"v := {text}{gap}|| {name}(1)"
        if kind == 5:
            return (
                f"IF a = {text}{gap}THEN {body(depth - 1)} ELSE {body(depth - 1)}END IF"
            )
        if kind == 6:
            return f"FOR r IN SELECT {text}{gap}LOOP {body(depth - 1)}END LOOP"
        if kind == 7:
            return f"BEGIN{gap}{body(depth - 1)}EXCEPTION WHEN others THEN {body(0)}END"
        return f"CASE WHEN a = {text} THEN{gap}{body(depth - 1)}END CASE"

    source = _plpgsql(f"DECLARE v text;{choose.choice(gaps)}BEGIN {body(3)}END")
    assert _uses(source) == expected


# Time


def _check_time(source: str) -> None:
    # At this size, work that grows with the square of the length takes 9 to 60
    # seconds for the patterns that once did.
    started = time.perf_counter()
    _read(source)
    assert time.perf_counter() - started < 6


@pytest.mark.parametrize(
    "unit",
    ["a b ", '"a" ', "SELECT ", "f(", "#", "(", "SELECT f(1); ", "SELEC 1; "],
)
def test_long_sql_takes_linear_time(unit: str) -> None:
    _check_time(_sql("SELECT " + unit * (200_000 // len(unit))))


@pytest.mark.parametrize(
    ("unit", "after"),
    [
        (", a AS (SELECT * FROM a)", " SELECT 1"),
        (", b AS (WITH a AS (TABLE a) TABLE a)", " TABLE a"),
    ],
)
def test_many_ctes_take_linear_time(unit: str, after: str) -> None:
    _check_time(_sql("WITH a AS (SELECT 1)" + unit * (100_000 // len(unit)) + after))


@needs_plpgsql
@pytest.mark.parametrize(
    "unit",
    [
        *(
            "#",
            "# ",
            "(",
            "x := 1; ",
            "x := a b ",
            "IF a THEN ",
            "BEGIN ",
            "/* /* */ */",
        ),
        *("SELECT 1 INTO v; ", "INTO v, ", "EXECUTE 'TABLE t'; ", "DO 'BEGIN END'; "),
        *("$a", "''", "FOR r IN c(1) LOOP END LOOP; "),
    ],
)
def test_long_plpgsql_takes_linear_time(unit: str) -> None:
    text = unit * (100_000 // len(unit))
    _check_time(_plpgsql(f"BEGIN {text} END"))
    _check_time(_plpgsql(text))


def test_the_parser_works_after_a_long_text_with_an_error() -> None:
    long = _sql("SELECT f(1);" * 1000)
    source = _sql("SELECT a b c " * 1000) + _sql("SELECT g(1)") + long
    found = _read(source)
    assert [item.reason for item in found.unread] == ["body_syntax_error"]
    assert _listed(source, found) == ["call g"] + ["call f"] * 1000
