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
    ("source", "kind", "field"),
    [
        (
            b"type X = (type: int) -> int throws never",
            "function_type_parameter",
            "name",
        ),
        (
            b"function apply(g: (type: int) -> int) -> int { g(1) }",
            "function_type_parameter",
            "name",
        ),
        (
            b"function f(g: (a: int, type: int) -> int) -> int { g(1, 2) }",
            "function_type_parameter",
            "name",
        ),
        (
            b"function F() -> int { let x = (type: int) -> int { type }; x(1) }",
            "parameter",
            "name",
        ),
        (
            b"function f() -> int { let g = (type) -> { type }; g(1) }",
            "parameter",
            "name",
        ),
        (
            b"class type { x int } function F() -> type { type { x: 42 } }",
            "constructor_expression",
            "type",
        ),
        (b"client C = type { a: 1 };", "constructor_expression", "type"),
        (b"function f(type: int) -> int { type }", "parameter", "name"),
        (b"class A { type: int }", "field_declaration", "name"),
        (b"function type() -> int { 42 }", "function_declaration", "name"),
        (b"class type { x int }", "class_declaration", "name"),
        (b"class A { x Foo<type = int> }", "named_type_argument", "name"),
        (b'test T { type: "foo" }', "config_entry", "key"),
        (b'test T { type "foo" }', "config_entry", "key"),
        (
            b'client<llm> C { provider openai options { type "foo" } }',
            "config_entry",
            "key",
        ),
        (
            b"function f(v: type) -> int { match v { type { x } => x } }",
            "destructure_pattern",
            "type",
        ),
    ],
)
def test_type_is_an_identifier_in_context(source, kind, field):
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    names = [
        name
        for node in walk(root)
        if node.type == kind
        and (name := node.child_by_field_name(field)) is not None
        and name.text == b"type"
    ]
    assert len(names) == 1
    assert names[0].type == "identifier"
    assert names[0].child_count == 0


