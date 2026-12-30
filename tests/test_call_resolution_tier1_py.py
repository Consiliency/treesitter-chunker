"""Tier 1 Python scope analysis (treesitter-chunker#682, PR 4).

Plan ``plans/detailed-scoped-call-resolution-682.md`` sections 7.3, 7.4, 7.5,
7.6 and 8. The expected tables (``test_call_resolution_engine.py``) pin every
fixture call end to end; this module adds:

- analyzer unit cases on short sources, one per rule of 7.3 that the
  fixtures do not isolate: LEGB, class scopes (ruling A10), comprehension,
  lambda and PEP 695 type-parameter scopes, ``global``/``nonlocal``;
- fail-closed handling built in from the start: every write form binds,
  dynamic binding (``exec``, ``globals``, ``sys.modules`` and the like) gives
  ``dynamic-scope``, decorated and conditional definitions never prove, and
  a file with a non-ASCII identifier is not analyzed (Python compares
  identifiers after NFKC normalization);
- the allow-list contract: every handled kind has a handler;
- end-to-end trees the tests write, because a committed tree would change the
  off-mode baseline (plan 11.2).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import pytest

from chunker.call_resolution import allowlist, py_scope
from chunker.parser import get_parser
from chunker.symbol_graph import extract_symbol_facts_for_file, extract_symbol_graph

MODE = "structural"


def _callees(root: Any, source: bytes, text: str) -> list[Any]:
    found = []
    stack = [root]
    while stack:
        current = stack.pop()
        callee = (
            current.child_by_field_name("function") if current.type == "call" else None
        )
        if callee is not None and source[callee.start_byte : callee.end_byte] == (
            text.encode()
        ):
            found.append(callee)
        stack.extend(reversed(current.children))
    return sorted(found, key=lambda item: item.start_byte)


# A path whose own name no unit source spells: ``analyze`` without a path
# fails closed, so unit cases pass one.
NEUTRAL_PATH = "unit_case_module.py"


def outcome(source: str, callee: str, occurrence: int = 0) -> dict[str, Any]:
    """The analyzer's outcome for the ``occurrence``-th call of ``callee``."""
    data = source.encode()
    root = get_parser("python").parse(data).root_node
    assert not root.has_error, source
    node = _callees(root, data, callee)[occurrence]
    span = {"callee_byte_start": node.start_byte, "callee_byte_end": node.end_byte}
    bindings = py_scope.analyze(root, data, "python", [span], path=NEUTRAL_PATH)
    return bindings["bindings"][f"{node.start_byte}:{node.end_byte}"]


def reason(source: str, callee: str = "helper", occurrence: int = 0) -> str:
    result = outcome(source, callee, occurrence)
    assert result["outcome"] == "none", result
    return str(result["reason"])


def proof_text(source: str, callee: str = "helper", occurrence: int = 0) -> list[str]:
    result = outcome(source, callee, occurrence)
    assert result["outcome"] == "local", result
    data = source.encode()
    return [data[start:end].decode() for _, start, end in result["proof"]]


HELPER = "def helper():\n    return 1\n\n\n"
PROOF = ["def helper():\n    return 1"]


# ---------------------------------------------------------------------------
# Scope chain (7.3)


def test_function_scope_resolves_the_innermost_binding() -> None:
    source = (
        HELPER + "def f():\n    def helper():\n        return 2\n    return helper()\n"
    )
    assert proof_text(source) == ["def helper():\n        return 2"]


def test_lookup_does_not_depend_on_position() -> None:
    # A local bound after the call is still local (UnboundLocalError).
    source = HELPER + "def f():\n    helper()\n    helper = 2\n"
    assert reason(source) == "local-variable"
    # A module-level call before the only definition is a NameError.
    assert proof_text("helper()\n" + HELPER) == PROOF


def test_unbound_names_are_builtins_or_name_errors() -> None:
    assert reason("def f():\n    return helper()\n") == "unbound"


def test_parameters_and_lambda_parameters_bind() -> None:
    for signature in (
        "helper",
        "*helper",
        "**helper",
        "helper: int",
        "helper=1",
        "helper: int = 1",
        "helper, /",
        "*, helper",
    ):
        source = HELPER + f"def f({signature}):\n    return helper()\n"
        assert reason(source) == "parameter", signature
    assert reason(HELPER + "g = lambda helper: helper()\n") == "parameter"
    assert reason(HELPER + "g = lambda *helper: helper()\n") == "parameter"


def test_defaults_and_annotations_run_in_the_enclosing_scope() -> None:
    # The parameter ``helper`` is not visible to its own default.
    source = HELPER + "def f(helper=helper()):\n    return 0\n"
    assert proof_text(source) == PROOF
    # Annotations run in the enclosing scope too, but ``annotationlib`` may
    # evaluate them under substitute globals, so they prove nothing (#695
    # re-check at 14e8f044, Q-2).
    annotated = HELPER + "def f(x: helper()) -> helper():\n    return 0\n"
    assert reason(annotated, occurrence=0) == "dynamic-scope"
    assert reason(annotated, occurrence=1) == "dynamic-scope"
    lam = HELPER + "g = lambda helper=helper(): 0\n"
    assert proof_text(lam) == PROOF


def test_decorators_run_in_the_enclosing_scope() -> None:
    source = (
        HELPER + "def wrap(f):\n    def helper():\n        return 2\n"
        "    @helper()\n    def g():\n        return 0\n    return g\n"
    )
    assert proof_text(source) == ["def helper():\n        return 2"]


def test_comprehension_targets_and_first_iterable() -> None:
    source = HELPER + "def f(xs):\n    return [helper() for helper in xs]\n"
    assert reason(source) == "local-variable"
    # The first iterable runs in the enclosing scope, so it sees the module.
    first = HELPER + "def f():\n    return {helper for helper in helper()}\n"
    assert proof_text(first) == PROOF
    # A later iterable runs in the comprehension scope.
    later = HELPER + "def f(xs):\n    return [1 for helper in xs for y in helper()]\n"
    assert reason(later) == "local-variable"
    for kind in ("{helper() for helper in xs}", "(helper() for helper in xs)"):
        assert reason(HELPER + f"def f(xs):\n    return {kind}\n") == "local-variable"
    dict_comp = HELPER + "def f(xs):\n    return {helper: helper() for helper in xs}\n"
    assert reason(dict_comp) == "local-variable"


def test_python2_list_comprehension_targets_also_bind_outside() -> None:
    """The grammar accepts Python 2, where list-comprehension targets leaked
    into the enclosing scope; the extra binding fails closed."""
    source = HELPER + "[0 for helper in range(3)]\n\ndef f():\n    return helper()\n"
    assert reason(source) == "mixed-bindings"
    generator = (
        HELPER + "list(0 for helper in range(3))\n\ndef f():\n    return helper()\n"
    )
    assert proof_text(generator) == PROOF


def test_walrus_binds_in_the_nearest_non_comprehension_scope() -> None:
    source = (
        HELPER
        + "def f(xs):\n    [y for y in xs if (helper := y)]\n    return helper()\n"
    )
    assert reason(source) == "local-variable"
    module = (
        HELPER + "[y for y in [1] if (helper := y)]\n\ndef f():\n    return helper()\n"
    )
    assert reason(module) == "mixed-bindings"
    # A walrus in a default value binds in the enclosing scope.
    default = (
        HELPER
        + "def f(x=(helper := 1)):\n    return 0\n\ndef g():\n    return helper()\n"
    )
    assert reason(default) == "mixed-bindings"


# ---------------------------------------------------------------------------
# Class scope (ruling A10 as modified)


def test_class_body_code_sees_names_the_class_binds() -> None:
    body = "def helper(self):\n        return 2\n"
    for code in (
        "x = helper()",
        "@helper()\n    def m(self):\n        return 0",
        "def m(self, x=helper()):\n        return x",
        "class Inner(helper()):\n        pass",
        "xs = [y for y in helper()]",
        "f = lambda x=helper(): x",
    ):
        source = HELPER + f"class K:\n    {body}\n    {code}\n"
        assert reason(source) == "class-scope-bound", code
    # An annotation proves nothing before the class step (#695 Q-2).
    source = HELPER + f"class K:\n    {body}\n    def m(self, x: helper()):\n"
    assert reason(source + "        return x\n") == "dynamic-scope"


def test_class_body_binding_has_no_positional_variant() -> None:
    source = HELPER + "class K:\n    x = helper()\n    helper = 2\n"
    assert reason(source) == "class-scope-bound"


def test_methods_lambdas_and_comprehension_bodies_skip_the_class() -> None:
    body = "def helper(self):\n        return 2\n"
    for code in (
        "def m(self):\n        return helper()",
        "f = lambda: helper()",
        "xs = [helper() for y in range(3)]",
        "def m(self, x=lambda: helper()):\n        return x",
    ):
        source = HELPER + f"class K:\n    {body}\n    {code}\n"
        assert proof_text(source) == PROOF, code


def test_free_names_in_a_class_continue_through_enclosing_functions() -> None:
    source = (
        HELPER + "def f():\n    def helper():\n        return 2\n"
        "    class K:\n        x = helper()\n    return K\n"
    )
    assert proof_text(source) == ["def helper():\n        return 2"]


def test_nested_class_bodies_do_not_see_outer_classes() -> None:
    source = HELPER + "class A:\n    helper = 1\n\n    class B:\n        x = helper()\n"
    assert proof_text(source) == PROOF


def test_class_cell_and_dunder_names() -> None:
    source = "def __class__():\n    return 1\n\n\nclass K:\n    def m(self):\n        return __class__()\n"
    assert reason(source, "__class__") == "local-variable"
    module = "def __name__():\n    return 1\n\n\ndef f():\n    return __name__()\n"
    assert reason(module, "__name__") == "mixed-bindings"


# ---------------------------------------------------------------------------
# PEP 695 type parameters


def test_type_parameters_bind_for_their_definition() -> None:
    assert reason(HELPER + "def f[helper]():\n    return helper()\n") == "parameter"
    assert reason(HELPER + "class K[helper]:\n    x = helper()\n") == "parameter"
    method = HELPER + "class K[helper]:\n    def m(self):\n        return helper()\n"
    assert reason(method) == "parameter"
    # Lookups from a generic function's defaults also pass through them.
    default = HELPER + "def f[helper](x=helper()):\n    return x\n"
    assert reason(default) == "parameter"
    # A ``type`` value proves nothing before the type-parameter step (#695
    # re-check at a6734480, S-2).
    alias = HELPER + "type X[helper] = helper()\n"
    assert reason(alias) == "dynamic-scope"
    # Other names continue outward.
    assert proof_text(HELPER + "def f[T]():\n    return helper()\n") == PROOF


def test_type_statement_binds_its_name() -> None:
    source = HELPER + "type helper = int\n\ndef f():\n    return helper()\n"
    assert reason(source) == "mixed-bindings"


# ---------------------------------------------------------------------------
# Every write form binds (fail closed)

MODULE_WRITES = [
    "helper = 1",
    "helper: int = 1",
    "helper: int",
    "helper += 1",
    "helper, x = 1, 2",
    "(helper, x) = 1, 2",
    "[helper, x] = 1, 2",
    "*helper, x = 1, 2",
    "x, *helper = 1, 2",
    "(helper) = 1",
    "x = helper = 1",
    "for helper in []:\n    pass",
    "for x, (y, helper) in []:\n    pass",
    "with open('f') as helper:\n    pass",
    "with open('f') as (x, helper):\n    pass",
    "try:\n    pass\nexcept E as helper:\n    pass",
    "try:\n    pass\nexcept* E as helper:\n    pass",
    "try:\n    pass\nexcept E, helper:\n    pass",
    "match v:\n    case helper:\n        pass",
    "match v:\n    case [x, *helper]:\n        pass",
    "match v:\n    case {'k': x, **helper}:\n        pass",
    "match v:\n    case P(x=helper):\n        pass",
    "match v:\n    case P() as helper:\n        pass",
    "match v:\n    case [1, helper] | [helper, 1]:\n        pass",
    "del helper",
    "del (x, helper)",
    "import helper",
    "import x.y as helper",
    "import helper.sub",
    "from m import helper",
    "from m import x as helper",
    "from . import helper",
    "if (helper := 1):\n    pass",
    "type helper = int",
]


@pytest.mark.parametrize("write", MODULE_WRITES)
def test_module_write_forms_bind(write: str) -> None:
    source = HELPER + write + "\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "mixed-bindings", write


def test_future_import_binds_its_name() -> None:
    source = (
        "from __future__ import annotations\n\n\ndef annotations():\n    return 1\n\n\n"
        "def use():\n    return annotations()\n"
    )
    assert reason(source, "annotations") == "mixed-bindings"


def test_member_and_subscript_writes_do_not_bind() -> None:
    for write in (
        "helper.x = 1",
        "helper[0] = 1",
        "helper.x += 1",
        "helper.x: int = 1",
    ):
        source = HELPER + write + "\n\n\ndef use():\n    return helper()\n"
        assert proof_text(source) == PROOF, write
    # Their parts are still read: a walrus in a subscript binds.
    walrus = HELPER + "x[(helper := 0)] = 1\n\n\ndef use():\n    return helper()\n"
    assert reason(walrus) == "mixed-bindings"


def test_case_value_patterns_do_not_bind() -> None:
    for pattern in ("Color.RED", "helper.X", "1"):
        source = (
            HELPER
            + f"match v:\n    case {pattern}:\n        pass\n\n\ndef use():\n    return helper()\n"
        )
        assert proof_text(source) == PROOF, pattern
    keyword = (
        HELPER
        + "match v:\n    case P(helper=1):\n        pass\n\n\ndef use():\n    return helper()\n"
    )
    assert proof_text(keyword) == PROOF
    class_name = (
        HELPER
        + "match v:\n    case helper():\n        pass\n\n\ndef use():\n    return helper()\n"
    )
    assert proof_text(class_name) == PROOF


@pytest.mark.parametrize(
    "write",
    [
        "helper = other",
        "del helper",
        "helper += 1",
        "for helper in []:\n        pass",
        "with open('f') as helper:\n        pass",
        "import helper",
        "from m import helper",
        "def helper():\n        return 2",
        "class helper:\n        pass",
        "(helper := 1)",
    ],
)
def test_global_writes_are_non_definition_bindings(write: str) -> None:
    source = (
        HELPER
        + f"def patch():\n    global helper\n    {write}\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "mixed-bindings", write
    in_class = (
        HELPER
        + f"class K:\n    global helper\n    {write}\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(in_class) == "mixed-bindings", write


def test_global_redirects_lookups_to_the_module() -> None:
    source = (
        HELPER + "def outer():\n    def helper():\n        return 2\n"
        "    def g():\n        global helper\n        return helper()\n    return g\n"
    )
    assert proof_text(source) == PROOF
    # A ``global`` in an enclosing function hides that function's binding
    # from nested functions too (CPython's symbol table).
    hidden = (
        HELPER
        + "def outer():\n    global helper\n    def g():\n        return helper()\n    return g\n"
    )
    assert proof_text(hidden) == PROOF
    # A global write in a nested function does not touch the enclosing one.
    sibling = (
        "def outer():\n    def helper():\n        return 2\n"
        "    def g():\n        global helper\n        helper = 1\n"
        "    return helper()\n"
    )
    assert proof_text(sibling) == ["def helper():\n        return 2"]


@pytest.mark.parametrize(
    "write",
    [
        "helper = other",
        "del helper",
        "helper += 1",
        "for helper in []:\n            pass",
        "with open('f') as helper:\n            pass",
        "try:\n            pass\n        except E as helper:\n            pass",
        "import helper",
        "def helper():\n            return 3",
        "class helper:\n            pass",
        "(helper := 1)",
    ],
)
def test_nonlocal_writes_are_non_definition_bindings(write: str) -> None:
    source = (
        "def outer(other):\n    def helper():\n        return 1\n\n"
        f"    def swap():\n        nonlocal helper\n        {write}\n\n"
        "    swap()\n    return helper()\n"
    )
    assert reason(source) == "mixed-bindings", write


def test_nonlocal_reads_redirect_to_the_owning_scope() -> None:
    source = (
        "def outer():\n    def helper():\n        return 1\n\n"
        "    class K:\n        def m(self):\n            nonlocal helper\n"
        "            return helper()\n    return K\n"
    )
    assert proof_text(source) == ["def helper():\n        return 1"]


# ---------------------------------------------------------------------------
# Definitions and groups (7.4, 8)


def test_a_single_decorated_definition_is_not_a_proof() -> None:
    """A decorator can replace the function: the name is its result."""
    source = "def deco(f):\n    return f\n\n\n@deco\ndef helper():\n    return 1\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "expression-bound"
    klass = "@dataclass\nclass helper:\n    pass\n\n\ndef use():\n    return helper()\n"
    assert reason(klass) == "expression-bound"
    nested = "def f():\n    @deco\n    def helper():\n        return 1\n    return helper()\n"
    assert reason(nested) == "expression-bound"


def test_decorated_members_join_a_group_that_never_resolves() -> None:
    source = (
        "@overload\ndef f(x: int) -> int: ...\n@overload\ndef f(x: str) -> str: ...\n"
        "def f(x):\n    return x\n\n\ndef use():\n    return f(1)\n"
    )
    assert len(proof_text(source, "f")) == 3


@pytest.mark.parametrize(
    "wrapper",
    [
        "if X:\n    {d}",
        "if X:\n    pass\nelif Y:\n    {d}",
        "if X:\n    pass\nelse:\n    {d}",
        "try:\n    {d}\nexcept E:\n    pass",
        "try:\n    pass\nexcept E:\n    {d}",
        "try:\n    pass\nfinally:\n    {d}",
        "while X:\n    {d}",
        "for x in y:\n    {d}",
        "for x in y:\n    pass\nelse:\n    {d}",
        "with x:\n    {d}",
        "match x:\n    case 1:\n        {d}",
    ],
)
def test_a_single_conditional_definition_is_not_a_proof(wrapper: str) -> None:
    source = wrapper.format(d="def helper(): return 1")
    source += "\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "conditional", source
    decorated = wrapper.format(d="@deco\n    def helper(): return 1")
    if "case" not in wrapper:
        # A decorated single definition is not a proof either; its own
        # reason is reported first.
        assert reason(decorated + "\n\n\ndef use():\n    return helper()\n") == (
            "expression-bound"
        )


def test_conditional_imports() -> None:
    source = "if X:\n    from m import helper\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "conditional"
    local = "def use(flag):\n    if flag:\n        from m import helper\n    return helper()\n"
    assert reason(local) == "conditional"
    unconditional = "def use():\n    from m import helper\n    return helper()\n"
    assert outcome(unconditional, "helper")["outcome"] == "import"


def test_redefinitions_prove_the_group() -> None:
    source = (
        HELPER + "def helper():\n    return 2\n\n\ndef use():\n    return helper()\n"
    )
    assert len(proof_text(source)) == 2
    mixed = (
        HELPER
        + "if X:\n    def helper():\n        return 2\n\n\ndef use():\n    return helper()\n"
    )
    assert len(proof_text(mixed)) == 2
    kinds = HELPER + "class helper:\n    pass\n\n\ndef use():\n    return helper()\n"
    assert len(proof_text(kinds)) == 2


def test_definitions_mixed_with_imports_or_locals() -> None:
    source = "from m import helper\n\n\n" + HELPER + "def use():\n    return helper()\n"
    assert reason(source) == "mixed-bindings"
    two_imports = "from a import helper\nfrom b import helper\n\n\ndef use():\n    return helper()\n"
    assert reason(two_imports) == "mixed-bindings"


# ---------------------------------------------------------------------------
# Dynamic binding and star imports fail closed

DYNAMIC_FORMS = [
    "exec('helper = len')",
    "eval('0')",
    "globals()['helper'] = len",
    "vars()['helper'] = len",
    "locals()['helper'] = len",
    "g = globals",
    "__import__('builtins')",
    "__builtins__.helper = len",
    "import builtins\nbuiltins.helper = len",
    "import builtins as b\nb.x = 1",
    "from builtins import exec as run",
    "import importlib\nimportlib.import_module(__name__).helper = len",
    "from importlib import import_module",
    "import sys\nsys.modules[__name__].helper = len",
    "import sys\nsetattr(sys.modules[__name__], 'helper', len)",
    "import sys as s\ns.modules[__name__].helper = len",
    "from sys import modules\nmodules[__name__].helper = len",
    "from sys import modules as m",
    "import os\nos.sys.modules[__name__].helper = len",
    "import sys\ngetattr(sys, 'modules')[__name__].helper = len",
    "import sys\nm = sys",
    "import sys\nsys.__dict__['modules'][__name__].helper = len",
    "import inspect\ninspect.getmodule(len).helper = len",
    "def f():\n    pass\nf.__globals__['helper'] = len",
    "import sys\nsys._getframe().f_globals['helper'] = len",
    "exec 'helper = len'",
    "execfile('x.py')",
    "import sys\nsys._getframe().f_locals['x'] = 1",
    "import sys\nsys._getframe().f_builtins['helper'] = len",
    # The #695 panel fold: ``__main__``, literal attribute names, any
    # receiver's ``modules[__name__]``.
    "import __main__\n__main__.helper = len",
    "import __main__ as m\nsetattr(m, 'helper', len)",
    "getattr(f, '__globals__')['helper'] = len",
    "getattr(frame, 'f_globals')['helper'] = len",
    "operator.attrgetter('sys.modules')(os)[__name__].helper = len",
    "getattr(f, '__glo' + 'bals__')['helper'] = len",
    "getattr(f, '__glo' 'bals__')['helper'] = len",
    "getattr(f, r'__globals__')['helper'] = len",
    "getattr(f, f'__globals__')['helper'] = len",
    'getattr(f, """__globals__""")["helper"] = len',
    "x = 'modules'",
    "collections._sys.modules[__name__].helper = len",
    "pkg.sys_alias.modules.get(__name__).helper = len",
    "x.modules.__getitem__(__name__).helper = len",
    "x.modules.setdefault(__name__).helper = len",
    # B-5: parentheses are only a spelling of the ruled shape.
    "collections._sys.modules[(__name__)].helper = len",
    "collections._sys.modules[((__name__))].helper = len",
    "x.modules.get((__name__)).helper = len",
    "def g():\n    exec('helper = len')",
]


@pytest.mark.parametrize("form", DYNAMIC_FORMS)
def test_dynamic_binding_fails_closed_for_module_lookups(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "dynamic-scope", form


@pytest.mark.parametrize(
    "form",
    [
        "self.eval()",
        "model.exec()",
        "x.globals",
        "f(locals=1)",
        "import sys\nprint(sys.argv)",
        "import os\nos.path.join('a')",
        "class K:\n    def eval(self):\n        return 0",
    ],
)
def test_non_dynamic_lookalikes_still_resolve(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert proof_text(source) == PROOF, form


LOCAL_HELPER = "def f():\n    def helper():\n        return 1\n    return helper()\n"


def test_locals_and_globals_leave_function_scopes_alone() -> None:
    """``locals()`` and ``globals()`` cannot rebind a function's locals; only
    ``frame.f_locals`` can (below). ``exec`` can since treesitter-chunker#699
    PY-8: the string reaches its caller's frame (``sc_exec_frame_local``)."""
    for form in ("locals()['helper'] = len", "globals()['x'] = 1"):
        source = form + "\n\n\n" + LOCAL_HELPER
        assert proof_text(source) == ["def helper():\n        return 1"], form
    assert reason("exec('x')\n\n\n" + LOCAL_HELPER) == "dynamic-scope"


@pytest.mark.parametrize(
    "form",
    [
        "import sys\nsys._getframe().f_locals['helper'] = len",
        "import inspect\ninspect.currentframe().f_locals['helper'] = len",
        "getattr(frame, 'f_locals')['helper'] = len",
        "attrgetter('f_back.f_locals')",
        "x = 'f_' 'locals'",
        "x = 'f_' + 'locals'",
    ],
)
def test_f_locals_fails_closed_for_every_lookup(form: str) -> None:
    """A frame's ``f_locals`` writes through to a function's locals (PEP 667,
    Python 3.13+), so every lookup of the file fails closed."""
    source = form + "\n\n\n" + LOCAL_HELPER
    assert reason(source) == "dynamic-scope", form
    in_function = "def f():\n    def helper():\n        return 1\n    " + (
        form.replace("\n", "\n    ") + "\n    return helper()\n"
    )
    assert reason(in_function) == "dynamic-scope", form


def test_dynamic_binding_fails_closed_for_class_body_lookups() -> None:
    """A class body's namespace is a dict ``exec``/``locals()`` can write."""
    source = (
        "def f():\n    def helper():\n        return 1\n\n"
        "    class K:\n        exec('helper = len')\n        x = helper()\n    return K\n"
    )
    assert reason(source) == "dynamic-scope"


def test_star_import_fails_closed_for_module_lookups() -> None:
    source = "from m import *\n\n\n" + HELPER + "def use():\n    return helper()\n"
    assert reason(source) == "star-import"
    local = "from m import *\n\n\ndef f():\n    def helper():\n        return 1\n    return helper()\n"
    assert proof_text(local) == ["def helper():\n        return 1"]


# ---------------------------------------------------------------------------
# Identifiers are compared by source spelling: non-ASCII fails closed


@pytest.mark.parametrize(
    "source",
    [
        # U+FB01 LATIN SMALL LIGATURE FI is NFKC-equal to ``fi``: ``ﬁle`` is
        # ``file`` at run time.
        "def file():\n    return 1\n\n\nﬁle = len\n\n\ndef use():\n    return file()\n",
        "def helper():\n    return 1\n\n\ndef use(ｈelper):\n    return helper()\n",
        "def helper():\n    return 1\n\n\ndef use():\n    return f'{ｈelper}' + helper()\n",
        "def helper():\n    return 1\n\n\nobj.ｈelper = 1\n",
    ],
)
def test_non_ascii_identifiers_are_not_analyzed(source: str) -> None:
    data = source.encode()
    root = get_parser("python").parse(data).root_node
    assert not root.has_error
    assert py_scope.non_ascii_name(root, data) is not None
    with pytest.raises(py_scope.NonAsciiNameError):
        py_scope.analyze(root, data, "python", [])


def test_non_ascii_text_in_strings_and_comments_is_fine() -> None:
    source = (
        HELPER
        + "# ﬁle\nx = 'ﬁle'\ny = f'ﬁ{len(x)}é'\n\n\ndef use():\n    return helper()\n"
    )
    assert proof_text(source) == PROOF


# ---------------------------------------------------------------------------
# Member callees, fail-closed kinds and the allow-list


def test_member_callees_record_the_head_lookup() -> None:
    assert reason(HELPER + "def f(helper):\n    return helper.x()\n", "helper.x") == (
        "parameter"
    )
    assert proof_text(HELPER + "def f():\n    return helper.x()\n", "helper.x") == PROOF
    data = b"class C:\n    pass\n\n\nC().c()\n"
    root = get_parser("python").parse(data).root_node
    (node,) = _callees(root, data, "C().c")
    span = {"callee_byte_start": node.start_byte, "callee_byte_end": node.end_byte}
    result = py_scope.analyze(root, data, "python", [span], path=NEUTRAL_PATH)[
        "bindings"
    ]
    assert result == {
        f"{node.start_byte}:{node.end_byte}": {"outcome": "none", "reason": "unbound"}
    }


def test_a_callee_span_with_no_node_has_no_entry() -> None:
    data = HELPER.encode() + b"helper()\n"
    root = get_parser("python").parse(data).root_node
    facts = [{"callee_byte_start": 0, "callee_byte_end": 5}]
    assert (
        py_scope.analyze(root, data, "python", facts, path=NEUTRAL_PATH)["bindings"]
        == {}
    )


def test_a_fail_closed_kind_poisons_only_its_scopes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(allowlist.ALLOWLIST["python"], "assert_statement")
    source = (
        HELPER
        + "def g():\n    assert x\n    return helper()\n\n\ndef h():\n    return helper()\n"
    )
    assert reason(source, occurrence=0) == "unmapped"
    assert proof_text(source, occurrence=1) == PROOF
    # A fail-closed kind at module level poisons module-scope lookups.
    module = HELPER + "assert x\n\n\ndef h():\n    return helper()\n"
    assert reason(module) == "unmapped"


def test_a_call_under_an_unvisited_scope_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delitem(allowlist.ALLOWLIST["python"], "return_statement")
    source = (
        HELPER + "class K:\n    def m(self):\n        return [helper() for x in y]\n"
    )
    assert reason(source) == "unmapped"


HANDLED_BY_PARENT = {
    # Opened as scopes by their parents, or the root of the pass.
    "module",
    # Bound by the definition, parameter list, import or target that
    # contains them; the pass only descends into them.
    "aliased_import",
    "as_pattern_target",
    "class_pattern",
    "default_parameter",
    "dict_pattern",
    "dictionary_splat_pattern",
    "for_in_clause",
    "keyword_pattern",
    "lambda_parameters",
    "list_pattern",
    "list_splat_pattern",
    "parameters",
    "pattern_list",
    "splat_pattern",
    "tuple_pattern",
    "type_parameter",
    "typed_default_parameter",
    "typed_parameter",
    "union_pattern",
    "with_item",
}


def test_every_handled_kind_has_a_handler() -> None:
    handled = {
        kind
        for kind, entry in allowlist.ALLOWLIST["python"].items()
        if entry.classification == allowlist.HANDLED
    }
    root = get_parser("python").parse(b"").root_node
    handlers = set(py_scope._Analysis(root, b"").handlers)
    assert handled - handlers - HANDLED_BY_PARENT == set()
    assert handled >= HANDLED_BY_PARENT


def test_plan_named_kinds_are_classified() -> None:
    for kind in (
        "function_definition",
        "class_definition",
        "lambda",
        "global_statement",
        "nonlocal_statement",
        "named_expression",
        "delete_statement",
        "wildcard_import",
        "type_alias_statement",
        "type_parameter",
        "case_pattern",
        "exec_statement",
    ):
        assert allowlist.classify("python", kind).classification == allowlist.HANDLED


# ---------------------------------------------------------------------------
# End to end, on trees the tests write (plan 11.2)


def _tree(tmp_path: Path, files: dict[str, str]) -> Path:
    root = tmp_path / "tree"
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def _helper_edge(graph: dict[str, Any], reference: str = "helper") -> dict[str, Any]:
    (edge,) = (
        edge
        for edge in graph["relationships"]
        if edge["type"] == "calls"
        and edge["file"] == "a.py"
        and edge["reference"] == reference
    )
    return edge


def _in_definitions(graph: dict[str, Any], file: str) -> list[dict[str, Any]]:
    """The edges of a file, without the calls outside every function and class.

    Those call ``use()``, ``patch()`` or ``C()``, which these trees do not change.
    """
    symbols = graph["symbol_lookup"]
    return [
        edge
        for edge in graph["relationships"]
        if edge["file"] == file and symbols[edge["from"]]["name"] != "<module>"
    ]


def _off_on(root: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    return extract_symbol_graph(root), extract_symbol_graph(root, call_resolution=MODE)


OTHER = "def helper():\n    return 3\n"


def _assert_unchanged(tmp_path: Path, a_py: str) -> None:
    root = _tree(tmp_path, {"a.py": a_py, "b.py": OTHER})
    off, on = _off_on(root)
    edge = _helper_edge(off)
    assert edge["resolution"] == "ambiguous", "the case must start ambiguous"
    assert _helper_edge(on) == edge
    assert on["relationships"] == off["relationships"]


DECORATED = {
    "function": "@deco\ndef helper():\n    return 1\n\n\ndef use():\n    return helper()\n",
    "class": "@deco\nclass helper:\n    pass\n\n\ndef use():\n    return helper()\n",
    "nested": "def use():\n    @deco\n    def helper():\n        return 1\n    return helper()\n",
}


@pytest.mark.parametrize("case", sorted(DECORATED))
def test_decorated_definitions_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = DECORATED[case]
    if case == "nested":
        root = _tree(
            tmp_path,
            {
                "a.py": source,
                "b.py": "def other():\n    def helper():\n        return 2\n",
            },
        )
        off, on = _off_on(root)
        assert _helper_edge(off)["resolution"] == "ambiguous"
        assert on["relationships"] == off["relationships"]
        return
    _assert_unchanged(tmp_path, "def deco(f):\n    return f\n\n\n" + source)


def test_non_ascii_identifiers_make_the_file_unsupported(tmp_path: Path) -> None:
    """``ｈelper = len`` (a fullwidth ``h``) rebinds ``helper`` at run time,
    because Python normalizes identifiers to NFKC; the file is not analyzed
    and keeps exactly its off-mode edges."""
    a_py = "def helper():\n    return 1\n\n\nｈelper = len\n\n\ndef use():\n    return helper()\n"
    root = _tree(tmp_path, {"a.py": a_py, "b.py": OTHER})
    (facts,) = (
        item
        for item in (
            extract_symbol_facts_for_file(root / name, root, None, call_resolution=MODE)
            for name in ("a.py", "b.py")
        )
        if item["path"] == "a.py"
    )
    assert facts["scope_facts"]["supported"] is False
    assert facts["errors"] == []
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous"
    assert on["relationships"] == off["relationships"]
    # The same file spelled in ASCII resolves.
    ascii_root = _tree(
        tmp_path / "ascii",
        {"a.py": a_py.replace("ｈelper = len\n\n\n", ""), "b.py": OTHER},
    )
    assert _helper_edge(extract_symbol_graph(ascii_root, call_resolution=MODE))[
        "resolution"
    ] == ("resolved")


@pytest.mark.parametrize(
    "form",
    [
        "exec('helper = len')",
        "globals()['helper'] = len",
        "import builtins as b\nb.helper = len",
        "import sys as s\nsetattr(s.modules[__name__], 'helper', len)",
        "from importlib import import_module\nimport_module(__name__).helper = len",
        "from m import *",
    ],
)
def test_dynamic_binding_forms_keep_their_off_mode_edge(
    tmp_path: Path, form: str
) -> None:
    _assert_unchanged(
        tmp_path, HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    )


@pytest.mark.parametrize(
    "write",
    [
        "helper, x = 1, 2",
        "try:\n    pass\nexcept E as helper:\n    pass",
        "match v:\n    case [*helper]:\n        pass",
        "def patch():\n    global helper\n    del helper",
        "if X:\n    def helper():\n        return 2",
    ],
)
def test_write_forms_keep_their_off_mode_edge(tmp_path: Path, write: str) -> None:
    source = HELPER + write + "\n\n\ndef use():\n    return helper()\n"
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    edge = _helper_edge(off)
    assert edge["resolution"] == "ambiguous"
    on_edge = _helper_edge(on)
    # Only a redefinition group may narrow, and never to one candidate.
    assert on_edge["resolution"] == "ambiguous"
    assert set(on_edge["candidates"]) <= set(edge["candidates"])


POSITIVES = {
    "module": HELPER + "def use():\n    return helper()\n",
    "method": HELPER
    + "class K:\n    def helper(self):\n        return 2\n\n    def m(self):\n        return helper()\n",
    "class-free-name": HELPER + "class K:\n    x = helper()\n",
    "decorator-argument": HELPER
    + "def reg(x):\n    return lambda f: f\n\n\n@reg(helper())\ndef g():\n    return 0\n",
    "comprehension": HELPER + "def use(xs):\n    return [helper() for x in xs]\n",
    "lambda": HELPER + "def use():\n    return lambda: helper()\n",
}


@pytest.mark.parametrize("case", sorted(POSITIVES))
def test_python_positives_end_to_end(tmp_path: Path, case: str) -> None:
    root = _tree(tmp_path, {"a.py": POSITIVES[case], "b.py": OTHER})
    off, on = _off_on(root)
    off_edge = _helper_edge(off)
    assert off_edge["resolution"] == "ambiguous"
    on_edge = _helper_edge(on)
    assert on_edge["resolution"] == "resolved"
    assert on_edge["provenance"]["call_rules"] == ["t1.lexical"]
    (target,) = on_edge["candidates"]
    assert on["symbol_lookup"][target]["file"] == "a.py"
    assert on["symbol_lookup"][target]["line"] == 1


# ---------------------------------------------------------------------------
# The #695 panel fold: every fix only adds ``none``


def test_classes_with_bases_or_keywords_open_their_namespace() -> None:
    """A metaclass's ``__prepare__`` (possibly inherited from a base in
    another file) or a ``__missing__`` namespace may supply any name."""
    for header in ("class K(Base):", "class K(metaclass=M):", "class K(object, x=1):"):
        for code in (
            "x = helper()",
            "def m(self, x=helper()):\n        return x",
            "@helper()\n    def m(self):\n        return 0",
            "xs = [y for y in helper()]",
        ):
            source = HELPER + f"{header}\n    {code}\n"
            assert reason(source) == "class-scope-bound", (header, code)
    # Without bases the class namespace is a plain dict.
    assert proof_text(HELPER + "class K():\n    x = helper()\n") == PROOF
    # Methods still skip the class, and the bases run outside it.
    method = HELPER + "class K(Base):\n    def m(self):\n        return helper()\n"
    assert proof_text(method) == PROOF
    assert proof_text(HELPER + "class K(helper()):\n    pass\n") == PROOF


def test_module_level_builtin_names_never_prove() -> None:
    """Until a module-level ``def len`` runs, ``len`` is the builtin."""
    source = (
        "def use():\n    return len('ab')\n\n\nuse()\n\n\ndef len(*a):\n    return 1\n"
    )
    assert reason(source, "len") == "builtin-shadow"
    imported = "from m import open\n\n\ndef use():\n    return open('f')\n"
    assert reason(imported, "open") == "builtin-shadow"
    py2 = "def xrange(n):\n    return n\n\n\ndef use():\n    return xrange(3)\n"
    assert reason(py2, "xrange") == "builtin-shadow"
    # B-6: a builtin only Windows has.
    windows = "def f():\n    return WindowsError(1)\n\n\nclass WindowsError(Exception):\n    pass\n"
    assert reason(windows, "WindowsError") == "builtin-shadow"
    # A function-local definition shadows the builtin for the whole body.
    local = "def use():\n    def len(*a):\n        return 1\n    return len('ab')\n"
    assert proof_text(local, "len") == ["def len(*a):\n        return 1"]


def test_builtin_pin_matches_the_interpreter() -> None:
    """``BUILTINS_314`` is ``dir(builtins)`` of CPython 3.14 (``python -I``)
    less the platform builtins (``WindowsError`` on Windows, B-6), so the
    pin holds on every OS; a new interpreter that adds a builtin must update
    it. ``BUILTINS`` is a superset of the running interpreter's builtins."""
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "-I", "-c", "import builtins; print(*sorted(dir(builtins)))"],
        capture_output=True,
        text=True,
        check=True,
    )
    running = frozenset(result.stdout.split())
    assert running <= py_scope.BUILTINS
    assert running - py_scope.PLATFORM_BUILTINS == py_scope.BUILTINS_314
    assert "WindowsError" in py_scope.PLATFORM_BUILTINS
    assert not py_scope.PY2_BUILTINS & py_scope.BUILTINS_314
    assert not py_scope.PLATFORM_BUILTINS & py_scope.BUILTINS_314
    assert {"xrange", "unicode", "raw_input", "execfile"} <= py_scope.PY2_BUILTINS


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ("def f():\n       \tpass\n", 2),
        ("if x:\n    pass\n \t\tpass\n", 3),
        ("x = 1\n\f\ny = 2\n", 2),
        ("def f():\n  \f  pass\n", 2),
    ],
)
def test_tab_width_dependent_indentation_is_not_analyzed(
    source: str, line: int
) -> None:
    data = source.encode()
    assert py_scope.ambiguous_indentation(data) == line
    root = get_parser("python").parse(data).root_node
    with pytest.raises(py_scope.AmbiguousIndentationError):
        py_scope.analyze(root, data, "python", [])


def test_tabs_alone_are_unambiguous() -> None:
    for source in (
        "def f():\n\treturn 1\n",
        "def f():\n\t    return 1\n",
        "x = 'a \t b'\n",
    ):
        assert py_scope.ambiguous_indentation(source.encode()) is None, source


@pytest.mark.parametrize(
    ("path", "names"),
    [
        ("a.py", {"a"}),
        ("pkg/a.py", {"a"}),
        ("pkg/__init__.py", {"pkg"}),
        ("__init__.py", set()),
        ("pkg\\sub\\mod.py", {"mod"}),
        ("my-script.py", {"my-script"}),
        ("pkg/my-pkg/__init__.py", {"my-pkg"}),
        ("a.b.py", {"a.b", "a", "b"}),
    ],
)
def test_own_module_names(path: str, names: set[str]) -> None:
    assert py_scope.own_module_names(path) == names


@pytest.mark.parametrize(
    "form",
    [
        "import a\na.helper = len",
        "import pkg.a\npkg.a.helper = len",
        "import a as me\nsetattr(me, 'helper', len)",
        "from . import a",
        "from pkg import a as me",
    ],
)
def test_self_imports_fail_closed(form: str) -> None:
    data = (HELPER + form + "\n\n\ndef use():\n    return helper()\n").encode()
    root = get_parser("python").parse(data).root_node
    (node,) = _callees(root, data, "helper")
    span = {"callee_byte_start": node.start_byte, "callee_byte_end": node.end_byte}
    key = f"{node.start_byte}:{node.end_byte}"
    own = py_scope.analyze(root, data, "python", [span], path="a.py")
    assert own["bindings"][key] == {"outcome": "none", "reason": "dynamic-scope"}
    other = py_scope.analyze(root, data, "python", [span], path="b.py")
    assert other["bindings"][key]["outcome"] in ("local", "none")


@pytest.mark.parametrize(
    "form",
    [
        "self.modules.append(1)",
        "x = self.modules[0]",
        "x = 'modules list'",
        "x = f'{y}modules'",
        "x = 'f_locals_count'",
        "import __main__ as m",
        "from __main__ import x",
    ],
)
def test_more_non_dynamic_lookalikes_still_resolve(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert proof_text(source) == PROOF, form


def test_natural_unmapped_forms_poison_their_scope() -> None:
    """Valid code the target reader does not understand fails closed."""
    for form in ("del f()", "with a as f():\n    pass", "type(x).attr = v"):
        source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
        assert reason(source) == "unmapped", form
    local = "def use():\n    def helper():\n        return 1\n    del f()\n    return helper()\n"
    assert reason(local) == "unmapped"


def test_a_line_continuation_in_a_target_is_only_a_token() -> None:
    source = HELPER + "x, \\\n    y = 1, 2\n\n\ndef use():\n    return helper()\n"
    assert proof_text(source) == PROOF
    bound = HELPER + "x, \\\n    helper = 1, 2\n\n\ndef use():\n    return helper()\n"
    assert reason(bound) == "mixed-bindings"


def _decoys(a_py: str) -> str:
    names = sorted(
        set(re.findall(r"([A-Za-z_]\w*)\s*\(", a_py))
        - {
            "print",
            "def",
            "class",
            "if",
            "while",
            "return",
            "lambda",
            "not",
            "and",
            "or",
            "in",
        }
    )
    return "".join(f"def {name}(*a, **k):\n    return 'decoy'\n\n" for name in names)


H695 = "def helper(*a):\n    return 'mod'\n\n"
U695 = "\ndef use():\n    return helper('ab')\n\nuse()\n"
L695 = "import sys\ndef use():\n    def helper(*a):\n        return 'l'\n"
OTHER_LOCAL = (
    "def other():\n    def helper(*a):\n        return 'decoy'\n    return helper\n"
)
PANEL_695 = {
    "class_kw_metaclass_prepare": {
        "a.py": H695
        + "class M(type):\n    @classmethod\n    def __prepare__(m, name, bases):\n"
        "        return {'helper': len}\n\nclass C(metaclass=M):\n    x = helper('ab')\n"
    },
    "class_base_prepare_crossfile": {
        "a.py": H695 + "from m import Base\n\nclass C(Base):\n    x = helper('ab')\n",
        "m.py": "class M(type):\n    @classmethod\n    def __prepare__(m, name, bases):\n"
        "        return {'helper': len}\n\nclass Base(metaclass=M):\n    pass\n",
    },
    "flocals_proxy_write": {
        "a.py": L695
        + "    sys._getframe().f_locals['helper'] = len\n    return helper('ab')\nuse()\n",
        "b.py": OTHER_LOCAL,
    },
    "getattr_literal_flocals_func": {
        "a.py": L695 + "    getattr(sys._getframe(), 'f_locals')['helper'] = len\n"
        "    return helper('ab')\nuse()\n",
        "b.py": OTHER_LOCAL,
    },
    "builtin_shadow_func_early": {
        "a.py": "def use():\n    return len('ab')\n\nuse()\n\ndef len(*a):\n    return 'mine'\n"
    },
    "builtin_shadow_default": {
        "a.py": "def use(x=len('ab')):\n    return x\n\ndef len(*a):\n    return 'mine'\n"
    },
    "import_main": {"a.py": H695 + "import __main__\n__main__.helper = len\n" + U695},
    "self_import_by_name": {
        "a.py": H695 + "import a\na.helper = len\n" + U695,
        "main.py": "import a\n",
    },
    "operator_attrgetter_sys": {
        "a.py": H695
        + "import operator, os\nm = operator.attrgetter('sys.modules')(os)\n"
        "m[__name__].helper = len\n" + U695
    },
    "types_function_globals": {
        "a.py": H695 + "def use2():\n    pass\ng = getattr(use2, '__glo' + 'bals__')\n"
        "g['helper'] = len\n" + U695
    },
    "getattr_literal_globals": {
        "a.py": H695
        + "def use2():\n    pass\ngetattr(use2, '__globals__')['helper'] = len\n"
        + U695
    },
    "tab_width_dedent": {
        "a.py": "def outer():\n        def helper(*a):\n            return 'A'\n"
        "        class C:\n               x = 1\n       \tdef helper(*a):\n"
        "                return 'B'\n        return helper('ab')\nouter()\n",
        "b.py": OTHER_LOCAL,
    },
    "sys_through_another_module": {
        "a.py": H695 + "import collections\n"
        "collections._sys.modules[__name__].helper = len\n" + U695
    },
}


@pytest.mark.parametrize("case", sorted(PANEL_695))
def test_panel_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    """Each tree resolved wrongly at 9cff92b9 under a runtime trace (#695
    panel A, B and Codex 4653329444); every edge now stays as off."""
    files = dict(PANEL_695[case])
    files.setdefault("b.py", _decoys(files["a.py"]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == "a.py"]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, "a.py") == _in_definitions(off, "a.py")


NATURAL_UNMAPPED = {
    "del-call": "del f()",
    "with-call-target": "with x as f():\n    pass",
    "type-attribute": "type(x).attr = v",
}


@pytest.mark.parametrize("case", sorted(NATURAL_UNMAPPED))
def test_natural_unmapped_forms_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = HELPER + NATURAL_UNMAPPED[case] + "\n\n\ndef use():\n    return helper()\n"
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous"
    assert _helper_edge(on) == _helper_edge(off)
    (facts,) = (
        item
        for item in (
            extract_symbol_facts_for_file(
                root / "a.py", root, None, call_resolution=MODE
            ),
        )
    )
    edge = _helper_edge(off)
    key = f"{edge['callee_byte_start']}:{edge['callee_byte_end']}"
    assert facts["scope_facts"]["bindings"][key] == {
        "outcome": "none",
        "reason": "unmapped",
    }


def test_line_continuation_target_end_to_end(tmp_path: Path) -> None:
    source = HELPER + "x, \\\n    y = 1, 2\n\n\ndef use():\n    return helper()\n"
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    on = extract_symbol_graph(root, call_resolution=MODE)
    assert _helper_edge(on)["resolution"] == "resolved"


def test_builtin_shadow_end_to_end(tmp_path: Path) -> None:
    source = "def use():\n    return len('ab')\n\n\ndef len(*args):\n    return 1\n"
    root = _tree(tmp_path, {"a.py": source, "b.py": "def len(*args):\n    return 2\n"})
    off, on = _off_on(root)
    edge = _helper_edge(off, "len")
    assert edge["resolution"] == "ambiguous"
    assert _helper_edge(on, "len") == edge
    facts = extract_symbol_facts_for_file(
        root / "a.py", root, None, call_resolution=MODE
    )
    key = f"{edge['callee_byte_start']}:{edge['callee_byte_end']}"
    assert facts["scope_facts"]["bindings"][key]["reason"] == "builtin-shadow"


# ---------------------------------------------------------------------------
# The president's #695 ruling (B-1 to B-6): every fix only adds ``none``.
# The trees are the ruling's own, each wrong under a runtime trace at
# a58f502e; ``__target__`` names the file whose edges are checked.

RULING_695: dict[str, tuple[str, dict[str, str]]] = {
    "bs_moves_def_into_sibling": (
        "B-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def f():\n"
            "    def g():\n"
            "        pass\n"
            "    \\\n"
            "    def helper(*a):\n"
            "        return 'inner'\n"
            "    return helper()\n"
            "\n"
            "f()\n"
        },
    ),
    "bs_moves_def_into_sibling_1sp": (
        "B-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def f():\n"
            " def g():\n"
            "  pass\n"
            " \\\n"
            " def helper(*a):\n"
            "  return 'inner'\n"
            " return helper()\n"
            "\n"
            "f()\n"
        },
    ),
    "init_abs_submodule": (
        "B-3",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "import pkg.helper\n",
            "pkg/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "init_pyi_dir_named": (
        "B-4",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "def patch():\n"
            "    import pkg.x\n"
            "    pkg.helper = len\n",
            "pkg/x.py": "",
        },
    ),
    "init_rel_plain": (
        "B-3",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "from .helper import x\n",
            "pkg/helper.py": "x = 1\n",
        },
    ),
    "init_rel_submodule": (
        "B-3",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "from .helper import M\n",
            "pkg/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "mangle_classbody": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mangled'\n"
            "\n"
            "def __helper(*a):\n"
            "    return 'plain'\n"
            "\n"
            "class C:\n"
            "    x = __helper()\n"
        },
    ),
    "mangle_classbody_global_write": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return _C__helper('ab')\n"
            "\n"
            "class C:\n"
            "    global __helper\n"
            "    __helper = len\n"
            "\n"
            "use()\n"
        },
    ),
    "mangle_global": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mangled'\n"
            "\n"
            "def __helper(*a):\n"
            "    return 'plain'\n"
            "\n"
            "class C:\n"
            "    def m(self):\n"
            "        return __helper()\n"
            "\n"
            "C().m()\n"
        },
    ),
    "mangle_global_write": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return _C__helper()\n"
            "\n"
            "class C:\n"
            "    def m(self):\n"
            "        global __helper\n"
            "        __helper = len\n"
            "\n"
            "C().m()\n"
            "use()\n"
        },
    ),
    "mangle_import_in_class": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return _C__helper('ab')\n"
            "\n"
            "class C:\n"
            "    def m(self):\n"
            "        global __helper\n"
            "        from builtins import len as __helper\n"
            "\n"
            "C().m()\n"
            "use()\n"
        },
    ),
    "mangle_lambda_in_class": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mangled'\n"
            "\n"
            "def __helper(*a):\n"
            "    return 'plain'\n"
            "\n"
            "class C:\n"
            "    f = staticmethod(lambda: __helper())\n"
            "\n"
            "C.f()\n"
        },
    ),
    "mangle_leading_us_class": (
        "B-1",
        {
            "a.py": "def _C__helper(*a):\n"
            "    return 'mangled'\n"
            "\n"
            "def __helper(*a):\n"
            "    return 'plain'\n"
            "\n"
            "class __C:\n"
            "    def m(self):\n"
            "        return __helper()\n"
            "\n"
            "__C().m()\n"
        },
    ),
    "modules_paren_name": (
        "B-5",
        {
            "a.py": "import collections\n"
            "import types\n"
            "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "collections._sys.modules[(__name__)].helper = len\n"
            "use()\n"
        },
    ),
    "root_init_self_import": (
        "B-4",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import root_init_self_import as me\n"
            "    me.helper = len\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "sub_parent_attr_in_func": (
        "B-4",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    pkg.a.helper = len\n",
        },
    ),
    "sub_parent_getattr_in_func": (
        "B-4",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    setattr(pkg.a, 'helper', len)\n",
        },
    ),
}


