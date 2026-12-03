"""Run a pasted Python change through LLM-only and verified review."""

from __future__ import annotations

import ast
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

import requests
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from llm_pipeline.config import load_config
from llm_pipeline.diff_utils import changed_functions, changed_lines
from llm_pipeline.llm_client import LLMClient
from llm_pipeline.rag import RagIndex
from llm_pipeline.reviewer import review
from llm_pipeline.test_generator import generate_test
from shared.schemas import Instance
from verification.differential import inspect_test_quality
from verification.executor import DockerExecutor

ROOT = Path(__file__).resolve().parent.parent
DEMO_IMAGE = "no-proof-no-bug-demo:py3.11"
MAX_CODE_SIZE = 100_000
SAFE_FILENAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.py$")


class DemoRequest(BaseModel):
    """The deliberately small input surface used by the live demo."""

    model_config = ConfigDict(extra="forbid")

    filename: str = "calculator.py"
    requirements: str = Field(default="", max_length=10_000)
    existing_tests: str = Field(default="", max_length=MAX_CODE_SIZE)
    before_code: str = Field(min_length=1, max_length=MAX_CODE_SIZE)
    after_code: str = Field(min_length=1, max_length=MAX_CODE_SIZE)

    @field_validator("filename")
    @classmethod
    def safe_python_filename(cls, value: str) -> str:
        value = value.strip()
        if not SAFE_FILENAME.fullmatch(value):
            raise ValueError("use one Python filename such as calculator.py")
        return value

    @field_validator("before_code", "after_code")
    @classmethod
    def valid_python(cls, value: str) -> str:
        try:
            ast.parse(value)
        except SyntaxError as error:
            raise ValueError(
                f"invalid Python on line {error.lineno}: {error.msg}"
            ) from error
        return value.rstrip() + "\n"

    @field_validator("existing_tests")
    @classmethod
    def valid_optional_tests(cls, value: str) -> str:
        if value.strip():
            try:
                ast.parse(value)
            except SyntaxError as error:
                raise ValueError(
                    f"invalid optional tests on line {error.lineno}: {error.msg}"
                ) from error
        return value.rstrip() + "\n" if value.strip() else ""

    @model_validator(mode="after")
    def code_must_change(self) -> DemoRequest:
        if self.before_code == self.after_code:
            raise ValueError("before and after code must be different")
        return self


def make_diff(request: DemoRequest) -> str:
    lines = difflib.unified_diff(
        request.before_code.splitlines(),
        request.after_code.splitlines(),
        fromfile=f"a/{request.filename}",
        tofile=f"b/{request.filename}",
        lineterm="",
    )
    return "\n".join(lines) + "\n"


def _usage_total(*items: dict[str, Any]) -> dict[str, Any]:
    total: dict[str, Any] = {
        "llm_calls": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "seconds": 0.0,
    }
    for item in items:
        for key in ("llm_calls", "tokens_in", "tokens_out"):
            total[key] += item.get(key, 0)
        total["seconds"] += item.get("seconds", 0.0)
    total["seconds"] = round(total["seconds"], 2)
    return total


def _unavailable_verdict(reason: str) -> dict[str, Any]:
    return {
        "before_result": "broken_test",
        "after_result": "broken_test",
        "changed_code_covered": False,
        "verdict": "inconclusive",
        "reason": reason,
    }


