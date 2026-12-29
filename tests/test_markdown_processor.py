"""Tests for the Markdown processor.

This module tests the MarkdownProcessor's ability to:
- Parse Markdown structure
- Identify natural boundaries
- Preserve atomic elements (code blocks, tables)
- Handle various Markdown features
- Apply smart chunking with overlap
"""

from pathlib import Path

import pytest

from chunker.processors import ConfigProcessor, ProcessorConfig, TextChunk
from chunker.processors.markdown import MarkdownProcessor
from chunker.types import CodeChunk


class TestMarkdownProcessor:
    """Test suite for MarkdownProcessor."""

    @pytest.fixture
    def processor(self):
        """Create a default processor instance."""
        return MarkdownProcessor()

    @pytest.fixture
    def custom_processor(self):
        """Create a processor with custom configuration."""
        config = ProcessorConfig(
            max_chunk_size=500,
            min_chunk_size=50,
            overlap_size=50,
            preserve_structure=True,
        )
        return MarkdownProcessor(config)

    @staticmethod
    def test_can_process_markdown_files(processor):
        """Test file type detection."""
        assert processor.can_process("README.md", "# Hello")
        assert processor.can_process("doc.markdown", "# Hello")
        assert processor.can_process("notes.mdown", "# Hello")
        assert processor.can_process("guide.mkd", "# Hello")
        assert processor.can_process("README", "# Hello\n\n## World")
        assert processor.can_process("doc.txt", "```python\ncode\n```")
        assert not processor.can_process("doc.txt", "```inline code```")
        assert processor.can_process("notes", "- List item\n- Another item")
        assert not processor.can_process("script.py", "def hello():\n    pass")
        assert not processor.can_process("data.json", '{"key": "value"}')

    @staticmethod
    def test_extract_structure_headers(processor):
        """Test header extraction."""
        content = """# Main Title

## Section 1
Content here.

### Subsection 1.1
More content.

## Section 2
Final content.

#### Deep Section
###### Very Deep Section
"""
        structure = processor.extract_structure(content)
        assert len(structure["headers"]) == 6
        assert structure["headers"][0].level == 1
        assert structure["headers"][0].metadata["title"] == "Main Title"
        assert structure["headers"][1].level == 2
        assert structure["headers"][2].level == 3
        assert structure["headers"][4].level == 4
        assert structure["headers"][5].level == 6
        assert len(structure["toc"]) == 6
        assert structure["toc"][0]["level"] == 1
        assert structure["toc"][0]["title"] == "Main Title"

    @staticmethod
    def test_extract_structure_code_blocks(processor):
        """Test code block extraction."""
        content = """# Code Examples

Here's some Python:

```python
def hello():
    print("Hello, World!")
```

And some JavaScript:

```javascript
console.log("Hello");
```

Inline code `example` should not be extracted.
"""
        structure = processor.extract_structure(content)
        assert len(structure["code_blocks"]) == 2
        assert structure["code_blocks"][0].type == "code_block"
        assert "def hello():" in structure["code_blocks"][0].metadata["code"]
        assert "console.log" in structure["code_blocks"][1].metadata["code"]

    @staticmethod
    def test_extract_structure_tables(processor):
        """Test table extraction."""
        content = """# Data

| Column 1 | Column 2 | Column 3 |
|----------|----------|----------|
| Data 1   | Data 2   | Data 3   |
| Data 4   | Data 5   | Data 6   |

Another paragraph.

| Name | Age |
|------|-----|
| John | 30  |
"""
        structure = processor.extract_structure(content)
        assert len(structure["tables"]) == 2
        assert structure["tables"][0].type == "table"
        assert "Column 1" in structure["tables"][0].content
        assert "Name" in structure["tables"][1].content

    @staticmethod
    def test_extract_structure_lists(processor):
        """Test list extraction with nesting."""
        content = """# Lists

- Item 1
- Item 2
  - Nested 2.1
  - Nested 2.2
    - Deep nested
- Item 3

1. Ordered item
2. Another ordered
   1. Nested ordered
"""
        structure = processor.extract_structure(content)
        lists = structure["lists"]
        assert len(lists) > 0
        levels = [item.level for item in lists]
        assert 1 in levels
        assert 2 in levels
        assert 3 in levels

    @staticmethod
    def test_extract_structure_front_matter(processor):
        """Test front matter extraction."""
        content = """---
title: My Document
author: John Doe
date: 2024-01-01
---

# Main Content

This is the document.
"""
        structure = processor.extract_structure(content)
        assert structure["front_matter"] is not None
        assert structure["front_matter"].type == "front_matter"
        assert "title: My Document" in structure["front_matter"].metadata["raw"]

    @staticmethod
    def test_find_boundaries_respects_atomic(processor):
        """Test that boundaries respect atomic elements."""
        content = """# Section 1

Paragraph content.

```python
def long_function():
    # This is a very long function
    # that should not be split
    for i in range(100):
        print(i)
    return True
```

More content after code.
"""
        processor.extract_structure(content)
        boundaries = processor.find_boundaries(content)
        code_boundaries = [b for b in boundaries if b[2] == "code_block"]
        assert len(code_boundaries) == 1
        start, end, _ = code_boundaries[0]
        code_content = content[start:end]
        assert code_content.startswith("```python")
        assert code_content.strip().endswith("```")

    @staticmethod
    def test_find_boundaries_header_boundaries(processor):
        """Test that headers create natural boundaries."""
        content = """# Header 1

Content under header 1.

## Header 2

Content under header 2.

### Header 3

Content under header 3.
"""
        processor.extract_structure(content)
        boundaries = processor.find_boundaries(content)
        header_boundaries = [b for b in boundaries if "header" in b[2]]
        assert len(header_boundaries) >= 3

    @staticmethod
    def test_create_chunks_basic(processor):
        """Test basic chunk creation."""
        content = """# Document Title

This is the introduction paragraph with some content.

## Section 1

This section has multiple paragraphs.

Here is the second paragraph with more details.

## Section 2

Final section with content.
"""
        chunks = processor.process(content, "test.md")
        assert len(chunks) > 0
        assert all(isinstance(chunk, CodeChunk) for chunk in chunks)
        chunk_types = [chunk.node_type for chunk in chunks]
        assert any("section" in t for t in chunk_types)

    @classmethod
    def test_create_chunks_preserves_code_blocks(cls, processor):
        """Test that code blocks are never split."""
        content = """# Code Example

Here's a long code block:

```python
def very_long_function_with_many_lines():
    # Line 1
    # Line 2
    # Line 3
    # Line 4
    # Line 5
    # Line 6
    # Line 7
    # Line 8
    # Line 9
    # Line 10
    result = [i * 2 for i in range(100) if i % 2 == 0]        else:
            result.append(i * 3)
    return result
```

Content after code.
"""
        config = ProcessorConfig(max_chunk_size=100)
        processor = MarkdownProcessor(config)
        chunks = processor.process(content, "test.md")
        code_chunks = [c for c in chunks if c.node_type == "code_block"]
        assert len(code_chunks) >= 1
        for chunk in code_chunks:
            assert chunk.content.strip().startswith("```")
            assert chunk.content.strip().endswith("```")

    @classmethod
    def test_create_chunks_preserves_tables(cls, processor):
        """Test that tables are never split."""
        content = """# Data

Here's a table:

| Column A | Column B | Column C | Column D |
|----------|----------|----------|----------|
| Data 1   | Data 2   | Data 3   | Data 4   |
| Data 5   | Data 6   | Data 7   | Data 8   |
| Data 9   | Data 10  | Data 11  | Data 12  |
| Data 13  | Data 14  | Data 15  | Data 16  |

Content after table.
"""
        config = ProcessorConfig(max_chunk_size=50)
        processor = MarkdownProcessor(config)
        chunks = processor.process(content, "test.md")
        table_chunks = [c for c in chunks if c.node_type == "table"]
        assert len(table_chunks) >= 1
        for chunk in table_chunks:
            if "[...]" in chunk.content:
                continue
            lines = chunk.content.strip().split("\n")
            non_empty_lines = [
                line for line in lines if line.strip() and line.strip() != "[...]"
            ]
            assert len(non_empty_lines) >= 3
            assert "|" in non_empty_lines[0]
            assert "|" in non_empty_lines[1]
            assert all("|" in line for line in non_empty_lines[2:] if line.strip())

    @staticmethod
    def test_apply_overlap(custom_processor):
        """Test overlap application between chunks."""
        content = """# Section 1

This is the first section with some content that should be long enough to create multiple chunks when we use a small chunk size.

## Section 2

This is the second section that should be in a different chunk. The overlap from the previous chunk should appear here.

## Section 3

And this is the third section for testing overlap behavior.
"""
        chunks = custom_processor.process(content, "test.md")
        if len(chunks) > 1:
            for i in range(1, len(chunks)):
                chunk = chunks[i]
                if "has_overlap" in chunk.metadata:
                    assert chunk.metadata["has_overlap"]
                    assert "[...]" in chunk.content

    @classmethod
    def test_validate_chunk(cls):
        """Test chunk validation."""
        config = ProcessorConfig(min_chunk_size=10)
        processor = MarkdownProcessor(config)
        valid_chunk = CodeChunk(
            content="# Header\n\nContent here.",
            start_line=1,
            end_line=3,
            node_type="section_h1",
            language="markdown",
            file_path="test.md",
            byte_start=0,
            byte_end=25,
            parent_context="",
            metadata={"tokens": 4},
        )
        assert processor.validate_chunk(valid_chunk)
        short_chunk = CodeChunk(
            content="Hi",
            start_line=1,
            end_line=1,
            node_type="paragraph",
            language="markdown",
            file_path="test.md",
            byte_start=0,
            byte_end=2,
            parent_context="",
            metadata={"tokens": 1},
        )
        assert not processor.validate_chunk(short_chunk)
        bad_code = CodeChunk(
            content="```python\ncode here",
            start_line=1,
            end_line=2,
            node_type="code_block",
            language="markdown",
            file_path="test.md",
            byte_start=0,
            byte_end=20,
            parent_context="",
            metadata={"tokens": 3},
        )
        assert not processor.validate_chunk(bad_code)

    @staticmethod
    def test_complex_markdown_document(processor):
        """Test processing a complex Markdown document."""
        content = """---
title: Complex Document
author: Test Author
tags: [python, testing, documentation]
---

# Complex Markdown Document

This document tests various Markdown features.

## Table of Contents

- [Introduction](#introduction)
- [Code Examples](#code-examples)
- [Data Tables](#data-tables)
- [Nested Lists](#nested-lists)

## Introduction

This is a paragraph with **bold text**, *italic text*, and `inline code`.

> This is a blockquote that might span
> multiple lines and should be handled
> appropriately by the processor.

## Code Examples

Here's a Python example:

```python
class MarkdownProcessor:
    def __init__(self):
        self.config = {}

    def process(self, content):
        # Process the content
        return chunks
```

And a JavaScript example:

```javascript
function processMarkdown(content) {
    const lines = content.split('\\n');
    return lines.map(line => parse(line));
}
```

## Data Tables

| Feature | Supported | Notes |
|---------|-----------|-------|
| Headers | Yes | H1-H6 |
| Code Blocks | Yes | Fenced |
| Tables | Yes | GFM style |
| Lists | Yes | Nested |

## Nested Lists

1. First item
   - Nested bullet
   - Another nested bullet
     1. Deep nested ordered
     2. Another deep nested
2. Second item
   - With bullets
3. Third item

## Links and References

Here are some [inline links](https://example.com) and reference-style links [like this][ref].

[ref]: https://example.com/reference "Reference Title"

---

Footer content with horizontal rule above.
"""
        chunks = processor.process(content, "complex.md")
        assert len(chunks) > 1
        assert any("front_matter" in c.node_type for c in chunks)
        code_chunks = [c for c in chunks if c.node_type == "code_block"]
        assert len(code_chunks) >= 2
        table_chunks = [c for c in chunks if c.node_type == "table"]
        assert len(table_chunks) >= 1
        for chunk in chunks:
            assert "segment_types" in chunk.metadata
            assert "dominant_type" in chunk.metadata

    @classmethod
    def test_malformed_markdown_handling(cls):
        """Test handling of malformed Markdown."""
        config = ProcessorConfig(min_chunk_size=10)
        processor = MarkdownProcessor(config)
        content1 = """# Test

```python
def unclosed():
    pass

More content without closing fence.
"""
        chunks1 = processor.process(content1, "malformed1.md")
        assert len(chunks1) > 0
        content2 = "# Test\n\n| Col1 | Col2 |\n| Data without separator row |\n\nNormal content.\n"
        chunks2 = processor.process(content2, "malformed2.md")
        assert len(chunks2) > 0

    @staticmethod
    def test_empty_document(processor):
        """Test handling of empty or minimal documents."""
        chunks1 = processor.process("", "empty.md")
        assert len(chunks1) == 0
        chunks2 = processor.process("   \n\n   \n", "whitespace.md")
        assert len(chunks2) == 0
        chunks3 = processor.process("Just one line.", "single.md")
        assert len(chunks3) <= 1

    @staticmethod
    def test_special_markdown_features(processor):
        """Test handling of special Markdown features."""
        content = """# Special Features

## Task Lists

- [x] Completed task
- [ ] Incomplete task
- [x] Another completed task

## Footnotes

Here's a sentence with a footnote[^1].

[^1]: This is the footnote content.

## Definition Lists

Term 1
:   Definition for term 1

Term 2
:   Definition for term 2
:   Additional definition

## HTML Comments

<!-- This is an HTML comment -->

Regular content here.

<!--
Multi-line
HTML comment
-->

## Math Blocks

$$
E = mc^2
$$

Inline math: $x = y^2$
"""
        chunks = processor.process(content, "special.md")
        assert len(chunks) > 0
        full_content = "".join(c.content for c in chunks)
        assert "[x] Completed task" in full_content
        assert "[^1]" in full_content
        assert "E = mc^2" in full_content


