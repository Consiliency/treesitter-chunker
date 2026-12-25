"""Unit tests for Grammar Download Manager"""

import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from chunker.contracts.download_contract import DownloadProgress
from chunker.grammar.download import VALIDATE_GRAMMAR_RETIRED, GrammarDownloadManager


class TestGrammarDownloadManager:
    """Test the GrammarDownloadManager implementation"""

    @classmethod
    def test_initialization(cls):
        """Test manager initialization with default and custom cache"""
        manager = GrammarDownloadManager()
        assert manager._cache_dir.exists()
        assert "treesitter-chunker" in str(manager._cache_dir)
        assert "grammars" in str(manager._cache_dir)
        with tempfile.TemporaryDirectory() as tmpdir:
            custom_cache = Path(tmpdir) / "custom_cache"
            manager = GrammarDownloadManager(cache_dir=custom_cache)
            assert manager._cache_dir == custom_cache
            assert custom_cache.exists()

    @classmethod
    def test_metadata_handling(cls):
        """Test metadata loading and saving"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            assert manager._metadata["grammars"] == {}
            assert manager._metadata["version"] == "1.0"
            manager._metadata["grammars"]["python"] = {
                "version": "master",
                "path": str(cache_dir / "python"),
            }
            manager._save_metadata()
            manager2 = GrammarDownloadManager(cache_dir=cache_dir)
            assert "python" in manager2._metadata["grammars"]
            assert manager2._metadata["grammars"]["python"]["version"] == "master"

    @classmethod
    def test_is_grammar_cached(cls):
        """Test checking if grammar is cached with compiled version proof."""
        import hashlib

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            so_file = cache_dir / "python.so"
            assert not manager.is_grammar_cached("python")

            # Legacy record without compiled_version/compiled_sha256 fails closed.
            manager._metadata["grammars"]["python"] = {
                "version": "v0.21.0",
                "compiled": str(so_file),
            }
            so_file.write_bytes(b"compiled:v0.21.0")
            assert not manager.is_grammar_cached("python")
            assert not manager.is_grammar_cached("python", "v0.21.0")

            # Record with compiled version and digest proof matches only matching bytes.
            digest = hashlib.sha256(b"compiled:v0.21.0").hexdigest()
            manager._metadata["grammars"]["python"] = {
                "version": "v0.21.0",
                "compiled": str(so_file),
                "compiled_version": "v0.21.0",
                "compiled_sha256": digest,
            }
            assert manager.is_grammar_cached("python")
            assert not manager.is_grammar_cached("python", "v0.20.0")
            assert manager.is_grammar_cached("python", "v0.21.0")

            # Missing or modified file invalidates the warm hit.
            so_file.write_bytes(b"compiled:different")
            assert not manager.is_grammar_cached("python", "v0.21.0")
            so_file.unlink()
            assert not manager.is_grammar_cached("python", "v0.21.0")

    @classmethod
    def test_validate_grammar(cls):
        """Test grammar validation"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            result = manager.validate_grammar(cache_dir / "nonexistent.so")
            assert result == (False, "Grammar file does not exist")
            txt_file = cache_dir / "test.txt"
            txt_file.touch()
            result = manager.validate_grammar(txt_file)
            assert result == (False, "Grammar file must be a .so file")
            so_file = cache_dir / "python.so"
            so_file.touch()
            # Retired (treesitter-chunker#362, D1): no native load, ever.
            with patch("ctypes.CDLL", side_effect=AssertionError("loaded")) as cdll:
                result = manager.validate_grammar(so_file)
            assert result == (False, VALIDATE_GRAMMAR_RETIRED)
            cdll.assert_not_called()

    @classmethod
    def test_clean_cache(cls):
        """Test cache cleaning"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            for i in range(10):
                dir_path = cache_dir / f"lang{i}-master"
                dir_path.mkdir()
                (dir_path / "grammar.js").touch()
                so_file = cache_dir / f"lang{i}.so"
                so_file.touch()
            removed = manager.clean_cache(keep_recent=3)
            assert removed > 0
            remaining_dirs = list(cache_dir.glob("*-*"))
            remaining_sos = list(cache_dir.glob("*.so"))
            assert len(remaining_dirs) <= 3
            assert len(remaining_sos) <= 3

    @classmethod
    @patch("chunker.grammar.download.urlopen")
    def test_download_file(cls, mock_urlopen):
        """Test file downloading with progress"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            mock_response = MagicMock()
            mock_response.headers = {"Content-Length": "1000"}
            mock_response.read.side_effect = [b"data" * 100, b""]
            mock_urlopen.return_value.__enter__.return_value = mock_response
            progress_calls = []

            def progress_callback(progress: DownloadProgress):
                progress_calls.append(progress)

            dest_file = cache_dir / "test.tar.gz"
            manager._download_file(
                "https://example.com/test.tar.gz",
                str(dest_file),
                "python",
                progress_callback,
            )
            assert dest_file.exists()
            assert dest_file.read_bytes() == b"data" * 100
            assert len(progress_calls) > 0
            assert all(
                p.current_file == "python-grammar.tar.gz" for p in progress_calls
            )

    @classmethod
    def test_compile_grammar(cls):
        """Test grammar compilation"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            grammar_dir = cache_dir / "python-master"
            src_dir = grammar_dir / "src"
            src_dir.mkdir(parents=True)
            (src_dir / "parser.c").write_text("// parser code")
            with patch("subprocess.run") as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stderr = ""

                def finish_compile(argv, **kwargs):
                    Path(argv[argv.index("-o") + 1]).write_bytes(b"built")
                    return mock_run.return_value

                mock_run.side_effect = finish_compile
                result = manager.compile_grammar(grammar_dir, cache_dir)
                assert result.success
                assert result.output_path == cache_dir / "python.so"
                assert result.error_message is None
                assert result.abi_version is not None
            with patch("subprocess.run") as mock_run:
                mock_run.return_value.returncode = 1
                mock_run.return_value.stderr = "compilation error"
                result = manager.compile_grammar(grammar_dir, cache_dir)
                assert not result.success
                assert result.output_path is None
                assert "compilation error" in result.error_message

    @classmethod
    def test_compile_grammar_with_scanner(cls):
        """Test compilation with scanner files"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            grammar_dir = cache_dir / "cpp-master"
            src_dir = grammar_dir / "src"
            src_dir.mkdir(parents=True)
            (src_dir / "parser.c").write_text("// parser")
            (src_dir / "scanner.cc").write_text("// scanner")
            with patch("subprocess.run") as mock_run:
                mock_run.return_value.returncode = 0
                mock_run.return_value.stderr = ""
                _ = manager.compile_grammar(grammar_dir, cache_dir)
                call_args = mock_run.call_args[0][0]
                assert "-xc++" in call_args
                assert "-lstdc++" in call_args

    @classmethod
    def test_download_and_compile_cached(cls):
        """Test download_and_compile warm reuse when compiled proof is valid."""
        import hashlib

        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            so_file = cache_dir / "python.so"
            payload = b"compiled:v0.21.0"
            so_file.write_bytes(payload)
            manager._metadata["grammars"]["python"] = {
                "version": "v0.21.0",
                "compiled": str(so_file),
                "compiled_version": "v0.21.0",
                "compiled_sha256": hashlib.sha256(payload).hexdigest(),
            }
            with (
                patch.object(
                    manager,
                    "download_grammar",
                    side_effect=AssertionError("downloaded"),
                ),
                patch.object(
                    manager, "compile_grammar", side_effect=AssertionError("compiled")
                ),
            ):
                success, path = manager.download_and_compile("python")
                assert success
                assert path == str(so_file)
                success_v, path_v = manager.download_and_compile("python", "v0.21.0")
                assert success_v
                assert path_v == str(so_file)

    @classmethod
    def test_unknown_language(cls):
        """Test handling of unknown languages"""
        with tempfile.TemporaryDirectory() as tmpdir:
            manager = GrammarDownloadManager(cache_dir=Path(tmpdir))
            with pytest.raises(ValueError, match="Unknown language: unknown"):
                manager.download_grammar("unknown")

    @classmethod
    def test_get_abi_version(cls):
        """Test ABI version detection"""
        manager = GrammarDownloadManager()
        abi = manager._get_abi_version()
        assert isinstance(abi, int)
        assert abi in {14, 15}

    @classmethod
    def test_extract_archive(cls):
        """Test archive extraction"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir)
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            archive_dir = cache_dir / "archive_content"
            archive_dir.mkdir()
            inner_dir = archive_dir / "tree-sitter-python-master"
            inner_dir.mkdir()
            (inner_dir / "grammar.js").write_text("// grammar")
            (inner_dir / "src").mkdir()
            (inner_dir / "src" / "parser.c").write_text("// parser")
            import tarfile

            archive_path = cache_dir / "test.tar.gz"
            with tarfile.open(archive_path, "w:gz") as tar:
                tar.add(inner_dir, arcname="tree-sitter-python-master")
            dest_dir = cache_dir / "extracted"
            dest_dir.mkdir()
            manager._extract_archive(str(archive_path), dest_dir)
            assert (dest_dir / "grammar.js").exists()
            assert (dest_dir / "src" / "parser.c").exists()

    @classmethod
    def test_get_grammar_cache_dir(cls):
        """Test getting cache directory"""
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_dir = Path(tmpdir) / "new_cache"
            manager = GrammarDownloadManager(cache_dir=cache_dir)
            result = manager.get_grammar_cache_dir()
            assert result == cache_dir
            assert cache_dir.exists()


def test_clean_cache_skips_reserved_transaction_entries(tmp_path):
    """``.txn*`` names belong to the core cache transaction (treesitter-chunker#363,
    #370): ``clean_cache`` never removes them or their contents, while ordinary
    old entries are still pruned."""
    import os

    manager = GrammarDownloadManager(cache_dir=tmp_path)
    live = tmp_path / ".txn-live-transaction"
    live.mkdir()
    (live / "pending").write_text("in flight", encoding="utf-8")
    retired = tmp_path / ".txn-retired.so"
    retired.write_bytes(b"retired")
    lock = tmp_path / ".txn.lock"
    lock.write_bytes(b"")
    old_dir = tmp_path / "python-0.1.0"
    old_dir.mkdir()
    old_so = tmp_path / "python.so"
    old_so.write_bytes(b"old")
    for index, path in enumerate((live, retired, lock, old_dir, old_so)):
        os.utime(path, (1_000_000 + index, 1_000_000 + index))

    removed = manager.clean_cache(keep_recent=0)

    assert removed == 2
    assert not old_dir.exists()
    assert not old_so.exists()
    assert (live / "pending").read_text(encoding="utf-8") == "in flight"
    assert retired.read_bytes() == b"retired"
    assert lock.exists()


def _install_fake_toolchain(
    monkeypatch, manager, *, fail_versions=None, corrupt_on_fail=False
):
    """Patch download, extraction, and compiler subprocess with distinct fake outputs."""
    import subprocess

    from chunker.grammar import download as dl
    from chunker.grammar_management import _build_tools

    fail_set = set(fail_versions or ())
    events = {"downloads": [], "compiles": []}

    def fake_download(url, dest, language, progress_callback=None):
        events["downloads"].append((language, url))
        Path(dest).write_bytes(b"fake-archive")

    def fake_extract(_archive, dest_dir: Path):
        version = dest_dir.name.split("-", 1)[1]
        src_dir = dest_dir / "src"
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "parser.c").write_text(version, encoding="utf-8")

    def fake_run(argv, **kwargs):
        cwd = Path(kwargs["cwd"])
        version = (cwd / "src" / "parser.c").read_text(encoding="utf-8")
        out_path = Path(argv[argv.index("-o") + 1])
        events["compiles"].append(version)
        if version in fail_set:
            if corrupt_on_fail:
                out_path.write_bytes(f"corrupt:{version}".encode())
            return subprocess.CompletedProcess(
                argv, 1, "", f"simulated compile error for {version}"
            )
        out_path.write_bytes(f"compiled:{version}".encode())
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(manager, "_download_file", fake_download)
    monkeypatch.setattr(manager, "_extract_archive", fake_extract)
    monkeypatch.setattr(_build_tools, "resolve_tool", lambda _name: "/fake/cc")
    monkeypatch.setattr(dl.subprocess, "run", fake_run)
    return events


@pytest.mark.parametrize("truncated", [False, True], ids=["untouched", "truncated"])
@pytest.mark.parametrize("failed_save", [1, 2], ids=["source", "compiled"])
def test_failed_metadata_save_does_not_create_a_local_hit(
    tmp_path, monkeypatch, failed_save, truncated
):
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    events = _install_fake_toolchain(monkeypatch, manager)
    assert manager.download_and_compile("python", "revA")[0]
    write_text = Path.write_text
    saves = 0

    def fail_once(path, data, *args, **kwargs):
        nonlocal saves
        if path == tmp_path / "metadata.json":
            saves += 1
            if saves == failed_save:
                if truncated:
                    write_text(path, data[: len(data) // 2], encoding="utf-8")
                raise OSError("metadata write failed")
        return write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", fail_once)
    ok, message = manager.download_and_compile("python", "revB")
    assert not ok and "metadata write failed" in message
    assert saves == failed_save
    reopened = GrammarDownloadManager(cache_dir=tmp_path)
    assert not manager.is_grammar_cached("python", "revB")
    assert not reopened.is_grammar_cached("python", "revB")
    assert manager._metadata == reopened._metadata

    ok, path = manager.download_and_compile("python", "revB")
    assert ok and Path(path).read_bytes() == b"compiled:revB"
    # Only a failed compiled-record save requires a second compilation of B.
    expected = ["revA", "revB"] if failed_save == 1 else ["revA", "revB", "revB"]
    assert events["compiles"] == expected
    fresh = GrammarDownloadManager(cache_dir=tmp_path)
    assert fresh.is_grammar_cached("python", "revB")


def test_source_only_download_does_not_serve_stale_compiled_bytes(
    tmp_path, monkeypatch
):
    """After compiling A then downloading source-only B, B must not reuse A's .so."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    events = _install_fake_toolchain(monkeypatch, manager)

    ok_a, path_a = manager.download_and_compile("python", "revA")
    assert ok_a
    assert Path(path_a).read_bytes() == b"compiled:revA"

    manager.download_grammar("python", "revB")
    assert not manager.is_grammar_cached("python", "revB")
    assert not GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached(
        "python", "revB"
    )
    assert manager.is_grammar_cached("python", "revA")

    ok_b, path_b = manager.download_and_compile("python", "revB")
    assert ok_b
    assert Path(path_b).read_bytes() == b"compiled:revB"
    assert events["compiles"] == ["revA", "revB"]

    # Warm reuse of B does not redownload or recompile.
    downloads_before = len(events["downloads"])
    compiles_before = len(events["compiles"])
    with patch.object(manager, "_file_sha256", wraps=manager._file_sha256) as digest:
        ok_b2, path_b2 = manager.download_and_compile("python", "revB")
    digest.assert_called_once_with(Path(path_b))
    assert ok_b2
    assert Path(path_b2).read_bytes() == b"compiled:revB"
    assert len(events["downloads"]) == downloads_before
    assert len(events["compiles"]) == compiles_before


def test_downloaded_source_is_reused_without_writing_metadata(tmp_path, monkeypatch):
    """A cached source folder must stay usable when the cache cannot be written."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    events = _install_fake_toolchain(monkeypatch, manager)
    source_a = manager.download_grammar("python", "revA")
    manager.download_grammar("python", "revB")

    def read_only():
        raise PermissionError("read-only cache")

    monkeypatch.setattr(manager, "_save_metadata", read_only)
    assert manager.download_grammar("python", "revA") == source_a
    assert len(events["downloads"]) == 2


def test_version_switch_a_b_a_b_never_returns_wrong_compiled_bytes(
    tmp_path, monkeypatch
):
    """Switching A -> B -> A -> B must always return bytes matching the requested version."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    events = _install_fake_toolchain(monkeypatch, manager)

    for version in ("revA", "revB", "revA", "revB"):
        ok, path = manager.download_and_compile("python", version)
        assert ok, path
        assert Path(path).read_bytes() == f"compiled:{version}".encode()
        assert manager.is_grammar_cached("python", version)
        other = "revB" if version == "revA" else "revA"
        assert not manager.is_grammar_cached("python", other)
        fresh = GrammarDownloadManager(cache_dir=tmp_path)
        assert fresh.is_grammar_cached("python", version)
        assert not fresh.is_grammar_cached("python", other)

    # Each version was downloaded once and compiled on each switch.
    assert len(events["downloads"]) == 2
    assert events["compiles"] == ["revA", "revB", "revA", "revB"]


@pytest.mark.parametrize("corrupt_on_fail", [False, True])
def test_failed_compile_b_never_serves_a_as_b_or_corrupts_a(
    tmp_path, monkeypatch, corrupt_on_fail
):
    """After A compiles and B fails to compile, B must miss and A remains intact."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    events = _install_fake_toolchain(
        monkeypatch, manager, fail_versions={"revB"}, corrupt_on_fail=corrupt_on_fail
    )

    ok_a, path_a = manager.download_and_compile("python", "revA")
    assert ok_a
    assert Path(path_a).read_bytes() == b"compiled:revA"

    ok_fail, err = manager.download_and_compile("python", "revB")
    assert not ok_fail
    assert "simulated compile error for revB" in err

    assert not manager.is_grammar_cached("python", "revB")
    assert not GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached(
        "python", "revB"
    )
    assert manager.is_grammar_cached("python", "revA")
    assert Path(path_a).read_bytes() == b"compiled:revA"

    # Now allow revB compilation to succeed and confirm B bytes are returned.
    retry_events = _install_fake_toolchain(monkeypatch, manager)
    ok_b, path_b = manager.download_and_compile("python", "revB")
    assert ok_b
    assert Path(path_b).read_bytes() == b"compiled:revB"
    assert events["compiles"] == ["revA", "revB"]
    assert retry_events["compiles"] == ["revB"]


def test_legacy_records_without_compiled_version_proof_fail_closed(
    tmp_path, monkeypatch
):
    """Legacy metadata without compiled version proof must not produce warm hits."""
    import json

    so_file = tmp_path / "python.so"
    so_file.write_bytes(b"compiled:revA")
    src_b = tmp_path / "python-revB" / "src"
    src_b.mkdir(parents=True)
    (src_b / "parser.c").write_text("revB", encoding="utf-8")

    # Legacy compiled record (exact shape left behind by pre-fix A->B->A bug).
    legacy_metadata = {
        "version": "1.0",
        "grammars": {
            "python": {
                "version": "revB",
                "path": str(tmp_path / "python-revB"),
                "repo": "tree-sitter/tree-sitter-python",
                "compiled": str(so_file),
                "abi_version": 15,
            }
        },
    }
    (tmp_path / "metadata.json").write_text(
        json.dumps(legacy_metadata), encoding="utf-8"
    )

    manager = GrammarDownloadManager(cache_dir=tmp_path)
    assert not manager.is_grammar_cached("python", "revB")
    assert not manager.is_grammar_cached("python")

    events = _install_fake_toolchain(monkeypatch, manager)
    ok_b, path_b = manager.download_and_compile("python", "revB")
    assert ok_b
    assert Path(path_b).read_bytes() == b"compiled:revB"
    assert events["compiles"] == ["revB"]
    assert manager.is_grammar_cached("python", "revB")


def test_legacy_source_only_and_malformed_records_fail_closed(tmp_path):
    """Source-only legacy entries and malformed metadata never report warm hits."""
    import json

    so_file = tmp_path / "python.so"
    so_file.write_bytes(b"stale-bytes")

    (tmp_path / "metadata.json").write_bytes(b"\xff")
    assert not GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached("python")

    for doc in (
        {"version": "1.0", "grammars": {"python": {"version": "revB"}}},
        {"version": "1.0", "grammars": {"python": "invalid"}},
        {"version": "1.0", "grammars": None},
        {
            "version": "1.0",
            "grammars": {
                "python": {
                    "version": "revB",
                    "compiled": str(so_file),
                    "compiled_version": "",
                }
            },
        },
        {
            "version": "1.0",
            "grammars": {
                "python": {
                    "version": "revB",
                    "compiled": str(tmp_path),
                    "compiled_version": "revB",
                    "compiled_sha256": "0" * 64,
                }
            },
        },
    ):
        (tmp_path / "metadata.json").write_text(json.dumps(doc), encoding="utf-8")
        manager = GrammarDownloadManager(cache_dir=tmp_path)
        assert not manager.is_grammar_cached("python", "revB")
        assert not manager.is_grammar_cached("python")


@pytest.mark.parametrize(
    "content",
    ['{"grammars": ' + "9" * 5000 + "}", "[" * 200_000, "{", "[]"],
    ids=["oversized-integer", "excessive-nesting", "syntax-error", "not-an-object"],
)
def test_undecodable_metadata_is_a_miss_and_can_be_rebuilt(
    tmp_path, monkeypatch, content
):
    """Metadata that cannot be decoded is a miss on construction and on reload."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    _install_fake_toolchain(monkeypatch, manager)
    assert manager.download_and_compile("python", "revA")[0]

    (tmp_path / "metadata.json").write_text(content, encoding="utf-8")
    assert not manager.is_grammar_cached("python", "revA")
    assert not GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached("python")

    ok, path = manager.download_and_compile("python", "revA")
    assert ok and Path(path).read_bytes() == b"compiled:revA"
    assert GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached(
        "python", "revA"
    )


def test_metadata_saves_keep_the_existing_file(tmp_path, monkeypatch):
    """A new file would lose the group and ACLs that a shared cache relies on."""
    manager = GrammarDownloadManager(cache_dir=tmp_path)
    _install_fake_toolchain(monkeypatch, manager)
    metadata = tmp_path / "metadata.json"
    metadata.write_text("{}", encoding="utf-8")
    before = metadata.stat()

    assert manager.download_and_compile("python", "revA")[0]
    after = metadata.stat()
    assert (after.st_ino, after.st_mode) == (before.st_ino, before.st_mode)
    assert GrammarDownloadManager(cache_dir=tmp_path).is_grammar_cached(
        "python", "revA"
    )
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "metadata.json",
        "python-revA",
        "python.so",
    ]


