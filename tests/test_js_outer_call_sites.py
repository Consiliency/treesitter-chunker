"""Raw callable-return sites in JS/TS (Consiliency/treesitter-chunker#602)."""

import pytest

from chunker import chunk_file, chunk_text, extract_boundary_ir, get_parser
from chunker.symbol_graph import extract_symbol_graph

LANGUAGES = [("javascript", "js"), ("typescript", "ts"), ("tsx", "tsx")]
WRAPPED = "(( /* audit */\r\n    pick('π') /* trailing */ ))"

# Each statement carries its independent (callee, whole call, kind) oracle.
# Repeated statements exercise identity at different source offsets.
STATEMENTS = [
    (
        "pick()()()",
        [
            ("pick", "pick()", "function"),
            ("pick()", "pick()()", "function"),
            ("pick()()", "pick()()()", "function"),
        ],
    ),
    (
        "obj.make()()",
        [
            ("obj.make", "obj.make()", "method"),
            ("obj.make()", "obj.make()()", "function"),
        ],
    ),
    (
        "factory()?.()",
        [
            ("factory", "factory()", "function"),
            ("factory()", "factory()?.()", "function"),
        ],
    ),
    (
        WRAPPED + "()",
        [("pick", "pick('π')", "function"), (WRAPPED, WRAPPED + "()", "function")],
    ),
    ("pick()()", [("pick", "pick()", "function"), ("pick()", "pick()()", "function")]),
    ("pick()()", [("pick", "pick()", "function"), ("pick()", "pick()()", "function")]),
    (
        "tag`x`()",
        [("tag", "tag`x`", "tagged_template"), ("tag`x`", "tag`x`()", "function")],
    ),
    (
        "pick()`x`",
        [("pick", "pick()", "function"), ("pick()", "pick()`x`", "tagged_template")],
    ),
    ("(pick)()", [("pick", "(pick)()", "function")]),
    ("obj['audit']()", []),
    ("(0, pick())()", [("pick", "pick()", "function")]),
    ("(obj ? pick() : audit)()", [("pick", "pick()", "function")]),
    ("require('pkg')", [("require", "require('pkg')", "function")]),
]


def write_fixture(path):
    source = bytearray(
        b"import { factory } from './lib';\r\n"
        b"function pick() {}\r\nfunction audit() {}\r\n"
        b"export function caller(obj) { /* \xcf\x80 */\r\n"
    )
    sites = {}
    for statement, calls in STATEMENTS:
        encoded = statement.encode()
        for callee, call, kind in calls:
            start = len(source) + encoded.index(call.encode())
            end = start + len(call.encode())
            callee_start = start + call.encode().index(callee.encode())
            sites[start, end] = (
                callee,
                callee_start,
                callee_start + len(callee.encode()),
                kind,
            )
        source.extend(encoded + b";\r\n")
    source.extend(b"}\r\n")
    path.write_bytes(source)
    return bytes(source), sites


@pytest.mark.parametrize(("language", "ext"), LANGUAGES)
def test_callable_return_chunk_metadata(tmp_path, language, ext):
    path = tmp_path / f"caller.{ext}"
    raw, expected = write_fixture(path)
    assert not get_parser(language).parse(raw).root_node.has_error
    chunk = next(
        c
        for c in chunk_file(path, language)
        if c.node_type == "function_declaration" and "caller(" in c.content
    )
    spans = chunk.metadata["call_spans"]
    assert len(spans) == len(expected)
    assert {
        (s["start"], s["end"]): (
            s["raw_reference"],
            s["callee_start"],
            s["callee_end"],
            s["type"],
        )
        for s in spans
    } == expected
    assert all(s["name"] == s["raw_reference"] for s in spans)
    assert chunk.metadata["calls"] == [s["name"] for s in spans]
    assert chunk.metadata["imports"] == ["require('pkg')"]


