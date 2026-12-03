# Error categories

| System | False findings | Inconclusive tests | Wrong oracles | Environment failures |
| --- | ---: | ---: | ---: | ---: |
| full_no_coverage | 0 | 24 | 4 | 0 |
| full_no_rag | 0 | 23 | 7 | 0 |
| full_pipeline | 0 | 24 | 4 | 0 |
| full_retry | 0 | 23 | 5 | 0 |
| llm_only | 16 | 0 | 0 | 0 |
| llm_plus_tests | 3 | 24 | 4 | 0 |
| pylint | 2 | 0 | 0 | 0 |
| ruff | 0 | 0 | 0 | 0 |

Categories are mutually exclusive per selected test attempt. False findings are
counted separately from execution outcomes using the benchmark labels.
