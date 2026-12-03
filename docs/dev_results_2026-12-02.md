# Balanced development result — December 2, 2026

## Scope

This is a development result, not the frozen final experiment. It uses 15
cases: 5 reproduced real bugs, 5 controlled inserted bugs, and 5 clean commits
across `thefuck` and PySnooper. Qwen 3.5 4B generated exactly one review
finding per case. The same saved model outputs were used for every system.

After the run, a verifier correction mapped changed continuation lines in a
multiline Python statement to the statement's executable start line. Only
tests whose saved coverage result was false were replayed; Qwen was not called
again. This changed `inserted_002` from inconclusive to supported because its
test passed before, failed after, and executed the changed multiline `return`.

## Corrected scores

| System | Precision | Recall | F1 | Clean FPR | Verification coverage | Execution success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `llm_only` | 0.667 | 1.000 | 0.800 | 1.000 | 0.000 | n/a |
| `llm_plus_tests` | 1.000 | 0.500 | 0.667 | 0.000 | 0.600 | 0.533 |
| `full_pipeline` | 1.000 | 0.200 | 0.333 | 0.000 | 0.600 | 0.533 |
| `full_retry` | 1.000 | 0.200 | 0.333 | 0.000 | 0.733 | 0.733 |
| `full_no_coverage` | 1.000 | 0.200 | 0.333 | 0.000 | 0.600 | 0.533 |
| `full_no_rag` | 0.000 | 0.000 | 0.000 | 0.000 | 0.333 | 0.533 |

The primary precision result improves from 0.667 for `llm_only` to 1.000 for
the full pipeline, and the clean false-positive rate falls from 1.000 to 0.000.
The cost is severe recall loss: the full pipeline proves 2 of 10 bugs, while
Qwen identifies all 10 labelled locations. Its F1 therefore falls from 0.800
to 0.333.

The paired precision difference is +0.333, but its 95% case-bootstrap interval
is [-0.733, 0.533], so the 15-case set is too small to call that difference
statistically conclusive. The clean-FPR difference is -1.000 on this set. These
development cases support the mechanism and expose the tradeoff; they do not
justify a general final claim.

The execution-only ablation is important: `llm_plus_tests` also reaches 1.000
precision and retains 0.500 recall. On this small development set it is more
balanced than the strict differential pipeline. The final report must include
that comparison rather than attributing the entire gain to differential
evidence.

## Error analysis

For `full_pipeline`, the automated mutually exclusive counts are:

- 10 inconclusive generated tests;
- 3 wrong oracles;
- 0 environment failures;
- 0 false findings in the final verified output.

For `llm_only`, all five clean changes receive a false finding. The verifier
filters all five. The two supported findings are `inserted_001` and
`inserted_002`; both have direct before-pass/after-fail evidence and changed
statement coverage.

The main improvement target is now test generation, not loosening the
verifier: correct project imports, faithful dependency mocks, complete parsed
inputs, and exact expected values. Prompt changes must use only development
projects and stop before a separate project-based final split.

## Reproduction identifiers

- Model: `qwen3.5:4b`
- Runner configuration hash: `6165ae94`
- Starting Git commit: `8c5b5a6`
- Instances SHA-256:
  `f5081a3ee9477d06854a81c1fea43126d828b8a09f446e363f7c3aeebfb084c2`
- Labels SHA-256:
  `9ed6ca629f5aadcc34c5b321ef026251ac87ef86e786720870b3ceb54b49049e`
- Configuration overlay SHA-256:
  `06428cf584bcfccba7c0e1e69d2af4cff61ea374dd208e3fe96f0e5b38b9d4f4`
- Original run: `qwen35-4b-dev-15`
- Coverage-corrected replay: `qwen35-4b-dev-15-coveragefix`