@pytest.mark.parametrize(("language", "ext"), LANGUAGES)
@pytest.mark.parametrize("resolution_mode", ["permissive", "strict"])
@pytest.mark.parametrize("call_resolution", ["name", "structural", "imports"])
def test_callable_return_graph_and_ir(
    tmp_path, language, ext, resolution_mode, call_resolution
):
    raw, expected = write_fixture(tmp_path / f"caller.{ext}")
    (tmp_path / f"lib.{ext}").write_bytes(b"export function factory() {}\n")
    options = {
        "resolution_mode": resolution_mode,
        "call_resolution": call_resolution,
        "fail_fast": True,
    }
    graph = extract_symbol_graph(tmp_path, language, **options)
    owner = next(
        key for key, row in graph["symbol_lookup"].items() if row["name"] == "caller"
    )
    ir = extract_boundary_ir(tmp_path, language, **options)
    facts = graph["call_facts"]
    edges = [r for r in graph["relationships"] if r["type"] == "calls"]
    ir_edges = [r for r in ir["edges"] if r["type"] == "calls"]
    assert len(facts) == len(edges) == len(ir_edges) == len(expected)
    # The first pick() is the inner site of the chain. IDs captured before
    # outer-site extraction pin its identity on identical source bytes.
    assert (
        facts[0]["id"]
        == {
            "javascript": "call:c77aa30963f6c734fc6a67ce4bb61dc5014b4b48",
            "typescript": "call:f6b8392554f3043abd3a23556437dbb5d16713de",
            "tsx": "call:66306b4456c8c49452adc8587a486235bc2bc1af",
        }[language]
    )
    expected_deps = {"audit", "factory", "pick", "tag"}
    if language != "javascript":
        expected_deps.add("obj")
    assert {
        r["reference"] for r in graph["relationships"] if r["type"] == "dependencies"
    } == expected_deps
    assert [
        r["reference"] for r in graph["relationships"] if r["type"] == "imports"
    ] == ["require('pkg')"]
    locations = set()
    facts_by_id = {fact["id"]: fact for fact in facts}
    for fact in facts:
        loc = fact["location"]
        start, end = loc["byte_start"], loc["byte_end"]
        ref, callee_start, callee_end, kind = expected[start, end]
        locations.add((start, end))
        assert (
            fact["reference"],
            fact["callee_byte_start"],
            fact["callee_byte_end"],
        ) == (ref, callee_start, callee_end)
        assert (fact["from"], fact["call_kind"]) == (owner, kind)
        assert (loc["start_line"], loc["end_line"]) == (
            raw[:start].count(b"\n") + 1,
            raw[: end - 1].count(b"\n") + 1,
        )
    assert locations == expected.keys()
    assert len(facts_by_id) == len(expected)
    for rows, owner_key, target_key in (
        (edges, "from", "to"),
        (ir_edges, "source", "target"),
    ):
        assert {r["call_site_id"] for r in rows} == facts_by_id.keys()
        for row in rows:
            fact = facts_by_id[row["call_site_id"]]
            assert row["location"] == fact["location"]
            ref = fact["reference"]
            assert row["reference"] == ref
            assert row[owner_key] == owner
            if ref in {
                "pick()",
                "pick()()",
                "obj.make()",
                "factory()",
                WRAPPED,
                "tag`x`",
            }:
                assert (row["resolution"], row["candidates"], row[target_key]) == (
                    "unresolved",
                    [],
                    ref,
                )
            if ref in {"pick", "factory"}:
                assert row["resolution"] == "resolved"
                assert graph["symbol_lookup"][row[target_key]]["name"] == ref


