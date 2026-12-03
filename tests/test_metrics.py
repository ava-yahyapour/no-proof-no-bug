import pytest

from shared.schemas import Finding, Label, SystemOutput, Usage
from verification.metrics import (
    aggregate,
    bootstrap_intervals,
    error_categories,
    paired_differences,
    score_cases,
)


def _labels():
    return {
        "bug": Label(
            instance_id="bug",
            kind="real_bug",
            source="fixture",
            bug_location={"file": "pkg/core.py", "lines": [10]},
            hidden_tests=["tests/test_core.py"],
            change_size=1,
            failure_type="assertion",
            environment="fixture:latest",
        ),
        "clean": Label(
            instance_id="clean",
            kind="clean",
            source="fixture",
            bug_location=None,
            hidden_tests=[],
            change_size=1,
            failure_type=None,
            environment="fixture:latest",
        ),
    }


def _finding(finding_id="f1", line=10, test_code="def test_x(): assert True"):
    return Finding(
        finding_id=finding_id,
        file="pkg/core.py",
        line=line,
        description="wrong result",
        reasoning="changed expression",
        test_code=test_code,
    )


def test_perfect_and_silent_systems_have_expected_scores() -> None:
    perfect = [
        SystemOutput(
            instance_id="bug",
            system="perfect",
            findings=[_finding()],
            usage=Usage(model="fake", llm_calls=1, tokens_in=10, tokens_out=5, seconds=2),
        ),
        SystemOutput(instance_id="clean", system="perfect"),
    ]
    perfect_metrics = aggregate(score_cases(_labels(), perfect, system="perfect"))
    silent_metrics = aggregate(score_cases(_labels(), [], system="silent"))

    assert perfect_metrics["precision"] == perfect_metrics["recall"] == 1
    assert perfect_metrics["false_positive_rate"] == 0
    assert perfect_metrics["seconds_per_case"] == 1
    assert perfect_metrics["tokens_per_case"] == 7.5
    assert silent_metrics["recall"] == 0
    assert silent_metrics["findings"] == 0


def test_duplicate_correct_findings_count_once_without_false_positive() -> None:
    output = SystemOutput(
        instance_id="bug",
        system="duplicate",
        findings=[_finding("f1", 10), _finding("f2", 12)],
    )
    metrics = aggregate(score_cases(_labels(), [output], system="duplicate"))

    assert metrics["true_positives"] == 1
    assert metrics["false_positives"] == 0
    assert metrics["precision"] == 1


def test_wrong_and_clean_findings_are_false_positives() -> None:
    outputs = [
        SystemOutput(instance_id="bug", system="noisy", findings=[_finding(line=30)]),
        SystemOutput(instance_id="clean", system="noisy", findings=[_finding()]),
    ]
    metrics = aggregate(score_cases(_labels(), outputs, system="noisy"))

    assert metrics["true_positives"] == 0
    assert metrics["false_positives"] == 2
    assert metrics["false_positive_rate"] == 1


def test_false_positive_rate_is_unavailable_without_clean_cases() -> None:
    bug_only = {"bug": _labels()["bug"]}
    metrics = aggregate(score_cases(bug_only, [], system="silent"))

    assert metrics["false_positive_rate"] is None
    assert bootstrap_intervals(
        score_cases(bug_only, [], system="silent"), resamples=20
    )["false_positive_rate"] is None


def test_manual_label_can_correct_automatic_mismatch() -> None:
    output = SystemOutput(
        instance_id="bug", system="reviewed", findings=[_finding("far", line=30)]
    )
    rows = score_cases(
        _labels(),
        [output],
        system="reviewed",
        manual_labels={("reviewed", "bug", "far"): True},
    )
    metrics = aggregate(rows)

    assert metrics["precision"] == 0
    assert metrics["manual_precision"] == 1


def test_manual_label_can_recognize_an_unlabelled_clean_case_problem() -> None:
    output = SystemOutput(
        instance_id="clean", system="reviewed", findings=[_finding("extra", line=30)]
    )
    metrics = aggregate(
        score_cases(
            _labels(),
            [output],
            system="reviewed",
            manual_labels={("reviewed", "clean", "extra"): True},
        )
    )

    assert metrics["precision"] == 0
    assert metrics["manual_precision"] == 1


def test_bootstrap_and_paired_differences_are_deterministic() -> None:
    perfect = score_cases(
        _labels(),
        [SystemOutput(instance_id="bug", system="perfect", findings=[_finding()])],
        system="perfect",
    )
    silent = score_cases(_labels(), [], system="silent")

    first = bootstrap_intervals(perfect, resamples=50, seed=7)
    second = bootstrap_intervals(perfect, resamples=50, seed=7)
    difference = paired_differences(perfect, silent, resamples=50, seed=7)

    assert first == second
    assert difference["recall"]["value"] == pytest.approx(1.0)


def test_duplicate_output_is_rejected() -> None:
    output = SystemOutput(instance_id="bug", system="x")
    with pytest.raises(ValueError, match="duplicate output"):
        score_cases(_labels(), [output, output], system="x")


def test_error_categories_are_mutually_exclusive() -> None:
    rows = score_cases(
        _labels(),
        [SystemOutput(instance_id="bug", system="full_pipeline")],
        system="full_pipeline",
    )
    stages = {
        "bug": {
            "tests": {
                "wrong": {
                    "rag": {
                        "verdict": {
                            "before_result": "failed",
                            "after_result": "crashed",
                            "verdict": "not_supported",
                        }
                    }
                },
                "infra": {
                    "rag": {
                        "verdict": {
                            "before_result": "infra_error",
                            "after_result": "infra_error",
                            "verdict": "inconclusive",
                        }
                    }
                },
                "missed": {
                    "rag": {
                        "verdict": {
                            "before_result": "passed",
                            "after_result": "passed",
                            "verdict": "not_supported",
                        }
                    }
                },
                "proved": {
                    "rag": {
                        "verdict": {
                            "before_result": "passed",
                            "after_result": "failed",
                            "verdict": "supported",
                        }
                    }
                },
            }
        }
    }

    assert error_categories(rows, stages, "full_pipeline") == {
        "false_findings": 0,
        "inconclusive_tests": 1,
        "wrong_oracles": 1,
        "environment_failures": 1,
    }
