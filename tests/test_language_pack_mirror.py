"""Offline build and acquisition checks against independent release and request oracles."""

from __future__ import annotations

import hashlib
import json
import multiprocessing
import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

import psutil
import pytest

import chunker.prewarm as api
from chunker._internal import prewarm_transport
from scripts import language_pack_mirror as tool
from tests.loopback_http import LoopbackHTTPServer

KEYS = (
    "linux-aarch64",
    "linux-x86_64",
    "macos-arm64",
    "macos-x86_64",
    "windows-aarch64",
    "windows-x86_64",
)
NATIVE = api._platform_key()
BODIES = {k: f"archive of {k}\n".encode() for k in KEYS}
FIXTURE = Path(__file__).parent / "fixtures/prewarm/parsers-v1.20.0.json"
CANONICAL = "https://github.com/Consiliency/treesitter-chunker/releases/download/language-pack-mirror-v1.20.0"
UPSTREAM = "https://github.com/xberg-io/tree-sitter-language-pack/releases/download/v1.20.0/parsers.json"
MANIFEST = "TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL"
ENV_KEYS = (MANIFEST, "no_proxy", "NO_PROXY")


def archive_path(key):
    return f"/parsers-{key}.tar.zst"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def metadata(entries):
    return {"version": "1.20.0", "platforms": entries, "languages": {}, "groups": {}}


def identity(record):
    stripped = {
        **record,
        "platforms": {
            k: {field: value for field, value in entry.items() if field != "url"}
            for k, entry in record["platforms"].items()
        },
    }
    return digest(json.dumps(stripped, sort_keys=True, separators=(",", ":")).encode())


class Endpoint:
    def __init__(self, ledger, label):
        self.requests = []
        self.assets = {}
        endpoint = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                endpoint.requests.append(self.path)
                ledger.append((label, self.path))
                value = endpoint.assets.get(self.path)
                if callable(value):
                    value = value()
                if value is None:
                    self.send_error(404)
                    return
                if isinstance(value, str):
                    self.send_response(302)
                    self.send_header("Location", value)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(value)))
                self.end_headers()
                try:
                    self.wfile.write(value)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def log_message(self, *args):
                pass

        self.server = LoopbackHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(
            target=self.server.serve_forever, args=(0.02,), daemon=True
        )
        self.thread.start()
        self.manifest = metadata(
            {
                k: {
                    "url": self.base + archive_path(k),
                    "sha256": digest(body),
                    "size": len(body),
                }
                for k, body in BODIES.items()
            }
        )
        self.assets["/parsers.json"] = json.dumps(self.manifest).encode()
        self.assets.update({archive_path(k): body for k, body in BODIES.items()})

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


@pytest.fixture
def sites(monkeypatch):
    ledger = []
    mirror = Endpoint(ledger, "mirror")
    upstream = Endpoint(ledger, "upstream")
    try:
        for key in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
            value = "127.0.0.1" if key == "no_proxy" else "http://127.0.0.1:9"
            monkeypatch.setenv(key, value)
            monkeypatch.setenv(key.upper(), value)
        monkeypatch.setattr(api, "_METADATA_SHA256", identity(upstream.manifest))
        # The trusted route base is independent of what the manifest says.
        monkeypatch.setattr(tool, "mirror_base_url", lambda: mirror.base)
        monkeypatch.setattr(
            prewarm_transport, "_RELEASE_URL", upstream.base + "/parsers.json"
        )
        yield mirror, upstream, ledger
    finally:
        mirror.close()
        upstream.close()


@pytest.fixture
def cache_parent(tmp_path):
    if sys.platform == "win32" and not tmp_path.is_relative_to(
        Path(os.environ["LOCALAPPDATA"])
    ):
        with tempfile.TemporaryDirectory(dir=os.environ["LOCALAPPDATA"]) as local:
            yield Path(local)
    else:
        yield tmp_path


@pytest.fixture
def cache(cache_parent, monkeypatch):
    base = cache_parent / "private pack cache"
    monkeypatch.setenv("TREE_SITTER_LANGUAGE_PACK_CACHE_DIR", str(base))
    return base / "tree-sitter-language-pack" / "v1.20.0"


def assert_native_bundle(cache):
    archive = cache / "bundles" / f"{NATIVE}-{digest(BODIES[NATIVE])}.tar.zst"
    assert archive.read_bytes() == BODIES[NATIVE]
    return archive


def caller_environment():
    return {k: os.environ.get(k) for k in ENV_KEYS}


