"""Tests for ConfigProcessor.

Tests section-based chunking for INI, TOML, YAML, and JSON files.
"""

import json
from pathlib import Path

import pytest
import yaml

from chunker.processors.config import ConfigProcessor, ProcessorConfig
from chunker.types import CodeChunk


class TestConfigProcessor:
    """Test ConfigProcessor functionality."""

    def setup_method(self):
        """Set up test fixtures."""
        self.processor = ConfigProcessor()

    def test_can_handle_by_extension(self):
        """Test file handling detection by extension."""
        assert self.processor.can_handle("config.ini")
        assert self.processor.can_handle("settings.cfg")
        assert self.processor.can_handle("app.conf")
        assert self.processor.can_handle("pyproject.toml")
        assert self.processor.can_handle("config.yaml")
        assert self.processor.can_handle("settings.yml")
        assert self.processor.can_handle("config.json")
        assert not self.processor.can_handle("script.py")
        assert not self.processor.can_handle("document.txt")
        assert not self.processor.can_handle("image.png")

    def test_can_handle_by_name(self):
        """Test file handling detection by name."""
        assert self.processor.can_handle("config")
        assert self.processor.can_handle("settings")
        assert self.processor.can_handle(".env")
        assert not self.processor.can_handle("readme")

    def test_format_detection_ini(self):
        """Test INI fmt detection."""
        ini_content = """
[database]
host = localhost
port = 3306

[cache]
enabled = true
ttl = 3600
"""
        assert self.processor.detect_format("config.ini", ini_content) == "ini"
        assert self.processor.detect_format("unknown", ini_content) == "ini"

    def test_format_detection_json(self):
        """Test JSON fmt detection."""
        json_content = '{"name": "test", "version": "1.0.0"}'
        assert (
            self.processor.detect_format(
                "config.json",
                json_content,
            )
            == "json"
        )
        assert self.processor.detect_format("unknown", json_content) == "json"

    def test_format_detection_yaml(self):
        """Test YAML fmt detection."""
        yaml_content = (
            "\nname: test\nversion: 1.0.0\nfeatures:\n  - authentication\n  - logging\n"
        )
        try:
            assert (
                self.processor.detect_format(
                    "config.yaml",
                    yaml_content,
                )
                == "yaml"
            )
            assert (
                self.processor.detect_format(
                    "unknown",
                    yaml_content,
                )
                == "yaml"
            )
        except ImportError:
            pytest.skip("yaml library not available")

    def test_format_detection_toml(self):
        """Test TOML fmt detection."""
        toml_content = """
[package]
name = "test"
version = "1.0.0"

[[dependencies]]
name = "requests"
version = "2.28.0\"
"""
        for path in ("pyproject.toml", "unknown"):
            assert self.processor.detect_format(path, toml_content) == "toml"

    def test_chunk_ini_file(self):
        """Test chunking INI files."""
        ini_content = """# Global settings
debug = true

[server]
host = 0.0.0.0
port = 8080
workers = 4

[database]
host = localhost
port = 5432
name = myapp
user = admin

[cache]
enabled = true
host = redis.local
port = 6379
"""
        chunks = self.processor.process("config.ini", ini_content)
        assert len(chunks) >= 3
        section_names = []
        for chunk in chunks:
            assert isinstance(chunk, CodeChunk)
            assert chunk.language == "ini"
            assert chunk.file_path == "config.ini"
            assert chunk.start_line > 0
            assert chunk.end_line >= chunk.start_line
            assert chunk.content
            if "section" in chunk.metadata:
                section_names.append(chunk.metadata["section"])
        assert "server" in section_names
        assert "database" in section_names
        assert "cache" in section_names

    @classmethod
    def test_chunk_ini_with_grouping(cls):
        """Test INI chunking with related section grouping."""
        ini_content = """
[server1]
host = server1.example.com
port = 8080

[server2]
host = server2.example.com
port = 8080

[server3]
host = server3.example.com
port = 8080

[database]
host = db.example.com
port = 5432
"""
        processor = ConfigProcessor(ProcessorConfig(group_related=True))
        chunks = processor.process("servers.ini", ini_content)
        grouped_chunk = None
        for chunk in chunks:
            if chunk.metadata.get("grouped"):
                grouped_chunk = chunk
                break
        assert grouped_chunk is not None
        assert len(grouped_chunk.metadata["sections"]) > 1
        assert all("server" in s for s in grouped_chunk.metadata["sections"])

    def test_chunk_json_object(self):
        """Test chunking JSON objects."""
        json_content = json.dumps(
            {
                "name": "myapp",
                "version": "1.0.0",
                "dependencies": {"express": "^4.18.0", "mongoose": "^6.0.0"},
                "scripts": {"start": "node index.js", "test": "jest"},
            },
            indent=2,
        )
        chunks = self.processor.process("package.json", json_content)
        for chunk in chunks:
            assert isinstance(chunk, CodeChunk)
            assert chunk.language == "json"
            assert chunk.file_path == "package.json"
            assert chunk.content
            parsed = json.loads(chunk.content)
            assert isinstance(parsed, dict | list)

    @classmethod
    def test_chunk_json_array(cls):
        """Test chunking JSON arrays."""
        data = [{"id": i, "name": f"item{i}"} for i in range(100)]
        json_content = json.dumps(data, indent=2)
        processor = ConfigProcessor(ProcessorConfig(chunk_size=20))
        chunks = processor.process("data.json", json_content)
        assert len(chunks) > 1
        for chunk in chunks:
            assert chunk.node_type in {"json_array", "json_array_chunk"}
            parsed = json.loads(chunk.content)
            assert isinstance(parsed, list)

    def test_chunk_yaml_file(self):
        """Test chunking YAML files."""
        yaml_content = """
# Application configuration
name: myapp
version: 1.0.0

server:
  host: 0.0.0.0
  port: 8080
  ssl:
    enabled: true
    cert: /path/to/cert

database:
  host: localhost
  port: 5432
  credentials:
    user: admin
    password: secret

features:
  - authentication
  - logging
  - caching
"""
        try:
            import yaml as _yaml

            assert _yaml is not None
        except ImportError:
            pytest.skip("yaml library not available")
        chunks = self.processor.process("config.yaml", yaml_content)
        assert len(chunks) >= 2
        section_names = []
        for chunk in chunks:
            assert chunk.language == "yaml"
            if "section" in chunk.metadata:
                section_names.append(chunk.metadata["section"])
        assert "server" in section_names
        assert "database" in section_names

    def test_chunk_toml_file(self):
        """Test chunking TOML files."""
        toml_content = """
# Project configuration
name = "myproject"
version = "0.1.0"

[build]
target = "x86_64"
opt-level = 3

[dependencies]
serde = "1.0"
tokio = { version = "1.0", features = ["full"] }

[[bin]]
name = "app"
path = "src/main.rs"

[[bin]]
name = "cli"
path = "src/cli.rs\"
"""
        chunks = self.processor.process("Cargo.toml", toml_content)
        assert len(chunks) >= 3
        table_types = set()
        for chunk in chunks:
            assert chunk.language == "toml"
            table_types.add(chunk.node_type)
        assert "toml_root" in table_types or "toml_table" in table_types

    def test_preserve_comments(self):
        """Test that comments are preserved in chunks."""
        ini_content = """
# Global configuration
# These settings apply to all sections
debug = true

[server]
# Server configuration
host = 0.0.0.0  # Bind to all interfaces
port = 8080     # Default port
"""
        chunks = self.processor.process("config.ini", ini_content)
        for chunk in chunks:
            if "[server]" in chunk.content:
                assert "# Server configuration" in chunk.content
                assert "# Bind to all interfaces" in chunk.content

    def test_handle_malformed_config(self):
        """Test handling of malformed configuration files."""
        malformed_ini = """
[section1
key = value

[section2]
invalid line without equals
key2 = value2
"""
        fmt = self.processor.detect_format("bad.ini", malformed_ini)
        assert fmt == "ini"
        try:
            chunks = self.processor.process("bad.ini", malformed_ini)
            assert len(chunks) > 0
        except (FileNotFoundError, OSError, SyntaxError) as e:
            assert "parse" in str(e).lower() or "fmt" in str(e).lower()

    def test_empty_file_handling(self):
        """Test handling of empty files."""
        assert self.processor.detect_format("empty.ini", "") is None
        assert self.processor.detect_format("empty.json", "   ") is None

    def test_env_file_handling(self):
        """Test handling of .env files."""
        env_content = """
# Database configuration
DB_HOST=localhost
DB_PORT=5432
DB_NAME=myapp

# API Keys
API_KEY=secret123
SECRET_KEY=verysecret

# Feature flags
ENABLE_CACHE=true
DEBUG_MODE=false
"""
        assert self.processor.can_handle(".env")
        fmt = self.processor.detect_format(".env", env_content)
        assert fmt == "ini"
        chunks = self.processor.process(".env", env_content)
        assert len(chunks) > 0

    def test_get_supported_formats(self):
        """Test getting supported formats."""
        formats = self.processor.get_supported_formats()
        assert "ini" in formats
        assert "json" in formats

    def test_get_format_extensions(self):
        """Test getting fmt extensions."""
        extensions = self.processor.get_format_extensions()
        assert ".ini" in extensions["ini"]
        assert ".cfg" in extensions["ini"]
        assert ".json" in extensions["json"]
        assert ".yaml" in extensions["yaml"]
        assert ".toml" in extensions["toml"]


