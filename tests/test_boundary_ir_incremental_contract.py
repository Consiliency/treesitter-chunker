import inspect
from pathlib import Path
from typing import Literal

import pytest

from chunker.boundary import adapter, dumps_boundary_ir, extract_boundary_ir
from chunker.boundary.types import (
    BOUNDARY_CACHE_EXCLUDED_OPTION_FIELDS,
    BOUNDARY_CACHE_KEY_FIELDS,
    BOUNDARY_CACHE_KEY_PREFIX,
    BOUNDARY_CACHE_VERSION,
)
from chunker.exceptions import ParserInitError
from chunker.symbol_graph import (
    collect_source_files,
    has_directory_symlink,
    module_layout,
)


@pytest.mark.parametrize(
    "root_name", ["build/project", "dist/project", "archive/project", "build"]
)
@pytest.mark.parametrize("incremental", [False, True], ids=["cold", "incremental"])
def test_boundary_applies_skip_parts_below_the_selected_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, root_name: str, incremental: bool
):
    root = tmp_path / root_name
    root.mkdir(parents=True)
    (root / "app.py").write_text("def app():\n    pass\n", encoding="utf-8")
    for name in ("build", "dist", "archive"):
        skipped = root / name
        skipped.mkdir()
        (skipped / "ignored.py").write_text(
            "def ignored():\n    pass\n", encoding="utf-8"
        )

    def check_inventory(path: Path) -> None:
        ir = extract_boundary_ir(
            path, "python", incremental=incremental, cache_dir=tmp_path / "cache"
        )
        assert [file["path"] for file in ir["files"]] == ["app.py"]
        assert ir["metrics"]["graph_failures"] == 0

    monkeypatch.chdir(root)
    check_inventory(Path())
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    check_inventory(Path("..") / root_name)
    check_inventory(root)


@pytest.mark.parametrize("module_imports", ["full", "facts_only"])
def test_marker_cache_policy_rejects_a_non_dot_cache_below_root(
    tmp_path: Path, module_imports: Literal["full", "facts_only"]
):
    root = tmp_path / ".outer" / "project"
    root.mkdir(parents=True)

    with pytest.raises(ValueError, match=r"cache directory.*outside the source root"):
        adapter._incremental_cache_exclusion(
            root, root / "cache", module_imports=module_imports
        )

    dot_cache = root / ".cache" / "boundary"
    assert (
        adapter._incremental_cache_exclusion(
            root, dot_cache, module_imports=module_imports
        )
        == dot_cache.resolve()
    )
    assert (
        adapter._incremental_cache_exclusion(
            root, tmp_path / "cache", module_imports=module_imports
        )
        is None
    )


@pytest.mark.parametrize("spelling", ["direct", "parent-relative", "symlinked"])
@pytest.mark.parametrize("module_imports", [None, "full", "facts_only"])
def test_cache_equal_to_the_root_is_rejected_before_cache_writes(
    tmp_path: Path,
    spelling: str,
    module_imports: Literal["full", "facts_only"] | None,
):
    root = tmp_path / "project"
    root.mkdir()
    (root / "app.py").write_text("def app():\n    pass\n", encoding="utf-8")
    cache_dir = {"direct": root, "parent-relative": root / ".." / "project"}.get(
        spelling, tmp_path / "alias"
    )
    if spelling == "symlinked":
        cache_dir.symlink_to(root, target_is_directory=True)

    with pytest.raises(ValueError, match="must differ from the source root"):
        adapter._incremental_cache_exclusion(
            root, cache_dir, module_imports=module_imports
        )
    with pytest.raises(ValueError, match="must differ from the source root"):
        extract_boundary_ir(root, incremental=True, cache_dir=cache_dir)
    assert not (root / "index.json").exists()


def test_links_inside_the_cache_stay_excluded_by_location(tmp_path: Path):
    (tmp_path / "app.py").write_text("def app():\n    pass\n", encoding="utf-8")
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    (cache_dir / "linked.py").symlink_to(Path("..") / "app.py")
    exclude_dir = adapter._incremental_cache_exclusion(tmp_path, cache_dir)
    assert module_layout(tmp_path, exclude_dir=exclude_dir) == (False, ("app.py",))
    for _ in range(2):
        ir = extract_boundary_ir(
            tmp_path, "python", incremental=True, cache_dir=cache_dir
        )
        assert [file["path"] for file in ir["files"]] == ["app.py"]

    # A source file that links into the cache is still a source file.
    (cache_dir / "real.py").write_text("def real():\n    pass\n", encoding="utf-8")
    (tmp_path / "source.py").symlink_to(Path("cache") / "real.py")
    files = collect_source_files(tmp_path, "python", exclude_dir=exclude_dir)
    assert [path.name for path in files] == ["app.py", "source.py"]
    (tmp_path / "link").symlink_to("cache", target_is_directory=True)
    assert has_directory_symlink(tmp_path, exclude_dir=exclude_dir)


@pytest.mark.parametrize("include_dirs", [(), ("build",)])
def test_in_tree_cache_remains_excluded_during_parser_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, include_dirs: tuple[str, ...]
):
    (tmp_path / "app.py").write_text("def app():\n    pass\n", encoding="utf-8")
    build = tmp_path / "build"
    build.mkdir()
    (build / "helper.py").write_text("def helper(): pass\n", encoding="utf-8")
    cold = dumps_boundary_ir(extract_boundary_ir(tmp_path, include_dirs=include_dirs))
    cache_dir = (build if include_dirs else tmp_path) / "cache"
    extract_boundary_ir(
        tmp_path, incremental=True, cache_dir=cache_dir, include_dirs=include_dirs
    )
    (cache_dir / "ignored.py").write_text("def ignored(): pass\n", encoding="utf-8")

    def reject_cache_key(**kwargs):
        raise ParserInitError("python", "test fallback")

    monkeypatch.setattr(adapter, "_cache_key_payload", reject_cache_key)
    fallback = extract_boundary_ir(
        tmp_path, incremental=True, cache_dir=cache_dir, include_dirs=include_dirs
    )

    assert {file["path"] for file in fallback["files"]} == (
        {"app.py", "build/helper.py"} if include_dirs else {"app.py"}
    )
    assert dumps_boundary_ir(fallback) == cold


def test_boundary_cache_constants_freeze_key_contract():
    assert BOUNDARY_CACHE_VERSION == "4"
    assert BOUNDARY_CACHE_KEY_PREFIX == "boundary:v4:"
    assert BOUNDARY_CACHE_KEY_FIELDS == (
        "path",
        "content_hash",
        "language",
        "grammar_version",
        "runtime_version",
        "tool_version",
        "schema_version",
        "resolution_mode",
        "fail_fast",
        "include_retrieval_metadata",
    )
    assert BOUNDARY_CACHE_EXCLUDED_OPTION_FIELDS == (
        "created_at",
        "canonical",
        "include_timings",
        "incremental",
        "cache_dir",
        "force_rebuild",
    )


def test_extract_boundary_ir_incremental_signature_is_additive():
    signature = inspect.signature(extract_boundary_ir)
    params = signature.parameters

    assert params["incremental"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["cache_dir"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["force_rebuild"].kind is inspect.Parameter.KEYWORD_ONLY
    assert params["incremental"].default is False
    assert params["cache_dir"].default is None
    assert params["force_rebuild"].default is False
