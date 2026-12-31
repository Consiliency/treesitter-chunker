"""The same walks read the metadata of a chunk and of all chunks inside it."""

from __future__ import annotations

from abc import ABCMeta
from dataclasses import asdict, dataclass

import pytest

from chunker import core, get_parser
from chunker.metadata import MetadataExtractorFactory, metrics
from chunker.metadata import extractor as extractors
from chunker.metadata.languages import PythonMetadataExtractor, javascript

JS = """
import a, { b } from "c";
export function outer(p, q) {
  const r = require("s");
  class K extends p.L {
    m(x) { if (x && q || r) { for (const y of x) { this.m(y); } } return new K(x).n(); }
    get o() { return new new T()(1); }
  }
  function outer(t) {
    const u = (v) => { while (v) { switch (v) { case 1: outer(v); } } };
    const aa = new function ab() { return new p.q.S; }().ac(1);
    return new (function w() { return new p.q.R; })().z(1);
  }
  return function () { return new class { s() { return new N; } }().s`x`; };
}
export const f1 = () => new A.B, g1 = async function* h1(i) { yield* i(); };
new (class C1 { c() { return new D; } })(2);
"""
TS = (
    JS
    + """
import type { T1, T2 } from "t";
namespace N1 {
  export interface I<A> extends T1<A> { m(a: T2): void; }
  export abstract class Q<A> { @d() e(a: A): I<A> { return f<A>(a!)!; } }
}
"""
)
PY = """
import os
@d.e(1)
class A(B):
    from c import f
    x: int = f()
    def m(self, a, *b, c=1, d: int = 2):
        def m(y):
            if y and a or b:
                for i in m(y):
                    with g(i) as h: h.j([k for k in y if k], {n: 1 for n in b})
            return (m)(y)
        try: return m(a)
        except E: return lambda z: self.m(z)
"""
C = """
#include <a.h>
typedef struct S { int x; } S;
static int *f(int a) { struct T { int y; } t; int b = g(a), *c = &b; return h(t.y, c); }
"""
CPP = """
namespace n { class A : B { public: A() : b(1) { f<int>(2); } struct C { int m() { return
new_(new D(3))->e(); } }; int q(int z) { auto l = [&](int w) { return z ? w : q(w); }; } }; }
"""
GO = """
package p
import ( "a"; b "c" )
type ( T struct{ x int }; u interface{ M() } )
func (t *T) M(k int) { v, w := f(k); var y = func() { t.M(w) }; const Z = 1; y(); a.B[int](v) }
"""
RUST = """
use a::b;
mod m { use c::d; pub struct S; impl S { pub fn f(&self, g: u8) -> u8 { let h = i(g); fn j() {
println!("{}", k(1)); } j(); self.f(h) } } }
"""
SOURCES = {
    "javascript": JS,
    "typescript": TS,
    "tsx": TS,
    "python": PY,
    "c": C,
    "cpp": CPP,
    "go": GO,
    "rust": RUST,
}
# A syntax error inside a chunk that has chunks around or in it.
BROKEN = {
    "javascript": JS.replace("this.m(y);", "this.m(y] = ;"),
    "typescript": TS.replace("this.m(y);", "this.m(y] = ;"),
    "tsx": TS.replace("this.m(y);", "this.m(y] = ;"),
    "python": PY.replace("return m(a)", "return m(a) b(]"),
    "c": C.replace("return h(", "return ] h("),
    "cpp": CPP.replace("int m() { return", "int m() { ] return"),
    "go": GO.replace("t.M(w)", "t.M(w) ]"),
    "rust": RUST.replace("j(); self", "j() ] ; self"),
}


@pytest.mark.parametrize("sources", [SOURCES, BROKEN], ids=["valid", "broken"])
@pytest.mark.parametrize("language", SOURCES)
def test_the_shared_walks_read_the_same(sources: dict[str, str], language: str) -> None:
    syntax = core._MetadataSyntax()
    chunks = core.chunk_text(sources[language], language, _syntax=syntax)
    assert len(chunks) > 2
    assert any(chunk.parent_chunk_id for chunk in chunks)
    errors = [syntax.nodes[id(chunk)].has_error for chunk in chunks]
    assert any(errors) == (sources is BROKEN)
    for chunk in chunks:
        node = syntax.nodes[id(chunk)]
        # New ones have read nothing ahead, so each method walks through the node.
        extractor = MetadataExtractorFactory.create_extractor(language)
        analyzer = MetadataExtractorFactory.create_analyzer(language)
        assert extractor is not None
        found = chunk.metadata
        source = syntax.source
        assert found["dependencies"] == sorted(
            extractor.extract_dependencies(node, source)
        )
        assert found.get("imports", []) == extractor.extract_imports(node, source)
        assert found.get("exports", []) == sorted(
            extractor.extract_exports(node, source)
        )
        assert found.get("call_spans", []) == extractor.extract_calls(node, source)
        if analyzer is not None:
            assert found["complexity"] == asdict(
                analyzer.analyze_complexity(node, source)
            )


