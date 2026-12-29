"""Direct tests for the grammar-checkout lock, ``_lock_checkout``.

The oracle is the function's stated behaviour, not a ``filelock`` version:
it locks ``treesitter-chunker.lock`` inside the checkout's own Git directory
and reports a held lock as ``RuntimeError("Grammar checkout is busy: ...")``.
It tries the lock once, with a zero timeout, and keeps it until the caller's
``ExitStack`` closes.

What these tests cover: two processes of the same user, on the local
filesystem pytest gives ``tmp_path``, in a repository made by ``git init``
and in one linked worktree of it, including a linked worktree whose ``.git``
file names its Git directory by a relative path. They do not cover a second
user account, lock-file permissions, access-control lists, network
filesystems, or a lock file that exists before the first acquire.
"""

import os
import shutil
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from filelock import FileLock

from chunker._internal import user_grammar_tools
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


def _add_linked_worktree(repo: Path, linked: Path) -> None:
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


def _git_dir(checkout: Path) -> Path:
    result = subprocess.run(
        [_git(), "-C", str(checkout), "rev-parse", "--absolute-git-dir"],
        check=True,
        capture_output=True,
        text=True,
    )
    return Path(result.stdout.strip())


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


def _assert_busy(checkout: Path) -> None:
    while_held = _contend(checkout)
    assert while_held.startswith("Grammar checkout is busy:"), while_held
    assert str(checkout) in while_held


def test_second_lock_on_same_checkout_reports_busy(tmp_path: Path) -> None:
    repo = _init_repository(tmp_path)
    with ExitStack() as first:
        _lock_checkout(first, _git(), repo)
        _assert_busy(repo)
    assert _contend(repo) == "acquired\n"


def test_lock_is_tried_once_with_zero_timeout_and_kept_until_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Spy on the real lock: record each acquire's timeout, then delegate.

    The assertions read the recorded timeout and the lock's own state, never
    a clock, so the outcome does not depend on how fast the host runs.
    """
    repo = _init_repository(tmp_path)
    attempts: list[FileLock] = []

    class DelegatingSpy(FileLock):
        def acquire(
            self, timeout: float | None = None, *args: Any, **kwargs: Any
        ) -> Any:
            # Check before contending. The default timeout waits indefinitely.
            assert (self.timeout if timeout is None else timeout) == 0
            attempts.append(self)
            return super().acquire(timeout, *args, **kwargs)

    monkeypatch.setattr(user_grammar_tools, "FileLock", DelegatingSpy)
    lock_file = _git_dir(repo) / LOCK_NAME

    holder = FileLock(lock_file, timeout=0)
    with holder:
        with (
            ExitStack() as refused,
            pytest.raises(RuntimeError, match="^Grammar checkout is busy: "),
        ):
            _lock_checkout(refused, _git(), repo)
    assert len(attempts) == 1

    with ExitStack() as stack:
        _lock_checkout(stack, _git(), repo)
        assert len(attempts) == 2
        owned = attempts[-1]
        assert Path(owned.lock_file) == lock_file
        assert owned.is_locked
        _assert_busy(repo)
        assert owned.is_locked
    assert not owned.is_locked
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
    _add_linked_worktree(repo, linked)
    with ExitStack() as main_lock, ExitStack() as linked_lock:
        _lock_checkout(main_lock, _git(), repo)
        _lock_checkout(linked_lock, _git(), linked)
        assert (repo / ".git" / LOCK_NAME).is_file()
        assert (repo / ".git" / "worktrees" / "linked" / LOCK_NAME).is_file()
        # A fresh process sees both locks held while their stacks are open.
        _assert_busy(repo)
        _assert_busy(linked)
    assert _contend(repo) == "acquired\n"
    assert _contend(linked) == "acquired\n"


def test_relative_gitdir_pointer_locks_the_linked_git_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _init_repository(tmp_path)
    linked = tmp_path / "linked"
    _add_linked_worktree(repo, linked)
    git_dir = repo / ".git" / "worktrees" / "linked"
    pointer = "../repo/.git/worktrees/linked"
    # Git resolves a relative gitdir against the directory holding .git.
    git_file = linked / ".git"
    # Git for Windows hides it, and Windows refuses to overwrite a hidden file.
    git_file.unlink()
    git_file.write_bytes(f"gitdir: {pointer}\n".encode())
    assert _git_dir(linked).samefile(git_dir)

    # The same pointer read against the working directory names this decoy.
    cwd = tmp_path / "decoy" / "cwd"
    cwd.mkdir(parents=True)
    decoy = Path(os.path.normpath(cwd / pointer))
    decoy.mkdir(parents=True)
    monkeypatch.chdir(cwd)

    with ExitStack() as stack:
        _lock_checkout(stack, _git(), linked)
        assert (git_dir / LOCK_NAME).is_file()
        assert not (decoy / LOCK_NAME).exists()
        _assert_busy(linked)
    assert _contend(linked) == "acquired\n"
