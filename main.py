"""One-command demonstration of execution-verified code review.

Real pilot:
  python main.py --case case_001

Offline smoke test:
  python main.py --case case_001 --config configs/default.yaml --fake-model
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.run_pipeline import build_outputs
from experiments.run_pipeline import main as run_pipeline
from llm_pipeline.config import load_config, resolve
from shared.schemas import Instance

ROOT = Path(__file__).resolve().parent


def _colour(text: str, code: str, enabled: bool) -> str:
    return f"\033[{code}m{text}\033[0m" if enabled else text


def _heading(text: str, enabled: bool) -> str:
    return _colour(f"\n=== {text} ===", "1;36", enabled)


def _instance(config: str, instance_id: str) -> Instance:
    cfg = load_config(config)
    for line in resolve(cfg["instances"]).read_text(encoding="utf-8").splitlines():
        if line.strip():
            instance = Instance.model_validate_json(line)
            if instance.instance_id == instance_id:
                return instance
    raise ValueError(f"case not found in {cfg['instances']}: {instance_id}")


def present(instance: Instance, record: dict, *, colour: bool = True) -> None:
    """Print the saved pipeline evidence in a presentation-friendly order."""

    print(_heading("CHANGE", colour))
    print(f"Case: {instance.instance_id}  Project: {instance.project}")
    print(instance.diff.rstrip())

    print(_heading("SUSPECTED BUGS", colour))
    findings = record.get("review", {}).get("findings", [])
    if not findings:
        print("The reviewer reported no suspected bugs.")
    for finding in findings:
        print(f"- {finding['finding_id']}: {finding['file']}:{finding['line']}")
        print(f"  {finding['description']}")
        if finding.get("reasoning"):
            print(f"  Reasoning: {finding['reasoning']}")

        entry = record.get("tests", {}).get(finding["finding_id"], {}).get("rag", {})
        retrieved = entry.get("retrieved", [])
        print("  Retrieved examples: " + (", ".join(retrieved) if retrieved else "none"))
        print("  Generated test:")
        code = entry.get("test_code") or "(no valid test generated)"
        print("\n".join(f"    {line}" for line in code.splitlines()))

    print(_heading("VERIFICATION", colour))
    for finding in findings:
        entry = record.get("tests", {}).get(finding["finding_id"], {}).get("rag", {})
        verdict = entry.get("verdict", {})
        word = verdict.get("verdict", "inconclusive")
        display = _colour(word.upper(), "1;32" if word == "supported" else "1;33", colour)
        print(
            f"- {finding['finding_id']}: before={verdict.get('before_result', 'n/a')}, "
            f"after={verdict.get('after_result', 'n/a')}, "
            f"changed-line-covered={verdict.get('changed_code_covered', 'n/a')} -> {display}"
        )
        if verdict.get("reason"):
            print(f"  {verdict['reason']}")

    print(_heading("FINAL VERIFIED REPORT", colour))
    outputs = build_outputs(record, record.get("model") or "unknown")
    kept = outputs["full_pipeline"].findings
    if not kept:
        print("No supported bugs. Unproven findings were filtered out.")
    for finding in kept:
        print(
            _colour(
                f"SUPPORTED: {finding.file}:{finding.line} - {finding.description}",
                "1;32",
                colour,
            )
        )


def main(argv=None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", required=True)
    parser.add_argument("--config", default=str(ROOT / "configs" / "real_pilot.yaml"))
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results" / "demo")
    parser.add_argument("--run-name")
    parser.add_argument("--fake-model", action="store_true")
    parser.add_argument("--no-color", action="store_true")
    args = parser.parse_args(argv)
    run_name = args.run_name or f"demo-{args.case}"
    pipeline_args = [
        "--config",
        args.config,
        "--case",
        args.case,
        "--run-name",
        run_name,
        "--results-dir",
        str(args.results_dir),
        "--workers",
        "1",
    ]
    if args.fake_model:
        pipeline_args.append("--fake-model")
    output_dir = run_pipeline(pipeline_args)
    stage_path = args.results_dir / "stages" / run_name / f"{args.case}.json"
    if not stage_path.is_file():
        raise RuntimeError(f"pipeline produced no stage record for {args.case}")
    record = json.loads(stage_path.read_text(encoding="utf-8"))
    present(_instance(args.config, args.case), record, colour=not args.no_color)
    return output_dir


if __name__ == "__main__":
    main()