def assert_source_chunks(chunks, source, expected):
    source_bytes = source.encode()
    assert [
        (
            chunk.node_type,
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.byte_start,
            chunk.byte_end,
        )
        for chunk in chunks
    ] == expected
    for chunk in chunks:
        assert source_bytes[chunk.byte_start : chunk.byte_end] == chunk.content.encode()


def test_ini_repeated_sections_and_inline_comments():
    source = "# preface\n[a] # first\nx=é\n; between\n[a] ; second\nx=2"
    chunks = ConfigProcessor().process("config.ini", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("ini_global", "# preface", 1, 1, 0, 9),
            ("ini_section", "[a] # first\nx=é\n; between", 2, 4, 10, 36),
            ("ini_section", "[a] ; second\nx=2", 5, 6, 37, 53),
        ],
    )
    assert [chunk.metadata["keys"] for chunk in chunks] == [[], ["x"], ["x"]]


def test_ini_group_keeps_intervening_section_once():
    source = "[a1]\nx=1\n[b]\nx=2\n[a2]\nx=3\n[c]\nx=4"
    chunks = ConfigProcessor().process("config.ini", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("ini_section_group", "[a1]\nx=1\n[b]\nx=2\n[a2]\nx=3", 1, 6, 0, 25),
            ("ini_section", "[c]\nx=4", 7, 8, 26, 33),
        ],
    )
    assert chunks[0].metadata["sections"] == ["a1", "a2"]
    assert chunks[0].chunk_id == "0ed2424e89d418883b47de93732a92d3f2c4e0df"


