"""Python definition, reference and scope lookup against the shared oracles.

Each test consumes one issue's fixture contract from
``tests/fixtures/references/python`` (IF-0-REFS-1) and parses it with the real
pinned parser.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from chunker.context.factory import ContextFactory
from chunker.parser import get_parser
from tests.reference_oracle import reference_case

ISSUE_274 = "treesitter-chunker#274"
ISSUE_294 = "treesitter-chunker#294"
ISSUE_278 = "treesitter-chunker#278"


def _point(node) -> tuple[int, int] | None:
    return None if node is None else tuple(node.start_point)


def test_274_module_and_nested_definitions_match_oracle() -> None:
    case = reference_case("python", "module_definitions")
    assert not case.root.has_error
    mismatches = []
    for entry in case.entries("definitions", ISSUE_274):
        resolver = ContextFactory.create_symbol_resolver("python")
        found = resolver.find_symbol_definition(
            entry["name"], case.scope(entry["scope"]), case.root
        )
        expected = case.node(entry) if entry["expect"] == "found" else None
        if found != expected:
            mismatches.append(
                (
                    entry["name"],
                    entry["scope"],
                    entry["expect"],
                    found.type if found else None,
                    _point(found),
                )
            )
    assert mismatches == []


def test_274_issue_reproduction_finds_service_declarations() -> None:
    fixture = Path(__file__).parent / "fixtures/boundary_ir/repos/python/app/service.py"
    root = get_parser("python").parse(fixture.read_bytes()).root_node
    assert not root.has_error
    resolver = ContextFactory.create_symbol_resolver("python")
    renderer = resolver.find_symbol_definition("Renderer", root, root)
    report = resolver.find_symbol_definition("render_report", root, root)
    assert renderer is not None and renderer.type == "class_definition"
    assert report is not None and report.type == "function_definition"
    assert resolver.find_symbol_definition("cleaned", root, root) is None
    assert resolver.find_symbol_definition("render", root, root) is None


def test_294_binding_targets_are_not_references_and_uses_are() -> None:
    case = reference_case("python", "binding_targets")
    assert not case.root.has_error
    extracted = {
        (name, tuple(node.start_point))
        for name, node in ContextFactory.create_context_extractor(
            "python"
        )._find_references_in_node(case.root, case.source)
    }
    mismatches = []
    for entry in case.entries("occurrences", ISSUE_294):
        node = case.occurrence(entry)
        point = tuple(node.start_point)
        resolved = {
            tuple(reference.start_point)
            for reference in ContextFactory.create_symbol_resolver(
                "python"
            ).find_symbol_references(entry["name"], case.root)
        }
        expected = entry["role"] == "use"
        observed = (point in resolved, (entry["name"], point) in extracted)
        if observed != (expected, expected):
            mismatches.append((entry["name"], point, entry["role"], observed))
        enclosing = ContextFactory.create_scope_analyzer("python").get_enclosing_scope(
            node
        )
        if enclosing != case.scope(entry["scope"]):
            mismatches.append((entry["name"], point, "scope", _point(enclosing)))
    assert mismatches == []


def test_278_walrus_and_default_scopes_match_oracle() -> None:
    case = reference_case("python", "assignment_expression_scope")
    assert not case.root.has_error
    mismatches = []
    for entry in case.entries("visible", ISSUE_278):
        visible = ContextFactory.create_scope_analyzer("python").get_visible_symbols(
            case.scope(entry["scope"]), case.root
        )
        missing = sorted(set(entry["includes"]) - visible)
        leaked = sorted(set(entry["excludes"]) & visible)
        if missing or leaked:
            mismatches.append((entry["scope"], "missing", missing, "leaked", leaked))
    for entry in case.entries("enclosing", ISSUE_278):
        enclosing = ContextFactory.create_scope_analyzer("python").get_enclosing_scope(
            case.node(entry)
        )
        if enclosing != case.scope(entry["scope"]):
            mismatches.append(
                (
                    entry["node_type"],
                    (entry["row"], entry["column"]),
                    "expected",
                    entry["scope"],
                    "got",
                    enclosing.type if enclosing else None,
                    _point(enclosing),
                )
            )
    assert mismatches == []


@pytest.mark.parametrize(
    ("fixture", "issue"),
    [
        ("lookup_bindings", "treesitter-chunker#554"),
        ("global_writes", "treesitter-chunker#779"),
    ],
)
def test_definitions_match_owning_scope_and_node(fixture: str, issue: str) -> None:
    resolver = ContextFactory.create_symbol_resolver("python")
    for _ in range(2):
        case = reference_case("python", fixture)
        entries = case.entries("definitions", issue)
        assert entries
        for entry in entries:
            expected = case.node(entry) if entry["expect"] == "found" else None
            scope = case.scope(entry["scope"])
            assert (
                resolver.find_symbol_definition(entry["name"], scope, case.root)
                == expected
            ), entry
            assert (
                resolver.find_symbol_definition(entry["name"], scope, case.root)
                == expected
            ), entry


def test_544_and_555_binding_targets_and_reads() -> None:
    case = reference_case("python", "lookup_bindings")
    resolver = ContextFactory.create_symbol_resolver("python")
    extractor = ContextFactory.create_context_extractor("python")
    extracted = set(extractor._find_references_in_node(case.root, case.source))
    for issue in ("treesitter-chunker#544", "treesitter-chunker#555"):
        entries = case.entries("occurrences", issue)
        assert entries
        for entry in entries:
            name = entry["name"]
            node = case.occurrence(entry)
            expected = entry["role"] == "use"
            assert (
                node in resolver.find_symbol_references(name, case.root)
            ) == expected, entry
            assert ((name, node) in extracted) == expected, entry
    assert not resolver.find_symbol_references("field", case.root)
    assert all(name != "field" for name, _ in extracted)


def test_779_implicit_names_are_not_created_by_global_writes() -> None:
    """CPython binds these names itself, so no function's write creates them."""
    source = (
        b"def initialize():\n"
        b"    global __name__, __module__, __qualname__, created\n"
        b"    __name__ = __module__ = 1\n"
        b"    __qualname__ = 2\n"
        b"    created = 3\n"
        b"class Plain:\n"
        b"    value = __module__, __qualname__\n"
        b"    def method(self):\n"
        b"        return __qualname__\n"
        b"class Declared:\n"
        b"    global __qualname__\n"
        b"    value = __qualname__\n"
    )
    root = get_parser("python").parse(source).root_node
    assert not root.has_error
    initialize, plain, declared = root.named_children
    method = plain.child_by_field_name("body").named_children[-1]
    statements = initialize.child_by_field_name("body").named_children
    resolver = ContextFactory.create_symbol_resolver("python")

    def find(name, scope):
        found = resolver.find_symbol_definition(name, scope, root)
        return None if found is None else found.start_point[0]

    assert statements[2].start_point[0] == 3
    for scope in (root, plain, method):
        assert find("__name__", scope) is None
    # The class body has its own binding; its methods and an explicit global
    # declaration reach the module instead.
    assert find("__qualname__", plain) is None
    assert find("__module__", plain) is None
    assert find("__qualname__", method) == 3
    assert find("__qualname__", declared) == 3
    assert find("created", plain) == 4


