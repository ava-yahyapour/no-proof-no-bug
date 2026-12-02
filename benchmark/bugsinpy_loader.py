"""Build reproducible benchmark instances from BugsInPy metadata.

The loader never exposes labels or hidden tests in the public workspace.  It
uses a cached upstream repository, exports exact commits without Git history,
copies the fixed regression test into both private versions, builds a pinned
Docker environment, and accepts a case only after two successful reproductions.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from shared.schemas import BugLocation, GroundTruth, TestCase


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUGSINPY = ROOT / "vendor" / "BugsInPy"


@dataclass(frozen=True)
class BugMetadata:
    project: str
    bug_id: str
    python_version: str
    buggy_commit: str
    fixed_commit: str
    test_files: tuple[str, ...]
    test_command: str
    github_url: str
    requirements_file: Path


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


class BuildError(RuntimeError):
    """Raised when a benchmark case cannot be built or reproduced."""


def _run(
    command: Sequence[str],
    *,
    cwd: Path | None = None,
    timeout: int = 900,
    check: bool = True,
) -> CommandResult:
    completed = subprocess.run(
        list(command),
        cwd=cwd,
        text=True,
        capture_output=True,
        timeout=timeout,
        check=False,
    )
    result = CommandResult(completed.returncode, completed.stdout, completed.stderr)
    if check and completed.returncode != 0:
        rendered = shlex.join(command)
        raise BuildError(
            f"command failed ({completed.returncode}): {rendered}\n"
            f"stdout:\n{completed.stdout[-4000:]}\n"
            f"stderr:\n{completed.stderr[-4000:]}"
        )
    return result


def _read_shell_assignments(path: Path) -> dict[str, str]:
    assignments: dict[str, str] = {}
    assignment = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = assignment.match(line)
        if not match:
            continue
        key, raw_value = match.groups()
        try:
            parts = shlex.split(raw_value, comments=True, posix=True)
        except ValueError as error:
            raise BuildError(f"cannot parse {path}: {line}") from error
        assignments[key] = parts[0] if parts else ""
    return assignments


def load_metadata(project: str, bug_id: str, bugsinpy_root: Path = DEFAULT_BUGSINPY) -> BugMetadata:
    project_dir = bugsinpy_root / "projects" / project
    bug_dir = project_dir / "bugs" / str(bug_id)
    if not bug_dir.is_dir():
        raise BuildError(f"unknown BugsInPy case: {project} bug {bug_id}")

    bug = _read_shell_assignments(bug_dir / "bug.info")
    project_info = _read_shell_assignments(project_dir / "project.info")
    required = ["python_version", "buggy_commit_id", "fixed_commit_id", "test_file"]
    missing = [key for key in required if key not in bug]
    if missing:
        raise BuildError(f"{bug_dir / 'bug.info'} is missing: {', '.join(missing)}")
    if not project_info.get("github_url"):
        raise BuildError(f"{project_dir / 'project.info'} has no github_url")

    test_files = tuple(item for item in bug["test_file"].split(";") if item)
    test_command = (bug_dir / "run_test.sh").read_text(encoding="utf-8").strip()
    if not test_command:
        raise BuildError(f"empty test command for {project} bug {bug_id}")
    return BugMetadata(
        project=project,
        bug_id=str(bug_id),
        python_version=bug["python_version"],
        buggy_commit=bug["buggy_commit_id"],
        fixed_commit=bug["fixed_commit_id"],
        test_files=test_files,
        test_command=test_command,
        github_url=project_info["github_url"],
        requirements_file=bug_dir / "requirements.txt",
    )


def _ensure_repository(
    metadata: BugMetadata,
    cache_dir: Path,
    *,
    allow_network: bool = True,
) -> Path:
    repository = cache_dir / metadata.project
    cache_dir.mkdir(parents=True, exist_ok=True)
    if not repository.exists():
        if not allow_network:
            raise BuildError(
                f"offline mode requires a cached repository: {repository}"
            )
        _run(["git", "clone", metadata.github_url, str(repository)], timeout=1800)
    elif not (repository / ".git").is_dir():
        raise BuildError(f"cache path is not a Git repository: {repository}")
    if allow_network:
        _run(
            ["git", "fetch", "--all", "--tags", "--prune"],
            cwd=repository,
            timeout=1800,
        )
    for commit in (metadata.fixed_commit, metadata.buggy_commit):
        _run(["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=repository)
    return repository


def _safe_extract(archive: Path, destination: Path) -> None:
    destination.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as stream:
        for member in stream.getmembers():
            resolved = (destination / member.name).resolve()
            if destination.resolve() not in resolved.parents and resolved != destination.resolve():
                raise BuildError(f"unsafe archive path: {member.name}")
        stream.extractall(destination, filter="data")


def _export_commit(repository: Path, commit: str, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    with tempfile.NamedTemporaryFile(suffix=".tar") as temp_archive:
        _run(
            ["git", "archive", "--format=tar", "-o", temp_archive.name, commit],
            cwd=repository,
        )
        _safe_extract(Path(temp_archive.name), destination)


def _source_changed_files(repository: Path, fixed: str, buggy: str) -> list[str]:
    output = _run(
        ["git", "diff", "--name-only", fixed, buggy, "--"], cwd=repository
    ).stdout
    changed: list[str] = []
    for name in output.splitlines():
        path = Path(name)
        lowered = [part.lower() for part in path.parts]
        is_test = any(part in {"test", "tests"} or part.startswith("test_") for part in lowered)
        if path.suffix == ".py" and not is_test:
            changed.append(path.as_posix())
    if not changed:
        raise BuildError("no changed non-test Python files found")
    return changed


def _source_diff(repository: Path, fixed: str, buggy: str, files: Sequence[str]) -> str:
    return _run(["git", "diff", "--no-ext-diff", fixed, buggy, "--", *files], cwd=repository).stdout


def _added_locations(diff: str) -> tuple[str, list[int]]:
    current_file = ""
    current_line = 0
    first_file = ""
    lines: list[int] = []
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:]
            if not first_file:
                first_file = current_file
        elif line.startswith("@@"):
            match = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if match:
                current_line = int(match.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            if current_file == first_file:
                lines.append(current_line)
            current_line += 1
        elif not line.startswith("-"):
            current_line += 1
    return first_file, lines


def _change_size(diff: str) -> int:
    return sum(
        1
        for line in diff.splitlines()
        if (line.startswith("+") or line.startswith("-"))
        and not line.startswith("+++")
        and not line.startswith("---")
    )


def _copy_fixed_tests(metadata: BugMetadata, fixed: Path, buggy: Path) -> None:
    for relative in metadata.test_files:
        source = fixed / relative
        target = buggy / relative
        if not source.is_file():
            raise BuildError(f"fixed regression test is missing: {source}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def _remove_hidden_tests(workspace: Path, test_files: Iterable[str]) -> None:
    for relative in test_files:
        target = workspace / relative
        if target.is_file():
            target.unlink()
        parent = target.parent
        while parent != workspace and parent.is_dir() and not any(parent.iterdir()):
            parent.rmdir()
            parent = parent.parent
    git_path = workspace / ".git"
    if git_path.is_dir():
        shutil.rmtree(git_path)
    elif git_path.exists():
        git_path.unlink()


def _clean_requirements(metadata: BugMetadata) -> str:
    kept: list[str] = []
    for raw_line in metadata.requirements_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-e ", "git+", "-r ", "--requirement")):
            continue
        kept.append(line)
    # PySnooper's Chinese-output regression test imports this test helper, but
    # BugsInPy's captured requirements omit it.
    if metadata.project.lower() == "pysnooper":
        kept.append("python_toolbox")
    return "\n".join(kept) + "\n"


def _write_docker_context(metadata: BugMetadata, context: Path) -> str:
    context.mkdir(parents=True, exist_ok=True)
    (context / "requirements.txt").write_text(_clean_requirements(metadata), encoding="utf-8")
    dockerfile = f"""FROM python:{metadata.python_version}-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN if grep -qE 'stretch|buster' /etc/apt/sources.list 2>/dev/null; then \\
      sed -i \\
        -e 's|deb.debian.org/debian|archive.debian.org/debian|g' \\
        -e 's|security.debian.org/debian-security|archive.debian.org/debian-security|g' \\
        -e '/-updates/d' /etc/apt/sources.list; \\
    fi \\
    && apt-get -o Acquire::Check-Valid-Until=false update \\
    && apt-get install -y --allow-unauthenticated --no-install-recommends build-essential git \\
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --upgrade 'pip<24.1' 'setuptools<69' wheel \\
    && python -m pip install -r /tmp/requirements.txt \\
    && python -m pip install 'coverage<7.3' 'pytest-timeout==1.4.2'
