"""The VS Code extension's npm lock stays clear of known advisories (treesitter-chunker#570).

The extension under ``ide/vscode/treesitter-chunker`` has no test harness, so
its unused ``mocha``, ``@types/mocha``, ``glob`` and ``@types/glob``
devDependencies were removed. ``mocha`` 10 was the only path to
``serialize-javascript`` 6.0.2, and the direct ``glob`` 8.1.0 matched an
advisory of its own. These checks read ``package.json`` and
``package-lock.json`` offline, with the standard library only:

* every resolved ``serialize-javascript``, ``minimatch`` and ``glob``, at any
  nesting depth and including one installed under an npm alias (identified by
  the lock record's ``name``), is outside the public advisory ranges named
  below. A package that is absent passes: a future test harness may bring one
  back at a fixed version;
* the lock's root record declares the same dependencies as the manifest, so
  neither file can change without the other.

Versions are compared as SemVer: numeric major, minor and patch as integers,
build metadata ignored, and a prerelease ordered below the final release with
the same numeric triple. Every bound is a final release, so a prerelease of a
first patched version counts as not yet patched. A version that does not parse
fails the check instead of being skipped.
"""

from __future__ import annotations

import json
import re
from os.path import normpath
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
EXTENSION = ROOT / "ide" / "vscode" / "treesitter-chunker"
MANIFEST = EXTENSION / "package.json"
LOCK = EXTENSION / "package-lock.json"

DEPENDENCY_FIELDS = (
    "dependencies",
    "devDependencies",
    "optionalDependencies",
    "peerDependencies",
)

Version = tuple[int, int, int, int]
# (advisory, lowest affected final release or None, first patched final release)
AdvisoryRange = tuple[str, Version | None, Version]

_PRERELEASE = 0
_FINAL = 1
_SEMVER = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
)


def _final(major: int, minor: int, patch: int) -> Version:
    return (major, minor, patch, _FINAL)


# GHSA-5c6j-r48x-rmvq (fixed 7.0.3), GHSA-qj8w-gfj5-8c6v (fixed 7.0.5) and
# GHSA-m5mm-p8h7-m29v (fixed 7.1.3): the floor is the highest of the three.
SERIALIZE_JAVASCRIPT_RANGES: tuple[AdvisoryRange, ...] = (
    ("GHSA-m5mm-p8h7-m29v", None, _final(7, 1, 3)),
)
# GHSA-g3hv-75wg-m249 covers 7.0.0 up to 11.0.1 exclusive. GHSA-c859-jr93-m5j4
# covers 7.4.0 through 11.0.7 and is patched in 11.0.8.
MINIMATCH_RANGES: tuple[AdvisoryRange, ...] = (
    ("GHSA-g3hv-75wg-m249", _final(7, 0, 0), _final(11, 0, 1)),
    ("GHSA-c859-jr93-m5j4", _final(7, 4, 0), _final(11, 0, 8)),
)
# GHSA-c6wh-w8c3-cv3g covers every release through 14.0.5; patched in 14.0.6.
GLOB_RANGES: tuple[AdvisoryRange, ...] = (
    ("GHSA-c6wh-w8c3-cv3g", None, _final(14, 0, 6)),
)
_RANGES = {
    "serialize-javascript": SERIALIZE_JAVASCRIPT_RANGES,
    "minimatch": MINIMATCH_RANGES,
    "glob": GLOB_RANGES,
}


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key {key!r}")
        result[key] = value
    return result


def _load(path: Path) -> dict[str, Any]:
    document = json.loads(
        path.read_bytes(),
        object_pairs_hook=_reject_duplicate_keys,
    )
    assert isinstance(document, dict), f"{path.name} is not a JSON object"
    return document


def _lock_packages(lock: dict[str, Any]) -> dict[str, Any]:
    assert lock["lockfileVersion"] == 3, lock["lockfileVersion"]
    packages = lock["packages"]
    assert isinstance(packages, dict) and "" in packages
    return packages


