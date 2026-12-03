"""Validate benchmark records, workspaces, diffs, and leakage constraints."""

from __future__ import annotations

import argparse
import difflib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.schemas import Instance, Label


@dataclass(frozen=True)
class ValidationIssue:
    code: str
    message: str
    instance_id: str | None = None


@dataclass
class ValidationReport:
    set_name: str
    instance_count: int = 0
    label_count: int = 0
    counts_by_kind: dict[str, int] = field(default_factory=dict)
    errors: list[ValidationIssue] = field(default_factory=list)
    warnings: list[ValidationIssue] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "set_name": self.set_name,
            "ok": self.ok,
            "instance_count": self.instance_count,
            "label_count": self.label_count,
            "counts_by_kind": self.counts_by_kind,
            "errors": [asdict(issue) for issue in self.errors],
            "warnings": [asdict(issue) for issue in self.warnings],
        }


def _read_jsonl(path: Path, model, report: ValidationReport) -> dict:
    records = {}
    if not path.is_file():
        report.errors.append(ValidationIssue("missing_file", f"missing benchmark file: {path}"))
        return records
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = model.model_validate_json(line)
        except (ValidationError, ValueError) as error:
            report.errors.append(
                ValidationIssue("invalid_schema", f"{path}:{line_number}: {error}")
            )
            continue
        if record.instance_id in records:
            report.errors.append(
                ValidationIssue(
                    "duplicate_id",
                    f"duplicate id in {path.name}",
                    record.instance_id,
                )
            )
            continue
        records[record.instance_id] = record
    return records


def _diff_files(diff: str) -> set[str]:
    files = set()
    for line in diff.splitlines():
        if line.startswith("diff --git a/"):
            parts = line.split()
            if len(parts) >= 4 and parts[3].startswith("b/"):
                files.add(parts[3][2:])
        elif line.startswith("+++ b/"):
            files.add(line[6:].split("\t", 1)[0])
    return files


def _diff_payload(diff: str) -> list[str]:
    return [
        line
        for line in diff.splitlines()
        if line.startswith(("+", "-"))
        and not line.startswith(("+++", "---"))
    ]


