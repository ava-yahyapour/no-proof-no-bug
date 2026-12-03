# Mahdi checkpoint 2 status - November 20, 2026

This note records the local state of Mahdi's work through checkpoint 2. It
separates verified deliverables from work that depends on Ava or an external
account.

## Verified locally

### Setup and shared formats

- The local `execution-verified-review` Git repository and planned directory
  structure exist.
- `shared/schemas.py` defines and validates all four exchange formats from the
  project plan: benchmark input, private ground truth, pipeline output, and
  verifier output.
- Unknown fields, invalid paths, invalid line numbers, and missing bug
  locations are rejected.

### M1 - BugsInPy pilot

Five real BugsInPy cases reproduce end to end. For each accepted case, the
fixed revision passes and the buggy revision fails in two consecutive runs.
The public diff contains source changes only, and the public before/after
workspaces contain neither Git history nor the case's hidden regression test.

| Instance | Source | Failure type | Changed source |
| --- | --- | --- | --- |
| `case_001` | `thefuck` bug 1 | exception | `thefuck/rules/pip_unknown_command.py` |
| `case_002` | `thefuck` bug 2 | assertion | `thefuck/utils.py` |
| `case_003` | `thefuck` bug 4 | exception | `thefuck/shells/fish.py` |
| `case_004` | `thefuck` bug 3 | assertion | `thefuck/shells/fish.py` |
| `case_005` | `thefuck` bug 5 | assertion | `thefuck/rules/git_push.py` |

The loader now has an explicit `--offline` mode and can reuse a compatible
existing Docker image. This made the checkpoint reproducible without cloning,
fetching, or downloading anything during the continuation run.

Rejected attempts are not present in the JSONL files:

- PySnooper bug 1 did not expose a fixed-versus-buggy difference under its
  captured regression test.
- PySnooper bug 2 could not be collected in the captured historical
  environment because required test support (`six` and fixed-revision helper
  modules) was absent. It remains an environment-reconstruction candidate,
  not a valid benchmark case.

### M2 - constrained test runner

The real Docker runner passed all six required scenarios:

| Scenario | Classified result |
| --- | --- |
| Endless loop | `timeout` |
| Network request with networking disabled | `broken_test` |
| Memory exhaustion | `infra_error` (container stopped at the memory limit) |
| Missing import | `broken_test` |
| Correct test | `passed` |
| False assertion | `failed` |

Runs use no container network, fixed memory and CPU limits, a PID limit, a
read-only container filesystem, a bounded temporary filesystem, a non-root
user, and both pytest-level and container-level timeouts.

### M3 - differential verifier and changed-line coverage

- The unit suite has 21 passing tests.
- The suite covers schema validation, metadata parsing, offline behavior,
  result classification, changed-line parsing, supported/not-supported/
  inconclusive verdicts, meaningful-assert checks, project-import checks, and
  missing changed-line coverage.
- A real `case_001` verifier run returned `supported`: the generated test
  passed on `before`, crashed on `after`, and executed changed line 15 in
  `thefuck/rules/pip_unknown_command.py`.
- The public API required by Ava is available as
  `verify(instance_id, finding_id, test_code, check_coverage=True)`.

## Not complete locally

- The local Git repository has no commit yet because no Git author name or
  email is configured. An identity was not invented; configure the intended
  author before creating the initial commit.
- GitHub repository creation, Ava's collaborator invitation, and pushing the
  local history require the user's GitHub account and were intentionally not
  performed.
- The TA email and any reply in `docs/ta_feedback.md` require external
  coordination.
- Ava has not reviewed the shared schemas in the project document.
- Ava's `llm_pipeline` is not present, so checkpoint 2 cannot yet demonstrate
  the full LLM-to-verifier pipeline. Mahdi's real verifier side is ready.
- The accepted pilot currently comes from one project. It meets the numerical
  five-case requirement, but a second reproducible project would improve
  diversity before scaling.

## Next Mahdi task after checkpoint 2

M4 is the next dated task: construct and validate controlled inserted defects
by November 22. It should begin only after preserving this five-case pilot and
connecting Ava's pipeline to the real verifier.
