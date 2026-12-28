"""Streaming must be per-language-correct, not Python-only.

Regression tests for the bug where ``chunker/streaming.py`` hardcoded the three
Python node types, so streaming a Rust/Go/JS/Java file silently yielded an empty
result. Streaming now derives chunkable node types from the same
language-config registry ``core._walk`` uses, so it must produce the same
chunks (spans + ids) as non-streaming ``chunk_file`` -- or raise an explicit
error for an unknown language, never a silent empty result.

Part (a) below FAILS on the pre-fix code (Rust/Go/JS stream to empty). Part (b)
already passes on pre-fix code (the parser raises), and is asserted here to lock
in the "explicit error, never silent empty" contract.
"""

from __future__ import annotations

from contextlib import closing
from dataclasses import asdict
from pathlib import Path

import pytest

from chunker.core import chunk_file
from chunker.exceptions import LanguageNotFoundError
from chunker.parallel import ParallelChunker
from chunker.parser import get_parser
from chunker.streaming import StreamingChunker, chunk_file_streaming
from chunker.vfs import LocalFileSystem
from chunker.vfs_chunker import VFSChunker

RUST_SOURCE = """\
struct Point {
    x: i32,
    y: i32,
}

fn add(a: i32, b: i32) -> i32 {
    a + b
}

fn main() {
    let p = Point { x: 1, y: 2 };
    println!("{}", add(p.x, p.y));
}
"""

GO_SOURCE = """\
package main

type Point struct {
    X int
    Y int
}

func Add(a int, b int) int {
    return a + b
}

func main() {
    p := Point{X: 1, Y: 2}
    println(Add(p.X, p.Y))
}
"""

JS_SOURCE = """\
function add(a, b) {
    return a + b;
}

class Calculator {
    multiply(a, b) {
        return a * b;
    }
}

function main() {
    const c = new Calculator();
    return add(1, 2) + c.multiply(3, 4);
}
"""


def _spans(chunks):
    """Return the comparable (byte_start, byte_end, node_id) set for chunks."""
    return sorted((c.byte_start, c.byte_end, c.node_id) for c in chunks)


@pytest.mark.parametrize(
    ("language", "suffix", "source", "expected_node_types"),
    [
        ("rust", ".rs", RUST_SOURCE, {"function_item", "struct_item"}),
        ("go", ".go", GO_SOURCE, {"function_declaration"}),
        (
            "javascript",
            ".js",
            JS_SOURCE,
            {"function_declaration", "class_declaration", "method_definition"},
        ),
    ],
)
def test_streaming_matches_chunk_file_per_language(
    tmp_path, language, suffix, source, expected_node_types
):
    """Streaming a non-Python file yields the same chunks as chunk_file.

    On the pre-fix code streaming returned an empty list for every one of these
    languages, so ``stream_chunks`` was empty and this assertion failed.
    """
    fpath = tmp_path / f"sample{suffix}"
    fpath.write_text(source, encoding="utf-8")

    regular = chunk_file(str(fpath), language)
    stream = list(chunk_file_streaming(str(fpath), language))

    # Never silently empty: the file has real definitions to chunk.
    assert regular, f"chunk_file produced no chunks for {language}"
    assert stream, f"streaming produced no chunks for {language} (silent empty)"

    # Byte offsets are correct: each streamed chunk slices back to its content.
    file_bytes = fpath.read_bytes()
    for c in stream:
        assert file_bytes[c.byte_start : c.byte_end] == c.content.encode("utf-8")

    # Streaming spans + ids match non-streaming exactly (roundtrip contract).
    assert _spans(stream) == _spans(regular)

    # The expected declarations are actually present (guards against matching
    # two empties).
    streamed_types = {c.node_type for c in stream}
    assert expected_node_types & streamed_types, (
        f"expected one of {expected_node_types} in streamed node types, "
        f"got {streamed_types}"
    )


