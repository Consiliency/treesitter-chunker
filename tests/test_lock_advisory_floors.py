"""Minimum locked versions established by individual security advisories."""

import tomllib
from pathlib import Path

import pytest
from packaging.version import Version

ADVISORY_FLOORS: dict[str, tuple[str, str]] = {
    "pyarrow": ("23.0.1", "GHSA-rgxp-2hwp-jwgg"),
    "starlette": (
        "1.3.1",
        "GHSA-7f5h-v6xp-fcq8, GHSA-86qp-5c8j-p5mr, GHSA-wqp7-x3pw-xc5r, "
        "GHSA-x746-7m8f-x49c, GHSA-jp82-jpqv-5vv3, GHSA-82w8-qh3p-5jfq",
    ),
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
