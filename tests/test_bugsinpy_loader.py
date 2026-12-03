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


def test_reconstructs_only_source_files_from_bug_patch(tmp_path: Path) -> None:
    fixed = tmp_path / "fixed"
    buggy = tmp_path / "buggy"
    (fixed / "pkg").mkdir(parents=True)
    (fixed / "tests").mkdir()
    (fixed / "pkg" / "core.py").write_text("VALUE = 2\n")
    (fixed / "tests" / "test_core.py").write_text("assert VALUE == 2\n")
    patch = tmp_path / "bug_patch.txt"
    patch.write_text(
        """diff --git a/pkg/core.py b/pkg/core.py
--- a/pkg/core.py
+++ b/pkg/core.py
@@ -1 +1 @@
-VALUE = 1
+VALUE = 2
diff --git a/tests/test_core.py b/tests/test_core.py
--- a/tests/test_core.py
+++ b/tests/test_core.py
@@ -1 +1 @@
-assert VALUE == 1
+assert VALUE == 2
"""
    )
    metadata = BugMetadata(
        project="demo",
        bug_id="1",
        python_version="3.11",
        buggy_commit="buggy",
        fixed_commit="fixed",
        test_files=("tests/test_core.py",),
        test_command="pytest tests/test_core.py",
        github_url="https://example.invalid/demo.git",
        requirements_file=tmp_path / "requirements.txt",
        patch_file=patch,
    )

    files, diff = loader._reconstruct_buggy_from_patch(metadata, fixed, buggy)

    assert files == ["pkg/core.py"]
    assert (buggy / "pkg" / "core.py").read_text() == "VALUE = 1\n"
    assert (buggy / "tests" / "test_core.py").read_text() == "assert VALUE == 2\n"
    assert "-VALUE = 2" in diff
    assert "+VALUE = 1" in diff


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


def test_fixed_test_overlay_includes_private_support_modules(tmp_path: Path) -> None:
    fixed = tmp_path / "fixed"
    buggy = tmp_path / "buggy"
    (fixed / "tests").mkdir(parents=True)
    (buggy / "tests").mkdir(parents=True)
    (fixed / "tests" / "test_demo.py").write_text("from .helper import VALUE\n")
    (fixed / "tests" / "helper.py").write_text("VALUE = 1\n")
    (buggy / "tests" / "test_demo.py").write_text("old test\n")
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

    loader._copy_fixed_tests(metadata, fixed, buggy)

    assert (buggy / "tests" / "test_demo.py").read_text() == "from .helper import VALUE\n"
    assert (buggy / "tests" / "helper.py").read_text() == "VALUE = 1\n"


def test_jsonl_writer_requires_explicit_replacement(tmp_path: Path) -> None:
    path = tmp_path / "instances.jsonl"
    original = loader.TestCase(
        instance_id="case_001",
        project="demo",
        diff="old diff",
        changed_files=["pkg/core.py"],
        workspace="workspaces/case_001/after",
    )
    replacement = original.model_copy(update={"diff": "new diff"})
    loader._append_jsonl(path, original)

    with pytest.raises(loader.BuildError, match="different case_001"):
        loader._append_jsonl(path, replacement)

    loader._append_jsonl(path, replacement, replace_existing=True)
    assert loader.TestCase.model_validate_json(path.read_text()).diff == "new diff"


def test_empty_case_requirements_fall_back_to_project_requirements(tmp_path: Path) -> None:
    case_requirements = tmp_path / "case-requirements.txt"
    case_requirements.write_text("")
    project = tmp_path / "project"
    project.mkdir()
    (project / "requirements.txt").write_text("future>=0.17\nsix\n")
    (project / "test_requirements.txt").write_text("pytest\nsix\n")
    metadata = BugMetadata(
        project="demo",
        bug_id="1",
        python_version="3.11",
        buggy_commit="buggy",
        fixed_commit="fixed",
        test_files=("tests/test_demo.py",),
        test_command="pytest tests/test_demo.py",
        github_url="https://example.invalid/demo.git",
        requirements_file=case_requirements,
    )

    assert loader._clean_requirements(metadata, project) == (
        "future>=0.17\nsix\npytest\n"
    )


def test_requirement_reader_handles_utf16_and_ignores_pkg_resources(tmp_path: Path) -> None:
    path = tmp_path / "requirements.txt"
    path.write_text("six==1.15\r\npkg-resources==0.0.0\r\n", encoding="utf-16")

    assert loader._requirement_lines(path) == ["six==1.15"]


def test_tox_capture_is_normalised_to_offline_pytest() -> None:
    command = "tox tests/test_a.py::test_a\ntox tests/test_b.py::test_b"

    assert loader._normalise_test_command(command) == (
        "python -m pytest -o addopts='' tests/test_a.py::test_a\n"
        "python -m pytest -o addopts='' tests/test_b.py::test_b"
    )


def test_project_requirement_does_not_override_captured_pin() -> None:
    kept = ["requests==2.0.0"]

    loader._extend_missing_requirements(kept, ["requests>=2.3.0", "future>=0.15"])

    assert kept == ["requests==2.0.0", "future>=0.15"]
