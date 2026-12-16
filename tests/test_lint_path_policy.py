"""Canonical lint/format path list and Ruff/Black discovery policy (IF-0-CIFAST-1).

treesitter-chunker#517: recursive Ruff discovery skipped the tracked
``chunker/build`` sources. The repository ``.gitignore`` entry ``build/`` and
the ``[tool.ruff]`` ``exclude`` entry ``"build"`` both match any directory named
``build``, so ``ruff check chunker/`` never saw ``chunker/build/*.py``. Ruff
does not apply its exclusions to a path named on the command line
(``force-exclude`` is unset), so listing ``chunker/build/`` explicitly covers
the package.

treesitter-chunker#566: Black skips ``build/`` during directory recursion
through three independent rules (``.gitignore``, ``[tool.black] extend-exclude``,
and Black's built-in default exclude), so passing ``chunker/build/`` still
selects zero files. Listing the tracked ``chunker/build`` Python files as
literal operands bypasses directory-recursion exclusions while keeping
``force-exclude`` active on ``chunker/boundary/_canon.py`` and keeping
untracked generated files ignored.

treesitter-chunker#900: enroll ``scripts/`` in the canonical Ruff command so
tracked repository scripts receive the same Ruff lint coverage as Black format
coverage.

CI, release validation, CONTRIBUTING.md and the release checklist must run
exactly these commands.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from unittest.mock import patch

import black
import pytest
from click.testing import CliRunner

ROOT = Path(__file__).resolve().parents[1]
UV_PREFIX = "uv run --locked --all-extras"

GOVERNED_TOOLS = (
    "tools/governed_group.py",
    "tools/governed_scope.py",
    "tools/sync_governed_test_transport.py",
)
RUFF_PATHS = (
    "chunker/",
    "chunker/build/",
    "cli/",
    "tests/",
    "scripts/",
    *GOVERNED_TOOLS,
)
RUFF_ARGS = (
    *RUFF_PATHS,
    "--exclude",
    "archive",
    "--exclude",
    "logs",
    "--exclude",
    "site",
)
BLACK_PATHS = (
    "chunker/",
    "chunker/build/__init__.py",
    "chunker/build/builder.py",
    "chunker/build/platform.py",
    "chunker/build/system.py",
    "cli/",
    "tests/",
    "scripts/",
    *GOVERNED_TOOLS,
)
# Byte-pinned fixture trees that [tool.ruff] excludes on purpose: they are
# inputs, not project code (treesitter-chunker#682).
RUFF_EXCLUDED_FIXTURE_ROOTS = ("tests/fixtures/call_resolution",)

# Independent discovery oracle: spelled as literal roots and tool paths so
# coordinated edits to the command mirrors or canonical tuples cannot hide an
# omitted directory or governed tool (treesitter-chunker#566).
OWNED_ROOTS: dict[str, tuple[str, ...]] = {
    "black": ("chunker/", "cli/", "tests/", "scripts/"),
    "ruff": ("chunker/", "cli/", "tests/", "scripts/"),
}
OWNED_TOOL_FILES = (
    "tools/governed_group.py",
    "tools/governed_scope.py",
    "tools/sync_governed_test_transport.py",
)
EXEMPT_PREFIXES = ("tests/fixtures/call_resolution/",)
BLACK_EXEMPT_FILES = frozenset({"chunker/boundary/_canon.py"})

CANONICAL_RUFF = f"{UV_PREFIX} ruff check {' '.join(RUFF_ARGS)}"
CANONICAL_BLACK = f"{UV_PREFIX} black --check {' '.join(BLACK_PATHS)}"

COMMAND_FILES = (
    ".github/workflows/ci.yml",
    ".github/workflows/release.yml",
    "CONTRIBUTING.md",
    "docs/development/RELEASE_CHECKLIST.md",
)

# A deliberate violation: Ruff F401 (unused import) at the appended line.
PROBE_IMPORT = "import json as _lint_probe_unused\n"
# A deliberate formatting violation: valid Python that Black must flag.
PROBE_FORMAT = "ci_format_probe=  1\n"


def _command_lines(relative: str, tool: str) -> list[str]:
    text = (ROOT / relative).read_text(encoding="utf-8")
    marker = f"{UV_PREFIX} {tool} "
    return [
        # Markdown lists wrap commands in inline code; drop the backticks.
        line[line.index(marker) :].strip().rstrip("`")
        for line in text.splitlines()
        if marker in line
    ]


def _ci_args(tool: str, subcommand: str) -> list[str]:
    lines = _command_lines(".github/workflows/ci.yml", f"{tool} {subcommand}")
    assert len(lines) == 1, f"expected one CI {tool} {subcommand} line, got {lines!r}"
    prefix = f"{UV_PREFIX} {tool} "
    assert lines[0].startswith(prefix)
    return shlex.split(lines[0].removeprefix(prefix))


@pytest.mark.parametrize("relative", COMMAND_FILES)
def test_lint_and_format_commands_match_canonical_list(relative: str) -> None:
    """Every documented or automated lint/format command uses IF-0-CIFAST-1."""
    assert _command_lines(relative, "ruff check") == [CANONICAL_RUFF]
    assert _command_lines(relative, "black --check") == [CANONICAL_BLACK]


def _ruff(*args: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "ruff", *args],
        capture_output=True,
        check=False,
        cwd=cwd,
        text=True,
        timeout=120,
    )


def _black(
    *args: str,
    cwd: Path,
    cache_dir: Path,
) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["BLACK_CACHE_DIR"] = str(cache_dir)
    env["BLACK_NUM_WORKERS"] = "1"
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "black", *args],
        capture_output=True,
        check=False,
        cwd=cwd,
        env=env,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def _tracked(*pathspecs: str, cwd: Path = ROOT) -> list[str]:
    result = subprocess.run(
        ["git", "ls-files", "-z", "--", *pathspecs],
        capture_output=True,
        check=True,
        cwd=cwd,
        timeout=60,
    )
    return [os.fsdecode(item) for item in result.stdout.split(b"\0") if item]


def _expected_sources(tool: str) -> set[str]:
    """Return tracked Python sources that ``tool`` must discover in CI."""
    roots = OWNED_ROOTS[tool]
    tool_files = frozenset(OWNED_TOOL_FILES)
    exempt_files = BLACK_EXEMPT_FILES if tool == "black" else frozenset()
    return {
        path
        for path in _tracked()
        if path.endswith((".py", ".pyi"))
        and (path.startswith(roots) or path in tool_files)
        and not path.startswith(EXEMPT_PREFIXES)
        and path not in exempt_files
    }


def test_every_tracked_ci_python_source_reaches_black(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CI Black command discovers every tracked Python source in its scope."""
    monkeypatch.chdir(ROOT)
    expected = _expected_sources("black")
    assert {
        path for path in expected if path.startswith("chunker/build/")
    }, "expected tracked chunker/build sources"
    tracked = {path for path in _tracked() if path.endswith((".py", ".pyi"))}
    black_args = _ci_args("black", "--check")

    with patch("black.concurrency.reformat_many") as dispatch:
        result = CliRunner().invoke(black.main, black_args, catch_exceptions=False)
        assert result.exit_code == 0, result.output
        dispatch.assert_called_once()
        seen = {
            Path(path).resolve().relative_to(ROOT).as_posix()
            for path in dispatch.call_args.kwargs["sources"]
        }

    selected = seen & tracked
    missing = sorted(expected - selected)
    extra = sorted(selected - expected)
    assert selected == expected, (
        f"CI Black discovery mismatch: missing={missing}, extra={extra}. "
        f"Add each missing path to the Black command in {', '.join(COMMAND_FILES)} "
        f"and to BLACK_PATHS."
    )


