"""End-to-end check of tasks A2 to A7 with a scripted fake model (no Ollama needed)."""
import json

from experiments.run_pipeline import main
from tests.fixtures.build_toy_cases import build


def _counts(out, system):
    rows = [json.loads(l) for l in (out / f"{system}.jsonl").read_text().splitlines()]
    return {r["instance_id"]: len(r["findings"]) for r in rows}


def test_pipeline_end_to_end(tmp_path):
    build()
    out = main(["--fake-model", "--results-dir", str(tmp_path)])
    llm_only = _counts(out, "llm_only")
    full = _counts(out, "full_pipeline")
    # The false alarm on the clean change case_002 is removed by the verifier.
    assert llm_only["case_002"] == 1 and full["case_002"] == 0
    # Real bugs with good tests are kept.
    assert full["case_001"] == full["case_003"] == full["case_006"] == 1
    # case_005's first test expects the wrong value; one retry fixes it.
    assert full["case_005"] == 0 and _counts(out, "full_retry")["case_005"] == 1
    # Without RAG examples the case_003 test imports the wrong module.
    assert _counts(out, "full_no_rag")["case_003"] == 0
    # Kept findings carry their proof test.
    row = json.loads((out / "full_pipeline.jsonl").read_text().splitlines()[0])
    assert row["findings"][0]["test_code"].startswith("from toykit")


def test_restart_skips_finished_changes(tmp_path, capsys):
    build()
    main(["--fake-model", "--results-dir", str(tmp_path), "--limit", "2"])
    main(["--fake-model", "--results-dir", str(tmp_path), "--limit", "2"])
    assert "2 already done" in capsys.readouterr().out