@pytest.mark.parametrize(("language", "ext"), LANGUAGES)
def test_annex_b_comment_in_script_parentheses(tmp_path, language, ext):
    path = tmp_path / f"script.{ext}"
    reference = "( <!-- lead\nf() )"
    path.write_bytes(f"function run() {{ {reference}(); }}".encode())
    assert not get_parser(language).parse(path.read_bytes()).root_node.has_error
    graph = extract_symbol_graph(path, language, fail_fast=True)
    assert sorted(r["reference"] for r in graph["call_facts"]) == sorted(
        ["f", reference]
    )


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("await f<T>(x)", ["f<T>(x)"]),
        ("!f<T>(x)", ["f<T>(x)"]),
        ("typeof f<T>(x)", ["f<T>(x)"]),
        ("void f<T>()", ["f<T>()"]),
        ("-f<T>()", ["f<T>()"]),
        ("++f<T>().n", ["f<T>()"]),
        ("--a.b<T>(x).n", ["a.b<T>(x)"]),
        ("x + f<T>(y)", ["f<T>(y)"]),
        ("x ** f<T>(y)", ["f<T>(y)"]),
        ("g() * 2 - !f<T>(h())", ["f<T>(h())", "g()", "h()"]),
        ("await /* c */ f<T>(x)", ["f<T>(x)"]),
        ("await a.b<T>(x)", ["a.b<T>(x)"]),
        ("await a.b<T>().c<U>(1)", ["a.b<T>()", "a.b<T>().c<U>(1)"]),
        ("await a?.b<T>()?.c(1)", ["a?.b<T>()", "a?.b<T>()?.c(1)"]),
        ("await a.b<T>()!.c(1)", ["a.b<T>()", "a.b<T>()!.c(1)"]),
        ("x + a.b<T>().c(1)", ["a.b<T>()", "a.b<T>().c(1)"]),
        ("await f<T>()()", ["f<T>()", "f<T>()()"]),
        # Parenthesized operators are no outer call, as without type arguments.
        ("(await f<T>())()", ["f<T>()"]),
        ("await (await f<T>())<U>()", ["f<T>()"]),
        ("((!f<T>().g()))()", ["f<T>()", "f<T>().g()"]),
        ("await (f<T>())<U>()", ["(f<T>())<U>()", "f<T>()"]),
        ("await (await g<A>()).h<B>()", ["(await g<A>()).h<B>()", "g<A>()"]),
        ("await f<T>`x`", ["f<T>`x`"]),
        ("await f<typeof import('m')>(x)", ["f<typeof import('m')>(x)"]),
        ("await f<typeof g>(x)", ["f<typeof g>(x)"]),
        ("await f<{ [k?.a]: T }>()", ["f<{ [k?.a]: T }>()"]),
        ("x + f<{ [+1]: T }>()", ["f<{ [+1]: T }>()"]),
        # Here the operator belongs to the callee.
        ("(await f)<T>(x)", []),
        # Comparisons that the grammar reads as calls.
        ("await a < typeof f(x) > (b)", ["f(x)"]),
        ("x + a < typeof f(x) > (b)", ["f(x)"]),
        ("x + a < typeof f?.x > (b)", []),
        ("x + a < typeof f?.['x'] > (b)", []),
        ("x + a < +1 > (b)", []),
        ("x + a < -1 > (b)", ["a < -1 > (b)"]),
        ("a++ < U > (b)", []),
    ],
)
def test_operators_around_the_callee(language, expression, expected):
    calls = _calls(language, expression)
    assert [call for _, call in calls] == expected
    # The callee is the call without its arguments.
    assert all(call.startswith(reference) for reference, call in calls)


def _calls(language, expression):
    source = f"async function run(x) {{ return {expression}; }}"
    (chunk,) = chunk_text(source, language, "a.ts")
    data = source.encode()
    spans = chunk.metadata.get("call_spans", [])
    for span in spans:
        reference = span["raw_reference"]
        assert data[span["callee_start"] : span["callee_end"]].decode() == reference
    return sorted(
        ((s["raw_reference"], data[s["start"] : s["end"]].decode()) for s in spans),
        key=lambda call: call[1],
    )


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("expression", "name", "reference"),
    [
        ("new f!(x)", "new f", "f"),
        ("new a.b!(x)", "new a.b", "a.b"),
        ("new a!.b(x)", "new a.b", "a!.b"),
    ],
)
def test_non_null_constructor_call_metadata(language, expression, name, reference):
    source = f"function run() {{ {expression}; }}"
    (chunk,) = chunk_text(source, language, "a.ts")
    (site,) = chunk.metadata["call_spans"]
    assert chunk.metadata["calls"] == [name]
    assert (site["type"], site["name"], site["raw_reference"]) == (
        "constructor",
        name,
        reference,
    )
    assert source[site["start"] : site["end"]] == expression
    assert source[site["callee_start"] : site["callee_end"]] == reference


