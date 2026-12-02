# Mahdi–Ava local integration status — 2026-12-01

This branch combines Ava's pipeline with Mahdi's execution verifier for review
before it is merged into the shared main branch.

## Source baseline

- Ava repository: `ava-yahyapour/no-proof-no-bug`
- Ava source commit represented by the downloaded archive:
  `1ef337a199cfff05aff4c96424ed21afe78c378a`
- Integration branch: `mahdi/integrate-verifier`

## Integrated work

- Ava A2–A8 pipeline, fake-model tests, toy benchmark, scripts, and configs.
- Mahdi M1 benchmark: five reproduced BugsInPy `thefuck` cases.
- Mahdi M2 constrained Docker executor.
- Mahdi M3 differential verifier and changed-line coverage checks.
- One canonical schema module with compatibility names for both codebases.
- A runner adapter that serializes the real verifier's validated verdict model.
- `configs/real_pilot.yaml` for the five-case local benchmark pilot.

Large local benchmark material (`vendor/` and `workspaces/`) is intentionally
git-ignored. The reproducible public benchmark records and verifier code remain
trackable.

## Local verification completed

- Combined test suite: `39 passed`.
- Scripted one-case pipeline smoke test: completed with zero errors.
- Real Docker verifier, `case_001`: before passed, after crashed, changed line
  15 covered, verdict `supported`.
- Ava runner to Mahdi verifier adapter: returned the same supported verdict as
  a plain JSON stage record.

## Still required after local verification

- Run the pipeline with an actual local or HPC Ollama model on the five cases.
- Review generated findings/tests and benchmark outputs.
- Expand beyond the five-case pilot only after the integration is stable.
- Merge the integration branch only after Ava and Mahdi review the pull request.