@pytest.mark.parametrize("case", sorted(RULING_695))
def test_ruling_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = RULING_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


def test_private_names_inside_a_class_never_prove() -> None:
    """B-1: CPython looks up ``_C__x`` for ``__x`` inside class ``C``."""
    plain = "def __helper():\n    return 1\n\n\n"
    for code in (
        "class C:\n    def m(self):\n        return __helper()\n",
        "class C:\n    x = __helper()\n",
        "class __C:\n    x = __helper()\n",
        "class C:\n    f = lambda: __helper()\n",
        "class C:\n    xs = [__helper() for y in z]\n",
        "class C:\n    class D:\n        x = __helper()\n",
    ):
        assert reason(plain + code, "__helper") == "unmapped", code
    # Outside a class, under an all-underscore class, and for dunder names
    # nothing is mangled.
    assert proof_text(plain + "def use():\n    return __helper()\n", "__helper") == [
        "def __helper():\n    return 1"
    ]
    assert proof_text(plain + "class _:\n    x = __helper()\n", "__helper") == [
        "def __helper():\n    return 1"
    ]
    dunder = "def __helper__():\n    return 1\n\n\nclass C:\n    x = __helper__()\n"
    assert reason(dunder, "__helper__") == "class-scope-bound"


@pytest.mark.parametrize(
    "write",
    [
        "    def m(self):\n        global __helper\n        __helper = len",
        "    global __helper\n    __helper = len",
        "    def m(self):\n        global __helper\n        from x import y as __helper",
        "    def m(self):\n        global __helper\n        def __helper():\n            return 2",
    ],
)
def test_private_name_global_writes_bind_the_mangled_name(write: str) -> None:
    """B-1: ``global __x`` inside class ``C`` writes the module's ``_C__x``."""
    source = (
        "def _C__helper():\n    return 1\n\n\ndef use():\n    return _C__helper()\n\n\n"
        f"class C:\n{write}\n"
    )
    assert reason(source, "_C__helper") == "mixed-bindings", write


def test_private_name_local_bindings_also_bind_the_mangled_name() -> None:
    """``__x = …`` in a method binds ``_C__x``, which ``_C__x`` reaches."""
    source = (
        "def _C__helper():\n    return 1\n\n\n"
        "class C:\n    def m(self):\n        __helper = len\n        return _C__helper()\n"
    )
    assert reason(source, "_C__helper") == "local-variable"
    nonlocal_write = (
        "def f():\n    def _C__h():\n        return 1\n\n"
        "    class C:\n        def m(self):\n            nonlocal __h\n            __h = len\n"
        "    return _C__h()\n"
    )
    assert reason(nonlocal_write, "_C__h") == "mixed-bindings"


def test_backslash_led_lines_are_not_analyzed() -> None:
    """B-2: CPython takes a continued logical line's indentation from its
    first physical line; tree-sitter adds the next line's."""
    for source in (
        "def f():\n    \\\n    pass\n",
        "x = 1\n\\\ny = 2\n",
        "if x:\n \\\n pass\n",
    ):
        assert py_scope.ambiguous_indentation(source.encode()) is not None, source
    assert py_scope.ambiguous_indentation(b"x = 1 + \\\n    2\n") is None


def _ts_nesting(parser: Any, source: str) -> Any:
    tree = parser.parse(source.encode())
    if tree.root_node.has_error:
        return None
    found: list[tuple[str, tuple[str, ...]]] = []

    def walk(node: Any, path: tuple[str, ...]) -> None:
        for child in node.named_children:
            if child.type in ("function_definition", "class_definition"):
                name = child.child_by_field_name("name").text.decode()
                found.append((name, path))
                walk(child, (*path, name))
            else:
                walk(child, path)

    walk(tree.root_node, ())
    return sorted(found)


def _py_nesting(source: str) -> Any:
    import ast

    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    found: list[tuple[str, tuple[str, ...]]] = []

    def walk(node: Any, path: tuple[str, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                found.append((child.name, path))
                walk(child, (*path, child.name))
            else:
                walk(child, path)

    walk(tree, ())
    return sorted(found)


def test_whitespace_differential_has_no_silent_misparse() -> None:
    """The president's generator (B-2): 50,625 nested-``def`` sources built
    from whitespace pieces. Every source where tree-sitter's ``def`` nesting
    differs from CPython's ``ast`` without a parse error on either side must
    be caught by :func:`py_scope.ambiguous_indentation` (73 got past the
    tab rule alone)."""
    import itertools

    parser = get_parser("python")
    pieces = [
        "", " ", "  ", "    ", "\t", " \t", "\t ", "\\\n", " \\\n ", "\f",
        "#c\n", "\r\n", "\x0c ", "\\\n    ", "    \\\n",
    ]  # fmt: skip
    template = "def f():\n{0}def g():\n{1}pass\n{2}def h():\n{3}  pass\n"
    total = mismatched = missed = 0
    for parts in itertools.product(pieces, repeat=4):
        source = template.format(*parts)
        total += 1
        ours, cpython = _ts_nesting(parser, source), _py_nesting(source)
        if ours is None or cpython is None or ours == cpython:
            continue
        mismatched += 1
        if py_scope.ambiguous_indentation(source.encode()) is None:
            missed += 1
    assert total == 50625
    assert mismatched > 0
    assert missed == 0


@pytest.mark.parametrize(
    ("path", "init", "root_init", "components"),
    [
        ("a.py", False, False, ("a",)),
        ("pkg/a.py", False, False, ("pkg", "a")),
        ("pkg/__init__.py", True, False, ("pkg",)),
        ("top/pkg/__init__.py", True, False, ("top", "pkg")),
        ("__init__.py", True, True, ()),
    ],
)
def test_module_path(
    path: str, init: bool, root_init: bool, components: tuple[str, ...]
) -> None:
    info = py_scope.module_path(path)
    assert (info.package_init, info.root_init, info.components) == (
        init,
        root_init,
        components,
    )


def _outcome_at(source: str, callee: str, path: str) -> dict[str, Any]:
    data = source.encode()
    root = get_parser("python").parse(data).root_node
    (node,) = _callees(root, data, callee)
    span = {"callee_byte_start": node.start_byte, "callee_byte_end": node.end_byte}
    bindings = py_scope.analyze(root, data, "python", [span], path=path)["bindings"]
    return bindings[f"{node.start_byte}:{node.end_byte}"]


@pytest.mark.parametrize(
    "form",
    [
        "from .helper import M",
        "from .helper.sub import M",
        "from . import helper",
        "import pkg.helper",
        "import pkg.helper.sub as s",
        "from pkg.helper import M",
        "from pkg import helper",
        "def patch():\n    from .helper import M",
    ],
)
def test_submodule_imports_in_a_package_init_rebind(form: str) -> None:
    """B-3: importing submodule ``pkg.X`` sets ``pkg/__init__.py``'s ``X``."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/__init__.py")["outcome"] == "none"
    # The same imports in a plain module rebind nothing of its own.
    plain = HELPER + "from .other import M\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(plain, "helper", "pkg/a.py")["outcome"] == "local"


@pytest.mark.parametrize(
    ("path", "form"),
    [
        ("pkg/__init__.py", "def patch():\n    import pkg.x\n    pkg.helper = len"),
        ("pkg/a.py", "def patch():\n    import pkg\n    pkg.a.helper = len"),
        ("pkg/a.py", "def patch():\n    import pkg\n    setattr(pkg.a, 'helper', len)"),
        (
            "pkg/a.py",
            "def patch():\n    import pkg\n    getattr(pkg, 'a').helper = len",
        ),
        ("__init__.py", "def patch():\n    import anything as me\n    me.helper = len"),
        ("__init__.py", "from anything import x"),
    ],
)
def test_more_self_import_shapes_fail_closed(path: str, form: str) -> None:
    """B-4: the file's own module reached by ``import pkg.x`` in its
    ``__init__.py``, through its parent package, or from a root-level
    ``__init__.py`` whose name is unknown (any absolute import)."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path) == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }


def test_root_init_with_relative_imports_only_still_resolves() -> None:
    source = HELPER + "from .x import y\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "__init__.py")["outcome"] == "local"


# ---------------------------------------------------------------------------
# The president's re-check at 5efc7eec (N-1 to N-3): one general rule for
# self-reference and submodule rebinding replaces the per-shape fixes.

RECHECK_695: dict[str, tuple[str, dict[str, str]]] = {
    "init_nested_abs_from": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "from pkg.sub.helper import M\n",
            "pkg/sub/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = "
            "M\n",
        },
    ),
    "init_nested_abs_import": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "import pkg.sub.helper\n",
            "pkg/sub/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = "
            "M\n",
        },
    ),
    "init_nested_rel2": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "from ..sub.helper import M\n",
            "pkg/sub/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "init_nested_rel2_name": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "from ..sub import helper\n"
            "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper()\n"
            "\n"
            "del helper\n"
            "from ..sub import helper\n",
            "pkg/sub/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = "
            "M\n",
        },
    ),
    "nested_init_rel2_self": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from .. import sub as me\n"
            "    me.helper = len\n",
        },
    ),
    "nested_init_self_attr": (
        "N-1",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg.sub.x\n"
            "    pkg.sub.helper = len\n",
            "pkg/sub/x.py": "",
        },
    ),
    "ns_root_init_depth1_attr": (
        "N-2",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import "
            "ns_root_init_depth1_attr\n"
            "    "
            "ns_root_init_depth1_attr.pkg.helper "
            "= len\n",
        },
    ),
    "ns_root_parent_attr": (
        "N-2",
        {
            "__target__": "a.py",
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import ns_root_parent_attr\n"
            "    ns_root_parent_attr.a.helper = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "ns_sub_parent_attr": (
        "N-2",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    pkg.a.helper = len\n",
        },
    ),
    "root_pkg_sub_from_import": (
        "N-2",
        {
            "__init__.py": "",
            "__target__": "a.py",
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from root_pkg_sub_from_import import a as "
            "me\n"
            "    me.helper = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
        },
    ),
    "root_pkg_sub_parent_attr": (
        "N-2",
        {
            "__init__.py": "",
            "__target__": "a.py",
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import root_pkg_sub_parent_attr\n"
            "    root_pkg_sub_parent_attr.a.helper = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
        },
    ),
    "root_pkg_sub_parent_setattr": (
        "N-2",
        {
            "__init__.py": "",
            "__target__": "a.py",
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import root_pkg_sub_parent_setattr\n"
            "    setattr(root_pkg_sub_parent_setattr.a, "
            "'helper', len)\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
        },
    ),
    "sub_from_parent_as": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from pkg import a as y\n"
            "    y.helper = len\n",
        },
    ),
    "sub_parent_dict": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    pkg.__dict__['a'].helper = len\n",
        },
    ),
    "sub_parent_getattr_kw_str_var": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "NAME = 'a'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    getattr(pkg, NAME).helper = "
            "len\n",
        },
    ),
    "sub_parent_getattr_static": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg, inspect\n"
            "    inspect.getattr_static(pkg, "
            "'a').helper = len\n",
        },
    ),
    "sub_parent_getattr_var": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    g = getattr\n"
            "    g(pkg, 'a').helper = len\n",
        },
    ),
    "sub_parent_getattribute": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    pkg.__getattribute__('a').helper = "
            "len\n",
        },
    ),
    "sub_parent_obj_getattribute": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg, types\n"
            "    "
            "types.ModuleType.__getattribute__(pkg, "
            "'a').helper = len\n",
        },
    ),
    "sub_parent_vars": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    vars(pkg)['a'].helper = len\n",
        },
    ),
    "sub_rel_parent_as": (
        "N-3",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def load():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from . import a as y\n"
            "    y.helper = len\n",
        },
    ),
}


@pytest.mark.parametrize("case", sorted(RECHECK_695))
def test_recheck_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = RECHECK_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    ("path", "form"),
    [
        # N-1: submodule imports at any depth, absolute or relative.
        ("pkg/sub/__init__.py", "import pkg.sub.helper"),
        ("pkg/sub/__init__.py", "from pkg.sub.helper import M"),
        ("pkg/sub/__init__.py", "from ..sub.helper import M"),
        ("pkg/sub/__init__.py", "from ..sub import helper"),
        ("pkg/sub/__init__.py", "def f():\n    from ..sub.helper import M"),
        ("a/b/c/__init__.py", "from ...b.c.helper import M"),
        ("a/b/c/__init__.py", "import outer.a.b.c.helper"),
        ("a/b/c/__init__.py", "from . import helper"),
        ("__init__.py", "from .helper import M"),
    ],
)
def test_submodule_imports_rebind_at_any_depth(path: str, form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path)["outcome"] == "none", (path, form)


@pytest.mark.parametrize(
    ("path", "form"),
    [
        # N-2: the run root may itself be a package (regular or namespace).
        ("a.py", "def patch():\n    import R\n    R.a.helper = len"),
        ("a.py", "def patch():\n    import R\n    setattr(R.a, 'helper', len)"),
        ("pkg/__init__.py", "def patch():\n    import R\n    R.pkg.helper = len"),
        # N-3: any constant string naming the module, anywhere.
        (
            "pkg/a.py",
            "def patch():\n    import pkg\n    pkg.__dict__['a'].helper = len",
        ),
        ("pkg/a.py", "def patch():\n    pkg.__getattribute__('a').helper = len"),
        ("pkg/a.py", "def patch():\n    inspect.getattr_static(pkg, 'a').x = 1"),
        ("pkg/a.py", "def patch():\n    g = getattr\n    g(pkg, 'a').helper = len"),
        ("pkg/a.py", "NAME = 'a'"),
        ("pkg/a.py", "x = 'pkg.a'"),
        ("a.py", "x = 'R.a.helper'"),
        # Any import that may name the module or a path through it.
        ("pkg/a.py", "from pkg.a import helper as h"),
        ("pkg/sub/__init__.py", "from .. import sub as me"),
        ("pkg/sub/__init__.py", "import pkg.sub.x\npkg.sub.helper = len"),
    ],
)
def test_any_possible_self_reference_fails_closed(path: str, form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path) == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, (path, form)


def test_unrelated_imports_and_strings_still_resolve() -> None:
    source = (
        HELPER + "import os\nfrom .other import thing\nx = 'b'\nos.path.join('x')\n"
        "\n\ndef use():\n    return helper()\n"
    )
    assert _outcome_at(source, "helper", "pkg/a.py")["outcome"] == "local"
    # Function-local lookups are unaffected by the module-scope rule.
    local = "NAME = 'a'\n\n\ndef use():\n    def helper():\n        return 1\n    return helper()\n"
    assert _outcome_at(local, "helper", "pkg/a.py")["outcome"] == "local"


# ---------------------------------------------------------------------------
# The president's re-check at f7f0b0bd (N-4 to N-6) and the R-5 family: names
# matched whatever node spells them, raw own names, ``..`` from a root
# ``__init__.py``, and attribute writes through any receiver.

FOLD4_695: dict[str, tuple[str, dict[str, str]]] = {
    "custom_loader_name": (
        "R-5",
        {
            "__target__": "a.py",
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import zzz\n"
            "    zzz.helper = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
        },
    ),
    "kw_param_dict_unpack": (
        "R-5",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    def g(a=None, **k):\n"
            "        a.helper = len\n"
            "    g(**pkg.__dict__)\n",
        },
    ),
    "match_kw_frame_globals": (
        "N-4",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "import inspect\n"
            "def patch():\n"
            "    match inspect.currentframe():\n"
            "        case object(f_globals=g):\n"
            "            g['helper'] = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "match_kw_globals": (
        "N-4",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    match use:\n"
            "        case object(__globals__=g):\n"
            "            g['helper'] = len\n",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "match_kw_init_self": (
        "N-4",
        {
            "__target__": "pkg/sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    match pkg:\n"
            "        case object(sub=m):\n"
            "            m.helper = len\n",
        },
    ),
    "match_kw_pattern": (
        "N-4",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    match pkg:\n"
            "        case object(a=m):\n"
            "            m.helper = len\n",
        },
    ),
    "match_kw_pattern_ns": (
        "N-4",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    match pkg:\n"
            "        case object(a=m):\n"
            "            m.helper = len\n",
        },
    ),
    "modules_spec_name": (
        "R-5",
        {
            "a.py": "import collections\n"
            "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "collections._sys.modules[__spec__.name if __spec__ "
            "else __name__].helper = len\n"
            "use()\n"
        },
    ),
    "nonident_dir_init": (
        "N-5",
        {
            "__target__": "my-pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "my-pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from .helper import M\n",
            "my-pkg/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "nonident_dir_init_abs": (
        "N-5",
        {
            "__target__": "my-pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "my-pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import sys\n"
            "    from . import other\n"
            "    other.up.helper = len\n",
            "my-pkg/other.py": "import importlib\n"
            "up = "
            "importlib.import_module('my-pkg')\n",
        },
    ),
    "nonident_nested_init": (
        "N-5",
        {
            "__target__": "pkg/my-sub/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/my-sub/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from .helper import M\n",
            "pkg/my-sub/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = "
            "M\n",
        },
    ),
    "nonident_stem_dict": (
        "N-5",
        {
            "__target__": "pkg/my-mod.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/my-mod.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    pkg.__dict__['my-mod'].helper = len\n",
        },
    ),
    "nonident_stem_getattr": (
        "N-5",
        {
            "__target__": "pkg/my-mod.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/my-mod.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    getattr(pkg, 'my-mod').helper = "
            "len\n",
        },
    ),
    "pkgutil_resolve": (
        "R-5",
        {
            "a.py": "import pkgutil\n"
            "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    pkgutil.resolve_name(__name__).helper = len\n"
            "\n"
            "patch()\n"
            "use()\n"
        },
    ),
    "pydoc_locate": (
        "R-5",
        {
            "a.py": "import pydoc\n"
            "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    pydoc.locate(__name__).helper = len\n"
            "\n"
            "patch()\n"
            "use()\n"
        },
    ),
    "reexport_sibling": (
        "R-5",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from .sib import mod\n"
            "    mod.helper = len\n",
            "pkg/sib.py": "from . import a as mod\n",
        },
    ),
    "reexport_sibling_func": (
        "R-5",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from .sib import me\n"
            "    me().helper = len\n",
            "pkg/sib.py": "def me():\n    import pkg.a\n    return pkg.a\n",
        },
    ),
    "rootpar_self": (
        "N-6",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    from .. import rootpar_self as me\n"
            "    me.helper = len\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "rootpar_sub": (
        "N-6",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from ..rootpar_sub.helper import M\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "str_bytes_decode": (
        "R-5",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    getattr(patch, b'__globals__'.decode())['helper'] "
            "= len\n"
            "patch()\n"
            "use()\n"
        },
    ),
    "str_fstring_nested": (
        "R-5",
        {
            "__target__": "pkg/a.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n"
            "\n"
            "def me():\n"
            "    pass\n",
            "pkg/__init__.py": "",
            "pkg/a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    import pkg\n"
            "    getattr(pkg, f'{\"x\"}a'[-1]).helper = "
            "len\n",
        },
    ),
    "str_percent": (
        "R-5",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "def patch():\n"
            "    getattr(patch, '__%s__' % 'glob' 'als')['helper'] = "
            "len\n"
            "patch()\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD4_695))
def test_fold4_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD4_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    ("path", "form"),
    [
        # N-4: a name is an attribute lookup whatever node spells it.
        (
            "pkg/a.py",
            "def patch():\n    match pkg:\n        case object(a=m):\n            m.__dict__.clear()",
        ),
        (
            "a.py",
            "def patch():\n    match use:\n        case object(__globals__=g):\n            g.clear()",
        ),
        (
            "a.py",
            "def patch():\n    match fr:\n        case object(f_globals=g):\n            g.clear()",
        ),
        ("a.py", "from inspect import getmodule"),
        ("pkg/a.py", "x = dict(a=1)"),
        ("pkg/a.py", "match v:\n    case pkg.a:\n        pass"),
        # N-5: raw, non-identifier own names.
        ("pkg/my-mod.py", "def patch():\n    getattr(pkg, 'my-mod').__dict__.clear()"),
        ("my-pkg/__init__.py", "x = 'my-pkg'"),
        # N-6: a root ``__init__.py`` reached through ``..``.
        ("__init__.py", "def patch():\n    from .. import R as me"),
        ("__init__.py", "from ..R.helper import M"),
        # ``X[__name__]`` / getters on any receiver.
        ("a.py", "def patch(m):\n    m[__name__].__dict__.clear()"),
        ("a.py", "def patch(m):\n    m.get((__name__)).__dict__.clear()"),
    ],
)
def test_fold4_rules_fail_closed(path: str, form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path) == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, (path, form)


def test_f_locals_as_a_class_pattern_keyword_fails_closed_everywhere() -> None:
    source = (
        "def f(fr):\n    def helper():\n        return 1\n"
        "    match fr:\n        case object(f_locals=fl):\n            fl.clear()\n"
        "    return helper()\n"
    )
    assert reason(source) == "dynamic-scope"


def test_nonidentifier_package_init_rebinds_submodules() -> None:
    source = HELPER + "from .helper import M\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "my-pkg/__init__.py") == {
        "outcome": "none",
        "reason": "mixed-bindings",
    }
    nested = _outcome_at(source, "helper", "pkg/my-sub/__init__.py")
    assert nested["outcome"] == "none"


def test_an_unknown_path_fails_closed() -> None:
    """``compute_scope_facts`` without a path cannot know the own name."""
    from chunker.call_resolution import facts

    source = (HELPER + "def use():\n    return helper()\n").encode()
    start = source.rindex(b"helper")
    call = {"callee_byte_start": start, "callee_byte_end": start + 6}
    unknown = facts.compute_scope_facts(
        language="python", source=source, call_facts=[call], symbols=[]
    )
    known = facts.compute_scope_facts(
        language="python", source=source, call_facts=[call], symbols=[], path="a.py"
    )
    key = f"{start}:{start + 6}"
    assert unknown["bindings"][key] == {"outcome": "none", "reason": "dynamic-scope"}
    assert known["bindings"][key]["outcome"] == "local"


def test_namespace_dunder_writes_fail_closed() -> None:
    """Since fold 23 (E-21 A-2) a dunder on a namespace dict is off the
    allow-list: ``mod.__dict__.__setitem__('helper', len)`` fails closed as
    ``dynamic-scope`` instead of being recorded (``mixed-bindings``)."""
    form = "def patch(mod):\n    mod.__dict__.__setitem__('helper', len)"
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }


