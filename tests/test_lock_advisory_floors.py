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
    "filelock": (
        "4.3.0",
        "GHSA-69hj-f68j-2879, GHSA-8mx5-7m5m-r77g, GHSA-386w-3w6q-9c53, "
        "GHSA-22wc-j8c9-7gxg (one of 26 matching 3.20.3, published 2026-12-04, "
        "fixed in 4.3.0)",
    ),
    "pyarrow": ("23.0.1", "GHSA-rgxp-2hwp-jwgg"),
    "pytest": ("9.0.3", "GHSA-6w46-j5rx-g56g"),
    "starlette": (
        "1.3.1",
        "GHSA-7f5h-v6xp-fcq8, GHSA-86qp-5c8j-p5mr, GHSA-wqp7-x3pw-xc5r, "
        "GHSA-x746-7m8f-x49c, GHSA-jp82-jpqv-5vv3, GHSA-82w8-qh3p-5jfq",
    ),
    "virtualenv": ("21.14.13", "PYSEC-2026-4402 / GHSA-cx6f-vjhg-g3cc"),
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
_PIP_VALUE_OPTIONS = {
    "-c",
    "-C",
    "-e",
    "-f",
    "-i",
    "-r",
    "-t",
    "--abi",
    "--cache-dir",
    "--cert",
    "--client-cert",
    "--config-settings",
    "--constraint",
    "--editable",
    "--extra-index-url",
    "--find-links",
    "--group",
    "--implementation",
    "--index-url",
    "--log",
    "--no-binary",
    "--only-binary",
    "--platform",
    "--prefix",
    "--progress-bar",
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
}
_CIBW_REQUIREMENTS = "CIBW_TEST_REQUIRES"
_PIP_INSTALL = "run (pip install)"
_BAML_GRAMMAR_TEST = "/packages/baml-grammar/tests/test_grammar.py"


def _workflow_commands(script: str) -> Iterator[list[str]]:
    """Read simple shell commands and distinguish quoted words from operators."""
    argv: list[str] = []
    redirect = False
    for token in _SHELL_TOKEN.finditer(script):
        if token.lastgroup == "op":
            if argv:
                yield argv
            argv, redirect = [], False
        elif token.lastgroup == "redir":
            redirect = True
        elif token.lastgroup == "word":
            raw = token.group().replace("\\\n", "")
            if not raw:
                continue
            if redirect:
                redirect = False
            elif argv or not (_SHELL_ASSIGNMENT.match(raw) or raw in _SHELL_PREFIXES):
                argv.extend(shlex.split(raw))
    if argv:
        yield argv


def _pip_requirements(args: list[str]) -> Iterator[str]:
    words = iter(args)
    for word in words:
        if word == "--":
            yield from words
            break
        if word in _PIP_VALUE_OPTIONS:
            next(words, None)
        elif not word.startswith("-"):
            yield word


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
        for job_name, job in document.get("jobs", {}).items():
            job_env = {**document.get("env", {}), **job.get("env", {})}
            pip_site = (workflow.name, job_name, _PIP_INSTALL)
            cibw_site = (workflow.name, job_name, _CIBW_REQUIREMENTS)
            for step in job.get("steps", []):
                pip_pins: list[str] = []
                runs_cibuildwheel = step.get("uses", "").startswith(
                    "pypa/cibuildwheel@"
                )
                for executable, *args in _workflow_commands(step.get("run", "")):
                    program = executable.rsplit("/", 1)[-1]
                    if (
                        _PYTHON.fullmatch(program)
                        and args[:1] == ["-m"]
                        and len(args) >= 2
                    ):
                        program, args = args[1], args[2:]
                    elif program == "uv" and args[:1] == ["pip"]:
                        program, args = args[0], args[1:]
                    if _PIP.fullmatch(program) and args[:1] == ["install"]:
                        pip_pins.extend(_exact_pytest_pins(_pip_requirements(args[1:])))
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
                    env = {**job_env, **step.get("env", {})}
                    cibw_pins = list(
                        _exact_pytest_pins(shlex.split(env.get(_CIBW_REQUIREMENTS, "")))
                    )
                    if cibw_pins and _BAML_GRAMMAR_TEST in env.get(
                        "CIBW_TEST_COMMAND", ""
                    ):
                        missing.discard(cibw_site)
                    check_pins(cibw_site, cibw_pins)

    problems.extend(
        f"{' '.join(site)}: missing exact pytest pin" for site in sorted(missing)
    )
    assert not problems, "\n" + "\n".join(problems)
