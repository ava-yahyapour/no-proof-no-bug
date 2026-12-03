"""Replay only saved tests whose changed-line coverage was previously false.

This is used after a coverage-measurement correction. It never calls the LLM,
never changes saved source stages, and rebuilds every system output from the
new stage directory.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from experiments.run_pipeline import SYSTEMS, build_outputs
from verification.differential import DifferentialVerifier
from verification.executor import BenchmarkRegistry


def recheck_record(record: dict, verifier) -> tuple[dict, int]:
    """Return a copied stage record with false coverage verdicts replayed."""

    updated = json.loads(json.dumps(record))
    count = 0
    for finding_id, entry in updated.get("tests", {}).items():
        for variant in ("rag", "no_rag", "retry"):
            attempt = entry.get(variant)
            if not attempt or not attempt.get("test_code"):
                continue
            verdict = attempt.get("verdict", {})
            if verdict.get("changed_code_covered") is not False:
                continue
            start = time.time()
            result = verifier.verify(
                updated["instance_id"],
                finding_id,
                attempt["test_code"],
                check_coverage=True,
            )
            if hasattr(result, "model_dump"):
                attempt["verdict"] = result.model_dump()
            elif isinstance(result, dict):
                attempt["verdict"] = result
            else:
                raise TypeError(f"unsupported verifier result: {type(result).__name__}")
            attempt.setdefault("usage", {})["verify_seconds"] = round(
                time.time() - start, 2
            )
            count += 1
    return updated, count


def main(argv: list[str] | None = None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run", required=True)
    parser.add_argument("--run-name", required=True)
    parser.add_argument("--results-dir", type=Path, required=True)
    parser.add_argument("--set", dest="set_name", default="dev")
    args = parser.parse_args(argv)

    source_stages = args.results_dir / "stages" / args.source_run
    source_outputs = args.results_dir / "runs" / args.source_run
    stage_dir = args.results_dir / "stages" / args.run_name
    output_dir = args.results_dir / "runs" / args.run_name
    if not source_stages.is_dir():
        parser.error(f"source stage directory is missing: {source_stages}")
    if stage_dir.exists() or output_dir.exists():
        parser.error("destination run already exists; choose a new --run-name")
    stage_dir.mkdir(parents=True)
    output_dir.mkdir(parents=True)

    registry = BenchmarkRegistry(set_name=args.set_name)
    verifier = DifferentialVerifier(registry=registry)
    records = []
    rechecked = 0
    for path in sorted(source_stages.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf-8"))
        updated, count = recheck_record(record, verifier)
        rechecked += count
        records.append(updated)
        (stage_dir / path.name).write_text(
            json.dumps(updated, indent=1) + "\n", encoding="utf-8"
        )

    per_system = {system: [] for system in SYSTEMS}
    for record in records:
        model = record.get("model") or "unknown"
        for system, output in build_outputs(record, model).items():
            per_system[system].append(output.model_dump_json())
    for system, lines in per_system.items():
        (output_dir / f"{system}.jsonl").write_text(
            "".join(line + "\n" for line in lines), encoding="utf-8"
        )
    settings = source_outputs / "settings.json"
    if settings.is_file():
        shutil.copy2(settings, output_dir / "settings.json")
    print(f"Rechecked {rechecked} tests. Outputs in {output_dir}")
    return output_dir


if __name__ == "__main__":
    raise SystemExit(main())
