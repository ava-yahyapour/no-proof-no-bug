"""Small pytest plugin that records machine-readable failure evidence."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import pytest


EVENTS: list[dict[str, Any]] = []


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]):
    outcome = yield
    report = outcome.get_result()
    if not report.failed:
        return
    event: dict[str, Any] = {
        "nodeid": report.nodeid,
        "phase": report.when,
        "exception_type": "unknown",
        "exception_module": "",
        "message": str(report.longrepr),
        "path": "",
    }
    if call.excinfo is not None:
        event["exception_type"] = call.excinfo.type.__name__
        event["exception_module"] = call.excinfo.type.__module__
        event["message"] = str(call.excinfo.value)
        traceback = call.excinfo.traceback
        if traceback:
            event["path"] = str(traceback[-1].path)
    EVENTS.append(event)


def pytest_collectreport(report: pytest.CollectReport) -> None:
    if report.failed:
        EVENTS.append(
            {
                "nodeid": report.nodeid,
                "phase": "collection",
                "exception_type": "CollectionError",
                "exception_module": "pytest",
                "message": str(report.longrepr),
                "path": str(getattr(report, "fspath", "")),
            }
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    output = Path(os.environ.get("EVCR_RESULT_PATH", "/work/review_result.json"))
    output.write_text(
        json.dumps({"exitstatus": int(exitstatus), "events": EVENTS}, indent=2),
        encoding="utf-8",
    )
