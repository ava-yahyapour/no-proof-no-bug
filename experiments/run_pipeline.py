"""Run the whole pipeline on a set of changes and build every system's output.

"Generate once, judge many ways": for each change the model finds suspected
bugs and writes the tests ONCE; the systems then apply different rules to the
same findings and tests, so only the rule changes between them.

Saved stages, one JSON file per change in results/stages/<run>/:
  1. review   suspected bugs from the model (system llm_only)
  2. tests    one test per finding, with RAG and without RAG
  3. verdicts the verifier's judgement of every test
  4. retry    one fixed test for findings whose test was not proof
A stopped run restarts where it stopped: finished changes are skipped.

Outputs, File 3 format, in results/runs/<run>/<system>.jsonl.

Examples:
  python experiments/run_pipeline.py                      # practice set, real model
  python experiments/run_pipeline.py --fake-model         # no model needed (smoke test)
  python experiments/run_pipeline.py --part 1/2           # half the changes (two machines)
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from llm_pipeline.baselines import run_pylint, run_ruff  # noqa: E402
from llm_pipeline.config import config_hash, load_config, resolve  # noqa: E402
from llm_pipeline.diff_utils import changed_functions  # noqa: E402
from llm_pipeline.fake_verify import get_verifier  # noqa: E402
from llm_pipeline.llm_client import FakeLLM, LLMClient  # noqa: E402
from llm_pipeline.rag import RagIndex  # noqa: E402
from llm_pipeline.reviewer import review  # noqa: E402
from llm_pipeline.test_generator import generate_test, retry_with_feedback  # noqa: E402
from shared.schemas import Finding, Instance, SystemOutput  # noqa: E402

SYSTEMS = ["ruff", "pylint", "llm_only", "llm_plus_tests", "full_pipeline",
           "full_no_coverage", "full_no_rag", "full_retry"]


# ---------------------------------------------------------------- stages ----
def process(inst: Instance, llm, verifier, cfg: dict) -> dict:
    """Run all stages for one change and return its record."""
    record = {"instance_id": inst.instance_id, "model": getattr(llm, "model", None),
              "config_hash": config_hash(cfg), "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    record["static"] = {"ruff": [f.model_dump() for f in run_ruff(inst)],
                        "pylint": [f.model_dump() for f in run_pylint(inst)]}

    findings, usage = review(inst, llm, cfg)
    record["review"] = {"findings": [f.model_dump() for f in findings], "usage": usage}

    workspace = resolve(inst.workspace)
    functions = changed_functions(workspace, inst.diff, cfg.get("context_lines", 40))
    rag = RagIndex(workspace) if cfg.get("rag", "bm25") == "bm25" else None
    record["tests"] = {}
    for f in findings:
        entry = {}
        for variant, index in (("rag", rag), ("no_rag", None)):
            if variant == "rag" and index is None:
                continue
            code, retrieved, messages, u = generate_test(inst, f, functions, llm, index, cfg)
            entry[variant] = {"test_code": code, "retrieved": retrieved, "usage": u,
                              "verdict": _verify(verifier, inst, f.finding_id, code, u)}
            if variant == "rag":
                entry[variant]["messages"] = messages
        first = entry.get("rag")
        if (first and first["test_code"] and cfg.get("retry_failed_tests", 0) > 0
                and first["verdict"]["verdict"] != "supported"):
            code, u = retry_with_feedback(first["messages"], first["test_code"],
                                          first["verdict"], llm, f.finding_id)
            entry["retry"] = {"test_code": code, "usage": u,
                              "verdict": _verify(verifier, inst, f.finding_id, code, u)}
        record["tests"][f.finding_id] = entry
    record["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    return record


def _verify(verifier, inst, finding_id, code, usage):
    if not code:
        return {"verdict": "inconclusive", "before_result": "broken_test",
                "after_result": "broken_test", "changed_code_covered": None,
                "reason": "the model did not produce a valid test"}
    start = time.time()
    v = verifier.verify(inst.instance_id, finding_id, code, check_coverage=True)
    usage["verify_seconds"] = round(time.time() - start, 2)
    # The practice verifier returns a dict. Mahdi's real verifier returns the
    # validated File 4 model; normalize it here so stages remain plain JSON.
    if hasattr(v, "model_dump"):
        return v.model_dump()
    if hasattr(v, "as_dict"):
        return v.as_dict()
    if isinstance(v, dict):
        return v
    raise TypeError(f"verifier returned unsupported value: {type(v).__name__}")


# --------------------------------------------------------------- systems ----
def keep(system: str, entry: dict) -> tuple:
    """Does `system` keep this finding? Returns (kept, test entry used)."""
    rag, no_rag, retry = entry.get("rag"), entry.get("no_rag"), entry.get("retry")
    if system == "llm_plus_tests":   # test fails after the change; before is never checked
        return bool(rag) and rag["verdict"]["after_result"] in ("failed", "crashed"), rag
    if system == "full_pipeline":
        return bool(rag) and rag["verdict"]["verdict"] == "supported", rag
    if system == "full_no_coverage":  # before/after rule only, no coverage or assert check
        v = rag["verdict"] if rag else {}
        return (v.get("before_result") == "passed"
                and v.get("after_result") in ("failed", "crashed")), rag
    if system == "full_no_rag":
        return bool(no_rag) and no_rag["verdict"]["verdict"] == "supported", no_rag
    if system == "full_retry":
        if rag and rag["verdict"]["verdict"] == "supported":
            return True, rag
        return bool(retry) and retry["verdict"]["verdict"] == "supported", retry
    raise ValueError(system)


def build_outputs(record: dict, model: str) -> dict:
    """Turn one change's record into one File 3 line per system."""
    iid = record["instance_id"]
    outputs = {}
    for tool in ("ruff", "pylint"):
        outputs[tool] = SystemOutput(instance_id=iid, system=tool,
                                     findings=[Finding(**f) for f in record["static"][tool]])
    review_usage = record["review"]["usage"]
    findings = [Finding(**f) for f in record["review"]["findings"]]
    outputs["llm_only"] = SystemOutput(instance_id=iid, system="llm_only", findings=findings,
                                       usage=_usage(model, review_usage))
    for system in SYSTEMS[3:]:
        kept, usages = [], [review_usage]
        for f in findings:
            entry = record["tests"].get(f.finding_id, {})
            used = ["no_rag"] if system == "full_no_rag" else ["rag"] + (["retry"] if system == "full_retry" else [])
            usages += [entry[k]["usage"] for k in used if k in entry]
            ok, test = keep(system, entry)
            if ok:
                kept.append(f.model_copy(update={"test_code": test["test_code"],
                                                 "retrieved": test.get("retrieved", [])}))
        outputs[system] = SystemOutput(instance_id=iid, system=system, findings=kept,
                                       usage=_usage(model, *usages))
    return outputs


