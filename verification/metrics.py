"""Evaluation metrics for code-review system outputs.

The scorer operates at the benchmark-case level so bootstrap samples and
comparisons against ``llm_only`` use the same resampled cases.  A benchmark
case contains at most one labelled bug.  Multiple findings that identify that
same bug count once; unrelated findings remain false positives.
"""

from __future__ import annotations

import ast
import csv
import json
import math
import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from shared.schemas import Finding, Instance, Label, SystemOutput

BOOTSTRAP_METRICS = (
    "precision",
    "recall",
    "f1",
    "false_positive_rate",
    "verification_coverage",
    "execution_success",
    "seconds_per_case",
    "tokens_per_case",
)
UNCLEAR_RESULTS = {"broken_test", "timeout", "infra_error"}
ERROR_CATEGORY_NAMES = (
    "false_findings",
    "inconclusive_tests",
    "wrong_oracles",
    "environment_failures",
)


@dataclass(frozen=True)
class CaseScore:
    instance_id: str
    bug_case: int
    clean_case: int
    true_positives: int
    false_positives: int
    false_negatives: int
    manual_true_positives: int
    manual_false_positives: int
    clean_false_positive: int
    findings: int
    verified_findings: int
    verification_attempts: int
    coverage_successes: int
    execution_successes: int
    seconds: float
    tokens: int

    def to_dict(self) -> dict:
        return asdict(self)


def _normalise_path(value: str) -> str:
    value = value.replace("\\", "/")
    while value.startswith("./"):
        value = value[2:]
    return value.removeprefix("a/").removeprefix("b/")


def _function_contains(path: Path, function_name: str, line: int) -> bool:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeError):
        return False
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
            end_line = getattr(node, "end_lineno", node.lineno)
            if node.lineno <= line <= end_line:
                return True
    return False


def finding_matches_label(
    finding: Finding,
    label: Label,
    *,
    instance: Instance | None = None,
    root: Path | None = None,
) -> bool:
    """Return whether a finding points to the labelled bug.

    The automatic rule follows the project plan: same file and within three
    lines, or within the labelled function when a workspace is available.
    """

    location = label.bug_location
    if label.kind == "clean" or location is None:
        return False
    if _normalise_path(finding.file) != _normalise_path(location.file):
        return False
    if any(abs(finding.line - labelled_line) <= 3 for labelled_line in location.lines):
        return True
    if not (location.function and instance and root):
        return False
    source = (root / instance.workspace / location.file).resolve()
    expected_root = root.resolve()
    if source != expected_root and expected_root not in source.parents:
        return False
    return _function_contains(source, location.function, finding.line)


def load_manual_labels(path: Path | None) -> dict[tuple[str, str, str], bool]:
    """Read optional human corrections.

    CSV columns are ``system,instance_id,finding_id,correct``.  Values in the
    last column accept common true/false spellings.
    """

    if path is None or not path.is_file():
        return {}
    decisions: dict[tuple[str, str, str], bool] = {}
    with path.open(newline="", encoding="utf-8") as stream:
        for row in csv.DictReader(stream):
            key = (row.get("system", ""), row.get("instance_id", ""), row.get("finding_id", ""))
            if not all(key):
                continue
            value = row.get("correct", "").strip().lower()
            if value in {"1", "true", "yes", "y"}:
                decisions[key] = True
            elif value in {"0", "false", "no", "n"}:
                decisions[key] = False
    return decisions


def _stage_counts(record: Mapping, system: str) -> tuple[int, int, int]:
    attempts = execution_successes = coverage_successes = 0
    if system in {"ruff", "pylint", "llm_only"}:
        return attempts, execution_successes, coverage_successes

    for entry in record.get("tests", {}).values():
        selected = None
        if system == "full_no_rag":
            selected = entry.get("no_rag")
        elif system == "full_retry":
            rag = entry.get("rag")
            if rag and rag.get("verdict", {}).get("verdict") == "supported":
                selected = rag
            else:
                selected = entry.get("retry") or rag
        else:
            selected = entry.get("rag")
        verdict = selected.get("verdict") if selected else None
        if not isinstance(verdict, Mapping):
            continue
        attempts += 1
        before = verdict.get("before_result")
        after = verdict.get("after_result")
        if before not in UNCLEAR_RESULTS and after not in UNCLEAR_RESULTS:
            execution_successes += 1
        if verdict.get("changed_code_covered") is True:
            coverage_successes += 1
    return attempts, execution_successes, coverage_successes


