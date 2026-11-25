"""A3 "done" check: hand-written proof tests get the right verdicts."""
import pytest

from llm_pipeline.config import load_config
from llm_pipeline.fake_verify import FakeVerifier
from tests.fixtures.build_toy_cases import build

# One hand-written proof test per buggy practice change.
PROOFS = {
    "case_001": "from toykit.paging import paginate\n\n"
                "def test_first_page_starts_at_zero():\n"
                "    assert paginate(list(range(30)), 1, 10) == list(range(10))\n",
    "case_003": "from toykit.mathx import is_between\n\n"
                "def test_low_end_included():\n"
                "    assert is_between(1, 1, 5)\n",
    "case_005": "from toykit.mathx import ratio\n\n"
                "def test_ratio_quarter():\n"
                "    assert ratio(1, 4) == 0.25\n",
    "case_006": "from toykit.text import initials\n\n"
                "def test_initials_none():\n"
                "    assert initials(None) == ''\n",
}


@pytest.fixture(scope="module")
def verifier():
    build()
    return FakeVerifier(load_config())


@pytest.mark.parametrize("case", sorted(PROOFS))
def test_hand_written_proof_is_supported(verifier, case):
    v = verifier.verify(case, f"{case}-f1", PROOFS[case])
    assert v["verdict"] == "supported", v


def test_case_006_crash_is_reported_as_crashed(verifier):
    assert verifier.run_test("case_006", "after", PROOFS["case_006"]) == "crashed"


def test_clean_change_does_not_support_a_proof(verifier):
    # A test of total_pages passes before and after a clean rename.
    code = ("from toykit.paging import total_pages\n\n"
            "def test_round_up():\n    assert total_pages(25, 10) == 3\n")
    assert verifier.verify("case_002", "case_002-f1", code)["verdict"] == "not_supported"


def test_wrong_expected_value_is_not_supported(verifier):
    code = ("from toykit.mathx import ratio\n\n"
            "def test_wrong():\n    assert ratio(1, 4) == 4\n")
    v = verifier.verify("case_005", "f", code)
    assert (v["before_result"], v["verdict"]) == ("failed", "not_supported")


def test_broken_and_trivial_tests_are_inconclusive(verifier):
    broken = "from toykit.paging import no_such_function\n\ndef test_x():\n    assert no_such_function()\n"
    trivial = "from toykit.paging import paginate\n\ndef test_x():\n    assert True\n"
    assert verifier.verify("case_001", "f", broken)["verdict"] == "inconclusive"
    assert verifier.verify("case_001", "f", trivial)["verdict"] == "inconclusive"


def test_coverage_sees_when_changed_line_is_not_run(verifier):
    # page=0 raises ValueError before reaching the changed line.
    code = ("import pytest\nfrom toykit.paging import paginate\n\n"
            "def test_page_zero():\n    with pytest.raises(ValueError):\n"
            "        paginate([1, 2], 0)\n")
    v = verifier.verify("case_001", "f", code)
    assert v["verdict"] == "not_supported"
    assert v["changed_code_covered"] is False