NON_NULL_CALLS = [
    ("f!(x)", [("f", "f!(x)")]),
    ("f!!(x)", [("f", "f!!(x)")]),
    ("f!?.(x)", [("f", "f!?.(x)")]),
    ("f!`x`", [("f", "f!`x`")]),
    ("f!<T>(x)", [("f", "f!<T>(x)")]),
    ("f/* c */!(x)", [("f", "f/* c */!(x)")]),
    ("this.f!(x)", [("this.f", "this.f!(x)")]),
    ("a.b!.c!(x)", [("a.b!.c", "a.b!.c!(x)")]),
    ("f()!(x)", [("f", "f()"), ("f()", "f()!(x)")]),
    (
        "f!(x)!.g!(h!(y))",
        [("f", "f!(x)"), ("f!(x)!.g", "f!(x)!.g!(h!(y))"), ("h", "h!(y)")],
    ),
    ("await f!(x)", [("f", "f!(x)")]),
    ("!f!(x)", [("f", "f!(x)")]),
    ("!a.b!<T>(x)", [("a.b", "a.b!<T>(x)")]),
    ("!a!.b(x)", [("a!.b", "a!.b(x)")]),
    ("!a!.b().c()", [("a!.b", "a!.b()"), ("a!.b().c", "a!.b().c()")]),
    ("x + f!(y)", [("f", "f!(y)")]),
    ("x + a!.b(y)", [("a!.b", "a!.b(y)")]),
    ("x || a.b[0]!.c(y)", [("a.b[0]!.c", "a.b[0]!.c(y)")]),
    ("x + a!.b<T>(y)", [("a!.b", "a!.b<T>(y)")]),
    ("x! < f!(y)", [("f", "f!(y)")]),
    ("typeof -f!(x)", [("f", "f!(x)")]),
    ("!f!", []),
    ("(!f)!(x)", []),
    ("(f!)(x)", [("f", "(f!)(x)")]),
    ("(f)(x)", [("f", "(f)(x)")]),
    # TypeScript constructs ``a!.b``, so this is no call of a method.
    ("new a!.b(x)", [("a!.b", "new a!.b(x)")]),
    ("new a!.b!(x)", [("a!.b", "new a!.b!(x)")]),
    ("x + new a!.b![0]!.c!<T>(y)", [("a!.b![0]!.c", "new a!.b![0]!.c!<T>(y)")]),
    ("new a(x).b!(y)", [("a", "new a(x)"), ("new a(x).b", "new a(x).b!(y)")]),
    ("new a!(x).b!(y)", [("a", "new a!(x)"), ("new a!(x).b", "new a!(x).b!(y)")]),
    # But a template belongs to the callee, so ``new`` constructs its result.
    ("new a!.b`x`", [("a!.b", "a!.b`x`")]),
    ("new a!.b`x`(y)", [("a!.b", "a!.b`x`")]),
    ("new a!`x`.c!(y)", [("a", "a!`x`"), ("a!`x`.c", "new a!`x`.c!(y)")]),
    ("new a!`x`!.c`y`", [("a", "a!`x`"), ("a!`x`!.c", "a!`x`!.c`y`")]),
    ("(new a!`x`)(y)", [("a", "a!`x`")]),
    ("new a!(x).b`y`", [("a", "new a!(x)"), ("new a!(x).b", "new a!(x).b`y`")]),
    # Arguments belong to the last ``new`` that has none yet.
    ("new new a!().b!()", [("a", "new a!()"), ("new a!().b", "new new a!().b!()")]),
    ("new a!()()", [("a", "new a!()")]),
    ("(new a!())()", [("a", "new a!()")]),
    ("new new a!.b()`x`", [("a!.b", "new a!.b()")]),
    ("new new a!().b!`x`", [("a", "new a!()"), ("new a!().b", "new a!().b!`x`")]),
    (
        "new new a!()().b!()",
        [("a", "new a!()"), ("new new a!()().b", "new new a!()().b!()")],
    ),
    (
        "new new new a()().b()",
        [("a", "new a()"), ("new new a()().b", "new new new a()().b()")],
    ),
    (
        "new new new a!().b!()",
        [("a", "new a!()"), ("new a!().b", "new new a!().b!()")],
    ),
    (
        "new new new a!()().b!`tag`",
        [("a", "new a!()"), ("new new a!()().b", "new new a!()().b!`tag`")],
    ),
    (
        "new new a!()()().b!()",
        [("a", "new a!()"), ("new new a!()()().b", "new new a!()()().b!()")],
    ),
    # Comparisons that the grammar reads as calls.
    ("a! < +1 > (b)", []),
    ("x + a! < +1 > (b)", []),
    ("!a! < typeof f!(x) > (b)", [("f", "f!(x)")]),
]


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(("expression", "expected"), NON_NULL_CALLS)
def test_the_operator_after_the_callee_is_not_part_of_it(
    language, expression, expected
):
    assert _calls(language, expression) == expected


