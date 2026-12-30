"""Boundary IR of PostgreSQL files: symbols, references and what was not read."""

from __future__ import annotations

import importlib.util
import itertools
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from chunker._internal.postgres import bodies, report
from chunker._internal.postgres.chunks import postgres_chunks
from chunker.boundary import adapter, extract_boundary_ir
from chunker.boundary.serialization import dumps_boundary_ir, parity_digest
from chunker.exceptions import NonRegularFileError
from chunker.symbol_graph import extract_symbol_graph

jsonschema = pytest.importorskip("jsonschema")

PACKAGE = "treesitter_chunker_plpgsql_grammar"
INSTALL = ". To read it, run: pip install 'treesitter-chunker[postgres]'"
SCHEMA = Path(adapter.__file__).with_name("boundary_ir.schema.json")
VALIDATOR = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text()))

needs_plpgsql = pytest.mark.skipif(
    importlib.util.find_spec(PACKAGE) is None,
    reason="the PL/pgSQL grammar package is not installed",
)
changes_open_file = pytest.mark.skipif(
    sys.platform == "win32",
    reason="Windows does not let an open file be replaced or deleted",
)


def _remove_plpgsql(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, PACKAGE, None)
    monkeypatch.setattr(bodies, "distributions", lambda **_: iter(()))


@pytest.fixture
def without_plpgsql(monkeypatch: pytest.MonkeyPatch) -> None:
    _remove_plpgsql(monkeypatch)


def _extract(root: Path, files: dict[str, str | bytes], **options: Any) -> Any:
    """Return the Boundary IR, after a check that a cache does not change it."""
    source = root / "src"
    source.mkdir(exist_ok=True)
    for name, text in files.items():
        data = text.encode() if isinstance(text, str) else text
        (source / name).write_bytes(data)
    plain = dumps_boundary_ir(extract_boundary_ir(source, "postgres", **options))
    for _ in range(2):
        cached = extract_boundary_ir(
            source, "postgres", incremental=True, cache_dir=root / "cache", **options
        )
        assert dumps_boundary_ir(cached) == plain
    ir = json.loads(plain)
    VALIDATOR.validate(ir)
    return ir


def _one(root: Path, sql: str | bytes, **options: Any) -> Any:
    return _extract(root, {"a.sql": sql}, **options)


def _unread(ir: Any, sql: str | bytes) -> list[tuple[str, str]]:
    """Return the reason and the text of each diagnostic, in file order."""
    source = sql.encode() if isinstance(sql, str) else sql
    (file,) = ir["files"]
    assert file["status"] == "parsed"
    assert file["diagnostics"] == sorted(item["id"] for item in ir["diagnostics"])
    found = []
    for item in ir["diagnostics"]:
        reason = item["details"]["reason"]
        assert (item["code"], item["severity"]) == ("boundary.sql_unread", "warning")
        assert (item["path"], item["stage"]) == ("a.sql", "parse")
        message = f"SQL was not read: {reason}"
        assert item["message"] == message + INSTALL * (reason == "grammar_missing")
        place = item["location"]
        text = source[place["byte_start"] : place["byte_end"]].decode(errors="replace")
        found.append((place["byte_start"], reason, text))
    return [(reason, text) for _, reason, text in sorted(found)]


def _nodes(ir: Any) -> list[Any]:
    return sorted(ir["nodes"], key=lambda node: node["span"]["byte_start"])


def _is_read(ir: Any) -> list[bool]:
    return [node["metadata"]["sql"]["references_read"] for node in _nodes(ir)]


def _edges(ir: Any) -> list[str]:
    edges = sorted(ir["edges"], key=lambda edge: edge["location"]["byte_start"])
    return [f"{edge['type']} {edge['reference']}" for edge in edges]


def _function(body: str = "SELECT 1 FROM t", after: str = "", args: str = "") -> str:
    return (
        f"CREATE FUNCTION f({args}) RETURNS int LANGUAGE sql AS $$ {body} $$ {after};"
    )


@pytest.mark.parametrize(
    ("statement", "edges"),
    [
        (
            'MERGE INTO "café".ledger AS l USING '
            "(SELECT load(entry) AS entry FROM queue) AS q ON l.id = q.entry\r\n"
            "WHEN MATCHED/**/THEN UPDATE SET amount = tally(q.entry)\r\n"
            "WHEN NOT MATCHED BY SOURCE AND expired(l.id) THEN DELETE\r\n"
            "WHEN NOT MATCHED BY TARGET THEN INSERT VALUES (seed(q.entry))\r\n"
            "RETURNING summarize(l.id)",
            [
                'writes "café".ledger',
                "calls load",
                "reads queue",
                "calls tally",
                "calls expired",
                "calls seed",
                "calls summarize",
            ],
        ),
        (
            "SELECT a.id=ANY/* match */(SELECT tidy(id) FROM pending), "
            "a.id <> ALL (WITH old AS (TABLE archived) TABLE old), "
            "a.id >= SOME (VALUES (minimum())), "
            "a.id = ANY (SELECT fetch_id() FROM retries)::int FROM active AS a",
            [
                "calls tidy",
                "reads pending",
                "reads archived",
                "calls minimum",
                "calls fetch_id",
                "reads retries",
                "reads active",
            ],
        ),
        (
            "SELECT check_result((SELECT NOT draft.ready OR "
            "live.ready=NOT draft.ready AND "
            "(SELECT count(*) FROM revisions AS r WHERE "
            "(r.a, r.b) = (live.a, live.b)) > 1 FROM pages AS live) IS TRUE)",
            ["calls check_result", "calls count", "reads revisions", "reads pages"],
        ),
        ("SELECT 1 FROM t WHERE id=ANY(SELECT x FROM u)", ["reads t", "reads u"]),
        ("SELECT 1 FROM t WHERE id=ANY (SELECT x FROM u)", ["reads t", "reads u"]),
        ("SELECT 1 FROM t WHERE id= ANY (SELECT x FROM u)", ["reads t", "reads u"]),
        ("SELECT 1 FROM t WHERE t.id=ANY (SELECT x FROM u)", ["reads t", "reads u"]),
        ("SELECT 1 FROM t WHERE id>=ANY(SELECT x FROM u)", ["reads t", "reads u"]),
    ],
    ids=[
        "merge",
        "quantified-subqueries",
        "row-comparison",
        "where-compact",
        "where-space-after-keyword",
        "where-space-after-operator",
        "where-qualified-column",
        "where-greater-equal",
    ],
)
@pytest.mark.parametrize("in_body", [False, pytest.param(True, marks=needs_plpgsql)])
def test_recovered_sql_keeps_statement_and_reference_spans(
    tmp_path: Path, statement: str, edges: list[str], in_body: bool
) -> None:
    if in_body:
        if statement.startswith("SELECT "):
            statement = "PERFORM " + statement.removeprefix("SELECT ")
        statement = f"DO $$ BEGIN {statement}; END $$"
    sql = "SELECT 'é';\r\n" + statement + ";\r\nSELECT 2;"
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == []
    assert _is_read(ir) == [False, in_body, False]
    assert _edges(ir) == (edges if in_body else [])
    for edge in ir["edges"]:
        location = edge["location"]
        assert (
            sql.encode()[location["byte_start"] : location["byte_end"]].decode()
            == edge["reference"]
        )
    for node, chunk, expected in zip(
        _nodes(ir),
        postgres_chunks(sql.encode()),
        ["SELECT 'é'", statement, "SELECT 2"],
        strict=True,
    ):
        assert chunk.content == expected
        assert node["span"]["byte_start"] == chunk.byte_start
        assert node["span"]["byte_end"] == chunk.byte_end


