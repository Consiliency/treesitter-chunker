"""The package declares every distribution that it imports."""

import ast
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
# Import names that differ from the name of the distribution.
DISTRIBUTIONS = {"dateutil": "python-dateutil", "git": "gitpython", "yaml": "pyyaml"}
# Extras for development and documentation do not serve the installed package.
OTHER_EXTRAS = {"all", "dev", "docs"}


def _module_level_imports(node: ast.AST) -> Iterator[str]:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.Import):
            yield from (alias.name for alias in child.names)
        elif isinstance(child, ast.ImportFrom):
            if child.module and not child.level:
                yield child.module
        elif not isinstance(child, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            yield from _module_level_imports(child)


def test_imported_distributions_are_declared():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    project = project["project"]
    lines = project["dependencies"] + [
        line
        for extra, extra_lines in project["optional-dependencies"].items()
        if extra not in OTHER_EXTRAS
        for line in extra_lines
    ]
    declared = {canonicalize_name(Requirement(line).name) for line in lines}
    undeclared = {}
    for package in ("chunker", "cli"):
        for path in sorted((ROOT / package).rglob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for module in _module_level_imports(tree):
                name = module.partition(".")[0]
                if name in sys.stdlib_module_names or name in {"chunker", "cli"}:
                    continue
                distribution = canonicalize_name(DISTRIBUTIONS.get(name, name))
                if distribution not in declared:
                    undeclared.setdefault(distribution, path.relative_to(ROOT))
    assert not undeclared
