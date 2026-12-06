"""Publication-completion barrier shared by native test fixtures.

Protocol, in order:

1. The publisher writes the whole payload to ``<name>.tmp``, closes it and
   replaces ``<name>``.
2. Only after that replace has returned does it write one byte to
   ``<name>-published``.
3. The consumer waits for ``<name>-published``, then opens ``<name>``.

Visibility of ``<name>`` alone does not acknowledge completion: on Windows the
publisher's rename can still hold the file. After the acknowledgment the payload
is immutable and test-owned, so a short bounded retry of the *open* is sound
there. Nothing else is retried: a wait, a read, a close, a decode or a parse
that fails is a failure.

Standard library only: isolated ``-I`` fixture children import this module.
"""

import errno
import logging
import sys
import time
import warnings

_LOG = logging.getLogger(__name__)

# Module-local bindings, so a test can model Windows and time here without
# altering global time, pathlib or subprocess platform detection.
_clock = time.monotonic
_sleep = time.sleep

_OPEN_BUDGET_SECONDS = 1.0
_OPEN_PAUSE_SECONDS = 0.01
# ERROR_ACCESS_DENIED and ERROR_SHARING_VIOLATION. ERROR_LOCK_VIOLATION (33) is
# a byte-range lock on an open file and is never retried.
_RETRYABLE_WINERRORS = frozenset({5, 32})


def _is_windows():
    return sys.platform == "win32"


def published_signal(path):
    """The completion signal that acknowledges ``path``."""
    return path.with_name(path.name + "-published")


def publish_text(path, text):
    """Publish complete UTF-8 ``text`` at ``path``, then signal completion.

    A failed write, close or replace propagates before any signal exists. Each
    name is published once, in a fresh test directory.
    """
    pending = path.with_name(path.name + ".tmp")
    with pending.open("w", encoding="utf-8") as stream:
        stream.write(text)
    pending.replace(path)
    published_signal(path).write_bytes(b"1")


def _is_retryable_open_denial(error):
    if not _is_windows():
        return False
    code = getattr(error, "winerror", None)
    if code is None:
        # CPython's CRT open path reports errno alone.
        return error.errno == errno.EACCES
    # An explicit code takes precedence over errno 13.
    return type(code) is int and code in _RETRYABLE_WINERRORS


def read_published_text(path, *, deadline):
    """Read an acknowledged payload, retrying only an eligible denied open.

    ``deadline`` is the caller's absolute monotonic phase deadline. The open is
    retried until the earlier of that deadline and one second from the first
    attempt, then the last original denial is raised. A recovery is reported
    once as a WARNING log record and once as a ``RuntimeWarning``.
    """
    started = _clock()
    if started >= deadline:
        raise AssertionError(f"barrier phase expired before opening {path}")
    cutoff = min(deadline, started + _OPEN_BUDGET_SECONDS)
    denials = 0
    first = None
    while True:
        try:
            stream = path.open("r", encoding="utf-8")
        except PermissionError as error:
            if not _is_retryable_open_denial(error):
                raise
            denials += 1
            if first is None:
                first = repr(error)
            remaining = cutoff - _clock()
            if remaining > 0:
                _sleep(min(_OPEN_PAUSE_SECONDS, remaining))
            elapsed = _clock() - started
            # A sleeper that overslept must not open after the cutoff.
            if started + elapsed >= cutoff:
                error.add_note(
                    f"barrier open of {path} denied on {denials} attempt(s) "
                    f"over {elapsed:.3f}s"
                )
                raise
            continue
        break
    with stream:
        text = stream.read()
    if denials:
        message = (
            f"recovered barrier open: path={path} first_error={first} "
            f"denials={denials} elapsed={_clock() - started:.3f}s"
        )
        _LOG.warning(message)
        warnings.warn(message, RuntimeWarning, stacklevel=2)
    return text
