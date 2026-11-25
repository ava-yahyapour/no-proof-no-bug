"""Build the practice data (task A3) from tests/fixtures/toyrepo.

Six hand-written changes: 4 add a bug, 2 keep behavior the same. For each
change this script writes, under data/toy/:
  cases/<id>/before/     the project before the change
  cases/<id>/after/      the project after the change
  cases/<id>/workspace/  the after code WITHOUT the hidden test file
                         (the only folder the pipeline may read)
  instances.jsonl        File 1 lines (what the pipeline sees)
  labels.jsonl           File 2 lines (the right answers; hidden)

Run:  python tests/fixtures/build_toy_cases.py
"""
from __future__ import annotations

import difflib
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from shared.schemas import Instance, Label  # noqa: E402

BASE = Path(__file__).resolve().parent / "toyrepo"
OUT = ROOT / "data" / "toy"

# Neutral ids: the id does not reveal whether the change has a bug.
CHANGES = [
    {   # off-by-one: page 1 now starts at item `size`
        "id": "case_001", "kind": "inserted_bug", "file": "toykit/paging.py",
        "old": "    start = (page - 1) * size\n", "new": "    start = page * size\n",
        "function": "paginate", "hidden": "tests/test_paging.py",
        "hidden_tests": ["tests/test_paging.py::test_first_page",
                         "tests/test_paging.py::test_last_page_is_short"],
        "failure_type": "assertion"},
    {   # clean: rename variables, same behavior
        "id": "case_002", "kind": "clean", "file": "toykit/paging.py",
        "old": "    full, rest = divmod(n_items, size)\n    return full + (1 if rest else 0)\n",
        "new": "    pages, leftover = divmod(n_items, size)\n    return pages + (1 if leftover else 0)\n",
        "function": "total_pages", "hidden": None, "hidden_tests": [], "failure_type": None},
    {   # wrong comparison: low end no longer included
        "id": "case_003", "kind": "inserted_bug", "file": "toykit/mathx.py",
        "old": "    return low <= x <= high\n", "new": "    return low < x <= high\n",
        "function": "is_between", "hidden": "tests/test_mathx.py",
        "hidden_tests": ["tests/test_mathx.py::test_is_between_includes_both_ends"],
        "failure_type": "assertion"},
    {   # clean: same result written with a list comprehension
        "id": "case_004", "kind": "clean", "file": "toykit/text.py",
        "old": "    words = []\n    for word in title.split():\n        words.append(word.lower())\n    return \"-\".join(words)\n",
        "new": "    return \"-\".join(word.lower() for word in title.split())\n",
        "function": "slugify", "hidden": None, "hidden_tests": [], "failure_type": None},
    {   # swapped arguments
        "id": "case_005", "kind": "inserted_bug", "file": "toykit/mathx.py",
        "old": "    return safe_div(part, whole)\n", "new": "    return safe_div(whole, part)\n",
        "function": "ratio", "hidden": "tests/test_mathx.py",
        "hidden_tests": ["tests/test_mathx.py::test_ratio_quarter"],
        "failure_type": "assertion"},
    {   # missing None / empty check
        "id": "case_006", "kind": "inserted_bug", "file": "toykit/text.py",
        "old": "    if not name:\n        return \"\"\n    return", "new": "    return",
        "function": "initials", "hidden": "tests/test_text.py",
        "hidden_tests": ["tests/test_text.py::test_initials_empty_and_none"],
        "failure_type": "exception"},
]


def make_diff(rel: str, before: str, after: str) -> str:
    lines = difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True),
                                 fromfile=f"a/{rel}", tofile=f"b/{rel}", n=3)
    return "".join(lines)


def changed_after_lines(before: str, after: str) -> list:
    sm = difflib.SequenceMatcher(a=before.splitlines(), b=after.splitlines())
    out = []
    for tag, _i1, _i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "insert"):
            out += list(range(j1 + 1, j2 + 1))
        elif tag == "delete":
            out.append(j1 + 1)
    return out


def build() -> None:
    if (OUT / "cases").exists():
        shutil.rmtree(OUT / "cases")
    instances, labels = [], []
    for ch in CHANGES:
        case = OUT / "cases" / ch["id"]
        ignore = shutil.ignore_patterns("__pycache__", ".pytest_cache")
        shutil.copytree(BASE, case / "before", ignore=ignore)
        shutil.copytree(BASE, case / "after", ignore=ignore)
        target = case / "after" / ch["file"]
        before_src = target.read_text()
        assert before_src.count(ch["old"]) == 1, f"{ch['id']}: edit not found exactly once"
        after_src = before_src.replace(ch["old"], ch["new"])
        target.write_text(after_src)

        shutil.copytree(case / "after", case / "workspace")
        if ch["hidden"]:
            (case / "workspace" / ch["hidden"]).unlink()

        diff = make_diff(ch["file"], before_src, after_src)
        lines = changed_after_lines(before_src, after_src)
        instances.append(Instance(
            instance_id=ch["id"], project="toykit", diff=diff, changed_files=[ch["file"]],
            workspace=str((case / "workspace").relative_to(ROOT)), python_version="3.11"))
        labels.append(Label(
            instance_id=ch["id"], kind=ch["kind"], source="hand-written practice change",
            bug_location=({"file": ch["file"], "lines": lines, "function": ch["function"]}
                          if ch["kind"] != "clean" else None),
            hidden_tests=ch["hidden_tests"], change_size=len(lines),
            failure_type=ch["failure_type"], environment="local-python"))

    (OUT / "instances.jsonl").write_text("".join(i.model_dump_json() + "\n" for i in instances))
    (OUT / "labels.jsonl").write_text("".join(lb.model_dump_json() + "\n" for lb in labels))
    print(f"Wrote {len(instances)} practice cases to {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    build()
