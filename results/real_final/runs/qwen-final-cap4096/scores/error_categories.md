# Error categories

| System | False findings | Inconclusive tests | Wrong oracles | Environment failures |
| --- | ---: | ---: | ---: | ---: |
| full_no_coverage | 1 | 53 | 12 | 0 |
| full_no_rag | 1 | 49 | 14 | 0 |
| full_pipeline | 1 | 53 | 12 | 0 |
| full_retry | 1 | 48 | 15 | 0 |
| llm_only | 28 | 0 | 0 | 0 |
| llm_plus_tests | 3 | 53 | 12 | 0 |
| pylint | 2 | 0 | 0 | 0 |
| ruff | 0 | 0 | 0 | 0 |

Categories are mutually exclusive per selected test attempt. False findings are
counted separately from execution outcomes using the benchmark labels.