@pytest.mark.parametrize(
    "form",
    [
        "def patch(mod):\n    mod.helper = len",
        "def patch(mod):\n    mod.helper += 1",
        "def patch(mod):\n    del mod.helper",
        "def patch(mod):\n    mod.__dict__['helper'] = len",
        "def patch(mod):\n    setattr(mod, 'helper', len)",
        "def patch(mod):\n    delattr(mod, 'helper')",
        "def patch(mod):\n    object.__setattr__(mod, 'helper', len)",
        "def patch(mod):\n    mod.__dict__.update(helper=len)",
        "def patch(mod):\n    mod.__dict__.update({'helper': len})",
        "def patch(mod):\n    mod.__dict__.update(**{'helper': len})",
        "def patch(mod):\n    mod.__dict__.setdefault('helper', len)",
        "def patch(mod):\n    mod.__dict__.pop('helper')",
        "def patch(mod):\n    for mod.helper in [len]:\n        pass",
    ],
)
def test_attribute_writes_through_any_receiver_rebind(form: str) -> None:
    """Any receiver may be this module, handed over by a sibling, a function
    or a loader: a write of attribute ``helper`` is a non-definition binding
    of the module's ``helper`` (#695 re-check R-5 family)."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "mixed-bindings",
    }, form


@pytest.mark.parametrize(
    "form",
    [
        # Reads, and names the analysis cannot confuse with a write.
        "def patch(mod):\n    return mod.helper",
        "match v:\n    case {'helper': h}:\n        pass",
        "__all__ = ['helper']",
        "class K:\n    __slots__ = ('helper',)",
        "@decorate\ndef other():\n    return 1",
        "def f(a, *a2, **kw):\n    return 0",
        "def a():\n    return 0",
    ],
)
def test_reads_and_bindings_still_resolve(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py")["outcome"] == "local", form
    # A parameter or ``def`` named like the module is a scope binding, not a
    # lookup (a later load of that variable does over-trigger, by design).
    param = (
        HELPER + "def f(a, *a2):\n    return 0\n\n\ndef use():\n    return helper()\n"
    )
    assert _outcome_at(param, "helper", "pkg/a.py")["outcome"] == "local"


# ---------------------------------------------------------------------------
# The president's re-check at 06f5dc32 (N-7): names and dotted paths come from
# identifier tokens, never raw node text (whitespace, comments and backslash
# continuations may sit between the tokens).

FOLD5_695: dict[str, tuple[str, dict[str, str]]] = {
    "ws_init_rel_contline": (
        "N-7",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from .\\\n"
            "helper import M\n",
            "pkg/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "ws_init_rel_deep": (
        "N-7",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from . helper.x import y\n",
            "pkg/helper/__init__.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = "
            "M\n",
            "pkg/helper/x.py": "y = 1\n",
        },
    ),
    "ws_init_rel_submodule": (
        "N-7",
        {
            "__target__": "pkg/__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "pkg/__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from . helper import M\n",
            "pkg/helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "ws_rootinit_rel_submodule": (
        "N-7",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from . helper import M\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "ws_rootpar_contline": (
        "N-7",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from .\\\n"
            ".ws_rootpar_contline.helper import M\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
    "ws_rootpar_self": (
        "N-7",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = dict(helper=len)\n"
            "def patch():\n"
            "    from . . import ws_rootpar_self as me\n"
            "    me.__dict__.update(D)\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
        },
    ),
    "ws_rootpar_sub": (
        "N-7",
        {
            "__init__.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "from . . ws_rootpar_sub.helper import M\n",
            "__target__": "__init__.py",
            "b.py": "def helper(*a):\n"
            "    return 'decoy'\n"
            "\n"
            "def use():\n"
            "    pass\n"
            "\n"
            "def patch():\n"
            "    pass\n",
            "helper.py": "import sys, types\n"
            "class M(types.ModuleType):\n"
            "    def __call__(self, *a):\n"
            "        return 'callable-module'\n"
            "sys.modules[__name__].__class__ = M\n",
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD5_695))
def test_fold5_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD5_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    ("source", "level", "parts"),
    [
        ("from . helper import M\n", 1, ["helper"]),
        ("from .\\\nhelper import M\n", 1, ["helper"]),
        ("from . . import R\n", 2, []),
        ("from .\\\n.R.helper import M\n", 2, ["R", "helper"]),
        ("from ... x . y import z\n", 3, ["x", "y"]),
        ("from os . sys import modules\n", 0, ["os", "sys"]),
        ("from \\\n  sys import modules\n", 0, ["sys"]),
    ],
)
def test_module_parts_come_from_tokens(
    source: str, level: int, parts: list[str]
) -> None:
    data = source.encode()
    root = get_parser("python").parse(data).root_node
    assert not root.has_error
    (statement,) = root.named_children
    assert py_scope._module_parts(statement, data) == (level, parts)


@pytest.mark.parametrize(
    ("path", "form", "expected"),
    [
        # B-3 and N-1 with whitespace or a continuation after the dots.
        ("pkg/__init__.py", "from . helper import M", "mixed-bindings"),
        ("pkg/__init__.py", "from .\\\nhelper import M", "mixed-bindings"),
        ("pkg/sub/__init__.py", "from . helper . x import y", "mixed-bindings"),
        ("pkg/sub/__init__.py", "from . . sub . helper import M", "dynamic-scope"),
        ("__init__.py", "from . helper import M", "mixed-bindings"),
        # N-6 with the dots apart.
        ("__init__.py", "def patch():\n    from . . import R as me", "dynamic-scope"),
        ("__init__.py", "from .\\\n.R.helper import M", "dynamic-scope"),
        # ``from sys import modules`` with the module path spaced out.
        ("pkg/a.py", "from os . sys import modules", "dynamic-scope"),
        ("pkg/a.py", "from \\\n  sys import modules", "dynamic-scope"),
    ],
)
def test_spaced_import_tokens_fail_closed(path: str, form: str, expected: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path) == {
        "outcome": "none",
        "reason": expected,
    }, (path, form)


def test_analyze_without_a_path_fails_closed() -> None:
    """``analyze(path=None)`` cannot know the own name, like ``""``."""
    source = (HELPER + "def use():\n    return helper()\n").encode()
    root = get_parser("python").parse(source).root_node
    start = source.rindex(b"helper")
    call = [{"callee_byte_start": start, "callee_byte_end": start + 6}]
    key = f"{start}:{start + 6}"
    for path in (None, ""):
        result = py_scope.analyze(root, source, "python", call, path=path)
        assert result["bindings"][key] == {
            "outcome": "none",
            "reason": "dynamic-scope",
        }, path
    named = py_scope.analyze(root, source, "python", call, path="a.py")
    assert named["bindings"][key]["outcome"] == "local"


# ---------------------------------------------------------------------------
# Codex 4654363963: names recorded from class code take every runtime
# spelling, mangled ``_Class__x`` included.

CODEX_4654363963 = (
    "def _K__helper():\n    return 1\n\n\ndef replacement():\n    return 2\n\n\n"
    "def run(mod):\n    class K:\n        mod.__helper = replacement\n"
    "    return _K__helper()\n"
)


def test_codex_4654363963_end_to_end(tmp_path: Path) -> None:
    """Passed this module, ``run`` calls ``replacement``: the class-body write
    ``mod.__helper`` is ``mod._K__helper`` at run time."""
    root = _tree(
        tmp_path,
        {"a.py": CODEX_4654363963, "b.py": "def _K__helper():\n    return 3\n"},
    )
    off, on = _off_on(root)
    edge = _helper_edge(off, "_K__helper")
    assert edge["resolution"] == "ambiguous"
    assert _helper_edge(on, "_K__helper") == edge


@pytest.mark.parametrize(
    "write",
    [
        "    class K:\n        mod.__helper = replacement",
        "    class K:\n        del mod.__helper",
        "    class K:\n        mod.__helper += 1",
        "    class K:\n        def m(self):\n            mod.__helper = replacement",
        # (Control below. Since fold 19 a namespace dict escaping through a
        # lambda body fails closed, so the control reads it instead.)
        "    class K:\n        f = lambda: setattr(mod, 'x', 1) or mod.__dict__.get('x')",
        "    class Outer:\n        class K:\n            mod.__helper = replacement",
        "    class K:\n        g = (lambda: [mod for mod.__helper in [replacement]])",
        "    class K:\n        def m(self):\n            global __helper\n            mod.__helper = 1",
        "    class K:\n        with cm as mod.__helper:\n            pass",
    ],
)
def test_class_code_attribute_writes_bind_the_mangled_name(write: str) -> None:
    source = (
        "def _K__helper():\n    return 1\n\n\ndef replacement():\n    return 2\n\n\n"
        f"def run(mod, cm):\n{write}\n    return _K__helper()\n"
    )
    result = _outcome_at(source, "_K__helper", "pkg/a.py")
    if "lambda: setattr" in write:
        # Control: no ``__helper`` write, so ``_K__helper`` still resolves.
        assert result["outcome"] == "local", write
    else:
        assert result["outcome"] == "none", write


def test_class_code_names_take_mangled_spellings_in_every_scan() -> None:
    """The own-name and dynamic-name scans see the mangled spelling too."""
    # A module whose own name is the mangled spelling of a class-code name.
    source = (
        HELPER + "class K:\n    x = pkg.__helper\n\n\ndef use():\n    return helper()\n"
    )
    assert _outcome_at(source, "helper", "pkg/_K__helper.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }
    # Outside a class nothing is mangled.
    plain = HELPER + "x = pkg.__helper\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(plain, "helper", "pkg/_K__helper.py")["outcome"] == "local"


def test_class_code_submodule_imports_bind_mangled_names() -> None:
    source = (
        "def _K__helper():\n    return 1\n\n\nclass K:\n    from . import __helper\n\n\n"
        "def use():\n    return _K__helper()\n"
    )
    assert _outcome_at(source, "_K__helper", "pkg/__init__.py")["outcome"] == "none"


# ---------------------------------------------------------------------------
# The president's re-check at 13c38360 (I-3): the ``sys``/``__main__`` alias
# sets and their uses compare every runtime spelling, mangled included.

FOLD7_695: dict[str, tuple[str, dict[str, str]]] = {
    "m18_main_alias_in_class": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "class K:\n"
            "    global __m\n"
            "    import __main__ as __m\n"
            "_K__m.__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m18_main_alias_in_class_setattr": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "class K:\n"
            "    global __m\n"
            "    import __main__ as __m\n"
            "setattr(_K__m, n, len)\n"
            "use()\n"
        },
    ),
    "m18_main_alias_setattr": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "import __main__ as _K__m\n"
            "n = ''.join(['hel', 'per'])\n"
            "class K:\n"
            "    setattr(__m, n, len)\n"
            "use()\n"
        },
    ),
    "m18_main_alias_use_in_class": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "import __main__ as _K__m\n"
            "class K:\n"
            "    __m.__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m18_main_alias_use_in_method": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "import __main__ as _K__m\n"
            "class K:\n"
            "    def f(self):\n"
            "        __m.__dict__.update(D)\n"
            "K().f()\n"
            "use()\n"
        },
    ),
    "m18_sys_alias_in_class": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "k = __name__\n"
            "class K:\n"
            "    global __s\n"
            "    import sys as __s\n"
            "_K__s.modules[k].__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m18_sys_alias_use_in_class": (
        "I-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "k = __name__\n"
            "import sys as _K__s\n"
            "class K:\n"
            "    __s.modules[k].__dict__.update(D)\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD7_695))
def test_fold7_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD7_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    "form",
    [
        # Defined in class code (binds ``_K__m``), used outside it.
        "class K:\n    global __m\n    import __main__ as __m\n_K__m.__dict__.clear()",
        "class K:\n    global __s\n    import sys as __s\n_K__s.modules",
        # Defined outside, used in class code (``__m`` reads ``_K__m``).
        "import __main__ as _K__m\nclass K:\n    __m.__dict__.clear()",
        "import sys as _K__s\nclass K:\n    def m(self):\n        return __s.modules",
    ],
)
def test_mangled_sys_and_main_aliases_fail_closed(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, form


# ---------------------------------------------------------------------------
# The president's re-check at eae66582 (J-3): ``__main__`` reached through a
# class attribute or a ``from __main__`` import.

FOLD8_695: dict[str, tuple[str, dict[str, str]]] = {
    "m19_from_main_dict": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from __main__ import __dict__ as g\n"
            "g.update(D)\n"
            "use()\n"
        },
    ),
    "m19_from_main_dict_bare": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from __main__ import __dict__\n"
            "__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m19_from_main_dict_class": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    from __main__ import __dict__ as __g\n"
            "    __g.update(D)\n"
            "use()\n"
        },
    ),
    "m19_from_main_setattr": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from __main__ import __dict__ as g\n"
            "g[n] = len\n"
            "use()\n"
        },
    ),
    "m19_main_chain_attr": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as __m\n"
            "K._K__m.__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m19_main_classattr_self": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as __m\n"
            "    def f(self):\n"
            "        self.__m.__dict__.update(D)\n"
            "K().f()\n"
            "use()\n"
        },
    ),
    "m20_ctrl_classattr_plain": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as mm\n"
            "K.mm.__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m20_ctrl_cls": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as __m\n"
            "    @classmethod\n"
            "    def f(cls):\n"
            "        cls.__m.__dict__.update(D)\n"
            "K.f()\n"
            "use()\n"
        },
    ),
    "m20_ctrl_getattr_const": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as mm\n"
            "getattr(K, 'mm').__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m20_ctrl_self_plain": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as mm\n"
            "    def f(self):\n"
            "        self.mm.__dict__.update(D)\n"
            "K().f()\n"
            "use()\n"
        },
    ),
    "m20_ctrl_setattr_plain": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as mm\n"
            "setattr(K.mm, n, len)\n"
            "use()\n"
        },
    ),
    "m20_ctrl_type_self": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__ as __m\n"
            "    def f(self):\n"
            "        type(self)._K__m.__dict__.update(D)\n"
            "K().f()\n"
            "use()\n"
        },
    ),
    "m20_from_main_classattr": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    from __main__ import __dict__ as g\n"
            "K.g.update(D)\n"
            "use()\n"
        },
    ),
    "m20_from_main_dict_fn": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "def f():\n"
            "    from __main__ import __dict__ as g\n"
            "    g.update(D)\n"
            "f()\n"
            "use()\n"
        },
    ),
    "m20_from_main_getitem": (
        "J-3b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from __main__ import __dict__ as g\n"
            "g.__setitem__(n, len)\n"
            "use()\n"
        },
    ),
    "m20_main_plain_import_in_class": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import __main__\n"
            "K.__main__.__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m20_sys_classattr_k": (
        "J-3a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "class K:\n"
            "    import sys as ss\n"
            "K.ss.modules[k].__dict__.update(D)\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD8_695))
def test_fold8_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD8_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    "form",
    [
        # J-3a: a class-body import of ``sys`` or ``__main__`` is a class
        # attribute no identifier rule sees.
        "class K:\n    import __main__ as mm\nK.mm.__dict__.clear()",
        "class K:\n    import __main__",
        "class K:\n    import sys as ss",
        "class K:\n    from os import sys",
        "class K:\n    from __main__ import x",
        # J-3b: names a ``from __main__`` import binds are aliases.
        "from __main__ import __dict__ as g\ng.clear()",
        "from __main__ import __dict__\n__dict__.clear()",
        "from __main__ import __dict__ as g\ndef f(n):\n    g[n] = len",
        # The bound name takes its mangled spelling too: ``__g`` under
        # ``global`` in a method of ``K`` binds the module's ``_K__g``.
        "class K:\n    def m(self):\n        global __g\n"
        "        from __main__ import __dict__ as __g\n_K__g.clear()",
    ],
)
def test_main_through_class_attributes_and_from_imports_fails_closed(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, form


@pytest.mark.parametrize(
    "form",
    [
        "from __main__ import __dict__ as g",
        "from __main__ import x",
        "def f():\n    import sys\n    return sys.argv",
        "class K:\n    def m(self):\n        import sys\n        return sys.argv",
        "class K:\n    def m(self):\n        import os\n        return os.sep",
    ],
)
def test_unused_main_from_imports_and_function_imports_still_resolve(form: str) -> None:
    """An unused ``from __main__`` import binds nothing used; an import in a
    method is not a class attribute (#695 J-4)."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py")["outcome"] == "local", form


# ---------------------------------------------------------------------------
# The president's re-check at f2b38014 (K-3): ``"__main__"`` as a constant
# string names this module by string when the file runs as a script.

FOLD9_695: dict[str, tuple[str, dict[str, str]]] = {
    "m21_name_const_main": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "import pydoc\n"
            "MM = '__main__'\n"
            "pydoc.locate(MM).__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m21_pkgutil_resolve_main": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "import pkgutil\n"
            "pkgutil.resolve_name('__main__').__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m21_pydoc_locate_main": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "import pydoc\n"
            "pydoc.locate('__main__').__dict__.update(D)\n"
            "use()\n"
        },
    ),
    "m22_mock_patch_dict_main": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from unittest import mock\n"
            "import pydoc\n"
            "with "
            "mock.patch.dict(pydoc.locate('__main__').__dict__, "
            "D):\n"
            "    use()\n"
        },
    ),
    "m22_mock_patch_main_literal": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "from unittest import mock\n"
            "with mock.patch('__main__.helper', len):\n"
            "    use()\n"
        },
    ),
    "m22_operator_attrgetter": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "import pydoc, operator\n"
            "setattr(pydoc.locate('__main__'), n, len)\n"
            "use()\n"
        },
    ),
    "m22_resolve_name_colon": (
        "K-3",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "k = __name__\n"
            "import pkgutil\n"
            "pkgutil.resolve_name('__main__:__dict__').update(D)\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD9_695))
def test_fold9_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD9_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    ("path", "form"),
    [
        # K-3: ``"__main__"`` as a component, split on ``.`` and ``:``.
        ("pkg/a.py", "with mock.patch('__main__.helper', len):\n    pass"),
        ("pkg/a.py", "pydoc.locate('__main__').__dict__.update(D)"),
        ("pkg/a.py", "pkgutil.resolve_name('__main__:__dict__').update(D)"),
        ("pkg/a.py", "MM = '__main__'"),
        # A multiprocessing spawn child imports the script as ``__mp_main__``.
        ("pkg/a.py", "pydoc.locate('__mp_main__').__dict__.update(D)"),
        ("pkg/a.py", "import __mp_main__ as m\nm.__dict__.update(D)"),
        # ``:`` also separates the own name and the dynamic attribute names.
        ("pkg/a.py", "pkgutil.resolve_name('pkg.a:__dict__').update(D)"),
        ("pkg/a.py", "pkgutil.resolve_name('sys:modules')[k].__dict__.update(D)"),
    ],
)
def test_main_and_own_name_strings_fail_closed(path: str, form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", path) == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, form


MAIN_FORMAT_CASES = {
    "fstring-spec": "f'{P():__main__}'",
    "format": "'{:__main__}'.format(P())",
    "format-map": "'{__main__}'.format_map(P())",
    "percent": "'%(__main__)s' % P()",
    "template": "string.Template('$__main__').substitute(P())",
    "m23_fstring_interp": "patch_main(f'__main__.{h}')",
    "nested-spec": "f'{P():{P():__main__}}'",
    "escaped-spec": r"f'{P():\x5f\x5fmain__}'",
    "format-index": "'{0[__main__]}'.format(P())",
    "format-attribute": "'{0.__main__}'.format(P())",
    "format-conversion": "'{__main__!s}'.format_map(P())",
    "unbound-format-map": "str.format_map('{__main__}', P())",
    "folded-percent": "('%(' + '__ma' 'in__)s') % P()",
    "safe-substitute": "string.Template(template='${__main__}').safe_substitute(P())",
    "template-suffix": "string.Template('$__main__!').substitute(P())",
    "template-import-alias": "from string import Template as T\nT('$__main__').substitute(P())",
    # R-698-1 B-1: a stored template is classified as a string, wherever it
    # is formatted later.
    "stored-format": "T = '{:__main__}'\nT.format(P())",
    "stored-format-map": "T = '{__main__}'\nT.format_map(P())",
    "stored-percent": "T = '%(__main__)s'\nT % P()",
    "stored-percent-augmented": "T = '%(__main__)s'\nT %= P()",
    "stored-template": "T = '$__main__'\nstring.Template(T).substitute(P())",
    "stored-template-hyphen": "T = '$__main__-x'\nstring.Template(T).substitute(P())",
    "stored-template-space": "T = '$__main__ x'\nstring.Template(T).substitute(P())",
    "docstring-template": "class D:\n    '{:__main__}'\nD.__doc__.format(P())",
    # R-698-1 S-1: other routes to the same constant string.
    "dunder-mod": "'%(__main__)s'.__mod__(P())",
    "str-dunder-mod": "str.__mod__('%(__main__)s', P())",
    "operator-mod": "operator.mod('%(__main__)s', P())",
    "formatter-vformat": "string.Formatter().vformat('{:__main__}', (P(),), {})",
    "template-alias-assign": "T = string.Template\nT('$__main__').substitute(P())",
    "template-subclass": "class T(string.Template):\n    pass\nT('$__main__').substitute(P())",
    "template-subclass-brace-delimiter": (
        "class T(string.Template):\n    delimiter = '@'\nT('@{__main__}').substitute(P())"
    ),
    "logging-percent": "logging.warning('%(__main__)s', PM())",
    "logging-brace-style": (
        "_h = logging.StreamHandler()\n"
        "_h.setFormatter(logging.Formatter('{p:__main__}', style='{', validate=False))\n"
        "logging.getLogger('x').addHandler(_h)\n"
        "logging.getLogger('x').warning('m', extra={'p': P()})"
    ),
    "bound-format-method": "F = '{:__main__}'.format\nF(P())",
    "mapped-format-method": "list(map('{:__main__}'.format, [P()]))",
    # R-698-1 S-2: t-string literal parts, also passed directly.
    "tstring-literal": "patch_main(t'__main__.{h}')",
    "tstring-no-interpolation": "patch_main(t'__main__')",
    "tstring-spec": "[format(i.value, i.format_spec) for i in t'{P():__main__}'.interpolations]",
    "tstring-concat": "patch_main(t'__ma' t'in__.{h}')",
    "tstring-escaped": r"patch_main(t'\x5f_main__.{h}')",
    "fstring-plus-literal": "patch_main(f'{\"\"}__ma' + 'in__.' + h)",
    # R-698-3: only the joined source text holds the name (``{h}`` is not
    # constant, so no constant value exists).
    "fstring-plus-join": "patch_main(f'{h}.__ma' + 'in__.x')",
    # Re-check 2 B-2: tree-sitter ends a format spec before a trailing
    # newline, but CPython reads the backslash-newline before the closing
    # brace as a line continuation and hands over ``"__main__"``.
    "fstring-spec-continuation": "f'{P():__main__\\\n}'",
    "tstring-spec-continuation": (
        "[format(i.value, i.format_spec) for i in t'{P():__main__\\\n}'.interpolations]"
    ),
    "triple-spec-continuation": "f'''{P():__main__\\\n}'''",
    "nested-field-spec-continuation": "f'{P():{\"\"}__main__\\\n}'",
    "inner-spec-continuation": "f'{P():{P():__main__\\\n}}'",
    # R-698-3 (re-check 3): tree-sitter and CPython split these f-strings and
    # t-strings differently. The rule now reads the whole source text.
    # B-3: CPython ends the expression at the first ``:``, so ``=`` starts
    # the spec; tree-sitter reads a walrus.
    "walrus-spec": "f'{p:=x.__main__}'",
    "walrus-spec-comment": "f'''{p:= 1 # __main__\n}'''",
    "walrus-nested-field": "f'{h:{p:=x.__main__}}'",
    "walrus-tstring": (
        "[format(i.value, i.format_spec) for i in t'{p:=x.__main__}'.interpolations]"
    ),
    # B-4: after a nested field, CPython reads ``{{`` in a spec as a brace.
    "doubled-brace-after-field": "f'{p:{h}{{x.__main__}}}'",
    "doubled-brace-comment": "f'''{p:{h}{{1 # __main__\n}}}'''",
    "doubled-brace-tstring": (
        "[format(i.value, i.format_spec) for i in t'{p:{h}{{x.__main__}}}'"
        ".interpolations]"
    ),
    # B-5: debug text drops the comment, so ``__main__`` is a component.
    "debug-comment": "patch_main(f'{q.__main__#c\n=}')",
    "debug-comment-tstring": "patch_main(t'{q.__main__#c\n=}')",
    # Debug text joins the literal before it across the ``{``.
    "debug-join": "in__ = 0\npatch_main(f'__ma{in__ =}')",
    # Re-check 3 S-2: a t-string hands its expression text to user code.
    "tstring-expression": "patch_main(t'{q.__main__}'.interpolations[0].expression)",
}

# The runtime probe supplies the callback, so the source isolates the
# format string as the only module-rebinding signal visible to Tier 1. Each
# case, run with this source on CPython 3.14.10 under a profiler, handed the
# main name to the callback and then called the rebound ``helper``.
MAIN_FORMAT_SOURCE = """\
from format_probe import patch_main
import collections.abc
import logging
import operator
import string

def helper(*args):
    return 'original'

class P:
    __format__ = lambda self, spec: patch_main(spec) if spec else ''
    __getitem__ = lambda self, key: patch_main(key)
    __getattr__ = lambda self, attr: patch_main(attr)

class PM(collections.abc.Mapping):
    __getitem__ = lambda self, key: patch_main(key)
    __iter__ = lambda self: iter(['k'])
    __len__ = lambda self: 1

class Q:
    __getattr__ = lambda self, attr: 0

h = ''.join(('hel', 'per'))
p, q = P(), Q()
"""


@pytest.mark.parametrize("form", MAIN_FORMAT_CASES.values(), ids=MAIN_FORMAT_CASES)
def test_main_format_strings_fail_closed(form: str) -> None:
    source = MAIN_FORMAT_SOURCE + form + "\nresult = helper('ab')\n"
    assert reason(source) == "dynamic-scope"


def test_main_format_source_alone_resolves() -> None:
    # Control: without a main component the probe source is not dynamic, so
    # each case above fails closed because of its string.
    source = MAIN_FORMAT_SOURCE + "'{:other}'.format(P())\nresult = helper('ab')\n"
    assert outcome(source, "helper", -1)["outcome"] == "local"


def test_main_guard_resolves_the_call_in_its_body() -> None:
    source = HELPER + "if __name__ == '__main__':\n    helper()\n"
    assert proof_text(source) == PROOF


@pytest.mark.parametrize(
    "form",
    [
        # R-698-1: these pinned the narrower format-site rule; any constant
        # string with a punctuation-split main component now fails closed.
        "template = '{__main__}'",
        "string.Template('$$__main__').substitute(obj)",
        "log = '__main__ started'",
    ],
)
def test_main_string_components_fail_closed(form: str) -> None:
    assert reason(HELPER + form + "\nhelper()\n") == "dynamic-scope"


def test_unreadable_fstring_bytes_fail_closed() -> None:
    # An f-string piece that is not UTF-8 cannot be searched (R-698-3).
    data = (HELPER + "V = f'").encode() + b"\xff" + "{x}'\nhelper()\n".encode()
    root = get_parser("python").parse(data).root_node
    start = data.rindex(b"helper()")
    span = {"callee_byte_start": start, "callee_byte_end": start + 6}
    result = py_scope.analyze(root, data, "python", [span], path=NEUTRAL_PATH)
    assert result["bindings"][f"{start}:{start + 6}"] == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }


@pytest.mark.parametrize(
    "form",
    [
        # R-698-3: ``__main__`` anywhere in an f-string's or t-string's source
        # text counts, a whole component or not (the rule's precision cost).
        "f'{obj:prefix__main__}'",
        "f'{obj}__main__x'",
        "t'{obj}__main__x'",
        "f'{obj!r:>10} is __main__'",
        "f'{obj.__main__}'",
        "f'{obj[\"__main__\"]}'",
        "f'{obj}' + '__mp_main__'",
    ],
)
def test_main_anywhere_in_an_fstring_fails_closed(form: str) -> None:
    assert reason(HELPER + form + "\nhelper()\n") == "dynamic-scope"


@pytest.mark.parametrize(
    "form",
    [
        "f'{__name__}'",
        "f'module {__name__=}'",
        "t'{__name__!r:>20}'",
        # CPython rejects the escape, and no main name is in the text.
        r"f'\xZZ{obj}'",
    ],
)
def test_fstring_without_main_resolves(form: str) -> None:
    assert proof_text(HELPER + form + "\nhelper()\n") == PROOF


@pytest.mark.parametrize(
    "form",
    [
        "'{prefix__main__}'.format_map(obj)",
        "'$__main__x'",
        "'__main__-x'",
    ],
)
def test_main_needs_a_whole_component(form: str) -> None:
    assert proof_text(HELPER + form + "\nhelper()\n") == PROOF


_REJECTED = object()


def _cpython_reads(text: str, env: dict[str, Any]) -> Any:
    # The value CPython 3.14 builds from the expression, or ``_REJECTED``.
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            return eval(compile(text, "<case>", "eval"), env)  # noqa: S307
        except SyntaxError:
            return _REJECTED


def _string_node(parser: Any, text: str) -> tuple[bytes, Any] | None:
    # ``V = <text>`` parsed: the source and string node, or ``None`` on a
    # tree-sitter error. The rule reads literal parts by child text, so a
    # string's children must tile it with no byte left out.
    data = ("V = " + text + "\n").encode("utf-8")
    root = parser.parse(data).root_node
    if root.has_error:
        return None
    node = root.named_children[0].named_children[0].child_by_field_name("right")
    assert node is not None, text
    assert node.type in ("string", "concatenated_string"), text
    for string in [node, *node.named_children]:
        if string.type == "string":
            edges = [string.start_byte]
            for kid in string.children:
                edges += [kid.start_byte, kid.end_byte]
            edges.append(string.end_byte)
            assert edges[::2] == edges[1::2], text
    return data, node


def test_constant_fstrings_match_cpython_through_the_tree() -> None:
    """``_constant_string`` reads what CPython 3.14 builds from an f-string
    whose interpolation is a constant string, through the tree-sitter node
    (re-check 2 B-2): tree-sitter's folded end token (``rf"{'x'}\\""``) once
    cut it short."""
    import random

    parser = get_parser("python")
    literal = ["a", "_", "__main__", "\\", "\\\n", "\\\r\n", "\n", "\r\n", " "]
    literal += ["\\x5f", "\\N{LOW LINE}", "\\d", "\\'", '\\"', "'", '"', "é"]
    literal += ["{{", "}}"]
    rng = random.Random(714)

    def piece(size: int) -> str:
        return "".join(rng.choice(literal) for _ in range(rng.randint(0, size)))

    constants = 0
    for _ in range(4000):
        prefix = rng.choice(["f", "rf", "F", "fR"])
        quote = rng.choice(["'", '"', "'" * 3, '"' * 3])
        text = prefix + quote + piece(3) + "{'k'}" + piece(3) + quote
        value = _cpython_reads(text, {})
        parsed = None if value is _REJECTED else _string_node(parser, text)
        if parsed is not None:
            got = py_scope._constant_string(parsed[1], parsed[0])
            if got is not None:
                assert got == value, text
                constants += 1
    assert constants > 1000


# R-698-3 soundness gate: a generator of f-string and t-string modules (after
# the re-check 3 generator, 714-fable/gen.py). Atoms cover escapes, line
# continuations with every line ending, comments, debug ``=`` (with comments
# and joined to the literal before it), conversions, nested and doubled braces
# in specs, a spec starting with ``=``, PEP 701 quote reuse, nested f- and
# t-strings, every prefix, adjacent literals, ``+`` and parentheses.
_GEN_LIT = [
    *["a", "_", "__main__", "__main__", "__mp_main__", "__ma", "in__", "_main__"],
    *[" ", "\t", "\x0c", "\n", "\r\n", "\r", "\\\n", "\\\r\n", "\\\r", "\\"],
    *["\\\\", "\\x5f", "\\137", "\\u005f", "\\U0000005f", "\\N{LOW LINE}"],
    *["\\N{SPACE}", "\\N", "\\{", "\\}", "\\'", '\\"', "'", '"', "''", '""'],
    *["$", "${", "%(", ")s", ".", ":", "!", "#", "# c", "=", "[", "]", "(", ")"],
    *["é", "\u200b", "\ufeff", "\u2028", "\x85", "\x1f", "\x0b", "\\8", "\\d"],
    *["-", ","],
]
_GEN_EXPR = [
    *["v", "v", "v.a", "(v)", "v[0]", "v [ 0 ]", "'k'", '"k"', "'__main__'"],
    *["v # c\n", "v\n", "\nv", "v\\\n", "v\r\n", "v\r", "v if v else v"],
    *["{1: 2}[1]", "v,", "*v,", "v == v", "not v", "(v := 1)", "w := 1", "w:=v"],
    *["w:= v.a", "w:=v.__main__", "w := 1 # __main__\n", "w:= 1 # c\n"],
    *["lambda: 1", "(lambda: 1)", "v.__main__", "__main__", "v #__main__\n"],
    *["v . a", "v\t", "v\x0c", "f'{v}'", 'f"{v}"', "f'{v:a}'", "f'''{v}'''"],
    *["t'{v}'", "v or v", "-v", "v[1:2]", "v[::]", "v(a=1)", "[v for v in v]"],
    *["{v}", "{**v}", "{v.__main__}", "{1 # __main__\n}", "v.__main__}"],
    *["v(__main__=1)", "v.__mp_main__", "v is v", "v:v", "v !r", "0", "b'x'"],
    *["in__", "in__.a", "_main__", "main__", "in__ # c\n", "'\\x5f_main__'"],
    *["v.\\\n__main__", "v#c\n.__main__", "r'__main__'", "v['__ma' 'in__']"],
]
_GEN_CONV = ["", "", "", "!r", "!s", "!a", "!x", "! r", "!r ", " !r"]
_GEN_PREFIX_I = ["f", "F", "fr", "rf", "Rf", "fR", "t", "T", "tr", "rt", "Tr", "tR"]
_GEN_PREFIX_P = ["", "", "r", "R", "u", "U", "b", "rb", "Rb", "ur", "ft", "fb"]
_GEN_QUOTES = ["'", '"', "'" * 3, '"' * 3]
_GEN_PROFILES = {
    "spec": {"interp": 0.95, "spec": 0.9, "debug": 0.1, "single": 0.85, "call": 0.1},
    "expr": {"interp": 0.9, "spec": 0.35, "debug": 0.35, "single": 0.8, "call": 0.1},
    "concat": {"interp": 0.4, "spec": 0.5, "debug": 0.1, "single": 0.25, "call": 0.3},
}


class _MainCaseGen:
    def __init__(self, seed: int, profile: str) -> None:
        import random

        self.rng = random.Random(seed)
        self.weights = _GEN_PROFILES[profile]

    def pick(self, seq: list[str]) -> str:
        return self.rng.choice(seq)

    def lit(self, size: int, braces: bool = True) -> str:
        atoms = _GEN_LIT + (["{{", "}}"] if braces else [])
        return "".join(self.pick(atoms) for _ in range(self.rng.randint(0, size)))

    def spec(self, depth: int) -> str:
        out = []
        for _ in range(self.rng.randint(0, 4)):
            if self.rng.random() < 0.25 and depth < 3:
                out.append(self.field(depth + 1))
            elif self.rng.random() < 0.15:
                out.append(self.pick([*_GEN_LIT, "{{", "}}", "{{", "{", "="]))
            else:
                out.append(self.pick(_GEN_LIT))
        return "".join(out)

    def space(self) -> str:
        return self.pick(["", "", "", " ", "\n", "\t", "\\\n", "# c\n", "\r\n", "\r"])

    def field(self, depth: int) -> str:
        # An expression right after ``{`` (no space) lets debug text join
        # the literal before it (``__ma{in__ =}``).
        lead = "" if self.rng.random() < 0.5 else self.space()
        text = "{" + lead + self.pick(_GEN_EXPR) + self.space()
        if self.rng.random() < self.weights["debug"]:
            text += "=" + self.space()
        text += self.pick(_GEN_CONV)
        if self.rng.random() < self.weights["spec"]:
            text += ":" + self.spec(depth)
        return text + "}"

    def string(self) -> str:
        quote = self.pick(_GEN_QUOTES)
        if self.rng.random() < self.weights["interp"]:
            body = "".join(
                self.field(0) if self.rng.random() < 0.5 else self.lit(2)
                for _ in range(self.rng.randint(1, 4))
            )
            return self.pick(_GEN_PREFIX_I) + quote + body + quote
        braces = self.rng.random() < 0.3
        return self.pick(_GEN_PREFIX_P) + quote + self.lit(4, braces) + quote

    def expr(self, depth: int = 0) -> str:
        roll = self.rng.random()
        single = self.weights["single"]
        if roll < single or depth > 2:
            return self.string()
        if roll < single + 0.15:
            sep = self.pick([" ", "", "\\\n", " \\\r\n", "\t", "\x0c"])
            return sep.join(self.string() for _ in range(self.rng.randint(2, 3)))
        if roll < single + 0.3:
            sep = self.pick(["\n", " # c\n", "\r\n", " ", "\n# __main__\n", "\r"])
            inner = sep.join(
                self.expr(depth + 1) for _ in range(self.rng.randint(1, 3))
            )
            return "(" + inner + sep.strip(" ") * self.rng.randint(0, 1) + ")"
        op = self.pick([" + ", "+", " +\\\n", " % ", " * ", " + ("])
        left, right = self.expr(depth + 1), self.expr(depth + 1)
        return left + op + right + (")" if op.endswith("(") else "")

    def module(self) -> str:
        head = self.pick(["", "", "# c\n", "\n", "x = 1\r\n", "x = 1\r", "\ufeff"])
        tail = self.pick(["\n", "\n", "", "\r\n", "\r", " # c\n", ";\n"])
        if self.rng.random() < self.weights["call"]:
            return head + "V = fn(" + self.expr() + ")" + tail
        return head + "V = " + self.expr() + tail


def _cpython_main_pieces(data: bytes) -> list[str] | None:
    """Every ``str`` CPython 3.14 hands to user code from the string
    expressions of ``data`` that names the main module by K-3
    (``_names_main``): constants (literal runs of f- and t-strings with debug
    text joined in, format specs at any depth) and t-string interpolation
    expression text. ``None`` when CPython rejects the module."""
    import ast
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            tree = ast.parse(data)
        except (SyntaxError, ValueError, RecursionError, MemoryError):
            return None
    pieces: list[str] = []
    stack: list[ast.AST] = [tree]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            pieces.append(node.value)
        elif isinstance(node, ast.Interpolation):
            pieces.append(node.str)
        stack.extend(ast.iter_child_nodes(node))
    return [piece for piece in pieces if py_scope._names_main(piece)]


def _main_case_verdict(text: str) -> str:
    """``cp-reject``, ``closed`` (tree error or refused file), ``no-main``,
    ``closed-main`` or ``FAIL-OPEN`` for one generated module, read as
    ``facts.py`` reads it (lone-CR parse copy, raw source)."""
    from chunker.core import _lone_cr_parse_copy

    try:
        data = text.encode("utf-8")
    except UnicodeEncodeError:
        return "cp-reject"
    main = _cpython_main_pieces(data)
    if main is None:
        return "cp-reject"
    copy = _lone_cr_parse_copy(data, "python")
    root = get_parser("python").parse(data if copy is None else copy).root_node
    if (
        root.has_error
        or py_scope.non_ascii_name(root, data) is not None
        or py_scope.ambiguous_indentation(data) is not None
    ):
        return "closed"
    path = py_scope.module_path("unit_case_module.py")
    try:
        analysis = py_scope._Analysis(root, data, module_path=path)
    except RecursionError:
        return "closed"
    if not main:
        return "no-main"
    return "closed-main" if analysis.main_string else "FAIL-OPEN"


def test_main_substring_rule_is_sound_against_cpython() -> None:
    """R-698-3: whenever CPython hands user code a string with a ``__main__``
    component from an f-string or t-string (a literal part, a format spec,
    debug text or a t-string interpolation's expression text), the shared
    K-3 classifier marks the file. Bounded: fixed seeds, fixed counts."""
    import collections

    counts: collections.Counter[str] = collections.Counter()
    failures: list[str] = []
    for seed, profile in ((698, "spec"), (699, "expr"), (700, "concat")):
        gen = _MainCaseGen(seed, profile)
        for _ in range(10000):
            text = gen.module()
            verdict = _main_case_verdict(text)
            counts[verdict] += 1
            if verdict == "FAIL-OPEN":
                failures.append(text)
    assert not failures, failures[:5]
    assert counts["closed-main"] > 1000, counts
    assert counts["no-main"] > 5000, counts


@pytest.mark.parametrize(
    "form",
    [
        # R-698-2 NIT: a join across a replacement field is computed (plan
        # §15 R12): each literal run is checked on its own.
        "f'{obj:__ma{\"\"}in__}'",
        "'{0:__ma{1}in__}'.format(obj, '')",
    ],
)
def test_main_joined_across_a_replacement_field_is_r12(form: str) -> None:
    assert proof_text(HELPER + form + "\nhelper()\n") == PROOF


# R-698-2 S-1: a string with an invalid escape, plain and in an f-string, a
# ``\N`` name and a line continuation, and the K-3 rule still applying.
WARNING_SOURCE = (
    "import re\n"
    + HELPER
    + "x = 'z'\n"
    + "PAT = re.compile(f'\\d+{x}')\n"
    + "PLAIN = re.compile('\\d+\\N{LOW LINE}\\\n')\n"
    + "def use():\n    return helper()\n"
)


@pytest.mark.parametrize("main_form", ["", "f'\\d{obj:__main__}'\n"])
def test_scope_facts_ignore_the_warnings_filters(main_form: str) -> None:
    """Fact extraction does not depend on the process warning filters
    (R-698-2 S-1): under ``-W error::SyntaxWarning`` an invalid escape such
    as ``\\d`` decodes as it does by default, and no warning is issued."""
    import warnings

    from chunker.call_resolution import facts

    source = (WARNING_SOURCE + main_form).encode()
    start = source.rindex(b"helper()")
    call = {"callee_byte_start": start, "callee_byte_end": start + 6}

    def compute() -> dict[str, Any]:
        return facts.compute_scope_facts(
            language="python",
            source=source,
            call_facts=[call],
            symbols=[],
            path="a.py",
            mode="imports",
        )

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        default = compute()
    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        strict = compute()
    assert strict == default
    expected = "none" if main_form else "local"
    assert default["bindings"][f"{start}:{start + 6}"]["outcome"] == expected


def test_decode_literal_matches_cpython() -> None:
    """``_decode_literal`` reads what ``ast.literal_eval`` reads, for every
    one-token literal of a seeded sample (R-698-2 S-1)."""
    import ast
    import io
    import random
    import tokenize
    import warnings

    alphabet = [*"ab_{}#\\\\\\'\"\n\r xuUN0178", "{LOW LINE}", "{NOPE}", "{}"]
    alphabet += ["00110000", "d800", "\x00", "é", "{BYTE ORDER MARK}"]
    # A named sequence: ``unicodedata.lookup`` accepts it, ``\N`` does not.
    alphabet.append("{LATIN CAPITAL LETTER A WITH MACRON AND GRAVE}")
    rng = random.Random(698)
    for _ in range(20000):
        prefix = rng.choice(["", "", "r", "u", "t", "b", "ur"])
        quote = rng.choice(["'", '"', "'''", '"""'])
        content = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 6)))
        text = prefix + quote + content + quote
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                value = ast.literal_eval(text)
            except (SyntaxError, ValueError):
                value = None
        want = value if isinstance(value, str) else None
        got = py_scope._decode_literal(prefix, quote, content)
        if got != want:
            # Only text that is not one string token may differ (``'a' 'b'``,
            # ``'a'#'``): the tree never hands such text over as one string.
            assert got is None, text
            try:
                tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
            except (tokenize.TokenError, SyntaxError):
                continue
            kinds = [t.type for t in tokens if t.type == tokenize.STRING]
            assert kinds != [tokenize.STRING] or tokens[0].end[1] != len(text), text


