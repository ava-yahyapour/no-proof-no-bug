"""Validated schemas shared by the review pipeline and verifier.

The project plan names the four exchanged files ``Instance``, ``Label``,
``SystemOutput``, and ``Verdict``. Mahdi's implementation originally used
the equivalent names ``TestCase``, ``GroundTruth``, ``PipelineOutput``, and
``VerificationResult``. The aliases at the bottom keep both implementations
on one canonical schema instead of maintaining two subtly different copies.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class StrictModel(BaseModel):
    """Base class for JSONL records exchanged between project components."""

    model_config = ConfigDict(extra="forbid")

    def as_dict(self) -> Dict[str, Any]:
        """Return a JSON-ready dictionary (Mahdi verifier compatibility)."""

        return self.model_dump()


RunResult = Literal[
    "passed",
    "failed",
    "crashed",
    "broken_test",
    "timeout",
    "infra_error",
]
ResultWord = RunResult
VerdictWord = Literal["supported", "not_supported", "inconclusive"]


class Instance(StrictModel):
    """File 1: public benchmark input visible to the review pipeline."""

    instance_id: str = Field(min_length=1)
    project: str = Field(min_length=1)
    diff: str = Field(min_length=1)
    changed_files: List[str] = Field(min_length=1)
    workspace: str = Field(min_length=1)
    python_version: str = Field(default="3.11", min_length=1)

    @field_validator("changed_files")
    @classmethod
    def changed_files_are_relative(cls, values: List[str]) -> List[str]:
        if any(value.startswith("/") or ".." in value.split("/") for value in values):
            raise ValueError("changed_files must contain safe relative paths")
        return values


class BugLocation(StrictModel):
    file: str = Field(min_length=1)
    lines: List[int] = Field(default_factory=list)
    function: Optional[str] = None

    @field_validator("lines")
    @classmethod
    def line_numbers_are_positive(cls, values: List[int]) -> List[int]:
        if any(value < 1 for value in values):
            raise ValueError("line numbers must be positive")
        return values


class Label(StrictModel):
    """File 2: private ground truth; never pass this to the reviewer."""

    instance_id: str = Field(min_length=1)
    kind: Literal["real_bug", "inserted_bug", "clean"]
    source: str = Field(min_length=1)
    bug_location: Optional[BugLocation] = None
    hidden_tests: List[str] = Field(default_factory=list)
    change_size: int = Field(default=0, ge=0)
    failure_type: Optional[Literal["assertion", "exception", "none"]] = None
    environment: str = Field(min_length=1)

    @model_validator(mode="after")
    def bugs_require_a_location(self) -> "Label":
        if self.kind != "clean" and self.bug_location is None:
            raise ValueError("bug cases require bug_location")
        return self


class Finding(StrictModel):
    finding_id: str = Field(min_length=1)
    file: str = Field(min_length=1)
    line: int = Field(ge=1)
    description: str = Field(min_length=1)
    reasoning: str = ""
    test_code: Optional[str] = None
    retrieved: List[str] = Field(default_factory=list)


class Usage(StrictModel):
    model: Optional[str] = None
    llm_calls: int = Field(default=0, ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    seconds: float = Field(default=0.0, ge=0)


class SystemOutput(StrictModel):
    """File 3: findings and generated tests sent from Ava to Mahdi."""

    instance_id: str = Field(min_length=1)
    system: str = Field(min_length=1)
    findings: List[Finding] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


class Verdict(StrictModel):
    """File 4: execution evidence returned by Mahdi's verifier."""

    instance_id: str = Field(min_length=1)
    finding_id: str = Field(min_length=1)
    before_result: RunResult
    after_result: RunResult
    changed_code_covered: bool
    verdict: VerdictWord
    reason: str = Field(min_length=1)


# Compatibility names used by Mahdi's benchmark and verifier modules.
TestCase = Instance
GroundTruth = Label
PipelineOutput = SystemOutput
VerificationResult = Verdict

SchemaT = TypeVar("SchemaT", bound=StrictModel)


def validate_model(model: type[SchemaT], value: Dict[str, Any]) -> SchemaT:
    """Validate a decoded JSON object against one of the shared schemas."""

    return model.model_validate(value)
