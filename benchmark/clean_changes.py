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
import csv
import io
import json
import re
import shlex
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.schemas import Instance, Label

SUSPICIOUS = re.compile(
    r"\b(fix(?:ed|es|ing)?|bug(?:fix(?:es|ed|ing)?)?|revert(?:ed|s|ing)?)\b",
    re.IGNORECASE,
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
        root = destination.resolve()
        for member in bundle.getmembers():
            resolved = (destination / member.name).resolve()
            if resolved != root and root not in resolved.parents:
                raise ValueError(f"unsafe archive path: {member.name}")
            if member.issym() or member.islnk():
                link = Path(member.linkname)
                if link.is_absolute():
                    raise ValueError(f"unsafe archive link: {member.name}")
                base = destination / Path(member.name).parent if member.issym() else destination
                target = (base / link).resolve()
                if target != root and root not in target.parents:
                    raise ValueError(f"unsafe archive link: {member.name}")
        # ``data`` rejects repository-relative symlinks such as
        # docs/AUTHORS.md -> ../AUTHORS.md. Every member and target has been
        # constrained to this empty destination, so trusted extraction is safe.
        bundle.extractall(destination, filter="fully_trusted")
    destination.chmod(0o777)


def _docker_suite_command(
    image: str,
    workspace: Path,
    deselects: Sequence[str] = (),
    ignores: Sequence[str] = (),
    suite_command: Sequence[str] | None = None,
) -> list[str]:
    command = [
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--cap-drop",
        "ALL",
        "--sysctl",
        "net.ipv4.ip_unprivileged_port_start=1024",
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
        "/tmp:rw,nosuid,nodev,exec,size=512m",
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
    ]
    if suite_command:
        if deselects or ignores:
            raise ValueError("pytest exclusions cannot be combined with a custom suite command")
        command.extend(suite_command)
        return command
    command.extend(
        (
            "python",
            "-m",
            "pytest",
            "-o",
            "addopts=",
            "-o",
            "python_files=test*.py *_test.py",
            "-p",
            "no:cacheprovider",
            "-q",
        )
    )
    for node_id in deselects:
        command.extend(("--deselect", node_id))
    for path in ignores:
        command.append(f"--ignore={path}")
    return command


def verify_clean_candidate(
    repo: Path,
    candidate: CleanCandidate,
    *,
    image: str,
    runs: int = 2,
    deselects: Sequence[str] = (),
    ignores: Sequence[str] = (),
    suite_command: Sequence[str] | None = None,
    runner: Runner = subprocess.run,
) -> CleanVerification:
    """Run the configured suite on both revisions in a constrained container."""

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
                        _docker_suite_command(
                            image,
                            workspace,
                            deselects,
                            ignores,
                            suite_command,
                        ),
                        text=True,
                        capture_output=True,
                        timeout=930,
                        check=False,
                    )
                    codes.append(completed.returncode)
                except subprocess.TimeoutExpired:
                    codes.append(124)
                if codes[-1] != 0:
                    break
            return tuple(codes)

        before_codes = execute(before)
        after_codes = execute(after) if all(code == 0 for code in before_codes) else ()
    accepted = all(code == 0 for code in before_codes + after_codes)
    reason = (
        (
            "deterministic suite passed before and after; exclusions: "
            + ", ".join([*deselects, *(f"ignore:{path}" for path in ignores)])
            if deselects or ignores
            else "full suite passed before and after"
        )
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


def _append_attempt_audit(
    path: Path,
    *,
    project: str,
    candidate: CleanCandidate,
    verification: CleanVerification,
    instance_id: str,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    key = (project, candidate.commit)
    status = "accepted" if verification.accepted else "rejected"
    if path.is_file():
        with path.open(newline="", encoding="utf-8") as stream:
            if any(
                (row.get("project"), row.get("commit")) == key
                and row.get("status") == status
                and row.get("instance_id", "") == instance_id
                for row in csv.DictReader(stream)
            ):
                return
    fieldnames = [
        "date",
        "project",
        "commit",
        "instance_id",
        "subject",
        "change_size",
        "suite_runs_before",
        "suite_runs_after",
        "status",
        "reason",
    ]
    new_file = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames, lineterminator="\n")
        if new_file:
            writer.writeheader()
        writer.writerow(
            {
                "date": datetime.now().date().isoformat(),
                "project": project,
                "commit": candidate.commit,
                "instance_id": instance_id,
                "subject": candidate.subject,
                "change_size": candidate.additions + candidate.deletions,
                "suite_runs_before": len(verification.before_returncodes),
                "suite_runs_after": len(verification.after_returncodes),
                "status": status,
                "reason": verification.reason,
            }
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--max-changed-lines", type=int, default=15)
    parser.add_argument("--followup-days", type=int, default=60)
    parser.add_argument("--scan-cache", type=Path)
    parser.add_argument("--include-rejected", action="store_true")
    parser.add_argument("--verify-commit")
    parser.add_argument("--image")
    parser.add_argument("--runs", type=int, default=2)
    parser.add_argument(
        "--deselect",
        action="append",
        default=[],
        help="pytest node id to exclude as environment-dependent or flaky",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        help="pytest path to ignore as environment-dependent support material",
    )
    parser.add_argument(
        "--suite-command",
        help=(
            "project-native test command, parsed without a shell; cannot be combined "
            "with --deselect or --ignore"
        ),
    )
    parser.add_argument("--materialize-case", metavar="ID")
    parser.add_argument("--benchmark-root", type=Path, default=Path.cwd())
    parser.add_argument("--project")
    parser.add_argument("--python-version")
    parser.add_argument("--append-set")
    parser.add_argument("--batch-limit", type=int)
    parser.add_argument("--batch-start", type=int)
    parser.add_argument("--batch-attempts", type=int, default=50)
    parser.add_argument(
        "--anchor",
        help="only batch candidates that are ancestors of this compatible revision",
    )
    parser.add_argument(
        "--audit-file",
        type=Path,
        default=ROOT / "docs" / "clean_change_attempts.csv",
    )
    args = parser.parse_args(argv)

    head = _git(args.repo.resolve(), "rev-parse", "HEAD").strip()
    cache_value = None
    if args.scan_cache and args.scan_cache.is_file():
        cache_value = json.loads(args.scan_cache.read_text(encoding="utf-8"))
    if (
        cache_value
        and cache_value.get("head") == head
        and cache_value.get("max_changed_lines") == args.max_changed_lines
        and cache_value.get("followup_days") == args.followup_days
    ):
        candidates = [
            CleanCandidate(
                **{
                    **value,
                    "changed_files": tuple(value["changed_files"]),
                    "changed_functions": tuple(value["changed_functions"]),
                    "suspicious_followups": tuple(value["suspicious_followups"]),
                }
            )
            for value in cache_value["candidates"]
        ]
    else:
        candidates = scan_clean_commits(
            args.repo,
            max_changed_lines=args.max_changed_lines,
            followup_days=args.followup_days,
        )
        if args.scan_cache:
            args.scan_cache.parent.mkdir(parents=True, exist_ok=True)
            args.scan_cache.write_text(
                json.dumps(
                    {
                        "head": head,
                        "max_changed_lines": args.max_changed_lines,
                        "followup_days": args.followup_days,
                        "candidates": [candidate.to_dict() for candidate in candidates],
                    }
                ),
                encoding="utf-8",
            )
    if args.batch_limit:
        if args.batch_limit < 1 or not args.batch_start or args.batch_start < 1:
            parser.error("--batch-limit and a positive --batch-start are required")
        if not all((args.image, args.project, args.python_version, args.append_set)):
            parser.error(
                "batch mode requires --image, --project, --python-version, and --append-set"
            )
        ancestors: set[str] | None = None
        if args.anchor:
            ancestors = set(_git(args.repo.resolve(), "rev-list", args.anchor).splitlines())
        used_commits: set[str] = set()
        label_path = (
            args.benchmark_root
            / "benchmark"
            / "labels"
            / f"{args.append_set}.jsonl"
        )
        if label_path.is_file():
            for line in label_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                source = Label.model_validate_json(line).source
                prefix = f"{args.project} commit "
                if source.startswith(prefix):
                    used_commits.add(source.removeprefix(prefix))
        selected = [
            candidate
            for candidate in reversed(candidates)
            if candidate.eligible
            and candidate.commit not in used_commits
            and candidate.changed_functions
            and (ancestors is None or candidate.commit in ancestors)
            and not re.search(
                r"\b(bump|release|version)\b", candidate.subject, re.IGNORECASE
            )
            and all(
                Path(name).name != "setup.py"
                and "version" not in Path(name).stem.lower()
                for name in candidate.changed_files
            )
        ]
        accepted = 0
        attempted = 0
        for candidate in selected:
            if accepted >= args.batch_limit or attempted >= args.batch_attempts:
                break
            attempted += 1
            verification = verify_clean_candidate(
                args.repo,
                candidate,
                image=args.image,
                runs=args.runs,
                deselects=args.deselect,
                ignores=args.ignore,
                suite_command=(shlex.split(args.suite_command) if args.suite_command else None),
            )
            instance_id = ""
            if verification.accepted:
                instance_id = f"clean_{args.batch_start + accepted:03d}"
                materialize_clean_case(
                    args.repo,
                    candidate,
                    benchmark_root=args.benchmark_root,
                    instance_id=instance_id,
                    project=args.project,
                    python_version=args.python_version,
                    environment=args.image,
                    append_set=args.append_set,
                )
                accepted += 1
            _append_attempt_audit(
                args.audit_file,
                project=args.project,
                candidate=candidate,
                verification=verification,
                instance_id=instance_id,
            )
            print(
                json.dumps(
                    {
                        "commit": candidate.commit,
                        "subject": candidate.subject,
                        "accepted": verification.accepted,
                        "instance_id": instance_id,
                        "before": verification.before_returncodes,
                        "after": verification.after_returncodes,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
        if accepted < args.batch_limit:
            print(
                json.dumps(
                    {
                        "error": "batch target not reached",
                        "accepted": accepted,
                        "target": args.batch_limit,
                        "attempted": attempted,
                    }
                ),
                file=sys.stderr,
            )
            return 2
        return 0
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
            args.repo,
            matches[0],
            image=args.image,
            runs=args.runs,
            deselects=args.deselect,
            ignores=args.ignore,
            suite_command=(shlex.split(args.suite_command) if args.suite_command else None),
        )
        instance_id = ""
        if args.materialize_case:
            if not verification.accepted:
                _append_attempt_audit(
                    args.audit_file,
                    project=args.project or args.repo.name,
                    candidate=matches[0],
                    verification=verification,
                    instance_id="",
                )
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
            instance_id = args.materialize_case
            _append_attempt_audit(
                args.audit_file,
                project=args.project,
                candidate=matches[0],
                verification=verification,
                instance_id=instance_id,
            )
            print(
                json.dumps(
                    {"instance": instance.model_dump(), "label": label.model_dump()}
                )
            )
            return 0
        _append_attempt_audit(
            args.audit_file,
            project=args.project or args.repo.name,
            candidate=matches[0],
            verification=verification,
            instance_id=instance_id,
        )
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
