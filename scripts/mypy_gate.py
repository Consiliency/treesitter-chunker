#!/usr/bin/env python3
"""Baseline-relative mypy gate (GATES phase).

The codebase carries ~2.2k pre-existing strict-mypy errors (a hidden type-debt
surfaced when GATES removed the CI `::warning::` downgrade). Failing CI on all of
them would leave the pipeline permanently red and block every PR — honest but
useless. Instead this gate:

  * runs strict mypy,
  * normalizes each error to a line-number-independent signature (path + message),
  * counts instances per signature and fails when a count exceeds the allowance.

`docs/development/mypy-baseline.txt` holds one line per accepted instance.

So new type errors are blocked immediately while the tracked debt is paid down by
shrinking the baseline over time. After a legitimate reduction, `--update`
removes the cleared instances. When mypy reports more instances of any signature
than the baseline accepts, `--update` fails and leaves the file unchanged, so new
errors cannot be absorbed (treesitter-chunker#587).
"""
from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

BASELINE = (
    Path(__file__).resolve().parents[1] / "docs" / "development" / "mypy-baseline.txt"
)
MYPY_CMD = [
    sys.executable,
    "-m",
    "mypy",
    "chunker/",
    "cli/",
    "--ignore-missing-imports",
    "--no-error-summary",
    "--no-color-output",
]
_LOCATION = re.compile(r"(.+?):\d+(?::\d+)?: (error:.*)")


def _signature(line: str) -> str:
    """Strip line/column numbers so a signature is stable across unrelated edits.

    Path separators are normalized to ``/`` so a signature is also stable across
    platforms: mypy emits ``chunker\\foo.py`` on Windows but ``chunker/foo.py``
    on Linux, and the baseline is generated on Linux — without this the gate
    would flag EVERY baseline signature as "new" on Windows.
    Only the leading location changes; literal values in messages are retained.
    """
    match = _LOCATION.fullmatch(line.strip())
    if match:
        path = match.group(1).replace("\\", "/")
        return path + ": " + match.group(2)
    return line.strip()


def _run_mypy() -> list[str]:
    proc = subprocess.run(
        [*MYPY_CMD, "--no-pretty", "--show-error-codes"],
        capture_output=True,
        text=True,
    )
    errors = [ln for ln in proc.stdout.splitlines() if " error:" in ln]
    if proc.returncode not in (0, 1) or (proc.returncode == 1 and not errors):
        raise RuntimeError(
            f"mypy did not complete (exit {proc.returncode}):\n"
            f"{proc.stdout}{proc.stderr}"
        )
    if proc.stderr:
        raise RuntimeError(f"mypy reported unexpected stderr:\n{proc.stderr}")
    return errors


def _read_baseline() -> Counter[str]:
    return Counter(
        ln.strip()
        for ln in BASELINE.read_text(encoding="utf-8").splitlines()
        if ln.strip()
    )


def _format_baseline(counts: Counter[str]) -> str:
    return "".join(f"{s}\n" for s in sorted(counts.elements()))


def _total(counts: Counter[str]) -> str:
    return f"{counts.total()} instance(s) in {len(counts)} signature(s)"


def main(argv: list[str]) -> int:
    if not BASELINE.is_file():
        print(f"mypy baseline not found: {BASELINE}", file=sys.stderr)
        return 2
    lines = _run_mypy()
    current = Counter(_signature(ln) for ln in lines)
    baseline = _read_baseline()
    over = sorted(s for s, n in current.items() if n > baseline[s])
    if over:
        locations: dict[str, list[str]] = {s: [] for s in over}
        for line in lines:
            signature = _signature(line)
            if signature in locations:
                locations[signature].append(line.strip())
        print("NEW mypy errors not in baseline (fix these):", file=sys.stderr)
        for s in over:
            print(
                f"  {s}  ({current[s]} now, baseline accepts {baseline[s]})",
                file=sys.stderr,
            )
            for line in locations[s]:
                print(f"      {line}", file=sys.stderr)
        extra = sum(current[s] - baseline[s] for s in over)
        print(
            f"\n{extra} new error instance(s) in {len(over)} signature(s); "
            f"baseline holds {_total(baseline)} of tracked debt.",
            file=sys.stderr,
        )
        if "--update" in argv:
            print(
                "Baseline not updated: --update only removes cleared instances.",
                file=sys.stderr,
            )
        return 1
    cleared = baseline.total() - current.total()
    if "--update" in argv:
        BASELINE.write_text(
            _format_baseline(current),
            encoding="utf-8",
            newline="\n",
        )
        print(f"mypy baseline updated: {_total(current)} ({cleared} cleared)")
        return 0
    print(
        f"mypy gate OK: no new errors. Tracked debt: {_total(current)}"
        + (
            f" ({cleared} baseline instance(s) newly cleared — run --update)"
            if cleared
            else ""
        ),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
