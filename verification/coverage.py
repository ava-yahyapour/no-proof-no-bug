"""Changed-line parsing and coverage evidence for generated tests."""

from __future__ import annotations

import ast
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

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
                current_file = target.removeprefix("b/")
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


def _statement_start(source: str, changed_line: int) -> int | None:
    """Map a multiline expression line to its executable statement start."""

    source_lines = source.splitlines()
    if changed_line < 1 or changed_line > len(source_lines):
        return None
    if not source_lines[changed_line - 1].strip() or source_lines[
        changed_line - 1
    ].lstrip().startswith("#"):
        return None
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    containers = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
    matches = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.stmt)
        and not isinstance(node, containers)
        and node.lineno <= changed_line <= (node.end_lineno or node.lineno)
    ]
    if not matches:
        return None
    statement = min(
        matches, key=lambda node: (node.end_lineno or node.lineno) - node.lineno
    )
    return statement.lineno


def evaluate_coverage(
    diff: str,
    coverage_json: Mapping[str, Any],
    *,
    sources: Mapping[str, str] | None = None,
) -> CoverageEvidence:
    changed = parse_changed_lines(diff)
    executed = _executed_lines(coverage_json)
    covered = {}
    for path, lines in changed.items():
        executed_for_path = _matching_executed_lines(path, executed)
        hits = set(lines & executed_for_path)
        source = (sources or {}).get(path)
        if source:
            for line in lines - hits:
                start = _statement_start(source, line)
                if start in executed_for_path:
                    hits.add(line)
        covered[path] = frozenset(hits)
    return CoverageEvidence(changed, executed, covered)


def measure_changed_line_coverage(
    instance_id: str,
    test_code: str,
    diff: str,
    *,
    executor: DockerExecutor,
) -> CoverageEvidence:
    sources = {}
    workspace = executor.registry.workspace(instance_id, "after")
    for relative in parse_changed_lines(diff):
        path = workspace / relative
        if path.is_file():
            try:
                sources[relative] = path.read_text(encoding="utf-8")
            except (OSError, UnicodeError):
                pass
    return evaluate_coverage(
        diff,
        executor.run_coverage_json(instance_id, test_code),
        sources=sources,
    )
