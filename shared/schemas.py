"""The four file formats the two parts of the project exchange (plan, section 5).

Change this file only when Ava and Mahdi both agree.
File 1: Instance        a code change to review (what the pipeline sees)
File 2: Label           the right answer (hidden from the pipeline)
File 3: SystemOutput    a system's findings for one change
File 4: Verdict         the verifier's judgement of one finding's test
"""
from __future__ import annotations

from typing import List, Literal, Optional

from pydantic import BaseModel, Field

RunResult = Literal["passed", "failed", "crashed", "broken_test", "timeout", "infra_error"]
VerdictWord = Literal["supported", "not_supported", "inconclusive"]


class Instance(BaseModel):
    instance_id: str
    project: str
    diff: str
    changed_files: List[str]
    workspace: str                      # folder with the after code, hidden tests removed
    python_version: str = "3.11"


class BugLocation(BaseModel):
    file: str
    lines: List[int]
    function: Optional[str] = None


class Label(BaseModel):
    instance_id: str
    kind: Literal["real_bug", "inserted_bug", "clean"]
    source: str
    bug_location: Optional[BugLocation] = None
    hidden_tests: List[str] = Field(default_factory=list)
    change_size: int = 0
    failure_type: Optional[str] = None
    environment: Optional[str] = None


class Finding(BaseModel):
    finding_id: str
    file: str
    line: int
    description: str
    reasoning: str = ""
    test_code: Optional[str] = None
    retrieved: List[str] = Field(default_factory=list)


class Usage(BaseModel):
    model: Optional[str] = None
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0


class SystemOutput(BaseModel):
    instance_id: str
    system: str
    findings: List[Finding] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class Verdict(BaseModel):
    instance_id: str
    finding_id: str
    before_result: RunResult
    after_result: RunResult
    changed_code_covered: Optional[bool] = None
    verdict: VerdictWord
    reason: str = ""