@pytest.mark.parametrize(
    "statement",
    [
        "MERGE INTO t USING u ON true WHEN MATCHED THEN INSERT VALUES (1)",
        "MERGE INTO t USING u ON true WHEN NOT MATCHED THEN DELETE",
        "SELECT a ANY (SELECT b FROM u)",
        "SELECT a = ANY (SELECT FROM)",
        "SELECT a = NOT b.ready AND OR c",
        "SELECT a = NOT SELECT AND c",
    ],
)
@pytest.mark.parametrize("in_body", [False, pytest.param(True, marks=needs_plpgsql)])
def test_recovery_keeps_syntax_errors(
    tmp_path: Path, statement: str, in_body: bool
) -> None:
    if in_body:
        if statement.startswith("SELECT "):
            statement = "PERFORM " + statement.removeprefix("SELECT ")
        statement = f"DO $$ BEGIN {statement}; PERFORM still_read(); END $$"
    sql = statement + ";"
    ir = _one(tmp_path, sql)
    reason = "embedded_sql_error" if in_body else "syntax_error"
    assert reason in {kind for kind, _ in _unread(ir, sql)}
    assert _edges(ir) == (["calls still_read"] if in_body else [])


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT = ANY (SELECT b FROM u);",
        "SELECT a BETWEEN b = ANY (SELECT c FROM u) AND d;",
        "SELECT a BETWEEN b = ANY (SELECT c FROM u) + 2 AND d;",
    ],
)
def test_file_repair_requires_a_binary_quantified_predicate(
    tmp_path: Path, sql: str
) -> None:
    assert {reason for reason, _ in _unread(_one(tmp_path, sql), sql)} == {
        "syntax_error"
    }


@pytest.mark.parametrize(
    "statement",
    [
        "SET x = NOT y",
        "ALTER SYSTEM SET x = NOT y",
        "EXPLAIN (ANALYZE = NOT x) SELECT 1",
    ],
)
@pytest.mark.parametrize("in_body", [False, pytest.param(True, marks=needs_plpgsql)])
def test_not_in_a_statement_option_has_a_syntax_diagnostic(
    tmp_path: Path, statement: str, in_body: bool
) -> None:
    sql = (
        f"DO $$ BEGIN {statement}; PERFORM after_option(); END $$;"
        if in_body
        else statement + ";"
    )
    assert isinstance(postgres_chunks(sql.encode()), list)
    expected = "embedded_sql_error" if in_body else "syntax_error"
    assert {
        item["reason"] for item in report.postgres_report(sql.encode())["unread"]
    } == {expected}
    ir = _one(tmp_path, sql)
    assert {reason for reason, _ in _unread(ir, sql)} == {expected}
    assert _edges(ir) == (["calls after_option"] if in_body else [])


@pytest.mark.parametrize(
    ("statement", "known_spelling"),
    [
        (
            "SELECT x=ANY(SELECT amount FROM)",
            "SELECT x OPERATOR(=) ANY(SELECT amount FROM)",
        ),
        (
            "MERGE INTO t USING u ON true WHEN MATCHED/**/THEN UPDATE SET",
            "MERGE INTO t USING u ON true WHEN MATCHED AND true THEN UPDATE SET",
        ),
        (
            "SELECT a=NOT b AND (",
            "SELECT a=(NOT b) AND (",
        ),
    ],
)
@pytest.mark.parametrize("in_body", [False, True])
def test_repair_keeps_errors_in_the_known_spelling(
    tmp_path: Path, statement: str, known_spelling: str, in_body: bool
) -> None:
    for code in (statement, known_spelling):
        sql = _function(code) if in_body else code + ";"
        expected = "body_syntax_error" if in_body else "syntax_error"
        assert expected in {reason for reason, _ in _unread(_one(tmp_path, sql), sql)}


@needs_plpgsql
def test_recovery_leaves_merge_like_names_and_literal_text_alone(
    tmp_path: Path,
) -> None:
    sql = """DO $body$
    BEGIN
      MERGE INTO t USING u ON CASE WHEN matched THEN ready ELSE false END
      WHEN MATCHED THEN UPDATE SET value =
        publish(E'when matched then', $content$= ANY (SELECT missing())$content$,
                "when matched then", "x = not x");
    END;
    $body$;
    """
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == []
    assert _edges(ir) == ["writes t", "reads u", "calls publish"]


# Records

SHOP = """\\set ON_ERROR_STOP on
CREATE TABLE app.orders (id integer PRIMARY KEY, total numeric);
CREATE FUNCTION app."Close.It"(p_id integer, OUT done bool) RETURNS bool
LANGUAGE sql AS $$
  INSERT INTO app."order.log" SELECT id, id FROM app.orders a, app.orders b;
  SELECT app.notify(p_id);
$$;
CREATE TRIGGER closed AFTER UPDATE ON app.orders
FOR EACH ROW EXECUTE FUNCTION app.on_close();
GRANT SELECT ON app.orders TO reader;
CREATE INDEX ON app.orders (total);
"""


def test_symbols_are_nodes_with_the_fields_of_the_file(tmp_path: Path) -> None:
    ir = _one(tmp_path, SHOP)
    nodes = _nodes(ir)
    assert [(node["kind"], node["symbol"]) for node in nodes] == [
        ("table", "orders"),
        ("function", '"Close.It"'),
        ("trigger", "closed"),
        ("statement", None),
        ("index", None),
    ]
    empty = dict.fromkeys(
        ("schema", "name", "name_span", "return_type", "language", "table", "function")
    )
    sql = nodes[1]["metadata"]["sql"]
    start = SHOP.index('"Close.It"')
    assert sql == {
        **empty,
        "schema": "app",
        "name": '"Close.It"',
        "name_span": [start, start + 10],
        "argument_types": ["integer"],
        "return_type": "bool",
        "language": "sql",
        "references_read": True,
    }
    trigger = nodes[2]["metadata"]["sql"]
    assert (trigger["table"], trigger["function"]) == ("app.orders", "app.on_close")
    assert nodes[3]["metadata"]["sql"] == {"references_read": False}
    assert nodes[4]["metadata"]["sql"] == {
        **empty,
        "table": "app.orders",
        "argument_types": [],
        "references_read": False,
    }
    assert nodes[1]["qualified_name"] == 'app."Close.It"(integer)'
    assert ir["schema_version"] == "3.0"
    assert ir["diagnostics"] == ir["files"][0]["diagnostics"] == []


