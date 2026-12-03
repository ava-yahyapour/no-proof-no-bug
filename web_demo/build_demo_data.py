"""Build the static web-demo dataset from committed benchmark artifacts."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = Path(__file__).resolve().parent / "dist"

CASES = [
    {
        "id": "clean_005",
        "split": "practice",
        "run": "qwen-practice-cap4096",
        "eyebrow": "False alarm filtered",
        "title": "Execution rejects a plausible claim",
        "accent": "filtered",
        "takeaway": (
            "The generated test reaches the changed code but passes on both versions. "
            "The claim is not evidence-backed, so the final report removes it."
        ),
    },
    {
        "id": "inserted_008",
        "split": "practice",
        "run": "qwen-practice-cap4096",
        "eyebrow": "Verified regression",
        "title": "A test reproduces the bug",
        "accent": "supported",
        "takeaway": (
            "The test passes before, crashes after, and covers the changed line. "
            "This finding has executable evidence and stays in the report."
        ),
    },
    {
        "id": "clean_025",
        "split": "final",
        "run": "qwen-final-cap4096",
        "eyebrow": "Known limitation",
        "title": "Execution can prove the wrong oracle",
        "accent": "warning",
        "takeaway": (
            "The test encodes Qwen's incorrect documentation expectation. It passes before "
            "and fails after, so the verifier accepts it even though the benchmark is clean."
        ),
    },
]


def read_jsonl(path: Path) -> dict[str, dict]:
    return {
        item["instance_id"]: item
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
        for item in [json.loads(line)]
    }


def build_case(spec: dict) -> dict:
    split = spec["split"]
    instances = read_jsonl(ROOT / "benchmark" / "instances" / f"{split}.jsonl")
    labels = read_jsonl(ROOT / "benchmark" / "labels" / f"{split}.jsonl")
    stage_path = (
        ROOT
        / "results"
        / f"real_{split}"
        / "stages"
        / spec["run"]
        / f"{spec['id']}.json"
    )
    stage = json.loads(stage_path.read_text(encoding="utf-8"))
    instance = instances[spec["id"]]
    label = labels[spec["id"]]
    finding = stage["review"]["findings"][0]
    evidence = stage["tests"][finding["finding_id"]]["rag"]
    verdict = evidence["verdict"]

    final_decision = "SUPPORTED" if verdict["verdict"] == "supported" else "FILTERED"
    if label["kind"] == "clean" and verdict["verdict"] == "supported":
        final_decision = "SUPPORTED — FALSE POSITIVE"

    return {
        **spec,
        "project": instance["project"],
        "ground_truth": label["kind"].replace("_", " ").upper(),
        "source": label["source"],
        "diff": instance["diff"],
        "finding": {
            "file": finding["file"],
            "line": finding["line"],
            "description": finding["description"],
            "reasoning": finding["reasoning"],
        },
        "retrieved": evidence.get("retrieved", []),
        "test_code": evidence.get("test_code", ""),
        "verdict": verdict,
        "final_decision": final_decision,
    }


def metric_row(metrics: dict, key: str, label: str) -> dict:
    values = metrics[key]["metrics"]
    return {
        "key": key,
        "label": label,
        "precision": values["precision"],
        "recall": values["recall"],
        "f1": values["f1"],
        "clean_fpr": values["false_positive_rate"],
    }


def main() -> None:
    metrics_path = (
        ROOT
        / "results"
        / "real_final"
        / "runs"
        / "qwen-final-cap4096"
        / "scores"
        / "metrics.json"
    )
    metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
    payload = {
        "meta": {
            "title": "No Proof, No Bug",
            "model": "Qwen 3.5 4B",
            "cases": 100,
            "practice_cases": 31,
            "final_cases": 69,
            "pipeline_errors": 0,
        },
        "metrics": [
            metric_row(metrics, "llm_only", "LLM only"),
            metric_row(metrics, "llm_plus_tests", "LLM + tests"),
            metric_row(metrics, "full_pipeline", "Strict verifier"),
        ],
        "cases": [build_case(spec) for spec in CASES],
    }
    DIST.mkdir(parents=True, exist_ok=True)
    data_text = json.dumps(payload, indent=2, ensure_ascii=False)
    (DIST / "demo-data.json").write_text(
        data_text + "\n", encoding="utf-8"
    )
    (DIST / "demo-data.js").write_text(
        f"window.NO_PROOF_NO_BUG_DEMO_DATA = {data_text};\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
