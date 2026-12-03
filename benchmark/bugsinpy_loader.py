"""Build reproducible benchmark instances from BugsInPy metadata.

The loader never exposes labels or hidden tests in the public workspace.  It
uses a cached upstream repository, exports exact commits without Git history,
copies the fixed regression test into both private versions, builds a pinned
Docker environment, and accepts a case only after two successful reproductions.
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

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
    patch_file: Path | None = None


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
    assignment = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")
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
        patch_file=bug_dir / "bug_patch.txt",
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
    root = destination.resolve()
    with tarfile.open(archive) as stream:
        for member in stream.getmembers():
            resolved = (destination / member.name).resolve()
            if root not in resolved.parents and resolved != root:
                raise BuildError(f"unsafe archive path: {member.name}")
            if member.issym() or member.islnk():
                link = Path(member.linkname)
                if link.is_absolute():
                    raise BuildError(f"unsafe archive link: {member.name}")
                base = destination / Path(member.name).parent if member.issym() else destination
                target = (base / link).resolve()
                if root not in target.parents and target != root:
                    raise BuildError(f"unsafe archive link: {member.name}")
        # tarfile's data filter resolves some safe repository-relative
        # symlinks against the extraction root rather than their parent. We
        # validate every path and link above, then use the trusted extractor.
        stream.extractall(destination, filter="fully_trusted")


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


def _source_files_from_patch(patch: str) -> list[str]:
    changed: list[str] = []
    for line in patch.splitlines():
        if not line.startswith("+++ b/"):
            continue
        name = line[6:]
        path = Path(name)
        lowered = [part.lower() for part in path.parts]
        is_test = any(
            part in {"test", "tests"} or part.startswith("test_")
            for part in lowered
        )
        if path.suffix == ".py" and not is_test and name not in changed:
            changed.append(name)
    if not changed:
        raise BuildError("bug patch has no changed non-test Python files")
    return changed


def _all_files_from_patch(patch: str) -> list[str]:
    changed: list[str] = []
    old_name = ""
    for line in patch.splitlines():
        if line.startswith("--- a/"):
            old_name = line[6:]
        elif line.startswith("+++ "):
            name = line[6:] if line.startswith("+++ b/") else old_name
            if name and name != "/dev/null" and name not in changed:
                changed.append(name)
            old_name = ""
    return changed


def _workspace_source_diff(before: Path, after: Path, files: Sequence[str]) -> str:
    chunks: list[str] = []
    for name in files:
        result = _run(
            [
                "git",
                "diff",
                "--no-index",
                "--no-ext-diff",
                "--unified=3",
                str(before / name),
                str(after / name),
            ],
            check=False,
        )
        if result.returncode not in {0, 1}:
            raise BuildError(f"could not diff reconstructed file: {name}")
        if result.returncode == 0:
            continue
        lines = result.stdout.splitlines()
        if len(lines) < 4:
            raise BuildError(f"incomplete reconstructed diff: {name}")
        lines = [
            f"diff --git a/{name} b/{name}"
            if line.startswith("diff --git ")
            else f"--- a/{name}"
            if line.startswith("--- ")
            else f"+++ b/{name}"
            if line.startswith("+++ ")
            else line
            for line in lines
        ]
        chunks.append("\n".join(lines) + "\n")
    diff = "".join(chunks)
    if not diff:
        raise BuildError("reconstructed bug patch produced an empty source diff")
    return diff


def _reconstruct_buggy_from_patch(
    metadata: BugMetadata, fixed: Path, buggy: Path
) -> tuple[list[str], str]:
    if metadata.patch_file is None or not metadata.patch_file.is_file():
        raise BuildError(f"missing bug patch for {metadata.project} bug {metadata.bug_id}")
    patch = metadata.patch_file.read_text(encoding="utf-8")
    changed_files = _source_files_from_patch(patch)
    if buggy.exists():
        shutil.rmtree(buggy)
    shutil.copytree(fixed, buggy)
    command = [
        "patch",
        "-p1",
        "-R",
        "--batch",
        "-i",
        str(metadata.patch_file.resolve()),
    ]
    _run(command, cwd=buggy)
    # BugsInPy patches can also contain tests or documentation. Restore every
    # non-source path so the public change contains only the reviewed Python
    # production files while the fixed regression test remains identical.
    for name in _all_files_from_patch(patch):
        if name in changed_files:
            continue
        source = fixed / name
        target = buggy / name
        if source.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        elif target.is_file():
            target.unlink()
    return changed_files, _workspace_source_diff(fixed, buggy, changed_files)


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
        elif line.startswith("-") and not line.startswith("---"):
            if current_file == first_file:
                lines.append(current_line)
        elif not line.startswith("-"):
            current_line += 1
    return first_file, list(dict.fromkeys(line for line in lines if line > 0))


def _change_size(diff: str) -> int:
    return sum(
        1
        for line in diff.splitlines()
        if line.startswith(("+", "-"))
        and not line.startswith("+++")
        and not line.startswith("---")
    )


def _copy_fixed_tests(metadata: BugMetadata, fixed: Path, buggy: Path) -> None:
    parents: list[Path] = []
    for relative in metadata.test_files:
        source = fixed / relative
        if not source.is_file():
            raise BuildError(f"fixed regression test is missing: {source}")
        parent = Path(relative).parent
        if parent == Path("."):
            target = buggy / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        elif not any(existing == parent or existing in parent.parents for existing in parents):
            parents = [existing for existing in parents if parent not in existing.parents]
            parents.append(parent)

    # Regression tests frequently import adjacent conftest/helper modules that
    # did not exist at the buggy commit. Overlay the fixed test package only in
    # the private reproduction workspace. The public workspaces are copied
    # before this function is called, so these fixed tests cannot leak.
    for parent in parents:
        shutil.copytree(fixed / parent, buggy / parent, dirs_exist_ok=True)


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


def _requirement_lines(path: Path) -> list[str]:
    kept: list[str] = []
    if not path.is_file():
        return kept
    raw = path.read_bytes()
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    for raw_line in raw.decode(encoding).splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith(("-e ", "git+", "-r ", "--requirement")):
            continue
        if line.lower().replace("_", "-") == "pkg-resources==0.0.0":
            continue
        kept.append(line)
    return kept


def _extend_missing_requirements(kept: list[str], candidates: Iterable[str]) -> None:
    def package_name(requirement: str) -> str:
        match = re.match(r"[A-Za-z0-9_.-]+", requirement)
        return match.group(0).lower().replace("_", "-") if match else requirement

    names = {package_name(item) for item in kept}
    for item in candidates:
        name = package_name(item)
        if name not in names:
            kept.append(item)
            names.add(name)


def _clean_requirements(
    metadata: BugMetadata, project_root: Path | None = None
) -> str:
    kept = _requirement_lines(metadata.requirements_file)
    # BugsInPy setup scripts often ran ``setup.py install``. Capture ordinary
    # runtime/test files and simple literal ``install_requires`` lists so the
    # constrained image contains those dependencies without installing the
    # project itself from the network.
    if project_root is not None:
        for name in ("requirements.txt", "test_requirements.txt"):
            _extend_missing_requirements(kept, _requirement_lines(project_root / name))
        setup_path = project_root / "setup.py"
        if setup_path.is_file():
            try:
                tree = ast.parse(setup_path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                tree = None
            literal_lists: dict[str, list[str]] = {}
            if tree is not None:
                for node in tree.body:
                    if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                        continue
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    value = node.value
                    try:
                        items = ast.literal_eval(value)
                    except (ValueError, TypeError):
                        continue
                    if not isinstance(items, (list, tuple)) or not all(
                        isinstance(item, str) for item in items
                    ):
                        continue
                    for target in targets:
                        if isinstance(target, ast.Name):
                            literal_lists[target.id] = list(items)
                for node in ast.walk(tree):
                    if not isinstance(node, ast.Call):
                        continue
                    for keyword in node.keywords:
                        if keyword.arg != "install_requires":
                            continue
                        if isinstance(keyword.value, ast.Name):
                            _extend_missing_requirements(
                                kept, literal_lists.get(keyword.value.id, [])
                            )
                        else:
                            try:
                                items = ast.literal_eval(keyword.value)
                            except (ValueError, TypeError):
                                continue
                            if isinstance(items, (list, tuple)):
                                _extend_missing_requirements(
                                    kept,
                                    (item for item in items if isinstance(item, str)),
                                )
    # PySnooper's Chinese-output regression test imports this test helper, but
    # BugsInPy's captured requirements omit it.
    if metadata.project.lower() == "pysnooper":
        _extend_missing_requirements(kept, ("python_toolbox", "six"))
    return "\n".join(kept) + "\n"


def _write_docker_context(
    metadata: BugMetadata, context: Path, project_root: Path | None = None
) -> str:
    context.mkdir(parents=True, exist_ok=True)
    (context / "requirements.txt").write_text(
        _clean_requirements(metadata, project_root), encoding="utf-8"
    )
    dockerfile = f"""FROM python:{metadata.python_version}-slim
