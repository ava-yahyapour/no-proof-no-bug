from pathlib import Path

import pytest

from shared.schemas import TestCase as BenchmarkCase
from verification.differential import DifferentialVerifier, inspect_test_quality
from verification.executor import ExecutionDetails

TEST_CODE = """from demo.core import value

def test_value():
    assert value(1) == 1
"""


class FakeRegistry:
    def __init__(self, root: Path) -> None:
        self.root = root
        package = root / "workspaces" / "case_1" / "after" / "demo"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        before = root / "workspaces" / "case_1" / "before" / "demo"
        before.mkdir(parents=True)
        (before / "__init__.py").write_text("", encoding="utf-8")
        self.case = BenchmarkCase(
            instance_id="case_1",
            project="demo",
            diff="""diff --git a/demo/core.py b/demo/core.py
--- a/demo/core.py
+++ b/demo/core.py
@@ -1 +1 @@
-return 1
+return 2
""",
            changed_files=["demo/core.py"],
            workspace="workspaces/case_1/after",
            python_version="3.11",
        )

    def instance(self, instance_id: str):
        assert instance_id == "case_1"
        return self.case

    def workspace(self, instance_id: str, version: str) -> Path:
        return self.root / "workspaces" / instance_id / version


class FakeExecutor:
    def __init__(self, registry: FakeRegistry, before: str, after: str, covered: bool = True):
        self.registry = registry
        self.results = {"before": before, "after": after}
        self.covered = covered

    def run_test_detailed(self, instance_id: str, version: str, test_code: str):
        return ExecutionDetails(result=self.results[version], returncode=0)

    def run_coverage_json(self, instance_id: str, test_code: str):
        lines = [1] if self.covered else []
        return {"files": {"/work/demo/core.py": {"executed_lines": lines}}}


def make_verifier(tmp_path: Path, before: str, after: str, covered: bool = True):
    registry = FakeRegistry(tmp_path)
    executor = FakeExecutor(registry, before, after, covered)
    return DifferentialVerifier(registry=registry, executor=executor)  # type: ignore[arg-type]


def test_supported_verdict(tmp_path: Path) -> None:
    result = make_verifier(tmp_path, "passed", "failed").verify(
        "case_1", "case_1-f1", TEST_CODE
    )
    assert result.verdict == "supported"
    assert result.changed_code_covered


@pytest.mark.parametrize(
    ("before", "after"), [("passed", "passed"), ("failed", "failed")]
)
def test_not_supported_verdicts(tmp_path: Path, before: str, after: str) -> None:
    result = make_verifier(tmp_path, before, after).verify(
        "case_1", "case_1-f1", TEST_CODE
    )
    assert result.verdict == "not_supported"


@pytest.mark.parametrize(
    ("before", "after"), [("passed", "broken_test"), ("timeout", "failed")]
)
def test_inconclusive_execution(tmp_path: Path, before: str, after: str) -> None:
    result = make_verifier(tmp_path, before, after).verify(
        "case_1", "case_1-f1", TEST_CODE
    )
    assert result.verdict == "inconclusive"


def test_inconclusive_without_changed_line_coverage(tmp_path: Path) -> None:
    result = make_verifier(tmp_path, "passed", "failed", covered=False).verify(
        "case_1", "case_1-f1", TEST_CODE
    )
    assert result.verdict == "inconclusive"


def test_inconclusive_without_real_assert(tmp_path: Path) -> None:
    code = "from demo.core import value\n\ndef test_value():\n    assert True\n"
    result = make_verifier(tmp_path, "passed", "failed").verify(
        "case_1", "case_1-f1", code
    )
    assert result.verdict == "inconclusive"


def test_quality_requires_project_import() -> None:
    quality = inspect_test_quality("def test_x():\n    assert 1 == 1\n", {"demo"})
    assert not quality.valid
    assert "import" in quality.reason


def test_execution_summary_includes_machine_readable_failure() -> None:
    details = ExecutionDetails(
        result="crashed",
        returncode=1,
        evidence={
            "events": [
                {
                    "exception_type": "IndexError",
                    "message": "list index out of range",
                    "path": "/work/demo/core.py",
                }
            ]
        },
    )

    assert DifferentialVerifier._execution_summary(details) == (
        "crashed (IndexError: list index out of range)"
    )
