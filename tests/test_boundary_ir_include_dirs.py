import shutil
from pathlib import Path

import pytest

from chunker import chunk_text
from chunker.boundary import adapter, dumps_boundary_ir, extract_boundary_ir
from chunker.boundary.cache import load_cache_index
from chunker.symbol_graph import (
    SKIP_PARTS,
    assemble_symbol_graph,
    collect_source_files,
    has_directory_symlink,
    module_layout,
)
from chunker.types import compute_file_id


def _write(root: Path, name: str, source: str) -> None:
    file = root / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(source.encode("utf-8"))


def _call_rows(ir: dict, directory: str) -> dict:
    nodes = {
        node["id"]: (node["path"].replace(directory + "/", "units/"), node["symbol"])
        for node in ir["nodes"]
    }
    return {
        (nodes[edge["source"]], edge["reference"]): (
            edge["resolution"],
            nodes.get(edge["target"]),
            sorted(nodes[node_id] for node_id in edge["candidates"]),
            edge["location"],
            edge["provenance"],
        )
        for edge in ir["edges"]
        if edge["type"] == "calls"
    }


@pytest.mark.parametrize("suffix", ["py", "js", "ts"])
@pytest.mark.parametrize("mode", ["name", "structural", "imports"])
def test_calls_match_a_renamed_directory(tmp_path: Path, suffix: str, mode: str):
    root = tmp_path / "original"
    up = f"up.{suffix}"
    down = f"build/down.{suffix}"
    if suffix == "py":
        _write(
            root,
            up,
            "import build.down as ns\nfrom build.down import descend\n"
            "def ascend(): pass\ndef invoke():\n    ns.descend()\n    descend()\n",
        )
        _write(
            root,
            down,
            "import up as ns\nfrom up import ascend\n"
            "def descend():\n    ns.ascend()\n    ascend()\n",
        )
        decoy = "def ascend(): pass\ndef descend(): pass\n"
    else:
        _write(
            root,
            up,
            f'import * as ns from "./{down}";\nimport {{descend}} from "./{down}";\n'
            "export function ascend() {}\n"
            "export function invoke() { ns.descend(); descend(); }\n",
        )
        _write(
            root,
            down,
            f'import * as ns from "../{up}";\nimport {{ascend}} from "../{up}";\n'
            "export function descend() { ns.ascend(); ascend(); }\n",
        )
        decoy = "export function ascend() {}\nexport function descend() {}\n"
    _write(root, f"decoy.{suffix}", decoy)

    renamed = tmp_path / "renamed"
    shutil.copytree(root, renamed)
    (renamed / "build").rename(renamed / "units")
    _write(
        renamed, up, (root / up).read_text(encoding="utf-8").replace("build", "units")
    )

    included = extract_boundary_ir(root, call_resolution=mode, include_dirs=("build",))
    ordinary = extract_boundary_ir(renamed, call_resolution=mode)
    assert "include_dirs" not in ordinary["run"]["options"]
    assert included["run"]["options"]["include_dirs"] == ["build"]
    assert {file["path"] for file in included["files"]} == {up, down, f"decoy.{suffix}"}
    (target,) = [
        node
        for node in included["nodes"]
        if node["path"] == down and node["symbol"] == "descend"
    ]
    assert target["file_id"] == compute_file_id(down)
    (definition,) = [
        chunk
        for chunk in chunk_text(
            (root / down).read_text(encoding="utf-8"),
            target["language"],
            file_path=down,
            extract_metadata=True,
            include_retrieval_metadata=True,
        )
        if chunk.metadata.get("symbol") == "descend"
    ]
    assert target["id"] == definition.definition_id

    calls = _call_rows(included, "build")
    assert calls == _call_rows(ordinary, "units")
    assert len(calls) == 4
    down_identity = (down.replace("build/", "units/"), "descend")
    for caller, qualified, bare, destination in (
        ((up, "invoke"), "ns.descend", "descend", down_identity),
        (down_identity, "ns.ascend", "ascend", (up, "ascend")),
    ):
        assert calls[(caller, qualified)][:3] == (
            "resolved",
            destination,
            [destination],
        )
        if mode == "imports":
            assert calls[(caller, bare)][:3] == ("resolved", destination, [destination])
            assert calls[(caller, bare)][4]["call_rules"] == ["t2.import"]
        else:
            assert calls[(caller, bare)][0] == "ambiguous"

    for _ in range(2):
        incremental = extract_boundary_ir(
            root,
            call_resolution=mode,
            include_dirs=("build",),
            incremental=True,
            cache_dir=tmp_path / "cache",
        )
        assert dumps_boundary_ir(incremental) == dumps_boundary_ir(included)


