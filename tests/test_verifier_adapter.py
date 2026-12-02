"""Tests for the one integration boundary between Ava and Mahdi's code."""

from experiments.run_pipeline import _verify
from shared.schemas import Instance, VerificationResult


class ModelReturningVerifier:
    def verify(self, instance_id, finding_id, test_code, check_coverage=True):
        return VerificationResult(
            instance_id=instance_id,
            finding_id=finding_id,
            before_result="passed",
            after_result="failed",
            changed_code_covered=True,
            verdict="supported",
            reason="passes before and fails after on a changed line",
        )


def test_verify_normalizes_real_verifier_model_to_dict():
    instance = Instance(
        instance_id="case_001",
        project="demo",
        diff="@@ -1 +1 @@\n-old\n+new",
        changed_files=["demo.py"],
        workspace="workspaces/case_001/after",
    )
    usage = {}

    result = _verify(
        ModelReturningVerifier(), instance, "case_001-f1", "def test_x(): assert 1", usage
    )

    assert result["verdict"] == "supported"
    assert result["changed_code_covered"] is True
    assert "verify_seconds" in usage