def _workspace_diff(before: Path, after: Path, changed_files: list[str]) -> str:
    lines: list[str] = []
    for relative in changed_files:
        before_path = before / relative
        after_path = after / relative
        completed = subprocess.run(
            [
                "git",
                "diff",
                "--no-index",
                "--no-ext-diff",
                "--unified=3",
                str(before_path),
                str(after_path),
            ],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode in {0, 1}:
            lines.extend(completed.stdout.splitlines())
            continue
        before_lines = before_path.read_text(encoding="utf-8").splitlines()
        after_lines = after_path.read_text(encoding="utf-8").splitlines()
        lines.extend(
            difflib.unified_diff(
                before_lines,
                after_lines,
                fromfile=f"a/{relative}",
                tofile=f"b/{relative}",
                lineterm="",
            )
        )
    return "\n".join(lines)


def _validate_workspace(
    root: Path,
    instance: Instance,
    label: Label,
    report: ValidationReport,
    *,
    allow_missing_workspaces: bool,
) -> None:
    expected_root = (root / "workspaces").resolve()
    after = (root / instance.workspace).resolve()
    if expected_root not in after.parents:
        report.errors.append(
            ValidationIssue(
                "workspace_escape",
                f"workspace is outside {expected_root}",
                instance.instance_id,
            )
        )
        return
    before = after.parent / "before"
    if not after.is_dir() or not before.is_dir():
        issue = ValidationIssue(
            "missing_workspace",
            f"before/after workspace is unavailable below {after.parent}",
            instance.instance_id,
        )
        target = report.warnings if allow_missing_workspaces else report.errors
        target.append(issue)
        return

    for workspace in (before, after):
        if (workspace / ".git").exists() or any(workspace.rglob(".git")):
            report.errors.append(
                ValidationIssue(
                    "git_leak",
                    f"Git history is present in {workspace}",
                    instance.instance_id,
                )
            )
    for hidden in label.hidden_tests:
        hidden_path = hidden.split("::", 1)[0]
        if (before / hidden_path).exists() or (after / hidden_path).exists():
            report.errors.append(
                ValidationIssue(
                    "hidden_test_leak",
                    f"hidden test remains in a reviewer workspace: {hidden_path}",
                    instance.instance_id,
                )
            )

    missing_changed = [
        relative
        for relative in instance.changed_files
        if not (before / relative).is_file() or not (after / relative).is_file()
    ]
    if missing_changed:
        report.errors.append(
            ValidationIssue(
                "missing_changed_file",
                f"changed files missing from before/after: {missing_changed}",
                instance.instance_id,
            )
        )
        return
    actual = _workspace_diff(before, after, instance.changed_files)
    if _diff_payload(actual) != _diff_payload(instance.diff):
        report.errors.append(
            ValidationIssue(
                "diff_mismatch",
                "recorded diff does not match the before/after workspace content",
                instance.instance_id,
            )
        )


def validate_benchmark(
    root: Path = ROOT,
    *,
    set_name: str = "dev",
    allow_missing_workspaces: bool = False,
) -> ValidationReport:
    """Validate one benchmark split and return a machine-readable report."""

    root = root.resolve()
    report = ValidationReport(set_name=set_name)
    instances = _read_jsonl(
        root / "benchmark" / "instances" / f"{set_name}.jsonl", Instance, report
    )
    labels = _read_jsonl(
        root / "benchmark" / "labels" / f"{set_name}.jsonl", Label, report
    )
    report.instance_count = len(instances)
    report.label_count = len(labels)
    report.counts_by_kind = {
        kind: sum(label.kind == kind for label in labels.values())
        for kind in ("real_bug", "inserted_bug", "clean")
    }

    for missing in sorted(set(instances) - set(labels)):
        report.errors.append(
            ValidationIssue("missing_label", "instance has no label", missing)
        )
    for missing in sorted(set(labels) - set(instances)):
        report.errors.append(
            ValidationIssue("missing_instance", "label has no instance", missing)
        )

    for instance_id in sorted(set(instances) & set(labels)):
        instance = instances[instance_id]
        label = labels[instance_id]
        recorded_files = _diff_files(instance.diff)
        if recorded_files and recorded_files != set(instance.changed_files):
            report.errors.append(
                ValidationIssue(
                    "changed_files_mismatch",
                    f"changed_files={instance.changed_files}, diff_files={sorted(recorded_files)}",
                    instance_id,
                )
            )
        if any(Path(path).parts and Path(path).parts[0] in {"test", "tests"} for path in instance.changed_files):
            report.errors.append(
                ValidationIssue(
                    "test_diff_leak",
                    "review diff includes test files",
                    instance_id,
                )
            )
        location = label.bug_location
        if location and location.file not in instance.changed_files:
            report.errors.append(
                ValidationIssue(
                    "bug_location_mismatch",
                    f"bug location {location.file} is not a changed file",
                    instance_id,
                )
            )
        _validate_workspace(
            root,
            instance,
            label,
            report,
            allow_missing_workspaces=allow_missing_workspaces,
        )
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--set", dest="set_name", default="dev")
    parser.add_argument("--allow-missing-workspaces", action="store_true")
    parser.add_argument("--json", dest="json_path", type=Path)
    args = parser.parse_args(argv)
    report = validate_benchmark(
        args.root,
        set_name=args.set_name,
        allow_missing_workspaces=args.allow_missing_workspaces,
    )
    if args.json_path:
        args.json_path.parent.mkdir(parents=True, exist_ok=True)
        args.json_path.write_text(json.dumps(report.to_dict(), indent=2) + "\n", encoding="utf-8")
    print(
        f"{args.set_name}: {report.instance_count} instances, {len(report.errors)} errors, "
        f"{len(report.warnings)} warnings, kinds={report.counts_by_kind}"
    )
    for issue in report.errors + report.warnings:
        prefix = f"{issue.instance_id}: " if issue.instance_id else ""
        print(f"  {issue.code}: {prefix}{issue.message}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