@pytest.mark.parametrize(
    ("language", "source", "names"),
    [
        ("rust", RUST_SOURCE, ["Point", "add", "main"]),
        ("go", GO_SOURCE, ["Point", "Add", "main"]),
        ("javascript", JS_SOURCE, ["add", "Calculator", "multiply", "main", "c"]),
        ("python", "class A:\n    def f(self):\n        pass\n", ["A", "f"]),
    ],
)
def test_streaming_sets_the_symbol_id_of_chunk_file(tmp_path, language, source, names):
    path = tmp_path / "sample"
    path.write_text(source, encoding="utf-8")

    regular = {
        c.node_id: c.symbol_id
        for c in chunk_file(path, language, include_retrieval_metadata=True)
    }
    streamed = list(
        chunk_file_streaming(path, language, include_retrieval_metadata=True)
    )
    named = [c for c in streamed if c.symbol_id]

    assert [c.metadata["symbol"] for c in named] == names
    assert {c.node_id: c.symbol_id for c in named}.items() <= regular.items()
    assert not any(c.symbol_id for c in chunk_file_streaming(path, language))


def test_streaming_gives_an_unnamed_chunk_no_symbol_id(tmp_path):
    path = tmp_path / "sample.c"
    path.write_text("struct A { struct { int x; } y; };\n", encoding="utf-8")
    outer, inner = chunk_file_streaming(path, "c", include_retrieval_metadata=True)
    assert outer.symbol_id
    # This is the name of the parent.
    assert inner.metadata["symbol"] == "A"
    assert inner.symbol_id is None


@pytest.mark.parametrize(
    ("language", "source"),
    [
        ("javascript", "class A { #run() {} 'x'() {} [k]() {} 1() {} get y() {} }\n"),
        ("typescript", "class A { #run() {} 'x'() {} [k]() {} 1() {} get y() {} }\n"),
        ("cpp", "struct A { int *operator()(), x; };\nstruct B { int a, *b, f(); };\n"),
        (
            "cpp",
            "struct A { int *operator+(int), x; };\n"
            "struct B { int &operator[](int), y; };\n"
            "struct C { C &operator=(const C &), *other; };\n"
            "struct D { int *operator new(unsigned long), x; };\n",
        ),
        ("bash", "run½() { echo hi; }\n"),
        # The signature of a function without a name has the name "<anonymous>".
        ("javascript", "function f() { return [1].map((x) => x); }\n"),
    ],
)
def test_streaming_takes_the_name_from_where_chunk_file_does(
    tmp_path, language, source
):
    path = tmp_path / "sample"
    path.write_text(source, encoding="utf-8")
    regular, streamed = (
        {
            (c.byte_start, c.byte_end): c.symbol_id
            for c in read(path, language, include_retrieval_metadata=True)
        }
        for read in (chunk_file, chunk_file_streaming)
    )
    assert streamed == regular
    assert all(streamed.values())


def test_streaming_gives_a_chunk_with_invalid_utf8_no_symbol_id(tmp_path):
    path = tmp_path / "sample.py"
    path.write_bytes(b"def f\xff(): pass\n@d('\xff')\ndef g(): pass\ndef h(): pass\n")
    streamed = chunk_file_streaming(path, "python", include_retrieval_metadata=True)
    assert [(c.node_type, bool(c.symbol_id)) for c in streamed] == [
        ("function_definition", False),
        ("decorated_definition", False),
        ("function_definition", False),
        ("function_definition", True),
    ]


def test_streaming_gives_a_name_like_a_missing_one_no_symbol_id(tmp_path):
    path = tmp_path / "sample.sh"
    path.write_text("function anon@1 {\n  echo hi\n}\n", encoding="utf-8")
    for read in (chunk_file, chunk_file_streaming):
        (chunk,) = read(path, "bash", include_retrieval_metadata=True)
        assert chunk.symbol_id is None


def test_streaming_unknown_language_raises_explicit_error(tmp_path):
    """An unknown language must raise, not silently yield nothing."""
    fpath = tmp_path / "sample.rs"
    fpath.write_text(RUST_SOURCE, encoding="utf-8")

    with pytest.raises(LanguageNotFoundError):
        # chunk_file_streaming is a generator; force evaluation to trigger the
        # thread-local get_parser() lookup that raises for unknown languages.
        list(chunk_file_streaming(str(fpath), "not_a_real_language"))


