import pytest
from pydantic import ValidationError

from shared.schemas import (
    GroundTruth,
    PipelineOutput,
    TestCase as BenchmarkTestCase,
    VerificationResult,
    validate_model,
)


def test_file_1_example() -> None:
    record = validate_model(
        BenchmarkTestCase,
        {
            "instance_id": "case_017",
            "project": "thefuck",
            "diff": "@@ -41,1 +41,1 @@\n-old\n+new",
            "changed_files": ["thefuck/rules/git_push.py"],
            "workspace": "workspaces/case_017/after",
            "python_version": "3.7",
        },
    )
    assert record.instance_id == "case_017"


def test_file_2_example() -> None:
    record = validate_model(
        GroundTruth,
        {
            "instance_id": "case_017",
            "kind": "real_bug",
            "source": "BugsInPy thefuck bug 12",
            "bug_location": {
                "file": "thefuck/rules/git_push.py",
                "lines": [41, 42],
                "function": "get_new_command",
            },
            "hidden_tests": ["tests/rules/test_git_push.py::test_get_new_command"],
            "change_size": 3,
            "failure_type": "assertion",
            "environment": "py3.7-thefuck:1",
        },
    )
    assert record.kind == "real_bug"


def test_file_3_example() -> None:
    record = validate_model(
        PipelineOutput,
        {
            "instance_id": "case_017",
            "system": "full_pipeline",
            "findings": [
                {
                    "finding_id": "case_017-f1",
                    "file": "thefuck/rules/git_push.py",
                    "line": 42,
                    "description": "Fails for an empty argument list",
                    "reasoning": "The new code indexes the second word.",
                    "test_code": "def test_empty():\n    assert True",
                    "retrieved": ["tests/rules/test_git_push.py::test_match"],
                }
            ],
            "usage": {
                "model": "qwen3.5:4b",
                "llm_calls": 4,
                "tokens_in": 6120,
                "tokens_out": 980,
                "seconds": 210,
            },
        },
    )
    assert len(record.findings) == 1


def test_file_4_example() -> None:
    record = validate_model(
        VerificationResult,
        {
            "instance_id": "case_017",
            "finding_id": "case_017-f1",
            "before_result": "passed",
            "after_result": "failed",
            "changed_code_covered": True,
            "verdict": "supported",
            "reason": "passes before, fails after, and runs line 42",
        },
    )
    assert record.verdict == "supported"


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        validate_model(
            BenchmarkTestCase,
            {
                "instance_id": "case_1",
                "project": "demo",
                "diff": "+x",
                "changed_files": ["demo.py"],
                "workspace": "workspaces/case_1/after",
                "python_version": "3.11",
                "label": "secret leakage",
            },
        )
