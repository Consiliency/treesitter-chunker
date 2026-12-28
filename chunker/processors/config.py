"""Configuration file processor.

Handles chunking of configuration files including:
- INI files with [sections] and key=value pairs
- TOML files with tables and nested structures
- YAML files with proper indentation awareness
- JSON configuration files
"""

import json
import re
import tomllib
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from pathlib import Path, PurePath, PureWindowsPath
from typing import Any

import yaml
from yaml import events as yaml_events
from yaml.composer import ComposerError
from yaml.tokens import BlockMappingStartToken, KeyToken

from chunker.types import CodeChunk

from .base import ProcessorConfig, SpecializedProcessor

__all__ = ["ConfigProcessor", "ProcessorConfig"]


_INI_SECTION = re.compile(
    r"^\ufeff?[^\S\r\n]*\[([^\]\r\n]+)\][^\S\r\n]*(?:[#;][^\r\n]*)?\r?$", re.MULTILINE
)
_TOML_BASIC_STRING = r'"(?:\\.|[^"\\\r\n])*"'
_TOML_LITERAL_STRING = r"'[^'\r\n]*'"
_TOML_TABLE = re.compile(
    rf"^[ \t]*\[(?P<array>\[)?(?P<name>(?:{_TOML_BASIC_STRING}|"
    rf"{_TOML_LITERAL_STRING}|[^\]\r\n\"'])+)(?(array)\])\]"
    r"[ \t]*(?:#[^\r\n]*)?\r?$",
    re.MULTILINE,
)
# Strings and comments hide brackets. Other bracket tokens track multiline values.
_TOML_TOKEN = re.compile(
    r'"""(?:\\[\s\S]|"(?!"")|[^"\\])*"{3,5}'
    r"|'''(?:'(?!'')|[^'])*'{3,5}"
    rf"|{_TOML_BASIC_STRING}|{_TOML_LITERAL_STRING}|#[^\n]*|[\[\]{{}}\n]",
)
_YAML_NESTED_KEY = re.compile(r"\w+:")
_YAML_EXPLICIT_KEY = re.compile(r"^\ufeff? *\?", re.MULTILINE)
_JSON_WHITESPACE = re.compile(r"[ \t\r\n]*")
_MAX_YAML_DEPTH = 1000
# Python also refuses valid text with very long numbers or very deep nesting.
_NOT_READABLE = (ValueError, RecursionError)
_WINDOWS_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def _line_starts(source: bytes | str) -> list[int]:
    if isinstance(source, bytes):
        return [0, *(match.end() for match in re.finditer(rb"\r\n|\r|\n", source))]
    return [0, *(match.end() for match in re.finditer(r"\r\n|\r|\n", source))]


def _lf_for_lone_cr(content: str) -> str:
    """Return a text of the same length whose lines all end with a line feed."""
    return re.sub(r"\r(?!\n)", "\n", content)


def _skip_json_whitespace(content: str, start: int = 0) -> int:
    match = _JSON_WHITESPACE.match(content, start)
    assert match is not None
    return match.end()


def _line_chunk(
    source: bytes,
    line_starts: list[int],
    span: tuple[int, int],
    file_path: str,
    language: str,
    node_type: str,
    name: str,
    metadata: dict[str, Any],
) -> CodeChunk:
    start, end = span
    byte_start = line_starts[start]
    byte_end = len(source)
    if end + 1 < len(line_starts):
        byte_end = line_starts[end + 1]
        # Leave out one line ending.
        byte_end -= 2 if source[byte_start:byte_end].endswith(b"\r\n") else 1
    elif end > start and line_starts[end] == len(source):
        # There is no line after the final line ending.
        end -= 1
    return CodeChunk(
        content=source[byte_start:byte_end].decode(),
        start_line=start + 1,
        end_line=end + 1,
        node_type=node_type,
        parent_context=name,
        file_path=file_path,
        language=language,
        byte_start=byte_start,
        byte_end=byte_end,
        metadata={"fmt": language, "name": name, **metadata},
    )


