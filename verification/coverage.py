"""Changed-line parsing and coverage evidence for generated tests."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Mapping

from verification.executor import DockerExecutor


@dataclass(frozen=True)
class CoverageEvidence:
    changed_lines: dict[str, frozenset[int]]
    executed_lines: dict[str, frozenset[int]]
    covered_changed_lines: dict[str, frozenset[int]]

    @property
    def covers_changed_code(self) -> bool:
        return any(self.covered_changed_lines.values())

    @property
    def summary(self) -> str:
        hits = [
            f"{path}:{','.join(str(line) for line in sorted(lines))}"
            for path, lines in self.covered_changed_lines.items()
            if lines
        ]
        return "; ".join(hits) if hits else "no changed lines executed"


def parse_changed_lines(diff: str) -> dict[str, frozenset[int]]:
    """Return added line numbers in each after-file from a unified Git diff."""

    result: dict[str, set[int]] = {}
    current_file: str | None = None
    after_line: int | None = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            target = line[4:].split("\t", 1)[0]
            if target == "/dev/null":
                current_file = None
            else:
                current_file = target[2:] if target.startswith("b/") else target
                result.setdefault(current_file, set())
            continue
        if line.startswith("@@"):
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            after_line = int(match.group(1)) if match else None
            continue
        if current_file is None or after_line is None:
            continue
        if line.startswith("+") and not line.startswith("+++"):
            result[current_file].add(after_line)
            after_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            continue
        elif not line.startswith("\\"):
            after_line += 1
    return {path: frozenset(lines) for path, lines in result.items()}


def _normalise(path: str) -> str:
    value = path.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return str(PurePosixPath(value))


def _executed_lines(coverage_json: Mapping[str, Any]) -> dict[str, frozenset[int]]:
    files = coverage_json.get("files", {})
    result: dict[str, frozenset[int]] = {}
    if not isinstance(files, Mapping):
        return result
    for raw_path, details in files.items():
        if not isinstance(details, Mapping):
            continue
        raw_lines = details.get("executed_lines", [])
        if isinstance(raw_lines, list):
            result[_normalise(str(raw_path))] = frozenset(
                int(line) for line in raw_lines if isinstance(line, int)
            )
    return result


def _matching_executed_lines(
    changed_path: str, executed: Mapping[str, frozenset[int]]
) -> frozenset[int]:
    normal = _normalise(changed_path)
    direct = executed.get(normal)
    if direct is not None:
        return direct
    matches = [lines for path, lines in executed.items() if path.endswith("/" + normal)]
    if len(matches) == 1:
        return matches[0]
    return frozenset()


def evaluate_coverage(diff: str, coverage_json: Mapping[str, Any]) -> CoverageEvidence:
    changed = parse_changed_lines(diff)
    executed = _executed_lines(coverage_json)
    covered = {
        path: lines & _matching_executed_lines(path, executed)
        for path, lines in changed.items()
    }
    return CoverageEvidence(changed, executed, covered)


def measure_changed_line_coverage(
    instance_id: str,
    test_code: str,
    diff: str,
    *,
    executor: DockerExecutor,
) -> CoverageEvidence:
    return evaluate_coverage(diff, executor.run_coverage_json(instance_id, test_code))