def _selected_test(entry: Mapping, system: str) -> Mapping | None:
    if system == "full_no_rag":
        selected = entry.get("no_rag")
    elif system == "full_retry":
        rag = entry.get("rag")
        if rag and rag.get("verdict", {}).get("verdict") == "supported":
            selected = rag
        else:
            selected = entry.get("retry") or rag
    elif system in {
        "llm_plus_tests",
        "full_pipeline",
        "full_no_coverage",
    }:
        selected = entry.get("rag")
    else:
        return None
    return selected if isinstance(selected, Mapping) else None


def error_categories(
    rows: Sequence[CaseScore],
    stages: Mapping[str, Mapping],
    system: str,
) -> dict[str, int]:
    """Count mutually exclusive M9 failure categories for one system."""

    counts = {name: 0 for name in ERROR_CATEGORY_NAMES}
    counts["false_findings"] = sum(row.false_positives for row in rows)
    for row in rows:
        record = stages.get(row.instance_id, {})
        for entry in record.get("tests", {}).values():
            selected = _selected_test(entry, system)
            verdict = selected.get("verdict") if selected else None
            if not isinstance(verdict, Mapping):
                continue
            before = verdict.get("before_result")
            after = verdict.get("after_result")
            verdict_word = verdict.get("verdict")
            if before == "infra_error" or after == "infra_error":
                counts["environment_failures"] += 1
            elif before in {"failed", "crashed"} and after in {"failed", "crashed"}:
                counts["wrong_oracles"] += 1
            elif verdict_word != "supported":
                counts["inconclusive_tests"] += 1
    return counts


def score_cases(
    labels: Mapping[str, Label],
    outputs: Iterable[SystemOutput],
    *,
    system: str,
    instances: Mapping[str, Instance] | None = None,
    root: Path | None = None,
    manual_labels: Mapping[tuple[str, str, str], bool] | None = None,
    stages: Mapping[str, Mapping] | None = None,
) -> list[CaseScore]:
    """Build additive per-case counts for one system."""

    by_id: dict[str, SystemOutput] = {}
    for output in outputs:
        if output.instance_id in by_id:
            raise ValueError(f"duplicate output for {system}: {output.instance_id}")
        by_id[output.instance_id] = output
    unknown = set(by_id) - set(labels)
    if unknown:
        raise ValueError(f"outputs contain unknown instance ids: {sorted(unknown)}")

    manual_labels = manual_labels or {}
    instances = instances or {}
    stages = stages or {}
    rows: list[CaseScore] = []
    for instance_id, label in labels.items():
        output = by_id.get(instance_id)
        findings = output.findings if output else []
        auto_flags: list[bool] = []
        manual_flags: list[bool] = []
        for finding in findings:
            automatic = finding_matches_label(
                finding,
                label,
                instance=instances.get(instance_id),
                root=root,
            )
            auto_flags.append(automatic)
            manual_flags.append(
                manual_labels.get((system, instance_id, finding.finding_id), automatic)
            )

        bug_case = int(label.kind != "clean")
        clean_case = 1 - bug_case
        auto_match = bug_case and any(auto_flags)
        manual_matches = int(any(manual_flags)) if bug_case else sum(manual_flags)
        auto_fp = sum(not flag for flag in auto_flags)
        manual_fp = sum(not flag for flag in manual_flags)
        usage = output.usage if output else None
        attempts, execution_successes, coverage_successes = _stage_counts(
            stages.get(instance_id, {}), system
        )
        rows.append(
            CaseScore(
                instance_id=instance_id,
                bug_case=bug_case,
                clean_case=clean_case,
                true_positives=int(auto_match),
                false_positives=auto_fp,
                false_negatives=int(bug_case and not auto_match),
                manual_true_positives=manual_matches,
                manual_false_positives=manual_fp,
                clean_false_positive=int(clean_case and bool(findings)),
                findings=len(findings),
                verified_findings=sum(bool(finding.test_code) for finding in findings),
                verification_attempts=attempts,
                coverage_successes=coverage_successes,
                execution_successes=execution_successes,
                seconds=usage.seconds if usage else 0.0,
                tokens=(usage.tokens_in + usage.tokens_out) if usage else 0,
            )
        )
    return rows


