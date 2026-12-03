# Frozen benchmark results (December 3, 2026)

## Protocol

The frozen benchmark contains 100 changes from seven projects: 30 real bugs,
30 inserted bugs, and 40 clean changes.  The project-disjoint split is:

- practice: 31 changes from PySnooper and cookiecutter;
- final: 69 held-out changes from thefuck, tqdm, tornado, httpie, and
  youtube-dl.

Both splits were run locally with Qwen 3.5 4B, Ollama 0.40.19 (MLX), one
worker, BM25 retrieval, one test per finding, one repair attempt, and the real
Docker differential verifier.  Model settings were `think=false`, temperature
0.2, seed 7, a 16,384-token context, and a 4,096-token output ceiling.

The output ceiling was added after an uncapped diagnostic run exposed an
Ollama generation that repeatedly exceeded the 900-second request timeout.
The longest successful uncapped response was 2,238 tokens, so 4,096 is above
every observed normal response.  Practice and final were both rerun from
scratch with the ceiling; uncapped partial runs are not included below.

All 100 capped cases completed, with zero pipeline errors.

## Practice results

| System | Precision | Recall | F1 | Clean FPR |
| --- | ---: | ---: | ---: | ---: |
| LLM only | 0.484 | 0.882 | 0.625 | 1.000 |
| Full pipeline | 1.000 | 0.176 | 0.300 | 0.000 |
| Full retry | 1.000 | 0.176 | 0.300 | 0.000 |

Practice was used only to check the frozen protocol and is not the primary
claim.

## Held-out final results

| System | Precision | Recall | F1 | Clean FPR | Verification coverage |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ruff | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 |
| Pylint | 0.333 | 0.023 | 0.043 | 0.077 | 0.000 |
| LLM only | 0.594 | 0.953 | 0.732 | 1.000 | 0.000 |
| LLM + generated tests | 0.833 | 0.349 | 0.492 | 0.115 | 0.246 |
| Full pipeline | 0.750 | 0.070 | 0.128 | 0.038 | 0.246 |
| Full no coverage | 0.750 | 0.070 | 0.128 | 0.038 | 0.246 |
| Full no RAG | 0.833 | 0.116 | 0.204 | 0.038 | 0.203 |
| Full retry | 0.833 | 0.116 | 0.204 | 0.038 | 0.261 |

The strongest balanced variant in this experiment is `llm_plus_tests`: it
raises precision by 0.239 over LLM-only, with a paired 95% bootstrap interval
of approximately [0.069, 0.407], while reducing the clean false-positive rate
from 1.000 to 0.115.  Its recall (0.349) and F1 (0.492) remain below LLM-only.

The strict full pipeline reduces clean false positives from 1.000 to 0.038,
but its recall falls to 0.070.  Its point precision improves to 0.750, but the
paired precision interval includes zero because the system keeps only four
findings.  The evidence therefore supports a precision/false-alarm benefit,
not an across-the-board accuracy improvement.

## Error analysis

The strict pipeline kept one false finding on `clean_025`.  Qwen claimed that
a Tornado docstring must say `Future` rather than `Awaitable`, then generated a
test that asserted those exact words.  The test passed before the change,
failed after it, and covered the changed lines, so the execution rule accepted
it.  The benchmark label is clean: `Awaitable` is the intended generalization.
This is an oracle error—execution can prove that code violates a generated
assertion, but it cannot prove that the assertion expresses the correct
requirement.

Most false negatives arise because generated tests are invalid, inconclusive,
or encode the wrong oracle.  Retry improves execution success from 0.275 to
0.391 and recall from 0.070 to 0.116, but it more than doubles model cost and
does not close the recall gap.

## Reproduction

```bash
python experiments/run_pipeline.py \
  --config configs/real_practice.yaml \
  --run-name qwen-practice-cap4096 --workers 1

python experiments/score.py \
  --run-dir results/real_practice/runs/qwen-practice-cap4096 \
  --labels benchmark/labels/practice.jsonl \
  --instances benchmark/instances/practice.jsonl \
  --stages-dir results/real_practice/stages/qwen-practice-cap4096

python experiments/run_pipeline.py \
  --config configs/real_final.yaml \
  --run-name qwen-final-cap4096 --workers 1

python experiments/score.py \
  --run-dir results/real_final/runs/qwen-final-cap4096 \
  --labels benchmark/labels/final.jsonl \
  --instances benchmark/instances/final.jsonl \
  --stages-dir results/real_final/stages/qwen-final-cap4096
```

The score directories contain machine-readable metrics, bootstrap intervals,
error categories, and SVG plots.

## Presentation demo

Use cached practice cases so the presentation does not depend on live model
generation:

```bash
python main.py --case clean_005 --config configs/real_practice.yaml \
  --results-dir results/real_practice --run-name qwen-practice-cap4096

python main.py --case inserted_008 --config configs/real_practice.yaml \
  --results-dir results/real_practice --run-name qwen-practice-cap4096
```

`clean_005` shows a plausible Qwen warning filtered because the test passes on
both versions.  `inserted_008` shows a verified regression: the generated test
passes before, crashes after, and covers the changed line.