@pytest.mark.parametrize(("language", "ext"), LANGUAGES[1:])
@pytest.mark.parametrize("depth", [1, 2, 3])
@pytest.mark.parametrize("assertion", ["", "!"])
@pytest.mark.parametrize(
    ("suffix", "kind"), [("()", "method"), ("`tag`", "tagged_template")]
)
def test_member_after_all_constructor_arguments(
    tmp_path, language, ext, depth, assertion, suffix, kind
):
    receiver = "new " * depth + f"a{assertion}.make{assertion}" + "()" * depth
    reference = receiver + ".b"
    expression = reference + assertion + suffix
    path = tmp_path / f"caller.{ext}"
    source = f"function run() {{ {expression}; }}"
    path.write_text(source, encoding="utf-8")
    start = source.index(expression)
    end = start + len(expression)
    (chunk,) = chunk_file(path, language)
    (site,) = [
        c
        for c in chunk.metadata["call_spans"]
        if c["start"] == start and c["end"] == end
    ]
    assert (site["raw_reference"], site["type"]) == (reference, kind)
    (edge,) = [
        e
        for e in extract_symbol_graph(path, language)["relationships"]
        if e["type"] == "calls" and e["location"]["byte_end"] == end
    ]
    assert (edge["reference"], edge["call_kind"]) == (reference, kind)
    (edge,) = [
        e
        for e in extract_boundary_ir(path, language)["edges"]
        if e["type"] == "calls" and e["location"]["byte_end"] == end
    ]
    assert (edge["reference"], edge["location"]["byte_start"]) == (reference, start)


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize("terminator", ["\n", "\r", "\r\n", "\u2028", "\u2029"])
@pytest.mark.parametrize("comment", [False, True])
def test_constructor_bang_after_line_terminator(language, terminator, comment):
    trivia = f"/*{terminator}*/" if comment else terminator
    for callee in ("a", "a.b"):
        assert _calls(language, f"new {callee}{trivia}!(x)") == [
            (callee, f"new {callee}")
        ]
    reference = f"a!{trivia}.b"
    assert _calls(language, f"new {reference}(x)") == [
        (reference, f"new {reference}(x)")
    ]


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize("expression", ["f<T>!(x)", "f\n!(x)"])
def test_bang_after_plain_callee_does_not_start_a_call(language, expression):
    assert _calls(language, expression) == []