def _parse(version: str) -> Version:
    match = _SEMVER.fullmatch(version)
    if match is None:
        raise ValueError(f"not a SemVer version: {version!r}")
    major, minor, patch = (int(part) for part in match.group(1, 2, 3))
    return (major, minor, patch, _PRERELEASE if match.group(4) else _FINAL)


def _path_tail(lock_path: str) -> str | None:
    """Return the installed name from a package-path suffix, or ``None``.

    Match ``node_modules/pkg`` or ``node_modules/@scope/pkg`` by whole
    components. A bare scope has no package name.
    """
    parts = lock_path.split("/")
    if (
        len(parts) >= 2
        and parts[-2] == "node_modules"
        and parts[-1]
        and not parts[-1].startswith("@")
    ):
        return parts[-1]
    if (
        len(parts) >= 3
        and parts[-3] == "node_modules"
        and len(parts[-2]) > 1
        and parts[-2].startswith("@")
        and parts[-1]
    ):
        return f"{parts[-2]}/{parts[-1]}"
    return None


def _offenders(
    packages: dict[str, Any],
    name: str,
    ranges: tuple[AdvisoryRange, ...],
) -> list[str]:
    """List link, identity, version and advisory reports for ``name``.

    Skip the root and report every other link by path. At a package path,
    use the record's ``name`` or, if absent, the installed name. At other
    paths, skip live link targets. Check an extraneous record, a bundled
    record or a directory with a descendant record using ``name`` or, if
    absent, the folder name qualified by its immediate parent if that parent
    starts with ``@``.
    Report an invalid name or a target with a missing, non-string or
    unparsable version.
    """
    found = []
    folders = {path: Path(normpath(LOCK.parent / path)) for path in packages}
    ancestors = {ancestor for folder in folders.values() for ancestor in folder.parents}
    link_targets = {
        record["resolved"]
        for path, record in packages.items()
        if path and record.get("link") and isinstance(record.get("resolved"), str)
    }
    for lock_path, record in packages.items():
        if not lock_path:
            continue
        if record.get("link"):
            found.append(f"{lock_path} is a link (link: true); links are not followed")
            continue
        tail = _path_tail(lock_path)
        if tail is None:
            folder = folders[lock_path]
            if lock_path in link_targets or not (
                record.get("extraneous")
                or record.get("inBundle")
                or folder in ancestors
            ):
                continue
            tail = (
                f"{folder.parent.name}/{folder.name}"
                if folder.parent.name.startswith("@")
                else folder.name
            )
        identity = record.get("name", tail)
        if not isinstance(identity, str) or not identity:
            found.append(f"{lock_path} has an invalid name")
            continue
        if identity != name:
            continue
        version = record.get("version")
        if not isinstance(version, str):
            found.append(f"{lock_path} has no version")
            continue
        try:
            parsed = _parse(version)
        except ValueError:
            found.append(f"{lock_path} has an unparsable version {version!r}")
            continue
        matched = [
            advisory
            for advisory, lowest, patched in ranges
            if (lowest is None or parsed >= lowest) and parsed < patched
        ]
        if matched:
            found.append(f"{lock_path} {version} ({', '.join(matched)})")
    return sorted(found)


def _synthetic(*entries: tuple[str, str]) -> dict[str, Any]:
    packages: dict[str, Any] = {"": {"name": "example", "version": "1.0.0"}}
    packages.update(
        {lock_path: {"version": version, "dev": True} for lock_path, version in entries}
    )
    return packages