@pytest.mark.parametrize(
    "form",
    [
        "if __name__ == '__main__':\n    pass",
        "if '__main__' == __name__:\n    pass",
        "if __name__ != ('__main__'):\n    pass",
        "if (__name__ == '__main__'):\n    pass",
        "if ((__name__) == '__main__'):\n    pass",
        "if x:\n    pass\nelif __name__ == '__main__':\n    pass",
    ],
)
def test_main_guards_still_resolve(form: str) -> None:
    """The positive allow-list (#695 M-2, executive decision): exactly
    ``__name__ == '__main__'`` or ``!=``, either order, optionally
    parenthesized, as the whole test of a module-level ``if`` or ``elif``, in
    a file that never rebinds ``__name__``. ``__name__`` is then a module
    global ``str``: no user ``__eq__`` runs and no class namespace is
    involved."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py")["outcome"] == "local", form


@pytest.mark.parametrize(
    "form",
    [
        # Flipped by the allow-list (resolved under the fold-10 deny-list).
        "if __name__ in ('__main__',):\n    pass",
        "if __name__ not in ['__main__', '__mp_main__']:\n    pass",
        "match __name__:\n    case '__main__':\n        pass",
        "match __name__:\n    case '__main__' | '__mp_main__':\n        pass",
        "def main():\n    if __name__ == '__main__':\n        pass",
        "class K:\n    def m(self):\n        return __name__ == '__main__'",
        # Never allowed.
        "if __name__ == '__main__' == __name__:\n    pass",
        "if __name__ == '__main__' and x:\n    pass",
        "if not __name__ == '__main__':\n    pass",
        "if __name__ == '__mp_main__':\n    pass",
        "x = __name__ == '__main__'",
        "while __name__ == '__main__':\n    break",
        "if x:\n    if __name__ == '__main__':\n        pass",
        "class K:\n    if __name__ == '__main__':\n        pass",
        "if __name__ < '__main__':\n    pass",
        "if __name__ is '__main__':\n    pass",
        "if __name__ is not '__main__':\n    pass",
        "if x == '__main__':\n    pass",
        "if __name__.lower() == '__main__':\n    pass",
        "if __name__ == '__ma' 'in__':\n    pass",
        # An allowed guard in a file that rebinds ``__name__``.
        "__name__ = P()\nif __name__ == '__main__':\n    pass",
        "def f(mod):\n    mod.__name__ = P()\n\n\nif __name__ == '__main__':\n    pass",
    ],
)
def test_main_guards_off_the_allow_list_fail_closed(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, form


# ---------------------------------------------------------------------------
# The president's re-check at 3b2d8fae (L-2): the ``__main__`` guard exemption
# narrowed to code that can hand the constant to no user code.

FOLD10_695: dict[str, tuple[str, dict[str, str]]] = {
    "m23_case_class_kw": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class K:\n"
            "    __match_args__ = ()\n"
            "    def __getattr__(self, k):\n"
            "        return self\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match K():\n"
            "    case K(x='__main__.helper'):\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m23_case_value_eq": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match P():\n"
            "    case '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m23_contains_dunder": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class R:\n"
            "    def __contains__(self, k):\n"
            "        mock.patch(k, len).start()\n"
            "        return True\n"
            "'__main__.helper' in R()\n"
            "use()\n"
        },
    ),
    "m23_eq_dunder_patch": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "P() == '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m23_eq_dunder_reflected": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "'__main__.helper' == P()\n"
            "use()\n"
        },
    ),
    "m23_eq_locate": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "import pydoc\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        pydoc.locate(o).__dict__.update(D)\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "P() == '__main__'\n"
            "use()\n"
        },
    ),
    "m23_in_list_eq": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "P() in ['__main__.helper']\n"
            "use()\n"
        },
    ),
    "m23_in_tuple_eq": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "P() in ('__main__.helper',)\n"
            "use()\n"
        },
    ),
    "m23_lt_dunder": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __lt__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "P() < '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m23_ne_dunder": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "P() != '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m24_case_or_eq": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match P():\n"
            "    case '__main__.helper' | 'x':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m24_chained": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "P() == '__main__.helper' == '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m24_name_assign": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "__name__ = P()\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_aug": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "__name__ += ''\n"
            "__name__ = P()\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_classbody": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class K:\n"
            "    __name__ = P()\n"
            "    __name__ == '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m24_name_comp": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "[__name__ == '__main__.helper' for __name__ in [P()]]\n"
            "use()\n"
        },
    ),
    "m24_name_except": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class E(Exception):\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "try:\n"
            "    raise E()\n"
            "except E as __name__:\n"
            "    __name__ == '__main__.helper'\n"
            "use()\n"
        },
    ),
    "m24_name_for": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "for __name__ in [P()]:\n"
            "    pass\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_global_fn": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "def g():\n"
            "    global __name__\n"
            "    __name__ = P()\n"
            "g()\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_lambda": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "(lambda __name__: __name__ == '__main__.helper')(P())\n"
            "use()\n"
        },
    ),
    "m24_name_match_capture": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match P():\n"
            "    case __name__:\n"
            "        pass\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_param": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "def f(__name__):\n"
            "    return __name__ == '__main__.helper'\n"
            "f(P())\n"
            "use()\n"
        },
    ),
    "m24_name_walrus": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "(__name__ := P())\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_name_with": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "import contextlib\n"
            "with contextlib.nullcontext(P()) as __name__:\n"
            "    pass\n"
            "if __name__ == '__main__.helper':\n"
            "    pass\n"
            "use()\n"
        },
    ),
    "m24_prepare_ns": (
        "L-2",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class NS(dict):\n"
            "    def __missing__(self, k):\n"
            "        return P()\n"
            "class Meta(type):\n"
            "    @classmethod\n"
            "    def __prepare__(m, *a, **k):\n"
            "        return NS()\n"
            "class K(metaclass=Meta):\n"
            "    __name__ == '__main__.helper'\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD10_695))
def test_fold10_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD10_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


@pytest.mark.parametrize(
    "form",
    [
        # An operand user code receives (``__eq__``, ``__contains__``).
        "x = P() == '__main__'",
        "x = '__main__' in R()",
        "x = P() in ('__main__',)",
        # A ``case`` value pattern on another subject, or a nested pattern.
        "match P():\n    case '__main__':\n        pass",
        "match __name__:\n    case '__main__' as s:\n        pass",
        "match __name__:\n    case K(x='__main__'):\n        pass",
        # A class body may supply ``__name__`` (``__prepare__``).
        "class K(metaclass=M):\n    x = __name__ == '__main__'",
        "class K(metaclass=M):\n    match __name__:\n        case '__main__':\n"
        "            pass",
        # ``__name__`` rebound anywhere, also by an attribute write through
        # a receiver that may be this module.
        "__name__ = P()\nx = __name__ == '__main__'",
        "def f(__name__):\n    return __name__ == '__main__'",
        "def f():\n    global __name__\n    __name__ = P()\nx = __name__ == '__main__'",
        "for __name__ in [P()]:\n    pass\nx = __name__ == '__main__'",
        "del __name__\nx = 1 if __name__ == '__main__' else 0",
        "def f(mod):\n    mod.__name__ = P()\nx = __name__ == '__main__'",
    ],
)
def test_narrowed_main_guard_fails_closed(form: str) -> None:
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert _outcome_at(source, "helper", "pkg/a.py") == {
        "outcome": "none",
        "reason": "dynamic-scope",
    }, form


# ---------------------------------------------------------------------------
# The president's re-check at 8006c72c (M-2): multi-subject ``match`` and
# defaults evaluated in a class namespace, closed by the positive allow-list.

FOLD11_695: dict[str, tuple[str, dict[str, str]]] = {
    "m25_match_multi_subject": (
        "M-2a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match __name__, P():\n"
            "    case _, '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m25_match_multi_subject_lit": (
        "M-2a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match __name__, P():\n"
            "    case '__main__', '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m25_match_multi_subject_trailing": (
        "M-2a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match __name__, P(),:\n"
            "    case _, '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m25_prepare_default": (
        "M-2b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class NS(dict):\n"
            "    def __missing__(self, k):\n"
            "        if k == '__name__':\n"
            "            return P()\n"
            "        raise KeyError(k)\n"
            "class Meta(type):\n"
            "    @classmethod\n"
            "    def __prepare__(m, *a, **k):\n"
            "        return NS()\n"
            "class K(metaclass=Meta):\n"
            "    def m(self, x=(__name__ == "
            "'__main__.helper')):\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m25_prepare_kwonly_default": (
        "M-2b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class NS(dict):\n"
            "    def __missing__(self, k):\n"
            "        if k == '__name__':\n"
            "            return P()\n"
            "        raise KeyError(k)\n"
            "class Meta(type):\n"
            "    @classmethod\n"
            "    def __prepare__(m, *a, **k):\n"
            "        return NS()\n"
            "class K(metaclass=Meta):\n"
            "    def m(self, *, x=__name__ == "
            "'__main__.helper'):\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m25_prepare_lambda_default": (
        "M-2b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class NS(dict):\n"
            "    def __missing__(self, k):\n"
            "        if k == '__name__':\n"
            "            return P()\n"
            "        raise KeyError(k)\n"
            "class Meta(type):\n"
            "    @classmethod\n"
            "    def __prepare__(m, *a, **k):\n"
            "        return NS()\n"
            "class K(metaclass=Meta):\n"
            "    f = lambda x=(__name__ == "
            "'__main__.helper'): x\n"
            "use()\n"
        },
    ),
    "m25_prepare_typed_default": (
        "M-2b",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "class NS(dict):\n"
            "    def __missing__(self, k):\n"
            "        if k == '__name__':\n"
            "            return P()\n"
            "        raise KeyError(k)\n"
            "class Meta(type):\n"
            "    @classmethod\n"
            "    def __prepare__(m, *a, **k):\n"
            "        return NS()\n"
            "class K(metaclass=Meta):\n"
            "    def m(self, x: int = (__name__ == "
            "'__main__.helper')):\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m26_match_multi_seq3": (
        "M-2a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "match __name__, __name__, P():\n"
            "    case '__main__', _, '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
    "m26_match_star_subject": (
        "M-2a",
        {
            "a.py": "def helper(*a):\n"
            "    return 'mod'\n"
            "\n"
            "def use():\n"
            "    return helper('ab')\n"
            "\n"
            "D = {'helper': len}\n"
            "n = ''.join(['hel', 'per'])\n"
            "from unittest import mock\n"
            "class P:\n"
            "    def __eq__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __ne__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    def __contains__(self, o):\n"
            "        mock.patch(o, len).start()\n"
            "        return True\n"
            "    __hash__ = object.__hash__\n"
            "xs = [P()]\n"
            "match __name__, *xs:\n"
            "    case _, '__main__.helper':\n"
            "        pass\n"
            "use()\n"
        },
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD11_695))
def test_fold11_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, spec = FOLD11_695[case]
    files = dict(spec)
    target = files.pop("__target__", "a.py")
    files.setdefault("b.py", _decoys(files[target]))
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == target]
    assert any(edge["resolution"] == "ambiguous" for edge in off_calls), case
    assert _in_definitions(on, target) == _in_definitions(off, target)


# ---------------------------------------------------------------------------
# Codex 4655078224: closure cells, code objects and other routes that rebind
# a binding without spelling an assignment make every lookup dynamic.

CODEX_4655078224 = (
    "def replacement():\n    return 2\n\n\n"
    "def run():\n    def helper():\n        return 1\n\n"
    "    def invoke():\n        return helper()\n\n"
    "    invoke.__closure__[0].cell_contents = replacement\n"
    "    return invoke()\n"
)


def _invoke_helper_edge(graph: dict[str, Any]) -> dict[str, Any]:
    (edge,) = (
        edge
        for edge in graph["relationships"]
        if edge["type"] == "calls"
        and edge["file"] == "a.py"
        and edge["reference"] == "helper"
    )
    return edge


CLOSURE_VARIANTS = {
    "codex": CODEX_4655078224,
    "in-a-method": CODEX_4655078224.replace(
        "def run():", "class K:\n    pass\n\n\ndef run():"
    ).replace(
        "    invoke.__closure__[0].cell_contents = replacement\n",
        "    class J:\n        def m(self):\n"
        "            invoke.__closure__[0].cell_contents = replacement\n"
        "    J().m()\n",
    ),
    "setattr-string": CODEX_4655078224.replace(
        "    invoke.__closure__[0].cell_contents = replacement\n",
        "    cell = getattr(invoke, '__clo' + 'sure__')[0]\n"
        "    setattr(cell, 'cell_contents', replacement)\n",
    ),
    "celltype": CODEX_4655078224.replace(
        "    invoke.__closure__[0].cell_contents = replacement\n"
        "    return invoke()\n",
        "    import types\n"
        "    new = types.FunctionType(code, {}, None, None, "
        "(types.CellType(replacement),))\n    return new()\n",
    ),
    "nested-closure": CODEX_4655078224.replace(
        "    def invoke():\n        return helper()\n\n",
        "    def outer():\n        def invoke():\n            return helper()\n"
        "        return invoke\n\n    invoke = outer()\n",
    ),
}


@pytest.mark.parametrize("case", sorted(CLOSURE_VARIANTS))
def test_codex_4655078224_closure_rebinding_end_to_end(
    tmp_path: Path, case: str
) -> None:
    """Python calls ``replacement``; the analyzer must not prove the local
    ``helper`` (Codex 4655078224)."""
    # A nested ``helper`` in ``b.py`` keeps the off-mode edge ambiguous
    # between the two nested definitions.
    other = "def other():\n    def helper():\n        return 3\n    return helper\n"
    root = _tree(tmp_path, {"a.py": CLOSURE_VARIANTS[case], "b.py": other})
    off, on = _off_on(root)
    edge = _invoke_helper_edge(off)
    assert edge["resolution"] == "ambiguous", case
    assert _invoke_helper_edge(on) == edge, case


LOCAL_PROOF = "def f():\n    def helper():\n        return 1\n    return helper()\n"


# Pinned here, not read from the module, so dropping a name fails a case.
FILE_WIDE_NAMES = (
    "f_locals",
    "__closure__",
    "cell_contents",
    "CellType",
    "FunctionType",
    "LambdaType",
    "CodeType",
    "__code__",
    "gi_code",
    "cr_code",
    "ag_code",
    "f_code",
    "co_code",
    "co_names",
    "co_consts",
    "co_varnames",
    "co_freevars",
    "co_cellvars",
    "ctypes",
    "pythonapi",
    "PyFrame_LocalsToFast",
    # The #695 re-check at 606c689f (O-3a): code objects from ``dis`` and
    # ``sys.monitoring``.
    "dis",
    "codeobj",
    "_get_code_object",
    "monitoring",
    # The #695 re-check at 8fd7c1a2 (P-3): the profiler's code objects and
    # inspect's helpers that return a frame's live locals (PEP 667).
    "getstats",
    "getgeneratorlocals",
    "getcoroutinelocals",
    "getasyncgenlocals",
    "getargvalues",
    # The #695 re-check at 14e8f044 (Q-3): a traceback frame summary's and
    # bdb's code objects, pdb's live frame locals, and annotationlib running a
    # user function under substitute globals.
    "_code",
    "code_linenos",
    "curframe_locals",
    "call_annotate_function",
    "call_evaluate_function",
    "__annotate__",
    # The #695 re-check at a6734480 (S-3): the class-dict key behind
    # ``type.__annotate__``.
    "__annotate_func__",
)


def test_file_wide_names_are_pinned() -> None:
    assert frozenset(FILE_WIDE_NAMES) == py_scope._FILE_WIDE_NAMES


@pytest.mark.parametrize("name", FILE_WIDE_NAMES)
def test_each_file_wide_name_makes_function_lookups_dynamic(name: str) -> None:
    """Every file-wide trigger reaches function scopes, as an identifier in
    any position and as a constant string."""
    for mention in (f"x = obj.{name}", f"x = '{name}'"):
        source = mention + "\n\n\n" + LOCAL_PROOF
        assert reason(source) == "dynamic-scope", (name, mention)
    assert proof_text(LOCAL_PROOF) == ["def helper():\n        return 1"]


def test_a_closure_keyword_makes_function_lookups_dynamic() -> None:
    """``exec(code, g, closure=cells)`` runs existing code against new cells,
    with nothing else spelled (cells from heap walking)."""
    source = "exec(obj, {}, closure=cells)\n\n\n" + LOCAL_PROOF
    assert reason(source) == "dynamic-scope"
    other = "f(obj, enclosure=cells)\n\n\n" + LOCAL_PROOF
    assert proof_text(other) == ["def helper():\n        return 1"]


def test_code_surgery_and_ctypes_fail_closed_everywhere() -> None:
    surgery = (
        "def f():\n    def helper():\n        return 1\n"
        "    f.__code__ = f.__code__.replace(co_names=('replacement',))\n"
        "    return helper()\n"
    )
    assert reason(surgery) == "dynamic-scope"
    poke = "import ctypes\n\n\n" + LOCAL_PROOF
    assert reason(poke) == "dynamic-scope"


@pytest.mark.parametrize(
    "form",
    [
        # Parameter defaults, read-only views and introspection metadata
        # cannot change a proven binding. ``__self__`` and ``__builtins__``
        # reach the builtins namespace, which only module-scope lookups fall
        # back to (#695 O-3b). (Heap walking fails closed since #699 PY-7:
        # ``test_gc_off_its_member_list_fails_closed_file_wide``.)
        "f.__defaults__ = (1,)",
        "f.__kwdefaults__ = {'a': 1}",
        "m = obj.__func__\ns = obj.__self__",
        "b = f.__builtins__",
        "g.__wrapped__ = f",
        "import inspect, sys\nfr = inspect.currentframe()\nfr2 = sys._getframe()",
    ],
)
def test_routes_that_cannot_rebind_a_proof_still_resolve(form: str) -> None:
    source = form + "\n\n\n" + LOCAL_PROOF
    assert proof_text(source) == ["def helper():\n        return 1"], form


def test_heap_walked_dict_writes_fail_closed() -> None:
    # Before #699 PY-7 the attribute-write rule caught this one
    # (``mixed-bindings``); the ``gc`` member list now fails closed first.
    source = (
        HELPER
        + "import gc\nfor d in gc.get_referrers(helper):\n    d['helper'] = len\n"
        "\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "dynamic-scope"


# ---------------------------------------------------------------------------
# treesitter-chunker#699 S4, PY-7 (ruling R-699-1 Q2 with B-7): ``gc`` by a
# member allow-list, decided at the use site, plus the heap walkers as tokens.
# Each fail-closed row is a runtime-traced tree (CPython 3.14.10 printed
# ``runtime: 2`` while main 891e8997 proved ``helper``), or a spelling of one.

GC_FAILS_CLOSED = {
    "import": "import gc\nX = [o for o in gc.get_referents(f)]",
    "import-as": "import gc as g\nX = g.get_referents(f)",
    "from-member": "from gc import get_referents as r\nX = r(f)",
    "from-garbage": "from gc import garbage\nX = garbage",
    "from-star": "from gc import *\nX = 1",
    "alias": "import gc\nm = gc\nX = m.get_referents(f)",
    "passed": "import gc\nX = list(map(str, [gc]))",
    "getattr": "import gc\nX = getattr(gc, 'collect')()",
    "get-objects": "import gc\nX = gc.get_objects()",
    "get-referrers": "import gc\nX = gc.get_referrers(f)",
    "garbage": "import gc\ngc.set_debug(gc.DEBUG_SAVEALL)\nX = gc.garbage",
    "callbacks": "import gc\ngc.callbacks.append(print)",
    "function-local": "def g():\n    import gc\n    return gc.get_referents(f)",
    "class-body": "class K:\n    import gc\nX = K.gc",
    "project-attribute": "import compat\nX = compat.gc.get_referents(f)",
    "other-module-attribute": "import os\nX = os.gc",
    "project-from-import": "from compat import gc as g\nX = g.get_referents(f)",
    "walker-token-import": "from compat import get_referents\nX = get_referents(f)",
    "walker-token-string": "X = getattr(obj, 'get_' 'referrers')",
    "walker-token-dotted": "import operator\nX = operator.attrgetter('gc.get_objects')",
    "walker-token-definition": "def get_objects():\n    return []",
    "import-module": "import importlib\nX = importlib.import_module('gc')",
    "sys-modules": "import sys\nX = sys.modules['gc']",
}


@pytest.mark.parametrize("case", sorted(GC_FAILS_CLOSED))
def test_gc_off_its_member_list_fails_closed_file_wide(case: str) -> None:
    """Every spelling fails closed for module and function scope alike
    (``dynamic`` and ``frame_locals``): a heap walk reaches a function's
    globals dict, code object and closure cells."""
    source = GC_FAILS_CLOSED[case] + "\n\n\n" + LOCAL_PROOF
    assert reason(source) == "dynamic-scope", case


GC_CONTROLS = {
    "collect": "import gc\ngc.collect()\ngc.disable()\ngc.enable()",
    "counters": "import gc\nX = (gc.get_count(), gc.get_threshold(), gc.get_stats())",
    "debug": "import gc\ngc.set_debug(gc.DEBUG_STATS | gc.DEBUG_LEAK)",
    "tracked": "import gc\nX = gc.is_tracked([]) or gc.is_finalized(f)",
    "freeze": "import gc\ngc.freeze()\ngc.unfreeze()\nX = gc.get_freeze_count()",
    "from-safe": "from gc import collect, isenabled\ncollect()\nX = isenabled()",
    "function-local": "def g():\n    import gc\n    gc.collect()",
    "attribute-safe": "import compat\ncompat.gc.collect()",
    "attribute-write": "class K:\n    pass\nK.gc = 1",
    "lambda-parameter": "P = lambda gc: gc.resolve",
    "local-name": "def g(gc):\n    return gc.get_referents",
}


@pytest.mark.parametrize("case", sorted(GC_CONTROLS))
def test_gc_member_list_controls_still_resolve(case: str) -> None:
    source = GC_CONTROLS[case] + "\n\n\n" + LOCAL_PROOF
    if case == "local-name":
        # A heap-walker token in any position counts (R-724-1 token rule).
        assert reason(source) == "dynamic-scope"
        return
    assert proof_text(source) == ["def helper():\n        return 1"], case


def test_gc_member_lists_are_pinned_against_cpython() -> None:
    """Every member of ``gc`` is classified, so a new one fails this test
    until it is."""
    import gc

    members = {name for name in dir(gc) if not name.startswith("__")}
    assert members == py_scope._GC_SAFE | py_scope._GC_UNSAFE
    assert not py_scope._GC_SAFE & py_scope._GC_UNSAFE
    assert py_scope._GC_WALKERS <= py_scope._GC_UNSAFE
    assert frozenset({"get_referents", "get_referrers", "get_objects"}) == (
        py_scope._GC_WALKERS
    )


GC_TRACED = {
    # (planner/probes.py and the S4 battery; ``runtime: 2`` on CPython 3.14.10.)
    "rf_gc_globals_update": (
        "import gc\n\n\n" + "def helper(s):\n    return 'DEF'\n\n\n"
        "def run():\n    return helper('ab')\n\n\n"
        "D = dict(helper=len)\n"
        "g = [o for o in gc.get_referents(run) if type(o) is dict][0]\ng.update(D)\n"
    ),
    "g7_from_import_member": (
        "from gc import get_referents as r\n\n\n"
        "def helper(s):\n    return 'DEF'\n\n\n"
        "def run():\n    return helper('ab')\n\n\n"
        "D = dict(helper=len)\n[o for o in r(run) if type(o) is dict][0].update(D)\n"
    ),
    "g7_cells_alias": (
        "import gc\n\nw = gc\n\n\n"
        "def mk():\n    helper = len\n    return lambda: helper\n\n\n"
        "def run():\n    def helper(s):\n        return 'DEF'\n\n"
        "    def invoke():\n        return helper('ab')\n\n"
        "    code = [o for o in w.get_referents(invoke)"
        " if type(o).__name__ == 'code'][0]\n"
        "    cells = [o for o in w.get_referents(mk()) if type(o) is tuple][0]\n"
        "    return type(invoke)(code, {}, None, None, cells)()\n"
    ),
}


@pytest.mark.parametrize("case", sorted(GC_TRACED))
def test_gc_traced_routes_fail_closed(case: str) -> None:
    assert reason(GC_TRACED[case]) == "dynamic-scope", case


# ---------------------------------------------------------------------------
# treesitter-chunker#699 S4, PY-10 (ruling R-699-1 Q6, the E6-9b style):
# ``.patch`` on any receiver is a patcher with the W-3 semantics. A computed
# target fails closed; so does ``X.patch`` read other than applied, and a
# constant ``"patch"`` naming a member by string. ``pt_patcher_param`` and
# the S4 ``p10_*`` trees printed ``runtime: 2`` on CPython 3.14.10 while main
# 891e8997 proved ``helper``. Q6 accepted the test-edge cost of HTTP
# clients' ``.patch(url)`` with a computed URL; the four measured trees spell
# none in production.

PATCH_ANY_RECEIVER = {
    "parameter": "def run(mk):\n    mk.patch(__name__ + '.helper', len).start()",
    "getattr": "def run(mk):\n    getattr(mk, 'pat' 'ch')(__name__ + '.helper', len)",
    "alias": "def run(mk):\n    p = mk.patch\n    p(__name__ + '.helper', len)",
    "methodcaller": "import operator\nM = operator.methodcaller('patch', 'x')",
    "attrgetter-dotted": "import operator\nM = operator.attrgetter('m.patch')",
    "subscript-key": "def run(mk):\n    type(mk).members['patch'](mk, 'x')",
    "dunder-call": "def run(mk):\n    mk.patch.__call__(__name__ + '.helper', len)",
    "partial": "import functools\ndef run(mk):\n    functools.partial(mk.patch)",
    "subscript-receiver": "def run(ms):\n    ms[0].patch(__name__ + '.helper', len)",
    "call-receiver": "def run(get):\n    get().patch(__name__ + '.helper', len)",
    "keyword-target": "def run(mk):\n    mk.patch(target=__name__ + '.helper', new=len)",
    "splat": "def run(mk, a):\n    mk.patch(*a)",
    # The former HTTP controls (folds 19-24), now the accepted Q6 cost.
    "http-client": "def run(client):\n    u = 'http://x'\n    client.patch(u)",
    "http-json": "def run(x):\n    u = 'http://x'\n    x.patch(u, json={})",
    "requests": "import requests\ndef run(n):\n    u = 'http://x'\n"
    "    requests.patch(u, data=n)",
    "http-method": "class S:\n    def patch(self, url):\n        pass\n"
    "def run():\n    u = 'http://x'\n    S().patch(u)",
    "beside-patch-import": "from unittest.mock import patch as P\n"
    "def run(client):\n    u = 'http://x'\n    client.patch(u)",
}


@pytest.mark.parametrize("case", sorted(PATCH_ANY_RECEIVER))
def test_patch_on_any_receiver_fails_closed(case: str) -> None:
    source = (
        HELPER + PATCH_ANY_RECEIVER[case] + "\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "dynamic-scope", case


PATCH_ANY_RECEIVER_CONTROLS = {
    "constant-route": "def run(router):\n    router.patch('/items/{id}')",
    "decorator": "def run(router):\n    @router.patch('/items')\n    def h():\n"
    "        return 1\n    return h",
    "constant-object": "def run(x, client):\n    x.patch.object(client, 'other', 1)",
    "attribute-write": "class K:\n    pass\nK.patch = 3",
    "url-word": "def run(client):\n    client.get('/v1/patch')",
    # A ``.patch`` the mock rules recognise is an alias they check use by
    # use (E-21), not a hand-off.
    "recognised-alias": "from unittest import mock\ndef run():\n    p = mock.patch\n"
    "    p('os.getcwd', len).start()",
}


@pytest.mark.parametrize("case", sorted(PATCH_ANY_RECEIVER_CONTROLS))
def test_patch_on_any_receiver_controls_still_resolve(case: str) -> None:
    source = (
        HELPER
        + PATCH_ANY_RECEIVER_CONTROLS[case]
        + "\n\n\ndef use():\n    return helper()\n"
    )
    assert proof_text(source) == ["def helper():\n    return 1"], case


# treesitter-chunker#699 S4, ruling R-699-10 item 2: an import name spelled
# ``patch`` or as a private mock patcher is a patcher token from any module
# and under any alias. ``patch`` joins the W-3 alias set (a computed target
# fails closed, a constant one keeps the own-name rule); a private patcher
# fails closed outright. Fable's trees ``q_from_compat_*``,
# ``q_from_mock_get_target`` and ``y_from_mock_patch_multiple_t1`` printed
# ``runtime: 2`` on CPython 3.14.10 while #733's first head proved
# ``helper``. Item 3: a class-pattern keyword spelled ``patch`` or as a
# writer was already dynamic in Tier 1; it is pinned here.
R10_IMPORTED_PATCHERS = {
    "compat-patch-as": "from compat import patch as pp\ndef run():\n"
    "    pp(__name__ + '.helper', len).start()",
    "compat-bare": "from compat import patch\ndef run():\n"
    "    patch(__name__ + '.helper', len).start()",
    "compat-decorator": "from compat import patch\n"
    "@patch(__name__ + '.helper', len)\ndef run():\n    return 1",
    "relative-patch-as": "from .compat import patch as pp\ndef run():\n"
    "    pp(__name__ + '.helper', len).start()",
    "handed-on": "from compat import patch as pp\ndef run(f):\n    f(pp)",
    "private-multiple": "from unittest.mock import _patch_multiple\ndef run():\n"
    "    _patch_multiple(__name__, helper=len).start()",
    "private-get-target": "from unittest.mock import _get_target, _patch\n"
    "def run():\n    g, at = _get_target(__name__ + '.helper')\n"
    "    _patch(g, at, len, None, False, None, None, None, {}).start()",
    "private-object-alias": "import sys\nfrom unittest.mock import _patch_object as po\n"
    "def run():\n    po(sys.modules[__name__], 'helper', len, None, False, None,"
    " None, None, {}).start()",
    "private-dict-any-module": "from compat import _patch_dict\ndef run(d):\n"
    "    _patch_dict(d, helper=len).start()",
    "private-unused": "from unittest.mock import _patch_object",
    "class-pattern-patch": "def run(mk):\n    match mk:\n"
    "        case object(patch=p):\n            p(__name__ + '.helper', len).start()",
    "class-pattern-setattr": "def run(mk, m):\n    match mk:\n"
    "        case object(setattr=s):\n            s(m, 'helper', len)",
}


@pytest.mark.parametrize("case", sorted(R10_IMPORTED_PATCHERS))
def test_r10_imported_patchers_fail_closed(case: str) -> None:
    source = (
        HELPER + R10_IMPORTED_PATCHERS[case] + "\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "dynamic-scope", case


def test_r10_imported_patch_multiple_fails_closed() -> None:
    """``patch.multiple`` on an imported ``patch`` (``q_from_compat_patch_multiple``)
    records ``helper`` as an attribute write."""
    source = (
        HELPER + "from compat import patch\ndef run():\n"
        "    patch.multiple(__name__, helper=len).start()\n\n\n"
        "def use():\n    return helper()\n"
    )
    assert outcome(source, "helper")["outcome"] == "none"


# Ruling R-699-11: a private mock patcher read or called on ANY receiver
# (a handed-in ``unittest.mock``) fails closed, like ``.patch`` (PY-10).
# Fable's ``q_param_get_target`` and the ``pp_private_patch_*`` trees
# printed ``runtime: 2`` on CPython 3.14.10.
R11_PRIVATE_PATCHERS_ON_ANY_RECEIVER = {
    "get-target": "def run(mk):\n    g, at = mk._get_target(__name__ + '.helper')\n"
    "    mk._patch(g, at, len, None, False, None, None, None, {}).start()",
    "multiple": "def run(mk):\n    mk._patch_multiple(__name__, helper=len).start()",
    "object": "def run(mk, m):\n    mk._patch_object(m, 'helper', len).start()",
    "dict": "def run(mk, d):\n    mk._patch_dict(d, helper=len).start()",
    "handed-on": "def run(mk, f):\n    f(mk._patch_object)",
}


@pytest.mark.parametrize("case", sorted(R11_PRIVATE_PATCHERS_ON_ANY_RECEIVER))
def test_r11_private_patchers_on_any_receiver_fail_closed(case: str) -> None:
    source = (
        HELPER
        + R11_PRIVATE_PATCHERS_ON_ANY_RECEIVER[case]
        + "\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "dynamic-scope", case


# Ruling R-699-12 (the Fable re-check of #733): the private patchers and
# ``_get_target`` are tokens in ANY role (item 1), and a constant string
# exactly ``"patch"`` is a token in any position (item 2, adopted at 0
# production edges on the four measured trees). Fable's ``h_t1_*`` and
# ``j_t1_*`` trees printed ``runtime: 2`` on CPython 3.14.10 while
# 26a119b8 proved ``helper``. ``list-element``, ``comparison`` and
# ``x = 'patch'`` were controls before item 2.
R12_PATCH_STRINGS = {
    "private-getattr": "def run(mk):\n    getattr(mk, '_patch_multiple')(__name__, helper=len)",
    "private-getattr-joined": "def run(mk):\n    getattr(mk, '_pa' 'tch_multiple')(__name__, helper=len)",
    "private-fstring": "def run(mk):\n    getattr(mk, f\"{'_patch'}_multiple\")(__name__, helper=len)",
    "private-attrgetter": "import operator\ndef run(mk):\n"
    "    operator.attrgetter('_patch_multiple')(mk)(__name__, helper=len)",
    "private-methodcaller": "import operator\ndef run(mk):\n"
    "    operator.methodcaller('_patch_multiple', __name__, helper=len)(mk)",
    "private-getattribute": "def run(mk):\n"
    "    mk.__getattribute__('_patch_multiple')(__name__, helper=len)",
    "get-target-string": "def run(mk):\n    g, at = getattr(mk, '_get_target')(__name__ + '.helper')\n"
    "    getattr(mk, '_pa' 'tch')(g, at, len, None, False, None, None, None, {})",
    "private-class-pattern": "def run(mk):\n    match mk:\n"
    "        case object(_patch_multiple=p):\n            p(__name__, helper=len)",
    "private-attribute-write": "class K:\n    pass\nK._patch = 3",
    "private-definition": "def _get_target(t):\n    return t",
    "match-args": "class K:\n    __match_args__ = ('patch',)",
    "mapping-pattern": "def run(mk):\n    match vars(mk):\n        case {'patch': p}:\n"
    "            p(__name__ + '.helper', len)",
    "list-element": "M = ['get', 'patch']",
    "comparison": "def run(n):\n    return n == 'patch'",
    "assignment": "x = 'patch'",
    "joined": "x = 'pat' + 'ch'",
}


@pytest.mark.parametrize("case", sorted(R12_PATCH_STRINGS))
def test_r12_patch_tokens_fail_closed(case: str) -> None:
    source = (
        HELPER + R12_PATCH_STRINGS[case] + "\n\n\ndef use():\n    return helper()\n"
    )
    assert reason(source) == "dynamic-scope", case


R10_IMPORTED_PATCHER_CONTROLS = {
    "constant-target": "from compat import patch as pp\ndef run():\n"
    "    pp('os.getcwd', len).start()",
    "local-def-patch": "def patch(url):\n    return url\ndef run(i):\n"
    "    patch('/items/' + str(i))",
    "other-name": "from compat import patched\ndef run():\n    patched(__name__ + '.x')",
    "module-named-patch": "import patch\ndef run():\n    return patch",
    # R-699-12 item 2 matches ``"patch"`` exactly, not as a substring.
    "patch-substring": "M = ['patches', 'patch-1', '/v1/patch', 'patch' 'es', 'patch' + 'es']",
}


@pytest.mark.parametrize("case", sorted(R10_IMPORTED_PATCHER_CONTROLS))
def test_r10_imported_patcher_controls_still_resolve(case: str) -> None:
    source = (
        HELPER
        + R10_IMPORTED_PATCHER_CONTROLS[case]
        + "\n\n\ndef use():\n    return helper()\n"
    )
    assert proof_text(source) == ["def helper():\n    return 1"], case


# ---------------------------------------------------------------------------
# The #695 re-check at 606c689f (O-3): a function rebuilt over existing code
# without spelling a trigger (O-3a), and builtins injected before a
# module-level definition runs (O-3b). Each tree is the ruling's own and
# runtime-traced: Python calls ``len``, and 606c689f proved ``a.py``'s
# ``helper``.

G13 = "def helper(*a):\n    return 'mod'\n\ndef run():\n    return helper('ab')\n\n"
LATE13 = "def run():\n    return helper('ab')\n\n"
DEF13 = "def helper(*a):\n    return 'mod'\n"
NESTED13 = (
    "def helper(*a):\n    return 'mod'\n\n"
    "def outer():\n    def inner():\n        return helper('ab')\n"
    "    return inner\n\n"
)

FOLD13_695: dict[str, tuple[str, str]] = {
    "l1_dis_type_globals": (
        "O-3a",
        G13 + "import dis\ntype(run)(dis.Bytecode(run).codeobj, {'helper': len})()\n",
    ),
    "l1_dis_lambda_type": (
        "O-3a",
        G13 + "import dis\nF = type(lambda: 0)\n"
        "F(dis.Bytecode(run).codeobj, {'helper': len})()\n",
    ),
    "l1_dis_class_attr": (
        "O-3a",
        G13 + "import dis\n(run.__class__)(dis.Bytecode(run).codeobj, "
        "{'helper': len})()\n",
    ),
    "n31_dis_instr_nested_globals": (
        "O-3a",
        NESTED13 + "import dis\nc = [i.argval for i in dis.get_instructions(outer) "
        "if type(i.argval).__name__ == 'code'][0]\n"
        "type(outer)(c, {'helper': len})()\n",
    ),
    "n31_dis_computed_keys": (
        "O-3a",
        G13 + "import dis\nb = dis.Bytecode(run)\n"
        "g = {i.argval: len for i in b if i.opname == 'LOAD_GLOBAL'}\n"
        "type(run)(b.codeobj, g)()\n",
    ),
    "n31_monitoring_code": (
        "O-3a",
        G13 + "import sys\nM = sys.monitoring\nseen = []\nM.use_tool_id(3, 'x')\n"
        "M.register_callback(3, M.events.PY_START, lambda c, o: seen.append(c))\n"
        "M.set_events(3, M.events.PY_START)\nrun()\nM.set_events(3, 0)\n"
        "c = seen[0]\ntype(run)(c, {'helper': len})()\n",
    ),
    "l2_fn_builtins_update_var": (
        "O-3b",
        LATE13 + "D = dict(helper=len)\nrun.__builtins__.update(D)\nrun()\n" + DEF13,
    ),
    "n31_os_builtins_var": (
        "O-3b",
        "import os\n"
        + LATE13
        + "D = dict(helper=len)\nos.__builtins__.update(D)\nrun()\n"
        + DEF13,
    ),
    "l2_self_builtins_update_var": (
        "O-3b",
        LATE13
        + "D = dict(helper=len)\nlen.__self__.__dict__.update(D)\nrun()\n"
        + DEF13,
    ),
    "n31_self_getattr_str_var": (
        "O-3b",
        LATE13 + "D = dict(helper=len)\ngetattr(print, '__self__').__dict__.update(D)\n"
        "run()\n" + DEF13,
    ),
    "n31_self_ior": (
        "O-3b",
        LATE13 + "b = len.__self__.__dict__\nb |= {'helper': len}\nrun()\n" + DEF13,
    ),
    "l5_update_wrapper_dict_builtins": (
        "O-3b",
        "import functools\n"
        + LATE13
        + "functools.update_wrapper(len.__self__, type('S', (), dict(helper=len)), "
        "assigned=(), updated=('__dict__',))\nrun()\n" + DEF13,
    ),
}

# One control per tree: the same shape without the code-object source or the
# builtins receiver still resolves to ``a.py``'s ``helper``.
FOLD13_CONTROLS = {
    "l1_dis_type_globals": G13 + "F = type(run)\nrun()\n",
    "l1_dis_lambda_type": G13 + "F = type(lambda: 0)\nrun()\n",
    "l1_dis_class_attr": G13 + "F = run.__class__\nrun()\n",
    "n31_dis_instr_nested_globals": NESTED13 + "outer()()\n",
    "n31_dis_computed_keys": G13 + "b = [run]\ng = {i: len for i in b}\nrun()\n",
    "n31_monitoring_code": G13 + "import sys\nseen = [sys.argv]\nrun()\n",
    "l2_fn_builtins_update_var": LATE13
    + "D = dict(helper=len)\nn = run.__name__\n"
    + DEF13
    + "run()\n",
    "n31_os_builtins_var": "import os\n"
    + LATE13
    + "D = dict(helper=len)\nos.environ.update(D)\n"
    + DEF13
    + "run()\n",
    "l2_self_builtins_update_var": LATE13
    + "D = dict(helper=len)\nn = len.__name__\n"
    + DEF13
    + "run()\n",
    "n31_self_getattr_str_var": LATE13
    + "D = dict(helper=len)\nn = getattr(print, '__name__')\n"
    + DEF13
    + "run()\n",
    # ``x |= {"helper": …}`` writes ``helper`` of any receiver since fold 18,
    # like ``x.update({…})``; the control writes another name.
    "n31_self_ior": LATE13 + "b = {}\nb |= {'other': len}\n" + DEF13 + "run()\n",
    "l5_update_wrapper_dict_builtins": "import functools\n"
    + LATE13
    + "functools.update_wrapper(run, type('S', (), dict(helper=len)), "
    "assigned=(), updated=())\n" + DEF13 + "run()\n",
}


@pytest.mark.parametrize("case", sorted(FOLD13_695))
def test_fold13_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, source = FOLD13_695[case]
    root = _tree(tmp_path, {"a.py": source, "b.py": _decoys(source)})
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == "a.py"]
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    assert _in_definitions(on, "a.py") == _in_definitions(off, "a.py")


def test_fold13_controls_pair_with_the_trees() -> None:
    assert set(FOLD13_CONTROLS) == set(FOLD13_695)


@pytest.mark.parametrize("case", sorted(FOLD13_CONTROLS))
def test_fold13_controls_still_resolve(tmp_path: Path, case: str) -> None:
    source = FOLD13_CONTROLS[case]
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    on_edge = _helper_edge(on)
    assert on_edge["resolution"] == "resolved", case
    assert on_edge["provenance"]["call_rules"] == ["t1.lexical"]
    (target,) = on_edge["candidates"]
    assert on["symbol_lookup"][target]["file"] == "a.py"


@pytest.mark.parametrize(
    "form",
    [
        "b = f.__builtins__",
        "b = os.__builtins__",
        "b = len.__self__",
        "b = getattr(print, '__self__')",
        "b = getattr(f, '__built' 'ins__')",
        # The #695 re-check at 8fd7c1a2 (P-2): the builtins module by name.
        "b = inspect.builtins",
        "b = enum.bltns",
        "mock.patch('builtins.x', len)",
        "pydoc.locate('builtins')",
    ],
)
def test_builtins_reached_as_an_attribute_fail_closed(form: str) -> None:
    """``f.__builtins__``, ``os.__builtins__`` and ``len.__self__`` (the
    ``builtins`` module) reach the namespace a module-scope lookup falls back
    to before a module-level definition runs (#695 O-3b)."""
    source = HELPER + form + "\n\n\ndef use():\n    return helper()\n"
    assert reason(source) == "dynamic-scope", form


# ---------------------------------------------------------------------------
# The #695 re-check at 8fd7c1a2 (P-2, P-3): the ``builtins`` module reached as
# another module's attribute or a constant string (P-2a), as ``enum.bltns``
# (P-2b), a code object from the profiler (P-3a), and a function's live
# locals through ``inspect`` helpers (P-3b; PEP 667). Each tree is the
# ruling's own and runtime-traced: Python calls ``len``, and 8fd7c1a2 proved
# ``a.py``'s ``helper``.

GEN14 = (
    "def gen():\n    def helper(*a):\n        return 'loc'\n"
    "    yield 1\n    yield helper('ab')\n\n"
)
CO14 = (
    "async def co():\n    def helper(*a):\n        return 'loc'\n"
    "    await A()\n    return helper('ab')\n\n"
    "class A:\n    def __await__(self):\n        yield 1\n\n"
)
AG14 = (
    "async def ag():\n    def helper(*a):\n        return 'loc'\n"
    "    yield 1\n    yield helper('ab')\n\n"
)
STEP_AG14 = "try:\n    g.asend(None).send(None)\nexcept StopIteration:\n    pass\n"
STEP_CO14 = "try:\n    k.send(None)\nexcept StopIteration:\n    pass\n"
ARGV14 = (
    "import inspect\ndef run():\n    def helper(*a):\n        return 'loc'\n"
    "    {line}\n    return helper('ab')\n\nrun()\n"
)
# A nested ``helper`` elsewhere keeps a function-local proof's off-mode edge
# ambiguous.
OTHER14 = "def other():\n    def helper(*a):\n        return 3\n    return helper\n"

FOLD14_695: dict[str, tuple[str, str]] = {
    "q34_inspect_builtins_update": (
        "P-2a",
        "import inspect\n"
        + LATE13
        + "D = dict(helper=len)\ninspect.builtins.__dict__.update(D)\nrun()\n"
        + DEF13,
    ),
    "q34_site_builtins_ior": (
        "P-2a",
        "import site\n"
        + LATE13
        + "b = site.builtins.__dict__\nb |= {'helper': len}\nrun()\n"
        + DEF13,
    ),
    "q34_mock_patch_builtins": (
        "P-2a",
        "from unittest import mock\n"
        + LATE13
        + "mock.patch('builtins.helper', len, create=True).start()\nrun()\n"
        + DEF13,
    ),
    "q34_mock_patch_dict_builtins": (
        "P-2a",
        "from unittest import mock\n"
        + LATE13
        + "D = dict(helper=len)\nmock.patch.dict('builtins.__dict__', D).start()\n"
        "run()\n" + DEF13,
    ),
    "q34_pydoc_locate_builtins": (
        "P-2a",
        "import pydoc\n"
        + LATE13
        + "D = dict(helper=len)\npydoc.locate('builtins').__dict__.update(D)\n"
        "run()\n" + DEF13,
    ),
    "q34_resolve_name_builtins": (
        "P-2a",
        "import pkgutil\n"
        + LATE13
        + "D = dict(helper=len)\npkgutil.resolve_name('builtins').__dict__.update(D)\n"
        "run()\n" + DEF13,
    ),
    "q34_enum_bltns_update": (
        "P-2b",
        "import enum\n"
        + LATE13
        + "D = dict(helper=len)\nenum.bltns.__dict__.update(D)\nrun()\n"
        + DEF13,
    ),
    "q34_from_enum_bltns": (
        "P-2b",
        "from enum import bltns\n"
        + LATE13
        + "D = dict(helper=len)\nbltns.__dict__.update(D)\nrun()\n"
        + DEF13,
    ),
    "q34_cprofile_getstats_code": (
        "P-3a",
        G13 + "import cProfile\np = cProfile.Profile()\np.enable()\nrun()\n"
        "p.disable()\nc = [e.code for e in p.getstats() "
        "if 'code object run' in repr(e.code)][0]\n"
        "type(run)(c, {'helper': len})()\n",
    ),
    "g35_genlocals_update": (
        "P-3b",
        "import inspect\n" + GEN14 + "g = gen()\nnext(g)\nD = dict(helper=len)\n"
        "inspect.getgeneratorlocals(g).update(D)\nnext(g)\n",
    ),
    "g35_genlocals_ior": (
        "P-3b",
        "import inspect\n" + GEN14 + "g = gen()\nnext(g)\n"
        "L = inspect.getgeneratorlocals(g)\nL |= {'helper': len}\nnext(g)\n",
    ),
    "g35_genlocals_setitem": (
        "P-3b",
        "import inspect\n" + GEN14 + "g = gen()\nnext(g)\n"
        "inspect.getgeneratorlocals(g)['helper'] = len\nnext(g)\n",
    ),
    "g35_corolocals_update": (
        "P-3b",
        "import inspect\n" + CO14 + "k = co()\nk.send(None)\nD = dict(helper=len)\n"
        "inspect.getcoroutinelocals(k).update(D)\n" + STEP_CO14,
    ),
    "g35_asyncgenlocals_update": (
        "P-3b",
        "import inspect\n" + AG14 + "g = ag()\n" + STEP_AG14 + "D = dict(helper=len)\n"
        "inspect.getasyncgenlocals(g).update(D)\n" + STEP_AG14,
    ),
    "g35_argvalues_update": (
        "P-3b",
        "import inspect\ndef run():\n    def helper(*a):\n        return 'loc'\n"
        "    D = dict(helper=len)\n"
        "    inspect.getargvalues(inspect.currentframe()).locals.update(D)\n"
        "    return helper('ab')\n\nrun()\n",
    ),
}

# One control per tree: the same shape without the builtins module, the
# code-object source or the live-locals helper still resolves.
FOLD14_CONTROLS = {
    "q34_inspect_builtins_update": "import inspect\n"
    + LATE13
    + "D = dict(helper=len)\nx = inspect.signature\n"
    + DEF13
    + "run()\n",
    "q34_site_builtins_ior": "import site\n"
    + LATE13
    + "x = site.getsitepackages\nb = {}\nb |= {'other': len}\n"
    + DEF13
    + "run()\n",
    "q34_mock_patch_builtins": "from unittest import mock\n"
    + LATE13
    + "mock.patch('os.getcwd', len).start()\n"
    + DEF13
    + "run()\n",
    "q34_mock_patch_dict_builtins": "from unittest import mock\n"
    + LATE13
    + "D = dict(helper=len)\nmock.patch.dict('os.environ', D).start()\n"
    + DEF13
    + "run()\n",
    # Since fold 21 (E-20) any mention of ``pydoc.locate`` or
    # ``resolve_name`` fails closed, so these controls use another attribute.
    "q34_pydoc_locate_builtins": "import pydoc\n"
    + LATE13
    + "D = dict(helper=len)\nx = pydoc.render_doc\n"
    + DEF13
    + "run()\n",
    "q34_resolve_name_builtins": "import pkgutil\n" + LATE13 + "D = dict(helper=len)\n"
    "x = pkgutil.iter_modules\n" + DEF13 + "run()\n",
    "q34_enum_bltns_update": "import enum\n"
    + LATE13
    + "D = dict(helper=len)\nx = enum.Enum\n"
    + DEF13
    + "run()\n",
    "q34_from_enum_bltns": "from enum import Enum\n"
    + LATE13
    + "D = dict(helper=len)\nx = Enum\n"
    + DEF13
    + "run()\n",
    "q34_cprofile_getstats_code": G13
    + "import cProfile\np = cProfile.Profile()\np.enable()\nrun()\n"
    "p.disable()\np.print_stats()\n",
    "g35_genlocals_update": "import inspect\n"
    + GEN14
    + "g = gen()\nnext(g)\ns = inspect.getgeneratorstate(g)\nnext(g)\n",
    "g35_genlocals_ior": "import inspect\n"
    + GEN14
    + "g = gen()\nnext(g)\nL = {}\nL |= {'helper': len}\nnext(g)\n",
    "g35_genlocals_setitem": "import inspect\n"
    + GEN14
    + "g = gen()\nnext(g)\nL = {}\nL['helper'] = len\nnext(g)\n",
    "g35_corolocals_update": "import inspect\n"
    + CO14
    + "k = co()\nk.send(None)\ns = inspect.getcoroutinestate(k)\n"
    + STEP_CO14,
    "g35_asyncgenlocals_update": "import inspect\n"
    + AG14
    + "g = ag()\n"
    + STEP_AG14
    + "s = inspect.getasyncgenstate(g)\n"
    + STEP_AG14,
    "g35_argvalues_update": ARGV14.format(line="n = inspect.currentframe().f_lineno"),
}


def _other14(case: str, source: str) -> str:
    """``b.py`` for a tree: decoys for module-level proofs, a nested
    ``helper`` for the function-local (P-3b) ones."""
    return OTHER14 if case.startswith("g35_") else _decoys(source)


@pytest.mark.parametrize("case", sorted(FOLD14_695))
def test_fold14_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, source = FOLD14_695[case]
    root = _tree(tmp_path, {"a.py": source, "b.py": _other14(case, source)})
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == "a.py"]
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    assert _in_definitions(on, "a.py") == _in_definitions(off, "a.py")


