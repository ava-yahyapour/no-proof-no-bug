"""Small helpers for reading diffs and showing code with line numbers."""
from __future__ import annotations

import ast
import re
from pathlib import Path

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def changed_lines(diff: str) -> dict[str, list[int]]:
    """Line numbers in the AFTER code that the diff added or changed.

    Where a hunk only deletes lines, we keep the first after-line that follows
    the deletion, so every changed file has at least one line to point at.
    """
    result: dict[str, list[int]] = {}
    current, new_line = None, 0
    added, deletion_points = False, []

    def close_hunk():
        if current and not added:
            result[current].extend(deletion_points)

    for raw in diff.splitlines():
        if raw.startswith("+++ "):
            path = raw[4:].strip()
            current = path.removeprefix("b/")
            result.setdefault(current, [])
            continue
        if raw.startswith("--- "):
            continue
        m = HUNK.match(raw)
        if m:
            close_hunk()
            new_line, added, deletion_points = int(m.group(3)), False, []
            continue
        if current is None:
            continue
        if raw.startswith("+"):
            result[current].append(new_line)
            new_line += 1
            added = True
        elif raw.startswith("-"):
            if not deletion_points or deletion_points[-1] != new_line:
                deletion_points.append(max(new_line, 1))
        else:
            new_line += 1
    close_hunk()
    return {f: sorted(set(lines)) for f, lines in result.items()}


def numbered(source: str, start: int = 1) -> str:
    return "\n".join(f"{i:4d} | {line}" for i, line in enumerate(source.splitlines(), start))


def changed_functions(workspace: Path, diff: str, max_lines: int = 40) -> list[dict]:
    """Functions in the after code that contain a changed line.

    Returns [{file, name, start, end, code}] where code has line numbers.
    A changed line outside any function gives a window of lines around it.
    """
    out = []
    for rel, lines in changed_lines(diff).items():
        path = workspace / rel
        if not path.exists() or not rel.endswith(".py"):
            continue
        source = path.read_text()
        src_lines = source.splitlines()
        try:
            tree = ast.parse(source)
        except SyntaxError:
            tree = None
        covered = set()
        parents = {}
        if tree:
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    parents[child] = parent
        funcs = [n for n in ast.walk(tree)
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] if tree else []
        chosen = {}  # function node -> True, the innermost function for each line
        for ln in lines:
            inside = [f for f in funcs if f.lineno <= ln <= (f.end_lineno or f.lineno)]
            if inside:
                chosen[min(inside, key=lambda f: (f.end_lineno or 0) - f.lineno)] = True
        for fn in sorted(chosen, key=lambda f: f.lineno):
            parent = parents.get(fn)
            class_name = None
            while parent is not None:
                if isinstance(parent, ast.ClassDef):
                    class_name = parent.name
                    break
                parent = parents.get(parent)
            start = min([d.lineno for d in fn.decorator_list] + [fn.lineno])
            end = min(fn.end_lineno or fn.lineno, start + max_lines - 1)
            code = numbered("\n".join(src_lines[start - 1:end]), start)
            out.append({"file": rel, "name": fn.name, "class_name": class_name,
                        "start": start, "end": end, "code": code})
            covered.update(range(fn.lineno, (fn.end_lineno or fn.lineno) + 1))
        for ln in lines:
            if ln not in covered:
                s, e = max(1, ln - 5), min(len(src_lines), ln + 5)
                out.append({"file": rel, "name": None, "class_name": None, "start": s, "end": e,
                            "code": numbered("\n".join(src_lines[s - 1:e]), s)})
                covered.update(range(s, e + 1))
    return out


def top_level_packages(workspace: Path) -> list[str]:
    """Names a test could import from the project (folders with __init__.py, top .py files)."""
    names = []
    for p in workspace.iterdir():
        if p.is_dir() and (p / "__init__.py").exists() and p.name != "tests":
            names.append(p.name)
        elif p.suffix == ".py" and not p.name.startswith(("test_", "setup", "conftest")):
            names.append(p.stem)
    src = workspace / "src"
    if src.is_dir():
        names += [p.name for p in src.iterdir() if (p / "__init__.py").exists()]
    return sorted(set(names))
