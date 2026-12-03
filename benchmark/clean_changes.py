"""Find and verify small clean changes in a local Git project.

Candidates change 1--15 lines of non-test Python source, have no suspicious
``fix``, ``bug``, or ``revert`` follow-up touching the same function within 60
days, and must pass the full project test suite before and after in Docker.

The command is deliberately read-only: it prints candidate JSON and never
changes the project checkout or appends benchmark records.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.schemas import Instance, Label

SUSPICIOUS = re.compile(
    r"\b(fix(?:ed|es|ing)?|bug|revert(?:ed|s|ing)?)\b", re.IGNORECASE
)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")
Runner = Callable[..., subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class CleanCandidate:
    commit: str
    parent: str
    committed_at: str
    subject: str
    changed_files: tuple[str, ...]
    changed_functions: tuple[str, ...]
    additions: int
    deletions: int
    suspicious_followups: tuple[str, ...]
    eligible: bool
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class CleanVerification:
    commit: str
    before_returncodes: tuple[int, ...]
    after_returncodes: tuple[int, ...]
    accepted: bool
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def _git(repo: Path, *arguments: str, text: bool = True):
    completed = subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=text,
    )
    return completed.stdout


def _is_test_path(value: str) -> bool:
    path = PurePosixPath(value)
    return (
        any(part in {"test", "tests"} for part in path.parts)
        or path.name.startswith("test_")
        or path.name.endswith("_test.py")
    )


def _numstat(repo: Path, parent: str, commit: str) -> list[tuple[int, int, str]]:
    rows = []
    for line in _git(repo, "diff", "--numstat", parent, commit, "--").splitlines():
        added, deleted, path = line.split("\t", 2)
        if added.isdigit() and deleted.isdigit():
            rows.append((int(added), int(deleted), path))
    return rows


def _changed_after_lines(diff: str) -> set[int]:
    result: set[int] = set()
    new_line = 0
    deletion_anchor: int | None = None
    for line in diff.splitlines():
        match = HUNK.match(line)
        if match:
            new_line = int(match.group(1))
            deletion_anchor = None
        elif line.startswith("+") and not line.startswith("+++"):
            result.add(new_line)
            new_line += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletion_anchor = new_line
        elif line.startswith(" "):
            new_line += 1
    if not result and deletion_anchor is not None:
        result.add(max(1, deletion_anchor))
    return result


def _function_for_line(source: str, line: int) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return "<module>"
    matches = [
        node
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and node.lineno <= line <= (node.end_lineno or node.lineno)
    ]
    if not matches:
        return "<module>"
    return min(matches, key=lambda node: (node.end_lineno or node.lineno) - node.lineno).name


def _changed_functions(
    repo: Path, parent: str, commit: str, files: tuple[str, ...]
) -> tuple[str, ...]:
    result = set()
    for file_name in files:
        try:
            source = _git(repo, "show", f"{commit}:{file_name}")
        except subprocess.CalledProcessError:
            result.add(f"{file_name}::<module>")
            continue
        diff = _git(repo, "diff", "--unified=0", parent, commit, "--", file_name)
        lines = _changed_after_lines(diff) or {1}
        for line in lines:
            result.add(f"{file_name}::{_function_for_line(source, line)}")
    return tuple(sorted(result))


def _later_suspicious_commits(
    repo: Path,
    *,
    commit: str,
    committed_at: str,
    functions: tuple[str, ...],
    files: tuple[str, ...],
    days: int,
) -> tuple[str, ...]:
    start = datetime.fromisoformat(committed_at)
    deadline = start + timedelta(days=days)
    output = _git(
        repo,
        "log",
        f"{commit}..HEAD",
        "--format=%H%x09%P%x09%cI%x09%s",
        "--",
        *files,
    )
    target = set(functions)
    matches = []
    for line in output.splitlines():
        later_hash, parents, later_at, subject = line.split("\t", 3)
        later_date = datetime.fromisoformat(later_at)
        if later_date > deadline or not SUSPICIOUS.search(subject):
            continue
        parent_list = parents.split()
        if len(parent_list) != 1:
            continue
        later_functions = set(
            _changed_functions(repo, parent_list[0], later_hash, files)
        )
        if target & later_functions:
            matches.append(f"{later_hash[:12]} {subject}")
    return tuple(matches)


def scan_clean_commits(
    repo: Path,
    *,
    max_changed_lines: int = 15,
    followup_days: int = 60,
) -> list[CleanCandidate]:
    """Return accepted and rejected candidates so selection is auditable."""

    repo = repo.resolve()
    history = _git(repo, "log", "--reverse", "--format=%H%x09%P%x09%cI%x09%s")
    candidates = []
    for line in history.splitlines():
        commit, parents, committed_at, subject = line.split("\t", 3)
        parent_list = parents.split()
        if len(parent_list) != 1:
            continue
        parent = parent_list[0]
        rows = _numstat(repo, parent, commit)
        python_rows = [
            row for row in rows if row[2].endswith(".py") and not _is_test_path(row[2])
        ]
        changed_files = tuple(sorted(row[2] for row in python_rows))
        additions = sum(row[0] for row in python_rows)
        deletions = sum(row[1] for row in python_rows)
        changed_lines = additions + deletions
        reason = "eligible for test verification"
        eligible = True
        functions: tuple[str, ...] = ()
        followups: tuple[str, ...] = ()
        if SUSPICIOUS.search(subject):
            eligible, reason = False, "commit message suggests a bug fix or revert"
        elif not python_rows:
            eligible, reason = False, "no non-test Python source changed"
        elif changed_lines < 1 or changed_lines > max_changed_lines:
            eligible = False
            reason = f"source change has {changed_lines} lines, outside 1--{max_changed_lines}"
        elif any(_is_test_path(row[2]) for row in rows if row[2].endswith(".py")):
            eligible, reason = False, "commit changes Python tests"
        else:
            functions = _changed_functions(repo, parent, commit, changed_files)
            followups = _later_suspicious_commits(
                repo,
                commit=commit,
                committed_at=committed_at,
                functions=functions,
                files=changed_files,
                days=followup_days,
            )
            if followups:
                eligible = False
                reason = "later fix/bug/revert commit touched the same function"
        candidates.append(
            CleanCandidate(
                commit=commit,
                parent=parent,
                committed_at=committed_at,
                subject=subject,
                changed_files=changed_files,
                changed_functions=functions,
                additions=additions,
                deletions=deletions,
                suspicious_followups=followups,
                eligible=eligible,
                reason=reason,
            )
        )
    return candidates


def _export_revision(repo: Path, revision: str, destination: Path) -> None:
    archive = _git(repo, "archive", "--format=tar", revision, text=False)
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:") as bundle:
        bundle.extractall(destination, filter="data")
    destination.chmod(0o777)


def _docker_suite_command(image: str, workspace: Path) -> list[str]:
    return [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--memory",
        "2g",
        "--memory-swap",
        "2g",
        "--cpus",
        "1",
        "--pids-limit",
        "256",
        "--read-only",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev,size=256m",
        "--user",
        "1000:1000",
        "-e",
        "HOME=/tmp",
        "-e",
        "XDG_CACHE_HOME=/tmp/.cache",
        "-v",
        f"{workspace.resolve()}:/work:rw",
        "-w",
        "/work",
        image,
        "timeout",
        "900",
        "python",
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-q",
    ]


def verify_clean_candidate(
    repo: Path,
    candidate: CleanCandidate,
    *,
    image: str,
    runs: int = 2,
    runner: Runner = subprocess.run,
) -> CleanVerification:
    """Run the complete suite on both revisions in a constrained container."""

    if not candidate.eligible:
        raise ValueError(f"candidate is not eligible: {candidate.reason}")
    if runs < 1:
        raise ValueError("runs must be positive")
    with tempfile.TemporaryDirectory(prefix="evcr-clean-") as temp:
        root = Path(temp)
        before = root / "before"
        after = root / "after"
        before.mkdir()
        after.mkdir()
        _export_revision(repo.resolve(), candidate.parent, before)
        _export_revision(repo.resolve(), candidate.commit, after)

        def execute(workspace: Path) -> tuple[int, ...]:
            codes = []
            for _ in range(runs):
                try:
                    completed = runner(
                        _docker_suite_command(image, workspace),
                        text=True,
                        capture_output=True,
                        timeout=930,
                        check=False,
                    )
                    codes.append(completed.returncode)
                except subprocess.TimeoutExpired:
                    codes.append(124)
            return tuple(codes)

        before_codes = execute(before)
        after_codes = execute(after)
    accepted = all(code == 0 for code in before_codes + after_codes)
    reason = (
        "full suite passed before and after"
        if accepted
        else "suite failed, timed out, or hit an infrastructure error"
    )
    return CleanVerification(
        commit=candidate.commit,
        before_returncodes=before_codes,
        after_returncodes=after_codes,
        accepted=accepted,
        reason=reason,
    )


def _append_jsonl(path: Path, record: Instance | Label) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    model = type(record)
    existing_ids = set()
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                existing_ids.add(model.model_validate_json(line).instance_id)
    if record.instance_id in existing_ids:
        raise ValueError(f"duplicate instance id in {path}: {record.instance_id}")
    with path.open("a", encoding="utf-8") as stream:
        stream.write(record.model_dump_json() + "\n")


def materialize_clean_case(
    repo: Path,
    candidate: CleanCandidate,
    *,
    benchmark_root: Path,
    instance_id: str,
    project: str,
    python_version: str,
    environment: str,
    append_set: str | None = None,
) -> tuple[Instance, Label]:
    """Export sanitized before/after revisions and optional JSONL records."""

    if not candidate.eligible:
        raise ValueError(f"candidate is not eligible: {candidate.reason}")
    repo = repo.resolve()
    benchmark_root = benchmark_root.resolve()
    workspace_root = benchmark_root / "workspaces"
    workspace_root.mkdir(parents=True, exist_ok=True)
    destination = workspace_root / instance_id
    if destination.exists():
        raise ValueError(f"workspace already exists: {destination}")
    diff = _git(
        repo,
        "diff",
        "--no-ext-diff",
        "--unified=3",
        candidate.parent,
        candidate.commit,
        "--",
        *candidate.changed_files,
    )
    instance = Instance(
        instance_id=instance_id,
        project=project,
        diff=diff,
        changed_files=list(candidate.changed_files),
        workspace=f"workspaces/{instance_id}/after",
        python_version=python_version,
    )
    label = Label(
        instance_id=instance_id,
        kind="clean",
        source=f"{project} commit {candidate.commit}",
        bug_location=None,
        hidden_tests=[],
        change_size=candidate.additions + candidate.deletions,
        failure_type="none",
        environment=environment,
    )

    if append_set:
        instance_file = (
            benchmark_root / "benchmark" / "instances" / f"{append_set}.jsonl"
        )
        label_file = benchmark_root / "benchmark" / "labels" / f"{append_set}.jsonl"
        for path, model in ((instance_file, Instance), (label_file, Label)):
            if path.is_file():
                for line in path.read_text(encoding="utf-8").splitlines():
                    if (
                        line.strip()
                        and model.model_validate_json(line).instance_id == instance_id
                    ):
                        raise ValueError(f"duplicate instance id in {path}: {instance_id}")

    with tempfile.TemporaryDirectory(prefix="evcr-clean-case-", dir=workspace_root) as temp:
        staged = Path(temp) / instance_id
        before = staged / "before"
        after = staged / "after"
        before.mkdir(parents=True)
        after.mkdir(parents=True)
        _export_revision(repo, candidate.parent, before)
        _export_revision(repo, candidate.commit, after)
        missing = [
            file_name
            for file_name in candidate.changed_files
            if not (before / file_name).is_file() or not (after / file_name).is_file()
        ]
        if missing:
            raise ValueError(f"clean case adds or deletes changed source files: {missing}")
        staged.rename(destination)

    if append_set:
        _append_jsonl(instance_file, instance)
        _append_jsonl(label_file, label)
    return instance, label


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--max-changed-lines", type=int, default=15)
    parser.add_argument("--followup-days", type=int, default=60)
    parser.add_argument("--include-rejected", action="store_true")
    parser.add_argument("--verify-commit")
    parser.add_argument("--image")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument("--materialize-case", metavar="ID")
    parser.add_argument("--benchmark-root", type=Path, default=Path.cwd())
    parser.add_argument("--project")
    parser.add_argument("--python-version")
    parser.add_argument("--append-set")
    args = parser.parse_args(argv)

    candidates = scan_clean_commits(
        args.repo,
        max_changed_lines=args.max_changed_lines,
        followup_days=args.followup_days,
    )
    if args.verify_commit:
        if not args.image:
            parser.error("--image is required with --verify-commit")
        matches = [
            candidate
            for candidate in candidates
            if candidate.commit.startswith(args.verify_commit)
        ]
        if len(matches) != 1:
            parser.error(f"commit prefix matched {len(matches)} candidates")
        verification = verify_clean_candidate(
            args.repo, matches[0], image=args.image, runs=args.runs
        )
        if args.materialize_case:
            if not verification.accepted:
                parser.error(f"candidate failed suite verification: {verification.reason}")
            if not args.project or not args.python_version:
                parser.error("--project and --python-version are required for materialization")
            instance, label = materialize_clean_case(
                args.repo,
                matches[0],
                benchmark_root=args.benchmark_root,
                instance_id=args.materialize_case,
                project=args.project,
                python_version=args.python_version,
                environment=args.image,
                append_set=args.append_set,
            )
            print(
                json.dumps(
                    {"instance": instance.model_dump(), "label": label.model_dump()}
                )
            )
            return 0
        value = matches[0].to_dict()
        value["verification"] = verification.to_dict()
        print(json.dumps(value, sort_keys=True))
        return 0

    for candidate in candidates:
        if candidate.eligible or args.include_rejected:
            print(json.dumps(candidate.to_dict(), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