def _assert_record_cases(name: str, vulnerable: str, patched: str) -> None:
    """Check alias, link and malformed records; True means reported.

    npm writes ``foo@npm:<name>@<version>`` as a record at ``node_modules/foo``
    with a ``name`` field, and a ``file:`` folder as a ``link: true`` record
    with no version plus a target record keyed by the folder path.
    """
    named = f"node_modules/{name}"
    deep = "node_modules/a/node_modules/b/node_modules/foo"
    locks: dict[str, tuple[dict[str, Any], bool]] = {
        "alias, vulnerable": (
            {"node_modules/foo": {"name": name, "version": vulnerable}},
            True,
        ),
        "alias, patched": (
            {"node_modules/foo": {"name": name, "version": patched}},
            False,
        ),
        "scoped alias, vulnerable": (
            {"node_modules/@x/foo": {"name": name, "version": vulnerable}},
            True,
        ),
        "alias at depth three, vulnerable": (
            {deep: {"name": name, "version": vulnerable}},
            True,
        ),
        "alias at depth three, patched": (
            {deep: {"name": name, "version": patched}},
            False,
        ),
        "reverse alias": (
            {named: {"name": f"not-{name}", "version": vulnerable}},
            False,
        ),
        "name is a number": ({named: {"name": 5, "version": patched}}, True),
        "name is empty": ({named: {"name": "", "version": patched}}, True),
        "link to a patched target": (
            {
                named: {"resolved": f"vendor/{name}", "link": True},
                f"vendor/{name}": {"version": patched},
            },
            True,
        ),
        "renamed link to a vulnerable target": (
            {
                "node_modules/foo": {"resolved": "vendor/other", "link": True},
                "vendor/other": {"name": name, "version": vulnerable},
            },
            True,
        ),
        "link, target missing": (
            {named: {"resolved": f"vendor/{name}", "link": True}},
            True,
        ),
        "no version": ({named: {"dev": True}}, True),
        "alias with no version": ({"node_modules/foo": {"name": name}}, True),
        "version is a number": ({named: {"version": 8}}, True),
        "another package with no version": ({"node_modules/foo": {}}, False),
        "version does not parse": ({named: {"version": "latest"}}, True),
        "version with a leading zero": ({named: {"version": f"0{patched}"}}, True),
        "alias, version does not parse": (
            {"node_modules/foo": {"name": name, "version": "latest"}},
            True,
        ),
        "another package, version does not parse": (
            {"node_modules/foo": {"version": "latest"}},
            False,
        ),
        "named folder inside a package": (
            {
                "node_modules/unrelated/lib/config": {
                    "name": name,
                    "version": vulnerable,
                }
            },
            False,
        ),
        "named record at a bare scope": (
            {"node_modules/@x": {"name": name, "version": vulnerable}},
            False,
        ),
        "named folder inside a scoped package": (
            {"node_modules/@x/y/z": {"name": name, "version": vulnerable}},
            False,
        ),
        "alias under a scope ending in node_modules": (
            {
                "node_modules/@sample-node_modules/sj": {
                    "name": name,
                    "version": vulnerable,
                }
            },
            True,
        ),
        "patched alias under a scope ending in node_modules": (
            {
                "node_modules/@sample-node_modules/sj": {
                    "name": name,
                    "version": patched,
                }
            },
            False,
        ),
        "nested under a scope ending in node_modules": (
            {
                f"node_modules/@sample-node_modules/pkg/node_modules/{name}": {
                    "version": vulnerable
                }
            },
            True,
        ),
        "alias at a scoped package named node_modules": (
            {"node_modules/@x/node_modules": {"name": name, "version": vulnerable}},
            True,
        ),
        "nested install under a workspace folder": (
            {f"packages/a/node_modules/{name}": {"version": vulnerable}},
            True,
        ),
        "extraneous alias in a former link target": (
            {
                "vendor/node_modules/a/lib/config": {
                    "name": name,
                    "version": vulnerable,
                    "extraneous": True,
                }
            },
            True,
        ),
        "patched extraneous alias in a former link target": (
            {
                "vendor/node_modules/a/lib/config": {
                    "name": name,
                    "version": patched,
                    "extraneous": True,
                }
            },
            False,
        ),
        "extraneous target named by its folder": (
            {
                f"vendor/node_modules/a/lib/{name}": {
                    "version": vulnerable,
                    "extraneous": True,
                }
            },
            True,
        ),
        "extraneous scoped namesake": (
            {
                f"vendor/node_modules/a/@x/{name}": {
                    "version": vulnerable,
                    "extraneous": True,
                }
            },
            False,
        ),
        "bundled package in an empty scope": (
            {
                "node_modules/parent/node_modules/@/sj": {
                    "name": name,
                    "version": vulnerable,
                    "inBundle": True,
                }
            },
            True,
        ),
    }
    root = {"": {"name": "example", "version": "1.0.0"}}
    ranges = _RANGES[name]
    for label, (records, reported) in locks.items():
        found = _offenders({**root, **records}, name, ranges)
        assert bool(found) == reported, f"{name}, {label}: {found}"
        # Each report names the offending record's own lock path.
        assert all(entry.startswith(next(iter(records))) for entry in found), found


