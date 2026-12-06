# Detailed plan: Appendix — exact text of the two new test-support files (treesitter-chunker#678, part g)

## Task

**Outcome served:** standalone: the two Python files that part a creates can be written byte for byte from this repository alone, and checked by SHA-256.

Files owned: none. Depends on: nothing. Conflicts with: none.

This file is reference data for part a (`plans/detailed-ruff-tc-imports-678-a.md`). It is not executed on its own and changes nothing.

## Research summary

The revised probe covers all source modules except the CLI entry point. The seven tests passed on the archived 8.0.0 package with the two fixtures generated in part a. The extraction command was run in an isolated directory, and both output hashes were checked.

## Changes

None — reference appendix. Part a writes the files with this command, run from the repository root. It refuses to write a file whose SHA-256 differs:

```bash
.venv/bin/python -B - <<'PY'
import hashlib, re
from pathlib import Path

text = Path("plans/detailed-ruff-tc-imports-678-g.md").read_text(encoding="utf-8")
want = {
    "tests/import_surface_probe.py": "bdff704233210075b95c6522d7e123e5d700764886ed631cf1d12edb1b5ee53a",
    "tests/test_import_surface_oracle.py": "d29bee556e4e9a722259969d0560747e66f717d6c2553c4cb573d0273c643279",
}
outputs = {}
for name, digest in want.items():
    pattern = rf"^### `{re.escape(name)}`\n\n```python\n(.*?\n)```\n"
    body = re.search(pattern, text, re.S | re.M).group(1)
    outputs[name] = body.encode("ascii")
    if hashlib.sha256(outputs[name]).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch for {name}")
for name, data in outputs.items():
    Path(name).parent.mkdir(parents=True, exist_ok=True)
    Path(name).write_bytes(data)
    print("wrote", name)
PY
```

## Documentation impact

None — internal reference, no doc footprint.

## Dependencies & order

None. Part a reads the two listings under `## Files`.

## Verification

```bash
sha256sum tests/import_surface_probe.py tests/test_import_surface_oracle.py
# bdff704233210075b95c6522d7e123e5d700764886ed631cf1d12edb1b5ee53a  tests/import_surface_probe.py
# d29bee556e4e9a722259969d0560747e66f717d6c2553c4cb573d0273c643279  tests/test_import_surface_oracle.py
```

## Acceptance criteria

- [ ] The command under Changes prints `wrote` for both files and exits successfully.
- [ ] `sha256sum` of the two written files prints the two digests above.

## Owner decisions

None. See part a.

## Files

Each listing is the whole file: every line between the fence lines, ending with one newline.

### `tests/import_surface_probe.py`

```python
"""Record what ``chunker`` exposes at import time (treesitter-chunker#678).

Run as a script so the import of every module happens in a fresh process:

    python tests/import_surface_probe.py            # JSON on stdout
    python tests/import_surface_probe.py --diff BEFORE.json AFTER.json

Set --source-root to the checkout or archive under comparison. Pass --witnesses
to exercise only the named runtime consumers in the ongoing regression test.

The record includes namespace and export inventories, import failures, and
signature and type-hint failures keyed by public object.
"""

import argparse
import importlib
import inspect
import json
import sys
import warnings
from pathlib import Path
from typing import get_type_hints


def public(name: str) -> bool:
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__"))


def collect(root: Path, witnesses: Path | None = None) -> dict:
    root = root.resolve()
    sys.path.insert(0, str(root))
    warnings.simplefilter("ignore")
    import chunker

    assert Path(chunker.__file__).resolve() == root / "chunker" / "__init__.py"
    out: dict = {
        "names": {},
        "all": {},
        "import_errors": {},
        "unresolved_exports": {},
        "signature_errors": {},
        "hint_errors": {},
    }
    seen: set = set()

    def check(fn, path: str) -> None:
        if fn in seen:
            return
        seen.add(fn)
        key = f"{fn.__module__}:{fn.__qualname__}"
        try:
            inspect.signature(fn)
        except (NameError, TypeError, ValueError) as exc:
            message = f"{type(exc).__name__}: {exc} (reached as {path})"
            out["signature_errors"][key] = message

        try:
            get_type_hints(fn)
        except Exception as exc:
            out["hint_errors"][key] = f"{type(exc).__name__}: {exc} (reached as {path})"

    modules = {}
    for source in sorted((root / "chunker").rglob("*.py")):
        if source.name == "__main__.py":
            continue
        relative = source.relative_to(root)
        if source.name == "__init__.py":
            relative = relative.parent
        name = ".".join(relative.with_suffix("").parts)
        try:
            modules[name] = importlib.import_module(name)
        except Exception as exc:
            out["import_errors"][name] = f"{type(exc).__name__}: {exc}"

    for name, module in modules.items():
        namespace = vars(module)
        out["names"][name] = sorted(
            key
            for key in namespace
            if not (key.startswith("__") and key.endswith("__"))
        )
        if "__all__" in namespace:
            out["all"][name] = sorted(namespace["__all__"])
            missing = sorted(n for n in namespace["__all__"] if n not in namespace)
            if missing:
                out["unresolved_exports"][name] = missing
        if witnesses is not None or not all(public(part) for part in name.split(".")):
            continue
        for attr, obj in sorted(namespace.items()):
            owner = str(getattr(obj, "__module__", ""))
            if not public(attr) or not owner.startswith("chunker"):
                continue
            path = f"{name}.{attr}"
            if inspect.isfunction(obj):
                check(obj, path)
            elif inspect.isclass(obj):
                check(obj, path)
                for member in dir(obj):
                    if not public(member):
                        continue
                    raw = inspect.getattr_static(obj, member, None)
                    if isinstance(raw, (staticmethod, classmethod)):
                        raw = raw.__func__
                    elif isinstance(raw, property):
                        raw = raw.fget
                    if inspect.isfunction(raw) and str(raw.__module__).startswith(
                        "chunker",
                    ):
                        check(raw, f"{path}.{member}")
    if witnesses is not None:
        for entry in witnesses.read_text(encoding="utf-8").splitlines():
            name, qualname = entry.split(":")
            if name in out["import_errors"]:
                continue  # the import test reports this module
            obj = modules[name]
            for attr in qualname.split("."):
                obj = getattr(obj, attr)
            check(obj, entry)
    out["checked"] = len(seen)
    return out


def diff(before: dict, after: dict) -> dict:
    for record in (before, after):
        assert not record["import_errors"], record["import_errors"]
        assert not record["unresolved_exports"], record["unresolved_exports"]
    removed, added = [], []
    for module, names in before["names"].items():
        now = set(after["names"].get(module, ()))
        removed += [f"{module}:{n}" for n in names if n not in now]
    for module, names in after["names"].items():
        was = set(before["names"].get(module, ()))
        added += [f"{module}:{n}" for n in names if n not in was]
    return {
        "removed": sorted(removed),
        "added": sorted(added),
        "all_changed": sorted(
            m
            for m in set(before["all"]) | set(after["all"])
            if before["all"].get(m) != after["all"].get(m)
        ),
        "new_hint_errors": sorted(
            set(after["hint_errors"]) - set(before["hint_errors"])
        ),
        "new_signature_errors": sorted(
            set(after["signature_errors"]) - set(before["signature_errors"]),
        ),
    }


def main(argv: list[str]) -> int:
    if argv[:1] == ["--diff"]:
        with open(argv[1], encoding="utf-8") as a, open(argv[2], encoding="utf-8") as b:
            result = diff(json.load(a), json.load(b))
    else:
        parser = argparse.ArgumentParser()
        parser.add_argument("--source-root", type=Path, default=Path.cwd())
        parser.add_argument("--witnesses", type=Path)
        args = parser.parse_args(argv)
        result = collect(args.source_root, args.witnesses)
    json.dump(result, sys.stdout, indent=1, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
```

