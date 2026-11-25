"""A simple stand-in for Mahdi's verifier (task A3). PRACTICE ONLY.

It has the same two functions as the real one (plan, section 5):
  run_test(instance_id, version, test_code)   -> a result word
  verify(instance_id, finding_id, test_code, check_coverage=True) -> File 4 dict

Unlike the real verifier it has NO safety: no container, no network block.
It only copies the code to a temporary folder and runs pytest with a time
limit. Use it on the practice project, never on code you don't trust.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Dict, Optional, Tuple

from shared.schemas import Instance, Verdict

from .config import resolve
from .diff_utils import changed_lines, top_level_packages

TEST_FILE = "test_review.py"
LAST_FRAME = re.compile(r"^(?P<path>[^\s:]+\.py):(?P<line>\d+): (?P<exc>[\w.]+)\s*$")


class FakeVerifier:
    def __init__(self, cfg: dict):
        self.cases_root = resolve(cfg["cases_root"])
        self.timeout = cfg.get("test_timeout_seconds", 60)
        self.instances: Dict[str, Instance] = {}
        for line in resolve(cfg["instances"]).read_text().splitlines():
            if line.strip():
                inst = Instance.model_validate_json(line)
                self.instances[inst.instance_id] = inst

    # ---- the two public functions ----------------------------------------
    def run_test(self, instance_id: str, version: str, test_code: str) -> str:
        result, _, _ = self._run(instance_id, version, test_code, coverage=False)
        return result

    def verify(self, instance_id: str, finding_id: str, test_code: str,
               check_coverage: bool = True) -> dict:
        before, before_detail, _ = self._run(instance_id, "before", test_code, coverage=False)
        after, after_detail, covered = self._run(instance_id, "after", test_code, coverage=True)
        inst = self.instances[instance_id]
        changed = changed_lines(inst.diff)
        is_covered = any(ln in covered.get(f, set()) for f, lines in changed.items() for ln in lines)
        quality_problem = test_quality_problem(test_code, resolve(inst.workspace))

        verdict, reason = decide(before, after, is_covered, quality_problem, check_coverage)
        reason = f"{reason} (before: {before_detail}; after: {after_detail})"
        return Verdict(instance_id=instance_id, finding_id=finding_id, before_result=before,
                       after_result=after, changed_code_covered=is_covered,
                       verdict=verdict, reason=reason).model_dump()

    # ---- running pytest -----------------------------------------------------
    def _run(self, instance_id: str, version: str, test_code: str,
             coverage: bool) -> Tuple[str, str, Dict[str, set]]:
        source = self.cases_root / instance_id / version
        if not source.exists():
            return "infra_error", f"missing folder {source}", {}
        tmp = Path(tempfile.mkdtemp(prefix="review_"))
        try:
            code = tmp / "code"
            shutil.copytree(source, code)
            (code / TEST_FILE).write_text(test_code)
            junit = tmp / "junit.xml"
            pytest_args = ["-m", "pytest", "-q", "-p", "no:cacheprovider", TEST_FILE,
                           f"--junitxml={junit}", "--rootdir", str(code)]
            if coverage:
                files = ",".join(str(code / f) for f in self.instances[instance_id].changed_files)
                cmd = [sys.executable, "-m", "coverage", "run", f"--data-file={tmp / '.cov'}",
                       f"--include={files}"] + pytest_args
            else:
                cmd = [sys.executable] + pytest_args
            env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONPATH=str(code))
            try:
                subprocess.run(cmd, cwd=code, env=env, capture_output=True, text=True,
                               timeout=self.timeout)
            except subprocess.TimeoutExpired:
                return "timeout", f"stopped after {self.timeout} s", {}
            result, detail = classify_junit(junit)
            covered = read_coverage(tmp, code) if coverage and result != "infra_error" else {}
            return result, detail, covered
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


# ---- helpers (also useful for Mahdi's real verifier) -------------------------
def classify_junit(junit: Path) -> Tuple[str, str]:
    """Turn pytest's JUnit XML report into one result word and a short detail."""
    if not junit.exists():
        return "infra_error", "pytest produced no report"
    root = ET.parse(junit).getroot()
    cases = root.findall(".//testcase")
    if not cases:
        return "broken_test", "no test found in the file"
    words = []
    detail = "all tests passed"
    for case in cases:
        err, fail = case.find("error"), case.find("failure")
        if err is not None:
            words.append("broken_test")
            detail = "error while collecting or setting up the test"
            continue
        if fail is None:
            words.append("passed")
            continue
        text = (fail.text or "").strip().splitlines()
        m = LAST_FRAME.match(text[-1].strip()) if text else None
        exc = m.group("exc").split(".")[-1] if m else "unknown"
        in_test = bool(m) and Path(m.group("path")).name == TEST_FILE
        if exc in ("AssertionError", "Failed") and in_test:
            words.append("failed")
            detail = "assertion failed"
        elif in_test:
            words.append("broken_test")
            detail = f"{exc} inside the test itself"
        else:
            words.append("crashed")
            detail = f"{exc} raised in project code"
    for word in ("broken_test", "crashed", "failed"):
        if word in words:
            return word, detail
    return "passed", detail


def read_coverage(tmp: Path, code: Path) -> Dict[str, set]:
    """Lines each project file executed, keyed by path relative to the code folder."""
    out_json = tmp / "cov.json"
    subprocess.run([sys.executable, "-m", "coverage", "json", f"--data-file={tmp / '.cov'}",
                    "-o", str(out_json)], cwd=code, capture_output=True, text=True)
    if not out_json.exists():
        return {}
    data = json.loads(out_json.read_text())
    result = {}
    for path, info in data.get("files", {}).items():
        p = Path(path)
        rel = p.relative_to(code) if p.is_absolute() and code in p.parents else p
        result[str(rel)] = set(info.get("executed_lines", []))
    return result


def test_quality_problem(test_code: str, workspace: Path) -> Optional[str]:
    """None if the test looks meaningful, otherwise a short reason."""
    try:
        tree = ast.parse(test_code)
    except SyntaxError as e:
        return f"not valid Python ({e.msg})"
    has_check = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and not isinstance(node.test, ast.Constant):
            has_check = True
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") == "raises":
            has_check = True
    if not has_check:
        return "no real assert or pytest.raises"
    packages = set(top_level_packages(workspace))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module.split(".")[0])
    if packages and not imported & packages:
        return "does not import the project's code"
    return None


def decide(before: str, after: str, covered: bool, quality_problem: Optional[str],
           check_coverage: bool) -> Tuple[str, str]:
    """The verdict rules from the plan (section 5)."""
    unclear = {"broken_test", "timeout", "infra_error"}
    if before in unclear or after in unclear:
        return "inconclusive", "the test could not run cleanly"
    if quality_problem:
        return "inconclusive", quality_problem
    if before == "passed" and after in ("failed", "crashed"):
        if check_coverage and not covered:
            return "inconclusive", "the test never runs the changed lines"
        return "supported", "passes before, fails after"
    if after == "passed":
        return "not_supported", "the test passes on the after code, so it shows no problem"
    return "not_supported", "the test fails before the change too, so its expected value is wrong"


def get_verifier(cfg: dict):
    """The verifier named in the settings: 'fake' (this file) or 'real' (Mahdi's)."""
    if cfg.get("verifier", "fake") == "fake":
        return FakeVerifier(cfg)
    from verification import differential  # Mahdi's module, same two functions
    return differential
