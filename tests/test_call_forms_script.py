"""Calls of wrapped names and bare decorators with real language grammars."""

import pytest

from chunker import chunk_file, extract_boundary_ir, get_parser
from chunker.boundary import dumps_boundary_ir
from chunker.symbol_graph import extract_symbol_graph

MODES = pytest.mark.parametrize("mode", ["name", "structural", "imports"])
LANGUAGES = pytest.mark.parametrize(
    ("language", "ext"), [("javascript", "js"), ("typescript", "ts"), ("tsx", "tsx")]
)


def write(tmp_path, ext, source, *, valid=True):
    path = tmp_path / f"example.{ext}"
    path.write_bytes(source.encode())
    language = {"py": "python", "js": "javascript", "ts": "typescript", "tsx": "tsx"}[
        ext
    ]
    assert get_parser(language).parse(path.read_bytes()).root_node.has_error != valid
    return path


def calls(rows):
    return [row for row in rows if row["type"] == "calls"]


def extract(path, language, mode):
    options = {"call_resolution": mode, "canonical": True, "fail_fast": True}
    cache = (path if path.is_dir() else path.parent) / "cache"
    fresh = extract_boundary_ir(path, language, **options)
    cold = extract_boundary_ir(
        path, language, incremental=True, cache_dir=cache, **options
    )
    warm = extract_boundary_ir(
        path, language, incremental=True, cache_dir=cache, **options
    )
    assert (
        dumps_boundary_ir(fresh) == dumps_boundary_ir(cold) == dumps_boundary_ir(warm)
    )
    nodes = {node["id"]: node["symbol"] for node in warm["nodes"]}
    edges = calls(warm["edges"])
    result = {
        edge["location"]["byte_start"]: (
            edge["reference"],
            nodes[edge["source"]],
            edge["resolution"],
            nodes.get(edge["target"]),
        )
        for edge in edges
    }
    assert len(result) == len(edges)
    return result


def assert_sites(path, language, owner, expected):
    """Use independent source slices for call and callee byte offsets."""
    raw = path.read_bytes()
    spans = {}
    for chunk in chunk_file(path, language, include_retrieval_metadata=True):
        if owner is None or chunk.metadata.get("symbol") == owner:
            for row in chunk.metadata.get("call_spans", []):
                spans[row["start"], row["end"]] = row
    assert len(spans) == len(expected)
    for spelling, callee, kind, name in expected:
        start = raw.index(spelling.encode())
        end = start + len(spelling.encode())
        callee_start = start + spelling.encode().index(callee.encode())
        span = spans[start, end]
        assert (
            span["name"],
            span["raw_reference"],
            span.get("type", "call"),
            span["callee_start"],
            span["callee_end"],
        ) == (name, callee, kind, callee_start, callee_start + len(callee.encode()))


@MODES
def test_python_parenthesized_calls(tmp_path, mode):
    forms = [
        ("(make)(3)", "make", "call", "make"),
        ("((make))(4)", "make", "call", "make"),
        ("(a.b)(3)", "a.b", "call", "b"),
        ("(  # π\n        make)(5)", "make", "call", "make"),
    ]
    path = write(
        tmp_path,
        "py",
        "def make(x): return x\ndef run(a, b):\n"
        + "".join(f"    {form[0]}\n" for form in forms)
        + "    (a or b)(3)\n    (a if b else make)(3)\n    (a,)(3)\n    (a[0])(3)\n",
    )
    assert_sites(path, "python", "run", forms)
    raw = path.read_bytes()
    edges = extract(path, "python", mode)
    assert edges == {
        raw.index(form.encode()): (
            name,
            "run",
            "resolved" if name == "make" else "unresolved",
            name if name == "make" else None,
        )
        for form, name, _, _ in forms
    }


@LANGUAGES
@MODES
def test_javascript_family_wrapped_calls(tmp_path, language, ext, mode):
    forms = [
        ("(g)(1)", "g", "function", "g"),
        ("((g))(2)", "g", "function", "g"),
        ("g?.(3)", "g", "function", "g"),
        ("(g)?.(4)", "g", "function", "g"),
        ("o?.g(5)", "o?.g", "method", "o.g"),
        ("o.g?.(6)", "o.g", "method", "o.g"),
        ("g`tag`", "g", "tagged_template", "g"),
        ("(g)`wrapped`", "g", "tagged_template", "g"),
        ("new (g)(7)", "g", "constructor", "new g"),
        ("new ((g));", "g", "constructor", "new g"),
        ("(o.g)(8)", "o.g", "method", "o.g"),
        ("(/* π */ g)(9)", "g", "function", "g"),
    ]
    if language != "javascript":
        forms.extend(
            [
                ("g!(10)", "g", "function", "g"),
                ("(g as any)(11)", "g", "function", "g"),
                ("(g satisfies T)(12)", "g", "function", "g"),
            ]
        )
    if language == "typescript":
        forms.append(("(<any>g)(13)", "g", "function", "g"))
    path = write(
        tmp_path,
        ext,
        "function g() {}\nfunction run(o) {\n"
        + "".join(f"  {form[0]};\n" for form in forms)
        + "  (o || g)(15); (0, g)(16); (o ? o : g)(17); (o['g'])(18);\n"
        + ("  return <Comp />;\n" if ext == "tsx" else "")
        + "}\n",
    )
    # A postfix non-null assertion already leaves the existing call start at g.
    expected = [(form.rstrip(";"), *details) for form, *details in forms]
    assert_sites(path, language, "run", expected)
    assert extract(path, language, mode) == {
        path.read_bytes().index(form.encode()): (
            ref,
            "run",
            "resolved" if ref == "g" else "unresolved",
            ref if ref == "g" else None,
        )
        for form, ref, _, _ in expected
    }