def test_ini_crlf_preserves_sections_and_bytes_on_disk(tmp_path):
    source = "[a]\r\nx=café\r\n[b]\r\ny=2"
    path = tmp_path / "config.ini"
    path.write_bytes(source.encode())
    processor = ConfigProcessor()
    expected = [
        ("ini_section", "[a]\r\nx=café", 1, 2, 0, 12),
        ("ini_section", "[b]\r\ny=2", 3, 4, 14, 22),
    ]
    assert_source_chunks(processor.process(str(path), source), source, expected)
    assert [
        (
            chunk.chunk_type,
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.start_byte,
            chunk.end_byte,
        )
        for chunk in processor.process_file(path)
    ] == expected


@pytest.mark.parametrize(
    ("source", "path", "expected"),
    [
        (
            "URL=http://x",
            "settings.unknown",
            [("ini_global", "URL=http://x", 1, 1, 0, 12)],
        ),
        (
            "[a]\nURL=http://x",
            "settings",
            [("ini_section", "[a]\nURL=http://x", 1, 2, 0, 16)],
        ),
        (
            "# first\n# second",
            "settings",
            [("ini_global", "# first\n# second", 1, 2, 0, 16)],
        ),
        ("- package.json", "settings", [("yaml_root", "- package.json", 1, 1, 0, 14)]),
        ("bad: [\ntext", "settings", [("ini_global", "bad: [\ntext", 1, 2, 0, 11)]),
    ],
)
def test_extensionless_format_detection_keeps_text(source, path, expected):
    processor = ConfigProcessor()
    assert_source_chunks(processor.process(source, path), source, expected)
    assert_source_chunks(processor.process(path, source), source, expected)


