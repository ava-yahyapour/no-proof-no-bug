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

## Current pilot

- 5 real bugs from BugsInPy project `thefuck`.
- 0 inserted bugs.
- 0 clean changes.

This is sufficient for integration testing, not for final statistical claims.
The planned final set adds inserted defects and size-matched clean changes,
splits by project, records failed reproduction attempts, and freezes the data
before final prompt tuning.

## Local-only material

- `vendor/BugsInPy/`: upstream benchmark and project repositories.
- `workspaces/<case>/before` and `workspaces/<case>/after`: sanitized code.
- Docker images named in `benchmark/labels/*.jsonl`.

These paths are deliberately ignored by Git. They must be retained or rebuilt
on the machine that runs the real verifier.