@MODES
def test_python_decorators_and_definition_scope(tmp_path, mode):
    forms = [
        ("@make\n", "make", "function_target", True),
        ("@a.b.c\n", "a.b.c", "ClassTarget", False),
        ("@make(1)", "make", "ClassTarget", True),
        ("@property\n", "property", "value", False),
        ("@staticmethod\n", "staticmethod", "static", False),
        ("@value.setter\n", "value.setter", "value", False),
        ("@make  # class scope", "make", "method", False),
        ("@make  # shadowed", "make", "local", False),
        ("@later\n", "later", "too_early", False),
        ("@conditional\n", "conditional", "uncertain", False),
    ]
    path = write(
        tmp_path,
        "py",
        "def make(x): return x\n"
        "@make\ndef function_target(make): pass\n"
        "@a.b.c\n@make(1)\nclass ClassTarget: pass\n"
        "class Members:\n"
        "    @property\n    def value(self): pass\n"
        "    @staticmethod\n    def static(): pass\n"
        "    @value.setter\n    def value(self, value): pass\n"
        "    make = 42\n    @make  # class scope\n    def method(self): pass\n"
        "def outer(make):\n    @make  # shadowed\n    def local(): pass\n"
        "@later\ndef too_early(): pass\ndef later(): pass\n"
        "if config:\n    def conditional(x): return x\n"
        "@conditional\ndef uncertain(): pass\n"
        "@(make if config else later)\ndef computed(): pass\n",
    )
    raw = path.read_bytes()
    graph = extract_symbol_graph(path, "python", fail_fast=True)
    facts = {
        (f["location"]["byte_start"], f["reference"]): f for f in graph["call_facts"]
    }
    assert len(facts) == len(forms)
    metadata_spans = {
        (
            s["start"],
            s["end"],
            s["raw_reference"],
            s.get("type", "call"),
            s["name"],
            s["callee_start"],
            s["callee_end"],
        )
        for chunk in chunk_file(path, "python")
        for s in chunk.metadata.get("call_spans", [])
    }
    assert len(metadata_spans) == len(forms)
    edges = extract(path, "python", mode)
    for spelling, ref, owner, proven in forms:
        explicit = spelling == "@make(1)"
        start = raw.index(spelling.encode()) + explicit
        end = start + len(("make(1)" if explicit else f"@{ref}").encode())
        callee_start = start + (not explicit)
        kind = "call" if explicit else "decorator"
        assert facts[start, ref]["call_kind"] == kind
        assert (
            start,
            end,
            ref,
            kind,
            ref.rsplit(".", 1)[-1],
            callee_start,
            callee_start + len(ref),
        ) in metadata_spans
        resolved = proven or (
            mode == "name" and ref in {"make", "later", "conditional"}
        )
        assert edges[start] == (
            ref,
            owner,
            "resolved" if resolved else "unresolved",
            ref if resolved else None,
        )


@LANGUAGES
@MODES
def test_class_member_decorators_follow_factory_call_owners(
    tmp_path, language, ext, mode
):
    param = "@dec param" if language != "javascript" else "param"
    own_method = language == "javascript"
    path = write(
        tmp_path,
        ext,
        "function dec(x) { return x; }\n"
        "@dec class Target {\n"
        f"  @dec method({param}) {{}}\n"
        "  @a.b.c field = 1;\n"
        "  @dec get value() {}\n"
        "  @dec(1) set value(x) {}\n"
        "}\n",
    )
    raw = path.read_bytes()
    forms = [
        ("@dec class", "dec", "Target", "decorator"),
        ("@dec method", "dec", "method" if own_method else "Target", "decorator"),
        ("@a.b.c field", "a.b.c", "Target", "decorator"),
        ("@dec get", "dec", "value" if own_method else "Target", "decorator"),
        ("dec(1) set", "dec", "value" if own_method else "Target", "function"),
    ]
    if param.startswith("@"):
        forms.append(("@dec param", "dec", "method", "decorator"))
    spans = {
        (
            s["start"],
            s["end"],
            s["raw_reference"],
            s["type"],
            s["name"],
            s["callee_start"],
            s["callee_end"],
        )
        for c in chunk_file(path, language)
        for s in c.metadata.get("call_spans", [])
    }
    edges = extract(path, language, mode)
    assert len(spans) == len(edges) == len(forms)
    for spelling, ref, owner, kind in forms:
        start = raw.index(spelling.encode())
        callee_start = start + spelling.index(ref)
        end = start + len(spelling.split()[0])
        assert (
            start,
            end,
            ref,
            kind,
            ref,
            callee_start,
            callee_start + len(ref),
        ) in spans
        assert edges[start] == (
            ref,
            owner,
            "resolved" if ref == "dec" else "unresolved",
            ref if ref == "dec" else None,
        )