def _ratio(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def aggregate(rows: Sequence[CaseScore]) -> dict[str, float | int | None]:
    """Aggregate additive case scores into the reported metrics."""

    totals = {
        field: sum(getattr(row, field) for row in rows)
        for field in (
            "bug_case",
            "clean_case",
            "true_positives",
            "false_positives",
            "false_negatives",
            "manual_true_positives",
            "manual_false_positives",
            "clean_false_positive",
            "findings",
            "verified_findings",
            "verification_attempts",
            "coverage_successes",
            "execution_successes",
            "seconds",
            "tokens",
        )
    }
    tp = totals["true_positives"]
    fp = totals["false_positives"]
    fn = totals["false_negatives"]
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    attempts = totals["verification_attempts"]
    findings = totals["findings"]
    if attempts:
        verification_coverage: float | None = _ratio(totals["coverage_successes"], attempts)
        execution_success: float | None = _ratio(totals["execution_successes"], attempts)
    elif findings:
        verification_coverage = _ratio(totals["verified_findings"], findings)
        execution_success = None
    else:
        verification_coverage = 0.0
        execution_success = None

    manual_tp = totals["manual_true_positives"]
    manual_fp = totals["manual_false_positives"]
    case_count = len(rows)
    return {
        "cases": case_count,
        "bug_cases": totals["bug_case"],
        "clean_cases": totals["clean_case"],
        "findings": findings,
        "true_positives": tp,
        "false_positives": fp,
        "false_negatives": fn,
        "precision": precision,
        "manual_precision": _ratio(manual_tp, manual_tp + manual_fp),
        "recall": recall,
        "f1": _ratio(2 * precision * recall, precision + recall),
        "false_positive_rate": (
            _ratio(totals["clean_false_positive"], totals["clean_case"])
            if totals["clean_case"]
            else None
        ),
        "verification_coverage": verification_coverage,
        "execution_success": execution_success,
        "seconds_per_case": _ratio(totals["seconds"], case_count),
        "tokens_per_case": _ratio(totals["tokens"], case_count),
    }


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def bootstrap_intervals(
    rows: Sequence[CaseScore],
    *,
    resamples: int = 2000,
    seed: int = 13,
) -> dict[str, dict[str, float] | None]:
    """Return percentile 95% intervals from case-level bootstrap samples."""

    if not rows or resamples < 1:
        return {name: None for name in BOOTSTRAP_METRICS}
    generator = random.Random(seed)
    samples: dict[str, list[float]] = {name: [] for name in BOOTSTRAP_METRICS}
    for _ in range(resamples):
        selected = [rows[generator.randrange(len(rows))] for _ in rows]
        metrics = aggregate(selected)
        for name in BOOTSTRAP_METRICS:
            value = metrics[name]
            if value is not None:
                samples[name].append(float(value))
    result: dict[str, dict[str, float] | None] = {}
    for name, values in samples.items():
        if not values:
            result[name] = None
        else:
            result[name] = {
                "low": _percentile(values, 0.025),
                "high": _percentile(values, 0.975),
            }
    return result


def paired_differences(
    rows: Sequence[CaseScore],
    baseline: Sequence[CaseScore],
    *,
    resamples: int = 2000,
    seed: int = 13,
) -> dict[str, dict[str, float] | None]:
    """Compare a system with a baseline on identical bootstrap samples."""

    baseline_by_id = {row.instance_id: row for row in baseline}
    if set(baseline_by_id) != {row.instance_id for row in rows}:
        raise ValueError("paired systems do not contain the same benchmark cases")
    ordered_baseline = [baseline_by_id[row.instance_id] for row in rows]
    current = aggregate(rows)
    base = aggregate(ordered_baseline)
    result: dict[str, dict[str, float] | None] = {}
    generator = random.Random(seed)
    for name in BOOTSTRAP_METRICS:
        if current[name] is None or base[name] is None:
            result[name] = None
            continue
        differences: list[float] = []
        for _ in range(resamples):
            indices = [generator.randrange(len(rows)) for _ in rows]
            left = aggregate([rows[index] for index in indices])[name]
            right = aggregate([ordered_baseline[index] for index in indices])[name]
            if left is not None and right is not None:
                differences.append(float(left) - float(right))
        result[name] = {
            "value": float(current[name]) - float(base[name]),
            "low": _percentile(differences, 0.025),
            "high": _percentile(differences, 0.975),
        }
    return result


def load_jsonl(path: Path, model) -> list:
    records = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            records.append(model.model_validate_json(line))
        except Exception as error:
            raise ValueError(f"invalid record at {path}:{line_number}: {error}") from error
    return records


def load_stage_records(path: Path | None) -> dict[str, Mapping]:
    if path is None or not path.is_dir():
        return {}
    records: dict[str, Mapping] = {}
    for record_path in sorted(path.glob("*.json")):
        record = json.loads(record_path.read_text(encoding="utf-8"))
        instance_id = record.get("instance_id")
        if instance_id:
            records[str(instance_id)] = record
    return records
