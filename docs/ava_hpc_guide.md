# Ava's guide: running the pipeline on the HPC

This guide covers tasks A1 to A8 of the plan. The code for A2 to A8 is
already in this repository and tested with a fake model. What is left for
you is to run it with a real model on the HPC, read the code, and post the
numbers.

Allow about 2 hours the first time. Parts 1 to 3 use a CPU computer (no GPU
hours); only part 4 uses the A100.

## What is already built

| Task | File | What it does |
| --- | --- | --- |
| A1 | `experiments/speed_test.py` | times one review per model |
| A2 | `llm_pipeline/llm_client.py` | talks to Ollama; cache, log, retries, fake model for tests |
| A3 | `tests/fixtures/build_toy_cases.py`, `llm_pipeline/fake_verify.py` | 6 practice changes; a stand-in verifier with the plan's verdict rules |
| A4 | `llm_pipeline/reviewer.py`, `llm_pipeline/baselines.py` | Qwen alone (`llm_only`); ruff and pylint |
| A5 | `llm_pipeline/rag.py` | finds related tests, code and README sections with BM25 |
| A6 | `llm_pipeline/test_generator.py` | one test per finding; one retry with the verifier's reason |
| A7 | `experiments/run_pipeline.py` | runs the stages and builds all 8 systems' outputs |
| A8 | same file, plus `scripts/run_pipeline.sbatch` | restarts where it stopped; `--part`; `--workers`; batch job |

The prompts are plain text files in `llm_pipeline/prompts/`, so you can
improve them without touching code.

## Part 1. Get the code onto the HPC (CPU session, 20 minutes)

1. Turn on the VPN and open https://ood.burst.hpc.nyu.edu/.
2. Interactive Apps, Jupyter: account `csci_ga_3033_91-2026fa`, partition
   `n2c48m24`, 2 hours. Launch, then Connect.
3. File, New, Terminal.
4. Make a GitHub access token, since the repository is private: on
   github.com go to Settings, Developer settings, Personal access tokens,
   Fine-grained tokens, Generate new token. Give it access to
   `execution-verified-review` with "Contents: Read and write". Copy it.
5. Download the code (paste the token when asked for a password):
   ```bash
   mkdir -p /scratch/$USER/project && cd /scratch/$USER/project
   git clone https://github.com/ava-yahyapour/execution-verified-review.git
   cd execution-verified-review
   git config --global credential.helper store   # remembers the token
   git config --global user.name "Ava Yahyapour"
   git config --global user.email "<your NYU email>"
   ```
6. Make a private Python environment and install the packages:
   ```bash
   python3 --version                       # needs 3.10 or newer
   python3 -m venv /scratch/$USER/venv
   source /scratch/$USER/venv/bin/activate
   pip install -r requirements.txt
   echo 'source /scratch/$USER/venv/bin/activate' >> ~/.bashrc
   ```
   If `python3` is older than 3.10 or `venv` fails, post the error in the
   plan's updates table and ask Claude; the fallback is a Python container.

## Part 2. Check everything works without a model (CPU, 5 minutes)

```bash
python tests/fixtures/build_toy_cases.py
python -m pytest -q
python experiments/run_pipeline.py --fake-model
```

You should see `17 passed`, then six lines like `case_001: 1 suspected,
1 supported`. The fake model gives prepared answers, so this only checks the
plumbing. Look at the results:

```bash
ls results/runs/fake-scripted/
head -c 600 results/runs/fake-scripted/full_pipeline.jsonl
```

`llm_only` reports a bug in the clean change `case_002`; `full_pipeline`
removes it because its test passes after the change. That is the whole idea
of the project in one example.

## Part 3. Download Ollama and the models (CPU, 20 minutes)

If you already did this during the HPC test, skip to step 3.

1. ```bash
   cd /scratch/$USER/project
   singularity pull docker://ollama/ollama
   cd execution-verified-review
   ```
2. Tell Ollama where to keep models, and make `ollama` a short command:
   ```bash
   echo 'export OLLAMA_MODELS=/scratch/$USER/ollama_models' >> ~/.bashrc
   echo 'alias ollama="singularity exec --nv /scratch/$USER/project/ollama_latest.sif ollama"' >> ~/.bashrc
   source ~/.bashrc
   ```
