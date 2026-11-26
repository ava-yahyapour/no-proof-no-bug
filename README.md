# no-proof-no-bug

An LLM code reviewer that reports a bug only when it can prove it with a test.

CSCI-GA 3033-091, Fall 2026. Ava Yahyapour and Mahdi Arab Loodaricheh.

An LLM reviews a Python code change and lists suspected bugs. For each one it
writes a pytest test, and a verifier runs that test on the code before and
after the change. A bug is kept only if its test passes before, fails after,
and runs the changed lines. We measure whether this makes reports more
precise than the same model reviewing alone (system `llm_only`).

## Folders

| Folder | Owner | What it holds |
| --- | --- | --- |
| `llm_pipeline/` | Ava | model client, reviewer, ruff/pylint baselines, RAG, test writer, practice verifier |
| `experiments/` | both | `run_pipeline.py`, `speed_test.py` (Ava); scoring (Mahdi) |
| `benchmark/`, `verification/` | Mahdi | test set builder, real verifier, metrics |
| `shared/schemas.py` | both | the four file formats the two parts exchange |
| `configs/default.yaml` | both | all settings |
| `tests/` | both | `python -m pytest` runs everything |
| `docs/` | both | guides and notes |

## Quick start (no model needed)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python tests/fixtures/build_toy_cases.py         # builds the 6 practice changes
python -m pytest -q                              # all tests
python experiments/run_pipeline.py --fake-model  # whole pipeline with scripted answers
```

With a real model, see `docs/ava_hpc_guide.md`.
