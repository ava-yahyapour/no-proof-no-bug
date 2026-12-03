import ast
import subprocess

import pytest

from benchmark.mutate import (
    generate_mutations,
    materialize_mutation_case,
    verify_mutations,
)
from shared.schemas import Instance, Label

SOURCE = '''def target(items, k, left, right):
    total = 0
    total += left + right
    if left < right and k == 2:
        items.append(total)
    window = items[:k]
    return window


def untouched(value):
    return value + 1
'''


def test_generator_covers_all_promised_mutation_families() -> None:
    mutations = generate_mutations(
        SOURCE, relative_path="pkg/core.py", function="target"
    )

    assert {mutation.kind for mutation in mutations} == {
        "comparison_swap",
        "arithmetic_swap",
        "logic_swap",
        "flipped_condition",
        "off_by_one",
        "slice_boundary",
        "wrong_return",
        "missing_statement",
    }
    assert [mutation.mutation_id for mutation in mutations] == [
        f"m{index:04d}" for index in range(1, len(mutations) + 1)
    ]


def test_each_candidate_is_one_parseable_change_inside_requested_function() -> None:
    mutations = generate_mutations(
        SOURCE, relative_path="pkg/core.py", function="target"
    )

    for mutation in mutations:
        ast.parse(mutation.mutated_source)
        assert mutation.diff.startswith("--- a/pkg/core.py\n+++ b/pkg/core.py")
        assert "def untouched(value):\n    return value + 1" in mutation.mutated_source
        assert mutation.function == "target"


def test_function_filter_can_select_another_function() -> None:
    mutations = generate_mutations(SOURCE, function="untouched")

    assert mutations
    assert {mutation.function for mutation in mutations} == {"untouched"}
    assert {mutation.kind for mutation in mutations} == {
        "arithmetic_swap",
        "off_by_one",
        "wrong_return",
    }


def test_acceptance_filter_requires_repeatable_pass_then_failure(tmp_path) -> None:
    project = tmp_path / "project"
    (project / "pkg").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / "pkg" / "core.py").write_text(SOURCE)
    (project / "tests" / "test_core.py").write_text("def test_core(): assert True\n")
    mutations = generate_mutations(
        SOURCE, relative_path="pkg/core.py", function="untouched"
    )[:2]
    returncodes = iter([0, 0, 1, 1, 0, 0])
    commands = []

    def fake_runner(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, next(returncodes), "", "")

    checks = verify_mutations(
        mutations,
        project_root=project,
        source_relative="pkg/core.py",
        image="fixture:latest",
        hidden_test="tests/test_core.py::test_core",
        runner=fake_runner,
    )

    assert [check.accepted for check in checks] == [True, False]
    assert all("--network" in command and "none" in command for command in commands)
    assert all("--read-only" in command for command in commands)


def test_acceptance_filter_rejects_an_unstable_original(tmp_path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    (project / "core.py").write_text("def f():\n    return 1\n")
    (project / "test_core.py").write_text("def test_f(): assert True\n")

    def fake_runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 1, "", "")

    with pytest.raises(ValueError, match="not stable"):
        verify_mutations(
            generate_mutations("def f():\n    return 1\n", function="f"),
            project_root=project,
            source_relative="core.py",
            image="fixture:latest",
            hidden_test="test_core.py::test_f",
            runner=fake_runner,
        )


def test_materializer_sanitizes_workspaces_and_appends_records(tmp_path) -> None:
    project = tmp_path / "project"
    (project / "pkg").mkdir(parents=True)
    (project / "tests").mkdir()
    (project / ".git").mkdir()
    source = "def target(value):\n    return value + 1\n"
    (project / "pkg" / "core.py").write_text(source)
    (project / "tests" / "test_core.py").write_text("def test_target(): assert True\n")
    mutation = next(
        candidate
        for candidate in generate_mutations(
            source, relative_path="pkg/core.py", function="target"
        )
        if candidate.kind == "arithmetic_swap"
    )
    root = tmp_path / "benchmark-root"

    instance, label = materialize_mutation_case(
        mutation,
        benchmark_root=root,
        project_root=project,
        source_relative="pkg/core.py",
        hidden_test="tests/test_core.py::test_target",
        instance_id="inserted_001",
        project="fixture",
        python_version="3.11",
        environment="fixture:latest",
        failure_type="assertion",
        append_set="dev",
    )

    before = root / "workspaces" / "inserted_001" / "before"
    after = root / "workspaces" / "inserted_001" / "after"
    assert (before / "pkg" / "core.py").read_text() == source
    assert (after / "pkg" / "core.py").read_text() == mutation.mutated_source
    assert not (before / "tests" / "test_core.py").exists()
    assert not (after / "tests" / "test_core.py").exists()
    assert not (before / ".git").exists()
    assert Instance.model_validate_json(
        (root / "benchmark" / "instances" / "dev.jsonl").read_text()
    ) == instance
    assert Label.model_validate_json(
        (root / "benchmark" / "labels" / "dev.jsonl").read_text()
    ) == label