def test_every_tracked_python_source_under_listed_roots_reaches_ruff() -> None:
    """The canonical Ruff command discovers each tracked file it is meant to see."""
    expected = _expected_sources("ruff")
    assert {
        path for path in expected if path.startswith("chunker/build/")
    }, "expected tracked chunker/build sources"
    assert {
        path for path in expected if path.startswith("scripts/")
    }, "expected tracked scripts sources"
    tracked = {path for path in _tracked() if path.endswith((".py", ".pyi"))}
    excluded = tuple(f"{root}/" for root in RUFF_EXCLUDED_FIXTURE_ROOTS)

    ruff_args = _ci_args("ruff", "check")
    result = _ruff(*ruff_args, "--show-files", "--no-cache", cwd=ROOT)
    assert result.returncode == 0, result.stderr
    shown = {
        Path(line).resolve().relative_to(ROOT).as_posix()
        for line in result.stdout.splitlines()
        if line.strip()
    }
    selected = shown & tracked
    missing = sorted(expected - selected)
    extra = sorted(selected - expected)
    assert (
        selected == expected
    ), f"CI Ruff discovery mismatch: missing={missing}, extra={extra}."
    # The exempt fixture roots never reach Ruff.
    assert sorted(path for path in shown if path.startswith(excluded)) == []


