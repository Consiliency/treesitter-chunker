"""Stage a pinned language-pack manifest and archive without modifying the cache."""

from __future__ import annotations

import hashlib
import json
import os
import ssl
import stat
import sys
from contextlib import closing
from http.client import HTTPException
from pathlib import Path
from typing import Any, BinaryIO, cast
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    HTTPSHandler,
    ProxyHandler,
    Request,
    build_opener,
    getproxies_environment,
)

_RELEASE_URL = "https://github.com/xberg-io/tree-sitter-language-pack/releases/download/v1.20.0/parsers.json"
_MANIFEST_LIMIT = 1024 * 1024


class _VerificationError(ValueError):
    """A diagnostic suitable for display even when source URLs contain secrets."""


class _Redirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> Request | None:
        scheme = urlsplit(newurl).scheme
        if scheme not in {"http", "https"} or (
            req.type == "https" and scheme != "https"
        ):
            raise _VerificationError("Refusing unsafe transport redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _source(url: str, *, allow_file: bool) -> BinaryIO:
    scheme = urlsplit(url).scheme
    if scheme == "file" and allow_file:
        return Path.from_uri(url).open("rb")
    if scheme not in {"http", "https"}:
        raise _VerificationError(
            "Expected an HTTP(S) source or a locally configured file URI"
        )
    mode = os.environ.get("TREE_SITTER_LANGUAGE_PACK_TLS_ROOTS", "").strip().lower()
    if mode == "webpki":
        import certifi

        context = ssl.create_default_context(cafile=certifi.where())
    else:
        import truststore

        context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    proxies = getproxies_environment()
    if "all" in proxies:
        for protocol in ("http", "https"):
            proxies.setdefault(protocol, proxies["all"])
    opener = build_opener(
        ProxyHandler(proxies), HTTPSHandler(context=context), _Redirect()
    )
    # The coordinator bounds the entire worker, including resolver and TLS calls.
    return cast("BinaryIO", opener.open(url))


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise _VerificationError("Duplicate field in parser manifest")
    return result


def _entry(raw: bytes, key: str, identity: str) -> tuple[str, int, str]:
    manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    entries = manifest["platforms"]
    selected = entries[key]
    url = selected["url"]
    for entry in entries.values():
        address = entry.pop("url")
        if (
            not isinstance(address, str)
            or not address.encode("utf-8")
            or urlsplit(address).scheme
            not in {
                "http",
                "https",
                "file",
            }
        ):
            raise _VerificationError("Invalid source URL in parser manifest")
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(canonical).hexdigest() != identity:
        raise _VerificationError("Manifest metadata differs from the pinned release")
    return url, selected["size"], selected["sha256"]


def _read_manifest(stream: BinaryIO) -> bytes:
    data = stream.read(_MANIFEST_LIMIT + 1)
    if len(data) > _MANIFEST_LIMIT:
        raise _VerificationError("Parser manifest exceeds its size limit")
    return data


def _valid_archive(path: Path, size: int, digest: str) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode) or (
        sys.platform == "win32"
        and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise _VerificationError("Refusing non-regular cached bundle")
    isolated = not (path.parent.parent.stat().st_mode & 0o077) and info.st_nlink == 1
    if os.name == "posix" and (
        info.st_uid != os.getuid() or (info.st_mode & 0o022 and not isolated)
    ):
        raise _VerificationError("Refusing cached bundle writable by another user")
    if info.st_size != size:
        return False
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == digest


def _download(
    url: str, stage: Path, size: int, digest: str, *, allow_file: bool
) -> None:
    checksum = hashlib.sha256()
    remaining = size
    with (
        closing(_source(url, allow_file=allow_file)) as stream,
        stage.open("xb") as output,
    ):
        while block := stream.read(min(128 * 1024, remaining + 1)):
            remaining -= len(block)
            if remaining < 0:
                raise _VerificationError("Bundle exceeds pinned size")
            checksum.update(block)
            output.write(block)
    if remaining or checksum.hexdigest() != digest:
        raise _VerificationError(
            "Bundle size or SHA-256 differs from the pinned release"
        )


def _stage(root: Path, stage: Path, key: str, identity: str) -> str:
    mirror = os.environ.get("TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL", "").strip()
    source = mirror or _RELEASE_URL
    cached = root / "manifest.json"
    have_manifest = cached.exists()
    allow_file = have_manifest and not mirror
    if have_manifest:
        with cached.open("rb") as stream:
            raw = _read_manifest(stream)
        url, size, digest = _entry(raw, key, identity)
        name = f"{key}-{digest}.tar.zst"
        if _valid_archive(root / "bundles" / name, size, digest):
            return name
    # An explicit mirror wins on a bundle miss, even with a cached public URL.
    if not have_manifest or mirror:
        allow_file = urlsplit(source).scheme == "file"
        with closing(_source(source, allow_file=True)) as stream:
            raw = _read_manifest(stream)
        url, size, digest = _entry(raw, key, identity)
        name = f"{key}-{digest}.tar.zst"
        if not have_manifest:
            (stage / "manifest").write_bytes(raw)
    archive = root / "bundles" / name
    if have_manifest or not _valid_archive(archive, size, digest):
        _download(url, stage / "bundle", size, digest, allow_file=allow_file)
    return name


if __name__ == "__main__":
    try:
        print(_stage(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], sys.argv[4]))
    except HTTPError as error:
        sys.exit(f"HTTP {error.code} obtaining release artifact")
    except (URLError, HTTPException, OSError) as error:
        # Mirror, proxy and redirect URLs can contain credentials.
        sys.exit(f"Could not read release artifact ({type(error).__name__})")
    except _VerificationError as error:
        sys.exit(str(error))
    except (TypeError, AttributeError, KeyError, ValueError, RecursionError):
        sys.exit("Invalid parser manifest or source URI")
