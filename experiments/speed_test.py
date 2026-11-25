"""Task A1: how fast is each model, and are its answers sensible?

Sends one 100-line Python file to the model and prints tokens in, tokens out,
seconds and tokens per second, plus the start of the answer.
Run each model twice and keep the second run (the first includes loading it).

Usage:
  python experiments/speed_test.py qwen3.5:4b
  python experiments/speed_test.py qwen3.6:27b --think
"""
import argparse
import json
import time
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
SAMPLE = HERE / "sample100.txt"  # first 100 lines of thefuck/utils.py (MIT license)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("model")
    ap.add_argument("--think", action="store_true", help="turn on Qwen's thinking mode")
    ap.add_argument("--url", default="http://localhost:11434")
    args = ap.parse_args()

    code = SAMPLE.read_text()
    prompt = ("List possible bugs in this Python code. "
              "For each, give the line number and one sentence.\n\n" + code)
    start = time.time()
    reply = requests.post(f"{args.url}/api/chat", json={
        "model": args.model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "think": args.think,
        "options": {"temperature": 0.2, "num_ctx": 16384},
    }, timeout=1800).json()
    total = time.time() - start

    tokens_in, tokens_out = reply.get("prompt_eval_count", 0), reply.get("eval_count", 0)
    speed = tokens_out / max(reply.get("eval_duration", 1) / 1e9, 1e-9)
    row = {"model": args.model, "think": args.think, "tokens_in": tokens_in,
           "tokens_out": tokens_out, "seconds": round(total, 1), "tokens_per_second": round(speed, 1)}
    print(json.dumps(row))
    print(reply["message"]["content"][:800])
    with (HERE.parent / "results" / "speed_tests.jsonl").open("a") as f:
        f.write(json.dumps(row) + "\n")


if __name__ == "__main__":
    (HERE.parent / "results").mkdir(exist_ok=True)
    main()
