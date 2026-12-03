# Practice-set development log

Record each prompt or setting change before the final freeze. Change only one
factor per round and never inspect final-project labels while tuning.

| Round | Date | Model/version | Change | Practice metrics | Decision |
| ---: | --- | --- | --- | --- | --- |
| 0 | 2026-12-02 | `qwen3.5:4b` | One-case end-to-end baseline with the real verifier | 1 plausible review finding; 0 supported | Keep as a diagnostic baseline; generated input and oracle were incomplete. |
| 1 | 2026-12-02 | `qwen3.5:4b` | Show the whole changed function, require all preconditions, and return execution exceptions to the retry prompt | Five real-bug cases: `llm_only` recall 1.00; `full_pipeline` recall 0.00; 2/5 tests retained by `llm_plus_tests` | Keep richer feedback; inspect failure categories before another prompt change. |
| 2 | 2026-12-02 | `qwen3.5:4b` | Identify enclosing classes, require class-method calls and exact behavioral assertions, and give the container writable cache directories | Five real-bug cases: same review/verified metrics; one environment failure became a model-generated mock failure | Keep the executor fix and class context. Stop prompt tuning on this tiny all-bug pilot to avoid overfitting. |
| 3 | 2026-12-02 | `qwen3.5:4b` | Run the unchanged prompts on the balanced 15-case development set | `llm_only`: P 0.667/R 1.000; `full_pipeline`: P 1.000/R 0.100 before coverage correction | Keep the prompts; inspect verifier evidence before any new tuning. |
| 4 | 2026-12-02 | `qwen3.5:4b` | Correct multiline-statement coverage and replay only saved false-coverage tests; no LLM calls | `full_pipeline`: P 1.000/R 0.200/F1 0.333; clean FPR 0.000 | Keep the verifier correction. Next work targets generated-test quality on development projects only. |

These are development-pilot results, not final experiment results. The pilot
contains no clean cases, so clean-case false-positive rate is unavailable.
Detailed outcomes and failure categories are in
`docs/pilot_results_2026-12-02.md`. The balanced development result is in
`docs/dev_results_2026-12-02.md`.

Current pilot provenance:

- configuration hash recorded by the runner: `d10c1ab5`;
- starting Git commit: `4008052`;
- frozen `pilot_5` instances SHA-256:
  `9c936c410b33b5eddfc7b8f34663b729292a6af89eda7fe43ffc7c78457477fe`;
- frozen `pilot_5` labels SHA-256:
  `0b3ebfe6451eae5c43e42e8bea7dbbce7354a41759d36d933329951a431d0eea`;
- real-pilot overlay SHA-256:
  `d8f182b9245fec4a8e3dc1df2c9734f6ac36cdc6a9402f7691e9b13ee06e13b5`.

The final entry must record the exact `ollama show` output, configuration hash,
Git commit, dataset tag, and reason no further tuning was performed.
