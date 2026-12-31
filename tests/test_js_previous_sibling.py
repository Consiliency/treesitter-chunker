"""The neighbours of a declaration, without a search through all of them each time."""

from types import SimpleNamespace

import pytest

from chunker import get_parser
from chunker.metadata.languages.javascript import JavaScriptMetadataExtractor
from chunker.metadata.languages.typescript import TypeScriptMetadataExtractor

SOURCE = """/** First. */
function one() {}
// Plain.
function two() {}
/** Third. */
export async function three() {}
/** Away. */

async function four() {}
class K {
  /** Method. */
  async run() {}
  /* No doc. */ stop() {}
  static async go() {}
}
const o = { /** Key. */ async a() {}, b: async () => 1 };
function (
/** After an error. */
let x = async x => x;
"""


def nodes(root):
    pending = [root]
    while pending:
        node = pending.pop()
        yield node
        pending.extend(reversed(node.children))


@pytest.mark.parametrize(
    ("language", "extractor"),
    [
        ("javascript", JavaScriptMetadataExtractor("javascript")),
        ("typescript", TypeScriptMetadataExtractor("typescript")),
        ("tsx", TypeScriptMetadataExtractor("tsx")),
    ],
)
def test_the_answers_are_those_of_a_search(language, extractor):
    source = SOURCE.encode()
    docs = set()
    for parent in nodes(get_parser(language).parse(source).root_node):
        previous = None
        for node in parent.children:
            assert node.prev_sibling == previous
            doc = extractor.extract_docstring(node, source)
            if previous is not None and previous.type == "comment":
                text = source[previous.start_byte : previous.end_byte]
                assert bool(doc) == text.startswith(b"/**")
            else:
                assert doc is None
            docs.add(doc)
            text = source[node.start_byte : node.end_byte].strip()
            is_async = previous is not None and previous.type == "async"
            assert extractor._has_async_modifier(node, source) == (
                is_async or text.startswith(b"async ")
            )
            previous = node
    names = ("First.", "Third.", "Away.", "Method.", "Key.", "After an error.")
    assert {f"/** {name} */" for name in names} <= docs


def test_no_search_through_the_siblings():
    extractor = JavaScriptMetadataExtractor("javascript")

    class Node(SimpleNamespace):
        @property
        def parent(self):
            raise AssertionError("The siblings are read again for every declaration.")

    source = b"/** Doc. */ f"
    comment = Node(type="comment", start_byte=0, end_byte=11, prev_sibling=None)
    node = Node(type="identifier", start_byte=12, end_byte=13, prev_sibling=comment)
    assert extractor.extract_docstring(node, source) == "/** Doc. */"
    assert not extractor._has_async_modifier(node, source)


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(
    ("source", "found"),
    [
        ("abstract class A { abstract a(): void; abstract b() {} c() {} }", 0),
        ("class A { abstract x = function () {}; abstract y = () => 1; }", 2),
        ("type C = abstract new () => A; function f() {}", 0),
        ("interface I { abstract new (): A; m(): void }", 0),
        ("abstract\nfunction f() {}", 0),
        ("const o = { abstract a() {}, b() {} };", 0),
        (
            "abstract bar(): void; foo() {} function f() {} "
            "abstract export get x() { return 1; }",
            1,
        ),
    ],
)
def test_abstract_is_found_where_a_search_finds_it(language, source, found):
    raw = source.encode()
    functions = 0
    for parent in nodes(get_parser(language).parse(raw).root_node):
        after = False
        for node in parent.children:
            answer = TypeScriptMetadataExtractor._is_abstract_method(node, raw)
            assert answer == after, (parent.type, node.type)
            after = after or node.type == "abstract"
            functions += answer and any(
                kind in node.type for kind in ("function_", "arrow", "method_def")
            )
    assert functions >= found


def test_no_search_for_abstract_in_a_file_or_class():
    class Parent(SimpleNamespace):
        @property
        def children(self):
            raise AssertionError("The siblings are read again for every declaration.")

    for kind in ("program", "class_body", "statement_block", "object"):
        node = SimpleNamespace(parent=Parent(type=kind), start_byte=9)
        assert not TypeScriptMetadataExtractor._is_abstract_method(node, b"")
