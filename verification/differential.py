"""Differential verifier: execute before/after, validate the test, and judge evidence."""

from __future__ import annotations

import ast
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from shared.schemas import ResultWord, VerificationResult
from verification.coverage import CoverageEvidence, measure_changed_line_coverage
from verification.executor import BenchmarkRegistry, DockerExecutor, ExecutionDetails


@dataclass(frozen=True)
class TestQuality:
    valid_python: bool
    has_real_assertion: bool
    imports_project: bool
    reason: str

    @property
    def valid(self) -> bool:
        return self.valid_python and self.has_real_assertion and self.imports_project


def _project_import_roots(workspace: Path, project_name: str) -> set[str]:
    roots = {project_name.replace("-", "_")}
    search_roots = [workspace]
    if (workspace / "src").is_dir():
        search_roots.append(workspace / "src")
    for root in search_roots:
        for item in root.iterdir():
            if item.is_dir() and (item / "__init__.py").is_file():
                roots.add(item.name)
            elif item.is_file() and item.suffix == ".py" and item.stem not in {
                "setup",
                "conftest",
                "test",
            }:
                roots.add(item.stem)
    return roots


def _imported_roots(tree: ast.AST) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".", 1)[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".", 1)[0])
    return roots


def _is_real_assert(node: ast.Assert) -> bool:
    test = node.test
    return not (isinstance(test, ast.Constant) and test.value is True)


def _is_pytest_raises(node: ast.Call) -> bool:
    function = node.func
    return (
        isinstance(function, ast.Attribute)
        and function.attr == "raises"
        and isinstance(function.value, ast.Name)
        and function.value.id == "pytest"
    ) or (isinstance(function, ast.Name) and function.id == "raises")


def inspect_test_quality(test_code: str, project_roots: Iterable[str]) -> TestQuality:
    try:
        tree = ast.parse(test_code)
    except SyntaxError as error:
        return TestQuality(False, False, False, f"invalid Python: {error.msg}")
    has_assertion = any(
        (isinstance(node, ast.Assert) and _is_real_assert(node))
        or (isinstance(node, ast.Call) and _is_pytest_raises(node))
        for node in ast.walk(tree)
    )
    imports = _imported_roots(tree)
    roots = set(project_roots)
    imports_project = bool(imports & roots)
    reasons: list[str] = []
    if not has_assertion:
        reasons.append("test has no meaningful assert or pytest.raises")
    if not imports_project:
        reasons.append("test does not import the project")
    return TestQuality(True, has_assertion, imports_project, "; ".join(reasons) or "quality checks passed")


class DifferentialVerifier:
    def __init__(
        self,
        registry: BenchmarkRegistry | None = None,
        executor: DockerExecutor | None = None,
    ) -> None:
        self.registry = registry or BenchmarkRegistry()
        self.executor = executor or DockerExecutor(self.registry)

    @staticmethod
    def _has_inconclusive_execution(results: Iterable[ResultWord]) -> bool:
        return any(result in {"broken_test", "timeout", "infra_error"} for result in results)

    @staticmethod
    def _execution_summary(details: ExecutionDetails) -> str:
        events = list(details.evidence.get("events", []))
        if not events:
            return details.result
        event = events[-1]
        exception = event.get("exception_type", "unknown")
        message = " ".join(str(event.get("message", "")).split())[:240]
        return f"{details.result} ({exception}: {message})" if message else f"{details.result} ({exception})"

    def verify(
        self,
        instance_id: str,
        finding_id: str,
        test_code: str,
        check_coverage: bool = True,
    ) -> VerificationResult:
        instance = self.registry.instance(instance_id)
        workspace = self.registry.workspace(instance_id, "after")
        roots = _project_import_roots(workspace, instance.project)
        quality = inspect_test_quality(test_code, roots)

        before: ExecutionDetails = self.executor.run_test_detailed(
            instance_id, "before", test_code
        )
        after: ExecutionDetails = self.executor.run_test_detailed(
            instance_id, "after", test_code
        )

        coverage: CoverageEvidence | None = None
        if check_coverage:
            coverage = measure_changed_line_coverage(
                instance_id,
                test_code,
                instance.diff,
                executor=self.executor,
            )
        changed_code_covered = coverage.covers_changed_code if coverage else True

        if not quality.valid:
            verdict = "inconclusive"
            reason = quality.reason
        elif self._has_inconclusive_execution((before.result, after.result)):
            verdict = "inconclusive"
            reason = (
                "execution was inconclusive: "
                f"before={self._execution_summary(before)}, "
                f"after={self._execution_summary(after)}"
            )
        elif check_coverage and not changed_code_covered:
            verdict = "inconclusive"
            reason = coverage.summary if coverage else "coverage evidence unavailable"
        elif before.result == "passed" and after.result in {"failed", "crashed"}:
            verdict = "supported"
            coverage_reason = coverage.summary if coverage else "coverage check disabled"
            reason = f"passes before, {after.result} after; {coverage_reason}"
        elif after.result == "passed":
            verdict = "not_supported"
            reason = "test passes on the after code and does not expose the reported regression"
        elif before.result in {"failed", "crashed"} and after.result in {"failed", "crashed"}:
            verdict = "not_supported"
            reason = (
                "test fails on both versions, indicating a wrong oracle or incomplete input; "
                f"before={self._execution_summary(before)}; "
                f"after={self._execution_summary(after)}"
            )
        else:
            verdict = "inconclusive"
            reason = f"unclassified execution pair: before={before.result}, after={after.result}"

        return VerificationResult(
            instance_id=instance_id,
            finding_id=finding_id,
            before_result=before.result,
            after_result=after.result,
            changed_code_covered=changed_code_covered,
            verdict=verdict,
            reason=reason,
        )


_DEFAULT_VERIFIER: DifferentialVerifier | None = None


def verify(
    instance_id: str,
    finding_id: str,
    test_code: str,
    check_coverage: bool = True,
) -> VerificationResult:
    """Public API used by Ava's pipeline and the later agent."""

    global _DEFAULT_VERIFIER
    if _DEFAULT_VERIFIER is None:
        _DEFAULT_VERIFIER = DifferentialVerifier()
    return _DEFAULT_VERIFIER.verify(instance_id, finding_id, test_code, check_coverage)