def _assert_declarations(path, language, source, expected, *, has_error=False):
    """Check both public APIs against literal spans, then compare complete records."""
    path.write_bytes(source)
    assert get_parser(language).parse(source).root_node.has_error is has_error
    regular = chunk_file(path, language, extract_metadata=False)
    streamed = list(chunk_file_streaming(path, language))
    for chunks in (regular, streamed):
        assert [(c.node_type, c.byte_start, c.byte_end) for c in chunks] == [
            (kind, start, start + len(content)) for kind, start, content in expected
        ]
        for chunk, (_, _, content) in zip(chunks, expected, strict=True):
            assert (
                source[chunk.byte_start : chunk.byte_end]
                == chunk.content.encode()
                == content
            )
    assert [asdict(c) for c in streamed] == [asdict(c) for c in regular]
    return streamed


def test_dart_streaming_method_body_and_edit_identity(tmp_path):
    path = tmp_path / "types.dart"
    signature = b"int twice(int n)"
    method = signature + b" { return n + n; }"

    def check(name, declaration):
        source = b"class " + name + b" { " + declaration + b" }"
        cls, member, nested = _assert_declarations(
            path,
            "dart",
            source,
            [
                ("class_declaration", 0, source),
                ("method_declaration", 10, declaration),
                ("function_declaration", 10, signature),
            ],
        )
        assert member.parent_chunk_id == cls.node_id
        assert nested.parent_chunk_id == member.node_id
        return member

    original = check(b"A", method)
    renamed = check(b"B", method)
    assert renamed.definition_id != original.definition_id
    assert renamed.chunk_id != original.chunk_id
    edited = check(b"B", signature + b" {\n  return 2 * n;\n}")
    assert edited.definition_id == renamed.definition_id
    assert edited.chunk_id != renamed.chunk_id
    assert (edited.start_line, edited.end_line) == (1, 3)


def test_dart_streaming_body_belongs_to_its_signature(tmp_path):
    next_method = b"int next() /* between */ {return 7;}"
    source = b"external int pending();\n" + next_method
    _assert_declarations(
        tmp_path / "lib.dart",
        "dart",
        source,
        [
            ("function_declaration", 9, b"int pending()"),
            ("function_declaration", 24, next_method),
        ],
    )


@pytest.mark.parametrize(
    "name", [b"setClass", b"setMethod", b"setGeneric", b"ordinary"]
)
def test_r_streaming_s4_declarations(tmp_path, name):
    source = name + b'("Person", slots = c(name = "character"))'
    expected = [] if name == b"ordinary" else [(name.decode(), 0, source)]
    _assert_declarations(tmp_path / "classes.R", "r", source, expected)


def test_r_streaming_s4_parent(tmp_path):
    source = b'setMethod("foo", "Bar", function(x) x)'
    method, function = _assert_declarations(
        tmp_path / "methods.R",
        "r",
        source,
        [
            ("setMethod", 0, source),
            ("function_definition", 24, b"function(x) x"),
        ],
    )
    assert function.parent_chunk_id == method.node_id


@pytest.mark.parametrize("body", [b"n + n", b"ordinary(n)"])
def test_elixir_streaming_declaration_and_call_kinds(tmp_path, body):
    function = b"def double(n), do: " + body
    source = b"defmodule Demo do\n  " + function + b"\nend\n"
    expected = [
        ("module_definition", 0, source[:-1]),
        ("function_definition", 20, function),
        ("call", 24, b"double(n)"),
    ]
    if body == b"ordinary(n)":
        expected.append(("call", 39, body))
    chunks = _assert_declarations(tmp_path / "demo.ex", "elixir", source, expected)
    assert chunks[1].parent_chunk_id == chunks[0].chunk_id
    assert all(c.parent_chunk_id == chunks[1].chunk_id for c in chunks[2:])


def test_svelte_streaming_each_marker(tmp_path):
    path = tmp_path / "list.svelte"
    opener = b"{#each items as item}"
    source = opener + b"\n  <p>{item}</p>\n{/each}\n"
    (marker,) = _assert_declarations(
        path, "svelte", source, [("each_block", 0, opener)]
    )
    assert marker.parent_context == "template"
    assert marker.parent_route == ["each_block"]
    assert marker.definition_id
    regular = chunk_file(path, "svelte", include_retrieval_metadata=True)
    streamed = list(
        chunk_file_streaming(path, "svelte", include_retrieval_metadata=True)
    )
    assert asdict(streamed[0]) == asdict(regular[0])