def assert_source_spans(source, chunks):
    source_bytes = source.encode("utf-8")
    nonblank_lines = []
    previous_end = 0
    for chunk in chunks:
        assert previous_end <= chunk.byte_start < chunk.byte_end <= len(source_bytes)
        assert source_bytes[chunk.byte_start : chunk.byte_end] == chunk.content.encode(
            "utf-8",
        )
        assert chunk.start_line == source_bytes.count(b"\n", 0, chunk.byte_start) + 1
        assert chunk.end_line == source_bytes.count(b"\n", 0, chunk.byte_end - 1) + 1
        nonblank_lines.extend(
            line for line in chunk.content.splitlines() if line.strip()
        )
        previous_end = chunk.byte_end
    assert nonblank_lines == [line for line in source.splitlines() if line.strip()]


@pytest.mark.parametrize(
    ("source", "chunk_size", "expected"),
    [
        pytest.param(
            "---\ntitle: Note\n---\n\n# Body\n",
            50,
            [("front_matter", "---\ntitle: Note\n---\n"), ("section_h1", "\n# Body\n")],
            id="front-matter",
        ),
        pytest.param(
            "Intro\n\n---\n\nBody\n\n---\n\nEnd",
            50,
            [("documentation", "Intro\n\n---\n\nBody\n\n---\n\nEnd")],
            id="horizontal-rules",
        ),
        pytest.param(
            "```\nkept\n```\n---\n\nx",
            1,
            [
                ("code_block", "```\nkept\n```"),
                ("documentation", "\n---\n\n"),
                ("documentation", "x"),
            ],
            id="short-nonblank-chunks",
        ),
        pytest.param(
            "  ```py\n  one\n  ```\n```sh\ntwo\n```",
            50,
            [
                ("code_block", "  ```py\n  one\n  ```"),
                ("code_block", "```sh\ntwo\n```"),
            ],
            id="indented-fence-followed-by-another-fence",
        ),
        pytest.param(
            "- Example\n    ````md\n    ```py\n    one\n    ```\n    ````\nAfter",
            50,
            [
                ("documentation", "- Example\n"),
                ("code_block", "    ````md\n    ```py\n    one\n    ```\n    ````"),
                ("documentation", "\nAfter"),
            ],
            id="nested-fences-in-a-list",
        ),
        pytest.param(
            "~~~sh title=demo\n# code\n```\n~~~~ \nAfter",
            50,
            [
                ("code_block", "~~~sh title=demo\n# code\n```\n~~~~ "),
                ("documentation", "\nAfter"),
            ],
            id="tilde-fence",
        ),
        pytest.param(
            "```md\n\n# code\n\n| H |\n|---|\n| V |",
            1,
            [("code_block", "```md\n\n# code\n\n| H |\n|---|\n| V |")],
            id="unclosed-fence-with-markdown-looking-code",
        ),
        pytest.param(
            "```\n```\n```py",
            50,
            [("code_block", "```\n```"), ("code_block", "```py")],
            id="empty-fence-followed-by-unclosed-opener-at-eof",
        ),
        pytest.param(
            "| H |\n|---|\n| V |",
            50,
            [("table", "| H |\n|---|\n| V |")],
            id="table-at-eof",
        ),
        pytest.param(
            "---\ntitle: Note\n---\n| H |\n|---|\n| V |\n```\ncode\n```",
            50,
            [
                ("front_matter", "---\ntitle: Note\n---\n"),
                ("table", "| H |\n|---|\n| V |\n"),
                ("code_block", "```\ncode\n```"),
            ],
            id="front-matter-then-table-then-fence",
        ),
        pytest.param(
            "---\ntitle: Note\n---\n```\ncode\n```",
            50,
            [
                ("front_matter", "---\ntitle: Note\n---\n"),
                ("code_block", "```\ncode\n```"),
            ],
            id="front-matter-then-fence",
        ),
        pytest.param(
            "---\r\ntitle: Note\r\n---\r\n| H |\r\n|---|\r\n| V |\r\n```\r\ncode\r\n```",
            50,
            [
                ("front_matter", "---\r\ntitle: Note\r\n---\r\n"),
                ("table", "| H |\r\n|---|\r\n| V |\r\n"),
                ("code_block", "```\r\ncode\r\n```"),
            ],
            id="crlf-elements",
        ),
        pytest.param(
            "one two\r\n \t\r\nthree four\r\n",
            2,
            [
                ("documentation", "one two\r\n \t\r\n"),
                ("documentation", "three four\r\n"),
            ],
            id="crlf-paragraphs",
        ),
        pytest.param(
            "café\n```\né🙂\n```",
            50,
            [("documentation", "café\n"), ("code_block", "```\né🙂\n```")],
            id="utf8",
        ),
        *(
            pytest.param(
                f"{marker}```py\n{pad}x = 1\n{pad}```\n\n# Next\nbody\n",
                50,
                [
                    ("code_block", f"{marker}```py\n{pad}x = 1\n{pad}```"),
                    ("section_h1", "\n\n# Next\nbody\n"),
                ],
                id=f"fence-after-{marker!r}",
            )
            for marker, pad in [
                ("- ", "  "),
                ("* ", "  "),
                ("1. ", "   "),
                ("2) ", "   "),
                ("  - ", "    "),
                ("- 1. ", "     "),
                ("-\t", "\t"),
                ("\ufeff", ""),
            ]
        ),
        *(
            pytest.param(
                f"```py\ns = '''\n{line}\n'''\n```\n\n# Next\nbody\n",
                50,
                [
                    ("code_block", f"```py\ns = '''\n{line}\n'''\n```"),
                    ("section_h1", "\n\n# Next\nbody\n"),
                ],
                id=f"no-closing-fence-{line!r}",
            )
            for line in ["    ```", "\t```", "- ```", "x```", "``", "~~~", "```py"]
        ),
        pytest.param(
            "```\nx\n   ```\ny",
            50,
            [("code_block", "```\nx\n   ```"), ("documentation", "\ny")],
            id="closing-fence-with-three-spaces",
        ),
        pytest.param(
            "```py\rx\n```\ny",
            50,
            [("code_block", "```py\rx\n```"), ("documentation", "\ny")],
            id="lone-cr-in-fence-line",
        ),
        pytest.param(
            "---\n---\n# A\n\n---\nb\n",
            50,
            [("front_matter", "---\n---\n"), ("section_h1", "# A\n\n---\nb\n")],
            id="empty-front-matter",
        ),
        pytest.param(
            "\ufeff---\ntitle: x\n---\nb\n",
            50,
            [
                ("front_matter", "\ufeff---\ntitle: x\n---\n"),
                ("documentation", "b\n"),
            ],
            id="front-matter-after-byte-order-mark",
        ),
        pytest.param(
            "|a|\n|---|\n||\n|b|  \n|c|\nend",
            50,
            [("table", "|a|\n|---|\n||\n|b|  \n|c|\n"), ("documentation", "end")],
            id="table-rows-empty-or-with-trailing-spaces",
        ),
        *(
            pytest.param(
                f"{header}\n|c|\nend",
                50,
                [("table", f"{header}\n|c|\n"), ("documentation", "end")],
                id=f"table-header-{header!r}",
            )
            for header in ["|a\rb|\n|---|", "|a|  \n|---|", "||\n|---|", "|a|\n|---|\t"]
        ),
        pytest.param(
            "|a|\n|---|\n|b|\n---\n|x|\n|---|\n|y|\n",
            50,
            [
                ("table", "|a|\n|---|\n|b|\n"),
                ("documentation", "---\n"),
                ("table", "|x|\n|---|\n|y|\n"),
            ],
            id="short-rule-between-tables",
        ),
        pytest.param(
            "- a\n- ~~~\n  x\n  ~~~\n- b\n",
            50,
            [
                ("documentation", "- a\n"),
                ("code_block", "- ~~~\n  x\n  ~~~"),
                ("documentation", "\n- b\n"),
            ],
            id="fence-inside-a-list",
        ),
    ],
)
def test_markdown_preserves_source(source, chunk_size, expected):
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=chunk_size)).process(
        source,
        "example.md",
    )
    assert [(chunk.node_type, chunk.content) for chunk in chunks] == expected
    assert_source_spans(source, chunks)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("Subsection\n~~~~~~~~~~\n\nBody\n", False),
        ("```", False),
        ("a\n```py\nx\n```\n", True),
    ],
)
def test_markdown_content_detection(content, expected):
    assert MarkdownProcessor().can_handle("guide.rst", content) is expected


