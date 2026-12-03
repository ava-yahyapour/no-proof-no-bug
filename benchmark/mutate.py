"""List and apply one formatting-preserving Python mutation at a time.

The generator implements the eight controlled defect families promised in the
project plan.  It never changes the input file in place.  A candidate is only
eligible for the benchmark after an existing project test passes on the
original code and fails on the mutated code twice.

Examples:
  python benchmark/mutate.py package/core.py --function calculate
  python benchmark/mutate.py package/core.py --function calculate \
      --candidate m0003 --write /tmp/core.py
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path

import libcst as cst
from libcst.metadata import MetadataWrapper, PositionProvider

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.schemas import BugLocation, Instance, Label


@dataclass(frozen=True)
class Mutation:
    mutation_id: str
    kind: str
    function: str
    line: int
    description: str
    diff: str
    mutated_source: str

    def public_dict(self) -> dict:
        value = asdict(self)
        value.pop("mutated_source")
        return value


@dataclass(frozen=True)
class ReproductionCheck:
    mutation_id: str
    before_returncodes: tuple[int, ...]
    after_returncodes: tuple[int, ...]
    accepted: bool
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class _Spec:
    kind: str
    function: str
    line: int
    description: str
    target: cst.CSTNode
    replacement: cst.CSTNode | cst.RemovalSentinel


_COMPARISONS: dict[type[cst.BaseCompOp], tuple[type[cst.BaseCompOp], str]] = {
    cst.LessThan: (cst.LessThanEqual, "< to <="),
    cst.LessThanEqual: (cst.LessThan, "<= to <"),
    cst.GreaterThan: (cst.GreaterThanEqual, "> to >="),
    cst.GreaterThanEqual: (cst.GreaterThan, ">= to >"),
    cst.Equal: (cst.NotEqual, "== to !="),
    cst.NotEqual: (cst.Equal, "!= to =="),
}
_ARITHMETIC: dict[type[cst.BaseBinaryOp], tuple[type[cst.BaseBinaryOp], str]] = {
    cst.Add: (cst.Subtract, "+ to -"),
    cst.Subtract: (cst.Add, "- to +"),
}
_LOGIC: dict[type[cst.BaseBooleanOp], tuple[type[cst.BaseBooleanOp], str]] = {
    cst.And: (cst.Or, "and to or"),
    cst.Or: (cst.And, "or to and"),
}


class _Collector(cst.CSTVisitor):
    METADATA_DEPENDENCIES = (PositionProvider,)

    def __init__(self, function: str | None) -> None:
        self.requested_function = function
        self.function_stack: list[str] = []
        self.specs: list[_Spec] = []

    @property
    def current_function(self) -> str:
        return self.function_stack[-1] if self.function_stack else ""

    @property
    def selected(self) -> bool:
        return bool(self.current_function) and (
            self.requested_function is None
            or self.current_function == self.requested_function
        )

    def _line(self, node: cst.CSTNode) -> int:
        return self.get_metadata(PositionProvider, node).start.line

    def _add(
        self,
        kind: str,
        target: cst.CSTNode,
        replacement: cst.CSTNode | cst.RemovalSentinel,
        description: str,
    ) -> None:
        if self.selected:
            self.specs.append(
                _Spec(
                    kind=kind,
                    function=self.current_function,
                    line=self._line(target),
                    description=description,
                    target=target,
                    replacement=replacement,
                )
            )

    def visit_FunctionDef(self, node: cst.FunctionDef) -> bool:
        self.function_stack.append(node.name.value)
        return True

    def leave_FunctionDef(self, original_node: cst.FunctionDef) -> None:
        self.function_stack.pop()

    def visit_Comparison(self, node: cst.Comparison) -> None:
        for target in node.comparisons:
            rule = _COMPARISONS.get(type(target.operator))
            if rule:
                replacement, description = rule
                self._add(
                    "comparison_swap",
                    target.operator,
                    replacement(),
                    description,
                )

    def visit_BinaryOperation(self, node: cst.BinaryOperation) -> None:
        rule = _ARITHMETIC.get(type(node.operator))
        if rule:
            replacement, description = rule
            self._add(
                "arithmetic_swap",
                node.operator,
                replacement(),
                description,
            )

    def visit_BooleanOperation(self, node: cst.BooleanOperation) -> None:
        rule = _LOGIC.get(type(node.operator))
        if rule:
            replacement, description = rule
            self._add("logic_swap", node.operator, replacement(), description)

    def visit_If(self, node: cst.If) -> None:
        if isinstance(node.test, cst.UnaryOperation) and isinstance(
            node.test.operator, cst.Not
        ):
            replacement = node.test.expression
            description = "remove not from if condition"
        else:
            replacement = cst.UnaryOperation(operator=cst.Not(), expression=node.test)
            description = "negate if condition"
        self._add("flipped_condition", node.test, replacement, description)

    def visit_Integer(self, node: cst.Integer) -> None:
        try:
            value = ast.literal_eval(node.value)
        except (SyntaxError, ValueError):
            return
        if isinstance(value, int) and not isinstance(value, bool):
            self._add(
                "off_by_one",
                node,
                cst.Integer(str(value + 1)),
                f"integer {node.value} to {value + 1}",
            )

    def visit_Slice(self, node: cst.Slice) -> None:
        if node.upper is not None:
            self._add(
                "slice_boundary",
                node.upper,
                cst.BinaryOperation(
                    left=node.upper,
                    operator=cst.Subtract(),
                    right=cst.Integer("1"),
                    lpar=[cst.LeftParen()],
                    rpar=[cst.RightParen()],
                ),
                "subtract one from slice upper bound",
            )

    def visit_Return(self, node: cst.Return) -> None:
        if node.value is not None and not (
            isinstance(node.value, cst.Name) and node.value.value == "None"
        ):
            self._add(
                "wrong_return",
                node.value,
                cst.Name("None"),
                "replace return value with None",
            )

    def visit_SimpleStatementLine(self, node: cst.SimpleStatementLine) -> None:
        if len(node.body) != 1:
            return
        statement = node.body[0]
        removable = isinstance(statement, (cst.Assign, cst.AnnAssign, cst.AugAssign))
        if isinstance(statement, cst.Expr) and not isinstance(
            statement.value, (cst.SimpleString, cst.ConcatenatedString)
        ):
            removable = True
        if removable:
            self._add(
                "missing_statement",
                node,
                cst.RemovalSentinel.REMOVE,
                "delete one statement",
            )


class _Apply(cst.CSTTransformer):
    def __init__(
        self,
        target: cst.CSTNode,
        replacement: cst.CSTNode | cst.RemovalSentinel,
    ) -> None:
        self.target = target
        self.replacement = replacement

    def on_leave(
        self, original_node: cst.CSTNode, updated_node: cst.CSTNode
    ) -> cst.CSTNode | cst.RemovalSentinel:
        if original_node is self.target:
            return self.replacement
        return updated_node


def _unified_diff(source: str, mutated: str, relative_path: str) -> str:
    return "\n".join(
        difflib.unified_diff(
            source.splitlines(),
            mutated.splitlines(),
            fromfile=f"a/{relative_path}",
            tofile=f"b/{relative_path}",
            lineterm="",
        )
    )


def generate_mutations(
    source: str,
    *,
    relative_path: str = "module.py",
    function: str | None = None,
) -> list[Mutation]:
    """Return every valid single mutation in stable source order."""

    module = cst.parse_module(source)
    wrapper = MetadataWrapper(module)
    collector = _Collector(function)
    wrapper.visit(collector)
    mutations: list[Mutation] = []
    seen_sources: set[str] = set()
    for spec in collector.specs:
        try:
            mutated = wrapper.module.visit(_Apply(spec.target, spec.replacement)).code
            ast.parse(mutated)
        except (cst.CSTValidationError, SyntaxError, TypeError):
            continue
        if mutated == source or mutated in seen_sources:
            continue
        seen_sources.add(mutated)
        mutations.append(
            Mutation(
                mutation_id=f"m{len(mutations) + 1:04d}",
                kind=spec.kind,
                function=spec.function,
                line=spec.line,
                description=spec.description,
                diff=_unified_diff(source, mutated, relative_path),
                mutated_source=mutated,
            )
        )
    return mutations


Runner = Callable[..., subprocess.CompletedProcess[str]]


def _safe_relative(value: str, label: str) -> Path:
    path = Path(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError(f"{label} must be a safe relative path: {value}")
    return path


def _docker_test_command(image: str, workspace: Path, hidden_test: str) -> list[str]:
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
        "-e",
        "PYTHONPYCACHEPREFIX=/tmp/pycache",
        "-v",
        f"{workspace.resolve()}:/work:rw",
        "-w",
        "/work",
        image,
        "timeout",
        "90",
        "python",
        "-m",
        "pytest",
        "-o",
        "addopts=",
        "-p",
        "no:cacheprovider",
        "--timeout=60",
        "-q",
        hidden_test,
    ]


def _run_hidden_test(
    image: str,
    workspace: Path,
    hidden_test: str,
    runner: Runner,
) -> int:
    command = _docker_test_command(image, workspace, hidden_test)
    try:
        completed = runner(
            command,
            text=True,
            capture_output=True,
            timeout=120,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return 124
    return completed.returncode


def verify_mutations(
    mutations: list[Mutation],
    *,
    project_root: Path,
    source_relative: str,
    image: str,
    hidden_test: str,
    runs: int = 2,
    runner: Runner = subprocess.run,
) -> list[ReproductionCheck]:
    """Keep evidence for mutations caught by one existing hidden test.

    The original must pass every run.  A candidate is accepted only when the
    same test returns pytest's ordinary test-failure status (1) on every
    mutated run.  Collection failures, timeouts, and infrastructure errors are
    rejected rather than mislabeled as detected bugs.
    """

    if runs < 2:
        raise ValueError("mutation acceptance requires at least two runs")
    project_root = project_root.resolve()
    source_path = _safe_relative(source_relative, "source path")
    test_file = _safe_relative(hidden_test.split("::", 1)[0], "hidden test")
    if not (project_root / source_path).is_file():
        raise ValueError(f"source file is not below project root: {source_relative}")
    if not (project_root / test_file).is_file():
        raise ValueError(f"hidden test file is not below project root: {test_file}")

    with tempfile.TemporaryDirectory(prefix="evcr-mutation-") as temp:
        temp_root = Path(temp)
        ignore = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache")
        before = shutil.copytree(project_root, temp_root / "before", ignore=ignore)
        after = shutil.copytree(project_root, temp_root / "after", ignore=ignore)
        os.chmod(before, 0o777)
        os.chmod(after, 0o777)

        before_codes = tuple(
            _run_hidden_test(image, before, hidden_test, runner) for _ in range(runs)
        )
        if any(code != 0 for code in before_codes):
            raise ValueError(
                "hidden test is not stable on the original code: "
                f"return codes={before_codes}"
            )

        checks = []
        for mutation in mutations:
            (after / source_path).write_text(mutation.mutated_source, encoding="utf-8")
            after_codes = tuple(
                _run_hidden_test(image, after, hidden_test, runner)
                for _ in range(runs)
            )
            accepted = all(code == 1 for code in after_codes)
            if accepted:
                reason = "original passed and mutation failed twice"
            elif all(code == 0 for code in after_codes):
                reason = "hidden test did not detect the mutation"
            else:
                reason = "mutation caused an unstable, broken, timed-out, or infrastructure result"
            checks.append(
                ReproductionCheck(
                    mutation_id=mutation.mutation_id,
                    before_returncodes=before_codes,
                    after_returncodes=after_codes,
                    accepted=accepted,
                    reason=reason,
                )
            )
        return checks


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


def materialize_mutation_case(
    mutation: Mutation,
    *,
    benchmark_root: Path,
    project_root: Path,
    source_relative: str,
    hidden_test: str,
    instance_id: str,
    project: str,
    python_version: str,
    environment: str,
    failure_type: str,
    append_set: str | None = None,
) -> tuple[Instance, Label]:
    """Create sanitized before/after workspaces and optional JSONL records."""

    benchmark_root = benchmark_root.resolve()
    project_root = project_root.resolve()
    source_path = _safe_relative(source_relative, "source path")
    hidden_path = _safe_relative(hidden_test.split("::", 1)[0], "hidden test")
    if not (project_root / source_path).is_file():
        raise ValueError(f"source file is missing: {source_path}")
    if not (project_root / hidden_path).is_file():
        raise ValueError(f"hidden test file is missing: {hidden_path}")
    workspace_root = benchmark_root / "workspaces"
    workspace_root.mkdir(parents=True, exist_ok=True)
    destination = workspace_root / instance_id
    if destination.exists():
        raise ValueError(f"workspace already exists: {destination}")

    diff_lines = mutation.diff.splitlines()
    change_size = sum(
        line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
        for line in diff_lines
    )
    instance = Instance(
        instance_id=instance_id,
        project=project,
        diff=mutation.diff + "\n",
        changed_files=[source_relative],
        workspace=f"workspaces/{instance_id}/after",
        python_version=python_version,
    )
    label = Label(
        instance_id=instance_id,
        kind="inserted_bug",
        source=f"controlled {mutation.kind} in {project}",
        bug_location=BugLocation(
            file=source_relative,
            lines=[mutation.line],
            function=mutation.function,
        ),
        hidden_tests=[hidden_test],
        change_size=change_size,
        failure_type=failure_type,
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

    ignore = shutil.ignore_patterns(
        ".git", "__pycache__", ".pytest_cache", ".coverage", "*.pyc"
    )
    with tempfile.TemporaryDirectory(prefix="evcr-case-", dir=workspace_root) as temp:
        staged = Path(temp) / instance_id
        before = shutil.copytree(project_root, staged / "before", ignore=ignore)
        after = shutil.copytree(project_root, staged / "after", ignore=ignore)
        (after / source_path).write_text(mutation.mutated_source, encoding="utf-8")
        for workspace in (before, after):
            hidden = workspace / hidden_path
            hidden.unlink()
            if hidden.exists():
                raise ValueError(f"failed to remove hidden test: {hidden}")
        staged.rename(destination)

    if append_set:
        _append_jsonl(instance_file, instance)
        _append_jsonl(label_file, label)
    return instance, label


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--function", help="limit candidates to this function or method")
    parser.add_argument("--relative-path", help="path to record in each unified diff")
    parser.add_argument("--candidate", help="mutation id to apply, such as m0003")
    parser.add_argument("--write", type=Path, help="write the selected mutation here")
    parser.add_argument("--force", action="store_true", help="replace an existing output file")
    parser.add_argument("--project-root", type=Path, help="project checkout used for acceptance tests")
    parser.add_argument("--image", help="existing dependency image for acceptance tests")
    parser.add_argument("--hidden-test", help="pytest node id that must catch the mutation")
    parser.add_argument("--runs", type=int, default=2, help="repeat count for acceptance tests")
    parser.add_argument("--materialize-case", metavar="ID", help="create a sanitized accepted case")
    parser.add_argument("--benchmark-root", type=Path, default=Path.cwd())
    parser.add_argument("--project", help="project name for a materialized case")
    parser.add_argument("--python-version", help="Python version for a materialized case")
    parser.add_argument(
        "--failure-type", choices=("assertion", "exception"), default="assertion"
    )
    parser.add_argument("--append-set", help="append records to this split after materializing")
    args = parser.parse_args(argv)

    source_path = args.source.resolve()
    source = source_path.read_text(encoding="utf-8")
    relative_path = args.relative_path or source_path.name
    mutations = generate_mutations(
        source, relative_path=relative_path, function=args.function
    )
    selected = None
    if args.candidate:
        selected = next(
            (mutation for mutation in mutations if mutation.mutation_id == args.candidate),
            None,
        )
        if selected is None:
            parser.error(
                f"unknown candidate {args.candidate}; found {len(mutations)} candidates"
            )
    verification_args = (args.project_root, args.image, args.hidden_test)
    if any(verification_args) and not all(verification_args):
        parser.error("--project-root, --image, and --hidden-test must be provided together")
    checks: dict[str, ReproductionCheck] = {}
    if all(verification_args):
        checked = verify_mutations(
            [selected] if selected is not None else mutations,
            project_root=args.project_root,
            source_relative=relative_path,
            image=args.image,
            hidden_test=args.hidden_test,
            runs=args.runs,
        )
        checks = {check.mutation_id: check for check in checked}
    if not args.candidate:
        for mutation in mutations:
            value = mutation.public_dict()
            if mutation.mutation_id in checks:
                value["reproduction"] = checks[mutation.mutation_id].to_dict()
            print(json.dumps(value, sort_keys=True))
        return 0

    assert selected is not None
    check = checks.get(selected.mutation_id)
    if check is not None and not check.accepted:
        parser.error(f"candidate {selected.mutation_id} failed acceptance: {check.reason}")
    if args.materialize_case:
        if check is None or not check.accepted:
            parser.error("materialization requires a candidate that passed Docker acceptance")
        if not args.project or not args.python_version:
            parser.error("--project and --python-version are required for materialization")
        if args.write:
            parser.error("--write and --materialize-case cannot be used together")
        instance, label = materialize_mutation_case(
            selected,
            benchmark_root=args.benchmark_root,
            project_root=args.project_root,
            source_relative=relative_path,
            hidden_test=args.hidden_test,
            instance_id=args.materialize_case,
            project=args.project,
            python_version=args.python_version,
            environment=args.image,
            failure_type=args.failure_type,
            append_set=args.append_set,
        )
        print(json.dumps({"instance": instance.model_dump(), "label": label.model_dump()}))
        return 0
    if args.write is None:
        print(selected.mutated_source, end="")
        return 0

    output = args.write.resolve()
    if output == source_path:
        parser.error("refusing to modify the source file in place")
    if output.exists() and not args.force:
        parser.error(f"output already exists: {output}; pass --force to replace it")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(selected.mutated_source, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
