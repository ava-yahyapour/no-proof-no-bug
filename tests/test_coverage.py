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


def test_multiline_statement_continuation_counts_as_covered() -> None:
    diff = """--- a/pkg/core.py
+++ b/pkg/core.py
@@ -1,5 +1,5 @@
 def value(left, right):
     return (
-        left and right
+        left or right
     )
 """
    source = """def value(left, right):
    return (
        left or right
    )
"""
    evidence = evaluate_coverage(
        diff,
        {"files": {"pkg/core.py": {"executed_lines": [1, 2]}}},
        sources={"pkg/core.py": source},
    )

    assert evidence.covers_changed_code
    assert evidence.covered_changed_lines["pkg/core.py"] == frozenset({3})


def test_comment_only_change_is_not_mapped_to_enclosing_statement() -> None:
    diff = """--- a/pkg/core.py
+++ b/pkg/core.py
@@ -1,4 +1,4 @@
 def value():
-    # old explanation
+    # new explanation
     return 1
 """
    source = "def value():\n    # new explanation\n    return 1\n"
    evidence = evaluate_coverage(
        diff,
        {"files": {"pkg/core.py": {"executed_lines": [1, 3]}}},
        sources={"pkg/core.py": source},
    )

    assert not evidence.covers_changed_code