def test_mirror_urls_name_the_canonical_repository_and_pinned_release(monkeypatch):
    assert tool.mirror_tag() == "language-pack-mirror-v1.20.0"
    assert tool.mirror_base_url() == CANONICAL
    assert tool.mirror_manifest_url() == CANONICAL + "/parsers.json"
    monkeypatch.setattr(api, "_RELEASE", "9.8.7")
    assert tool.mirror_tag() == "language-pack-mirror-v9.8.7"
    assert (
        tool.mirror_manifest_url()
        == CANONICAL.replace("1.20.0", "9.8.7") + "/parsers.json"
    )


def test_rewritten_real_manifest_keeps_pinned_identity():
    raw = FIXTURE.read_bytes()
    assert (
        digest(raw)
        == "bad1eec2b1406c9d1359d53991249e99940dbfc5f36fd1bc7070874ca5d86a0f"
    )
    expected = json.loads(raw)
    rewritten = tool.rewrite_manifest(raw, CANONICAL)
    assert set(expected["platforms"]) == set(KEYS)
    for key in KEYS:
        official = expected["platforms"][key]
        official["url"] = CANONICAL + archive_path(key)
        assert prewarm_transport._entry(rewritten, key, api._METADATA_SHA256) == (
            official["url"],
            official["size"],
            official["sha256"],
        )
    assert json.loads(rewritten) == expected


@pytest.mark.parametrize(
    "change",
    [
        "digest",
        "empty",
        "missing",
        "extra",
        "duplicate",
        "pinned-missing",
        "pinned-extra",
    ],
)
def test_build_rejects_a_manifest_that_differs_from_the_pin(sites, tmp_path, change):
    _, upstream, _ = sites
    entries = upstream.manifest["platforms"]
    if change == "digest":
        entries[NATIVE]["sha256"] = "0" * 64
    elif change == "empty":
        entries.clear()
    elif change.endswith("missing"):
        del entries["macos-arm64"]
    elif change.endswith("extra"):
        entries["unexpected"] = entries[NATIVE].copy()
    raw = json.dumps(upstream.manifest).encode()
    if change == "duplicate":
        raw = raw.replace(b'"version":', b'"version":"1.20.0","version":', 1)
    upstream.assets["/parsers.json"] = raw
    pin = (
        identity(upstream.manifest)
        if change.startswith("pinned-")
        else api._METADATA_SHA256
    )
    out = tmp_path / "invalid"
    with pytest.raises(ValueError):
        tool.build(out, identity=pin)
    assert upstream.requests == ["/parsers.json"]
    assert list(out.iterdir()) == []


@pytest.mark.parametrize("corrupt", [None, *KEYS])
def test_build_verifies_every_archive_and_writes_the_manifest_last(
    sites, tmp_path, corrupt, capsys, monkeypatch
):
    mirror, upstream, _ = sites
    out = tmp_path / "assets"
    observations = []
    if corrupt:
        upstream.assets[archive_path(corrupt)] = b"X" * len(BODIES[corrupt])

    def observe_download(body):
        observations.append({p.name for p in out.iterdir()})
        return body

    for k in KEYS:
        path = archive_path(k)
        upstream.assets[path] = partial(observe_download, upstream.assets[path])
    if corrupt:
        with pytest.raises(ValueError, match="size or SHA-256"):
            tool.build(out)
        assert list(out.iterdir()) == []
        return
    expected_archives = {archive_path(k)[1:] for k in KEYS}
    at_manifest_rename = []
    replace = Path.replace

    def observe_replace(source, destination):
        if destination == out / "parsers.json":
            at_manifest_rename.append({p.name for p in out.iterdir() if p.is_file()})
        return replace(source, destination)

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", observe_replace)
        tool.build(out)
    assert len(at_manifest_rename) == 1
    assert at_manifest_rename[0] == expected_archives
    assert len(observations) == len(KEYS)
    assert all("parsers.json" not in names for names in observations)
    assert {p.name for p in out.iterdir()} == expected_archives | {"parsers.json"}
    emitted = capsys.readouterr().out.splitlines()
    for p in out.iterdir():
        assert p.is_file() and not p.is_symlink()
        body = p.read_bytes()
        assert f"{p.name} {len(body)} {digest(body)}" in emitted
    for k in KEYS:
        assert (out / archive_path(k)[1:]).read_bytes() == BODIES[k]
    manifest = (out / "parsers.json").read_bytes()
    assert {k: e["url"] for k, e in json.loads(manifest)["platforms"].items()} == {
        k: mirror.base + archive_path(k) for k in KEYS
    }
    upstream.requests.clear()
    with pytest.raises(ValueError, match="empty"):
        tool.build(out)
    assert (out / "parsers.json").read_bytes() == manifest
    assert upstream.requests == []