class ConfigProcessor(SpecializedProcessor):
    """Processor for configuration files.

    Supports INI, TOML, YAML, and JSON formats with intelligent
    section-based chunking that preserves configuration structure.
    """

    _file_newline = ""

    def can_handle(self, file_path: str, content: str | None = None) -> bool:
        """Check if this processor can handle the file."""
        if self._has_config_name(file_path):
            return True
        if content:
            return self.detect_format(file_path, content) is not None
        return False

    @staticmethod
    def _has_config_name(file_path: str) -> bool:
        """Check for a known configuration file extension or name."""
        path: PurePath = Path(file_path)
        if _WINDOWS_DRIVE.match(str(file_path)):
            path = PureWindowsPath(file_path)
        if path.suffix.lower() in {
            ".ini",
            ".cfg",
            ".conf",
            ".toml",
            ".yaml",
            ".yml",
            ".json",
        }:
            return True
        config_names = ["config", "settings", "configuration", "environment"]
        if path.stem.lower() in config_names:
            return True
        if path.name == ".env" or path.name.endswith(".env"):
            return True
        return False

    def detect_format(self, file_path: str, content: str) -> str | None:
        """Detect configuration file fmt."""
        if not content.strip():
            return None

        # List of detection methods in priority order
        detection_methods = [
            ConfigProcessor._detect_by_extension,
            ConfigProcessor._detect_json_by_content,
            # A standalone TOML table header also parses as a YAML flow sequence.
            self._detect_toml_by_content,
            self._detect_yaml_by_content,
            ConfigProcessor._detect_ini_by_content,
        ]

        for method in detection_methods:
            result = method(file_path, content)
            if result:
                return result

        return None

    def process(self, arg1: str, arg2: str | None = None) -> list[CodeChunk]:
        """Process a configuration file and return chunks.

        Supports both call orders for backward compatibility:
        - process(content, file_path)
        - process(file_path, content)

        Text with configuration syntax is the content. If that does not decide,
        a known configuration file extension or name marks the path.
        """
        # Determine which argument is content vs file_path
        content: str
        file_path: str
        if arg2 is None:
            # Single-arg usage: treat as content with default file name
            content = arg1
            file_path = "config"
        else:
            a_is_content = self._looks_like_content(arg1)
            b_is_content = self._looks_like_content(arg2)
            if a_is_content == b_is_content:
                # A path is the opposite of content.
                a_is_content = not self._is_config_path(arg1)
                b_is_content = not self._is_config_path(arg2)
            if a_is_content == b_is_content:
                a_is_content = not Path(arg1).suffix
            if a_is_content:
                content, file_path = arg1, arg2
            else:
                file_path, content = arg1, arg2

        return self._process_content(content, file_path)

    @classmethod
    def _is_config_path(cls, value: str) -> bool:
        return not re.search(r"[\r\n]", value) and cls._has_config_name(value)

    @staticmethod
    def _looks_like_content(value: str) -> bool:
        if _WINDOWS_DRIVE.match(value):
            value = value[2:]
        return any(mark in value for mark in ("\n", "\r", "{", "[", ":", "=")) or (
            value.lstrip().startswith(("- ", "#", "!", "%"))
            or value.strip() in {"-", "---", "..."}
        )

    def _process_text(self, file_path: str, content: str) -> list[CodeChunk]:
        if type(self).process is not ConfigProcessor.process:
            return self.process(file_path, content)
        # The arguments are known here, so do not guess their order.
        return self._process_content(content, file_path)

    def _process_content(self, content: str, file_path: str) -> list[CodeChunk]:
        if not content.strip():
            return []
        fmt = self.detect_format(file_path, content)
        if fmt is None:
            # JSON scalars have no structural marker to detect by content.
            try:
                structure = self._parse_json_structure(content)
            except _NOT_READABLE:
                structure = self._parse_ini_structure(content)
        else:
            structure = self.parse_structure(content, fmt)
        return self.chunk_content(content, structure, file_path)

    @staticmethod
    def _detect_by_extension(file_path: str, _content: str) -> str | None:
        """Detect format by file extension."""
        path = Path(file_path)
        ext = path.suffix.lower()

        extension_map = {
            ".ini": "ini",
            ".cfg": "ini",
            ".conf": "ini",
            ".toml": "toml",
            ".yaml": "yaml",
            ".yml": "yaml",
            ".json": "json",
        }

        return extension_map.get(ext)

    @staticmethod
    def _detect_json_by_content(_file_path: str, content: str) -> str | None:
        """Detect JSON format by content."""
        if content.lstrip().startswith(("{", "[")):
            try:
                json.loads(content)
                return "json"
            except _NOT_READABLE:
                pass
        return None

    @classmethod
    def _detect_yaml_by_content(cls, _file_path: str, content: str) -> str | None:
        """Detect a YAML collection or explicit document by content."""
        try:
            has_structure = False
            for event in cls._yaml_events(content):
                if isinstance(event, yaml_events.CollectionStartEvent) or (
                    isinstance(event, yaml_events.DocumentStartEvent) and event.explicit
                ):
                    has_structure = True
            if has_structure:
                return "yaml"
        except yaml.YAMLError:
            pass
        return None

    @staticmethod
    def _detect_toml_by_content(_file_path: str, content: str) -> str | None:
        """Detect TOML with a table header by content."""
        if _TOML_TABLE.search(content):
            try:
                tomllib.loads(content)
                return "toml"
            except _NOT_READABLE:
                pass
        return None

    @staticmethod
    def _detect_ini_by_content(_file_path: str, content: str) -> str | None:
        """Detect INI format by content."""
        content = _lf_for_lone_cr(content)
        if _INI_SECTION.search(content):
            return "ini"
        if "=" in content:
            lines = content.split("\n")
            key_value_count = 0
            for line in lines:
                stripped = line.strip()
                if stripped and not stripped.startswith(("#", ";")) and "=" in stripped:
                    key_value_count += 1
            if key_value_count > 0:
                return "ini"
        return None

    def parse_structure(self, content: str, fmt: str) -> dict[str, Any]:
        """Parse configuration structure."""
        if fmt == "ini":
            return self._parse_ini_structure(content)
        if fmt == "toml":
            return self._parse_toml_structure(content)
        if fmt == "yaml":
            return self._parse_yaml_structure(content)
        if fmt == "json":
            return self._parse_json_structure(content)
        raise ValueError(f"Unsupported fmt: {fmt}")

    def _parse_ini_structure(self, content: str) -> dict[str, Any]:
        """Parse INI file structure."""
        lines = _lf_for_lone_cr(content.removeprefix("\ufeff")).split("\n")
        sections: list[dict[str, Any]] = []
        global_section: dict[str, Any] = {"start": 0, "end": len(lines) - 1, "keys": []}
        current = global_section
        for index, line in enumerate(lines):
            stripped = line.strip()
            if not stripped or stripped.startswith(("#", ";")):
                continue
            header = _INI_SECTION.match(line)
            if header:
                current["end"] = index - 1
                current = {
                    "name": header.group(1),
                    "start": index,
                    "end": len(lines) - 1,
                    "keys": [],
                }
                sections.append(current)
            elif "=" in line:
                key = line.split("=", 1)[0].strip()
                if key:
                    current["keys"].append(key)
        return {"fmt": "ini", "sections": sections, "global_section": global_section}

    @staticmethod
    def _parse_toml_structure(content: str) -> dict[str, Any]:
        """Parse TOML file structure in source order."""
        data = tomllib.loads(content)
        tables: list[dict[str, Any]] = []
        depth = 0
        line = line_start = 0
        root_end = len(content)
        for match in _TOML_TOKEN.finditer(content):
            token = match.group()
            if token == "[" and depth == 0:
                header = _TOML_TABLE.match(content, line_start)
                if header:
                    if tables:
                        tables[-1]["end"] = line - 1
                    else:
                        root_end = line_start
                    tables.append(
                        {
                            "name": header["name"].strip(),
                            "start": line,
                            "is_array": header["array"] is not None,
                        },
                    )
            if token in {"[", "{"}:
                depth += 1
            elif token in {"]", "}"}:
                depth -= 1
            if "\n" in token:
                line += token.count("\n")
                line_start = match.start() + token.rindex("\n") + 1
        if tables:
            tables[-1]["end"] = line
            data = tomllib.loads(content[:root_end])
        return {"fmt": "toml", "tables": tables, "root_keys": list(data)}

    @staticmethod
    def _yaml_events(content: str) -> Iterator[yaml_events.Event]:
        """Parse YAML and refuse an alias whose anchor is not defined before it.

        The time of the parser grows with the square of the depth, so the depth is
        limited. Building the values would fail long before that.
        """
        anchors: set[str] = set()
        depth = 0
        for event in yaml.parse(content):
            if isinstance(event, yaml_events.CollectionStartEvent):
                depth += 1
                if depth > _MAX_YAML_DEPTH:
                    raise ComposerError(
                        None,
                        None,
                        f"found more than {_MAX_YAML_DEPTH} nested collections",
                        event.start_mark,
                    )
            elif isinstance(event, yaml_events.CollectionEndEvent):
                depth -= 1
            if isinstance(event, yaml_events.DocumentStartEvent):
                anchors.clear()
            elif isinstance(event, yaml_events.AliasEvent):
                if event.anchor not in anchors:
                    raise ComposerError(
                        None,
                        None,
                        f"found undefined alias {event.anchor!r}",
                        event.start_mark,
                    )
            elif isinstance(event, yaml_events.NodeEvent) and event.anchor:
                anchors.add(event.anchor)
            yield event

    @staticmethod
    def _yaml_key_marks(
        content: str,
    ) -> tuple[dict[int, list[int]], list[tuple[int, int]]]:
        """Find keys that can begin at a question mark.

        Return the starts of the keys by column, and the start and column of each
        block mapping.
        """
        marks: dict[int, list[int]] = {}
        mappings: list[tuple[int, int]] = []
        if _YAML_EXPLICIT_KEY.search(content):
            for token in yaml.scan(content):
                mark = token.start_mark
                if isinstance(token, KeyToken):
                    marks.setdefault(mark.column, []).append(mark.index)
                elif isinstance(token, BlockMappingStartToken):
                    mappings.append((mark.index, mark.column))
        return marks, mappings

    @staticmethod
    def _yaml_children(
        events: Iterator[yaml_events.Event],
        node: yaml_events.Event,
    ) -> Iterator[yaml_events.Event]:
        """Consume the events inside a collection, including nested nodes."""
        if not isinstance(node, yaml_events.CollectionStartEvent):
            return
        depth = 1
        for event in events:
            if isinstance(event, yaml_events.CollectionStartEvent):
                depth += 1
            elif isinstance(event, yaml_events.CollectionEndEvent):
                depth -= 1
                if depth == 0:
                    return
            yield event

    @classmethod
    def _yaml_entries(
        cls,
        events: Iterator[yaml_events.Event],
        root: yaml_events.Event,
        content: str,
        line_starts: list[int],
        key_marks: tuple[dict[int, list[int]], list[tuple[int, int]]],
    ) -> list[dict[str, Any]]:
        if not isinstance(root, yaml_events.MappingStartEvent) or root.flow_style:
            for _ in cls._yaml_children(events, root):
                pass
            return []
        entries: list[dict[str, Any]] = []
        can_split = True
        # An anchor or a tag of the root can stand on the line before its first key.
        column: int | None = None
        marks: list[int] = []
        first = bisect_left(key_marks[1], (root.start_mark.index, 0))
        if first < len(key_marks[1]):
            column = key_marks[1][first][1]
            marks = key_marks[0].get(column, [])
        for key in events:
            if isinstance(key, yaml_events.MappingEndEvent):
                break
            for _ in cls._yaml_children(events, key):
                pass
            value = next(events)
            children = cls._yaml_children(events, value)
            key_index = key.start_mark.index
            if column is None:
                column = key.start_mark.column
            preceding = bisect_right(marks, key_index)
            if preceding:
                key_index = marks[preceding - 1]
            line = bisect_right(line_starts, key_index) - 1
            if entries and line <= entries[-1]["start"]:
                can_split = False
            # Only a scalar key can name a section.
            name = key.value if isinstance(key, yaml_events.ScalarEvent) else None
            is_section = (
                isinstance(value, yaml_events.CollectionStartEvent)
                and not value.flow_style
            ) or (
                isinstance(value, yaml_events.ScalarEvent)
                and (
                    value.style in {"|", ">"}
                    or (value.style is None and not value.value)
                )
            )
            nested_keys = []
            for child in children:
                if isinstance(child, yaml_events.ScalarEvent):
                    # Keep the visible nested keys from block-style mapping lines.
                    mark = child.start_mark
                    if (
                        _YAML_NESTED_KEY.match(content, mark.index)
                        and not content[mark.index - mark.column : mark.index].strip()
                    ):
                        nested_keys.append(child.value)

            entries.append(
                {
                    "name": name,
                    "start": line,
                    "is_section": is_section and name is not None,
                    "indent": column,
                    "keys": nested_keys,
                },
            )
        return entries if can_split else []

    @classmethod
    def _parse_yaml_structure(cls, content: str) -> dict[str, Any]:
        """Parse YAML documents without constructing tagged values or resolving aliases."""
        content = _lf_for_lone_cr(content)
        line_starts = _line_starts(content)
        # Check the depth of all documents before the second scan.
        events = iter(list(cls._yaml_events(content)))
        key_marks = cls._yaml_key_marks(content)
        regions: list[dict[str, Any]] = []
        for event in events:
            if not isinstance(event, yaml_events.DocumentStartEvent):
                continue
            start = (
                bisect_right(line_starts, event.start_mark.index) - 1 if regions else 0
            )
            entries = cls._yaml_entries(
                events, next(events), content, line_starts, key_marks
            )
            if not entries or entries[0]["start"] > start:
                regions.append({"start": start, "keys": []})
            for entry in entries:
                names = [] if entry["name"] is None else [entry["name"]]
                if entry["is_section"]:
                    regions.append(entry)
                elif (
                    regions
                    and "name" not in regions[-1]
                    and regions[-1]["start"] >= start
                ):
                    regions[-1]["keys"].extend(names)
                else:
                    regions.append({"start": entry["start"], "keys": names})
        if not regions:
            regions.append({"start": 0, "keys": []})
        # YAML has more line endings than an editor counts. Keep one chunk per line.
        regions = [
            region
            for index, region in enumerate(regions)
            if index == 0 or region["start"] > regions[index - 1]["start"]
        ]
        for current, following in zip(regions, regions[1:]):
            current["end"] = following["start"] - 1
        regions[-1]["end"] = len(line_starts) - 1
        return {"fmt": "yaml", "regions": regions}

    @staticmethod
    def _parse_json_structure(content: str) -> dict[str, Any]:
        """Parse JSON file structure."""
        data = json.loads(content)
        if isinstance(data, dict):
            return {
                "fmt": "json",
                "type": "object",
                "keys": list(data),
                "size": len(data),
                "nested_objects": [
                    key for key, value in data.items() if isinstance(value, dict)
                ],
            }
        if isinstance(data, list):
            return {"fmt": "json", "type": "array", "keys": [], "size": len(data)}
        return {"fmt": "json", "type": "scalar", "keys": [], "size": 1}

    def chunk_content(
        self,
        content: str,
        structure: dict[str, Any],
        file_path: str,
    ) -> list[CodeChunk]:
        """Chunk configuration content based on structure."""
        fmt = structure.get("fmt")
        if fmt == "ini":
            return self._chunk_ini(content, structure, file_path)
        if fmt == "toml":
            return self._chunk_toml(content, structure, file_path)
        if fmt == "yaml":
            return self._chunk_yaml(content, structure, file_path)
        if fmt == "json":
            return self._chunk_json(content, structure, file_path)
        raise ValueError(f"Unsupported fmt: {fmt}")

    def _chunk_ini(
        self,
        content: str,
        structure: dict[str, Any],
        file_path: str,
    ) -> list[CodeChunk]:
        """Chunk INI file by sections."""
        chunks = []
        source = content.encode()
        line_starts = _line_starts(source)
        global_section = structure["global_section"]
        if global_section["end"] >= 0:
            chunk = _line_chunk(
                source,
                line_starts,
                (0, global_section["end"]),
                file_path,
                "ini",
                "ini_global",
                "[global]",
                {"section": "global", "keys": global_section["keys"]},
            )
            if chunk.content.strip():
                chunks.append(chunk)

        sections = structure["sections"]
        index = 0
        while index < len(sections):
            section = sections[index]
            name = section["name"]
            end_index = index
            related = []
            if self.config.group_related:
                available: dict[str, int] = {}
                for other_index in range(index + 1, len(sections)):
                    available.setdefault(sections[other_index]["name"], other_index)
                related = self._find_related_sections(name, available)
                if related:
                    end_index = max(available[other] for other in related)

            if related:
                names = [name, *related]
                node_type = "ini_section_group"
                context = f"[{', '.join(names)}]"
                metadata = {"sections": names, "grouped": True}
            else:
                node_type = "ini_section"
                context = f"[{name}]"
                metadata = {"section": name, "keys": section["keys"]}
            chunks.append(
                _line_chunk(
                    source,
                    line_starts,
                    (section["start"], sections[end_index]["end"]),
                    file_path,
                    "ini",
                    node_type,
                    context,
                    metadata,
                ),
            )
            index = end_index + 1
        return chunks

    @staticmethod
    def _chunk_toml(
        content: str,
        structure: dict[str, Any],
        file_path: str,
    ) -> list[CodeChunk]:
        """Chunk TOML file by tables."""
        chunks = []
        source = content.encode()
        line_starts = _line_starts(source)
        tables = structure["tables"]
        first_table = tables[0]["start"] if tables else len(line_starts)
        if first_table > 0:
            chunk = _line_chunk(
                source,
                line_starts,
                (0, first_table - 1),
                file_path,
                "toml",
                "toml_root",
                "[root]",
                {"keys": structure["root_keys"]},
            )
            if chunk.content.strip():
                chunks.append(chunk)
        for table in tables:
            name = table["name"]
            is_array = table["is_array"]
            chunks.append(
                _line_chunk(
                    source,
                    line_starts,
                    (table["start"], table["end"]),
                    file_path,
                    "toml",
                    "toml_array_table" if is_array else "toml_table",
                    f"[[{name}]]" if is_array else f"[{name}]",
                    {"table": name, "is_array": is_array},
                ),
            )
        return chunks

    @staticmethod
    def _chunk_yaml(
        content: str,
        structure: dict[str, Any],
        file_path: str,
    ) -> list[CodeChunk]:
        """Chunk YAML by top-level sections and contiguous root entries."""
        chunks = []
        source = content.encode()
        line_starts = _line_starts(source)
        for region in structure["regions"]:
            name = region.get("name")
            metadata = {"keys": region["keys"]}
            if name is not None:
                metadata.update(section=name, indent=region["indent"])
            chunk = _line_chunk(
                source,
                line_starts,
                (region["start"], region["end"]),
                file_path,
                "yaml",
                "yaml_root" if name is None else "yaml_section",
                "root" if name is None else name,
                metadata,
            )
            if chunk.content.strip():
                chunks.append(chunk)
        return chunks

    @staticmethod
    def _json_members(content: str, opening: int) -> list[tuple[int, int, str, Any]]:
        """Find the successive top-level members of an already validated container."""
        decoder = json.JSONDecoder()
        is_object = content[opening] == "{"
        members = []
        separator = opening
        while content[separator] not in "]}":
            member_start = _skip_json_whitespace(content, separator + 1)
            start = member_start
            key = ""
            if is_object:
                key, key_end = decoder.raw_decode(content, start)
                colon = _skip_json_whitespace(content, key_end)
                start = _skip_json_whitespace(content, colon + 1)
            value, end = decoder.raw_decode(content, start)
            next_separator = _skip_json_whitespace(content, end)
            # Give indentation on the member's own line to that member.
            newline = max(
                content.rfind(mark, separator + 1, member_start) for mark in "\r\n"
            )
            boundary = newline + 1 if newline >= 0 else member_start
            members.append((boundary, next_separator, key, value))
            separator = next_separator
        return members

    def _chunk_json(
        self,
        content: str,
        structure: dict[str, Any],
        file_path: str,
    ) -> list[CodeChunk]:
        """Chunk JSON at top-level member boundaries."""
        kind = structure["type"]
        size = structure["size"]
        if (
            kind == "scalar"
            or (kind == "array" and size <= 10)
            or (
                kind == "object"
                and (size == 0 or (self.config.preserve_structure and size <= 5))
            )
        ):
            metadata: dict[str, Any] = {"fmt": "json", "name": "root"}
            if kind == "object":
                metadata["keys"] = structure["keys"]
            elif kind == "array":
                metadata["size"] = size
            return [
                CodeChunk(
                    content=content,
                    start_line=1,
                    end_line=bisect_right(_line_starts(content), len(content) - 1),
                    node_type=f"json_{kind}",
                    parent_context="root",
                    file_path=file_path,
                    language="json",
                    byte_start=0,
                    byte_end=len(content.encode()),
                    metadata=metadata,
                ),
            ]

        opening = _skip_json_whitespace(content)
        members = self._json_members(content, opening)
        is_object = kind == "object"
        group_size = 1 if is_object else max(1, self.config.chunk_size)
        line_starts = _line_starts(content)
        chunks = []
        byte_start = 0
        for first in range(0, len(members), group_size):
            after = min(first + group_size, len(members))
            start, _, key, value = members[first]
            if first == 0:
                start = 0
            if after < len(members):
                end = members[after][0]
                comma = members[after - 1][1]
                closing = "}" if is_object else "]"
                chunk_content = (
                    content[start:comma] + content[comma + 1 : end] + closing
                )
            else:
                end = len(content)
                chunk_content = content[start:end]
            if first > 0:
                newline = ""
                if content[start - 2 : start] == "\r\n":
                    newline = "\r\n"
                elif content[start - 1] in "\r\n":
                    newline = content[start - 1]
                chunk_content = content[opening] + newline + chunk_content

            if is_object:
                name = key
                node_type = "json_property"
                metadata = {
                    "key": key,
                    "value_type": type(value).__name__,
                    "is_nested": isinstance(value, dict | list),
                }
            else:
                name = f"items[{first}:{after}]"
                node_type = "json_array_chunk"
                metadata = {"start_index": first, "end_index": after}
            byte_end = byte_start + len(content[start:end].encode())
            chunks.append(
                CodeChunk(
                    content=chunk_content,
                    start_line=bisect_right(line_starts, start),
                    end_line=bisect_right(line_starts, end - 1),
                    node_type=node_type,
                    parent_context=name,
                    file_path=file_path,
                    language="json",
                    byte_start=byte_start,
                    byte_end=byte_end,
                    metadata={"fmt": "json", "name": name, **metadata},
                ),
            )
            byte_start = byte_end
        return chunks

    @staticmethod
    def _find_related_sections(
        section_name: str,
        all_sections: dict[str, Any],
    ) -> list[str]:
        """Find sections related to the given section."""
        related: list[str] = []
        base_name = section_name.lower()
        # 1) Numeric suffix pattern: server1, server2, ...
        base_without_number = re.sub(r"\d+$", "", base_name)
        if base_without_number != base_name:
            related.extend(
                other
                for other in all_sections
                if other != section_name
                and other.lower().startswith(base_without_number)
            )
        # 2) Underscore prefix pattern: server_a, server_b
        parts = base_name.split("_")
        if len(parts) > 1:
            prefix = parts[0]
            related.extend(
                other
                for other in all_sections
                if other != section_name and other.lower().startswith(prefix)
            )
        # 3) Hyphen prefix pattern: server-1, server-2
        hyphen_prefix = base_name.split("-")[0]
        related.extend(
            other
            for other in all_sections
            if other != section_name and other.lower().startswith(hyphen_prefix)
        )
        # Deduplicate while preserving order
        seen: set[str] = set()
        unique_related: list[str] = []
        for r in related:
            if r not in seen:
                unique_related.append(r)
                seen.add(r)
        return unique_related[:3]

    @staticmethod
    def get_supported_formats() -> list[str]:
        """Get list of supported formats."""
        return ["ini", "json", "toml", "yaml"]

    @staticmethod
    def get_format_extensions() -> dict[str, list[str]]:
        """Get file extensions for each fmt."""
        return {
            "ini": [".ini", ".cfg", ".conf"],
            "toml": [".toml"],
            "yaml": [".yaml", ".yml"],
            "json": [".json"],
        }