def test_ruff_excluded_fixture_roots_are_configured() -> None:
    """Each exempt fixture root is in [tool.ruff] extend-exclude.

    Not ``exclude``: the canonical command's ``--exclude`` flags replace that
    list, while ``extend-exclude`` still applies.
    """
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    excludes = config["tool"]["ruff"]["extend-exclude"]
    for root in RUFF_EXCLUDED_FIXTURE_ROOTS:
        assert root in excludes
        assert (ROOT / root).is_dir()


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        ["git", *args], check=True, cwd=root, capture_output=True, timeout=60
    )


def _probe_repository(root: Path) -> None:
    """Build a disposable Git checkout holding the inputs of the CI command."""
    for name in ("pyproject.toml", ".gitignore"):
        shutil.copy2(ROOT / name, root / name)
    for relative in [
        *_tracked("chunker/build"),
        *_tracked("scripts/ci_gate.py"),
        *GOVERNED_TOOLS,
        *_tracked("tools/__init__.py"),
    ]:
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    for directory in ("cli", "tests"):
        (root / directory).mkdir(exist_ok=True)
    # Generated build output stays excluded: this untracked, ignored file has a
    # violation that the canonical command must not report.
    generated = root / "build" / "lib" / "generated.py"
    generated.parent.mkdir(parents=True)
    generated.write_text(PROBE_IMPORT, encoding="utf-8")

    _git(root, "init", "-q")
    _git(root, "add", "-A")
    # chunker/build matches the ignored ``build/`` pattern; like the real
    # repository, its sources are tracked explicitly.
    _git(root, "add", "--force", "chunker/build")


def _diagnostics(root: Path) -> tuple[int, list[tuple[str, str, int]]]:
    ruff_args = _ci_args("ruff", "check")
    result = _ruff(*ruff_args, "--output-format", "json", "--no-cache", cwd=root)
    assert result.returncode in (0, 1), result.stderr
    found = [
        (
            Path(item["filename"]).resolve().relative_to(root.resolve()).as_posix(),
            item["code"],
            item["location"]["row"],
        )
        for item in json.loads(result.stdout or "[]")
    ]
    return result.returncode, sorted(found)


def test_violation_in_tracked_build_module_fails_ci_ruff(tmp_path: Path) -> None:
    """A deliberate F401 in tracked ``chunker/build`` fails the CI Ruff command."""
    root = tmp_path / "repo"
    root.mkdir()
    _probe_repository(root)
    tracked = _tracked(cwd=root)
    assert "chunker/build/builder.py" in tracked
    assert "build/lib/generated.py" not in tracked

    # Control: the tracked build sources are clean under the canonical command.
    assert _diagnostics(root) == (0, [])

    target = root / "chunker" / "build" / "builder.py"
    original = target.read_text(encoding="utf-8")
    target.write_text(original + PROBE_IMPORT, encoding="utf-8")
    probe_row = original.count("\n") + 1
    _git(root, "add", "--force", "chunker/build/builder.py")

    returncode, found = _diagnostics(root)
    assert returncode == 1
    assert ("chunker/build/builder.py", "F401", probe_row) in found
    # Only the probe line is reported (placement rules such as E305 may also
    # fire on it); nothing else in the checkout, including build/, is.
    assert {(path, row) for path, _code, row in found} == {
        ("chunker/build/builder.py", probe_row),
    }


