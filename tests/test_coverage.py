from verification.coverage import evaluate_coverage, parse_changed_lines


DIFF = """diff --git a/pkg/core.py b/pkg/core.py
--- a/pkg/core.py
+++ b/pkg/core.py
@@ -3,3 +3,4 @@ def value(x):
 keep = x
-return keep
+keep += 1
+return keep
"""


def test_parses_after_line_numbers() -> None:
    assert parse_changed_lines(DIFF) == {"pkg/core.py": frozenset({4, 5})}


def test_matches_absolute_coverage_paths_by_suffix() -> None:
    evidence = evaluate_coverage(
        DIFF,
        {
            "files": {
                "/work/pkg/core.py": {"executed_lines": [1, 4]},
                "/work/test_review.py": {"executed_lines": [1, 2]},
            }
        },
    )
    assert evidence.covers_changed_code
    assert evidence.covered_changed_lines["pkg/core.py"] == frozenset({4})


def test_rejects_unrelated_coverage() -> None:
    evidence = evaluate_coverage(
        DIFF, {"files": {"pkg/other.py": {"executed_lines": [4, 5]}}}
    )
    assert not evidence.covers_changed_code
