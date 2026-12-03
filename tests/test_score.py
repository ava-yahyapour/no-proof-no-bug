import json

from experiments.score import score_run


def _write_jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


def test_score_run_writes_table_charts_and_intervals(tmp_path) -> None:
    labels = tmp_path / "labels.jsonl"
    instances = tmp_path / "instances.jsonl"
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    _write_jsonl(
        labels,
        [
            {
                "instance_id": "bug",
                "kind": "real_bug",
                "source": "fixture",
                "bug_location": {"file": "pkg/core.py", "lines": [10]},
                "hidden_tests": ["tests/test_core.py"],
                "change_size": 1,
                "failure_type": "assertion",
                "environment": "fixture:latest",
            },
            {
                "instance_id": "clean",
                "kind": "clean",
                "source": "fixture",
                "bug_location": None,
                "hidden_tests": [],
                "change_size": 1,
                "failure_type": None,
                "environment": "fixture:latest",
            },
        ],
    )
    _write_jsonl(
        instances,
        [
            {
                "instance_id": instance_id,
                "project": "fixture",
                "diff": "@@ -1 +1 @@\n-old\n+new",
                "changed_files": ["pkg/core.py"],
                "workspace": f"workspaces/{instance_id}/after",
                "python_version": "3.11",
            }
            for instance_id in ("bug", "clean")
        ],
    )
    finding = {
        "finding_id": "bug-f1",
        "file": "pkg/core.py",
        "line": 10,
        "description": "wrong result",
        "reasoning": "changed expression",
        "test_code": "def test_x(): assert True",
        "retrieved": [],
    }
    _write_jsonl(
        run_dir / "llm_only.jsonl",
        [
            {"instance_id": "bug", "system": "llm_only", "findings": [finding], "usage": {}},
            {"instance_id": "clean", "system": "llm_only", "findings": [], "usage": {}},
        ],
    )
    _write_jsonl(
        run_dir / "full_pipeline.jsonl",
        [
            {"instance_id": "bug", "system": "full_pipeline", "findings": [finding], "usage": {}},
            {"instance_id": "clean", "system": "full_pipeline", "findings": [], "usage": {}},
        ],
    )
    output_dir = tmp_path / "scores"

    results = score_run(
        run_dir,
        labels_path=labels,
        instances_path=instances,
        stages_dir=None,
        manual_labels_path=None,
        output_dir=output_dir,
        resamples=50,
        seed=7,
    )

    assert results["full_pipeline"]["metrics"]["precision"] == 1
    assert results["full_pipeline"]["paired_difference_vs_llm_only"]["recall"]["value"] == 0
    assert (output_dir / "metrics.json").is_file()
    assert (output_dir / "metrics.csv").is_file()
    assert "| full_pipeline |" in (output_dir / "results.md").read_text()
    assert (output_dir / "error_categories.csv").is_file()
    assert "| full_pipeline |" in (output_dir / "error_categories.md").read_text()
    assert "<svg" in (output_dir / "precision_recall.svg").read_text()
    assert "<svg" in (output_dir / "time_precision.svg").read_text()
