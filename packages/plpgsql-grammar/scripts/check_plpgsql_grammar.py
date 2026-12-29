"""Verify pinned PL/pgSQL grammar provenance; regenerate only on explicit request."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
GRAMMAR = ROOT / "grammar/plpgsql"
# These folders hold only copies of other projects' files, so every file needs a pin.
VENDORED = ("grammar", "tests/corpus")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify() -> dict:
    pin = json.loads((ROOT / "pin.json").read_text(encoding="utf-8"))
    locked = json.loads((ROOT / "package-lock.json").read_text(encoding="utf-8"))
    cli = pin["tree_sitter_cli"]
    entry = locked["packages"]["node_modules/tree-sitter-cli"]
    for key in ("version", "integrity"):
        if entry[key] != cli[key]:
            raise SystemExit(f"locked tree-sitter-cli {key} differs from pin.json")

    recorded = {
        **pin["upstream"]["files"],
        **pin["generated"]["files"],
        **pin["postgresql"]["files"],
        **cli["files"],
    }
    vendored = {
        path.relative_to(ROOT).as_posix()
        for folder in VENDORED
        for path in (ROOT / folder).rglob("*")
        if path.is_file()
    }
    unpinned = sorted(vendored - set(recorded))
    if unpinned:
        raise SystemExit(f"vendored files without a pin: {', '.join(unpinned)}")
    for name, expected in sorted(recorded.items()):
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"pinned file is missing: {name}")
        if sha256(path) != expected:
            raise SystemExit(f"hash mismatch: {name}")
    return pin


def regenerate(pin: dict, node_modules: Path) -> None:
    cli = node_modules.resolve(strict=True) / "tree-sitter-cli/tree-sitter"
    if sha256(cli) != pin["tree_sitter_cli"]["linux_x64_sha256"]:
        raise SystemExit("Tree-sitter CLI executable hash does not match pin.json")
    with tempfile.TemporaryDirectory() as temp:
        # The CLI writes the version from tree-sitter.json into parser.c, and looks
        # for that file above the grammar, so keep upstream's folder layout.
        work = Path(temp) / "plpgsql"
        work.mkdir()
        shutil.copy2(ROOT / "grammar/tree-sitter.json", temp)
        shutil.copy2(GRAMMAR / "grammar.js", work)
        result = subprocess.run(
            [str(cli), "generate", "--abi", str(pin["generated"]["abi"])],
            cwd=work,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode:
            raise SystemExit(f"generation failed: {result.stderr}")
        for name in pin["generated"]["files"]:
            generated = Path(temp) / Path(name).relative_to("grammar")
            if generated.read_bytes() != (ROOT / name).read_bytes():
                raise SystemExit(f"regenerated {name} differs")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--regenerate",
        type=Path,
        metavar="NODE_MODULES",
        help="also rebuild the parser with the generator in this node_modules",
    )
    args = parser.parse_args()
    pin = verify()
    if args.regenerate:
        regenerate(pin, args.regenerate)
        print("PL/pgSQL grammar pins and regenerated parser verified")
    else:
        print("PL/pgSQL grammar pins verified")


if __name__ == "__main__":
    main()