def test_violation_in_tracked_script_fails_ci_ruff(tmp_path: Path) -> None:
    """A deliberate F401 in tracked ``scripts/`` fails the CI Ruff command."""
    root = tmp_path / "repo"
    root.mkdir()
    _probe_repository(root)
    tracked = _tracked(cwd=root)
    assert "scripts/ci_gate.py" in tracked
    assert "build/lib/generated.py" not in tracked

    # Control: tracked scripts and build sources are clean under CI Ruff, while
    # the untracked generated build file stays ignored.
    assert _diagnostics(root) == (0, [])

    target = root / "scripts" / "ci_gate.py"
    original = target.read_text(encoding="utf-8")
    target.write_text(original + PROBE_IMPORT, encoding="utf-8")
    probe_row = original.count("\n") + 1
    _git(root, "add", "scripts/ci_gate.py")

    returncode, found = _diagnostics(root)
    assert returncode == 1
    assert ("scripts/ci_gate.py", "F401", probe_row) in found
    # Only the probe line in scripts/ci_gate.py is reported; nothing else in
    # the checkout, including build/, is.
    assert {(path, row) for path, _code, row in found} == {
        ("scripts/ci_gate.py", probe_row),
    }


def _would_reformat(stderr: str, root: Path) -> set[str]:
    resolved_root = root.resolve()
    prefix = "would reformat "
    found: set[str] = set()
    for line in stderr.splitlines():
        if line.startswith(prefix):
            record = line.removeprefix(prefix).strip()
            found.add((root / record).resolve().relative_to(resolved_root).as_posix())
    return found


def test_violation_in_tracked_build_module_fails_ci_black(tmp_path: Path) -> None:
    """A deliberate format violation in tracked ``chunker/build`` fails CI Black."""
    root = tmp_path / "repo"
    root.mkdir()
    _probe_repository(root)
    (root / "scripts").mkdir(exist_ok=True)

    untracked_controls = (
        "build/lib/generated.py",
        "chunker/example/build/lib/generated.py",
        "chunker/build/local_only.py",
    )
    for relative in untracked_controls:
        control = root / relative
        control.parent.mkdir(parents=True, exist_ok=True)
        control.write_text(PROBE_FORMAT, encoding="utf-8")

    tracked = set(_tracked(cwd=root))
    assert "chunker/build/builder.py" in tracked
    for relative in untracked_controls:
        assert relative not in tracked

    cache_dir = tmp_path / "black-cache"
    black_args = _ci_args("black", "--check")

    # Control: clean tracked tree exits 0 despite misformatted untracked files.
    clean = _black(*black_args, cwd=root, cache_dir=cache_dir)
    assert clean.returncode == 0, (
        f"expected clean tracked tree (exit 0), got {clean.returncode}; "
        f"would_reformat={sorted(_would_reformat(clean.stderr, root))}\n"
        f"stdout:\n{clean.stdout}\nstderr:\n{clean.stderr}"
    )

    target = root / "chunker" / "build" / "builder.py"
    original = target.read_text(encoding="utf-8")
    target.write_text(f"{original}\n{PROBE_FORMAT}", encoding="utf-8")
    _git(root, "add", "--force", "chunker/build/builder.py")

    broken = _black(*black_args, cwd=root, cache_dir=cache_dir)
    assert broken.returncode == 1, (
        f"expected Black failure (exit 1) for misformatted tracked builder, "
        f"got {broken.returncode}\nstdout:\n{broken.stdout}\nstderr:\n{broken.stderr}"
    )
    assert _would_reformat(broken.stderr, root) == {"chunker/build/builder.py"}