def test_toml_repeated_array_tables_and_inline_comments():
    source = '# preface\n[[a]] # one\nx=1\n# between\n["b-key"] # two\ny=2\n[[a]]\nx=3'
    chunks = ConfigProcessor().process("config.toml", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("toml_root", "# preface", 1, 1, 0, 9),
            ("toml_array_table", "[[a]] # one\nx=1\n# between", 2, 4, 10, 35),
            ("toml_table", '["b-key"] # two\ny=2', 5, 6, 36, 55),
            ("toml_array_table", "[[a]]\nx=3", 7, 8, 56, 65),
        ],
    )
    assert [chunk.metadata["name"] for chunk in chunks] == [
        "[root]",
        "[[a]]",
        '["b-key"]',
        "[[a]]",
    ]


def test_toml_headers_inside_multiline_values_are_text():
    source = 'value = """one\n[fake]\nend"""\narr = [\n[1, 2]\n]\n["a]b"]\nx=1'
    assert_source_chunks(
        ConfigProcessor().process("config.toml", source),
        source,
        [
            (
                "toml_root",
                'value = """one\n[fake]\nend"""\narr = [\n[1, 2]\n]',
                1,
                6,
                0,
                45,
            ),
            ("toml_table", '["a]b"]\nx=1', 7, 8, 46, 57),
        ],
    )


def test_yaml_top_level_sections_and_root_runs():
    source = '# préface\na: # first\n  x: 1\n# between\n"b-key":\n  y: 2\nflag: true\nc-key:\n  z: 3'
    chunks = ConfigProcessor().process("config.yaml", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("yaml_root", "# préface", 1, 1, 0, 10),
            ("yaml_section", "a: # first\n  x: 1\n# between", 2, 4, 11, 38),
            ("yaml_section", '"b-key":\n  y: 2', 5, 6, 39, 54),
            ("yaml_root", "flag: true", 7, 7, 55, 65),
            ("yaml_section", "c-key:\n  z: 3", 8, 9, 66, 79),
        ],
    )
    assert [chunk.metadata["name"] for chunk in chunks] == [
        "root",
        "a",
        "b-key",
        "root",
        "c-key",
    ]
    assert [chunk.metadata["keys"] for chunk in chunks] == [
        [],
        ["x"],
        ["y"],
        ["flag"],
        ["z"],
    ]


def test_yaml_ends_each_block_section_before_the_next_key():
    source = "a:\n  x: 1\nb:\n  y: 2"
    assert_source_chunks(
        ConfigProcessor().process("x.yaml", source),
        source,
        [
            ("yaml_section", "a:\n  x: 1", 1, 2, 0, 9),
            ("yaml_section", "b:\n  y: 2", 3, 4, 10, 19),
        ],
    )


def test_yaml_multiple_documents_list_custom_tag_and_duplicates():
    source = "---\n- !Ref café\n- next\n...\n---\nkey:\n  a: 1\nkey:\n  b: !Thing two"
    chunks = ConfigProcessor().process("config.yaml", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("yaml_root", "---\n- !Ref café\n- next\n...", 1, 4, 0, 27),
            ("yaml_root", "---", 5, 5, 28, 31),
            ("yaml_section", "key:\n  a: 1", 6, 7, 32, 43),
            ("yaml_section", "key:\n  b: !Thing two", 8, 9, 44, 64),
        ],
    )


