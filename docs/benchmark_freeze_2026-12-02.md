# Benchmark freeze — December 2, 2026

The benchmark is frozen at 100 cases across seven Python projects:

| Kind | Cases |
| --- | ---: |
| Reproduced real bugs | 30 |
| Controlled inserted bugs | 30 |
| Hand-reviewed clean changes | 40 |

The proposal's primary target was 40 real, 20 inserted, and 40 clean cases. Its
documented fallback permits at least 25 reproduced real bugs when upstream
reproduction is infeasible and replacing the shortfall with controlled
insertions. Thirty real cases met the acceptance rules, so the frozen benchmark
uses 30 real and 30 inserted bugs while retaining all 40 clean negatives.

Every bug case passed twice on `before` and failed twice on `after` in a
network-disabled Docker container. Real-bug attempts are recorded in
`reproduction_attempts.csv`; mutation selection is in `mutation_attempts.csv`.
All eight mutation families in the proposal are represented.

Every clean case passed its configured suite twice before and twice after.
Manual diff review removed version-only changes, likely bug corrections, and
later-reversed behavior pairs even when their suites passed. The complete
selection history is in `clean_change_attempts.csv`; the final 100 decisions are
in `hand_check.csv`.

Tqdm uses two documented environment-only exclusions: its non-TTY CLI byte/text
test and an ARM/container timing assertion. Tornado uses its native runner (1,147
tests at the compatible revision). Cookiecutter's declared test dependencies
are pinned in its case image. No benchmark test has external network access.

## Frozen project split

| Split | Projects | Real | Inserted | Clean | Total |
| --- | --- | ---: | ---: | ---: | ---: |
| Practice | PySnooper, Cookiecutter | 7 | 10 | 14 | 31 |
| Final | thefuck, Tqdm, Tornado, HTTPie, youtube-dl | 23 | 20 | 26 | 69 |

This 31/69 grouping was chosen instead of an exact 30/70 grouping because it
keeps projects disjoint while giving the practice set enough bugs and clean
changes to measure both recall and false positives. Prompt or threshold changes
must use practice only. The final projects must remain untouched until the
configuration is frozen.

Exact SHA-256 hashes are stored in `benchmark/freeze_manifest.json`. Validation
at freeze time reported:

```text
dev:      100 instances, 0 errors, 0 warnings
practice:  31 instances, 0 errors, 0 warnings
final:     69 instances, 0 errors, 0 warnings
```

Final Qwen scores are not claimed in this document; they must come from the
frozen `configs/real_final.yaml` run and be reported even if the hypothesis is
not supported.