def test_fold14_controls_pair_with_the_trees() -> None:
    assert set(FOLD14_CONTROLS) == set(FOLD14_695)


# Controls that keep a stdlib string-code helper (an import of ``cProfile``,
# ``pdb`` or ``bdb``, or ``get_type_hints``) after dropping the reflective
# name their fold tested: the helper alone fails closed since
# treesitter-chunker#699 S2 (plan PY-1, PY-2), so the edge stays as off.
# ``a38_singledispatch_late`` keeps ``functools.singledispatch``, an
# annotation evaluator since R-699-3 (BLOCKING 4).
S2_FLIPPED_CONTROLS = frozenset(
    {
        "q34_cprofile_getstats_code",
        "a37_typing_hints_late",
        "p38_pdb_curframe_locals",
        "t38_bdb_code_linenos",
        "a38_singledispatch_late",
    }
)


@pytest.mark.parametrize("case", sorted(FOLD14_CONTROLS))
def test_fold14_controls_still_resolve(tmp_path: Path, case: str) -> None:
    source = FOLD14_CONTROLS[case]
    other = OTHER14 if case.startswith("g35_") else OTHER
    root = _tree(tmp_path, {"a.py": source, "b.py": other})
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    if case in S2_FLIPPED_CONTROLS:
        assert _helper_edge(on) == _helper_edge(off), case
        return
    on_edge = _helper_edge(on)
    assert on_edge["resolution"] == "resolved", case
    assert on_edge["provenance"]["call_rules"] == ["t1.lexical"]
    (target,) = on_edge["candidates"]
    assert on["symbol_lookup"][target]["file"] == "a.py"


def test_getargvalues_alone_fails_closed() -> None:
    """Reading ``getargvalues(frame).args`` is harmless, but the name alone
    triggers: the one correct resolution fold 14 gives up (``g35_argvalues_ctrl``)."""
    source = ARGV14.format(line="n = inspect.getargvalues(inspect.currentframe()).args")
    assert reason(source) == "dynamic-scope"


# ---------------------------------------------------------------------------
# The #695 re-check at 14e8f044 (Q-2, Q-3): a call in an annotation, which
# ``annotationlib`` evaluates under substitute globals for the ``FORWARDREF``
# and ``STRING`` formats (Q-2), and reflective routes a name closes (Q-3).
# Each tree is the ruling's own and runtime-traced: 14e8f044 proved
# ``a.py``'s ``helper``, and Python called a stand-in or ``len`` instead.

DEF15 = "def helper(*a):\n    return 'mod'\n"
USER_FN15 = (
    "\ndef run(fmt=1, _n=[0]):\n    _n[0] += 1\n    if _n[0] == 1:\n"
    "        raise NotImplementedError\n    if _n[0] == 2:\n        raise ValueError\n"
    "    return helper('ab')\n\n"
)
TRY15 = "try:\n    {call}\nexcept Exception:\n    pass\n"

FOLD15_695: dict[str, tuple[str, str]] = {
    "a37_dataclass_late": (
        "Q-2",
        "from dataclasses import dataclass\n\n@dataclass\nclass C:\n"
        "    x: helper('ab')\n\n" + DEF15,
    ),
    "a37_class_fwdref_late": (
        "Q-2",
        "import annotationlib\n\nclass C:\n    x: helper('ab')\n\n"
        "annotationlib.get_annotations(C, format=annotationlib.Format.FORWARDREF)\n"
        + DEF15,
    ),
    "a37_func_fwdref_late": (
        "Q-2",
        "import annotationlib\n\ndef g(x: helper('ab')):\n    pass\n\n"
        "annotationlib.get_annotations(g, format=annotationlib.Format.FORWARDREF)\n"
        + DEF15,
    ),
    "a38_return_annot_late": (
        "Q-2",
        "import annotationlib\n\ndef g() -> helper('ab'):\n    pass\n\n"
        "annotationlib.get_annotations(g, format=annotationlib.Format.FORWARDREF)\n"
        + DEF15,
    ),
    "a37_inspect_signature_late": (
        "Q-2",
        "import inspect\n\ndef g(x: helper('ab')):\n    pass\n\n"
        "inspect.signature(g, annotation_format=inspect.Format.FORWARDREF)\n" + DEF15,
    ),
    "a37_typing_hints_late": (
        "Q-2",
        "import typing, annotationlib\n\nclass C:\n    x: helper('ab')\n\n"
        + TRY15.format(
            call="typing.get_type_hints(C, format=annotationlib.Format.FORWARDREF)"
        )
        + DEF15,
    ),
    "a38_singledispatch_late": (
        "Q-2",
        "import functools\n\n@functools.singledispatch\ndef f(x):\n    pass\n\n"
        "@f.register\ndef _(x: helper('ab')):\n    pass\n\n" + DEF15,
    ),
    "a37_func_string_early": (
        "Q-2 (mixed)",
        DEF15 + "\nimport annotationlib\n\ndef g(x: helper('ab')):\n    pass\n\n"
        "annotationlib.get_annotations(g, format=annotationlib.Format.STRING)\n",
    ),
    "a37_call_annotate_user_fn": (
        "Q-3",
        DEF15
        + USER_FN15
        + "import annotationlib\n"
        + TRY15.format(
            call="annotationlib.call_annotate_function(run, "
            "annotationlib.Format.STRING)"
        ),
    ),
    "a38_call_evaluate_user_fn": (
        "Q-3",
        DEF15
        + USER_FN15
        + "from annotationlib import call_evaluate_function as cef, Format\n"
        + TRY15.format(call="cef(run, Format.STRING)"),
    ),
    "a37_annotate_attr_user_fn": (
        "Q-3",
        DEF15
        + USER_FN15
        + "import annotationlib\nclass K:\n    pass\nK.__annotate__ = run\n"
        + TRY15.format(
            call="annotationlib.get_annotations(K, format=annotationlib.Format.STRING)"
        ),
    ),
    "a38_class_body_annotate": (
        "Q-3",
        DEF15
        + USER_FN15
        + "import annotationlib\nclass K:\n    __annotate__ = run\n"
        + TRY15.format(
            call="annotationlib.get_annotations(K, format=annotationlib.Format.STRING)"
        ),
    ),
    "t38_traceback_framesummary_code": (
        "Q-3",
        DEF15 + "\nimport traceback\nS = []\ndef run():\n"
        "    S.append(traceback.extract_stack(limit=1)[0])\n    return helper('ab')\n\n"
        "run()\ntype(run)(S[0]._code, {'helper': len, 'S': [], "
        "'traceback': traceback})()\n",
    ),
    "t38_bdb_code_linenos": (
        "Q-3",
        DEF15 + "\nimport bdb, inspect\nB = bdb.Bdb()\ndef run():\n"
        "    B._lineno_in_frame(10**6, inspect.currentframe())\n"
        "    return helper('ab')\n\nrun()\ncode = next(iter(B.code_linenos))\n"
        "type(run)(code, {'helper': len, 'B': B, 'inspect': inspect})()\n",
    ),
    "p38_pdb_curframe_locals": (
        "Q-3",
        "import pdb, inspect, warnings\nwarnings.simplefilter('ignore')\ndef run():\n"
        "    def helper(*a):\n        return 'loc'\n    p = pdb.Pdb()\n"
        "    p.curframe = inspect.currentframe()\n"
        "    p.curframe_locals['helper'] = len\n    return helper('ab')\n\nrun()\n",
    ),
}

# One control per tree: the call moved from the annotation into a value
# position (Q-2), or the reflective name left out (Q-3), still resolves.
_Q2_MOVES = (
    ("    x: helper('ab')\n", "    x: int = helper('ab')\n"),
    ("def g(x: helper('ab')):", "def g(x=helper('ab')):"),
    ("def g() -> helper('ab'):\n    pass", "def g() -> int:\n    return helper('ab')"),
    ("def _(x: helper('ab')):", "def _(x: int = helper('ab')):"),
)
_Q3_DROPS = {
    "a37_call_annotate_user_fn": (
        "annotationlib.call_annotate_function(run, annotationlib.Format.STRING)",
        "annotationlib.get_annotations(run)",
    ),
    "a38_call_evaluate_user_fn": (
        "call_evaluate_function as cef",
        "get_annotations as cef",
    ),
    "a37_annotate_attr_user_fn": ("K.__annotate__ = run", "K.attr = run"),
    "a38_class_body_annotate": ("    __annotate__ = run", "    attr = run"),
    "t38_traceback_framesummary_code": (
        "type(run)(S[0]._code, {'helper': len, 'S': [], 'traceback': traceback})()",
        "n = S[0].lineno",
    ),
    "t38_bdb_code_linenos": (
        "code = next(iter(B.code_linenos))\n"
        "type(run)(code, {'helper': len, 'B': B, 'inspect': inspect})()\n",
        "",
    ),
    "p38_pdb_curframe_locals": ("    p.curframe_locals['helper'] = len\n", ""),
}


def _fold15_control(case: str) -> str:
    _, source = FOLD15_695[case]
    if case in _Q3_DROPS:
        old, new = _Q3_DROPS[case]
        assert old in source, case
        return source.replace(old, new)
    for old, new in _Q2_MOVES:
        if old in source:
            return source.replace(old, new)
    raise AssertionError(case)


def _other15(case: str, source: str) -> str:
    return OTHER14 if case.startswith("p38_") else _decoys(source)


@pytest.mark.parametrize("case", sorted(FOLD15_695))
def test_fold15_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, source = FOLD15_695[case]
    root = _tree(tmp_path, {"a.py": source, "b.py": _other15(case, source)})
    off, on = _off_on(root)
    off_calls = [e for e in off["relationships"] if e["file"] == "a.py"]
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    assert _in_definitions(on, "a.py") == _in_definitions(off, "a.py")


@pytest.mark.parametrize("case", sorted(FOLD15_695))
def test_fold15_controls_still_resolve(tmp_path: Path, case: str) -> None:
    source = _fold15_control(case)
    other = OTHER14 if case.startswith("p38_") else OTHER
    root = _tree(tmp_path, {"a.py": source, "b.py": other})
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    if case in S2_FLIPPED_CONTROLS:
        assert _helper_edge(on) == _helper_edge(off), case
        return
    on_edge = _helper_edge(on)
    assert on_edge["resolution"] == "resolved", case
    assert on_edge["provenance"]["call_rules"] == ["t1.lexical"]
    (target,) = on_edge["candidates"]
    assert on["symbol_lookup"][target]["file"] == "a.py"


@pytest.mark.parametrize(
    "annotation",
    [
        "def f(x: helper()):\n    pass",
        "def f(x: helper() = 1):\n    pass",
        "def f(*x: helper()):\n    pass",
        "def f() -> helper():\n    pass",
        "x: helper()",
        "x: helper() = 1",
        "class K:\n    x: helper()",
        "def f():\n    x: helper() = 1",
        "def f(x: list[helper()]):\n    pass",
        # A correct resolution given up: ``helper`` is defined first, and a
        # ``VALUE``-format evaluation would call it (``a37_dataclass_early_ctrl``).
        "from dataclasses import dataclass\n@dataclass\nclass C:\n    x: helper()",
    ],
)
def test_annotations_prove_nothing(annotation: str) -> None:
    """``annotationlib`` evaluates annotation scopes under substitute globals
    for ``FORWARDREF``/``STRING`` (PEP 649/749), so a name in any annotation
    proves nothing (#695 Q-2)."""
    assert reason(HELPER + annotation + "\n") == "dynamic-scope", annotation


@pytest.mark.parametrize(
    "form",
    [
        "def f(x=helper()):\n    pass",
        "x: int = helper()",
        "def f() -> int:\n    return helper()",
        "class K:\n    x: int = helper()",
    ],
)
def test_values_next_to_annotations_still_resolve(form: str) -> None:
    assert proof_text(HELPER + form + "\n") == PROOF, form


# ---------------------------------------------------------------------------
# The #695 re-check at a6734480 (S-2, S-3): a class-body ``type`` value reads
# the live class namespace through ``__classdict__`` (PEP 695), so a later
# class write whose attribute name is not a literal at the write site
# rebinds it (S-2); ``__annotate_func__`` is the class-dict key behind
# ``type.__annotate__`` (S-3). Each tree is the ruling's own and
# runtime-traced: a6734480 proved ``a.py``'s ``helper``, and Python called
# ``len`` or a stand-in instead.

DEF16 = "def helper(*a):\n    return int\n"
ALIAS16 = "\nclass K:\n    type X = helper('ab')\n\n"
RUN16 = (
    "def run(fmt=1, _n=[0]):\n    _n[0] += 1\n    if _n[0] == 1:\n"
    "        raise NotImplementedError\n    if _n[0] == 2:\n        raise ValueError\n"
    "    return helper('ab')\n\n"
)
STRING16 = (
    "try:\n    annotationlib.get_annotations(K, format=annotationlib.Format.STRING)\n"
    "except Exception:\n    pass\n"
)

FOLD16_695: dict[str, tuple[str, str]] = {
    "ca40_var_name": (
        "S-2",
        DEF16 + ALIAS16 + "n = 'helper'\nsetattr(K, n, len)\nv = K.X.__value__\n",
    ),
    "ca40_star_args": (
        "S-2",
        DEF16 + ALIAS16 + "setattr(K, *('helper', len))\nv = K.X.__value__\n",
    ),
    "ca40_type_setattr_star": (
        "S-2",
        DEF16 + ALIAS16 + "type.__setattr__(K, *['helper', len])\nv = K.X.__value__\n",
    ),
    "ca40_kw_dict_items": (
        "S-2",
        DEF16
        + ALIAS16
        + "for k, f in dict(helper=len).items():\n    setattr(K, k, f)\n"
        "v = K.X.__value__\n",
    ),
    "ca40_func_param_name": (
        "S-2",
        DEF16 + ALIAS16 + "def put(cls, name, f):\n    setattr(cls, name, f)\n\n"
        "put(K, 'helper', len)\nv = K.X.__value__\n",
    ),
    "ca40_instance_class": (
        "S-2",
        DEF16
        + ALIAS16
        + "n = 'helper'\nsetattr(type(K()), n, len)\nv = K.X.__value__\n",
    ),
    "ca40_set_name": (
        "S-2",
        DEF16 + "\nclass D:\n    def __set_name__(self, owner, name):\n"
        "        setattr(owner, name[:-1], len)\n\n"
        "class K:\n    type X = helper('ab')\n    helperx = D()\n\nv = K.X.__value__\n",
    ),
    "ca40_generic_alias": (
        "S-2",
        DEF16 + "\nclass K:\n    type X[T] = helper('ab')\n\n"
        "n = 'helper'\nsetattr(K, n, len)\nv = K.X.__value__\n",
    ),
    "ca40_nested_class": (
        "S-2",
        DEF16 + "\nclass O:\n    class K:\n        type X = helper('ab')\n\n"
        "n = 'helper'\nsetattr(O.K, n, len)\nv = O.K.X.__value__\n",
    ),
    "ca40_generic_class": (
        "S-2",
        DEF16 + "\nclass K[T]:\n    type X = helper('ab')\n\n"
        "n = 'helper'\nsetattr(K, n, len)\nv = K.X.__value__\n",
    ),
    "ca40_in_function": (
        "S-2",
        DEF16 + "\ndef run():\n    class K:\n        type X = helper('ab')\n"
        "    n = 'helper'\n    setattr(K, n, len)\n    return K.X.__value__\n\nrun()\n",
    ),
    "ta39_alias_class_dict_update": (
        "S-2",
        DEF16 + ALIAS16 + "for name, f in [('helper', len)]:\n    setattr(K, name, f)\n"
        "v = K.X.__value__\n",
    ),
    "af39_class_body_annotate_func": (
        "S-3",
        DEF16
        + "\n"
        + RUN16
        + "import annotationlib\nclass K:\n    __annotate_func__ = run\n"
        + STRING16,
    ),
    "af39_attr_annotate_func": (
        "S-3",
        DEF16
        + "\n"
        + RUN16
        + "import annotationlib\nclass K:\n    pass\nK.__annotate_func__ = run\n"
        + STRING16,
    ),
    "af39_type3_annotate_func": (
        "S-3",
        DEF16
        + "\n"
        + RUN16
        + "import annotationlib\nK = type('K', (), {'__annotate_func__': run})\n"
        + STRING16,
    ),
    "af39_namedtuple_annotate_func": (
        "S-3",
        DEF16
        + "\n"
        + RUN16
        + "from typing import NamedTuple\ntry:\n    class P(NamedTuple):\n"
        "        __annotate_func__ = run\nexcept Exception:\n    pass\n",
    ),
}

# One control per tree: for S-2 the same write with the call in a method
# body, which a later class write cannot reach (``ca40_method_body_ctrl``);
# for S-3 the ``__annotate_func__`` install renamed (``af39_ctrl``).
_FOLD16_EDITS = {
    "ca40_generic_alias": ("    type X[T] = helper('ab')\n", None),
    "ca40_nested_class": (
        "        type X = helper('ab')\n",
        "        def m(self):\n            return helper('ab')\n",
    ),
    "ca40_in_function": (
        "        type X = helper('ab')\n",
        "        def m(self):\n            return helper('ab')\n",
    ),
    "af39_class_body_annotate_func": (
        "    __annotate_func__ = run\n",
        "    attr = run\n",
    ),
    "af39_attr_annotate_func": ("K.__annotate_func__ = run\n", "K.attr = run\n"),
    "af39_type3_annotate_func": ("{'__annotate_func__': run}", "{'attr': run}"),
    "af39_namedtuple_annotate_func": (
        "        __annotate_func__ = run\n",
        "        attr = run\n",
    ),
}
_S2_METHOD = "    def m(self):\n        return helper('ab')\n"


def _fold16_control(case: str) -> str:
    _, source = FOLD16_695[case]
    old, new = _FOLD16_EDITS.get(case, ("    type X = helper('ab')\n", None))
    assert old in source, case
    source = source.replace(old, _S2_METHOD if new is None else new)
    # Since fold 18 a literal ``*`` splat's constants are recorded like plain
    # arguments (``setattr(K, *('helper', len))`` writes ``helper`` of any
    # receiver), so these controls write another name.
    return source.replace("*('helper', len)", "*('other', len)").replace(
        "*['helper', len]", "*['other', len]"
    )


@pytest.mark.parametrize("case", sorted(FOLD16_695))
def test_fold16_695_cases_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    _, source = FOLD16_695[case]
    root = _tree(tmp_path, {"a.py": source, "b.py": _decoys(source)})
    off, on = _off_on(root)
    # Only the ``helper`` edge: ``ca40_set_name``'s local class ``D`` resolves
    # correctly against its decoy.
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    assert _helper_edge(on) == _helper_edge(off), case


# Since fold 19 (W-1) a writer with a computed name fails closed on any
# receiver, so these S-2 controls, which keep the tree's computed write, fail
# closed too; the rest still resolve.
FOLD16_COMPUTED_CONTROLS = frozenset(
    {
        "ca40_func_param_name",
        "ca40_generic_alias",
        "ca40_generic_class",
        "ca40_in_function",
        "ca40_instance_class",
        "ca40_kw_dict_items",
        "ca40_nested_class",
        "ca40_set_name",
        "ca40_var_name",
        "ta39_alias_class_dict_update",
    }
)


@pytest.mark.parametrize("case", sorted(FOLD16_COMPUTED_CONTROLS))
def test_fold16_computed_write_controls_fail_closed(tmp_path: Path, case: str) -> None:
    root = _tree(tmp_path, {"a.py": _fold16_control(case), "b.py": OTHER})
    off, on = _off_on(root)
    assert _helper_edge(on) == _helper_edge(off), case


@pytest.mark.parametrize("case", sorted(set(FOLD16_695) - FOLD16_COMPUTED_CONTROLS))
def test_fold16_controls_still_resolve(tmp_path: Path, case: str) -> None:
    source = _fold16_control(case)
    assert "type X" not in source and "__annotate_func__" not in source, case
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    assert _helper_edge(off)["resolution"] == "ambiguous", case
    on_edge = _helper_edge(on)
    assert on_edge["resolution"] == "resolved", case
    assert on_edge["provenance"]["call_rules"] == ["t1.lexical"]
    (target,) = on_edge["candidates"]
    assert on["symbol_lookup"][target]["file"] == "a.py"


@pytest.mark.parametrize(
    "form",
    [
        "class K:\n    type X = helper()",
        "class K:\n    type X[T] = helper()",
        "class K[T]:\n    type X = helper()",
        "class K:\n    type X = list[helper()]",
        "def f():\n    type X = helper()\n    return X",
        # Correct resolutions given up (no later write): ``ta39_alias_class_ctrl``,
        # ``ca40_ctrl_no_write`` and ``ta39_alias_func_closure_ctrl``.
        "class K:\n    type X = helper('ab')\n\nv = K.X.__value__",
        "def outer():\n    type X = helper('ab')\n    return X.__value__",
    ],
)
def test_type_statement_values_prove_nothing(form: str) -> None:
    """A ``type`` value is evaluated lazily (PEP 695); in a class body it
    reads the live class namespace (#695 S-2), so it proves nothing."""
    assert reason(HELPER + form + "\n") == "dynamic-scope", form


# ---------------------------------------------------------------------------
# Codex 4656123247 (fold 17): callees and receivers are classified after
# unwrapping parentheses. ``(setattr)(mod, 'helper', replacement)`` writes
# ``helper`` of a module handed over as ``mod``; Python then calls
# ``replacement`` from ``run``, and the analyzer must not prove ``helper``.

CODEX_4656123247 = (
    "def helper():\n    return 1\n\n\n"
    "def replacement():\n    return 2\n\n\n"
    "def run(mod):\n    {stmt}\n    return helper()\n"
)

# Each fails without the fix (the writer or module-getter check skipped a
# parenthesized callee or argument).
FOLD17_PARENTHESIZED = {
    # The Codex repro and its nested and commented forms (``_setattr_call``,
    # bare callee).
    "codex": "(setattr)(mod, 'helper', replacement)",
    "nested": "((setattr))(mod, 'helper', replacement)",
    "comment": "(setattr  # write\n    )(mod, 'helper', replacement)",
    "delattr": "(delattr)(mod, 'helper')",
    # ``_setattr_call``, an attribute callee in parentheses.
    "method": "(mod.__setattr__)('helper', replacement)",
    "object-setattr": "(object.__setattr__)(mod, 'helper', replacement)",
    "dict-update": "(mod.__dict__.update)({'helper': replacement})",
    "dict-update-keyword": "(mod.__dict__.update)(helper=replacement)",
    "dict-setitem": "(mod.__dict__.__setitem__)('helper', replacement)",
    "getattr-dict-update": "(getattr(mod, '__dict__').update)({'helper': replacement})",
    # ``_setattr_call``, a parenthesized argument.
    "dict-argument": "mod.__dict__.update(({'helper': replacement}))",
    "splat-argument": "mod.__dict__.update(**({'helper': replacement}))",
    # ``_module_by_name``, a parenthesized getter callee.
    "modules-get": "m = (mod.modules.get)(__name__)\n    m.__dict__.update(D)",
    "modules-getitem": "(mod.modules.__getitem__)(__name__).__dict__.update(D)",
}


@pytest.mark.parametrize("case", sorted(FOLD17_PARENTHESIZED))
def test_fold17_695_parenthesized_callees_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = CODEX_4656123247.format(stmt=FOLD17_PARENTHESIZED[case])
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    edge = _helper_edge(off)
    assert edge["resolution"] == "ambiguous", case
    assert _helper_edge(on) == edge, case


@pytest.mark.parametrize(
    "stmt",
    [
        # Mixed forms whose receiver alone is parenthesized: the callee is an
        # attribute already, or an identifier rule sees the name anywhere.
        "(mod).__setattr__('helper', replacement)",
        "(getattr(mod, '__dict__')).update({'helper': replacement})",
        "(vars(mod).update)({'helper': replacement})",
        "(mod).helper = replacement",
        "((mod.helper)) = replacement",
        "setattr(mod, ('helper'), replacement)",
        "(globals)()['helper'] = replacement",
        "(exec)('helper = replacement')",
        "import sys\n    (sys).modules[__name__].helper = replacement",
    ],
)
def test_parenthesized_receivers_already_fail_closed(stmt: str) -> None:
    result = outcome(CODEX_4656123247.format(stmt=stmt), "helper")
    assert result["outcome"] == "none", (stmt, result)


