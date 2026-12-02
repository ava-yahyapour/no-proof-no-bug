from pathlib import Path

import pytest

import benchmark.bugsinpy_loader as loader
from benchmark.bugsinpy_loader import (
    BugMetadata,
    CommandResult,
    _added_locations,
    _change_size,
    load_metadata,
)

BUGSINPY_ROOT = Path(__file__).resolve().parents[1] / "vendor" / "BugsInPy"


@pytest.mark.skipif(
    not (BUGSINPY_ROOT / "projects" / "thefuck" / "bugs" / "1").is_dir(),
    reason="requires the optional local BugsInPy checkout",
)
def test_loads_real_bugsinpy_metadata() -> None:
    metadata = load_metadata("thefuck", "1", BUGSINPY_ROOT)
    assert metadata.python_version == "3.7.0"
    assert metadata.fixed_commit.startswith("444908")
    assert metadata.buggy_commit.startswith("2ced7a")
    assert metadata.test_files == ("tests/rules/test_pip_unknown_command.py",)
    assert "test_get_new_command" in metadata.test_command


def test_extracts_added_line_numbers() -> None:
    diff = """diff --git a/pkg/a.py b/pkg/a.py
--- a/pkg/a.py
+++ b/pkg/a.py
@@ -8,3 +8,4 @@
 keep
-old
+new
+extra
 tail
"""
    file_name, lines = _added_locations(diff)
    assert file_name == "pkg/a.py"
    assert lines == [9, 10]
    assert _change_size(diff) == 3


def test_offline_repository_check_never_fetches(tmp_path: Path, monkeypatch) -> None:
    repository = tmp_path / "projects" / "demo"
    (repository / ".git").mkdir(parents=True)
    metadata = BugMetadata(
        project="demo",
        bug_id="1",
        python_version="3.11",
        buggy_commit="buggy",
        fixed_commit="fixed",
        test_files=("tests/test_demo.py",),
        test_command="pytest tests/test_demo.py",
        github_url="https://example.invalid/demo.git",
        requirements_file=tmp_path / "requirements.txt",
    )
    commands: list[list[str]] = []

    def fake_run(command, **kwargs):
        commands.append(list(command))
        return CommandResult(0, "", "")

    monkeypatch.setattr(loader, "_run", fake_run)
    resolved = loader._ensure_repository(
        metadata,
        tmp_path / "projects",
        allow_network=False,
    )

    assert resolved == repository
    assert commands == [
        ["git", "cat-file", "-e", "fixed^{commit}"],
        ["git", "cat-file", "-e", "buggy^{commit}"],
    ]
