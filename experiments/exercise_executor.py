"""Exercise all six M2 safety/result scenarios on a real benchmark image."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from verification.executor import DockerExecutor


CASES = {
    "endless_loop": {
        "code": "def test_loop():\n    while True:\n        pass\n",
        "acceptable": {"timeout"},
    },
    "network_blocked": {
        "code": (
            "from urllib.request import urlopen\n\n"
            "def test_network():\n"
            "    urlopen('https://pypi.org', timeout=2)\n"
        ),
        "acceptable": {"broken_test"},
    },
    "memory_limited": {
        "code": (
            "def test_memory_limit():\n"
            "    block = bytearray(3 * 1024 * 1024 * 1024)\n"
            "    assert len(block) > 0\n"
        ),
        "acceptable": {"infra_error"},
    },
    "missing_import": {
        "code": "from package_that_does_not_exist import value\n",
        "acceptable": {"broken_test"},
    },
    "correct_test": {
        "code": "from thefuck.types import Command\n\ndef test_ok():\n    assert Command('x', '').script == 'x'\n",
        "acceptable": {"passed"},
    },
    "false_assertion": {
        "code": "from thefuck.types import Command\n\ndef test_false():\n    assert Command('x', '').script == 'y'\n",
        "acceptable": {"failed"},
    },
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--instance-id", default="case_001")
    parser.add_argument("--output", type=Path, default=Path("results/executor_safety.json"))
    args = parser.parse_args()

    executor = DockerExecutor(test_timeout_seconds=6, container_timeout_seconds=12)
    report: dict[str, dict[str, object]] = {}
    for name, specification in CASES.items():
        details = executor.run_test_detailed(
            args.instance_id, "before", str(specification["code"])
        )
        acceptable = set(specification["acceptable"])
        report[name] = {
            "result": details.result,
            "returncode": details.returncode,
            "expected": sorted(acceptable),
            "passed_check": details.result in acceptable,
            "stdout_tail": details.stdout[-1000:],
            "stderr_tail": details.stderr[-1000:],
        }
        print(f"{name}: {details.result}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    failed = [name for name, item in report.items() if not item["passed_check"]]
    if failed:
        raise SystemExit(f"unexpected classifications: {', '.join(failed)}")
    print(f"all six checks passed; report: {args.output}")


if __name__ == "__main__":
    main()
