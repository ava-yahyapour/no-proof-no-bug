# Experiment scores

| System | Precision | Recall | F1 | Clean FPR | Coverage | Execution success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| full_no_coverage | 0.750 | 0.070 | 0.128 | 0.038 | 0.246 | 0.275 |
| full_no_rag | 0.833 | 0.116 | 0.204 | 0.038 | 0.203 | 0.333 |
| full_pipeline | 0.750 | 0.070 | 0.128 | 0.038 | 0.246 | 0.275 |
| full_retry | 0.833 | 0.116 | 0.204 | 0.038 | 0.261 | 0.391 |
| llm_only | 0.594 | 0.953 | 0.732 | 1.000 | 0.000 | n/a |
| llm_plus_tests | 0.833 | 0.349 | 0.492 | 0.115 | 0.246 | 0.275 |
| pylint | 0.333 | 0.023 | 0.043 | 0.077 | 0.000 | n/a |
| ruff | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | n/a |

Intervals in `metrics.json` are percentile 95% bootstrap intervals over cases.
Paired differences use the same resampled cases as `llm_only`.
