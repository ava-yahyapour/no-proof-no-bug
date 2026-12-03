"""System 3, "LLM only" (task A4): the model reviews a change by itself.

This is the baseline our full pipeline must beat, and also step 1 of the
full pipeline (the suspected bugs it later tries to prove).
"""
from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ValidationError

from shared.schemas import Finding, Instance

from .config import resolve
from .diff_utils import changed_functions

PROMPTS = Path(__file__).resolve().parent / "prompts"


class _RawFinding(BaseModel):
    file: str
    line: int
    description: str
    reasoning: str = ""


class _Review(BaseModel):
    findings: list[_RawFinding]


REVIEW_SCHEMA = _Review.model_json_schema()


def format_context(functions: list) -> str:
    if not functions:
        return "(no Python functions changed)"
    parts = []
    for fn in functions:
        if fn["name"] and fn.get("class_name"):
            title = f"{fn['file']}, class {fn['class_name']}, method {fn['name']}"
        elif fn["name"]:
            title = f"{fn['file']}, function {fn['name']}"
        else:
            title = f"{fn['file']}, lines {fn['start']}-{fn['end']}"
        parts.append(f"# {title}\n{fn['code']}")
    return "\n\n".join(parts)


def review(inst: Instance, llm, cfg: dict) -> tuple[list[Finding], dict]:
    """Ask the model for suspected bugs. Returns (findings, usage)."""
    workspace = resolve(inst.workspace)
    functions = changed_functions(workspace, inst.diff, cfg.get("context_lines", 40))
    system = (PROMPTS / "review_system.txt").read_text().format(max_findings=cfg["max_findings"])
    user = (PROMPTS / "review_user.txt").read_text().format(
        project=inst.project, diff=inst.diff, context=format_context(functions))
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]

    usage = {"llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0}
    parsed = None
    for attempt in range(2):  # one retry with the error message
        res = llm.chat(messages, json_schema=REVIEW_SCHEMA,
                       meta={"stage": "review", "instance_id": inst.instance_id, "attempt": attempt})
        _add_usage(usage, res)
        try:
            parsed = _Review.model_validate(res.data if res.data is not None else {})
            break
        except ValidationError as e:
            messages += [{"role": "assistant", "content": res.text},
                         {"role": "user", "content": "That answer was not valid JSON in the "
                          f"requested shape: {str(e)[:300]}. Answer again with only the JSON."}]
    if parsed is None:
        return [], usage

    valid_files = set(inst.changed_files)
    findings = []
    for i, f in enumerate(parsed.findings[: cfg["max_findings"]], start=1):
        file = f.file.strip().removeprefix("./")
        if file.startswith(("a/", "b/")):
            file = file[2:]
        if file not in valid_files:  # the model named a file the change doesn't touch
            matches = [c for c in valid_files if c.endswith(file) or file.endswith(c)]
            file = matches[0] if matches else (inst.changed_files[0] if len(valid_files) == 1 else file)
        findings.append(Finding(finding_id=f"{inst.instance_id}-f{i}", file=file, line=f.line,
                                description=f.description, reasoning=f.reasoning))
    return findings, usage


def _add_usage(usage: dict, res) -> None:
    usage["llm_calls"] += 1
    usage["tokens_in"] += res.tokens_in
    usage["tokens_out"] += res.tokens_out
    usage["seconds"] = round(usage["seconds"] + res.seconds, 2)
