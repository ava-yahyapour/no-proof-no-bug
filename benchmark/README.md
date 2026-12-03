# Benchmark construction

The committed `dev.jsonl` files contain the five-case BugsInPy pilot. Each case
is a reconstructed code change from the fixed version (`before`) to the buggy
version (`after`), not a claim that the bug appeared in an original pull
request.

## Case acceptance rules

1. The hidden project test passes on `before` and fails on `after` twice.
2. The reviewer sees only the source diff and the `after` workspace.
3. The hidden test file and Git history are removed from both workspaces.
4. Docker records the Python version, dependencies, and test environment.
5. The source-only diff matches the actual before/after files.
6. IDs are unique and public instances pair exactly with private labels.

Use `python benchmark/validate.py` on the benchmark machine to enforce the
workspace, leakage, and diff checks. In a fresh clone, use
`--allow-missing-workspaces` to validate the committed portable records.

## Frozen pilot and expanding development set

- `pilot_5.jsonl`: the frozen five-real-bug split used for the December 2
  real-model pilot.
- `dev.jsonl`: 5 real bugs and 5 inserted bugs from BugsInPy project
  `thefuck`; 0 clean changes so far.

The ten-case development set is sufficient for integration testing, not for
final statistical claims. The accepted inserted cases cover flipped condition,
logic swap, wrong return, comparison swap, and missing statement. Each was
caught twice by an existing test after passing twice on the original code.
The planned final set adds inserted defects and size-matched clean changes,
splits by project, records failed reproduction attempts, and freezes the data
before final prompt tuning.

## Controlled inserted defects

`benchmark/mutate.py` uses LibCST so each candidate preserves the source file's
formatting. It lists the eight promised single-change families: comparison,
arithmetic, logic, flipped condition, off by one, slice boundary, wrong return,
and missing statement.

```bash
# List candidates in one function as JSONL. The input is never changed.
python benchmark/mutate.py vendor/project/pkg/core.py \
  --function calculate --relative-path pkg/core.py

# Run one existing test twice on the original and on every candidate.
python benchmark/mutate.py vendor/project/pkg/core.py \
  --function calculate --relative-path pkg/core.py \
  --project-root vendor/project \
  --image evcr-project:python \
  --hidden-test tests/test_core.py::test_calculate

# Write one accepted candidate to a separate staging file.
python benchmark/mutate.py vendor/project/pkg/core.py \
  --function calculate --relative-path pkg/core.py \
  --project-root vendor/project \
  --image evcr-project:python \
  --hidden-test tests/test_core.py::test_calculate \
  --candidate m0003 --write /tmp/core-mutated.py
```

The acceptance runner uses no network, one CPU, 2 GB RAM, a PID limit, a
read-only container filesystem, and timeouts. It accepts only repeatable
pytest status 1 failures; collection failures, timeouts, and infrastructure
failures are rejected. An accepted candidate still needs the standard
sanitized before/after workspaces and a hand check before it is appended to a
benchmark split. Use different mutation kinds and at most five cases per
project.

## Clean-change candidates

`benchmark/clean_changes.py` scans an existing local Git checkout. It keeps
commits that change 1--15 lines of non-test Python code and rejects commits
with a suspicious message or a later `fix`, `bug`, or `revert` commit touching
the same function within 60 days.

```bash
# List eligible commits without changing the checkout.
python benchmark/clean_changes.py vendor/project

# Include rejected candidates and their reasons for the audit log.
python benchmark/clean_changes.py vendor/project --include-rejected

# Verify the full suite twice on both revisions in the constrained container.
python benchmark/clean_changes.py vendor/project \
  --verify-commit COMMIT_PREFIX --image evcr-project:python
```

Only a commit whose full suite passes before and after is eligible. Check each
accepted clean change by hand and size-match the final clean-case distribution
to the bug-case distribution. The scanners do not append JSONL records or
overwrite checkouts automatically; this keeps a failed or unreviewed candidate
out of the frozen benchmark.

The real-bug reproduction audit is in `docs/reproduction_attempts.csv`; the
inserted-defect candidate audit is in `docs/mutation_attempts.csv`.

## Local-only material

- `vendor/BugsInPy/`: upstream benchmark and project repositories.
- `workspaces/<case>/before` and `workspaces/<case>/after`: sanitized code.
- Docker images named in `benchmark/labels/*.jsonl`.

These paths are deliberately ignored by Git. They must be retained or rebuilt
on the machine that runs the real verifier.
