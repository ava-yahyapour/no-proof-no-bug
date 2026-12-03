# Experiment scores

| System | Precision | Recall | F1 | Clean FPR | Coverage | Execution success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| full_no_coverage | 1.000 | 0.176 | 0.300 | 0.000 | 0.419 | 0.355 |
| full_no_rag | 1.000 | 0.059 | 0.111 | 0.000 | 0.323 | 0.387 |
| full_pipeline | 1.000 | 0.176 | 0.300 | 0.000 | 0.419 | 0.355 |
| full_retry | 1.000 | 0.176 | 0.300 | 0.000 | 0.452 | 0.355 |
| llm_only | 0.484 | 0.882 | 0.625 | 1.000 | 0.000 | n/a |
| llm_plus_tests | 0.571 | 0.235 | 0.333 | 0.214 | 0.419 | 0.355 |
| pylint | 0.714 | 0.294 | 0.417 | 0.071 | 0.000 | n/a |
| ruff | 0.000 | 0.000 | 0.000 | 0.000 | 0.000 | n/a |

Intervals in `metrics.json` are percentile 95% bootstrap intervals over cases.
Paired differences use the same resampled cases as `llm_only`.