def test_references_are_unresolved_edges_with_their_place(tmp_path: Path) -> None:
    ir = _one(tmp_path, SHOP)
    assert _edges(ir) == [
        'writes app."order.log"',
        "reads app.orders",
        "reads app.orders",
        "calls app.notify",
    ]
    owner = _nodes(ir)[1]
    assert sorted(owner["relationships"]) == sorted(edge["id"] for edge in ir["edges"])
    # The two reads are on one line, and still are two edges.
    assert len({edge["id"] for edge in ir["edges"]}) == 4
    for edge in ir["edges"]:
        place = edge["location"]
        text = SHOP[place["byte_start"] : place["byte_end"]]
        assert edge["reference"] == edge["target"] == text
        assert SHOP.count("\n", 0, place["byte_start"]) + 1 == place["start_line"]
        assert place["end_line"] == place["start_line"]
        assert (edge["resolution"], edge["candidates"]) == ("unresolved", [])
        assert edge["source"] == owner["id"]
        assert edge["provenance"] == {
            "resolver": "extract_symbol_graph",
            "source": "syntax",
            "resolution_mode": "strict",
            "enforcement_grade": "strict",
        }
    (write,) = (edge for edge in ir["edges"] if edge["type"] == "writes")
    # The name has a dot of its own.
    assert write["metadata"] == {
        "file": "a.sql",
        "is_internal": False,
        "sql": {"schema": "app", "name": '"order.log"', "named_only": False},
    }


@needs_plpgsql
def test_dynamic_sql_is_an_edge_with_the_expression(tmp_path: Path) -> None:
    sql = "DO $$ BEGIN EXECUTE 'DROP TABLE ' || name; DELETE FROM t; END $$;"
    ir = _one(tmp_path, sql, resolution_mode="permissive")
    assert _edges(ir) == ["executes 'DROP TABLE ' || name", "writes t"]
    (dynamic,) = (edge for edge in ir["edges"] if edge["type"] == "executes")
    assert "sql" not in dynamic["metadata"]
    assert "enforcement_grade" not in dynamic["provenance"]
    assert _is_read(ir) == [True]
    assert [node["kind"] for node in ir["nodes"]] == ["do_statement"]
    assert ir["diagnostics"] == []


def _named_only(ir: Any) -> list[str]:
    """Return the edges in file order, with a "~" where the name is only named."""
    edges = sorted(ir["edges"], key=lambda edge: edge["location"]["byte_start"])
    marks = {True: "~", False: ""}
    return [
        f"{marks[edge['metadata']['sql']['named_only']]}{edge['type']} "
        f"{edge['reference']}"
        for edge in edges
    ]


@needs_plpgsql
def test_an_edge_tells_if_the_statement_only_names_the_function(tmp_path: Path) -> None:
    sql = (
        "do $$ begin revoke all on function a.f(int) from public; "
        "comment on function a.g(int) is null; drop function a.h(int); "
        "perform a.k(1); end $$;"
    )
    ir = _one(tmp_path, sql)
    assert _named_only(ir) == ["~calls a.f", "~calls a.g", "~calls a.h", "calls a.k"]


@pytest.mark.parametrize(
    "routine",
    [
        "CREATE FUNCTION x() RETURNS void LANGUAGE sql AS $body${}$body$;",
        pytest.param("DO $body$BEGIN {} END$body$;", marks=needs_plpgsql),
    ],
    ids=["sql", "plpgsql"],
)
def test_an_edge_tells_if_the_statement_only_names_the_object(
    tmp_path: Path, routine: str
) -> None:
    body = """
        GRANT SELECT ON a TO x; COMMENT ON TABLE b IS 'x'; LOCK c; TRUNCATE d;
        ALTER TABLE e ADD g int DEFAULT f(1); CREATE INDEX ON h (i(1));
        CREATE VIEW j AS SELECT k(1) FROM l; COPY m FROM '/x'; TABLE c; DROP TABLE c;
        CREATE TRIGGER n AFTER INSERT ON o EXECUTE FUNCTION p();
        REFRESH MATERIALIZED VIEW q; INSERT INTO c SELECT r(1) FROM s;
    """
    assert _named_only(_one(tmp_path, routine.format(body))) == [
        *("~writes a", "~writes b", "~writes c", "writes d"),
        *("~writes e", "calls f", "~writes h", "calls i"),
        *("~writes j", "~calls k", "~reads l", "writes m", "reads c", "~writes c"),
        *("~writes o", "~calls p"),
        *("writes q", "writes c", "calls r", "reads s"),
    ]


def test_definitions_that_repeat_keep_their_own_references(tmp_path: Path) -> None:
    sql = "\n".join(
        (
            _function("SELECT 1 FROM a"),
            _function("SELECT 1 FROM b", "SUPPORT s"),
            _function("SELEC 1"),
        )
    )
    ir = _extract(tmp_path, {"a.sql": sql, "b.sql": _function("SELECT 1 FROM c")})
    ids = {node["id"]: node for node in ir["nodes"]}
    assert len(ids) == 4
    owners = {edge["reference"]: ids[edge["source"]] for edge in ir["edges"]}
    assert [owners[name]["path"] for name in "abc"] == ["a.sql", "a.sql", "b.sql"]
    first, second, third = _nodes(
        {"nodes": [n for n in ids.values() if n["path"] == "a.sql"]}
    )
    assert (owners["a"], owners["b"]) == (first, second)
    assert [node["id"][-2:] for node in (second, third)] == ["#1", "#2"]
    assert _is_read({"nodes": [first, second, third]}) == [True, False, False]
    (diagnostic,) = ir["diagnostics"]
    assert diagnostic["details"]["owner"] == third["id"]


def test_what_is_not_sql_is_listed_apart(tmp_path: Path) -> None:
    sql = (
        "\\i other.sql\nSELECT :v, :'w';\nCOPY t FROM stdin;\n1\n2\n\\.\n"
        "SELECT 1 \\gset p_\n"
    )
    ir = _one(tmp_path, sql)
    (file,) = ir["files"]
    assert ir["diagnostics"] == file["diagnostics"] == []
    spans = file["skipped_spans"]
    assert [
        (span["kind"], span.get("command"), sql[span["byte_start"] : span["byte_end"]])
        for span in spans
    ] == [
        ("command", "i", "\\i other.sql"),
        ("variable", None, ":v"),
        ("variable", None, ":'w'"),
        ("copy_data", None, "1\n2\n\\."),
        ("command", "gset", "\\gset p_"),
    ]
    assert [(span["start_line"], span["end_line"]) for span in spans] == [
        *((1, 1), (2, 2), (2, 2), (4, 6), (7, 7)),
    ]


def test_a_place_ends_on_the_line_of_its_last_byte(tmp_path: Path) -> None:
    ir = _one(tmp_path, _function("\nSELEC 1\n").replace(" $$ ;", "$$;"))
    (diagnostic,) = ir["diagnostics"]
    place = diagnostic["location"]
    assert (place["start_line"], place["end_line"]) == (1, 2)


# Files that were not read in full