def _verdicts(
    name: str,
    ranges: tuple[AdvisoryRange, ...],
    cases: dict[tuple[str, str], bool],
) -> dict[tuple[str, str], bool]:
    """Run each one-package synthetic lock; True means it is reported."""
    return {case: bool(_offenders(_synthetic(case), name, ranges)) for case in cases}


def test_extension_serialize_javascript_meets_the_advisory_floor() -> None:
    name = "serialize-javascript"
    deep = f"node_modules/a/node_modules/b/node_modules/{name}"
    cases = {
        (f"node_modules/{name}", "6.0.2"): True,
        (f"node_modules/{name}", "7.1.2"): True,
        (f"node_modules/{name}", "7.1.3-rc.1"): True,
        (f"node_modules/{name}", "7.1.3-rc.1+build.9"): True,
        (f"node_modules/{name}", "7.1.3"): False,
        (f"node_modules/{name}", "7.1.3+build.1"): False,
        (f"node_modules/{name}", "7.1.4"): False,
        (f"node_modules/{name}", "7.10.0"): False,
        (f"node_modules/{name}", "10.0.0"): False,
        (deep, "6.0.2"): True,
        (deep, "7.1.4"): False,
        (f"node_modules/@x/{name}", "6.0.2"): False,
        (f"node_modules/not-{name}", "6.0.2"): False,
        (f"node_modules/{name}/node_modules/other", "6.0.2"): False,
        (f"not_node_modules/{name}", "6.0.2"): False,
    }
    assert _verdicts(name, SERIALIZE_JAVASCRIPT_RANGES, cases) == cases
    _assert_record_cases(name, "6.0.2", "7.1.4")

    offenders = _offenders(
        _lock_packages(_load(LOCK)), name, SERIALIZE_JAVASCRIPT_RANGES
    )
    assert not offenders, f"{name} below 7.1.3 in the extension lock: {offenders}"


def test_extension_minimatch_stays_out_of_the_advisory_range() -> None:
    name = "minimatch"
    nested = f"node_modules/example/node_modules/{name}"
    deep = f"node_modules/a/node_modules/b/node_modules/{name}"
    cases = {
        # The release the removed direct glob 8 used to resolve.
        (f"node_modules/{name}", "5.1.8"): False,
        (f"node_modules/{name}", "6.2.3"): False,
        (f"node_modules/{name}", "7.0.0-rc.1"): False,
        (f"node_modules/{name}", "7.0.0"): True,
        (nested, "10.2.6"): True,
        (nested, "11.0.0"): True,
        (nested, "11.0.1"): True,
        (nested, "11.0.7"): True,
        (nested, "11.0.8-rc.1"): True,
        (nested, "11.0.8"): False,
        (nested, "11.0.8+build.1"): False,
        (nested, "12.0.0"): False,
        (deep, "10.2.6"): True,
        (deep, "11.0.8"): False,
        (f"node_modules/@x/{name}", "10.2.6"): False,
        (f"node_modules/not-{name}", "10.2.6"): False,
        (f"node_modules/@types/{name}", "10.2.6"): False,
    }
    assert _verdicts(name, MINIMATCH_RANGES, cases) == cases
    _assert_record_cases(name, "10.2.6", "11.0.8")
    # 11.0.1 is outside the first range and still inside the second.
    assert _offenders(_synthetic((nested, "11.0.1")), name, MINIMATCH_RANGES) == [
        f"{nested} 11.0.1 (GHSA-c859-jr93-m5j4)"
    ]

    offenders = _offenders(_lock_packages(_load(LOCK)), name, MINIMATCH_RANGES)
    assert not offenders, f"{name} inside an advisory range: {offenders}"