def test_written_out_line_breaks_do_not_split():
    source = r"one two\n\nthree four"
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=1)).process(source, "x.md")
    assert [chunk.content for chunk in chunks] == [source]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        pytest.param(
            "a b c\n\nd e\n\nf\n\ng h",
            ["a b c\n\nd e\n\n", "f\n\ng h"],
            id="up-to-chunk-size",
        ),
        pytest.param(
            "a b c d e f\ng h\n\ni", ["a b c d e f\ng h\n\n", "i"], id="long-paragraph"
        ),
        pytest.param(
            "# T\n\na b c d\n\ne f",
            ["# T\n\na b c d\n\n", "e f"],
            id="header-stays-with-its-text",
        ),
        pytest.param(
            "a b c d e\n\nTitle\n=====\n\nf g h i",
            ["a b c d e\n\n", "Title\n=====\n\nf g h i"],
            id="underlined-header-stays-with-its-text",
        ),
        *(
            pytest.param(
                f"a b c d e\n\n{line}\n\n- f g h i",
                ["a b c d e\n\n", f"{line}\n\n- f g h i"],
                id=f"stays-with-the-text-after-it-{line!r}",
            )
            for line in ["Example:", "**Example**", "***Example***", "__Example:__"]
        ),
        *(
            pytest.param(
                f"a b c d e\n\n{line}\n\n",
                [f"a b c d e\n\n{line}\n\n"],
                id=f"stays-with-the-text-before-it-{line!r}",
            )
            for line in [
                "Example:",
                "**Example**",
                "Title\n---",
                "---",
                "___",
                "</details>",
                "</div>\n</div>",
            ]
        ),
        *(
            pytest.param(
                f"a b c d e\n\n{line}{end}",
                [f"a b c d e\n\n{line}{end}"],
                id=f"stays-with-the-text-before-it-{line + end!r}",
            )
            for line in ["Example:", "**Example**", "---"]
            for end in ["", "\n", "\n\n  ", "\r\n\r\n\t\r\n "]
        ),
        pytest.param(
            "- a b c\n\n- d e f\n\n  g h\n\n      i\n- j\n\nk l",
            ["- a b c\n\n- d e f\n\n  g h\n\n      i\n- j\n\n", "k l"],
            id="list-with-blank-lines",
        ),
        pytest.param(
            "- a b c d\n\n-\n  e f g\n\n1.\n\nh i j k l",
            ["- a b c d\n\n-\n  e f g\n\n1.\n\n", "h i j k l"],
            id="list-with-empty-first-lines",
        ),
        pytest.param(
            "- a\n  ```\n  x\n  ```\n\n  b c d e\n\n- f g\n\nh i",
            ["- a\n", "  ```\n  x\n  ```", "\n\n  b c d e\n\n- f g\n\n", "h i"],
            id="list-with-code",
        ),
        pytest.param(
            "- a\n  ```\n  x\n  ```\n  b c d e f\n\n- g h\n\ni j",
            ["- a\n", "  ```\n  x\n  ```", "\n  b c d e f\n\n- g h\n\n", "i j"],
            id="list-goes-on-directly-after-code",
        ),
        pytest.param(
            "- a\n  ```\n  - x\n  ```\n\n b c d e f\n\n g",
            ["- a\n", "  ```\n  - x\n  ```", "\n\n b c d e f\n\n", " g"],
            id="paragraphs-after-a-list-with-code",
        ),
        *(
            pytest.param(
                f"{first}\n\n{second}", [f"{first}\n\n", second], id=repr(first)
            )
            for first, second in [
                (" a b c d e", " f"),
                ("- a b c d", " e f"),
                ("1. a b c d", "  e f"),
                ("a b c\n1999. d e", "  f"),
                ("a b\n* * *\nc d e", "- f"),
                ("- # a\nb c d e", "  f"),
                ("- a b c d", "* * *\ne f"),
                ("-\na b c d e", "  f"),
                ("a b c d e", "🚲 🚗"),
                ("a b c d e", "* * *\nf"),
            ]
        ),
        *(
            pytest.param(
                f"{first}\n\n{second}", [f"{first}\n\n{second}"], id=repr(first)
            )
            for first, second in [
                ("- a b c d", "  e f"),
                ("10) a b c d", "    e f"),
                ("-     a b c d", "  e f"),
                ("-\ta b c d", "\te f"),
                ("a b c d\n1. e", "2. f"),
                ("---\n10. a b c d e", "11. f"),
                ("a\n---\n10. b c d e", "11. f"),
                ("    a\n10. b c d e", "11. f"),
                ("# T\n2. b c d e", "3. f"),
                ("> a\n2. b c d e", "3. f"),
                ("> a\nb\n2. c d e", "3. f"),
                ("[a]: /b\n2. c d e f", "3. g"),
                ("a\r- b c d e", "- f"),
                ("- a b c d", " \r- f"),
                ("- a b c d\n---\u00a0", "- f"),
                ("- > a b c d\ne", "- f"),
                ("- a b c d\n      ***\ne", "- f"),
                ("a\n1986. b c d", "- f"),
                ("T\r\n===\r\n2. b c d e", "3. f"),
                ("a\n01. b c d e", "2. f"),
                ("- a b c d", "- \u00a0f"),
                ("- a b c d", "-\r\n  f"),
                ("- a\nb\n===\nc d e", "- f"),
                ("#\u00a0a", "b c d e f"),
                ("a b c d e", "* * *"),
                ("a b c d e", "</p> </div>\n---"),
            ]
        ),
        pytest.param(
            "a b c d e\n\n    f g\n\n    h i\n\nj",
            ["a b c d e\n\n    f g\n\n    h i\n\n", "j"],
            id="indented-code",
        ),
        pytest.param(
            "a b c d e\n\nf\n\n# T\ng h",
            ["a b c d e\n\n", "f\n\n", "# T\ng h"],
            id="next-section-starts-a-new-chunk",
        ),
    ],
)
def test_markdown_splits_long_sections_at_paragraphs(source, expected):
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=5)).process(source, "x.md")
    assert [chunk.content for chunk in chunks] == expected
    assert_source_spans(source, chunks)