@MODES
def test_typescript_decorator_scope_hazards(tmp_path, mode):
    path = write(
        tmp_path,
        "ts",
        "function dec(x: any) { return x; }\n"
        "class Example { @dec method(@dec dec: any) {} }\n"
        "function outer(dec: any) { @dec class Shadowed {} }\n"
        "@late class Early {}\nfunction late(x: any) { return x; }\n"
        "if (ok) { function sometimes(x: any) { return x; } }\n"
        "@sometimes class Conditional {}\n",
    )
    edges = list(extract(path, "typescript", mode).values())
    by_owner = {
        owner: (ref, status) for ref, owner, status, _ in edges if owner != "method"
    }
    assert by_owner == {
        "Example": ("dec", "resolved"),
        "outer": ("dec", "resolved" if mode == "name" else "unresolved"),
        "Early": ("late", "resolved" if mode == "name" else "unresolved"),
        "Conditional": ("sometimes", "resolved" if mode == "name" else "unresolved"),
    }
    assert ("dec", "method", "resolved", "dec") in edges


@MODES
def test_python_wrapped_name_does_not_prove_shadowed_global(tmp_path, mode):
    path = write(
        tmp_path, "py", "def make(x): return x\ndef target(make):\n    (make)(3)\n"
    )
    (edge,) = extract(path, "python", mode).values()
    assert edge == (
        "make",
        "target",
        "resolved" if mode == "name" else "unresolved",
        "make" if mode == "name" else None,
    )


@LANGUAGES
@MODES
def test_decorator_outside_symbol_uses_existing_owner_rules(
    tmp_path, language, ext, mode
):
    path = write(
        tmp_path,
        ext,
        "@dec export default class Example {}\nconst Other = @factory class {};\n",
    )
    assert_sites(
        path,
        language,
        None,
        [
            ("@dec", "dec", "decorator", "dec"),
            ("@factory", "factory", "decorator", "factory"),
        ],
    )
    assert extract(path, language, mode) == {}


@MODES
def test_javascript_parameter_decorator_grammar_recovers_metadata(tmp_path, mode):
    path = write(tmp_path, "js", "class C { m(@a.b.c x) {} }\n", valid=False)
    assert_sites(path, "javascript", "m", [("@a.b.c", "a.b.c", "decorator", "a.b.c")])
    (edge,) = extract(path, "javascript", mode).values()
    assert edge == ("a.b.c", "m", "unresolved", None)


@LANGUAGES
@MODES
def test_invalid_optional_decorator_is_not_a_named_call(tmp_path, language, ext, mode):
    path = write(tmp_path, ext, "@a?.b class C {}\n", valid=False)
    assert_sites(path, language, None, [])
    assert extract(path, language, mode) == {}


@pytest.mark.parametrize(
    ("language", "ext", "use", "library"),
    [
        (
            "python",
            "py",
            "from lib import dec\n@dec\ndef target(dec): pass\n",
            "def dec(x): return x\n",
        ),
        (
            "javascript",
            "js",
            "import { dec } from './lib.js';\n@dec class target {}\n",
            "export function dec(x) { return x; }\n",
        ),
    ],
)
@MODES
def test_bare_imported_decorator_requires_an_import_proof(
    tmp_path, language, ext, use, library, mode
):
    write(tmp_path, ext, use)
    (tmp_path / f"lib.{ext}").write_text(library, encoding="utf-8")
    (edge,) = extract(tmp_path, language, mode).values()
    assert edge == (
        "dec",
        "target",
        "unresolved" if mode == "structural" else "resolved",
        None if mode == "structural" else "dec",
    )


@MODES
def test_python_wrapped_member_uses_the_same_proof_as_direct_call(tmp_path, mode):
    write(
        tmp_path,
        "py",
        "import lib\ndef target():\n    lib.make(3)\n    (lib.make)(3)\n",
    )
    (tmp_path / "lib.py").write_text("def make(x): return x\n", encoding="utf-8")
    assert list(extract(tmp_path, "python", mode).values()) == [
        ("lib.make", "target", "resolved", "make"),
        ("lib.make", "target", "resolved", "make"),
    ]
