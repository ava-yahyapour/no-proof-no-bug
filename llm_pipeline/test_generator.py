"""Write one pytest test per suspected bug (task A6).

The test is the evidence: the verifier keeps a finding only if its test
passes on the code before the change and fails on the code after it.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import List, Optional, Tuple

from pydantic import BaseModel, ValidationError

from shared.schemas import Finding, Instance

from .rag import RagIndex, format_retrieved
from .reviewer import _add_usage, format_context

PROMPTS = Path(__file__).resolve().parent / "prompts"


class _Test(BaseModel):
    test_code: str


TEST_SCHEMA = _Test.model_json_schema()


def _functions_for(finding: Finding, functions: list) -> list:
    """The changed function(s) the finding points at, or all of them."""
    near = [f for f in functions if f["file"] == finding.file and f["start"] <= finding.line <= f["end"]]
    return near or functions


def _syntax_error(code: str) -> Optional[str]:
    try:
        ast.parse(code)
        return None
    except SyntaxError as e:
        return f"line {e.lineno}: {e.msg}"


def generate_test(inst: Instance, finding: Finding, functions: list, llm,
                  rag: Optional[RagIndex], cfg: dict) -> Tuple[Optional[str], List[str], list, dict]:
    """Returns (test_code or None, retrieved chunk ids, messages, usage).

    `messages` is kept so a later retry can continue the same conversation.
    """
    targets = _functions_for(finding, functions)
    retrieved = []
    if rag is not None:
        name = next((f["name"] for f in targets if f["name"]), None)
        query = " ".join([finding.description, finding.reasoning, name or ""] +
                         [f["code"] for f in targets])
        retrieved = rag.search(query, function_name=name, top_k=cfg.get("rag_top_k", 5),
                               exclude_names={f["name"] for f in targets if f["name"]})
    user = (PROMPTS / "testgen_user.txt").read_text().format(
        project=inst.project, file=finding.file, line=finding.line,
        description=finding.description, reasoning=finding.reasoning or "(none)",
        context=format_context(targets),
        retrieved=format_retrieved(retrieved) if rag is not None else "(not available)")
    messages = [{"role": "system", "content": (PROMPTS / "testgen_system.txt").read_text()},
                {"role": "user", "content": user}]
    code, usage = _ask_for_test(messages, llm, {"stage": "testgen", "finding_id": finding.finding_id,
                                                "rag": rag is not None})
    return code, [c.chunk_id for c in retrieved], messages, usage


def retry_with_feedback(messages: list, test_code: str, verdict: dict, llm,
                        finding_id: str) -> Tuple[Optional[str], dict]:
    """System full_retry: show the verifier's answer once and ask for a fixed test."""
    feedback = (PROMPTS / "testgen_retry.txt").read_text().format(
        verdict=verdict["verdict"], before_result=verdict["before_result"],
        after_result=verdict["after_result"], reason=verdict.get("reason", "")[:1500])
    messages = messages + [{"role": "assistant", "content": '{"test_code": ' + _json_str(test_code) + "}"},
                           {"role": "user", "content": feedback}]
    return _ask_for_test(messages, llm, {"stage": "retry", "finding_id": finding_id})


def _ask_for_test(messages: list, llm, meta: dict) -> Tuple[Optional[str], dict]:
    usage = {"llm_calls": 0, "tokens_in": 0, "tokens_out": 0, "seconds": 0.0}
    messages = list(messages)
    for attempt in range(2):  # one retry if the reply is not valid JSON or not valid Python
        res = llm.chat(messages, json_schema=TEST_SCHEMA, meta={**meta, "attempt": attempt})
        _add_usage(usage, res)
        problem = None
        try:
            code = _Test.model_validate(res.data if res.data is not None else {}).test_code
            code = _strip_fences(code)
            problem = _syntax_error(code)
            if problem is None:
                return code, usage
        except ValidationError as e:
            problem = f"not valid JSON in the requested shape ({str(e)[:200]})"
        messages += [{"role": "assistant", "content": res.text},
                     {"role": "user", "content": f"That test is not usable: {problem}. "
                      'Answer again with only {"test_code": "..."}.'}]
    return None, usage


def _strip_fences(code: str) -> str:
    code = code.strip()
    if code.startswith("```"):
        code = code.split("\n", 1)[1] if "\n" in code else ""
        code = code.rsplit("```", 1)[0]
    return code.strip() + "\n"


def _json_str(text: str) -> str:
    import json
    return json.dumps(text)