### `tests/test_import_surface_oracle.py`

```python
"""Runtime imports, exports and audited annotation consumers (treesitter-chunker#678)."""

import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "tests" / "import_surface_probe.py"
LEDGER = ROOT / "tests" / "fixtures" / "import_surface" / "tc678_ledger.json"
WITNESSES = LEDGER.with_name("tc678_witnesses.txt")
_TC_NOQA = re.compile(r"#\s*noqa\b[^#]*\bTC00[12]\b", re.I)


@pytest.fixture(scope="module")
def surface() -> dict:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            str(PROBE),
            "--source-root",
            str(ROOT),
            "--witnesses",
            str(WITNESSES),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        cwd=ROOT,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    return json.loads(proc.stdout)


@pytest.fixture(scope="module")
def ledger() -> dict:
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def _has(surface: dict, entry: str) -> bool:
    module, name = entry.split(":")
    return name in surface["names"].get(module, ())


def test_every_chunker_module_imports(surface: dict) -> None:
    assert surface["import_errors"] == {}
    paths = (ROOT / "chunker").glob("**/*.py")
    expected = {
        ".".join(p.relative_to(ROOT).with_suffix("").parts).removesuffix(".__init__")
        for p in paths
        if p.name != "__main__.py"
    }
    assert set(surface["names"]) == expected
    assert surface["checked"] == len(WITNESSES.read_text(encoding="utf-8").splitlines())
    assert surface["checked"] == 98


def test_all_exports_resolve(surface: dict) -> None:
    assert surface["unresolved_exports"] == {}


def test_public_signatures_resolve(surface: dict) -> None:
    """Keep the import at runtime (reasoned noqa) instead of moving it."""
    assert surface["signature_errors"] == {}


def test_public_type_hints_resolve(surface: dict) -> None:
    assert surface["hint_errors"] == {}


def test_kept_names_stay_importable(surface: dict, ledger: dict) -> None:
    # 115 annotation-only imports were measured on 8.0.0; each is kept or moved.
    assert len(set(ledger["kept"]) | set(ledger["moved"])) == 115
    assert not set(ledger["kept"]) & set(ledger["moved"])
    assert [entry for entry in ledger["kept"] if not _has(surface, entry)] == []


def test_moved_names_are_type_checking_only(surface: dict, ledger: dict) -> None:
    still_runtime = [entry for entry in ledger["moved"] if _has(surface, entry)]
    assert still_runtime == []
    exported = [
        entry
        for entry in ledger["moved"]
        if entry.split(":")[1] in surface["all"].get(entry.split(":")[0], ())
    ]
    assert exported == []


def test_tc_noqa_carries_reason(ledger: dict) -> None:
    paths = {ROOT / "tests/test_phase10_interface_compatibility.py"}
    for entry in ledger["kept"]:
        module, _ = entry.split(":")
        paths.add(ROOT.joinpath(*module.split(".")).with_suffix(".py"))
    bad = []
    for path in sorted(paths):
        with path.open("rb") as stream:
            for token in tokenize.tokenize(stream.readline):
                if token.type == tokenize.COMMENT and _TC_NOQA.search(token.string):
                    if not token.string[1:].partition("#")[2].strip():
                        bad.append(f"{path.relative_to(ROOT)}:{token.start[0]}")
    assert bad == []
```
