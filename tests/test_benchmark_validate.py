import json
from pathlib import Path

from benchmark.validate import validate_benchmark


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _fixture(root: Path) -> None:
    before = root / "workspaces" / "case_1" / "before"
    after = root / "workspaces" / "case_1" / "after"
    for workspace, value in ((before, "1"), (after, "2")):
        (workspace / "pkg").mkdir(parents=True)
        (workspace / "pkg" / "core.py").write_text(
            f"def value():\n    return {value}\n", encoding="utf-8"
        )
    diff = """diff --git a/pkg/core.py b/pkg/core.py
--- a/pkg/core.py
+++ b/pkg/core.py
@@ -1,2 +1,2 @@
 def value():
-    return 1
+    return 2
"""
    _write_jsonl(
        root / "benchmark" / "instances" / "dev.jsonl",
        [
            {
                "instance_id": "case_1",
                "project": "fixture",
                "diff": diff,
                "changed_files": ["pkg/core.py"],
                "workspace": "workspaces/case_1/after",
                "python_version": "3.11",
            }
        ],
    )
    _write_jsonl(
        root / "benchmark" / "labels" / "dev.jsonl",
        [
            {
                "instance_id": "case_1",
                "kind": "real_bug",
                "source": "fixture",
                "bug_location": {"file": "pkg/core.py", "lines": [2], "function": "value"},
                "hidden_tests": ["tests/test_core.py::test_value"],
                "change_size": 1,
                "failure_type": "assertion",
                "environment": "fixture:latest",
            }
        ],
    )


def test_valid_benchmark_passes(tmp_path: Path) -> None:
    _fixture(tmp_path)
    report = validate_benchmark(tmp_path)

    assert report.ok
    assert report.instance_count == report.label_count == 1
    assert report.counts_by_kind["real_bug"] == 1


def test_duplicate_id_is_rejected(tmp_path: Path) -> None:
    _fixture(tmp_path)
    path = tmp_path / "benchmark" / "instances" / "dev.jsonl"
    path.write_text(path.read_text() + path.read_text(), encoding="utf-8")

    report = validate_benchmark(tmp_path)

    assert not report.ok
    assert any(issue.code == "duplicate_id" for issue in report.errors)


def test_hidden_test_leak_is_rejected(tmp_path: Path) -> None:
    _fixture(tmp_path)
    leaked = tmp_path / "workspaces" / "case_1" / "after" / "tests" / "test_core.py"
    leaked.parent.mkdir()
    leaked.write_text("def test_value(): pass\n", encoding="utf-8")

    report = validate_benchmark(tmp_path)

    assert not report.ok
    assert any(issue.code == "hidden_test_leak" for issue in report.errors)


def test_missing_local_workspaces_can_be_a_warning(tmp_path: Path) -> None:
    _fixture(tmp_path)
    workspace = tmp_path / "workspaces" / "case_1"
    for path in sorted(workspace.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        else:
            path.rmdir()
    workspace.rmdir()

    report = validate_benchmark(tmp_path, allow_missing_workspaces=True)

    assert report.ok
    assert any(issue.code == "missing_workspace" for issue in report.warnings)