def test_yaml_single_section_keeps_chunk_id():
    (chunk,) = ConfigProcessor().process("x.yaml", "b:\n  y: 2")
    assert chunk.chunk_id == "ba5632021c722efbec9b6e913323b647a7f03fe0"


def test_split_json_properties_keep_nested_text_and_source_spans():
    source = '{\r\n  "café": {"deep": [1,2,3]},\r\n  "b": 1e0\r\n}'
    chunks = ConfigProcessor(
        ProcessorConfig(preserve_structure=False, chunk_size=1),
    ).process("config.json", source)
    assert [
        (
            chunk.content,
            chunk.start_line,
            chunk.end_line,
            chunk.byte_start,
            chunk.byte_end,
        )
        for chunk in chunks
    ] == [
        ('{\r\n  "café": {"deep": [1,2,3]}\r\n}', 1, 2, 0, 34),
        ('{\r\n  "b": 1e0\r\n}', 3, 4, 34, 47),
    ]
    assert [source.encode()[chunk.byte_start : chunk.byte_end] for chunk in chunks] == [
        b'{\r\n  "caf\xc3\xa9": {"deep": [1,2,3]},\r\n',
        b'  "b": 1e0\r\n}',
    ]
    assert [json.loads(chunk.content) for chunk in chunks] == [
        {"café": {"deep": [1, 2, 3]}},
        {"b": 1.0},
    ]


def test_split_json_array_tracks_item_groups_and_positions():
    source = '[\n0,1,2,3,4,5,6,7,8,9,\n{"deep":[10,11,12]}\n]'
    chunks = ConfigProcessor(ProcessorConfig(chunk_size=10)).process(
        "config.json", source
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
    ] == [
        ("[\n0,1,2,3,4,5,6,7,8,9\n]", 1, 2, 0, 23),
        ('[\n{"deep":[10,11,12]}\n]', 3, 4, 23, 44),
    ]
    assert [source.encode()[chunk.byte_start : chunk.byte_end] for chunk in chunks] == [
        b"[\n0,1,2,3,4,5,6,7,8,9,\n",
        b'{"deep":[10,11,12]}\n]',
    ]
    assert [chunk.parent_context for chunk in chunks] == ["items[0:10]", "items[10:11]"]
    assert [
        value for chunk in chunks for value in json.loads(chunk.content)
    ] == json.loads(source)


def test_split_json_keeps_duplicate_properties_and_same_line_offsets():
    source = '{"same":1,"same":2}'
    chunks = ConfigProcessor(ProcessorConfig(preserve_structure=False)).process(
        "config.json", source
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
    ] == [
        ('{"same":1}', 1, 1, 0, 10),
        ('{"same":2}', 1, 1, 10, 19),
    ]


@pytest.mark.parametrize(
    ("source", "kind"), [("42", "json_scalar"), ("{}", "json_object")]
)
def test_json_scalar_and_empty_object_preserve_source(source, kind):
    chunks = ConfigProcessor(ProcessorConfig(preserve_structure=False)).process(
        "config.json", source
    )
    assert_source_chunks(chunks, source, [(kind, source, 1, 1, 0, 2)])


@pytest.mark.parametrize(
    ("file_path", "source", "error"),
    [
        ("config.json", '{"invalid":}', ValueError),
        ("config.toml", "[table\nkey=1", ValueError),
        ("config.yaml", "key: [broken", yaml.YAMLError),
    ],
)
def test_known_formats_report_parse_errors(file_path, source, error):
    with pytest.raises(error):
        ConfigProcessor().process(file_path, source)


@pytest.mark.parametrize(
    ("content", "path"),
    [
        ("42.5", "x.json"),
        ("plain text", "settings"),
        ("42", r"C:\app.json"),
        ("plain text", r"C:\settings"),
        ("one\rtwo.json", "settings"),
        ("x = 1", "C:/dir/app.ini"),
        ("a: 1", "dir[1]/app.yaml"),
        ("one.two", "a.conf"),
    ],
)
def test_process_finds_the_path_in_both_orders(content, path):
    for arguments in ((content, path), (path, content)):
        (chunk,) = ConfigProcessor().process(*arguments)
        assert (chunk.content, chunk.file_path) == (content, path)


