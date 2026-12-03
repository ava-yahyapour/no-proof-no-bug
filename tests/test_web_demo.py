import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "web_demo"


def test_web_demo_data_builds_from_committed_results() -> None:
    subprocess.run(
        [sys.executable, str(DEMO / "build_demo_data.py")],
        cwd=ROOT,
        check=True,
    )

    payload = json.loads((DEMO / "dist" / "demo-data.json").read_text())
    assert payload["meta"]["cases"] == 100
    assert payload["meta"]["pipeline_errors"] == 0
    assert [case["id"] for case in payload["cases"]] == [
        "clean_005",
        "inserted_008",
        "clean_025",
    ]
    assert [case["final_decision"] for case in payload["cases"]] == [
        "FILTERED",
        "SUPPORTED",
        "SUPPORTED — FALSE POSITIVE",
    ]
    data_script = (DEMO / "dist" / "demo-data.js").read_text()
    assert data_script.startswith("window.NO_PROOF_NO_BUG_DEMO_DATA = {")
    assert '"id": "clean_005"' in data_script


def test_web_demo_static_entrypoints_exist() -> None:
    index = (DEMO / "dist" / "index.html").read_text()
    assert '<script src="demo-data.js" defer></script>' in index
    assert '<script src="app.js" defer></script>' in index
    assert index.index('src="demo-data.js"') < index.index('src="app.js"')
    assert '<link rel="stylesheet" href="styles.css" />' in index
    assert "The model proposes." in index