WORKDIR /work
"""
    (context / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    version_tag = metadata.python_version.replace(".", "-")
    safe_project = re.sub(r"[^a-z0-9_.-]+", "-", metadata.project.lower())
    return f"evcr-{safe_project}-{metadata.bug_id}:py{version_tag}"


def _normalise_test_command(command: str) -> str:
    stripped = command.strip()
    if stripped.startswith("pytest "):
        return "python -m " + stripped
    return stripped


def _run_hidden_test(image: str, workspace: Path, command: str) -> CommandResult:
    return _run(
        [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--memory",
            "2g",
            "--cpus",
            "1",
            "--pids-limit",
            "256",
            "-v",
            f"{workspace.resolve()}:/work",
            "-w",
            "/work",
            image,
            "/bin/sh",
            "-lc",
            _normalise_test_command(command),
        ],
        timeout=180,
        check=False,
    )


def _append_jsonl(path: Path, model: TestCase | GroundTruth) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_ids: set[str] = set()
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                existing_ids.add(json.loads(line)["instance_id"])
    if model.instance_id in existing_ids:
        return
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(model.as_dict(), sort_keys=True) + "\n")


def build_case(
    project: str,
    bug_id: str,
    *,
    instance_id: str,
    bugsinpy_root: Path = DEFAULT_BUGSINPY,
    root: Path = ROOT,
    build_image: bool = True,
    reproduce: bool = True,
    allow_network: bool = True,
    image_override: str | None = None,
) -> tuple[TestCase, GroundTruth]:
    metadata = load_metadata(project, bug_id, bugsinpy_root)
    repository = _ensure_repository(
        metadata,
        root / ".cache" / "projects",
        allow_network=allow_network,
    )
    case_root = root / "workspaces" / instance_id
    private_root = root / ".cache" / "private" / instance_id
    fixed_private = private_root / "before"
    buggy_private = private_root / "after"
    _export_commit(repository, metadata.fixed_commit, fixed_private)
    _export_commit(repository, metadata.buggy_commit, buggy_private)
    _copy_fixed_tests(metadata, fixed_private, buggy_private)

    changed_files = _source_changed_files(
        repository, metadata.fixed_commit, metadata.buggy_commit
    )
    diff = _source_diff(repository, metadata.fixed_commit, metadata.buggy_commit, changed_files)
    bug_file, bug_lines = _added_locations(diff)

    if case_root.exists():
        shutil.rmtree(case_root)
    shutil.copytree(fixed_private, case_root / "before")
    shutil.copytree(buggy_private, case_root / "after")
    _remove_hidden_tests(case_root / "before", metadata.test_files)
    _remove_hidden_tests(case_root / "after", metadata.test_files)

    context = root / "benchmark" / "docker" / instance_id
    generated_image = _write_docker_context(metadata, context)
    image = image_override or generated_image
    if build_image:
        if image_override:
            raise BuildError("image_override cannot be combined with build_image=True")
        _run(["docker", "build", "-t", image, str(context)], timeout=3600)

    failure_type = "assertion"
    if reproduce:
        attempts: list[tuple[CommandResult, CommandResult]] = []
        for _ in range(2):
            before = _run_hidden_test(image, fixed_private, metadata.test_command)
            after = _run_hidden_test(image, buggy_private, metadata.test_command)
            attempts.append((before, after))
        if any(before.returncode != 0 or after.returncode == 0 for before, after in attempts):
            summary = [
                {
                    "before": item[0].returncode,
                    "after": item[1].returncode,
                    "before_tail": item[0].stdout[-1000:] + item[0].stderr[-1000:],
                    "after_tail": item[1].stdout[-1000:] + item[1].stderr[-1000:],
                }
                for item in attempts
            ]
            raise BuildError(f"case did not reproduce twice: {json.dumps(summary, indent=2)}")
        after_output = attempts[-1][1].stdout + attempts[-1][1].stderr
        failure_type = "assertion" if "AssertionError" in after_output else "exception"

    test_case = TestCase(
        instance_id=instance_id,
        project=project,
        diff=diff,
        changed_files=changed_files,
        workspace=f"workspaces/{instance_id}/after",
        python_version=metadata.python_version,
    )
    label = GroundTruth(
        instance_id=instance_id,
        kind="real_bug",
        source=f"BugsInPy {project} bug {bug_id}",
        bug_location=BugLocation(file=bug_file or changed_files[0], lines=bug_lines),
        hidden_tests=list(metadata.test_files),
        change_size=_change_size(diff),
        failure_type=failure_type,
        environment=image,
    )
    _append_jsonl(root / "benchmark" / "instances" / "dev.jsonl", test_case)
    _append_jsonl(root / "benchmark" / "labels" / "dev.jsonl", label)
    return test_case, label


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True)
    parser.add_argument("--bug-id", required=True)
    parser.add_argument("--instance-id", required=True)
    parser.add_argument("--bugsinpy-root", type=Path, default=DEFAULT_BUGSINPY)
    parser.add_argument("--no-build", action="store_true")
    parser.add_argument("--no-reproduce", action="store_true")
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only cached Git repositories; do not clone or fetch",
    )
    parser.add_argument(
        "--reuse-image",
        help="existing compatible Docker image to use instead of building a new one",
    )
    args = parser.parse_args()
    if args.reuse_image and not args.no_build:
        parser.error("--reuse-image requires --no-build")
    case, label = build_case(
        args.project,
        args.bug_id,
        instance_id=args.instance_id,
        bugsinpy_root=args.bugsinpy_root,
        build_image=not args.no_build,
        reproduce=not args.no_reproduce,
        allow_network=not args.offline,
        image_override=args.reuse_image,
    )
    print(json.dumps({"case": case.as_dict(), "label": label.as_dict()}, indent=2))


if __name__ == "__main__":
    main()
