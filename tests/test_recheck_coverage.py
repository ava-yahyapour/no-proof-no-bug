from experiments.recheck_coverage import recheck_record
from shared.schemas import VerificationResult


class _Verifier:
    def __init__(self) -> None:
        self.calls = []

    def verify(self, instance_id, finding_id, test_code, check_coverage=True):
        self.calls.append((instance_id, finding_id, test_code, check_coverage))
        return VerificationResult(
            instance_id=instance_id,
            finding_id=finding_id,
            before_result="passed",
            after_result="failed",
            changed_code_covered=True,
            verdict="supported",
            reason="multiline statement executed",
        )


def test_rechecks_only_saved_false_coverage_attempts() -> None:
    record = {
        "instance_id": "case",
        "tests": {
            "f1": {
                "rag": {
                    "test_code": "def test_x(): assert True",
                    "usage": {},
                    "verdict": {"changed_code_covered": False},
                },
                "no_rag": {
                    "test_code": "def test_y(): assert True",
                    "usage": {},
                    "verdict": {"changed_code_covered": True},
                },
            }
        },
    }
    verifier = _Verifier()

    updated, count = recheck_record(record, verifier)

    assert count == 1
    assert len(verifier.calls) == 1
    assert updated["tests"]["f1"]["rag"]["verdict"]["verdict"] == "supported"
    assert updated["tests"]["f1"]["no_rag"]["verdict"]["changed_code_covered"]
    assert record["tests"]["f1"]["rag"]["verdict"]["changed_code_covered"] is False
