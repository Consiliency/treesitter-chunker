"""Acquire the pinned language-pack platform archive for offline parsing."""

from __future__ import annotations

import math
import platform
import subprocess
import sys
import sysconfig
import time
from importlib.metadata import version
from pathlib import Path

_RELEASE = "1.20.0"
# SHA-256 of canonical v1.20.0 parsers.json with only platform URLs omitted.
# Its release asset SHA-256 is bad1eec2b1406c9d1359d53991249e99940dbfc5f36fd1bc7070874ca5d86a0f.
_METADATA_SHA256 = "fcb67e987b5e386df5bf43d95e8cde96fdb8b97a13b3571f068392745cd45203"


def _platform_key() -> str:
    system = {"win32": "windows", "darwin": "macos", "linux": "linux"}.get(sys.platform)
    machine = platform.machine().lower()
    if system == "windows":
        machine = sysconfig.get_platform().removeprefix("win-")
    if machine in {"aarch64", "arm64"}:
        machine = "arm64" if system == "macos" else "aarch64"
    elif machine == "amd64":
        machine = "x86_64"
    if system is None or machine not in {"x86_64", "aarch64", "arm64"}:
        raise RuntimeError(
            f"No verified language-pack bundle for {sys.platform}/{machine}"
        )
    return f"{system}-{machine}"


def prewarm(*, deadline: float = 300) -> Path:
    """Verify and cache the current platform bundle. The deadline is in wall seconds.

    Return the content-addressed archive path. Raise ValueError for an invalid
    budget, TimeoutError on expiry, or RuntimeError on acquisition/integrity errors.
    """
    if isinstance(deadline, bool) or not math.isfinite(deadline) or deadline <= 0:
        raise ValueError("deadline must be a finite positive number of seconds")
    expires = time.monotonic() + deadline
    import tree_sitter_language_pack as pack

    from chunker._internal.prewarm_cache import _interpreter, _local_path

    if version("tree-sitter-language-pack") != _RELEASE:
        raise RuntimeError(
            f"Verified prewarm requires tree-sitter-language-pack {_RELEASE}"
        )
    key = _platform_key()
    cache = Path(pack.cache_dir()).absolute()
    if cache.parts[-3:] != ("tree-sitter-language-pack", f"v{_RELEASE}", "libs"):
        raise RuntimeError("Unrecognized language-pack cache layout")
    # get_language() can hold the GIL waiting for the native cache lock. Its
    # owner must be able to finish or time out independently of this process.
    worker = Path(__file__).with_name("_internal") / "prewarm_cache.py"
    interpreter, env = _interpreter()
    result = subprocess.run(
        [
            interpreter,
            "-I",
            str(worker),
            str(cache.parent),
            key,
            _METADATA_SHA256,
            str(expires),
        ],
        env=env,
        capture_output=True,
        check=False,
    )
    if result.returncode == 2:
        raise TimeoutError(
            f"parsers-{key}.tar.zst exceeded the {deadline:g}-second prewarm deadline"
        )
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Could not prewarm parsers-{key}.tar.zst: {detail}")
    archive = cache.parent / "bundles" / result.stdout.decode("ascii").strip()
    return _local_path(archive) if len(str(archive)) >= 260 else archive
