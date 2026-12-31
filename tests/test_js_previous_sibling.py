"""The node before a declaration, without a search through all of its siblings."""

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