@pytest.mark.parametrize("language", ["javascript", "typescript", "python"])
def test_chunks_inside_a_chunk_need_no_walks(
    language: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    walks: list[str] = []
    for module, name in (
        (extractors, "SubtreeFacts"),
        (javascript, "_CallSites"),
        (metrics, "_Complexity"),
    ):
        original = getattr(module, name)

        def count(*args, name=name, original=original):
            walks.append(name)
            return original(*args)

        monkeypatch.setattr(module, name, count)
    chunks = core.chunk_text(SOURCES[language], language)
    outermost = [chunk for chunk in chunks if not chunk.parent_chunk_id]
    assert len(chunks) > 2 * len(outermost)
    assert walks.count("SubtreeFacts") == len(outermost)
    assert walks.count("_Complexity") == len(outermost)
    # Only the chunk directly after ``new`` needs its own walk for calls.
    calls = 0 if language == "python" else len(outermost) + 1
    assert walks.count("_CallSites") == calls


def test_the_complexity_of_a_nested_function_is_its_own() -> None:
    source = (
        "def outer(a):\n"
        "    if a:\n"
        "        def inner(b):\n"
        "            for c in b:\n"
        "                if c:\n"
        "                    inner(c)\n"
    )
    outer, inner = core.chunk_text(source, "python")
    alone = core.chunk_text(
        "def inner(b):\n" + source.split("def inner(b):\n")[1], "python"
    )
    assert inner.metadata["complexity"] == alone[0].metadata["complexity"]
    assert outer.metadata["complexity"]["nesting_depth"] == 4


@pytest.mark.parametrize("language", ["javascript", "python"])
def test_another_view_of_the_tree_does_not_get_the_same_facts(language: str) -> None:
    source = {"javascript": b"function f(){g();}\n", "python": b"def f(): g()\n"}[
        language
    ]
    tree = get_parser(language).parse(source)
    first = tree.root_node.named_children[0]
    shifted = tree.root_node_with_offset(len(source), (1, 0))
    assert shifted is not None
    second = shifted.named_children[0]
    extractor = MetadataExtractorFactory.create_extractor(language)
    extractor._read_ahead(first, source * 2, lambda _kind: True)
    (before,) = extractor.extract_calls(first, source * 2)
    (after,) = extractor.extract_calls(second, source * 2)
    assert after["start"] == before["start"] + len(source)


def _register(monkeypatch: pytest.MonkeyPatch, table: str, language: str, cls) -> None:
    classes = getattr(MetadataExtractorFactory, table)
    monkeypatch.setitem(classes, language, cls)


class _NoHash(ABCMeta):
    __hash__ = None  # type: ignore[assignment]


@dataclass(frozen=True)
class _ReadOnly(PythonMetadataExtractor):
    language: str


class _Unhashable(PythonMetadataExtractor, metaclass=_NoHash):
    pass


class _Outside(PythonMetadataExtractor):
    """Leaves out what is in inner functions."""

    def _walk_tree(self, node, callback, depth=0):
        if depth and node.type == "function_definition":
            return
        callback(node, depth)
        for child in node.children:
            self._walk_tree(child, callback, depth + 1)


@pytest.mark.parametrize(
    ("cls", "calls"),
    [(_ReadOnly, ["g", "k"]), (_Unhashable, ["g", "k"]), (_Outside, ["k"])],
)
def test_a_registered_extractor_works_as_before(
    monkeypatch: pytest.MonkeyPatch, cls: type, calls: list[str]
) -> None:
    _register(monkeypatch, "_extractors", "python", cls)
    outer = core.chunk_text("def f():\n    def h(): g()\n    k()\n", "python")[0]
    assert outer.metadata["calls"] == outer.metadata["dependencies"] == calls


def test_a_registered_extractor_can_keep_and_claim_calls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Tracing(javascript.JavaScriptMetadataExtractor):
        def __init__(self, language):
            super().__init__(language)
            self._calls = []
            self._facts = {}

        def _extract_calls_at(self, node, source, calls, pending, claimed, outer_new):
            super()._extract_calls_at(node, source, calls, pending, claimed, outer_new)
            if node.type == "new_expression":
                claimed.add(node.start_byte)

        def extract_calls(self, node, source):
            result = super().extract_calls(node, source)
            self._calls.extend(result)
            return result

    _register(monkeypatch, "_extractors", "javascript", Tracing)
    (chunk,) = core.chunk_text("function f(){g(); new A;}", "javascript")
    assert chunk.metadata["calls"] == ["g"]


def test_a_registered_analyzer_keeps_its_own_rules(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class NoRecursion(javascript.JavaScriptComplexityAnalyzer):
        def _is_recursive_call(self, node, parent_function_names):
            return False

    class Fixed(metrics.BaseComplexityAnalyzer):
        def __init__(self):
            self.language = "javascript"

        def calculate_cyclomatic_complexity(self, node):
            return 7

        def calculate_cognitive_complexity(self, node):
            return 4

        def calculate_nesting_depth(self, node):
            return 3

    def complexity() -> list[int]:
        (chunk,) = core.chunk_text("function f(){g()}", "javascript")
        return list(chunk.metadata["complexity"].values())[:3]

    assert complexity() == [1, 1, 1]
    _register(monkeypatch, "_analyzers", "javascript", NoRecursion)
    assert complexity() == [1, 0, 1]
    _register(monkeypatch, "_analyzers", "javascript", Fixed)
    assert complexity() == [7, 4, 3]
