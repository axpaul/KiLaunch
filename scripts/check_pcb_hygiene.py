#!/usr/bin/env python3
"""
Check KiCad PCB/Schematic manufacturing hygiene:
  1. Active copper layer stackup detection from .kicad_pcb (2, 4, 6, 8+ layers).
  2. Schematic <-> PCB synchronization (Value & Footprint mismatches from un-synced updates).
  3. Custom (non-official KiCad library) footprints requiring visual CPL rotation check on JLCPCB.

Usage:
    python3 scripts/check_pcb_hygiene.py \
        --project-dir . \
        --root-sch BR-Motor.kicad_sch \
        --pcb BR-Motor.kicad_pcb \
        [--assembly-mode smt] [--strict-sync] [--summary-file path.md]
"""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from suppliers.bom_parser import (  # noqa: E402
    extract_bom_from_csv,
    extract_bom_from_schematics,
    find_balanced,
)

OFFICIAL_KICAD_FP_PREFIXES = (
    "Audio_Module",
    "Battery",
    "Button_Switch_",
    "Buzzer_Beeper",
    "Capacitor_",
    "Connector",
    "Converter_",
    "Crystal",
    "Diode_",
    "Display",
    "Fiducial",
    "Filter",
    "Fuse",
    "Heatsink",
    "Inductor_",
    "Jumper",
    "LED_",
    "MountingHole",
    "NetTie",
    "OptoDevice",
    "Oscillator",
    "Package_",
    "Potentiometer_",
    "RF_",
    "Relay_",
    "Resistor_",
    "Sensor",
    "Socket",
    "Symbol",
    "TerminalBlock",
    "TestPoint",
    "Transformer_",
    "Valve",
    "Varistor",
)


def parse_pcb_copper_layers(pcb_text: str) -> list[str]:
    """Extract active copper layer names from the top-level (layers ...) block of a .kicad_pcb."""
    m = re.search(r"\n\t\(layers\b", pcb_text)
    if not m:
        return []
    end = find_balanced(pcb_text, m.start() + 2)
    blk = pcb_text[m.start() : end]
    return re.findall(r'\(\d+\s+"([^"]+\.Cu)"\s+(?:signal|power|mixed|jumper)\b', blk)


def parse_pcb_footprints(pcb_text: str) -> dict[str, dict[str, Any]]:
    """Parse placed footprints from a .kicad_pcb file."""
    footprints: dict[str, dict[str, Any]] = {}
    pos = 0
    for m in re.finditer(r'\n\t\(footprint\s+"([^"]+)"', pcb_text):
        if m.start() < pos:
            continue
        end = find_balanced(pcb_text, m.start() + 2)
        blk = pcb_text[m.start() : end]
        pos = end

        fp_name = m.group(1)
        ref_m = re.search(r'\(property\s+"Reference"\s+"([^"]+)"', blk)
        if not ref_m:
            continue
        ref = ref_m.group(1)
        val_m = re.search(r'\(property\s+"Value"\s+"((?:[^"\\]|\\.)*)"', blk)
        val = val_m.group(1).replace('\\"', '"') if val_m else ""

        attr_m = re.search(r"\(attr\s+([^\)]+)\)", blk)
        attr_tokens = attr_m.group(1).split() if attr_m else []

        footprints[ref] = {
            "ref": ref,
            "footprint": fp_name,
            "value": val,
            "smd": "smd" in attr_tokens,
            "tht": "through_hole" in attr_tokens,
            "exclude_from_bom": "exclude_from_bom" in attr_tokens,
            "dnp": "dnp" in attr_tokens,
        }
    return footprints


def is_official_kicad_footprint(fp_name: str) -> bool:
    lib = fp_name.split(":", 1)[0] if ":" in fp_name else ""
    return any(lib.startswith(prefix) for prefix in OFFICIAL_KICAD_FP_PREFIXES)