@pytest.mark.parametrize("name", [b"type", b"const"])
def test_contextual_type_destructuring_and_type_binding_are_distinct(name):
    source = (
        b"class "
        + name
        + b" { x int } function F(t: "
        + name
        + b", info: reflect.Type) -> int { let "
        + name
        + b" { x } = t; let type /* note */ T extends Named = info else { return 0 }; x }"
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    destructure, type_binding, _ = (
        root.named_children[1].child_by_field_name("body").named_children
    )
    assert destructure.type == "let_declaration"
    pattern = destructure.child_by_field_name("pattern")
    assert pattern.type == "destructure_pattern"
    assert pattern.child_by_field_name("type").text == name
    assert destructure.child_by_field_name("value").text == b"t"
    assert type_binding.type == "let_type_declaration"
    assert type_binding.child_by_field_name("name").text == b"T"
    assert type_binding.child_by_field_name("bound").text == b"Named"


@pytest.mark.parametrize("name", [b"const", b"null"])
def test_contextual_function_type_parameter_still_has_a_name(name):
    source = b"type X = (" + name + b": int) -> int throws never"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    parameter = next(
        node for node in walk(root) if node.type == "function_type_parameter"
    )
    assert parameter.child_by_field_name("name").text == name
    assert parameter.child_by_field_name("type").text == b"int"


def test_edit_can_turn_a_type_named_binding_into_a_type_binding():
    parser = Parser(Language(language()))
    source = b"function F(info: reflect.Type) { let type = info; }"
    original = parser.parse(source)
    assert any(node.type == "let_declaration" for node in walk(original.root_node))
    offset = source.index(b"let type") + len(b"let type")
    original.edit(offset, offset, offset + 2, (0, offset), (0, offset), (0, offset + 2))
    changed = source[:offset] + b" T" + source[offset:]
    root = parser.parse(changed, original).root_node
    assert not root.has_error
    binding = next(node for node in walk(root) if node.type == "let_type_declaration")
    assert binding.child_by_field_name("name").text == b"T"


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


@pytest.mark.parametrize(
    ("expression", "arguments"),
    [
        (b"Id<int>(1)", ["number"]),
        (b"Id<int>(1,)", ["number"]),
        (b"Id<(int, int)>((1, 2))", ["tuple_expression"]),
        (b"First<int>(1, 2)", ["number", "number"]),
        (b"a.b<int>(1)", ["number"]),
        (b"a.b<int>(1, 2)", ["number", "number"]),
        (b"First<A.B>(1, 2)", ["number", "number"]),
        (b"First<int>((x) -> { x }, 2)", ["lambda_expression", "number"]),
    ],
)
@pytest.mark.parametrize("prefix", [b"", b"let result = ", b"return "])
def test_explicit_type_arguments_parse_as_a_call(expression, arguments, prefix):
    source = b"function F() -> int { " + prefix + expression + b" }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    (call,) = (node for node in walk(root) if node.type == "call_expression")
    assert call.text == expression
    assert call.child_by_field_name("type_arguments").type == "type_arguments"
    assert [
        node.type for node in call.child_by_field_name("arguments").named_children
    ] == arguments


def test_type_arguments_take_precedence_over_ambiguous_comparisons():
    source = b"function F() -> int { f(a < b, c > (d)) }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    outer, inner = (node for node in walk(root) if node.type == "call_expression")
    assert outer.child_by_field_name("arguments").named_children == [inner]
    assert inner.child_by_field_name("function").text == b"a"
    assert inner.child_by_field_name("type_arguments").text == b"< b, c >"
    assert not any(node.type == "binary_expression" for node in walk(root))


@pytest.mark.parametrize(
    ("expression", "kind", "field"),
    [
        (b"-Id<int>(1)", "unary_expression", "operand"),
        (b"await Read<int>(1)", "await_expression", "value"),
        (b"1 + Id<int>(2)", "binary_expression", "right"),
    ],
)
def test_generic_calls_bind_inside_prefix_and_binary_operators(expression, kind, field):
    source = b"function F() -> int { " + expression + b" }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    operator = next(node for node in walk(root) if node.type == kind)
    call = operator.child_by_field_name(field)
    assert call.type == "call_expression"
    assert call.child_by_field_name("function").type == "identifier"
    assert call.child_by_field_name("type_arguments").text == b"<int>"


def test_operators_between_angle_brackets_still_parse_as_comparisons():
    source = b"function F() -> bool { a < b && c > (d) }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    logical, left, right = (
        node for node in walk(root) if node.type == "binary_expression"
    )
    assert logical.child_by_field_name("left") == left
    assert logical.child_by_field_name("operator").text == b"&&"
    assert logical.child_by_field_name("right") == right
    assert [node.child_by_field_name("operator").text for node in (left, right)] == [
        b"<",
        b">",
    ]


@pytest.mark.parametrize("operator", [b"<", b">", b"<=", b"instanceof"])
def test_comparisons_in_a_row_group_from_left_to_right(operator):
    source = b"function F() -> bool { a " + operator + b" b < c }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    outer, inner = (node for node in walk(root) if node.type == "binary_expression")
    assert outer.child_by_field_name("left") == inner
    assert inner.text == b"a " + operator + b" b"
    assert outer.child_by_field_name("right").text == b"c"


def test_type_arguments_after_a_catch_block_need_parentheses():
    parser = Parser(Language(language()))
    handler = b"a catch (e) { _ => 1 }"

    def calls(expression):
        source = b"function F() -> int { " + expression + b" }"
        root = parser.parse(source).root_node
        return root.has_error, [n for n in walk(root) if n.type == "call_expression"]

    error, (call,) = calls(b"(" + handler + b")<int>(1)")
    assert not error
    assert call.child_by_field_name("function").text == b"(" + handler + b")"
    assert call.child_by_field_name("type_arguments").text == b"<int>"
    assert calls(handler + b"<int>(1)") == (False, [])
    assert calls(handler + b"<int>()")[0]


def test_type_arguments_without_call_arguments_can_specialize_a_function():
    source = b"function F() -> int { let g = Id<int>; g(1) }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    binding = next(node for node in walk(root) if node.type == "let_declaration")
    specialization = binding.child_by_field_name("value")
    assert specialization.type == "specialized_expression"
    assert specialization.child_by_field_name("function").text == b"Id"
    assert specialization.child_by_field_name("type_arguments").text == b"<int>"


