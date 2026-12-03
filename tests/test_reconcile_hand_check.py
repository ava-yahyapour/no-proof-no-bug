import csv

from benchmark.reconcile_hand_check import reconcile
from shared.schemas import Instance, Label


def test_reconcile_fills_missing_rows_and_preserves_existing(tmp_path) -> None:
    root = tmp_path
    instances = [
        Instance(
            instance_id="clean_001",
            project="fixture",
            diff="--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-a\n+b\n",
            changed_files=["a.py"],
            workspace="workspaces/clean_001/after",
        )
    ]
    labels = [
        Label(
            instance_id="clean_001",
            kind="clean",
            source="fixture commit abc",
            failure_type="none",
            environment="fixture:latest",
        )
    ]
    for folder, rows in (("instances", instances), ("labels", labels)):
        path = root / "benchmark" / folder / "dev.jsonl"
        path.parent.mkdir(parents=True)
        path.write_text("".join(f"{row.model_dump_json()}\n" for row in rows))

    audit = root / "docs/hand_check.csv"
    assert reconcile(root, set_name="dev", audit_path=audit) == 1
    with audit.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["instance_id"] == "clean_001"
    assert rows[0]["keep"] == "yes"
    assert "passed twice before and twice after" in rows[0]["notes"]