ENV PIP_DISABLE_PIP_VERSION_CHECK=1
RUN if grep -qE 'stretch|buster' /etc/apt/sources.list 2>/dev/null; then \\
      sed -i \\
        -e 's|deb.debian.org/debian|archive.debian.org/debian|g' \\
        -e 's|security.debian.org/debian-security|archive.debian.org/debian-security|g' \\
        -e '/-updates/d' /etc/apt/sources.list; \\
    fi \\
    && apt-get -o Acquire::Check-Valid-Until=false update \\
    && apt-get install -y --allow-unauthenticated --no-install-recommends build-essential git libffi-dev libssl-dev \\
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
    lines: list[str] = []
    for raw_line in command.strip().splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("pytest "):
            stripped = "python -m pytest -o addopts='' " + stripped.removeprefix(
                "pytest "
            )
        elif stripped.startswith("tox "):
            # BugsInPy uses ``tox`` as a pytest launcher in several captured
            # commands. Running tox would try to create a networked nested
            # environment, so execute the already-pinned image's pytest.
            stripped = "python -m pytest -o addopts='' " + stripped.removeprefix(
                "tox "
            )
        lines.append(stripped)
    return "\n".join(lines)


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
            "--env",
            "LANG=C",
            "--env",
            "LC_ALL=C",
            "--env",
            "PYTHONUTF8=0",
            "--env",
            "PYTHONCOERCECLOCALE=0",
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


