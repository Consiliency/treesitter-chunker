"""Direct tests for the grammar-checkout lock, ``_lock_checkout``.

The oracle is the function's stated behaviour, not a ``filelock`` version:
it locks ``treesitter-chunker.lock`` inside the checkout's own Git directory
and reports a held lock as ``RuntimeError("Grammar checkout is busy: ...")``.

What these tests cover: two processes of the same user, on the local
filesystem pytest gives ``tmp_path``, in a repository made by ``git init``
and in one linked worktree of it. They do not cover a second user account,
lock-file permissions, access-control lists, network filesystems, or a lock
file that exists before the first acquire.
"""

import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path

import pytest

from chunker._internal.user_grammar_tools import _lock_checkout

GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(GIT is None, reason="the git executable is absent")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCK_NAME = "treesitter-chunker.lock"

# Prints "acquired", or the RuntimeError message. Any other exception
# propagates and gives the child a non-zero exit status.
CONTENDER = """\
import sys
from contextlib import ExitStack
from pathlib import Path

from chunker._internal.user_grammar_tools import _lock_checkout

with ExitStack() as stack:
    try:
        _lock_checkout(stack, sys.argv[1], Path(sys.argv[2]))
    except RuntimeError as error:
        print(error)
    else:
        print("acquired")
"""


def _git() -> str:
    assert GIT is not None
    return GIT


def _init_repository(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    subprocess.run([_git(), "init", "-q", str(repo)], check=True)
    return repo


def _contend(repo: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-c", CONTENDER, _git(), str(repo)],
        cwd=PROJECT_ROOT,
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout


def test_second_lock_on_same_checkout_reports_busy(tmp_path: Path) -> None:
    repo = _init_repository(tmp_path)
    with ExitStack() as first:
        _lock_checkout(first, _git(), repo)
        while_held = _contend(repo)
        assert while_held.startswith("Grammar checkout is busy:"), while_held
        assert str(repo) in while_held
    assert _contend(repo) == "acquired\n"


def test_lock_file_is_inside_the_git_directory(tmp_path: Path) -> None:
    repo = _init_repository(tmp_path)
    with ExitStack() as stack:
        _lock_checkout(stack, _git(), repo)
        assert (repo / ".git" / LOCK_NAME).is_file()
        status = subprocess.run(
            [
                _git(),
                "-C",
                str(repo),
                "status",
                "--porcelain",
                "--untracked-files=all",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        assert status.stdout == ""


def test_linked_worktree_has_its_own_lock(tmp_path: Path) -> None:
    repo = _init_repository(tmp_path)
    linked = tmp_path / "linked"
    subprocess.run(
        [
            _git(),
            "-C",
            str(repo),
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-q",
            "--allow-empty",
            "-m",
            "init",
        ],
        check=True,
    )
    subprocess.run(
        [
            _git(),
            "-C",
            str(repo),
            "worktree",
            "add",
            "-q",
            "--detach",
            str(linked),
            "HEAD",
        ],
        check=True,
    )
    with ExitStack() as main_lock, ExitStack() as linked_lock:
        _lock_checkout(main_lock, _git(), repo)
        _lock_checkout(linked_lock, _git(), linked)
        assert (repo / ".git" / LOCK_NAME).is_file()
        assert (repo / ".git" / "worktrees" / "linked" / LOCK_NAME).is_file()