def test_extension_glob_stays_out_of_the_advisory_range() -> None:
    name = "glob"
    nested = f"node_modules/example/node_modules/{name}"
    deep = f"node_modules/a/node_modules/b/node_modules/{name}"
    cases = {
        (f"node_modules/{name}", "8.1.0"): True,
        (f"node_modules/{name}", "13.0.7"): True,
        (nested, "14.0.5"): True,
        (nested, "14.0.5+build.1"): True,
        (nested, "14.0.6-rc.1"): True,
        (nested, "14.0.6"): False,
        (nested, "14.0.6+build.1"): False,
        (nested, "14.0.10"): False,
        (nested, "15.0.2"): False,
        (deep, "14.0.5"): True,
        (deep, "14.0.6"): False,
        (f"node_modules/@x/{name}", "8.1.0"): False,
        (f"node_modules/not-{name}", "8.1.0"): False,
        (f"node_modules/@types/{name}", "8.1.0"): False,
        (f"node_modules/{name}-parent", "5.1.2"): False,
        (f"node_modules/@scope/pkg/node_modules/{name}", "8.1.0"): True,
    }
    assert _verdicts(name, GLOB_RANGES, cases) == cases
    _assert_record_cases(name, "8.1.0", "14.0.6")
    assert _offenders(
        _synthetic(("node_modules/glob", "8.1.0"))
        | {"node_modules/foo": {"resolved": "vendor/other", "link": True}},
        name,
        GLOB_RANGES,
    ) == [
        "node_modules/foo is a link (link: true); links are not followed",
        "node_modules/glob 8.1.0 (GHSA-c6wh-w8c3-cv3g)",
    ]
    # A version that does not parse is reported and the scan goes on.
    assert _offenders(
        _synthetic()
        | {
            "node_modules/foo": {"resolved": "vendor/other", "link": True},
            "node_modules/bar": {"name": "glob", "version": "latest"},
        },
        name,
        GLOB_RANGES,
    ) == [
        "node_modules/bar has an unparsable version 'latest'",
        "node_modules/foo is a link (link: true); links are not followed",
    ]
    assert _offenders(
        _synthetic(("node_modules/glob", "latest"), (nested, "8.1.0")),
        name,
        GLOB_RANGES,
    ) == [
        f"{nested} 8.1.0 (GHSA-c6wh-w8c3-cv3g)",
        "node_modules/glob has an unparsable version 'latest'",
    ]

    records = {
        "node_modules/inner": {"link": True, "resolved": "vendor/p/inner"},
        "vendor/p": {"name": "glob", "version": "8.1.0"},
        "vendor/p/inner": {"name": "glob", "version": "8.1.0"},
        "vendor/p/inner/node_modules/child": {"version": "1.0.0"},
    }
    assert _offenders(_synthetic() | records, name, GLOB_RANGES) == [
        "node_modules/inner is a link (link: true); links are not followed",
        "vendor/p 8.1.0 (GHSA-c6wh-w8c3-cv3g)",
    ]

    offenders = _offenders(_lock_packages(_load(LOCK)), name, GLOB_RANGES)
    assert not offenders, f"{name} below 14.0.6 in the extension lock: {offenders}"


def test_extension_lock_matches_manifest() -> None:
    manifest = _load(MANIFEST)
    root = _lock_packages(_load(LOCK))[""]
    differing = {
        field: {"package.json": manifest.get(field, {}), "lock": root.get(field, {})}
        for field in DEPENDENCY_FIELDS
        if manifest.get(field, {}) != root.get(field, {})
    }
    assert (
        not differing
    ), f"package-lock.json root differs from package.json: {differing}"
