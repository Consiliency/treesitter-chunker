"""Loopback-only acquisition and native-cache integration on the locked pack."""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import psutil
import pytest
import tree_sitter_language_pack as pack
from typer.testing import CliRunner

import chunker.prewarm as api
from chunker._internal import prewarm_cache, prewarm_transport
from cli.setup_command import app
from tests.loopback_http import LoopbackHTTPServer

KEY = api._platform_key()
CONTENT = b"verified test release\n" * 100
FIXTURE = Path(__file__).parent / "fixtures/prewarm/parsers-v1.20.0.json"


class Mirror:
    def __init__(self):
        self.body = CONTENT
        self.requests = []
        self.paths = {}
        self.delays = {}
        self.wait_path = None
        self.entered = threading.Event()
        self.release = threading.Event()
        mirror = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path
                mirror.requests.append(path)
                if path == mirror.wait_path:
                    mirror.entered.set()
                    mirror.release.wait(8)
                time.sleep(mirror.delays.get(path, 0))
                if path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/manifest")
                    self.end_headers()
                    return
                body = mirror.paths.get(path)
                if body is None:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                try:
                    for start in range(0, len(body), 220):
                        self.wfile.write(body[start : start + 220])
                        self.wfile.flush()
                        if path == "/bundle":
                            time.sleep(mirror.trickle)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def log_message(self, *args):
                pass

        self.trickle = 0
        self.server = LoopbackHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def install(self, patch, body=CONTENT):
        self.body = body
        entry = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        metadata = {
            "version": "1.20.0",
            "platforms": {KEY: entry.copy()},
            "languages": {"typescript": {"group": "all", "size": 1}},
            "groups": {"all": ["typescript"]},
        }
        self.identity = hashlib.sha256(
            json.dumps(metadata, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        patch.setattr(api, "_METADATA_SHA256", self.identity)
        self.manifest = metadata
        metadata["platforms"][KEY]["url"] = self.url + "/bundle"
        self.paths["/manifest"] = (
            json.dumps(metadata, indent=1).replace("\n", "\r\n").encode()
        )
        self.paths["/bundle"] = body


@pytest.fixture
def cache_parent(tmp_path):
    if sys.platform == "win32" and not tmp_path.is_relative_to(
        Path(os.environ["LOCALAPPDATA"])
    ):
        # CI may place pytest scratch outside the supported Windows cache root.
        with tempfile.TemporaryDirectory(dir=os.environ["LOCALAPPDATA"]) as local:
            yield Path(local)
    else:
        yield tmp_path


@pytest.fixture
def mirror(cache_parent, monkeypatch):
    site = Mirror()
    site.base = cache_parent / "cache with space"
    monkeypatch.setenv("TREE_SITTER_LANGUAGE_PACK_CACHE_DIR", str(site.base))
    site.root = site.base / "tree-sitter-language-pack" / "v1.20.0"
    monkeypatch.setenv("TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL", site.url + "/manifest")
    for key in ("http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        value = "127.0.0.1,localhost" if key == "no_proxy" else "http://127.0.0.1:9"
        monkeypatch.setenv(key, value)
        monkeypatch.setenv(key.upper(), value)
    site.install(monkeypatch)
    try:
        yield site
    finally:
        site.release.set()
        site.server.shutdown()
        site.server.server_close()
        site.thread.join(timeout=5)


def test_release_identity():
    raw = FIXTURE.read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "bad1eec2b1406c9d1359d53991249e99940dbfc5f36fd1bc7070874ca5d86a0f"
    )
    for key, official in json.loads(raw)["platforms"].items():
        assert prewarm_transport._entry(raw, key, api._METADATA_SHA256) == (
            official["url"],
            official["size"],
            official["sha256"],
        )


@pytest.mark.parametrize(
    "budget", [0, -1, float("nan"), float("inf"), True, "30", None, 10**512]
)
def test_invalid_deadline(budget):
    with pytest.raises(ValueError, match="finite positive"):
        api.prewarm(deadline=budget)


def test_cli_configured_cache_and_offline_reuse(mirror):
    configured = mirror.base.parent / "pack config"
    # The binding retains PackConfig.cache_dir for process lifetime.
    script = """
import json, os, sys, tree_sitter_language_pack as pack
import chunker.prewarm as api
from typer.testing import CliRunner
from cli.main import app
pack.configure(pack.PackConfig(cache_dir=sys.argv[1]))
api._METADATA_SHA256 = sys.argv[2]
result = CliRunner().invoke(app, ["setup", "prewarm", "--deadline", "10"])
assert result.exit_code == 0, result.output
os.environ['TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL'] = sys.argv[3]
assert str(api.prewarm()) == result.stdout.strip()
print(json.dumps([pack.cache_dir(), result.stdout.strip()]))
"""
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            script,
            str(configured),
            mirror.identity,
            mirror.url + "/offline",
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    libs, archive = map(Path, json.loads(result.stdout))
    assert archive.parent.parent.samefile(libs.parent)
    assert archive.parent.parent.parent.parent.samefile(configured)
    assert archive.name == f"{KEY}-{hashlib.sha256(CONTENT).hexdigest()}.tar.zst"
    assert archive.read_bytes() == CONTENT
    assert not mirror.root.exists()
    assert (libs.parent / "manifest.json").read_bytes() == mirror.paths["/manifest"]
    assert mirror.requests == ["/manifest", "/bundle"]


def test_file_sources_and_offline_miss(mirror, monkeypatch, tmp_path):
    manifest = tmp_path / "local manifest.json"
    bundle = tmp_path / "local bundle.tar.zst"
    mirror.manifest["platforms"][KEY]["url"] = bundle.as_uri()
    manifest.write_text(json.dumps(mirror.manifest), encoding="utf-8")
    monkeypatch.setenv("TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL", manifest.as_uri())
    with pytest.raises(RuntimeError, match="Could not read release artifact"):
        api.prewarm()
    assert not (mirror.root / "manifest.json").exists()
    bundle.write_bytes(CONTENT)
    assert api.prewarm(deadline=1e20).read_bytes() == CONTENT
    assert mirror.requests == []


@pytest.mark.parametrize(
    "failure", ["digest", "short", "oversize", "metadata", "duplicate"]
)
def test_failed_acquisition_preserves_cache(mirror, failure):
    root = mirror.root
    (root / "libs").mkdir(parents=True, mode=0o700)
    for directory in (root, root.parent, mirror.base):
        directory.chmod(0o700)
    old = root / "libs/retained"
    old.write_bytes(b"working extracted grammar")
    if failure == "metadata":
        mirror.manifest["platforms"][KEY]["sha256"] = hashlib.sha256(
            b"replacement"
        ).hexdigest()
        mirror.manifest["platforms"][KEY]["size"] = len(b"replacement")
        mirror.paths["/manifest"] = json.dumps(mirror.manifest).encode()
        mirror.paths["/bundle"] = b"replacement"
    elif failure == "duplicate":
        mirror.paths["/manifest"] = mirror.paths["/manifest"].replace(
            b"{", b'{"version":"1.20.0",', 1
        )
    else:
        mirror.paths["/bundle"] = {
            "digest": b"X" * len(CONTENT),
            "short": CONTENT[:-1],
            "oversize": CONTENT + b"!",
        }[failure]
    with pytest.raises(RuntimeError):
        api.prewarm()
    assert old.read_bytes() == b"working extracted grammar"
    assert {p.name for p in root.iterdir()} == {"libs", ".download.lock"}
    assert mirror.requests == (
        ["/manifest"]
        if failure in {"metadata", "duplicate"}
        else ["/manifest", "/bundle"]
    )


def test_configured_mirror_wins_over_cached_url(mirror):
    mirror.root.mkdir(parents=True, mode=0o700)
    for directory in (mirror.root.parent, mirror.base):
        directory.chmod(0o700)
    mirror.manifest["platforms"][KEY]["url"] = mirror.url + "/stale"
    cached = mirror.root / "manifest.json"
    original = json.dumps(mirror.manifest, indent=4).encode()
    cached.write_bytes(original)
    assert api.prewarm().read_bytes() == CONTENT
    assert cached.read_bytes() == original
    assert mirror.requests == ["/manifest", "/bundle"]


def test_http_proxy_is_used(mirror, monkeypatch):
    proxy_only = "http://prewarm-origin.invalid"
    for name in ("http_proxy", "HTTP_PROXY"):
        monkeypatch.setenv(name, mirror.url)
    monkeypatch.setenv(
        "TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL", proxy_only + "/manifest"
    )
    mirror.manifest["platforms"][KEY]["url"] = proxy_only + "/bundle"
    mirror.paths[proxy_only + "/manifest"] = json.dumps(mirror.manifest).encode()
    mirror.paths[proxy_only + "/bundle"] = CONTENT
    assert api.prewarm().read_bytes() == CONTENT
    assert mirror.requests == [proxy_only + "/manifest", proxy_only + "/bundle"]


def test_deadline_covers_redirect_headers_and_trickled_body(mirror, monkeypatch):
    monkeypatch.setenv(
        "TREE_SITTER_LANGUAGE_PACK_MANIFEST_URL", mirror.url + "/redirect"
    )
    mirror.delays = {"/redirect": 0.22, "/manifest": 0.22}
    mirror.trickle = 0.13
    with pytest.raises(TimeoutError, match="prewarm deadline"):
        api.prewarm(deadline=1.2)
    assert not (mirror.root / "manifest.json").exists()
    assert not list(mirror.root.glob(".prewarm-*"))
    # Each pause is below the scaled native budget, but the whole transfer exceeds it.
    assert api.prewarm(deadline=10).read_bytes() == CONTENT
    assert mirror.requests == ["/redirect", "/manifest", "/bundle"] * 2


def test_healthy_transfer_past_scaled_native_ceiling(mirror, monkeypatch):
    # Exercise the real transfer with 100 acquisition seconds per real second.
    # Translate only the coordinator's clock and OS wait units.
    scale = 100
    clock = SimpleNamespace(
        monotonic=lambda: time.monotonic() * scale, sleep=time.sleep
    )

    class ScaledWait(subprocess.Popen):
        def communicate(self, input=None, timeout=None):
            return super().communicate(
                input, None if timeout is None else timeout / scale
            )

    monkeypatch.setattr(prewarm_cache, "time", clock)
    monkeypatch.setattr(prewarm_cache.subprocess, "Popen", ScaledWait)
    mirror.trickle = 0.10
    start = clock.monotonic()
    name = prewarm_cache._coordinate(
        mirror.root, KEY, mirror.identity, start + 600, threading.Event()
    )
    assert clock.monotonic() - start > 60
    assert (
        prewarm_cache._local_path(mirror.root) / "bundles" / name
    ).read_bytes() == CONTENT
    assert mirror.requests == ["/manifest", "/bundle"]


def test_public_api_forwards_the_full_budget(mirror, monkeypatch):
    monkeypatch.setattr(api, "time", SimpleNamespace(monotonic=lambda: 1000.0))
    with patch.object(api.subprocess, "Popen") as popen:
        process = popen.return_value.__enter__.return_value
        process.stdout.read.return_value = b"archive.tar.zst"
        process.returncode = 0
        api.prewarm(deadline=600)
    assert float(popen.call_args.args[0][-1]) == 1600.0


def test_stalled_worker_reaped_before_timeout_returns(mirror):
    mirror.wait_path = "/manifest"
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(api.prewarm, deadline=2.0)
        assert mirror.entered.wait(5)
        children = psutil.Process().children(recursive=True)
        workers = [p for p in children if any("prewarm_" in arg for arg in p.cmdline())]
        assert len(workers) == 2
        with pytest.raises(TimeoutError, match="prewarm deadline"):
            future.result(timeout=6)
    assert all(not worker.is_running() for worker in workers)
    assert not list(mirror.root.glob(".prewarm-*"))


def test_publish_failure_rolls_back_previous_bundle(tmp_path, monkeypatch):
    stage = tmp_path / "stage"
    stage.mkdir()
    (tmp_path / "bundles").mkdir()
    old = tmp_path / "bundles/archive"
    old.write_bytes(b"previous")
    (stage / "bundle").write_bytes(b"verified")
    (stage / "manifest").write_bytes(b"metadata")
    replace = os.replace

    def fail_manifest(source, destination):
        if source == stage / "manifest":
            raise PermissionError("injected manifest promotion failure")
        replace(source, destination)

    monkeypatch.setattr(os, "replace", fail_manifest)
    with pytest.raises(PermissionError):
        prewarm_cache._publish(tmp_path, stage, "archive")
    assert old.read_bytes() == b"previous"
    assert not (tmp_path / "manifest.json").exists()


def test_native_lock_timeout_then_retry(mirror):
    mirror.wait_path = "/manifest"
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import tree_sitter_language_pack as p; p.prefetch(['typescript'])",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as competitor:
        try:
            assert mirror.entered.wait(10)
            with pytest.raises(TimeoutError):
                api.prewarm(deadline=0.4)
            assert mirror.requests == ["/manifest"]
        finally:
            mirror.release.set()
            competitor.communicate(timeout=10)
    assert competitor.returncode != 0  # The miniature test body is not an archive.
    assert api.prewarm().read_bytes() == CONTENT


def test_native_cleanup_waits_for_publication(mirror, tmp_path):
    mirror.wait_path = "/bundle"
    marker = tmp_path / "cleanup ready"
    with ThreadPoolExecutor(max_workers=1) as pool:
        warm = pool.submit(api.prewarm, deadline=15)
        assert mirror.entered.wait(8)
        with subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import sys, pathlib, tree_sitter_language_pack as p; "
                "pathlib.Path(sys.argv[1]).touch(); p.clean_cache()",
                str(marker),
            ]
        ) as cleaner:
            try:
                for _ in range(100):
                    if marker.exists():
                        break
                    time.sleep(0.05)
                assert marker.exists()
                with pytest.raises(subprocess.TimeoutExpired):
                    cleaner.wait(timeout=0.25)
            finally:
                mirror.release.set()
                cleaner.wait(timeout=10)
        assert cleaner.returncode == 0
        assert not warm.result(timeout=10).exists()
    assert list(mirror.root.iterdir()) == [mirror.root / ".download.lock"]


