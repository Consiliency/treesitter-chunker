"""Minimum dependency versions established by individual security advisories."""

import re
import shlex
import tomllib
from collections.abc import Iterable, Iterator
from pathlib import Path

import pytest
import yaml
from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version

from tests.test_release_hygiene_policy import _SHELL_ASSIGNMENT, _SHELL_TOKEN

ADVISORY_FLOORS: dict[str, tuple[str, str]] = {
    "cryptography": (
        "50.0.0",
        "GHSA-g6cj-pr64-35w5 and six earlier, see treesitter-chunker#570",
    ),
    "filelock": (
        "4.3.0",
        "GHSA-69hj-f68j-2879, GHSA-8mx5-7m5m-r77g, GHSA-386w-3w6q-9c53, "
        "GHSA-22wc-j8c9-7gxg (one of 26 matching 3.20.3, published 2026-12-04, "
        "fixed in 4.3.0)",
    ),
    "pyarrow": ("23.0.1", "GHSA-rgxp-2hwp-jwgg"),
    "pytest": ("9.0.3", "GHSA-6w46-j5rx-g56g"),
    "setuptools": ("84.1.0", "GHSA-h35f-9h28-mq5c, GHSA-xmj3-9gf7-h52w"),
    "starlette": (
        "1.3.1",
        "GHSA-7f5h-v6xp-fcq8, GHSA-86qp-5c8j-p5mr, GHSA-wqp7-x3pw-xc5r, "
        "GHSA-x746-7m8f-x49c, GHSA-jp82-jpqv-5vv3, GHSA-82w8-qh3p-5jfq",
    ),
    "virtualenv": ("21.14.13", "PYSEC-2026-4402 / GHSA-cx6f-vjhg-g3cc"),
    "wheel": ("0.46.2", "GHSA-8rrh-rw8j-w5fx"),
}


@pytest.mark.parametrize("package", ADVISORY_FLOORS)
def test_locked_versions_meet_advisory_floors(package):
    floor, advisories = ADVISORY_FLOORS[package]
    with (Path(__file__).resolve().parents[1] / "uv.lock").open("rb") as stream:
        lock = tomllib.load(stream)
    versions = [row["version"] for row in lock["package"] if row["name"] == package]
    assert versions, f"{package} is missing from uv.lock ({advisories})"
    minimum = Version(floor)
    for version in versions:
        assert (
            Version(version) >= minimum
        ), f"{package} {version} is below {floor} ({advisories})"


_PYTHON = re.compile(r"python(?:3(?:\.\d+)?)?(?:\.exe)?", re.I)
_PIP = re.compile(r"pip(?:[23](?:\.\d+)?)?(?:\.exe)?", re.I)
_SHELL_PREFIXES = {"!", "{", "if", "elif", "then", "else", "while", "until", "do"}
_VALUE_OPTIONS = {
    "-C",
    "-c",
    "-e",
    "-f",
    "-i",
    "-p",
    "-r",
    "-t",
    "--abi",
    "--cache-dir",
    "--cert",
    "--client-cert",
    "--config-file",
    "--config-settings",
    "--constraint",
    "--default-index",
    "--directory",
    "--editable",
    "--extra",
    "--extra-index-url",
    "--find-links",
    "--group",
    "--implementation",
    "--index",
    "--index-url",
    "--log",
    "--no-binary",
    "--only-binary",
    "--optional",
    "--package",
    "--platform",
    "--prefix",
    "--progress-bar",
    "--project",
    "--proxy",
    "--python",
    "--python-version",
    "--report",
    "--requirement",
    "--retries",
    "--root",
    "--root-user-action",
    "--target",
    "--timeout",
    "--trusted-host",
    "--upgrade-strategy",
    "--use-deprecated",
    "--use-feature",
    "--with-editable",
    "--with-requirements",
}
# These take a value in pip but are plain switches in the other installers.
_PIPX_SWITCHES = {"-e", "-f", "--editable"}
_UV_SWITCHES = {"-e", "--editable", "--no-binary"}
_CIBW_REQUIREMENTS = "CIBW_TEST_REQUIRES"
_PIP_INSTALL = "run (pip install)"
_BAML_GRAMMAR_TEST = "/packages/baml-grammar/tests/test_grammar.py"