@pytest.mark.parametrize(
    ("sql", "unread"),
    [
        # Bodies
        (_function("SELEC 1"), [("body_syntax_error", " SELEC 1 ")]),
        (
            _function().replace("LANGUAGE sql", "LANGUAGE c"),
            [("unsupported_language", " SELECT 1 FROM t ")],
        ),
        (
            _function().replace("LANGUAGE sql", ""),
            [("unsupported_language", " SELECT 1 FROM t ")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS E'SELECT \\x31';",
            [("inexact_offsets", "SELECT \\x31")],
        ),
        ("DO LANGUAGE x 'y';", [("unsupported_language", "y")]),
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql;",
            [("body_missing", "CREATE FUNCTION f() RETURNS int LANGUAGE sql")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql\n\\i body.sql\n;",
            [("body_missing", "CREATE FUNCTION f() RETURNS int LANGUAGE sql")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT :v; END;",
            [("body_syntax_error", ":v")],
        ),
        # Statements
        ("SELECT 1;\nPRAGMA x;", [("syntax_error", "PRAGMA x")]),
        ("CREATE TABLE a (b int", [("syntax_error", "")]),
        ("SELECT 1 /* x", [("syntax_error", "/* x")]),
        ("SELECT 'x", [("syntax_error", "'x")]),
        (
            "SELECT 1\n\\if :x\n, 2;\n\\else\n, 3;\n\\endif\n",
            [("syntax_error", ", 3;")],
        ),
        (
            "CREATE SCHEMA s CREATE TABLE t () CREATE SEQUENCE q;",
            [
                (
                    "schema_elements",
                    "CREATE SCHEMA s CREATE TABLE t () CREATE SEQUENCE q",
                )
            ],
        ),
        (_function().encode() + b"-- caf\xe9\n", [("invalid_utf8", "\ufffd")]),
        # psql
        ("SELECT 'DROP TABLE x' \\gexec\n", [("psql_gexec", "\\gexec")]),
        ("CREATE TABLE :s.t ();", [("psql_variable", ":s")]),
        ('CREATE TABLE s.:"t" ();', [("psql_variable", ':"t"')]),
        ("CREATE TABLE t_:n ();", [("psql_variable", ":n")]),
        ("CREATE TABLE t (:c int);", [("psql_variable", ":c")]),
        ("CREATE TABLE t (c :ty);", [("psql_variable", ":ty")]),
        ("SELECT 1 FROM :t;", [("psql_variable", ":t")]),
        ("SELECT :f(1);", [("psql_variable", ":f")]),
        ('SELECT :"c";', [("psql_variable", ':"c"')]),
        ("SELECT :t.a, a.:c;", [("psql_variable", ":t"), ("psql_variable", ":c")]),
        ("UPDATE t SET :c = 1;", [("psql_variable", ":c")]),
        ("INSERT INTO t (:c) VALUES (1);", [("psql_variable", ":c")]),
        ("SELECT 1 FROM t ORDER BY :c;", [("psql_variable", ":c")]),
        ("SELECT 1 FROM t GROUP BY a, :c;", [("psql_variable", ":c")]),
        ("SELECT DISTINCT ON (:c) 1;", [("psql_variable", ":c")]),
        ("SELECT f() OVER (PARTITION BY :c);", [("psql_variable", ":c")]),
        (":prefix SELECT 1;", [("psql_variable", ":prefix")]),
        (":statement;", [("psql_variable", ":statement")]),
        ("CALL :p(:v);", [("psql_variable", ":p")]),
        ("GRANT SELECT ON t TO :r;", [("psql_variable", ":r")]),
        # Read as SQL, but psql can know a variable with this name.
        ("SELECT a[1:n], a[:n];", [("psql_variable", ":n"), ("psql_variable", ":n")]),
        ("CREATE FUNCTION f() RETURNS int RETURN a[:c()];", [("psql_variable", ":c")]),
        (
            'CREATE FUNCTION f() RETURNS int RETURN a[:"c"()];',
            [("psql_variable", ':"c"')],
        ),
        (
            "CREATE FUNCTION f() RETURNS json RETURN JSON_OBJECT('k':c());",
            [("psql_variable", ":c")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT a[1:2]; END;",
            [("psql_variable", ":2")],
        ),
        # More than one body
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1' RETURN g();",
            [("syntax_error", "g()")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1', 'SELECT g()';",
            [("syntax_error", "'SELECT g()'")],
        ),
        (
            "CREATE FUNCTION f() RETURNS int LANGUAGE c AS 'lib', 'symbol';",
            [("unsupported_language", "lib")],
        ),
    ],
)
def test_each_way_to_be_incomplete_is_a_diagnostic(
    tmp_path: Path, sql: str | bytes, unread: list[tuple[str, str]]
) -> None:
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == unread
    assert not any(_is_read(ir))


@pytest.mark.parametrize(
    "sql",
    [
        "",
        " \n\n",
        "-- a comment\n/* another /* one */ */",
        "\ufeffSELECT 1;",
        "\\set x 1\n\\echo 'PRAGMA'\n",
        "SELECT :v, :v::int, :'v', -:v, x[1: n] FROM t WHERE a IN (:v, 1);",
        "INSERT INTO t VALUES (:a, f(:b), :{?c});",
        "SET a.b = :v; SET TIME ZONE :v; SELECT 1 LIMIT :n OFFSET :m;",
        "COMMENT ON TABLE t IS :v; ALTER ROLE r PASSWORD :v;",
    ],
)
def test_a_file_that_was_read_in_full_has_no_diagnostic(
    tmp_path: Path, sql: str
) -> None:
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == []


def test_a_body_that_needs_a_missing_package_is_a_diagnostic(
    tmp_path: Path, without_plpgsql: None
) -> None:
    sql = "DO $$ BEGIN DELETE FROM t; END $$; DO LANGUAGE sql 'x'; " + _function()
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql)[0] == ("grammar_missing", " BEGIN DELETE FROM t; END ")
    assert _is_read(ir) == [False, False, True]
    assert "plpgsql=missing:" in ir["run"]["grammars"]["postgres"]
    (missing,) = (
        item
        for item in ir["diagnostics"]
        if item["details"]["reason"] == "grammar_missing"
    )
    assert missing["details"] == {
        "reason": "grammar_missing",
        "language": "plpgsql",
        "owner": _nodes(ir)[0]["id"],
    }


# references_read


@pytest.mark.parametrize(
    "sql",
    [
        _function(),
        _function(after="IMMUTABLE STRICT COST 5 SECURITY DEFINER PARALLEL SAFE"),
        _function(after="SET search_path = a, b SET x TO DEFAULT LEAKPROOF WINDOW"),
        _function(args="a int, b s.t%TYPE, OUT c int"),
        _function(args="a int = 1, b text DEFAULT 'x', c bool DEFAULT TRUE"),
        _function(args="a text DEFAULT NULL::text, b jsonb = '{}'::jsonb::text"),
        _function(args="a interval DEFAULT interval '1 day', b date = date 'today'"),
        _function(args="a numeric(9, 2) = 1::numeric(9, 2), b s.geometry(Point, 4326)"),
        _function(args="a text = 'x'::varchar(9)::text[], b bit(3) = s.t(1) 'x'"),
        "CREATE PROCEDURE p() LANGUAGE sql AS 'SELECT f(''a'')';",
        "CREATE FUNCTION f() RETURNS TABLE (a numeric(9)) RETURN 1;",
        "CREATE FUNCTION f() RETURNS int RETURN g(1);",
        "CREATE FUNCTION f() RETURNS int BEGIN ATOMIC SELECT 1 FROM t; END;",
        "\\i a.sql\n" + _function() + "\n\\i b.sql\n",
        "SELECT 1;" + _function() + "SELECT 2;",
        ":v; SELECT :v;" + _function() + ":v;",
        ":v \\;" + _function(),
        "\\if x\n:v;\n\\else\nSELECT 1;\n\\endif\n" + _function(),
    ],
)
def test_references_read_is_true_if_the_body_is_all_that_can_use_something(
    tmp_path: Path, sql: str
) -> None:
    ir = _one(tmp_path, sql)
    read = [
        node["metadata"]["sql"]["references_read"]
        for node in ir["nodes"]
        if node["kind"] in ("function", "procedure")
    ]
    assert read == [True]


@pytest.mark.parametrize(
    "sql",
    [
        _function(args="a int DEFAULT g()"),
        _function(args="a int, b int = 1, c int = 1 + g(2)"),
        _function(args="a int DEFAULT g()::int"),
        _function(args="a int[] DEFAULT ARRAY[g()]"),
        _function(args="a int DEFAULT (SELECT 1)"),
        _function(args="a text DEFAULT current_user"),
        _function(args="a int DEFAULT :v"),
        _function(args="a int, b int DEFAULT a"),
        # Not valid, but the grammar takes a call there.
        _function(args="a int DEFAULT 1::numeric(g())"),
        _function(args="a int DEFAULT 1::numeric(2, 1 + 1)"),
        _function(args="a int DEFAULT 1::numeric((SELECT 1))::int"),
        _function(args="a int DEFAULT t(g()) 'x'"),
        _function(args="a int, b numeric(g())"),
        _function().replace("RETURNS int", "RETURNS numeric(g())"),
        _function().replace("RETURNS int", "RETURNS TABLE (a numeric(g()))"),
        _function(after="SUPPORT s.g"),
        _function(after="TRANSFORM FOR TYPE t"),
        _function(after="COST :c"),
        _function(after="GARBAGE"),
        _function(after="\n\\i options.sql\n"),
        _function().replace("AS", "\n\\i options.sql\nAS"),
        ":v " + _function(),
        "SELECT 1; :v /* ; */ " + _function(),
        "\\if x\n:v\n\\endif\n" + _function(),
        "\\if x\n:v\n\\else\nSELECT 1;\n\\endif\n" + _function(),
        "\\if x\nSELECT 1;\n\\elif y\n:v\n\\else\nSELECT 1;\n\\endif\n" + _function(),
        "SELECT 0;\n\\if x\n\\if y\n:v\n\\endif\n\\else\n;\n\\endif\n" + _function(),
        "SELECT ( " + _function(),
        "CREATE VIEW v AS SELECT 1 FROM t;",
        "CREATE TABLE t (a int);",
        "CREATE TABLE t (a int DEFAULT f(), b int REFERENCES u);",
        "CREATE TRIGGER t BEFORE INSERT ON a FOR EACH ROW EXECUTE FUNCTION f();",
        "CREATE POLICY p ON t USING (f());",
        "INSERT INTO t SELECT f();",
        "CREATE AGGREGATE a (int) (SFUNC = f, STYPE = int);",
    ],
)
def test_references_read_is_false_if_anything_else_can(
    tmp_path: Path, sql: str
) -> None:
    ir = _one(tmp_path, sql)
    assert ir["nodes"]
    assert not any(_is_read(ir))


@needs_plpgsql
def test_a_statement_in_a_body_can_use_things_outside_its_own(tmp_path: Path) -> None:
    body = _function(args="a int DEFAULT g()")
    ir = _one(tmp_path, f"DO $x$ BEGIN {body} END $x$;")
    assert _edges(ir) == ["calls g", "reads t"]
    assert _is_read(ir) == [True]


@needs_plpgsql
@pytest.mark.parametrize(
    "clauses",
    [
        "AS 'SELECT 1', 'SELECT g()'",
        "AS 'SELECT g()' RETURN 1",
    ],
)
def test_a_routine_with_two_bodies_in_a_body_is_not_read(
    tmp_path: Path, clauses: str
) -> None:
    routine = f"CREATE FUNCTION f() RETURNS int LANGUAGE sql {clauses}"
    sql = f"DO $x$ BEGIN {routine}; END $x$;"
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == [("embedded_sql_error", routine)]
    assert _is_read(ir) == [False]


@pytest.mark.parametrize(
    ("script", "place"),
    [
        # psql never sends a COPY after \q.
        ("\\if x\n\\q\n\\copy t FROM stdin\n\\else\n\\i a.sql\n\\endif\n", None),
        ("\\if x\n\\q\nCOPY t FROM stdin;\n\\endif\n\\i a.sql\n", "COPY t FROM stdin;"),
        # The data is all in one branch.
        ("\\if x\nCOPY t FROM stdin;\n\\\\endif\n\\.\n\\endif\n\\i a.sql\n", None),
        # If psql sends the COPY, the rest of the file is data.
        ("\\if x\nCOPY t FROM stdin;\n\\else\n\\i a.sql\n\\endif\n", "\\else"),
        ("\\if x\n\\copy t FROM stdin\n1\n\\endif\n\\i a.sql\n", "\\endif"),
        ("\\if x\nCOPY t FROM stdin; \\endif\n\\i a.sql\n", "\\endif"),
        (
            "\\if x\nCOPY t FROM stdin;\n\\if y\n\\elif z\n\\endif\n\\elif z\n"
            "\\i a.sql\n\\endif\n",
            "\\if",
        ),
        (
            "\\if x\nCOPY t FROM stdin;\n\\if y\n\\.\n\\endif\n\\else\n"
            "\\i a.sql\n\\endif\n",
            "\\if",
        ),
        ("\\if x\nCOPY t FROM stdin\n\\endif\n;\n\\i a.sql\n", ";"),
        ("\\if x\nCOPY t FROM stdin\\;\n\\endif\nSELECT 1 \\g\n\\i a.sql\n", "\\g"),
        ("\\if x\nCOPY t FROM stdin;\n1\n\\.\n\\endif\n\\g\n\\i a.sql\n", "\\g"),
        (
            "\\if x\nCOPY t FROM stdin;\n1\n\\.\n\\else\nSELECT 1;\n\\endif\n\\g\n"
            "\\i a.sql\n",
            "\\g",
        ),
        # A command in a skipped branch does not change what \g sends again.
        (
            "COPY t FROM stdin;\n\\.\n\\if x\n\\echo a\n\\endif\n\\g\n\\.\n\\i a.sql\n",
            None,
        ),
        (
            "COPY t FROM stdin;\n\\.\n\\if x\nSELECT 1;\n\\endif\n\\g\n\\i a.sql\n",
            "\\g",
        ),
        # A branch can drop the COPY, or the text before it.
        ("COPY t FROM stdin\n\\if x\n\\r\n\\endif\n;\n\\i a.sql\n", ";"),
        ("COPY t FROM stdin\n\\if x\n\\r\n\\endif\n\\g\n\\i a.sql\n", "\\g"),
        ("SELECT 1\n\\if x\n\\r\n\\endif\nCOPY t FROM stdin;\n\\i a.sql\n", ";"),
        # Without the branch this is one text, which the server refuses.
        (
            "COPY t FROM stdin\n\\if x\n\\r\n\\q\n\\endif\nCOPY t FROM stdin;\n"
            "\\i a.sql\n",
            ";",
        ),
        # Without the branch the bracket stays open, and psql sends nothing.
        ("SELECT (1\n\\if x\n)\n\\endif\n;\n\\i a.sql\n", "\\endif"),
        ("COPY t\n\\if x\n\\q\n\\endif\nFROM stdin;\n\\.\n\\i a.sql\n", None),
        # psql skips the second COPY, but not the \endif on its line.
        (
            "COPY t FROM stdin; \\if x \\\\ COPY t FROM stdin; \\endif\n\\.\n"
            "\\i a.sql\n",
            "\\endif",
        ),
        # In a skipped branch too, a comment or quote has no commands.
        (
            "\\if x\nCOPY t FROM stdin; -- \\endif\n\\i fake.sql\n\\.\n\\endif\n"
            "\\i a.sql\n",
            None,
        ),
        (
            "\\if x\nCOPY t FROM stdin;\n/* \\else */ ' \\else ' $a$ \\else $a$\n\\.\n"
            "\\endif\n\\i a.sql\n",
            None,
        ),
        # The quote in the data of the first COPY ends in that of the second.
        (
            "\\if x\nCOPY t FROM stdin;\nit's\n\\.\nCOPY t FROM stdin;\n'; \\endif\n"
            "\\i a.sql\n\\.\n\\endif\n",
            "\\endif",
        ),
    ],
)
def test_copy_data_does_not_hide_what_another_branch_runs(
    tmp_path: Path, script: str, place: str | None
) -> None:
    sql = script + _function("SELECT g()")
    ir = _one(tmp_path, sql)
    (record,) = ir["files"]
    assert "i" in [span.get("command") for span in record["skipped_spans"]]
    assert "function" in [node["kind"] for node in ir["nodes"]]
    assert [edge["type"] for edge in ir["edges"]] == ["calls"]
    assert _unread(ir, sql) == ([("syntax_error", place)] if place else [])


def test_nothing_after_a_place_that_depends_on_a_branch_is_read_in_full(
    tmp_path: Path,
) -> None:
    # If psql sends the COPY, it runs the second function, and not the first.
    hidden = (
        "\\.\nCREATE FUNCTION f() RETURNS int LANGUAGE sql AS $b$ SELECT g() $b$;\n-- "
    )
    copy = "COPY t FROM stdin\n\\if x\nWITH (FORMAT csv)\n\\endif\n;\nSELECT 1;\n"
    sql = _function() + copy + _function(f"SELECT 1 /*\n{hidden}*/")
    ir = _one(tmp_path, sql)
    assert _unread(ir, sql) == [("syntax_error", ";")]
    functions = [node for node in _nodes(ir) if node["kind"] == "function"]
    read = [node["metadata"]["sql"]["references_read"] for node in functions]
    assert read == [True, False]


@pytest.mark.parametrize(
    "script",
    [
        "\\if x\nCOPY t\n\\endif\n",
        "SELECT 1\n\\if x\n\\r\n\\endif\nCOPY t ",
        "COPY t FROM stdin\\;\n\\if x\n\\r\n\\else\n\\endif\nSELECT 1 ",
    ],
)
def test_copy_data_after_a_branch_is_reported(tmp_path: Path, script: str) -> None:
    # In each, another branch makes this text no COPY. Then psql runs the rest.
    sql = f"{script}FROM stdin;\n1\n\\.\n" + _function()
    ir = _one(tmp_path, sql)
    assert ("syntax_error", ";") in _unread(ir, sql)


def test_routines_with_two_bodies_in_each_other_are_parsed_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    routine = "CREATE FUNCTION f() RETURNS int LANGUAGE sql AS 'SELECT 1' BEGIN ATOMIC "
    sql = _function(routine * 30 + "SELECT g();" + " END;" * 30)
    prepared = []
    prepare = bodies.prepare_sql

    def count(source: bytes, **options: Any) -> Any:
        prepared.append(len(source))
        return prepare(source, **options)

    monkeypatch.setattr(bodies, "prepare_sql", count)
    result = report.postgres_report(sql.encode())
    assert sum(prepared) < 2 * len(sql)
    assert len(result["unread"]) == 30


def test_a_statement_in_a_syntax_error_is_not_read(tmp_path: Path) -> None:
    sql = "FOO (SELECT 1);\nCREATE TABLE a ();\nFOO x;\n" + _function(after="(")
    ir = _one(tmp_path, sql)
    assert not any(_is_read(ir))
    assert {reason for reason, _ in _unread(ir, sql)} == {"syntax_error"}


# Errors in the reader


def _fail_on(monkeypatch: pytest.MonkeyPatch, bad: bytes) -> list[bool]:
    """Make the reader of bodies raise for a file, until the list is empty."""
    failing = [True]
    read = report.read_references

    def fail(prepared: Any, structure: Any) -> Any:
        if failing and bad in prepared.source:
            raise RecursionError("too deep")
        return read(prepared, structure)

    monkeypatch.setattr(report, "read_references", fail)
    return failing


def test_an_error_in_the_reader_stays_with_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    failing = _fail_on(monkeypatch, b"bad")
    files = {"a.sql": _function(), "b.sql": _function("SELECT 1 FROM bad")}
    ir = _extract(tmp_path, files)
    (diagnostic,) = ir["diagnostics"]
    assert (diagnostic["path"], diagnostic["location"]) == ("b.sql", None)
    assert diagnostic["details"] == {
        "reason": "reader_failed",
        "exception": "RecursionError",
    }
    assert [
        (file["path"], file["status"], file["diagnostics"]) for file in ir["files"]
    ] == [("a.sql", "parsed", []), ("b.sql", "parsed", [diagnostic["id"]])]
    assert {
        node["path"]: node["metadata"]["sql"]["references_read"] for node in ir["nodes"]
    } == {"a.sql": True, "b.sql": False}
    assert _edges(ir) == ["reads t"]

    # The cache does not keep the error.
    failing.clear()
    assert {*_edges(_extract(tmp_path, files))} == {"reads t", "reads bad"}


@pytest.mark.parametrize("incremental", [False, True])
def test_fail_fast_raises_the_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    _fail_on(monkeypatch, b"bad")
    path = tmp_path / "a.sql"
    path.write_text(_function("SELECT 1 FROM bad"))
    with pytest.raises(RecursionError):
        extract_boundary_ir(
            path,
            "postgres",
            fail_fast=True,
            incremental=incremental,
            cache_dir=tmp_path / "cache",
        )


def _after_open(monkeypatch: pytest.MonkeyPatch, act: Any) -> None:
    """Call `act` with the path when a `.sql` file was opened, but not yet read."""
    real_open = Path.open

    def open_file(self: Path, mode: str = "r", *args: Any, **options: Any) -> Any:
        file = real_open(self, mode, *args, **options)
        if self.suffix == ".sql" and "r" in mode:
            act(self)
        return file

    monkeypatch.setattr(Path, "open", open_file)


@changes_open_file
@pytest.mark.parametrize("incremental", [False, True])
def test_a_file_that_changes_gives_the_result_of_one_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    texts = [_function(f"SELECT 1 FROM t{number}").encode() for number in range(9)]
    old = tmp_path / "old"

    def write(path: Path) -> None:
        # A new file with this name. Who has the old one open still reads that.
        if path.exists():
            path.replace(old)
        path.write_bytes(texts.pop(0))

    def extract() -> Any:
        ir = extract_boundary_ir(
            source, "postgres", incremental=incremental, cache_dir=tmp_path / "cache"
        )
        assert ir["diagnostics"] == []
        return _edges(ir), ir["files"][0]["content_hash"]

    first = adapter._content_hash(texts[0])
    write(source / "a.sql")
    with monkeypatch.context() as patch:
        _after_open(patch, write)
        assert extract() == (["reads t0"], first)
    # The cache has the record of the first text, not of a later one.
    now = (source / "a.sql").read_bytes()
    table = now.decode().split()[-3]
    assert table != "t0"
    assert extract() == ([f"reads {table}"], adapter._content_hash(now))


@changes_open_file
@pytest.mark.parametrize("incremental", [False, True])
def test_a_file_that_is_deleted_after_it_was_opened_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, incremental: bool
) -> None:
    source = tmp_path / "src"
    source.mkdir()
    (source / "a.sql").write_text(_function())
    _after_open(monkeypatch, Path.unlink)
    ir = extract_boundary_ir(
        source, "postgres", incremental=incremental, cache_dir=tmp_path / "cache"
    )
    assert (_edges(ir), ir["diagnostics"]) == (["reads t"], [])


def test_a_file_that_cannot_be_read_is_an_error_of_that_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: Path) -> None:
        if path.name == "a.sql":
            raise PermissionError(13, "Permission denied")

    files = {"a.sql": _function(), "b.sql": _function("SELECT 1 FROM u")}
    with monkeypatch.context() as patch:
        _after_open(patch, refuse)
        ir = _extract(tmp_path, files)
        (diagnostic,) = ir["diagnostics"]
        assert (diagnostic["code"], diagnostic["path"]) == (
            "boundary.parse_error",
            "a.sql",
        )
        assert [(file["status"], file["content_hash"]) for file in ir["files"]] == [
            ("error", ""),
            ("parsed", adapter._content_hash(files["b.sql"].encode())),
        ]
        assert _edges(ir) == ["reads u"]
        assert ir["metrics"]["parse_failures"] == 1
        for incremental in (False, True):
            with pytest.raises(PermissionError):
                extract_boundary_ir(
                    tmp_path / "src",
                    "postgres",
                    fail_fast=True,
                    incremental=incremental,
                    cache_dir=tmp_path / "other",
                )
    # The cache does not keep the error.
    assert sorted(_edges(_extract(tmp_path, files))) == ["reads t", "reads u"]


