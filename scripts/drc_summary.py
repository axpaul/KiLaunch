#!/usr/bin/env python3
"""
Parse a KiCad 8/9/10 JSON DRC report (`kicad-cli pcb drc --format json`),
generate a concise Markdown summary (and optional structured JSON), publish to
GITHUB_STEP_SUMMARY, and emit GitHub Actions annotations.

Usage:
    python3 scripts/drc_summary.py \
        --drc-json build/Reports/drc.json \
        [--strict] \
        [--summary-file build/Reports/drc_summary.md] \
        [--json-out build/Reports/drc_summary.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import Any


def analyze_drc(drc_data: dict[str, Any]) -> dict[str, Any]:
    """Extract structured error, warning, and unconnected-item statistics from DRC JSON."""
    violations = drc_data.get("violations", []) or []
    unconnected = drc_data.get("unconnected_items", []) or []
    schematic_parity = drc_data.get("schematic_parity", []) or []

    errors = [v for v in violations if v.get("severity") == "error"]
    warnings = [v for v in violations if v.get("severity") == "warning"]
    exclusions = [v for v in violations if v.get("severity") == "exclusion"]

    error_types = Counter(v.get("type", "unknown") for v in errors)
    warning_types = Counter(v.get("type", "unknown") for v in warnings)

    def summarize_item(item: dict[str, Any]) -> dict[str, Any]:
        sub_items = []
        for sub in item.get("items", []) or []:
            pos = sub.get("pos") or {}
            sub_items.append(
                {
                    "description": sub.get("description", ""),
                    "pos_mm": (
                        {"x": pos.get("x"), "y": pos.get("y")}
                        if pos
                        else None
                    ),
                }
            )
        return {
            "type": item.get("type", "unknown"),
            "severity": item.get("severity", ""),
            "description": item.get("description", ""),
            "items": sub_items,
        }

    return {
        "source": drc_data.get("source", ""),
        "kicad_version": drc_data.get("kicad_version", ""),
        "counts": {
            "errors": len(errors),
            "warnings": len(warnings),
            "exclusions": len(exclusions),
            "unconnected_items": len(unconnected),
            "schematic_parity": len(schematic_parity),
        },
        "error_types": dict(error_types.most_common()),
        "warning_types": dict(warning_types.most_common()),
        "errors": [summarize_item(v) for v in errors],
        "warnings": [summarize_item(v) for v in warnings],
        "unconnected_items": [summarize_item(u) for u in unconnected],
    }


def render_markdown(summary_data: dict[str, Any]) -> str:
    """Render a sober Markdown DRC summary table."""
    counts = summary_data["counts"]
    error_types: dict[str, int] = summary_data["error_types"]

    lines = [
        "## KiCad 10 DRC Summary",
        "",
        f"- **DRC Errors**: `{counts['errors']}`",
        f"- **DRC Warnings**: `{counts['warnings']}`",
        f"- **Unconnected items (ratsnest)**: `{counts['unconnected_items']}`",
    ]
    if counts.get("schematic_parity", 0) > 0:
        lines.append(f"- **Schematic parity issues**: `{counts['schematic_parity']}`")

    if error_types:
        lines.extend(
            [
                "",
                "| Error Type | Count |",
                "| :--- | :---: |",
            ]
        )
        for err_type, count in error_types.items():
            lines.append(f"| `{err_type}` | {count} |")

    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Analyze KiCad JSON DRC output and produce Markdown/JSON summaries."
    )
    parser.add_argument(
        "--drc-json",
        required=True,
        help="Path to the JSON report produced by `kicad-cli pcb drc --format json`.",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Exit with code 1 if DRC errors or unconnected items remain.",
    )
    parser.add_argument(
        "--summary-file",
        help="Optional Markdown file path to write the summary to.",
    )
    parser.add_argument(
        "--json-out",
        help="Optional structured JSON summary output path.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    drc_path = Path(args.drc_json)

    if not drc_path.is_file():
        print(f"DRC JSON file not found: {drc_path}", file=sys.stderr)
        return 1

    with drc_path.open("r", encoding="utf-8") as fh:
        drc_raw = json.load(fh)

    analysis = analyze_drc(drc_raw)
    markdown = render_markdown(analysis)
    print(markdown, end="")

    if args.summary_file:
        out_md = Path(args.summary_file)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(markdown, encoding="utf-8")

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(
            json.dumps(analysis, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as fh:
            fh.write("\n" + markdown)

    counts = analysis["counts"]
    has_blocking = counts["errors"] > 0 or counts["unconnected_items"] > 0
    in_gh_actions = os.environ.get("GITHUB_ACTIONS") == "true"

    if args.strict and has_blocking:
        if in_gh_actions:
            print(
                "::error title=Strict DRC Failed::"
                f"PCB DRC reported {counts['errors']} errors and "
                f"{counts['unconnected_items']} unconnected items."
            )
        return 1

    if has_blocking and in_gh_actions:
        print(
            "::warning title=PCB DRC Issues::"
            f"PCB DRC reported {counts['errors']} errors and "
            f"{counts['unconnected_items']} unconnected items."
        )

    return 0


if __name__ == "__main__":
    sys.exit(main())