def test_markdown_part_of_a_section_names_its_header():
    source = "# T\na b\n\nc d\n\n```\n# x\n```\n\ne\n\n## U\nf"
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=3)).process(source, "x.md")
    assert [
        (chunk.content.split()[0], chunk.node_type, chunk.metadata.get("header"))
        for chunk in chunks
    ] == [
        ("#", "section_h1", "T"),
        ("c", "section_h1", "T"),
        ("```", "code_block", None),
        ("e", "section_h1", "T"),
        ("##", "section_h2", "U"),
    ]
    assert chunks[1].metadata["header_level"] == 1


@pytest.mark.parametrize("blank", ["\n", "\n\n", "\n\n \n"])
def test_markdown_header_after_a_code_block(blank):
    source = f"# Old\n\n~~~\nx\n~~~{blank}## New\ntext"
    chunk = MarkdownProcessor().process(source, "x.md")[-1]
    assert chunk.content == f"{blank}## New\ntext"
    assert chunk.node_type == "section_h2"
    assert (chunk.metadata["header"], chunk.metadata["header_level"]) == ("New", 2)


def test_markdown_paragraph_spans():
    source = "one two\n\nthree four\n"
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=2)).process(
        source, "example.md"
    )
    assert [
        (
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.byte_start,
            chunk.byte_end,
        )
        for chunk in chunks
    ] == [("one two\n\n", 1, 2, 0, 9), ("three four\n", 3, 3, 9, 20)]
    assert_source_spans(source, chunks)