class AdHocVerifier:
    """Apply the project's before/after/coverage rule to a pasted module."""

    def __init__(self, request: DemoRequest, diff: str, image: str = DEMO_IMAGE):
        self.request = request
        self.diff = diff
        self.image = image
        self.plugin = ROOT / "verification" / "review_plugin.py"

    @staticmethod
    def image_available(image: str = DEMO_IMAGE) -> bool:
        try:
            result = subprocess.run(
                ["docker", "image", "inspect", image],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return False
        return result.returncode == 0

    def _docker_base(self, work: Path) -> list[str]:
        return [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "512m",
            "--memory-swap",
            "512m",
            "--cpus",
            "1",
            "--pids-limit",
            "128",
            "--read-only",
            "--security-opt",
            "no-new-privileges",
            "--cap-drop",
            "ALL",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,size=128m",
            "--user",
            "1000:1000",
            "-e",
            "EVCR_RESULT_PATH=/work/review_result.json",
            "-e",
            "HOME=/tmp",
            "-e",
            "PYTHONPYCACHEPREFIX=/tmp/pycache",
            "-v",
            f"{work.resolve()}:/work:rw",
            "-w",
            "/work",
            self.image,
        ]

    @staticmethod
    def _evidence(work: Path) -> dict[str, Any]:
        path = work / "review_result.json"
        if not path.is_file():
            return {}
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _run(self, source: str, test_code: str, *, coverage: bool) -> dict[str, Any]:
        with tempfile.TemporaryDirectory(prefix="npnb-demo-run-") as temp:
            work = Path(temp) / "work"
            work.mkdir()
            (work / self.request.filename).write_text(source, encoding="utf-8")
            (work / "test_review.py").write_text(test_code, encoding="utf-8")
            shutil.copy2(self.plugin, work / "review_plugin.py")
            os.chmod(work, 0o777)
            for path in work.iterdir():
                os.chmod(path, 0o666)

            pytest = [
                "python",
                "-m",
                "pytest",
                "-p",
                "review_plugin",
                "-p",
                "no:cacheprovider",
                "--timeout=20",
                "-q",
                "test_review.py",
            ]
            command = self._docker_base(work)
            if coverage:
                command += [
                    "python",
                    "-m",
                    "coverage",
                    "run",
                    "--data-file=/work/.coverage",
                    "-m",
                    *pytest[2:],
                ]
            else:
                command += pytest

            try:
                completed = subprocess.run(
                    command,
                    capture_output=True,
                    text=True,
                    timeout=45,
                    check=False,
                )
            except FileNotFoundError as error:
                raise RuntimeError(
                    "Docker is not installed or is not on PATH"
                ) from error
            except subprocess.TimeoutExpired:
                return {"result": "timeout", "evidence": {}, "covered_lines": []}

            evidence = self._evidence(work)
            result = DockerExecutor.classify(
                completed.returncode,
                completed.stdout,
                completed.stderr,
                evidence,
            )
            covered_lines: list[int] = []
            if coverage and (work / ".coverage").exists():
                export = self._docker_base(work) + [
                    "python",
                    "-m",
                    "coverage",
                    "json",
                    "--data-file=/work/.coverage",
                    "-o",
                    "/work/coverage.json",
                ]
                subprocess.run(
                    export,
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                )
                coverage_path = work / "coverage.json"
                if coverage_path.is_file():
                    report = json.loads(coverage_path.read_text(encoding="utf-8"))
                    for path, data in report.get("files", {}).items():
                        if Path(path).name == self.request.filename:
                            covered_lines.extend(data.get("executed_lines", []))
            return {
                "result": result,
                "evidence": evidence,
                "covered_lines": sorted(set(covered_lines)),
            }

    def verify(self, finding_id: str, test_code: str) -> dict[str, Any]:
        quality = inspect_test_quality(test_code, {Path(self.request.filename).stem})
        before = self._run(self.request.before_code, test_code, coverage=False)
        after = self._run(self.request.after_code, test_code, coverage=True)
        changed = changed_lines(self.diff).get(self.request.filename, [])
        covered = bool(set(changed) & set(after["covered_lines"]))

        before_result = before["result"]
        after_result = after["result"]
        unclear = {"broken_test", "timeout", "infra_error"}
        if not quality.valid:
            verdict, reason = "inconclusive", quality.reason
        elif before_result in unclear or after_result in unclear:
            verdict = "inconclusive"
            reason = (
                "execution was inconclusive: "
                f"before={before_result}, after={after_result}"
            )
        elif not covered:
            verdict = "inconclusive"
            reason = "the generated test did not execute a changed line"
        elif before_result == "passed" and after_result in {"failed", "crashed"}:
            verdict = "supported"
            reason = f"passes before, {after_result} after, and covers changed code"
        elif after_result == "passed":
            verdict = "not_supported"
            reason = "the test passes after the change, so the claim is not reproduced"
        elif before_result in {"failed", "crashed"}:
            verdict = "not_supported"
            reason = "the test fails before the change too, indicating a wrong oracle"
        else:
            verdict = "inconclusive"
            reason = f"unclassified execution pair: {before_result}/{after_result}"

        return {
            "finding_id": finding_id,
            "before_result": before_result,
            "after_result": after_result,
            "changed_code_covered": covered,
            "verdict": verdict,
            "reason": reason,
        }


def analyze_request(
    raw: dict[str, Any],
    *,
    llm: Any | None = None,
    verifier: Any | None = None,
) -> dict[str, Any]:
    """Analyze one submitted change; injectable dependencies keep tests offline."""

    request = DemoRequest.model_validate(raw)
    diff = make_diff(request)
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="npnb-demo-source-") as temp:
        workspace = Path(temp)
        (workspace / request.filename).write_text(request.after_code, encoding="utf-8")
        if request.requirements.strip():
            (workspace / "README.md").write_text(
                request.requirements.strip() + "\n", encoding="utf-8"
            )
        if request.existing_tests:
            (workspace / "test_existing.py").write_text(
                request.existing_tests, encoding="utf-8"
            )

        instance = Instance(
            instance_id="live_demo",
            project=Path(request.filename).stem,
            diff=diff,
            changed_files=[request.filename],
            workspace=str(workspace),
            python_version="3.11",
        )
        cfg = load_config()
        cfg.update(
            {
                "results_dir": str(ROOT / "results" / "web_demo_live"),
                "max_findings": 3,
                "retry_failed_tests": 0,
            }
        )
        model = llm or LLMClient(cfg)
        findings, review_usage = review(instance, model, cfg)
        functions = changed_functions(workspace, diff, cfg["context_lines"])
        rag = RagIndex(workspace)
        checker = verifier or AdHocVerifier(request, diff)

        pipeline_results = []
        test_usages = []
        for finding in findings:
            test_code, retrieved, _messages, usage = generate_test(
                instance, finding, functions, model, rag, cfg
            )
            test_usages.append(usage)
            if test_code:
                verdict = checker.verify(finding.finding_id, test_code)
            else:
                verdict = _unavailable_verdict(
                    "the model did not produce valid pytest code"
                )
            pipeline_results.append(
                {
                    "finding": finding.model_dump(),
                    "test_code": test_code or "",
                    "retrieved": retrieved,
                    "verdict": verdict,
                    "kept": verdict["verdict"] == "supported",
                    "test_usage": usage,
                }
            )

    kept = [item["finding"] for item in pipeline_results if item["kept"]]
    total_usage = _usage_total(review_usage, *test_usages)
    return {
        "model": getattr(model, "model", cfg["model"]),
        "diff": diff,
        "elapsed_seconds": round(time.perf_counter() - started, 2),
        "llm_only": {
            "findings": [finding.model_dump() for finding in findings],
            "usage": review_usage,
        },
        "pipeline": {
            "results": pipeline_results,
            "kept_findings": kept,
            "usage": total_usage,
        },
    }


def environment_status() -> dict[str, Any]:
    cfg = load_config()
    ollama_url = cfg["model_url"].rstrip("/")
    ollama_ok = False
    try:
        response = requests.get(f"{ollama_url}/api/tags", timeout=1.5)
        ollama_ok = response.ok
    except requests.RequestException:
        pass
    return {
        "ollama": ollama_ok,
        "docker_image": AdHocVerifier.image_available(),
        "model": cfg["model"],
        "image": DEMO_IMAGE,
    }