@pytest.mark.parametrize(("language", "ext"), LANGUAGES[1:])
@pytest.mark.parametrize(
    ("expression", "reference", "text", "offset"),
    [
        ("new new ns.ok/*\n*/!(x)", "ns.ok", "new ns.ok", 4),
        ("new a<T>/*\n*/!(x)", "a", "new a<T>", 0),
        ("new new a/*\n*/!!(x)", "a", "new a", 4),
        ("new a!<T>!`tag`", "a", "new a!", 0),
        ("new a!<T>!(x)", "a", "new a!", 0),
        ("new a<T>!(x)", "a", "new a", 0),
        ("new a<T>\n!(x)", "a", "new a<T>", 0),
        ("new C<T\n[0]>(b)", "C", "new C", 0),
        ('new C<import("node:module").T[0] && x>(b)', "C", "new C", 0),
        ('new C<import("node:module").T[0] || x>(b)', "C", "new C", 0),
    ],
)
def test_only_arguments_that_continue_a_constructor_are_recorded(
    tmp_path, language, ext, expression, reference, text, offset
):
    source = f"function run() {{ {expression}; }}"
    start = source.index(expression) + offset
    end = start + len(text)
    assert source[start:end] == text
    path = tmp_path / f"use.{ext}"
    path.write_text(source, encoding="utf-8")
    (chunk,) = chunk_file(path, language)
    (record,) = chunk.metadata["call_spans"]
    assert (
        record["type"],
        record["raw_reference"],
        record["start"],
        record["end"],
    ) == ("constructor", reference, start, end)
    graph = extract_symbol_graph(path, language)
    (edge,) = [edge for edge in graph["relationships"] if edge["type"] == "calls"]
    assert (edge["call_kind"], edge["reference"]) == ("constructor", reference)
    boundary = extract_boundary_ir(path, language)
    (edge,) = [edge for edge in boundary["edges"] if edge["type"] == "calls"]
    assert (
        edge["reference"],
        edge["location"]["byte_start"],
        edge["location"]["byte_end"],
    ) == (reference, start, end)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("<T>f(x)", [("f", "f(x)")]),
        ("<T>f<U>(x)", [("f", "f<U>(x)")]),
        ("<T>f!(x)", [("f", "f!(x)")]),
        ("<T>a.b!<U>(x)", [("a.b", "a.b!<U>(x)")]),
        ("<T>a!.b(x)", [("a!.b", "a!.b(x)")]),
        ("<T>f(x)!.g()", [("f", "f(x)"), ("f(x)!.g", "f(x)!.g()")]),
        ("!<T>/* c */<U>f!(x)", [("f", "f!(x)")]),
        ("<T>!f!(x)", [("f", "f!(x)")]),
        ("(<T>f)!(x)", [("f", "(<T>f)!(x)")]),
        ("(<T>f)(x)", [("f", "(<T>f)(x)")]),
        ("<T>f!", []),
    ],
)
def test_a_type_before_the_callee_is_not_part_of_it(expression, expected):
    # In TSX, ``<T>`` starts an element.
    assert _calls("typescript", expression) == expected


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("new new a().b`x`", [("a", "new a()"), ("new a().b", "new a().b`x`")]),
        ("new new a().b`x`(y)", [("a", "new a()"), ("new a().b", "new a().b`x`")]),
        ("(new a).b(x)", [("(new a).b", "(new a).b(x)"), ("a", "new a")]),
        ("new a().b(x)", [("a", "new a()"), ("new a().b", "new a().b(x)")]),
        ("new a.b(x)", [("a.b", "new a.b(x)")]),
    ],
)
@pytest.mark.parametrize("language", ["javascript", "typescript", "tsx"])
def test_a_template_after_new_is_called(language, expression, expected):
    assert _calls(language, expression) == expected


def test_a_constructed_member_is_no_call_of_a_method():
    # JavaScript constructs ``(new a()).b``, but the grammar reads a call.
    assert _calls("javascript", "new new a().b(x)") == [("a", "new a()")]


@pytest.mark.parametrize("operator", ["", "await "])
def test_long_type_arguments_do_not_reach_the_recursion_limit(operator):
    union = " | ".join(f"'v{i}'" for i in range(700))
    source = f"async function run() {{ return {operator}f<{union}>(x); }}"
    (chunk,) = chunk_text(source, "typescript", "a.ts")
    assert (chunk.node_type, chunk.metadata["calls"]) == ("function_declaration", ["f"])