def test_upcast_inside_generic_call_keeps_its_own_node():
    source = b"function F(c: C) -> int { Read<Thing>(c.upcast<Thing>()) }"
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    (call,) = (node for node in walk(root) if node.type == "call_expression")
    (upcast,) = call.child_by_field_name("arguments").named_children
    assert upcast.type == "upcast_expression"
    assert upcast.child_by_field_name("object").text == b"c"
    assert upcast.child_by_field_name("type").text == b"Thing"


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
    ("value", "value_kind", "comment", "comment_kind"),
    [
        (b"gpt-4o", "config_value_path", b"//note:123 here", "comment"),
        (b"a.b", "config_value_path", b"//c:d", "comment"),
        (b"a/b", "config_value_path", b"//c:d", "comment"),
        (b"x", "config_value_path", b"/*c:d*/", "block_comment"),
        (b"llama3.2:3b", "config_tagged_value", b"//c:d", "comment"),
        (b"provider/abc:preview", "config_tagged_value", b"/*c:d*/", "block_comment"),
        (b"HTTPS://example.org/v1", "config_url", b"//c:d", "comment"),
        (b"https://example.org/v1", "config_url", b"/*c:d*/", "block_comment"),
    ],
)
def test_option_value_stops_at_a_touching_comment(
    value, value_kind, comment, comment_kind
):
    source = (
        b"client<llm> Example { provider openai options { model "
        + value
        + comment
        + b'\napi_key "fake" } }'
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    model, key = [
        node
        for node in walk(root)
        if node.type == "config_entry"
        and node.child_by_field_name("key").text in {b"model", b"api_key"}
    ]
    parsed_value = model.child_by_field_name("value")
    assert parsed_value.type == value_kind
    assert parsed_value.text == value
    (tracked_comment,) = (node for node in walk(root) if node.type == comment_kind)
    assert tracked_comment.text == comment
    assert tracked_comment.start_byte == parsed_value.end_byte
    assert key.child_by_field_name("value").text == b'"fake"'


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


@pytest.mark.parametrize("stray", [b"}", b"@@@", b"let ="])
@pytest.mark.parametrize("surround", [False, True])
@pytest.mark.parametrize(
    ("declaration", "kind", "name", "tokens"),
    [
        (b"type T = int", "type_alias_declaration", b"T", ()),
        (
            b'class C { value string @alias("x") @@dynamic }',
            "class_declaration",
            b"C",
            (("attribute", b'@alias("x")'), ("block_attribute", b"@@dynamic")),
        ),
        (
            b"client<llm> Endpoint { provider openai options { "
            b'base_url https://example.org/v1 api_key "fake" } }',
            "client_declaration",
            b"Endpoint",
            (("config_url", b"https://example.org/v1"),),
        ),
        (
            b"function Check(reply: string) -> string { Label@parse(reply) }",
            "function_declaration",
            b"Check",
            (("companion_expression", b"Label@parse"),),
        ),
    ],
)
def test_external_tokens_preserve_declarations_after_an_error(
    stray, surround, declaration, kind, name, tokens
):
    prefix = (b"class Before {}\n" if surround else b"") + stray + b"\n"
    suffix = b"\nclass After {}" if surround else b""
    source = prefix + declaration + suffix
    root = Parser(Language(language())).parse(source).root_node
    assert root.has_error
    if surround:
        before, error, recovered, after = root.named_children
        assert before.child_by_field_name("name").text == b"Before"
        assert after.child_by_field_name("name").text == b"After"
    else:
        error, recovered = root.named_children
    assert error.is_error
    assert error.end_byte <= len(prefix)
    assert recovered.type == kind
    assert not recovered.has_error
    assert recovered.child_by_field_name("name").text == name
    assert (recovered.start_byte, recovered.end_byte) == (
        len(prefix),
        len(prefix) + len(declaration),
    )
    assert set(tokens) <= {(node.type, node.text) for node in walk(recovered)}


def test_multiline_client_strings_and_expression_initializers_still_parse():
    source = (
        b'client Primary = vendor.Provider.new(model = "first\nsecond", key = "fake");\n'
        b"client Secondary = if true { Primary } else { Primary };"
    )
    root = Parser(Language(language())).parse(source).root_node
    assert not root.has_error
    primary, secondary = root.named_children
    call = primary.child_by_field_name("value")
    assert call.type == "call_expression"
    arg = call.child_by_field_name("arguments").named_children[0]
    assert arg.child_by_field_name("value").text == b'"first\nsecond"'
    assert secondary.child_by_field_name("value").type == "if_expression"