def test_markdown_utf8_spans():
    source = "café\n```\né🙂\n```"
    chunks = MarkdownProcessor().process(source, "example.md")
    assert [
        (
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.byte_start,
            chunk.byte_end,
        )
        for chunk in chunks
    ] == [("café\n", 1, 1, 0, 6), ("```\né🙂\n```", 2, 4, 6, 20)]


def test_markdown_keeps_existing_chunk_identity():
    source = "# Hello\n\nShort paragraph.\n\nAnother line."
    chunks = MarkdownProcessor().process(source, "example.md")
    assert len(chunks) == 1
    assert chunks[0].content == "# Hello\n\nShort paragraph.\n\nAnother line."
    assert (
        chunks[0].chunk_id
        == chunks[0].node_id
        == "55e5c6c916b5f63aa3ce025a2c9f8ca13bcd242e"
    )
    assert chunks[0].metadata["segment_count"] == 1


@pytest.mark.parametrize(
    "options",
    [{"overlap_size": 2}, {"format_specific": {"overlap_size": 2}}],
    ids=["direct", "format-specific"],
)
def test_markdown_overlap_setting(options):
    source = "one two three\n# Next\nfour"
    chunks = MarkdownProcessor(ProcessorConfig(chunk_size=3, **options)).process(
        source,
        "example.md",
    )
    assert [chunk.content for chunk in chunks] == [
        "one two three\n",
        "two three\n[...]\n# Next\nfour",
    ]
    assert chunks[1].metadata["overlap_tokens"] == 2
    assert (
        chunks[1].start_line,
        chunks[1].end_line,
        chunks[1].byte_start,
        chunks[1].byte_end,
    ) == (2, 3, 14, 25)


