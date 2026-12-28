"""TypeScript code that the grammar hides in a regular expression (#1063)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from chunker._internal import unread_regex
from chunker._internal.unread_regex import unread_regexes
from chunker.boundary import dumps_boundary_ir, extract_boundary_ir
from chunker.parser import get_parser

if TYPE_CHECKING:
    from pathlib import Path

HIDDEN = [
    ("const r = f<T> / b() / (x);", "/ b() /"),
    ("const r = f<A<T>> / b() / (x);", "/ b() /"),
    ("const r = f<T.U> / b() / (x);", "/ b() /"),
    ("const r = await f<T> /b()/ (x);", "/b()/"),
    ("g(a<b, c> / d() / (e));", "/ d() /"),
    ("const r = f<T>\n// note\n / b() / (x);", "/ b() /"),
    ("const r = f<T> /* note */ / b() / (x);", "/ b() /"),
    ("const r = f<T>\u00a0/ b() / (x);", "/ b() /"),
    ("class A { m() { return this.f<T> / b() / (x); } }", "/ b() /"),
    ("const r = `${f<T> / b() / (x)}`;", "/ b() /"),
    ("const r = f<T> / b[/x/] / (x);", "/ b[/x/] /"),
    # The grammar cannot read these type arguments, also before "*".
    ('const r = f<import("x").T<U>> / b() / (x);', "/ b() /"),
    ("const r = f<import('x').T<U> & Y> / b() / (x);", "/ b() /"),
    # Without the first division, the place would be in another regular expression.
    ("const r = f<T> / g<U> / b() / (x);", "/ b() /"),
]
READ = [
    "const r = (f<T>) / b() / (x);",
    "const r = f<T> / b();",
    "const r = f<T> / b() / 2;",
    "const r = f<T>(x) / b() / (c);",
    "const r = a > /b/.test(x);",
    "const r = a >> /b/ (x);",
    "const r = a < b && c > /x/.exec(s)[1];",
    "const r = a < b || c > /[(]/.exec(s)[0];",
    "const f = <T,>(x: T) => /re/.test(x);",
    "type A = B<C>; /re/.test(x);",
    "const r = b >= /x/;",
    "const r = a < b > /=x/.exec(s);",
    "g(a++ < b, c > /x/.exec(s)!.index);",
    "g(a as number < b, c > /x/.exec(s)!.index);",
    "const r = f<T> / b > /x/.exec(s);",
    "const r = f<T> / b >> /x/.exec(s);",
]


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize(("code", "regex"), HIDDEN)
def test_hidden_code_is_found(language: str, code: str, regex: str) -> None:
    source = code.encode()
    assert not get_parser(language).parse(source).root_node.has_error
    spans = unread_regexes(source, language)
    assert [
        source[span["byte_start"] : span["byte_end"]].decode() for span in spans
    ] == [regex]
    line = 1 + code[: code.index(regex)].count("\n")
    assert (spans[0]["start_line"], spans[0]["end_line"]) == (line, line)


@pytest.mark.parametrize("language", ["typescript", "tsx"])
@pytest.mark.parametrize("code", READ)
def test_other_code_is_not_reported(language: str, code: str) -> None:
    assert unread_regexes(code.encode(), language) == []


@pytest.mark.parametrize("code", ["r = <any>/x/.exec(s);", "r = a > <any>/x/;"])
def test_a_type_assertion_is_not_reported(code: str) -> None:
    assert unread_regexes(code.encode(), "typescript") == []


def test_javascript_has_no_type_arguments() -> None:
    assert unread_regexes(b"r = f<T> / b() / (x);", "javascript") == []


def test_every_place_in_a_file_is_found() -> None:
    source = b"r = a > /b/.test(x);\nr = f<T> / b() / (x);\n" * 3
    assert [span["start_line"] for span in unread_regexes(source, "typescript")] == [
        2,
        4,
        6,
    ]


def test_a_place_is_found_next_to_a_syntax_error() -> None:
    source = b"const r = f<T> / b() / (x);\nconst = ;\n"
    assert get_parser("typescript").parse(source).root_node.has_error
    assert len(unread_regexes(source, "typescript")) == 1


def test_places_over_the_limit_are_reported_without_a_check() -> None:
    count = unread_regex._MAX_CHECKS + 5
    source = b"r = a > /b/.test(x);\n" * count
    assert len(unread_regexes(source, "typescript")) == 5


def _project(root: Path) -> None:
    (root / "a.ts").write_text(
        "export function b() { return 1; }\n"
        "export function run(x: number) {\n"
        "  return f<T> / b() / (x);\n"
        "}\n",
        encoding="utf-8",
    )
    (root / "b.ts").write_text(
        "export function c() { return 1; }\nexport function d() { return c(); }\n",
        encoding="utf-8",
    )


def _files(ir: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {record["path"]: record for record in ir["files"]}


def test_boundary_ir_reports_the_file(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    _project(root)

    ir = extract_boundary_ir(root)

    (diagnostic,) = ir["diagnostics"]
    assert diagnostic["code"] == "boundary.code_unread"
    assert diagnostic["severity"] == "warning"
    assert diagnostic["path"] == "a.ts"
    assert diagnostic["location"]["start_line"] == 3
    assert diagnostic["details"] == {"reason": "regex_after_type_arguments"}
    files = _files(ir)
    assert files["a.ts"]["status"] == files["b.ts"]["status"] == "parsed"
    assert files["a.ts"]["diagnostics"] == [diagnostic["id"]]
    assert files["b.ts"]["diagnostics"] == []
    assert ir["metrics"]["parse_failures"] == 0


def test_cached_boundary_ir_reports_the_file_too(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    _project(root)
    cold = dumps_boundary_ir(extract_boundary_ir(root))

    for _ in range(2):
        cached = extract_boundary_ir(
            root, incremental=True, cache_dir=tmp_path / "cache"
        )
        assert dumps_boundary_ir(cached) == cold


@pytest.mark.parametrize(
    ("line", "resolution"),
    [
        ("(f<T>) / b() / (x)", "resolved"),
        ("f<T> / b() / (x)", "ambiguous"),
        ("h(x++ < y, z > /x/.exec(s)!.index)", "resolved"),
    ],
)
def test_call_resolution_does_not_trust_the_file(
    tmp_path: Path, line: str, resolution: str
) -> None:
    (tmp_path / "one.ts").write_text(
        "export function g(x) { return x; }\n", encoding="utf-8"
    )
    (tmp_path / "two.ts").write_text(
        "export function g(x) { return x; }\n", encoding="utf-8"
    )
    (tmp_path / "use.ts").write_text(
        'import { g } from "./one";\n'
        f"export function run(x) {{ g(x); return {line}; }}\n",
        encoding="utf-8",
    )
    ir = extract_boundary_ir(tmp_path, call_resolution="imports")
    found = [
        edge["resolution"]
        for edge in ir["edges"]
        if edge["reference"] == "g" and edge["type"] == "calls"
    ]
    assert found == [resolution]