3. Start Ollama and download three models (the 27B one is 17 GB):
   ```bash
   source scripts/start_ollama.sh
   ollama pull qwen3.5:4b
   ollama pull qwen3.5:9b
   ollama pull qwen3.6:27b
   ollama show qwen3.6:27b        # "tools" should appear under Capabilities
   ```
4. Try the 4B model on the CPU, twice (keep the second numbers):
   ```bash
   python experiments/speed_test.py qwen3.5:4b
   python experiments/speed_test.py qwen3.5:4b
   ```
5. Stop: `pkill -f "ollama serve"`, then Delete the session in OOD.

## Part 4. Real runs on the A100 (about 40 minutes of GPU)

Only open the GPU session when you are ready to run, and delete it as soon
as you finish. An idle GPU is shut down after 20 minutes.

1. Launch Jupyter with partition `c12m85-a100-1`, 1 hour (1 GPU if asked).
2. Terminal:
   ```bash
   cd /scratch/$USER/project/execution-verified-review
   nvidia-smi
   source scripts/start_ollama.sh
   ```
3. Task A1, speed test. Run each line twice and keep the second result:
   ```bash
   python experiments/speed_test.py qwen3.5:9b
   python experiments/speed_test.py qwen3.6:27b
   python experiments/speed_test.py qwen3.6:27b --think
   ```
   Every result is also saved in `results/speed_tests.jsonl`.
4. Choose the model: the strongest one that reviews the sample in about
   30 seconds or less with thinking off. Then run the whole pipeline on the
   six practice changes with it (replace the model if you chose another):
   ```bash
   python experiments/run_pipeline.py --model qwen3.6:27b --workers 3
   ```
5. Look at what the real model did:
   ```bash
   python - <<'EOF'
   import json, glob
   for system in ["llm_only", "llm_plus_tests", "full_pipeline", "full_retry", "full_no_rag"]:
       rows = [json.loads(l) for l in open(glob.glob(f"results/runs/qwen3.6_27b/{system}.jsonl")[0])]
       print(f"{system:15s}", {r["instance_id"]: len(r["findings"]) for r in rows})
   EOF
   ```
   The right answers: cases 001, 003, 005 and 006 have one bug each; 002
   and 004 have none. Read one full record, for example
   `results/stages/qwen3.6_27b/case_001.json`: the finding, the test the
   model wrote, the examples RAG gave it, and the verifier's reason.
6. Stop: `pkill -f "ollama serve"`, then Delete the session.

Later, for long runs, use a background job instead of a Jupyter session:
`sbatch scripts/run_pipeline.sbatch` (see the comments at its top).

## Part 5. Save your work to GitHub

Model answers and stage files stay on the HPC (they are large and listed
in `.gitignore`). Save code changes, your speed numbers and notes:

```bash
git checkout -b ava/a1-results
git add results/speed_tests.jsonl docs/
git commit -m "A1 speed test results"
git push -u origin ava/a1-results
```

Then open a pull request on github.com. Mahdi reviews only changes to
`shared/` and `configs/`.

## Part 6. Post in the plan (section 11)

- A1 table: model, think on or off, tokens in, tokens out, seconds, tokens
  per second, whether the answer was sensible.
- The model you chose.
- Part 4 step 5: how many findings each system kept per practice case.
- Anything that failed, with the exact error message.

## Read the code in this order (to learn it)

1. `shared/schemas.py`: the four formats. Everything else passes these around.
2. `llm_pipeline/llm_client.py`: one model call; how the cache and log work.
3. `llm_pipeline/prompts/` and `llm_pipeline/reviewer.py`: how a prompt is built
   and how a JSON answer is checked.
4. `llm_pipeline/rag.py`: chunks, BM25, the bonus for tests that call the
   changed function.
5. `llm_pipeline/fake_verify.py`: the verdict rules (`decide`), and how a
   pytest report becomes passed, failed, crashed or broken_test.
6. `experiments/run_pipeline.py`: `process` (the stages) and `keep` (the rule
   each system applies).

For each file, a good question for Claude is: "Here is <file>. Explain it
line by line for a beginner, then give me one small change to try that
would teach me how it works."

## What still depends on Mahdi

- His real verifier (`verification/differential.py`) with the same two
  functions. Then set `verifier: real` in `configs/default.yaml`.
- His practice and final sets (`benchmark/instances/dev.jsonl` and
  `test.jsonl`). Then run with `--instances benchmark/instances/dev.jsonl`.
  Task A9 (improving the prompts) uses his practice set.
