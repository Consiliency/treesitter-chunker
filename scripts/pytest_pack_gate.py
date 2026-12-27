"""Report real language-pack access in a serial, supervised pytest session."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from functools import cache, wraps
from pathlib import Path

import pytest
import tree_sitter_language_pack as pack

from scripts.run_platform_core import PACK_LEDGER

ACQUIRING_FUNCTIONS = (
    "get_language",
    "get_parser",
    "prefetch",
    "download",
    "download_all",
    "download_group",
    "init",
)


class PackGate:
    def __init__(self, ledger: Path) -> None:
        self.ledger = ledger
        self.nodeid = "<session>"
        self.calls: set[tuple[str, str]] = set()

    def observe(self, fn: Callable) -> Callable:
        @wraps(fn)
        def observed(*args, **kwargs):
            self.calls.add((self.nodeid, fn.__name__))
            return fn(*args, **kwargs)

        return observed

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Iterator[None]:
        self.nodeid = item.nodeid
        try:
            return (yield)
        finally:
            self.nodeid = "<session>"

    @pytest.hookimpl(wrapper=True, tryfirst=True)
    def pytest_sessionfinish(self, session: pytest.Session) -> Iterator[None]:
        # Include the other session-finish hooks. Independent interpreters
        # share only the endpoint, so their GETs cannot name a pytest node.
        result = yield
        observations = sorted(self.calls)
        try:
            requests = self.ledger.read_text(encoding="utf-8").splitlines()
            observations.extend(("<run>", request) for request in requests)
            self.ledger.with_suffix(".reported").write_text(
                str(len(requests)), encoding="ascii"
            )
        except (OSError, ValueError) as error:
            observations.append(("<run>", f"request ledger error: {error}"))
        if observations:
            print("\nlanguage pack used without the pack marker")
            for scope, observation in observations:
                print(f"PACK {scope} :: {observation}")
            if session.exitstatus == pytest.ExitCode.OK:
                session.exitstatus = pytest.ExitCode.TESTS_FAILED
        return result


@pytest.hookimpl(tryfirst=True)
def pytest_load_initial_conftests(early_config: pytest.Config) -> None:
    ledger = os.environ.get(PACK_LEDGER)
    if not ledger:
        raise pytest.UsageError("pytest_pack_gate requires hermetic_env()")
    gate = PackGate(Path(ledger))
    early_config.pluginmanager.register(gate)
    patch = pytest.MonkeyPatch()
    early_config.add_cleanup(patch.undo)
    # Patch before conftests and test modules can import aliases. Both pack
    # namespaces must still identify the same callable when a pool pickles it.
    wrapper_for = cache(gate.observe)
    for name in ACQUIRING_FUNCTIONS:
        for module in (pack, pack.api):
            fn = getattr(module, name)
            if getattr(fn, "__globals__", None) is vars(pack.api):
                patch.setattr(module, name, wrapper_for(fn))


def pytest_configure(config: pytest.Config) -> None:
    distributed = config.getoption("dist", "no") != "no" and config.getoption("tx", [])
    if distributed or hasattr(config, "workerinput"):
        raise pytest.UsageError("pytest_pack_gate requires serial pytest (no xdist)")
