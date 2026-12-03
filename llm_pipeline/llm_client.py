"""Talk to the AI model (task A2).

We use Ollama's own web address, /api/chat. Ollama runs the model on your
laptop or on an HPC node; this code only sends it messages and reads replies.

Main features:
  * chat(...) sends messages and returns a ChatResult (text, JSON, tool calls,
    token counts, seconds).
  * json_schema=...  asks Ollama to answer in exactly that JSON shape.
  * think=False      turns off Qwen's slow "thinking" mode.
  * A disk cache: the same request is never sent twice, so a stopped run can
    restart without redoing finished work.
  * One log line per call in results/logs/llm_calls.jsonl.
  * FakeLLM: same interface, prepared answers, for tests without a model.
"""
from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

import requests

from .config import resolve


@dataclass
class ChatResult:
    text: str
    data: dict | None = None          # parsed JSON when a schema was given
    tool_calls: list = field(default_factory=list)
    tokens_in: int = 0
    tokens_out: int = 0
    seconds: float = 0.0
    cached: bool = False


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.url = cfg["model_url"].rstrip("/") + "/api/chat"
        self.model = cfg["model"]
        results = resolve(cfg.get("results_dir", "results"))
        self.cache_dir = results / "cache" / "llm"
        self.log_path = results / "logs" / "llm_calls.jsonl"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.use_cache = cfg.get("cache", True)

    # ---- public -----------------------------------------------------------
    def chat(self, messages: list, json_schema: dict | None = None,
             tools: list | None = None, meta: dict | None = None) -> ChatResult:
        body = {
            "model": self.model,
            "messages": messages,
            "stream": False,
            "think": self.cfg.get("think", False),
            "options": {
                "temperature": self.cfg.get("temperature", 0.2),
                "seed": self.cfg.get("seed", 7),
                "num_ctx": self.cfg.get("num_ctx", 16384),
                "num_predict": self.cfg.get("num_predict", 4096),
            },
        }
        if json_schema is not None:
            body["format"] = json_schema
        if tools:
            body["tools"] = tools

        key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
        cache_file = self.cache_dir / f"{key}.json"
        if self.use_cache and cache_file.exists():
            result = ChatResult(**json.loads(cache_file.read_text()))
            result.cached = True
        else:
            result = self._send(body)
            cache_file.write_text(json.dumps(asdict(result)))
        if json_schema is not None and result.data is None:
            result.data = _parse_json(result.text)
        self._log(result, meta)
        return result

    # ---- internals --------------------------------------------------------
    def _send(self, body: dict, attempts: int = 3) -> ChatResult:
        last_error = None
        for attempt in range(attempts):
            try:
                start = time.time()
                r = requests.post(self.url, json=body,
                                  timeout=self.cfg.get("request_timeout_seconds", 900))
                r.raise_for_status()
                reply = r.json()
                msg = reply.get("message", {})
                return ChatResult(
                    text=msg.get("content", ""),
                    tool_calls=msg.get("tool_calls", []) or [],
                    tokens_in=reply.get("prompt_eval_count", 0),
                    tokens_out=reply.get("eval_count", 0),
                    seconds=round(time.time() - start, 2),
                )
            except requests.ConnectionError as e:
                last_error = e
                hint = " Is Ollama running? Start it with scripts/start_ollama.sh."
                if attempt == attempts - 1:
                    raise LLMError(f"Cannot reach {self.url}.{hint}") from e
            except requests.RequestException as e:
                last_error = e
            time.sleep(2 ** attempt)
        raise LLMError(f"Model call failed after {attempts} attempts: {last_error}")

    def _log(self, result: ChatResult, meta: dict | None) -> None:
        line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": self.model,
                "tokens_in": result.tokens_in, "tokens_out": result.tokens_out,
                "seconds": result.seconds, "cached": result.cached, **(meta or {})}
        with self.log_path.open("a") as f:
            f.write(json.dumps(line) + "\n")


def _parse_json(text: str) -> dict | None:
    """Read JSON from a reply, even if the model wrapped it in ``` fences."""
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("\n") + 1:] if "\n" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


class FakeLLM:
    """Stand-in model for tests. `answer(messages, meta)` returns a dict
    (used as the JSON reply) or a string (used as the text reply)."""

    def __init__(self, answer: Callable[[list, dict], object], model: str = "fake"):
        self.answer = answer
        self.model = model
        self.calls = []

    def chat(self, messages, json_schema=None, tools=None, meta=None) -> ChatResult:
        self.calls.append({"messages": messages, "meta": meta or {}})
        out = self.answer(messages, meta or {})
        if isinstance(out, dict):
            return ChatResult(text=json.dumps(out), data=out, tokens_in=100,
                              tokens_out=50, seconds=0.01)
        return ChatResult(text=str(out), data=_parse_json(str(out)) if json_schema else None,
                          tokens_in=100, tokens_out=50, seconds=0.01)
