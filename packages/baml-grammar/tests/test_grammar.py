"""Tests for the installed native BAML grammar capsule."""

from pathlib import Path

import pytest
from tree_sitter import Language, Parser
from treesitter_chunker_baml_grammar import language


FIXTURES = Path(__file__).parent / "fixtures"


def walk(node):
    yield node
    for child in node.children:
        yield from walk(child)


def test_abi_and_capsule():
    grammar = Language(language())
    assert grammar.abi_version == 15
    parser = Parser(grammar)
    tree = parser.parse(b'function hello() -> string { client: "x" prompt: `hi` }')
    assert not tree.root_node.has_error


def test_current_baml_fixtures_parse_without_recovery():
    parser = Parser(Language(language()))
    expected = {
        "client-assignments.baml": ["client_declaration"] * 3,
        "companions.baml": ["function_declaration"] * 3,
        "complex-prompt.baml": ["function_declaration"],
        "declarations.baml": [
            "class_declaration",
            "enum_declaration",
            "interface_declaration",
            "implements_for_declaration",
            "client_declaration",
            "generator_declaration",
            "retry_policy_declaration",
            "template_string_declaration",
            "test_declaration",
            "testset_declaration",
        ],
        "generics-bigint.baml": [
            "class_declaration",
            "type_alias_declaration",
            "function_declaration",
        ],
        "legacy-config.baml": ["client_declaration"],
        "prompt-crlf.baml": ["function_declaration"] * 3,
        "prompt-variants.baml": ["function_declaration"] * 3,
        "release-0201.baml": [
            "class_declaration",
            "function_declaration",
            "type_alias_declaration",
            "function_declaration",
        ],
    }
    for name, declarations in expected.items():
        source = (FIXTURES / name).read_bytes()
        root = parser.parse(source).root_node
        assert not root.has_error, name
        assert not any(node.is_error or node.is_missing for node in walk(root)), name
        assert [node.type for node in root.named_children] == declarations, name
        for node in root.named_children:
            assert source[node.start_byte : node.end_byte], name
        for prompt in (node for node in walk(root) if node.type == "prompt_field"):
            value = prompt.child_by_field_name("value")
            assert value is not None
            body = source[value.start_byte : value.end_byte]
            assert source[prompt.start_byte : prompt.end_byte].startswith(b"prompt")
            assert body.startswith((b"`", b'#"'))
            for interpolation in (
                node for node in walk(value) if node.type == "interpolation"
            ):
                text = source[interpolation.start_byte : interpolation.end_byte]
                assert text.startswith(b"${") and text.endswith(b"}")


def test_crlf_spans_are_original_byte_offsets():
    source = (FIXTURES / "prompt-crlf.baml").read_bytes()
    root = Parser(Language(language())).parse(source).root_node
    assert b"\r\n" in source
    declarations = root.named_children
    assert declarations[1].start_byte == source.index(b"function multiline_prompt")
    assert source[declarations[1].start_byte : declarations[1].end_byte].endswith(b"}")


def test_implements_for_exposes_interface_and_target_fields():
    source = (FIXTURES / "declarations.baml").read_bytes()
    root = Parser(Language(language())).parse(source).root_node
    implementation = next(
        node
        for node in root.named_children
        if node.type == "implements_for_declaration"
    )
    interface = implementation.child_by_field_name("interface")
    target = implementation.child_by_field_name("target")
    assert interface is not None and target is not None
    assert source[interface.start_byte : interface.end_byte] == b"Named"
    assert source[target.start_byte : target.end_byte] == b"Box<string>"


def test_companions_and_multiline_return_type_have_exact_spans():
    source = (FIXTURES / "companions.baml").read_bytes()
    root = Parser(Language(language())).parse(source).root_node
    label, check, factory = root.named_children
    assert label.child_by_field_name("name").text == b"Label"
    assert label.child_by_field_name("return_type").text == b"string"
    companions = [node for node in walk(check) if node.type == "companion_expression"]
    assert [node.text for node in companions] == [b"Label @spec", b"Label@parse"]
    assert [node.child_by_field_name("function").text for node in companions] == [
        b"Label",
        b"Label",
    ]
    assert [node.child_by_field_name("companion").text for node in companions] == [
        b"spec",
        b"parse",
    ]
    return_type = factory.child_by_field_name("return_type")
    assert return_type.type == "function_type"
    # A checkout on Windows can have CRLF line ends in the fixture.
    text = return_type.text.replace(b"\r\n", b"\n")
    assert text == b"(\n  left: int,\n  right: int,\n) -> int throws never"


def test_client_assignment_uses_the_existing_declaration_kind_and_name_field():
    source = (FIXTURES / "client-assignments.baml").read_bytes()
    root = Parser(Language(language())).parse(source).root_node
    clients = root.named_children
    assert [client.child_by_field_name("name").text for client in clients] == [
        b"Primary",
        b"Secondary",
        b"Configured",
    ]
    values = [client.child_by_field_name("value") for client in clients]
    assert [value.type for value in values] == [
        "call_expression",
        "identifier",
        "constructor_expression",
    ]
    assert values[1].text == b"Primary"
    arguments = values[0].child_by_field_name("arguments").named_children
    assert [node.type for node in arguments] == ["named_argument", "named_argument"]
    assert [node.child_by_field_name("name").text for node in arguments] == [
        b"model",
        b"api_key",
    ]
    assert [node.child_by_field_name("value").text for node in arguments] == [
        b'"gpt-4o-mini"',
        b'"fake"',
    ]
    assert all(
        source[node.start_byte : node.end_byte].endswith(b";") for node in clients
    )