@pytest.mark.parametrize(
    "name",
    sorted(SKIP_PARTS - {"archive", "build", "dist"})
    + ["", "dist/", "pkg/build", "../archive", "Build", "unknown"],
)
def test_invalid_names_raise_value_error(tmp_path: Path, name: str):
    with pytest.raises(
        ValueError, match="Invalid include_dirs name.*archive, build, dist"
    ):
        extract_boundary_ir(tmp_path, include_dirs=(name,))


def test_nested_names_and_cache_keys_are_specific_to_the_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "source"
    cache = tmp_path / "cache"
    for directory in (
        "",
        "pkg/archive",
        "pkg/build",
        "pkg/build/dist",
        "pkg/build/.git",
    ):
        _write(root, str(Path(directory) / "entry.py"), "def entry(): pass\n")
    keys = {}
    canonical_runs = {}
    unordered = ("dist", "build", "archive", "build")
    for names, expected in (
        ((), set()),
        (("dist",), set()),
        (("build",), {"pkg/build/entry.py"}),
        (("archive",), {"pkg/archive/entry.py"}),
        (
            unordered,
            {"pkg/archive/entry.py", "pkg/build/entry.py", "pkg/build/dist/entry.py"},
        ),
    ):
        cold = extract_boundary_ir(root, include_dirs=names)
        warm = extract_boundary_ir(
            root, include_dirs=names, incremental=True, cache_dir=cache
        )
        assert dumps_boundary_ir(cold) == dumps_boundary_ir(warm)
        options = warm["run"]["options"]
        if names:
            assert options["include_dirs"] == sorted(set(names))
        else:
            assert "include_dirs" not in options
        paths = {"entry.py"} | expected
        assert {file["path"] for file in warm["files"]} == paths
        index = load_cache_index(cache)
        assert index.records.keys() == paths
        keys[names] = index.records["entry.py"]
        canonical_runs[names] = dumps_boundary_ir(warm)
    assert len(set(keys.values())) == len(keys)

    with monkeypatch.context() as patch:
        patch.setattr(
            adapter,
            "_extract_file_cache_record",
            lambda *a, **kw: pytest.fail("cache miss"),
        )
        reordered = extract_boundary_ir(
            root,
            include_dirs=("archive", "build", "dist"),
            incremental=True,
            cache_dir=cache,
        )
        assert dumps_boundary_ir(reordered) == canonical_runs[unordered]
    back_to_default = extract_boundary_ir(root, incremental=True, cache_dir=cache)
    assert dumps_boundary_ir(back_to_default) == canonical_runs[()]
    assert load_cache_index(cache).records == {"entry.py": keys[()]}


def test_included_directory_keeps_extensionless_shadowing_and_alias_proofs(
    tmp_path: Path,
):
    root = tmp_path / "source"
    _write(root, "archive/reader.ts", "export function read() { return 1; }\n")
    _write(
        root,
        "use.ts",
        'import {read as load} from "./archive/reader";\n'
        "export function use() { return load(); }\n",
    )
    _write(
        root,
        "tsconfig.json",
        '{"compilerOptions":{"outDir":"archive"},"exclude":["archive"]}',
    )
    for shadowed in (False, True):
        if shadowed:
            _write(root, "archive/reader", "module.exports = {};\n")
        ir = extract_boundary_ir(
            root,
            include_dirs=("archive",),
            call_resolution="imports",
            incremental=True,
            cache_dir=tmp_path / "cache",
        )
        (edge,) = [edge for edge in ir["edges"] if edge["type"] == "calls"]
        assert edge["resolution"] == ("unresolved" if shadowed else "resolved")
        if not shadowed:
            assert edge["provenance"]["call_rules"] == ["t2.import_alias"]


