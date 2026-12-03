# Benchmark construction

The committed `pilot_5.jsonl` files preserve the original five-case BugsInPy
pilot. The expanding `dev.jsonl` files contain real bugs, controlled inserted
defects, and clean commits. Each real-bug case is a reconstructed change from
the fixed version (`before`) to the buggy version (`after`), not a claim that
the bug appeared in an original pull request.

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

## Frozen benchmark sets

- `pilot_5.jsonl`: the frozen five-real-bug split used for the December 2
  real-model pilot.
- `dev.jsonl`: the complete 100-case construction set: 30 real bugs, 30
  inserted bugs, and 40 clean changes across seven projects.
- `practice.jsonl`: 31 cases from PySnooper and Cookiecutter only: 7 real, 10
  inserted, and 14 clean.
- `final.jsonl`: 69 untouched cases from thefuck, Tqdm, Tornado, HTTPie, and
  youtube-dl: 23 real, 20 inserted, and 26 clean.

The practice/final split is project-disjoint. `benchmark/freeze_manifest.json`
records the SHA-256 hashes; rerun `benchmark/freeze_split.py` only when
deliberately constructing a new freeze. Across the accepted inserted cases,
all eight planned mutation families are represented. Each selected mutation
passed twice on the original code and was caught twice after insertion. The
clean cases passed the configured project suite twice before and twice after,
have no suspicious later fix within 60 days, and passed manual diff review.
Nine initially suite-clean candidates were removed during hand review because
they were version-only changes, likely bug corrections, or later-reversed
behavior pairs.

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

# Materialize one accepted candidate and append its records.
python benchmark/mutate.py vendor/project/pkg/core.py \
  --function calculate --relative-path pkg/core.py \
  --project-root vendor/project \
  --image evcr-project:python \
  --hidden-test tests/test_core.py::test_calculate \
  --candidate m0003 --materialize-case inserted_001 \
  --project project --python-version 3.11 --append-set dev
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
  --verify-commit COMMIT_PREFIX --image evcr-project:python \
  --materialize-case clean_001 --project project \
  --python-version 3.11 --append-set dev
```

Only a commit whose full suite passes before and after is eligible. Check each
accepted clean change by hand and size-match the final clean-case distribution
to the bug-case distribution. Materialization is explicit and refuses duplicate
IDs or existing workspaces; failed or unreviewed candidates are never appended.
Use `--suite-command` for a project's native test runner. Any environment-only
pytest exclusions must be explicit in `--deselect`/`--ignore` and recorded in
the audit CSV.

The real-bug reproduction audit is in `docs/reproduction_attempts.csv`; the
inserted-defect candidate audit is in `docs/mutation_attempts.csv`; clean suite
runs are in `docs/clean_change_attempts.csv`.

## Local-only material

- `vendor/BugsInPy/`: upstream benchmark and project repositories.
- `workspaces/<case>/before` and `workspaces/<case>/after`: sanitized code.
- Docker images named in `benchmark/labels/*.jsonl`.

These paths are deliberately ignored by Git. They must be retained or rebuilt
on the machine that runs the real verifier.