def _usage(model, *usages):
    total = {"model": model, "llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0}
    for u in usages:
        for k in ("llm_calls", "tokens_in", "tokens_out"):
            total[k] += u.get(k, 0)
        total["seconds"] += u.get("seconds", 0.0) + u.get("verify_seconds", 0.0)
    total["seconds"] = round(total["seconds"], 2)
    return total


# ------------------------------------------------------------------ main ----
def main(argv=None) -> Path:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", help="extra settings file, applied on top of configs/default.yaml")
    ap.add_argument("--instances", help="File 1 lines to review (default: from the settings)")
    ap.add_argument("--case", help="run one instance id (used by the live demo)")
    ap.add_argument("--model", help="override the model, e.g. qwen3.6:27b")
    ap.add_argument("--run-name", help="folder name for this run (default: model name)")
    ap.add_argument("--part", default="1/1", help="i/n: run only part i of n")
    ap.add_argument("--workers", type=int, default=1, help="changes reviewed at the same time")
    ap.add_argument("--limit", type=int, help="only the first N changes (quick checks)")
    ap.add_argument("--results-dir", help="where to save stages and outputs (default: results)")
    ap.add_argument("--fake-model", action="store_true", help="scripted answers, no model needed")
    args = ap.parse_args(argv)

    cfg = load_config(args.config, instances=args.instances, model=args.model,
                      results_dir=args.results_dir)
    if args.fake_model:
        sys.path.insert(0, str(ROOT / "tests" / "fixtures"))
        from fake_model import scripted_answer
        llm = FakeLLM(scripted_answer, model="fake-scripted")
    else:
        llm = LLMClient(cfg)
    verifier = get_verifier(cfg)
    run = args.run_name or re.sub(r"[^A-Za-z0-9._-]", "_", llm.model)
    stage_dir = resolve(cfg["results_dir"]) / "stages" / run
    out_dir = resolve(cfg["results_dir"]) / "runs" / run
    stage_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "settings.json").write_text(json.dumps(cfg, indent=2, default=str))

    instances = [Instance.model_validate_json(l) for l in
                 resolve(cfg["instances"]).read_text().splitlines() if l.strip()]
    if args.case:
        instances = [instance for instance in instances if instance.instance_id == args.case]
        if not instances:
            ap.error(f"case not found in {cfg['instances']}: {args.case}")
    i, n = (int(x) for x in args.part.split("/"))
    instances = instances[i - 1::n][: args.limit]
    todo = [x for x in instances if not (stage_dir / f"{x.instance_id}.json").exists()]
    print(f"{len(instances)} changes, {len(instances) - len(todo)} already done, model {llm.model}")

    errors = 0
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = {pool.submit(process, inst, llm, verifier, cfg): inst for inst in todo}
        for fut in as_completed(futures):
            inst = futures[fut]
            try:
                record = fut.result()
            except Exception as e:  # keep going; the change can be rerun later
                errors += 1
                print(f"  ERROR {inst.instance_id}: {e}")
                continue
            (stage_dir / f"{inst.instance_id}.json").write_text(json.dumps(record, indent=1))
            n_found = len(record["review"]["findings"])
            n_ok = sum(1 for e in record["tests"].values() if e.get("rag", {}).get("verdict", {}).get("verdict") == "supported")
            print(f"  {inst.instance_id}: {n_found} suspected, {n_ok} supported")

    # Rebuild every system's output from all saved stages (also those from other parts).
    per_system = {s: [] for s in SYSTEMS}
    for path in sorted(stage_dir.glob("*.json")):
        record = json.loads(path.read_text())
        for system, output in build_outputs(record, llm.model).items():
            per_system[system].append(output.model_dump_json())
    for system, lines in per_system.items():
        (out_dir / f"{system}.jsonl").write_text("".join(l + "\n" for l in lines))
    print(f"Done. {errors} errors. Outputs in {out_dir}")
    return out_dir


if __name__ == "__main__":
    main()
