"""Build the seven verified release assets or acquire the native bundle for CI."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing
import os
import re
import secrets
import shutil
import socket
import sys
import time
from contextlib import ExitStack, closing, contextmanager
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import getproxies_environment

import chunker.prewarm as api
from chunker._internal import prewarm_transport as transport

_KEYS = (
    "linux-aarch64",
    "linux-x86_64",
    "macos-arm64",
    "macos-x86_64",
    "windows-aarch64",
    "windows-x86_64",
)
_MANIFEST_ENV = "TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL"


def mirror_tag():
    return f"language-pack-mirror-v{api._RELEASE}"


def mirror_base_url():
    return f"https://github.com/Consiliency/treesitter-chunker/releases/download/{mirror_tag()}"


def mirror_manifest_url():
    return mirror_base_url() + "/parsers.json"


def verified_entries(raw, identity):
    """Authenticate against the pinned metadata and the independent release inventory."""
    try:
        transport._entry(raw, "linux-x86_64", identity)
        manifest = json.loads(raw, object_pairs_hook=transport._unique)
        if set(manifest["platforms"]) != set(_KEYS):
            raise transport._VerificationError("Unexpected parser platform inventory")
        return {key: transport._entry(raw, key, identity) for key in _KEYS}
    except transport._VerificationError:
        raise
    except (KeyError, TypeError, AttributeError, ValueError, RecursionError) as exc:
        raise transport._VerificationError(
            "Invalid parser manifest or source URI"
        ) from exc


def _asset(key):
    return f"parsers-{key}.tar.zst"


def _check_routes(raw, base_url, identity):
    for key, (url, _, _) in verified_entries(raw, identity).items():
        if url != f"{base_url}/{_asset(key)}":
            raise transport._VerificationError(
                f"Unexpected mirror archive URL for {key}"
            )


def rewrite_manifest(raw, base_url, *, identity=None):
    identity = api._METADATA_SHA256 if identity is None else identity
    entries = verified_entries(raw, identity)
    manifest = json.loads(raw, object_pairs_hook=transport._unique)
    for key in entries:
        manifest["platforms"][key]["url"] = f"{base_url}/{_asset(key)}"
    rewritten = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    _check_routes(rewritten, base_url, identity)
    return rewritten


def build(out, *, base_url=None, source_url=None, identity=None):
    base_url = mirror_base_url() if base_url is None else base_url
    source_url = transport._RELEASE_URL if source_url is None else source_url
    identity = api._METADATA_SHA256 if identity is None else identity
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        raise ValueError("Mirror output directory must be empty")
    # The exclusive stage also serializes two builders targeting the same empty dir.
    stage = out / ".mirror-build"
    stage.mkdir(mode=0o700)
    with ExitStack() as rollback, ExitStack() as cleanup:
        cleanup.callback(shutil.rmtree, stage)
        if any(path != stage for path in out.iterdir()):
            raise ValueError("Mirror output directory must be empty")
        # The transport ordinarily inherits its timeout from a supervising worker.
        cleanup.callback(socket.setdefaulttimeout, socket.getdefaulttimeout())
        socket.setdefaulttimeout(90)
        with closing(transport._source(source_url, allow_file=True)) as stream:
            raw = transport._read_manifest(stream)
        entries = verified_entries(raw, identity)
        rewritten = rewrite_manifest(raw, base_url, identity=identity)
        allow_file = urlsplit(source_url).scheme == "file"
        inventory = []
        for key, (url, size, digest) in entries.items():
            name = _asset(key)
            transport._download(
                url,
                stage / name,
                size,
                digest,
                allow_file=allow_file,
            )
            inventory.append((name, size, digest))
        (stage / "parsers.json").write_bytes(rewritten)
        inventory.append(
            ("parsers.json", len(rewritten), hashlib.sha256(rewritten).hexdigest())
        )
        for name, size, digest in inventory:
            (stage / name).replace(out / name)
            rollback.callback((out / name).unlink)
            print(f"{name} {size} {digest}")
        cleanup.close()
        rollback.pop_all()


def _diagnostic(exc):
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code} obtaining release artifact"
    if isinstance(exc, TimeoutError):
        return "Prewarm deadline exceeded"
    if isinstance(exc, (HTTPException, OSError)):
        return f"Could not read release artifact ({type(exc).__name__})"
    # Source/proxy URLs, including query strings, may contain credentials.
    return re.sub(r"(?i)\b[a-z][a-z0-9+.-]*://\S+", "[source]", str(exc))


def _remaining(expires):
    seconds = expires - time.monotonic()
    if seconds <= 0:
        raise TimeoutError("Prewarm deadline exceeded")
    return seconds


def _serve_manifest(status, route, source_url, base_url, identity, expires):
    """One-use loopback adapter. Report the validation result before replying."""

    def watch_caller():
        # A killed CI process cannot run its finally block. Its OS sentinel also
        # wakes this helper while the network thread is blocked in DNS or TLS.
        multiprocessing.parent_process().join()
        os._exit(1)

    Thread(target=watch_caller, daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(min(90, _remaining(expires)))
            super().setup()

        def do_GET(self):
            if self.path != route:
                self.send_error(404)
                return
            self.server.consumed = True
            try:
                with closing(transport._source(source_url, allow_file=True)) as stream:
                    raw = transport._read_manifest(stream)
                _check_routes(raw, base_url, identity)
            except (OSError, ValueError, HTTPException) as exc:
                status.send(_diagnostic(exc))
                self.send_error(502)
                return
            status.send(None)
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    with status, HTTPServer(("127.0.0.1", 0), Handler) as server:
        status.send(server.server_port)
        server.consumed = False
        while not server.consumed and (left := expires - time.monotonic()) > 0:
            server.timeout = min(90, left)
            server.handle_request()


@contextmanager
def _environment(**values):
    saved = {name: os.environ.get(name) for name in values}
    try:
        os.environ.update(values)
        yield
    finally:
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def _mirror_attempt(source_url, deadline):
    expires = time.monotonic() + deadline
    route = "/" + secrets.token_urlsafe(24)
    # Spawn on every OS: forking a multithreaded CI/test process is unsafe.
    context = multiprocessing.get_context("spawn")
    receive, send = context.Pipe(duplex=False)
    with receive, send:
        helper = context.Process(
            target=_serve_manifest,
            args=(
                send,
                route,
                source_url,
                mirror_base_url(),
                api._METADATA_SHA256,
                expires,
            ),
            daemon=True,
        )
        helper.start()
        try:
            send.close()
            if not receive.poll(min(90, _remaining(expires))):
                raise TimeoutError("Manifest adapter startup exceeded deadline")
            port = receive.recv()
            bypass = getproxies_environment().get("no", "")
            address = f"127.0.0.1:{port}"
            bypass = ",".join(filter(None, [bypass, address]))
            with _environment(
                **{_MANIFEST_ENV: f"http://{address}{route}"},
                no_proxy=bypass,
                NO_PROXY=bypass,
            ):
                try:
                    archive = api.prewarm(deadline=_remaining(expires))
                except RuntimeError as exc:
                    if receive.poll() and (detail := receive.recv()):
                        raise RuntimeError(detail) from exc
                    raise
            # A real verifier succeeds without consulting this route only after
            # authenticating the cached manifest and digest-checking the archive.
            if not receive.poll():
                print("Verified cache reused")
            return archive
        except EOFError as exc:
            raise RuntimeError("Manifest adapter exited unexpectedly") from exc
        finally:
            if helper.is_alive():
                helper.kill()
            helper.join()
            helper.close()


def _attempt(label, url, deadline):
    if label == "mirror":
        return _mirror_attempt(url, deadline)
    with _environment(**{_MANIFEST_ENV: url}):
        return api.prewarm(deadline=deadline)


def acquire(
    *,
    sources=None,
    attempts=3,
    deadline=90,
    backoff=(10, 30),
    prewarm=None,
    sleep=time.sleep,
):
    if not math.isfinite(deadline) or deadline <= 0:
        raise ValueError("Deadline must be finite and positive")
    if not 1 <= attempts <= 3 or len(backoff) < attempts - 1:
        raise ValueError("Expected one to three acquisition rounds with backoffs")
    if sources is None:
        sources = (
            ("mirror", mirror_manifest_url()),
            ("upstream", transport._RELEASE_URL),
        )
    if not sources:
        raise ValueError("Expected at least one configured source")
    prewarm = _attempt if prewarm is None else prewarm
    tried = []
    detail = ""
    for number in range(attempts):
        if number:
            sleep(backoff[number - 1])
        for label, url in sources:
            tried.append(label)
            print(f"{label} attempt (round {number + 1})", flush=True)
            try:
                archive = prewarm(label, url, deadline)
            except (RuntimeError, OSError, ValueError, HTTPException) as exc:
                detail = _diagnostic(exc)
                print(
                    f"Warning: {label} attempt failed: {detail}",
                    file=sys.stderr,
                    flush=True,
                )
                continue
            outcome = (
                "fallback attempt"
                if label == "upstream" and "mirror" in tried
                else "attempt"
            )
            print(f"verified bundle ready ({label} {outcome} succeeded)")
            return archive
    raise RuntimeError(
        f"Acquisition failed after attempts [{', '.join(tried)}]: {detail}"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    builder = commands.add_parser(
        "build", help="Build verified mirror assets in an empty directory"
    )
    builder.add_argument("--out", required=True, type=Path)
    builder.add_argument(
        "--base-url", help="Base URL to write into the mirror manifest"
    )
    builder.add_argument("--source-url", help="Pinned source manifest location")
    consumer = commands.add_parser(
        "acquire", help="Verify or acquire the native CI bundle"
    )
    consumer.add_argument(
        "--mirror-only", action="store_true", help="Try the mirror exactly once"
    )
    consumer.add_argument(
        "--deadline", type=float, default=90, help="Seconds per attempt"
    )
    args = parser.parse_args(argv)
    try:
        if args.command == "build":
            build(args.out, base_url=args.base_url, source_url=args.source_url)
        elif args.mirror_only:
            acquire(
                sources=(("mirror", mirror_manifest_url()),),
                attempts=1,
                deadline=args.deadline,
            )
        else:
            acquire(deadline=args.deadline)
    except (RuntimeError, ValueError, OSError, HTTPException) as exc:
        print(_diagnostic(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