@pytest.mark.parametrize("redirect", [False, True])
def test_built_mirror_feeds_the_verified_prewarm(sites, tmp_path, cache, redirect):
    mirror, upstream, _ = sites
    out = tmp_path / "served assets"
    tool.build(out)
    mirror.assets = {"/" + p.name: p.read_bytes() for p in out.iterdir()}
    good = mirror.assets["/parsers.json"]
    # A separate prevalidation GET followed by a verifier GET receives different bytes.
    mirror.assets["/parsers.json"] = lambda: (
        good if mirror.requests.count("/parsers.json") == 1 else b"{}"
    )
    paths = ["/parsers.json", archive_path(NATIVE)]
    if redirect:
        mirror.assets["/asset-storage"] = mirror.assets[archive_path(NATIVE)]
        mirror.assets[archive_path(NATIVE)] = "/asset-storage"
        paths.append("/asset-storage")
    upstream.assets.clear()
    upstream.requests.clear()
    before = caller_environment()
    assert tool.main(["acquire", "--mirror-only"]) == 0
    assert caller_environment() == before
    assert mirror.requests == paths
    assert upstream.requests == []
    assert_native_bundle(cache)
    assert (cache / "manifest.json").read_bytes() == good


@pytest.mark.parametrize(
    "foreign", ["native", "other", "lookalike-path", "lookalike-host"]
)
def test_mirror_only_rejects_foreign_archive_urls(sites, cache, foreign, capsys):
    mirror, upstream, _ = sites
    key = NATIVE if foreign == "native" else next(k for k in KEYS if k != NATIVE)
    base = {
        "lookalike-path": mirror.base + "/extra",
        "lookalike-host": mirror.base.replace("127.0.0.1", "localhost"),
    }.get(foreign, upstream.base)
    mirror.manifest["platforms"][key]["url"] = base + archive_path(key)
    mirror.assets["/parsers.json"] = json.dumps(mirror.manifest).encode()
    before = caller_environment()
    assert tool.main(["acquire", "--mirror-only"]) == 1
    assert caller_environment() == before
    assert mirror.requests == ["/parsers.json"]
    assert upstream.requests == []
    assert "manifest.json" not in {p.name for p in cache.iterdir()}
    message = capsys.readouterr().err
    assert f"Unexpected mirror archive URL for {key}" in message
    assert "attempts [mirror]" in message and "upstream" not in message


def test_failed_mirror_falls_back_only_in_normal_mode(sites, cache, capsys):
    mirror, upstream, ledger = sites
    mirror.assets.clear()
    assert tool.main(["acquire", "--mirror-only"]) == 1
    assert ledger == [("mirror", "/parsers.json")]
    capsys.readouterr()
    ledger.clear()
    assert tool.main(["acquire"]) == 0
    assert ledger == [
        ("mirror", "/parsers.json"),
        ("upstream", "/parsers.json"),
        ("upstream", archive_path(NATIVE)),
    ]
    assert mirror.requests == ["/parsers.json"] * 2
    assert upstream.requests == ["/parsers.json", archive_path(NATIVE)]
    assert_native_bundle(cache)
    out, err = capsys.readouterr()
    assert "verified bundle ready (upstream fallback attempt succeeded)" in out
    assert "Warning: mirror attempt failed: HTTP 404" in err


@pytest.mark.parametrize("initial", [None, "already set"])
def test_acquire_tries_mirror_then_upstream_each_round(monkeypatch, initial):
    for k in ENV_KEYS:
        if initial is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, initial)
    before = caller_environment()
    calls, sleeps = [], []

    def attempt(label, url, deadline):
        calls.append((label, url, deadline))
        if len(calls) < 4:
            raise RuntimeError("source declined")

    tool.acquire(prewarm=attempt, sleep=sleeps.append)
    assert (
        calls
        == [("mirror", CANONICAL + "/parsers.json", 90), ("upstream", UPSTREAM, 90)] * 2
    )
    assert sleeps == [10]
    assert caller_environment() == before

    def fail_verification(*, deadline):
        assert os.environ[MANIFEST].startswith("http://127.0.0.1:")
        bypass = [initial] if initial else []
        bypass.append(urlsplit(os.environ[MANIFEST]).netloc)
        assert os.environ["no_proxy"].split(",") == bypass
        raise RuntimeError("local failure")

    monkeypatch.setattr(api, "prewarm", fail_verification)
    assert tool.main(["acquire", "--mirror-only"]) == 1
    assert caller_environment() == before


