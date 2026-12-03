"""Score every system output in a completed experiment run.

Example:
  python experiments/score.py --run-dir results/runs/qwen3.5_4b \
      --stages-dir results/stages/qwen3.5_4b
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from shared.schemas import Instance, Label, SystemOutput
from verification.metrics import (
    aggregate,
    bootstrap_intervals,
    error_categories,
    load_jsonl,
    load_manual_labels,
    load_stage_records,
    paired_differences,
    score_cases,
)

DISPLAY_METRICS = (
    "precision",
    "manual_precision",
    "recall",
    "f1",
    "false_positive_rate",
    "verification_coverage",
    "execution_success",
    "seconds_per_case",
    "tokens_per_case",
)


def _format(value) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, int):
        return str(value)
    return f"{value:.3f}"


def _write_csv(path: Path, results: dict[str, dict]) -> None:
    fields = ["system", "cases", "findings", *DISPLAY_METRICS]
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for system, result in results.items():
            metrics = result["metrics"]
            writer.writerow({"system": system, **{name: metrics.get(name) for name in fields[1:]}})


def _write_markdown(path: Path, results: dict[str, dict]) -> None:
    columns = ("precision", "recall", "f1", "false_positive_rate", "verification_coverage", "execution_success")
    lines = [
        "# Experiment scores",
        "",
        "| System | Precision | Recall | F1 | Clean FPR | Coverage | Execution success |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for system, result in results.items():
        metrics = result["metrics"]
        values = " | ".join(_format(metrics[name]) for name in columns)
        lines.append(f"| {system} | {values} |")
    lines.extend(
        [
            "",
            "Intervals in `metrics.json` are percentile 95% bootstrap intervals over cases.",
            "Paired differences use the same resampled cases as `llm_only`.",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_error_categories(output_dir: Path, results: dict[str, dict]) -> None:
    fields = [
        "system",
        "false_findings",
        "inconclusive_tests",
        "wrong_oracles",
        "environment_failures",
    ]
    with (output_dir / "error_categories.csv").open(
        "w", newline="", encoding="utf-8"
    ) as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for system, result in results.items():
            writer.writerow({"system": system, **result["error_categories"]})

    lines = [
        "# Error categories",
        "",
        "| System | False findings | Inconclusive tests | Wrong oracles | Environment failures |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for system, result in results.items():
        categories = result["error_categories"]
        lines.append(
            f"| {system} | {categories['false_findings']} | "
            f"{categories['inconclusive_tests']} | {categories['wrong_oracles']} | "
            f"{categories['environment_failures']} |"
        )
    lines.extend(
        [
            "",
            "Categories are mutually exclusive per selected test attempt. False findings are",
            "counted separately from execution outcomes using the benchmark labels.",
        ]
    )
    (output_dir / "error_categories.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )


def _write_scatter_svg(
    path: Path,
    results: dict[str, dict],
    *,
    x_metric: str,
    y_metric: str,
    title: str,
    x_label: str,
    y_label: str,
) -> None:
    width, height = 760, 500
    left, right, top, bottom = 90, 30, 60, 80
    plot_width = width - left - right
    plot_height = height - top - bottom
    points = [
        (system, result["metrics"].get(x_metric), result["metrics"].get(y_metric))
        for system, result in results.items()
    ]
    points = [(name, float(x), float(y)) for name, x, y in points if x is not None and y is not None]
    x_max = max([x for _, x, _ in points] + [1.0])
    y_max = max([y for _, _, y in points] + [1.0])
    if x_metric in {"precision", "recall", "f1", "false_positive_rate"}:
        x_max = 1.0
    if y_metric in {"precision", "recall", "f1", "false_positive_rate"}:
        y_max = 1.0
    colours = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2", "#4f46e5", "#65a30d"]

    def sx(value: float) -> float:
        return left + (value / x_max) * plot_width if x_max else left

    def sy(value: float) -> float:
        return top + plot_height - (value / y_max) * plot_height if y_max else top + plot_height

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="{width / 2}" y="32" text-anchor="middle" font-family="sans-serif" font-size="20" font-weight="bold">{html.escape(title)}</text>',
        f'<line x1="{left}" y1="{top}" x2="{left}" y2="{top + plot_height}" stroke="#111827"/>',
        f'<line x1="{left}" y1="{top + plot_height}" x2="{left + plot_width}" y2="{top + plot_height}" stroke="#111827"/>',
    ]
    for index in range(6):
        fraction = index / 5
        x = left + fraction * plot_width
        y = top + plot_height - fraction * plot_height
        parts.extend(
            [
                f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{top + plot_height}" stroke="#e5e7eb"/>',
                f'<text x="{x:.1f}" y="{top + plot_height + 24}" text-anchor="middle" font-family="sans-serif" font-size="12">{fraction * x_max:.2f}</text>',
                f'<line x1="{left}" y1="{y:.1f}" x2="{left + plot_width}" y2="{y:.1f}" stroke="#e5e7eb"/>',
                f'<text x="{left - 12}" y="{y + 4:.1f}" text-anchor="end" font-family="sans-serif" font-size="12">{fraction * y_max:.2f}</text>',
            ]
        )
    for index, (system, x_value, y_value) in enumerate(points):
        x, y = sx(x_value), sy(y_value)
        colour = colours[index % len(colours)]
        parts.extend(
            [
                f'<circle cx="{x:.1f}" cy="{y:.1f}" r="6" fill="{colour}"/>',
                f'<text x="{x + 9:.1f}" y="{y - 8:.1f}" font-family="sans-serif" font-size="12" fill="#111827">{html.escape(system)}</text>',
            ]
        )
    parts.extend(
        [
            f'<text x="{left + plot_width / 2}" y="{height - 22}" text-anchor="middle" font-family="sans-serif" font-size="14">{html.escape(x_label)}</text>',
            f'<text x="24" y="{top + plot_height / 2}" text-anchor="middle" transform="rotate(-90 24 {top + plot_height / 2})" font-family="sans-serif" font-size="14">{html.escape(y_label)}</text>',
            "</svg>",
        ]
    )
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def score_run(
    run_dir: Path,
    *,
    labels_path: Path,
    instances_path: Path | None,
    stages_dir: Path | None,
    manual_labels_path: Path | None,
    output_dir: Path,
    resamples: int = 2000,
    seed: int = 13,
    systems: list[str] | None = None,
) -> dict[str, dict]:
    labels = {record.instance_id: record for record in load_jsonl(labels_path, Label)}
    instances = (
        {record.instance_id: record for record in load_jsonl(instances_path, Instance)}
        if instances_path and instances_path.is_file()
        else {}
    )
    manual_labels = load_manual_labels(manual_labels_path)
    stages = load_stage_records(stages_dir)
    paths = sorted(run_dir.glob("*.jsonl"))
    if systems:
        requested = set(systems)
        paths = [path for path in paths if path.stem in requested]
    if not paths:
        raise ValueError(f"no system JSONL outputs found in {run_dir}")

    rows_by_system = {}
    results: dict[str, dict] = {}
    for path in paths:
        system = path.stem
        outputs = load_jsonl(path, SystemOutput)
        rows = score_cases(
            labels,
            outputs,
            system=system,
            instances=instances,
            root=ROOT,
            manual_labels=manual_labels,
            stages=stages,
        )
        rows_by_system[system] = rows
        results[system] = {
            "metrics": aggregate(rows),
            "intervals": bootstrap_intervals(rows, resamples=resamples, seed=seed),
            "error_categories": error_categories(rows, stages, system),
            "paired_difference_vs_llm_only": None,
            "missing_outputs": sorted(set(labels) - {output.instance_id for output in outputs}),
        }

    baseline = rows_by_system.get("llm_only")
    if baseline:
        for system, rows in rows_by_system.items():
            if system != "llm_only":
                results[system]["paired_difference_vs_llm_only"] = paired_differences(
                    rows, baseline, resamples=resamples, seed=seed
                )

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "metrics.json").write_text(
        json.dumps(results, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    _write_csv(output_dir / "metrics.csv", results)
    _write_markdown(output_dir / "results.md", results)
    _write_error_categories(output_dir, results)
    _write_scatter_svg(
        output_dir / "precision_recall.svg",
        results,
        x_metric="recall",
        y_metric="precision",
        title="Precision against recall",
        x_label="Recall",
        y_label="Precision",
    )
    _write_scatter_svg(
        output_dir / "time_precision.svg",
        results,
        x_metric="seconds_per_case",
        y_metric="precision",
        title="Time against precision",
        x_label="Seconds per case",
        y_label="Precision",
    )
    return results


def main(argv=None) -> Path:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--labels", type=Path, default=ROOT / "benchmark" / "labels" / "dev.jsonl")
    parser.add_argument("--instances", type=Path, default=ROOT / "benchmark" / "instances" / "dev.jsonl")
    parser.add_argument("--stages-dir", type=Path)
    parser.add_argument("--manual-labels", type=Path, default=ROOT / "docs" / "manual_labels.csv")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--bootstrap-resamples", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=13)
    parser.add_argument("--systems", nargs="*")
    args = parser.parse_args(argv)
    output_dir = args.output_dir or args.run_dir / "scores"
    results = score_run(
        args.run_dir,
        labels_path=args.labels,
        instances_path=args.instances,
        stages_dir=args.stages_dir,
        manual_labels_path=args.manual_labels,
        output_dir=output_dir,
        resamples=args.bootstrap_resamples,
        seed=args.seed,
        systems=args.systems,
    )
    print(f"Scored {len(results)} systems. Results in {output_dir}")
    return output_dir


if __name__ == "__main__":
    main()