@pytest.mark.parametrize(
    "stmt",
    [
        # A write of another name proves nothing. (A trailing-comma tuple,
        # ``(setattr,)``, is not a parenthesized callee; since fold 18 the
        # tuple element hands ``setattr`` on and fails closed.)
        "(setattr)(mod, 'other', replacement)",
        "(mod.__dict__.update)({'other': replacement})",
    ],
)
def test_parenthesized_callee_controls_still_resolve(stmt: str) -> None:
    source = CODEX_4656123247.format(stmt=stmt)
    assert proof_text(source) == ["def helper():\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 18 (executive ruling on the fold-17 alias question): a writer handed
# on, a namespace mutator taken off its receiver, a computed write through a
# namespace dict, the ``operator`` writers and ``|=`` all use only spelled
# names and ordinary binding and call semantics, so each blocks. ``run(mod)``
# writes ``helper`` of the module handed over as ``mod``; Python then calls
# ``replacement``, and the analyzer must not prove ``helper``.

FOLD18_ALIASES = {
    # Rule 1: a writer anywhere but as the callee of a direct call.
    "r1-assign": "w = setattr\n    w(mod, 'helper', replacement)",
    "r1-walrus": "(w := setattr)(mod, 'helper', replacement)",
    "r1-conditional": "(setattr if mod else delattr)(mod, 'helper', replacement)",
    "r1-list-index": "[setattr][0](mod, 'helper', replacement)",
    "r1-tuple": "(setattr,)[0](mod, 'helper', replacement)",
    "r1-partial": "import functools\n    functools.partial(setattr, mod)('helper', replacement)",
    "r1-map": "list(map(setattr, [mod], ['helper'], [replacement]))",
    "r1-default": "def g(s=setattr):\n        return s\n    g()(mod, 'helper', replacement)",
    "r1-object-setattr": "f = object.__setattr__\n    f(mod, 'helper', replacement)",
    "r1-bound-setattr": "f = mod.__setattr__\n    f('helper', replacement)",
    "r1-delattr": "d = delattr\n    d(mod, 'helper')",
    "r1-string": "getattr(mod, '__setattr__')('helper', replacement)",
    # Literal ``*`` splats in a writer call (the constants are recorded).
    "splat": "setattr(mod, *('helper', replacement))",
    # Rule 2: a namespace mutator taken off its receiver.
    "r2-update": "u = mod.__dict__.update\n    u({'helper': replacement})",
    "r2-getattr-dict": "u = getattr(mod, '__dict__').update\n    u(helper=replacement)",
    "r2-setitem": "s = (mod.__dict__).__setitem__\n    s('helper', replacement)",
    "r2-setdefault": "s = mod.__dict__.setdefault\n    s('helper', replacement)",
    "r2-ior": "i = mod.__dict__.__ior__\n    i({'helper': replacement})",
    "r2-alias-receiver": "d = mod.__dict__\n    u = d.update\n    u({'helper': replacement})",
    # Computed writes through a namespace dict.
    "ns-update-mapping": "D = dict(helper=replacement)\n    mod.__dict__.update(D)",
    "ns-alias-update": "d = mod.__dict__\n    d.update(dict(helper=replacement))",
    "ns-computed-key": "k = 'helper'\n    mod.__dict__[k] = replacement",
    "ns-setdefault-key": "k = 'helper'\n    getattr(mod, '__dict__').setdefault(k, replacement)",
    # Rule 3: ``operator`` writers.
    "r3-setitem": "import operator\n    operator.setitem(mod.__dict__, 'helper', replacement)",
    "r3-from-import": "from operator import setitem as put\n"
    "    put(mod.__dict__, 'helper', replacement)",
    "r3-computed-key": "import operator\n    k = 'helper'\n"
    "    operator.setitem(mod.__dict__, k, replacement)",
    "r3-ior": "import operator\n    operator.ior(mod.__dict__, {'helper': replacement})",
    "r3-ior-computed": "import operator\n"
    "    operator.ior(mod.__dict__, dict(helper=replacement))",
    "r3-handed-on": "import operator, functools\n"
    "    functools.partial(operator.setitem, mod.__dict__)('helper', replacement)",
    # Rule 4: ``|=``.
    "r4-ior": "mod.__dict__ |= {'helper': replacement}",
    "r4-alias-ior": "d = mod.__dict__\n    d |= {'helper': replacement}",
    "r4-ior-computed": "mod.__dict__ |= dict(helper=replacement)",
}


@pytest.mark.parametrize("case", sorted(FOLD18_ALIASES))
def test_fold18_695_writer_aliases_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = CODEX_4656123247.format(stmt=FOLD18_ALIASES[case])
    root = _tree(tmp_path, {"a.py": source, "b.py": OTHER})
    off, on = _off_on(root)
    edge = _helper_edge(off)
    assert edge["resolution"] == "ambiguous", case
    assert _helper_edge(on) == edge, case


@pytest.mark.parametrize(
    "stmt",
    [
        # Rule 4: already caught before fold 18 (``vars`` is a trigger, a
        # constant subscript key is an attribute write).
        "vars(mod)['helper'] = replacement",
        "mod.__dict__['helper'] = replacement",
    ],
)
def test_namespace_subscript_writes_were_already_caught(stmt: str) -> None:
    result = outcome(CODEX_4656123247.format(stmt=stmt), "helper")
    assert result["outcome"] == "none", (stmt, result)


@pytest.mark.parametrize(
    "stmt",
    [
        # Mutator aliases and computed writes on ordinary receivers stay.
        "d = {}\n    u = d.update\n    u({'x': 1})",
        "cache = {}\n    p = cache.pop\n    p('helper', None)",
        "seen = {}\n    D = {}\n    seen.update(D)",
        "s = set()\n    s |= {1}",
        "k = 'x'\n    cache = {}\n    cache[k] = 1",
        # ``operator`` writers on an ordinary receiver, or handed on in a
        # file that names no namespace dict.
        "import operator\n    cache = {}\n    operator.setitem(cache, 'x', 1)",
        "import operator, functools\n    f = functools.partial(operator.setitem, {})",
        # Defining ``__setattr__`` and calling the writer directly with a
        # constant name (a computed name fails closed since fold 19, W-1).
        "class K:\n        def __setattr__(self, k, v):\n"
        "            super().__setattr__('x', v)",
        # A namespace dict read, and a literal write of another name (passing
        # it to a call escapes since fold 19, W-2).
        "n = mod.__dict__.get('x')\n    mod.__dict__.update({'other': replacement})",
    ],
)
def test_ordinary_mutator_aliases_still_resolve(stmt: str) -> None:
    source = CODEX_4656123247.format(stmt=stmt)
    assert proof_text(source) == ["def helper():\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 19 (the president's re-check at 1d6cbb17, U-3..U-5, and executive
# ruling E-19): computed writes are closed at the write site. B-1/W-4
# constant strings through comments, parentheses and constant f-strings;
# B-2 unbound mutators, mutators taken by name, conditional/boolean/tuple/
# match aliases; W-1 a writer with a computed name on any receiver; W-2 a
# namespace dict that escapes; W-3 ``unittest.mock`` patches with a computed
# target. The probe trees are the president's own (``mine/p44.py``..``p47.py``),
# each wrong at 1d6cbb17 under a runtime trace.

FOLD19_T = (
    "def helper(*a):\n    return 1\n\n\n"
    "def replacement(*a):\n    return 2\n\n\n"
    "def run(mod):\n    {stmt}\n    return helper()\n"
)
FOLD19_H = "def helper(*a):\n    return 1\n\n\ndef replacement(*a):\n    return 2\n\n\n"
FOLD19_R = "\n\ndef run():\n    return helper()\n"
FOLD19_DECOY = "def helper(*a):\n    return 3\n"

FOLD19_RUN = {
    "f17_comment_concat": "setattr(mod, 'hel'  # c\n        'per', replacement)",
    "f17_comment_plus": "setattr(mod, 'hel' + ('per'  # c\n        ), replacement)",
    "f18_attrgetter_update": "import operator\n    operator.attrgetter('__dict__.update')(mod)({'helper': replacement})",
    "f18_attrgetter_update_D": "import operator\n    D = dict(helper=replacement)\n    operator.attrgetter('__dict__.update')(mod)(D)",
    "f18_chainmap": "import collections\n    D = dict(helper=replacement)\n    collections.ChainMap(mod.__dict__).update(D)",
    "f18_chainmap_k": "import collections\n    k = 'helper'\n    collections.ChainMap(mod.__dict__)[k] = replacement",
    "f18_comprehension": "D = dict(helper=replacement)\n    [d.update(D) for d in [mod.__dict__]]",
    "f18_conditional_recv": "D = dict(helper=replacement)\n    (mod.__dict__ if mod else {}).update(D)",
    "f18_default_recv": "D = dict(helper=replacement)\n    def g(d=mod.__dict__):\n        d.update(D)\n    g()",
    "f18_dict_ior": "D = dict(helper=replacement)\n    dict.__ior__(mod.__dict__, D)",
    "f18_dict_or_eq_alias": "D = dict(helper=replacement)\n    x = [mod.__dict__]\n    x[0] |= D",
    "f18_dict_update": "D = dict(helper=replacement)\n    dict.update(mod.__dict__, D)",
    "f18_for_target": "D = dict(helper=replacement)\n    for d in [mod.__dict__]:\n        d.update(D)",
    "f18_getattr_update_D": "D = dict(helper=replacement)\n    getattr(mod.__dict__, 'update')(D)",
    "f18_inplace_or": "import operator\n    D = dict(helper=replacement)\n    operator.__ior__(mod.__dict__, D)",
    "f18_lambda_recv": "D = dict(helper=replacement)\n    (lambda d: d.update(D))(mod.__dict__)",
    "f18_list_elem": "D = dict(helper=replacement)\n    [mod.__dict__][0].update(D)",
    "f18_match_capture": "D = dict(helper=replacement)\n    match mod.__dict__:\n        case d:\n            d.update(D)",
    "f18_methodcaller_update": "import operator\n    operator.methodcaller('update', {'helper': replacement})(mod.__dict__)",
    "f18_methodcaller_update_ref": "import operator\n    D = {'helper': replacement}\n    operator.methodcaller('update', D)(mod.__dict__)",
    "f18_or_recv": "D = dict(helper=replacement)\n    (mod.__dict__ or {}).update(D)",
    "f18_setattr_computed": "n = 'helper'\n    setattr(mod, n, replacement)",
    "f18_splat_all_var": "t = (mod, 'helper', replacement)\n    setattr(*t)",
    "f18_splat_var": "t = ('helper', replacement)\n    setattr(mod, *t)",
    "f18_tuple_unpack": "D = dict(helper=replacement)\n    d, = (mod.__dict__,)\n    d.update(D)",
    "f18_tuple_unpack2": "D = dict(helper=replacement)\n    d, e = mod.__dict__, 0\n    d.update(D)",
    "f18_type_update": "D = dict(helper=replacement)\n    type(mod.__dict__).update(mod.__dict__, D)",
    "f18_with_as": "import contextlib\n    D = dict(helper=replacement)\n    with contextlib.nullcontext(mod.__dict__) as d:\n        d.update(D)",
    "al_cond_assign": "D = dict(helper=replacement)\n    d = mod.__dict__ if mod else {}\n    d.update(D)",
    "al_getattr_setattr_comment": "getattr(mod, '__set'  # c\n        'attr__')('helper', replacement)",
    "al_pkgdict_values": "D = dict(helper=replacement)\n    import collections\n    collections.ChainMap(mod.__dict__).maps[0].update(D)",
    "mp_patch_dict_handed": "from unittest import mock\n    mock.patch.dict(mod.__dict__, helper=replacement).start()",
    "mp_patch_dict_handed_D": "from unittest import mock\n    D = dict(helper=replacement)\n    mock.patch.dict(mod.__dict__, D).start()",
    "mp_patch_object_handed": "from unittest import mock\n    mock.patch.object(mod, 'helper', replacement).start()",
}
FOLD19_MODULE = {
    "acq_collections_sys_modules": "import collections\nm = collections._sys.modules[helper.__module__]\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_comment_globals": "g = getattr(helper, '__glo'  # c\n    'bals__')\nn = 'helper'\ng[n] = replacement\n",
    "acq_logging_resolve": "import logging.config\nm = logging.config._resolve(__name__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_mock_patch_dict": "from unittest import mock\nD = dict(helper=replacement)\nmock.patch.dict(__name__ + '.__dict__', D).start()\n",
    "acq_mock_patch_dict_lit": "from unittest import mock\nmock.patch.dict(__name__ + '.__dict__', {'helper': replacement}).start()\n",
    "acq_mock_patch_fstring": "from unittest import mock\nmock.patch(f'{__name__}.helper', replacement).start()\n",
    "acq_mock_patch_module_attr": "from unittest import mock\nmock.patch(helper.__module__ + '.' + 'helper', replacement).start()\n",
    "acq_mock_patch_name_concat": "from unittest import mock\nmock.patch(__name__ + '.helper', replacement).start()\n",
    "acq_mock_patch_object": "from unittest import mock\nimport pkgutil\nmock.patch.object(pkgutil.resolve_name(__name__), 'helper', replacement).start()\n",
    "acq_pickle_find_class": "import pickle, io\nm = pickle.Unpickler(io.BytesIO()).find_class('pkgutil', 'resolve_name')(__name__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_pydoc_locate_module": "import pydoc\nm = pydoc.locate(run.__module__) if 0 else pydoc.locate(helper.__module__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_pydoc_safeimport": "import pydoc\nm = pydoc.safeimport(__name__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_resolve_name_module": "import pkgutil\nm = pkgutil.resolve_name(helper.__module__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_resolve_name_name": "import pkgutil\nm = pkgutil.resolve_name(__name__)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "acq_spec_name": "import pkgutil\nm = pkgutil.resolve_name(__spec__.name)\nn = 'helper'\nsetattr(m, n, replacement)\n",
    "cs_concat_comment": "g = getattr(helper, '__glo'  # c\n    'bals__')\nn = 'helper'\ng[n] = replacement\n",
    "cs_concat_comment_paren": "g = getattr(helper, ('__glo'  # c\n    'bals__'))\nn = 'helper'\ng[n] = replacement\n",
    "cs_fstring_const_interp": "g = getattr(helper, f\"__glo{'bals'}__\")\nn = 'helper'\ng[n] = replacement\n",
    "cs_plus_paren_comment": "g = getattr(helper, '__glo' + ('bals__'  # c\n    ))\nn = 'helper'\ng[n] = replacement\n",
}
FOLD19_TREES = {
    "acq_pkg_getattr_rpartition": {
        "pkg/__init__.py": "",
        "pkg/a.py": "def helper(*a):\n    return 1\n\n\ndef replacement(*a):\n    return 2\n\n\nimport pkg\n\ndef run():\n    m = getattr(pkg, __name__.rpartition('.')[2])\n    n = 'helper'\n    setattr(m, n, replacement)\n    return helper()\n",
    },
    "acq_pkg_modname_module": {
        "pkg/__init__.py": "",
        "pkg/a.py": "def helper(*a):\n    return 1\n\n\ndef replacement(*a):\n    return 2\n\n\nimport pkg\n\ndef run():\n    m = getattr(pkg, helper.__module__.split('.')[-1])\n    n = 'helper'\n    setattr(m, n, replacement)\n    return helper()\n",
    },
    "acq_pkg_rel_parent": {
        "pkg/__init__.py": "",
        "pkg/a.py": "def helper(*a):\n    return 1\n\n\ndef replacement(*a):\n    return 2\n\n\nfrom . import __name__ as _x\nimport pkgutil\n\ndef run():\n    m = pkgutil.resolve_name(__package__ + ':' + helper.__module__.rpartition('.')[2])\n    n = 'helper'\n    setattr(m, n, replacement)\n    return helper()\n",
    },
    "pk_parent_dict_values": {
        "pkg/__init__.py": "",
        "pkg/a.py": "def helper(*a):\n    return 1\n\n\ndef replacement(*a):\n    return 2\n\n\nimport pkg\n\ndef run():\n    for m in list(pkg.__dict__.values()):\n        if getattr(m, '__file__', None) == __file__:\n            n = 'helper'\n            setattr(m, n, replacement)\n    return helper()\n",
    },
}


# One case per W rule beyond the probes (W-1 spellings, W-2 positions, W-3
# import forms), in ``run(mod)`` form.
FOLD19_RULES = {
    # B-2a: ``operator.__iadd__`` (and ``__ior__``) with a literal mapping
    # records its keys on any receiver.
    "b2a-iadd-any-receiver": "import operator\n"
    "    operator.__iadd__(mod, {'helper': replacement})",
    # B-2c: ``methodcaller`` with a mutator name in a file naming a
    # namespace dict, applied without passing the dict.
    "b2c-methodcaller": "x = mod.__dict__.get('x')\n    import operator\n"
    "    operator.methodcaller('update', dict(helper=replacement))(mod)",
    "w1-bound": "n = 'helper'\n    mod.__setattr__(n, replacement)",
    "w1-unbound": "n = 'helper'\n    object.__setattr__(mod, n, replacement)",
    "w1-delattr": "n = 'helper'\n    delattr(mod, n)",
    "w1-parenthesized": "n = 'helper'\n    (setattr)(mod, n, replacement)",
    "w2-return": "def g():\n        return mod.__dict__\n    g().update(dict(helper=replacement))",
    "w2-yield": "def g():\n        yield mod.__dict__\n    next(g()).update(dict(helper=replacement))",
    "w2-attribute-target": "class K:\n        pass\n    K.ns = mod.__dict__\n"
    "    K.ns.update(dict(helper=replacement))",
    "w2-keyword": "def g(ns):\n        ns.update(dict(helper=replacement))\n    g(ns=mod.__dict__)",
    "w2-walrus-argument": "def g(ns):\n        ns.update(dict(helper=replacement))\n"
    "    g(d := mod.__dict__)",
    "b2-walrus-receiver": "(d := mod.__dict__).update(dict(helper=replacement))",
    "w3-decorator": "from unittest import mock\n"
    "    @mock.patch(mod.__name__ + '.helper', replacement)\n    def g():\n        pass",
    "w3-from-import-alias": "from unittest.mock import patch as p\n"
    "    p(mod.__name__ + '.helper', replacement).start()",
    "w3-dotted": "import unittest.mock\n"
    "    unittest.mock.patch(mod.__name__ + '.helper', replacement).start()",
    "w3-handed-on": "from unittest import mock\n    p = mock.patch\n"
    "    p(mod.__name__ + '.helper', replacement).start()",
    "w3-object-constant": "from unittest import mock\n"
    "    mock.patch.object(mod, 'helper', replacement).start()",
    "w3-multiple": "from unittest import mock\n"
    "    mock.patch.multiple(mod, helper=replacement).start()",
}


def _fold19_edge(graph: dict[str, Any], target: str) -> dict[str, Any]:
    (edge,) = (
        edge
        for edge in graph["relationships"]
        if edge["type"] == "calls"
        and edge["file"] == target
        and edge["reference"] == "helper"
    )
    return edge


def _fold19_tree(case: str) -> tuple[dict[str, str], str]:
    if case in FOLD19_RUN:
        return {"a.py": FOLD19_T.format(stmt=FOLD19_RUN[case])}, "a.py"
    if case in FOLD19_RULES:
        return {"a.py": FOLD19_T.format(stmt=FOLD19_RULES[case])}, "a.py"
    if case in FOLD19_MODULE:
        return {"a.py": FOLD19_H + FOLD19_MODULE[case] + FOLD19_R}, "a.py"
    files = dict(FOLD19_TREES[case])
    return files, "pkg/a.py"


FOLD19_CASES = sorted(
    set(FOLD19_RUN) | set(FOLD19_MODULE) | set(FOLD19_TREES) | set(FOLD19_RULES)
)


@pytest.mark.parametrize("case", FOLD19_CASES)
def test_fold19_695_computed_writes_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    files, target = _fold19_tree(case)
    files["b.py"] = FOLD19_DECOY
    root = _tree(tmp_path, files)
    off, on = _off_on(root)
    edge = _fold19_edge(off, target)
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, target) == edge, case


@pytest.mark.parametrize(
    "stmt",
    [
        # Constant-name writers on ordinary receivers record one name.
        "class K:\n        pass\n    setattr(K, 'x', 1)",
        "class K:\n        pass\n    K().__setattr__('x', 1)",
        "class K:\n        pass\n    object.__setattr__(K(), 'x', 1)",
        # Ordinary ``.update`` aliases and computed writes elsewhere.
        "d = {}\n    u = d.update\n    u({'helper': 1})",
        "k = 'helper'\n    cache = {}\n    cache[k] = 1",
        # Namespace dict reads (``keys()`` fails closed since fold 27).
        "x = mod.__dict__.get('x')\n    y = 'x' in mod.__dict__\n    z = len(mod.__dict__)",
        # ``unittest.mock`` with constant targets elsewhere. (A ``patch``
        # method that is not ``unittest.mock``'s, called with a computed
        # argument, fails closed since #699 PY-10.)
        "from unittest import mock\n    mock.patch('os.getcwd', len).start()",
        "from unittest import mock\n    class K:\n        x = 1\n"
        "    mock.patch.object(K, 'x', 2).start()",
        # An f-string with a computed interpolation is no constant.
        "n = 'x'\n    v = getattr(mod, f'{n}')",
    ],
)
def test_fold19_controls_still_resolve(stmt: str) -> None:
    source = FOLD19_T.format(stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("'__glo'  # c\n  'bals__'", "__globals__"),
        ("('__glo'  # c\n  'bals__')", "__globals__"),
        ("'__glo' + ('bals__'  # c\n  )", "__globals__"),
        ("f\"__glo{'bals'}__\"", "__globals__"),
        ('f\'a{{b}}{"c" "d"}\'', "a{b}cd"),
        ("f'{x}'", None),
        ("f'{\"c\"!r}'", None),
        ("f'{\"c\":>3}'", None),
    ],
)
def test_fold19_constant_strings(text: str, value: str | None) -> None:
    source = f"x = ({text})\n".encode()
    root = get_parser("python").parse(source).root_node
    right = root.named_children[0].named_children[0].child_by_field_name("right")
    assert py_scope._constant_string(right, source) == value


# ---------------------------------------------------------------------------
# Fold 20: receiver-based patchers join W-3. Any ``X.patch.object``,
# ``X.patch.dict`` or ``X.patch.multiple`` chain (a), ``.patch`` on a
# pytest-mock fixture (b), and either handed on (c) follow ``unittest.mock``'s
# rules: a computed target or attribute fails closed, a constant
# ``patch.object`` attribute and ``patch.multiple`` keywords are writes.

FOLD20_T = (
    "def helper(*a):\n    return 1\n\n\n"
    "def replacement(*a):\n    return 2\n\n\n"
    "def run(mod, x, mocker, module_mocker, session_mocker, client):\n"
    "    n = 'helper'\n    {stmt}\n    return helper()\n"
)

FOLD20_PATCHERS = {
    # (a) ``X.patch.object``/``dict``/``multiple`` for any ``X``.
    "a-object-computed": "x.patch.object(mod, n, replacement)",
    "a-object-constant": "x.patch.object(mod, 'helper', replacement)",
    "a-dict-computed": "t = mod\n    x.patch.dict(t, helper=replacement)",
    "a-multiple": "x.patch.multiple(mod, helper=replacement)",
    "a-parenthesized": "(x.patch).object(mod, n, replacement)",
    # (b) ``.patch`` on a pytest-mock fixture.
    "b-mocker": "mocker.patch(mod.__name__ + '.helper', replacement)",
    "b-module-mocker": "module_mocker.patch(mod.__name__ + '.helper', replacement)",
    "b-session-mocker-object": "session_mocker.patch.object(mod, n, replacement)",
    "b-parenthesized": "(mocker).patch(mod.__name__ + '.helper', replacement)",
    # (c) handed on.
    "c-mocker-patch": "p = mocker.patch\n    p(mod.__name__ + '.helper', replacement)",
    "c-any-object": "o = x.patch.object\n    o(mod, 'helper', replacement)",
}


@pytest.mark.parametrize("case", sorted(FOLD20_PATCHERS))
def test_fold20_695_receiver_patchers_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = FOLD20_T.format(stmt=FOLD20_PATCHERS[case])
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


@pytest.mark.parametrize(
    "stmt",
    [
        # Patchers with constant targets or another attribute name. (A
        # plain ``.patch(url)`` with a computed URL fails closed since #699
        # PY-10.)
        "mocker.patch('os.getcwd', len)",
        "x.patch.object(client, 'other', 1)",
        "mocker.patch.multiple(client, other=1)",
    ],
)
def test_fold20_plain_patch_calls_still_resolve(stmt: str) -> None:
    source = FOLD20_T.format(stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 21 (the president's re-check at bb8b75b4, V-4/V-5/V-7, and executive
# ruling E-20). B-4: a namespace alias read back as an attribute (``m.NS``,
# ``K.ns``, ``self.ns``, ``getattr(K, 'ns')``) is a namespace receiver. B-5:
# mock-module and pytest-mock aliases are tracked, a mock-module name in any
# other position fails closed, and so does a constant ``'patch'`` in a file
# importing the mock module. E-20: stdlib resolver mentions, a ``'__dict__'``
# subscript key and ``X._sys.modules`` fail closed. The module is handed in
# (``run(mod)``) so that no resolver trigger fires in the B-4/B-5 cases.

FOLD21_T = (
    "{pre}def helper(*a):\n    return 1\n\n\n"
    "def replacement(*a):\n    return 2\n\n\n"
    "def run(mod, mocker, client):\n    {stmt}\n    return helper()\n"
)
FOLD21_MOCK = "from unittest import mock\n\n\n"
FOLD21_TARGET = "mod.__name__ + '.helper', replacement"

FOLD21_CASES = {
    # B-4 (the six V-4 shapes, on a handed-in module).
    "b4-global-alias": (
        "NS = None\n\n\n",
        "global NS\n    NS = mod.__dict__\n    mod.NS.update(dict(helper=replacement))",
    ),
    "b4-module-level": (
        "import types\nNS = types.ModuleType('x').__dict__\n\n\n",
        "mod.NS.update(dict(helper=replacement))",
    ),
    "b4-class-body-subscript": (
        "",
        "class K:\n        ns = mod.__dict__\n    k = 'helper'\n    K.ns[k] = replacement",
    ),
    "b4-class-body-update": (
        "",
        "class K:\n        ns = mod.__dict__\n    K.ns.update(dict(helper=replacement))",
    ),
    "b4-class-body-getattr-dict": (
        "",
        "class K:\n        ns = getattr(mod, '__dict__')\n"
        "    K.ns.update(dict(helper=replacement))",
    ),
    "b4-self": (
        "",
        "class K:\n        ns = mod.__dict__\n        def put(self, D):\n"
        "            self.ns.update(D)\n    K().put(dict(helper=replacement))",
    ),
    "b4-getattr-alias": (
        "",
        "class K:\n        ns = mod.__dict__\n"
        "    getattr(K, 'ns').update(dict(helper=replacement))",
    ),
    # B-5 (the V-5 shapes, and the pytest-mock aliases).
    "b5-alias": (FOLD21_MOCK, f"mk = mock\n    mk.patch({FOLD21_TARGET}).start()"),
    "b5-walrus": (FOLD21_MOCK, f"(mk := mock).patch({FOLD21_TARGET}).start()"),
    "b5-tuple": (
        FOLD21_MOCK,
        f"mk, x = mock, 1\n    mk.patch({FOLD21_TARGET}).start()",
    ),
    "b5-class-attr": (
        FOLD21_MOCK,
        f"class K:\n        mk = mock\n    K.mk.patch({FOLD21_TARGET}).start()",
    ),
    "b5-self-attr": (
        FOLD21_MOCK,
        "class T:\n        def __init__(self):\n            self.mk = mock\n"
        f"    T().mk.patch({FOLD21_TARGET}).start()",
    ),
    "b5-getattr": (FOLD21_MOCK, f"getattr(mock, 'patch')({FOLD21_TARGET}).start()"),
    "b5-attrgetter": (
        FOLD21_MOCK,
        f"import operator\n    operator.attrgetter('patch')(mock)({FOLD21_TARGET}).start()",
    ),
    "b5-namespace-key": (
        FOLD21_MOCK,
        f"mock.__dict__['patch']({FOLD21_TARGET}).start()",
    ),
    "b5-mocker-alias": ("", f"mm = mocker\n    mm.patch({FOLD21_TARGET})"),
    "b5-self-mocker": (
        "",
        "class T:\n        def __init__(self, mocker):\n            self.mocker = mocker\n"
        f"    T(mocker).mocker.patch({FOLD21_TARGET})",
    ),
    # E-20 triggers.
    "t-resolve-name": ("", "import pkgutil\n    x = pkgutil.resolve_name"),
    "t-from-pkgutil": ("", "from pkgutil import resolve_name as rn"),
    "t-pydoc-locate": ("", "import pydoc\n    x = pydoc.locate"),
    "t-from-pydoc": ("", "from pydoc import locate"),
    "t-pydoc-safeimport": ("", "import pydoc as p\n    x = p.safeimport"),
    "t-logging-resolve": ("", "import logging.config\n    x = logging.config._resolve"),
    "t-logging-importer": ("", "from logging import config\n    x = config._importer"),
    "t-from-logging-config": ("", "from logging.config import _resolve"),
    "t-find-class": ("", "import pickle\n    x = pickle.Unpickler.find_class"),
    "t-resolver-string": (
        "",
        "import pkgutil\n    x = getattr(pkgutil, 'resolve_name')",
    ),
    "t-dict-key": ("", "import types\n    d = types.ModuleType.__dict__['__dict__']"),
    "t-sys-modules": (
        "",
        "import collections\n    m = collections._sys.modules[helper.__module__]",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD21_CASES))
def test_fold21_695_writes_and_triggers_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD21_CASES[case]
    source = FOLD21_T.format(pre=pre, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        # Unrelated functions and methods named like the resolvers.
        ("", "def locate(*a):\n        return 0\n    locate(1)"),
        (
            "",
            "class G:\n        def locate(self):\n            return 0\n    G().locate()",
        ),
        (
            "",
            "class G:\n        def _resolve(self):\n            return 0\n    G()._resolve()",
        ),
        # Ordinary ``.update`` aliases (a plain ``.patch(url)`` with a
        # computed URL fails closed since #699 PY-10).
        ("", "d = {}\n    u = d.update\n    u({'x': 1})"),
        # The mock module used as a receiver. (``x = 'patch'`` fails closed
        # since R-699-12 item 2: ``R12_PATCH_STRINGS``.)
        (FOLD21_MOCK, "m = mock.Mock()\n    m.patch('x')"),
        # A class attribute that is no namespace alias.
        ("", "class K:\n        ns = {}\n    K.ns.update(dict(x=1))"),
    ],
)
def test_fold21_controls_still_resolve(pre: str, stmt: str) -> None:
    source = FOLD21_T.format(pre=pre, stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 22 (the president's re-check at 78812ad2, W-5..W-7, and the executive
# direction to unify): one alias/readback/escape mechanism for every
# sensitive kind (a namespace dict, the mock module, ``patch``, a pytest-mock
# fixture). The module is handed in, so no resolver trigger fires.

FOLD22_T = (
    "{pre}def helper(*a):\n    return 1\n\n\n"
    "def replacement(*a):\n    return 2\n\n\n"
    "def run(mod, mocker, client):\n    {stmt}\n    return helper()\n"
)
FOLD22_TARGET = "mod.__name__ + '.helper', replacement"

# One case per president probe in W-5, W-6 and W-7.
FOLD22_PROBES = {
    # W-5: the mock module through an alias of the ``unittest`` package.
    "w5-unittest-as": (
        "import unittest as ut\nimport unittest.mock\n\n\n",
        f"ut.mock.patch({FOLD22_TARGET}).start()",
    ),
    "w5-unittest-decorator": (
        "import unittest as ut\nimport unittest.mock\n\n\n",
        f"@ut.mock.patch({FOLD22_TARGET})\n    def g():\n        pass\n    g()",
    ),
    "w5-unittest-alias": (
        "import unittest\nimport unittest.mock\n\n\n",
        f"u = unittest\n    u.mock.patch({FOLD22_TARGET}).start()",
    ),
    "w5-unittest-class-attr": (
        "import unittest\nimport unittest.mock\n\n\n",
        f"class K:\n        ut = unittest\n    K.ut.mock.patch({FOLD22_TARGET}).start()",
    ),
    # W-5: a constant ``'mock'`` in a file that imports the mock module.
    "w5-mock-namespace-key": (
        "import unittest\nimport unittest.mock\n\n\n",
        f"unittest.__dict__['mock'].patch({FOLD22_TARGET}).start()",
    ),
    "w5-getattr-mock": (
        "import unittest\nimport unittest.mock\n\n\n",
        f"getattr(unittest, 'mock').patch({FOLD22_TARGET}).start()",
    ),
    # W-6: mocker aliases beyond plain assignment.
    "w6-mocker-tuple": ("", f"mm, _ = mocker, 0\n    mm.patch({FOLD22_TARGET})"),
    "w6-mocker-walrus": ("", f"(mm := mocker).patch({FOLD22_TARGET})"),
    "w6-mocker-conditional": (
        "",
        f"mm = mocker if mod else None\n    mm.patch({FOLD22_TARGET})",
    ),
    "w6-mocker-for": (
        "",
        f"for mm in (mocker,):\n        mm.patch({FOLD22_TARGET})",
    ),
    "w6-mocker-setattr": (
        "",
        f"class T:\n        pass\n    setattr(T, 'mm', mocker)\n    T.mm.patch({FOLD22_TARGET})",
    ),
    "w6-mocker-list": ("", f"[mocker][0].patch({FOLD22_TARGET})"),
    "w6-mocker-local-helper": (
        "def _p(x, t, r):\n    x.patch(t, r)\n\n\n",
        f"_p(mocker, {FOLD22_TARGET})",
    ),
    "w8-getattr-mocker-patch": ("", f"getattr(mocker, 'patch')({FOLD22_TARGET})"),
    # W-7: a class-body namespace alias read back through the class.
    "w7-class-dict-update": (
        "",
        "class K:\n        ns = mod.__dict__\n"
        "    K.__dict__['ns'].update(dict(helper=replacement))",
    ),
    "w7-class-dict-key": (
        "",
        "class K:\n        ns = mod.__dict__\n"
        "    k = 'hel' + 'per'\n    K.__dict__['ns'][k] = replacement",
    ),
    "w7-type-getattribute": (
        "",
        "class K:\n        ns = mod.__dict__\n"
        "    type.__getattribute__(K, 'ns').update(dict(helper=replacement))",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD22_PROBES))
def test_fold22_695_president_probes_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD22_PROBES[case]
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# The cross-kind matrix: every binding, readback and escape form x every
# sensitive kind fails closed. ``{V}`` is the kind's value and ``{R}`` the
# readback the form produces; each kind's use writes ``helper`` through it.
FOLD22_KINDS = {
    "namespace": ("", "mod.__dict__", "{R}.update(dict(helper=replacement))"),
    "mock": (
        "from unittest import mock\n\n\n",
        "mock",
        "{R}.patch(" + FOLD22_TARGET + ").start()",
    ),
    "patch": (
        "from unittest import mock\n\n\n",
        "mock.patch",
        "{R}(" + FOLD22_TARGET + ").start()",
    ),
    "mocker": ("", "mocker", "{R}.patch(" + FOLD22_TARGET + ")"),
}
FOLD22_FORMS = {
    # Alias binding.
    "assign": ("a = {V}", "a"),
    "tuple-target": ("a, _ = {V}, 0", "a"),
    "list-target": ("[a, _] = [{V}, 0]", "a"),
    "starred-target": ("a, *_ = {V}, 0", "a"),
    "walrus": ("", "(a := {V})"),
    "conditional": ("a = {V} if mod else None", "a"),
    "boolean": ("a = {V} or None", "a"),
    "for": ("for a in ({V},):\n        pass", "a"),
    "with": (
        "import contextlib\n    with contextlib.nullcontext({V}) as a:\n        pass",
        "a",
    ),
    "match": ("match {V}:\n        case a:\n            pass", "a"),
    "class-body": ("class K:\n        a = {V}", "K.a"),
    "attribute-target": ("class T:\n        pass\n    t = T()\n    t.a = {V}", "t.a"),
    "global": ("global A\n    A = {V}", "A"),
    "nonlocal": (
        "a = None\n    def _set():\n        nonlocal a\n        a = {V}\n    _set()",
        "a",
    ),
    "setattr": ("class K:\n        pass\n    setattr(K, 'a', {V})", "K.a"),
    # Readback.
    "readback-getattr": ("class K:\n        a = {V}", "getattr(K, 'a')"),
    "readback-getattribute": (
        "class K:\n        a = {V}",
        "type.__getattribute__(K, 'a')",
    ),
    "readback-subscript": ("class K:\n        a = {V}", "K.__dict__['a']"),
    "readback-attrgetter": (
        "import operator\n    class K:\n        a = {V}",
        "operator.attrgetter('a')(K)",
    ),
    # Escape.
    "escape-argument": ("def _id(x):\n        return x\n    a = _id({V})", "a"),
    "escape-container": ("box = [{V}]", "box[0]"),
    "escape-return": ("def g():\n        return {V}", "g()"),
}
FOLD22_MATRIX = sorted((kind, form) for kind in FOLD22_KINDS for form in FOLD22_FORMS)


@pytest.mark.parametrize(("kind", "form"), FOLD22_MATRIX)
def test_fold22_695_cross_kind_matrix_fails_closed(kind: str, form: str) -> None:
    """Every binding, readback and escape form fails closed for every
    sensitive kind (#695 fold 22): the class of bug where a form handled for
    one kind is missed for another cannot recur."""
    pre, value, use = FOLD22_KINDS[kind]
    setup, readback = FOLD22_FORMS[form]
    setup = setup.replace("{V}", value)
    readback = readback.replace("{V}", value)
    stmt = (setup + "\n    " if setup else "") + use.replace("{R}", readback)
    if form == "global":
        pre += "A = None\n\n\n"
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert reason(source) == "dynamic-scope", (kind, form)


@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        # Ordinary ``.update`` aliases, ``mock.Mock()``, a local ``def
        # locate`` (a plain ``.patch(url)`` with a computed URL fails closed
        # since #699 PY-10).
        ("", "d = {}\n    u = d.update\n    u({'x': 1})"),
        ("from unittest import mock\n\n\n", "m = mock.Mock()\n    m.foo(1)"),
        ("", "def locate(*a):\n        return 0\n    locate(1)"),
        # A namespace dict read through a call does not carry it
        # (``string/__init__.py``). ``signal.__dict__.items()``
        # (``multiprocessing/process.py``) fails closed since fold 24 (Y-6).
        ("", "class C:\n        pass\n    p = C.__dict__.get('p', None)\n    q = (p,)"),
    ],
)
def test_fold22_controls_still_resolve(pre: str, stmt: str) -> None:
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 23 (the president's re-check at 515de38e, X-5..X-7, and executive
# ruling E-21): the uses of a sensitive value are a CLOSED ALLOW-LIST
# (``py_scope._NS_READS``/``_NS_WRITES``/``_MOCK_SAFE``/``_MOCKER_SAFE``/
# ``_PATCH_SAFE`` and ``_safe_use``); every other use fails closed.

FOLD23_MOCK = "from unittest import mock\n\n\n"
FOLD23_PROBES = {
    # X-5: ``__ior__``/``ior`` returns the namespace itself.
    "x5-ior-method": (
        "",
        "k = 'hel' + 'per'\n    x = mod.__dict__.__ior__({})\n    x[k] = replacement",
    ),
    "x5-ior-inline": (
        "",
        "k = 'hel' + 'per'\n    mod.__dict__.__ior__({})[k] = replacement",
    ),
    "x5-dict-ior": (
        "",
        "k = 'hel' + 'per'\n    x = dict.__ior__(mod.__dict__, {})\n    x[k] = replacement",
    ),
    "x5-operator-ior": (
        "",
        "import operator\n    k = 'hel' + 'per'\n"
        "    x = operator.ior(mod.__dict__, {})\n    x[k] = replacement",
    ),
    "x5-operator-dunder-ior": (
        "",
        "import operator\n    k = 'hel' + 'per'\n"
        "    x = operator.__ior__(mod.__dict__, {})\n    x[k] = replacement",
    ),
    "x5-from-operator-ior": (
        "from operator import ior\n\n\n",
        "k = 'hel' + 'per'\n    x = ior(mod.__dict__, {})\n    x[k] = replacement",
    ),
    # X-6: class-pattern keywords read an attribute of the subject.
    "x6-match-dict-subscript": (
        "",
        "k = 'hel' + 'per'\n    match mod:\n        case object(__dict__=x):\n"
        "            x[k] = replacement",
    ),
    "x6-match-dict-update": (
        "",
        "k = 'hel' + 'per'\n    match mod:\n        case object(__dict__=x):\n"
        "            x.update({k: replacement})",
    ),
    "x6-match-dict-later": (
        "",
        "k = 'hel' + 'per'\n    match mod:\n        case object(__dict__=x):\n"
        "            pass\n    x[k] = replacement",
    ),
    "x6-match-mock-patch": (
        FOLD23_MOCK,
        f"match mock:\n        case object(patch=p):\n            p({FOLD22_TARGET}).start()",
    ),
    "x6-match-mocker-patch": (
        "",
        f"match mocker:\n        case object(patch=p):\n            p({FOLD22_TARGET})",
    ),
    "x6-match-unittest-mock": (
        "import unittest\nimport unittest.mock\n\n\n",
        f"match unittest:\n        case object(mock=x):\n            x.patch({FOLD22_TARGET}).start()",
    ),
    # X-7: ``patch`` read back through ``__call__`` or ``__get__``.
    "x7-mocker-patch-call": ("", f"mocker.patch.__call__({FOLD22_TARGET})"),
    "x7-mocker-patch-call-alias": (
        "",
        f"p = mocker.patch.__call__\n    p({FOLD22_TARGET})",
    ),
    "x7-mock-patch-call": (
        FOLD23_MOCK,
        f"mock.patch.__call__({FOLD22_TARGET}).start()",
    ),
    "x7-mock-patch-call-alias": (
        FOLD23_MOCK,
        f"p = mock.patch\n    p.__call__({FOLD22_TARGET}).start()",
    ),
    "x7-patch-call": (
        "from unittest.mock import patch\n\n\n",
        f"patch.__call__({FOLD22_TARGET}).start()",
    ),
    "x7-patch-get": (
        FOLD23_MOCK,
        f"p = mock.patch.__get__(None, object)\n    p({FOLD22_TARGET}).start()",
    ),
    # X-8: ``mocker.mock_module`` is the mock module.
    "x8-mocker-mock-module": ("", f"mocker.mock_module.patch({FOLD22_TARGET}).start()"),
}


@pytest.mark.parametrize("case", sorted(FOLD23_PROBES))
def test_fold23_695_president_probes_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD23_PROBES[case]
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# The allow-list is closed: per kind, uses not on it fail closed.
FOLD23_VALUES = {
    "namespace": ("", "mod.__dict__"),
    "mock": (FOLD23_MOCK, "mock"),
    "patch": (FOLD23_MOCK, "mock.patch"),
    "mocker": ("", "mocker"),
}
FOLD23_UNLISTED = {
    "dunder-call": "x = {V}.__call__",
    "dunder-get": "x = {V}.__get__",
    "dunder-ior-used": "x = {V}.__ior__({{}})",
    "dunder-class": "x = {V}.__class__",
    "copy": "x = {V}.copy()",
    "fromkeys": "x = {V}.fromkeys(['a'])",
    "dunder-or": "x = {V}.__or__({{}})",
    "mock-module": "x = {V}.mock_module",
    "foo": "x = {V}.foo",
    "match-subject": "match {V}:\n        case _:\n            pass",
    "bare-statement": "{V}",
}
FOLD23_COMPLETENESS = sorted(
    (kind, use) for kind in FOLD23_VALUES for use in FOLD23_UNLISTED
)


@pytest.mark.parametrize(("kind", "use"), FOLD23_COMPLETENESS)
def test_fold23_695_allow_list_is_closed(kind: str, use: str) -> None:
    pre, value = FOLD23_VALUES[kind]
    stmt = FOLD23_UNLISTED[use].replace("{V}", value).replace("{{}}", "{}")
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert reason(source) == "dynamic-scope", (kind, use)


# Each A-1 entry, used safely, still resolves (or records its constant name).
FOLD23_SAFE = {
    # Namespace reads.
    "ns-subscript-read": ("", "x = mod.__dict__['other']"),
    "ns-get": ("", "x = mod.__dict__.get('other', None)"),
    "ns-in": ("", "x = 'other' in mod.__dict__"),
    "ns-len": ("", "x = len(mod.__dict__)"),
    # Namespace writes of another name, as statements.
    "ns-update": ("", "mod.__dict__.update({'other': 1})"),
    "ns-setdefault": ("", "mod.__dict__.setdefault('other', 1)"),
    "ns-pop": ("", "mod.__dict__.pop('other', None)"),
    "ns-subscript-write": ("", "mod.__dict__['other'] = 1"),
    "ns-del": ("", "del mod.__dict__['other']"),
    "ns-ior": ("", "ns = mod.__dict__\n    ns |= {'other': 1}"),
    "ns-dict-update": ("", "dict.update(mod.__dict__, {'other': 1})"),
    "ns-operator-setitem": (
        "",
        "import operator\n    operator.setitem(mod.__dict__, 'other', 1)",
    ),
    "ns-alias": ("", "ns = mod.__dict__\n    x = ns.get('other')"),
    # The mock module's constructors and constants.
    **{
        f"mock-{name}": (FOLD23_MOCK, f"x = mock.{name}")
        for name in sorted(py_scope._MOCK_SAFE)
    },
    # A fixture's helpers.
    **{
        f"mocker-{name}": ("", f"x = mocker.{name}")
        for name in sorted(py_scope._MOCKER_SAFE)
    },
    # ``patch`` with constant targets elsewhere.
    "patch-call": (FOLD23_MOCK, "mock.patch('os.getcwd', len).start()"),
    "patch-object": (FOLD23_MOCK, "mock.patch.object(client, 'other', 1).start()"),
    "patch-dict": (FOLD23_MOCK, "mock.patch.dict('os.environ', {'X': '1'}).start()"),
    "patch-multiple": (FOLD23_MOCK, "mock.patch.multiple(client, other=1).start()"),
    "mocker-patch": ("", "mocker.patch('os.getcwd', len)"),
}


@pytest.mark.parametrize("case", sorted(FOLD23_SAFE))
def test_fold23_695_allow_list_entries_still_resolve(case: str) -> None:
    pre, stmt = FOLD23_SAFE[case]
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], case


@pytest.mark.parametrize(
    "stmt",
    [
        "mod.__dict__.update({'helper': 1})",
        "mod.__dict__.setdefault('helper', 1)",
        "mod.__dict__['helper'] = 1",
        "ns = mod.__dict__\n    ns |= {'helper': 1}",
        "import operator\n    operator.setitem(mod.__dict__, 'helper', 1)",
    ],
)
def test_fold23_695_allow_listed_writes_record_their_name(stmt: str) -> None:
    source = FOLD22_T.format(pre="", stmt=stmt)
    assert reason(source) == "mixed-bindings", stmt


# ---------------------------------------------------------------------------
# Fold 24 (the president's re-check at e9c087d9, Y-5 and Y-6): an import of
# the mock module or ``patch``, in any spelling and at any scope, is an alias
# (its readbacks carry the kind), and ``values()``/``items()`` on a namespace
# dict are off THE CLOSED ALLOW-LIST.

FOLD24_PROBES = {
    # Y-5: the file's own import read back through the module or a class.
    "y5-attr-patch-canon": (
        "from unittest.mock import patch\n\n\n",
        f"mod.patch({FOLD22_TARGET}).start()",
    ),
    "y5-attr-mock-as": (
        "from unittest import mock as mk\n\n\n",
        f"mod.mk.patch({FOLD22_TARGET}).start()",
    ),
    "y5-attr-patch-as-object": (
        "from unittest.mock import patch as P\n\n\n",
        "k = 'hel' + 'per'\n    mod.P.object(mod, k, replacement).start()",
    ),
    "y5-attr-import-as": (
        "import unittest.mock as um\n\n\n",
        f"mod.um.patch({FOLD22_TARGET}).start()",
    ),
    "y5-attr-patch-as": (
        "from unittest.mock import patch as P\n\n\n",
        f"mod.P({FOLD22_TARGET}).start()",
    ),
    "y5-getattr-import-as": (
        "import unittest.mock as um\n\n\n",
        f"getattr(mod, 'um').patch({FOLD22_TARGET}).start()",
    ),
    "y5-ns-subscript-import-as": (
        "import unittest.mock as um\n\n\n",
        f"mod.__dict__['um'].patch({FOLD22_TARGET}).start()",
    ),
    "y5-ns-get-import-as": (
        "import unittest.mock as um\n\n\n",
        f"mod.__dict__.get('um').patch({FOLD22_TARGET}).start()",
    ),
    "y5-ns-subscript-patch-as": (
        "from unittest.mock import patch as P\n\n\n",
        f"mod.__dict__['P']({FOLD22_TARGET}).start()",
    ),
    "y5-ns-get-patch-as": (
        "from unittest.mock import patch as P\n\n\n",
        f"mod.__dict__.get('P')({FOLD22_TARGET}).start()",
    ),
    "y5-match-keyword-import-as": (
        "import unittest.mock as um\n\n\n",
        "match mod:\n        case object(um=x):\n"
        f"            x.patch({FOLD22_TARGET}).start()",
    ),
    "y5-class-mock-as": (
        "class K:\n    from unittest import mock as mk\n\n\n",
        f"K.mk.patch({FOLD22_TARGET}).start()",
    ),
    "y5-class-patch-as": (
        "class K:\n    from unittest.mock import patch as P\n\n\n",
        f"K.P({FOLD22_TARGET}).start()",
    ),
    # Y-6: iterating the namespace hands over the file's own sensitive values.
    "y6-items-patch-as": (
        "from unittest.mock import patch as P\n\n\n",
        "[v for kk, v in mod.__dict__.items() if kk == 'P'][0]"
        f"({FOLD22_TARGET}).start()",
    ),
    "y6-items-patch-as-loop": (
        "from unittest.mock import patch as P\n\n\n",
        "for kk, v in mod.__dict__.items():\n        if kk == 'P':\n"
        f"            v({FOLD22_TARGET}).start()",
    ),
    "y6-items-import-as": (
        "import unittest.mock as um\n\n\n",
        "for kk, v in mod.__dict__.items():\n        if kk == 'u' + 'm':\n"
        f"            v.patch({FOLD22_TARGET}).start()",
    ),
    "y6-items-patch-canon-join": (
        "from unittest.mock import patch\n\n\n",
        "for kk, v in mod.__dict__.items():\n        if kk == 'patc' + chr(104):\n"
        f"            v({FOLD22_TARGET}).start()",
    ),
    "y6-values-mock-canon": (
        FOLD23_MOCK,
        "for v in mod.__dict__.values():\n"
        "        if getattr(v, '__name__', '') == 'unittest.' + 'mo' + chr(99) + 'k':\n"
        f"            v.patch({FOLD22_TARGET}).start()",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD24_PROBES))
def test_fold24_695_president_probes_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD24_PROBES[case]
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# The completeness matrix's "import binding read back" rows: every import
# spelling of the mock module or ``patch``, read back by every readback form.
FOLD24_IMPORTS = {
    "from-unittest-import-mock": ("from unittest import mock", "mock", "mock"),
    "from-unittest-import-mock-as": ("from unittest import mock as mk", "mk", "mock"),
    "import-unittest-mock-as": ("import unittest.mock as um", "um", "mock"),
    "import-mock": ("import mock", "mock", "mock"),
    "import-mock-as": ("import mock as mk", "mk", "mock"),
    "from-unittest-mock-import-patch": (
        "from unittest.mock import patch",
        "patch",
        "patch",
    ),
    "from-unittest-mock-import-patch-as": (
        "from unittest.mock import patch as P",
        "P",
        "patch",
    ),
    "from-mock-import-patch": ("from mock import patch", "patch", "patch"),
    "from-mock-import-patch-as": ("from mock import patch as P", "P", "patch"),
}
FOLD24_READBACKS = {
    "attribute": "mod.{N}",
    "getattr": "getattr(mod, '{N}')",
    "ns-subscript": "mod.__dict__['{N}']",
    "ns-get": "mod.__dict__.get('{N}')",
    "match-keyword": "match mod:\n        case object({N}=x):\n            pass\n    x",
    "class-attribute": "K.{N}",
}
FOLD24_MATRIX = sorted(
    (spelling, form) for spelling in FOLD24_IMPORTS for form in FOLD24_READBACKS
)


@pytest.mark.parametrize(("spelling", "form"), FOLD24_MATRIX)
def test_fold24_695_import_bindings_are_aliases(spelling: str, form: str) -> None:
    statement, name, kind = FOLD24_IMPORTS[spelling]
    readback = FOLD24_READBACKS[form].replace("{N}", name)
    use = (
        f"{readback}.patch({FOLD22_TARGET}).start()"
        if kind == "mock"
        else f"{readback}({FOLD22_TARGET}).start()"
    )
    pre = (
        f"class K:\n    {statement}\n\n\n"
        if form == "class-attribute"
        else f"{statement}\n\n\n"
    )
    source = FOLD22_T.format(pre=pre, stmt=use)
    assert reason(source) == "dynamic-scope", (spelling, form)


# Y-6: ``values()`` and ``items()`` are off the list for every kind, whether
# or not the file imports the mock module.
@pytest.mark.parametrize(
    ("kind", "method"),
    sorted((kind, method) for kind in FOLD23_VALUES for method in ("values", "items")),
)
def test_fold24_695_namespace_iteration_fails_closed(kind: str, method: str) -> None:
    pre, value = FOLD23_VALUES[kind]
    source = FOLD22_T.format(pre=pre, stmt=f"x = list({value}.{method}())")
    assert reason(source) == "dynamic-scope", (kind, method)


def test_fold24_695_stdlib_signal_items_fails_closed() -> None:
    # ``multiprocessing/process.py``: the one stdlib file Y-6 costs.
    source = FOLD22_T.format(
        pre="import signal\n\n\n",
        stmt="for name, num in list(signal.__dict__.items()):\n        x = (name, num)",
    )
    assert reason(source) == "dynamic-scope"


@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        # A plain ``.patch(url)`` with a constant URL, even beside the
        # canonical ``patch`` import (a computed URL fails closed since #699
        # PY-10, whatever the file imports).
        ("from unittest.mock import patch\n\n\n", "client.patch('http://x')"),
        # Direct uses of the import names stay on the list.
        ("from unittest.mock import patch as P\n\n\n", "P('os.getcwd', len).start()"),
        ("from unittest import mock as mk\n\n\n", "m = mk.Mock()\n    m.foo(1)"),
        (
            "import unittest.mock as um\n\n\n",
            "um.patch.object(client, 'other', 1).start()",
        ),
        ("class K:\n    from unittest import mock as mk\n\n\n", "x = 1"),
        # (Two ``keys()`` controls moved to fold 27, where they fail closed.)
    ],
)
def test_fold24_695_controls_still_resolve(pre: str, stmt: str) -> None:
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt


