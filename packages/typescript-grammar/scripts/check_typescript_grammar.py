"""Verify pinned TypeScript grammar provenance; regenerate only on explicit request."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DIALECTS = ("typescript", "tsx")
GENERATED = (
    "parser.c",
    "node-types.json",
    "tree_sitter/alloc.h",
    "tree_sitter/array.h",
    "tree_sitter/parser.h",
)
GRAMMAR = "grammar/common/define-grammar.js"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify() -> dict:
    pin = json.loads((ROOT / "pin.json").read_text(encoding="utf-8"))
    locked = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    for package in ("tree-sitter-cli", "tree-sitter-javascript"):
        entry = locked["packages"][f"node_modules/{package}"]
        if entry["version"] != pin["npm"][package]["version"]:
            raise SystemExit(f"locked {package} version differs from pin.json")
        if entry["integrity"] != pin["npm"][package]["integrity"]:
            raise SystemExit(f"locked {package} integrity differs from pin.json")

    recorded = {
        **pin["upstream"]["files"],
        **pin["overlay"]["files"],
        **pin["generated"]["files"],
        **{
            name: digest
            for package in pin["npm"].values()
            for name, digest in package["license"].items()
        },
    }
    vendored = {
        path.relative_to(ROOT).as_posix()
        for folder in ("grammar", "tests/corpus")
        for path in (ROOT / folder).rglob("*")
        if path.is_file()
    }
    unpinned = sorted(vendored - set(recorded))
    if unpinned:
        raise SystemExit(f"vendored files without a pin: {', '.join(unpinned)}")
    for name, expected in sorted(recorded.items()):
        if sha256(ROOT / name) != expected:
            raise SystemExit(f"hash mismatch: {name}")
    return pin


def verify_overlay(pin: dict) -> None:
    """Undo the overlay and compare each result with its pinned upstream source."""
    with tempfile.TemporaryDirectory() as temp:
        upstream = pin["overlay"]["upstream_files"]
        for name in upstream:
            target = Path(temp) / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, target)
        result = subprocess.run(
            ["git", "apply", "--reverse", str(ROOT / "overlay.patch")],
            cwd=temp,
            env={**os.environ, "GIT_CEILING_DIRECTORIES": str(Path(temp).parent)},
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            raise SystemExit(f"overlay.patch does not reverse: {result.stderr.strip()}")
        for name, expected in upstream.items():
            if sha256(Path(temp) / name) != expected:
                raise SystemExit(f"{name} without the overlay differs from upstream")


def regenerate(pin: dict, node_modules: Path) -> None:
    node_modules = node_modules.resolve(strict=True)
    cli = node_modules / "tree-sitter-cli/tree-sitter"
    if sha256(cli) != pin["npm"]["tree-sitter-cli"]["linux_x64_sha256"]:
        raise SystemExit("Tree-sitter CLI executable hash does not match pin.json")
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        (work / "common").mkdir()
        shutil.copy2(ROOT / GRAMMAR, work / "common/define-grammar.js")
        for dialect in DIALECTS:
            (work / dialect).mkdir()
            shutil.copy2(
                ROOT / "grammar" / dialect / "grammar.js",
                work / dialect / "grammar.js",
            )
            result = subprocess.run(
                [str(cli), "generate", "--abi", str(pin["generated"]["abi"])],
                cwd=work / dialect,
                env={**os.environ, "NODE_PATH": str(node_modules)},
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode:
                raise SystemExit(f"{dialect}: generation failed: {result.stderr}")
            for name in GENERATED:
                generated = work / dialect / "src" / name
                vendored = ROOT / "grammar" / dialect / "src" / name
                if generated.read_bytes() != vendored.read_bytes():
                    raise SystemExit(f"regenerated {dialect} {name} differs")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--regenerate",
        type=Path,
        metavar="NODE_MODULES",
        help="also rebuild both parsers with the packages in this node_modules",
    )
    args = parser.parse_args()
    pin = verify()
    verify_overlay(pin)
    if args.regenerate:
        regenerate(pin, args.regenerate)
    print("TypeScript grammar pin, overlay and generated outputs verified")


if __name__ == "__main__":
    main()
