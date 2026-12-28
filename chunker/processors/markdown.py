"""Markdown processor for structure-aware chunking.

This processor handles Markdown files with special consideration for:
- Headers as natural boundaries
- Code blocks (never split)
- Tables (never split)
- Lists (preserve continuity)
- Front matter (YAML)
- Nested structures (blockquotes, nested lists)
"""

import logging
import re
from dataclasses import dataclass, field
from re import Pattern
from typing import Any, ClassVar

from chunker.types import CodeChunk

from . import ProcessorConfig, SpecializedProcessor

logger = logging.getLogger(__name__)

# A character of a line; a CR that does not end the line is one too.
_IN_LINE = r"(?:[^\r\n]|\r(?!\n))"
# For files with another name: one fence line can also be a reStructuredText title.
_CLOSED_CODE_BLOCK = re.compile(r"```[a-zA-Z0-9_+-]*\n[\s\S]*?\n```")


@dataclass
class MarkdownElement:
    """Represents a structural element in Markdown."""

    type: str
    level: int
    start: int
    end: int
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)


class MarkdownProcessor(SpecializedProcessor):
    """Specialized processor for Markdown files.

    This processor understands Markdown structure and chunks content
    intelligently, preserving document structure and readability.
    """

    _file_newline = ""

    PATTERNS: ClassVar[dict[str, Pattern]] = {
        "front_matter": re.compile(
            r"\A\ufeff?---\r?\n(?:(.*?)\r?\n)??---(?:\r?\n|\Z)", re.DOTALL
        ),
        "header": re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE),
        "code_block": re.compile(
            r"^(?P<indent>(?:\A\ufeff)?[ \t]*"
            r"(?P<list>(?:(?:[-*+]|\d{1,9}[.)])[ \t]+)*))"
            r"(?P<fence>(?P<backticks>`{3,})|~{3,})"
            rf"(?P<info>(?(backticks)(?:(?!`){_IN_LINE})*|{_IN_LINE}*))(?:\r?\n|\Z)",
            re.MULTILINE,
        ),
        "table": re.compile(
            rf"^\|{_IN_LINE}*\|[ \t]*\r?\n\|(?:-+\|)+[ \t]*(?:\r?\n|\Z)"
            rf"(?:\|{_IN_LINE}*\|[ \t]*(?:\r?\n|\Z))*",
            re.MULTILINE,
        ),
        "list_item": re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.+)$", re.MULTILINE),
        "blockquote": re.compile(r"^(>+)\s+(.+)$", re.MULTILINE),
        "horizontal_rule": re.compile(r"^(?:---+|___+|\*\*\*+)$", re.MULTILINE),
        "link_reference": re.compile(r"^\[([^\]]+)\]:\s+(.+)$", re.MULTILINE),
    }
    ATOMIC_ELEMENTS: ClassVar[set[str]] = {"code_block", "table", "front_matter"}

    def __init__(self, config: ProcessorConfig | dict[str, Any] | None = None):
        """Initialize Markdown processor.

        Args:
            config: Processor configuration
        """
        super().__init__(config)
        self.elements: list[MarkdownElement] = []

    def can_handle(self, file_path: str, content: str | None = None) -> bool:
        """Check if this processor can handle the file.

        Args:
            file_path: Path to the file
            content: Optional file content for detection

        Returns:
            True if this is a Markdown file
        """
        file_path_str = str(file_path)
        if file_path_str.endswith((".md", ".markdown", ".mdown", ".mkd")):
            return True
        return bool(
            content
            and any(
                pattern.search(content)
                for pattern in [
                    self.PATTERNS["header"],
                    _CLOSED_CODE_BLOCK,
                    self.PATTERNS["list_item"],
                ]
            ),
        )

    def can_process(self, file_path: str, content: str) -> bool:
        """Alias for can_handle to maintain compatibility."""
        return self.can_handle(file_path, content)

    def _process_text(self, file_path: str, content: str) -> list[CodeChunk]:
        return self.process(content, file_path)

    def process(self, content: str, file_path: str) -> list[CodeChunk]:
        """Process Markdown content into chunks.

        Args:
            content: Markdown content to process
            file_path: Path to the source file

        Returns:
            List of code chunks
        """
        self.extract_structure(content)
        boundaries = self.find_boundaries(content)
        chunks = self._create_chunks(content, boundaries, file_path)
        # Accept either direct attr or format_specific key
        overlap_val = getattr(self.config, "overlap_size", None)
        overlap_size = int(overlap_val or 0)
        if not overlap_size and isinstance(
            getattr(self.config, "format_specific", None),
            dict,
        ):
            overlap_size = int(self.config.format_specific.get("overlap_size", 0) or 0)
        if overlap_size > 0:
            chunks = self._apply_overlap(chunks, overlap_size)
        return chunks

    @staticmethod
    def _columns(indent: str) -> int:
        return len(indent.removeprefix("\ufeff").expandtabs(4))

    def extract_structure(self, content: str) -> dict[str, Any]:
        """Extract structural information from Markdown.

        Args:
            content: Markdown content

        Returns:
            Dictionary with structural information
        """
        self.elements = []
        structure = {
            "headers": [],
            "code_blocks": [],
            "tables": [],
            "lists": [],
            "front_matter": None,
            "toc": [],
        }
        front_matter_match = self.PATTERNS["front_matter"].search(content)
        if front_matter_match:
            element = MarkdownElement(
                type="front_matter",
                level=0,
                start=front_matter_match.start(),
                end=front_matter_match.end(),
                content=front_matter_match.group(0),
                metadata={"raw": front_matter_match.group(1) or ""},
            )
            self.elements.append(element)
            structure["front_matter"] = element
        for match in self.PATTERNS["header"].finditer(content):
            level = len(match.group(1))
            element = MarkdownElement(
                type="header",
                level=level,
                start=match.start(),
                end=match.end(),
                content=match.group(0),
                metadata={"title": match.group(2).strip()},
            )
            self.elements.append(element)
            structure["headers"].append(element)
            structure["toc"].append(
                {
                    "level": level,
                    "title": match.group(
                        2,
                    ).strip(),
                    "position": match.start(),
                },
            )
        body_start = front_matter_match.end() if front_matter_match else 0
        fences = self.PATTERNS["code_block"].finditer(content, body_start)
        for opening in fences:
            fence = opening.group("fence")
            # A deeper line belongs to the code (up to three columns are free).
            max_indent = self._columns(opening.group("indent")) + 3
            end = len(content)
            for closing in fences:
                closer = closing.group("fence")
                if (
                    closer[0] == fence[0]
                    and len(closer) >= len(fence)
                    and not closing.group("list")
                    and self._columns(closing.group("indent")) <= max_indent
                    and not closing.group("info").strip(" \t")
                ):
                    end = closing.end("info")
                    code = content[opening.end() : closing.start()]
                    code = code.removesuffix("\n").removesuffix("\r")
                    break
            else:
                code = content[opening.end() :]
            element = MarkdownElement(
                type="code_block",
                level=0,
                start=opening.start(),
                end=end,
                content=content[opening.start() : end],
                metadata={"code": code},
            )
            self.elements.append(element)
            structure["code_blocks"].append(element)
        for match in self.PATTERNS["table"].finditer(content):
            element = MarkdownElement(
                type="table",
                level=0,
                start=match.start(),
                end=match.end(),
                content=match.group(0),
            )
            self.elements.append(element)
            structure["tables"].append(element)
        for match in self.PATTERNS["list_item"].finditer(content):
            indent = len(match.group(1))
            level = indent // 2 + 1
            element = MarkdownElement(
                type="list_item",
                level=level,
                start=match.start(),
                end=match.end(),
                content=match.group(0),
                metadata={"marker": match.group(2), "text": match.group(3)},
            )
            self.elements.append(element)
            structure["lists"].append(element)
        self.elements.sort(key=lambda e: e.start)
        return structure

    def find_boundaries(self, content: str) -> list[tuple[int, int, str]]:
        """Find natural chunk boundaries in Markdown.

        Args:
            content: Markdown content

        Returns:
            List of (start, end, boundary_type) tuples
        """
        boundaries = []
        start = 0
        boundary_type = "paragraph"
        for element in self.elements:
            if element.start < start or (
                element.type != "header" and element.type not in self.ATOMIC_ELEMENTS
            ):
                continue
            if element.start > start:
                boundaries.append((start, element.start, boundary_type))
            if element.type == "header":
                start = element.start
                boundary_type = f"header_{element.level}"
            else:
                boundaries.append((element.start, element.end, element.type))
                start = element.end
        if start < len(content):
            boundaries.append((start, len(content), boundary_type))
        return boundaries

    def _create_chunks(
        self,
        content: str,
        boundaries: list[tuple[int, int, str]],
        file_path: str,
    ) -> list[CodeChunk]:
        """Create chunks from boundaries.

        Args:
            content: Original content
            boundaries: List of boundary segments
            file_path: Source file path

        Returns:
            List of code chunks
        """
        chunks = []
        current_chunk_segments = []
        current_size = 0
        for start, end, boundary_type in boundaries:
            segment_content = content[start:end]
            segment_size = len(segment_content.split())
            is_atomic = boundary_type in self.ATOMIC_ELEMENTS
            if is_atomic:
                if current_chunk_segments:
                    chunk = self._create_chunk_from_segments(
                        current_chunk_segments,
                        content,
                        file_path,
                    )
                    if chunk and chunk.content.strip():
                        chunks.append(chunk)
                chunk = self._create_chunk_from_segments(
                    [(start, end, boundary_type)],
                    content,
                    file_path,
                )
                if chunk:
                    chunks.append(chunk)
                else:
                    logger.warning(
                        "Failed to create chunk for atomic element: %s",
                        boundary_type,
                    )

                # Reset for next chunk

                current_chunk_segments = []
                current_size = 0
            elif (
                current_size + segment_size > self.config.chunk_size
                and current_chunk_segments
            ):
                chunk = self._create_chunk_from_segments(
                    current_chunk_segments,
                    content,
                    file_path,
                )
                if chunk and chunk.content.strip():
                    chunks.append(chunk)
                current_chunk_segments = [(start, end, boundary_type)]
                current_size = segment_size
            else:
                current_chunk_segments.append((start, end, boundary_type))
                current_size += segment_size
        if current_chunk_segments:
            chunk = self._create_chunk_from_segments(
                current_chunk_segments,
                content,
                file_path,
            )
            if chunk and chunk.content.strip():
                chunks.append(chunk)
        return chunks

    def _create_chunk_from_segments(
        self,
        segments: list[tuple[int, int, str]],
        content: str,
        file_path: str,
    ) -> CodeChunk | None:
        """Create a chunk from segment list.

        Args:
            segments: List of (start, end, type) tuples
            content: Original content
            file_path: Source file path

        Returns:
            CodeChunk or None if segments are empty
        """
        if not segments:
            return None
        start = segments[0][0]
        end = segments[-1][1]
        chunk_content = content[start:end]
        start_line = content.count("\n", 0, start) + 1
        end_line = content.count("\n", 0, end - 1) + 1
        byte_start = len(content[:start].encode("utf-8"))
        byte_end = byte_start + len(chunk_content.encode("utf-8"))
        segment_types = [seg[2] for seg in segments]
        chunk_type = self._determine_chunk_type(segment_types)
        metadata = {
            "segment_count": len(segments),
            "segment_types": list(set(segment_types)),
            "dominant_type": chunk_type,
        }
        if segments[0][2].startswith("header_"):
            for element in self.elements:
                if element.type == "header" and element.start == segments[0][0]:
                    metadata["header"] = element.metadata["title"]
                    metadata["header_level"] = element.level
                    break
        return CodeChunk(
            content=chunk_content,
            start_line=start_line,
            end_line=end_line,
            node_type=chunk_type,
            language="markdown",
            file_path=file_path,
            byte_start=byte_start,
            byte_end=byte_end,
            parent_context="",
            metadata={**metadata, "tokens": len(chunk_content.split())},
        )

    @staticmethod
    def _determine_chunk_type(segment_types: list[str]) -> str:
        """Determine overall chunk type from segment types.

        Args:
            segment_types: List of segment type strings

        Returns:
            Overall chunk type
        """
        priority = {"code_block": 1, "table": 2, "front_matter": 3}
        for seg_type in segment_types:
            if seg_type in priority:
                return seg_type
        header_types = [t for t in segment_types if t.startswith("header_")]
        if header_types:
            levels = [int(t.split("_")[1]) for t in header_types]
            return f"section_h{min(levels)}"
        return "documentation"

    def _apply_overlap(
        self, chunks: list[CodeChunk], overlap_size: int
    ) -> list[CodeChunk]:
        """Apply overlap between chunks for context preservation.

        Args:
            chunks: List of chunks
            overlap_size: Number of words to repeat from the preceding chunk

        Returns:
            List of chunks with overlap applied
        """
        if len(chunks) <= 1:
            return chunks
        overlapped_chunks = []
        for i, chunk in enumerate(chunks):
            new_chunk = chunk
            if i > 0:
                prev_chunk = chunks[i - 1]
                overlap_content = self._extract_overlap(
                    prev_chunk.content,
                    overlap_size,
                    from_end=True,
                )
                if overlap_content:
                    new_content = f"{overlap_content}\n[...]\n{chunk.content}"
                    new_chunk = CodeChunk(
                        content=new_content,
                        start_line=chunk.start_line,
                        end_line=chunk.end_line,
                        node_type=chunk.node_type,
                        language=chunk.language,
                        file_path=chunk.file_path,
                        byte_start=chunk.byte_start,
                        byte_end=chunk.byte_end,
                        parent_context=chunk.parent_context,
                        metadata={
                            **chunk.metadata,
                            "has_overlap": True,
                            "overlap_tokens": len(overlap_content.split()),
                            "tokens": len(new_content.split()),
                        },
                    )
            overlapped_chunks.append(new_chunk)
        return overlapped_chunks

    @staticmethod
    def _extract_overlap(
        content: str,
        overlap_size: int,
        from_end: bool = True,
    ) -> str:
        """Extract overlap content from chunk.

        Args:
            content: Chunk content
            overlap_size: Number of tokens to overlap
            from_end: Extract from end (True) or beginning (False)

        Returns:
            Overlap content
        """
        words = content.split()
        if len(words) <= overlap_size:
            return content
        overlap_words = words[-overlap_size:] if from_end else words[:overlap_size]
        return " ".join(overlap_words)

    def validate_chunk(self, chunk: CodeChunk) -> bool:
        """Validate chunk quality.

        Args:
            chunk: Chunk to validate

        Returns:
            True if valid
        """
        if not chunk.content.strip():
            return False
        content = chunk.content.strip()
        if not content or content in {"---", "```", "|||"}:
            return False

        # Reject trivial/two-character paragraphs
        if len(content) <= 2:
            return False

        if chunk.node_type in self.ATOMIC_ELEMENTS:
            if chunk.node_type == "code_block":
                # Allow trailing whitespace; ensure both fences exist in chunk
                stripped = content.strip()
                if not (stripped.startswith("```") and stripped.endswith("```")):
                    logger.warning("Invalid code block chunk: missing delimiters")
                    logger.debug("Content starts with: %s", content[:20])
                    logger.debug("Content ends with: %s", content[-20:])
                    return False
            elif chunk.node_type == "table":
                lines = content.split("\n")
                if len(lines) < 2 or "|" not in lines[0] or "|" not in lines[1]:
                    logger.warning("Invalid table chunk: missing structure")
                    return False
        return True