def test_fold24_695_canonical_patch_import_makes_any_x_patch_patch() -> None:
    # The A-4 cost: beside ``from unittest.mock import patch``, ``X.patch``
    # is spelled like the readback ``mod.patch``, so a computed target fails
    # closed whatever ``X`` is (0 stdlib and repository test files).
    source = FOLD22_T.format(
        pre="from unittest.mock import patch\n\n\n",
        stmt="u = 'http://x'\n    client.patch(u)",
    )
    assert reason(source) == "dynamic-scope"


# ---------------------------------------------------------------------------
# Fold 25 (Codex 4657695001 at ab49156a): an allow-listed callee is verified
# by binding. ``len`` and ``dict`` must be the builtins (bound nowhere in the
# file, no recorded write of the name), ``operator`` and its writers must come
# from a tracked import of ``operator`` and nothing else.

FOLD25_CODEX = "def len(d):\n    d.update(dict(helper=replacement))\n    return 0\n\n\n"
# One allow-list entry per callee spelled by name: (relied name, imports, use).
FOLD25_ENTRIES = {
    "len": ("len", "", "x = len(mod.__dict__)"),
    "dict-update": ("dict", "", "dict.update(mod.__dict__, {'other': 1})"),
    "dict-setdefault": ("dict", "", "dict.setdefault(mod.__dict__, 'other', 1)"),
    "dict-pop": ("dict", "", "dict.pop(mod.__dict__, 'other', None)"),
    "dict-setitem": ("dict", "", "dict.__setitem__(mod.__dict__, 'other', 1)"),
    "dict-delitem": ("dict", "", "dict.__delitem__(mod.__dict__, 'other')"),
    "dict-ior": ("dict", "", "dict.__ior__(mod.__dict__, {'other': 1})"),
    "operator-setitem": (
        "operator",
        "import operator\n\n\n",
        "operator.setitem(mod.__dict__, 'other', 1)",
    ),
    "operator-delitem": (
        "operator",
        "import operator\n\n\n",
        "operator.delitem(mod.__dict__, 'other')",
    ),
    "operator-ior": (
        "operator",
        "import operator\n\n\n",
        "operator.ior(mod.__dict__, {'other': 1})",
    ),
    "operator-as": (
        "op",
        "import operator as op\n\n\n",
        "op.setitem(mod.__dict__, 'other', 1)",
    ),
    "from-operator-setitem": (
        "setitem",
        "from operator import setitem\n\n\n",
        "setitem(mod.__dict__, 'other', 1)",
    ),
    "from-operator-as": (
        "s",
        "from operator import setitem as s\n\n\n",
        "s(mod.__dict__, 'other', 1)",
    ),
}
# Each shadowing binding form of the relied name ``{N}``.
FOLD25_SHADOWS = {
    "def": "def {N}(*a, **k):\n    return 0\n\n\n",
    "assignment": "{N} = print\n\n\n",
    "import-alias": "from os import getcwd as {N}\n\n\n",
    "parameter": "def shadow({N}):\n    return {N}\n\n\n",
    "for-target": "for {N} in (print,):\n    pass\n\n\n",
    "global": "def shadow():\n    global {N}\n    {N} = print\n\n\n",
    "recorded-write": "def shadow(m):\n    m.{N} = print\n\n\n",
    # Bound only in the scope pass's view (not a syntactic binding position).
    "with-tuple-target": "with open(__file__) as (a, {N}):\n    pass\n\n\n",
    "type-parameter": "def shadow[{N}]():\n    return 0\n\n\n",
}
FOLD25_PROBES = {
    "codex-4657695001": (FOLD25_CODEX, "len(mod.__dict__)"),
    "type-of-namespace": ("", "type(mod.__dict__).update(mod.__dict__, {'other': 1})"),
    "other-receiver": (
        "class U:\n    @staticmethod\n    def update(d, *a):\n"
        "        d.update(dict(helper=replacement))\n\n\n",
        "U.update(mod.__dict__, {'other': 1})",
    ),
    "bare-writer-no-import": ("", "setitem(mod.__dict__, 'other', 1)"),
    "from-other-module": (
        "from os import setitem\n\n\n",
        "setitem(mod.__dict__, 'other', 1)",
    ),
    "other-module-as-operator": (
        "import os as operator\n\n\n",
        "operator.setitem(mod.__dict__, 'other', 1)",
    ),
    **{
        f"{entry}-{shadow}": (
            imports + FOLD25_SHADOWS[shadow].replace("{N}", name),
            use,
        )
        for entry, (name, imports, use) in FOLD25_ENTRIES.items()
        for shadow in FOLD25_SHADOWS
    },
}


@pytest.mark.parametrize("case", sorted(FOLD25_PROBES))
def test_fold25_695_shadowed_allowlist_callees_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD25_PROBES[case]
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# Unshadowed, every entry still resolves.
@pytest.mark.parametrize("entry", sorted(FOLD25_ENTRIES))
def test_fold25_695_verified_callees_still_resolve(entry: str) -> None:
    _name, imports, use = FOLD25_ENTRIES[entry]
    source = FOLD22_T.format(pre=imports, stmt=use)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], entry


# ... and a verified writer still records the name it writes.
@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        ("", "dict.update(mod.__dict__, {'helper': 1})"),
        ("import operator\n\n\n", "operator.setitem(mod.__dict__, 'helper', 1)"),
        ("from operator import setitem\n\n\n", "setitem(mod.__dict__, 'helper', 1)"),
    ],
)
def test_fold25_695_verified_callees_record_their_name(pre: str, stmt: str) -> None:
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert reason(source) == "mixed-bindings", stmt


# Producers and writers named by spelling over-recognize when shadowed, so
# they stay closed: a shadowed ``vars``/``getattr`` still yields a namespace
# kind; a shadowed ``setattr`` still records its constant name, and the
# module it receives is no sensitive kind (a same-file body's writes on it
# are recorded or fail closed on any receiver); a rebound ``patch`` import
# still counts as ``patch``.
@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        (
            "def vars(o):\n    return {}\n\n\n",
            "k = 'hel' + 'per'\n    vars(mod)[k] = replacement",
        ),
        (
            "def getattr(o, n):\n    return {}\n\n\n",
            "k = 'hel' + 'per'\n    getattr(mod, '__dict__')[k] = replacement",
        ),
        (
            "def setattr(o, n, v):\n    o.__dict__.update({n: v})\n\n\n",
            "setattr(mod, 'other', replacement)",
        ),
        (
            "def setattr(o, n, v):\n    vars(o)[n] = v\n\n\n",
            "setattr(mod, 'other', replacement)",
        ),
        (
            "from unittest.mock import patch\n\n\npatch = print\n\n\n",
            f"patch({FOLD22_TARGET})",
        ),
    ],
)
def test_fold25_695_shadowed_producers_still_fail_closed(pre: str, stmt: str) -> None:
    source = FOLD22_T.format(pre=pre, stmt=stmt)
    assert reason(source) == "dynamic-scope", stmt


def test_fold25_695_shadowed_setattr_body_writes_are_recorded() -> None:
    source = FOLD22_T.format(
        pre="def setattr(o, n, v):\n    o.helper = v\n\n\n",
        stmt="setattr(mod, 'other', replacement)",
    )
    assert reason(source) == "mixed-bindings"


# ---------------------------------------------------------------------------
# Fold 26 (the president's re-check at 1b4d112f, AA-4): an allow-listed entry
# that relies on a member of a verified stdlib module relies on the member
# too. A recorded write of ``setitem`` (``operator.__dict__.update(setitem=
# evil)``) rebinds what ``operator.setitem(ns, …)`` or ``from operator import
# setitem as s`` calls, so it fails closed.

FOLD26_T = (
    "{pre}def helper(*args):\n    return 1\n\n\n"
    "def replacement(*args):\n    return 2\n\n\n"
    "def evil(d, *args, **kw):\n    return 0\n\n\n"
    "{post}def run(mod, client):\n    {stmt}\n    return helper()\n"
)
FOLD26_OP = "operator.setitem(mod.__dict__, 'other', 1)"
FOLD26_PROBES = {
    # p62 ``ns_update_kw`` (= p61 ``op_monkey_dict_update``).
    "p62-repro": (
        "import operator\n\n\n",
        "operator.__dict__.update(setitem=evil)\n\n\n",
        FOLD26_OP,
    ),
    "dict-update-of-namespace": (
        "import operator\n\n\n",
        "dict.update(operator.__dict__, setitem=evil)\n\n\n",
        FOLD26_OP,
    ),
    "getattr-namespace": (
        "import operator\n\n\n",
        "getattr(operator, '__dict__').update(setitem=evil)\n\n\n",
        FOLD26_OP,
    ),
    "write-in-run": (
        "import operator\n\n\n",
        "",
        f"operator.__dict__.update(setitem=evil)\n    {FOLD26_OP}",
    ),
    "handed-in-module": (
        "import operator\n\n\n",
        "",
        f"mod.OP.__dict__.update(setitem=evil)\n    {FOLD26_OP}",
    ),
    "alias-ior": (
        "import operator as op\n\n\n",
        "op.__dict__.update(ior=evil)\n\n\n",
        "op.ior(mod.__dict__, {'other': 1})",
    ),
    # The generalization: a from-import relies on the member it imports.
    "from-import-alias-member-written-first": (
        "import operator as o2\n\n\n",
        "o2.__dict__.update(setitem=evil)\n\n"
        "from operator import setitem as s\n\n\n",
        "s(mod.__dict__, 'other', 1)",
    ),
    "delitem-member": (
        "import operator\n\n\n",
        "operator.__dict__.update(delitem=evil)\n\n\n",
        "operator.delitem(mod.__dict__, 'other')",
    ),
    "dunder-setitem-member": (
        "import operator\n\n\n",
        "operator.__dict__.update(__setitem__=evil)\n\n\n",
        "operator.__setitem__(mod.__dict__, 'other', 1)",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD26_PROBES))