def _append_jsonl(
    path: Path, model: TestCase | GroundTruth, *, replace_existing: bool = False
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, object]] = []
    matched = False
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                record = json.loads(line)
                if record["instance_id"] == model.instance_id:
                    matched = True
                    replacement = model.as_dict()
                    if record == replacement:
                        return
                    if not replace_existing:
                        raise BuildError(
                            f"{path} already contains a different {model.instance_id} record"
                        )
                    record = replacement
                records.append(record)
    if not matched:
        records.append(model.as_dict())
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        "".join(json.dumps(record, sort_keys=True) + "\n" for record in records),
        encoding="utf-8",
    )
    temporary.replace(path)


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
    replace_existing: bool = False,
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
    if metadata.patch_file is not None and metadata.patch_file.is_file():
        changed_files, diff = _reconstruct_buggy_from_patch(
            metadata, fixed_private, buggy_private
        )
    else:
        _export_commit(repository, metadata.buggy_commit, buggy_private)
        _copy_fixed_tests(metadata, fixed_private, buggy_private)
        changed_files = _source_changed_files(
            repository, metadata.fixed_commit, metadata.buggy_commit
        )
        diff = _source_diff(
            repository, metadata.fixed_commit, metadata.buggy_commit, changed_files
        )
    bug_file, bug_lines = _added_locations(diff)

    if case_root.exists():
        shutil.rmtree(case_root)
    shutil.copytree(fixed_private, case_root / "before")
    shutil.copytree(buggy_private, case_root / "after")
    _remove_hidden_tests(case_root / "before", metadata.test_files)
    _remove_hidden_tests(case_root / "after", metadata.test_files)

    context = root / "benchmark" / "docker" / instance_id
    generated_image = _write_docker_context(metadata, context, fixed_private)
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
    _append_jsonl(
        root / "benchmark" / "instances" / "dev.jsonl",
        test_case,
        replace_existing=replace_existing,
    )
    _append_jsonl(
        root / "benchmark" / "labels" / "dev.jsonl",
        label,
        replace_existing=replace_existing,
    )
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
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help="replace a different record with the same instance ID after reproduction",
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
        replace_existing=args.replace_existing,
    )
    print(json.dumps({"case": case.as_dict(), "label": label.as_dict()}, indent=2))


if __name__ == "__main__":
    main()