def test_svelte_streaming_template_markers_precede_script(tmp_path):
    script = b"<script>let items = [];</script>"
    opener = "  {#each items as café}".encode()
    source = script + b"\n{#if ready}\n{/if}\n" + (opener + b"\n{/each}\n") * 2
    chunks = _assert_declarations(
        tmp_path / "list.svelte",
        "svelte",
        source,
        [
            ("if_block", 33, b"{#if ready}"),
            ("each_block", 51, opener),
            ("each_block", 51 + len(opener) + len(b"\n{/each}\n"), opener),
            ("script_element", 0, script),
        ],
    )
    assert chunks[1].chunk_id != chunks[2].chunk_id


def test_svelte_streaming_preserves_synthetic_identity_offsets(tmp_path):
    # Each splitlines separator contributes one identity byte. Only physical
    # CR/LF separators advance rows when a lone CR is present.
    source = "\r\n\r\n\r\u2028\u00a0{#if ok}\r{/if}\r".encode()
    path = tmp_path / "rows.svelte"
    path.write_bytes(source)
    (regular,) = chunk_file(path, "svelte", extract_metadata=False)
    (marker,) = chunk_file_streaming(path, "svelte")
    assert asdict(marker) == asdict(regular)
    assert (marker.start_line, marker.end_line, marker.byte_start) == (4, 4, 4)
    assert marker.content == "\u00a0{#if ok}"


def test_svelte_streaming_marker_scan_is_bounded_and_lazy(tmp_path):
    first = b"<!--" + b"x" * (2 * 1024 * 1024) + b"{#if interior}-->\n"
    opener = b"{#if ok}"
    source = first + (opener + b"\n{/if}\n") * 1000

    class CheckedSource(bytes):
        def decode(self, *args, **kwargs):
            pytest.fail("decoded the whole file before yielding the first marker")

        def __getitem__(self, key):
            if isinstance(key, slice):
                assert key.stop - key.start <= 8192
                assert key.start <= len(first) + len(opener)
            return super().__getitem__(key)

    root = get_parser("svelte").parse(source).root_node
    assert not root.has_error
    walker = StreamingChunker("svelte")._walk_streaming(
        root, CheckedSource(source), "sample.svelte"
    )
    with closing(walker):
        assert next(walker).byte_start == len(first)

    path = tmp_path / "sample.svelte"
    path.write_bytes(source)
    with closing(chunk_file_streaming(path, "svelte")) as stream:
        assert next(stream).content == opener.decode()
    path.unlink()  # The mmap and file handle must be released even after early close.


def test_scala_streaming_method_and_case_class_kinds(tmp_path):
    case = b"case class P(x: Int)"
    method = b"def f(a: Int): Int = a"
    trait = b"trait T { " + method + b" }"
    top = b"def top(n: Int): Int = n"
    source = case + b"\n" + trait + b"\n" + top + b"\n"
    chunks = _assert_declarations(
        tmp_path / "kinds.scala",
        "scala",
        source,
        [
            ("case_class_definition", 0, case),
            ("trait_definition", 21, trait),
            ("method_definition", 31, method),
            # A top-level function keeps its kind.
            ("function_definition", 56, top),
        ],
    )
    assert chunks[2].parent_chunk_id == chunks[1].chunk_id
    assert chunks[2].qualified_route == ["trait_definition:T", "method_definition:f"]

    # The only owner of this method is a template body.
    source = b"val o = new Runnable { def run(): Unit = () }"
    _assert_declarations(
        tmp_path / "anonymous.scala",
        "scala",
        source,
        [
            ("val_definition", 0, source),
            ("method_definition", 23, b"def run(): Unit = ()"),
        ],
    )
    # The only owner of this method is a class definition.
    source = b"class C(x: Int = { def f = 1; f })"
    _assert_declarations(
        tmp_path / "default.scala",
        "scala",
        source,
        [
            ("class_definition", 0, source),
            ("method_definition", 19, b"def f = 1"),
        ],
    )


def test_clojure_streaming_defining_form_kinds(tmp_path):
    namespace = b"(ns demo.core)"
    value = b"(def answer 42)"
    private = b"(defn- hidden [x] (inc x))"
    source = namespace + b"\n" + value + b"\n" + private + b"\n"
    chunks = _assert_declarations(
        tmp_path / "core.clj",
        "clojure",
        source,
        [
            ("list_lit", 0, namespace),
            ("def", 15, value),
            ("defn-", 31, private),
            ("list_lit", 49, b"(inc x)"),
        ],
    )
    assert chunks[3].parent_chunk_id == chunks[2].chunk_id
    assert chunks[3].parent_route == ["defn-", "list_lit"]