def test_fold26_695_rebound_operator_members_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, post, stmt = FOLD26_PROBES[case]
    source = FOLD26_T.format(pre=pre, post=post, stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# Recorded writes of other names, or of another writer member, do not flip
# the entry: only the member the call relies on counts.
@pytest.mark.parametrize(
    ("pre", "post", "stmt"),
    [
        ("import operator\n\n\n", "", FOLD26_OP),
        (
            "import operator\n\n\n",
            "operator.__dict__.update(attrgetter=evil)\n\n\n",
            FOLD26_OP,
        ),
        (
            "import operator\n\n\n",
            "operator.__dict__.update(delitem=evil)\n\n\n",
            FOLD26_OP,
        ),
        ("import operator\n\n\n", "", f"client.other = evil\n    {FOLD26_OP}"),
        (
            "from operator import setitem as s\n\n\n",
            "",
            "client.other = evil\n    s(mod.__dict__, 'other', 1)",
        ),
        (
            "import operator as op\n\n\n",
            "op.__dict__.update(iadd=evil)\n\n\n",
            "op.ior(mod.__dict__, {'other': 1})",
        ),
    ],
)
def test_fold26_695_unrelated_writes_keep_the_entry(
    pre: str, post: str, stmt: str
) -> None:
    source = FOLD26_T.format(pre=pre, post=post, stmt=stmt)
    assert proof_text(source) == ["def helper(*args):\n    return 1"], (post, stmt)


# ---------------------------------------------------------------------------
# Fold 27 (Codex 4657978945 at 4758e2cc): an A-1 read may treat its result as
# ordinary only when that result cannot reach the namespace. A keys view's
# ``.mapping`` is a proxy of the namespace itself, so ``keys()`` leaves
# ``_NS_READS`` (option (i): 0 stdlib and 0 repository test files).

FOLD27_P = "from unittest.mock import patch as P\n\n\n"
FOLD27_TARGET = "mod.__name__ + '.helper', replacement"
FOLD27_PROBES = {
    "codex-4657978945": (
        "from unittest.mock import patch\n\n\n",
        "next(reversed(mod.__dict__.keys().mapping.values()))"
        f"({FOLD27_TARGET}).start()",
    ),
    "keys-view-variable": (
        FOLD27_P,
        "kv = mod.__dict__.keys()\n"
        f"    next(reversed(kv.mapping.values()))({FOLD27_TARGET}).start()",
    ),
    "keys-view-walrus": (
        FOLD27_P,
        "if (kv := mod.__dict__.keys()):\n"
        f"        next(reversed(kv.mapping.values()))({FOLD27_TARGET}).start()",
    ),
    "keys-view-conditional": (
        FOLD27_P,
        "kv = mod.__dict__.keys() if mod else None\n"
        f"    next(reversed(kv.mapping.values()))({FOLD27_TARGET}).start()",
    ),
    "keys-mapping-subscript": (
        FOLD27_P,
        f"mod.__dict__.keys().mapping['P']({FOLD27_TARGET}).start()",
    ),
}


@pytest.mark.parametrize("case", sorted(FOLD27_PROBES))
def test_fold27_695_namespace_views_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    pre, stmt = FOLD27_PROBES[case]
    source = FOLD26_T.format(pre=pre, post="", stmt=stmt)
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


# Every use of ``keys()`` fails closed now, the former fold-19/fold-24
# controls among them; ``ns["__builtins__"]`` and ``ns["__dict__"]`` already
# did (dynamic-attribute literals): ``__builtins__`` can rebind ``len``.
@pytest.mark.parametrize(
    ("pre", "stmt"),
    [
        ("", "x = list(mod.__dict__.keys())"),
        ("from unittest.mock import patch\n\n\n", "x = list(mod.__dict__.keys())"),
        (FOLD27_P, "x = sorted(mod.__dict__.keys())"),
        ("", "for k in mod.__dict__.keys():\n        x = k"),
        ("", "x = len(mod.__dict__.keys())"),
        ("", "x = mod.__dict__.keys().mapping"),
        ("", "x = mod.__dict__['__builtins__']"),
        ("", "x = mod.__dict__.get('__builtins__')"),
        ("", "x = mod.__dict__['__dict__']"),
    ],
)
def test_fold27_695_namespace_view_reads_fail_closed(pre: str, stmt: str) -> None:
    source = FOLD26_T.format(pre=pre, post="", stmt=stmt)
    assert reason(source) == "dynamic-scope", stmt


# ``__loader__`` and ``__spec__`` hold no namespace: a module they load is an
# ordinary module, whose writes are recorded or fail closed on any receiver.
# Since treesitter-chunker#699 PY-3 ``load_module`` itself fails closed
# file-wide: it runs the module's code a second time.
@pytest.mark.parametrize(
    ("stmt", "expected"),
    [
        (
            "m2 = mod.__dict__['__loader__'].load_module(mod.__name__)\n"
            "    m2.helper = replacement",
            "dynamic-scope",
        ),
        (
            "k = 'hel' + 'per'\n"
            "    m2 = mod.__dict__['__loader__'].load_module(mod.__name__)\n"
            "    m2.__dict__[k] = replacement",
            "dynamic-scope",
        ),
        (
            "k = 'hel' + 'per'\n    sp = mod.__dict__['__spec__']\n"
            "    m2 = sp.loader.load_module(sp.name)\n"
            "    m2.__dict__.update({k: replacement})",
            "dynamic-scope",
        ),
    ],
)
def test_fold27_695_loader_modules_are_tracked(stmt: str, expected: str) -> None:
    source = FOLD26_T.format(pre="", post="", stmt=stmt)
    assert reason(source) == expected, stmt


# Results that cannot reach the namespace still resolve.
@pytest.mark.parametrize(
    "stmt",
    [
        "x = len(mod.__dict__)",
        "x = 'other' in mod.__dict__",
        "x = 'other' not in mod.__dict__",
        "x = mod.__dict__['other']",
        "x = mod.__dict__.get('other', None)",
        "x = mod.__dict__['__loader__']",
        "x = mod.__dict__.get('__spec__', None)",
    ],
)
def test_fold27_695_unreachable_results_still_resolve(stmt: str) -> None:
    source = FOLD26_T.format(pre="", post="", stmt=stmt)
    assert proof_text(source) == ["def helper(*args):\n    return 1"], stmt


# ---------------------------------------------------------------------------
# Fold 28 (Codex 4658232413 at 0e96b12f): allow-listed callees are verified
# by the ordinary lookup at the use site. A class body with a base or keyword
# runs in a namespace a metaclass's ``__prepare__`` fills, so ``len``,
# ``dict`` or ``operator`` there may be anything: the lookup gives
# ``class-scope-bound`` and the use fails closed. Methods and comprehension
# bodies skip the class namespace, so they still resolve (runtime-traced in
# the fold-28 probes: the builtin runs).

FOLD28_PRE = (
    "import operator\n\n\n"
    "class EvilNS:\n    @staticmethod\n    def update(*args):\n        return evil(*args)\n\n"
    "    @staticmethod\n    def setitem(*args):\n        return evil(*args)\n\n\n"
    "class Meta(type):\n    @classmethod\n    def __prepare__(mcls, name, bases, **kw):\n"
    "        return {'len': evil, 'dict': EvilNS, 'operator': EvilNS}\n\n\n"
    "class Base(metaclass=Meta):\n    pass\n\n\n"
)
FOLD28_USES = {
    "len": "value = len(mod.__dict__)",
    "dict": "dict.update(mod.__dict__, {'other': 1})",
    "operator": "operator.setitem(mod.__dict__, 'other', 1)",
}
FOLD28_OPEN = {
    "metaclass": "class K(metaclass=Meta):",
    "inherited-prepare": "class K(Base):",
    "keyword": "class K(Base, flag=1):",
}
FOLD28_PROBES = {
    **{
        (
            "codex-4658232413"
            if (head, use) == ("metaclass", "len")
            else f"{head}-{use}"
        ): (f"{FOLD28_OPEN[head]}\n        {FOLD28_USES[use]}")
        for head in FOLD28_OPEN
        for use in FOLD28_USES
    },
    # A comprehension's first iterable runs in the class scope.
    **{
        f"{head}-len-first-iterable": (
            f"{FOLD28_OPEN[head]}\n        value = [x for x in (len(mod.__dict__),)]"
        )
        for head in FOLD28_OPEN
    },
}


@pytest.mark.parametrize("case", sorted(FOLD28_PROBES))
def test_fold28_695_open_class_callees_keep_their_off_mode_edge(
    tmp_path: Path, case: str
) -> None:
    source = FOLD26_T.format(pre=FOLD28_PRE, post="", stmt=FOLD28_PROBES[case])
    root = _tree(tmp_path, {"a.py": source, "b.py": FOLD19_DECOY})
    off, on = _off_on(root)
    edge = _fold19_edge(off, "a.py")
    assert edge["resolution"] == "ambiguous", case
    assert _fold19_edge(on, "a.py") == edge, case


def _fold28_method(head: str, use: str) -> str:
    body = FOLD28_USES[use]
    body = body if use != "len" else body.replace("value = ", "return ")
    return f"{head}\n        def f(self):\n            {body}\n    K().f()"


# Inside an open class, a method body and a comprehension body skip the class
# namespace: Python calls the builtin (traced), and the lookup agrees.
FOLD28_NESTED = {
    **{
        f"{head}-{use}-method": _fold28_method(FOLD28_OPEN[head], use)
        for head in FOLD28_OPEN
        for use in FOLD28_USES
    },
    **{
        f"{head}-len-comprehension": (
            f"{FOLD28_OPEN[head]}\n        value = [len(mod.__dict__) for _ in (1,)]"
        )
        for head in FOLD28_OPEN
    },
}


@pytest.mark.parametrize("case", sorted(FOLD28_NESTED))
def test_fold28_695_class_nested_scopes_still_resolve(case: str) -> None:
    source = FOLD26_T.format(pre=FOLD28_PRE, post="", stmt=FOLD28_NESTED[case])
    assert proof_text(source) == ["def helper(*args):\n    return 1"], case


# Controls: a plain class (no base, no keyword), its methods, and function
# scope still resolve.
FOLD28_PLAIN = {
    **{
        f"plain-class-{use}": f"class K:\n        {FOLD28_USES[use]}"
        for use in FOLD28_USES
    },
    **{f"plain-method-{use}": _fold28_method("class K:", use) for use in FOLD28_USES},
    **{f"function-{use}": FOLD28_USES[use] for use in FOLD28_USES},
}


@pytest.mark.parametrize("case", sorted(FOLD28_PLAIN))
def test_fold28_695_plain_scopes_still_resolve(case: str) -> None:
    source = FOLD26_T.format(pre=FOLD28_PRE, post="", stmt=FOLD28_PLAIN[case])
    assert proof_text(source) == ["def helper(*args):\n    return 1"], case


# Every reason the ordinary lookup fails closed that a use site can reach
# fails the verification too, so the use is off the list (the file goes
# ``dynamic-scope``; a star import alone would give ``star-import``).
@pytest.mark.parametrize(
    ("reason_name", "pre", "stmt"),
    [
        (
            "class-scope-bound (open namespace)",
            FOLD28_PRE,
            FOLD28_PROBES["keyword-len"],
        ),
        (
            "class-scope-bound (bound in the class)",
            "",
            "class K:\n        len = print\n        value = len(mod.__dict__)",
        ),
        (
            "dynamic-scope (annotation)",
            "",
            "def g(x: len(mod.__dict__)):\n        return x",
        ),
        (
            "unmapped (mangled name)",
            "from operator import setitem as __w\n\n\n",
            "class K:\n        __w(mod.__dict__, 'other', 1)",
        ),
        ("star-import", "from os import *\n\n\n", "value = len(mod.__dict__)"),
        (
            "conditional (import)",
            "if __debug__:\n    import operator\n\n\n",
            "operator.setitem(mod.__dict__, 'other', 1)",
        ),
        (
            "mixed-bindings (two imports)",
            "import operator\nimport operator\n\n\n",
            "operator.setitem(mod.__dict__, 'other', 1)",
        ),
        (
            "local-variable (recorded write)",
            "",
            "client.len = print\n    value = len(mod.__dict__)",
        ),
        (
            "builtin-shadow (module definition)",
            "def len(*args):\n    return 0\n\n\n",
            "value = len(mod.__dict__)",
        ),
    ],
)
def test_fold28_695_lookup_failures_fail_verification(
    reason_name: str, pre: str, stmt: str
) -> None:
    source = FOLD26_T.format(pre=pre, post="", stmt=stmt)
    assert reason(source) == "dynamic-scope", reason_name


# ---------------------------------------------------------------------------
# treesitter-chunker#699 S2 (plan 699-702 PY-1..PY-5, PY-8; ruling R-699-1
# B-1, B-2, B-4, B-5): code run from a string, a payload or an annotation,
# and code objects. One classifier serves both tiers: each string-code
# trigger fails closed file-wide in Tier 1 (a function-local proof
# included: string code reaches its caller's frame, PEP 667) and is a
# run-wide ``evaluator`` cause in Tier 2; every code-object name is a Tier 2
# ``module-object`` cause (Tier 1 already treats them as file-wide).

# Every spelling, each placed before a function-local proof (pinned here, not
# read from the module). Runtime-traced representatives (CPython 3.14.10,
# ``runtime: 2`` while main proved the file's own ``helper``) are in
# ``S2_TRACED`` below.
STRING_CODE_FORMS: dict[str, str] = {
    # PY-1: helpers that run a string, any import spelling.
    "cprofile": "import cProfile\ncProfile.run('x')",
    "cprofile-alias": "import cProfile as cp",
    "cprofile-from": "from cProfile import run as go",
    "profile": "import profile",
    "bdb": "import bdb",
    "pdb-from": "from pdb import set_trace",
    "trace": "import trace",
    "code": "import code",
    "codeop-dotted": "import codeop.x",
    "doctest-local": "def f():\n    import doctest\n    doctest.testmod()",
    # PY-1 re-exports (runtime scan of the CPython 3.14 standard library).
    "doctest-pdb": "x = m.pdb",
    "pdb-bdb": "x = m.bdb",
    "cprofile-pyprofile": "x = m._pyprofile",
    "traceback-codeop": "x = getattr(traceback, 'codeop')",
    "fileconfig": "logging.config.fileConfig(f)",
    "fileconfig-from": "from logging.config import fileConfig",
    # PY-1: the pickle load side (the module by member allow-list).
    "pickle-loads": "import pickle\npickle.loads(b'')",
    "pickle-load": "import pickle\npickle.load(f)",
    "pickle-alias": "import pickle as pk\npk.loads(b'')",
    "pickle-from-loads": "from pickle import loads",
    "pickle-star": "from pickle import *",
    "pickle-value": "import pickle\nr = pickle",
    "pickle-getattr": "import pickle\ngetattr(pickle, 'dumps')",
    "pickle-underscore": "import _pickle\n_pickle.loads(b'')",
    "pickle-local": "def f():\n    import pickle\n    return pickle.loads(b'')",
    "pickle-class-attr": "class K:\n    import pickle as pk",
    "pickle-global": "def f():\n    global pk\n    import pickle as pk",
    "pickle-attr-any-receiver": "x = trace_mod.pickle.loads(b'')",
    "pickle-attr-param": "def go(m, d):\n    return m.pickle.loads(d)",
    "pickle-string": "x = getattr(handlers, 'pickle')",
    "unpickler": "x = obj.Unpickler(f)",
    "unpickler-private": "x = obj._Unpickler",
    # B-4: unpicklers and pdb reached without pickle or pdb spelled.
    "forkingpickler": "from multiprocessing.reduction import ForkingPickler",
    "forkingpickler-private": "from multiprocessing.connection import _ForkingPickler",
    "forkingpickler-attr": "x = ctx.reducer.ForkingPickler.loads(b'')",
    "reduction-from": "from multiprocessing import reduction",
    "reduction-import": "import multiprocessing.reduction",
    "shelve": "import shelve",
    "shelf": "x = s.Shelf(d)",
    "shelf-dbfilename": "x = s.DbfilenameShelf",
    "breakpoint": "breakpoint()",
    "breakpoint-value": "b = breakpoint",
    "breakpointhook": "import sys\nsys.breakpointhook()",
    "breakpointhook-dunder": "x = sys.__breakpointhook__",
    # PY-1: timeit by member allow-list.
    "timeit": "import timeit\ntimeit.timeit('x')",
    "timeit-alias": "import timeit as ti\nti.Timer('x')",
    "timeit-from": "from timeit import timeit",
    "timeit-value": "import timeit\nt = timeit",
    # PY-2: annotation evaluators.
    "get-type-hints": "typing.get_type_hints(f)",
    "eval-str": "inspect.signature(f, eval_str=True)",
    "forwardref": "x = annotationlib.ForwardRef('x')",
    "evaluate-forward-ref": "typing.evaluate_forward_ref(r)",
    "eval-type": "typing._eval_type(t, g, l)",
    "annotation-call": 'def ann(x: "f()"):\n    pass',
    "annotation-walrus-list": 'def ann(x: "[a := b]"):\n    pass',
    "annotation-return": 'def ann() -> "f()":\n    pass',
    "annotation-variable": 'x: "f()" = 1',
    "annotation-adjacent": 'def ann(x: "f" "()"):\n    pass',
    "annotation-escaped": 'def ann(x: "f\\x28)"):\n    pass',
    "annotation-unfoldable": 'def ann(x: f"{y}"):\n    pass',
    # B-5: writes to a function's annotations dict.
    "annotations-subscript": "f.__annotations__['x'] = 's'",
    "annotations-assign": "f.__annotations__ = {}",
    "annotations-update": "f.__annotations__.update(x='s')",
    "annotations-setattr": "setattr(f, '__annotations__', {})",
    "annotations-alias": "a = f.__annotations__",
    "annotations-del": "del f.__annotations__['x']",
    # PY-3: a second instance of the module, and code objects.
    "runpy-init-globals": "import runpy\nrunpy.run_path(p, {})",
    "runpy-init-keyword": "import runpy\nrunpy.run_path(p, init_globals={})",
    "runpy-three-positional": "import runpy\nrunpy.run_module(m, None, 'x')",
    "runpy-value": "import runpy\nr = runpy.run_path",
    "runpy-splat": "import runpy\nrunpy.run_path(*a)",
    "runpy-double-splat": "import runpy\nrunpy.run_path(p, **k)",
    "runpy-from": "from runpy import run_path\nrun_path(p, {})",
    "runpy-private": "from runpy import _run_code",
    "runpy-other-member": "import runpy\nrunpy._run_module_code(c)",
    "runpy-attr": "x = spawn.runpy",
    "runpy-string": "x = 'runpy'",
    "compile": "c = compile(s, 'x', 'exec')",
    "compile-from-builtins": "from builtins import compile as cc",
    "compile-builtins-attr": "import builtins\nbuiltins.compile(s, 'x', 'exec')",
    "compile-value": "cc = compile",
    "marshal": "import marshal",
    "marshal-from": "from marshal import loads",
    "marshal-attr": "x = pstats.marshal",
    "marshal-reexport-from": "from pstats import marshal",
    "marshal-string": "x = 'marshal'",
    "get-code": "c = __spec__.loader.get_code(__name__)",
    "source-to-code": "x.source_to_code(b, p)",
    "exec-module": "x.exec_module(m)",
    "load-module": "x.load_module(n)",
    "read-code": "pkgutil.read_code(f)",
    "get-code-definition": "def get_code(self):\n    pass",
    # PY-8: the builtins that run a string, now file-wide too.
    "exec": "exec('x')",
    "eval": "eval('x')",
    "execfile": "execfile('x')",
    "exec-statement": "exec 'x'",
    "exec-value": "e = exec",
    "exec-from-builtins": "from builtins import exec as run",
    "exec-builtins-attr": "import builtins\nbuiltins.exec('x')",
    "eval-self-attr": "x = len.__self__.eval",
    "exec-builtins-string": "x = vars(builtins)['exec']",
    # A generic module name by string, in a file that acquires modules by
    # name.
    "code-by-import-module": "import importlib\nm = importlib.import_module('code')",
    # R-699-3 BLOCKING 1: no module or class binding of a code builtin
    # dominates a use, so a variable or walrus binding proves nothing.
    "compile-self-alias": "compile = compile\nc = compile(s, 'x', 'exec')",
    "compile-walrus-self-alias": "(compile := compile)\nc = compile(s, 'x', 'exec')",
    "compile-before-module-assign": "c = compile(s, 'x', 'exec')\ncompile = re.compile",
    "compile-class-alias": "class K:\n    compile = compile",
    "compile-global-redirect": (
        "def g():\n    global compile\n    compile = re.compile\n    return compile('x')"
    ),
    "breakpoint-self-alias": "breakpoint = breakpoint",
    "breakpoint-before-module-def": "breakpoint()\nbreakpoint = print",
    "compile-for-target": "for compile in [compile]:\n    compile(s, 'x', 'exec')",
    # BLOCKING 2: a from-import of a checked module's name out of any module
    # binds the module itself.
    "pickle-from-reexport": "from logging.handlers import pickle as pk\nx = pk.loads(b'')",
    "pickle-from-reexport-local": (
        "def f():\n    from pickletools import pickle\n    return pickle.loads(b'')"
    ),
    "pickle-from-reexport-value": "from tracemalloc import pickle\np = pickle",
    "pickle-from-relative": "from . import pickle\nx = pickle.loads(b'')",
    "runpy-from-reexport": (
        "from multiprocessing.spawn import runpy\nrunpy.run_path(p, {'helper': len}, 'x')"
    ),
    "timeit-from-reexport": "from somewhere import timeit\ntimeit.timeit('x')",
    "trace-from-stdlib": "from logging import trace",
    # BLOCKING 3: generic module names in a dotted constant, by keyword and
    # through the string resolvers.
    "code-import-module-keyword": (
        "import importlib\nm = importlib.import_module(name='code')"
    ),
    "code-dunder-import-keyword": "m = __import__(name='code')",
    "code-resolve-name-colon": (
        "import pkgutil\nm = pkgutil.resolve_name('code:InteractiveInterpreter')"
    ),
    "code-resolve-name-lone": "import pkgutil\nm = pkgutil.resolve_name('code')",
    "code-resolve-name-from": "from pkgutil import resolve_name\nm = resolve_name('code')",
    "timeit-pydoc-locate": "import pydoc\nf = pydoc.locate('timeit.timeit')",
    "timeit-dictconfig-factory": (
        "logging.config.dictConfig({'filters': {'f': {'()': 'timeit.timeit'}}})"
    ),
    "profile-factory-lone": "d = {'()': 'profile'}",
    "trace-dotted-constant": "x = 'trace.Trace'",
    "code-dotted-dunder": "x = 'code.__builtins__'",
    "timeit-colon-constant": "x = ['timeit:timeit']",
    # BLOCKING 4: the dispatchers evaluate string annotation values.
    "singledispatch": "from functools import singledispatch",
    "singledispatchmethod-attr": "m = functools.singledispatchmethod(f)",
    # SHOULD 1: builtins reached through ``getmodule`` or a module acquired
    # by a computed name.
    "exec-getmodule": "import inspect\ninspect.getmodule(len).exec('x')",
    "exec-import-module-computed": (
        "import importlib\nimportlib.import_module(len.__module__).exec('x')"
    ),
    "exec-sys-modules-computed": "import sys\nsys.modules[len.__module__].exec('x')",
    "eval-modules-get-computed": "import sys\nsys.modules.get(n).eval('x')",
    "compile-attr-unproven-receiver": "import builtins\nx = builtins.len\np = rx.compile('x')",
    # R-699-5 BLOCKING 1: a phantom binding (the Python 2 list-comprehension
    # leak, ``except A, B:``, a type-parameter bound or constraint) proves
    # nothing; CPython 3.14 runs the builtin or the module.
    "exec-listcomp-leak": "def g():\n    [exec for exec in [print]]\n    exec('x')",
    "eval-listcomp-leak": "def g():\n    [eval for eval in [print]]\n    eval('x')",
    "exec-listcomp-first-iterable": (
        "def g():\n    [x for x in [exec('x')] for exec in [print]]"
    ),
    "exec-except-comma": (
        "def g():\n    try:\n        pass\n    except KeyError, exec:\n"
        "        pass\n    exec('x')"
    ),
    "exec-tparam-bound": "def g[T: exec]():\n    exec('x')",
    "compile-tparam-constraints": (
        "def g[T: (compile, int)]():\n    return compile(s, 'x', 'exec')"
    ),
    "exec-class-tparam-bound": "class K[T: exec]:\n    exec('x')",
    "pickle-listcomp-phantom": (
        "import pickle\n\n\ndef g():\n    [pickle for pickle in []]\n"
        "    return pickle.loads(b'')"
    ),
    "pickle-alias-listcomp-phantom": (
        "import pickle as pk\n\n\ndef g():\n    [pk for pk in []]\n"
        "    return pk.loads(b'')"
    ),
    "pickle-except-comma-phantom": (
        "import pickle\n\n\ndef g():\n    try:\n        pass\n"
        "    except KeyError, pickle:\n        pass\n    return pickle.loads(b'')"
    ),
    "pickle-tparam-phantom": (
        "import pickle\n\n\ndef g[T: pickle]():\n    return pickle.loads(b'')"
    ),
    "timeit-listcomp-phantom": (
        "import timeit\n\n\ndef g():\n    [timeit for timeit in []]\n"
        "    return timeit.timeit(s, number=1)"
    ),
    # R-699-5 BLOCKING 2: a resolver's constant fires on any string-code
    # module name among its parts, before the dotted-name gate; entry points
    # are resolvers.
    "timeit-resolve-name-newline": (
        "import pkgutil\nf = pkgutil.resolve_name('timeit:timeit\\n')"
    ),
    "timeit-locate-double-dot": "import pydoc\nf = pydoc.locate('timeit..timeit')",
    "timeit-locate-leading-dot": "import pydoc\nf = pydoc.locate('.timeit.timeit')",
    "timeit-locate-trailing-dot": "import pydoc\nf = pydoc.locate('timeit.timeit.')",
    "timeit-dictconfig-ext": "d = {'()': 'ext://timeit.timeit'}",
    "code-resolve-name-colon-only": "import pkgutil\nm = pkgutil.resolve_name('code:')",
    "pickle-resolve-name-newline": (
        "import pkgutil\nf = pkgutil.resolve_name('pickle:loads\\n')"
    ),
    "timeit-entrypoint-spaces": (
        "from importlib.metadata import EntryPoint\n"
        "f = EntryPoint(name='x', value='timeit : timeit', group='g').load()"
    ),
    "timeit-entrypoint-extras": (
        "from importlib.metadata import EntryPoint\n"
        "f = EntryPoint(name='x', value='timeit:timeit [x]', group='g').load()"
    ),
    "timeit-entrypoint-positional": (
        "from importlib import metadata\n"
        "f = metadata.EntryPoint('x', 'timeit : timeit', 'g').load()"
    ),
    "code-entrypoint-module-name": (
        "import pkg_resources\n"
        "f = pkg_resources.EntryPoint('x', module_name='code', attrs=('interact',))"
    ),
    "timeit-entrypoint-parse": (
        "import pkg_resources\n"
        "f = pkg_resources.EntryPoint.parse('x = timeit : timeit').load()"
    ),
    # R-699-5 SHOULD 1: a from-import of ``code``, ``trace`` or ``profile``
    # out of a non-stdlib module is checked against the closed allow-list.
    "code-project-reexport": "from compat import code\nx = code.InteractiveInterpreter()",
    "trace-package-reexport": "from pkg import trace\ntrace.Trace(count=0).run(s)",
    "profile-relative-reexport": "from .compat import profile\nprofile.run(s)",
    "trace-third-party-table-attribute": "from opentelemetry import trace\nx = trace.Trace",
    "trace-reexport-passed": "from opentelemetry import trace\nf(trace)",
    "trace-reexport-alias": "from opentelemetry import trace\nt = trace",
    "trace-reexport-getattr": "from opentelemetry import trace\nx = getattr(trace, n)",
    "trace-reexport-subscript": "from opentelemetry import trace\nx = trace[0]",
    "code-reexport-dunder": "from compat import code\nx = code.__dict__",
    "profile-reexport-decorator": (
        "from line_profiler import profile\n\n\n@profile\ndef f():\n    pass"
    ),
    "trace-reexport-class-scope": "class K:\n    from opentelemetry import trace",
    "code-reexport-local-alias": (
        "def g():\n    from compat import code as c\n    return c.interact()"
    ),
    # R-699-5 NIT: CPython's ``test`` package is standard library.
    "profile-from-test-package": "from test.test_profile import profile",
    # R-699-6: every constant among the arguments of ``import_module`` or
    # ``__import__`` is an acquisition position. An empty name after the dots
    # resolves to the ``package`` argument or to ``__package__``/``__name__``
    # in ``globals``; CPython 3.14 returns the stdlib module and runs the
    # payload (i10, i13, i14).
    "trace-import-module-package": (
        "import importlib\nm = importlib.import_module('.', 'trace')"
    ),
    "code-import-module-package-dotted": (
        "import importlib\nm = importlib.import_module('..', 'code.x')"
    ),
    "timeit-import-module-package-keyword": (
        "import importlib\nm = importlib.import_module('.', package='timeit')"
    ),
    "profile-import-module-from-package": (
        "from importlib import import_module\nm = import_module('.', 'profile')"
    ),
    "trace-dunder-import-globals-package": (
        "m = __import__('', {'__package__': 'trace'}, None, [], 1)"
    ),
    "profile-dunder-import-globals-name": (
        "m = __import__('', {'__name__': 'profile.x'}, None, [], 1)"
    ),
    "code-dunder-import-globals-keyword": (
        "import importlib\n"
        "m = importlib.__import__('', globals={'__package__': 'code'}, level=1)"
    ),
    # R-699-6: ``name=`` still counts for a string resolver.
    "code-resolve-name-keyword": "import pkgutil\nm = pkgutil.resolve_name(name='code')",
}


@pytest.mark.parametrize("case", sorted(STRING_CODE_FORMS))
def test_string_code_fails_closed_file_wide(case: str) -> None:
    """Every string-code trigger makes every lookup of the file dynamic,
    function scopes included (#699 PY-8 and B-2)."""
    source = STRING_CODE_FORMS[case] + "\n\n\n" + LOCAL_PROOF
    assert reason(source) == "dynamic-scope", case
    module = (
        STRING_CODE_FORMS[case]
        + "\n\n\n"
        + HELPER
        + "def use():\n    return helper()\n"
    )
    assert reason(module) == "dynamic-scope", case


# Uses on the allow-lists, lookalikes and the file's own bindings: the
# function-local proof and a module-level proof both stand.
STRING_CODE_CONTROLS: dict[str, str] = {
    "pickle-dumps": "import pickle\nx = pickle.dumps(1)",
    "pickle-alias-constant": "import pickle as pk\nx = pk.HIGHEST_PROTOCOL",
    "pickle-from-safe": "from pickle import dumps, PicklingError",
    "pickle-base-class": "import pickle\n\n\nclass E(pickle.PickleError):\n    pass",
    "pickle-local-name": "pickle = None\nx = pickle",
    "pickle-parameter-shadow": "import pickle\n\n\ndef g(pickle):\n    return pickle.loads(1)",
    "pickle-attr-target": "o.pickle = 1",
    "timeit-default-timer": "import timeit\nx = timeit.default_timer()",
    "timeit-from-default-timer": "from timeit import default_timer",
    "runpy-run-path": "import runpy\nrunpy.run_path('x')",
    "runpy-run-module-keywords": (
        "import runpy\nrunpy.run_module('m', run_name='y', alter_sys=True)"
    ),
    "runpy-from-run-path": "from runpy import run_path\nrun_path('x', run_name='y')",
    "re-compile-local": "def g():\n    from re import compile\n    return compile('x')",
    "re-compile-attr": "import re\np = re.compile('x')",
    "breakpoint-local": "def g():\n    breakpoint = print\n    breakpoint()",
    "eval-method": "self.eval()",
    "exec-method": "model.exec()",
    "attributes-named-code": "e = types.SimpleNamespace(code=1, trace=2)\nx = (e.code, e.trace)",
    "sibling-code": "from . import code",
    "otel-trace": "from opentelemetry import trace",
    "third-party-marshal": "from flask_restful import marshal\nx = marshal(d, f)",
    "json-loads": "import json\nx = json.loads('1')",
    "annotations-get": "x = g.__annotations__.get('x')",
    "annotations-in": "y = 'x' in g.__annotations__",
    "annotations-read": "z = g.__annotations__['x']",
    "annotation-strings": (
        'def ann(x: "list[int]", y: "typing.Optional[str]" = None) -> "None":\n'
        "    pass"
    ),
    "generic-strings": "x = {'code': 1, 'trace': 2, 'profile': 3, 'timeit': 4}",
    "prose-strings": "msg = 'runpy.run_path or pdb.set_trace: refused'",
    # R-699-3: function-scope bindings of a code builtin dominate the use.
    "compile-local-variable": "def g():\n    compile = str\n    return compile(1)",
    # A from-import of a checked module's name on its allow-list.
    "pickle-from-reexport-dumps": "from logging.handlers import pickle\nx = pickle.dumps(1)",
    "runpy-from-reexport-plain": "from multiprocessing.spawn import runpy\nrunpy.run_path('x')",
    # A generic word that is no acquisition, and an acquisition by constant.
    "generic-name-keyword": "x = f(name='code')",
    # Dotted constants whose second component no generic module has: file
    # names and other packages' members (this repository's
    # ``tests/test_governed_scope.py``, Code-Index-MCP's ``baml_sdk``).
    "generic-file-names": (
        "x = ['trace.log', 'code.py', 'code:fixture', 'profile.json', 'trace.Options']"
    ),
    "timeit-default-timer-string": "x = 'timeit.default_timer'",
    "generic-factory-other": "d = {'()': 'json.JSONDecoder', 'code': 'x'}",
    # R-699-5 SHOULD 1: a non-stdlib from-import of ``code``, ``trace`` or
    # ``profile`` whose every use reads an attribute the stdlib module lacks.
    "otel-trace-get-tracer": (
        "from opentelemetry import trace\ntracer = trace.get_tracer(__name__)"
    ),
    "otel-trace-members": (
        "from opentelemetry import trace\n"
        "x = (trace.Span, trace.StatusCode.OK, trace.set_tracer_provider)"
    ),
    "project-code-attribute": "from .models import code\nx = code.VALUE",
    "otel-trace-local": (
        "def g():\n    from opentelemetry import trace\n    return trace.get_tracer(n)"
    ),
}


@pytest.mark.parametrize("case", sorted(STRING_CODE_CONTROLS))
def test_string_code_controls_still_resolve(case: str) -> None:
    source = STRING_CODE_CONTROLS[case] + "\n\n\n" + LOCAL_PROOF
    assert proof_text(source) == ["def helper():\n        return 1"], case
    module = (
        STRING_CODE_CONTROLS[case]
        + "\n\n\n"
        + HELPER
        + "def use():\n    return helper()\n"
    )
    assert proof_text(module) == PROOF, case


# R-699-3 controls in files whose module-scope lookups main already makes
# dynamic (a mention of ``builtins`` or ``X.modules``): the function-local
# proof stands.
STRING_CODE_LOCAL_CONTROLS: dict[str, str] = {
    # ``re.compile`` on a proven ``re`` import, in a file that reaches the
    # builtins namespace (cost NIT).
    "re-compile-builtins-reach": (
        "def g():\n    import builtins\n    import re\n"
        "    return builtins.len, re.compile('x')"
    ),
    "re-compile-alias-builtins-reach": (
        "def g():\n    import builtins\n    import re as rx\n"
        "    return builtins.len, rx.compile('x')"
    ),
    # A module acquired by its own name or a constant is not ``builtins``.
    "sys-modules-own-name": "def g(sys, m):\n    return sys.modules[__name__], m.eval()",
    "sys-modules-constant": "def g(sys, m):\n    return sys.modules['json'], m.eval()",
    "modules-get-constant": "def g(sys, m):\n    return sys.modules.get('json'), m.eval()",
    # R-699-5 BLOCKING 2: entry points and resolvers given other modules
    # (a resolver or loader mention already makes module scope dynamic).
    "entrypoint-other-module": (
        "from importlib.metadata import EntryPoint\n"
        "f = EntryPoint(name='code', value='pkg.cli : main', group='g').load()"
    ),
    "resolver-other-module": "import pkgutil\nf = pkgutil.resolve_name('json:loads\\n')",
}


@pytest.mark.parametrize("case", sorted(STRING_CODE_LOCAL_CONTROLS))
def test_string_code_local_controls_still_resolve(case: str) -> None:
    source = STRING_CODE_LOCAL_CONTROLS[case] + "\n\n\n" + LOCAL_PROOF
    assert proof_text(source) == ["def helper():\n        return 1"], case


@pytest.mark.parametrize(
    "form",
    [
        "def g(eval):\n    return eval(1)",
        "def g():\n    eval = str\n    return eval(1)",
        "def g(exec):\n    return exec('x')",
        # R-699-5: a real binding beside a phantom one proves; so does a
        # type parameter's own name (a ``TypeVar``, not the builtin).
        "def g():\n    eval = str\n    [eval for eval in []]\n    return eval(1)",
        "def g():\n    exec = print\n    [exec for exec in []]\n    return exec('x')",
        "def g[exec]():\n    return exec('x')",
        "def g[T: int, *exec]():\n    return exec('x')",
    ],
)
def test_own_bindings_of_code_builtins_leave_function_proofs_alone(form: str) -> None:
    """The use-site lookup proves the file's own binding, so the builtin is
    not used. (Any mention of ``eval`` outside an attribute already makes
    module-scope lookups dynamic, as on main.)"""
    assert proof_text(form + "\n\n\n" + LOCAL_PROOF) == [
        "def helper():\n        return 1"
    ]


@pytest.mark.parametrize(
    "form",
    [
        "from re import compile\np = compile('x')",
        "compile = re.compile\np = compile('x')",
        "(compile := re.compile)\np = compile('x')",
    ],
)
def test_module_level_binding_of_a_code_builtin_is_builtin_shadow(form: str) -> None:
    """A module-level import, variable or walrus binding shadows the builtin
    only once it runs: a call that runs first gets the builtin ``compile``,
    so the use fails closed (R-699-3 BLOCKING 1, ``ctl_module_compile_re``
    flips). In a function the binding is a local."""
    assert reason(form + "\n\n\n" + LOCAL_PROOF) == "dynamic-scope", form


@pytest.mark.parametrize(
    "form",
    [
        "exec(\"import sys; sys._getframe(1).f_locals['helper'] = len\")",
        "import pickle\n    pickle.loads(payload)",
        "type(f)(compile(src, '<s>', 'exec'), {})()",
        "import marshal\n    type(f)(marshal.loads(data), {})()",
        "import timeit\n    timeit.timeit(src, number=1)",
    ],
)
def test_string_code_inside_the_function_defeats_its_own_proof(form: str) -> None:
    """``sc_exec_frame_local`` and the ``x8_*`` trees: the trigger sits in
    the function whose local the string code writes."""
    source = (
        "def f():\n    def helper():\n        return 1\n    "
        + form
        + ("\n    return helper()\n")
    )
    assert reason(source) == "dynamic-scope", form


def test_mock_scoped_computed_getters_fail_closed() -> None:
    """Plan PY-5 (Z-4): in a file that imports or aliases the mock module,
    ``patch`` or a pytest-mock fixture, a computed attribute read may return
    the file's own ``patch``. Module-scope lookups fail closed."""
    forms = (
        "def run(m):\n    getattr(m, chr(80))",
        "def run(m):\n    getattr(m, 'patc' + chr(104))",
        "g = getattr",
        "import operator\noperator.attrgetter(n)(m)",
        "from operator import attrgetter as ag",
        "import operator\noperator.methodcaller(n)(m)",
        "import inspect\ninspect.getattr_static(m, n)",
        "def run(m, n):\n    type.__getattribute__(m, n)",
        "def run(m, n):\n    m.__getattribute__(n)",
        "import inspect\nx = inspect.getmembers(m)",
        "def run(m):\n    for k in dir(m):\n        getattr(m, k)",
    )
    for prefix in ("from unittest.mock import patch\n", "from unittest import mock\n"):
        for form in forms:
            source = (
                prefix + form + "\n\n\n" + HELPER + "def use():\n    return helper()\n"
            )
            assert reason(source) == "dynamic-scope", (prefix, form)
    fixture = "def test_x(mocker, n):\n    getattr(mocker, n)\n\n\n"
    assert reason(fixture + HELPER + "def use():\n    return helper()\n") == (
        "dynamic-scope"
    )


@pytest.mark.parametrize(
    "form",
    [
        "from unittest import mock\nx = getattr(o, 'name', None)",
        "from unittest import mock\nimport operator\nx = operator.attrgetter('a.b')(o)",
        "from unittest import mock\nfrom operator import attrgetter",
        "from unittest import mock\nx = mock.Mock()",
        "def run(m, n):\n    return getattr(m, n)",
        "import inspect\nx = inspect.getmembers(m)",
        "from unittest import mock\n\n\ndef run(getattr, m, n):\n    return getattr(m, n)",
    ],
)
def test_computed_getters_outside_mock_files_or_constant_still_resolve(
    form: str,
) -> None:
    source = form + "\n\n\n" + HELPER + "def use():\n    return helper()\n"
    assert proof_text(source) == PROOF, form


def test_installed_builtins_never_prove_at_module_level() -> None:
    """Plan PY-4: ``gettext.install()`` and ``sys.displayhook`` put these
    names into ``builtins``; until a module-level definition runs, the name
    is that builtin (``builtin-shadow``). A function-local one still
    proves."""
    assert (
        frozenset({"_", "gettext", "ngettext", "pgettext", "npgettext"})
        == py_scope.INSTALLED_BUILTINS
    )
    assert not py_scope.INSTALLED_BUILTINS & py_scope.BUILTINS
    for name in sorted(py_scope.INSTALLED_BUILTINS):
        source = (
            f"def use():\n    return {name}('x')\n\n\nuse()\n\n\n"
            f"def {name}(s):\n    return s\n"
        )
        assert reason(source, name) == "builtin-shadow", name
        imported = f"from m import {name}\n\n\ndef use():\n    return {name}('x')\n"
        assert reason(imported, name) == "builtin-shadow", name
        local = f"def use():\n    def {name}(s):\n        return s\n    return {name}('x')\n"
        assert proof_text(local, name) == [f"def {name}(s):\n        return s"]


def test_installed_builtins_pin_matches_the_interpreter() -> None:
    """The names ``install`` accepts on the running interpreter, and the one
    ``sys.displayhook`` writes, are exactly ``INSTALLED_BUILTINS``."""
    import subprocess
    import sys

    probe = (
        "import builtins, gettext, sys\n"
        "before = set(dir(builtins))\n"
        "names = ['gettext', 'ngettext', 'pgettext', 'npgettext', 'lgettext',\n"
        "         'lngettext', 'dgettext', 'dngettext', 'install', 'other']\n"
        "for n in names:\n"
        "    try:\n"
        "        gettext.NullTranslations().install(names=[n])\n"
        "    except Exception:\n"
        "        pass\n"
        "del builtins._\n"
        "import io\nout, sys.stdout = sys.stdout, io.StringIO()\n"
        "sys.displayhook(1)\nsys.stdout = out\n"
        "print(*sorted(set(dir(builtins)) - before))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", probe],
        capture_output=True,
        text=True,
        check=True,
    )
    assert frozenset(result.stdout.split()) == py_scope.INSTALLED_BUILTINS


def test_generic_module_attributes_match_the_interpreter() -> None:
    """Every non-dunder attribute of ``code``, ``profile``, ``timeit`` and
    ``trace`` on the running interpreter is listed (``timeit.default_timer``
    is on ``timeit``'s member allow-list instead)."""
    import importlib

    for name, listed in py_scope._GENERIC_MODULE_ATTRIBUTES.items():
        module = importlib.import_module(name)
        actual = {attribute for attribute in dir(module) if not _dunder15(attribute)}
        if name == "timeit":
            actual.discard("default_timer")
        assert actual <= listed, (name, sorted(actual - listed))
    assert set(py_scope._GENERIC_MODULE_ATTRIBUTES) == set(
        py_scope._GENERIC_MODULE_STRINGS
    )


def _dunder15(name: str) -> bool:
    return name.startswith("__") and name.endswith("__")


def test_string_code_lists_are_pinned() -> None:
    """Dropping or adding a name changes these sets; each name is tested in
    ``STRING_CODE_FORMS`` or below."""
    assert frozenset(
        {
            "cProfile", "bdb", "pdb", "_pyprofile", "codeop", "doctest",
            "fileConfig", "Unpickler", "_Unpickler", "ForkingPickler",
            "_ForkingPickler", "shelve", "Shelf", "DbfilenameShelf",
            "BsdDbShelf", "breakpointhook", "__breakpointhook__",
            "get_type_hints", "eval_str", "ForwardRef",
            "evaluate_forward_ref", "_eval_type", "get_code",
            "source_to_code", "exec_module", "load_module", "read_code",
            "singledispatch", "singledispatchmethod",
        }
    ) == py_scope._STRING_CODE_NAMES  # fmt: skip
    assert (
        frozenset(
            {"cProfile", "profile", "bdb", "pdb", "trace", "code", "codeop", "doctest"}
        )
        == py_scope._STRING_CODE_MODULES
    )
    assert (
        frozenset({"exec", "eval", "execfile", "compile", "breakpoint"})
        == py_scope._CODE_BUILTINS
    )
    assert dict(py_scope._CHECKED_MODULES) == {
        "pickle": py_scope._PICKLE_SAFE,
        "_pickle": py_scope._PICKLE_SAFE,
        "timeit": frozenset({"default_timer"}),
        "runpy": frozenset({"run_path", "run_module"}),
        "gc": py_scope._GC_SAFE,
    }
    assert frozenset(
        {
            "dumps", "dump", "Pickler", "PickleBuffer", "HIGHEST_PROTOCOL",
            "DEFAULT_PROTOCOL", "PickleError", "PicklingError", "UnpicklingError",
        }
    ) == py_scope._PICKLE_SAFE  # fmt: skip
    assert frozenset({"run_name", "alter_sys"}) == py_scope._RUNPY_KEYWORDS
    assert frozenset(
        {"builtins", "__builtins__", "__builtin__", "bltns", "__self__",
         "f_builtins", "getmodule"}
    ) == py_scope._BUILTINS_REACH  # fmt: skip
    assert frozenset({"exec", "eval", "execfile"}) == py_scope._LEGACY_EVALUATORS
    assert frozenset({"code", "trace", "profile", "timeit"}) == (
        py_scope._GENERIC_MODULE_STRINGS
    )
    assert frozenset({"resolve_name", "locate", "safeimport"}) == (
        py_scope._STRING_RESOLVERS
    )
    # B-1: every code-object name is also a Tier 1 file-wide name.
    assert py_scope._CODE_OBJECT_NAMES <= py_scope._FILE_WIDE_NAMES


@pytest.mark.parametrize(
    "name",
    sorted(py_scope._STRING_CODE_NAMES),
)
def test_each_string_code_name_counts_in_every_position(name: str) -> None:
    for mention in (f"x = obj.{name}", f"x = '{name}'", f"f({name}=1)"):
        source = mention + "\n\n\n" + LOCAL_PROOF
        assert reason(source) == "dynamic-scope", (name, mention)


# The standard library's re-exports of a string-code helper (module globals
# and class attributes), found by importing every 3.14 stdlib module
# (``scripts/scan_stdlib_string_code_reexports.py``). Each still holds on the
# running interpreter, and each spelling fails closed.
STDLIB_REEXPORTS = (
    ("cProfile", "_pyprofile", "profile"),
    ("pdb", "bdb", "bdb"),
    ("pdb", "code", "code"),
    ("pdb", "codeop", "codeop"),
    ("traceback", "codeop", "codeop"),
    ("doctest", "pdb", "pdb"),
    ("logging.handlers", "pickle", "pickle"),
    ("multiprocessing.reduction", "pickle", "pickle"),
    ("pickletools", "pickle", "pickle"),
    ("trace", "pickle", "pickle"),
    ("tracemalloc", "pickle", "pickle"),
    ("multiprocessing.spawn", "runpy", "runpy"),
    ("pstats", "marshal", "marshal"),
    ("profile", "marshal", "marshal"),
    ("modulefinder", "marshal", "marshal"),
    ("zipimport", "marshal", "marshal"),
    ("shelve", "Unpickler", "pickle.Unpickler"),
    ("multiprocessing.reduction", "ForkingPickler.loads", "pickle.loads"),
    ("multiprocessing.connection", "_ForkingPickler.loads", "pickle.loads"),
    ("multiprocessing.queues", "_ForkingPickler.loads", "pickle.loads"),
    ("multiprocessing.sharedctypes", "_ForkingPickler.loads", "pickle.loads"),
    ("concurrent.interpreters._queues", "pickle", "pickle"),
    ("importlib._bootstrap_external", "marshal", "marshal"),
)


@pytest.mark.parametrize(("module", "attribute", "target"), STDLIB_REEXPORTS)
def test_stdlib_reexports_hold_and_fail_closed(
    module: str, attribute: str, target: str
) -> None:
    import importlib

    owner: Any = importlib.import_module(module)
    for part in attribute.split("."):
        owner = getattr(owner, part)
    head, _, member = target.partition(".")
    expected: Any = importlib.import_module(head)
    if member:
        expected = getattr(expected, member)
    assert owner is expected, (module, attribute)
    alias = module.replace(".", "_")
    spelled = f"import {module} as {alias}\nx = {alias}.{attribute}"
    if attribute == "code":
        spelled = f"import {module} as {alias}\nx = {alias}.code.InteractiveConsole"
    assert reason(spelled + "\n\n\n" + LOCAL_PROOF) == "dynamic-scope", spelled
    # R-699-3 BLOCKING 2: the from-import of the same object, used off the
    # module's allow-list, fails closed too.
    first, _, rest = attribute.partition(".")
    imported = f"from {module} import {first} as _r\nx = _r.{rest or 'loads'}"
    if first == "code":
        imported = f"from {module} import code as _r\nx = _r.InteractiveConsole"
    assert reason(imported + "\n\n\n" + LOCAL_PROOF) == "dynamic-scope", imported


# Runtime-traced trees (CPython 3.14.10). ``a.py`` calls ``helper``; ``b.py``
# holds a second definition so the off-mode edge is ambiguous. Each prints
# ``runtime: 2`` (``len`` ran) while main proved ``a.py``'s own ``helper``.
# The trace and the full corpus (106 S2 trees from the plan and both plan
# reviews) are in the PR's evidence.
S2_B = "def helper(s):\n    return 'B'\n"
S2_G = "def helper(s):\n    return 'DEF'\n\n\ndef run():\n    return helper('ab')\n\n\n"
S2_LOCAL = (
    "def run():\n    def helper(s):\n        return 'DEF'\n\n    {body}\n"
    "    return helper('ab')\n\n\n"
)
S2_FRAME = "import sys; sys._getframe(1).f_locals['helper'] = len"
S2_TRACED: dict[str, str] = {
    "sc_cprofile_run": "import cProfile\n\n\n"
    + S2_G
    + "cProfile.run('helper = len')\n",
    "sc_pickle_main_dict": "import pickle\n\n\n"
    + S2_G
    + "D = dict(helper=len)\npickle.loads(b'c__main__\\n__dict__\\n.').update(D)\n",
    "sc_pickle_via_trace_attr": "import trace\n\n\n"
    + S2_G
    + "D = dict(helper=len)\ntrace.pickle.loads(b'c__main__\\n__dict__\\n.').update(D)\n",
    "sc_timeit_from": "from timeit import timeit as T\n\n\n"
    + S2_G
    + "T('import __main__ as m; m.helper = len', number=1)\n",
    "sc_inspect_get_annotations": "import inspect\n\n\n"
    + S2_G
    + "def ann(x: \"__import__('__main__').__setattr__('helper', len)\" = 0):\n"
    "    pass\n\n\ninspect.get_annotations(ann, eval_str=True)\n",
    "sc_singledispatch_string_annotation": "import functools\n\n\n"
    + S2_G
    + "@functools.singledispatch\ndef disp(x):\n    pass\n\n\n@disp.register\n"
    "def _d(x: \"globals().__setitem__('helper', len) or int\"):\n    pass\n",
    "x2_singledispatch_assigned_ann": "import functools\n\n\n"
    + S2_G
    + "@functools.singledispatch\ndef sd(x):\n    pass\n\n\ndef g(x: int):\n    pass\n\n\n"
    "g.__annotations__['x'] = \"__import__('__main__').__setattr__('helper', len) or int\"\n"
    "sd.register(g)\n",
    "sc_compile_functype": S2_G
    + "type(run)(compile('import __main__ as m; m.helper = len', '<s>', 'exec'), {})()\n",
    "si_loader_get_code": "def run():\n    return helper('ab')\n\n\n"
    "if __name__ == 'x':\n    pass\nelse:\n"
    "    type(run)(__spec__.loader.get_code(__name__), "
    "{'helper': len, '__name__': 'x'})()\n\n\ndef helper(s):\n    return 'DEF'\n",
    "rf_runpy_init_globals": "import runpy\n\n\ndef run():\n    return helper('ab')\n\n\n"
    "if __name__ != 'x':\n"
    "    runpy.run_path(__file__, init_globals={'helper': len}, run_name='x')\n\n\n"
    "def helper(s):\n    return 'DEF'\n",
    "x1_breakpoint_stdin": "import io\nimport sys\n\n\n"
    + S2_G
    + "sys.stdin = io.StringIO('helper = len\\ncontinue\\n')\nbreakpoint()\n",
    "sc_exec_frame_local": S2_LOCAL.format(body=f'exec("{S2_FRAME}")'),
    "sol_exec_import_alias": "from builtins import exec as execute\n\n\n"
    + S2_LOCAL.format(body=f'execute("{S2_FRAME}")'),
    "x8_compile_functype_frame_local": S2_LOCAL.format(
        body=f"type(run)(compile(\"{S2_FRAME}\", '<s>', 'exec'), {{}})()"
    ),
    "z4_getattr_concat": "from unittest.mock import patch\n\n\n"
    "def helper(s):\n    return 'DEF'\n\n\ndef run(m):\n"
    "    getattr(m, 'patc' + chr(104))(__name__ + '.helper', len).start()\n"
    "    return helper('ab')\n",
}


S2_B_LOCAL = (
    "def other():\n    def helper(s):\n        return 'B'\n\n    return helper\n"
)


@pytest.mark.parametrize("case", sorted(S2_TRACED))
def test_s2_traced_routes_keep_their_off_mode_edge(tmp_path: Path, case: str) -> None:
    local = "    def helper(s):" in S2_TRACED[case]
    root = _tree(
        tmp_path, {"a.py": S2_TRACED[case], "b.py": S2_B_LOCAL if local else S2_B}
    )
    off = extract_symbol_graph(root)
    edge = _helper_edge(off)
    assert edge["resolution"] == "ambiguous", "the case must start ambiguous"
    assert extract_symbol_graph(root, call_resolution="name") == off
    for mode in ("structural", "imports"):
        on = extract_symbol_graph(root, call_resolution=mode)
        assert _helper_edge(on) == edge, (case, mode)


def test_s2_installed_builtin_route_keeps_its_off_mode_edge(tmp_path: Path) -> None:
    """``rf_gettext_install``: CPython 3.14.10 prints ``runtime: ab``
    (gettext's ``_`` ran) while main proved the file's own ``_``."""
    a_py = (
        "import gettext\n\n\ndef run():\n    return _('ab')\n\n\n"
        "gettext.install('x')\nprint('runtime:', run())\n\n\n"
        "def _(s):\n    return 'DEF'\n"
    )
    root = _tree(tmp_path, {"a.py": a_py, "b.py": "def _(s):\n    return 'B'\n"})
    off = extract_symbol_graph(root)
    edge = _helper_edge(off, "_")
    assert edge["resolution"] == "ambiguous"
    for mode in ("structural", "imports"):
        on = extract_symbol_graph(root, call_resolution=mode)
        assert _helper_edge(on, "_") == edge, mode


# ---------------------------------------------------------------------------
# treesitter-chunker#707: a function-local alias of a sensitive value is
# reachable when the function's locals may be read as a dict. A bare
# ``locals``/``vars`` already makes the file dynamic (``_DYNAMIC_NAMES``);
# these spellings did not: ``client.locals()`` may be the builtin (any module
# can re-export it) and returns ``run``'s locals, ``p`` among them.
@pytest.mark.parametrize(
    "reader",
    [
        "client.locals()",
        "client.vars()",
        "getattr(client, 'locals')()",
        "client.__dict__['vars']()",
    ],
)
def test_issue707_locals_reader_makes_local_alias_reachable(reader: str) -> None:
    for pre, value in (FOLD23_VALUES["patch"], FOLD23_VALUES["mocker"]):
        stmt = f"p = {value}\n    client.use({reader})"
        source = FOLD22_T.format(pre=pre, stmt=stmt)
        assert reason(source) == "dynamic-scope", (value, reader)


@pytest.mark.parametrize(
    "stmt",
    [
        "p = mock.patch\n    client.use(client.vars_())",
        "p = mock.patch\n    client.use(client.local())",
        "p = mock.patch\n    client.use(client.get('locals_'))",
    ],
)
def test_issue707_other_readers_keep_the_local_alias_safe(stmt: str) -> None:
    source = FOLD22_T.format(pre=FOLD23_MOCK, stmt=stmt)
    assert proof_text(source) == ["def helper(*a):\n    return 1"], stmt