def test_acquire_fails_closed_after_three_rounds(monkeypatch, capsys):
    calls, sleeps = [], []

    def fail(label, url, deadline):
        calls.append(label)
        raise RuntimeError(
            f"local error {len(calls)} at https://user:credential@invalid.test/?token=secret"
        )

    monkeypatch.setattr(
        tool, "acquire", partial(tool.acquire, prewarm=fail, sleep=sleeps.append)
    )
    assert tool.main(["acquire"]) == 1
    assert calls == ["mirror", "upstream"] * 3
    assert sleeps == [10, 30]
    out, err = capsys.readouterr()
    assert (
        "attempts [mirror, upstream, mirror, upstream, mirror, upstream]: local error 6"
        in err
    )
    assert "credential" not in out + err and "secret" not in out + err
    assert "verified bundle ready" not in out


@pytest.mark.parametrize("initial", [None, "caller's manifest"])
@pytest.mark.parametrize("error", [None, RuntimeError, TimeoutError, KeyboardInterrupt])
def test_upstream_attempt_restores_environment(monkeypatch, initial, error):
    if initial is None:
        monkeypatch.delenv(MANIFEST, raising=False)
    else:
        monkeypatch.setenv(MANIFEST, initial)
    before = caller_environment()
    calls = []

    def verify(*, deadline):
        calls.append((os.environ[MANIFEST], deadline))
        if error:
            raise error("verification interrupted")
        return b"verified"

    monkeypatch.setattr(api, "prewarm", verify)
    if error:
        with pytest.raises(error, match="verification interrupted"):
            tool._attempt("upstream", UPSTREAM, 90)
    else:
        assert tool._attempt("upstream", UPSTREAM, 90) == b"verified"
    assert calls == [(UPSTREAM, 90)]
    assert caller_environment() == before


def test_mirror_only_never_asks_upstream(monkeypatch, capsys):
    calls = []

    def fail(*, deadline):
        calls.append(os.environ[MANIFEST])
        raise RuntimeError("installed version mismatch")

    monkeypatch.setattr(api, "prewarm", fail)
    assert tool.main(["acquire", "--mirror-only"]) == 1
    assert len(calls) == 1 and calls[0].startswith("http://127.0.0.1:")
    out, err = capsys.readouterr()
    assert "attempts [mirror]: installed version mismatch" in err
    assert "upstream" not in out + err


def test_verified_cache_hit_and_invalid_cache_make_no_source_requests(
    sites, cache, monkeypatch, capsys
):
    mirror, upstream, ledger = sites
    assert tool.main(["acquire", "--mirror-only"]) == 0
    archive = assert_native_bundle(cache)
    available = mirror.assets
    mirror.assets = {}
    upstream.assets.clear()
    ledger.clear()
    capsys.readouterr()
    assert tool.main(["acquire", "--mirror-only"]) == 0
    out, _ = capsys.readouterr()
    assert out.splitlines() == [
        "mirror attempt (round 1)",
        "Verified cache reused",
        "verified bundle ready (mirror attempt succeeded)",
    ]
    assert ledger == []
    with monkeypatch.context() as m:
        m.setattr(api, "version", lambda name: "0.0")
        assert tool.main(["acquire", "--mirror-only"]) == 1
    out, err = capsys.readouterr()
    assert "requires tree-sitter-language-pack 1.20.0" in err
    assert "cache reused" not in out and ledger == []
    cached = cache / "manifest.json"
    good = cached.read_bytes()
    cached.write_bytes(b'{"bad":true}')
    assert tool.main(["acquire", "--mirror-only"]) == 1
    out, err = capsys.readouterr()
    assert "Invalid parser manifest" in err and "cache reused" not in out
    assert "upstream" not in out + err
    assert ledger == []
    cached.write_bytes(good)
    archive.write_bytes(b"X" * len(BODIES[NATIVE]))
    mirror.assets = available
    assert tool.main(["acquire", "--mirror-only"]) == 0
    assert_native_bundle(cache)
    out, _ = capsys.readouterr()
    assert "cache reused" not in out and "verified bundle ready" in out
    assert ledger == [("mirror", "/parsers.json"), ("mirror", archive_path(NATIVE))]