def test_operator_is_not_in_the_name_of_a_callable_result():
    source = "async function run(é) { return await f<T>()(); }"
    (chunk,) = chunk_text(source, "typescript", "a.ts")
    assert chunk.metadata["calls"] == ["f<T>()", "f"]


@pytest.mark.parametrize("ext", ["ts", "tsx"])
@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
@pytest.mark.parametrize("operator", ["await ", "!", "x + "])
def test_type_arguments_and_assertions_do_not_change_the_edge(
    tmp_path, ext, mode, operator
):
    (tmp_path / f"one.{ext}").write_text("export function f(x) { return x; }\n")
    (tmp_path / f"two.{ext}").write_text("export function f(y) { return 2; }\n")
    edges = []
    for call in ("f(x)", "f<T>(x)", "f!(x)"):
        (tmp_path / f"use.{ext}").write_text(
            f'import {{ f }} from "./one";\n'
            f"export async function run(x) {{ return {operator}{call}; }}\n"
        )
        graph = extract_symbol_graph(tmp_path, call_resolution=mode)
        ir = extract_boundary_ir(tmp_path, call_resolution=mode)
        edges.append(
            [
                (edge["resolution"], edge["candidates"], edge[target])
                for rows, target in (
                    (graph["relationships"], "to"),
                    (ir["edges"], "target"),
                )
                for edge in rows
                if edge["type"] == "calls"
            ]
        )
    assert edges[0] == edges[1] == edges[2]
    resolutions = [resolution for resolution, _, _ in edges[1]]
    assert resolutions == ["resolved" if mode == "imports" else "ambiguous"] * 2


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        # The grammar puts ``!`` and both argument lists outside the ``new``.
        ("new a!(x)?.(y)", [("a", "new a")]),
        ("new a<T>[0](x)", [("a", "new a")]),
        ("new a<T><U>(x)", [("a", "new a")]),
        ("new new a<T>[0](x)", [("a", "new a")]),
        ("new a!<T || b>`x`", [("a", "new a!")]),
        ("new new a!`x`", [("a", "a!`x`")]),
        ("f<T || b>(x)", []),
        ("new Date - start!", [("Date", "new Date")]),
        ("new a + b!(x)", [("a", "new a"), ("b", "b!(x)")]),
        ("new a && b!.c()", [("a", "new a"), ("b!.c", "b!.c()")]),
        (
            "new a + b<T>!(x).c()",
            [("a", "new a"), ("(x).c", "(x).c()")],
        ),
        ("new a!<T>!(x).b()", [("a", "new a!"), ("(x).b", "(x).b()")]),
        (
            "new a!<T>!(x).m(y).n(z)",
            [
                ("a", "new a!"),
                ("(x).m", "(x).m(y)"),
                ("(x).m(y).n", "(x).m(y).n(z)"),
            ],
        ),
        ("f<{ [a && b]: string }>(x)", [("f", "f<{ [a && b]: string }>(x)")]),
        ("new f<{ [a || b]: T }>(x)", [("f", "new f<{ [a || b]: T }>(x)")]),
        ("f<Box\n<T[0]>>(b)", []),
        ("new C<Box\n<T[0]>>(b)", [("C", "new C")]),
        ("f<T extends U ? A : B>(b)", [("f", "f<T extends U ? A : B>(b)")]),
        # An operator before the callee, also with types after the method.
        (
            "await new a!<T>!(x).b<T>()",
            [("a", "new a!"), ("(x).b", "(x).b<T>()")],
        ),
        ("-new a!<T>!(x).b<T>()", [("a", "new a!"), ("(x).b", "(x).b<T>()")]),
        # Nothing takes type arguments after a cast or ``++``.
        ("a as any < T[0] > (b).d()", [("(b).d", "(b).d()")]),
        ("a satisfies number < T > (b).d()", [("(b).d", "(b).d()")]),
        ("a++ < T > (b).d()", [("(b).d", "(b).d()")]),
        ("a as T\n<U[0]>(b).d()", [("(b).d", "(b).d()")]),
        ("a satisfies T\n<U>`x`.d()", [("`x`.d", "`x`.d()")]),
        (
            "a as T\n<U>(b).d().e()",
            [("(b).d", "(b).d()"), ("(b).d().e", "(b).d().e()")],
        ),
        ("a as T\n[0](b).d()", [("[0](b).d", "[0](b).d()")]),
        ("(a as any)<T>(b)", [("a", "(a as any)<T>(b)")]),
        # Both constructors have their arguments before ``.d``.
        ("new new A()()!.d", [("A", "new A()")]),
        (
            "new new a()<T>\n[b]!.d()",
            [
                ("a", "new a()"),
                ("new a()<T>\n[b]!.d", "new new a()<T>\n[b]!.d()"),
            ],
        ),
        ("a++<T>\n[b]!.d()", [("[b]!.d", "[b]!.d()")]),
        (
            "new new a() + new b!.d!()",
            [("a", "new a()"), ("b!.d", "new b!.d!()")],
        ),
    ],
)
def test_a_constructor_is_dropped_only_if_other_arguments_are_its_own(
    language, expression, expected
):
    assert sorted(_calls(language, expression)) == sorted(expected)


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("rest", "is_list"),
    [
        (";", True),
        ("()", True),
        (".b;", True),
        (" || b;", True),
        (" != b;", True),
        (" as T;", True),
        ("\nb;", True),
        (" // x\n[b];", True),
        (" + b;", False),
        (" - b;", False),
        ("\n+ b;", False),
        ("[b];", False),
        (" !b;", False),
        ("/* x */ b;", False),
    ],
)
def test_what_follows_type_arguments_decides_whether_they_are_some(
    language, rest, is_list
):
    # ``canFollowTypeArgumentsInExpression`` in TypeScript 5.9.
    (record,) = _calls(language, f"new C<T>{rest}")
    end = "()" if rest == "()" else ""
    assert record == ("C", f"new C<T>{end}" if is_list else "new C")


