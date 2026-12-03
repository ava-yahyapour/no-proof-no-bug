import json
from pathlib import Path

import pytest

from benchmark.freeze_split import freeze_split
from shared.schemas import Instance, Label


def _write_source(root: Path) -> None:
    instances = [
        Instance(
            instance_id=f"case_{index}",
            project=project,
            diff="--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-a\n+b\n",
            changed_files=["a.py"],
            workspace=f"workspaces/case_{index}/after",
        )
        for index, project in enumerate(("practice-project", "final-project"), 1)
    ]
    labels = [
        Label(
            instance_id=row.instance_id,
            kind="clean",
            source="fixture commit",
            failure_type="none",
            environment="fixture:latest",
        )
        for row in instances
    ]
    for folder, rows in (("instances", instances), ("labels", labels)):
        path = root / "benchmark" / folder / "dev.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text("".join(f"{row.model_dump_json()}\n" for row in rows))


def test_freeze_split_is_project_disjoint_and_hashed(tmp_path) -> None:
    _write_source(tmp_path)
    manifest = freeze_split(
        tmp_path,
        source="dev",
        practice_projects={"practice-project"},
        practice_name="practice",
        final_name="final",
        freeze_id="fixture",
        expected_practice=1,
        expected_final=1,
    )

    practice = json.loads(
        (tmp_path / "benchmark/instances/practice.jsonl").read_text().strip()
    )
    final = json.loads((tmp_path / "benchmark/instances/final.jsonl").read_text().strip())
    assert practice["project"] == "practice-project"
    assert final["project"] == "final-project"
    assert manifest["splits"]["practice"]["count"] == 1
    assert len(manifest["splits"]["final"]["instances_sha256"]) == 64


def test_freeze_split_rejects_unknown_project(tmp_path) -> None:
    _write_source(tmp_path)
    with pytest.raises(ValueError, match="unknown practice projects"):
        freeze_split(
            tmp_path,
            source="dev",
            practice_projects={"missing"},
            practice_name="practice",
            final_name="final",
            freeze_id="fixture",
        )
