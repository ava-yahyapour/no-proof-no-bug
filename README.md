# no-proof-no-bug

An LLM code reviewer that reports a bug only when it can prove it with a test.

**A joint course project by [Ava Yahyapour](https://github.com/ava-yahyapour) and [Mahdi Arab Loodaricheh](https://github.com/mahdyar97).**

CSCI-GA 3033-091, Fall 2026.

An LLM reviews a Python code change and lists suspected bugs. For each one it
writes a pytest test, and a verifier runs that test on the code before and
after the change. A bug is kept only if its test passes before, fails after,
and runs the changed lines. We measure whether this makes reports more
precise than the same model reviewing alone (system `llm_only`).

**Final report:** [`docs/no-proof-no-bug-report.pdf`](docs/no-proof-no-bug-report.pdf)

## Project status

The frozen experiment is complete. All 100 cases ran under the same capped
protocol with zero pipeline errors: 31 project-disjoint practice cases and 69
held-out final cases. The final artifacts, stage records, system outputs,
bootstrap intervals, charts, and error categories are committed under
`results/real_practice/` and `results/real_final/`.

The selected local model was `qwen3.5:4b` (Ollama model ID `7f3251fa6878`),
served by Ollama 0.40.19 with MLX. Runs used `think=false`, temperature 0.2,
seed 7, a 16,384-token context, a 4,096-token output ceiling, and one worker.
The output ceiling prevents pathological generations and is recorded in every
completed run's `settings.json`.


## Requirements

- Python 3.11 or newer for the pipeline and development tests.
- Docker Desktop for the real verifier. Generated tests run with no network,
  one CPU, a 2 GB memory limit, a process limit, and read-only container files.
- Ollama and the model named in `configs/default.yaml` for real LLM runs.
- About 2 GB of free memory for one verifier container, plus the model's memory.

The software and local model are free; this project makes no paid API calls.

## Install and test (no model needed)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python tests/fixtures/build_toy_cases.py         # builds the 6 practice changes
python -m pytest -q                              # all tests
python experiments/run_pipeline.py --fake-model  # whole pipeline with scripted answers
```

The fake-model command is a deterministic smoke test, not an experiment result.

## One-command demo

The offline smoke demonstration uses the six practice changes:

```bash
python main.py --case case_001 --config configs/default.yaml --fake-model
```

The real demonstration uses Mahdi's local benchmark workspace and Docker image:

```bash
python main.py --case case_001
```

It prints the diff, suspected bug, retrieved examples, generated test,
before/after evidence, changed-line coverage, and the final verified report.
With a real model, see `docs/ava_hpc_guide.md` for Ollama and HPC setup.

For a presentation using the completed frozen benchmark, show a rejected false
alarm, a verified bug, and a wrong-oracle failure. These commands reuse saved
stages, so they do not depend on live model generation:

```bash
python main.py --case clean_005 --config configs/real_practice.yaml \
  --results-dir results/real_practice --run-name qwen-practice-cap4096
python main.py --case inserted_008 --config configs/real_practice.yaml \
  --results-dir results/real_practice --run-name qwen-practice-cap4096
python main.py --case clean_025 --config configs/real_final.yaml \
  --results-dir results/real_final --run-name qwen-final-cap4096
```

`clean_005` is filtered because the test passes on both versions;
`inserted_008` is supported because its test passes before and crashes after
while covering the changed line; `clean_025` demonstrates the main limitation:
execution can validate a generated assertion even when its expected behavior
is wrong.

The complete frozen-run analysis is in
[`docs/final_results_2026-12-03.md`](docs/final_results_2026-12-03.md).

## Interactive web demo

The live web interface accepts one Python file before and after a change. It
shows every Qwen finding under **LLM only**, then shows whether our pipeline's
generated test actually proves each finding with before/after execution and
changed-line coverage.

```bash
docker build -t no-proof-no-bug-demo:py3.11 web_demo  # one-time setup
python -m web_demo.server
```

Open <http://127.0.0.1:8080>. Ollama and Docker Desktop must be running. The
demo image has no network access while it executes submitted and generated
code. See [`web_demo/README.md`](web_demo/README.md) for details.

## Local five-case benchmark pilot

Mahdi's reproduced BugsInPy cases and real Docker verifier are available
through `configs/real_pilot.yaml`. The benchmark workspaces and Docker images
are local prerequisites and are intentionally not committed.

```bash
source .venv/bin/activate
python experiments/run_pipeline.py --config configs/real_pilot.yaml --limit 1
```

Increase or remove `--limit` only after the one-case run succeeds. HPC is not
required for verifier development or this pilot; it is useful for the larger
real-model experiment matrix. The measured December 2 pilot and its error
analysis are recorded in `docs/pilot_results_2026-12-02.md`.

## Benchmark validation

The public records are committed; the larger source checkout and case
workspaces are ignored because they are rebuildable and contain many files.

```bash
# Schema/pairing checks in a fresh clone
python benchmark/validate.py --set dev --allow-missing-workspaces
python benchmark/validate.py --set practice --allow-missing-workspaces
python benchmark/validate.py --set final --allow-missing-workspaces

# Full leakage, workspace, and recorded-diff checks on the benchmark machine
python benchmark/validate.py --set dev --json results/benchmark_validation.json
```

To rebuild a BugsInPy case, first clone BugsInPy below `vendor/BugsInPy`, then
run `python benchmark/bugsinpy_loader.py --help`. The loader supports an
offline/reuse mode so existing repositories and images do not require network
access. `benchmark/mutate.py` constructs and repeatedly tests controlled
single-change defects; `benchmark/clean_changes.py` screens clean commits and
verifies their full suites before and after. See `benchmark/README.md` for the
commands and case construction rules.

## Experiments and scores

Every run saves restartable stage records and one File 3 JSONL per system.

```bash
python experiments/run_pipeline.py \
  --config configs/real_pilot.yaml \
  --run-name qwen-pilot

python experiments/score.py \
  --run-dir results/real_pilot/runs/qwen-pilot \
  --stages-dir results/real_pilot/stages/qwen-pilot \
  --instances benchmark/instances/pilot_5.jsonl \
  --labels benchmark/labels/pilot_5.jsonl \
  --output-dir results/real_pilot/scores/qwen-pilot
```

The score command creates:

- `metrics.json`: metrics, 95% bootstrap intervals, and paired differences
  against `llm_only`;
- `metrics.csv` and `results.md`: tables for analysis and the report;
- `error_categories.csv` and `error_categories.md`: false findings,
  inconclusive tests, wrong oracles, and environment failures by system;
- `precision_recall.svg` and `time_precision.svg`: required comparison charts.

Metrics include precision, manually corrected precision, recall, F1, clean-case
false-positive rate, changed-line verification coverage, execution success,
seconds per case, and tokens per case. A metric is reported as `n/a` when its
required case type is absent, such as clean false-positive rate on an all-bug
pilot. Human corrections use `docs/manual_labels.csv`.

The measured 15-case development comparison is documented in
`docs/dev_results_2026-12-02.md`. It shows the intended precision/false-alarm
benefit and the current recall cost; it is not presented as a final result.

The 100-case benchmark is frozen and complete. Use
`configs/real_practice.yaml` for the 31-case practice set and
`configs/real_final.yaml` for the 69-case held-out final set. The sets are
project-disjoint; hashes and construction decisions are recorded in
`benchmark/freeze_manifest.json` and
`docs/benchmark_freeze_2026-12-02.md`.

```bash
# Reproduce the completed practice run.
python experiments/run_pipeline.py \
  --config configs/real_practice.yaml \
  --run-name qwen-practice-cap4096 --workers 1

# Reproduce the completed held-out final run with identical model settings.
python experiments/run_pipeline.py \
  --config configs/real_final.yaml \
  --run-name qwen-final-cap4096 --workers 1

python experiments/score.py \
  --run-dir results/real_final/runs/qwen-final-cap4096 \
  --stages-dir results/real_final/stages/qwen-final-cap4096 \
  --instances benchmark/instances/final.jsonl \
  --labels benchmark/labels/final.jsonl
```

## Held-out final results

| System | Precision | Recall | F1 | Clean FPR |
| --- | ---: | ---: | ---: | ---: |
| LLM only | 0.594 | 0.953 | 0.732 | 1.000 |
| LLM + generated tests | **0.833** | 0.349 | 0.492 | 0.115 |
| Full pipeline | 0.750 | 0.070 | 0.128 | **0.038** |
| Full pipeline + retry | **0.833** | 0.116 | 0.204 | **0.038** |

Execution evidence substantially reduces false alarms and improves precision,
but the strict verifier loses too much recall to beat LLM-only on F1. The
strongest balanced variant in this experiment is `llm_plus_tests`: its paired
precision gain over LLM-only is 0.239, with a 95% bootstrap interval of
approximately [0.069, 0.407]. This is a mixed result, not a claim that the full
pipeline is universally better.

See `docs/final_results_2026-12-03.md` for every system, confidence intervals,
cost, failure categories, and the `clean_025` wrong-oracle analysis. The exact
machine-readable results are in
`results/real_final/runs/qwen-final-cap4096/scores/`.

## Expected outputs and measured checks

- `python -m pytest -q` completes in about 20 seconds on the development Mac.
- A direct Docker verification of pilot `case_001` took about 2 seconds after
  its image was built: before passed, after crashed, changed line 15 covered,
  verdict supported.
- On the 69-case held-out run, `llm_only` used about 4.72 seconds and 1,074
  tokens per case; the full pipeline used about 24.15 seconds and 4,749 tokens
  per case; the retry variant used about 40.82 seconds and 8,538 tokens per
  case. These are model and verifier accounting totals, not wall-clock
  throughput estimates.

## Troubleshooting

- **Ollama connection refused:** start Ollama and confirm its URL matches
  `model_url` in the config.
- **Model missing:** pull the exact model recorded in the frozen configuration.
- **Docker daemon unavailable:** start Docker Desktop and rerun only the failed
  case; stage results already completed are retained.
- **Docker image missing:** rebuild the case with `benchmark/bugsinpy_loader.py`.
- **BugsInPy metadata test skipped:** place the optional checkout at
  `vendor/BugsInPy`; all self-contained tests still run in a fresh clone.
- **Interrupted experiment:** rerun the same command and run name. Completed
  stage records are skipped.

## Current limitations

- The frozen 100-case benchmark contains 30 reproduced real bugs, 30 controlled
  inserted bugs, and 40 hand-reviewed clean changes across seven projects. The
  proposal's documented reproduction fallback was used because only 30 real
  cases met the repeatability and isolation rules.
- The strict full pipeline improves the clean-case false-positive rate but has
  low held-out recall (0.070) and F1 (0.128); it does not beat LLM-only overall.
- Differential execution cannot detect a semantically wrong oracle when a
  generated test faithfully asserts that wrong expectation. `clean_025` is the
  observed held-out example.
- The current evaluation is limited to Python changes reproducible in Docker.
- Generated tests can still be inconclusive because of bad imports, wrong
  expected values, timeouts, missing changed-line coverage, or environment
  failures; these outcomes are reported rather than treated as proof.
