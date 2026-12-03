"""Freeze a project-disjoint practice/final split from a validated JSONL set."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from shared.schemas import Instance, Label


def _load(path: Path, model):
    rows = [
        model.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    ids = [row.instance_id for row in rows]
    if len(ids) != len(set(ids)):
        raise ValueError(f"duplicate instance ids in {path}")
    return rows


def _write_jsonl(path: Path, rows: list[Instance] | list[Label]) -> str:
    value = "".join(f"{row.model_dump_json()}\n" for row in rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return hashlib.sha256(value.encode()).hexdigest()


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze_split(
    root: Path,
    *,
    source: str,
    practice_projects: set[str],
    practice_name: str,
    final_name: str,
    freeze_id: str,
    expected_practice: int | None = None,
    expected_final: int | None = None,
) -> dict:
    root = root.resolve()
    instance_source = root / "benchmark" / "instances" / f"{source}.jsonl"
    label_source = root / "benchmark" / "labels" / f"{source}.jsonl"
    instances = _load(instance_source, Instance)
    labels = _load(label_source, Label)
    labels_by_id = {row.instance_id: row for row in labels}
    if set(labels_by_id) != {row.instance_id for row in instances}:
        raise ValueError("source instance and label ids do not match")

    all_projects = {row.project for row in instances}
    unknown = practice_projects - all_projects
    if unknown:
        raise ValueError(f"unknown practice projects: {sorted(unknown)}")
    if not practice_projects or practice_projects == all_projects:
        raise ValueError("practice and final splits must both contain projects")

    practice_instances = [row for row in instances if row.project in practice_projects]
    final_instances = [row for row in instances if row.project not in practice_projects]
    practice_labels = [labels_by_id[row.instance_id] for row in practice_instances]
    final_labels = [labels_by_id[row.instance_id] for row in final_instances]
    if expected_practice is not None and len(practice_instances) != expected_practice:
        raise ValueError(
            f"practice count is {len(practice_instances)}, expected {expected_practice}"
        )
    if expected_final is not None and len(final_instances) != expected_final:
        raise ValueError(f"final count is {len(final_instances)}, expected {expected_final}")

    hashes = {}
    for name, instance_rows, label_rows in (
        (practice_name, practice_instances, practice_labels),
        (final_name, final_instances, final_labels),
    ):
        hashes[name] = {
            "instances_sha256": _write_jsonl(
                root / "benchmark" / "instances" / f"{name}.jsonl", instance_rows
            ),
            "labels_sha256": _write_jsonl(
                root / "benchmark" / "labels" / f"{name}.jsonl", label_rows
            ),
            "count": len(instance_rows),
            "projects": sorted({row.project for row in instance_rows}),
            "kinds": dict(sorted(Counter(row.kind for row in label_rows).items())),
        }

    manifest = {
        "freeze_id": freeze_id,
        "source": source,
        "source_instances_sha256": _file_hash(instance_source),
        "source_labels_sha256": _file_hash(label_source),
        "practice_projects": sorted(practice_projects),
        "splits": hashes,
    }
    manifest_path = root / "benchmark" / "freeze_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--source", default="dev")
    parser.add_argument("--practice-project", action="append", required=True)
    parser.add_argument("--practice-name", default="practice")
    parser.add_argument("--final-name", default="final")
    parser.add_argument("--freeze-id", required=True)
    parser.add_argument("--expected-practice", type=int)
    parser.add_argument("--expected-final", type=int)
    args = parser.parse_args(argv)
    manifest = freeze_split(
        args.root,
        source=args.source,
        practice_projects=set(args.practice_project),
        practice_name=args.practice_name,
        final_name=args.final_name,
        freeze_id=args.freeze_id,
        expected_practice=args.expected_practice,
        expected_final=args.expected_final,
    )
    print(json.dumps(manifest, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
