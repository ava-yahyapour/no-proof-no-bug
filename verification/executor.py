"""Run an untrusted generated test in a resource-limited Docker container."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, cast

from shared.schemas import GroundTruth, ResultWord, TestCase, validate_model

ROOT = Path(__file__).resolve().parents[1]
Runner = Callable[..., subprocess.CompletedProcess[str]]
Version = Literal["before", "after"]


@dataclass(frozen=True)
class ExecutionDetails:
    result: ResultWord
    returncode: int | None
    stdout: str = ""
    stderr: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)


class RegistryError(RuntimeError):
    pass


class BenchmarkRegistry:
    """Load public instances and private labels without mixing their APIs."""

    def __init__(self, root: Path = ROOT, set_name: str = "dev") -> None:
        self.root = root.resolve()
        self.instances = self._load_instances(root / "benchmark" / "instances" / f"{set_name}.jsonl")
        self.labels = self._load_labels(root / "benchmark" / "labels" / f"{set_name}.jsonl")

    @staticmethod
    def _records(path: Path) -> list[dict[str, Any]]:
        if not path.is_file():
            raise RegistryError(f"benchmark file not found: {path}")
        records: list[dict[str, Any]] = []
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError as error:
                raise RegistryError(f"invalid JSON at {path}:{line_number}") from error
        return records

    def _load_instances(self, path: Path) -> dict[str, TestCase]:
        result: dict[str, TestCase] = {}
        for raw in self._records(path):
            model = cast(TestCase, validate_model(TestCase, raw))
            if model.instance_id in result:
                raise RegistryError(f"duplicate instance id: {model.instance_id}")
            result[model.instance_id] = model
        return result

    def _load_labels(self, path: Path) -> dict[str, GroundTruth]:
        result: dict[str, GroundTruth] = {}
        for raw in self._records(path):
            model = cast(GroundTruth, validate_model(GroundTruth, raw))
            if model.instance_id in result:
                raise RegistryError(f"duplicate label id: {model.instance_id}")
            result[model.instance_id] = model
        return result

    def instance(self, instance_id: str) -> TestCase:
        try:
            return self.instances[instance_id]
        except KeyError as error:
            raise RegistryError(f"unknown instance: {instance_id}") from error

    def label(self, instance_id: str) -> GroundTruth:
        try:
            return self.labels[instance_id]
        except KeyError as error:
            raise RegistryError(f"label not found: {instance_id}") from error

    def workspace(self, instance_id: str, version: Version) -> Path:
        after = (self.root / self.instance(instance_id).workspace).resolve()
        expected_root = (self.root / "workspaces").resolve()
        if expected_root not in after.parents:
            raise RegistryError(f"workspace escapes benchmark root: {after}")
        workspace = after if version == "after" else after.parent / "before"
        if not workspace.is_dir():
            raise RegistryError(f"workspace does not exist: {workspace}")
        return workspace

    def image(self, instance_id: str) -> str:
        return self.label(instance_id).environment


class DockerExecutor:
    def __init__(
        self,
        registry: BenchmarkRegistry | None = None,
        *,
        test_timeout_seconds: int = 60,
        container_timeout_seconds: int = 90,
        memory_limit: str = "2g",
        runner: Runner = subprocess.run,
    ) -> None:
        self.registry = registry or BenchmarkRegistry()
        self.test_timeout_seconds = test_timeout_seconds
        self.container_timeout_seconds = container_timeout_seconds
        self.memory_limit = memory_limit
        self.runner = runner
        self.plugin_source = Path(__file__).with_name("review_plugin.py")

    def _prepare(self, workspace: Path, test_code: str, destination: Path) -> Path:
        work = destination / "work"
        shutil.copytree(workspace, work)
        (work / "test_review.py").write_text(test_code, encoding="utf-8")
        shutil.copy2(self.plugin_source, work / "review_plugin.py")
        os.chmod(work, 0o777)
        for path in (work / "test_review.py", work / "review_plugin.py"):
            os.chmod(path, 0o644)
        return work

    def _base_docker_command(self, image: str, work: Path) -> list[str]:
        return [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            self.memory_limit,
            "--memory-swap",
            self.memory_limit,
            "--cpus",
            "1",
            "--pids-limit",
            "256",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=256m",
            "--user",
            "1000:1000",
            "-e",
            "EVCR_RESULT_PATH=/work/review_result.json",
            "-e",
            "HOME=/tmp",
            "-e",
            "XDG_CACHE_HOME=/tmp/.cache",
            "-e",
            "PYTHONPYCACHEPREFIX=/tmp/pycache",
            "-v",
            f"{work.resolve()}:/work:rw",
            "-w",
            "/work",
            image,
        ]

    def _pytest_command(self) -> list[str]:
        return [
            "timeout",
            str(self.container_timeout_seconds),
            "python",
            "-m",
            "pytest",
            "-p",
            "review_plugin",
            "-p",
            "no:cacheprovider",
            f"--timeout={self.test_timeout_seconds}",
            "-q",
            "test_review.py",
        ]

    @staticmethod
    def _read_evidence(work: Path) -> dict[str, Any]:
        path = work / "review_result.json"
        if not path.is_file():
            return {}
        try:
            return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            return {}

    @staticmethod
    def classify(
        returncode: int,
        stdout: str,
        stderr: str,
        evidence: dict[str, Any] | None = None,
    ) -> ResultWord:
        if returncode == 0:
            return "passed"
        if returncode in {124, 143} or "Timeout" in stdout + stderr:
            return "timeout"
        if returncode in {137, 139}:
            return "infra_error"

        events = list((evidence or {}).get("events", []))
        event = events[-1] if events else {}
        exception_type = str(event.get("exception_type", ""))
        phase = str(event.get("phase", ""))
        path = str(event.get("path", ""))
        if exception_type == "AssertionError":
            return "failed"
        if phase == "collection" or path.endswith("test_review.py"):
            return "broken_test"
        if event:
            # Project code is mounted below /work.  Exceptions ending in the
            # generated test or in a library called directly by that test are
            # malformed-test evidence; exceptions ending in project code are
            # candidate behavior failures.
            return "crashed" if path.startswith("/work/") else "broken_test"

        combined = stdout + "\n" + stderr
        broken_markers = (
            "SyntaxError",
            "ModuleNotFoundError",
            "ImportError while importing test module",
            "ERROR collecting test_review.py",
            "no tests ran",
        )
        if returncode in {2, 3, 4, 5} or any(marker in combined for marker in broken_markers):
            return "broken_test"
        if "docker:" in combined.lower() or "daemon" in combined.lower():
            return "infra_error"
        return "crashed"

    def run_test_detailed(self, instance_id: str, version: Version, test_code: str) -> ExecutionDetails:
        workspace = self.registry.workspace(instance_id, version)
        image = self.registry.image(instance_id)
        with tempfile.TemporaryDirectory(prefix=f"evcr-{instance_id}-{version}-") as temp:
            work = self._prepare(workspace, test_code, Path(temp))
            command = self._base_docker_command(image, work) + self._pytest_command()
            try:
                completed = self.runner(
                    command,
                    text=True,
                    capture_output=True,
                    timeout=self.container_timeout_seconds + 30,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                return ExecutionDetails(
                    result="timeout",
                    returncode=None,
                    stdout=error.stdout or "",
                    stderr=error.stderr or "",
                )
            evidence = self._read_evidence(work)
            result = self.classify(
                completed.returncode, completed.stdout, completed.stderr, evidence
            )
            return ExecutionDetails(
                result=result,
                returncode=completed.returncode,
                stdout=completed.stdout,
                stderr=completed.stderr,
                evidence=evidence,
            )

    def run_test(self, instance_id: str, version: Version, test_code: str) -> ResultWord:
        return self.run_test_detailed(instance_id, version, test_code).result

    def run_coverage_json(self, instance_id: str, test_code: str) -> dict[str, Any]:
        workspace = self.registry.workspace(instance_id, "after")
        image = self.registry.image(instance_id)
        with tempfile.TemporaryDirectory(prefix=f"evcr-{instance_id}-coverage-") as temp:
            work = self._prepare(workspace, test_code, Path(temp))
            coverage_run = self._base_docker_command(image, work) + [
                "timeout",
                str(self.container_timeout_seconds),
                "python",
                "-m",
                "coverage",
                "run",
                "--data-file=/work/.coverage",
                "-m",
                "pytest",
                "-p",
                "review_plugin",
                "-p",
                "no:cacheprovider",
                f"--timeout={self.test_timeout_seconds}",
                "-q",
                "test_review.py",
            ]
            try:
                self.runner(
                    coverage_run,
                    text=True,
                    capture_output=True,
                    timeout=self.container_timeout_seconds + 30,
                    check=False,
                )
                export = self._base_docker_command(image, work) + [
                    "python",
                    "-m",
                    "coverage",
                    "json",
                    "--data-file=/work/.coverage",
                    "-o",
                    "/work/coverage.json",
                ]
                completed = self.runner(
                    export,
                    text=True,
                    capture_output=True,
                    timeout=45,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return {}
            output = work / "coverage.json"
            if completed.returncode != 0 or not output.is_file():
                return {}
            try:
                return cast(dict[str, Any], json.loads(output.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                return {}


_DEFAULT_EXECUTOR: DockerExecutor | None = None


def _default_executor() -> DockerExecutor:
    global _DEFAULT_EXECUTOR
    if _DEFAULT_EXECUTOR is None:
        _DEFAULT_EXECUTOR = DockerExecutor()
    return _DEFAULT_EXECUTOR


def run_test(instance_id: str, version: Version, test_code: str) -> ResultWord:
    """Public API required by the shared project plan."""

    return _default_executor().run_test(instance_id, version, test_code)