def analyze_hygiene(
    project_dir: str | Path,
    root_sch: str | Path,
    pcb_path: str | Path,
    *,
    bom_csv: str | Path | None = None,
) -> dict[str, Any]:
    pcb_text = Path(pcb_path).read_text(encoding="utf-8")
    copper_layers = parse_pcb_copper_layers(pcb_text)
    pcb_fps = parse_pcb_footprints(pcb_text)
    if bom_csv and Path(bom_csv).is_file():
        components = extract_bom_from_csv(bom_csv)
    else:
        components = extract_bom_from_schematics(project_dir, root_sch=root_sch)

    sync_issues: list[tuple[str, str, str, str]] = []
    custom_fp_parts: list[tuple[str, str, str, str]] = []

    for comp in components:
        if not comp.on_board:
            continue
        ref = comp.ref
        if ref not in pcb_fps:
            sync_issues.append((ref, "Absent du PCB", comp.value, "—"))
            continue
        fp = pcb_fps[ref]
        if comp.value != fp["value"]:
            sync_issues.append((ref, "Valeur SCH != PCB", comp.value, fp["value"]))
        if comp.footprint and comp.footprint != fp["footprint"]:
            sync_issues.append((ref, "Empreinte SCH != PCB", comp.footprint, fp["footprint"]))

        if not comp.dnp and comp.lcsc and not is_official_kicad_footprint(fp["footprint"]):
            ptype = "SMD" if fp["smd"] else ("THT" if fp["tht"] else "Autre")
            custom_fp_parts.append((ref, fp["footprint"], comp.lcsc, ptype))

    return {
        "copper_layers": copper_layers,
        "sync_issues": sync_issues,
        "custom_fp_parts": custom_fp_parts,
    }


def build_markdown(report: dict[str, Any], assembly_mode: str = "smt") -> str:
    layers = report["copper_layers"]
    layer_str = f"{len(layers)} couches ({', '.join(layers)})" if layers else "Non detecte"
    sync_issues = report["sync_issues"]
    custom_parts = report["custom_fp_parts"]

    lines = [
        "## Controle fabrication & coherence SCH / PCB",
        "",
        f"- **Empilement cuivre detecte** : `{layer_str}` (exporte automatiquement via `layers: copper`)",
        f"- **Mode assemblage JLCPCB** : `{assembly_mode}` (`smt` = CMS uniquement dans BOM+CPL ; `all` = CMS + traversants)",
        f"- **Ecarts SCH <-> PCB** : `{len(sync_issues)}`",
        f"- **Empreintes personnalisees a verifier sur la preview 3D JLCPCB** : `{len(custom_parts)}`",
    ]

    if sync_issues:
        lines.extend(
            [
                "",
                "### Ecarts detectes (penser a lancer *Update PCB from Schematic* dans KiCad)",
                "",
                "| Ref | Ecart | Schema | PCB |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for ref, kind, sch_v, pcb_v in sync_issues[:30]:
            lines.append(f"| `{ref}` | {kind} | `{sch_v}` | `{pcb_v}` |")
        if len(sync_issues) > 30:
            lines.append(f"| ... | *{len(sync_issues) - 30} autre(s) ecart(s)* | | |")

    if custom_parts:
        lines.extend(
            [
                "",
                "### Empreintes hors librairie officielle KiCad (controle visuel rotation CPL recommande)",
                "",
                "| Ref | Empreinte | LCSC | Type |",
                "| :--- | :--- | :---: | :---: |",
            ]
        )
        for ref, fp_name, lcsc, ptype in custom_parts:
            lines.append(f"| `{ref}` | `{fp_name}` | `{lcsc}` | {ptype} |")

    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check KiCad stackup, SCH/PCB sync, and custom CPL footprints."
    )
    parser.add_argument("--project-dir", required=True, help="KiCad project directory")
    parser.add_argument("--root-sch", required=True, help="Root .kicad_sch filename or path")
    parser.add_argument("--pcb", required=True, help="Path to .kicad_pcb file")
    parser.add_argument("--assembly-mode", default="smt", choices=["smt", "all"])
    parser.add_argument("--bom-csv", help="Optional KiCad CLI / KiBot BOM CSV (preferred single source of truth)")
    parser.add_argument("--strict-sync", action="store_true")
    parser.add_argument("--summary-file", help="Optional Markdown output path")
    args = parser.parse_args(argv)

    pcb_path = Path(args.pcb)
    if not pcb_path.is_absolute():
        pcb_path = Path(args.project_dir) / pcb_path

    report = analyze_hygiene(args.project_dir, args.root_sch, pcb_path, bom_csv=args.bom_csv)
    md = build_markdown(report, assembly_mode=args.assembly_mode)
    print(md)

    if os.environ.get("GITHUB_ACTIONS") == "true":
        if report["sync_issues"]:
            print(
                f"::warning title=SCH/PCB Sync::{len(report['sync_issues'])} ecart(s) entre schema et PCB "
                "(lancer 'Update PCB from Schematic' dans KiCad pour resynchroniser)."
            )
        if report["custom_fp_parts"]:
            refs = ", ".join(r[0] for r in report["custom_fp_parts"])
            print(
                f"::notice title=JLCPCB CPL Verification::Empreintes personnalisees detectees ({refs}) — "
                "verifier les rotations dans l'apercu 3D JLCPCB avant commande."
            )

    if args.summary_file:
        out_path = Path(args.summary_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(md, encoding="utf-8")

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as fh:
            fh.write("\n" + md)

    if args.strict_sync and report["sync_issues"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
