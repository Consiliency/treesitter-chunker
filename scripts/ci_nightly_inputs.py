"""Compare the tools observed by full jobs with the inputs visible from Ubuntu."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote
from urllib.request import Request, urlopen

REPOSITORY = "Consiliency/treesitter-chunker"
WORKFLOW = ".github/workflows/ci.yml"
GRAMMARS = ("python", "javascript", "rust")
LABELS = {"linux": "ubuntu-latest", "macos": "macos-latest", "windows": "windows-2025"}
DEPLOYMENT_GIST = "79267492faab096d04cdd25ce7014cec"


def github_json(path: str, *, authenticated: bool = True) -> dict:
    request = Request(f"https://api.github.com/{path}")
    if authenticated and (token := os.environ.get("GH_TOKEN")):
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    with urlopen(request, timeout=10) as response:
        return json.load(response)


def tool_env() -> dict[str, str]:
    return {
        k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}
    }


def command(*args: str) -> str:
    return subprocess.check_output(
        args, stderr=subprocess.STDOUT, text=True, timeout=45, env=tool_env()
    ).strip()


def match(pattern: str, text: str) -> str:
    matches = re.findall(pattern, text, re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"missing or ambiguous version for {pattern}")
    return matches[0]


def identity() -> dict:
    def rev(ref):
        return command("git", "rev-parse", "--verify", ref)

    sha = rev("HEAD")
    if (
        sha != os.environ["GITHUB_SHA"]
        or sha != os.environ["GITHUB_WORKFLOW_SHA"]
        or os.environ["GITHUB_REF"] != "refs/heads/main"
        or os.environ["GITHUB_EVENT_NAME"] != "schedule"
        or os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_WORKFLOW_REF"]
        != f"{REPOSITORY}/{WORKFLOW}@refs/heads/main"
    ):
        raise ValueError("not the scheduled workflow at the trusted main commit")
    return {
        "repository": REPOSITORY,
        "sha": sha,
        "tree": rev("HEAD^{tree}"),
        "workflow": rev(f"HEAD:{WORKFLOW}"),
        "lock": rev("HEAD:uv.lock"),
        "project": rev("HEAD:pyproject.toml"),
    }


def marker(lane: str, revision: dict, tools: dict) -> str:
    payload = json.dumps([lane, revision, tools], sort_keys=True).encode()
    return f"nightly-{lane}-{hashlib.sha256(payload).hexdigest()}"


def common(image: str, python: str) -> dict:
    if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)+", image):
        raise ValueError("unknown hosted image version")
    return {"image": image, "python": python}


def runner_image() -> str:
    return os.environ["ImageVersion"]  # noqa: SIM112 - hosted runner variable


def conda_builds(packages: list[dict]) -> list[str]:
    if not packages or not any(p["name"] == "graphviz" for p in packages):
        raise ValueError("missing Graphviz environment")
    builds = []
    for package in packages:
        digest = package["sha256"]
        if not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("missing conda package digest")
        builds.append(
            f"{package['name']}={package['version']}={package['build']}@{digest}"
        )
    return sorted(builds)


def resolve_graphviz(lane: str, catalog: str) -> list[str]:
    # Compare all resolved packages, including builds of the same tool version.
    # Solve for the published target without installing any packages on Ubuntu.
    env = dict(tool_env(), MAMBA_DOWNLOAD_THREADS="2", MAMBA_EXTRACT_THREADS="1")
    target = "win-64"
    if lane == "macos":
        target = "osx-arm64"
        env["CONDA_OVERRIDE_OSX"] = match(r"^- OS Version: macOS ([\d.]+) ", catalog)
    result = subprocess.check_output(
        [
            env["MAMBA_EXE"],
            "create",
            "--dry-run",
            "--json",
            "--platform",
            target,
            "--no-rc",
            "--override-channels",
            "-c",
            "conda-forge",
            "-n",
            f"nightly-{target}",
            "graphviz=12.2.1",
        ],
        env=env,
        text=True,
        timeout=75,
    )
    return conda_builds(json.loads(result)["actions"]["LINK"])


def observed(lane: str) -> dict:
    values = common(runner_image(), platform.python_version())
    values["grammars"] = {
        name: command("git", "-C", f"grammars/tree-sitter-{name}", "rev-parse", "HEAD")
        for name in GRAMMARS
    }
    if lane == "test":
        values["graphviz_package"] = command(
            "dpkg-query", "-W", "-f=${Version}", "graphviz"
        )
    elif lane == "linux":
        with Path("codecov").open("rb") as binary:
            values["codecov_sha256"] = hashlib.file_digest(binary, "sha256").hexdigest()
    else:
        meta = Path(os.environ["GRAPHVIZ_ENV"]) / "conda-meta"
        values["conda"] = conda_builds(
            [json.loads(p.read_bytes()) for p in meta.glob("*.json")]
        )
        values["graphviz"] = match(r"graphviz version ([\d.]+)", command("dot", "-V"))
        if lane == "windows":
            if (
                Path(shutil.which("gcc") or "").as_posix().lower()
                != "c:/mingw64/bin/gcc.exe"
            ):
                raise ValueError("Windows used an externally installed compiler")
            values["gcc"] = command("gcc", "-dumpfullversion")
        elif lane == "macos":
            values["clang"] = match(
                r"Apple clang version ([\d.]+)", command("gcc", "--version")
            )
            values["sdk"] = command("xcrun", "--show-sdk-version")
        else:
            raise ValueError("unexpected platform")
    values["label"] = LABELS.get(lane, LABELS["linux"])
    return values


def deployment_files(snapshot: dict, now: datetime) -> dict:
    # Date the commit that supplied the badge contents, not the HTTP response.
    committed = datetime.fromisoformat(snapshot["history"][0]["committed_at"])
    if (
        snapshot["id"] != DEPLOYMENT_GIST
        or snapshot["owner"]["login"] != "hosted-runners-images-bot"
        or not timedelta(0) <= now - committed <= timedelta(hours=10)
    ):
        raise ValueError(
            "image rollout is unsettled: stale or untrusted deployment record"
        )
    return snapshot["files"]


def image_catalog(label: str, index: str, base: str, files: dict) -> str:
    # Bind the published software manifest to the current runner label. During a
    # label migration an ambiguous mapping cannot establish the tool versions.
    row = match(rf"^(\|[^\n]*`{re.escape(label)}`[^\n]*)$", index)
    alias = match(r"\| \[([\w.-]+)\] \|$", row)
    filename = match(
        rf"https://gist\.githubusercontent\.com/hosted-runners-images-bot/{DEPLOYMENT_GIST}/raw/([\w.-]+\.json)\)",
        unquote(row),
    )
    file = files[filename]
    if file["truncated"] is not False:
        raise ValueError(f"{label} deployment record is incomplete")
    badge = json.loads(file["content"])
    if badge["schemaVersion"] != 1 or badge["message"] != "Deployed":
        raise ValueError(f"{label} image rollout is unsettled")
    path = match(
        rf"^\[{re.escape(alias)}\]: https://github\.com/actions/runner-images/blob/main/(images/[\w./-]+\.md)$",
        index,
    )
    with urlopen(f"{base}/{path}", timeout=10) as response:
        catalog = response.read().decode()
    version = match(r"^- Image Version: ([\d.]+)\s*$", catalog)
    if version.rsplit(".", 1)[0] != badge["label"]:
        raise ValueError(f"{label} deployment and software manifest disagree")
    return catalog


def expected() -> dict[str, dict]:
    base = "https://raw.githubusercontent.com/actions/runner-images/main"
    with urlopen(f"{base}/README.md", timeout=10) as response:
        index = response.read().decode()
    files = deployment_files(github_json(f"gists/{DEPLOYMENT_GIST}"), datetime.now(UTC))
    result = {}
    for lane, label in LABELS.items():
        catalog = image_catalog(label, index, base, files)
        cache = match(r"^#### Python\n((?:- [\d.]+\n)+)", catalog)
        values = common(
            match(r"^- Image Version: ([\d.]+)\s*$", catalog),
            match(r"^- (3\.14\.\d+)$", cache),
        )
        values["label"] = label
        if lane == "macos":
            values["clang"] = match(r"^- Clang/LLVM ([\d.]+)\s*$", catalog)
            default = match(r"^\| ([\d.]+) \(default\) \|", catalog)
            values["sdk"] = match(
                rf"^\| macOS [\d.]+\s*\| macosx([\d.]+)\s*\| (?:[\d.]+, )*{re.escape(default)}(?:, [\d.]+)*\s*\|$",
                catalog,
            )
        if lane == "windows":
            values["gcc"] = match(r"^- gcc ([\d.]+)\s*$", catalog)
        if lane != "linux":
            values["conda"] = resolve_graphviz(lane, catalog)
            values["graphviz"] = "12.2.1"  # Exact workflow pin on these two OSes.
        result[lane] = values
    if (result["linux"]["image"], result["linux"]["python"]) != (
        runner_image(),
        platform.python_version(),
    ):
        raise ValueError("Ubuntu image differs from the published label")
    command("sudo", "apt-get", "-qq", "-o", "APT::Update::Error-Mode=any", "update")
    package = match(
        r"^\s*Candidate: ([\w.+:~-]+)$", command("apt-cache", "policy", "graphviz")
    )
    result["test"] = {**result["linux"], "graphviz_package": package}
    with urlopen("https://cli.codecov.io/api/linux/latest", timeout=10) as response:
        checksum = json.load(response)["artifact"]["hash"]
    if not re.fullmatch(r"[0-9a-f]{64}", checksum):
        raise ValueError("missing Codecov CLI build")
    result["linux"]["codecov_sha256"] = checksum
    grammars = {
        name: match(
            r"^([0-9a-f]{40})\s+HEAD$",
            command(
                "git",
                "ls-remote",
                f"https://github.com/tree-sitter/tree-sitter-{name}",
                "HEAD",
            ),
        )
        for name in GRAMMARS
    }
    for values in result.values():
        values["grammars"] = grammars
    return result


def record(lane: str) -> None:
    # Missing observations make this full run ineligible to supply a future tick.
    try:
        revision = identity()
        values = observed(lane)
        key = marker(lane, revision, values)
        path = Path(os.environ["RUNNER_TEMP"]) / "nightly-inputs.json"
        path.write_text(
            json.dumps({"revision": revision, "tools": values}), encoding="utf-8"
        )
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
            stream.write(f"marker={key}\n")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"Full job cannot supply reuse evidence: {error}")


if __name__ == "__main__":
    record(sys.argv[1])
