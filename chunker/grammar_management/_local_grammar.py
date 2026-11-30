"""Filenames and admitted health for local grammar management candidates."""

from __future__ import annotations

import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any


def native_library_suffix(platform: str | None = None) -> str:
    return {"darwin": ".dylib", "win32": ".dll"}.get(
        sys.platform if platform is None else platform, ".so"
    )


def library_suffixes() -> tuple[str, ...]:
    native = native_library_suffix()
    return (".so",) if native == ".so" else (".so", native)


def _library_patterns() -> Iterator[tuple[str, str]]:
    for suffix in library_suffixes():
        for prefix in ("lib", "tree_sitter_"):
            yield prefix, suffix


def library_names(language: str) -> Iterator[str]:
    for prefix, suffix in _library_patterns():
        yield f"{prefix}{language}{suffix}"


def discover_libraries(directory: Path) -> Iterator[tuple[str, Path]]:
    for prefix, suffix in _library_patterns():
        for path in directory.glob(f"{prefix}*{suffix}"):
            if path.is_file():
                yield path.stem[len(prefix) :], path


#: Legacy health status for each ``probe_native_grammar`` reason (contract,
#: "Results and consumer compatibility").
_LEGACY_HEALTH = {
    "ok": "healthy",
    "missing": "missing",
    "empty": "corrupted",
    "load_failed": "corrupted",
    "parse_failed": "corrupted",
}


def legacy_health_status(reason: str) -> str:
    """Map a native admission reason to the legacy health status."""
    return _LEGACY_HEALTH.get(reason, "incompatible")


def admitted_health(
    path: Path, language: str, trusted_artifacts: Mapping[str, Mapping[str, Any]] | None
) -> dict[str, Any]:
    """Report admission for this exact candidate, including shadowed files."""
    from chunker._internal.native_admission import admit_native_candidate
    from chunker._internal.package_supplier import MISMATCH, package_supplied_digest

    path = path.absolute()
    result, _ = admit_native_candidate(path, language, trusted_artifacts)
    status = legacy_health_status(result.reason)
    issues = [] if result.supported else [f"Native admission failed: {result.reason}"]

    if (
        result.reason == "integrity_mismatch"
        and package_supplied_digest(path)[0] == MISMATCH
    ):
        # No pin can override a RECORD mismatch (one trust rule).
        issues.append(
            f"The installed package grammar {path} differs from the "
            "treesitter-chunker package RECORD; reinstall the package"
        )
    elif result.reason in {"untrusted", "integrity_mismatch"}:
        issues.append(
            f"Supply an approved SHA-256 pin for {language} via "
            "--trusted-artifacts or the user-config pin file"
        )
    if result.message:
        issues.append(result.message)
    return {
        "language": language,
        "status": status,
        "validation_reason": result.reason,
        "artifact_sha256": result.artifact_sha256,
        "path": str(path),
        "issues": issues,
    }