def test_unquoted_options_keep_their_value_spans():
    source = (FIXTURES / "legacy-config.baml").read_bytes()
    root = Parser(Language(language())).parse(source).root_node
    entries = {
        node.child_by_field_name("key").text: node.child_by_field_name("value")
        for node in walk(root)
        if node.type == "config_entry"
    }
    assert entries[b"model"].text == b"gpt-3.5-turbo"
    assert entries[b"base_url"].type == "config_url"
    assert entries[b"base_url"].text == b"https://example.org:8443/v1"
    assert entries[b"api_key"].type == "config_value_path"
    assert entries[b"api_key"].text == b"env.EXAMPLE_KEY"
    assert any(node.type == "comment" for node in walk(root))


@pytest.mark.parametrize("line_ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("annotation", [b"", b": int"])
def test_type_is_also_a_local_binding_name(line_ending, annotation):
    source = line_ending.join(
        [
            b"function F(t: reflect.Type) -> int {",
            b"  let type" + annotation + b" = 42;",
            b"  let type T = t;",
            b"  type",
            b"}",
        ],
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    body = root.named_children[0].child_by_field_name("body")
    binding, type_binding, tail = body.named_children
    assert binding.type == "let_declaration"
    pattern = binding.child_by_field_name("pattern")
    name = next(node for node in walk(pattern) if node.type == "identifier")
    assert name.text == b"type"
    assert name.child_count == 0
    assert binding.child_by_field_name("value").text == b"42"
    assert type_binding.type == "let_type_declaration"
    assert type_binding.child_by_field_name("name").text == b"T"
    assert tail.named_children[0].type == "identifier"
    assert tail.named_children[0].text == b"type"


@pytest.mark.parametrize(
    "names",
    [
        (b"a", b"b"),
        (b"b", b"a"),
        (b"type", b"const"),
        (b"null", b"true"),
        (b"false", b"null"),
    ],
)
def test_named_arguments_are_distinct_from_assignment_statements(names):
    first, second = names
    source = (
        b"function F() -> int { let x = 0; x = 1; f("
        + first
        + b" = 2, "
        + second
        + b" = 3) }"
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    (assignment,) = (
        node for node in walk(root) if node.type == "assignment_expression"
    )
    assert assignment.child_by_field_name("left").text == b"x"
    assert assignment.child_by_field_name("right").text == b"1"
    arguments = next(node for node in walk(root) if node.type == "arguments")
    assert [node.type for node in arguments.named_children] == [
        "named_argument",
        "named_argument",
    ]
    assert [
        node.child_by_field_name("name").text for node in arguments.named_children
    ] == list(names)
    assert [
        node.child_by_field_name("value").text for node in arguments.named_children
    ] == [b"2", b"3"]


def test_upcast_property_can_be_used_in_a_comparison():
    source = b"function F(c: C) -> bool { c.upcast < 1 }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    comparison = next(node for node in walk(root) if node.type == "binary_expression")
    prop = comparison.child_by_field_name("left").child_by_field_name("property")
    assert prop.type == "property_identifier"
    assert prop.text == b"upcast"
    assert prop.child_count == 0


@pytest.mark.parametrize("line_ending", [b"\n", b"\r\n"])
@pytest.mark.parametrize("model", [b"llama3.2:3b", b"provider/abc:preview"])
def test_unquoted_option_tags_and_uppercase_urls_keep_comments_separate(
    line_ending, model
):
    source = line_ending.join(
        [
            b"client<llm> Example {",
            b"  provider openai",
            b"  options {",
            b"    model " + model + b" // model comment",
            b"    base_url HTTPS://example.org:8443/v1 // URL comment",
            b'    api_key "fake"',
            b"  }",
            b"}",
        ],
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    entries = {
        node.child_by_field_name("key").text: node.child_by_field_name("value")
        for node in walk(root)
        if node.type == "config_entry"
    }
    assert entries[b"model"].type == "config_tagged_value"
    assert entries[b"model"].text == model
    assert entries[b"base_url"].type == "config_url"
    assert entries[b"base_url"].text == b"HTTPS://example.org:8443/v1"
    assert entries[b"api_key"].text == b'"fake"'
    # The existing comment token stops at LF, including the CR in CRLF.
    comment_suffix = b"\r" if line_ending == b"\r\n" else b""
    assert [node.text for node in walk(root) if node.type == "comment"] == [
        b"// model comment" + comment_suffix,
        b"// URL comment" + comment_suffix,
    ]


@pytest.mark.parametrize(
    "source",
    [
        b"function broken() { Label\n@parse(reply) }",
        b"function broken() { Label\r\n@spec(reply) }",
        b"function broken() { Label@unknown(reply) }",
        b"client Example =",
        b"client<llm> Example = Existing",
        b"client<llm> Example { provider openai options { model demo@preview } }",
    ],
)
def test_malformed_new_forms_report_a_parse_error(source):
    assert Parser(Language(language())).parse(source).root_node.has_error