def test_included_js_dependency_and_link_change_test_scope_on_warm_run(tmp_path: Path):
    root = tmp_path / "source"
    _write(root, "build/worker.ts", "export const worker = 1;\n")
    _write(root, "svc.ts", "export function update() { return 1; }\n")
    _write(root, "decoy.ts", "export function update() { return 2; }\n")
    _write(
        root,
        "tests/writer.ts",
        "import * as svc from '../svc';\n(svc as any).update = () => 3;",
    )
    _write(
        root,
        "use.ts",
        'import "./build/worker";\nimport { update } from "./svc";\n'
        "export function use() { return update(); }\n",
    )
    for linked in (False, True):
        if linked:
            try:
                # Windows does not follow a link target with forward slashes.
                (root / "build" / "alias").symlink_to(
                    Path("..", "tests"), target_is_directory=True
                )
            except (NotImplementedError, OSError) as exc:
                pytest.skip(f"directory symlinks unavailable: {exc}")
        ir = extract_boundary_ir(
            root,
            include_dirs=("build",),
            call_resolution="imports",
            incremental=True,
            cache_dir=tmp_path / "cache",
        )
        assert not any(item["path"].startswith("build/alias/") for item in ir["files"])
        (edge,) = [edge for edge in ir["edges"] if edge["type"] == "calls"]
        assert edge["resolution"] == ("ambiguous" if linked else "resolved")


@pytest.mark.parametrize("incremental", [False, True])
def test_sql_configuration_inside_included_directory(
    tmp_path: Path, incremental: bool, monkeypatch: pytest.MonkeyPatch
):
    root = tmp_path / "source"
    _write(root, "dist/.chunkerrc", '[sql]\ndialect = "postgres"\n')
    _write(root, "dist/schema.sql", "CREATE TABLE inventory (id integer);\n")
    baseline = extract_boundary_ir(root)
    assert not baseline["files"]
    assert "sql" not in baseline["run"]
    for second in range(1 + incremental):
        if second:
            monkeypatch.setattr(
                adapter,
                "_extract_file_cache_record",
                lambda *a, **kw: pytest.fail("cache miss"),
            )
        ir = extract_boundary_ir(
            root,
            include_dirs=("dist",),
            incremental=incremental,
            cache_dir=tmp_path / "cache",
        )
        (file,) = ir["files"]
        assert (file["path"], file["language"], file["status"]) == (
            "dist/schema.sql",
            "postgres",
            "parsed",
        )
        assert ir["run"]["sql"] == {"source": "config", "files": ["dist/.chunkerrc"]}


@pytest.mark.parametrize("names", ["", "build", b"build"])
def test_include_dirs_rejects_a_single_string(tmp_path: Path, names: object):
    with pytest.raises(TypeError, match="sequence of directory names"):
        extract_boundary_ir(tmp_path, include_dirs=names)


def test_include_dirs_accepts_a_generator(tmp_path: Path):
    _write(tmp_path, "build/unit.py", "def run(): pass\n")
    ir = extract_boundary_ir(tmp_path, include_dirs=(name for name in ["build"]))
    assert [file["path"] for file in ir["files"]] == ["build/unit.py"]
    assert ir["run"]["options"]["include_dirs"] == ["build"]


@pytest.mark.parametrize(
    "function",
    [
        module_layout,
        has_directory_symlink,
        collect_source_files,
        lambda root, include_dirs: assemble_symbol_graph([], include_dirs=include_dirs),
    ],
)
def test_functions_below_boundary_ir_check_include_dirs(tmp_path: Path, function):
    with pytest.raises(TypeError, match="sequence of directory names"):
        function(tmp_path, include_dirs="build")
    with pytest.raises(ValueError, match=r"Invalid include_dirs name '\.git'"):
        function(tmp_path, include_dirs=(".git",))


def test_collecting_files_reads_a_generator_once(tmp_path: Path):
    for name in ("build/a.py", "dist/b.py", "dist/c.py"):
        _write(tmp_path, name, "")
    found = collect_source_files(
        tmp_path, include_dirs=(name for name in ("dist", "build"))
    )
    assert [file.relative_to(tmp_path).as_posix() for file in found] == [
        "build/a.py",
        "dist/b.py",
        "dist/c.py",
    ]