def test_markdown_process_file(tmp_path):
    path = tmp_path / "example.md"
    path.write_bytes(b"# Guide\r\nCaf\xc3\xa9\r\n")
    processor = MarkdownProcessor()
    chunks = processor.process_file(str(path))
    assert len(chunks) == 1
    assert isinstance(chunks[0], TextChunk)
    assert chunks[0].content == "# Guide\r\nCafé\r\n"
    assert (
        chunks[0].start_line,
        chunks[0].end_line,
        chunks[0].start_byte,
        chunks[0].end_byte,
    ) == (1, 2, 0, 16)
    assert (
        chunks[0].metadata
        == processor.process("# Guide\r\nCafé\r\n", str(path))[0].metadata
    )


@pytest.mark.parametrize(
    ("processor_class", "file_name", "parts", "expected"),
    [
        (
            MarkdownProcessor,
            "example.md",
            ["# Gu", "ide\n", "Body"],
            ("# Guide\nBody", 1, 2, 0, 12, "section_h1"),
        ),
        (
            ConfigProcessor,
            "example.ini",
            ["[a]\n", "x=1"],
            ("[a]\nx=1", 1, 2, 0, 7, "ini_section"),
        ),
    ],
)
def test_process_stream_converts_code_chunks(
    processor_class, file_name, parts, expected
):
    processor = processor_class()
    chunks = list(processor.process_stream(iter(parts), Path(file_name)))
    assert len(chunks) == 1
    chunk = chunks[0]
    assert isinstance(chunk, TextChunk)
    assert (
        chunk.content,
        chunk.start_line,
        chunk.end_line,
        chunk.start_byte,
        chunk.end_byte,
        chunk.chunk_type,
    ) == expected
    assert chunk.metadata == processor.process("".join(parts), file_name)[0].metadata