# Extend the shared simple-command lexer for Bash redirects and a comment
# starting at a word boundary immediately after a line continuation.
_TOKEN = re.compile(
    r"(?P<continued_comment>(?:\\\n)+#[^\n]*)|(?P<both>&>>?)|" + _SHELL_TOKEN.pattern
)


def _fold_word(raw: str) -> str:
    """Preserve single-quoted text and consume escaped pairs together."""
    if "\\\n" not in raw:
        return raw
    result: list[str] = []
    quote = ""
    chars = iter(raw)
    for char in chars:
        if char == "\\" and quote != "'":
            escaped = next(chars)
            if escaped != "\n":
                result.extend((char, escaped))
        else:
            if char in ("'", '"'):
                if not quote:
                    quote = char
                elif quote == char:
                    quote = ""
            result.append(char)
    return "".join(result)


def _workflow_commands(script: str) -> Iterator[list[str]]:
    """Read direct simple commands without evaluating scripts.

    Wrappers, heredoc bodies, substitutions and shell-specific quoting are
    outside this static check. Only literal requirement arguments count.
    """
    argv: list[str] = []
    redirect = False
    for token in _TOKEN.finditer(script):
        if token.lastgroup == "op":
            if argv:
                yield argv
            argv, redirect = [], False
        elif token.lastgroup in ("redir", "both"):
            redirect = True
        elif token.lastgroup == "word":
            raw = _fold_word(token.group())
            if not raw:
                continue
            if redirect:
                redirect = False
            elif argv or not (_SHELL_ASSIGNMENT.match(raw) or raw in _SHELL_PREFIXES):
                argv.extend(shlex.split(raw))
    if argv:
        yield argv


def _command(executable: str, args: list[str]) -> tuple[str, list[str]]:
    """Unwrap a Python module and identify direct installer subcommands."""
    program = re.split(r"[\\/]", executable)[-1].lower().removesuffix(".exe")
    if _PYTHON.fullmatch(program):
        while args and args[0].startswith("-"):
            flag, *args = args
            if flag in ("-", "--"):
                break
            if flag.startswith("--"):
                if flag == "--check-hash-based-pycs":
                    args = args[1:]
                continue
            # Switches can share a word with the option that ends it, as in -Im.
            if option := re.search(r"[cmWX]", flag):
                value = flag[option.end() :]
                if not value and args:
                    value, *args = args
                if option.group() == "m":
                    program = value
                if option.group() in "cm":
                    break
    if _PIP.fullmatch(program):
        program = "pip"
    words = iter(args)
    while program in ("pip", "pipx", "uv", "uv pip", "uv tool"):
        for word in words:
            if word in _VALUE_OPTIONS:
                next(words, None)
            elif not word.startswith("-"):
                program += " " + word
                break
        else:
            break
    return program, list(words)


def _install_requirements(
    args: list[str], switches: Iterable[str] = ()
) -> Iterator[str]:
    words = iter(args)
    for word in words:
        if word == "--":
            yield from words
            break
        if word in _VALUE_OPTIONS and word not in switches:
            next(words, None)
        elif not word.startswith("-"):
            yield word


def _other_requirements(program: str, args: list[str]) -> Iterator[str]:
    """Only explicit requirements count. Stop at the command being run."""
    if program == "pipx install":
        yield from _install_requirements(args, _PIPX_SWITCHES)
    elif program == "uv add":
        yield from _install_requirements(args, _UV_SWITCHES)
    elif program in ("uv run", "uvx", "uv tool run", "uv tool install"):
        words = iter(args)
        for word in words:
            option, sep, value = word.partition("=")
            if option in ("--with", "-w", "--from"):
                yield value if sep else next(words, "")
            elif word in _VALUE_OPTIONS and word not in _UV_SWITCHES:
                next(words, None)
            elif not word.startswith("-"):
                if program != "uv run":
                    yield re.sub(r"(?i)^pytest@(?=\d)", "pytest==", word)
                if program != "uv tool install":
                    break


