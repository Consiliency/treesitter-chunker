from chunker.core import chunk_text


def _find_function(chunks, name: str):
    matches = [
        chunk
        for chunk in chunks
        if chunk.qualified_route == [f"function_definition:{name}"]
    ]
    assert len(matches) == 1
    return matches[0]


def test_stability_across_edits():
    source = """\
def stable_function():
    pass
"""
    source2 = """\

def stable_function():
    pass
"""
    chunks1 = chunk_text(source, "python", "stability.py")
    chunks2 = chunk_text(source2, "python", "stability.py")

    chunk1 = _find_function(chunks1, "stable_function")
    chunk2 = _find_function(chunks2, "stable_function")

    assert chunk2.byte_start == chunk1.byte_start + 1
    assert chunk1.definition_id
    assert chunk2.definition_id == chunk1.definition_id
    assert chunk2.node_id != chunk1.node_id
    assert chunk2.chunk_id != chunk1.chunk_id