def test_process_accepts_empty_content_in_both_orders():
    assert ConfigProcessor().process("settings", "") == []
    assert ConfigProcessor().process("", "settings") == []


@pytest.mark.parametrize(
    ("newline", "path", "parts"),
    [
        (newline, path, parts)
        for path, parts in [
            ("x.ini", ["# é|", "[a]|x = 1|", "[b]|y = 2|"]),
            ("x.yaml", ["r: é|", "a:|  x: 1|", "b:|  y: 2|"]),
            ("x.toml", ["r = 1|", "[a]|x = 'é'|", "[b]|y = 2|"]),
        ]
        for newline in ["\n", "\r\n", "\r"]
        # A lone CR is not valid in TOML.
        if (path, newline) != ("x.toml", "\r")
    ],
)
def test_line_endings_keep_chunks_and_positions(tmp_path, newline, path, parts):
    parts = [part.replace("|", newline) for part in parts]
    source = "".join(parts)
    # Only the last chunk keeps its line ending.
    contents = [part.removesuffix(newline) for part in parts[:-1]] + parts[-1:]
    first = len(parts[0].encode())
    second = first + len(parts[1].encode())
    lines = [(1, 1), (2, 3), (4, 5)]
    chunks = ConfigProcessor().process(path, source)
    assert [chunk.content for chunk in chunks] == contents
    assert [(chunk.start_line, chunk.end_line) for chunk in chunks] == lines
    assert [chunk.byte_start for chunk in chunks] == [0, first, second]
    file = tmp_path / path
    file.write_bytes(source.encode())
    from_file = ConfigProcessor().process_file(file)
    assert [chunk.content for chunk in from_file] == contents
    assert [(chunk.start_line, chunk.end_line) for chunk in from_file] == lines


@pytest.mark.parametrize(
    "source",
    [
        "a:\n  x: é|--- # two\nb:\n  y: 1|--- # three\nc:\n  z: 1\n",
        "é|---\nfoo\n",
    ],
)
@pytest.mark.parametrize("mark", ["\u0085", "\u2028", "\u2029"])
def test_yaml_line_separators_do_not_overlap_chunks(source, mark):
    source = source.replace("|", mark)
    chunks = ConfigProcessor().process("x.yaml", source)
    data = source.encode()
    position = 0
    for chunk in chunks:
        assert position <= chunk.byte_start <= chunk.byte_end <= len(data)
        assert not data[position : chunk.byte_start].strip()
        assert data[chunk.byte_start : chunk.byte_end].decode() == chunk.content
        position = chunk.byte_end
    assert position == len(data)


@pytest.mark.parametrize("prefix", ["", "--- &root\n", "--- !!map\n"])
def test_yaml_root_properties_do_not_move_the_sections(prefix):
    sections = ["a:\n    x: 1", "? b\n:\n    y: 2"]
    chunks = ConfigProcessor().process("x.yaml", prefix + "\n".join(sections))
    assert [chunk.content for chunk in chunks] == [
        *([prefix.rstrip()] if prefix else []),
        *sections,
    ]
    assert [chunk.metadata["indent"] for chunk in chunks[-2:]] == [0, 0]


@pytest.mark.parametrize("name", ["app.yaml", "settings"])
def test_can_handle_accepts_a_path_object(name):
    assert ConfigProcessor().can_handle(Path(name))


def test_lone_cr_decides_the_order_and_the_format():
    processor = ConfigProcessor()
    for arguments in (("42.5\r", "unknown"), ("unknown", "42.5\r")):
        (chunk,) = processor.process(*arguments)
        assert (chunk.content, chunk.file_path) == ("42.5\r", "unknown")
    text = "# first\rURL=http://x"
    assert processor.detect_format("unknown", text) == "ini"
    assert processor.can_handle("unknown", text)


