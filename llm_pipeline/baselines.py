"""Systems 1 and 2: ruff and pylint, standard checkers with no AI (task A4).

We run them on the changed files of the AFTER code, look only for likely
errors (not style), and keep messages on lines the change touched.
"""
from __future__ import annotations

import json
import subprocess
import sys
from typing import List

from shared.schemas import Finding, Instance

from .config import resolve
from .diff_utils import changed_lines


def run_ruff(inst: Instance) -> List[Finding]:
    """ruff --select F,B,E9: F = likely errors, B = common bug patterns, E9 = syntax errors."""
    workspace = resolve(inst.workspace)
    files = [f for f in inst.changed_files if f.endswith(".py") and (workspace / f).exists()]
    if not files:
        return []
    proc = subprocess.run([sys.executable, "-m", "ruff", "check", "--select", "F,B,E9",
                           "--output-format", "json", "--no-cache", *files],
                          cwd=workspace, capture_output=True, text=True)
    messages = json.loads(proc.stdout or "[]")
    raw = [(m["filename"], m["location"]["row"], f"{m['code']}: {m['message']}") for m in messages]
    return _keep_changed(inst, raw, "ruff")


def run_pylint(inst: Instance) -> List[Finding]:
    """pylint with style (C) and refactoring (R) messages turned off."""
    workspace = resolve(inst.workspace)
    files = [f for f in inst.changed_files if f.endswith(".py") and (workspace / f).exists()]
    if not files:
        return []
    proc = subprocess.run([sys.executable, "-m", "pylint", "--disable=C,R",
                           "--output-format=json", "--score=n", *files],
                          cwd=workspace, capture_output=True, text=True)
    try:
        messages = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        messages = []
    raw = [(m["path"], m["line"], f"{m['symbol']}: {m['message']}") for m in messages]
    return _keep_changed(inst, raw, "pylint")


def _keep_changed(inst: Instance, raw: list, tool: str) -> List[Finding]:
    changed = changed_lines(inst.diff)
    workspace = str(resolve(inst.workspace)) + "/"
    findings = []
    for path, line, message in raw:
        rel = path.replace(workspace, "")
        if line in changed.get(rel, []):
            findings.append(Finding(finding_id=f"{inst.instance_id}-{tool}{len(findings) + 1}",
                                    file=rel, line=line, description=message))
    return findings