@pytest.mark.parametrize("language", ["javascript", "typescript", "tsx"])
@pytest.mark.parametrize(
    ("expression", "reference"),
    [
        ("new this.new", "this.new"),
        ("new (obj).new", "(obj).new"),
        ("new obj[0].new", "obj[0].new"),
        ("new this.new(x)", "this.new"),
    ],
)
def test_a_constructed_property_can_be_named_new(language, expression, reference):
    assert _calls(language, expression) == [(reference, expression)]


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("new a as T\n`t`", [("a", "new a")]),
        ("new a.b satisfies T\n`t`", [("a.b", "new a.b")]),
        ("x = new a! as T<U>\n`t`", [("a", "new a!")]),
        ("new a as T as U\n`t`", [("a", "new a")]),
        ("new a as T\n`t`.d()", [("`t`.d", "`t`.d()"), ("a", "new a")]),
    ],
)
def test_the_line_after_a_cast_keeps_the_constructor(language, expression, expected):
    assert _calls(language, expression) == expected


@pytest.mark.parametrize("cast", ["as T", "as A | B", "satisfies T"])
@pytest.mark.parametrize("before", ["const p =", "p.q =", "return", "f();"])
@pytest.mark.parametrize(
    "after",
    [
        "[b, c] = [c, b]",
        "[b[0], b[1]] = [b[1], b[0]]",
        "[await b]",
        "<any>window.b = 1",
        "`t`.length",
    ],
)
def test_a_statement_on_the_line_after_a_cast_keeps_the_constructor(
    before, cast, after
):
    source = f"async function run() {{\n  {before} new a.b {cast}\n  {after}\n}}"
    (function,) = [
        chunk
        for chunk in chunk_text(source, "typescript", "a.ts")
        if chunk.node_type == "function_declaration"
    ]
    (span,) = [
        span
        for span in function.metadata["call_spans"]
        if span["type"] == "constructor"
    ]
    assert span["raw_reference"] == "a.b"
    assert source[span["start"] : span["end"]] == "new a.b"
