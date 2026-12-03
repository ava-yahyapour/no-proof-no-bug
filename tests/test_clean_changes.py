import os
import subprocess
from pathlib import Path

from benchmark.clean_changes import (
    materialize_clean_case,
    scan_clean_commits,
    verify_clean_candidate,
)
from shared.schemas import Instance, Label


def _git(repo: Path, *arguments: str, date: str | None = None) -> str:
    env = dict(os.environ)
    if date:
        env.update(GIT_AUTHOR_DATE=date, GIT_COMMITTER_DATE=date)
    return subprocess.run(
        ["git", "-C", str(repo), *arguments],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    ).stdout.strip()


def _commit(repo: Path, message: str, date: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message, date=date)
    return _git(repo, "rev-parse", "HEAD")


def _repository(tmp_path: Path) -> tuple[Path, str, str]:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.name", "Fixture")
    _git(repo, "config", "user.email", "fixture@example.com")
    (repo / "core.py").write_text("def value():\n    result = 1\n    return result\n")
    (repo / "test_core.py").write_text("def test_value():\n    assert True\n")
    _commit(repo, "Initial source", "2026-01-01T12:00:00+00:00")

    (repo / "core.py").write_text("def value():\n    answer = 1\n    return answer\n")
    followed_by_fix = _commit(repo, "Rename local", "2026-01-05T12:00:00+00:00")

    (repo / "core.py").write_text("def value():\n    answer = 2\n    return answer\n")
    _commit(repo, "Fix value bug", "2026-01-20T12:00:00+00:00")

    (repo / "core.py").write_text(
        'def value():\n    """Return the configured value."""\n    answer = 2\n    return answer\n'
    )
    eligible = _commit(repo, "Document value", "2026-04-01T12:00:00+00:00")
    return repo, followed_by_fix, eligible


def test_scanner_rejects_later_fix_and_keeps_small_clean_commit(tmp_path) -> None:
    repo, followed_by_fix, eligible = _repository(tmp_path)
    by_commit = {candidate.commit: candidate for candidate in scan_clean_commits(repo)}

    assert not by_commit[followed_by_fix].eligible
    assert by_commit[followed_by_fix].suspicious_followups
    assert by_commit[eligible].eligible
    assert by_commit[eligible].changed_files == ("core.py",)
    assert by_commit[eligible].changed_functions == ("core.py::value",)


def test_clean_verification_runs_both_revisions_with_safety_limits(tmp_path) -> None:
    repo, _, eligible = _repository(tmp_path)
    candidate = next(
        candidate for candidate in scan_clean_commits(repo) if candidate.commit == eligible
    )
    commands = []

    def fake_runner(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    result = verify_clean_candidate(
        repo, candidate, image="fixture:latest", runs=2, runner=fake_runner
    )

    assert result.accepted
    assert result.before_returncodes == result.after_returncodes == (0, 0)
    assert len(commands) == 4
    assert all("--network" in command and "none" in command for command in commands)
    assert all("--read-only" in command for command in commands)
    assert all("--cap-drop" in command and "ALL" in command for command in commands)


def test_clean_verification_supports_project_native_suite(tmp_path) -> None:
    repo, _, eligible = _repository(tmp_path)
    candidate = next(
        candidate for candidate in scan_clean_commits(repo) if candidate.commit == eligible
    )
    commands = []

    def fake_runner(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    result = verify_clean_candidate(
        repo,
        candidate,
        image="fixture:latest",
        runs=1,
        suite_command=("python", "-m", "project.tests", "--quiet"),
        runner=fake_runner,
    )

    assert result.accepted
    assert len(commands) == 2
    assert all(
        command[-4:] == ["python", "-m", "project.tests", "--quiet"]
        for command in commands
    )


def test_clean_materializer_exports_revisions_and_appends_records(tmp_path) -> None:
    repo, _, eligible = _repository(tmp_path)
    candidate = next(
        candidate for candidate in scan_clean_commits(repo) if candidate.commit == eligible
    )
    root = tmp_path / "benchmark-root"

    instance, label = materialize_clean_case(
        repo,
        candidate,
        benchmark_root=root,
        instance_id="clean_001",
        project="fixture",
        python_version="3.11",
        environment="fixture:latest",
        append_set="dev",
    )

    before = root / "workspaces" / "clean_001" / "before"
    after = root / "workspaces" / "clean_001" / "after"
    assert "configured value" not in (before / "core.py").read_text()
    assert "configured value" in (after / "core.py").read_text()
    assert not (before / ".git").exists()
    assert Instance.model_validate_json(
        (root / "benchmark" / "instances" / "dev.jsonl").read_text()
    ) == instance
    assert Label.model_validate_json(
        (root / "benchmark" / "labels" / "dev.jsonl").read_text()
    ) == label