def test_first_use_timeout_preserves_public_error_and_cli_recovery(mirror, monkeypatch):
    import chunker
    from chunker import parser
    from chunker.exceptions import LanguageNotFoundError

    # An earlier test may already have loaded TypeScript in this process, and
    # clear_cache() keeps the registry's languages. First use needs a new registry.
    monkeypatch.setattr(parser, "_state", parser._ParserState())

    def timed_out(name):
        raise pack.DownloadError(
            "Download error: Failed to read download body: timeout: global"
        )

    monkeypatch.setattr(pack, "get_language", timed_out)
    with pytest.raises(LanguageNotFoundError) as caught:
        chunker.chunk_text("function one() {}", language="typescript")
    message = str(caught.value)
    assert "60-second" in message and f"parsers-{KEY}.tar.zst" in message
    assert "treesitter-chunker setup prewarm --deadline 300" in message
    assert CliRunner().invoke(app, ["prewarm", "--deadline", "300"]).exit_code == 0

    def unavailable(name):
        raise pack.DownloadError("Download error: http status: 503")

    monkeypatch.setattr(pack, "get_language", unavailable)
    with pytest.raises(LanguageNotFoundError) as other:
        chunker.chunk_text("function one() {}", language="typescript")
    assert "prewarm" not in str(other.value)