@pytest.mark.parametrize("prefix", ["", "? a\n: "])
def test_yaml_nesting_is_limited(prefix):
    source = f"{prefix}{'[' * 1001}{']' * 1001}"
    with pytest.raises(yaml.YAMLError, match="more than 1000 nested"):
        ConfigProcessor().process("x.yaml", source)


@pytest.mark.parametrize("source", ["a: *missing", "a: &x 1\n---\nb: *x"])
def test_yaml_undefined_alias_is_an_error(source):
    processor = ConfigProcessor()
    with pytest.raises(yaml.YAMLError, match="undefined alias"):
        processor.process("x.yaml", source)
    assert processor.detect_format("unknown", source) is None


def test_yaml_defined_alias_is_accepted():
    source = "a: &x\n  k: 1\nb: *x"
    chunks = ConfigProcessor().process("x.yaml", source)
    assert [chunk.content for chunk in chunks] == ["a: &x\n  k: 1", "b: *x"]


def test_yaml_explicit_keys_begin_at_the_question_mark():
    source = (
        "a:\n  x: 1\n"
        "? # comment\n  name\n:\n  y: 1\n"
        "? [p, q]\n: 1\n"
        'q: "?\n  ?\n  end"\n'
        "b: |\n  ?\n"
        "c:\n  z: 1"
    )
    chunks = ConfigProcessor().process("x.yaml", source)
    assert_source_chunks(
        chunks,
        source,
        [
            ("yaml_section", "a:\n  x: 1", 1, 2, 0, 9),
            ("yaml_section", "? # comment\n  name\n:\n  y: 1", 3, 6, 10, 37),
            ("yaml_root", '? [p, q]\n: 1\nq: "?\n  ?\n  end"', 7, 11, 38, 67),
            ("yaml_section", "b: |\n  ?", 12, 13, 68, 76),
            ("yaml_section", "c:\n  z: 1", 14, 15, 77, 86),
        ],
    )
    assert [chunk.parent_context for chunk in chunks] == ["a", "name", "root", "b", "c"]
    assert chunks[2].metadata["keys"] == ["q"]


def test_ini_byte_order_mark_hides_nothing():
    chunks = ConfigProcessor().process("x.ini", "\ufeff[a]\nx=1\n[b]\ny=1")
    assert [chunk.content for chunk in chunks] == ["\ufeff[a]\nx=1", "[b]\ny=1"]
    assert [chunk.metadata["section"] for chunk in chunks] == ["a", "b"]
    (chunk,) = ConfigProcessor().process("x.ini", "\ufeffx=1")
    assert chunk.metadata["keys"] == ["x"]


@pytest.mark.parametrize(
    ("path", "source", "end_line"),
    [
        ("x.ini", "[a]\nx=1\n", 2),
        ("x.toml", "[a]\nx=1\n", 2),
        ("x.yaml", "a:\n  x: 1\n", 2),
        ("x.json", '{"a":\n1}\n', 2),
        ("x.ini", "[a]\nx=1\n\n", 3),
    ],
)
def test_end_line_is_the_last_line_of_the_file(path, source, end_line):
    (chunk,) = ConfigProcessor().process(path, source)
    assert (chunk.content, chunk.end_line) == (source, end_line)


def test_json_numbers_of_python_are_accepted():
    (chunk,) = ConfigProcessor().process("x.json", '{"a": NaN, "b": -Infinity}')
    assert chunk.metadata["keys"] == ["a", "b"]


@pytest.mark.parametrize(
    "source",
    [
        "9" * 5000,
        "[" * 100_000,
        "[a]\nx = " + "9" * 5000,
        "[a]\nx = " + "[" * 5000 + "]" * 5000,
        '{"a": ' + "9" * 5000 + "}",
    ],
    ids=["number", "deep-json", "toml-number", "deep-toml", "json-number"],
)
def test_unknown_format_with_extreme_values_is_kept(source):
    (chunk,) = ConfigProcessor().process("settings", source)
    assert chunk.content == source