def test_blocked_manifest_adapter_is_reaped_on_deadline(
    sites, cache, capsys, monkeypatch
):
    mirror, upstream, _ = sites
    # A 5s deadline passed on Linux but expired before the request on macOS.
    # Under Linux platform-core coverage, mirror attempts took 1.15–1.22s and
    # the 60s stall took 60.07s. Linux smoke caps the whole test at 60s.
    # The 60s attempt passed on both macOS and Windows in platform core.
    attempt_seconds = 30 if sys.platform == "linux" else 60
    cleanup_grace = 15
    entered, release = threading.Event(), threading.Event()

    def stall():
        entered.set()
        release.wait()
        return b""

    mirror.assets["/parsers.json"] = stall
    # "deadline exceeded" is also printed for a relayed socket timeout, so record
    # the budget each verifier call was given and the exception type it raised.
    verifier, outcomes = api.prewarm, []

    def observe_verifier(*, deadline=300):  # same signature as chunker.prewarm.prewarm
        try:
            return verifier(deadline=deadline)
        except BaseException as exc:
            outcomes.append((deadline, type(exc)))
            raise

    monkeypatch.setattr(api, "prewarm", observe_verifier)
    before = caller_environment()
    original = {p.pid for p in multiprocessing.active_children()}
    with ThreadPoolExecutor(max_workers=1) as executor:
        deadline = time.monotonic() + attempt_seconds
        future = executor.submit(
            tool.main, ["acquire", "--mirror-only", "--deadline", str(attempt_seconds)]
        )
        try:
            assert entered.wait(attempt_seconds), "mirror request never reached handler"
            active = {p.pid for p in multiprocessing.active_children()} - original
            assert len(active) == 1
            helper = psutil.Process(active.pop())
            assert (
                future.result(timeout=deadline + cleanup_grace - time.monotonic()) == 1
            )
            assert time.monotonic() >= deadline
            # Exactly one verifier call raised. It was given no more than the CLI
            # budget, and the exception leaving it was TimeoutError, not the
            # RuntimeError it raises when the adapter relays a failure.
            ((budget, raised),) = outcomes
            assert 0 < budget <= attempt_seconds
            assert raised is TimeoutError
            assert "deadline exceeded" in capsys.readouterr().err
            assert not helper.is_running()
            assert caller_environment() == before
            assert mirror.requests == ["/parsers.json"] and upstream.requests == []
            assert {p.name for p in cache.iterdir()} == {".download.lock"}
        finally:
            release.set()


def test_build_cli_allows_local_archives_only_from_a_file_manifest(sites, tmp_path):
    mirror, upstream, _ = sites
    for k, entry in upstream.manifest["platforms"].items():
        path = tmp_path / archive_path(k)[1:]
        path.write_bytes(BODIES[k])
        entry["url"] = path.as_uri()
    source = tmp_path / "source.json"
    raw = json.dumps(upstream.manifest).encode()
    source.write_bytes(raw)
    out = tmp_path / "assets"
    upstream.assets["/parsers.json"] = raw
    assert tool.main(["build", "--out", str(out)]) == 1
    assert list(out.iterdir()) == []
    assert (
        tool.main(
            [
                "build",
                "--out",
                str(out),
                "--source-url",
                source.as_uri(),
                "--base-url",
                mirror.base,
            ]
        )
        == 0
    )
    assert (out / archive_path(NATIVE)[1:]).read_bytes() == BODIES[NATIVE]


def test_build_failed_publication_rolls_back_and_can_be_retried(
    sites, tmp_path, monkeypatch
):
    out = tmp_path / "assets"
    replace = Path.replace

    def fail_manifest(stage, destination):
        if destination == out / "parsers.json":
            raise PermissionError("injected publication failure")
        return replace(stage, destination)

    with monkeypatch.context() as m:
        m.setattr(Path, "replace", fail_manifest)
        with pytest.raises(PermissionError, match="injected"):
            tool.build(out)
    assert list(out.iterdir()) == []
    tool.build(out)
    assert len(list(out.iterdir())) == 7


def test_mirror_adapter_reaps_after_cancellation(monkeypatch):
    before = caller_environment()
    original = {p.pid for p in multiprocessing.active_children()}
    helpers = []

    def cancel(*, deadline):
        helpers.extend(
            psutil.Process(p.pid)
            for p in multiprocessing.active_children()
            if p.pid not in original
        )
        raise KeyboardInterrupt

    monkeypatch.setattr(api, "prewarm", cancel)
    with pytest.raises(KeyboardInterrupt):
        tool.main(["acquire", "--mirror-only"])
    assert len(helpers) == 1 and not helpers[0].is_running()
    assert caller_environment() == before
