"""Private coordinator for the 1.20.0 native cache, also run as an isolated script."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from typing import Iterator


def _interpreter() -> tuple[str, dict[str, str] | None]:
    # A Windows venv's python.exe is a redirector which starts another process.
    # Kill/wait must address the interpreter actually performing blocking I/O.
    if sys.platform == "win32":
        return sys._base_executable, {
            **os.environ,
            "__PYVENV_LAUNCHER__": sys.executable,
        }
    return sys.executable, None


def _local_path(path: Path) -> Path:
    if sys.platform == "win32" and not str(path).startswith("\\\\?\\"):
        return Path("\\\\?\\" + str(path))
    return path


def _check_path(
    path: Path, *, directory: bool = False, private_parent: bool = False
) -> bool:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if not valid or (
        sys.platform == "win32"
        and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    ):
        raise ValueError(f"Refusing linked or unexpected cache path: {path}")
    # The pack creates some files with the caller's umask beneath its 0700
    # version directory. Other users cannot traverse that directory.
    isolated = private_parent and (directory or info.st_nlink == 1)
    if os.name == "posix" and (
        info.st_uid != os.getuid() or (info.st_mode & 0o022 and not isolated)
    ):
        raise ValueError(
            f"Cache path must be owned by you and protected from other writers: {path}"
        )
    return True


def _private_dir(path: Path) -> None:
    path.mkdir(mode=0o700, exist_ok=True)
    _check_path(path, directory=True)


def _remaining(expires: float, cancelled: Event) -> float:
    if cancelled.is_set():
        raise InterruptedError("Prewarm cancelled")
    remaining = expires - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    return remaining


@contextmanager
def _cache_lock(root: Path, expires: float, cancelled: Event) -> Iterator[None]:
    base = root.parent.parent
    if sys.platform == "win32":
        profile = os.environ.get("LOCALAPPDATA")
        if (
            not profile
            or not base.is_relative_to(Path(profile))
            or base.resolve() != base
        ):
            raise ValueError(
                "Verified prewarm requires a private local cache under LOCALAPPDATA on Windows"
            )
    elif os.name == "posix":
        # Even a user-owned version directory can be replaced through a
        # writable ancestor. System temp directories protect entries via sticky.
        for parent in set(base.parents) | set(base.resolve().parents):
            try:
                info = parent.stat()
            except FileNotFoundError:
                continue
            trusted = {0, os.getuid()}
            if (
                parent.lstat().st_uid not in trusted
                or info.st_uid not in trusted
                or (info.st_mode & 0o022 and not info.st_mode & stat.S_ISVTX)
            ):
                raise ValueError(f"Cache has an untrusted parent directory: {parent}")
    root = _local_path(root)
    base = root.parent.parent
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    _check_path(base, directory=True)
    _private_dir(root.parent)
    _private_dir(root)
    lock = root / ".download.lock"
    _check_path(lock, private_parent=not (root.stat().st_mode & 0o077))
    fd = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        while True:
            _remaining(expires, cancelled)
            try:
                if sys.platform == "win32":
                    import msvcrt

                    # fd-lock 4.0.4 uses LockFileEx at offset zero, length one.
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as exc:
                if exc.errno not in {errno.EAGAIN, errno.EACCES, errno.EDEADLK}:
                    raise
                time.sleep(min(0.05, _remaining(expires, cancelled)))
        yield
    finally:
        # Closing releases the OS lock. The native sentinel must retain its inode.
        os.close(fd)


def _publish(root: Path, stage: Path, name: str) -> None:
    bundles = root / "bundles"
    archive = bundles / name
    added_dir = False
    installed = False
    backup = stage / "previous"
    try:
        if (stage / "bundle").exists():
            if not bundles.exists():
                _private_dir(bundles)
                added_dir = True
            if (stage / "manifest").exists() and archive.exists():
                os.link(archive, backup)
            (stage / "bundle").replace(archive)
            installed = True
        if (stage / "manifest").exists():
            (stage / "manifest").replace(root / "manifest.json")
    except OSError:
        if installed:
            if backup.exists():
                backup.replace(archive)
            else:
                archive.unlink()
        if added_dir:
            bundles.rmdir()
        raise


def _coordinate(
    root: Path, key: str, identity: str, expires: float, cancelled: Event
) -> str:
    with _cache_lock(root, expires, cancelled):
        root = _local_path(root)
        private = not (root.stat().st_mode & 0o077)
        _check_path(root / "manifest.json", private_parent=private)
        _check_path(root / "bundles", directory=True, private_parent=private)
        with tempfile.TemporaryDirectory(prefix=".prewarm-", dir=root) as temporary:
            stage = Path(temporary)
            transport = Path(__file__).with_name("prewarm_transport.py")
            interpreter, env = _interpreter()
            with subprocess.Popen(
                [
                    interpreter,
                    "-I",
                    str(transport),
                    str(root),
                    str(stage),
                    key,
                    identity,
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            ) as process:
                try:
                    # Observe caller cancellation even during a blocked resolver/read.
                    while True:
                        try:
                            output, error = process.communicate(
                                timeout=min(0.25, _remaining(expires, cancelled))
                            )
                            break
                        except subprocess.TimeoutExpired:
                            continue
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.communicate()
                if process.returncode:
                    raise ValueError(error.decode("utf-8", errors="replace").strip())
            name = output.decode("ascii").strip()
            _remaining(expires, cancelled)
            _publish(root, stage, name)
            return name


def _watch_caller(cancelled: Event) -> None:
    try:
        os.read(sys.stdin.fileno(), 1)
    finally:
        cancelled.set()


if __name__ == "__main__":
    os.umask(0o077)
    cancelled = Event()
    Thread(target=_watch_caller, args=(cancelled,), daemon=True).start()
    try:
        print(
            _coordinate(
                Path(sys.argv[1]),
                sys.argv[2],
                sys.argv[3],
                float(sys.argv[4]),
                cancelled,
            )
        )
    except TimeoutError:
        sys.exit(2)
    except (OSError, ValueError) as error:
        sys.stderr.buffer.write(str(error).encode("utf-8"))
        sys.exit(1)
