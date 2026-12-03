from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_pipeline.llm_client import FakeLLM
from web_demo.analyzer import AdHocVerifier, DemoRequest, analyze_request, make_diff

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "web_demo"

PAYLOAD = {
    "filename": "calculator.py",
    "requirements": "percentage(1, 4) returns 25.0",
    "before_code": "def percentage(part, total):\n    return part / total * 100\n",
    "after_code": "def percentage(part, total):\n    return total / part * 100\n",
    "existing_tests": (
        "from calculator import percentage\n\n"
        "def test_percentage():\n    assert percentage(1, 4) == 25.0\n"
    ),
}


def fake_answer(_messages, meta):
    if meta["stage"] == "review":
        return {
            "findings": [
                {
                    "file": "calculator.py",
                    "line": 2,
                    "description": "The division operands are reversed.",
                    "reasoning": "The function should calculate part divided by total.",
                }
            ]
        }
    return {
        "test_code": (
            "from calculator import percentage\n\n"
            "def test_percentage():\n    assert percentage(1, 4) == 25.0\n"
        )
    }


class StubVerifier:
    def verify(self, finding_id: str, _test_code: str) -> dict:
        return {
            "finding_id": finding_id,
            "before_result": "passed",
            "after_result": "failed",
            "changed_code_covered": True,
            "verdict": "supported",
            "reason": "passes before, fails after, and covers changed code",
        }


def test_live_demo_compares_one_generation_two_decisions() -> None:
    result = analyze_request(
        PAYLOAD,
        llm=FakeLLM(fake_answer, model="fake-qwen"),
        verifier=StubVerifier(),
    )

    assert result["model"] == "fake-qwen"
    assert len(result["llm_only"]["findings"]) == 1
    assert len(result["pipeline"]["results"]) == 1
    assert len(result["pipeline"]["kept_findings"]) == 1
    assert result["pipeline"]["results"][0]["verdict"]["verdict"] == "supported"
    assert "-    return part / total * 100" in result["diff"]
    assert "+    return total / part * 100" in result["diff"]


def test_live_demo_rejects_unchanged_or_invalid_code() -> None:
    unchanged = {**PAYLOAD, "after_code": PAYLOAD["before_code"]}
    with pytest.raises(ValidationError, match="must be different"):
        DemoRequest.model_validate(unchanged)

    invalid = {**PAYLOAD, "after_code": "def broken(:\n"}
    with pytest.raises(ValidationError, match="invalid Python"):
        DemoRequest.model_validate(invalid)


def test_demo_verifier_command_is_sandboxed(tmp_path) -> None:
    request = DemoRequest.model_validate(PAYLOAD)
    verifier = AdHocVerifier(request, make_diff(request))
    command = verifier._docker_base(tmp_path)

    assert command[:3] == ["docker", "run", "--rm"]
    assert command[command.index("--network") + 1] == "none"
    assert "--read-only" in command
    assert ["--cap-drop", "ALL"] == command[
        command.index("--cap-drop") : command.index("--cap-drop") + 2
    ]


def test_demo_has_only_the_live_comparison_interface() -> None:
    index = (DEMO / "dist" / "index.html").read_text()
    script = (DEMO / "dist" / "app.js").read_text()

    assert "LLM only" in index
    assert "Execution-verified" in index
    assert "Before" in index and "After" in index
    assert "/api/analyze" in script
    assert not (DEMO / ".openai").exists()
    assert not (DEMO / "build_demo_data.py").exists()