def _exact_pytest_pins(requirements: Iterable[str]) -> Iterator[str]:
    for argument in requirements:
        try:
            requirement = Requirement(argument)
        except InvalidRequirement:
            continue
        if requirement.name.lower() == "pytest":
            for specifier in requirement.specifier:
                pin = specifier.version
                if specifier.operator in ("==", "===") and not pin.endswith(".*"):
                    yield pin


def test_workflow_pytest_pins_meet_the_floor():
    floor, advisory = ADVISORY_FLOORS["pytest"]
    minimum = Version(floor)
    workflows = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    baml = "baml-grammar-wheels.yml"
    missing = {
        (baml, "source", _PIP_INSTALL),
        (baml, "test-wheel", _PIP_INSTALL),
        (baml, "wheel", _CIBW_REQUIREMENTS),
    }
    problems = []

    def check_pins(site: tuple[str, str, str], pins: list[str]) -> None:
        for pin in pins:
            try:
                version = Version(pin)
            except InvalidVersion:
                problems.append(f"{' '.join(site)}: invalid pytest version {pin}")
                continue
            if version < minimum:
                problems.append(
                    f"{' '.join(site)}: pytest {pin} is below {floor} ({advisory})"
                )

    for workflow in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        document = yaml.safe_load(workflow.read_text(encoding="utf-8")) or {}
        for key, job in (document.get("jobs") or {}).items():
            job_name = str(key)
            job = job or {}
            job_env = (document.get("env") or {}) | (job.get("env") or {})
            pip_site = (workflow.name, job_name, _PIP_INSTALL)
            cibw_site = (workflow.name, job_name, _CIBW_REQUIREMENTS)
            for step in job.get("steps") or []:
                if not step:
                    continue
                pip_pins: list[str] = []
                runs_cibuildwheel = str(step.get("uses") or "").startswith(
                    "pypa/cibuildwheel@"
                )
                for executable, *args in _workflow_commands(str(step.get("run") or "")):
                    program, args = _command(executable, args)
                    if program in ("pip install", "uv pip install"):
                        pip_pins.extend(_exact_pytest_pins(_install_requirements(args)))
                    else:
                        pins = list(
                            _exact_pytest_pins(_other_requirements(program, args))
                        )
                        if pins:
                            check_pins(
                                (workflow.name, job_name, f"run ({program})"), pins
                            )
                    # Each BAML test step owns the pin for its grammar invocation.
                    if (
                        program == "pytest"
                        and pip_pins
                        and any(f"/{arg}".endswith(_BAML_GRAMMAR_TEST) for arg in args)
                    ):
                        missing.discard(pip_site)
                    runs_cibuildwheel |= program == "cibuildwheel"
                check_pins(pip_site, pip_pins)
                if runs_cibuildwheel:
                    env = job_env | (step.get("env") or {})
                    # cibuildwheel prefers the platform key, even if it is empty.
                    fields = set()
                    for platform in ("LINUX", "MACOS", "WINDOWS"):
                        field = f"{_CIBW_REQUIREMENTS}_{platform}"
                        fields.add(field if field in env else _CIBW_REQUIREMENTS)
                    required = cibw_site == (
                        baml,
                        "wheel",
                        _CIBW_REQUIREMENTS,
                    ) and _BAML_GRAMMAR_TEST in str(env.get("CIBW_TEST_COMMAND") or "")
                    if required:
                        missing.discard(cibw_site)
                    for field in sorted(fields):
                        site = (workflow.name, job_name, field)
                        try:
                            requirements = shlex.split(str(env.get(field) or ""))
                        except ValueError as error:
                            problems.append(f"{' '.join(site)}: {error}")
                            continue
                        pins = list(_exact_pytest_pins(requirements))
                        check_pins(site, pins)
                        if required and not pins:
                            problems.append(
                                f"{' '.join(site)}: missing exact pytest pin"
                            )

    problems.extend(
        f"{' '.join(site)}: missing exact pytest pin" for site in sorted(missing)
    )
    assert not problems, "\n" + "\n".join(problems)
