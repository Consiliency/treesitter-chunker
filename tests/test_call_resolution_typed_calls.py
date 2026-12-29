"""Calls with type arguments after an operator (Consiliency/treesitter-chunker#1068).

The grammar reads ``await ns.f<T>(x)`` as ``(await ns.f)<T>(x)``. The scope facts
must treat it as a call, like ``await ns.f(x)``. The grammar reads ``!ns.f!(x)`` as
``((!ns.f)!)(x)`` (Consiliency/treesitter-chunker#1075).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from chunker.boundary import extract_boundary_ir
from chunker.call_resolution.js_scope import analyze
from chunker.metadata.languages.javascript import JavaScriptMetadataExtractor
from chunker.parser import get_parser
from chunker.symbol_graph import extract_symbol_graph

if TYPE_CHECKING:
    from pathlib import Path

IMPORTS = """import * as ns from "./one";
import { createRequire } from "module";
const r = createRequire(import.meta.url);
"""
OPERATORS = [
    "await ",
    "!",
    "typeof ",
    "void ",
    "a + ",
    "a === ",
    "null == ",
    "a && ",
    "!await ",
    "a + !",
]


def _facts(source: str) -> dict[str, Any]:
    facts = _facts_in("typescript", source)
    assert _facts_in("tsx", source) == facts
    return facts


def _facts_in(language: str, source: str) -> dict[str, Any]:
    data = source.encode()
    root = get_parser(language).parse(data).root_node
    assert not root.has_error
    calls = JavaScriptMetadataExtractor(language).extract_calls(root, data)
    facts = analyze(
        root,
        data,
        language,
        [
            {
                "callee_byte_start": call["callee_start"],
                "callee_byte_end": call["callee_end"],
            }
            for call in calls
        ],
    )
    facts["bindings"] = [
        (outcome["outcome"], outcome.get("binding", {}).get("member"))
        for outcome in facts["bindings"].values()
    ]
    return facts


@pytest.mark.parametrize(
    ("asserted", "plain", "expected"),
    [
        ("new window!.Function('return 1')", "new window.Function('return 1')", True),
        ("new Function!('return 1')", "new Function('return 1')", True),
        ("new ns!.f!(x)", "new ns.f(x)", False),
        ("new (ns)!.f(x)", "new (ns).f(x)", False),
        ("new (ns as object)!.f(x)", "new (ns as object).f(x)", False),
    ],
)
def test_non_null_constructor_scope_facts(asserted: str, plain: str, expected: bool):
    asserted_facts = _facts(IMPORTS + asserted)
    assert asserted_facts == _facts(IMPORTS + plain)
    assert ("evaluator" in asserted_facts["module_bindings"]["shutoff"]) == expected


@pytest.mark.parametrize("suffix", ["ts", "tsx"])
def test_non_null_namespace_constructor_resolves(tmp_path: Path, suffix: str):
    (tmp_path / f"one.{suffix}").write_text(
        "export function Make() {}\n", encoding="utf-8"
    )
    (tmp_path / f"use.{suffix}").write_text(
        'import * as ns from "./one";\n'
        "export function run() { new ns.Make(); new ns!.Make!(); }\n",
        encoding="utf-8",
    )
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    calls = [edge for edge in graph["relationships"] if edge["type"] == "calls"]
    assert [
        (edge["reference"], edge["call_kind"], edge["resolution"]) for edge in calls
    ] == [
        ("ns.Make", "constructor", "resolved"),
        ("ns!.Make", "constructor", "resolved"),
    ]
    assert calls[0]["to"] == calls[1]["to"]
    assert graph["symbol_lookup"][calls[0]["to"]]["name"] == "Make"


@pytest.mark.parametrize(
    ("expression", "cause"),
    [
        ('f<import("node:vm").T/*\n*/[0]>(b)', "evaluator"),
        ('f<import("node:vm").T/*\n*/[0][1]>(b)', "evaluator"),
        ('f<import("node:vm").T[0]/*\n*/[1]>(b)', "evaluator"),
        ('f<import("node:vm").T, import("x").M\n[0]>(b)', "evaluator"),
        ('f<import("x").M\n[0], import("node:vm").T>(b)', "evaluator"),
        ('f<import("node:vm").T | import("x").M\n[0]>(b)', "evaluator"),
        ('f<(import("node:vm").T)\n[0]>(b)', "evaluator"),
        ('f<import("node:vm").T, M\n[]>(b)', "evaluator"),
        ('new C<import("node:module").T[0] && x>(b)', "module-system"),
        ('new C<import("node:module").T[0] || x>(b)', "module-system"),
        ('new C<import("node:module").T\n[0]>(b)', "module-system"),
        ('new C<import("node:module").T>!(b)', "module-system"),
        ('new C<import("node:module").T[0]> + b', "module-system"),
        ('new C<import("node:module").T[0]> - b', "module-system"),
        ('new C<import("node:module").T[0]>[b]', "module-system"),
        ('new C<import("node:vm").T[0]><U>(b)', "evaluator"),
        ('f<Box\n<import("node:module").T[0]>>(b)', "module-system"),
        ('a++ <import("node:module").T[0]>(b)', "module-system"),
        ('new a.b<import("node:module").T<A>>!(b)', "module-system"),
        ('a as any < import("node:module").T[0] > (b).d()', "module-system"),
        ('a satisfies number < import("node:vm").T[0] > (b).d()', "evaluator"),
        ('a as T\n<import("node:module").T[0]> + b', "module-system"),
        ('a satisfies T\n<import("node:vm").T[0]> + b', "evaluator"),
        ('a as typeof b\n<import("node:vm").T[0]> + b', "evaluator"),
        ('a as T\n[import("node:module").T[0]]', "module-system"),
        ('a as T\n[0] | import("node:module").T', "module-system"),
        ('a as { b: B }\n[import("node:module").T]', "module-system"),
        ('a as T\n[0] | (() => import("node:module").T)', "module-system"),
        ('a /*\n*/as T[import("node:module").T]', "module-system"),
        ('type Z = A/*\n*/ [import("node:module").T[0]]', "module-system"),
        ('type /*\n*/Z = A [import("node:vm").T[0]]', "evaluator"),
        ('a as B<A>[A\n extends import("node:vm").T ? B : C]', "evaluator"),
        ('a as T[(a: any) => a\n is import("node:vm").T]', "evaluator"),
        ('interface\n I extends B<import("node:vm").T> {}', "evaluator"),
        ('new a!<T>!(jest).mock("./one")', "unresolvable-writer"),
        ('new a + b<T>!(vi).mock("./one")', "unresolvable-writer"),
        ('new a!<T>!(require)("./one")', "unresolvable-writer"),
        ('new a!<T>!(jest.mock)("./one")', "unresolvable-writer"),
        ('new a + b<T>!(window.setTimeout)("s")', "unresolvable-writer"),
        ("new a!<T>!(ns.f)(b)", "unresolvable-writer"),
        ('new a!<T>!(0, eval)("s")', "unresolvable-writer"),
        ('a as T\n<U>(window).setTimeout("s")', "unresolvable-writer"),
        ('a as T\n(window as any).setTimeout("s")', "unresolvable-writer"),
        ('a as T\n(window.setTimeout)("s")', "unresolvable-writer"),
        ('a as T\n(setTimeout)("s")', "unresolvable-writer"),
        ('a as T\n(window as any).eval("s")', "unresolvable-writer"),
        ("a as T\n(window as any)[b](a)", "unresolvable-writer"),
        ('a as T\n(globalThis as any).window.setTimeout("s")', "unresolvable-writer"),
        ("a as T\n(jest as any).mock(b)", "unresolvable-writer"),
        ('f<import("node:module").T\n[0]>', "module-system"),
        ('const g = f<import("node:module").T\n[0]>', "module-system"),
        (
            'f<(a: import("node:module").M\n[0]) => import("node:module").M\n[0]>(1)',
            "module-system",
        ),
        ('a++ < import("node:module").T[0] > (b)', "module-system"),
    ],
)
def test_ambiguous_import_lookup_keeps_loader_shutoff(tmp_path, expression, cause):
    (tmp_path / "one.ts").write_text("export function f() {}", encoding="utf-8")
    source = (
        'import * as ns from "./one";\n'
        f"function run(a, b) {{ {expression}; ns.f(); }}"
    )
    (tmp_path / "use.ts").write_text(source, encoding="utf-8")
    assert cause in _facts(source)["module_bindings"]["shutoff"]
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    calls = [edge for edge in graph["relationships"] if edge["type"] == "calls"]
    assert all(edge["reference"] != "f" for edge in calls)
    (ns_call,) = [edge for edge in calls if edge["reference"] == "ns.f"]
    assert ns_call["resolution"] == "unresolved"
    boundary = extract_boundary_ir(tmp_path, call_resolution="imports")
    (ns_edge,) = [
        edge
        for edge in boundary["edges"]
        if edge["type"] == "calls" and edge["reference"] == "ns.f"
    ]
    assert ns_edge["resolution"] == "unresolved"


@pytest.mark.parametrize(
    "statement",
    [
        'import type M = require("node:module")',
        'export type { createRequire } from "node:module"',
        'type T = import("node:vm").T[0]',
        'let x = f<import("node:vm").T[0]>(b)',
        'vi.importActual<typeof import("./one")>("./one")',
        'new C<[typeof import("node:vm"), keyof import("node:module").T]>(b)',
        'const g = f<(readonly import("node:vm").T[]) | Box<import("node:vm").T[-1]>>',
        'f<Box<import("node:module").M>>(b)',
        'f<[this, import("node:vm").T?, ...import("node:vm").T[]]>(b)',
        'f<[head: this, tail?: import("node:vm").T]>(b)',
        'f<typeof import("node:vm").T<X>>(b)',
        'f<{ a: import("node:vm").T; [k: string]: import("./one").T }>(b)',
        'f<(a: import("node:vm").T) => import("node:module").T>(b)',
        'f<A extends import("node:vm").T ? B : C>(b)',
        'g(f<import("node:vm").T>, b)',
        'f()<import("node:vm").T>(b)',
        'const h = f<import("node:vm").T> || c',
        'f<{ [import("node:vm")]: A }>(b)',
        'let y: { [import("node:vm")]: A }',
        'interface X { [import("node:vm").k]: A }',
        "((b) => { a as T\n<U>(b).d(); })",
        'const h = a as Box<import("node:vm").T>',
        'const h = a as Box<import("node:vm").T>\n[0]',
        'const h = a satisfies A[0] | import("node:vm").T[]',
        'const h = a && (b as { x: A[]; y: import("node:vm").T })',
        'type X = { a: A\n[key: string]: import("node:vm").T }',
        'class X implements B\n<import("node:vm").T> {}',
        'interface X extends B\n<import("node:vm").T> {}',
    ],
)
def test_erased_imports_keep_namespace_resolution(tmp_path, statement):
    (tmp_path / "one.ts").write_text("export function f() {}", encoding="utf-8")
    source = (
        'import * as ns from "./one";\n' + statement + ";\nfunction run() { ns.f(); }"
    )
    (tmp_path / "use.ts").write_text(source, encoding="utf-8")
    assert not _facts(source)["module_bindings"]["shutoff"]
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    (ns_call,) = [
        edge for edge in graph["relationships"] if edge.get("reference") == "ns.f"
    ]
    assert ns_call["resolution"] == "resolved"


@pytest.mark.parametrize("owner", ["f<{}>(b)", "new C<{}>(b)", "const g = f<{}>"])
@pytest.mark.parametrize("trivia", ["\n", "/*\n*/"])
def test_nested_generic_after_line_break_keeps_loader_guard(tmp_path, owner, trivia):
    (tmp_path / "one.ts").write_text("export function f() {}", encoding="utf-8")
    expression = owner.format(f'Box{trivia}<import("node:module").M>')
    imports = 'import * as ns from "./one";\n'
    (tmp_path / "use.ts").write_text(
        imports + f"function run(b) {{ {expression}; ns.f(); }}",
        encoding="utf-8",
    )
    for edges in (
        extract_symbol_graph(tmp_path, call_resolution="imports")["relationships"],
        extract_boundary_ir(tmp_path, call_resolution="imports")["edges"],
    ):
        (edge,) = [edge for edge in edges if edge.get("reference") == "ns.f"]
        assert edge["resolution"] == "unresolved"


TYPE_POSITIONS = [
    "let x: TYPE;",
    "function f(x: unknown): x is TYPE { return true; }",
    "function f(x: unknown): asserts x is TYPE {}",
    "type F = (x: unknown) => x is TYPE;",
    "type F = (x: unknown) => asserts x is TYPE;",
    "function f(): TYPE { throw 0; }",
    "const f = (): TYPE => { throw 0; };",
    "class C implements TYPE {}",
    "interface I extends Base<TYPE> {}",
    "class C extends Base<TYPE> {}",
    "class C<T extends TYPE> {}",
    "type A<T = TYPE> = T;",
    "interface I { [k: TYPE]: unknown }",
    "type M = { [K in TYPE]: unknown };",
    "type M = { [K in string as TYPE]+?: TYPE };",
    "type C = string extends TYPE ? TYPE : never;",
    "type I<T> = T extends infer X extends TYPE ? X : never;",
    "type A = [head: TYPE, ...rest: TYPE];",
    "type S = `label:${TYPE}`;",
    "type L = TYPE[0];",
    "type Q = typeof TYPE;",
    "type O = keyof TYPE;",
    "declare function f(): TYPE;",
    "declare module.exports: TYPE;",
    "declare namespace N { enum E { A } type T = TYPE; }",
    "abstract class C { abstract readonly x: TYPE; abstract m(): TYPE; }",
    "interface I { f(this: TYPE): this; g(): this is TYPE; }",
    "const a = x satisfies TYPE;",
    "const a = x as TYPE;",
    "const a = f<TYPE>;",
    "f<TYPE>(x);",
    "new C<TYPE>(x);",
]


@pytest.mark.parametrize("position", TYPE_POSITIONS)
@pytest.mark.parametrize("specifier", ["node:module", "node:vm", "./svc"])
@pytest.mark.parametrize("array", ["", "[]"])
def test_imports_in_type_slots_are_erased(position, specifier, array):
    source = position.replace("TYPE", f'import("{specifier}").T{array}')
    bindings = _facts(source)["module_bindings"]
    assert not bindings["shutoff"]
    assert specifier not in bindings["taints"]


@pytest.mark.parametrize("specifier", ["node:module", "node:vm", "./svc"])
@pytest.mark.parametrize("array", ["", "[]"])
def test_angle_type_assertion_is_erased_in_typescript(specifier, array):
    source = f'const x = <import("{specifier}").T{array}>value;'
    bindings = _facts_in("typescript", source)["module_bindings"]
    assert not bindings["shutoff"]
    assert specifier not in bindings["taints"]


@pytest.mark.parametrize(
    "position",
    [
        "class C extends (await LOAD).B {}",
        "function f(x: number = LOAD): void {}",
        "type T = { f(x = LOAD): void };",
        "class C { [LOAD](): void {} }",
        "class C { @decorate(LOAD) f(): void {} }",
        "const x = LOAD as string;",
        "const x = LOAD satisfies string;",
        "const x = typeof LOAD;",
        "const x = `value: ${LOAD}`;",
        "enum E { A = LOAD }",
        "namespace N { export const x = LOAD; }",
    ],
)
@pytest.mark.parametrize(
    ("specifier", "cause"),
    [("node:module", "module-system"), ("node:vm", "evaluator"), ("./svc", None)],
)
def test_value_expressions_inside_type_syntax_still_load(position, specifier, cause):
    source = position.replace("LOAD", f'import("{specifier}")')
    bindings = _facts("export {};\n" + source)["module_bindings"]
    if cause is None:
        assert specifier in bindings["taints"]
    else:
        assert cause in bindings["shutoff"]


def test_type_predicate_does_not_taint_cross_file_calls(tmp_path):
    (tmp_path / "svc.ts").write_text(
        "export function target() {}\nexport interface T {}\n", encoding="utf-8"
    )
    (tmp_path / "use.ts").write_text(
        'import { target } from "./svc";\nimport * as ns from "./svc";\n'
        'function isT(x: unknown): x is import("./svc").T[] { return true; }\n'
        "function run() { target(); ns.target(); }\n",
        encoding="utf-8",
    )
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    edges = {
        e["reference"]: e["resolution"]
        for e in graph["relationships"]
        if e["type"] == "calls"
    }
    assert edges == {"target": "resolved", "ns.target": "resolved"}


@pytest.mark.parametrize("head", [IMPORTS, ""], ids=["module", "script"])
@pytest.mark.parametrize(
    "call",
    [
        "ns.f<T>(x)",
        "(ns.f)<T>(x)",
        "eval<T>(x)",
        "(eval)<T>(x)",
        "window<T>(x)",
        "document.defaultView<T>(x)",
        "setTimeout<T>('x')",
        "setTimeout<T>(() => 1)",
        "window.setTimeout<T>(x)",
        "x.constructor<T>('s')",
        "Object.keys<T>(x)",
        "Object.assign<T>(window, x)",
        "Object.assign.call<T>(null, window, x)",
        "Reflect.apply<T>(Object.assign, null, [window])",
        "require<T>('./three')",
        "require<T>(x)",
        "require.resolve<T>('./three')",
        "process<T>(1)",
        "module<T>(x)",
        "require.main<T>(x)",
        "r<T>('./four')",
        "r.resolve<T>('./four')",
        "jest.mock<T>('./five')",
    ],
)
def test_the_facts_do_not_depend_on_type_arguments(call: str, head: str) -> None:
    for operator in ("<any>", "!<any>"):
        # In TSX, ``<any>`` starts an element.
        typed = f"{head}async function run(x, a) {{ return {operator}{call}; }}\n"
        facts = _facts_in("typescript", typed.replace("<T>", ""))
        for ending in ("<T>", "!", "!<T>"):
            source = typed.replace("<T>", ending)
            assert _facts_in("typescript", source) == facts, (operator, ending)
    for operator in OPERATORS:
        typed = f"{head}async function run(x, a) {{ return {operator}{call}; }}\n"
        facts = _facts(typed.replace("<T>", ""))
        assert _facts(typed) == facts, operator
        assert _facts(typed.replace("<T>", "!")) == facts, operator
        assert _facts(typed.replace("<T>", "!<T>")) == facts, operator


@pytest.mark.parametrize(
    "call",
    [
        "h<T>()",
        "ns.f<T>(x)",
        "window.f<T>(x)",
        "exports.f<T>(x)",
        "process.cwd<T>()",
        "import.meta.f<T>()",
        "f<T>()",
    ],
)
@pytest.mark.parametrize("operator", ["++", "--", "delete ", "typeof ++"])
def test_a_change_of_a_result_does_not_change_the_function(
    operator: str, call: str
) -> None:
    # The path from ``import.meta`` is only used if the file does not change it.
    head = f'{IMPORTS}import {{ f }} from "./six";\nr("./four");\n'
    for start in (head, ""):
        typed = f"{start}function h() {{}}\nfunction run(x) {{ {operator}{call}.n; }}\n"
        facts = _facts(typed.replace("<T>", ""))
        assert _facts(typed) == _facts(typed.replace("<T>", "!")) == facts


@pytest.mark.parametrize(
    "call",
    [
        "Object.assign<T>(this, x)",
        "Object.assign.call<T>(/* c */ null, this, x)",
        "Object.assign.call<T>(/* c */ this, {}, x)",
        "Object.assign.bind<T>(null)<T>(this, x)",
        "Object.assign.bind<T>(null)[x](this, x)",
    ],
)
def test_a_property_writer_is_found(call: str) -> None:
    # Only the check of the writer finds this ``this``.
    for operator in OPERATORS:
        source = f"class K {{ m(x, a) {{ return {operator}{call}; }} }}\n"
        assert _facts(source)["script_globals"] == ["*", "K"], operator
    assert _facts("class K { m(x) { return x(this, x); } }\n")["script_globals"] == [
        "K"
    ]


@pytest.mark.parametrize("mode", ["structural", "imports"])
@pytest.mark.parametrize("ext", ["ts", "tsx"])
@pytest.mark.parametrize("name", ["h", "h!", "(window as any).h", "(window as any).h!"])
def test_a_comparison_does_not_hide_an_update(
    tmp_path: Path, name: str, ext: str, mode: str
) -> None:
    # The grammar reads ``++h < +1 > (x)`` as ``(++h)<+1>(x)``.
    (tmp_path / f"use.{ext}").write_text(
        f"function h() {{}}\nfunction run(x) {{ ++{name} < +1 > (x); h(); }}\n"
    )
    (tmp_path / f"other.{ext}").write_text("export function h() { return 0; }\n")
    graph = extract_symbol_graph(tmp_path, call_resolution=mode)
    assert [
        (edge["reference"], edge["resolution"])
        for edge in graph["relationships"]
        if edge["type"] == "calls"
    ] == [("h", "ambiguous")]


@pytest.mark.parametrize("ending", ["", "!", "!!", "!<T>"])
@pytest.mark.parametrize("operator", ["new ", "!new ", "x + new "])
def test_a_template_after_new_calls_the_function(operator: str, ending: str) -> None:
    source = f"{IMPORTS}function run(x) {{ return {operator}ns.f{ending}`x`; }}\n"
    assert _facts(source)["module_bindings"]["ns_uses"] == [["./one", "f", "call"]]


@pytest.mark.parametrize("type_arguments", ["", "<T>", "!", "!<T>"])
@pytest.mark.parametrize("operator", ["", "await ", "!"])
def test_a_namespace_call_keeps_the_check_of_this(
    tmp_path: Path, operator: str, type_arguments: str
) -> None:
    files = {
        "one.ts": "export function f(x) { return this; }\n"
        "export function g(x) { return x; }\n",
        "two.ts": "export function f(x) { return x; }\n"
        "export function g(x) { return x; }\n",
        "use.ts": 'import * as ns from "./one";\nimport { g } from "./one";\n'
        "export async function run(x) "
        f"{{ g(x); return {operator}ns.f{type_arguments}(x); }}\n",
    }
    for name, source in files.items():
        (tmp_path / name).write_text(source, encoding="utf-8")
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    calls = {
        edge["reference"]: edge["resolution"]
        for edge in graph["relationships"]
        if edge["type"] == "calls"
    }
    assert calls == {"g": "ambiguous", "ns.f": "unresolved"}


@pytest.mark.parametrize("before", ["new a + ", "new ns.A && ", "new Date === "])
@pytest.mark.parametrize("after", ["", ".b()", "[0]"])
@pytest.mark.parametrize(
    "call",
    [
        'jest.mock!("./svc")',
        "vi.mock!(x)",
        'require!("./svc")',
        'setTimeout!("s")',
        "ns.fn!(x)",
    ],
)
def test_a_call_after_a_constructor_keeps_its_guard(before, after, call):
    # The grammar reads ``new a + f!(x)`` as ``new ((a + f)!)(x)``.
    def guards(expression: str) -> set[object]:
        facts = _facts(f'import * as ns from "./one"; {expression};')["module_bindings"]
        return {
            *facts["shutoff"],
            *facts["taints"],
            *(tuple(use) for use in facts["ns_uses"]),
        }

    alone = guards(call)
    assert alone
    assert alone <= guards(f"{before}{call}{after}")


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    "statement",
    [
        "(field as HTMLInputElement).value = b.email",
        "(field as HTMLInputElement).focus()",
        '(document.getElementById("a") as HTMLInputElement).value = b.email',
        "(document.body).append(b)",
        "(this as any).total = 1",
        "(this as any)[b] = 1",
        "(window as any).total = 1",
        "(window as any).setTimeout(() => b(), 5)",
        "(window as any).setTimeout(b, 5)",
        "(field as any).setTimeout('s')",
        "(jest as any).fn()",
        "(field.mock)('./one')",
        "(console as any).log(b)",
        "(globalThis as any).window.document.title = b.email",
        '(window as any).self?.localStorage.setItem("e", b)',
        "(this as any).window[b] = 1",
        '(vi as any).doMock("./config", () => b)',
        '(jest as any).mock("lodash")',
        "(jest.mock)('./config')",
    ],
)
def test_an_ordinary_statement_after_a_cast_keeps_links(tmp_path, language, statement):
    """The grammar reads ``(field)`` after ``a as T`` on the line before as arguments."""
    suffix = "tsx" if language == "tsx" else "ts"
    (tmp_path / "one.ts").write_text("export function f() {}", encoding="utf-8")
    source = (
        'import * as ns from "./one";\n'
        'const field = document.getElementById("email")!;\n'
        f"export function run(a, b) {{ const p = a as T\n{statement}\n ns.f(); }}"
    )
    (tmp_path / f"use.{suffix}").write_text(source, encoding="utf-8")
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    (ns_call,) = [
        edge
        for edge in graph["relationships"]
        if edge["type"] == "calls" and edge["reference"] == "ns.f"
    ]
    assert ns_call["resolution"] == "resolved"


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize("name", ["jest", "vi"])
@pytest.mark.parametrize("call", ["({} as any).mock", "({}.mock)", "({}).doMock"])
def test_a_mock_after_a_cast_withholds_links_to_its_module(
    tmp_path, language, name, call
):
    suffix = "tsx" if language == "tsx" else "ts"
    for module in ("one", "two"):
        (tmp_path / f"{module}.ts").write_text(
            "export function f() {}", encoding="utf-8"
        )
    source = (
        'import * as one from "./one";\nimport * as two from "./two";\n'
        f"export function run(a) {{ const p = a as T\n{call.format(name)}"
        '("./one")\n one.f(); two.f(); }'
    )
    (tmp_path / f"use.{suffix}").write_text(source, encoding="utf-8")
    graph = extract_symbol_graph(tmp_path, call_resolution="imports")
    found = {
        edge["reference"]: edge["resolution"]
        for edge in graph["relationships"]
        if edge["type"] == "calls" and edge["reference"].endswith(".f")
    }
    assert found == {"one.f": "unresolved", "two.f": "resolved"}