@pytest.mark.parametrize("file_name", ["example.ini", "a=b.ini", "a[1].ini"])
def test_config_file_name_is_not_taken_for_content(tmp_path, file_name):
    path = tmp_path / file_name
    path.write_text("plain", encoding="utf-8")
    processor = ConfigProcessor()
    expected = [chunk.content for chunk in processor.process_file(path)]
    assert expected == ["plain"]
    assert [
        chunk.content for chunk in processor.process_stream(iter(["plain"]), path)
    ] == ["plain"]


def test_config_subclass_keeps_its_process_method(tmp_path):
    class Custom(ConfigProcessor):
        def process(self, arg1, arg2=None):
            return super().process("[a]\nx=1", "x.ini")

    path = tmp_path / "x.ini"
    path.write_text("[b]\ny=2", encoding="utf-8")
    assert [c.content for c in Custom().process_file(path)] == ["[a]\nx=1"]


def test_process_file_settings_apply_to_one_call(tmp_path):
    path = tmp_path / "x.md"
    path.write_text("one two\n# Next\nfour", encoding="utf-8", newline="\n")
    processor = MarkdownProcessor(ProcessorConfig(chunk_size=2))
    contents = [
        [chunk.content for chunk in processor.process_file(path, options)]
        for options in (None, {"overlap_size": 1}, None)
    ]
    assert contents[0] == contents[2] == ["one two\n", "# Next\nfour"]
    assert contents[1] == ["one two\n", "two\n[...]\n# Next\nfour"]


DOCS_ROOT = Path(__file__).resolve().parents[1] / "docs"


@pytest.mark.parametrize(
    "doc_path",
    sorted(DOCS_ROOT.rglob("*.md")),
    ids=lambda path: path.relative_to(DOCS_ROOT).as_posix(),
)
def test_docs_markdown_preserves_source(doc_path):
    source = doc_path.read_bytes().decode("utf-8")
    assert_source_spans(source, MarkdownProcessor().process(source, str(doc_path)))