def test_only_a_regular_file_is_opened(tmp_path: Path) -> None:
    # To open a named pipe can wait forever. A directory shows the same check.
    assert isinstance(adapter._read_postgres(tmp_path), NonRegularFileError)


@pytest.mark.parametrize(("before", "after"), [(b" ", b""), (b"", b"DO 'x';")])
def test_a_report_that_does_not_fit_the_nodes_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, before: bytes, after: bytes
) -> None:
    read = report.postgres_report
    monkeypatch.setattr(
        report,
        "postgres_report",
        lambda source, **options: read(before + source + after, **options),
    )
    ir = _extract(tmp_path, {"a.sql": _function() * 2})
    assert [file["status"] for file in ir["files"]] == ["error"]
    assert [item["code"] for item in ir["diagnostics"]] == ["boundary.parse_error"]
    assert ir["metrics"]["parse_failures"] == 1
    assert _is_read(ir) == [False, False]
    assert ir["edges"] == []


# Versions and caches


@needs_plpgsql
def test_the_cache_follows_the_plpgsql_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    files = {"a.sql": "DO $$ BEGIN DELETE FROM t; END $$;"}
    # _extract compares with a run without a cache each time.
    seen = [_extract(tmp_path, files)]
    with monkeypatch.context() as removed:
        _remove_plpgsql(removed)
        seen.append(_extract(tmp_path, files))
    seen.append(_extract(tmp_path, files))
    with monkeypatch.context() as changed:
        changed.setattr(report, "_plpgsql_package_version", lambda: "0.0.9")
        read = []
        original = report.postgres_report
        changed.setattr(
            report,
            "postgres_report",
            lambda *args, **options: read.append(1) or original(*args, **options),
        )
        seen.append(_extract(tmp_path, files))
        # The plain run, and the first of the two with a cache.
        assert len(read) == 2
    assert [_edges(ir) for ir in seen] == [["writes t"], [], ["writes t"], ["writes t"]]
    versions = [ir["run"]["grammars"]["postgres"] for ir in seen]
    assert versions[0] == versions[2]
    assert len(set(versions)) == 3
    assert ":plpgsql=0.0.9:" in versions[3]
    # The versions do not change the digest, but what was read does.
    digests = [parity_digest(ir) for ir in seen]
    assert digests[0] == digests[2] == digests[3] != digests[1]