def test_fresh_chunk_and_concurrent_native_getter(mirror, monkeypatch, tmp_path):
    from tests.test_compiled_grammar_analysis_contract import (
        SOURCE,
        _compile_probe_fixture,
    )

    source = tmp_path / "parser.c"
    source.write_text(
        (SOURCE / "parser.c")
        .read_text(encoding="utf-8")
        .replace("tree_sitter_baml(void)", "tree_sitter_typescript(void)"),
        encoding="utf-8",
    )
    image = _compile_probe_fixture(tmp_path, [source])
    archive = tmp_path / "parsers.tar.zst"
    prefix = "" if os.name == "nt" else "lib"
    with tarfile.open(archive, "w:zst") as file:
        file.add(image, arcname=f"{prefix}tree_sitter_typescript{image.suffix}")
    mirror.install(monkeypatch, archive.read_bytes())
    mirror.wait_path = "/bundle"
    marker = tmp_path / "start native"
    entered = tmp_path / "native started"
    script = """
import sys, time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import chunker, chunker.prewarm as api, tree_sitter_language_pack as pack
api._METADATA_SHA256 = sys.argv[1]
with ThreadPoolExecutor(max_workers=1) as pool:
    warm = pool.submit(api.prewarm, deadline=20)
    while not Path(sys.argv[2]).exists():
        time.sleep(.02)
    Path(sys.argv[3]).touch()
    assert pack.get_language('typescript').name == 'baml'
    assert warm.result().is_file()
assert chunker.chunk_text('class Demo {\\n value string\\n}', language='typescript')
"""
    with subprocess.Popen(
        [sys.executable, "-c", script, mirror.identity, str(marker), str(entered)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as child:
        try:
            assert mirror.entered.wait(10)
            marker.touch()
            for _ in range(100):
                if entered.exists():
                    break
                time.sleep(0.05)
            assert entered.exists()
            mirror.release.set()
            _, err = child.communicate(timeout=20)
            assert child.returncode == 0, err
        finally:
            mirror.release.set()
            child.kill()
            child.wait()
    assert mirror.requests == ["/manifest", "/bundle"]


@pytest.mark.parametrize("webpki", [True, False])
def test_tls_root_policy(mirror, monkeypatch, webpki):
    import ssl
    import certifi
    import truststore

    seen = []
    original = prewarm_transport.HTTPSHandler

    def inspect_context(*, context):
        seen.append(context)
        return original(context=context)

    monkeypatch.setattr(prewarm_transport, "HTTPSHandler", inspect_context)
    monkeypatch.setenv(
        "TREE_SITTER_LANGUAGE_PACK_TLS_ROOTS", "WebPKI" if webpki else "platform"
    )
    with prewarm_transport._source(mirror.url + "/bundle", allow_file=False) as stream:
        assert stream.read() == CONTENT
    (context,) = seen
    if webpki:
        assert type(context) is ssl.SSLContext
        assert context.get_ca_certs(binary_form=True) == ssl.create_default_context(
            cafile=certifi.where()
        ).get_ca_certs(binary_form=True)
    else:
        assert isinstance(context, truststore.SSLContext)
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode-bit custody")
def test_writable_cache_ancestor_refused(mirror, monkeypatch):
    shared = mirror.base.parent / "shared"
    shared.mkdir()
    shared.chmod(0o777)
    monkeypatch.setenv("TREE_SITTER_LANGUAGE_PACK_CACHE_DIR", str(shared / "base"))
    with pytest.raises(RuntimeError, match="untrusted parent"):
        api.prewarm()
    assert list(shared.iterdir()) == []
    assert mirror.requests == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows profile custody")
def test_windows_unverified_cache_root_refused(mirror, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(mirror.base.parent / "other profile"))
    with pytest.raises(RuntimeError, match="under LOCALAPPDATA"):
        api.prewarm()
    assert not mirror.base.exists()
    assert mirror.requests == []


def test_corrupt_cached_bundle_verified_and_repaired(mirror):
    archive = api.prewarm()
    manifest = (mirror.root / "manifest.json").read_bytes()
    bad = b"x" * len(CONTENT)
    archive.write_bytes(bad)
    mirror.paths["/bundle"] = bad
    with pytest.raises(RuntimeError, match="SHA-256"):
        api.prewarm()
    assert archive.read_bytes() == bad
    assert (mirror.root / "manifest.json").read_bytes() == manifest
    mirror.paths["/bundle"] = CONTENT
    assert api.prewarm().read_bytes() == CONTENT
    assert (mirror.root / "manifest.json").read_bytes() == manifest
    assert mirror.requests == ["/manifest", "/bundle"] * 3


@pytest.mark.skipif(os.name != "posix", reason="send SIGINT to a single caller")
def test_interrupted_caller_reaps_worker_and_leaves_cache_untouched(mirror):
    mirror.wait_path = "/bundle"
    # A POSIX child keeps an inherited ignored SIGINT, and Python then installs
    # no KeyboardInterrupt handler (treesitter-chunker#590). Install the handler
    # of a default launch so how pytest was started cannot decide this test.
    script = (
        "import signal, sys, chunker.prewarm as api; "
        "signal.signal(signal.SIGINT, signal.default_int_handler); "
        "api._METADATA_SHA256 = sys.argv[1]; api.prewarm(deadline=30)"
    )
    with subprocess.Popen(
        [sys.executable, "-c", script, mirror.identity],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as caller:
        try:
            assert mirror.entered.wait(8)
            workers = psutil.Process(caller.pid).children(recursive=True)
            assert len(workers) == 2
            caller.send_signal(signal.SIGINT)
            _, error = caller.communicate(timeout=5)
            assert b"KeyboardInterrupt" in error
            assert not any(worker.is_running() for worker in workers)
            assert list(mirror.root.iterdir()) == [mirror.root / ".download.lock"]
        finally:
            mirror.release.set()
            caller.kill()
            caller.wait()
