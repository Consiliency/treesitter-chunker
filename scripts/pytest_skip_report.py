"""Write pytest skip reports when CHUNKER_PYTEST_SKIP_REPORT names a JSON file."""

from __future__ import annotations

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

import pytest


class SkipReport:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.skips: set[tuple[str, str]] = set()

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.skipped and not hasattr(report, "wasxfail"):
            self.record(report)

    def pytest_collectreport(self, report: pytest.CollectReport) -> None:
        if report.skipped:
            self.record(report)

    def record(self, report: pytest.TestReport | pytest.CollectReport) -> None:
        reason = report.longrepr
        if isinstance(reason, tuple):
            reason = reason[2].removeprefix("Skipped: ")
        self.skips.add((report.nodeid, str(reason)))

    def pytest_sessionfinish(self) -> None:
        append = os.environ.get("CHUNKER_PYTEST_SKIP_REPORT_APPEND") == "1"
        if append:
            try:
                previous = self.path.read_text(encoding="utf-8")
            except FileNotFoundError:
                pass
            else:
                rows = json.loads(previous)
                if not isinstance(rows, list) or not all(
                    isinstance(row, dict)
                    and isinstance(row.get("nodeid"), str)
                    and isinstance(row.get("reason"), str)
                    for row in rows
                ):
                    raise ValueError(f"Malformed pytest skip report: {self.path}")
                self.skips.update((row["nodeid"], row["reason"]) for row in rows)

        rows = [
            {"nodeid": nodeid, "reason": reason}
            for nodeid, reason in sorted(self.skips)
        ]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(rows, ensure_ascii=False, indent=2) + "\n"
        if not append:
            self.path.write_text(content, encoding="utf-8")
            return

        # Keep an earlier phase's report intact if writing the union fails.
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete_on_close=False
        ) as output:
            output.write(content)
            output.close()
            Path(output.name).replace(self.path)


def pytest_configure(config: pytest.Config) -> None:
    path = os.environ.get("CHUNKER_PYTEST_SKIP_REPORT")
    # xdist sends its reports to the controller, which owns the output file.
    if path and not hasattr(config, "workerinput"):
        config.pluginmanager.register(SkipReport(Path(path)))