def test_saves_are_seen_when_file_timestamps_do_not_change(tmp_path, monkeypatch):
    """A same-size save within one timestamp tick must reach other managers."""
    writer = GrammarDownloadManager(cache_dir=tmp_path)
    _install_fake_toolchain(monkeypatch, writer)
    metadata = tmp_path / "metadata.json"
    assert writer.download_and_compile("python", "revA")[0]
    frozen = metadata.stat()
    reader = GrammarDownloadManager(cache_dir=tmp_path)
    assert reader.is_grammar_cached("python", "revA")

    assert writer.download_and_compile("python", "revB")[0]
    assert metadata.stat().st_size == frozen.st_size
    real_stat = Path.stat
    monkeypatch.setattr(
        Path,
        "stat",
        lambda path, **kw: frozen if path == metadata else real_stat(path, **kw),
    )
    assert reader.is_grammar_cached("python", "revB")
    ok, path = reader.download_and_compile("python")
    assert ok and Path(path).read_bytes() == b"compiled:revB"


def test_process_local_multi_manager_and_standalone_compile_invalidation(
    tmp_path, monkeypatch
):
    """Sibling managers observe disk updates, and standalone overwrite invalidates proof."""
    m1 = GrammarDownloadManager(cache_dir=tmp_path)
    m2 = GrammarDownloadManager(cache_dir=tmp_path)
    _install_fake_toolchain(monkeypatch, m1)
    _install_fake_toolchain(monkeypatch, m2)

    ok_a, path_a = m1.download_and_compile("python", "revA")
    assert ok_a and Path(path_a).read_bytes() == b"compiled:revA"

    # Fresh manager and pre-existing sibling manager both observe warm A.
    m3 = GrammarDownloadManager(cache_dir=tmp_path)
    assert m2.is_grammar_cached("python", "revA")
    assert m3.is_grammar_cached("python", "revA")

    # m1 switches to revB; pre-existing m2 and m3 must never serve revB as revA.
    ok_b, path_b = m1.download_and_compile("python", "revB")
    assert ok_b and Path(path_b).read_bytes() == b"compiled:revB"
    assert not m2.is_grammar_cached("python", "revA")
    assert not m3.is_grammar_cached("python", "revA")
    assert m2.is_grammar_cached("python", "revB")
    assert m3.is_grammar_cached("python", "revB")

    # Standalone compile_grammar keeps its public output contract and invalidates
    # cached proof if it overwrites cache/python.so with different bytes.
    standalone = m1.compile_grammar(tmp_path / "python-revA", tmp_path)
    assert standalone.success
    assert standalone.output_path == tmp_path / "python.so"
    assert standalone.output_path.read_bytes() == b"compiled:revA"
    assert not m1.is_grammar_cached("python", "revB")
    assert not m2.is_grammar_cached("python", "revB")