def test_779_type_parameter_boundaries_follow_cpython() -> None:
    """Defaults run outside a generic function; only generic classes bind params."""
    source = (
        b"def initialize():\n"
        b"    global T, __type_params__\n"
        b"    T = 1\n"
        b"    __type_params__ = 2\n"
        b"def plain_default[T](callback=lambda: T): pass\n"
        b"def typed_default[T](callback: int = lambda: T): pass\n"
        b"def nested_default[T](callback=lambda inner=(lambda: T): inner): pass\n"
        b"def body[T]():\n"
        b"    return lambda: T\n"
        b"def annotated[T](value: (lambda: T)): pass\n"
        b"def outer[T]():\n"
        b"    def inner(callback=lambda: T): pass\n"
        b"type alias[T] = (lambda: T)\n"
        b"type bounded[T: int, *Ts, **P] = (lambda: T)\n"
        b"type bound[U: (lambda: U)] = (lambda: T)\n"
        b"type plain_alias = (lambda: T)\n"
        b"class Plain:\n"
        b"    value = __type_params__\n"
        b"class Generic[U]:\n"
        b"    value = __type_params__\n"
    )
    root = get_parser("python").parse(source).root_node
    assert not root.has_error
    scopes = {}
    for node in root.named_children:
        if node.type == "type_alias_statement":
            node = node.child_by_field_name("right")
            name = node.parent.child_by_field_name("left").text.decode()
            scopes[name.partition("[")[0]] = node
        else:
            scopes[node.child_by_field_name("name").text.decode()] = node
    resolver = ContextFactory.create_symbol_resolver("python")

    def innermost_lambda(node):
        found = None
        pending = [node]
        while pending:
            current = pending.pop()
            if current.type == "lambda":
                found = current
            pending.extend(current.named_children)
        return found

    def find(name, scope):
        node = resolver.find_symbol_definition(name, scope, root)
        return None if node is None else node.start_point[0]

    for name in (
        "plain_default",
        "typed_default",
        "nested_default",
        "bound",
        "plain_alias",
    ):
        assert find("T", innermost_lambda(scopes[name])) == 2, name
    for name in ("body", "annotated", "outer", "alias", "bounded"):
        assert find("T", innermost_lambda(scopes[name])) is None, name
    assert find("__type_params__", scopes["Plain"]) == 3
    assert find("__type_params__", scopes["Generic"]) is None


def test_779_implicit_class_cells_are_not_global_writes() -> None:
    """Functions in a class body close over cells that CPython creates there."""
    for name in (b"__class__", b"__classdict__", b"__conditional_annotations__"):
        source = (
            b"def initialize():\n    global NAME\n    NAME = 1\n"
            b"class Owner:\n    value = lambda: NAME\n"
            b"outside = lambda: NAME\n"
        ).replace(b"NAME", name)
        root = get_parser("python").parse(source).root_node
        resolver = ContextFactory.create_symbol_resolver("python")
        inside, outside = (
            root.descendant_for_point_range(point, point)
            for point in ((4, 12), (5, 10))
        )
        while inside.type != "lambda":
            inside = inside.parent
        while outside.type != "lambda":
            outside = outside.parent
        symbol = name.decode()
        assert resolver.find_symbol_definition(symbol, inside, root) is None
        found = resolver.find_symbol_definition(symbol, outside, root)
        assert found is not None and found.start_point[0] == 2