@pytest.mark.parametrize(
    "form",
    [
        b"defn",
        b"defn-",
        b"def",
        b"defmacro",
        b"defprotocol",
        b"deftype",
        b"defrecord",
        b"defmulti",
        b"defmethod",
        b"defonce",
        b"defstruct",
        b"defx",
    ],
)
def test_clojure_streaming_each_defining_form(tmp_path, form):
    source = b"(" + form + b" thing 1)"
    kind = "list_lit" if form == b"defx" else form.decode()
    _assert_declarations(tmp_path / "form.clj", "clojure", source, [(kind, 0, source)])


def test_sql_streaming_statement_kinds(tmp_path):
    table = b"CREATE TABLE t (a INTEGER)"
    insert = b"INSERT INTO t (a) VALUES (1)"
    update = b"UPDATE t SET a = 2"
    delete = b"DELETE FROM t"
    view = b"CREATE VIEW v AS SELECT a FROM t"
    drop = b"DROP TABLE t"
    source = b";\n".join([table, insert, update, delete, view, drop]) + b";\n-- note\n"
    chunks = _assert_declarations(
        tmp_path / "statements.sql",
        "sql",
        source,
        [
            ("statement", 0, table),
            ("create_table_statement", 0, table),
            ("statement", 28, insert),
            ("insert_statement", 28, insert),
            ("statement", 58, update),
            ("update_statement", 58, update),
            ("statement", 78, delete),
            ("delete_statement", 78, b"DELETE"),
            ("statement", 93, view),
            ("create_view_statement", 93, view),
            ("select_statement", 110, b"SELECT a"),
            # These three kinds are not relabelled.
            ("statement", 127, drop),
            ("drop_table", 127, drop),
            ("comment", 141, b"-- note"),
        ],
    )
    assert chunks[10].parent_chunk_id == chunks[9].chunk_id
    assert chunks[10].parent_route == [
        "statement",
        "create_view_statement",
        "select_statement",
    ]


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        (b"CREATE PROCEDURE p AS SELECT 1 GO", "create_procedure_statement"),
        (b"create function", "create_function_statement"),
        (b"DELIMITER //", "ERROR"),
    ],
)
def test_sql_streaming_rejected_routine_kinds(tmp_path, source, kind):
    root = get_parser("sql").parse(source).root_node
    assert [(c.type, c.start_byte, c.end_byte) for c in root.children] == [
        ("ERROR", 0, len(source))
    ]
    _assert_declarations(
        tmp_path / "routine.sql", "sql", source, [(kind, 0, source)], has_error=True
    )


@pytest.mark.parametrize(
    ("language", "name", "kinds"),
    [
        (
            "scala",
            "sample.scala",
            ["object_definition", "method_definition", "method_definition"],
        ),
        ("clojure", "sample.clj", ["defn", "list_lit", "defn", "list_lit"]),
        (
            "sql",
            "sample.sql",
            ["statement", "create_table_statement", "statement", "select_statement"],
        ),
    ],
)
def test_smoke_samples_stream_like_regular(language, name, kinds):
    path = Path(__file__).parent / "fixtures" / "language_smoke" / "samples" / name
    source = path.read_bytes()
    regular = [asdict(c) for c in chunk_file(path, language, extract_metadata=False)]
    streamed = list(chunk_file_streaming(path, language))
    assert [c.node_type for c in streamed] == kinds
    for chunk in streamed:
        assert source[chunk.byte_start : chunk.byte_end] == chunk.content.encode()
    assert [asdict(c) for c in streamed] == regular

    # VFS streaming identifies chunks by the path inside the file system.
    vfs_chunks = VFSChunker(LocalFileSystem(str(path.parent))).chunk_file(
        path.name, language, streaming=True
    )
    assert [asdict(c) for c in vfs_chunks] == [
        asdict(c)
        for c in chunk_file(
            path, language, extract_metadata=False, identity_path=path.name
        )
    ]

    parallel = ParallelChunker(
        language, num_workers=1, use_cache=False, use_streaming=True
    )
    assert [asdict(c) for c in parallel.chunk_files_parallel([path])[path]] == regular
