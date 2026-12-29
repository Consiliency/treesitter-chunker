"""Release hygiene policy checks for warnings and tracked skip markers."""

import itertools
import json
import operator
import re
import runpy
import shlex
import subprocess
import sys
import tomllib
import zipfile
from collections import Counter
from collections.abc import Set as AbstractSet
from functools import lru_cache
from pathlib import Path
from textwrap import indent

import pytest
import yaml


ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"
DOCS = ROOT / "docs"
MKDOCS_CONFIG = ROOT / "mkdocs.yml"
POLICY_TEST = Path(__file__).name
XFAIL_INVENTORY = DOCS / "development/xfail-inventory.md"
FALLBACK_TEST_FILES = [
    TESTS / "test_auto.py",
    TESTS / "test_fallback_chunking.py",
    TESTS / "test_overlapping_fallback.py",
]
PUBLIC_BOUNDARY_DOCS = {
    "agent-interface-readiness.md",
    "interface-boundary-roadmap.md",
    "interface-boundary-spec.md",
    "grammar_management.md",
}
INTERNAL_DOCS = {
    "development/DEPLOYMENT.md",
    "development/RELEASE_CHECKLIST.md",
    "development/backlog-inventory-20261006.md",
    "development/backlog-decisions-v4.md",
    "development/cache-transaction-contract.md",
    "development/native-validation-contract.md",
    "development/safeload-verification.md",
}
UNTRACKED_INTERNAL_DOCS = {
    "development/xfail-inventory.md",
    "language-coverage.md",
    # RELEASE traceability matrix — maintainer/internal, like xfail-inventory.
    "development/traceability-matrix.md",
}


def _test_sources() -> list[Path]:
    return [
        path
        for path in TESTS.rglob("test_*.py")
        if path.name != POLICY_TEST and "__pycache__" not in path.parts
    ]


def _mkdocs_config() -> dict:
    return yaml.safe_load(MKDOCS_CONFIG.read_text(encoding="utf-8"))


def _collect_nav_paths(items: list) -> set[str]:
    paths: set[str] = set()
    for item in items:
        if isinstance(item, str):
            paths.add(item)
            continue
        if isinstance(item, dict):
            for value in item.values():
                if isinstance(value, str):
                    paths.add(value)
                elif isinstance(value, list):
                    paths.update(_collect_nav_paths(value))
    return paths


def test_xfail_markers_are_capped_and_tracked():
    """Every xfail must appear in the capped inventory with a clearing phase."""
    inventory = XFAIL_INVENTORY.read_text(encoding="utf-8")
    cap_match = re.search(r"^Maximum active xfails: (\d+)$", inventory, re.MULTILINE)
    assert cap_match is not None
    cap = int(cap_match.group(1))
    inventory_entries = [
        line for line in inventory.splitlines() if line.startswith("| tests/")
    ]
    assert len(inventory_entries) <= cap

    markers = []
    for path in _test_sources():
        text = path.read_text(encoding="utf-8")
        if "pytest.xfail(" in text:
            markers.append(f"{path.relative_to(ROOT)}: pytest.xfail")
        for test_name in re.findall(
            r"@pytest\.mark\.xfail\([\s\S]*?\n\s*def (test_\w+)", text
        ):
            markers.append(f"{path.relative_to(ROOT)}::{test_name}")

    assert len(markers) <= cap
    for marker in markers:
        assert any(marker in entry for entry in inventory_entries)


def test_conftest_has_no_collection_time_policy_mutation():
    """Keep xfail/skip and fallback-warning policy local to tests."""
    text = (TESTS / "conftest.py").read_text(encoding="utf-8")

    assert "pytest_collection_modifyitems" not in text
    assert "FallbackWarning" not in text
    assert "filterwarnings" not in text


def test_no_global_fallback_warning_filter():
    """Expected fallback warnings should be asserted where they are triggered."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")

    assert "filterwarnings" not in text
    assert "FallbackWarning" not in text


def test_fallback_warning_tests_use_scoped_assertions():
    """Fallback-warning tests should assert local warning contracts."""
    for path in FALLBACK_TEST_FILES:
        text = path.read_text(encoding="utf-8")
        assert "warnings.catch_warnings(record=True)" not in text
        assert "pytest.warns" in text
        assert "FallbackWarning" in text


def test_mkdocs_tracks_every_phase7_doc_explicitly():
    """Public docs belong in nav; internal docs belong in exact not_in_nav entries."""
    config = _mkdocs_config()
    nav_paths = _collect_nav_paths(config["nav"])
    configured_not_in_nav = {
        line.strip().lstrip("/")
        for line in config["not_in_nav"].splitlines()
        if line.strip()
    }
    doc_paths = {
        path.relative_to(DOCS).as_posix()
        for path in DOCS.rglob("*.md")
        if path.is_file()
    }

    not_in_nav = {path for path in configured_not_in_nav if (DOCS / path).is_file()}
    assert "*" not in config["not_in_nav"]
    assert not_in_nav == INTERNAL_DOCS
    assert doc_paths == nav_paths | not_in_nav | UNTRACKED_INTERNAL_DOCS
    assert nav_paths >= PUBLIC_BOUNDARY_DOCS


def test_public_boundary_docs_are_linked_from_docs_index():
    """The landing page should expose the public Boundary IR entry points."""
    text = (DOCS / "index.md").read_text(encoding="utf-8")

    for path in sorted(PUBLIC_BOUNDARY_DOCS):
        assert f"({path})" in text


def test_internal_phase7_docs_keep_maintainer_notices():
    """Internal docs omitted from nav should declare that status near the top."""
    for path in INTERNAL_DOCS | {"development/xfail-inventory.md"}:
        lines = (DOCS / path).read_text(encoding="utf-8").splitlines()[:6]
        joined = "\n".join(lines)
        assert "Maintainer/internal documentation." in joined
        assert "intentionally omitted from" in joined


def _python_floor() -> tuple[int, int]:
    """Return the supported floor from pyproject ``requires-python``."""
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    match = re.fullmatch(r">=\s*3\.(\d+)", pyproject["project"]["requires-python"])
    assert match, "requires-python must be a simple '>=3.X' floor"
    return (3, int(match.group(1)))


def _version(text: str) -> tuple[int, int]:
    major, minor = text.split(".")[:2]
    return (int(major), int(minor))


def _floor_text() -> str:
    return "{}.{}".format(*_python_floor())


def _baml_companion_floor() -> tuple[int, int]:
    """The separate BAML companion's own minimum, from its ``requires-python``."""
    path = ROOT / "packages/baml-grammar/pyproject.toml"
    project = tomllib.loads(path.read_text(encoding="utf-8"))["project"]
    match = re.fullmatch(r">=\s*3\.(\d+)", project["requires-python"])
    assert match, "the companion requires-python must be a simple '>=3.X' floor"
    return (3, int(match.group(1)))


def test_baml_companion_pinned_files_disable_line_ending_conversion():
    package = ROOT / "packages/baml-grammar"
    pin = json.loads((package / "pin.json").read_text(encoding="utf-8"))
    checker = runpy.run_path(str(package / "scripts/check_baml_grammar.py"))
    paths = [
        path.relative_to(ROOT).as_posix() for path in checker["pinned_file_hashes"](pin)
    ]
    result = subprocess.run(
        ["git", "check-attr", "-z", "text", "--", *paths],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.split("\0")[:-1] == [
        field for path in paths for field in (path, "text", "unset")
    ]


def test_python_floor_declarations_agree():
    """Project, tool, interpreter-pin and CI declarations share the floor."""
    floor = _floor_text()
    nodot = floor.replace(".", "")
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["ruff"]["target-version"] == f"py{nodot}"
    assert pyproject["tool"]["black"]["target-version"] == [f"py{nodot}"]
    assert pyproject["tool"]["mypy"]["python_version"] == floor
    assert (ROOT / ".python-version").read_text(encoding="utf-8").strip() == floor
    jobs = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())["jobs"]
    wheel_check = jobs["verify-installed-wheel"]
    assert wheel_check["env"]["UV_PYTHON"] == "${{ matrix.python-version }}"


def test_pyproject_classifiers_respect_python_floor():
    """No Python version classifier advertises an interpreter below the floor."""
    floor = _python_floor()
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    versions = [
        _version(match.group(1))
        for classifier in pyproject["project"]["classifiers"]
        if (
            match := re.fullmatch(
                r"Programming Language :: Python :: (3\.\d+)", classifier
            )
        )
    ]
    assert versions, "expected explicit Python version classifiers"
    assert min(versions) == floor
    assert all(version >= floor for version in versions)


_RETIRED_NATIVE_PACKAGE_TEMPLATES = [
    "conda/meta.yaml",
    "homebrew/treesitter-chunker.rb",
    "packaging/homebrew/treesitter-chunker.rb",
    "treesitter-chunker.rb",
]


@pytest.mark.parametrize(
    "path",
    _RETIRED_NATIVE_PACKAGE_TEMPLATES,
    ids=_RETIRED_NATIVE_PACKAGE_TEMPLATES,
)
def test_retired_native_package_template_is_untracked(path):
    """The retired Homebrew and conda templates stay out of the Git index."""
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", path],
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    assert tracked == b"", path


@pytest.mark.parametrize("dockerfile", ["Dockerfile", "Dockerfile.alpine"])
def test_dockerfiles_use_the_floor_python_image(dockerfile):
    """Both Docker stages build and run on the floor Python image."""
    text = (ROOT / dockerfile).read_text(encoding="utf-8")
    images = re.findall(r"^FROM\s+python:(\d+\.\d+)-", text, re.MULTILINE)
    assert len(images) == 2, images
    assert set(images) == {_floor_text()}


def test_wheel_builder_requires_python_matches_floor():
    """The builder's shared Requires-Python constant feeds both wheel paths."""
    from chunker.build import builder

    assert f">={_floor_text()}" == builder._WHEEL_REQUIRES_PYTHON
    source = (ROOT / "chunker/build/builder.py").read_text(encoding="utf-8")
    assert source.count("Requires-Python: {_WHEEL_REQUIRES_PYTHON}") == 2
    assert not re.search(r"Requires-Python:\s*>=", source)


def _build_wheel_metadata(tmp_path, monkeypatch) -> str:
    from chunker.build.builder import BuildSystem

    system = BuildSystem()
    monkeypatch.setattr(
        system.platform_support,
        "detect_platform",
        lambda: {"platform_tag": "linux_x86_64"},
    )
    monkeypatch.setattr(system, "_get_available_languages", lambda: ["python"])
    monkeypatch.setattr(system, "compile_grammars", lambda *_args: (True, {}))
    python_tag = "cp" + _floor_text().replace(".", "")
    success, wheel_path = system.build_wheel("linux", python_tag, tmp_path)
    assert success, "wheel build failed"
    with zipfile.ZipFile(wheel_path) as wheel:
        [metadata] = [n for n in wheel.namelist() if n.endswith(".dist-info/METADATA")]
        return wheel.read(metadata).decode("utf-8")


def test_wheel_builder_zip_fallback_writes_requires_python(tmp_path, monkeypatch):
    """Without the ``wheel`` package the ZIP fallback still declares the floor."""
    monkeypatch.setitem(sys.modules, "wheel.wheelfile", None)
    metadata = _build_wheel_metadata(tmp_path, monkeypatch)
    assert f"Requires-Python: >={_floor_text()}" in metadata.splitlines()


def test_wheel_builder_wheel_path_writes_requires_python(tmp_path, monkeypatch):
    """The ``wheel``-library path declares the floor in METADATA."""
    pytest.importorskip("wheel.wheelfile")
    metadata = _build_wheel_metadata(tmp_path, monkeypatch)
    assert f"Requires-Python: >={_floor_text()}" in metadata.splitlines()


def test_macos_build_script_rejects_python_below_floor():
    """The macOS build script's version guard uses the floor tuple."""
    major, minor = _python_floor()
    text = (ROOT / "scripts/build_macos.sh").read_text(encoding="utf-8")
    tuples = re.findall(r"sys\.version_info\s*<\s*\((\d+),\s*(\d+)\)", text)
    assert tuples == [(str(major), str(minor))]
    assert f"Python {major}.{minor} or higher" in text


def _workflow_paths() -> list[Path]:
    """Workflow files GitHub runs: both .yml and .yaml."""
    directory = ROOT / ".github/workflows"
    return sorted([*directory.glob("*.yml"), *directory.glob("*.yaml")])


def _workflow_docs() -> dict[str, dict]:
    return {
        path.name: yaml.safe_load(path.read_text(encoding="utf-8"))
        for path in _workflow_paths()
    }


def _workflow_texts() -> dict[str, str]:
    return {path.name: path.read_text(encoding="utf-8") for path in _workflow_paths()}


def _workflow_jobs(docs: dict[str, dict] | None = None):
    """Yield (workflow, job name, workflow env, job). The workflow env is {}
    when absent and otherwise as written, which may not be a mapping. Each
    check that reads it decides how to report an unreadable env."""
    for name_, workflow in (docs if docs is not None else _workflow_docs()).items():
        for name, job in (workflow.get("jobs") or {}).items():
            yield name_, name, workflow.get("env", {}), job


_MATRIX_CONTROLS = frozenset({"include", "exclude"})
_MATRIX_MAX_PRODUCT = 256
_MATRIX_MAX_CONTROLS = 256
_MATRIX_MAX_WORK = 16_384
_MATRIX_MAX_MATCHED_DIMS = 32


def _matrix_scalar_kind(value: object) -> type | None:
    """Classify a loaded value as a non-expression string or a strict integer."""
    if type(value) is str:
        return str if "${{" not in value else None
    if type(value) is int:
        return int
    return None


def _ordinary_matrix_key_covered(
    matrix: dict,
    axes: dict[str, list[object]],
    include: list[dict],
    key: str,
) -> bool:
    """Conservatively prove ``key`` covers every surviving or added leg.

    The local proof applies exclusions before includes
    (Consiliency/treesitter-chunker#981). An empty exclusion list removes
    nothing. A malformed exclusion, an empty exclusion row, or a row with
    any key outside the original axes prevents proof.

    Matched dimensions require uniform non-expression strings or strict
    integers. Comparisons use exact PyYAML-loaded types and values, with
    case-sensitive strings. Unmatched axes may contain values such as
    booleans or objects. Version values are checked separately.

    Computed names, distinct names that collide under casefold, budget excess,
    empty final coverage, and any uncovered leg also prevent proof.
    """
    exclude = matrix.get("exclude", [])
    if not isinstance(exclude, list) or not all(
        isinstance(item, dict) for item in exclude
    ):
        return False

    seen_names: dict[str, str] = {}
    for name in ("include", "exclude", key):
        if type(name) is not str or not name or "${{" in name:
            return False
        folded = name.casefold()
        if seen_names.setdefault(folded, name) != name:
            return False
    for name in matrix:
        if type(name) is not str or not name or "${{" in name:
            return False
        folded = name.casefold()
        if seen_names.setdefault(folded, name) != name:
            return False
    for row in (*exclude, *include):
        for name in row:
            if type(name) is not str or not name or "${{" in name:
                return False
            folded = name.casefold()
            if seen_names.setdefault(folded, name) != name:
                return False

    if not exclude and not include:
        return key in axes

    control_count = len(exclude) + len(include)
    if control_count > _MATRIX_MAX_CONTROLS:
        return False

    product = 1
    for dim_values in axes.values():
        product *= len(dim_values)
        if product > _MATRIX_MAX_PRODUCT or product * control_count > _MATRIX_MAX_WORK:
            return False

    matched_set: set[str] = set()
    for row in exclude:
        if not row or any(dim not in axes for dim in row):
            return False
        matched_set.update(row)

    include_constraints: list[tuple[list[tuple[str, object]], bool]] = []
    for row in include:
        constraints = [(dim, row[dim]) for dim in row if dim in axes]
        for dim, _val in constraints:
            matched_set.add(dim)
        include_constraints.append((constraints, key in row))

    matched_dims = tuple(dim for dim in axes if dim in matched_set)
    if len(matched_dims) > _MATRIX_MAX_MATCHED_DIMS:
        return False

    expected_kinds: dict[str, type] = {}
    for dim in matched_dims:
        expected_kind: type | None = None
        for value in axes[dim]:
            kind = _matrix_scalar_kind(value)
            if kind is None:
                return False
            if expected_kind is None:
                expected_kind = kind
            elif kind is not expected_kind:
                return False
        assert expected_kind is not None
        expected_kinds[dim] = expected_kind
    for row in exclude:
        for dim, value in row.items():
            if _matrix_scalar_kind(value) is not expected_kinds[dim]:
                return False
    for constraints, _has_key in include_constraints:
        for dim, value in constraints:
            if _matrix_scalar_kind(value) is not expected_kinds[dim]:
                return False

    dim_index = {dim: index for index, dim in enumerate(matched_dims)}
    exclude_matchers = [
        tuple((dim_index[dim], row[dim]) for dim in row) for row in exclude
    ]
    survivors = [
        combo
        for combo in itertools.product(*(axes[dim] for dim in matched_dims))
        if not any(
            all(combo[index] == expected for index, expected in matcher)
            for matcher in exclude_matchers
        )
    ]

    has_top_key = key in axes
    covered = [has_top_key] * len(survivors)
    added = 0
    for constraints, has_key in include_constraints:
        matcher = tuple((dim_index[dim], val) for dim, val in constraints)
        matched_any = False
        for idx, combo in enumerate(survivors):
            if all(combo[index] == expected for index, expected in matcher):
                matched_any = True
                if has_key:
                    covered[idx] = True
        if not matched_any:
            if not has_key:
                return False
            added += 1

    return bool(survivors or added) and all(covered)


def _literal_matrix(job: dict) -> dict | str | None:
    """Return a job's literal matrix dict, None when absent, or an error reason."""
    if not isinstance(job, dict):
        return f"malformed job is not allowed: {job!r}"
    if "strategy" not in job:
        return None
    strategy = job["strategy"]
    if not isinstance(strategy, dict):
        return f"computed matrix strategy is not allowed: {strategy!r}"
    if "matrix" not in strategy:
        return None
    matrix = strategy["matrix"]
    return (
        matrix
        if isinstance(matrix, dict)
        else f"computed matrix is not allowed: {matrix!r}"
    )


def _matrix_key_rows(
    job: dict, key: str
) -> tuple[list[object], list[dict], list[dict]] | str:
    """Validate a job's literal matrix and select include rows for ``key``.

    Return ``(top_values, include, selected_rows)`` or an error reason string.
    Only non-control dimensions with nonempty literal lists count as ordinary
    axes; any other non-control dimension is rejected. When ``include`` is
    nonempty and no ordinary axis exists, every include row is a standalone leg
    and is selected in written order. When ordinary axes exist, explicit rows
    containing ``key`` are selected in written order. If coverage of ``key``
    across surviving and added combinations cannot be proved, the top values
    and explicit rows are retained and one missing-key row ``{}`` is appended.
    """
    matrix = _literal_matrix(job)
    if matrix is None:
        return [], [], []
    if isinstance(matrix, str):
        return matrix
    axes: dict[str, list[object]] = {}
    for dim, dim_values in matrix.items():
        if dim in _MATRIX_CONTROLS:
            continue
        if not isinstance(dim, str) or not isinstance(dim_values, list):
            return f"computed matrix {dim} is not allowed: {dim_values!r}"
        if not dim_values:
            return f"empty matrix {dim} is not allowed: {dim_values!r}"
        axes[dim] = dim_values
    include = matrix.get("include", [])
    if not isinstance(include, list) or not all(
        isinstance(item, dict) for item in include
    ):
        return f"computed matrix include is not allowed: {include!r}"
    top = list(matrix[key]) if key in axes else []
    if include and not axes:
        selected = list(include)
    else:
        selected = [item for item in include if key in item]
        if axes and not _ordinary_matrix_key_covered(matrix, axes, include, key):
            selected.append({})
    return top, include, selected


def _matrix_values(job: dict, key: str) -> list[str]:
    """Values of a literal matrix key; a computed or malformed matrix fails."""
    rows = _matrix_key_rows(job, key)
    assert not isinstance(rows, str), rows
    top, _include, selected = rows
    return [str(value) for value in top] + [str(item.get(key)) for item in selected]


def _step_inputs(step: dict) -> dict | None:
    """Return a step's `with:` mapping, or `{}` when absent or null.
    Return None when `with:` is computed, such as `with: ${{ matrix.setup }}`,
    because its inputs cannot be read."""
    inputs = step.get("with") or {}
    return inputs if isinstance(inputs, dict) else None


def _setup_python_versions(job: dict) -> list[str]:
    """python-version of each setup-python step whose inputs can be read.
    _computed_setup_problems reports the others."""
    return [
        str(inputs.get("python-version"))
        for step in job.get("steps") or []
        if str(step.get("uses", "")).startswith("actions/setup-python@")
        and (inputs := _step_inputs(step)) is not None
    ]


_EVENT_CHOICE = re.compile(
    r"\$\{\{\s*github\.event_name\s*==\s*'([\w-]+)'\s*&&\s*'([^']+)'"
    r"\s*\|\|\s*'([^']+)'\s*\}\}"
)


def _event_choice(value: str) -> tuple[str, str, str] | None:
    """Parse ``${{ github.event_name == 'E' && 'A' || 'B' }}`` as (E, A, B)."""
    match = _EVENT_CHOICE.fullmatch(value)
    return match.groups() if match else None


def _resolve(job: dict, value: str) -> list[str]:
    expression = re.fullmatch(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", value)
    if expression:
        return _matrix_values(job, expression.group(1))
    choice = _event_choice(value)
    return list(choice[1:]) if choice else [value]


def _assert_setup_python_versions_respect_floor(
    docs: dict[str, dict] | None = None,
) -> None:
    floor = _python_floor()
    companion = _baml_companion_floor()
    checked = 0
    spellings = []
    for workflow, name, _env, job in _workflow_jobs(docs):
        for value in _setup_python_versions(job):
            resolved = _resolve(job, value)
            assert resolved, f"{workflow}:{name} has no values for {value}"
            for version in resolved:
                assert re.fullmatch(r"\d+\.\d+", version), (workflow, name, version)
                if (workflow, name, None) in BELOW_FLOOR_ALLOWED:
                    assert _version(version) == companion, (workflow, name, version)
                else:
                    assert _version(version) >= floor, (workflow, name, version)
                checked += 1
        spellings += _setup_version_key_problems(workflow, {name: job})
    assert checked
    assert not spellings, "\n".join(spellings)


def test_workflow_setup_python_versions_respect_floor():
    """Every setup-python version, including matrix values, is at least the floor.

    The only exception is a BELOW_FLOOR_ALLOWED BAML companion job, which runs
    exactly the companion's own minimum."""
    _assert_setup_python_versions_respect_floor()


def _uv_python_env(workflow_env: object, job: dict, step: dict) -> tuple[str, object]:
    """Return (scope, env) for the nearest env that decides a step's UV_PYTHON,
    in step, job and workflow order. A missing env or a mapping without the key
    defers to the broader scope. A mapping with the key decides, even when its
    value is null or blank. A present env that is not a mapping, such as an
    expression or null, also decides, because its keys cannot be read. Return
    ("", {}) when no scope declares UV_PYTHON."""
    for scope, env in (
        ("step", step.get("env", {})),
        ("job", job.get("env", {})),
        ("workflow", workflow_env),
    ):
        if not isinstance(env, dict) or "UV_PYTHON" in env:
            return scope, env
    return "", {}


def _shared_version(values: list[str]) -> str | None:
    """Return the one plain ``X.Y`` version shared by all resolved observations.

    Empty, mixed or invalid observations give None. Matrix coverage is checked
    during resolution (Consiliency/treesitter-chunker#981).
    """
    distinct = set(values)
    if len(distinct) != 1:
        return None
    version = distinct.pop()
    return version if re.fullmatch(r"\d+\.\d+", version) else None


def _assert_uv_jobs_pin_uv_python(docs: dict[str, dict] | None = None) -> None:
    floor = _floor_text()
    for workflow, name, workflow_env, job in _workflow_jobs(docs):
        steps = job.get("steps") or []
        uv_steps = [
            (number, s)
            for number, s in enumerate(steps, start=1)
            if _UV_COMMAND.search(str(s.get("run", "")))
        ]
        if not uv_steps:
            continue
        for value in _setup_python_versions(job):
            if set(_resolve(job, value)) == {floor}:
                continue
            for number, step in uv_steps:
                scope, env = _uv_python_env(workflow_env, job, step)
                assert isinstance(env, dict), (
                    f"{workflow}:{name} step {number} runs uv under an unreadable "
                    f"{scope} env, so UV_PYTHON is unknown: {env!r}"
                )
                uv_python = str(env.get("UV_PYTHON"))
                assert uv_python == value or (
                    (shared := _shared_version(_resolve(job, value))) is not None
                    and shared == _shared_version(_resolve(job, uv_python))
                ), f"{workflow}:{name} runs uv on Python {value} without UV_PYTHON"


def test_workflow_uv_jobs_pin_uv_python_to_job_interpreter():
    """uv jobs on matrix or non-floor Python must override the .python-version pin."""
    _assert_uv_jobs_pin_uv_python()


def _old_python() -> re.Pattern[str]:
    """Any Python 3.8 up to, but excluding, the requires-python floor."""
    minors = "|".join(str(minor) for minor in range(8, _python_floor()[1]))
    return re.compile(
        rf"(?i)(python[\s@-]*(>=\s*)?|>=\s*|requires-python\D*)3\.({minors})(?!\d)"
    )


_HISTORICAL = re.compile(r"6\.0\.0|0\.1\.0|[Pp]ublished|[\w-]+#\d+")

# Docs paragraphs that name a below-floor Python as recorded evidence or sample
# data, not as a supported version: (path, text unique to the paragraph).
_RECORDED_OLD_PYTHON = {
    ("docs/development/native-validation-contract.md", ".venv/lib/python3.12/"),
    ("docs/development/safeload-verification.md", "SL-1 public focused run"),
    ("docs/development/safeload-verification.md", "locked Python 3.12 checks"),
    ("docs/development/safeload-verification.md", "genuine CPython"),
    ("docs/governed-scope-prototype.md", "on CPython 3.12,"),
    ("docs/grammar_management.md", "Update Python 3.12 support"),
}


def _old_python_offenders() -> tuple[list[str], set[tuple[str, str]]]:
    old_python = _old_python()
    offenders, used = [], set()
    for path in sorted(DOCS.rglob("*.md")):
        relative = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for paragraph in re.split(r"\n\s*\n", text):
            if not old_python.search(paragraph) or _HISTORICAL.search(paragraph):
                continue
            recorded = {
                entry
                for entry in _RECORDED_OLD_PYTHON
                if entry[0] == relative and entry[1] in paragraph
            }
            if recorded:
                used |= recorded
            else:
                offenders.append(f"{relative}: {paragraph.strip()[:120]}")
    return offenders, used


def test_docs_do_not_advertise_python_below_floor():
    """Docs naming a below-floor Python must be about a release or recorded."""
    offenders, used = _old_python_offenders()
    assert not offenders, "\n".join(offenders)
    assert used == _RECORDED_OLD_PYTHON, sorted(_RECORDED_OLD_PYTHON - used)


def test_old_python_scan_covers_versions_just_below_the_floor():
    floor_minor = _python_floor()[1]
    old_python = _old_python()
    assert old_python.search(f"requires Python 3.{floor_minor - 1} or newer")
    assert old_python.search("python-3.8+")
    assert not old_python.search(f"Python 3.{floor_minor}")
    assert not old_python.search(f"Python 3.{floor_minor - 1}0")


# treesitter-chunker#599 (7.0): 3.14 is the supported minimum (requires-python,
# .python-version) and the only interpreter of every main-package CI and release
# job, including the scheduled full tier (treesitter-chunker#502). The 3.12
# Linux platform-core entry moved to 3.14 and the 3.12 installed-wheel check was
# removed; no job replaced them.
PRIMARY_PYTHON = "3.14"

# The only jobs that may use an interpreter below the floor: (workflow, job,
# platform family or None) -> reason. Each entry exempts its whole job.
BELOW_FLOOR_ALLOWED = {
    # The BAML companion is a separate distribution with its own, lower minimum
    # (packages/baml-grammar/pyproject.toml). These jobs check, build and
    # smoke-test it on exactly that minimum. Its cp312-abi3 floor comes from
    # packages/baml-grammar/setup.py and CIBW_BUILD, asserted below.
    ("baml-grammar-wheels.yml", "source", None): "BAML companion on its own minimum",
    ("baml-grammar-wheels.yml", "wheel", None): "BAML companion on its own minimum",
}


def _workflow(name: str) -> dict:
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text("utf-8"))


def _interpreter_fields(
    workflow: str,
    name: str,
    workflow_env: object,
    job: dict,
    unreadable: list[str] | None = None,
) -> list[str]:
    """Every setup-python version and UV_PYTHON value declared for a job, in
    written order, including values that a nearer scope overrides. A present
    env that is not a mapping is recorded in ``unreadable`` when provided, or
    fails immediately, because its UV_PYTHON cannot be listed."""
    values = _setup_python_versions(job)
    scopes = [("workflow", workflow_env), ("job", job.get("env", {}))]
    for number, step in enumerate(job.get("steps") or [], start=1):
        scopes.append((f"step {number}", step.get("env", {})))
    for scope, env in scopes:
        if not isinstance(env, dict):
            problem = (
                f"{workflow}:{name} has an unreadable {scope} env, so its "
                f"UV_PYTHON inventory is unknown: {env!r}"
            )
            if unreadable is None:
                raise AssertionError(problem)
            unreadable.append(problem)
            continue
        if "UV_PYTHON" in env:
            values.append(str(env["UV_PYTHON"]))
    return values


def _below_floor(value: str) -> bool:
    """A resolved interpreter value below the floor, or not a plain ``X.Y``."""
    return not re.fullmatch(r"\d+\.\d+", value) or _version(value) < _python_floor()


def _has_family_labels(include: list[dict]) -> bool:
    """Whether every include row carries a usable nonempty string family."""
    return bool(include) and all(
        isinstance(item.get("platform-family"), str) and bool(item["platform-family"])
        for item in include
    )


def _below_floor_sort_key(
    item: tuple[str, object, str | None],
) -> tuple[str, str, str, str, str, bool, str]:
    return (
        item[0],
        str(item[1]),
        type(item[1]).__module__,
        type(item[1]).__qualname__,
        repr(item[1]),
        item[2] is not None,
        item[2] or "",
    )


def _below_floor_uses(
    docs: dict[str, dict] | None = None,
    *,
    expected: AbstractSet[tuple[str, str, str | None]] | None = None,
) -> set[tuple[str, str, str | None]]:
    unreadable: list[str] = []
    uncertain_jobs: set[tuple[type, object, type, object]] = set()
    uses: set[tuple[str, str, str | None]] = set()
    for workflow, name, workflow_env, job in _workflow_jobs(docs):
        before = len(unreadable)
        fields = _interpreter_fields(workflow, name, workflow_env, job, unreadable)
        if len(unreadable) > before:
            uncertain_jobs.add((type(workflow), workflow, type(name), name))
        for value in fields:
            if not any(_below_floor(version) for version in _resolve(job, value)):
                continue
            if value == "${{ matrix.python-version }}":
                rows = _matrix_key_rows(job, "python-version")
                assert not isinstance(rows, str), rows
                top, include, selected = rows
                if _has_family_labels(include):
                    uses |= {
                        (workflow, name, item.get("platform-family"))
                        for item in selected
                        if "python-version" not in item
                        or _below_floor(str(item["python-version"]))
                    }
                    if any(_below_floor(str(version)) for version in top):
                        uses.add((workflow, name, None))
                    continue
            uses.add((workflow, name, None))
    if unreadable:
        unexpected = sorted(
            uses - set(BELOW_FLOOR_ALLOWED),
            key=_below_floor_sort_key,
        )
        missing = (
            sorted(
                (
                    item
                    for item in expected - uses
                    if (type(item[0]), item[0], type(item[1]), item[1])
                    not in uncertain_jobs
                ),
                key=_below_floor_sort_key,
            )
            if expected is not None
            else []
        )
        detail = f"; unexpected below-floor uses: {unexpected!r}" if unexpected else ""
        if missing:
            detail += f"; missing allowed below-floor uses: {missing!r}"
        raise AssertionError(f"{unreadable[0]}{detail}")
    return uses


def test_no_workflow_selects_its_interpreter_by_event():
    """No event-conditional interpreter, such as 3.12-when-scheduled."""
    unreadable: list[str] = []
    offenders = [
        (workflow, name, value)
        for workflow, name, workflow_env, job in _workflow_jobs()
        for value in _interpreter_fields(workflow, name, workflow_env, job, unreadable)
        if "github.event_name" in value or _event_choice(value)
    ]
    if unreadable:
        detail = f"; event offenders: {offenders!r}" if offenders else ""
        raise AssertionError(f"{unreadable[0]}{detail}")
    assert offenders == []


def test_only_the_baml_companion_runs_below_the_floor():
    """No main-package job uses an interpreter older than the 3.14 floor; only
    the BAML companion's own-minimum jobs do (treesitter-chunker#599)."""
    allowed = set(BELOW_FLOOR_ALLOWED)
    assert _below_floor_uses(expected=allowed) == allowed


# treesitter-chunker#970: env layers that cannot be read as mappings.
_COMPANION = "baml-grammar-wheels.yml"
_NO_ENV = object()  # The scope has no env key at all.
_ENV_EXPR = "${{ matrix.extra }}"
_PIN_312 = {"UV_PYTHON": "3.12"}
_PIN_314 = {"UV_PYTHON": "3.14"}
# Present non-mappings: explicit null, falsey scalars, lists and strings.
_UNREADABLE_ENVS = (_ENV_EXPR, None, 0, False, "", [], 1, ["UV_PYTHON"], "UV_PYTHON")


def _companion_uv_docs(name, workflow=_NO_ENV, job=_NO_ENV, step=_NO_ENV, **opts):
    """An in-memory companion workflow whose `name` job ends with `uv sync`.
    opts: setup (python-version), pinned (env of an extra step before it),
    command (run text of the final step instead of `uv sync`)."""
    doc = _workflow(_COMPANION)
    target = doc["jobs"][name]
    steps = target["steps"]
    setup = next(s for s in steps if "setup-python" in str(s.get("uses")))
    setup["with"]["python-version"] = opts.get("setup", "3.12")
    if "pinned" in opts:
        steps.append({"run": "echo pinned", "env": opts["pinned"]})
    steps.append({"run": opts.get("command", "uv sync")})
    for owner, env in ((doc, workflow), (target, job), (steps[-1], step)):
        if env is not _NO_ENV:
            owner["env"] = env
    return {_COMPANION: doc}, len(steps)


def _first_failure(check, *args) -> str | None:
    """Run a check and return its assertion's first line, or None on success."""
    try:
        check(*args)
    except AssertionError as error:
        return str(error).partition("\n")[0]
    return None


@pytest.mark.parametrize("name", ["source", "wheel"])
def test_uv_pin_uses_the_nearest_readable_env(name):
    """The parsed pin comes from the nearest declaration in step, job and
    workflow order. An unreadable env before it fails with its scope, and a
    nearer explicit key decides even when a broader env is unreadable."""
    mismatch = f"{_COMPANION}:{name} runs uv on Python 3.12 without UV_PYTHON"
    cases = [
        ("job pin", _NO_ENV, _PIN_312, _NO_ENV, None),
        ("workflow pin", _PIN_312, {}, {"OTHER": "x"}, None),
        ("same-step override", _NO_ENV, _PIN_314, _PIN_312, None),
        ("step over unreadable job", _PIN_314, _ENV_EXPR, _PIN_312, None),
        ("job over unreadable workflow", _ENV_EXPR, _PIN_312, _NO_ENV, None),
        ("wrong step over unreadable job", _NO_ENV, _ENV_EXPR, _PIN_314, mismatch),
        ("wrong step", _NO_ENV, _PIN_312, _PIN_314, mismatch),
        ("null key", _NO_ENV, _PIN_312, {"UV_PYTHON": None}, mismatch),
        ("empty key", _PIN_312, _NO_ENV, {"UV_PYTHON": ""}, mismatch),
        ("blank key", _NO_ENV, _PIN_312, {"UV_PYTHON": "  "}, mismatch),
        ("no pin", _NO_ENV, {}, _NO_ENV, mismatch),
        ("unreadable job", _PIN_312, _ENV_EXPR, _NO_ENV, "job"),
        ("null job", _PIN_312, None, _NO_ENV, "job"),
        ("null workflow", None, _NO_ENV, {}, "workflow"),
        *(
            (f"step {env!r}", _NO_ENV, _PIN_312, env, "step")
            for env in _UNREADABLE_ENVS
        ),
    ]
    for label, workflow, job, step, expected in cases:
        docs, number = _companion_uv_docs(name, workflow, job, step)
        if expected in ("step", "job", "workflow"):
            env = {"step": step, "job": job, "workflow": workflow}[expected]
            expected = (
                f"{_COMPANION}:{name} step {number} runs uv under an unreadable "
                f"{expected} env, so UV_PYTHON is unknown: {env!r}"
            )
        assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == expected, label

    # A pin on a different step does not apply; the floor exemption still does.
    docs, _ = _companion_uv_docs(name, pinned=_PIN_312)
    assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == mismatch
    docs, _ = _companion_uv_docs(name, job=_ENV_EXPR, setup="3.14")
    _assert_uv_jobs_pin_uv_python(docs)


@pytest.mark.parametrize("name", ["source", "wheel"])
def test_interpreter_inventory_reports_every_unreadable_env(name, monkeypatch):
    """The event and below-floor inventory read every scope, including envs a
    nearer pin overrides, and report a non-mapping env instead of dropping it."""
    module = sys.modules[__name__]

    def failures(docs):
        monkeypatch.setattr(module, "_workflow_docs", lambda: docs)
        return [
            _first_failure(_below_floor_uses, docs),
            _first_failure(test_no_workflow_selects_its_interpreter_by_event),
        ]

    for workflow, job, step, owner, scope, env in (
        (_ENV_EXPR, _PIN_312, _NO_ENV, "source", "workflow", _ENV_EXPR),
        (None, _NO_ENV, _NO_ENV, "source", "workflow", None),
        (_NO_ENV, ["UV_PYTHON"], _PIN_312, name, "job", ["UV_PYTHON"]),
        (_NO_ENV, _PIN_312, "UV_PYTHON", name, "step", "UV_PYTHON"),
        (_NO_ENV, _PIN_312, 0, name, "step", 0),
    ):
        docs, number = _companion_uv_docs(name, workflow, job, step)
        scope = f"step {number}" if scope == "step" else scope
        message = (
            f"{_COMPANION}:{owner} has an unreadable {scope} env, so its "
            f"UV_PYTHON inventory is unknown: {env!r}"
        )
        assert failures(docs) == [message, message], (workflow, job, step)

    # Readable scopes keep every declaration in written order, overridden or not.
    docs, _ = _companion_uv_docs(
        name, {"UV_PYTHON": "3.13"}, _PIN_312, {"UV_PYTHON": None}
    )
    assert failures(docs) == [None, None]
    workflow_env, job = docs[_COMPANION]["env"], docs[_COMPANION]["jobs"][name]
    assert _interpreter_fields(_COMPANION, name, workflow_env, job) == [
        "3.12",
        "3.13",
        "3.12",
        "None",
    ]
    # Direct calls without a collector fail immediately with the unreadable scope.
    assert _first_failure(
        _interpreter_fields, _COMPANION, name, None, {"steps": []}
    ) == (
        f"{_COMPANION}:{name} has an unreadable workflow env, so its "
        "UV_PYTHON inventory is unknown: None"
    )
    assert _first_failure(
        _interpreter_fields,
        _COMPANION,
        name,
        {},
        {"env": _ENV_EXPR, "steps": []},
    ) == (
        f"{_COMPANION}:{name} has an unreadable job env, so its "
        f"UV_PYTHON inventory is unknown: {_ENV_EXPR!r}"
    )
    assert _first_failure(
        _interpreter_fields,
        _COMPANION,
        name,
        {},
        {"steps": [{"env": False, "run": "echo hi"}]},
    ) == (
        f"{_COMPANION}:{name} has an unreadable step 1 env, so its "
        "UV_PYTHON inventory is unknown: False"
    )
    event = "${{ github.event_name == 'schedule' && '3.12' || '3.14' }}"
    docs, _ = _companion_uv_docs(name, {"UV_PYTHON": event}, _PIN_312)
    below, event_failure = failures(docs)
    assert below is None and event_failure is not None
    floor_docs = {
        "policy.yml": {
            "env": {"UV_PYTHON": "3.13"},
            "jobs": {"build": {"env": _PIN_314}},
        }
    }
    assert _below_floor_uses(floor_docs) == {("policy.yml", "build", None)}

    # The iterator keeps a missing workflow env distinct from an explicit null.
    jobs = {"jobs": {"build": {}}}
    rows = _workflow_jobs({"a.yml": jobs, "b.yml": {"env": None, **jobs}})
    assert [env for _w, _n, env, _job in rows] == [{}, None]


@pytest.mark.parametrize("command", ["uv sync", "uv venv", "uv lock"])
@pytest.mark.parametrize("name", ["source", "wheel"])
def test_uv_pin_covers_every_direct_uv_command(name, command):
    """treesitter-chunker#968: the parsed pin comparison recognizes the direct
    uv commands of the text check (_UV_COMMAND), so uv venv and uv lock need
    the job's interpreter pin as uv sync does. setup-uv actions stay unchecked."""
    mismatch = f"{_COMPANION}:{name} runs uv on Python 3.12 without UV_PYTHON"
    cases = [
        ("no pin", _NO_ENV, _NO_ENV, _NO_ENV, mismatch),
        ("wrong workflow", _PIN_314, _NO_ENV, _NO_ENV, mismatch),
        ("wrong job", _NO_ENV, _PIN_314, _NO_ENV, mismatch),
        ("wrong step", _NO_ENV, _NO_ENV, _PIN_314, mismatch),
        ("workflow pin", _PIN_312, _NO_ENV, _NO_ENV, None),
        ("job pin", _NO_ENV, _PIN_312, {"OTHER": "x"}, None),
        ("step pin", _NO_ENV, _NO_ENV, _PIN_312, None),
        ("step override", _PIN_314, _PIN_314, _PIN_312, None),
        ("null key", _NO_ENV, _PIN_312, {"UV_PYTHON": None}, mismatch),
        ("empty key", _PIN_312, _NO_ENV, {"UV_PYTHON": ""}, mismatch),
        ("blank key", _NO_ENV, _PIN_312, {"UV_PYTHON": " "}, mismatch),
        ("unreadable workflow", _ENV_EXPR, _NO_ENV, _NO_ENV, "workflow"),
        ("unreadable job", _PIN_312, _ENV_EXPR, _NO_ENV, "job"),
        ("unreadable step", _NO_ENV, _PIN_312, _ENV_EXPR, "step"),
        ("job over unreadable workflow", _ENV_EXPR, _PIN_312, _NO_ENV, None),
        ("step over unreadable job", _NO_ENV, _ENV_EXPR, _PIN_312, None),
    ]
    for label, workflow, job, step, expected in cases:
        docs, number = _companion_uv_docs(name, workflow, job, step, command=command)
        if expected in ("step", "job", "workflow"):
            env = {"step": step, "job": job, "workflow": workflow}[expected]
            expected = (
                f"{_COMPANION}:{name} step {number} runs uv under an unreadable "
                f"{expected} env, so UV_PYTHON is unknown: {env!r}"
            )
        assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == expected, label

    # A sibling pin does not apply; the floor and setup-uv actions are exempt.
    docs, _ = _companion_uv_docs(name, pinned=_PIN_312, command=command)
    assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == mismatch
    docs, _ = _companion_uv_docs(name, job=_ENV_EXPR, setup="3.14", command=command)
    _assert_uv_jobs_pin_uv_python(docs)
    docs, _ = _companion_uv_docs(name, command=command)
    docs[_COMPANION]["jobs"][name]["steps"][-1] = {"uses": "astral-sh/setup-uv@v6"}
    _assert_uv_jobs_pin_uv_python(docs)

    # A repeated constant matches its literal; mixed values need the expression.
    expr = "${{ matrix.python-version }}"
    matrix_mismatch = f"{_COMPANION}:{name} runs uv on Python {expr} without UV_PYTHON"
    for axis, pin, expected in (
        (["3.12"], "3.12", None),
        (["3.12", "3.14"], expr, None),
        (["3.12", "3.14"], "3.12", matrix_mismatch),
        (["3.12", "3.12"], "3.12", None),
        (["3.14"], "3.12", None),
    ):
        docs, _ = _companion_uv_docs(
            name, step={"UV_PYTHON": pin}, setup=expr, command=command
        )
        docs[_COMPANION]["jobs"][name]["strategy"] = {
            "matrix": {"python-version": axis}
        }
        assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == expected, axis


@pytest.mark.parametrize("name", ["source", "wheel"])
def test_uv_pin_matches_one_shared_matrix_constant(name):
    """Consiliency/treesitter-chunker#971: a pin written differently from the
    setup version matches only when every leg of both resolves to one shared
    X.Y constant, however often it repeats. Missing, blank, unresolved, mixed
    or crossed legs never match. Pin and floor results are checked separately."""
    k, v = "python-version", "3.12"
    py, col = "${{ matrix.python-version }}", "${{ matrix.pin }}"

    def pin(value):
        return {"step": {"UV_PYTHON": value}}

    def rows(*values):  # Include rows; None omits python-version from a row.
        return [
            {"target": str(i), **({} if a is None else {k: a})}
            for i, a in enumerate(values)
        ]

    lit, ref, job_ref = pin(v), pin(py), {"job": {"UV_PYTHON": py}}
    # (label, setup, matrix, env scopes, pin result, floor passes); a pin result
    # is True for a match, False for the mismatch or "job" for an unreadable env.
    cases = []
    for count in (1, 2, 5):
        axis = {k: [v] * count}
        for matrix in ({"include": rows(*[v] * count)}, axis):
            cases += [
                ("literal pin", py, matrix, lit, True, True),
                ("literal setup", v, matrix, ref, True, True),
                ("job pin", v, matrix, job_ref, True, True),
                ("restored", v, matrix, {"job": _PIN_314, **ref}, True, True),
                ("recovered", v, matrix, {"job": _ENV_EXPR, **ref}, True, True),
                ("cleared", v, matrix, {**job_ref, **pin(None)}, False, True),
                ("sibling", v, matrix, {"pinned": {"UV_PYTHON": py}}, False, True),
                ("unknown job", v, matrix, {"job": _ENV_EXPR}, "job", True),
            ]
        cases += [
            ("columns", py, {**axis, "pin": [v]}, pin(col), True, True),
            ("other constant", py, {**axis, "pin": ["3.14"]}, pin(col), False, True),
            ("metadata", v, {**axis, "include": [{"arch": "x64"}]}, ref, True, True),
            ("override", v, {**axis, "include": [{k: "3.14"}]}, ref, False, True),
        ]
    crossed = [{k: v, "pin": "3.14"}, {k: "3.14", "pin": v}]
    varying = [v, "3.14"]
    cases += [
        ("mixed", v, {k: [v, "3.14"]}, ref, False, True),
        ("aligned axes", py, {k: varying, "pin": varying}, pin(col), False, False),
        ("crossed", py, {"include": crossed}, pin(col), False, False),
        ("counts", py, {k: [v] * 2, "pin": [v] * 5}, pin(col), True, True),
        ("empty column", py, {k: [v] * 2}, pin(col), False, True),
        ("same unknown", py, {"include": [{"os": "linux"}]}, pin(col), False, False),
        ("all floor", py, {k: ["3.14"] * 2}, pin(col), True, False),
        ("same expression", py, {"include": rows(v, None)}, ref, True, False),
    ]
    for values in ((v, None), (None, v), (v, "")):
        cases += [
            ("partial pin", v, {"include": rows(*values)}, ref, False, True),
            ("partial setup", py, {"include": rows(*values)}, lit, False, False),
        ]
    for half in ([{k: v}, {"pin": v}], [{"pin": v}, {k: v}]):
        cases.append(("half rows", py, {"include": half}, pin(col), False, False))
    for bad in (None, "", "3.12rc", "${{ matrix.other }}"):
        cases.append(("invalid", py, {k: [bad], "pin": [bad]}, pin(col), False, False))

    for label, setup, matrix, scopes, result, floor_ok in cases:
        docs, number = _companion_uv_docs(name, setup=setup, **scopes)
        docs[_COMPANION]["jobs"][name]["strategy"] = {"matrix": matrix}
        expected = {
            True: None,
            False: f"{_COMPANION}:{name} runs uv on Python {setup} without UV_PYTHON",
            "job": f"{_COMPANION}:{name} step {number} runs uv under an unreadable "
            f"job env, so UV_PYTHON is unknown: {_ENV_EXPR!r}",
        }[result]
        got = _first_failure(_assert_uv_jobs_pin_uv_python, docs)
        assert got == expected, (label, matrix, scopes)
        floor = _first_failure(_assert_setup_python_versions_respect_floor, docs)
        assert (floor is None) == floor_ok, (label, matrix, floor)


def test_interpreter_inventory_preserves_findings_alongside_unreadable_env(monkeypatch):
    """Unreadable envs still fail both inventories with their first scope while
    surfacing independent event, unexpected below-floor and full-comparison
    missing-allowed findings across remaining scopes, jobs and workflows
    (Consiliency/treesitter-chunker#970)."""
    module = sys.modules[__name__]
    base = _workflow_docs()
    event = "${{ github.event_name == 'schedule' && '3.12' || '3.14' }}"

    def run_both(docs):
        monkeypatch.setattr(module, "_workflow_docs", lambda: docs)
        return (
            _first_failure(test_no_workflow_selects_its_interpreter_by_event),
            _first_failure(test_only_the_baml_companion_runs_below_the_floor),
        )

    def unknown(workflow, owner, scope, env=_ENV_EXPR):
        return (
            f"{workflow}:{owner} has an unreadable {scope} env, so its "
            f"UV_PYTHON inventory is unknown: {env!r}"
        )

    # Across jobs in both orders: known before opaque and opaque before known.
    for reverse in (False, True):
        jobs = [
            ("known", {"env": {"UV_PYTHON": event}, "steps": [{"run": "echo known"}]}),
            ("opaque", {"steps": [{"run": "echo other", "env": _ENV_EXPR}]}),
        ]
        if reverse:
            jobs.reverse()
        docs = {**base, "policy.yml": {"jobs": dict(jobs)}}
        prefix = unknown("policy.yml", "opaque", "step 1")
        assert run_both(docs) == (
            f"{prefix}; event offenders: [('policy.yml', 'known', {event!r})]",
            f"{prefix}; unexpected below-floor uses: [('policy.yml', 'known', None)]",
        )

    # Within one job in both step orders: readable step before and after unknown.
    for reverse in (False, True):
        steps = [
            {"run": "echo known", "env": {"UV_PYTHON": event}},
            {"run": "echo other", "env": _ENV_EXPR},
        ]
        if reverse:
            steps.reverse()
        docs = {**base, "policy.yml": {"jobs": {"mixed": {"steps": steps}}}}
        prefix = unknown("policy.yml", "mixed", "step 1" if reverse else "step 2")
        assert run_both(docs) == (
            f"{prefix}; event offenders: [('policy.yml', 'mixed', {event!r})]",
            f"{prefix}; unexpected below-floor uses: [('policy.yml', 'mixed', None)]",
        )

    # Unreadable broader env before readable narrower declarations in one job.
    workflow_unreadable = {
        **base,
        "policy.yml": {
            "env": _ENV_EXPR,
            "jobs": {
                "mixed": {
                    "env": {"UV_PYTHON": event},
                    "steps": [{"run": "echo known"}],
                }
            },
        },
    }
    prefix = unknown("policy.yml", "mixed", "workflow")
    assert run_both(workflow_unreadable) == (
        f"{prefix}; event offenders: [('policy.yml', 'mixed', {event!r})]",
        f"{prefix}; unexpected below-floor uses: [('policy.yml', 'mixed', None)]",
    )

    job_unreadable = {
        **base,
        "policy.yml": {
            "jobs": {
                "mixed": {
                    "env": None,
                    "steps": [{"run": "echo known", "env": {"UV_PYTHON": event}}],
                }
            }
        },
    }
    prefix = unknown("policy.yml", "mixed", "job", None)
    assert run_both(job_unreadable) == (
        f"{prefix}; event offenders: [('policy.yml', 'mixed', {event!r})]",
        f"{prefix}; unexpected below-floor uses: [('policy.yml', 'mixed', None)]",
    )

    # Across files: an unreadable floor/non-uv job first still surfaces matrix
    # platform-family attribution and plain below-floor findings in a later file.
    cross_file_docs = {
        "a-opaque.yml": {
            "jobs": {
                "floor": {
                    "steps": [
                        {
                            "uses": "actions/setup-python@v5",
                            "with": {"python-version": "3.14"},
                        },
                        {"run": "echo floor", "env": _ENV_EXPR},
                    ]
                }
            }
        },
        **base,
        "z-known.yml": {
            "jobs": {
                "matrix": {
                    "strategy": {
                        "matrix": {
                            "include": [
                                {"python-version": "3.12", "platform-family": "linux"}
                            ]
                        }
                    },
                    "steps": [
                        {
                            "uses": "actions/setup-python@v5",
                            "with": {"python-version": "${{ matrix.python-version }}"},
                        }
                    ],
                },
                "event": {
                    "env": {"UV_PYTHON": event},
                    "steps": [{"run": "echo event"}],
                },
            }
        },
    }
    prefix = unknown("a-opaque.yml", "floor", "step 2")
    assert run_both(cross_file_docs) == (
        f"{prefix}; event offenders: [('z-known.yml', 'event', {event!r})]",
        f"{prefix}; unexpected below-floor uses: "
        "[('z-known.yml', 'event', None), ('z-known.yml', 'matrix', 'linux')]",
    )

    # Standalone uncertainty in a non-uv job keeps the original message alone
    # while leaving the uv pin check passing.
    plain_opaque = {
        **base,
        "policy.yml": {
            "jobs": {"plain": {"steps": [{"run": "echo hi", "env": _ENV_EXPR}]}}
        },
    }
    _assert_uv_jobs_pin_uv_python(plain_opaque)
    prefix = unknown("policy.yml", "plain", "step 1")
    assert run_both(plain_opaque) == (prefix, prefix)

    # Companion job exemption stays intact alongside an unreadable env.
    companion = _workflow(_COMPANION)
    companion["jobs"]["source"]["env"] = {"UV_PYTHON": event}
    companion["jobs"]["wheel"]["steps"].append({"run": "echo hi", "env": _ENV_EXPR})
    step_num = len(companion["jobs"]["wheel"]["steps"])
    companion_docs = {**base, _COMPANION: companion}
    prefix = unknown(_COMPANION, "wheel", f"step {step_num}")
    assert run_both(companion_docs) == (
        f"{prefix}; event offenders: [({_COMPANION!r}, 'source', {event!r})]",
        prefix,
    )

    # Heterogeneously typed YAML job IDs alongside an ordinary job and an
    # unreadable step keep their raw tuples in a deterministic order in both
    # job orders, without coercing keys or dropping colliding spellings.
    opaque_block = (
        "  opaque:\n"
        "    steps:\n"
        "      - run: echo hi\n"
        f"        env: {_ENV_EXPR}\n"
    )
    build_block = '  build:\n    env:\n      UV_PYTHON: "3.13"\n'
    for raw_key, loaded_key, expected_names in (
        ("yes", True, [True, "build"]),
        ("null", None, [None, "build"]),
        ("0", 0, [0, "build"]),
        ('"yes"', "yes", ["build", "yes"]),
        ("ordinary", "ordinary", ["build", "ordinary"]),
    ):
        typed_block = f'  {raw_key}:\n    env:\n      UV_PYTHON: "3.12"\n'
        for blocks in (
            (opaque_block, typed_block, build_block),
            (build_block, typed_block, opaque_block),
        ):
            doc = yaml.safe_load("jobs:\n" + "".join(blocks))
            assert any(
                key == loaded_key and type(key) is type(loaded_key)
                for key in doc["jobs"]
            )
            docs = {**base, "policy.yml": doc}
            prefix = unknown("policy.yml", "opaque", "step 1")
            expected_uses = [("policy.yml", job_id, None) for job_id in expected_names]
            assert run_both(docs) == (
                prefix,
                f"{prefix}; unexpected below-floor uses: {expected_uses!r}",
            )

    # Distinct raw keys with identical str() spellings stay separate and sorted
    # deterministically in both orders, without interleaving family entries.
    for raw_key, quoted_key, expected_names in (
        ("yes", '"True"', [True, "True"]),
        ("null", '"None"', [None, "None"]),
        ("0", '"0"', [0, "0"]),
    ):
        typed_block = f'  {raw_key}:\n    env:\n      UV_PYTHON: "3.12"\n'
        quoted_block = f'  {quoted_key}:\n    env:\n      UV_PYTHON: "3.13"\n'
        for blocks in (
            (opaque_block, typed_block, quoted_block),
            (quoted_block, typed_block, opaque_block),
        ):
            doc = yaml.safe_load("jobs:\n" + "".join(blocks))
            docs = {**base, "policy.yml": doc}
            prefix = unknown("policy.yml", "opaque", "step 1")
            expected_uses = [("policy.yml", job_id, None) for job_id in expected_names]
            assert run_both(docs) == (
                prefix,
                f"{prefix}; unexpected below-floor uses: {expected_uses!r}",
            )

    yes_matrix_block = (
        "  yes:\n"
        "    strategy:\n"
        "      matrix:\n"
        "        include:\n"
        '          - python-version: "3.12"\n'
        "            platform-family: linux\n"
        "    env:\n"
        '      UV_PYTHON: "3.12"\n'
        "    steps:\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        '          python-version: "${{ matrix.python-version }}"\n'
    )
    quoted_true_block = '  "True":\n    env:\n      UV_PYTHON: "3.13"\n'
    for blocks in (
        (opaque_block, yes_matrix_block, quoted_true_block),
        (quoted_true_block, yes_matrix_block, opaque_block),
    ):
        family_collision = yaml.safe_load("jobs:\n" + "".join(blocks))
        prefix = unknown("policy.yml", "opaque", "step 1")
        assert run_both({**base, "policy.yml": family_collision}) == (
            prefix,
            f"{prefix}; unexpected below-floor uses: "
            "[('policy.yml', True, None), ('policy.yml', True, 'linux'), "
            "('policy.yml', 'True', None)]",
        )

    def set_companion_floor(doc, *job_names):
        for job_name in job_names:
            setup = next(
                s
                for s in doc["jobs"][job_name]["steps"]
                if "setup-python" in str(s.get("uses"))
            )
            assert setup["with"]["python-version"] == "3.12"
            setup["with"]["python-version"] = "3.14"

    # Full comparison reports independently missing allowed tuples alongside an
    # unrelated unreadable env in both file orders, while partial helper calls
    # (with or without explicit docs) omit global absence claims.
    opaque_only = {
        "policy.yml": {
            "jobs": {"opaque": {"steps": [{"run": "echo hi", "env": _ENV_EXPR}]}}
        }
    }
    both_floor = _workflow(_COMPANION)
    set_companion_floor(both_floor, "source", "wheel")
    prefix = unknown("policy.yml", "opaque", "step 1")
    both_missing = [(_COMPANION, "source", None), (_COMPANION, "wheel", None)]
    for docs in (
        {**opaque_only, **base, _COMPANION: both_floor},
        {**base, _COMPANION: both_floor, **opaque_only},
    ):
        assert run_both(docs) == (
            prefix,
            f"{prefix}; missing allowed below-floor uses: {both_missing!r}",
        )
        assert _first_failure(_below_floor_uses, docs) == prefix
        assert _first_failure(_below_floor_uses) == prefix
    monkeypatch.setattr(module, "_workflow_docs", lambda: opaque_only)
    assert _first_failure(_below_floor_uses, opaque_only) == prefix
    assert _first_failure(_below_floor_uses) == prefix

    # Uncertainty is local to the affected (workflow, job) pair: a present
    # allowed job with an unreadable job or step env is not reported missing,
    # while an independently readable sibling on the floor still is.
    source_unknown_job = _workflow(_COMPANION)
    set_companion_floor(source_unknown_job, "source", "wheel")
    source_unknown_job["jobs"]["source"]["env"] = False
    prefix = unknown(_COMPANION, "source", "job", False)
    assert run_both({**base, _COMPANION: source_unknown_job}) == (
        prefix,
        f"{prefix}; missing allowed below-floor uses: [({_COMPANION!r}, 'wheel', None)]",
    )

    wheel_unknown_step = _workflow(_COMPANION)
    set_companion_floor(wheel_unknown_step, "source", "wheel")
    wheel_unknown_step["jobs"]["wheel"]["steps"].append({"run": "echo hi", "env": None})
    step_num = len(wheel_unknown_step["jobs"]["wheel"]["steps"])
    prefix = unknown(_COMPANION, "wheel", f"step {step_num}", None)
    assert run_both({**base, _COMPANION: wheel_unknown_step}) == (
        prefix,
        f"{prefix}; missing allowed below-floor uses: [({_COMPANION!r}, 'source', None)]",
    )

    # Inherited workflow uncertainty suppresses missing claims for present jobs
    # in that workflow, but an absent job still cannot supply its tuple.
    inherited_both_present = _workflow(_COMPANION)
    inherited_both_present["env"] = None
    set_companion_floor(inherited_both_present, "source", "wheel")
    prefix = unknown(_COMPANION, "source", "workflow", None)
    assert run_both({**base, _COMPANION: inherited_both_present}) == (prefix, prefix)

    inherited_wheel_removed = _workflow(_COMPANION)
    inherited_wheel_removed["env"] = None
    set_companion_floor(inherited_wheel_removed, "source")
    del inherited_wheel_removed["jobs"]["wheel"]
    assert run_both({**base, _COMPANION: inherited_wheel_removed}) == (
        prefix,
        f"{prefix}; missing allowed below-floor uses: [({_COMPANION!r}, 'wheel', None)]",
    )

    # A renamed allowed job reports both unexpected and missing differences in
    # the full comparison, including under inherited workflow uncertainty, while
    # partial helper calls still report only the unexpected use.
    renamed = _workflow(_COMPANION)
    renamed["jobs"]["wheel-moved"] = renamed["jobs"].pop("wheel")
    renamed_docs = {**opaque_only, **base, _COMPANION: renamed}
    prefix = unknown("policy.yml", "opaque", "step 1")
    unexpected_part = (
        f"{prefix}; unexpected below-floor uses: "
        f"[({_COMPANION!r}, 'wheel-moved', None)]"
    )
    assert run_both(renamed_docs) == (
        prefix,
        f"{unexpected_part}; missing allowed below-floor uses: "
        f"[({_COMPANION!r}, 'wheel', None)]",
    )
    assert _first_failure(_below_floor_uses, renamed_docs) == unexpected_part

    renamed_inherited = _workflow(_COMPANION)
    renamed_inherited["env"] = None
    set_companion_floor(renamed_inherited, "source")
    renamed_inherited["jobs"]["wheel-moved"] = renamed_inherited["jobs"].pop("wheel")
    prefix = unknown(_COMPANION, "source", "workflow", None)
    assert run_both({**base, _COMPANION: renamed_inherited}) == (
        prefix,
        f"{prefix}; unexpected below-floor uses: "
        f"[({_COMPANION!r}, 'wheel-moved', None)]; "
        f"missing allowed below-floor uses: [({_COMPANION!r}, 'wheel', None)]",
    )


# Workflow interpreter scan (maintainer decision, 2026-11-01; extended by
# treesitter-chunker#610): flag broadly, exempt narrowly. In .yml and .yaml
# workflows, _text_offenders reports anchor and alias lines before scanning
# decoded run text and physical lines, skipping that file if it finds any.
#
# 1. Decoded run text. _run_parts selects scalar `run` values on direct
#    entries in a job's `steps` sequence and on mapping members of one level of
#    `parallel:` sequences, in block or flow mappings (deeper nested `parallel:`
#    groups stay in the physical text scan). Masking and decoded line
#    attribution start from each scalar's actual token mark, so split explicit
#    tags (such as `!!str` on an earlier line) do not hide comments or shift
#    line numbers; literal (`|`) findings point to the physical start of each
#    decoded LF line (counting preserved U+2028/U+2029 toward later source
#    locations without starting shell commands; a hit after one on the same
#    decoded line can still point to that line's start) and other styles use
#    the scalar token's opening line. Outside
#    exempt jobs, the scan matches their decoded lines against _TEXT_RULES
#    and the `-p` rule, comments, echo
#    output and heredoc bodies included. For matching, quotes and backslashes
#    are removed, so `-"p"`, `--pyth''on`, `"UV_PY""THON"` and `\-p` are seen as
#    their plain spellings. `Python3NN path` and `py launcher` also read the
#    line with only its quotes removed, which keeps a Windows backslash
#    separator. Writes to the .python-version pin are found on
#    shell words by _pin_lines, whose docstring states what it covers and what
#    it does not (decoding `parallel:` members replaces physical pin patterns
#    inside their `run` scalars with _pin_lines, so unsupported forms such as
#    `sudo tee .python-version` no longer trigger physical pin warnings).
#    Nothing is evaluated.
# 2. Physical text. Outside exempt job spans and accepted setting prefixes,
#    the physical scan checks unmasked text against the same selectors and
#    _PHYSICAL_PIN_RULES. A trailing comment can fall in the last exempt
#    job's span. The source spelling of a decoded run scalar (from its actual
#    scalar token) is skipped; tag-only empty values lack a scalar token and
#    remain unmasked.
#
# Selector names, as they appear in findings: `--python`, `-p`, `python3.N`,
# `Python3NN path`, `python@N`, `pypy@/graalpy@`, `py launcher`,
# `uv python pin|install|find`, `pyenv`, `UV_PYTHON`, `python-version`,
# `python= spec`, `tox/nox`, `docker/podman` and `write .python-version`.
#
# Workflow structure and job checks:
# - duplicate top-level `jobs` keys and string job IDs
#   (_duplicate_job_id_problems): repeated direct top-level `jobs` keys and
#   repeated direct job IDs within each composed `jobs:` mapping, matching
#   scalar keys with YAML string or value tags by exact decoded string;
# - order rule (_python_step_problems): a run step on a direct step or one
#   level of `parallel:` mapping members that names python, python3, pip, pip3,
#   pipx or pytest in its run text or effective shell must follow a qualifying
#   direct setup-python step of its job in source order (deeper nested groups
#   are not traversed);
# - container keys (_container_problems): a job-level `container:` or
#   `services:` key;
# - flow style (_flow_style_problems): a flow-style workflow root or `jobs:`;
# - computed setup inputs (_computed_setup_problems) for a direct setup-python
#   step whose `with:` is a non-mapping value;
# - direct-step version inventory, direct-step uv checks
#   (_uv_interpreter_problems) and YAML anchors or aliases.
#
# This catches plain spellings and common quoting tricks, not arbitrary shell
# obfuscation, which review has to catch.
#
# Exempt: only the whole BELOW_FLOOR_ALLOWED jobs (the BAML companion), for the
# selectors, pin writes and container keys; the duplicate top-level `jobs`,
# duplicate-job-ID, order, uv, computed-setup and flow checks apply to every
# job. Since treesitter-chunker#599 no main-package matrix entry is exempt.
# Canonical python-version: and UV_PYTHON: prefixes include literal 3.14 and an
# inline singleton. A nonempty standard sequence of literal 3.14 values can span
# any YAML list layout under a single-line string strategy.matrix.python-version
# key in ordinary YAML mappings.
# Only that key is exempted from physical selector matching; physical pin
# checks keep each piece's original text. The scan checks
# ${{ matrix.python-version }} against parsed versions, requiring
# python-version on every row of an include-only matrix (when no ordinary
# matrix axis is declared) and on every surviving or added combination of an
# ordinary matrix within local proof bounds.
# Named exclusions include `pytest -p no:`, `mkdir -p`,
# `tar -cpf`, the cache key shape `}}-py${{ matrix.python-version }}`, and
# `setup-python@`. The pytest exclusion needs `pytest` earlier in the same
# command (_command_scope).
_TEXT_RULES = (
    ("--python", re.compile(r"--python")),
    ("python3.N", re.compile(r"python3\.\d+")),
    ("Python3NN path", re.compile(r"[Pp]ython3\d\d\b")),
    ("python@N", re.compile(r"(?<!setup-)python@\d")),
    ("pypy@/graalpy@", re.compile(r"(?:pypy|graalpy)@\d")),
    ("py launcher", re.compile(r"(?i)(?<![\w.-])py(?:\.exe(?![\w.-])|[ \t]+\S)")),
    ("uv python pin|install|find", re.compile(r"\bpython[ \t]+(?:pin|install|find)\b")),
    ("pyenv", re.compile(r"(?i)pyenv")),
    ("UV_PYTHON", re.compile(r"(?i)uv_python")),
    ("python-version", re.compile(r"(?<![.\w-])python-version")),
    ("python= spec", re.compile(r"(?i)(?<![\w.-])python[ \t]*[=<>~!]=?[ \t]*\d")),
    ("tox/nox", re.compile(r"(?i)\b(?:tox|nox)")),
    ("docker/podman", re.compile(r"(?i)\b(?:docker|podman)\b")),
)
# Writes to the .python-version pin in YAML text outside a step's `run` value
# (other keys, comments, text outside jobs): redirects (including echo/printf >),
# tee/tee -a, cp/mv/install/ln onto it, sed -i, dd of=. A `run` value is decoded
# and checked by _pin_lines instead.
_PHYSICAL_PIN_RULES = (
    ("write .python-version", re.compile(r">\s*\S*\.python-version")),
    ("write .python-version", re.compile(r"\btee\b[^|;&]*\.python-version")),
    (
        "write .python-version",
        re.compile(r"\b(?:cp|mv|install|ln)\b[^|;&]*\s\S*\.python-version\b"),
    ),
    ("write .python-version", re.compile(r"\bsed\b[^|;&]*\s-i[^|;&]*\.python-version")),
    ("write .python-version", re.compile(r"\bof=\S*\.python-version")),
)
# A short-option cluster containing p: a single '-' not preceded by a letter,
# digit or '-', then letters including p (-p, -qp, -cpf, ${X}-p, {,-p}).
_SHORT_P = re.compile(r"(?<![A-Za-z0-9-])-([A-Za-z]*p[A-Za-z]*)")
_CACHE_KEY = "}}-py${{ matrix.python-version }}"
_CANONICAL_SETTING = re.compile(
    r"""^\s*(?:-\s+)?(?P<key>python-version|UV_PYTHON):[ \t]*"""
    r"""(?P<value>'3\.14'|"3\.14"|3\.14(?![\w.])|\[\s*['"]?3\.14['"]?\s*\]|"""
    r"""\$\{\{\s*matrix\.python-version\s*\}\})"""
)
_UV_COMMAND = re.compile(
    r"(^|[\s;&|(])uvx?\s+(run|sync|pip|export|build|tool|venv|lock)\b"
)
_TEXT_FIX = (
    "Each line above is a finding of the workflow interpreter scan. The quoted "
    "words below appear in the findings they explain. Main-package jobs run "
    "only on the requires-python floor (treesitter-chunker#599). "
    "For 'names a Python command before a qualifying setup-python step', put a "
    "direct actions/setup-python step in the same job before the flagged step "
    "or its parallel group. Use no if:, continue-on-error absent or a literal "
    "false and with.update-environment absent or a literal true in every "
    "letter case spelling. "
    "For 'may use a computed Python shell', put qualifying direct setup before "
    "the run or its parallel group, or give the run a concrete shell. "
    "'must be block-style mappings': write the workflow root and jobs: as "
    "block mappings, one job key per line. "
    "'runs uv without' means the scan found no usable setup or pin to guard "
    "against fallback. For a direct uv command, set a nonblank UV_PYTHON in "
    "the workflow, job or step env. A nearer null or blank value or unreadable "
    "env blocks inheritance. A nonblank step value restores the pin. "
    "Alternatively, put direct setup-python earlier in the same job with "
    "readable inputs and no if:. Omit continue-on-error or use literal false. "
    "Omit with.update-environment or use literal true for every spelling. "
    "Boolean and quoted forms count. Parallel setup and setup-uv do not qualify. "
    "The astral-sh/setup-uv action itself accepts readable direct setup-python "
    "anywhere in the job or a UV_PYTHON key in any workflow, job or action-step "
    "env mapping, even if a nearer env is unreadable. "
    "'runs a container image': remove the container: or services: key. "
    "'gives setup-python a computed with:': write that step's inputs as a "
    "literal with: mapping. "
    "'gives setup-python non-lowercase input': write the version input once "
    "as lowercase python-version. "
    "Text selectors ('--python', '-p', 'python3.N', 'Python3NN path', "
    "'python@N', 'pypy@/graalpy@', 'py launcher', 'uv python pin|install|find', "
    "'pyenv', 'UV_PYTHON', 'python-version', 'python= spec', 'tox/nox', "
    "'docker/podman'): remove or reword the spelling. Comments and echo output "
    "count, and quotes and backslashes are ignored when matching. Windows "
    "paths such as C:\\Python312\\python.exe are also read with their "
    "backslashes. A python-version or UV_PYTHON setting must be a literal 3.14. "
    "A job matrix may declare a nonempty list of literal 3.14 values. "
    "'computed or non-3.14 matrix python-version': use a literal matrix whose "
    "python-version values are all 3.14 in a uniquely attributable job, with "
    "python-version covering every row of an include-only matrix and every "
    "surviving or added combination of an ordinary matrix. "
    "'write .python-version': remove the operation that names the pin (a "
    "redirect, tee, cp, mv, install, ln, dd of= or an in-place sed). "
    "'YAML anchor/alias': write the repeated content out. "
    "'unparseable workflow YAML' and 'job names from the text': repair the "
    "YAML so that every job key parses and starts its own line. "
    "Quote or rename a job ID that YAML loads as another type (yes, on, true "
    "or null). "
    "\"duplicate top-level 'jobs' key\" and 'duplicate job ID': declare one "
    "top-level jobs: mapping and give every job in a jobs: mapping a unique "
    "string ID (quoted, escaped, !!str and !!value spellings that decode to "
    "the same string count as one key); parsed step checks see only the last "
    "loaded definition. "
    "Only a job that deliberately checks a separate distribution on its own "
    "lower minimum may be exempt: add (workflow, job, None) to "
    "BELOW_FLOOR_ALLOWED in tests/test_release_hygiene_policy.py with a "
    "reason. That exemption covers the text selectors, pin writes, container "
    "keys and interpreter values of that job, not the other checks."
)


def _normalize(line: str) -> str:
    """Remove quotes and backslashes so quoting tricks show plain spellings."""
    return line.replace("'", "").replace('"', "").replace("\\", "")


def _command_scope(line: str) -> tuple[list[int], int]:
    """Offsets in ``_normalize(line)`` where a command starts, and the offset
    up to which those starts are known for a single line.

    Lines are scanned independently with _SHELL_TOKEN before quotes and
    backslashes are removed, so a quoted or escaped operator and a redirection
    such as `2>&1`, `>|` (with optional numeric descriptor), `&>` or `&>>`
    start no command. A `redir` token matching `[0-9]*>` immediately followed
    by `|` consumes that adjacent `|` here only (advancing both cursors
    without changing _SHELL_TOKEN or the shell pin check); an escaped `\\>`
    is a word token so a following `|` still starts a new command. A command
    starts at 0 and after each `&&`, `||`, `;`, `|`, `&`, `(` and `)` operator
    token, except a single `&` immediately followed by `>` (Bash combined
    redirection; spaced `& >` and `&&>` still start a new command). Each token
    advances the offset by the length of its normalized text, keeping offsets
    aligned with ``_normalize(line)``. Starts are known up to an unterminated
    quote (later options on the same line keep their finding) or a trailing
    backslash (which leaves no later character on that line and does not carry
    scope to the next line), otherwise to the end of the line. Unquoted
    operators or parentheses inside expressions or command substitutions
    (such as `pytest ${{ inputs.x || 'tests' }} -p no:one` or
    `pytest $(cat args) -p no:one`) start a new span; moving `-p no:…`
    immediately after `pytest` avoids a finding."""
    starts, position, offset = [0], 0, 0
    while position < len(line):
        token = _SHELL_TOKEN.match(line, position)
        if token is None:
            break
        raw = token.group()
        offset += len(_normalize(raw))
        position = token.end()
        if (
            token.lastgroup == "redir"
            and re.fullmatch(r"[0-9]*>", raw)
            and line.startswith("|", position)
        ):
            position += 1
            offset += 1
        elif token.lastgroup == "op" and not (
            raw == "&" and line.startswith(">", position)
        ):
            starts.append(offset)
    return starts, offset


def _short_p_excluded(text: str, match: re.Match, scope: tuple[list[int], int]) -> bool:
    """Each named exclusion covers only its own adjacent token. The pytest
    exclusion looks for `pytest` only in the current command on the same line,
    from its last start in ``scope`` (see _command_scope) up to the option.
    An option past the known part of the line keeps its finding. This bounded
    textual heuristic does not establish which program a command runs or
    evaluate nested expansions, so `echo pytest -p no:x` is also excluded and
    moving `-p no:…` immediately after `pytest` avoids false positives after
    unquoted expression operators or command substitutions."""
    cluster, before, after = match.group(1), text[: match.start()], text[match.end() :]
    if cluster == "p" and re.search(r"\bmkdir[ \t]+$", before):
        return True
    if cluster == "cpf" and re.search(r"\btar[ \t]+$", before):
        return True
    starts, known = scope
    if cluster == "p" and re.match(r"[ =]?no:", after) and match.start() < known:
        command = max(start for start in starts if start <= match.start())
        if re.search(r"\bpytest\b", text[command : match.start()]):
            return True
    return cluster == "py" and text[max(0, match.start() - 2) :].startswith(_CACHE_KEY)


# Rules that also read a line with only its quotes removed, so a Windows path
# keeps its backslash separators (C:\Tools\PY.EXE, C:\Python312\python.exe).
_QUOTELESS_RULES = frozenset({"Python3NN path", "py launcher"})


def _scan_text(text: str) -> list[str]:
    quoteless = text.replace("'", "").replace('"', "")
    scope = _command_scope(text)
    text = _normalize(text)
    hits = [
        name
        for name, pattern in _TEXT_RULES
        if pattern.search(text)
        or (name in _QUOTELESS_RULES and pattern.search(quoteless))
    ]
    hits += [
        "-p"
        for match in _SHORT_P.finditer(text)
        if not _short_p_excluded(text, match, scope)
    ]
    return hits


def _literal_matrix_versions(job: dict) -> list[tuple[str, str | None]] | None:
    """(python-version, platform-family) pairs from a literal matrix, else None."""
    rows = _matrix_key_rows(job, "python-version")
    if isinstance(rows, str):
        return None
    top, _include, selected = rows
    if any("python-version" not in item for item in selected):
        return None
    pairs = [(str(value), None) for value in top] + [
        (str(item["python-version"]), item.get("platform-family")) for item in selected
    ]
    if not pairs or any("${{" in value for value, _family in pairs):
        return None
    return pairs


def _job_spans(text: str) -> dict[str, tuple[int, int]]:
    """Line span (0-based, end exclusive) of each job from the composed YAML.
    A span stops before the next job's key line."""
    root = yaml.compose(text)
    spans: dict[str, tuple[int, int]] = {}
    if root is None:
        return spans
    for key, value in root.value:
        if key.value != "jobs" or not isinstance(value, yaml.MappingNode):
            continue
        pairs = value.value
        for position, (job_key, job_node) in enumerate(pairs):
            end_mark = job_node.end_mark
            end = end_mark.line + (1 if end_mark.column else 0)
            if position + 1 < len(pairs):
                end = min(end, pairs[position + 1][0].start_mark.line)
            spans[job_key.value] = (
                job_key.start_mark.line,
                max(end, job_key.start_mark.line + 1),
            )
    return spans


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _matrix_jobs(root: yaml.Node | None, parsed_jobs: object) -> dict[str, dict]:
    """Map uniquely attributable written job names to their loaded job dicts.

    Requires a single block-style ``jobs:`` mapping in a block-style root
    without merge keys. Each entry must have a unique written scalar name and
    a unique safely constructed, hashable, reflexive key in ``parsed_jobs``.
    """
    if (
        not isinstance(root, yaml.MappingNode)
        or root.flow_style
        or not isinstance(parsed_jobs, dict)
    ):
        return {}
    if any(
        isinstance(key, yaml.ScalarNode) and key.tag == _MERGE_TAG
        for key, _value in root.value
    ):
        return {}
    jobs_pairs = [
        (key, value)
        for key, value in root.value
        if isinstance(key, yaml.ScalarNode) and key.value == "jobs"
    ]
    if (
        len(jobs_pairs) != 1
        or jobs_pairs[0][0].tag != _STR_TAG
        or not isinstance(jobs_pairs[0][1], yaml.MappingNode)
        or jobs_pairs[0][1].flow_style
    ):
        return {}
    jobs_node = jobs_pairs[0][1]
    if any(
        isinstance(key, yaml.ScalarNode) and key.tag == _MERGE_TAG
        for key, _value in jobs_node.value
    ):
        return {}
    constructor = yaml.constructor.SafeConstructor()
    raw_counts: Counter[str] = Counter()
    loaded_counts: Counter[object] = Counter()
    entries: list[tuple[str, object]] = []
    for job_key, _job_node in jobs_node.value:
        if not isinstance(job_key, yaml.ScalarNode) or not isinstance(
            job_key.value, str
        ):
            continue
        name = job_key.value
        raw_counts[name] += 1
        try:
            loaded = constructor.construct_object(job_key, deep=True)
            hash(loaded)
        except (yaml.YAMLError, TypeError, ValueError, KeyError, AttributeError):
            continue
        if not operator.eq(loaded, loaded):
            continue
        loaded_counts[loaded] += 1
        entries.append((name, loaded))
    return {
        name: job_dict
        for name, loaded in entries
        if raw_counts[name] == 1
        and loaded_counts[loaded] == 1
        and loaded in parsed_jobs
        and isinstance(job_dict := parsed_jobs[loaded], dict)
    }


def _has_effective_uv_python(workflow_env: object, job: dict, step: dict) -> bool:
    """Whether the nearest deciding env scope declares a nonblank UV_PYTHON.
    Uses _uv_python_env so an unreadable nearer layer, null or whitespace
    cannot establish or inherit a pin unless a nearer explicit key restores it."""
    _scope, env = _uv_python_env(workflow_env, job, step)
    if not isinstance(env, dict):
        return False
    value = env.get("UV_PYTHON")
    return value is not None and bool(str(value).strip())


def _uv_interpreter_problems(workflow: str, text: str) -> list[str]:
    """Each direct uv command needs an earlier qualifying direct setup-python
    step or an effective nonblank UV_PYTHON in its workflow, job or step env.
    An astral-sh/setup-uv action keeps the job-wide readable setup-python
    exemption and env key check. A UV_PYTHON on a sibling step does not count."""
    doc = yaml.safe_load(text) or {}
    workflow_env = doc.get("env", {})
    workflow_has_key = isinstance(workflow_env, dict) and "UV_PYTHON" in workflow_env
    problems = []
    for name, job in (doc.get("jobs") or {}).items():
        has_readable_setup = bool(_setup_python_versions(job))
        job_env = job.get("env")
        action_inherited = workflow_has_key or (
            isinstance(job_env, dict) and "UV_PYTHON" in job_env
        )
        prior_setup = False
        for number, step in enumerate(job.get("steps") or [], start=1):
            if not isinstance(step, dict):
                continue
            if _qualifying_setup_python(step):
                prior_setup = True
                continue
            if _UV_COMMAND.search(str(step.get("run", ""))):
                if not (
                    prior_setup or _has_effective_uv_python(workflow_env, job, step)
                ):
                    target = (
                        "an earlier qualifying setup-python step"
                        if has_readable_setup
                        else "setup-python"
                    )
                    problems.append(
                        f"{workflow}: [{name}] step {number} runs uv without {target} "
                        "or UV_PYTHON in its workflow, job or step env, so it would "
                        "fall back to the .python-version pin"
                    )
            elif str(step.get("uses", "")).startswith("astral-sh/setup-uv"):
                step_env = step.get("env")
                has_action_pin = action_inherited or (
                    isinstance(step_env, dict) and "UV_PYTHON" in step_env
                )
                if not (has_readable_setup or has_action_pin):
                    problems.append(
                        f"{workflow}: [{name}] step {number} runs uv without "
                        "setup-python or UV_PYTHON in its workflow, job or step env, "
                        "so it would fall back to the .python-version pin"
                    )
    return problems


_PYTHON_COMMAND = re.compile(
    r"(?<![\w.-])(?:python3?|pip3?|pipx|pytest)(?:\.exe)?(?![\w.-])", re.I
)


def _default_shell(
    scope: dict, inherited: str | None, *, job_scope: bool = False
) -> str | None:
    """Return the effective default shell, with None for a computed job shell."""
    defaults = scope.get("defaults")
    run = defaults.get("run") if isinstance(defaults, dict) else None
    setting = run.get("shell") if isinstance(run, dict) else run
    if job_scope and isinstance(setting, str) and "${{" in setting:
        return None
    if isinstance(run, dict) and "shell" in run:
        return str(setting)
    return inherited


def _updates_environment(inputs: dict) -> bool:
    """Whether every string key of a setup-python `with:` mapping that equals
    update-environment in any letter case has a true value (a boolean or its
    string spelling). An absent input counts as true. When several spellings
    are present, each must be true. This local rule makes no claim about which
    spelling the runner reads. Keys of other types are ignored."""
    return all(
        str(value).lower() == "true"
        for key, value in inputs.items()
        if isinstance(key, str) and key.lower() == "update-environment"
    )


def _qualifying_setup_python(step: dict) -> bool:
    """Whether a direct step is an unconditional actions/setup-python step
    with continue-on-error absent or false, readable inputs and every
    update-environment spelling absent or true."""
    if not isinstance(step, dict):
        return False
    inputs = _step_inputs(step)
    return (
        str(step.get("uses", "")).startswith("actions/setup-python@")
        and "if" not in step
        and str(step.get("continue-on-error", False)).lower() == "false"
        and inputs is not None
        and _updates_environment(inputs)
    )


def _python_step_problems(workflow: str, text: str) -> list[str]:
    """Report runs that name or may use Python before qualifying setup.

    A step counts when `python`, `python3`, `pip`, `pip3`, `pipx` or `pytest`
    (any case, with or without `.exe`) appears as a whole word in its run text
    or in its effective shell, read as written and with quotes and backslashes
    removed. A step shell takes precedence over job and workflow defaults.
    An unknown effective job shell (computed `defaults.run` or
    `defaults.run.shell`) yields an uncertainty finding when the run text
    supplies no Python command. Scan direct steps and one level of `parallel:`
    mapping members until the first qualifying direct actions/setup-python
    step; deeper nested groups are not traversed by the order check.
    Qualification requires no `if`, `continue-on-error` absent or false,
    readable inputs (a computed `with:` never qualifies), and every
    `with.update-environment` in any letter case absent or true (booleans or
    their string spellings). This checks source step order as written, not
    runtime execution; it does not check which interpreter a command resolves
    to, a command reached through a variable or another program, an action's
    own steps, or a reusable workflow."""
    doc = yaml.safe_load(text) or {}
    workflow_shell = _default_shell(doc, "")
    problems = []
    for name, job in (doc.get("jobs") or {}).items():
        job_shell = _default_shell(job, workflow_shell, job_scope=True)
        for number, step in enumerate(job.get("steps") or [], 1):
            if _qualifying_setup_python(step):
                break
            candidates = [(str(number), step)]
            parallel = step.get("parallel")
            if isinstance(parallel, list):
                candidates.extend(
                    (f"{number} parallel member {index}", member)
                    for index, member in enumerate(parallel, 1)
                    if isinstance(member, dict)
                )
            for location, candidate in candidates:
                if "run" not in candidate:
                    continue
                shell = str(candidate["shell"]) if "shell" in candidate else job_shell
                parts = (str(candidate["run"]), shell or "")
                if any(
                    _PYTHON_COMMAND.search(s)
                    for part in parts
                    for s in (part, _normalize(part))
                ):
                    reason = "names a Python command"
                elif shell is None:
                    reason = "may use a computed Python shell"
                else:
                    continue
                problems.append(
                    f"{workflow}: [{name}] step {location} {reason} "
                    "before a qualifying setup-python step"
                )
    return problems


def _computed_setup_problems(workflow: str, jobs: dict) -> list[str]:
    """Report each setup-python step whose `with:` is computed, in every job.
    Its python-version and update-environment cannot be read."""
    return [
        f"{workflow}: [{name}] step {number} gives setup-python a computed with:, "
        "whose inputs this scan cannot see"
        for name, job in jobs.items()
        for number, step in enumerate(job.get("steps") or [], 1)
        if str(step.get("uses", "")).startswith("actions/setup-python@")
        and _step_inputs(step) is None
    ]


def _setup_version_key_problems(workflow: str, jobs: dict) -> list[str]:
    """Report each other letter-case spelling of python-version among the
    readable inputs of a direct setup-python step, in every job and in mapping
    order. The version reader takes only the lowercase key."""
    return [
        f"{workflow}: [{name}] step {number} gives setup-python non-lowercase "
        f"input {key!r}; use one lowercase 'python-version' key"
        for name, job in jobs.items()
        for number, step in enumerate(job.get("steps") or [], 1)
        if isinstance(step, dict)
        and str(step.get("uses", "")).startswith("actions/setup-python@")
        and (inputs := _step_inputs(step)) is not None
        for key in inputs
        if isinstance(key, str)
        and key != "python-version"
        and key.lower() == "python-version"
    ]


def _container_problems(workflow: str, text: str) -> list[str]:
    """Report a job-level `container:` or `services:` key, whatever the image,
    outside the whole-job BELOW_FLOOR_ALLOWED entries."""
    doc = yaml.safe_load(text) or {}
    problems = []
    for name, job in (doc.get("jobs") or {}).items():
        if (workflow, name, None) in BELOW_FLOOR_ALLOWED:
            continue
        for key in ("container", "services"):
            if key in job:
                problems.append(
                    f"{workflow}: [{name}] {key}: runs a container image, whose "
                    "interpreter this scan cannot see"
                )
    return problems


def _flow_style_problems(workflow: str, text: str) -> list[str]:
    """Report a workflow whose root mapping or `jobs:` mapping is flow style
    (`{...}`), where several job keys can share a line and line attribution to
    jobs no longer holds. Deeper flow mappings are not reported."""
    root = yaml.compose(text)
    if not isinstance(root, yaml.MappingNode):
        return []
    nodes = [root, *_mapping_values(root, "jobs")]
    if any(isinstance(node, yaml.MappingNode) and node.flow_style for node in nodes):
        return [
            f"{workflow}: the workflow root and jobs: must be block-style "
            "mappings, one job key per line"
        ]
    return []


# Shell tokens of a decoded `run` value, matched at the cursor. An operator is a
# different token from a quoted or escaped word that decodes to the same text.
_SHELL_TOKEN = re.compile(
    r"""(?P<space>[ \t]+)|(?P<comment>\#[^\n]*)"""
    r"""|(?P<redir>[0-9]*(?:>>|>&|<&|>|<))"""
    r"""|(?P<op>&&|\|\||[();|&\n])"""
    r"""|(?P<word>(?:[^ \t\n'"\\();|&<>]|\\[\s\S]|'[^']*'|"(?:\\[\s\S]|[^"\\])*")+)"""
)
_SHELL_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
_PIN_FILE_COMMANDS = frozenset({"tee", "cp", "mv", "install", "ln"})
_SED_PLAIN_FLAGS = "nErsuzb"
_PIN_WRITE = "write .python-version"


def _is_pin(word: str) -> bool:
    """The final slash-delimited component is exactly ``.python-version``."""
    return word.rsplit("/", 1)[-1] == ".python-version"


def _sed_pin_lines(args: list[tuple[str, int]]) -> list[int]:
    """Lines of pin file operands of an in-place sed. Recognizes -i[SUFFIX]
    (also after no-argument flags, as in -Ei), --in-place[=SUFFIX], and the
    script options -e/-f/--expression/--file with attached or separate values.
    Without a script option the first positional is the script, not a file."""
    in_place = explicit_script = False
    positionals: list[tuple[str, int]] = []
    words = iter(args)
    for word, line in words:
        if word == "--":
            positionals.extend(words)
        elif word.startswith("--"):
            name, has_value, _value = word[2:].partition("=")
            if name == "in-place":
                in_place = True
            elif name in ("expression", "file"):
                explicit_script = True
                if not has_value:
                    next(words, None)
        elif word.startswith("-") and len(word) > 1:
            for end, flag in enumerate(word[1:], start=2):
                if flag == "i":
                    in_place = True
                    break
                if flag in "ef":
                    explicit_script = True
                    if end == len(word):
                        next(words, None)
                    break
                if flag not in _SED_PLAIN_FLAGS:
                    break
        else:
            positionals.append((word, line))
    files = positionals if explicit_script else positionals[1:]
    return [line for word, line in files if in_place and _is_pin(word)]


def _command_pin_lines(argv: list[tuple[str, int]]) -> list[int]:
    """Lines where one simple command names the pin: tee/cp/mv/install/ln with
    it as a separate argument (source or destination), dd of=, in-place sed."""
    if not argv:
        return []
    command, args = argv[0][0], argv[1:]
    if command in _PIN_FILE_COMMANDS:
        return [line for word, line in args if _is_pin(word)]
    if command == "dd":
        return [
            line
            for word, line in args
            if word.startswith("of=") and _is_pin(word.removeprefix("of="))
        ]
    if command == "sed":
        return _sed_pin_lines(args)
    return []


def _pin_lines(script: str) -> list[int]:
    """0-based decoded lines of ``script`` that write the .python-version pin.

    Covers `>`/`>>` redirection targets and the commands of _command_pin_lines,
    spelled as bare command names in simple commands, pipelines (including a
    leading `!`), lists and parenthesized groups. Nothing is evaluated. Not
    covered: eval, nested shell strings, heredoc bodies, line continuations,
    wrappers such as sudo or env, a command given by path, a command after
    `then`, `do`, `else` or `{` on the same line, `>|` and `>&FILE`, non-POSIX
    syntax such as `$'...'`, and a path built by a variable, a glob or a
    command substitution. The scan stops at the first unterminated quote or
    trailing backslash."""
    found: list[int] = []
    argv: list[tuple[str, int]] = []
    redirect: bool | None = None  # pending target; True when it is written
    line = position = 0
    while position < len(script):
        token = _SHELL_TOKEN.match(script, position)
        if token is None:
            break
        raw = token.group()
        if token.lastgroup == "word":
            lexer = shlex.shlex(raw, posix=True)
            lexer.whitespace = ""
            lexer.whitespace_split = True
            lexer.commenters = ""
            (word,) = lexer
            if redirect is not None:
                if redirect and _is_pin(word):
                    found.append(line)
                redirect = None
            elif argv or not (_SHELL_ASSIGNMENT.match(raw) or raw == "!"):
                argv.append((word, line))
        elif token.lastgroup == "redir":
            redirect = raw.lstrip("0123456789") in (">", ">>")
        elif token.lastgroup == "op":
            found += _command_pin_lines(argv)
            argv, redirect = [], None
        line += raw.count("\n")
        position = token.end()
    return found + _command_pin_lines(argv)


def _mapping_values(node: yaml.Node | None, key: str) -> list[yaml.Node]:
    """Every value stored under ``key`` in a mapping node, duplicates included."""
    if not isinstance(node, yaml.MappingNode):
        return []
    return [
        value
        for name, value in node.value
        if isinstance(name, yaml.ScalarNode) and name.value == key
    ]


def _yaml_token_index(text: str) -> tuple[list[int], dict[int, list[yaml.Mark]]]:
    """Scan tokens once for 1-based anchor/alias lines and scalar token starts
    indexed by exclusive end index."""
    anchors: set[int] = set()
    scalar_starts: dict[int, list[yaml.Mark]] = {}
    for token in yaml.scan(text):
        if isinstance(token, (yaml.AnchorToken, yaml.AliasToken)):
            anchors.add(token.start_mark.line + 1)
        elif isinstance(token, yaml.ScalarToken):
            scalar_starts.setdefault(token.end_mark.index, []).append(token.start_mark)
    return sorted(anchors), scalar_starts


def _scalar_origin(
    node: yaml.ScalarNode, scalar_starts: dict[int, list[yaml.Mark]]
) -> yaml.Mark | None:
    """Return the actual scalar token start mark inside ``node``, or None when
    the node has no scalar token (such as a tag-only or implicit empty value)."""
    matches = [
        mark
        for mark in scalar_starts.get(node.end_mark.index, ())
        if node.start_mark.index <= mark.index
    ]
    return matches[0] if len(matches) == 1 else None


def _run_parts(
    root: yaml.Node | None,
    text: str,
    scalar_starts: dict[int, list[yaml.Mark]] | None = None,
) -> tuple[
    list[tuple[str, yaml.ScalarNode, yaml.Mark]], dict[int, list[tuple[int, int]]]
]:
    """Collect run scalars from direct steps and one level of parallel members.

    Both block and flow sequences can hold these step mappings. Each returned
    item pairs the job name, composed scalar node, and actual scalar token
    start mark so split explicit tags neither shift masks nor move decoded
    origins. Tag-only or implicit empty values lack a scalar token and stay
    unmasked, distinct from explicitly empty quoted scalars. The masks give
    half-open source-index intervals relative to each zero-based physical line
    start. Block scalar masks start on the line after the scalar's actual
    header, leaving tag-line, intervening and header comments visible. Deeper
    nested parallel groups and run values reached by other paths stay in the
    physical text scan."""
    if scalar_starts is None:
        _, scalar_starts = _yaml_token_index(text)
    lines = text.splitlines()
    line_starts = _line_starts(text)
    parts: list[tuple[str, yaml.ScalarNode, yaml.Mark]] = []
    masked: dict[int, list[tuple[int, int]]] = {}
    for jobs in _mapping_values(root, "jobs"):
        if not isinstance(jobs, yaml.MappingNode):
            continue
        for job_key, job in jobs.value:
            for steps in _mapping_values(job, "steps"):
                if not isinstance(steps, yaml.SequenceNode):
                    continue
                for step in steps.value:
                    runs = _mapping_values(step, "run")
                    for parallel in _mapping_values(step, "parallel"):
                        if isinstance(parallel, yaml.SequenceNode):
                            for member in parallel.value:
                                runs.extend(_mapping_values(member, "run"))
                    for run in runs:
                        if not isinstance(run, yaml.ScalarNode):
                            continue
                        start = _scalar_origin(run, scalar_starts)
                        if start is None:
                            continue
                        end = run.end_mark
                        parts.append((job_key.value, run, start))
                        first = start.line + (1 if run.style in ("|", ">") else 0)
                        for index in range(first, min(end.line, len(lines) - 1) + 1):
                            offset = line_starts[index]
                            left = start.index - offset if index == start.line else 0
                            right = (
                                end.index - offset
                                if index == end.line
                                else len(lines[index])
                            )
                            if right > left:
                                masked.setdefault(index, []).append((left, right))
    return parts, masked


_STR_TAG = "tag:yaml.org,2002:str"
_MAP_TAG = "tag:yaml.org,2002:map"
_SEQ_TAG = "tag:yaml.org,2002:seq"
_FLOOR_TAGS = frozenset({_STR_TAG, "tag:yaml.org,2002:float"})


def _standard_mapping_values(node: yaml.Node | None, key: str) -> list[yaml.Node]:
    """Every value stored under a standard string ``key`` in a standard mapping."""
    if not (isinstance(node, yaml.MappingNode) and node.tag == _MAP_TAG):
        return []
    return [
        value
        for name, value in node.value
        if isinstance(name, yaml.ScalarNode)
        and name.tag == _STR_TAG
        and name.value == key
    ]


def _line_starts(text: str) -> list[int]:
    """0-based character offset where each physical line of ``text`` starts."""
    starts: list[int] = []
    offset = 0
    for line in text.splitlines(keepends=True):
        starts.append(offset)
        offset += len(line)
    return starts


def _floor_matrix_keys(
    root: yaml.Node | None, text: str
) -> dict[int, list[tuple[int, int]]]:
    """Map 0-based lines to source-index spans of accepted matrix keys.

    Each single-line string python-version key under a job's strategy.matrix is
    eligible when every mapping on the path uses the standard map tag and the
    value is a nonempty standard sequence of literal 3.14 items. Spans use
    PyYAML mark indices relative to each physical line start and withhold the
    exemption when an offset cannot be verified against ``text``.
    """
    lines = text.splitlines()
    line_starts = _line_starts(text)
    keys: dict[int, list[tuple[int, int]]] = {}
    matrices = (
        matrix
        for jobs in _standard_mapping_values(root, "jobs")
        if isinstance(jobs, yaml.MappingNode) and jobs.tag == _MAP_TAG
        for _job_key, job in jobs.value
        for strategy in _standard_mapping_values(job, "strategy")
        for matrix in _standard_mapping_values(strategy, "matrix")
        if isinstance(matrix, yaml.MappingNode) and matrix.tag == _MAP_TAG
    )
    for matrix in matrices:
        for key, versions in matrix.value:
            start, end = key.start_mark, key.end_mark
            if (
                isinstance(key, yaml.ScalarNode)
                and key.tag == _STR_TAG
                and key.value == "python-version"
                and start.line == end.line
                and isinstance(versions, yaml.SequenceNode)
                and versions.tag == _SEQ_TAG
                and versions.value
                and all(
                    isinstance(item, yaml.ScalarNode)
                    and item.value == PRIMARY_PYTHON
                    and item.tag in _FLOOR_TAGS
                    for item in versions.value
                )
            ):
                line_index = start.line
                if not (0 <= line_index < len(line_starts)):
                    continue
                offset = line_starts[line_index]
                left = start.index - offset
                right = end.index - offset
                if (
                    0 <= left < right <= len(lines[line_index])
                    and start.buffer is not None
                    and start.buffer is end.buffer
                    and start.pointer is not None
                    and end.pointer is not None
                    and lines[line_index][left:right]
                    == start.buffer[start.pointer : end.pointer]
                ):
                    keys.setdefault(line_index, []).append((left, right))
    return keys


def _unmasked_spans(
    line: str, start: int, intervals: list[tuple[int, int]]
) -> list[tuple[int, int]]:
    """Non-blank half-open spans of ``line[start:]`` outside every interval."""
    spans = []
    for left, right in sorted(intervals):
        if left > start:
            spans.append((start, min(left, len(line))))
        start = max(start, right)
    if start < len(line):
        spans.append((start, len(line)))
    return [(left, right) for left, right in spans if line[left:right].strip()]


def _yaml_anchor_lines(text: str) -> list[int]:
    """Return each 1-based line holding a YAML anchor or alias token once."""
    return _yaml_token_index(text)[0]


_DUPLICATE_KEY_TAGS = frozenset({_STR_TAG, "tag:yaml.org,2002:value"})


def _is_duplicate_string_key(node: yaml.Node) -> bool:
    """Return whether ``node`` is a scalar key loaded as a string by PyYAML's
    duplicate-check scope (YAML string or value tag)."""
    return (
        isinstance(node, yaml.ScalarNode)
        and node.tag in _DUPLICATE_KEY_TAGS
        and isinstance(node.value, str)
    )


def _duplicate_job_id_problems(workflow: str, root: yaml.Node | None) -> list[str]:
    """Report repeated top-level ``jobs`` keys and repeated direct job IDs
    within each composed ``jobs:`` mapping.

    Matches direct scalar keys carrying the YAML string or value tag at both
    levels by exact decoded string. Reports each repeated top-level ``jobs``
    key against its first 1-based declaration line before scanning its mapping
    value with an independent first-declaration table.
    """
    if not isinstance(root, yaml.MappingNode):
        return []
    problems: list[str] = []
    first_jobs_line: int | None = None
    for root_key, jobs in root.value:
        if not (_is_duplicate_string_key(root_key) and root_key.value == "jobs"):
            continue
        root_line = root_key.start_mark.line + 1
        if first_jobs_line is None:
            first_jobs_line = root_line
        else:
            problems.append(
                f"{workflow}:{root_line} duplicate top-level 'jobs' key "
                f"(first declared on line {first_jobs_line})"
            )
        if not isinstance(jobs, yaml.MappingNode):
            continue
        first_lines: dict[str, int] = {}
        for job_key, _job in jobs.value:
            if not _is_duplicate_string_key(job_key):
                continue
            line = job_key.start_mark.line + 1
            first = first_lines.get(job_key.value)
            if first is None:
                first_lines[job_key.value] = line
            else:
                problems.append(
                    f"{workflow}:{line} duplicate job ID {job_key.value!r} "
                    f"(first declared on line {first})"
                )
    return problems


def _text_offenders(texts: dict[str, str] | None = None) -> list[str]:
    if texts is None:
        texts = _workflow_texts()
    return [
        offender
        for workflow, text in texts.items()
        for offender in _workflow_text_offenders(workflow, text)
    ]


@lru_cache(maxsize=128)
def _workflow_text_offenders(workflow: str, text: str) -> tuple[str, ...]:
    """Return one workflow's ordered findings as an immutable cache value."""
    offenders = []
    lines = text.splitlines()
    try:
        root = yaml.compose(text)
    except yaml.YAMLError as error:
        offenders.append(f"{workflow}: unparseable workflow YAML: {error}")
        return tuple(offenders)
    anchor_lines, scalar_starts = _yaml_token_index(text)
    if anchor_lines:
        return tuple(
            f"{workflow}:{number} YAML anchor/alias: {lines[number - 1].strip()}"
            for number in anchor_lines
        )
    duplicate_jobs = _duplicate_job_id_problems(workflow, root)
    parsed_jobs = (yaml.safe_load(text) or {}).get("jobs") or {}
    spans = _job_spans(text)
    if set(spans) != set(parsed_jobs):
        offenders.append(
            f"{workflow}: job names from the text {sorted(spans)} differ from "
            f"the parsed jobs {sorted(parsed_jobs, key=str)}"
        )
    offenders += duplicate_jobs
    offenders += _computed_setup_problems(workflow, parsed_jobs)
    offenders += _setup_version_key_problems(workflow, parsed_jobs)
    offenders += _uv_interpreter_problems(workflow, text)
    offenders += _python_step_problems(workflow, text)
    offenders += _container_problems(workflow, text)
    offenders += _flow_style_problems(workflow, text)
    owner: list[str | None] = [None] * len(lines)
    exempt = [False] * len(lines)
    for job, (start, end) in spans.items():
        for index in range(start, min(end, len(lines))):
            owner[index] = job
            if (workflow, job, None) in BELOW_FLOOR_ALLOWED:
                exempt[index] = True
    # Labels per (source line, job), each distinct label once, so a hit
    # found in both the decoded run text and the physical text reports once.
    labels: dict[tuple[int, str | None], list[str]] = {}

    def add(index: int, job: str | None, hits: list[str]) -> None:
        found = labels.setdefault((index, job), [])
        found += [hit for hit in dict.fromkeys(hits) if hit not in found]

    # Decoded scan: each step's `run` value is read once, as the shell gets
    # it. Literal (`|`) findings point to the physical start of each decoded LF
    # line: preserved U+2028/U+2029 count toward later source locations without
    # starting shell commands, while a hit after one on the same decoded line
    # can still point to that line's start. Every other style reports the
    # scalar token's opening line.
    parts, masked = _run_parts(root, text, scalar_starts)
    for job, node, start in parts:
        if (workflow, job, None) in BELOW_FLOOR_ALLOWED:
            continue
        first = start.line
        decoded_lines = node.value.split("\n")
        literal_starts: list[int] = []
        if node.style == "|":
            physical = first + 1
            for line in decoded_lines:
                literal_starts.append(min(physical, len(lines) - 1))
                physical += 1 + line.count("\u2028") + line.count("\u2029")

        def source(
            decoded: int,
            first=first,
            literal=node.style == "|",
            literal_starts=literal_starts,
        ) -> int:
            return literal_starts[decoded] if literal else first

        for decoded, line in enumerate(decoded_lines):
            add(source(decoded), job, _scan_text(line))
        for decoded in _pin_lines(node.value):
            add(source(decoded), job, [_PIN_WRITE])
    # Physical scan: every other character of the file. The source spelling
    # of a `run` value is not scanned again, and text on either side of one
    # is scanned as separate pieces.
    floor_keys = _floor_matrix_keys(root, text)
    matrix_jobs = _matrix_jobs(root, parsed_jobs)
    for index, line in enumerate(lines):
        if exempt[index]:
            continue
        job = owner[index]
        intervals = masked.get(index, [])
        start, hits = 0, []
        canonical = _CANONICAL_SETTING.match(line)
        if canonical and not any(
            left < canonical.end() and line[left:right].strip()
            for left, right in intervals
        ):
            accepted = True
            if "matrix.python-version" in canonical.group("value"):
                resolved = matrix_jobs.get(job) if job is not None else None
                pairs = _literal_matrix_versions(resolved or {})
                accepted = pairs is not None and all(
                    version == PRIMARY_PYTHON for version, _family in pairs
                )
                if not accepted:
                    hits.append("computed or non-3.14 matrix python-version")
            if accepted:
                start = canonical.end()
        # Blank only accepted key spans for selector matching while keeping
        # each piece's original text intact for physical pin checks.
        visible = line
        for left, right in floor_keys.get(index, []):
            visible = visible[:left] + " " * (right - left) + visible[right:]
        for left, right in _unmasked_spans(line, start, intervals):
            visible_piece = visible[left:right]
            if visible_piece.strip():
                hits += _scan_text(visible_piece)
            plain = _normalize(line[left:right])
            hits += [
                name for name, pattern in _PHYSICAL_PIN_RULES if pattern.search(plain)
            ]
        add(index, job, hits)
    offenders += [
        f"{workflow}:{index + 1} [{job or '<workflow>'}] {hit}: "
        f"{lines[index].strip()}"
        for (index, job), hits in sorted(labels.items(), key=lambda item: item[0][0])
        for hit in hits
    ]
    return tuple(offenders)


def _assert_no_text_offenders(texts: dict[str, str] | None = None) -> None:
    offenders = _text_offenders(texts)
    assert not offenders, "\n".join([*offenders, "", _TEXT_FIX])


def test_workflow_text_mentions_no_interpreter_switch_outside_baml_jobs():
    _assert_no_text_offenders()


def test_text_job_attribution_matches_parsed_jobs():
    """Every workflow declares one top-level jobs: mapping with unique string
    job IDs, each parsed job owns a non-empty span of lines, and no span
    reaches the next job's key line."""
    for workflow, text in _workflow_texts().items():
        root = yaml.compose(text)
        assert isinstance(root, yaml.MappingNode), workflow
        jobs_keys = [
            key
            for key, _value in root.value
            if _is_duplicate_string_key(key) and key.value == "jobs"
        ]
        assert len(jobs_keys) == 1, workflow
        assert _duplicate_job_id_problems(workflow, root) == [], workflow
        spans = _job_spans(text)
        parsed = (yaml.safe_load(text) or {}).get("jobs") or {}
        assert set(spans) == set(parsed), workflow
        ordered = sorted(spans.values())
        assert all(end > start for start, end in ordered), workflow
        assert all(a[1] <= b[0] for a, b in zip(ordered, ordered[1:])), workflow


def test_workflows_use_no_yaml_anchors_or_aliases():
    for workflow, text in _workflow_texts().items():
        assert _yaml_anchor_lines(text) == [], workflow


ANCHOR_TOKEN_LINES = {
    "tag-then-anchor": (
        "name: !!str\n  &title Demo\non: push\n",
        ["policy.yml:2 YAML anchor/alias: &title Demo"],
    ),
    "outer-and-inner": (
        "name: policy\non: push\nenv: &outer {A: !!str\n  &inner ok}\n",
        [
            "policy.yml:3 YAML anchor/alias: env: &outer {A: !!str",
            "policy.yml:4 YAML anchor/alias: &inner ok}",
        ],
    ),
    "split-anchor-then-alias": (
        "name: policy\non: push\nenv:\n  A: !!str\n    &value ok\n\n\n  B: *value\n",
        [
            "policy.yml:5 YAML anchor/alias: &value ok",
            "policy.yml:8 YAML anchor/alias: B: *value",
        ],
    ),
    "anchor-before-tag": (
        "name: &title\n  !!str Demo\non: push\n",
        ["policy.yml:1 YAML anchor/alias: name: &title"],
    ),
    "same-line": (
        "name: policy\non: push\nenv: {A: &v ok, B: *v}\n",
        ["policy.yml:3 YAML anchor/alias: env: {A: &v ok, B: *v}"],
    ),
    "not-tokens": ("name: 'a & *b' # &x *x\non: push\n", []),
}


@pytest.mark.parametrize("case", sorted(ANCHOR_TOKEN_LINES))
def test_anchor_findings_name_the_token_line(case):
    header, expected = ANCHOR_TOKEN_LINES[case]
    command = "echo one && echo two" if case == "not-tokens" else "python3.12 -V"
    jobs = (
        f"jobs:\n  test:\n    runs-on: ubuntu-latest\n"
        f"    steps:\n    - run: {command}\n"
    )
    assert _text_offenders({"policy.yml": header + jobs}) == expected


@pytest.mark.parametrize(
    "text",
    ["name: *missing\n", "name: &title Demo\non: [push\n"],
    ids=["undefined-alias", "unclosed-flow"],
)
def test_unparseable_workflow_reports_only_the_parse_error(text):
    with pytest.raises(yaml.YAMLError) as error:
        yaml.compose(text)
    assert _text_offenders({"policy.yml": text}) == [
        f"policy.yml: unparseable workflow YAML: {error.value}"
    ]


# Mutation tests. Each edits workflow text in memory and must be rejected with
# the fix message, attributed to the mutated workflow.
_CI_PYTEST = '          if [ "$GITHUB_EVENT_NAME" = "schedule" ] || [ "$GITHUB_EVENT_NAME" = "workflow_dispatch" ]; then\n'


def _insert_ci(inserted: str):
    return ("ci.yml", _CI_PYTEST, inserted + _CI_PYTEST)


def _insert_ci_line(line: str):
    return _insert_ci("          " + line + "\n")


def _docs_job(name: str, body: str, runner: str = "ubuntu-latest", keys: str = ""):
    """A new first job in docs.yml. Without extra job ``keys`` its first step
    is on line 20."""
    return (
        "docs.yml",
        "jobs:\n",
        f"jobs:\n  {name}:\n    runs-on: {runner}\n    permissions:\n"
        f"      contents: read\n{keys}    steps:\n{body}",
    )


_SETUP = "    - uses: actions/setup-python@v5\n"
_SETUP_WITH = "      with:\n        python-version: '3.14'\n"
_COMPUTED_WITH = "      with: ${{ fromJSON(vars.SETUP_INPUTS) }}\n"
_PYTHON_SHELL = "    defaults:\n      run:\n        shell: python\n"
# Three jobs on shared lines: `NOTE: python3.12` belongs to `other` but sits on
# the line of the exempt `source` key.
_FLOW_JOBS = """name: flow
on: push
jobs: {other: {runs-on: ubuntu-latest, steps: [{run: echo hi}],
  env: {NOTE: python3.12}}, source: {runs-on: ubuntu-latest, steps: [{run: echo hi}]},
  wheel: {runs-on: ubuntu-latest, steps: [{run: echo hi}]}}
"""
_BLOCK_JOBS = """name: flow
on: push
jobs:
  other:
    runs-on: ubuntu-latest
    env:
      NOTE: python3.12
    steps:
    - run: echo hi
  source:
    runs-on: ubuntu-latest
    steps:
    - run: echo hi
  wheel:
    runs-on: ubuntu-latest
    steps:
    - run: echo hi
"""


TEXT_MUTATIONS = {
    "M502-text-job-shell-expression": _docs_job(
        "computed",
        "    - run: print(1)\n",
        keys="    defaults:\n      run:\n        shell: ${{ vars.PY_SHELL }}\n",
    ),
    "M502-text-job-run-expression": _docs_job(
        "whole",
        "    - run: print(1)\n",
        keys="    strategy:\n"
        "      matrix:\n"
        "        defaults: [{shell: python}]\n"
        "    defaults:\n"
        "      run: ${{ matrix.defaults }}\n",
    ),
    "M502-text-parallel-order": _docs_job(
        "branches",
        "    - parallel:\n"
        "        - uses: actions/setup-python@v5\n"
        "          with:\n"
        "            python-version: '3.14'\n"
        "        - run: python -V\n",
    ),
    "M502-text-parallel-escape": _docs_job(
        "escaped",
        "    - parallel:\n"
        r'        - run: "echo --pyth\x6fn"'
        "\n"
        "        - run: echo ok\n",
    ),
    # reviewers' shell bypasses (#591 round 3, #605 round 1)
    "M502-text-uv-python": _insert_ci("          uv run --python 3.12 -V\n"),
    "M502-text-if-prefix": _insert_ci(
        "          if uv run --python 3.12 --locked python -V; then echo ok; fi\n"
    ),
    "M502-text-then-assignment": _insert_ci(
        "          if true; then UV_PYTHON=3.12 uv run --locked python -V; fi\n"
    ),
    "M502-text-heredoc-dash": _insert_ci(
        "          cat <<-EOF\n            log text\n          EOF\n"
        "          uv run --python 3.12 --locked python -V\n"
    ),
    "M502-text-bash-c": _insert_ci(
        "          bash -c 'uv run -p 3.12 --locked python -V'\n"
    ),
    "M502-text-eval": _insert_ci(
        '          eval "uv run --python=3.12 --locked python -V"\n'
    ),
    "M502-text-sudo-env": _insert_ci(
        "          sudo -E env UV_PYTHON=3.12 uv run --locked python -V\n"
    ),
    "M502-text-tee-github-env": _insert_ci(
        '          echo UV_PYTHON=3.12 | tee -a "$GITHUB_ENV"\n'
    ),
    "M502-text-unknown-uv-option": _insert_ci(
        "          uv run --no-extra baml -p 3.12 --locked python -V\n"
    ),
    "M502-text-combined-short-flags": _insert_ci(
        "          uv run -qp 3.12 --locked python -V\n"
    ),
    # -p in any form
    "M502-text-p-equals": _insert_ci("          uv run -p=3.12 -V\n"),
    "M502-text-p-var": _insert_ci(
        '          FLOOR=3.12\n          uv run -p "$FLOOR" -V\n'
    ),
    "M502-text-p-expression": _insert_ci("          uv run -p ${{ vars.FLOOR }} -V\n"),
    "M502-text-p-cp312": _insert_ci("          uv run -p cp312 -V\n"),
    "M502-text-p-range": _insert_ci("          uv run -p '>=3.12,<3.13' python -V\n"),
    "M502-text-p-eq": _insert_ci("          uv run -p ==3.12 -V\n"),
    "M502-text-p-quoted-flag": _insert_ci('          uv run "-p" 3.12 -V\n'),
    "M502-text-p-continuation": _insert_ci(
        "          uv run --locked -p \\\n            3.12 python -V\n"
    ),
    "M502-text-cpython-p": _insert_ci("          uvx -p cpython@3.12 ruff\n"),
    # interpreter spellings
    "M502-text-python3x": _insert_ci("          python3.12 -m pytest\n"),
    "M502-text-path-python": _insert_ci("          /usr/bin/python3.12 -m pytest\n"),
    "M502-text-py-launcher": _insert_ci("          py -3.12 -m pytest\n"),
    "M502-text-py-v": _insert_ci("          py -V:3.12 -m pytest\n"),
    "M502-text-py-exe": _insert_ci("          py.exe -3.12 -m pytest\n"),
    "M502-text-uvx-python-at": _insert_ci("          uvx python@3.12 -V\n"),
    "M502-text-uv-python-pin": _insert_ci("          uv python pin 3.12\n"),
    "M502-text-uv-python-install": _insert_ci("          uv python install 3.12\n"),
    "M502-text-uv-python-find": _insert_ci("          uv python find 3.12\n"),
    "M502-text-windows-path": _insert_ci(
        "          C:/Python312/python.exe -m pytest\n"
    ),
    "M502-text-windows-backslash-path": _docs_job(
        "win-path",
        _SETUP
        + _SETUP_WITH
        + "    - run: |-\n        & 'C:\\Python312\\python.exe' -V\n",
        runner="windows-latest",
    ),
    "M502-text-pyenv-version": _insert_ci("          PYENV_VERSION=3.12 python -V\n"),
    "M502-text-uv-python-lowercase": _insert_ci(
        "          uv_python=3.12 uv run python -V\n"
    ),
    "M502-text-comment": _insert_ci("          # switch to python3.12 for this step\n"),
    "M502-text-echo": _insert_ci('          echo "export UV_PYTHON=3.12"\n'),
    # settings
    "M502-text-uv-python-env": (
        "ci.yml",
        "      UV_PYTHON: '3.14'\n",
        "      UV_PYTHON: '3.12'\n",
    ),
    "M502-text-setup-python": (
        "docs.yml",
        "        python-version: '3.14'\n",
        "        python-version: '3.12'\n",
    ),
    "M502-text-event-version": (
        "ci.yml",
        "      UV_PYTHON: '3.14'\n",
        "      UV_PYTHON: \"${{ github.event_name == 'schedule' && '3.12' || '3.14' }}\"\n",
    ),
    "M502-text-trailing-uv-python": (
        "ci.yml",
        "      UV_PYTHON: '3.14'\n",
        "      UV_PYTHON: '3.14' # UV_PYTHON=3.12\n",
    ),
    "M502-text-trailing-python-version": (
        "ci.yml",
        "      UV_PYTHON: '3.14'\n",
        "      UV_PYTHON: '3.14' # python-version: '3.12'\n",
    ),
    # job attribution, platform scope, matrix and anchors
    "M502-text-quoted-job-release": (
        "release.yml",
        "  create-release:\n",
        "  'extra':\n    runs-on: ubuntu-latest\n    steps:\n"
        "    - run: uv run --python 3.12 python -V\n\n  create-release:\n",
    ),
    "M502-text-quoted-job-test": (
        "ci.yml",
        "    - name: Install dependencies\n",
        None,  # appended job, see _apply
    ),
    # The `run: |` line makes the anchor select the four-space step of the
    # `platform` job, not the six-space step of the same name in `test`.
    "M502-text-family-scope": (
        "ci.yml",
        "    - name: Install dependencies\n      run: |\n",
        "    - name: floor everywhere\n"
        "      run: uv run --python 3.12 python scripts/run_platform_core.py"
        " --platform ${{ matrix.platform-family }}\n"
        "    - name: Install dependencies\n      run: |\n",
    ),
    "M502-text-macos-floor": (
        "ci.yml",
        "          - python-version: '3.14'\n            platform: macos-latest\n",
        "          - python-version: '3.12'\n            platform: macos-latest\n",
    ),
    "M502-text-computed-include": (
        "baml-grammar-wheels.yml",
        "        python-version: ['3.14']\n",
        "        include: ${{ fromJSON(vars.BAML_TEST_INCLUDE) }}\n",
    ),
    "M502-text-yaml-anchor": (
        "baml-grammar-wheels.yml",
        "      - name: Build and smoke-test cp312-abi3 wheel on Python 3.12\n",
        None,  # anchor in wheel, alias in test-wheel, see _apply
    ),
    # round 2: quoting/boundary tricks (matched after removing quotes and \\)
    "M502-text-backslash-p": _insert_ci("          uv run \\-p 3.12 python -V\n"),
    "M502-text-ifs-p": _insert_ci("          uv run${IFS}-p 3.12 python -V\n"),
    "M502-text-var-boundary-p": _insert_ci(
        "          uv run ${NOPE}-p 3.12 python -V\n"
    ),
    "M502-text-brace-p": _insert_ci("          uv run {,-p} 3.12 python -V\n"),
    "M502-text-quoted-p-letter": _insert_ci('          uv run -"p" 3.12 python -V\n'),
    "M502-text-split-python": _insert_ci(
        "          uv run --pyth''on 3.12 python -V\n"
    ),
    "M502-text-split-uv-python": _insert_ci(
        '          echo "UV_PY""THON=3.12" >> "$GITHUB_ENV"\n'
    ),
    # round 2: named exclusions cover only their own token
    "M502-text-mkdir-substitution": _insert_ci(
        '          mkdir -p "$(uv run -p 3.12 python -V)"\n'
    ),
    "M502-text-mkdir-backticks": _insert_ci(
        "          mkdir -p `uv run -p 3.12 python -V`\n"
    ),
    "M502-text-tar-substitution": _insert_ci(
        "          tar -cpf out.tar $(uv run -p 3.12 python -V)\n"
    ),
    "M502-text-pytest-substitution": _insert_ci(
        '          uv run pytest -p no:cacheprovider "$(uv run -p 3.12 python -V)"\n'
    ),
    "M502-text-pytest-next-command": _docs_job(
        "plugin-scope",
        _SETUP
        + _SETUP_WITH
        + "    - run: |-\n        pytest -p no:one && echo -p no:two\n",
    ),
    # round 2: python@ forms
    "M502-text-uvx-cpython-at": _insert_ci("          uvx cpython@3.12 -V\n"),
    "M502-text-pypy-at": _insert_ci("          uvx pypy@3.11 -V\n"),
    "M502-text-graalpy-at": _insert_ci("          uvx graalpy@3.11 -V\n"),
    # round 2: the floor matrix entry, from parsed values
    "M502-text-windows-line-comment": (
        "ci.yml",
        "          - python-version: '3.14'\n            platform: windows-2025\n",
        "          - python-version: '3.14'  # uv run -p 3.12 python -V\n"
        "            platform: windows-2025\n",
    ),
    "M502-text-linux-line-comment": (
        "ci.yml",
        "          - python-version: '3.14'\n            platform: ubuntu-latest\n",
        "          - python-version: '3.14'  # uv run -p 3.12 python -V\n"
        "            platform: ubuntu-latest\n",
    ),
    "M502-text-flow-include": (
        "ci.yml",
        "        include:\n",
        None,  # flow-style include with a selector, see _apply
    ),
    # treesitter-chunker#599: the removed 3.12 entries must not come back.
    "M599-text-linux-platform-floor": (
        "ci.yml",
        "          - python-version: '3.14'\n            platform: ubuntu-latest\n",
        "          - python-version: '3.12'\n            platform: ubuntu-latest\n",
    ),
    "M599-text-linux-cache-floor": (
        "language-pack-cache.yml",
        "          - python-version: '3.14'\n            platform: ubuntu-latest\n",
        "          - python-version: '3.12'\n            platform: ubuntu-latest\n",
    ),
    "M599-text-installed-wheel-floor": (
        "release.yml",
        "        python-version: ['3.14']\n    steps:\n"
        "    - uses: actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10\n"
        "    - uses: actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1\n"
        "      with:\n        python-version: ${{ matrix.python-version }}\n"
        "    - name: Install uv for locked requirement export\n",
        "        python-version: ['3.12', '3.14']\n    steps:\n"
        "    - uses: actions/checkout@df4cb1c069e1874edd31b4311f1884172cec0e10\n"
        "    - uses: actions/setup-python@ece7cb06caefa5fff74198d8649806c4678c61a1\n"
        "      with:\n        python-version: ${{ matrix.python-version }}\n"
        "    - name: Install uv for locked requirement export\n",
    ),
    "M502-text-second-linux-entry": (
        "ci.yml",
        "          - python-version: '3.14'\n            platform: windows-2025\n",
        "          - python-version: '3.12'\n            platform: windows-2025\n"
        "            platform-family: linux\n"
        "          - python-version: '3.14'\n            platform: windows-2025\n",
    ),
    # round 2: uv without an explicit interpreter, and .python-version writes
    "M502-text-uv-job-without-interpreter": (
        "docs.yml",
        "jobs:\n",
        "jobs:\n  lint:\n    runs-on: ubuntu-latest\n    permissions:\n      contents: read\n"
        "    steps:\n    - uses: astral-sh/setup-uv@v5\n"
        "    - run: uv run --locked --all-extras pytest -q\n",
    ),
    "M502-text-write-python-version": _insert_ci(
        "          echo 3.12 > .python-version\n"
    ),
    # round 3 delta: per-step interpreter and any write to .python-version
    "M502-text-uv-step-without-interpreter": (
        "docs.yml",
        "jobs:\n",
        "jobs:\n  audit-probe:\n    runs-on: ubuntu-latest\n    permissions:\n"
        "      contents: read\n    steps:\n    - uses: astral-sh/setup-uv@v5\n"
        "      env:\n        UV_PYTHON: '3.14'\n"
        "    - run: uv sync --locked --all-extras\n      env:\n        UV_PYTHON: '3.14'\n"
        "    - run: uv run --locked --all-extras python -V\n",
    ),
    "M502-text-tee-python-version": _insert_ci(
        "          echo 3.12 | tee .python-version\n"
    ),
    "M502-text-tee-a-python-version": _insert_ci(
        "          printf 3.12 | tee -a .python-version\n"
    ),
    "M502-text-cp-python-version": _insert_ci("          cp x .python-version\n"),
    "M502-text-mv-python-version": _insert_ci("          mv pin ./.python-version\n"),
    "M502-text-install-python-version": _insert_ci(
        "          install -m 644 pin .python-version\n"
    ),
    "M502-text-printf-append-python-version": _insert_ci(
        "          printf 3.12 >> .python-version\n"
    ),
    "M502-text-sed-python-version": _insert_ci(
        "          sed -i s/3.14/3.12/ .python-version\n"
    ),
    # treesitter-chunker#610: pin writes read from the decoded run text
    "M502-text-sed-E-python-version": _insert_ci_line(
        "sed -Ei 's|3.14|3.12|' .python-version"
    ),
    "M502-text-sed-in-place-python-version": _insert_ci_line(
        "sed --in-place 's|3.14|3.12|' .python-version"
    ),
    "M502-text-sed-backup-python-version": _insert_ci_line(
        "sed --in-place=.bak 's|3.14|3.12|' .python-version"
    ),
    "M502-text-grouped-pin-redirect": _insert_ci_line("(echo 3.12 > .python-version)"),
    "M502-text-grouped-pin-copy": _insert_ci_line("(cp version .python-version)"),
    "M502-text-flow-step-redirect": _docs_job(
        "flow-pin", '    - {run: "echo 3.12 > .python-version"}\n'
    ),
    "M502-text-sed-script-before-in-place": _insert_ci_line(
        "sed -e 's|3.14|3.12|' --in-place .python-version"
    ),
    "M502-text-sed-fd-before-flag": _insert_ci_line(
        "sed 2>/dev/null -i 's|3.14|3.12|' .python-version"
    ),
    "M502-text-yaml-double-quoted-sed": _docs_job(
        "quoted-pin",
        '    - run: "sed -e \\"s|3.14|3.12|\\" --in-place .python-version"\n',
    ),
    "M502-text-ln-python-version": _insert_ci_line("ln -sf pin .python-version"),
    "M502-text-dd-python-version": _insert_ci_line("dd if=pin of=.python-version"),
    "M502-text-mv-python-version-away": _insert_ci_line("mv .python-version pin.bak"),
    "M502-text-cp-python-version-source": _insert_ci_line("cp .python-version backup"),
    # treesitter-chunker#610: environment, launcher and container selectors
    "M502-text-conda-python": _insert_ci_line("conda create -n floor python=3.12"),
    "M502-text-conda-python-spaced": _insert_ci_line('conda install "python >= 3.12"'),
    "M502-text-micromamba-create-args": (
        "ci.yml",
        "        create-args: >-\n",
        "        create-args: >-\n          python>=3.12\n",
    ),
    "M502-text-tox-env": _insert_ci_line("tox -e py312"),
    "M502-text-toxenv": _insert_ci_line("TOXENV=py312 make test"),
    "M502-text-nox-session": _insert_ci_line("nox -s tests-3.12"),
    "M502-text-pyenv-local": _insert_ci_line("pyenv local 3.12"),
    "M502-text-pyenv-global": _insert_ci_line("pyenv global 3.12"),
    "M502-text-pyenv-shell": _insert_ci_line("pyenv shell 3.12"),
    "M502-text-py-bare": _insert_ci_line("py -m pytest"),
    "M502-text-py-exe-bare": _insert_ci_line("py.exe -m pytest"),
    "M502-text-py-script": _insert_ci_line("py scripts/run_full_suite.py"),
    "M502-text-py-exe-windows": _insert_ci_line("C:\\Tools\\PY.EXE -V"),
    "M502-text-docker-run": _insert_ci_line("docker run python:3.12-slim python -V"),
    "M502-text-podman-run": _insert_ci_line(
        "podman run ghcr.io/example/ci:1 pytest -q"
    ),
    "M502-text-docker-uses": _docs_job(
        "image-step", "    - uses: docker://ghcr.io/example/ci:1\n"
    ),
    # treesitter-chunker#610: a Python command before qualifying setup-python
    "M502-text-python-without-setup": _docs_job(
        "system-python", "    - run: python -m pytest -q\n"
    ),
    "M502-text-python-before-setup": _docs_job(
        "early-python", "    - run: pip --version\n" + _SETUP + _SETUP_WITH
    ),
    "M502-text-shell-python": _docs_job(
        "shell-python", "    - shell: python\n      run: print(1)\n"
    ),
    "M502-text-default-shell-python": _docs_job(
        "default-shell", "    - run: print(1)\n", keys=_PYTHON_SHELL
    ),
    "M502-text-workflow-default-shell-python": (
        "docs.yml",
        "jobs:\n",
        "defaults:\n  run:\n    shell: python\n"
        + _docs_job("workflow-shell", "    - run: print(1)\n")[2],
    ),
    "M502-text-python3-after-checkout": _docs_job(
        "system-python3",
        "    - uses: actions/checkout@v4\n    - run: python3 -m unittest\n",
    ),
    "M502-text-pytest-without-setup": _docs_job(
        "system-pytest", "    - run: pytest -q\n"
    ),
    "M502-text-pipx-without-setup": _docs_job(
        "system-pipx", "    - run: pipx run build\n"
    ),
    "M502-text-pip3-without-setup": _docs_job(
        "system-pip3", "    - run: pip3 install build\n"
    ),
    "M502-text-conditional-setup": _docs_job(
        "conditional-setup",
        _SETUP + "      if: ${{ false }}\n" + _SETUP_WITH + "    - run: python -V\n",
    ),
    "M502-text-continued-setup": _docs_job(
        "continued-setup",
        _SETUP
        + "      continue-on-error: true\n"
        + _SETUP_WITH
        + "    - run: python -V\n",
    ),
    "M502-text-no-path-setup": _docs_job(
        "no-path-setup",
        _SETUP
        + _SETUP_WITH
        + "        update-environment: false\n    - run: python -V\n",
    ),
    "M502-text-uppercase-no-path-setup": _docs_job(
        "upper-input",
        _SETUP
        + _SETUP_WITH
        + "        UPDATE-ENVIRONMENT: false\n    - run: python -V\n",
    ),
    "M502-text-windows-python": _docs_job(
        "windows-python",
        "    - run: C:\\Tools\\PYTHON.EXE -V\n",
        runner="windows-latest",
    ),
    "M502-text-windows-pip": _docs_job(
        "windows-pip", "    - run: PIP.EXE --version\n", runner="windows-latest"
    ),
    "M502-text-split-python-command": _docs_job(
        "split-python-command", "    - run: py'th'on -V\n"
    ),
    # treesitter-chunker#610: container keys and flow-style jobs
    "M502-text-container-key": _docs_job(
        "boxed",
        "    - run: echo hi\n",
        keys="    container: ghcr.io/example/ci:1\n",
    ),
    "M502-text-services-key": _docs_job(
        "sidecar",
        "    - run: echo hi\n",
        keys="    services:\n      worker:\n        image: python:3.12\n",
    ),
    "M502-text-flow-jobs": (
        "baml-grammar-wheels.yml",
        "jobs:\n",
        None,  # the whole workflow becomes _FLOW_JOBS, see _apply
    ),
    # treesitter-chunker#962: colliding and unowned matrix references
    "M502-text-matrix-key-collision": (
        "docs.yml",
        "jobs:\n",
        "jobs:\n"
        '  "yes":\n'
        "    runs-on: ubuntu-latest\n"
        "    strategy:\n"
        "      matrix:\n"
        '        python-version: ["3.14"]\n'
        "    steps:\n"
        "    - run: echo ok\n"
        "  yes:\n"
        "    runs-on: ubuntu-latest\n"
        "    strategy:\n"
        "      matrix:\n"
        '        python-version: ["3.13"]\n'
        "    steps:\n"
        "    - uses: actions/setup-python@v5\n"
        "      with:\n"
        "        python-version: ${{ matrix.python-version }}\n",
    ),
    "M502-text-unowned-null-matrix": (
        "docs.yml",
        "jobs:\n",
        "env:\n"
        "  UV_PYTHON: ${{ matrix.python-version }}\n"
        "jobs:\n"
        "  null:\n"
        "    runs-on: ubuntu-latest\n"
        "    strategy:\n"
        "      matrix:\n"
        '        python-version: ["3.14"]\n'
        "    steps:\n"
        "    - run: echo ok\n",
    ),
    # treesitter-chunker#964: repeated string job ID hiding earlier job body
    "M502-text-duplicate-job-id": (
        "docs.yml",
        "jobs:\n",
        "jobs:\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "    - run: python -V\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "    - run: echo ok\n",
    ),
    # treesitter-chunker#967: another letter case of the setup version input
    "M502-text-setup-python-version-case": _docs_job(
        "version-case", _SETUP + _SETUP_WITH + "        Python-Version: '3.12'\n"
    ),
    # treesitter-chunker#969: direct uv before or after unqualified setup-python
    "M502-text-uv-before-setup": _docs_job(
        "uv-before", "    - run: uv sync\n" + _SETUP + _SETUP_WITH
    ),
    "M502-text-uv-after-disabled-setup": _docs_job(
        "uv-disabled",
        _SETUP
        + _SETUP_WITH
        + "        update-environment: false\n    - run: uv sync\n",
    ),
}


def _apply(mutation: str, texts: dict[str, str]) -> str:
    workflow, anchor, new = TEXT_MUTATIONS[mutation]
    text = texts[workflow]
    assert anchor in text, (mutation, anchor)
    if mutation == "M502-text-quoted-job-test":
        texts[workflow] = text.rstrip("\n") + (
            '\n\n  "full-on-floor":\n    runs-on: windows-latest\n    steps:\n'
            "    - run: uv run --python 3.12 python scripts/run_full_suite.py\n"
        )
    elif mutation == "M502-text-flow-jobs":
        texts[workflow] = _FLOW_JOBS
    elif mutation == "M502-text-flow-include":
        start = text.index("        include:\n")
        end = text.index("\n\n", start)
        texts[workflow] = (
            text[:start]
            + (
                "        include: [{python-version: '3.12', platform: ubuntu-latest, "
                "platform-family: linux, selector: ''}, {python-version: '3.14', platform: "
                "windows-2025, platform-family: windows, selector: -p 3.12}, "
                "{python-version: '3.14', platform: macos-latest, platform-family: macos, "
                "selector: ''}]"
            )
            + text[end:]
        )
    elif mutation == "M502-text-yaml-anchor":
        text = text.replace(
            anchor, "      - &floor_step\n        run: echo floor\n" + anchor, 1
        )
        test_wheel_steps = "    steps:\n      - uses: actions/download-artifact"
        assert test_wheel_steps in text
        texts[workflow] = text.replace(
            test_wheel_steps,
            "    steps:\n      - *floor_step\n      - uses: actions/download-artifact",
            1,
        )
    else:
        texts[workflow] = text.replace(anchor, new, 1)
    return workflow


@pytest.mark.parametrize("mutation", sorted(TEXT_MUTATIONS))
def test_text_mutations_are_rejected(mutation):
    texts = _workflow_texts()
    workflow = _apply(mutation, texts)
    offenders = _text_offenders(texts)
    assert offenders and all(o.startswith(f"{workflow}:") for o in offenders), offenders
    with pytest.raises(AssertionError) as failure:
        _assert_no_text_offenders(texts)
    assert _TEXT_FIX in str(failure.value)
    assert f"{workflow}:" in str(failure.value)


def test_quoted_job_is_attributed_to_itself():
    texts = _workflow_texts()
    _apply("M502-text-quoted-job-release", texts)
    offenders = _text_offenders(texts)
    assert any("[extra] --python" in o for o in offenders), offenders


def test_yaml_workflow_extension_is_scanned(tmp_path, monkeypatch):
    """A .yaml workflow file is discovered by the text scan and the parsed checks."""
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (tmp_path / "pyproject.toml").write_text(
        (ROOT / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    for path in _workflow_paths():
        (workflows / path.name).write_text(
            path.read_text(encoding="utf-8"), encoding="utf-8"
        )
    (workflows / "extra.yaml").write_text(
        "name: extra\non: workflow_dispatch\njobs:\n  extra:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - uses: actions/setup-python@v5\n        with:\n"
        "          python-version: '3.12'\n      - run: python3.12 -V\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    assert "extra.yaml" in _workflow_texts() and "extra.yaml" in _workflow_docs()
    offenders = _text_offenders()
    assert offenders and all(o.startswith("extra.yaml:") for o in offenders), offenders
    assert ("extra.yaml", "extra", None) in _below_floor_uses()


def test_text_scan_reuses_only_unchanged_workflows(tmp_path, monkeypatch):
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    scanned = []
    job_spans = _job_spans

    def count_scan(text):
        scanned.append(text)
        return job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_scan)
    clean = _one_job_workflow("    - run: echo cache-probe\n").replace(
        "  test:\n", "  wheel:\n"
    )
    clean += f"# {tmp_path.name}\n"
    text = clean.replace("echo cache-probe", "echo cache-probe --python 3.12")
    (workflows / "baml-grammar-wheels.yml").write_text(text, encoding="utf-8")
    assert _text_offenders() == []

    path = workflows / "cache-probe.yaml"
    path.write_text(text, encoding="utf-8")
    expected = [
        "cache-probe.yaml:7 [wheel] --python: - run: echo cache-probe --python 3.12"
    ]
    offenders = _text_offenders()
    assert offenders == expected
    offenders.clear()
    assert _text_offenders() == expected

    path.write_text(clean, encoding="utf-8")
    assert _text_offenders() == []
    path.write_text(text, encoding="utf-8")
    assert _text_offenders() == expected
    path.unlink()
    assert _text_offenders() == []
    assert scanned == [text, text, clean]


# Text that must not be reported: the named -p exclusions, and commands that
# resemble a selector or a pin write without being one.
TEXT_NON_SELECTORS = {
    "pytest-p-no": "          uv run --locked pytest -p no:cacheprovider -q\n",
    "mkdir-p": "          mkdir -p dist/wheelhouse\n",
    "tar-cpf": "          tar -cpf out.tar dist\n",
    "cache-key": "          echo ${{ runner.os }}-py${{ matrix.python-version }}-x\n",
    "setup-python-at": "          echo actions/setup-python@3f1e\n",
    "script-option": "          uv run --locked python scripts/ci_gate.py --strict\n",
    "mypy-option": "          uv run --locked mypy --version\n",
    "pip-spec": "          python -m pip install 'tree-sitter>=0.26,<0.27'\n",
    "python-variable": '          python="$(command -v python)"\n',
    "read-python-version": "          cat .python-version\n",
    "sed-other-file": "          sed -i s/a/b/ notes.txt\n",
    "sed-read": "          sed -n '1p' .python-version\n",
    "install-longer": "          install -m 644 new .python-versioned\n",
    "mypy-exe": "          mypy.exe --version\n",
    "ipython-package": "          python -m pip install ipython==9.0.0\n",
    "opencv-python-package": (
        "          python -m pip install opencv-python==4.11.0.86\n"
    ),
    "sed-read-quoted-flag": "          sed -n '/ -i /p' .python-version\n",
    "quoted-paren-basename": "          echo 3.12 > '.python-version)backup'\n",
    "escaped-paren-basename": "          cp version .python-version\\)backup\n",
}


@pytest.mark.parametrize("case", sorted(TEXT_NON_SELECTORS))
def test_text_scan_ignores_named_exclusions(case):
    texts = _workflow_texts()
    assert _CI_PYTEST in texts["ci.yml"]
    texts["ci.yml"] = texts["ci.yml"].replace(
        _CI_PYTEST, TEXT_NON_SELECTORS[case] + _CI_PYTEST, 1
    )
    assert _text_offenders(texts) == []


def test_named_exclusions_do_not_hide_a_second_p():
    texts = _workflow_texts()
    texts["ci.yml"] = texts["ci.yml"].replace(
        _CI_PYTEST, "          mkdir -p d && uv run -p 3.12 -V\n" + _CI_PYTEST, 1
    )
    assert _text_offenders(texts)


# The diagnostic each mutation must produce: a hand-written substring of one
# offender, so a mutation cannot pass on an unrelated hit.
TEXT_MUTATION_CHECK = {
    "M502-text-job-shell-expression": (
        "docs.yml: [computed] step 1 may use a computed Python shell before a "
        "qualifying setup-python step"
    ),
    "M502-text-job-run-expression": (
        "docs.yml: [whole] step 1 may use a computed Python shell before a "
        "qualifying setup-python step"
    ),
    "M502-text-parallel-order": (
        "docs.yml: [branches] step 1 parallel member 2 names a Python command "
        "before a qualifying setup-python step"
    ),
    "M502-text-parallel-escape": r'docs.yml:21 [escaped] --python: - run: "echo --pyth\x6fn"',
    "M502-text-pyenv-version": "] pyenv:",
    "M502-text-py-launcher": "] py launcher:",
    "M502-text-windows-backslash-path": "docs.yml:24 [win-path] Python3NN path:",
    "M502-text-pytest-next-command": "docs.yml:24 [plugin-scope] -p:",
    "M502-text-family-scope": "[platform] --python:",
    "M502-text-uv-job-without-interpreter": "[lint] step 2 runs uv without",
    "M502-text-uv-step-without-interpreter": "[audit-probe] step 3 runs uv without",
    "M502-text-sed-E-python-version": "] write .python-version:",
    "M502-text-sed-in-place-python-version": "] write .python-version:",
    "M502-text-sed-backup-python-version": "] write .python-version:",
    "M502-text-grouped-pin-redirect": "] write .python-version:",
    "M502-text-grouped-pin-copy": "] write .python-version:",
    "M502-text-flow-step-redirect": "docs.yml:20 [flow-pin] write .python-version:",
    "M502-text-sed-script-before-in-place": "] write .python-version:",
    "M502-text-sed-fd-before-flag": "] write .python-version:",
    "M502-text-yaml-double-quoted-sed": (
        "docs.yml:20 [quoted-pin] write .python-version:"
    ),
    "M502-text-ln-python-version": "] write .python-version:",
    "M502-text-dd-python-version": "] write .python-version:",
    "M502-text-mv-python-version-away": "] write .python-version:",
    "M502-text-cp-python-version-source": "] write .python-version:",
    "M502-text-conda-python": "] python= spec:",
    "M502-text-conda-python-spaced": "] python= spec:",
    "M502-text-micromamba-create-args": "[platform] python= spec:",
    "M502-text-tox-env": "] tox/nox:",
    "M502-text-toxenv": "] tox/nox:",
    "M502-text-nox-session": "] tox/nox:",
    "M502-text-pyenv-local": "] pyenv:",
    "M502-text-pyenv-global": "] pyenv:",
    "M502-text-pyenv-shell": "] pyenv:",
    "M502-text-py-bare": "] py launcher:",
    "M502-text-py-exe-bare": "] py launcher:",
    "M502-text-py-script": "] py launcher:",
    "M502-text-py-exe-windows": "] py launcher:",
    "M502-text-docker-run": "] docker/podman:",
    "M502-text-podman-run": "] docker/podman:",
    "M502-text-docker-uses": "] docker/podman:",
    "M502-text-python-without-setup": "docs.yml: [system-python] step 1 names",
    "M502-text-python-before-setup": "docs.yml: [early-python] step 1 names",
    "M502-text-shell-python": "docs.yml: [shell-python] step 1 names",
    "M502-text-default-shell-python": "docs.yml: [default-shell] step 1 names",
    "M502-text-workflow-default-shell-python": (
        "docs.yml: [workflow-shell] step 1 names"
    ),
    "M502-text-python3-after-checkout": "docs.yml: [system-python3] step 2 names",
    "M502-text-pytest-without-setup": "docs.yml: [system-pytest] step 1 names",
    "M502-text-pipx-without-setup": "docs.yml: [system-pipx] step 1 names",
    "M502-text-pip3-without-setup": "docs.yml: [system-pip3] step 1 names",
    "M502-text-conditional-setup": "docs.yml: [conditional-setup] step 2 names",
    "M502-text-continued-setup": "docs.yml: [continued-setup] step 2 names",
    "M502-text-no-path-setup": "docs.yml: [no-path-setup] step 2 names",
    "M502-text-uppercase-no-path-setup": (
        "docs.yml: [upper-input] step 2 names a Python command before a "
        "qualifying setup-python step"
    ),
    "M502-text-windows-python": "docs.yml: [windows-python] step 1 names",
    "M502-text-windows-pip": "docs.yml: [windows-pip] step 1 names",
    "M502-text-split-python-command": ("docs.yml: [split-python-command] step 1 names"),
    "M502-text-container-key": "docs.yml: [boxed] container:",
    "M502-text-services-key": "docs.yml: [sidecar] services:",
    "M502-text-flow-jobs": "baml-grammar-wheels.yml: the workflow root and jobs:",
    "M502-text-matrix-key-collision": (
        "docs.yml:30 [yes] computed or non-3.14 matrix python-version:"
    ),
    "M502-text-unowned-null-matrix": (
        "docs.yml:15 [<workflow>] computed or non-3.14 matrix python-version:"
    ),
    "M502-text-duplicate-job-id": (
        "docs.yml:19 duplicate job ID 'build' (first declared on line 15)"
    ),
    "M502-text-setup-python-version-case": (
        "docs.yml: [version-case] step 1 gives setup-python non-lowercase input "
        "'Python-Version'; use one lowercase 'python-version' key"
    ),
    "M502-text-uv-before-setup": (
        "docs.yml: [uv-before] step 1 runs uv without an earlier qualifying "
        "setup-python step or UV_PYTHON in its workflow, job or step env, so it "
        "would fall back to the .python-version pin"
    ),
    "M502-text-uv-after-disabled-setup": (
        "docs.yml: [uv-disabled] step 2 runs uv without an earlier qualifying "
        "setup-python step or UV_PYTHON in its workflow, job or step env, so it "
        "would fall back to the .python-version pin"
    ),
}


@pytest.mark.parametrize("mutation", sorted(TEXT_MUTATION_CHECK))
def test_text_mutation_is_rejected_by_its_own_check(mutation):
    texts = _workflow_texts()
    _apply(mutation, texts)
    offenders = _text_offenders(texts)
    assert any(TEXT_MUTATION_CHECK[mutation] in o for o in offenders), offenders


# Step source lines for a one-job workflow, and the 1-based lines that must be
# reported as a pin write. The step starts on line 7.
RUN_PIN_SOURCE_LINES = {
    "literal-assignment-direct-sed": (
        ["- run: LC_ALL=C sed -i 's|3.14|3.12|' .python-version"],
        [7],
    ),
    "yaml-escaped-carriage-return": (
        [r'- run: "echo 3.12 > .python-version\rbackup"'],
        [],
    ),
    "same-line-yaml-comment": (
        ['- {run: "cp version .python-version"} # cp version .python-version'],
        [7],
    ),
    "single-quoted-read": (["- run: 'sed -n ''/ -i /p'' .python-version'"], []),
    "literal-body-line": (
        ["- run: |-", "    echo ok", "    cp version .python-version"],
        [9],
    ),
    "folded-write": (["- run: >-", "    cp version", "    .python-version"], [7]),
    "multiline-plain": (["- run: cp version", "    .python-version"], [7]),
    "quoted-op-word": (["- run: echo '>' .python-version"], []),
    "escaped-op-word": (["- run: echo \\> .python-version"], []),
    "command-boundaries": (
        ["- run: echo x && (cp version .python-version); echo ok"],
        [7],
    ),
    "argument-boundary": (["- run: cp input output ; echo .python-version"], []),
    "fd-target-is-not-arg": (["- run: cp version output 0<.python-version"], []),
    "sed-redirection-target": (["- run: sed 2>'-i' -n '1p' .python-version"], []),
    "sed-script-is-not-file": (["- run: sed -i -e .python-version notes.txt"], []),
    "sed-positional-script": (["- run: sed -i .python-version notes.txt"], []),
    "sed-after-double-dash": (["- run: sed -n -e '1p' -- '-i' .python-version"], []),
    "flow-once": (['- {run: "(cp version .python-version)"}'], [7]),
    "flow-sibling-comment": (['- {run: "echo ok"} # cp version .python-version'], [7]),
    "literal-header-comment": (
        ["- run: | # cp version .python-version", "    echo ok"],
        [7],
    ),
    "exempt-wheel": (['- {run: "echo x > .python-version"}'], []),
    "negated-pipeline": (["- run: '! cp version .python-version | cat'"], [7]),
    "comment-apostrophe": (
        ["- run: |", "    echo ok # it's fine", "    cp version .python-version"],
        [9],
    ),
    "quoted-newline-line": (
        ["- run: |", '    echo "a', '    b"', "    cp version .python-version"],
        [10],
    ),
}


@pytest.mark.parametrize("case", sorted(RUN_PIN_SOURCE_LINES))
def test_run_pin_source_lines(case):
    """The whole offender list of a one-job workflow, in order: one pin-write
    label per expected source line and nothing else. The `exempt-wheel` case
    is the BAML `wheel` job, which is exempt as a whole job."""
    steps, expected = RUN_PIN_SOURCE_LINES[case]
    workflow, job = (
        ("baml-grammar-wheels.yml", "wheel")
        if case == "exempt-wheel"
        else ("policy.yml", "test")
    )
    source_lines = [
        "name: policy",
        "on: push",
        "jobs:",
        f"  {job}:",
        "    runs-on: ubuntu-latest",
        "    steps:",
        *("      " + line for line in steps),
    ]
    text = "\n".join(source_lines) + "\n"
    assert _text_offenders({workflow: text}) == [
        f"{workflow}:{n} [{job}] write .python-version: {source_lines[n - 1].strip()}"
        for n in expected
    ]


_FLOW_DIAGNOSTIC = (
    "baml-grammar-wheels.yml: the workflow root and jobs: must be block-style "
    "mappings, one job key per line"
)


def test_flow_style_jobs_fail_closed():
    """Flow-style jobs are reported as such: there `NOTE: python3.12` shares a
    line with the exempt `source` key and the text scan does not report it. The
    same workflow in block style reports that line in its own job."""
    assert _FLOW_DIAGNOSTIC in _text_offenders({"baml-grammar-wheels.yml": _FLOW_JOBS})
    assert yaml.safe_load(_FLOW_JOBS) == yaml.safe_load(_BLOCK_JOBS)
    assert _text_offenders({"baml-grammar-wheels.yml": _BLOCK_JOBS}) == [
        "baml-grammar-wheels.yml:7 [other] python3.N: NOTE: python3.12"
    ]


def test_container_key_is_allowed_in_baml_companion_jobs():
    texts = _workflow_texts()
    text = texts["baml-grammar-wheels.yml"]
    assert text.count("  wheel:\n") == 1
    texts["baml-grammar-wheels.yml"] = text.replace(
        "  wheel:\n", "  wheel:\n    container: ghcr.io/example/ci:1\n"
    )
    assert _text_offenders(texts) == []


def test_order_rule_ignores_longer_words():
    """Words that only contain a command name are not commands: a job with no
    setup-python step may run this."""
    texts = _workflow_texts()
    workflow, anchor, new = _docs_job(
        "words", "    - run: echo pipeline pip-audit pytest-cov mypython .python\n"
    )
    assert anchor in texts[workflow]
    texts[workflow] = texts[workflow].replace(anchor, new, 1)
    assert _text_offenders(texts) == []


def _one_job_workflow(steps: str, defaults: str = "", keys: str = "") -> str:
    return (
        f"name: policy\non: push\n{defaults}jobs:\n  test:\n"
        f"    runs-on: ubuntu-latest\n{keys}    steps:\n{steps}"
    )


SETUP_PYTHON_QUALIFIES = {
    "default": _SETUP + _SETUP_WITH,
    "booleans": (
        _SETUP
        + "      continue-on-error: false\n"
        + _SETUP_WITH
        + "        update-environment: true\n"
    ),
    "strings": (
        _SETUP
        + "      continue-on-error: 'false'\n"
        + _SETUP_WITH
        + "        update-environment: 'true'\n"
    ),
    "later": (
        "    - uses: actions/setup-python@v4\n      if: ${{ false }}\n"
        + _SETUP_WITH
        + _SETUP
        + _SETUP_WITH
    ),
    "no-inputs": _SETUP,
    "null-inputs": _SETUP + "      with:\n",
    "other-action-computed": (
        "    - uses: actions/checkout@v4\n" + _COMPUTED_WITH + _SETUP + _SETUP_WITH
    ),
}


@pytest.mark.parametrize("case", sorted(SETUP_PYTHON_QUALIFIES))
def test_setup_python_step_qualifies(case):
    """An unconditional setup-python step with absent, null, boolean or string
    inputs allows a later `python`. A conditional setup step or another
    action's computed `with:` before it does not change that."""
    text = _one_job_workflow(SETUP_PYTHON_QUALIFIES[case] + "    - run: python -V\n")
    assert _text_offenders({"policy.yml": text}) == []


@pytest.mark.parametrize("scope", ["job", "step"])
def test_order_rule_honors_shell_overrides(scope):
    """With workflow `defaults.run.shell: python`, a job default or a step
    `shell: bash` is the effective shell of `run: echo ok`."""
    python_default = "defaults:\n  run:\n    shell: python\n"
    if scope == "job":
        text = _one_job_workflow(
            "    - run: echo ok\n",
            defaults=python_default,
            keys="    defaults:\n      run:\n        shell: bash\n",
        )
    else:
        text = _one_job_workflow(
            "    - shell: bash\n      run: echo ok\n", defaults=python_default
        )
    assert _text_offenders({"policy.yml": text}) == []


_ORDER = (
    "policy.yml: [test] step {} names a Python command before a qualifying "
    "setup-python step"
)
_COMPUTED = (
    "policy.yml: [test] step {} gives setup-python a computed with:, whose "
    "inputs this scan cannot see"
)
_UV_UNPINNED = (
    "policy.yml: [test] step {} runs uv without setup-python or UV_PYTHON in its "
    "workflow, job or step env, so it would fall back to the .python-version pin"
)
_UV_UNPINNED_ORDER = (
    "policy.yml: [test] step {} runs uv without an earlier qualifying "
    "setup-python step or UV_PYTHON in its workflow, job or step env, so it "
    "would fall back to the .python-version pin"
)
_JOB_NAMES = "policy.yml: job names from the text {} differ from the parsed jobs {}"


_PYTHON_RUN = "- run: python -V\n"
_ECHO_RUN = "- run: echo ok\n"
_ESCAPED_SELECTOR_RUN = r'- run: "echo --pyth\x6fn"' + "\n"
_UV_RUN = "- run: uv sync --locked\n"
_SETUP_RUNNER = "- uses: actions/setup-python@v5\n"
_FLOOR_SETUP = _SETUP_RUNNER + "  with:\n    python-version: '3.14'\n"
_COMPUTED_SETUP = _SETUP_RUNNER + "  with: ${{ fromJSON(vars.SETUP_INPUTS) }}\n"


def _parallel(*members: str) -> str:
    return "- parallel:\n" + indent("".join(members), "    ")


def _parallel_workflow(
    *steps: str, job: str = "test", keys: str = "", defaults: str = ""
) -> str:
    return _one_job_workflow(
        indent("".join(steps), "      "), defaults=defaults, keys=keys
    ).replace("  test:\n", f"  {job}:\n", 1)


_REJECTED_SETUP = {
    "condition": _FLOOR_SETUP + "  if: ${{ false }}\n",
    "fail-open": _FLOOR_SETUP + "  continue-on-error: true\n",
    "computed-fail-open": _FLOOR_SETUP + "  continue-on-error: ${{ false }}\n",
    "conflict": _FLOOR_SETUP
    + "    update-environment: true\n    UPDATE-ENVIRONMENT: false\n",
}
_ACCEPTED_SETUP = {
    "quoted-false": _FLOOR_SETUP + "  continue-on-error: 'false'\n",
    "mixed-case-true": _FLOOR_SETUP + "    Update-Environment: 'TrUe'\n",
}


def _member_order(step: int, member: int) -> str:
    return _ORDER.format(f"{step} parallel member {member}")


_PARALLEL_ORDER_CASES = {
    "direct": (
        _parallel_workflow(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN),
        [_ORDER.format(1), r'policy.yml:8 [test] --python: - run: "echo --pyth\x6fn"'],
    ),
    "issue": (
        _parallel_workflow(_parallel(_PYTHON_RUN, _ECHO_RUN)),
        [_member_order(1, 1)],
    ),
    "conditional-run": (
        _parallel_workflow(_parallel(_PYTHON_RUN + "  if: ${{ false }}\n", _ECHO_RUN)),
        [_member_order(1, 1)],
    ),
    "first": (
        _parallel_workflow(_parallel(_FLOOR_SETUP, _PYTHON_RUN), _PYTHON_RUN),
        [_member_order(1, 2), _ORDER.format(2)],
    ),
    "last": (
        _parallel_workflow(_parallel(_PYTHON_RUN, _FLOOR_SETUP), _PYTHON_RUN),
        [_member_order(1, 1), _ORDER.format(2)],
    ),
    "prior": (
        _parallel_workflow(
            _FLOOR_SETUP,
            _parallel(_PYTHON_RUN, "- shell: python\n  run: print(1)\n"),
            _PYTHON_RUN,
        ),
        [],
    ),
    "count": (
        _parallel_workflow(
            _ECHO_RUN,
            _parallel(_PYTHON_RUN, "- shell: python\n  run: print(1)\n"),
            _PYTHON_RUN,
        ),
        [_member_order(2, 1), _member_order(2, 2), _ORDER.format(3)],
    ),
    "input": (
        _parallel_workflow(_parallel(_COMPUTED_SETUP, _PYTHON_RUN), _PYTHON_RUN),
        [_member_order(1, 2), _ORDER.format(2)],
    ),
    "independent": (
        _parallel_workflow(_COMPUTED_SETUP, _parallel(_PYTHON_RUN, _ECHO_RUN), _UV_RUN),
        [_COMPUTED.format(1), _UV_UNPINNED.format(3), _member_order(2, 1)],
    ),
    "uv-before": (
        _parallel_workflow(_UV_RUN, _parallel(_FLOOR_SETUP, _ECHO_RUN), _UV_RUN),
        [_UV_UNPINNED.format(1), _UV_UNPINNED.format(3)],
    ),
    "uv-direct": (
        _parallel_workflow(_UV_RUN, _FLOOR_SETUP, _parallel(_PYTHON_RUN, _ECHO_RUN)),
        [_UV_UNPINNED_ORDER.format(1)],
    ),
    "uv-member": (_parallel_workflow(_parallel(_UV_RUN, _ECHO_RUN)), []),
    "late-input": (
        _parallel_workflow(
            _FLOOR_SETUP, _parallel(_PYTHON_RUN, _ECHO_RUN), _COMPUTED_SETUP
        ),
        [_COMPUTED.format(3)],
    ),
    "group-missing-version": (
        _parallel_workflow(_parallel(_ECHO_RUN, _SETUP_RUNNER), _PYTHON_RUN),
        [_ORDER.format(2)],
    ),
    "group-floor-version": (
        _parallel_workflow(_parallel(_ECHO_RUN, _FLOOR_SETUP), _PYTHON_RUN),
        [_ORDER.format(2)],
    ),
    "direct-after-group": (
        _parallel_workflow(
            _parallel(_ECHO_RUN, _FLOOR_SETUP), _FLOOR_SETUP, _PYTHON_RUN
        ),
        [],
    ),
    "other-job": (
        _parallel_workflow(_FLOOR_SETUP)
        + _parallel_workflow(_parallel(_PYTHON_RUN, _ECHO_RUN), job="build").split(
            "jobs:\n", 1
        )[1],
        [_member_order(1, 1).replace("[test]", "[build]")],
    ),
    "malformed": (
        _parallel_workflow(_parallel(_ECHO_RUN, _FLOOR_SETUP, "- bad\n"), _PYTHON_RUN),
        [_ORDER.format(2)],
    ),
    "malformed-mapping": (_parallel_workflow("- parallel: {run: python -V}\n"), []),
    "nested-group": (
        _parallel_workflow(
            _parallel(_parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN), _ECHO_RUN)
        ),
        [],
    ),
    "direct-uv-with-member-env": (
        _parallel_workflow(
            _parallel(_ECHO_RUN + "  env:\n    UV_PYTHON: '3.14'\n", _UV_RUN), _UV_RUN
        ),
        [_UV_UNPINNED.format(2)],
    ),
    "direct-uv-with-job-env": (
        _parallel_workflow(
            _parallel(_ECHO_RUN, _UV_RUN),
            _UV_RUN,
            keys="    env:\n      UV_PYTHON: '3.14'\n",
        ),
        [],
    ),
    "order-with-job-env": (
        _parallel_workflow(
            _parallel(_ECHO_RUN, "- run: uv run python -V\n"),
            keys="    env:\n      UV_PYTHON: '3.14'\n",
        ),
        [_member_order(1, 2)],
    ),
    **{
        case: (
            _parallel_workflow(
                _parallel(_ECHO_RUN, setup),
                _parallel(_PYTHON_RUN, _ECHO_RUN),
                _PYTHON_RUN,
            ),
            [_member_order(2, 1), _ORDER.format(3)],
        )
        for case, setup in {"joined": _FLOOR_SETUP, **_ACCEPTED_SETUP}.items()
    },
    **{
        f"rejected-{case}": (
            _parallel_workflow(_parallel(setup, _PYTHON_RUN), _PYTHON_RUN),
            [_member_order(1, 2), _ORDER.format(2)],
        )
        for case, setup in _REJECTED_SETUP.items()
    },
    **{
        f"recovery-{case}": (
            _parallel_workflow(
                _parallel(setup, _FLOOR_SETUP, _PYTHON_RUN), _PYTHON_RUN
            ),
            [_member_order(1, 3), _ORDER.format(2)],
        )
        for case, setup in _REJECTED_SETUP.items()
    },
    **{
        f"direct-{case}": (
            _parallel_workflow(setup, _parallel(_PYTHON_RUN, _ECHO_RUN), _PYTHON_RUN),
            [_member_order(2, 1), _ORDER.format(3)],
        )
        for case, setup in _REJECTED_SETUP.items()
    },
    **{
        f"wrapper-{case}": (
            _parallel_workflow(
                _parallel(_FLOOR_SETUP, _PYTHON_RUN) + f"  {modifier}\n", _PYTHON_RUN
            ),
            [_member_order(1, 2), _ORDER.format(2)],
        )
        for case, modifier in [
            ("condition", "if: ${{ false }}"),
            ("fail-open", "continue-on-error: true"),
        ]
    },
    "member-before-direct-setup": (
        _parallel_workflow(
            _parallel(_PYTHON_RUN, _ECHO_RUN), _FLOOR_SETUP, _PYTHON_RUN
        ),
        [_member_order(1, 1)],
    ),
    "null-member-first": (
        _parallel_workflow(_parallel("-\n", _PYTHON_RUN)),
        [_member_order(1, 2)],
    ),
}


@pytest.mark.parametrize("case", _PARALLEL_ORDER_CASES)
def test_parallel_order(case):
    text, expected = _PARALLEL_ORDER_CASES[case]
    assert _text_offenders({"policy.yml": text}) == expected


@pytest.mark.parametrize(
    ("steps", "expected"),
    [
        ((_parallel(_ECHO_RUN, _SETUP_RUNNER),), []),
        ((_parallel(_ECHO_RUN, _FLOOR_SETUP),), []),
        ((_SETUP_RUNNER,), ["None"]),
        ((_FLOOR_SETUP,), ["3.14"]),
    ],
    ids=["member-missing", "member-floor", "direct-missing", "direct-floor"],
)
def test_parallel_setup_keeps_direct_version_inventory(steps, expected):
    job = yaml.safe_load(_parallel_workflow(*steps))["jobs"]["test"]
    assert _setup_python_versions(job) == expected


_PARALLEL_LOCATIONS = """\
- parallel:
    - run: |- # echo --python
        echo ok
        cp version .python-version
    - run: >-
        cp version
        .python-version
    - run: cp version
        .python-version
    - run: 'sed -n ''/ -i /p'' .python-version'
- run: echo --python
"""
_PARALLEL_FLOW = (
    r'- parallel: [{run: "echo --pyth\x6fn"}, {run: "cp v .python-version"}] # echo --python pyenv'
    "\n"
)


def _source_finding(line: int, label: str, source: str) -> str:
    return f"policy.yml:{line} [test] {label}: {source}"


_PARALLEL_SOURCE_CASES = {
    "escape": (
        _parallel_workflow(_parallel(_ESCAPED_SELECTOR_RUN, _ECHO_RUN)),
        [_source_finding(8, "--python", r'- run: "echo --pyth\x6fn"')],
    ),
    "both": (
        _parallel_workflow(_parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN)),
        [
            _member_order(1, 1),
            _source_finding(9, "--python", r'- run: "echo --pyth\x6fn"'),
        ],
    ),
    "after": (
        _parallel_workflow(_FLOOR_SETUP, _parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN)),
        [_source_finding(12, "--python", r'- run: "echo --pyth\x6fn"')],
    ),
    "locations": (
        _parallel_workflow(_PARALLEL_LOCATIONS),
        [
            _source_finding(8, "--python", "- run: |- # echo --python"),
            _source_finding(10, "write .python-version", "cp version .python-version"),
            _source_finding(11, "write .python-version", "- run: >-"),
            _source_finding(14, "write .python-version", "- run: cp version"),
            _source_finding(17, "--python", "- run: echo --python"),
        ],
    ),
    "flow": (
        _parallel_workflow(_PARALLEL_FLOW),
        [
            _source_finding(7, label, _PARALLEL_FLOW.rstrip("\n"))
            for label in ("--python", "write .python-version", "pyenv")
        ],
    ),
    "flow-order": (
        _parallel_workflow("- {parallel: [{run: python -V}, {run: pip -V}]}\n"),
        [_member_order(1, 1), _member_order(1, 2)],
    ),
    "raw-mask": (
        _parallel_workflow(
            """- parallel: [{run: 'echo ">" .python-version'}, {run: echo ok}]\n"""
        ),
        [],
    ),
    "raw-mask-second": (
        _parallel_workflow(
            """- parallel: [{run: echo ok}, {run: 'echo ">" .python-version'}]\n"""
        ),
        [],
    ),
    "lookalike": (
        _parallel_workflow(
            "- uses: actions/example@v1\n"
            "  with:\n"
            r'    run: "echo --pyth\x6fn"'
            "\n"
        ),
        [],
    ),
    "anchor": (
        _parallel_workflow(
            _parallel("- &probe {run: python -V}\n", _ESCAPED_SELECTOR_RUN)
        ),
        ["policy.yml:8 YAML anchor/alias: - &probe {run: python -V}"],
    ),
    "decoded-pin": (
        _parallel_workflow(
            _parallel(_ECHO_RUN, r'- run: "cp v .python-versi\x6fn"' + "\n")
        ),
        [
            _source_finding(
                9, "write .python-version", r'- run: "cp v .python-versi\x6fn"'
            )
        ],
    ),
    "decoded-command": (
        _parallel_workflow(_parallel(_ECHO_RUN, r'- run: "pyth\x6fn -V"' + "\n")),
        [_member_order(1, 2)],
    ),
    "selectors-after-setup": (
        _parallel_workflow(
            _FLOOR_SETUP,
            _parallel(
                "- run: 'pytest -p no:one && echo -p no:two'\n",
                r"- run: 'echo C:\Python312\bin'" + "\n",
            ),
        ),
        [
            _source_finding(11, "-p", "- run: 'pytest -p no:one && echo -p no:two'"),
            _source_finding(12, "Python3NN path", r"- run: 'echo C:\Python312\bin'"),
        ],
    ),
    "duplicate-run": (
        _parallel_workflow(
            r'- parallel: [{run: "echo --pyth\x6fn", run: "cp v .python-versi\x6fn"}]'
            "\n"
        ),
        [
            _source_finding(
                7,
                label,
                r'- parallel: [{run: "echo --pyth\x6fn", run: "cp v .python-versi\x6fn"}]',
            )
            for label in ("--python", "write .python-version")
        ],
    ),
}


@pytest.mark.parametrize("case", _PARALLEL_SOURCE_CASES)
def test_parallel_sources(case):
    text, expected = _PARALLEL_SOURCE_CASES[case]
    assert _text_offenders({"policy.yml": text}) == expected


_RUN_SPAN_BOM_BEFORE = "\ufeff" * 12
_RUN_SPAN_BOM_INSIDE = "\ufeff" * 21


def _run_span_workflow(route: str, *step_lines: str, sep: str = "\n") -> str:
    if route == "parallel":
        if len(step_lines) == 1 and step_lines[0].startswith("{"):
            body = [f"      - parallel: [{step_lines[0]}]"]
        else:
            body = [
                "      - parallel:",
                f"          - {step_lines[0]}",
                *(f"            {line}" if line else "" for line in step_lines[1:]),
            ]
    else:
        body = [
            f"      - {step_lines[0]}",
            *(f"        {line}" if line else "" for line in step_lines[1:]),
        ]
    return sep.join(
        [
            "name: policy",
            "on: push",
            "jobs:",
            "  test:",
            "    runs-on: ubuntu-latest",
            "    steps:",
            *body,
            "",
        ]
    )


def _run_span_case(
    route: str, case: str
) -> tuple[str, list[str], dict[int, list[str]]]:
    """Return ``(workflow_text, expected_findings, expected_masked_slices)``."""
    if case == "bom-before-selector":
        item = (
            f'{{name: "{_RUN_SPAN_BOM_BEFORE} pyenv", '
            'run: "echo ready", shell: "--python"}'
        )
        text = _run_span_workflow(route, item)
        line = text.splitlines()[6].strip()
        return (
            text,
            [
                _source_finding(7, "pyenv", line),
                _source_finding(7, "--python", line),
            ],
            {6: ['"echo ready"']},
        )
    if case == "bom-before-pin":
        item = (
            f'{{name: "{_RUN_SPAN_BOM_BEFORE} tee .python-version", '
            'run: "echo ready"}'
        )
        text = _run_span_workflow(route, item)
        line = text.splitlines()[6].strip()
        return (
            text,
            [_source_finding(7, "write .python-version", line)],
            {6: ['"echo ready"']},
        )
    if case == "crlf-after-prior-lines":
        item = (
            f'{{name: "{_RUN_SPAN_BOM_BEFORE} pyenv", '
            'run: "echo ready", shell: "tee .python-version"}'
        )
        text = _run_span_workflow(route, item, sep="\r\n")
        line = text.splitlines()[6].strip()
        return (
            text,
            [
                _source_finding(7, "pyenv", line),
                _source_finding(7, "write .python-version", line),
            ],
            {6: ['"echo ready"']},
        )
    if case == "bom-inside-run-end-span":
        scalar = f"'echo {_RUN_SPAN_BOM_INSIDE} \">\" .python-version'"
        item = f'{{run: {scalar}, shell: "pyenv"}}'
        text = _run_span_workflow(route, item)
        line = text.splitlines()[6].strip()
        return (
            text,
            [_source_finding(7, "pyenv", line)],
            {6: [scalar]},
        )
    if case == "block-header-and-next-line":
        text = _run_span_workflow(
            route,
            f"run: |- # {_RUN_SPAN_BOM_BEFORE} --python",
            f'  echo {_RUN_SPAN_BOM_INSIDE} ">" .python-version',
            "",
            "  echo ready",
            "name: pyenv",
            sep="\r\n",
        )
        lines = text.splitlines()
        header_idx = 7 if route == "parallel" else 6
        return (
            text,
            [
                _source_finding(header_idx + 1, "--python", lines[header_idx].strip()),
                _source_finding(header_idx + 5, "pyenv", lines[header_idx + 4].strip()),
            ],
            {
                header_idx + 1: [lines[header_idx + 1]],
                header_idx + 3: [lines[header_idx + 3]],
            },
        )
    if case == "duplicate-runs-with-bom":
        first = f"'echo {_RUN_SPAN_BOM_INSIDE} \">\" .python-version'"
        second = r'"echo --pyth\x6fn"'
        item = (
            f'{{name: "{_RUN_SPAN_BOM_BEFORE} pyenv", '
            f'run: {first}, run: {second}, shell: "echo ready"}}'
        )
        text = _run_span_workflow(route, item)
        line = text.splitlines()[6].strip()
        return (
            text,
            [
                _source_finding(7, "--python", line),
                _source_finding(7, "pyenv", line),
            ],
            {6: [first, second]},
        )
    raise KeyError(case)


_RUN_SPAN_CASE_NAMES = (
    "bom-before-selector",
    "bom-before-pin",
    "crlf-after-prior-lines",
    "bom-inside-run-end-span",
    "block-header-and-next-line",
    "duplicate-runs-with-bom",
)


@pytest.mark.parametrize("route", ["direct", "parallel"])
@pytest.mark.parametrize("case", _RUN_SPAN_CASE_NAMES)
def test_run_mask_spans_preserve_siblings_and_pins(route, case):
    text, expected, expected_slices = _run_span_case(route, case)
    assert _text_offenders({"policy.yml": text}) == expected
    lines = text.splitlines()
    _parts, masked = _run_parts(yaml.compose(text), text)
    assert set(masked) == set(expected_slices)
    for line_index, want in expected_slices.items():
        intervals = masked[line_index]
        line = lines[line_index]
        assert [line[left:right] for left, right in intervals] == want
        assert intervals == [
            (line.index(piece), line.index(piece) + len(piece)) for piece in want
        ]


_SPLIT_TAG_CASES = {
    "quoted-selector-comment": (
        '- run: !!str # --python\n    "echo ok"\n',
        [(0, "--python")],
    ),
    "plain-pin-comment": (
        "- run: !!str # tee .python-version\n    echo ok\n",
        [(0, _PIN_WRITE)],
    ),
    "literal-header-and-write": (
        "- run: !!str\n    |- # --python\n      echo ok\n      cp version .python-version\n",
        [(1, "--python"), (3, _PIN_WRITE)],
    ),
    "folded-header-and-hit": (
        "- run: !!str\n    >- # pyenv\n      echo --python\n",
        [(1, "--python"), (1, "pyenv")],
    ),
    "gap-comment-and-write": (
        "- run: !!str\n    # --python\n\n    |- # pyenv\n      echo ok\n      tee .python-version\n",
        [(1, "--python"), (3, "pyenv"), (5, _PIN_WRITE)],
    ),
    "decoded-quoted-below-tag": (
        '- run: !!str # pyenv\n    "echo --pyth\\x6fn"\n',
        [(0, "pyenv"), (1, "--python")],
    ),
    "decoded-pin-below-tag": (
        '- run: !!str\n    "cp src .python-versi\\x6fn"\n',
        [(1, _PIN_WRITE)],
    ),
    "quoted-empty": (
        '- run: !!str # pyenv\n    ""\n',
        [(0, "pyenv")],
    ),
    "quoted-no-rescan": (
        """- run: !!str # --python\n    'echo ">" .python-version'\n""",
        [(0, "--python")],
    ),
    "same-line-literal": (
        "- run: !!str |- # --python\n    echo ok\n    cp version .python-version\n",
        [(0, "--python"), (2, _PIN_WRITE)],
    ),
    "untagged-literal": (
        "- run: |- # --python\n    echo ok\n    cp version .python-version\n",
        [(0, "--python"), (2, _PIN_WRITE)],
    ),
    "tag-only-empty": (
        "- run: !!str # pyenv\n",
        [(0, "pyenv")],
    ),
    "tag-only-before-sibling": (
        '- run: !!str # pyenv\n- run: "echo --pyth\\x6fn"\n',
        [(0, "pyenv"), (1, "--python")],
    ),
}


@pytest.mark.parametrize("route", ["direct", "parallel"])
@pytest.mark.parametrize("case", _SPLIT_TAG_CASES)
def test_split_tag_run_origin_and_masking(route, case):
    """Split explicit tags keep mask bounds and decoded origins at the actual
    scalar token on both direct and one-level parallel member paths."""
    step, hits = _SPLIT_TAG_CASES[case]
    text = _parallel_workflow(step if route == "direct" else _parallel(step))
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if "- run:" in line)
    expected = [
        _source_finding(start + delta + 1, label, lines[start + delta].strip())
        for delta, label in hits
    ]
    assert _text_offenders({"policy.yml": text}) == expected


@pytest.mark.parametrize("route", ["direct", "parallel"])
def test_split_tag_empty_distinction_and_single_token_pass(route, monkeypatch):
    """Distinguish tag-only empty values from explicitly empty quoted scalars
    and reuse the single anchor/alias token pass on an uncached workflow."""
    tag_only_step = "- run: !!str # pyenv\n"
    quoted_empty_step = '- run: !!str # pyenv\n    ""\n'
    tag_only = _parallel_workflow(
        tag_only_step if route == "direct" else _parallel(tag_only_step)
    )
    quoted_empty = _parallel_workflow(
        quoted_empty_step if route == "direct" else _parallel(quoted_empty_step)
    )
    parts_none, masked_none = _run_parts(yaml.compose(tag_only), tag_only)
    assert parts_none == []
    assert masked_none == {}

    parts_empty, masked_empty = _run_parts(yaml.compose(quoted_empty), quoted_empty)
    assert len(parts_empty) == 1
    empty_line = parts_empty[0][2].line
    lines = quoted_empty.splitlines()
    assert lines[empty_line].strip() == '""'
    quote_pos = lines[empty_line].index('""')
    assert masked_empty == {empty_line: [(quote_pos, quote_pos + 2)]}

    scan_calls = 0
    real_scan = yaml.scan

    def counting_scan(stream, *args, **kwargs):
        nonlocal scan_calls
        scan_calls += 1
        return real_scan(stream, *args, **kwargs)

    monkeypatch.setattr(yaml, "scan", counting_scan)
    probe_name = f"split-tag-pass-{route}.yml"
    probe_step = '- run: !!str # pyenv\n    "echo --pyth\\x6fn"\n'
    probe_text = _parallel_workflow(
        probe_step if route == "direct" else _parallel(probe_step)
    )
    _workflow_text_offenders.cache_clear()
    try:
        first = _text_offenders({probe_name: probe_text})
        assert scan_calls == 1
        assert _text_offenders({probe_name: probe_text}) == first
        assert scan_calls == 1
    finally:
        _workflow_text_offenders.cache_clear()


@pytest.mark.parametrize("route", ["direct", "parallel"])
def test_split_tag_preserves_guards_and_exemptions(route):
    """Split explicit tags preserve BAML exemptions, duplicate runs, anchor
    early return and YAML parse-error precedence on both routes."""
    literal = "- run: !!str\n    |- # --python\n      echo ok\n      cp version .python-version\n"
    baml = _parallel_workflow(
        literal if route == "direct" else _parallel(literal), job="wheel"
    )
    assert _text_offenders({"baml-grammar-wheels.yml": baml}) == []

    dup_step = (
        '- run: !!str # pyenv\n    "echo --pyth\\x6fn"\n'
        '  run: !!str\n    "cp src .python-versi\\x6fn"\n'
    )
    dup = _parallel_workflow(dup_step if route == "direct" else _parallel(dup_step))
    dup_lines = dup.splitlines()
    dup_start = next(index for index, line in enumerate(dup_lines) if "- run:" in line)
    assert _text_offenders({"policy.yml": dup}) == [
        _source_finding(dup_start + 1, "pyenv", dup_lines[dup_start].strip()),
        _source_finding(dup_start + 2, "--python", dup_lines[dup_start + 1].strip()),
        _source_finding(dup_start + 4, _PIN_WRITE, dup_lines[dup_start + 3].strip()),
    ]

    anchor_step = '- run: !!str\n    &probe "echo --pyth\\x6fn"\n'
    anchored = _parallel_workflow(
        anchor_step if route == "direct" else _parallel(anchor_step)
    )
    anchor_lines = anchored.splitlines()
    anchor_idx = next(
        index for index, line in enumerate(anchor_lines) if "&probe" in line
    )
    assert _text_offenders({"policy.yml": anchored}) == [
        f"policy.yml:{anchor_idx + 1} YAML anchor/alias: {anchor_lines[anchor_idx].strip()}"
    ]

    broken = anchored + "  bad: [unterminated\n"
    offenders = _text_offenders({"policy.yml": broken})
    assert len(offenders) == 1
    assert offenders[0].startswith("policy.yml: unparseable workflow YAML:")


_LITERAL_SEPARATOR_CASES = {
    "control-no-separator": (
        "- run: |-\n"
        "    echo a\n"
        "    echo b\n"
        "    echo --python\n"
        "    cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (3, "--python", "echo --python"),
            (4, _PIN_WRITE, "cp file .python-version"),
            (5, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "ls-earlier-and-later-hits": (
        "- run: |-\n"
        "    echo tox\n"
        "    echo a\u2028    echo b\n"
        "    echo --python\n"
        "    cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (1, "tox/nox", "echo tox"),
            (4, "--python", "echo --python"),
            (5, _PIN_WRITE, "cp file .python-version"),
            (6, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "ps-earlier-and-later-hits": (
        "- run: |-\n"
        "    echo tox\n"
        "    echo a\u2029    echo b\n"
        "    echo --python\n"
        "    cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (1, "tox/nox", "echo tox"),
            (4, "--python", "echo --python"),
            (5, _PIN_WRITE, "cp file .python-version"),
            (6, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "split-tag-ls": (
        "- run: !!str\n"
        "    |-\n"
        "      echo a\u2028      echo b\n"
        "      echo --python\n"
        "      cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (4, "--python", "echo --python"),
            (5, _PIN_WRITE, "cp file .python-version"),
            (6, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "split-tag-ps": (
        "- run: !!str\n"
        "    |-\n"
        "      echo a\u2029      echo b\n"
        "      echo --python\n"
        "      cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (4, "--python", "echo --python"),
            (5, _PIN_WRITE, "cp file .python-version"),
            (6, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "cumulative-two-separators": (
        "- run: |-\n"
        "    echo a\u2028    echo b\u2029    echo c\n"
        "    echo --python\n"
        "\n"
        "    cp file .python-version\n"
        "- run: echo pyenv\n",
        [
            (4, "--python", "echo --python"),
            (6, _PIN_WRITE, "cp file .python-version"),
            (7, "pyenv", "- run: echo pyenv"),
        ],
    ),
    "own-line-separator": (
        "- run: |\n"
        "    echo --python\u2028    echo a\n"
        "    cp file .python-version ; echo x\u2029    echo b\n"
        "    echo pyenv\n",
        [
            (1, "--python", "echo --python"),
            (3, _PIN_WRITE, "cp file .python-version ; echo x"),
            (5, "pyenv", "echo pyenv"),
        ],
    ),
    "later-literal-resets": (
        "- run: |-\n"
        "    echo a\u2028    echo b\u2029    echo c\n"
        "    echo --python\n"
        "- run: |-\n"
        "    echo ok\n"
        "    cp next .python-version\n",
        [
            (4, "--python", "echo --python"),
            (7, _PIN_WRITE, "cp next .python-version"),
        ],
    ),
}


@pytest.mark.parametrize("route", ["direct", "parallel"])
@pytest.mark.parametrize("case", _LITERAL_SEPARATOR_CASES)
def test_literal_unicode_separator_attribution(route, case):
    """Literal block findings map each decoded LF line to its physical start
    across preserved U+2028/U+2029 separators and reset per scalar."""
    step, hits = _LITERAL_SEPARATOR_CASES[case]
    text = _parallel_workflow(step if route == "direct" else _parallel(step))
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if "- run:" in line)
    for delta, _label, snippet in hits:
        assert lines[start + delta].strip() == snippet
    expected = [
        _source_finding(start + delta + 1, label, snippet)
        for delta, label, snippet in hits
    ]
    assert _text_offenders({"policy.yml": text}) == expected


@pytest.mark.parametrize("route", ["direct", "parallel"])
@pytest.mark.parametrize(
    ("sep", "expects_hit"),
    [("\u2028", False), ("\u2029", False), ("\n", True)],
    ids=["ls", "ps", "lf"],
)
def test_literal_unicode_separator_does_not_split_shell_commands(
    route, sep, expects_hit
):
    """Preserved U+2028 and U+2029 separators do not synthesize shell newlines
    for pin write detection, unlike an ordinary LF."""
    step = f"- run: |-\n    echo ok{sep}    cp file .python-version\n"
    text = _parallel_workflow(step if route == "direct" else _parallel(step))
    lines = text.splitlines()
    start = next(index for index, line in enumerate(lines) if "- run:" in line)
    assert lines[start + 2].strip() == "cp file .python-version"
    expected = (
        [_source_finding(start + 3, _PIN_WRITE, "cp file .python-version")]
        if expects_hit
        else []
    )
    assert _text_offenders({"policy.yml": text}) == expected


@pytest.mark.parametrize(
    ("workflow", "job", "expected"),
    [
        (
            "baml-grammar-wheels.yml",
            "source",
            [
                "baml-grammar-wheels.yml: [source] step 1 parallel member 1 names a Python command before a qualifying setup-python step"
            ],
        ),
        (
            "baml-grammar-wheels.yml",
            "wheel",
            [
                "baml-grammar-wheels.yml: [wheel] step 1 parallel member 1 names a Python command before a qualifying setup-python step"
            ],
        ),
        (
            "policy.yml",
            "wheel",
            [
                "policy.yml: [wheel] step 1 parallel member 1 names a Python command before a qualifying setup-python step",
                r'policy.yml:9 [wheel] --python: - run: "echo --pyth\x6fn"',
                "policy.yml:10 [wheel] write .python-version: - run: cp v .python-version",
            ],
        ),
    ],
    ids=["exempt-source", "exempt-wheel", "ordinary-wheel"],
)
def test_parallel_sources_exemptions(workflow, job, expected):
    text = _parallel_workflow(
        _parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN, "- run: cp v .python-version\n"),
        job=job,
    )
    assert _text_offenders({workflow: text}) == expected


def test_parallel_baml_keeps_uv_and_order_findings():
    text = _parallel_workflow(
        _UV_RUN, _parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN), job="wheel"
    )
    assert _text_offenders({"baml-grammar-wheels.yml": text}) == [
        "baml-grammar-wheels.yml: [wheel] step 1 runs uv without setup-python or "
        "UV_PYTHON in its workflow, job or step env, so it would fall back to the .python-version pin",
        "baml-grammar-wheels.yml: [wheel] step 2 parallel member 1 names a Python command before a qualifying setup-python step",
    ]


def test_parallel_scan_cache_preserves_workflow_and_text(tmp_path, monkeypatch):
    scanned = []
    job_spans = _job_spans

    def count_scan(text):
        scanned.append(text)
        return job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_scan)
    baml, probe = "baml-grammar-wheels.yml", "probe.yaml"
    text = _parallel_workflow(
        _parallel(_PYTHON_RUN, _ESCAPED_SELECTOR_RUN), job="wheel"
    ).replace("name: policy", "name: parallel cache probe", 1)
    text += f"# {tmp_path.name}\n"
    clean = text.replace(_ESCAPED_SELECTOR_RUN, _ECHO_RUN)
    texts = {baml: text, probe: text}
    expected = [
        "baml-grammar-wheels.yml: [wheel] step 1 parallel member 1 names a Python command before a qualifying setup-python step",
        "probe.yaml: [wheel] step 1 parallel member 1 names a Python command before a qualifying setup-python step",
        r'probe.yaml:9 [wheel] --python: - run: "echo --pyth\x6fn"',
    ]
    assert _text_offenders(texts) == expected
    result = _text_offenders(texts)
    result.clear()
    assert _text_offenders(texts) == expected
    texts[probe] = clean
    assert _text_offenders(texts) == expected[:2]
    texts[probe] = text
    assert _text_offenders(texts) == expected
    del texts[probe]
    assert _text_offenders(texts) == expected[:1]
    assert scanned == [text, text, clean]


_UNKNOWN_ORDER = (
    "policy.yml: [test] step {} may use a computed Python shell before a "
    "qualifying setup-python step"
)
_PRINT_RUN = "- run: print(1)\n"
_BASH_RUN = "- shell: bash\n  run: print(1)\n"
_PYTHON_SHELL_RUN = "- shell: python\n  run: print(1)\n"
_VARS_SHELL = "      run:\n        shell: ${{ vars.PY_SHELL }}\n"
_WHOLE_RUN = "      run: ${{ matrix.defaults }}\n"
_WHOLE_MATRIX = "        defaults: [{shell: python}]\n"


def _computed_shell_workflow(
    *steps: str,
    outer: str = "bash",
    setting: str = _VARS_SHELL,
    matrix: str = "",
    job: str = "test",
) -> str:
    defaults = f"defaults:\n  run:\n    shell: {outer}\n" if outer else ""
    keys = f"    strategy:\n      matrix:\n{matrix}" if matrix else ""
    keys += "    defaults:\n" + setting if setting else ""
    return _parallel_workflow(*steps, job=job, keys=keys, defaults=defaults)


def _job_shell(value: str) -> str:
    return f"      run:\n        shell: {value}\n"


_COMPUTED_SHELL_CASES = {
    "dot": (
        _computed_shell_workflow(
            _PRINT_RUN,
            outer="python",
            setting=_job_shell("${{ matrix.shell }}"),
            matrix="        shell: [python]\n",
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "vars": (_computed_shell_workflow(_PRINT_RUN), [_UNKNOWN_ORDER.format(1)]),
    "bracket": (
        _computed_shell_workflow(
            _PRINT_RUN,
            setting=_job_shell("${{ matrix['python'] }}"),
            matrix="        python: [bash]\n",
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "whole": (
        _computed_shell_workflow(_PRINT_RUN, setting=_WHOLE_RUN, matrix=_WHOLE_MATRIX),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "no-outer": (
        _computed_shell_workflow(
            _PRINT_RUN, outer="", setting=_WHOLE_RUN, matrix=_WHOLE_MATRIX
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "override": (
        _computed_shell_workflow(_BASH_RUN, _PRINT_RUN, _BASH_RUN, _PYTHON_SHELL_RUN),
        [_UNKNOWN_ORDER.format(2), _ORDER.format(4)],
    ),
    "whole-override": (
        _computed_shell_workflow(_BASH_RUN, setting=_WHOLE_RUN, matrix=_WHOLE_MATRIX),
        [],
    ),
    "concrete": (
        _computed_shell_workflow(
            _PRINT_RUN,
            outer="python",
            setting=_job_shell("bash"),
            matrix="        shell: [python]\n",
        ),
        [],
    ),
    "directory": (
        _computed_shell_workflow(
            _PRINT_RUN,
            outer="python",
            setting="      run:\n        working-directory: ${{ matrix.shell }}\n",
            matrix="        shell: [python]\n",
        ),
        [_ORDER.format(1)],
    ),
    "literal-bash": (
        _computed_shell_workflow(_PRINT_RUN, setting=_job_shell("${{ 'bash' }}")),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "literal-python": (
        _computed_shell_workflow(_PRINT_RUN, setting=_job_shell("${{ 'python' }}")),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "marker": (
        _computed_shell_workflow(
            _PRINT_RUN, setting=_job_shell(r'"\x24{{ vars.SH }}"')
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "marker-whole": (
        _computed_shell_workflow(
            _PRINT_RUN,
            setting=r'      run: "\x24{{ matrix.defaults }}"' + "\n",
            matrix=_WHOLE_MATRIX,
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "outer-slot": (
        _parallel_workflow(
            _PRINT_RUN,
            defaults="defaults:\n  run:\n    shell: python\n",
            keys="    defaults: ${{ matrix.defaults }}\n",
        ),
        [_ORDER.format(1)],
    ),
    "malformed-run-setting": (
        _computed_shell_workflow(
            _PRINT_RUN, outer="python", setting="      run: invalid\n"
        ),
        [_ORDER.format(1)],
    ),
    "mixed": (
        _computed_shell_workflow(
            _PRINT_RUN, setting=_job_shell("${{ vars.SH }} -e {0}")
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    "other-scope": (
        _computed_shell_workflow(
            _PRINT_RUN,
            "- shell: ${{ 'python' }}\n  run: print(1)\n",
            outer="${{ 'bash' }}",
            setting="",
        ),
        [_ORDER.format(2)],
    ),
    "workflow-expression": (
        _computed_shell_workflow(_PRINT_RUN, outer="${{ 'python' }}", setting=""),
        [_ORDER.format(1)],
    ),
    "step-expression-override": (
        _computed_shell_workflow("- shell: ${{ 'python' }}\n  run: print(1)\n"),
        [_ORDER.format(1)],
    ),
    "command": (
        _computed_shell_workflow(_PYTHON_RUN, _PRINT_RUN, _FLOOR_SETUP, _PRINT_RUN),
        [_ORDER.format(1), _UNKNOWN_ORDER.format(2)],
    ),
    "action": (_computed_shell_workflow(_FLOOR_SETUP, _PRINT_RUN), []),
    "cross": (
        _computed_shell_workflow(
            _parallel(_FLOOR_SETUP, _PRINT_RUN, _BASH_RUN), _PRINT_RUN
        ),
        [_UNKNOWN_ORDER.format("1 parallel member 2"), _UNKNOWN_ORDER.format(2)],
    ),
    "cross-whole": (
        _computed_shell_workflow(
            _parallel(_BASH_RUN, _PRINT_RUN, _PYTHON_SHELL_RUN),
            _PRINT_RUN,
            setting=_WHOLE_RUN,
            matrix=_WHOLE_MATRIX,
        ),
        [
            _UNKNOWN_ORDER.format("1 parallel member 2"),
            _member_order(1, 3),
            _UNKNOWN_ORDER.format(2),
        ],
    ),
    "selector-after-setup": (
        _computed_shell_workflow(
            _FLOOR_SETUP, _parallel(_PRINT_RUN, _ESCAPED_SELECTOR_RUN)
        ),
        [r'policy.yml:18 [test] --python: - run: "echo --pyth\x6fn"'],
    ),
    "baml": (
        _computed_shell_workflow(_PRINT_RUN, job="wheel"),
        [
            "baml-grammar-wheels.yml: [wheel] step 1 may use a computed Python shell before a qualifying setup-python step"
        ],
    ),
}


@pytest.mark.parametrize("case", _COMPUTED_SHELL_CASES)
def test_computed_shell_order(case):
    text, expected = _COMPUTED_SHELL_CASES[case]
    filename = "baml-grammar-wheels.yml" if case == "baml" else "policy.yml"
    assert _text_offenders({filename: text}) == expected


def test_computed_shell_cache_uses_restored_text_and_step_override(
    tmp_path, monkeypatch
):
    scanned = []
    job_spans = _job_spans

    def count_scan(text):
        scanned.append(text)
        return job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_scan)
    text = _computed_shell_workflow(_BASH_RUN, _PRINT_RUN).replace(
        "name: policy", "name: computed job shell cache probe", 1
    )
    text += f"# {tmp_path.name}\n"
    clean = text.replace("${{ vars.PY_SHELL }}", "bash")
    expected = [_UNKNOWN_ORDER.format(2)]

    assert _text_offenders({"policy.yml": text}) == expected
    result = _text_offenders({"policy.yml": text})
    result.clear()
    assert _text_offenders({"policy.yml": text}) == expected
    assert _text_offenders({"policy.yml": clean}) == []
    assert _text_offenders({"policy.yml": text}) == expected
    assert scanned == [text, clean]


def _jobs_workflow(*jobs: str, run: str = "echo hi") -> str:
    return "name: policy\non: push\njobs:\n" + "".join(
        f"  {job}:\n    runs-on: ubuntu-latest\n    steps:\n    - run: {run}\n"
        for job in jobs
    )


PARSED_CHECK_FINDINGS = {
    # The whole job run mapping is computed, even with a Python workflow default.
    "computed-job-defaults": (
        _one_job_workflow(
            "    - run: echo ok\n",
            defaults="defaults:\n  run:\n    shell: python\n",
            keys="    strategy:\n      matrix:\n        defaults: [{shell: python}]\n"
            "    defaults:\n      run: ${{ matrix.defaults }}\n",
        ),
        [_UNKNOWN_ORDER.format(1)],
    ),
    # Every offending step of a job is reported, not only the first.
    "every-step": (
        _one_job_workflow("    - run: python -V\n    - run: pip -V\n"),
        [_ORDER.format(1), _ORDER.format(2)],
    ),
    # A present key is reported whatever its value.
    "empty-services": (
        _one_job_workflow("    - run: echo hi\n", keys="    services: {}\n"),
        [
            "policy.yml: [test] services: runs a container image, whose "
            "interpreter this scan cannot see"
        ],
    ),
    # A flow-style jobs: mapping is reported even with a single job.
    "one-flow-job": (
        "name: policy\non: push\n"
        "jobs: {test: {runs-on: ubuntu-latest, steps: [{run: echo hi}]}}\n",
        [
            "policy.yml: the workflow root and jobs: must be block-style "
            "mappings, one job key per line"
        ],
    ),
    "yes-then-build": (
        _jobs_workflow("yes", "build"),
        [_JOB_NAMES.format(["build", "yes"], [True, "build"])],
    ),
    "build-then-yes": (
        _jobs_workflow("build", "yes"),
        [_JOB_NAMES.format(["build", "yes"], [True, "build"])],
    ),
    "null-then-build": (
        _jobs_workflow("null", "build"),
        [_JOB_NAMES.format(["build", "null"], [None, "build"])],
    ),
    "yes-then-null": (
        _jobs_workflow("yes", "null"),
        [_JOB_NAMES.format(["null", "yes"], [None, True])],
    ),
    "two-boolean-ids": (
        _jobs_workflow("yes", "no"),
        [_JOB_NAMES.format(["no", "yes"], [False, True])],
    ),
    "mixed-ids-keep-job-findings": (
        _jobs_workflow("yes", "build", run="python -V"),
        [
            _JOB_NAMES.format(["build", "yes"], [True, "build"]),
            "policy.yml: [True] step 1 names a Python command before a qualifying "
            "setup-python step",
            "policy.yml: [build] step 1 names a Python command before a qualifying "
            "setup-python step",
        ],
    ),
    "quoted-yes-next-to-build": (_jobs_workflow('"yes"', "build"), []),
    "computed-setup": (
        _one_job_workflow(_SETUP + _COMPUTED_WITH + "    - run: echo hi\n"),
        [_COMPUTED.format(1)],
    ),
    "computed-setup-python": (
        _one_job_workflow(_SETUP + _COMPUTED_WITH + "    - run: python -V\n"),
        [_COMPUTED.format(1), _ORDER.format(2)],
    ),
    "computed-setup-uv": (
        _one_job_workflow(_SETUP + _COMPUTED_WITH + "    - run: uv sync --locked\n"),
        [_COMPUTED.format(1), _UV_UNPINNED.format(2)],
    ),
    "computed-setup-after-literal": (
        _one_job_workflow(
            _SETUP + _SETUP_WITH + _SETUP + _COMPUTED_WITH + "    - run: python -V\n"
        ),
        [_COMPUTED.format(2)],
    ),
    "computed-setup-before-literal": (
        _one_job_workflow(
            _SETUP + _COMPUTED_WITH + _SETUP + _SETUP_WITH + "    - run: python -V\n"
        ),
        [_COMPUTED.format(1)],
    ),
}


@pytest.mark.parametrize("case", sorted(PARSED_CHECK_FINDINGS))
def test_parsed_checks_report_exact_findings(case):
    text, expected = PARSED_CHECK_FINDINGS[case]
    assert _text_offenders({"policy.yml": text}) == expected


_MATRIX_REFERENCE = (
    _SETUP
    + "      with:\n        python-version: ${{ matrix.python-version }}\n"
    + "    - run: python -V\n"
)


def _matrix_declaration(
    body: str,
    *findings: tuple[int, str, str],
    steps: str = "    - run: echo ok\n",
    flow: bool = False,
) -> tuple[str, list[str]]:
    """The matrix starts on line 7 and its block contents start on line 8."""
    matrix = f" {body}" if flow else "\n" + indent(body, "        ")
    text = _one_job_workflow(steps, keys=f"    strategy:\n      matrix:{matrix}\n")
    expected = [
        f"policy.yml:{line} [test] {label}: {detail}"
        for line, label, detail in findings
    ]
    return text, expected


MATRIX_DECLARATIONS = {
    "block-singleton": _matrix_declaration('python-version:\n  - "3.14"'),
    "inline-repeated": _matrix_declaration('python-version: ["3.14", "3.14"]'),
    "block-repeated-unquoted": _matrix_declaration(
        "python-version:\n  - 3.14\n  - '3.14'"
    ),
    "flow-across-lines": _matrix_declaration(
        'python-version: [\n  "3.14",\n  "3.14",\n]'
    ),
    "quoted-key": _matrix_declaration('"python-version": ["3.14"]'),
    "inline-singleton": _matrix_declaration('python-version: ["3.14"]'),
    "flow-matrix": _matrix_declaration('{python-version: ["3.14"]}', flow=True),
    "block-with-reference": _matrix_declaration(
        'python-version:\n  - "3.14"\n  - "3.14"', steps=_MATRIX_REFERENCE
    ),
    "key-comment": _matrix_declaration(
        'python-version: # uv run --python 3.12\n  - "3.14"',
        (8, "--python", "python-version: # uv run --python 3.12"),
    ),
    "item-comment": _matrix_declaration(
        'python-version:\n  - "3.14" # python3.12',
        (9, "python3.N", '- "3.14" # python3.12'),
    ),
    "between-items-comment": _matrix_declaration(
        'python-version:\n  - "3.14"\n  # uv python install 3.12\n  - "3.14"',
        (10, "uv python pin|install|find", "# uv python install 3.12"),
    ),
    "inline-comment": _matrix_declaration(
        'python-version: ["3.14", "3.14"] # python-version: 3.12',
        (
            8,
            "python-version",
            'python-version: ["3.14", "3.14"] # python-version: 3.12',
        ),
    ),
    "singleton-comment": _matrix_declaration(
        'python-version: ["3.14"] # python-version: 3.12',
        (8, "python-version", 'python-version: ["3.14"] # python-version: 3.12'),
    ),
    "flow-pin-across-key": _matrix_declaration(
        '{note: ["tee"], python-version: ["3.14"], pin: [x/.python-version]}',
        (
            7,
            "write .python-version",
            'matrix: {note: ["tee"], python-version: ["3.14"], pin: [x/.python-version]}',
        ),
        flow=True,
    ),
    "split-key": _matrix_declaration(
        '? !!str # -p 3.12\n  python-version\n: ["3.14", "3.14"]',
        (8, "-p", "? !!str # -p 3.12"),
        (9, "python-version", "python-version"),
    ),
    "block-mixed": _matrix_declaration(
        'python-version:\n  - "3.14"\n  - "3.12"',
        (8, "python-version", "python-version:"),
    ),
    "inline-mixed": _matrix_declaration(
        'python-version: ["3.14", "3.12"]',
        (8, "python-version", 'python-version: ["3.14", "3.12"]'),
    ),
    "empty": _matrix_declaration(
        "python-version: []", (8, "python-version", "python-version: []")
    ),
    "longer-version": _matrix_declaration(
        'python-version: ["3.14", "3.14.1"]',
        (8, "python-version", 'python-version: ["3.14", "3.14.1"]'),
    ),
    "float-spelling": _matrix_declaration(
        "python-version: [3.140, 3.140]",
        (8, "python-version", "python-version: [3.140, 3.140]"),
    ),
    "nested-list": _matrix_declaration(
        'python-version: [["3.14"]]',
        (8, "python-version", 'python-version: [["3.14"]]'),
    ),
    "null-tag": _matrix_declaration(
        'python-version: ["3.14", !!null "3.14"]',
        (8, "python-version", 'python-version: ["3.14", !!null "3.14"]'),
    ),
    "computed-item": _matrix_declaration(
        'python-version: ["3.14", "${{ vars.PY }}"]',
        (8, "python-version", 'python-version: ["3.14", "${{ vars.PY }}"]'),
    ),
    "computed-list": _matrix_declaration(
        "python-version: ${{ fromJSON(vars.PYS) }}",
        (8, "python-version", "python-version: ${{ fromJSON(vars.PYS) }}"),
    ),
    "duplicate-hides-old": _matrix_declaration(
        'python-version: ["3.12", "3.12"]\npython-version: ["3.14", "3.14"]',
        (8, "python-version", 'python-version: ["3.12", "3.12"]'),
    ),
    "nested-key": _matrix_declaration(
        'tool:\n  - python-version:\n      - "3.14"',
        (9, "python-version", "- python-version:"),
    ),
    "include-list": _matrix_declaration(
        'include:\n  - python-version: ["3.14", "3.14"]',
        (9, "python-version", '- python-version: ["3.14", "3.14"]'),
    ),
    "flow-include-old": _matrix_declaration(
        '{python-version: ["3.14"], include: [{python-version: "3.12"}]}',
        (
            7,
            "python-version",
            'matrix: {python-version: ["3.14"], include: [{python-version: "3.12"}]}',
        ),
        flow=True,
    ),
    "mixed-with-reference": _matrix_declaration(
        'python-version:\n  - "3.14"\n  - "3.12"',
        (8, "python-version", "python-version:"),
        (
            14,
            "computed or non-3.14 matrix python-version",
            "python-version: ${{ matrix.python-version }}",
        ),
        (14, "python-version", "python-version: ${{ matrix.python-version }}"),
        steps=_MATRIX_REFERENCE,
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_DECLARATIONS))
def test_matrix_declaration_layouts(case):
    text, expected = MATRIX_DECLARATIONS[case]
    assert _text_offenders({"policy.yml": text}) == expected


def _tagged_matrix_workflow(
    *,
    root_tag: str = "",
    jobs_key: str = "jobs",
    jobs_tag: str = "",
    job_key: str = "test",
    job_tag: str = "",
    strategy_key: str = "strategy",
    strategy_tag: str = "",
    matrix_key: str = "matrix",
    matrix_tag: str = "",
    version_key: str = "python-version",
    versions: str = '["3.14", "3.14"]',
    extra_matrix_lines: str = "",
    steps: str = "    - run: echo ok\n",
) -> str:
    """One-job workflow with matrix declaration on line 8 (line 9 with root_tag)."""
    prefix = f"{root_tag}\n" if root_tag else ""
    jobs_val = f" {jobs_tag}" if jobs_tag else ""
    job_val = f" {job_tag}" if job_tag else ""
    strategy_val = f" {strategy_tag}" if strategy_tag else ""
    matrix_val = f" {matrix_tag}" if matrix_tag else ""
    return (
        f"{prefix}name: policy\non: push\n{jobs_key}:{jobs_val}\n"
        f"  {job_key}:{job_val}\n"
        f"    runs-on: ubuntu-latest\n"
        f"    {strategy_key}:{strategy_val}\n"
        f"      {matrix_key}:{matrix_val}\n"
        f"        {version_key}: {versions}\n"
        f"{extra_matrix_lines}"
        f"    steps:\n{steps}"
    )


MATRIX_DECLARATION_TAGS = {
    "null-jobs-key": (
        _tagged_matrix_workflow(jobs_key="!!null jobs"),
        [
            _JOB_NAMES.format(["test"], []),
            'policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]',
        ],
    ),
    "null-strategy-key": (
        _tagged_matrix_workflow(strategy_key="!!null strategy"),
        ['policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]'],
    ),
    "null-matrix-key": (
        _tagged_matrix_workflow(matrix_key="!!null matrix"),
        ['policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]'],
    ),
    "null-version-key": (
        _tagged_matrix_workflow(version_key="!!null python-version"),
        ['policy.yml:8 [test] python-version: !!null python-version: ["3.14", "3.14"]'],
    ),
    "null-version-key-comment": (
        _tagged_matrix_workflow(
            version_key="!!null python-version",
            versions='["3.14", "3.14"] # python3.12 -V',
        ),
        [
            'policy.yml:8 [test] python3.N: !!null python-version: ["3.14", "3.14"] # python3.12 -V',
            'policy.yml:8 [test] python-version: !!null python-version: ["3.14", "3.14"] # python3.12 -V',
        ],
    ),
    "binary-strategy-key": (
        _tagged_matrix_workflow(strategy_key="!!binary strategy"),
        ['policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]'],
    ),
    "set-strategy": (
        _tagged_matrix_workflow(strategy_tag="!!set"),
        ['policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]'],
    ),
    "set-matrix": (
        _tagged_matrix_workflow(matrix_tag="!!set"),
        ['policy.yml:8 [test] python-version: python-version: ["3.14", "3.14"]'],
    ),
    "duplicate-null-then-valid": (
        _tagged_matrix_workflow(
            version_key="!!null python-version",
            extra_matrix_lines='        python-version: ["3.14", "3.14"]\n',
        ),
        ['policy.yml:8 [test] python-version: !!null python-version: ["3.14", "3.14"]'],
    ),
    "explicit-str-keys": (
        _tagged_matrix_workflow(
            jobs_key="!!str jobs",
            strategy_key="!!str strategy",
            matrix_key="!!str matrix",
            version_key="!!str python-version",
            steps=_MATRIX_REFERENCE,
        ),
        [],
    ),
    "explicit-str-key-comment": (
        _tagged_matrix_workflow(
            version_key="!!str python-version",
            versions='["3.14", "3.14"] # python3.12 -V',
        ),
        [
            'policy.yml:8 [test] python3.N: !!str python-version: ["3.14", "3.14"] # python3.12 -V'
        ],
    ),
    "explicit-map-seq-str-float": (
        _tagged_matrix_workflow(
            root_tag="!!map",
            jobs_tag="!!map",
            job_tag="!!map",
            strategy_tag="!!map",
            matrix_tag="!!map",
            versions="!!seq [!!str 3.14, !!float 3.14]",
            steps=_MATRIX_REFERENCE,
        ),
        [],
    ),
    "explicit-block-seq-float": (
        _tagged_matrix_workflow(
            strategy_tag="!!map",
            matrix_tag="!!map",
            versions='!!seq\n          - !!str "3.14"\n          - !!float 3.14',
        ),
        [],
    ),
    "explicit-float-nonexact": (
        _tagged_matrix_workflow(versions="!!seq [!!float 3.140, !!str 3.14]"),
        [
            "policy.yml:8 [test] python-version: python-version: !!seq [!!float 3.140, !!str 3.14]"
        ],
    ),
    "wildcard-nonstring-job-id": (
        _tagged_matrix_workflow(job_key="yes"),
        [_JOB_NAMES.format(["yes"], [True])],
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_DECLARATION_TAGS))
def test_matrix_declaration_tags(case):
    text, expected = MATRIX_DECLARATION_TAGS[case]
    assert _text_offenders({"policy.yml": text}) == expected


MATRIX_NODE_TAG_CONTROLS = {
    "set-root": (_tagged_matrix_workflow(root_tag="!!set"), {}),
    "set-jobs": (_tagged_matrix_workflow(jobs_tag="!!set"), {}),
    "set-job": (_tagged_matrix_workflow(job_tag="!!set"), {}),
    "custom-seq": (_tagged_matrix_workflow(versions='!custom ["3.14", "3.14"]'), {}),
    "explicit-standard-tags": (
        _tagged_matrix_workflow(
            root_tag="!!map",
            jobs_key="!!str jobs",
            jobs_tag="!!map",
            job_tag="!!map",
            strategy_key="!!str strategy",
            strategy_tag="!!map",
            matrix_key="!!str matrix",
            matrix_tag="!!map",
            version_key="!!str python-version",
            versions="!!seq [!!str 3.14, !!float 3.14]",
        ),
        {8: [(8, 28)]},
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_NODE_TAG_CONTROLS))
def test_floor_matrix_keys_requires_standard_node_tags(case):
    text, expected = MATRIX_NODE_TAG_CONTROLS[case]
    assert _floor_matrix_keys(yaml.compose(text), text) == expected


_BOM_SHIFTED_FLOW = (
    '{"note":["\ufeff\ufeff\ufeff\ufeffpyenv"],"python-version":["3.14"]}'
)
_BOM_SHIFTED_TAGGED_FLOW = (
    '{"note":["\ufeff\ufeff\ufeff\ufeffpyenv"],!!str "python-version":["3.14"]}'
)

MATRIX_KEY_SPAN_CONTROLS = {
    "crlf-after-lines": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\r\n"),
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "crlf-plain-after-lines": (
        _matrix_declaration('{"python-version":["3.14"]}', flow=True)[0].replace(
            "\n", "\r\n"
        ),
        {6: [(15, 31)]},
        ['"python-version"'],
    ),
    "crlf-tagged-bom": (
        _matrix_declaration(_BOM_SHIFTED_TAGGED_FLOW, flow=True)[0].replace(
            "\n", "\r\n"
        ),
        {6: [(36, 58)]},
        ['!!str "python-version"'],
    ),
    "lf-bom": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0],
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "cr-bom": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\r"),
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "nel-bom": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\x85"),
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "ls-bom": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\u2028"),
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "ps-bom": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\u2029"),
        {6: [(36, 52)]},
        ['"python-version"'],
    ),
    "same-line-two-keys-crlf": (
        _matrix_declaration(
            '{"python-version":["3.14"],"python-version":["3.14"]}', flow=True
        )[0].replace("\n", "\r\n"),
        {6: [(15, 31), (41, 57)]},
        ['"python-version"', '"python-version"'],
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_KEY_SPAN_CONTROLS))
def test_floor_matrix_keys_uses_line_relative_source_indices(case):
    text, expected, expected_slices = MATRIX_KEY_SPAN_CONTROLS[case]
    spans = _floor_matrix_keys(yaml.compose(text), text)
    assert spans == expected
    lines = text.splitlines()
    actual_slices = [
        lines[line_index][left:right]
        for line_index, intervals in sorted(spans.items())
        for left, right in intervals
    ]
    assert actual_slices == expected_slices


def test_floor_matrix_keys_withholds_unverified_offsets():
    lf = _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0]
    crlf = lf.replace("\n", "\r\n")
    root = yaml.compose(crlf)
    assert _floor_matrix_keys(root, "name: short\n") == {}
    assert _floor_matrix_keys(root, lf) == {}
    assert (
        _floor_matrix_keys(
            yaml.compose(lf), lf.replace("\ufeff", "", 4).replace("]}", "]}    ")
        )
        == {}
    )


def test_unmasked_spans_keep_aligned_pieces_when_blanking_empties_one():
    line = 'python-version"run"of=x/.python-version'
    visible = '              "run"of=x/.python-version'
    spans = _unmasked_spans(line, 0, [(14, 19)])
    assert spans == [(0, 14), (19, 39)]
    assert visible[0:14].strip() == ""
    assert line[0:14] == "python-version"
    assert visible[19:39] == line[19:39] == "of=x/.python-version"


def _flow_job_workflow(job_body: str, suffix: str = "", sep: str = "\n") -> str:
    return (
        f"name: policy{sep}on: push{sep}jobs:{sep}"
        f"  test: {{{job_body}}}{suffix}{sep}"
    )


_MIXED_PIN_BEFORE_RUN_BODY = (
    'runs-on: ubuntu-latest, strategy: {matrix: {"o":["of=x"],'
    '"python-version":["3.14"],"p":["y/.python-version"]}}, '
    'steps: [{run: "echo ok"}]'
)
_MIXED_MATRIX_THEN_RUN_BODY = (
    'runs-on: ubuntu-latest, strategy: {matrix: {"python-version":["3.14"]}}, '
    'steps: [{run: "echo foo > .python-version"}]'
)
_MIXED_RUN_THEN_MATRIX_BODY = (
    'runs-on: ubuntu-latest, steps: [{run: "echo foo > .python-version"}], '
    'strategy: {matrix: {"python-version":["3.14"]}}'
)

MATRIX_EXEMPTION_REGRESSIONS = {
    "bom-shifted-pyenv-lf": _matrix_declaration(
        _BOM_SHIFTED_FLOW,
        (7, "pyenv", f"matrix: {_BOM_SHIFTED_FLOW}"),
        flow=True,
    ),
    "bom-shifted-pyenv-six-lf": _matrix_declaration(
        '{"note":["\ufeff\ufeff\ufeff\ufeff\ufeff\ufeffpyenv"],"python-version":["3.14"]}',
        (
            7,
            "pyenv",
            'matrix: {"note":["\ufeff\ufeff\ufeff\ufeff\ufeff\ufeffpyenv"],"python-version":["3.14"]}',
        ),
        flow=True,
    ),
    "bom-shifted-pyenv-crlf": (
        _matrix_declaration(_BOM_SHIFTED_FLOW, flow=True)[0].replace("\n", "\r\n"),
        [f"policy.yml:7 [test] pyenv: matrix: {_BOM_SHIFTED_FLOW}"],
    ),
    "compact-pin-retained": _matrix_declaration(
        '{"o":["of=x"],"python-version":["3.14"],"p":["y/.python-version"]}',
        (
            7,
            "write .python-version",
            'matrix: {"o":["of=x"],"python-version":["3.14"],"p":["y/.python-version"]}',
        ),
        flow=True,
    ),
    "compact-pin-not-gained": _matrix_declaration(
        '{"o":["install"],"python-version":["3.14"],"p":["y/.python-version"]}',
        flow=True,
    ),
    "same-line-two-valid-keys": _matrix_declaration(
        '{"python-version":["3.14"],"python-version":["3.14"]}',
        flow=True,
    ),
    "same-line-valid-then-invalid": _matrix_declaration(
        '{"python-version":["3.14"],"python-version":["3.12"]}',
        (
            7,
            "python-version",
            'matrix: {"python-version":["3.14"],"python-version":["3.12"]}',
        ),
        flow=True,
    ),
    "same-line-invalid-then-valid": _matrix_declaration(
        '{"python-version":["3.12"],"python-version":["3.14"]}',
        (
            7,
            "python-version",
            'matrix: {"python-version":["3.12"],"python-version":["3.14"]}',
        ),
        flow=True,
    ),
    "mixed-pin-before-run-then-selector": (
        _flow_job_workflow(_MIXED_PIN_BEFORE_RUN_BODY, suffix=" # python3.12"),
        [
            f"policy.yml:4 [test] write .python-version: test: {{{_MIXED_PIN_BEFORE_RUN_BODY}}} # python3.12",
            f"policy.yml:4 [test] python3.N: test: {{{_MIXED_PIN_BEFORE_RUN_BODY}}} # python3.12",
        ],
    ),
    "mixed-matrix-then-run-pin-and-selector": (
        _flow_job_workflow(_MIXED_MATRIX_THEN_RUN_BODY, suffix=" # python3.12"),
        [
            f"policy.yml:4 [test] write .python-version: test: {{{_MIXED_MATRIX_THEN_RUN_BODY}}} # python3.12",
            f"policy.yml:4 [test] python3.N: test: {{{_MIXED_MATRIX_THEN_RUN_BODY}}} # python3.12",
        ],
    ),
    "mixed-run-pin-then-matrix-and-selector-crlf": (
        _flow_job_workflow(
            _MIXED_RUN_THEN_MATRIX_BODY, suffix=" # python3.12", sep="\r\n"
        ),
        [
            f"policy.yml:4 [test] write .python-version: test: {{{_MIXED_RUN_THEN_MATRIX_BODY}}} # python3.12",
            f"policy.yml:4 [test] python3.N: test: {{{_MIXED_RUN_THEN_MATRIX_BODY}}} # python3.12",
        ],
    ),
    "mixed-selector-then-pin-same-piece": _matrix_declaration(
        '{"a":"pyenv","o":["of=x"],"python-version":["3.14"],"p":["y/.python-version"]}',
        (
            7,
            "pyenv",
            'matrix: {"a":"pyenv","o":["of=x"],"python-version":["3.14"],"p":["y/.python-version"]}',
        ),
        (
            7,
            "write .python-version",
            'matrix: {"a":"pyenv","o":["of=x"],"python-version":["3.14"],"p":["y/.python-version"]}',
        ),
        flow=True,
    ),
    "mixed-no-concat-across-run": (
        _flow_job_workflow(
            'runs-on: ubuntu-latest, note: "tee", steps: [{run: "echo ok"}], '
            'strategy: {matrix: {"python-version":["3.14"], pin: "x/.python-version"}}'
        ),
        [],
    ),
    "key-only-line-whitespace-after-blanking": _matrix_declaration(
        '?\n  python-version\n: ["3.14"]'
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_EXEMPTION_REGRESSIONS))
def test_matrix_exemption_preserves_spans_pins_and_order(case):
    text, expected = MATRIX_EXEMPTION_REGRESSIONS[case]
    assert _text_offenders({"policy.yml": text}) == expected


def test_text_scan_caches_each_yaml_outcome():
    workflow = "policy.yml"
    invalid = "name: *missing\n"
    with pytest.raises(yaml.YAMLError) as error:
        yaml.compose(invalid)
    cases = [
        (invalid, [f"{workflow}: unparseable workflow YAML: {error.value}"]),
        ANCHOR_TOKEN_LINES["tag-then-anchor"],
        MATRIX_DECLARATIONS["block-singleton"],
        MATRIX_DECLARATIONS["block-mixed"],
    ]
    _workflow_text_offenders.cache_clear()
    try:
        for _ in range(2):
            for text, expected in cases:
                assert _text_offenders({workflow: text}) == expected
        info = _workflow_text_offenders.cache_info()
        assert (info.misses, info.hits) == (4, 4)
    finally:
        _workflow_text_offenders.cache_clear()


def _matrix_job_workflow(
    *jobs: tuple[str, str],
    setting: str = "python-version",
    suffix: str = "",
    workflow_env: str = "",
) -> str:
    """Build a 1- or 2-job workflow referencing ``matrix.python-version``."""
    prefix = f"name: test\non: push\n{workflow_env}jobs:\n"
    blocks = []
    for key, kind in jobs:
        if kind == "floor":
            matrix = '      matrix:\n        python-version: ["3.14"]\n'
        elif kind == "nonfloor":
            matrix = '      matrix:\n        python-version: ["3.13"]\n'
        elif kind == "computed-item":
            matrix = '      matrix:\n        python-version: ["${{ inputs.python }}"]\n'
        elif kind == "computed-matrix":
            matrix = "      matrix: ${{ fromJSON(vars.MATRIX) }}\n"
        else:
            raise ValueError(kind)
        if setting == "python-version":
            steps = (
                "    steps:\n"
                "      - uses: actions/setup-python@v6\n"
                "        with:\n"
                f"          python-version: ${{{{ matrix.python-version }}}}{suffix}\n"
            )
        elif setting == "UV_PYTHON":
            steps = (
                "    env:\n"
                f"      UV_PYTHON: ${{{{ matrix.python-version }}}}{suffix}\n"
                "    steps:\n"
                "      - run: echo ok\n"
            )
        else:
            raise ValueError(setting)
        blocks.append(
            f"  {key}:\n    runs-on: ubuntu-latest\n    strategy:\n{matrix}{steps}"
        )
    return prefix + "".join(blocks)


def _matrix_ref_findings(
    line: int,
    owner: str,
    setting: str = "python-version",
    suffix: str = "",
) -> list[str]:
    detail = f"{setting}: ${{{{ matrix.python-version }}}}{suffix}"
    return [
        f"policy.yml:{line} [{owner}] computed or non-3.14 matrix python-version: {detail}",
        f"policy.yml:{line} [{owner}] {setting}: {detail}",
    ]


# Exact ordered findings for matrix ownership under converted, colliding and
# unowned YAML job keys (treesitter-chunker#962).
MATRIX_JOB_OWNERSHIP_FINDINGS = {
    "yes-setup-floor": (
        _matrix_job_workflow(("yes", "floor")),
        [_JOB_NAMES.format(["yes"], [True])],
    ),
    "yes-uv-floor": (
        _matrix_job_workflow(("yes", "floor"), setting="UV_PYTHON"),
        [_JOB_NAMES.format(["yes"], [True])],
    ),
    "null-setup-floor": (
        _matrix_job_workflow(("null", "floor")),
        [_JOB_NAMES.format(["null"], [None])],
    ),
    "numeric-setup-floor": (
        _matrix_job_workflow(("1", "floor")),
        [_JOB_NAMES.format(["1"], [1])],
    ),
    "quoted-yes-clean": (
        _matrix_job_workflow(('"yes"', "floor")),
        [],
    ),
    "renamed-job-clean": (
        _matrix_job_workflow(("build_check", "floor")),
        [],
    ),
    "mixed-yes-then-build": (
        _matrix_job_workflow(("yes", "floor"), ("build", "floor")),
        [_JOB_NAMES.format(["build", "yes"], [True, "build"])],
    ),
    "mixed-build-then-yes": (
        _matrix_job_workflow(("build", "floor"), ("yes", "floor")),
        [_JOB_NAMES.format(["build", "yes"], [True, "build"])],
    ),
    "mixed-yes-floor-build-nonfloor": (
        _matrix_job_workflow(("yes", "floor"), ("build", "nonfloor")),
        [
            _JOB_NAMES.format(["build", "yes"], [True, "build"]),
            'policy.yml:17 [build] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "build"),
        ],
    ),
    "yes-nonfloor": (
        _matrix_job_workflow(("yes", "nonfloor")),
        [
            _JOB_NAMES.format(["yes"], [True]),
            'policy.yml:8 [yes] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(12, "yes"),
        ],
    ),
    "yes-computed-item": (
        _matrix_job_workflow(("yes", "computed-item")),
        [
            _JOB_NAMES.format(["yes"], [True]),
            'policy.yml:8 [yes] python-version: python-version: ["${{ inputs.python }}"]',
            *_matrix_ref_findings(12, "yes"),
        ],
    ),
    "yes-computed-matrix": (
        _matrix_job_workflow(("yes", "computed-matrix")),
        [
            _JOB_NAMES.format(["yes"], [True]),
            *_matrix_ref_findings(11, "yes"),
        ],
    ),
    "yes-floor-trailing-pin": (
        _matrix_job_workflow(("yes", "floor"), suffix=" # tee x/.python-version"),
        [
            _JOB_NAMES.format(["yes"], [True]),
            "policy.yml:12 [yes] write .python-version: "
            "python-version: ${{ matrix.python-version }} # tee x/.python-version",
        ],
    ),
    "yes-floor-trailing-selector": (
        _matrix_job_workflow(
            ("yes", "floor"), setting="UV_PYTHON", suffix=" # --python 3.12"
        ),
        [
            _JOB_NAMES.format(["yes"], [True]),
            "policy.yml:10 [yes] --python: "
            "UV_PYTHON: ${{ matrix.python-version }} # --python 3.12",
        ],
    ),
    "yes-floor-keeps-independent-order-finding": (
        _matrix_job_workflow(("yes", "floor")).replace(
            "    steps:\n", "    steps:\n      - run: python -V\n", 1
        ),
        [
            _JOB_NAMES.format(["yes"], [True]),
            "policy.yml: [True] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "true-floor-vs-string-True-nonfloor": (
        _matrix_job_workflow(("true", "floor"), ('"True"', "nonfloor")),
        [
            _JOB_NAMES.format(["True", "true"], [True, "True"]),
            'policy.yml:17 [True] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "True"),
        ],
    ),
    "string-True-floor-vs-true-nonfloor": (
        _matrix_job_workflow(('"True"', "floor"), ("true", "nonfloor")),
        [
            _JOB_NAMES.format(["True", "true"], ["True", True]),
            'policy.yml:17 [true] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "true"),
        ],
    ),
    "yes-nonfloor-then-on-floor": (
        _matrix_job_workflow(("yes", "nonfloor"), ("on", "floor")),
        [
            _JOB_NAMES.format(["on", "yes"], [True]),
            'policy.yml:8 [yes] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(12, "yes"),
            *_matrix_ref_findings(21, "on"),
        ],
    ),
    "on-floor-then-yes-nonfloor": (
        _matrix_job_workflow(("on", "floor"), ("yes", "nonfloor")),
        [
            _JOB_NAMES.format(["on", "yes"], [True]),
            *_matrix_ref_findings(12, "on"),
            'policy.yml:17 [yes] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "yes"),
        ],
    ),
    "true-nonfloor-then-one-floor": (
        _matrix_job_workflow(("true", "nonfloor"), ("1", "floor")),
        [
            _JOB_NAMES.format(["1", "true"], [True]),
            'policy.yml:8 [true] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(12, "true"),
            *_matrix_ref_findings(21, "1"),
        ],
    ),
    "one-floor-then-true-nonfloor": (
        _matrix_job_workflow(("1", "floor"), ("true", "nonfloor")),
        [
            _JOB_NAMES.format(["1", "true"], [1]),
            *_matrix_ref_findings(12, "1"),
            'policy.yml:17 [true] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "true"),
        ],
    ),
    "quoted-yes-floor-then-yes-nonfloor": (
        _matrix_job_workflow(('"yes"', "floor"), ("yes", "nonfloor")),
        [
            _JOB_NAMES.format(["yes"], [True, "yes"]),
            *_matrix_ref_findings(12, "<workflow>"),
            'policy.yml:17 [yes] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(21, "yes"),
        ],
    ),
    "yes-nonfloor-then-quoted-yes-floor": (
        _matrix_job_workflow(("yes", "nonfloor"), ('"yes"', "floor")),
        [
            _JOB_NAMES.format(["yes"], [True, "yes"]),
            'policy.yml:8 [<workflow>] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(12, "<workflow>"),
            *_matrix_ref_findings(21, "yes"),
        ],
    ),
    "quoted-null-nonfloor-then-null-floor-uv": (
        _matrix_job_workflow(
            ('"null"', "nonfloor"), ("null", "floor"), setting="UV_PYTHON"
        ),
        [
            _JOB_NAMES.format(["null"], [None, "null"]),
            'policy.yml:8 [<workflow>] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(10, "<workflow>", setting="UV_PYTHON"),
            *_matrix_ref_findings(19, "null", setting="UV_PYTHON"),
        ],
    ),
    "null-floor-then-quoted-null-nonfloor-uv": (
        _matrix_job_workflow(
            ("null", "floor"), ('"null"', "nonfloor"), setting="UV_PYTHON"
        ),
        [
            _JOB_NAMES.format(["null"], [None, "null"]),
            *_matrix_ref_findings(10, "<workflow>", setting="UV_PYTHON"),
            'policy.yml:17 [null] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(19, "null", setting="UV_PYTHON"),
        ],
    ),
    "unowned-env-above-null-floor": (
        _matrix_job_workflow(
            ("null", "floor"),
            workflow_env=(
                "env:\n"
                "  UV_PYTHON: ${{ matrix.python-version }} # tee x/.python-version\n"
            ),
        ),
        [
            _JOB_NAMES.format(["null"], [None]),
            *_matrix_ref_findings(
                4,
                "<workflow>",
                setting="UV_PYTHON",
                suffix=" # tee x/.python-version",
            ),
            "policy.yml:4 [<workflow>] write .python-version: "
            "UV_PYTHON: ${{ matrix.python-version }} # tee x/.python-version",
        ],
    ),
    "nan-job-fails-closed": (
        _matrix_job_workflow((".nan", "floor")),
        [
            "policy.yml: job names from the text ['.nan'] differ from "
            "the parsed jobs [nan]",
            *_matrix_ref_findings(12, ".nan"),
        ],
    ),
    "merge-key-in-jobs-fails-closed": (
        _matrix_job_workflow(("yes", "floor"))
        + "  <<:\n    extra:\n      runs-on: ubuntu-latest\n"
        "      steps:\n        - run: echo ok\n",
        [
            _JOB_NAMES.format(["<<", "yes"], [True, "extra"]),
            *_matrix_ref_findings(12, "yes"),
        ],
    ),
    "duplicate-jobs-mapping-fails-closed": (
        "name: test\non: push\njobs:\n  first:\n    runs-on: ubuntu-latest\n"
        "    steps:\n      - run: echo ok\n"
        + _matrix_job_workflow(("build", "floor")).split("on: push\n", 1)[1],
        [
            _JOB_NAMES.format(["build", "first"], ["build"]),
            "policy.yml:8 duplicate top-level 'jobs' key (first declared on line 3)",
            *_matrix_ref_findings(17, "build"),
        ],
    ),
}


@pytest.mark.parametrize("case", sorted(MATRIX_JOB_OWNERSHIP_FINDINGS))
def test_matrix_job_ownership_findings(case):
    text, expected = MATRIX_JOB_OWNERSHIP_FINDINGS[case]
    assert _text_offenders({"policy.yml": text}) == expected


def test_duplicate_companion_job_cannot_extend_exemption():
    """Repeating a BELOW_FLOOR_ALLOWED job name neither extends the companion
    exemption nor grants matrix credit to the overwritten job."""
    text = (
        _matrix_job_workflow(("wheel", "floor"), suffix=" # --python 3.12")
        + "  wheel:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    )
    detail = "python-version: ${{ matrix.python-version }} # --python 3.12"
    assert _text_offenders({"baml-grammar-wheels.yml": text}) == [
        "baml-grammar-wheels.yml:13 duplicate job ID 'wheel' "
        "(first declared on line 4)",
        f"baml-grammar-wheels.yml:12 [<workflow>] computed or non-3.14 matrix "
        f"python-version: {detail}",
        f"baml-grammar-wheels.yml:12 [<workflow>] --python: {detail}",
        f"baml-grammar-wheels.yml:12 [<workflow>] python-version: {detail}",
    ]


def test_matrix_jobs_rejects_ambiguous_unsafe_and_non_block_nodes():
    """_matrix_jobs fails closed on flow, merge, duplicate-jobs, unsafe,
    non-scalar and non-reflexive keys without re-parsing."""
    flow_root = yaml.compose("{jobs: {build: {}}}")
    assert _matrix_jobs(flow_root, {"build": {}}) == {}
    flow_jobs = yaml.compose("jobs: {build: {}}")
    assert _matrix_jobs(flow_jobs, {"build": {}}) == {}
    merge_root = yaml.compose("<<: {x: 1}\njobs:\n  build: {}\n")
    assert _matrix_jobs(merge_root, {"build": {}}) == {}
    unsafe_key = yaml.compose("jobs:\n  !custom bad: {}\n  ok: {}\n")
    assert _matrix_jobs(unsafe_key, {"ok": {}}) == {"ok": {}}
    non_scalar = yaml.compose("jobs:\n  ? [a, b]\n  : {}\n  ok: {}\n")
    assert _matrix_jobs(non_scalar, {"ok": {}}) == {"ok": {}}
    nan_root = yaml.compose("jobs:\n  .nan: {}\n")
    assert _matrix_jobs(nan_root, {float("nan"): {}}) == {}


def test_matrix_job_lookup_cache_preserves_warm_and_changed_text(tmp_path, monkeypatch):
    """Matrix ownership changes keep one _job_spans call per uncached
    (workflow, text) and isolate callers from the cached tuple."""
    scanned = []
    job_spans = _job_spans

    def count_scan(text):
        scanned.append(text)
        return job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_scan)
    first, first_expected = MATRIX_JOB_OWNERSHIP_FINDINGS["yes-setup-floor"]
    second, second_expected = MATRIX_JOB_OWNERSHIP_FINDINGS[
        "quoted-yes-floor-then-yes-nonfloor"
    ]
    marker = f"# {tmp_path.name}\n"
    first_marked, second_marked = first + marker, second + marker
    _workflow_text_offenders.cache_clear()
    try:
        result = _text_offenders({"policy.yml": first_marked})
        assert result == first_expected
        result.append("poison")
        assert _text_offenders({"policy.yml": first_marked}) == first_expected
        assert _text_offenders({"policy.yml": second_marked}) == second_expected
        assert _text_offenders({"policy.yml": second_marked}) == second_expected
        assert _text_offenders({"policy.yml": first_marked}) == first_expected
        assert scanned == [first_marked, second_marked]
        info = _workflow_text_offenders.cache_info()
        assert (info.misses, info.hits) == (2, 3)
    finally:
        _workflow_text_offenders.cache_clear()


# Include-only matrix completeness controls (Consiliency/treesitter-chunker#963).
_MATRIX_PY = "${{ matrix.python-version }}"


def _inc_row(os_name: str, py: str | None = None, family: str | None = None) -> str:
    """Build one literal include row in os / platform-family / python-version order."""
    lines = [f"          - os: {os_name}\n"]
    if family is not None:
        lines.append(f"            platform-family: {family}\n")
    if py is not None:
        lines.append(f"            python-version: {py}\n")
    return "".join(lines)


def _matrix_inc(*rows: str, top: str = "") -> str:
    """Build a literal YAML matrix block from optional top-level lines and include rows."""
    return f"      matrix:\n{top}        include:\n" + "".join(rows)


def _policy_wf(
    matrix_body: str = "",
    *,
    job: str = "build",
    setup: str = _MATRIX_PY,
    env: str = "",
    steps: str = "",
    jobs: str = "",
) -> str:
    """Build a small literal workflow for include-only matrix checks."""
    env_block = f"    env:\n{env}" if env else ""
    if not matrix_body:
        strategy_block = ""
    elif matrix_body.startswith("    strategy:"):
        strategy_block = matrix_body
    else:
        strategy_block = f"    strategy:\n{matrix_body}"
    return (
        f"name: test\non: push\njobs:\n  {job}:\n    runs-on: ubuntu-latest\n"
        f"{env_block}{strategy_block}    steps:\n"
        "      - uses: actions/setup-python@v6\n"
        f"        with:\n          python-version: {setup}\n{steps}{jobs}"
    )


def _parsed_job(workflow_text: str, job_name: str = "build") -> tuple[dict, dict]:
    doc = yaml.safe_load(workflow_text)
    return {"policy.yml": doc}, doc["jobs"][job_name]


def _matrix_ref_hits(line: int, label: str = "python-version") -> list[str]:
    detail = f"{label}: {_MATRIX_PY}"
    return [
        f"policy.yml:{line} [build] computed or non-3.14 matrix python-version: {detail}",
        f"policy.yml:{line} [build] {label}: {detail}",
    ]


_LINUX_314 = _inc_row("ubuntu-latest", '"3.14"')
_LINUX_312 = _inc_row("ubuntu-latest", '"3.12"')
_MACOS_BARE = _inc_row("macos-latest")
_LINUX_FAM_314 = _inc_row("ubuntu-latest", '"3.14"', "linux")
_LINUX_FAM_312 = _inc_row("ubuntu-latest", '"3.12"', "linux")
_MACOS_FAM = _inc_row("macos-latest", family="macos")
_LINUX_RUNNER = "          - os: ubuntu-latest\n            runner: ubuntu-24.04\n"
_TARGET_ROWS = (
    "          - target: linux-x86_64\n            runner: ubuntu-24.04\n"
    "          - target: macos-arm64\n            runner: macos-15\n"
)
_PARTIAL_MATRIX = _matrix_inc(_LINUX_314, _MACOS_BARE)
_COMPLETE_MATRIX = _matrix_inc(_LINUX_314, _inc_row("macos-latest", '"3.14"'))
_BOTH_MISSING_MATRIX = _matrix_inc(_inc_row("ubuntu-latest"), _MACOS_BARE)
_PARTIAL_312_MATRIX = _matrix_inc(_LINUX_312, _MACOS_BARE)
_UV_ENV = f"      UV_PYTHON: {_MATRIX_PY}\n"
_UV_SYNC = "      - run: uv sync --locked\n"
_LATER_PY312 = (
    "  later:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo python3.12\n"
)
_CLEAN_AND_LATER = (
    "  clean:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo ok\n"
    f"{_LATER_PY312}"
)
_BUILD_JOB_ONLY = {("policy.yml", "build", None)}
_FALSEY_YAML = (
    ("false", "false"),
    ("null", "null"),
    ("zero", "0"),
    ("empty-str", '""'),
)


def test_include_only_matrix_issue_and_order_controls():
    """Standalone include rows require evidence in written order across parsed,
    inventory and text checks."""
    for matrix_body, expected_values, ref_line in (
        (_PARTIAL_MATRIX, ["3.14", "None"], 15),
        (_matrix_inc(_MACOS_BARE, _LINUX_314), ["None", "3.14"], 15),
        (_BOTH_MISSING_MATRIX, ["None", "None"], 14),
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == expected_values
        with pytest.raises(AssertionError) as failure:
            _assert_setup_python_versions_respect_floor(docs)
        assert "('policy.yml', 'build', 'None')" in str(failure.value)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _literal_matrix_versions(job) is None
        assert _text_offenders({"policy.yml": wf}) == _matrix_ref_hits(ref_line)

    # Complete 3.14 passes; 3.15 passes numeric floor yet fails exact-3.14 text;
    # explicit 3.13 reports the line-12 declaration hit then both reference hits at 16.
    complete_315 = _COMPLETE_MATRIX.replace('"3.14"', '"3.15"')
    explicit_313 = _matrix_inc(_LINUX_314, _inc_row("macos-latest", '"3.13"'))
    for matrix_body, values, fail_msg, uses, pairs, text in (
        (
            _COMPLETE_MATRIX,
            ["3.14", "3.14"],
            None,
            set(),
            [("3.14", None), ("3.14", None)],
            [],
        ),
        (
            complete_315,
            ["3.15", "3.15"],
            None,
            set(),
            [("3.15", None), ("3.15", None)],
            [
                'policy.yml:10 [build] python-version: python-version: "3.15"',
                'policy.yml:12 [build] python-version: python-version: "3.15"',
                *_matrix_ref_hits(16),
            ],
        ),
        (
            explicit_313,
            ["3.14", "3.13"],
            "('policy.yml', 'build', '3.13')",
            _BUILD_JOB_ONLY,
            [("3.14", None), ("3.13", None)],
            [
                'policy.yml:12 [build] python-version: python-version: "3.13"',
                *_matrix_ref_hits(16),
            ],
        ),
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == values
        if fail_msg is None:
            _assert_setup_python_versions_respect_floor(docs)
        else:
            with pytest.raises(AssertionError) as failure:
                _assert_setup_python_versions_respect_floor(docs)
            assert fail_msg in str(failure.value)
        assert _below_floor_uses(docs) == uses
        assert _literal_matrix_versions(job) == pairs
        assert _text_offenders({"policy.yml": wf}) == text


def test_include_only_matrix_gap_blank_and_noncanonical_key_controls():
    """Gaps, blank rows and noncanonical keys keep order, whole-job fallback and
    exact text boundaries."""
    gap_m = _matrix_inc(_LINUX_314, _MACOS_BARE, _inc_row("windows-latest", '"3.14"'))
    blank_m = _matrix_inc(_LINUX_314, "          - {}\n")
    mixed_m = _matrix_inc(_inc_row("ubuntu-latest", '"3.13"'), _MACOS_BARE)
    mixed_hits = [
        'policy.yml:10 [build] python-version: python-version: "3.13"',
        *_matrix_ref_hits(15),
    ]
    for matrix_body, values, expected_text in (
        (gap_m, ["3.14", "None", "3.14"], _matrix_ref_hits(17)),
        (blank_m, ["3.14", "None"], _matrix_ref_hits(15)),
        (mixed_m, ["3.13", "None"], mixed_hits),
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == values
        with pytest.raises(AssertionError):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _literal_matrix_versions(job) is None
        assert _text_offenders({"policy.yml": wf}) == expected_text

    # Noncanonical parsed key K='py': generic parsed resolution respects K, while
    # text scanning does not grant ${{ matrix.py }} a canonical exemption.
    py_linux = '          - os: ubuntu-latest\n            py: "3.14"\n            platform-family: linux\n'
    py_macos = '          - os: macos-latest\n            py: "3.14"\n            platform-family: macos\n'
    py_hit = ["policy.yml:18 [build] python-version: python-version: ${{ matrix.py }}"]
    for second_row, values, expect_fail, uses, expected_text in (
        (py_macos, ["3.14", "3.14"], False, set(), py_hit),
        (_MACOS_FAM, ["3.14", "None"], True, _BUILD_JOB_ONLY, None),
    ):
        wf = _policy_wf(_matrix_inc(py_linux, second_row), setup="${{ matrix.py }}")
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "py") == values
        if expect_fail:
            with pytest.raises(AssertionError):
                _assert_setup_python_versions_respect_floor(docs)
        else:
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == uses
        if expected_text is not None:
            assert _text_offenders({"policy.yml": wf}) == expected_text


def test_include_only_matrix_family_inventory_controls():
    """All-families standalone matrices report missing and bad sibling families,
    while unusable family metadata or noncanonical spellings fall back to job scope."""
    linux_fam = _inc_row("ubuntu-latest", family="linux")
    win_fam_313 = _inc_row("windows-latest", '"3.13"', "windows")
    for matrix_body, values, families in (
        (_matrix_inc(_LINUX_FAM_314, _MACOS_FAM), ["3.14", "None"], ("macos",)),
        (_matrix_inc(_MACOS_FAM, _LINUX_FAM_314), ["None", "3.14"], ("macos",)),
        (_matrix_inc(linux_fam, _MACOS_FAM), ["None", "None"], ("linux", "macos")),
        (
            _matrix_inc(_LINUX_FAM_314, _MACOS_FAM, win_fam_313),
            ["3.14", "None", "3.13"],
            ("macos", "windows"),
        ),
    ):
        docs, job = _parsed_job(_policy_wf(matrix_body))
        assert _matrix_values(job, "python-version") == values
        assert _below_floor_uses(docs) == {("policy.yml", "build", f) for f in families}
        assert _literal_matrix_versions(job) is None

    complete_fam = _policy_wf(
        _matrix_inc(_LINUX_FAM_314, _inc_row("macos-latest", '"3.14"', "macos"))
    )
    complete_docs, complete_job = _parsed_job(complete_fam)
    assert _below_floor_uses(complete_docs) == set()
    assert _literal_matrix_versions(complete_job) == [
        ("3.14", "linux"),
        ("3.14", "macos"),
    ]
    assert _text_offenders({"policy.yml": complete_fam}) == []

    # Unhashable or invalid family values, missing family on one row, or
    # non-exact expression spacing fall back safely to whole-job scope.
    bad_families = ("[macos]", "{os: macos}", "null", '""', "123")
    fallbacks = (
        _policy_wf(_matrix_inc(_LINUX_FAM_314, _MACOS_BARE)),
        *(
            _policy_wf(_matrix_inc(_LINUX_FAM_314, _inc_row("macos-latest", family=f)))
            for f in bad_families
        ),
        _policy_wf(
            _matrix_inc(_LINUX_FAM_314, _MACOS_FAM),
            setup="${{  matrix.python-version  }}",
        ),
    )
    for wf in fallbacks:
        docs, _ = _parsed_job(wf)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY


def test_include_only_matrix_text_uv_joint_pin_and_continuation():
    """Verify exact lines for UV_PYTHON-only, joint references, trailing pin
    writes on accepted and rejected references, and continuation to later jobs."""
    pin_ref = f"{_MATRIX_PY} # tee x/.python-version"
    later_hit = "policy.yml:26 [later] python3.N: - run: echo python3.12"
    uv_kw = {"env": _UV_ENV, "steps": _UV_SYNC, "jobs": _CLEAN_AND_LATER}
    cases = (
        (
            _policy_wf(_PARTIAL_MATRIX, setup="'3.14'", **uv_kw),
            [*_matrix_ref_hits(7, "UV_PYTHON"), later_hit],
        ),
        (
            _policy_wf(_PARTIAL_MATRIX, **uv_kw),
            [
                *_matrix_ref_hits(7, "UV_PYTHON"),
                *_matrix_ref_hits(17, "python-version"),
                later_hit,
            ],
        ),
        (
            _policy_wf(_COMPLETE_MATRIX, setup=pin_ref),
            [f"policy.yml:16 [build] write .python-version: python-version: {pin_ref}"],
        ),
        (
            _policy_wf(_PARTIAL_MATRIX, setup=pin_ref),
            [
                "policy.yml:15 [build] computed or non-3.14 matrix python-version: "
                f"python-version: {pin_ref}",
                f"policy.yml:15 [build] python-version: python-version: {pin_ref}",
                f"policy.yml:15 [build] write .python-version: python-version: {pin_ref}",
            ],
        ),
    )
    for wf, expected in cases:
        assert _text_offenders({"policy.yml": wf}) == expected


def test_include_only_matrix_uv_and_setup_routes_are_independent():
    """Exercise setup-python and UV_PYTHON routes separately with a real uv sync
    step; never rely on uv equality alone as proof of matrix completeness."""
    # 1) Partial setup + uv sync without UV_PYTHON cannot use the singleton-floor shortcut.
    # 2) Fixed 3.14 setup bypasses the uv comparison; inventory and text catch partial UV_PYTHON.
    for setup_val, env_val, expect_fail in (
        (_MATRIX_PY, "", True),
        ("'3.14'", _UV_ENV, False),
    ):
        wf = _policy_wf(_PARTIAL_MATRIX, setup=setup_val, env=env_val, steps=_UV_SYNC)
        docs, _ = _parsed_job(wf)
        if expect_fail:
            with pytest.raises(AssertionError):
                _assert_setup_python_versions_respect_floor(docs)
            with pytest.raises(AssertionError, match="without UV_PYTHON"):
                _assert_uv_jobs_pin_uv_python(docs)
        else:
            _assert_setup_python_versions_respect_floor(docs)
            _assert_uv_jobs_pin_uv_python(docs)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _text_offenders({"policy.yml": wf})

    # Matching expressions pass uv_python == value even when legs are missing;
    # setup, inventory and text must catch incompleteness independently.
    for matrix_body in (_PARTIAL_MATRIX, _BOTH_MISSING_MATRIX):
        wf = _policy_wf(matrix_body, env=_UV_ENV, steps=_UV_SYNC)
        docs, _ = _parsed_job(wf)
        _assert_uv_jobs_pin_uv_python(docs)
        with pytest.raises(AssertionError):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _text_offenders({"policy.yml": wf})

    # Companion literal 3.12 setup + partial 3.12 UV_PYTHON cannot pass singleton uv equality.
    comp_wf = _policy_wf(
        _PARTIAL_312_MATRIX, job="source", setup="'3.12'", env=_UV_ENV, steps=_UV_SYNC
    )
    with pytest.raises(AssertionError, match="without UV_PYTHON"):
        _assert_uv_jobs_pin_uv_python(
            {"baml-grammar-wheels.yml": yaml.safe_load(comp_wf)}
        )

    complete_uv = _policy_wf(_COMPLETE_MATRIX, steps=_UV_SYNC)
    complete_docs, _ = _parsed_job(complete_uv)
    _assert_setup_python_versions_respect_floor(complete_docs)
    _assert_uv_jobs_pin_uv_python(complete_docs)
    assert _below_floor_uses(complete_docs) == set()
    assert _text_offenders({"policy.yml": complete_uv}) == []


def test_matrix_axes_and_augmentation_positive_controls():
    """Valid ordinary axes preserve explicit coverage, global augmentation,
    metadata, empty include beside a valid axis, repeated top lists and
    unreferenced target-only matrices."""
    top_314 = '        python-version: ["3.14"]\n'
    target_top = top_314 + "        target: [linux-x86_64, macos-arm64]\n"
    os_axis = "        os: [ubuntu-latest, macos-latest]\n"
    macos_314 = _inc_row("macos-latest", '"3.14"')
    global_314 = '          - python-version: "3.14"\n'
    one = (["3.14"], [("3.14", None)])
    two = (["3.14", "3.14"], [("3.14", None), ("3.14", None)])
    block_two = '      matrix:\n        python-version:\n          - "3.14"\n          - "3.14"\n'
    inline_two = '      matrix:\n        python-version: ["3.14", "3.14"]\n'
    for matrix_body, values, pairs in (
        (block_two, *two),
        (inline_two, *two),
        (_matrix_inc(_LINUX_RUNNER, top=top_314), *one),
        (_matrix_inc(_TARGET_ROWS, top=target_top), *one),
        (f"      matrix:\n{top_314}        include: []\n", *one),
        (_matrix_inc(_LINUX_314, macos_314, _LINUX_RUNNER, top=os_axis), *two),
        (_matrix_inc(global_314, _LINUX_RUNNER, top=os_axis), *one),
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == values
        _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == set()
        assert _literal_matrix_versions(job) == pairs
        assert _text_offenders({"policy.yml": wf}) == []

    unreferenced = _policy_wf(_matrix_inc(_TARGET_ROWS), setup="'3.14'")
    unref_docs, _ = _parsed_job(unreferenced)
    _assert_setup_python_versions_respect_floor(unref_docs)
    assert _below_floor_uses(unref_docs) == set()
    assert _text_offenders({"policy.yml": unreferenced}) == []


def test_matrix_overrides_exclude_and_zero_evidence_negative_controls():
    """Explicit overrides, bad top values, exclude-only controls and empty
    matrices fail with the intended inventory and text diagnostics."""
    # 1) Valid top 3.14 + bad override 3.13 beside an omitting metadata row (only bad override reported).
    # 2) Bad top 3.13 + good override 3.14 reports whole-job inventory and fails.
    # 3) Exclude is a control key: it cannot turn a partial include into augmentation.
    bad_override = _matrix_inc(
        "          - target: linux\n            platform-family: linux\n",
        '          - target: macos\n            platform-family: macos\n            python-version: "3.13"\n',
        top='        python-version: ["3.14"]\n        target: [linux, macos]\n',
    )
    bad_top = _matrix_inc(_LINUX_FAM_314, top='        python-version: ["3.13"]\n')
    os_axis = "        os: [ubuntu-latest, macos-latest]\n"
    exclude_partial = _matrix_inc(
        _LINUX_314, _MACOS_BARE, top="        exclude:\n          - os: macos-latest\n"
    )
    ubuntu_only = _matrix_inc(_LINUX_314, _LINUX_RUNNER, top=os_axis)
    ubuntu_only_rev = _matrix_inc(_LINUX_RUNNER, _LINUX_314, top=os_axis)
    unversioned_axis = _matrix_inc(_LINUX_RUNNER, top="        os: [ubuntu-latest]\n")
    for matrix_body, values, family, pairs in (
        (bad_override, ["3.14", "3.13"], "macos", [("3.14", None), ("3.13", "macos")]),
        (bad_top, ["3.13", "3.14"], None, [("3.13", None), ("3.14", "linux")]),
        (exclude_partial, ["3.14", "None"], None, None),
        (ubuntu_only, ["3.14", "None"], None, None),
        (ubuntu_only_rev, ["3.14", "None"], None, None),
        (unversioned_axis, ["None"], None, None),
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == values
        with pytest.raises(AssertionError):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == {("policy.yml", "build", family)}
        if pairs is None:
            assert _literal_matrix_versions(job) is None
        else:
            assert _literal_matrix_versions(job) == pairs
        assert _text_offenders({"policy.yml": wf})

    # Zero-evidence matrices fail setup with 'has no values' and text without credit.
    for matrix_body in (
        "",
        "      matrix: {}\n",
        "      matrix:\n        include: []\n",
        '      matrix:\n        exclude:\n          - python-version: "3.14"\n',
    ):
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == []
        with pytest.raises(AssertionError, match="has no values"):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == set()
        assert _literal_matrix_versions(job) is None
        assert _text_offenders({"policy.yml": wf})


_MALFORMED_MATRIX_CASES = {
    "empty-top-with-include": (
        _matrix_inc(_LINUX_314, top="        python-version: []\n"),
        "empty matrix python-version",
    ),
    "null-strategy": ("    strategy: null\n", "computed matrix strategy"),
    "null-top-key": (
        _matrix_inc(_LINUX_314, top="        python-version: null\n"),
        "computed matrix python-version",
    ),
    "non-mapping-member": (
        _matrix_inc(_LINUX_314, '          - "3.14"\n'),
        "computed matrix include",
    ),
    "dummy-empty-axis": (
        _matrix_inc(_LINUX_314, _MACOS_BARE, top="        dummy: []\n"),
        "empty matrix dummy",
    ),
    "dummy-expr-axis": (
        _matrix_inc(_LINUX_314, top="        dummy: ${{ fromJSON(vars.OS) }}\n"),
        "computed matrix dummy",
    ),
    **{
        f"{k}-matrix": (f"      matrix: {v}\n", "computed matrix is not allowed")
        for k, v in (*_FALSEY_YAML, ("expr", "${{ fromJSON(vars.M) }}"))
    },
    **{
        f"{k}-top-key": (
            f"      matrix:\n        python-version: {v}\n",
            "computed matrix python-version",
        )
        for k, v in (
            ("false", "false"),
            ("mapping", "{v: '3.14'}"),
            ("expr", "${{ fromJSON(vars.PY) }}"),
        )
    },
    **{
        f"{k}-include": (
            f"      matrix:\n        include: {v}\n",
            "computed matrix include",
        )
        for k, v in (
            *_FALSEY_YAML,
            ("mapping", "{os: ubuntu-latest}"),
            ("expr", "${{ fromJSON(vars.INC) }}"),
        )
    },
    **{
        f"dummy-{k}-axis": (
            _matrix_inc(_LINUX_314, _MACOS_BARE, top=f"        dummy: {v}\n"),
            "computed matrix dummy",
        )
        for k, v in (*_FALSEY_YAML, ("mapping", "{a: 1}"))
    },
}


@pytest.mark.parametrize("case", sorted(_MALFORMED_MATRIX_CASES))
def test_matrix_malformed_shapes_reject_without_text_traceback(case):
    """Malformed/empty matrix structures raise in parsed checks with a useful
    cause and return None without tracebacks in text scanning while continuing."""
    matrix_body, expected_cause = _MALFORMED_MATRIX_CASES[case]
    wf = _policy_wf(matrix_body, jobs=_LATER_PY312)
    docs, job = _parsed_job(wf)
    with pytest.raises(AssertionError, match=expected_cause):
        _matrix_values(job, "python-version")
    with pytest.raises(AssertionError, match=expected_cause):
        _assert_setup_python_versions_respect_floor(docs)
    with pytest.raises(AssertionError, match=expected_cause):
        _below_floor_uses(docs)
    assert _literal_matrix_versions(job) is None
    findings = _text_offenders({"policy.yml": wf})
    assert any("computed or non-3.14 matrix python-version" in f for f in findings)
    assert any("[later] python3.N:" in f for f in findings)


@pytest.mark.parametrize(
    ("raw_value", "is_computed"),
    [
        ("null", False),
        ("false", False),
        ("0", False),
        ('""', False),
        ('["3.14"]', False),
        ('{v: "3.14"}', False),
        ("${{ vars.PY }}", True),
    ],
)
def test_matrix_present_invalid_values_fail_parsed_and_text(raw_value, is_computed):
    """Present null, false, zero, empty string, list, mapping and computed
    values beside a valid row fail parsed, inventory and text checks."""
    wf = _policy_wf(_matrix_inc(_LINUX_314, _inc_row("macos-latest", raw_value)))
    docs, job = _parsed_job(wf)
    values = _matrix_values(job, "python-version")
    assert len(values) == 2
    assert values[0] == "3.14"
    with pytest.raises(AssertionError):
        _assert_setup_python_versions_respect_floor(docs)
    assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
    pairs = _literal_matrix_versions(job)
    if is_computed:
        assert pairs is None
    else:
        assert pairs is not None
        assert not all(version == PRIMARY_PYTHON for version, _ in pairs)
    findings = _text_offenders({"policy.yml": wf})
    assert any("computed or non-3.14 matrix python-version" in f for f in findings)


def test_include_only_matrix_companion_positive_and_negative_controls():
    """Companion exempt jobs pass for literal or complete 3.12 matrices and still
    fail parsed setup on incomplete 3.12 matrices; non-exempt jobs cannot borrow."""
    complete_312 = _matrix_inc(
        _LINUX_FAM_312, _inc_row("macos-latest", '"3.12"', "macos")
    )
    partial_312_rev = _matrix_inc(_MACOS_BARE, _LINUX_312)
    partial_312_fam = _matrix_inc(_LINUX_FAM_312, _MACOS_FAM)
    companion_cases = (
        ("", "'3.12'", False, (None,)),
        (complete_312, _MATRIX_PY, False, ("linux", "macos")),
        (_PARTIAL_312_MATRIX, _MATRIX_PY, True, (None,)),
        (partial_312_rev, _MATRIX_PY, True, (None,)),
        (partial_312_fam, _MATRIX_PY, True, ("linux", "macos")),
    )
    for job_name in ("source", "wheel"):
        for matrix_body, setup_val, expect_none, families in companion_cases:
            wf = _policy_wf(matrix_body, job=job_name, setup=setup_val)
            docs = {"baml-grammar-wheels.yml": yaml.safe_load(wf)}
            if expect_none:
                with pytest.raises(AssertionError) as failure:
                    _assert_setup_python_versions_respect_floor(docs)
                assert "'None'" in str(failure.value)
            else:
                _assert_setup_python_versions_respect_floor(docs)
            assert _below_floor_uses(docs) == {
                ("baml-grammar-wheels.yml", job_name, f) for f in families
            }
            assert _text_offenders({"baml-grammar-wheels.yml": wf}) == []

    # Negative exemption controls: test-wheel in baml-grammar-wheels.yml and
    # source/wheel under policy.yml cannot borrow companion exemptions.
    for workflow_name, job_name in (
        ("baml-grammar-wheels.yml", "test-wheel"),
        ("policy.yml", "source"),
        ("policy.yml", "wheel"),
    ):
        wf = _policy_wf(complete_312, job=job_name)
        docs = {workflow_name: yaml.safe_load(wf)}
        with pytest.raises(AssertionError):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == {
            (workflow_name, job_name, "linux"),
            (workflow_name, job_name, "macos"),
        }
        assert _text_offenders({workflow_name: wf})


def test_include_only_matrix_cache_preserves_counts_and_isolation(
    tmp_path, monkeypatch
):
    """Include-only matrix checks keep one _job_spans call per uncached
    (workflow, text) and isolate callers from the cached tuple."""
    scanned = []
    job_spans = _job_spans

    def count_scan(text):
        scanned.append(text)
        return job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_scan)
    marker = f"# {tmp_path.name}\n"
    partial_marked = _policy_wf(_PARTIAL_MATRIX) + marker
    complete_marked = _policy_wf(_COMPLETE_MATRIX) + marker
    expected_partial = _matrix_ref_hits(15)
    _workflow_text_offenders.cache_clear()
    try:
        first = _text_offenders({"policy.yml": partial_marked})
        assert first == expected_partial
        first.clear()
        assert _text_offenders({"policy.yml": partial_marked}) == expected_partial
        assert _text_offenders({"policy.yml": complete_marked}) == []
        assert _text_offenders({"other.yml": partial_marked}) == [
            line.replace("policy.yml:", "other.yml:", 1) for line in expected_partial
        ]
        assert _text_offenders({"policy.yml": partial_marked}) == expected_partial
        assert scanned == [partial_marked, complete_marked, partial_marked]
        info = _workflow_text_offenders.cache_info()
        assert (info.misses, info.hits) == (3, 2)
    finally:
        _workflow_text_offenders.cache_clear()


# Duplicate string job ID controls (Consiliency/treesitter-chunker#964).
def _dup_job(
    key: str,
    run: str = "echo ok",
    *,
    runner: str = "ubuntu-latest",
    extra: str = "",
) -> str:
    return (
        f"  {key}:\n"
        f"    runs-on: {runner}\n"
        f"{extra}"
        f"    steps:\n"
        f"      - run: {run}\n"
    )


def _dup_wf(*jobs: str, header: str = "name: test\non: push\n") -> str:
    return f"{header}jobs:\n" + "".join(jobs)


def _dup_msg(line: int, key: str, first: int, workflow: str = "policy.yml") -> str:
    return (
        f"{workflow}:{line} duplicate job ID {key!r} (first declared on line {first})"
    )


def _dup_root_msg(line: int, first: int, workflow: str = "policy.yml") -> str:
    return (
        f"{workflow}:{line} duplicate top-level 'jobs' key "
        f"(first declared on line {first})"
    )


DUPLICATE_JOB_ID_CASES = {
    "issue-order": (
        _dup_wf(_dup_job("build", "python -V"), _dup_job("build", "echo ok")),
        [_dup_msg(8, "build", 4)],
    ),
    "reverse-order": (
        _dup_wf(_dup_job("build", "echo ok"), _dup_job("build", "python -V")),
        [
            _dup_msg(8, "build", 4),
            "policy.yml: [build] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "renamed-second": (
        _dup_wf(_dup_job("build", "python -V"), _dup_job("build2", "echo ok")),
        [
            "policy.yml: [build] step 1 names a Python command before a "
            "qualifying setup-python step"
        ],
    ),
    "single-clean": (_dup_wf(_dup_job("build")), []),
    "distinct-clean": (_dup_wf(_dup_job("build"), _dup_job("check")), []),
    "identical-clean-duplicate": (
        _dup_wf(_dup_job("build"), _dup_job("build")),
        [_dup_msg(8, "build", 4)],
    ),
    "quoted-build": (
        _dup_wf(_dup_job('"build"'), _dup_job('"build"')),
        [_dup_msg(8, "build", 4)],
    ),
    "mixed-bare-and-single-quoted": (
        _dup_wf(_dup_job("build"), _dup_job("'build'")),
        [_dup_msg(8, "build", 4)],
    ),
    "escaped-unicode-equivalent": (
        _dup_wf(_dup_job("build"), _dup_job(r'"bu\u0069ld"')),
        [_dup_msg(8, "build", 4)],
    ),
    "quoted-yes-twice": (
        _dup_wf(_dup_job('"yes"'), _dup_job("'yes'")),
        [_dup_msg(8, "yes", 4)],
    ),
    "explicit-str-tag-true": (
        _dup_wf(_dup_job("!!str true"), _dup_job('"true"')),
        [_dup_msg(8, "true", 4)],
    ),
    "explicit-str-tag-null": (
        _dup_wf(_dup_job("!!str null"), _dup_job("'null'")),
        [_dup_msg(8, "null", 4)],
    ),
    "embedded-newline-repr": (
        _dup_wf(_dup_job(r'"a\nb"'), _dup_job(r'"a\nb"')),
        [_dup_msg(8, "a\nb", 4)],
    ),
    "case-sensitive-distinct": (_dup_wf(_dup_job("Build"), _dup_job("build")), []),
    "case-sensitive-beside-triples": (
        _dup_wf(
            _dup_job("build"),
            _dup_job("Build"),
            _dup_job("'build'"),
            _dup_job("build"),
        ),
        [_dup_msg(12, "build", 4), _dup_msg(16, "build", 4)],
    ),
    "interleaved-triples": (
        _dup_wf(
            _dup_job("build"),
            _dup_job("z"),
            _dup_job("'z'"),
            _dup_job(r'"bu\u0069ld"'),
            _dup_job("!!str build"),
        ),
        [
            _dup_msg(12, "z", 8),
            _dup_msg(16, "build", 4),
            _dup_msg(20, "build", 4),
        ],
    ),
    "flow-jobs-same-line": (
        "name: test\non: push\njobs: {build: {steps: []}, 'build': {steps: []}}\n",
        [
            _dup_msg(3, "build", 3),
            "policy.yml: the workflow root and jobs: must be block-style mappings, "
            "one job key per line",
        ],
    ),
    "nested-duplicate-keys-ignored": (
        _dup_wf(_dup_job("build", extra="    env:\n      A: ok\n      A: ok\n")),
        [],
    ),
    "distinct-top-level-jobs-sections": (
        _dup_wf(_dup_job("build")) + "jobs:\n" + _dup_job("build"),
        [_dup_root_msg(8, 3)],
    ),
    "root-jobs-leading-empty-section": (
        _dup_wf() + "jobs:\n" + _dup_job("build"),
        [_dup_root_msg(4, 3)],
    ),
    "root-jobs-disjoint-ids": (
        _dup_wf(_dup_job("first")) + "jobs:\n" + _dup_job("second"),
        [
            _JOB_NAMES.format(["first", "second"], ["second"]),
            _dup_root_msg(8, 3),
        ],
    ),
    "root-jobs-hidden-command": (
        _dup_wf(_dup_job("build", "python -V")) + "jobs:\n" + _dup_job("build"),
        [_dup_root_msg(8, 3)],
    ),
    "root-jobs-reverse-order": (
        _dup_wf(_dup_job("build")) + "jobs:\n" + _dup_job("build", "python -V"),
        [
            _dup_root_msg(8, 3),
            "policy.yml: [build] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "root-jobs-both-mappings-duplicate-ids": (
        _dup_wf(_dup_job("build"), _dup_job("build"))
        + "jobs:\n"
        + _dup_job("build")
        + _dup_job("build"),
        [
            _dup_msg(8, "build", 4),
            _dup_root_msg(12, 3),
            _dup_msg(17, "build", 13),
        ],
    ),
    "root-jobs-triple": (
        _dup_wf(_dup_job("build", "python -V"))
        + "jobs:\n"
        + _dup_job("build")
        + "jobs:\n"
        + _dup_job("build"),
        [_dup_root_msg(8, 3), _dup_root_msg(13, 3)],
    ),
    "root-jobs-mixed-spellings": (
        "name: test\non: push\n"
        '"jobs":\n'
        + _dup_job("build", "python -V")
        + r'"jo\u0062s":'
        + "\n"
        + _dup_job("build")
        + "!!str jobs:\n"
        + _dup_job("build")
        + "!!value jobs:\n"
        + _dup_job("build")
        + '!!value "jobs":\n'
        + _dup_job("build"),
        [
            _dup_root_msg(8, 3),
            _dup_root_msg(13, 3),
            _dup_root_msg(18, 3),
            _dup_root_msg(23, 3),
        ],
    ),
    "root-jobs-value-tag-hidden-command": (
        _dup_wf(_dup_job("build", "python -V")) + "!!value jobs:\n" + _dup_job("build"),
        [_dup_root_msg(8, 3)],
    ),
    "root-jobs-value-tag-reverse-order": (
        _dup_wf(_dup_job("build")) + "!!value jobs:\n" + _dup_job("build", "python -V"),
        [
            _dup_root_msg(8, 3),
            "policy.yml: [build] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "value-bare-and-quoted-equals": (
        _dup_wf(_dup_job("=", "python -V"), _dup_job('"="', "echo ok")),
        [_dup_msg(8, "=", 4)],
    ),
    "value-quoted-and-bare-equals-reverse": (
        _dup_wf(_dup_job('"="', "echo ok"), _dup_job("=", "python -V")),
        [
            _dup_msg(8, "=", 4),
            "policy.yml: [=] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "value-bare-equals-twice": (
        _dup_wf(_dup_job("=", "python -V"), _dup_job("=", "echo ok")),
        [_dup_msg(8, "=", 4)],
    ),
    "value-explicit-build-issue-order": (
        _dup_wf(_dup_job("!!value build", "python -V"), _dup_job("build", "echo ok")),
        [_dup_msg(8, "build", 4)],
    ),
    "value-explicit-build-reverse-order": (
        _dup_wf(_dup_job("!!value build", "echo ok"), _dup_job("build", "python -V")),
        [
            _dup_msg(8, "build", 4),
            "policy.yml: [build] step 1 names a Python command before a "
            "qualifying setup-python step",
        ],
    ),
    "value-build-then-explicit-value-build": (
        _dup_wf(_dup_job("build", "python -V"), _dup_job("!!value build", "echo ok")),
        [_dup_msg(8, "build", 4)],
    ),
    "value-bare-yes-and-value-yes-mismatch-only": (
        _dup_wf(_dup_job("yes"), _dup_job("!!value yes")),
        [_JOB_NAMES.format(["yes"], [True, "yes"])],
    ),
    "value-yes-and-bare-yes-mismatch-only": (
        _dup_wf(_dup_job("!!value yes"), _dup_job("yes")),
        [_JOB_NAMES.format(["yes"], [True, "yes"])],
    ),
    "value-yes-and-quoted-yes-duplicate": (
        _dup_wf(_dup_job("!!value yes", "python -V"), _dup_job('"yes"', "echo ok")),
        [_dup_msg(8, "yes", 4)],
    ),
    "quoted-merge-literal-duplicate": (
        _dup_wf(_dup_job('"<<"', "python -V"), _dup_job("'<<'", "echo ok")),
        [_dup_msg(8, "<<", 4)],
    ),
    "merge-operator-inline-excluded": (
        "name: test\non: push\njobs:\n"
        "  <<:\n"
        "    build:\n"
        "      runs-on: ubuntu-latest\n"
        "      steps:\n"
        "        - run: echo ok\n" + _dup_job("build"),
        [_JOB_NAMES.format(["<<", "build"], ["build"])],
    ),
    "merge-operator-and-quoted-merge-literal": (
        "name: test\non: push\njobs:\n"
        "  <<:\n"
        "    extra:\n"
        "      runs-on: ubuntu-latest\n"
        "      steps:\n"
        "        - run: echo ok\n" + _dup_job('"<<"'),
        [_JOB_NAMES.format(["<<"], ["<<", "extra"])],
    ),
    "merge-operator-root-excluded": (
        "name: test\non: push\n"
        "<<:\n"
        "  jobs:\n"
        "    first:\n"
        "      runs-on: ubuntu-latest\n"
        "      steps:\n"
        "        - run: echo ok\n"
        "jobs:\n" + _dup_job("build"),
        [],
    ),
    "typed-yes-and-quoted-yes": (
        _dup_wf(_dup_job("yes"), _dup_job('"yes"')),
        [_JOB_NAMES.format(["yes"], [True, "yes"])],
    ),
    "typed-quoted-yes-and-yes": (
        _dup_wf(_dup_job('"yes"'), _dup_job("yes")),
        [_JOB_NAMES.format(["yes"], [True, "yes"])],
    ),
    "typed-yes-and-on": (
        _dup_wf(_dup_job("yes"), _dup_job("on")),
        [_JOB_NAMES.format(["on", "yes"], [True])],
    ),
    "typed-true-and-one": (
        _dup_wf(_dup_job("true"), _dup_job("1")),
        [_JOB_NAMES.format(["1", "true"], [True])],
    ),
    "typed-zero-and-false": (
        _dup_wf(_dup_job("0"), _dup_job("false")),
        [_JOB_NAMES.format(["0", "false"], [0])],
    ),
    "typed-null-and-quoted-null": (
        _dup_wf(_dup_job("null"), _dup_job('"null"')),
        [_JOB_NAMES.format(["null"], [None, "null"])],
    ),
    "typed-yes-and-quoted-True": (
        _dup_wf(_dup_job("yes"), _dup_job('"True"')),
        [_JOB_NAMES.format(["True", "yes"], [True, "True"])],
    ),
    "typed-plus-string-duplicate-keeps-order": (
        _dup_wf(_dup_job("build"), _dup_job("yes"), _dup_job("'build'")),
        [
            _JOB_NAMES.format(["build", "yes"], [True, "build"]),
            _dup_msg(12, "build", 4),
        ],
    ),
}


@pytest.mark.parametrize("case", sorted(DUPLICATE_JOB_ID_CASES))
def test_duplicate_job_id_exact_findings(case):
    """Exact duplicate-job-ID findings across orders, spellings, types, flow
    mappings, interleaving, nested keys and distinct jobs sections."""
    text, expected = DUPLICATE_JOB_ID_CASES[case]
    assert _text_offenders({"policy.yml": text}) == expected
    assert _text_offenders({"policy.yml": text.replace("\n", "\r\n")}) == expected


def test_duplicate_job_id_surviving_body_swap_and_parsed_checks():
    """Swapping repeated job bodies always reports the structural duplicate in
    text scanning while parsed checks follow the surviving last-loaded body."""
    good_body = (
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        "          python-version: '3.14'\n"
        "      - run: python -V\n"
    )
    bad_body = (
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - uses: actions/setup-python@v5\n"
        "        with:\n"
        "          python-version: '3.13'\n"
        "      - run: python -V\n"
    )
    bad_then_good = _dup_wf(bad_body, good_body)
    good_then_bad = _dup_wf(good_body, bad_body)

    assert _text_offenders({"policy.yml": bad_then_good}) == [
        _dup_msg(11, "build", 4),
        "policy.yml:9 [<workflow>] python-version: python-version: '3.13'",
    ]
    assert _text_offenders({"policy.yml": good_then_bad}) == [
        _dup_msg(11, "build", 4),
        "policy.yml:16 [build] python-version: python-version: '3.13'",
    ]

    doc_good = {"policy.yml": yaml.safe_load(bad_then_good)}
    _assert_setup_python_versions_respect_floor(doc_good)
    assert _below_floor_uses(doc_good) == set()

    doc_bad = {"policy.yml": yaml.safe_load(good_then_bad)}
    with pytest.raises(AssertionError, match=r"policy\.yml.*build.*3\.13"):
        _assert_setup_python_versions_respect_floor(doc_bad)
    assert _below_floor_uses(doc_bad) == {("policy.yml", "build", None)}


def test_duplicate_job_id_continued_findings_phase_order_and_multi_file():
    """Duplicate job IDs do not abort later phases or later files, and separate
    files may reuse the same job ID cleanly."""
    clean = _dup_wf(_dup_job("build"))
    assert _text_offenders({"first.yml": clean, "second.yml": clean}) == []

    mid_job = (
        "  mid:\n"
        "    runs-on: ubuntu-latest\n"
        "    container: ubuntu:latest\n"
        "    steps:\n"
        "      - uses: actions/setup-python@v5\n"
        "        with: ${{ inputs.setup }}\n"
        "      - run: uv sync\n"
        "      - run: python -V\n"
        "      - run: echo --python 3.12 # tee x/.python-version\n"
    )
    combined = _dup_wf(
        _dup_job("yes"),
        _dup_job("build"),
        mid_job,
        _dup_job("'build'"),
    )
    other = _dup_wf(_dup_job("solo", "python -V"))

    assert _text_offenders({"policy.yml": combined, "other.yml": other}) == [
        _JOB_NAMES.format(["build", "mid", "yes"], [True, "build", "mid"]),
        _dup_msg(21, "build", 8),
        "policy.yml: [mid] step 1 gives setup-python a computed with:, "
        "whose inputs this scan cannot see",
        "policy.yml: [mid] step 2 runs uv without setup-python or UV_PYTHON "
        "in its workflow, job or step env, so it would fall back to the "
        ".python-version pin",
        "policy.yml: [mid] step 3 names a Python command before a "
        "qualifying setup-python step",
        "policy.yml: [mid] container: runs a container image, whose "
        "interpreter this scan cannot see",
        "policy.yml:20 [mid] --python: "
        "- run: echo --python 3.12 # tee x/.python-version",
        "policy.yml:20 [mid] write .python-version: "
        "- run: echo --python 3.12 # tee x/.python-version",
        "other.yml: [solo] step 1 names a Python command before a "
        "qualifying setup-python step",
    ]

    # Repeated top-level jobs: keys preserve mismatch-first, source-ordered
    # structural notices, surviving job findings and independent other files.
    two_roots = (
        _dup_wf(_dup_job("first"), _dup_job("first"))
        + "jobs:\n"
        + _dup_job("build")
        + _dup_job("build", "python -V")
    )
    assert _text_offenders({"policy.yml": two_roots, "other.yml": other}) == [
        _JOB_NAMES.format(["build", "first"], ["build"]),
        _dup_msg(8, "first", 4),
        _dup_root_msg(12, 3),
        _dup_msg(17, "build", 13),
        "policy.yml: [build] step 1 names a Python command before a "
        "qualifying setup-python step",
        "other.yml: [solo] step 1 names a Python command before a "
        "qualifying setup-python step",
    ]


def test_duplicate_job_id_matrix_ambiguity_and_unique_sibling():
    """Duplicate string job IDs never earn matrix credit for either occurrence,
    while a unique sibling keeps credit and a single null job proves only its
    own reference."""
    for setting in ("python-version", "UV_PYTHON"):
        ref_offset = 6 if setting == "UV_PYTHON" else 8
        both_good = _matrix_job_workflow(
            ("build", "floor"),
            ("'build'", "floor"),
            ("good", "floor"),
            setting=setting,
        )
        assert _text_offenders({"policy.yml": both_good}) == [
            _dup_msg(13, "build", 4),
            *_matrix_ref_findings(4 + ref_offset, "<workflow>", setting=setting),
            *_matrix_ref_findings(13 + ref_offset, "build", setting=setting),
        ]

        good_then_bad = _matrix_job_workflow(
            ("build", "floor"),
            ("build", "nonfloor"),
            ("good", "floor"),
            setting=setting,
            suffix=" # tee x/.python-version",
        )
        assert _text_offenders({"policy.yml": good_then_bad}) == [
            _dup_msg(13, "build", 4),
            *_matrix_ref_findings(
                4 + ref_offset,
                "<workflow>",
                setting=setting,
                suffix=" # tee x/.python-version",
            ),
            f"policy.yml:{4 + ref_offset} [<workflow>] write .python-version: "
            f"{setting}: ${{{{ matrix.python-version }}}} # tee x/.python-version",
            'policy.yml:17 [build] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(
                13 + ref_offset,
                "build",
                setting=setting,
                suffix=" # tee x/.python-version",
            ),
            f"policy.yml:{13 + ref_offset} [build] write .python-version: "
            f"{setting}: ${{{{ matrix.python-version }}}} # tee x/.python-version",
            f"policy.yml:{22 + ref_offset} [good] write .python-version: "
            f"{setting}: ${{{{ matrix.python-version }}}} # tee x/.python-version",
        ]

        bad_then_good = _matrix_job_workflow(
            ("build", "nonfloor"),
            ("build", "floor"),
            ("good", "floor"),
            setting=setting,
        )
        assert _text_offenders({"policy.yml": bad_then_good}) == [
            _dup_msg(13, "build", 4),
            'policy.yml:8 [<workflow>] python-version: python-version: ["3.13"]',
            *_matrix_ref_findings(4 + ref_offset, "<workflow>", setting=setting),
            *_matrix_ref_findings(13 + ref_offset, "build", setting=setting),
        ]

    # A single converted null job proves only its own reference; an unowned
    # workflow-level reference never borrows it, and no duplicate is reported.
    null_unowned = _matrix_job_workflow(
        ("null", "floor"),
        workflow_env="env:\n  UV_PYTHON: ${{ matrix.python-version }}\n",
    )
    assert _text_offenders({"policy.yml": null_unowned}) == [
        _JOB_NAMES.format(["null"], [None]),
        *_matrix_ref_findings(4, "<workflow>", setting="UV_PYTHON"),
    ]


def test_duplicate_job_id_companion_scope_and_negative_controls():
    """Companion duplicates always report duplication, keep overwritten
    physical selectors unexempted at workflow scope while preserving decoded
    companion runs and surviving exemptions, and never exempt other jobs or
    workflows."""
    for companion in ("source", "wheel"):
        # Overwritten physical comment reports at workflow scope; surviving
        # body keeps exempt span and container exemption, but keeps computed
        # setup, uv and early-command findings.
        phys_wf = _dup_wf(
            _dup_job(companion, "echo ok", runner="ubuntu-latest # --python 3.12"),
            (
                f"  {companion}:\n"
                "    runs-on: ubuntu-latest # --python 3.12\n"
                "    container: ubuntu:latest\n"
                "    steps:\n"
                "      - uses: actions/setup-python@v5\n"
                "        with: ${{ inputs.setup }}\n"
                "      - run: uv sync\n"
                "      - run: python -V\n"
            ),
        )
        assert _text_offenders({"baml-grammar-wheels.yml": phys_wf}) == [
            _dup_msg(8, companion, 4, workflow="baml-grammar-wheels.yml"),
            f"baml-grammar-wheels.yml: [{companion}] step 1 gives setup-python "
            "a computed with:, whose inputs this scan cannot see",
            f"baml-grammar-wheels.yml: [{companion}] step 2 runs uv without "
            "setup-python or UV_PYTHON in its workflow, job or step env, "
            "so it would fall back to the .python-version pin",
            f"baml-grammar-wheels.yml: [{companion}] step 3 names a Python "
            "command before a qualifying setup-python step",
            "baml-grammar-wheels.yml:5 [<workflow>] --python: "
            "runs-on: ubuntu-latest # --python 3.12",
        ]

        # Separate decoded-run control: decoded run in overwritten companion
        # body stays exempt by written name, while policy.yml reports it.
        decoded_wf = _dup_wf(
            _dup_job(companion, "echo --python 3.12"),
            _dup_job(companion, "echo ok"),
        )
        assert _text_offenders({"baml-grammar-wheels.yml": decoded_wf}) == [
            _dup_msg(8, companion, 4, workflow="baml-grammar-wheels.yml"),
        ]
        assert _text_offenders({"policy.yml": decoded_wf}) == [
            _dup_msg(8, companion, 4),
            f"policy.yml:7 [{companion}] --python: - run: echo --python 3.12",
        ]

    # Neighboring non-exempt job and test-wheel cannot borrow exemption.
    neg_wf = _dup_wf(
        _dup_job("wheel", "echo ok"),
        _dup_job("wheel", "echo ok"),
        _dup_job("extra", "echo --python 3.12"),
        _dup_job("test-wheel", "echo --python 3.12"),
        _dup_job("test-wheel", "echo ok"),
    )
    assert _text_offenders({"baml-grammar-wheels.yml": neg_wf}) == [
        _dup_msg(8, "wheel", 4, workflow="baml-grammar-wheels.yml"),
        _dup_msg(20, "test-wheel", 16, workflow="baml-grammar-wheels.yml"),
        "baml-grammar-wheels.yml:15 [extra] --python: - run: echo --python 3.12",
        "baml-grammar-wheels.yml:19 [test-wheel] --python: - run: echo --python 3.12",
    ]

    # Repeated top-level jobs: in the BAML companion always reports the root
    # duplicate even when both bodies use exempt job names.
    companion_two_roots = (
        _dup_wf(_dup_job("wheel", "echo ok")) + "jobs:\n" + _dup_job("wheel", "echo ok")
    )
    assert _text_offenders({"baml-grammar-wheels.yml": companion_two_roots}) == [
        _dup_root_msg(8, 3, workflow="baml-grammar-wheels.yml"),
    ]


def test_duplicate_job_id_parse_error_and_anchor_early_returns():
    """Unparseable YAML and anchor/alias guards precede duplicate-job-ID checks
    while leaving other files unaffected; quoted lookalikes are not tokens."""
    later = _dup_wf(_dup_job("build"), _dup_job("build"))
    later_finding = _dup_msg(8, "build", 4, workflow="other.yml")

    # Composition failure (undefined alias on duplicate job).
    bad_alias = _dup_wf(_dup_job("build", "echo ok"), _dup_job("build", "*missing"))
    bad_result = _text_offenders({"policy.yml": bad_alias, "other.yml": later})
    assert len(bad_result) == 2
    assert bad_result[0].startswith("policy.yml: unparseable workflow YAML:")
    assert bad_result[1] == later_finding

    # Composable duplicate with same-line anchor/alias and split-tag tokens.
    anchor_dup = _dup_wf(
        _dup_job("build", "&cmd echo ok"),
        _dup_job('"build"', "*cmd"),
    )
    assert _text_offenders({"policy.yml": anchor_dup, "other.yml": later}) == [
        "policy.yml:7 YAML anchor/alias: - run: &cmd echo ok",
        "policy.yml:11 YAML anchor/alias: - run: *cmd",
        later_finding,
    ]
    assert _text_offenders({"baml-grammar-wheels.yml": anchor_dup}) == [
        "baml-grammar-wheels.yml:7 YAML anchor/alias: - run: &cmd echo ok",
        "baml-grammar-wheels.yml:11 YAML anchor/alias: - run: *cmd",
    ]

    same_line_anchor = (
        "name: test\non: push\n"
        "jobs:\n"
        "  build:\n"
        "    env: {A: &v ok, B: *v}\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo ok\n"
        "  build:\n"
        "    runs-on: ubuntu-latest\n"
        "    steps:\n"
        "      - run: echo ok\n"
    )
    assert _text_offenders({"policy.yml": same_line_anchor}) == [
        "policy.yml:5 YAML anchor/alias: env: {A: &v ok, B: *v}"
    ]

    split_tag_anchor = (
        "name: test\non: push\n"
        "env:\n"
        "  A: !!str\n"
        "    &v ok\n"
        "  B: *v\n"
        "jobs:\n" + _dup_job("build") + _dup_job("build")
    )
    assert _text_offenders({"policy.yml": split_tag_anchor}) == [
        "policy.yml:5 YAML anchor/alias: &v ok",
        "policy.yml:6 YAML anchor/alias: B: *v",
    ]

    # Quoted lookalikes and comments are not YAML anchor/alias tokens.
    lookalike = _dup_wf(
        _dup_job("build", "'echo &a *a' # &b *b"),
        _dup_job("build", "echo ok"),
    )
    assert _text_offenders({"policy.yml": lookalike}) == [_dup_msg(8, "build", 4)]

    # Anchor/alias early return also precedes repeated top-level jobs: keys.
    root_anchor_dup = (
        _dup_wf(_dup_job("build", "&cmd echo ok"))
        + "jobs:\n"
        + _dup_job("build", "*cmd")
    )
    root_anchor_expected = [
        "policy.yml:7 YAML anchor/alias: - run: &cmd echo ok",
        "policy.yml:12 YAML anchor/alias: - run: *cmd",
        later_finding,
    ]
    assert (
        _text_offenders({"policy.yml": root_anchor_dup, "other.yml": later})
        == root_anchor_expected
    )
    assert (
        _text_offenders(
            {
                "policy.yml": root_anchor_dup.replace("\n", "\r\n"),
                "other.yml": later.replace("\n", "\r\n"),
            }
        )
        == root_anchor_expected
    )


def test_duplicate_job_id_cache_and_parse_counts(tmp_path, monkeypatch):
    """Duplicate-job-ID scanning preserves the 128-entry (workflow, text) cache,
    immutable tuple storage, fresh list results, one _job_spans call per miss
    and unchanged compose/safe_load/scan counts."""
    counts = Counter()
    orig_spans = _job_spans
    orig_compose = yaml.compose
    orig_load = yaml.safe_load
    orig_scan = yaml.scan

    def wrap(name, fn):
        def inner(*args, **kwargs):
            counts[name] += 1
            return fn(*args, **kwargs)

        return inner

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", wrap("spans", orig_spans))
    monkeypatch.setattr(yaml, "compose", wrap("compose", orig_compose))
    monkeypatch.setattr(yaml, "safe_load", wrap("safe_load", orig_load))
    monkeypatch.setattr(yaml, "scan", wrap("scan", orig_scan))

    marker = f"# {tmp_path.name}\n"
    dup_text = (
        _dup_wf(_dup_job("wheel", "echo --python 3.12"), _dup_job("wheel")) + marker
    )
    fixed_text = _dup_wf(_dup_job("wheel", "echo ok")) + marker
    policy_expected = [
        _dup_msg(8, "wheel", 4),
        "policy.yml:7 [wheel] --python: - run: echo --python 3.12",
    ]
    companion_expected = [_dup_msg(8, "wheel", 4, workflow="baml-grammar-wheels.yml")]

    assert _workflow_text_offenders.cache_parameters()["maxsize"] == 128
    _workflow_text_offenders.cache_clear()
    try:
        cached = _workflow_text_offenders("policy.yml", dup_text)
        assert isinstance(cached, tuple) and list(cached) == policy_expected
        assert dict(counts) == {"spans": 1, "compose": 3, "safe_load": 4, "scan": 1}

        public = _text_offenders({"policy.yml": dup_text})
        assert isinstance(public, list) and public == policy_expected
        public.clear()
        assert _text_offenders({"policy.yml": dup_text}) == policy_expected
        assert dict(counts) == {"spans": 1, "compose": 3, "safe_load": 4, "scan": 1}

        assert (
            _text_offenders({"baml-grammar-wheels.yml": dup_text}) == companion_expected
        )
        assert _text_offenders({"policy.yml": fixed_text}) == []
        assert _text_offenders({"policy.yml": dup_text}) == policy_expected
        assert dict(counts) == {"spans": 3, "compose": 9, "safe_load": 12, "scan": 3}

        info = _workflow_text_offenders.cache_info()
        assert (info.misses, info.hits) == (3, 3)
    finally:
        _workflow_text_offenders.cache_clear()


# Inputs on line 10, after the setup-python step on lines 7-9, and the steps
# that follow them (treesitter-chunker#870). Every spelling of
# update-environment in any letter case must be true.
SETUP_INPUT_SPELLINGS = {
    "lowercase-false": ("        update-environment: false\n", [_ORDER.format(2)]),
    "uppercase-false": ("        UPDATE-ENVIRONMENT: false\n", [_ORDER.format(2)]),
    "mixed-quoted-false": (
        "        Update-Environment: 'false'\n",
        [_ORDER.format(2)],
    ),
    "mixed-expression": (
        "        uPdAtE-eNvIrOnMeNt: ${{ false }}\n",
        [_ORDER.format(2)],
    ),
    "lowercase-null": ("        update-environment:\n", [_ORDER.format(2)]),
    "uppercase-null": ("        UPDATE-ENVIRONMENT:\n", [_ORDER.format(2)]),
    "true-then-false": (
        "        update-environment: true\n        UPDATE-ENVIRONMENT: false\n",
        [_ORDER.format(2)],
    ),
    "false-then-true": (
        "        Update-Environment: false\n        update-environment: true\n",
        [_ORDER.format(2)],
    ),
    "absent": ("", []),
    "uppercase-true": ("        UPDATE-ENVIRONMENT: true\n", []),
    "mixed-quoted-true": ("        Update-Environment: 'TrUe'\n", []),
    "bare-yes": ("        update-environment: yes\n", []),
    "two-true-spellings": (
        "        update-environment: 'true'\n        UPDATE-ENVIRONMENT: on\n",
        [],
    ),
    "non-string-key": ("        true: false\n        Update-Environment: true\n", []),
    "false-then-setup": (
        "        UPDATE-ENVIRONMENT: false\n" + _SETUP + _SETUP_WITH,
        [],
    ),
}


@pytest.mark.parametrize("case", sorted(SETUP_INPUT_SPELLINGS))
def test_update_environment_matches_any_letter_case(case):
    """The order check reads update-environment in any letter case. A setup
    step qualifies only when every spelling present is true, in either order.
    The version reader keeps its exact lowercase python-version lookup."""
    inputs, expected = SETUP_INPUT_SPELLINGS[case]
    text = _one_job_workflow(_SETUP + _SETUP_WITH + inputs + "    - run: python -V\n")
    assert _text_offenders({"policy.yml": text}) == expected
    job = yaml.safe_load(text)["jobs"]["test"]
    assert _setup_python_versions(job) == ["3.14"] * (1 + (_SETUP in inputs))


_VERSION_CASE = (
    "{0}: [{1}] step {2} gives setup-python non-lowercase input {3!r}; "
    "use one lowercase 'python-version' key"
)
_WITH_FLOOR = "      with:\n        python-version: '3.14'\n        {}\n"
_FLOOR_MATRIX = "    strategy:\n      matrix:\n        python-version: ['{}']\n"
_MATRIX_INPUT = "python-version: ${{ matrix.python-version }}"
# treesitter-chunker#967: (steps, job keys, text findings, expected floor
# failure). A (step, key) pair is a spelling finding, and
# "spelling" expects the floor check to list those findings. Bare inputs follow
# a lowercase 3.14 on setup step 1; other steps without a leading "- " follow
# _SETUP.
SETUP_VERSION_KEY_CASES = {
    "issue": ("Python-Version: '3.12'", "", [(1, "Python-Version")], "spelling"),
    "reverse": (
        "      with:\n        Python-Version: '3.12'\n        python-version: '3.14'\n",
        "",
        [(1, "Python-Version")],
        "spelling",
    ),
    "lone": (
        "      with:\n        Python-Version: '3.14'\n",
        "",
        [(1, "Python-Version")],
        "('policy.yml', 'test', 'None')",
    ),
    "equal": ("Python-Version: '3.14'", "", [(1, "Python-Version")], "spelling"),
    "quoted": ("\"PYTHON-VERSION\": '3.12'", "", [(1, "PYTHON-VERSION")], "spelling"),
    "escaped": (
        r'"Pyth\x6fn-Version": "3.12"',
        "",
        [(1, "Python-Version")],
        "spelling",
    ),
    "nonstring": ("null: '3.12'\n        true: '3.11'", "", [], None),
    "two-alternates": (
        "Python-Version: '3.12'\n        PYTHON-VERSION: '3.13'",
        "",
        [(1, "Python-Version"), (1, "PYTHON-VERSION")],
        "spelling",
    ),
    "other-spellings": (
        "python_version: '3.12'\n        python-version-file: x",
        "",
        ["policy.yml:11 [test] python-version: python-version-file: x"],
        None,
    ),
    "lowercase-below-floor": (
        "      with:\n        python-version: '3.12'\n        Python-Version: '3.14'\n",
        "",
        [
            (1, "Python-Version"),
            "policy.yml:9 [test] python-version: python-version: '3.12'",
        ],
        "('policy.yml', 'test', '3.12')",
    ),
    "matrix": (
        f"      with:\n        {_MATRIX_INPUT}\n        Python-Version: '3.12'\n",
        _FLOOR_MATRIX.format("3.14"),
        [(1, "Python-Version")],
        "spelling",
    ),
    "matrix-below-floor": (
        f"      with:\n        {_MATRIX_INPUT}\n        Python-Version: '3.14'\n",
        _FLOOR_MATRIX.format("3.12"),
        [
            (1, "Python-Version"),
            "policy.yml:8 [test] python-version: python-version: ['3.12']",
            "policy.yml:12 [test] computed or non-3.14 matrix python-version: "
            + _MATRIX_INPUT,
            "policy.yml:12 [test] python-version: " + _MATRIX_INPUT,
        ],
        "('policy.yml', 'test', '3.12')",
    ),
    "after-computed": (
        _COMPUTED_WITH + _SETUP + _WITH_FLOOR.format("Python-Version: '3.12'"),
        "",
        [_COMPUTED.format(1), (2, "Python-Version")],
        "spelling",
    ),
    "before-order": (
        "    - run: python -V\n"
        + _SETUP
        + _WITH_FLOOR.format("Python-Version: '3.14'"),
        "",
        [(2, "Python-Version"), _ORDER.format(1)],
        "spelling",
    ),
    "other-action": (
        _SETUP
        + _SETUP_WITH
        + "    - uses: owner/other@v1\n      with:\n        Python-Version: '3.12'\n",
        "",
        [],
        None,
    ),
}


def _setup_version_key_case(case: str) -> tuple[str, list[str], list[str]]:
    """The workflow text, exact text findings and expected floor failure lines."""
    steps, keys, findings, floor = SETUP_VERSION_KEY_CASES[case]
    if not steps.startswith("    "):
        steps = _WITH_FLOOR.format(steps)
    if not steps.startswith("    - "):
        steps = _SETUP + steps
    expected = [
        (
            _VERSION_CASE.format("policy.yml", "test", *item)
            if isinstance(item, tuple)
            else item
        )
        for item in findings
    ]
    spelling = [finding for finding in expected if "non-lowercase" in finding]
    failure = spelling if floor == "spelling" else [floor] if floor else []
    return _one_job_workflow(steps, keys=keys), expected, failure


def _floor_failure(docs: dict[str, dict]) -> list[str]:
    """The stripped lines of the parsed floor check's failure, or [] on a pass."""
    try:
        _assert_setup_python_versions_respect_floor(docs)
    except AssertionError as error:
        # Ignore the assertion explanation pytest adds after our message.
        message = str(error).partition("\nassert ")[0]
        return [line.strip() for line in message.splitlines()]
    return []


@pytest.mark.parametrize("case", sorted(SETUP_VERSION_KEY_CASES))
def test_setup_python_version_key_is_lowercase(case):
    """Each other letter case of python-version on a direct setup-python step is
    reported after computed inputs and before the uv and order checks, without
    losing other findings. The version reader keeps its lowercase key, and the
    parsed floor check rejects the spelling after its own version checks."""
    text, expected, failure = _setup_version_key_case(case)
    for eol in ("\n", "\r\n"):
        assert _text_offenders({"policy.yml": text.replace("\n", eol)}) == expected
    found = _floor_failure({"policy.yml": yaml.safe_load(text)})
    assert found == failure


def test_setup_python_version_key_precedes_uv_findings_in_every_job():
    """The spelling findings of all jobs come before the uv findings."""
    uv_job = "  uv:\n    runs-on: ubuntu-latest\n    steps:\n    - run: uv sync\n"
    text = _setup_version_key_case("issue")[0].replace("jobs:\n", "jobs:\n" + uv_job)
    assert _text_offenders({"policy.yml": text}) == [
        _VERSION_CASE.format("policy.yml", "test", 1, "Python-Version"),
        _UV_UNPINNED.format(1).replace("[test]", "[uv]"),
    ]


def test_later_version_failure_precedes_earlier_spelling():
    """A spelling in the first job must not hide a low version in the next."""
    doc = yaml.safe_load(_setup_version_key_case("issue")[0])
    low = _one_job_workflow(_SETUP + _SETUP_WITH.replace("3.14", "3.12"))
    doc["jobs"]["later"] = yaml.safe_load(low)["jobs"]["test"]
    assert _floor_failure({"policy.yml": doc}) == ["('policy.yml', 'later', '3.12')"]


@pytest.mark.parametrize("name", ["source", "wheel"])
def test_baml_setup_python_version_key_is_not_exempt(name):
    """The companion jobs run 3.12 but must still spell python-version in
    lowercase, in the text scan and the parsed floor check."""
    workflow = "baml-grammar-wheels.yml"
    texts = _workflow_texts()
    marker = "          python-version: '3.12'\n"
    at = texts[workflow].index(marker, texts[workflow].index(f"\n  {name}:\n"))
    at += len(marker)
    for key in ("Python-Version", "PYTHON-VERSION"):
        text = (
            texts[workflow][:at] + f"          {key}: '3.11'\n" + texts[workflow][at:]
        )
        expected = _VERSION_CASE.format(workflow, name, 2, key)
        assert _text_offenders({**texts, workflow: text}) == [expected]
        docs = {**_workflow_docs(), workflow: yaml.safe_load(text)}
        assert _floor_failure(docs) == [expected]


_UV_DIRECT_SYNC = "    - run: uv sync\n"
_UV_ACTION = "    - uses: astral-sh/setup-uv@v5\n"
_UV_PIN_WORKFLOW = "env:\n  UV_PYTHON: '3.14'\n"
_UV_PIN_JOB = "    env:\n      UV_PYTHON: '3.14'\n"
_UV_PIN_STEP = "      env:\n        UV_PYTHON: '3.14'\n"

# Consiliency/treesitter-chunker#969: direct uv commands need an earlier
# qualifying direct setup-python step or an effective nonblank UV_PYTHON.
UV_DIRECT_ORDER_CASES = {
    "late": (
        _UV_DIRECT_SYNC + _SETUP + _SETUP_WITH,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(1)],
    ),
    "condition": (
        _SETUP + "      if: false\n" + _SETUP_WITH + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "tolerated": (
        _SETUP + "      continue-on-error: true\n" + _SETUP_WITH + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "disabled": (
        _SETUP + _SETUP_WITH + "        update-environment: false\n" + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "disabled-case": (
        _SETUP + _SETUP_WITH + "        Update-Environment: false\n" + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "recovery": (
        _SETUP
        + "      if: false\n"
        + _SETUP_WITH
        + _UV_DIRECT_SYNC
        + _SETUP
        + _SETUP_WITH
        + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "early-python-with-pin": (
        "    - run: uv run python -V\n" + _UV_PIN_STEP + _SETUP + _SETUP_WITH,
        "",
        "",
        [_ORDER.format(1)],
    ),
    "late-python-unpinned": (
        "    - run: uv run python -V\n" + _SETUP + _SETUP_WITH,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(1), _ORDER.format(1)],
    ),
    "action-late-setup": (_UV_ACTION + _SETUP + _SETUP_WITH, "", "", []),
    "action-disabled-setup": (
        _SETUP + _SETUP_WITH + "        update-environment: false\n" + _UV_ACTION,
        "",
        "",
        [],
    ),
    "action-blank-env": (
        _UV_ACTION + "      env:\n        UV_PYTHON: '  '\n",
        "",
        "",
        ["policy.yml:9 [test] UV_PYTHON: UV_PYTHON: '  '"],
    ),
    "action-workflow-string": (
        _UV_ACTION,
        "env: UV_PYTHON\n",
        "",
        [
            _UV_UNPINNED.format(1),
            "policy.yml:3 [<workflow>] UV_PYTHON: env: UV_PYTHON",
        ],
    ),
    "action-job-list": (
        _UV_ACTION,
        "",
        "    env: [UV_PYTHON]\n",
        [
            _UV_UNPINNED.format(1),
            "policy.yml:6 [test] UV_PYTHON: env: [UV_PYTHON]",
        ],
    ),
    "action-step-string": (
        _UV_ACTION + "      env: UV_PYTHON\n",
        "",
        "",
        [
            _UV_UNPINNED.format(1),
            "policy.yml:8 [test] UV_PYTHON: env: UV_PYTHON",
        ],
    ),
    "action-step-boolean": (
        _UV_ACTION + "      env: true\n",
        "",
        "",
        [_UV_UNPINNED.format(1)],
    ),
    "action-step-boolean-workflow-pin": (
        _UV_ACTION + "      env: true\n",
        _UV_PIN_WORKFLOW,
        "",
        [],
    ),
    "action-step-boolean-late-setup": (
        _UV_ACTION + "      env: true\n" + _SETUP + _SETUP_WITH,
        "",
        "",
        [],
    ),
    "action-no-credit-for-direct": (
        _UV_ACTION + _UV_PIN_STEP + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED.format(2)],
    ),
    "parallel-setup-no-credit": (
        indent(_parallel(_FLOOR_SETUP, _ECHO_RUN), "    ")
        + _UV_DIRECT_SYNC
        + _SETUP
        + _SETUP_WITH
        + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "parallel-member-only": (
        indent(_parallel(_FLOOR_SETUP, _UV_RUN), "    ") + _UV_DIRECT_SYNC,
        "",
        "",
        [_UV_UNPINNED.format(2)],
    ),
    "sibling-pin-late-setup": (
        "    - run: echo ok\n" + _UV_PIN_STEP + _UV_DIRECT_SYNC + _SETUP + _SETUP_WITH,
        "",
        "",
        [_UV_UNPINNED_ORDER.format(2)],
    ),
    "step-pin-late-setup": (
        _UV_DIRECT_SYNC + _UV_PIN_STEP + _SETUP + _SETUP_WITH,
        "",
        "",
        [],
    ),
    "job-pin-late-setup": (_UV_DIRECT_SYNC + _SETUP + _SETUP_WITH, "", _UV_PIN_JOB, []),
    "workflow-pin-late-setup": (
        _UV_DIRECT_SYNC + _SETUP + _SETUP_WITH,
        _UV_PIN_WORKFLOW,
        "",
        [],
    ),
    "step-blank-clears-job-pin": (
        _UV_DIRECT_SYNC + "      env:\n        UV_PYTHON: '  '\n",
        "",
        _UV_PIN_JOB,
        [_UV_UNPINNED.format(1), "policy.yml:11 [test] UV_PYTHON: UV_PYTHON: '  '"],
    ),
    "job-null-clears-workflow-pin": (
        _UV_DIRECT_SYNC + _SETUP + _SETUP_WITH,
        _UV_PIN_WORKFLOW,
        "    env:\n      UV_PYTHON: null\n",
        [
            _UV_UNPINNED_ORDER.format(1),
            "policy.yml:9 [test] UV_PYTHON: UV_PYTHON: null",
        ],
    ),
    "step-restores-cleared-pin": (
        _UV_DIRECT_SYNC + _UV_PIN_STEP + _SETUP + _SETUP_WITH,
        _UV_PIN_WORKFLOW,
        "    env:\n      UV_PYTHON: ''\n",
        ["policy.yml:9 [test] UV_PYTHON: UV_PYTHON: ''"],
    ),
    "unknown-job-env-blocks-workflow-pin": (
        _UV_DIRECT_SYNC + _SETUP + _SETUP_WITH,
        _UV_PIN_WORKFLOW,
        "    env: ${{ matrix.env }}\n",
        [_UV_UNPINNED_ORDER.format(1)],
    ),
    "unknown-step-env-blocks-job-pin": (
        _UV_DIRECT_SYNC + "      env: null\n" + _SETUP + _SETUP_WITH,
        "",
        _UV_PIN_JOB,
        [_UV_UNPINNED_ORDER.format(1)],
    ),
    "step-restores-over-unknown-job-env": (
        _UV_DIRECT_SYNC + _UV_PIN_STEP + _SETUP + _SETUP_WITH,
        _UV_PIN_WORKFLOW,
        "    env: ${{ matrix.env }}\n",
        [],
    ),
}


@pytest.mark.parametrize("case", sorted(UV_DIRECT_ORDER_CASES))
def test_uv_direct_requires_earlier_qualifying_setup_or_effective_pin(case):
    """Direct uv commands require an earlier qualifying direct setup-python
    step or an effective nonblank UV_PYTHON, while astral-sh/setup-uv keeps its
    job-wide credit and Python order and selector checks remain independent."""
    steps, defaults, keys, expected = UV_DIRECT_ORDER_CASES[case]
    text = _one_job_workflow(steps, defaults=defaults, keys=keys)
    for eol in ("\n", "\r\n"):
        assert _text_offenders({"policy.yml": text.replace("\n", eol)}) == expected


@pytest.mark.parametrize("name", ["source", "wheel"])
def test_baml_companion_uv_direct_order(name):
    """Companion jobs enforce direct uv order, keep non-floor pin equality
    independent and retain job-wide credit for astral-sh/setup-uv."""
    workflow = "baml-grammar-wheels.yml"
    texts = _workflow_texts()
    marker = "      - uses: actions/setup-python@"
    at = texts[workflow].index(marker, texts[workflow].index(f"\n  {name}:\n"))

    def with_step(step_yaml: str) -> tuple[dict[str, str], dict[str, dict]]:
        text = texts[workflow][:at] + step_yaml + texts[workflow][at:]
        return {**texts, workflow: text}, {
            **_workflow_docs(),
            workflow: yaml.safe_load(text),
        }

    unpinned_texts, _ = with_step("      - run: uv sync\n")
    assert _text_offenders(unpinned_texts) == [
        f"{workflow}: [{name}] step 2 runs uv without an earlier qualifying "
        "setup-python step or UV_PYTHON in its workflow, job or step env, so "
        "it would fall back to the .python-version pin"
    ]

    ok_texts, ok_docs = with_step(
        "      - run: uv sync\n        env:\n          UV_PYTHON: '3.12'\n"
    )
    assert _text_offenders(ok_texts) == []
    _assert_uv_jobs_pin_uv_python(ok_docs)

    wrong_texts, wrong_docs = with_step(
        "      - run: uv sync\n        env:\n          UV_PYTHON: '3.14'\n"
    )
    assert _text_offenders(wrong_texts) == []
    with pytest.raises(
        AssertionError, match=f"{workflow}:{name} runs uv on Python 3.12"
    ):
        _assert_uv_jobs_pin_uv_python(wrong_docs)

    action_texts, action_docs = with_step("      - uses: astral-sh/setup-uv@v5\n")
    assert _text_offenders(action_texts) == []
    _assert_uv_jobs_pin_uv_python(action_docs)


def _selector_workflow(command: str, runner: str = "ubuntu-latest") -> str:
    """A one-job workflow with qualifying setup on lines 7-9, `- run: |-` on
    line 10 and ``command`` alone on line 11."""
    return _one_job_workflow(
        _SETUP + _SETUP_WITH + "    - run: |-\n        " + command + "\n"
    ).replace("runs-on: ubuntu-latest", f"runs-on: {runner}")


# Windows interpreter paths in a windows-latest job and the labels each must
# produce on line 11 (treesitter-chunker#871).
WINDOWS_PATH_FINDINGS = {
    "backslash": ("& 'C:\\Python312\\python.exe' -V", ["Python3NN path"]),
    "slash": ("& 'C:/Python312/python.exe' -V", ["Python3NN path"]),
    "backslash-longer-digits": ("& 'C:\\Python3120\\python.exe' -V", []),
    "slash-longer-digits": ("& 'C:/Python3120/python.exe' -V", []),
    "backslash-longer-word": ("& 'C:\\Python312env\\python.exe' -V", []),
    "slash-longer-word": ("& 'C:/Python312env/python.exe' -V", []),
    "backslash-underscore": ("& 'C:\\Python312_extra\\python.exe' -V", []),
    "slash-underscore": ("& 'C:/Python312_extra/python.exe' -V", []),
    "normalized-only": ("echo Py\\thon312/bin", ["Python3NN path"]),
    "launcher": ("C:\\Tools\\PY.EXE -V", ["py launcher"]),
}


@pytest.mark.parametrize("case", sorted(WINDOWS_PATH_FINDINGS))
def test_windows_interpreter_paths_keep_their_boundary(case):
    """Python3NN path also reads the line with only its quotes removed, so a
    backslash separator ends the directory name. Longer names stay clean on
    both separators, and each label is reported once."""
    command, labels = WINDOWS_PATH_FINDINGS[case]
    text = _selector_workflow(command, runner="windows-latest")
    assert _text_offenders({"policy.yml": text}) == [
        f"policy.yml:11 [test] {label}: {command}" for label in labels
    ]


_CI_POLICY_PYTEST = (
    "uv run --locked --all-extras pytest -q -p no:cacheprovider "
    "tests/test_release_hygiene_policy.py tests/test_workflow_permissions_policy.py"
)
_COMMAND_SEPARATORS = ("&&", "||", ";", "|", "&")

# Commands on line 11 and whether the scan reports `-p` there
# (treesitter-chunker#872). The pytest plugin exclusion stays in its command.
PYTEST_SCOPE_FINDINGS = {
    **{
        f"separator {separator}": (f"pytest -p no:one {separator} echo -p no:two", True)
        for separator in _COMMAND_SEPARATORS
    },
    **{
        f"reverse {separator}": (f"echo -p no:two {separator} pytest -p no:one", True)
        for separator in _COMMAND_SEPARATORS
    },
    "unspaced separator": ("pytest -p no:one;echo -p no:two", True),
    "group then echo": ("(pytest -p no:one) && echo -p no:two", True),
    "echo in group": ("(pytest -p no:one; echo -p no:two)", True),
    "echo alone": ("echo -p no:two", True),
    "pytest alone": ("pytest -p no:one", False),
    "pytest in group": ("(pytest -p no:one -p no:two)", False),
    "two pytest commands": ("pytest -p no:one && pytest -p no:two", False),
    "consecutive pytest": ("pytest -p no:one; pytest -p no:two", False),
    "repeated exclusion": ("pytest -p no:one -p no:two", False),
    "quoted operator": ("pytest -k 'a && b' -p no:one", False),
    "double-quoted pipe": ('pytest -k "a | b" -p no:one', False),
    "escaped semicolon": ("pytest -k a\\; -p no:one", False),
    "redirection": ("pytest -q 2>&1 -p no:one", False),
    "combined redirect &>": ("pytest &>out -p no:one", False),
    "combined redirect &>>": ("pytest &>>out -p no:one", False),
    "combined redirect &> then echo": (
        "pytest &>out -p no:one && echo -p no:two",
        True,
    ),
    "combined redirect &>> then echo": (
        "pytest &>>out -p no:one && echo -p no:two",
        True,
    ),
    "spaced background redirect": ("pytest & >out -p no:one", True),
    "ci policy step": (_CI_POLICY_PYTEST, False),
    "echo pytest": ("echo pytest -p no:two", False),
    "python -m pytest": ("python -m pytest -p no:two", False),
    "unterminated quote before": ("pytest 'a -p no:one", True),
    "unterminated quote after": ('pytest -p no:one -k "a', False),
    "mkdir then uv": ("mkdir -p d && uv run -p 3.12 -V", True),
    "mkdir": ("mkdir -p dist/wheelhouse", False),
    "tar": ("tar -cpf out.tar dist", False),
    "cache key": ("echo ${{ runner.os }}-py${{ matrix.python-version }}-x", False),
    "pytest substitution": (
        'uv run pytest -p no:cacheprovider "$(uv run -p 3.12 python -V)"',
        True,
    ),
}


@pytest.mark.parametrize("case", sorted(PYTEST_SCOPE_FINDINGS))
def test_pytest_plugin_exclusion_stays_in_its_command(case):
    command, reported = PYTEST_SCOPE_FINDINGS[case]
    assert _text_offenders({"policy.yml": _selector_workflow(command)}) == (
        [f"policy.yml:11 [test] -p: {command}"] if reported else []
    )


@pytest.mark.parametrize("separator", _COMMAND_SEPARATORS)
@pytest.mark.parametrize("reverse", [False, True], ids=["pytest-first", "echo-first"])
def test_pytest_exclusion_marks_each_short_option(separator, reverse):
    """Each `-p` candidate is judged on its own before line de-duplication, so
    one reported label cannot hide a wrongly reported first candidate."""
    commands = ["pytest -p no:one", "echo -p no:two"][:: -1 if reverse else 1]
    line = f" {separator} ".join(commands)
    text, scope = _normalize(line), _command_scope(line)
    excluded = [_short_p_excluded(text, m, scope) for m in _SHORT_P.finditer(text)]
    assert excluded == ([False, True] if reverse else [True, False])


# Bash combined redirections (`&>`, `&>>`), clobber redirections (`>|`, `1>|`),
# escaped `>` pipelines, spaced background (`& >`), adjacent AND-list redirects
# (`&&>`, `&&>>`), normalized offsets, and later real commands
# (treesitter-chunker#872): command, per-option exclusion decisions before line
# de-duplication, and raw `-p` hits.
PYTEST_REDIRECT_SCOPE_CASES = {
    "adjacent &>": ("pytest &>out -p no:one", [True], 0),
    "adjacent &>>": ("pytest &>>out -p no:one", [True], 0),
    "adjacent &> spaced target": ("pytest &> out -p no:one", [True], 0),
    "adjacent &>> spaced target": ("pytest &>> out -p no:one", [True], 0),
    "quoted pytest &>": ("py''test &>out -p no:one", [True], 0),
    "adjacent &> then && echo": (
        "pytest &>out -p no:one && echo -p no:two",
        [True, False],
        1,
    ),
    "adjacent &>> then && echo": (
        "pytest &>>out -p no:one && echo -p no:two",
        [True, False],
        1,
    ),
    "adjacent &> then & echo": (
        "pytest &>out -p no:one & echo -p no:two",
        [True, False],
        1,
    ),
    "adjacent &>> then & >out echo": (
        "pytest &>>out -p no:one & >out echo -p no:two",
        [True, False],
        1,
    ),
    "adjacent &> then | echo": (
        "pytest &>out -p no:one | echo -p no:two",
        [True, False],
        1,
    ),
    "quoted pytest &>> then && echo": (
        "py''test &>>out -p no:one && echo -p no:two",
        [True, False],
        1,
    ),
    "spaced background >out": ("pytest & >out -p no:one", [False], 1),
    "spaced background >>out": ("pytest & >>out -p no:one", [False], 1),
    "spaced background >out echo": (
        "pytest -p no:one & >out echo -p no:two",
        [True, False],
        1,
    ),
    "quoted &> literal": ('pytest "&>out" -p no:one', [True], 0),
    "escaped &> literal": (r"pytest \&\>out -p no:one", [True], 0),
    "fd redirect then && echo": (
        "pytest 2>&1 -p no:one && echo -p no:two",
        [True, False],
        1,
    ),
    "clobber >|": ("pytest >| out -p no:one", [True], 0),
    "fd clobber 1>| then | echo": (
        "pytest 1>|out -p no:one | echo -p no:two",
        [True, False],
        1,
    ),
    "escaped > then | echo": (
        r"pytest -p no:one \>| echo -p no:two",
        [True, False],
        1,
    ),
    "quoted arg then && pytest": ("pytest -k 'a' && pytest -p no:two", [True], 0),
    "quoted args then && echo": (
        "pytest 'a' 'b' 'c' 'd' && echo -p no:two",
        [False],
        1,
    ),
    "adjacent &&> echo": (
        "pytest -p no:one &&>out echo -p no:two",
        [True, False],
        1,
    ),
    "adjacent &&>> echo": (
        "pytest -p no:one &&>>out echo -p no:two",
        [True, False],
        1,
    ),
}


@pytest.mark.parametrize("case", sorted(PYTEST_REDIRECT_SCOPE_CASES))
def test_pytest_combined_redirect_marks_each_short_option(case):
    """Adjacent Bash `&>`/`&>>` and clobber `>|`/`1>|` stay in the pytest
    command while spaced `& >`, escaped `\\>|`, adjacent `&&>`/`&&>>` and later
    real commands start a new command; verify normalized offsets, each `-p`
    before line de-duplication, and the displayed workflow finding."""
    command, expected_excluded, raw_hits = PYTEST_REDIRECT_SCOPE_CASES[case]
    text, scope = _normalize(command), _command_scope(command)
    excluded = [_short_p_excluded(text, m, scope) for m in _SHORT_P.finditer(text)]
    assert excluded == expected_excluded
    assert _scan_text(command) == ["-p"] * raw_hits
    assert _text_offenders({"policy.yml": _selector_workflow(command)}) == (
        [f"policy.yml:11 [test] -p: {command}"] if raw_hits else []
    )


@pytest.mark.parametrize(
    ("command", "expected_prefix", "expected_line"),
    [
        (
            "pytest >| out -p no:one | echo -p no:two",
            "pytest >| out -p no:one |",
            "pytest >| out -p no:one | echo -p no:two",
        ),
        (
            "pytest 'a' 1>|out -p no:one | echo -p no:two",
            "pytest a 1>|out -p no:one |",
            "pytest a 1>|out -p no:one | echo -p no:two",
        ),
    ],
    ids=["plain-clobber", "quoted-fd-clobber"],
)
def test_pytest_clobber_redirect_tracks_normalized_scope_offsets(
    command, expected_prefix, expected_line
):
    """Consuming `>|` advances both raw and normalized offsets so a complete
    clobber line stays known to its normalized end and the next real command
    starts at the exact normalized boundary."""
    assert _normalize(command) == expected_line
    assert _command_scope(command) == (
        [0, len(expected_prefix)],
        len(expected_line),
    )


def test_computed_setup_inputs_are_reported_in_baml_jobs():
    """The whole-job exemption does not cover setup inputs that cannot be read."""
    text = _one_job_workflow(_SETUP + _COMPUTED_WITH + "    - run: echo hi\n")
    text = text.replace("  test:\n", "  wheel:\n")
    assert _text_offenders({"baml-grammar-wheels.yml": text}) == [
        "baml-grammar-wheels.yml: [wheel] step 1 gives setup-python a computed "
        "with:, whose inputs this scan cannot see"
    ]


def test_computed_setup_inputs_name_no_version():
    """The parsed checks read a later literal version past a computed `with:`.
    Absent inputs still read as "None", which the floor check rejects."""
    steps = _SETUP + _COMPUTED_WITH + _SETUP + _SETUP_WITH + _SETUP
    job = yaml.safe_load(_one_job_workflow(steps))["jobs"]["test"]
    assert _setup_python_versions(job) == ["3.14", "None"]


def test_text_scan_allows_anything_only_in_named_below_floor_jobs():
    """The BAML companion jobs stay whole-job exempt; the release installed-wheel
    check no longer is (treesitter-chunker#599)."""
    comment = "# floor check: uv run --python 3.12, python3.12, UV_PYTHON\n"
    texts = _workflow_texts()
    anchor = "      - name: Build and smoke-test cp312-abi3 wheel on Python 3.12\n"
    assert anchor in texts["baml-grammar-wheels.yml"]
    texts["baml-grammar-wheels.yml"] = texts["baml-grammar-wheels.yml"].replace(
        anchor, "      " + comment + anchor, 1
    )
    assert _text_offenders(texts) == []

    texts = _workflow_texts()
    anchor = "    - name: Verify complete wheel-only locked installation and CLI\n"
    assert anchor in texts["release.yml"]
    texts["release.yml"] = texts["release.yml"].replace(
        anchor, "    " + comment + anchor, 1
    )
    offenders = _text_offenders(texts)
    assert offenders and all(o.startswith("release.yml:") for o in offenders)
    assert any("[verify-installed-wheel] --python" in o for o in offenders)


def test_baml_companion_abi_floor_comes_from_its_build_config():
    """The companion's cp312-abi3 floor is set by setup.py and CIBW_BUILD, and
    matches its own requires-python, which its below-floor jobs run."""
    assert _baml_companion_floor() == (3, 12)
    for name in ("source", "wheel"):
        job = _workflow("baml-grammar-wheels.yml")["jobs"][name]
        assert _setup_python_versions(job) == ["3.12"], name
    setup = (ROOT / "packages/baml-grammar/setup.py").read_text(encoding="utf-8")
    assert '("Py_LIMITED_API", "0x030C0000")' in setup
    assert '"py_limited_api": "cp312"' in setup
    wheel = _workflow("baml-grammar-wheels.yml")["jobs"]["wheel"]
    builds = [
        (step.get("env") or {}).get("CIBW_BUILD")
        for step in wheel["steps"]
        if "CIBW_BUILD" in (step.get("env") or {})
    ]
    assert builds == ["cp312-*"]


@pytest.mark.parametrize("job_name", ["wheel", "test-wheel"])
def test_baml_macos_runner_matrix(job_name):
    job = _workflow("baml-grammar-wheels.yml")["jobs"][job_name]
    assert job["runs-on"] == "${{ matrix.runner }}"
    matrix = job["strategy"]["matrix"]
    for target, runner, arch in [
        ("macos-arm64", "macos-15", "arm64"),
        ("macos-x86_64", "macos-15-intel", "x86_64"),
    ]:
        (row,) = [row for row in matrix["include"] if row["target"] == target]
        assert row["runner"] == runner, target
        if job_name == "wheel":
            assert row["arch"] == arch, target
        else:
            assert matrix["target"].count(target) == 1, target


def test_baml_arm64_build_pins_macos_deployment_target():
    job = _workflow("baml-grammar-wheels.yml")["jobs"]["wheel"]
    (build,) = [
        step
        for step in job["steps"]
        if re.search(r"^\s*python -m cibuildwheel\s", step.get("run", ""), re.MULTILINE)
    ]
    assert build["env"].get("CIBW_ENVIRONMENT_MACOS") == (
        "${{ matrix.target == 'macos-arm64' && 'MACOSX_DEPLOYMENT_TARGET=11.0' || '' }}"
    )


def test_primary_python_runs_ci_full_tier_and_release():
    """CI (smoke and scheduled full tier), platform checks and release run on the
    3.14 floor (treesitter-chunker#599)."""
    floor = _floor_text()
    assert floor == PRIMARY_PYTHON

    ci = _workflow("ci.yml")["jobs"]
    assert set(ci) == {
        "changes",
        "policy",
        "test",
        "platform",
        "controlled-linux",
        "docs",
        "ci-gate",
        "nightly-failure",
        "nightly-decision",
    }
    job = ci["test"]
    assert str(job["env"]["UV_PYTHON"]) == PRIMARY_PYTHON
    assert _setup_python_versions(job) == [PRIMARY_PYTHON]
    # The same job runs the full tier when scheduled and the smoke tier otherwise.
    pytest_step = next(s for s in job["steps"] if s.get("name") == "Pytest")
    full_branch, smoke_branch = pytest_step["run"].split("else", 1)
    assert '"$GITHUB_EVENT_NAME" = "schedule"' in full_branch
    assert "scripts/run_full_suite.py" in full_branch
    assert "scripts/run_ci_smoke.py" in smoke_branch

    release = _workflow("release.yml")["jobs"]
    assert release["release-validation"]["strategy"]["matrix"]["python-version"] == [
        PRIMARY_PYTHON
    ]
    build = release["build-distributions"]
    assert str(build["env"]["UV_PYTHON"]) == PRIMARY_PYTHON
    assert _setup_python_versions(build) == [PRIMARY_PYTHON]

    platform = _workflow("ci.yml")["jobs"]
    controlled = platform["controlled-linux"]
    assert controlled["runs-on"] == "ubuntu-latest"
    assert str(controlled["env"]["UV_PYTHON"]) == PRIMARY_PYTHON
    assert _setup_python_versions(controlled) == [PRIMARY_PYTHON]
    assert "tests/test_reproducible_grammar_build.py" in str(controlled["steps"])
    assert "tests/test_remaining_builder_contract.py" in str(controlled["steps"])
    matrix = platform["platform"]["strategy"]["matrix"]
    assert set(matrix) == {"include"}
    layout = sorted(
        (item["platform-family"], str(item["python-version"]))
        for item in matrix["include"]
    )
    assert layout == [
        ("linux", PRIMARY_PYTHON),
        ("macos", PRIMARY_PYTHON),
        ("windows", PRIMARY_PYTHON),
    ]
    assert platform["platform"]["env"]["UV_PYTHON"] == "${{ matrix.python-version }}"
    warm = _workflow("language-pack-cache.yml")["jobs"]["warm"]
    assert set(warm["strategy"]["matrix"]) == {"include"}
    assert (
        sorted(
            (item["platform-family"], str(item["python-version"]))
            for item in warm["strategy"]["matrix"]["include"]
        )
        == layout
    )

    # The lint and type checks run once per CI run, in the ci.yml job on 3.14.
    gate = "scripts/mypy_gate.py"
    runs = [
        (workflow, name)
        for workflow, name, _env, job in _workflow_jobs()
        for step in job.get("steps") or []
        if gate in str(step.get("run", "")) and workflow == "ci.yml"
    ]
    assert runs == [("ci.yml", "test")]


def test_publication_requires_full_validation_and_verified_artifacts():
    """A release cannot bypass failed source checks or missing build artifacts."""
    jobs = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())["jobs"]
    validation = jobs["release-validation"]
    assert not validation.get("continue-on-error", False)
    assert validation["strategy"]["matrix"]["python-version"] == [PRIMARY_PYTHON]
    assert any(
        "scripts/run_full_suite.py" in step.get("run", "")
        for step in validation["steps"]
    )
    assert all(not step.get("continue-on-error", False) for step in validation["steps"])
    build = jobs["build-distributions"]
    assert build["needs"] == "release-validation"
    uploads = [
        s for s in build["steps"] if "actions/upload-artifact@" in s.get("uses", "")
    ]
    assert "dist/checksums.txt" in uploads[0]["with"]["path"].splitlines()
    wheel_check = jobs["verify-installed-wheel"]
    assert wheel_check["needs"] == "build-distributions"
    assert wheel_check["strategy"]["matrix"]["python-version"] == [PRIMARY_PYTHON]
    assert any(
        "--only-binary=:all:" in step.get("run", "")
        and "--require-hashes" in step.get("run", "")
        for step in wheel_check["steps"]
    )
    assert "update-changelog" not in jobs
    for name in ("create-release", "publish-to-pypi"):
        job = jobs[name]
        assert job["needs"] == ["build-distributions", "verify-installed-wheel"]
        assert not job.get("continue-on-error", False)
        assert all(not s.get("continue-on-error", False) for s in job["steps"])
    for name in ("create-release", "publish-to-pypi"):
        steps = jobs[name]["steps"]
        verify = next(
            i for i, s in enumerate(steps) if "sha256sum --check" in s.get("run", "")
        )
        publish = next(
            i
            for i, s in enumerate(steps)
            if any(
                action in s.get("uses", "")
                for action in ("action-gh-release@", "gh-action-pypi-publish@")
            )
        )
        assert verify < publish


def test_native_distribution_stays_suspended():
    """Neither a tag nor manual dispatch may publish unvalidated native assets."""
    workflow = yaml.safe_load((ROOT / ".github/workflows/packages.yml").read_text())
    assert set(workflow["on"]) == {"workflow_dispatch"}
    assert workflow["permissions"] == {"contents": "read"}
    assert set(workflow["jobs"]) == {"native-packages-suspended"}
    job = workflow["jobs"]["native-packages-suspended"]
    # Explicitly no token scopes (treesitter-chunker#507).
    assert job["permissions"] == {}
    assert not job.get("continue-on-error")
    assert len(job["steps"]) == 1
    step = job["steps"][0]
    assert set(step) == {"name", "run"}
    commands = step["run"].splitlines()
    assert len(commands) == 2
    assert commands[0].startswith('echo "::error::')
    assert "distribution is suspended for v5" in commands[0]
    assert commands[1] == "exit 1"


def _assert_pre_commit_matches_lock(repos: list[dict], packages: list[dict]) -> None:
    for tool, url, prefix, ids in (
        ("black", "https://github.com/psf/black", "", {"black"}),
        (
            "ruff",
            "https://github.com/astral-sh/ruff-pre-commit",
            "v",
            {"ruff", "ruff-check"},
        ),
    ):
        versions = [p["version"] for p in packages if p["name"] == tool]
        assert len(versions) == 1, f"Expected one lock entry for {tool}"
        matches = [repo for repo in repos if repo["repo"] == url]
        assert len(matches) == 1, f"Expected one pre-commit repo for {tool}"
        repo = matches[0]
        assert repo["rev"] == prefix + versions[0], tool
        hooks = [h for h in repo["hooks"] if h["id"] in ids]
        assert len(hooks) == 1, f"Expected one active {tool} hook"
        if tool == "ruff":
            assert hooks[0].get("args") == ["--exit-non-zero-on-fix"]


def test_pre_commit_black_and_ruff_pins_match_uv_lock():
    """Check the active hook definitions against the project lock offline."""
    from pre_commit.clientlib import load_config

    config = load_config(str(ROOT / ".pre-commit-config.yaml"))
    with (ROOT / "uv.lock").open("rb") as lock:
        packages = tomllib.load(lock)["package"]
    _assert_pre_commit_matches_lock(config["repos"], packages)


@pytest.mark.parametrize(
    ("tool", "change"),
    [
        ("black", {"rev": "24.3.0"}),
        ("black", {"rev": "v25.12.0"}),
        ("ruff", {"rev": "v0.3.4"}),
        ("ruff", {"rev": "0.12.5"}),
        ("black", {"repo": "https://github.com/psf/black-pre-commit-mirror"}),
        ("ruff", {"repo": "https://github.com/charliermarsh/ruff-pre-commit"}),
        ("black", {"hooks": []}),
        ("black", {"hooks": [{"id": "black-jupyter"}]}),
        ("ruff", {"hooks": []}),
        (
            "ruff",
            {"hooks": [{"id": "ruff-format", "args": ["--exit-non-zero-on-fix"]}]},
        ),
        ("ruff", {"hooks": [{"id": "ruff"}]}),
        ("ruff", {"hooks": [{"id": "ruff", "args": ["--fix"]}]}),
        (
            "ruff",
            {"hooks": [{"id": "ruff", "args": ["--fix", "--exit-non-zero-on-fix"]}]},
        ),
    ],
)
def test_pre_commit_lock_parity_rejects_mutations(tool, change):
    """Keep the controls independent of the checkout's YAML spelling and layout."""
    packages = [
        {"name": "black", "version": "25.12.0"},
        {"name": "ruff", "version": "0.12.5"},
    ]
    repos = {
        "black": {
            "repo": "https://github.com/psf/black",
            "rev": "25.12.0",
            "hooks": [{"id": "black"}],
        },
        "ruff": {
            "repo": "https://github.com/astral-sh/ruff-pre-commit",
            "rev": "v0.12.5",
            "hooks": [{"id": "ruff-check", "args": ["--exit-non-zero-on-fix"]}],
        },
    }
    _assert_pre_commit_matches_lock(list(repos.values()), packages)
    repos[tool].update(change)
    with pytest.raises(AssertionError):
        _assert_pre_commit_matches_lock(list(repos.values()), packages)


_CALL_RESOLUTION_FIXTURE_EXCLUDE = r"^tests/fixtures/call_resolution/"
_CALL_RESOLUTION_EXCLUDED_PATHS = (
    "tests/fixtures/call_resolution/root.py",
    "tests/fixtures/call_resolution/authored/py-cond-e/svc.py",
    "tests/fixtures/call_resolution/authored/py-import-as/app.py",
    "tests/fixtures/call_resolution/greenfield-r1/py-sameline/svc.py",
    "tests/fixtures/call_resolution/greenfield-r1/r9-py/tests/test_svc.py",
    "tests/fixtures/call_resolution/probe-r9/py/c.py",
    "tests/fixtures/call_resolution/probe-r9/py/pkg/__init__.py",
    "tests/fixtures/call_resolution/probe-r9/py/stub.pyi",
)
_CALL_RESOLUTION_INCLUDED_ADJACENT_PATHS = (
    "docs/generator.py",
    "tests/fixtures/call_resolution.py",
    "tests/fixtures/call_resolution_extra/svc.py",
    "tests/fixtures/boundary_ir/repos/python/app/formatting.py",
    "tests/fixtures/graph_same_span.py",
    "tests/test_call_resolution_fixture_collection.py",
    "tests/test_release_hygiene_policy.py",
    "other/tests/fixtures/call_resolution/svc.py",
    "chunker/boundary/_canon.py",
    "chunker/core.py",
    "cli/main.py",
    "scripts/run_ci_smoke.py",
    "tools/governed_group.py",
)
_HOOK_EXCLUDE_MUTATIONS = (
    ("exclude", None),
    ("exclude", ""),
    ("exclude", "^$"),
    ("exclude", r"^tests/fixtures/call_resolution/authored/"),
    ("exclude", r"^tests/fixtures/call_resolution/[^/]+$"),
    ("exclude", r"^tests/fixtures/call_resolution/.*\.py$"),
    ("exclude", r"^tests/fixtures/call_resolution"),
    ("exclude", r"tests/fixtures/call_resolution/"),
    ("exclude", r"call_resolution"),
    ("exclude", r"^tests/fixtures/"),
    ("exclude", r"^tests/"),
    ("exclude", r".*"),
    ("exclude", r"^(?:tests/fixtures/call_resolution/|docs/)"),
    ("files", r"^chunker/"),
    ("types", ["python"]),
    ("types_or", ["python"]),
    ("types_or", []),
    ("exclude_types", ["pyi"]),
)
_FIXTURE_EXCLUDE_MUTATIONS = [
    *(
        (target, key, value)
        for target in ("black", "isort")
        for key, value in _HOOK_EXCLUDE_MUTATIONS
    ),
    ("top", "exclude", _CALL_RESOLUTION_FIXTURE_EXCLUDE),
    ("top", "files", r"^chunker/"),
    ("ruff", "exclude", _CALL_RESOLUTION_FIXTURE_EXCLUDE),
    ("ruff", "files", r"^chunker/"),
    ("ruff-check", "exclude", _CALL_RESOLUTION_FIXTURE_EXCLUDE),
    ("ruff-check", "files", r"^chunker/"),
]


def _assert_pre_commit_fixture_exclude(config: dict) -> None:
    from pre_commit.commands.run import filter_by_include_exclude

    assert config.get("files", "") == "", "top-level pre-commit files must stay default"
    assert (
        config.get("exclude", "^$") == "^$"
    ), "fixture exclude must stay scoped to Black and isort, not top-level config"
    repos = config["repos"]
    for tool, repo_url, hook_id in (
        ("Black", "https://github.com/psf/black", "black"),
        ("isort", "https://github.com/pycqa/isort", "isort"),
    ):
        tool_repos = [r for r in repos if r["repo"] == repo_url]
        assert len(tool_repos) == 1, f"Expected one pre-commit repo for {hook_id}"
        tool_hooks = [h for h in tool_repos[0]["hooks"] if h["id"] == hook_id]
        assert len(tool_hooks) == 1, f"Expected one active {hook_id} hook"
        hook = tool_hooks[0]

        assert hook.get("files") in (None, ""), f"{tool} hook must not narrow files"
        for key in ("types", "types_or", "exclude_types"):
            assert key not in hook, f"{tool} hook must not override {key}"

        exclude = hook.get("exclude")
        assert isinstance(exclude, str) and exclude, f"{tool} hook must define exclude"
        files = hook.get("files") or ""
        assert (
            list(
                filter_by_include_exclude(
                    _CALL_RESOLUTION_EXCLUDED_PATHS, files, exclude
                )
            )
            == []
        ), f"{tool} exclude {exclude!r} missed pinned call_resolution fixtures"
        assert list(
            filter_by_include_exclude(
                _CALL_RESOLUTION_INCLUDED_ADJACENT_PATHS, files, exclude
            )
        ) == list(
            _CALL_RESOLUTION_INCLUDED_ADJACENT_PATHS
        ), f"{tool} exclude {exclude!r} over-excluded adjacent or non-fixture paths"
        assert (
            exclude == _CALL_RESOLUTION_FIXTURE_EXCLUDE
        ), f"{tool} hook exclude must be exactly {_CALL_RESOLUTION_FIXTURE_EXCLUDE!r}"

    for repo in repos:
        for hook in repo["hooks"]:
            if hook["id"] not in {"ruff", "ruff-check"}:
                continue
            assert hook.get("exclude") in (
                None,
                "^$",
            ), f"Unexpected exclude on Ruff hook {hook['id']!r}"
            assert hook.get("files") in (
                None,
                "",
            ), f"Unexpected files filter on Ruff hook {hook['id']!r}"


def test_pre_commit_black_and_isort_exclude_only_call_resolution_fixtures():
    """Black and isort skip pinned call_resolution fixtures without narrowing Ruff."""
    from pre_commit.clientlib import load_config

    config = load_config(str(ROOT / ".pre-commit-config.yaml"))
    _assert_pre_commit_fixture_exclude(config)


@pytest.mark.parametrize(("target", "key", "value"), _FIXTURE_EXCLUDE_MUTATIONS)
def test_pre_commit_black_and_isort_fixture_exclude_rejects_mutations(
    target, key, value
):
    """Reject missing, incomplete, overbroad, or mis-scoped fixture exclusions."""
    ruff_id = "ruff" if target == "ruff" else "ruff-check"
    repos = {
        "black": {
            "repo": "https://github.com/psf/black",
            "rev": "25.12.0",
            "hooks": [{"id": "black", "exclude": _CALL_RESOLUTION_FIXTURE_EXCLUDE}],
        },
        "isort": {
            "repo": "https://github.com/pycqa/isort",
            "rev": "5.13.0",
            "hooks": [{"id": "isort", "exclude": _CALL_RESOLUTION_FIXTURE_EXCLUDE}],
        },
        "ruff": {
            "repo": "https://github.com/astral-sh/ruff-pre-commit",
            "rev": "v0.12.5",
            "hooks": [{"id": ruff_id, "args": ["--exit-non-zero-on-fix"]}],
        },
    }
    config = {"files": "", "exclude": "^$", "repos": list(repos.values())}
    _assert_pre_commit_fixture_exclude(config)
    repo_key = "ruff" if target == "ruff-check" else target
    item = config if target == "top" else repos[repo_key]["hooks"][0]
    if value is None:
        del item[key]
    else:
        item[key] = value
    with pytest.raises(AssertionError):
        _assert_pre_commit_fixture_exclude(config)


# Ordinary matrix coverage controls (Consiliency/treesitter-chunker#981).
def _ordinary_matrix_yaml(
    axes: tuple[str, ...],
    includes: tuple[str, ...] = (),
    excludes: tuple[str, ...] = (),
) -> str:
    """Build a literal YAML matrix block from top-level axes and control rows."""
    lines = ["      matrix:\n"]
    lines.extend(f"        {axis}\n" for axis in axes)
    for control, rows in (("exclude", excludes), ("include", includes)):
        if not rows:
            continue
        lines.append(f"        {control}:\n")
        for row in rows:
            row_lines = row.splitlines()
            lines.append(f"          - {row_lines[0]}\n")
            lines.extend(f"            {item}\n" for item in row_lines[1:])
    return "".join(lines)


_ORDINARY_PY314 = 'python-version: "3.14"'
_ORDINARY_PY_AXIS = 'python-version: ["3.14"]'
_ORDINARY_OS_AXIS = "os: [ubuntu-latest, macos-latest]"
_ORDINARY_ARCH_AXIS = "arch: [x64, arm64]"
_ORDINARY_U = "os: ubuntu-latest"
_ORDINARY_M = "os: macos-latest"
_ORDINARY_META = f"{_ORDINARY_U}\nrunner: ubuntu-24.04"
_ORDINARY_U_314 = f"{_ORDINARY_U}\n{_ORDINARY_PY314}"
_ORDINARY_M_314 = f"{_ORDINARY_M}\n{_ORDINARY_PY314}"
_ORDINARY_DIAG_L = f"{_ORDINARY_U}\narch: x64\n{_ORDINARY_PY314}"
_ORDINARY_DIAG_R = f"{_ORDINARY_M}\narch: arm64\n{_ORDINARY_PY314}"
_ORDINARY_OFF_U = f"{_ORDINARY_U}\narch: arm64"
_ORDINARY_OFF_M = f"{_ORDINARY_M}\narch: x64"
_ORDINARY_V314 = {"python-version": "3.14"}
_ORDINARY_A314 = {"python-version": ["3.14"]}


def _isolated_baml_test_wheel() -> tuple[str, str]:
    baml_text = _workflow_texts()[_COMPANION]
    test_wheel_body = baml_text.split("\n  test-wheel:\n", 1)[1].split(
        "\n  publish:\n", 1
    )[0]
    isolated = f"name: test\non: push\njobs:\n  test-wheel:\n{test_wheel_body}"
    target_line = "          - target: windows-amd64"
    assert isolated.count(target_line) == 1
    return isolated, target_line


@pytest.mark.parametrize(
    ("axes", "inc", "exc", "expected_values"),
    [
        pytest.param(
            (_ORDINARY_OS_AXIS,),
            (_ORDINARY_U_314, _ORDINARY_M_314),
            (),
            ["3.14", "3.14"],
            id="explicit",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS,),
            (_ORDINARY_PY314, _ORDINARY_META),
            (),
            ["3.14"],
            id="unconditional",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS, _ORDINARY_ARCH_AXIS),
            (_ORDINARY_U_314, _ORDINARY_M_314),
            (),
            ["3.14", "3.14"],
            id="covered-by-os",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS, _ORDINARY_ARCH_AXIS),
            (_ORDINARY_DIAG_L, _ORDINARY_DIAG_R),
            (_ORDINARY_OFF_U, _ORDINARY_OFF_M),
            ["3.14", "3.14"],
            id="diagonal-only",
        ),
        pytest.param(
            (_ORDINARY_PY_AXIS, _ORDINARY_OS_AXIS),
            (_ORDINARY_META, _ORDINARY_M),
            (),
            ["3.14"],
            id="metadata",
        ),
        pytest.param(
            (_ORDINARY_PY_AXIS, _ORDINARY_OS_AXIS),
            (_ORDINARY_META, _ORDINARY_M_314),
            (_ORDINARY_M,),
            ["3.14", "3.14"],
            id="restored-version",
        ),
    ],
)
def test_ordinary_matrix_complete_coverage(
    axes: tuple[str, ...],
    inc: tuple[str, ...],
    exc: tuple[str, ...],
    expected_values: list[str],
):
    """Complete ordinary matrix coverage passes in both include orders."""
    for ordered_inc in (inc, inc[::-1]):
        matrix_body = _ordinary_matrix_yaml(axes, ordered_inc, exc)
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == expected_values
        _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == set()
        assert _literal_matrix_versions(job) == [(v, None) for v in expected_values]
        assert _text_offenders({"policy.yml": wf}) == []


@pytest.mark.parametrize(
    ("axes", "inc", "exc", "expected_values"),
    [
        pytest.param(
            (_ORDINARY_OS_AXIS,),
            (_ORDINARY_U_314, _ORDINARY_META),
            (),
            ["3.14", "None"],
            id="partial",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS, _ORDINARY_ARCH_AXIS),
            (_ORDINARY_DIAG_L, _ORDINARY_DIAG_R),
            (),
            ["3.14", "3.14", "None"],
            id="diagonal",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS, _ORDINARY_ARCH_AXIS),
            (_ORDINARY_DIAG_L, _ORDINARY_DIAG_R),
            (_ORDINARY_OFF_U,),
            ["3.14", "3.14", "None"],
            id="one-hole",
        ),
        pytest.param(
            (_ORDINARY_PY_AXIS, _ORDINARY_OS_AXIS),
            (_ORDINARY_META, "os: windows-latest"),
            (),
            ["3.14", "None"],
            id="extra-leg",
        ),
        pytest.param(
            (_ORDINARY_PY_AXIS, _ORDINARY_OS_AXIS),
            (_ORDINARY_META, _ORDINARY_M),
            (_ORDINARY_M,),
            ["3.14", "None"],
            id="reintroduced",
        ),
        pytest.param(
            (_ORDINARY_OS_AXIS,),
            (_ORDINARY_PY314, "os: windows-latest"),
            (),
            ["3.14", "None"],
            id="extra-after-global",
        ),
    ],
)
def test_ordinary_matrix_incomplete_coverage(
    axes: tuple[str, ...],
    inc: tuple[str, ...],
    exc: tuple[str, ...],
    expected_values: list[str],
):
    """Incomplete ordinary coverage fails setup-python and UV_PYTHON routes,
    while unreferenced matrices stay clean, in both include orders."""
    for ordered_inc in (inc, inc[::-1]):
        matrix_body = _ordinary_matrix_yaml(axes, ordered_inc, exc)
        wf = _policy_wf(matrix_body)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == expected_values
        ref_line = next(
            ln for ln, line in enumerate(wf.splitlines(), 1) if _MATRIX_PY in line
        )
        with pytest.raises(AssertionError, match="'None'"):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _literal_matrix_versions(job) is None
        assert _text_offenders({"policy.yml": wf}) == _matrix_ref_hits(ref_line)

        # Separate UV_PYTHON-only route with literal 3.14 setup.
        uv_wf = _policy_wf(matrix_body, setup='"3.14"', env=_UV_ENV)
        uv_docs, _ = _parsed_job(uv_wf)
        _assert_setup_python_versions_respect_floor(uv_docs)
        assert _below_floor_uses(uv_docs) == _BUILD_JOB_ONLY
        uv_line = next(
            ln for ln, line in enumerate(uv_wf.splitlines(), 1) if _MATRIX_PY in line
        )
        assert _text_offenders({"policy.yml": uv_wf}) == _matrix_ref_hits(
            uv_line, "UV_PYTHON"
        )

        # Unreferenced ordinary axis with literal 3.14 setup stays clean.
        unused_wf = _policy_wf(matrix_body, setup='"3.14"')
        unused_docs, _ = _parsed_job(unused_wf)
        _assert_setup_python_versions_respect_floor(unused_docs)
        assert _below_floor_uses(unused_docs) == set()
        assert _text_offenders({"policy.yml": unused_wf}) == []


@pytest.mark.parametrize(
    ("inc", "is_missing", "eol"),
    [
        pytest.param((_ORDINARY_U_314, _ORDINARY_META), True, "\n", id="incomplete-lf"),
        pytest.param(
            (_ORDINARY_U_314, _ORDINARY_META), True, "\r\n", id="incomplete-crlf"
        ),
        pytest.param((_ORDINARY_U_314, _ORDINARY_M_314), False, "\n", id="complete-lf"),
        pytest.param(
            (_ORDINARY_U_314, _ORDINARY_M_314), False, "\r\n", id="complete-crlf"
        ),
    ],
)
def test_ordinary_matrix_converted_job_id(
    inc: tuple[str, ...], is_missing: bool, eol: str
):
    """Converted job ID (`yes`): missing emits mismatch + 2 hits; complete emits mismatch only."""
    matrix_body = _ordinary_matrix_yaml((_ORDINARY_OS_AXIS,), inc)
    wf = _policy_wf(matrix_body, job="yes").replace("\n", eol)
    docs = {"policy.yml": yaml.safe_load(wf)}
    findings = _text_offenders({"policy.yml": wf})
    mismatch = [h for h in findings if "job names from the text" in h]
    ref_hits = [h for h in findings if "job names from the text" not in h]
    assert len(mismatch) == 1
    if is_missing:
        assert _below_floor_uses(docs) == {("policy.yml", True, None)}
        ref_line = next(
            ln for ln, line in enumerate(wf.splitlines(), 1) if _MATRIX_PY in line
        )
        assert ref_hits == [
            hit.replace("[build]", "[yes]") for hit in _matrix_ref_hits(ref_line)
        ]
    else:
        assert _below_floor_uses(docs) == set()
        assert ref_hits == []


def test_ordinary_matrix_baml_test_wheel_positive_control():
    """Real BAML test-wheel isolated positive control passes all routes."""
    isolated_baml, _ = _isolated_baml_test_wheel()
    baml_ok_docs = {_COMPANION: yaml.safe_load(isolated_baml)}
    _assert_setup_python_versions_respect_floor(baml_ok_docs)
    assert _below_floor_uses(baml_ok_docs) == set()
    assert _text_offenders({_COMPANION: isolated_baml}) == []


def test_ordinary_matrix_baml_test_wheel_unmatched_addition_fails():
    """Mutating BAML test-wheel to add an unmatched leg without version fails."""
    isolated_baml, target_line = _isolated_baml_test_wheel()
    mutated_baml = isolated_baml.replace(target_line, f"{target_line}-additional", 1)
    baml_bad_docs = {_COMPANION: yaml.safe_load(mutated_baml)}
    with pytest.raises(AssertionError, match="'None'"):
        _assert_setup_python_versions_respect_floor(baml_bad_docs)
    assert _below_floor_uses(baml_bad_docs) == {(_COMPANION, "test-wheel", None)}
    baml_hits = _text_offenders({_COMPANION: mutated_baml})
    assert any(
        "[test-wheel] computed or non-3.14 matrix python-version:" in hit
        for hit in baml_hits
    )


@pytest.mark.parametrize(
    ("matrix", "expected"),
    [
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "exclude": [{"os": "a"}]},
            ["3.14", "None"],
            id="total-exclusion-fails",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "exclude": [{"os": "a"}],
                "include": [{"os": "a"}],
            },
            ["3.14", "None"],
            id="unversioned-restoration-fails",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "exclude": [{"os": "a"}],
                "include": [_ORDINARY_V314],
            },
            ["3.14", "3.14"],
            id="versioned-restoration-passes",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "exclude": [{"os": "a"}],
                "include": [{"os": "a", **_ORDINARY_V314}, {"os": "a", "tag": "x"}],
            },
            ["3.14", "3.14", "None"],
            id="standalone-leg-cannot-borrow-prior-include",
        ),
    ],
)
def test_ordinary_matrix_total_exclusion_and_restoration(
    matrix: dict[str, object], expected: list[str]
):
    """Total exclusion fails; versioned restoration passes; unversioned or extra unversioned fails."""
    job = {"strategy": {"matrix": matrix}}
    assert _matrix_values(job, "python-version") == expected


def test_ordinary_matrix_empty_exclude_list_valid_and_empty_row_fails():
    """An empty list `exclude: []` is valid; an empty row in `exclude: [{}]` fails closed."""
    empty_list_job = {
        "strategy": {"matrix": {**_ORDINARY_A314, "os": ["a"], "exclude": []}}
    }
    assert _matrix_values(empty_list_job, "python-version") == ["3.14"]
    assert _literal_matrix_versions(empty_list_job) == [("3.14", None)]

    empty_row_job = {
        "strategy": {"matrix": {**_ORDINARY_A314, "os": ["a"], "exclude": [{}]}}
    }
    assert _matrix_values(empty_row_job, "python-version") == ["3.14", "None"]
    assert _literal_matrix_versions(empty_row_job) is None

    empty_row_with_include_job = {
        "strategy": {
            "matrix": {
                **_ORDINARY_A314,
                "os": ["a"],
                "exclude": [{}],
                "include": [_ORDINARY_V314],
            }
        }
    }
    assert _matrix_values(empty_row_with_include_job, "python-version") == [
        "3.14",
        "3.14",
        "None",
    ]
    assert _literal_matrix_versions(empty_row_with_include_job) is None


@pytest.mark.parametrize(
    ("matrix", "expected", "literal_pairs"),
    [
        pytest.param(
            {
                "os": ["a", "b"],
                "include": [{"os": "a", **_ORDINARY_V314}],
                "exclude": [{"os": "b", "arch": "x"}],
            },
            ["3.14", "None"],
            None,
            id="unknown-dim-cannot-mask-hole",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "include": [{"tag": "x"}],
                "exclude": [{"flavor": "no-match"}],
            },
            ["3.14", "None"],
            None,
            id="unknown-dim-denies-coverage",
        ),
        pytest.param(
            {
                "python-version": ["3.13", "3.14"],
                "os": ["a"],
                "exclude": [{"python-version": "3.13"}],
            },
            ["3.13", "3.14"],
            [("3.13", None), ("3.14", None)],
            id="excluded-bad-top-value-still-checked",
        ),
    ],
)
def test_ordinary_matrix_unknown_exclude_dimension_and_bad_top_value(
    matrix: dict[str, object],
    expected: list[str],
    literal_pairs: list[tuple[str, str | None]] | None,
):
    """Non-axis exclusions deny coverage and excluded top values stay visible."""
    job = {"strategy": {"matrix": matrix}}
    assert _matrix_values(job, "python-version") == expected
    assert _literal_matrix_versions(job) == literal_pairs


@pytest.mark.parametrize(
    "raw_exclude",
    [
        pytest.param("null", id="null"),
        pytest.param("false", id="false"),
        pytest.param("0", id="zero"),
        pytest.param('""', id="empty-string"),
        pytest.param('"bad"', id="string"),
        pytest.param("{os: a}", id="mapping"),
        pytest.param("${{ vars.EXCL }}", id="expression"),
        pytest.param('["bad"]', id="non-mapping-item"),
    ],
)
def test_ordinary_matrix_malformed_exclude_fails_closed(raw_exclude: str):
    """Malformed exclude shapes fail closed while preserving earlier observations."""
    for top_ver, exp_vals in (
        ('["3.14"]', ["3.14", "None"]),
        ('["3.13"]', ["3.13", "None"]),
    ):
        matrix_body = (
            f"      matrix:\n        python-version: {top_ver}\n"
            f"        exclude: {raw_exclude}\n"
        )
        wf = _policy_wf(matrix_body, jobs=_LATER_PY312)
        docs, job = _parsed_job(wf)
        assert _matrix_values(job, "python-version") == exp_vals
        with pytest.raises(AssertionError):
            _assert_setup_python_versions_respect_floor(docs)
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY
        assert _literal_matrix_versions(job) is None
        findings = _text_offenders({"policy.yml": wf})
        assert any("computed or non-3.14 matrix python-version" in f for f in findings)
        assert any("[later] python3.N:" in f for f in findings)


@pytest.mark.parametrize(
    ("matrix", "bad"),
    [
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "OS": ["b"]},
            True,
            id="axis-casefold-collision",
        ),
        pytest.param(
            {**_ORDINARY_A314, "Python-Version": ["3.14"]},
            True,
            id="python-version-casefold-collision",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "Include": ["x"]},
            True,
            id="include-control-casefold",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "Exclude": ["x"]},
            True,
            id="exclude-control-casefold",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "${{ vars.K }}": ["x"]},
            True,
            id="computed-axis-name",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "include": [{"OS": "a"}]},
            True,
            id="include-axis-casefold",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "include": [{"tag": "x"}, {"TAG": "y"}],
            },
            True,
            id="include-row-casefold-collision",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a"],
                "include": [{"tag": "x"}, {"tag": "y"}],
            },
            False,
            id="include-repeated-exact-key-valid",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "include": [{"${{ vars.K }}": "x"}]},
            True,
            id="include-computed-key",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "include": [{1: "x"}]},
            True,
            id="include-non-string-key",
        ),
        pytest.param(
            {**_ORDINARY_A314, "os": ["a"], "exclude": [{"OS": "a"}]},
            True,
            id="exclude-axis-casefold",
        ),
    ],
)
def test_ordinary_matrix_key_name_validation(matrix: dict[str, object], bad: bool):
    """Casefold collisions, computed names and non-string row keys fail closed."""
    job = {"strategy": {"matrix": matrix}}
    values = _matrix_values(job, "python-version")
    assert ("None" in values) == bad, (matrix, values)
    assert (_literal_matrix_versions(job) is None) == bad, (matrix, values)


@pytest.mark.parametrize(
    ("matrix", "bad"),
    [
        pytest.param(
            {**_ORDINARY_A314, "n": list(range(300))},
            False,
            id="no-controls-300-covered",
        ),
        pytest.param(
            {**_ORDINARY_A314, "n": list(range(300)), "include": [], "exclude": []},
            False,
            id="empty-controls-300-covered",
        ),
        pytest.param(
            {"n": list(range(300))},
            True,
            id="no-controls-300-missing-key",
        ),
    ],
)
def test_ordinary_matrix_no_controls_fast_path(matrix: dict[str, object], bad: bool):
    """No-controls fast path applies no size cap when include/exclude are absent or empty."""
    job = {"strategy": {"matrix": matrix}}
    values = _matrix_values(job, "python-version")
    assert ("None" in values) == bad, (matrix, values)
    assert (_literal_matrix_versions(job) is None) == bad, (matrix, values)


@pytest.mark.parametrize(
    ("matrix", "bad"),
    [
        pytest.param(
            {
                **_ORDINARY_A314,
                "n": list(range(256)),
                "include": [{"tag": i} for i in range(64)],
            },
            False,
            id="work-limit-16384-ok",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "n": list(range(256)),
                "include": [{"tag": i} for i in range(65)],
            },
            True,
            id="work-limit-16385-fails",
        ),
        pytest.param(
            {**_ORDINARY_A314, "n": list(range(257)), "include": [{"tag": 0}]},
            True,
            id="product-limit-257-fails",
        ),
        pytest.param(
            {**_ORDINARY_A314, "n": [0], "include": [{"tag": i} for i in range(256)]},
            False,
            id="control-limit-256-ok",
        ),
        pytest.param(
            {**_ORDINARY_A314, "n": [0], "include": [{"tag": i} for i in range(257)]},
            True,
            id="control-limit-257-fails",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                **{f"d{i}": ["x"] for i in range(32)},
                "include": [{f"d{i}": "x" for i in range(32)}],
            },
            False,
            id="matched-dims-32-ok",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                **{f"d{i}": ["x"] for i in range(33)},
                "include": [{f"d{i}": "x" for i in range(33)}],
            },
            True,
            id="matched-dims-33-fails",
        ),
    ],
)
def test_ordinary_matrix_control_bounds(matrix: dict[str, object], bad: bool):
    """With-controls proof enforces 256 product, 256 controls, 16384 work and 32 matched dims."""
    job = {"strategy": {"matrix": matrix}}
    values = _matrix_values(job, "python-version")
    assert ("None" in values) == bad, (matrix, values)
    assert (_literal_matrix_versions(job) is None) == bad, (matrix, values)


def test_ordinary_matrix_unreferenced_budget_excess_clean():
    """Budget excess on an unreferenced matrix produces no failure."""
    unused_big = {
        "policy.yml": {
            "jobs": {
                "build": {
                    "strategy": {
                        "matrix": {
                            "n": list(range(257)),
                            "include": [{"tag": 0}],
                        }
                    },
                    "steps": [
                        {
                            "uses": "actions/setup-python@v6",
                            "with": {"python-version": "3.14"},
                        }
                    ],
                }
            }
        }
    }
    _assert_setup_python_versions_respect_floor(unused_big)
    assert _below_floor_uses(unused_big) == set()


@pytest.mark.parametrize(
    ("matrix", "bad"),
    [
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, 2], "include": [{"shard": 1}]},
            False,
            id="matched-int-ok",
        ),
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, 2], "include": [{"shard": True}]},
            True,
            id="matched-bool-fails",
        ),
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, 2], "include": [{"shard": 1.0}]},
            True,
            id="matched-float-fails",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "shard": [1, 2],
                "include": [{"shard": "1", **_ORDINARY_V314}],
            },
            True,
            id="matched-str-against-int-fails",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "shard": [1, 2],
                "include": [{"shard": "${{ vars.x }}", **_ORDINARY_V314}],
            },
            True,
            id="matched-expr-against-int-fails",
        ),
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, "2"], "include": [{"shard": 1}]},
            True,
            id="mixed-int-str-axis-fails",
        ),
        pytest.param(
            {**_ORDINARY_A314, "shard": [True, False], "include": [{"tag": "ok"}]},
            False,
            id="unmatched-bool-axis-preserved",
        ),
        pytest.param(
            {**_ORDINARY_A314, "cfg": [{"k": "v"}], "include": [{"tag": "ok"}]},
            False,
            id="unmatched-object-axis-preserved",
        ),
    ],
)
def test_ordinary_matrix_matched_scalar_types(matrix: dict[str, object], bad: bool):
    """Matched dimensions require uniform literal strings or strict ints; unmatched bool/object axes survive."""
    job = {"strategy": {"matrix": matrix}}
    values = _matrix_values(job, "python-version")
    assert ("None" in values) == bad, (matrix, values)
    assert (_literal_matrix_versions(job) is None) == bad, (matrix, values)


def test_ordinary_matrix_missing_arbitrary_key():
    """Missing arbitrary interpreter key (`${{ matrix.py }}`) fails closed."""
    arb_job = {
        "strategy": {
            "matrix": {
                "os": ["a", "b"],
                "include": [{"os": "a", "py": "3.14"}],
            }
        },
        "steps": [
            {
                "uses": "actions/setup-python@v6",
                "with": {"python-version": "${{ matrix.py }}"},
            }
        ],
    }
    arb_docs = {"policy.yml": {"jobs": {"build": arb_job}}}
    assert _matrix_values(arb_job, "py") == ["3.14", "None"]
    assert _shared_version(_resolve(arb_job, "${{ matrix.py }}")) is None
    with pytest.raises(AssertionError, match="'None'"):
        _assert_setup_python_versions_respect_floor(arb_docs)
    assert _below_floor_uses(arb_docs) == _BUILD_JOB_ONLY


@pytest.mark.parametrize(
    ("missing", "mode"),
    [
        pytest.param(False, "setup", id="complete-setup"),
        pytest.param(False, "pin", id="complete-pin"),
        pytest.param(False, "same", id="complete-same"),
        pytest.param(True, "setup", id="incomplete-setup"),
        pytest.param(True, "pin", id="incomplete-pin"),
        pytest.param(True, "same", id="incomplete-same"),
    ],
)
def test_ordinary_matrix_companion_pin_controls(missing: bool, mode: str):
    """Companion pins (source & wheel) enforce ordinary matrix coverage on setup and UV_PYTHON."""
    for role in ("source", "wheel"):
        setup = "3.12" if mode == "pin" else _MATRIX_PY
        pin = "3.12" if mode == "setup" else _MATRIX_PY
        inputs, _ = _companion_uv_docs(role, setup=setup, step={"UV_PYTHON": pin})
        job = inputs[_COMPANION]["jobs"][role]
        job["strategy"] = {
            "matrix": {
                "os": ["a", "b"],
                "include": [
                    {"os": item, "python-version": "3.12"}
                    for item in ("a" if missing else "ab")
                ],
            }
        }
        matrix_values = ["3.12", "None" if missing else "3.12"]
        assert _resolve(job, setup) == (["3.12"] if mode == "pin" else matrix_values)
        assert _resolve(job, pin) == (["3.12"] if mode == "setup" else matrix_values)
        if missing and mode != "pin":
            with pytest.raises(AssertionError, match="'None'"):
                _assert_setup_python_versions_respect_floor(inputs)
        else:
            _assert_setup_python_versions_respect_floor(inputs)
        if missing and mode != "same":
            assert _first_failure(_assert_uv_jobs_pin_uv_python, inputs) == (
                f"{_COMPANION}:{role} runs uv on Python {setup} without UV_PYTHON"
            )
        else:
            _assert_uv_jobs_pin_uv_python(inputs)


def test_ordinary_matrix_non_exempt_source_job_denied():
    """Non-exempt workflow job named `source` cannot use 3.12 ordinary matrix."""
    non_exempt_docs = {
        "policy.yml": {
            "jobs": {
                "source": {
                    "strategy": {
                        "matrix": {
                            "os": ["a", "b"],
                            "include": [
                                {"os": "a", "python-version": "3.12"},
                                {"os": "b", "python-version": "3.12"},
                            ],
                        }
                    },
                    "steps": [
                        {
                            "uses": "actions/setup-python@v6",
                            "with": {"python-version": _MATRIX_PY},
                        }
                    ],
                }
            }
        }
    }
    with pytest.raises(AssertionError):
        _assert_setup_python_versions_respect_floor(non_exempt_docs)


@pytest.mark.parametrize(
    ("val", "extra_row", "expected_inv"),
    [
        pytest.param("3.14", None, {("policy.yml", "build", None)}, id="hole-only-314"),
        pytest.param(
            "3.13",
            None,
            {("policy.yml", "build", "linux"), ("policy.yml", "build", None)},
            id="labeled-313-plus-hole",
        ),
        pytest.param(
            "3.13",
            {"os": "a", "runner": "ubuntu-24.04"},
            {("policy.yml", "build", None)},
            id="mixed-label-fallback",
        ),
    ],
)
def test_ordinary_matrix_family_inventory(
    val: str,
    extra_row: dict[str, str] | None,
    expected_inv: set[tuple[str, str, str | None]],
):
    """Independent family inventory preserves labeled rows, synthetic holes and mixed-label fallback."""
    inc_rows = [{"os": "a", "python-version": val, "platform-family": "linux"}]
    if extra_row is not None:
        inc_rows.append(extra_row)
    fam_docs = {
        "policy.yml": {
            "jobs": {
                "build": {
                    "strategy": {"matrix": {"os": ["a", "b"], "include": inc_rows}},
                    "steps": [
                        {
                            "uses": "actions/setup-python@v6",
                            "with": {"python-version": _MATRIX_PY},
                        }
                    ],
                }
            }
        }
    }
    assert _below_floor_uses(fam_docs) == expected_inv


def test_ordinary_matrix_text_cache_isolation(tmp_path, monkeypatch):
    """Text cache isolates return lists and scans each uncached ordinary workflow once."""
    scanned: list[str] = []
    real_job_spans = _job_spans

    def count_spans(text: str) -> dict[str, tuple[int, int]]:
        scanned.append(text)
        return real_job_spans(text)

    monkeypatch.setattr(sys.modules[__name__], "_job_spans", count_spans)
    marker = f"# {tmp_path.name}\n"
    partial_wf = (
        _policy_wf(
            _ordinary_matrix_yaml(
                (_ORDINARY_OS_AXIS,), (_ORDINARY_U_314, _ORDINARY_META)
            )
        )
        + marker
    )
    complete_wf = (
        _policy_wf(
            _ordinary_matrix_yaml(
                (_ORDINARY_OS_AXIS,), (_ORDINARY_U_314, _ORDINARY_M_314)
            )
        )
        + marker
    )
    ref_line = next(
        ln for ln, line in enumerate(partial_wf.splitlines(), 1) if _MATRIX_PY in line
    )
    expected_hits = _matrix_ref_hits(ref_line)
    _workflow_text_offenders.cache_clear()
    try:
        first = _text_offenders({"policy.yml": partial_wf})
        assert first == expected_hits
        first.clear()
        assert _text_offenders({"policy.yml": partial_wf}) == expected_hits
        assert _text_offenders({"policy.yml": complete_wf}) == []
        assert _text_offenders({"other.yml": partial_wf}) == [
            line.replace("policy.yml:", "other.yml:", 1) for line in expected_hits
        ]
        assert _text_offenders({"policy.yml": partial_wf}) == expected_hits
        assert scanned == [partial_wf, complete_wf, partial_wf]
        info = _workflow_text_offenders.cache_info()
        assert (info.misses, info.hits) == (3, 2)
    finally:
        _workflow_text_offenders.cache_clear()


@pytest.mark.parametrize("role", ["source", "wheel"])
@pytest.mark.parametrize("reverse", [False, True], ids=["setup-first", "pin-first"])
@pytest.mark.parametrize(
    ("matrix", "other", "values", "valid"),
    [
        pytest.param({"os": ["a"]}, "${{ matrix.pin }}", ["None"], False, id="absent"),
        pytest.param(
            {"os": ["a"], "exclude": [{"os": "a"}]},
            "${{ matrix.pin }}",
            ["None"],
            False,
            id="absent-after-exclusion",
        ),
        pytest.param(
            {
                "os": ["a"],
                "python-version": ["3.12"],
                "pin": ["3.12"],
                "exclude": [{"os": "a"}],
            },
            "${{ matrix.pin }}",
            ["3.12", "None"],
            False,
            id="all-versioned-legs-excluded",
        ),
        pytest.param(
            {"os": ["a"], "include": [{"python-version": "3.12.0", "pin": "3.12.0"}]},
            "${{ matrix.pin }}",
            ["3.12.0"],
            False,
            id="invalid-singletons",
        ),
        pytest.param(
            {"os": ["a"], "include": [{"python-version": "3.12", "pin": "3.12"}]},
            "${{ matrix.pin }}",
            ["3.12"],
            True,
            id="valid-singletons",
        ),
        pytest.param(
            {"os": ["a"], "include": [{"python-version": "3.12"}]},
            "3.12",
            ["3.12"],
            True,
            id="valid-literal-and-matrix",
        ),
    ],
)
def test_ordinary_matrix_companion_equal_resolutions(
    role: str,
    reverse: bool,
    matrix: dict[str, object],
    other: str,
    values: list[str],
    valid: bool,
):
    """Differing inputs with equal resolved lists must still prove a valid pin."""
    setup, pin = (other, _MATRIX_PY) if reverse else (_MATRIX_PY, other)
    docs, _ = _companion_uv_docs(role, setup=setup, step={"UV_PYTHON": pin})
    job = docs[_COMPANION]["jobs"][role]
    job["strategy"] = {"matrix": matrix}

    assert _resolve(job, setup) == values
    assert _resolve(job, pin) == values
    setup_failure = None if valid else repr((_COMPANION, role, values[-1]))
    pin_failure = (
        None
        if valid
        else f"{_COMPANION}:{role} runs uv on Python {setup} without UV_PYTHON"
    )
    assert _first_failure(_assert_setup_python_versions_respect_floor, docs) == (
        setup_failure
    )
    assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == pin_failure
    assert _below_floor_uses(docs) == set(BELOW_FLOOR_ALLOWED)


@pytest.mark.parametrize(
    ("matrix", "expected", "literal_pairs"),
    [
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, 2], "exclude": [{"shard": True}]},
            ["3.14", "None"],
            None,
            id="bool-v-int",
        ),
        pytest.param(
            {**_ORDINARY_A314, "shard": [1, 2], "exclude": [{"shard": "1"}]},
            ["3.14", "None"],
            None,
            id="str-v-int",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a", "b"],
                "exclude": [{"os": "${{ vars.OS }}"}],
            },
            ["3.14", "None"],
            None,
            id="exclude-expr",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a", "${{ vars.OS }}"],
                "include": [{"os": "a", "tag": "ok"}],
            },
            ["3.14", "None"],
            None,
            id="axis-expr",
        ),
        pytest.param(
            {
                **_ORDINARY_A314,
                "os": ["a", "b"],
                "include": [{"os": "${{ vars.OS }}", **_ORDINARY_V314}],
            },
            ["3.14", "3.14", "None"],
            None,
            id="include-expr",
        ),
        pytest.param(
            {
                "os": ["a", "b"],
                "include": [{**_ORDINARY_V314, "tag": "x"}],
                "exclude": [{"os": "a", "tag": "x"}],
            },
            ["3.14", "None"],
            None,
            id="mixed-unknown",
        ),
        pytest.param(
            {
                "os": ["a", "b"],
                "include": [{**_ORDINARY_V314, "tag": "x"}],
                "exclude": [{"os": "c"}],
            },
            ["3.14"],
            [("3.14", None)],
            id="declared-unmatched",
        ),
    ],
)
def test_ordinary_matrix_exclusion_and_expression_controls(
    matrix: dict[str, object],
    expected: list[str],
    literal_pairs: list[tuple[str, str | None]] | None,
):
    """Keep explicit observations and require valid literal matrix matches."""
    job = {"strategy": {"matrix": matrix}}
    assert _matrix_values(job, "python-version") == expected
    assert _literal_matrix_versions(job) == literal_pairs


def test_ordinary_matrix_empty_include_after_total_exclusion():
    """An empty include adds an unversioned leg after all originals are excluded."""
    includes = (_ORDINARY_PY314, "{}")
    for ordered_includes in (includes, includes[::-1]):
        matrix_body = _ordinary_matrix_yaml(("os: [a]",), ordered_includes, ("os: a",))
        docs, job = _parsed_job(_policy_wf(matrix_body))

        assert _matrix_values(job, "python-version") == ["3.14", "None"]
        assert _literal_matrix_versions(job) is None
        failure = _first_failure(_assert_setup_python_versions_respect_floor, docs)
        assert failure == "('policy.yml', 'build', 'None')"
        assert _below_floor_uses(docs) == _BUILD_JOB_ONLY


@pytest.mark.parametrize("role", ["source", "wheel"])
@pytest.mark.parametrize(
    ("matrix", "versions"),
    [
        pytest.param(
            {
                "target": ["a", "b", "c"],
                "include": [
                    {"target": "a", "python-version": "3.12"},
                    {"target": "b", "python-version": "3.12"},
                ],
            },
            ["3.12", "3.12", "None"],
            id="sparse-two-of-three",
        ),
        pytest.param(
            {
                "target": ["a", "b"],
                "python-version": ["3.12", "3.12"],
                "include": [{"target": "c", "arch": "x64"}],
            },
            ["3.12", "3.12", "None"],
            id="conflicting-addition",
        ),
        pytest.param(
            {
                "target": ["a", "b"],
                "python-version": ["3.12", "3.12"],
                "include": [{"target": "b", "arch": "x64"}],
            },
            ["3.12", "3.12"],
            id="matched-metadata",
        ),
        pytest.param(
            {
                "target": ["a"],
                "python-version": ["3.12", "3.12"],
                "exclude": [{"target": "a"}],
            },
            ["3.12", "3.12", "None"],
            id="total-exclusion",
        ),
        pytest.param(
            {
                "target": ["a"],
                "python-version": ["3.12", "3.12"],
                "exclude": [{"target": "a"}],
                "include": [{"target": "a", "python-version": "3.12"}],
            },
            ["3.12", "3.12", "3.12"],
            id="versioned-restoration",
        ),
    ],
)
def test_ordinary_matrix_companion_repeated_pin_coverage(
    role: str, matrix: dict[str, object], versions: list[str]
):
    """Repeated constants match only with coverage on the matrix side."""
    missing = "None" in versions
    for setup, pin in ((_MATRIX_PY, "3.12"), ("3.12", _MATRIX_PY)):
        docs, _ = _companion_uv_docs(role, setup=setup, step={"UV_PYTHON": pin})
        job = docs[_COMPANION]["jobs"][role]
        job["strategy"] = {"matrix": matrix}

        assert _resolve(job, _MATRIX_PY) == versions
        pin_failure = (
            f"{_COMPANION}:{role} runs uv on Python {setup} without UV_PYTHON"
            if missing
            else None
        )
        setup_failure = (
            repr((_COMPANION, role, "None"))
            if missing and setup == _MATRIX_PY
            else None
        )
        assert _first_failure(_assert_uv_jobs_pin_uv_python, docs) == pin_failure
        assert _first_failure(_assert_setup_python_versions_respect_floor, docs) == (
            setup_failure
        )
        assert _below_floor_uses(docs) == set(BELOW_FLOOR_ALLOWED)