def test_a_record_of_an_older_reader_is_not_used(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The grammar versions are the same, but earlier records missed these edges."""
    files = {
        "a.sql": _function("MERGE INTO t USING u ON true WHEN MATCHED THEN DELETE")
    }
    make_key, make_report = adapter._cache_key_payload, report.postgres_report

    def old_key(**options: Any) -> dict[str, Any]:
        key = make_key(**options)
        name = adapter._build_boundary_cache_key(key)
        assert key["postgres_record_version"] == 3
        key["postgres_record_version"] = 2
        assert adapter._build_boundary_cache_key(key) != name
        return key

    def old_report(*args: Any, **options: Any) -> Any:
        found = make_report(*args, **options)
        found["references"] = []
        return found

    source = tmp_path / "src"
    source.mkdir()
    (source / "a.sql").write_text(files["a.sql"])
    with monkeypatch.context() as old:
        old.setattr(adapter, "_cache_key_payload", old_key)
        old.setattr(report, "postgres_report", old_report)
        ir = extract_boundary_ir(
            source, "postgres", incremental=True, cache_dir=tmp_path / "cache"
        )
        assert ir["edges"] == []
    # This compares a run that finds that cache with a plain one.
    assert _edges(_extract(tmp_path, files)) == ["writes t", "reads u"]


def test_other_languages_keep_their_cache_keys() -> None:
    options = {"display_path": "a", "content_hash": "", "resolution_mode": "strict"}
    for language in ("sql", "python", None):
        payload = adapter._cache_key_payload(
            language=language, fail_fast=False, **options
        )
        assert "postgres_record_version" not in payload


def test_versions_come_from_the_grammars_that_were_loaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "site"
    metadata = site / f"{PACKAGE}-7.8.9.dist-info" / "METADATA"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(
        "Metadata-Version: 2.1\nName: treesitter-chunker-plpgsql-grammar\n"
        "Version: 7.8.9\n"
    )
    module = SimpleNamespace(__file__=str(site / PACKAGE / "__init__.py"))
    monkeypatch.setitem(sys.modules, PACKAGE, module)
    language = SimpleNamespace(semantic_version=(1, 2, 3))
    monkeypatch.setattr(report, "plpgsql_language", lambda: language)
    versions = report.postgres_grammar_versions()
    assert versions.endswith(":plpgsql=7.8.9:plpgsql-grammar=1.2.3")
    assert versions.split(":")[0].startswith("grammar=")
    assert not versions.startswith(("grammar=missing", "grammar=unknown"))


@needs_plpgsql
def test_a_grammar_that_cannot_be_loaded_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse() -> None:
        raise ValueError("Incompatible Language version")

    monkeypatch.setattr(bodies, "plpgsql_language", refuse)
    monkeypatch.setattr(report, "plpgsql_language", refuse)
    ir = _one(tmp_path, _function())
    assert "plpgsql-grammar=unusable" in ir["run"]["grammars"]["postgres"]
    assert [item["details"]["reason"] for item in ir["diagnostics"]] == [
        "reader_failed"
    ]


@pytest.mark.filterwarnings("ignore::DeprecationWarning")
@pytest.mark.parametrize(
    ("version", "shown"),
    [
        (b"Version: 7.8.9\n", "7.8.9"),
        (b"Version: \xff\n", "unknown"),
        (b"Version:\n", "unknown"),
        (b"", "unknown"),
    ],
)
def test_a_package_that_fails_to_import_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: bytes, shown: str
) -> None:
    module = tmp_path / "site" / PACKAGE / "__init__.py"
    module.parent.mkdir(parents=True)
    module.write_text("raise RuntimeError('broken')")
    metadata = tmp_path / "site" / f"{PACKAGE}-7.8.9.dist-info" / "METADATA"
    metadata.parent.mkdir()
    metadata.write_bytes(
        b"Metadata-Version: 2.1\nName: treesitter-chunker-plpgsql-grammar\n" + version
    )
    monkeypatch.syspath_prepend(tmp_path / "site")
    monkeypatch.delitem(sys.modules, PACKAGE, raising=False)
    sql = "DO $$ BEGIN PERFORM f(); END $$;" + _function()
    ir = _one(tmp_path, sql)
    versions = ir["run"]["grammars"]["postgres"]
    assert f":plpgsql={shown}:plpgsql-grammar=unusable:" in versions
    (diagnostic,) = ir["diagnostics"]
    assert diagnostic["details"] == {
        "reason": "reader_failed",
        "exception": "RuntimeError",
    }
    assert _is_read(ir) == [False, False]


@pytest.mark.parametrize("has_module", [True, False])
@pytest.mark.parametrize("has_metadata", [True, False])
def test_a_damaged_package_is_only_missing_if_pip_would_install_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    has_module: bool,
    has_metadata: bool,
) -> None:
    monkeypatch.delitem(sys.modules, PACKAGE, raising=False)
    if has_module:
        module = tmp_path / "site" / PACKAGE / "__init__.py"
        module.parent.mkdir(parents=True)
        module.write_text("from ._lost import language_plpgsql")
        monkeypatch.syspath_prepend(tmp_path / "site")
    else:
        monkeypatch.setitem(sys.modules, PACKAGE, None)
    found = [object()] if has_metadata else []
    monkeypatch.setattr(bodies, "distributions", lambda **_: iter(found))
    (diagnostic,) = _one(tmp_path, "DO $$ BEGIN PERFORM f(); END $$;")["diagnostics"]
    reason = "reader_failed" if has_metadata else "grammar_missing"
    assert diagnostic["details"]["reason"] == reason
    assert ("pip install" in diagnostic["message"]) == (not has_metadata)


def test_a_package_that_hides_its_place_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Broken:
        def __getattr__(self, name: str) -> Any:
            raise RuntimeError(name)

    monkeypatch.setitem(sys.modules, PACKAGE, Broken())
    ir = _one(tmp_path, "DO $$ BEGIN PERFORM f(); END $$;")
    versions = ir["run"]["grammars"]["postgres"]
    assert ":plpgsql=unknown:plpgsql-grammar=unusable:" in versions
    assert [item["details"]["reason"] for item in ir["diagnostics"]] == [
        "reader_failed"
    ]


# Other languages


def test_nothing_changes_without_the_language(tmp_path: Path) -> None:
    (tmp_path / "a.sql").write_text(_function())
    (tmp_path / "a.py").write_text("def f():\n    return g()\n")
    ir = extract_boundary_ir(tmp_path)
    assert {file["language"] for file in ir["files"]} == {"sql", "python"}
    assert "grammars" not in ir["run"]
    assert all("sql" not in node["metadata"] for node in ir["nodes"])
    assert all("skipped_spans" not in file for file in ir["files"])


def test_only_sql_files_are_read(tmp_path: Path) -> None:
    (tmp_path / "a.py").write_text("def f():\n    return g()\n")
    ir = _extract(tmp_path, {"a.SQL": _function(), "b.txt": "SELECT 1;"})
    assert [file["path"] for file in ir["files"]] == ["a.SQL"]


def test_a_call_in_another_language_does_not_match_a_database_function(
    tmp_path: Path,
) -> None:
    from chunker.symbol_graph import (
        assemble_symbol_graph,
        extract_symbol_facts_for_file,
    )

    (tmp_path / "a.sql").write_text(_function().replace("f(", "score("))
    (tmp_path / "a.go").write_text("package a\nfunc run() { score() }\n")
    facts = [
        extract_symbol_facts_for_file(tmp_path / name, tmp_path, language)
        for name, language in (("a.sql", "postgres"), ("a.go", "go"))
    ]
    graph = assemble_symbol_graph(facts)
    assert {symbol["name"] for symbol in graph["symbol_lookup"].values()} == {
        "score",
        "run",
        "<module>",  # Of the Go file only.
    }
    (call,) = (item for item in graph["relationships"] if item["type"] == "calls")
    assert (call["reference"], call["resolution"]) == ("score", "unresolved")


@pytest.mark.parametrize("mode", ["structural", "imports"])
def test_call_resolution_modes_do_not_change_the_edges(
    tmp_path: Path, mode: Any
) -> None:
    default = _one(tmp_path, SHOP)
    assert _one(tmp_path, SHOP, call_resolution=mode)["edges"] == default["edges"]


# Hostile input


def test_changed_input_never_raises_and_never_hides_an_error() -> None:
    pieces = [b"'", b"$$", b"\x00", b"\xff", b"/*", b"(", b"\\if x\n", b":v", b";"]
    source = (SHOP + _function()).encode()
    for index, piece in itertools.product(range(0, len(source), 37), pieces):
        data = source[:index] + piece + source[index:]
        found = report.postgres_report(data)
        # Boundary IR pairs these with the chunks.
        assert [statement["span"] for statement in found["statements"]] == [
            [chunk.byte_start, chunk.byte_end] for chunk in postgres_chunks(data)
        ]
        for item in found["references"]:
            assert 0 <= item["statement"] < len(found["statements"])
        if piece in (b"\x00", b"\xff"):
            assert found["unread"]


@pytest.mark.parametrize(
    "make",
    [
        lambda size: _function() * (size // 50),
        lambda size: "SELECT :a, :b.c;\n" * (size // 10),
        lambda size: "SELECT " + ", ".join([":a", ':"b"'] * (size // 10)) + ";",
        lambda size: "CREATE SCHEMA s CREATE TABLE t ();" * (size // 20),
        lambda size: "PRAGMA x;" + "DO 'x' LANGUAGE y " * (size // 20),
        lambda size: "SELECT 1 \\gexec\n" * (size // 10),
        lambda size: _function(args="a int = 1, " * (size // 20) + "b int = 1"),
        lambda size: "\\" + "x" * size * 10,
    ],
)
def test_time_grows_with_the_size(make: Any) -> None:
    def seconds(size: int) -> float:
        source = make(size).encode()
        best = 9.0
        for _ in range(3):
            started = time.perf_counter()
            report.postgres_report(source)
            best = min(best, time.perf_counter() - started)
        return best

    small, large = seconds(12_000), seconds(48_000)
    # Four times the size. Sixteen times the time would be quadratic.
    assert large < 9 * small + 0.05


def test_the_symbol_graph_lists_postgres_symbols(tmp_path: Path) -> None:
    (tmp_path / "a.sql").write_text(_function())
    graph = extract_symbol_graph(tmp_path, "postgres")
    assert [symbol["name"] for symbol in graph["symbols"]["functions"]] == ["f"]
    assert graph["errors"] == graph["relationships"] == []
