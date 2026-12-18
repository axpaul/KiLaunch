#!/usr/bin/env python3
"""
Generate a structured, RAG-friendly hardware review artifact bundle (`build/AI-Review/`)
designed for AI assistants and automated design reviews.

Consolidates KiCad schematics, PCB physical specs, XML netlist topology, ERC/DRC JSON
reports, multi-supplier BOM sourcing/pricing JSON, schematic notes, and datasheet index
into compact Markdown dossiers, normalized JSON files, and pre-chunked `chunks.jsonl`.

Usage:
    python3 scripts/build_ai_context.py \
        --project-dir . \
        --build-dir build \
        --output-dir build/AI-Review \
        --project-name BR-Motor \
        [--repo axpaul/Avionic-Mastodonte] \
        [--sha abc1234] \
        [--zip-out build/AI-Review/BR-Motor-ai-review.zip]
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from drc_summary import analyze_drc  # noqa: E402
from suppliers import (  # noqa: E402
    Component,
    PcbSpecs,
    discover_pcb_file,
    discover_schematics,
    extract_bom_from_csv,
    extract_bom_from_schematics,
    extract_schematic_notes,
    parse_pcb_specs,
)

POWER_NET_RE = re.compile(
    r"(^|[/_\-+])(GND|AGND|DGND|PGND|VSS|VDD|VCC|VBUS|VBAT|VIN|VOUT|VREF|VSYS|"
    r"3V3|3\.3V|5V|12V|24V|1V8|2V5|PWR|POWER)($|[/_\-\d])",
    re.IGNORECASE,
)
BUS_NET_RE = re.compile(
    r"(SDA|SCL|I2C|SPI|MOSI|MISO|SCK|SCLK|CS|NSS|UART|USART|TX|RX|CANH|CANL|CAN|"
    r"USB|D\+|D-|DP|DM|SWDIO|SWCLK|JTAG|NRST|RESET|PWM|ADC|DAC|INT|IRQ|EN|FAULT)",
    re.IGNORECASE,
)


def parse_erc_json(erc_path: Path | None) -> dict[str, Any]:
    """Parse `kicad-cli sch erc --format json` output into a compact summary."""
    if not erc_path or not erc_path.is_file():
        return {"available": False, "counts": {"errors": 0, "warnings": 0, "exclusions": 0}, "sheets": []}

    raw = json.loads(erc_path.read_text(encoding="utf-8"))
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    exclusions = 0

    for sheet in raw.get("sheets") or []:
        sheet_path = sheet.get("path", "/")
        for v in sheet.get("violations") or []:
            sev = v.get("severity", "")
            entry = {
                "sheet": sheet_path,
                "type": v.get("type", "unknown"),
                "severity": sev,
                "description": v.get("description", ""),
                "items": [
                    (it.get("description") or "")
                    for it in (v.get("items") or [])
                    if isinstance(it, dict)
                ],
            }
            if sev == "error":
                errors.append(entry)
            elif sev == "warning":
                warnings.append(entry)
            elif sev == "exclusion":
                exclusions += 1

    return {
        "available": True,
        "source": raw.get("source", ""),
        "kicad_version": raw.get("kicad_version", ""),
        "counts": {
            "errors": len(errors),
            "warnings": len(warnings),
            "exclusions": exclusions,
        },
        "error_types": dict(Counter(e["type"] for e in errors).most_common()),
        "warning_types": dict(Counter(w["type"] for w in warnings).most_common()),
        "errors": errors,
        "warnings": warnings,
    }


def parse_netlist_xml(netlist_path: Path | None) -> dict[str, Any]:
    """Parse KiCad XML netlist (`kicad-cli sch export netlist --format kicadxml`)."""
    if not netlist_path or not netlist_path.is_file():
        return {"available": False, "components": [], "nets": [], "power_nets": [], "bus_nets": [], "single_pin_nets": []}

    tree = ET.parse(netlist_path)
    root = tree.getroot()

    components: list[dict[str, Any]] = []
    comp_map: dict[str, dict[str, Any]] = {}
    for comp in root.findall("./components/comp"):
        ref = comp.attrib.get("ref", "")
        value = (comp.findtext("value") or "").strip()
        footprint = (comp.findtext("footprint") or "").strip()
        datasheet = (comp.findtext("datasheet") or "").strip()
        lib_el = comp.find("libsource")
        lib_part = (
            f"{lib_el.attrib.get('lib', '')}:{lib_el.attrib.get('part', '')}"
            if lib_el is not None
            else ""
        )
        entry = {
            "ref": ref,
            "value": value,
            "footprint": footprint,
            "lib_part": lib_part,
            "datasheet": datasheet,
            "pins": [],
        }
        components.append(entry)
        comp_map[ref] = entry

    nets: list[dict[str, Any]] = []
    power_nets: list[dict[str, Any]] = []
    bus_nets: list[dict[str, Any]] = []
    single_pin_nets: list[dict[str, Any]] = []

    for net in root.findall("./nets/net"):
        name = net.attrib.get("name", "")
        code = net.attrib.get("code", "")
        nodes: list[dict[str, str]] = []
        for node in net.findall("node"):
            ref = node.attrib.get("ref", "")
            pin = node.attrib.get("pin", "")
            pinfunction = node.attrib.get("pinfunction", "")
            pintype = node.attrib.get("pintype", "")
            nodes.append(
                {
                    "ref": ref,
                    "pin": pin,
                    "pinfunction": pinfunction,
                    "pintype": pintype,
                }
            )
            if ref in comp_map:
                comp_map[ref]["pins"].append(
                    {"pin": pin, "pinfunction": pinfunction, "net": name}
                )

        net_obj = {
            "code": code,
            "name": name,
            "node_count": len(nodes),
            "nodes": nodes,
        }
        nets.append(net_obj)

        is_unconnected = name.lower().startswith("unconnected-")
        if len(nodes) <= 1 and not is_unconnected:
            single_pin_nets.append(net_obj)
        elif POWER_NET_RE.search(name):
            power_nets.append(net_obj)
        elif BUS_NET_RE.search(name):
            bus_nets.append(net_obj)

    return {
        "available": True,
        "component_count": len(components),
        "net_count": len(nets),
        "components": components,
        "nets": nets,
        "power_nets": power_nets,
        "bus_nets": bus_nets,
        "single_pin_nets": single_pin_nets,
    }


def lint_bom_fields(components: list[Component]) -> list[dict[str, str]]:
    """Flag missing or suspicious KiLaunch BOM properties on active components."""
    issues: list[dict[str, str]] = []
    for c in components:
        if not c.in_bom or c.dnp:
            continue
        missing = []
        if not c.value:
            missing.append("Value")
        if not c.footprint:
            missing.append("Footprint")
        if not c.manufacturer:
            missing.append("Manufacturer")
        if not c.mpn:
            missing.append("MPN")
        if missing:
            issues.append(
                {
                    "ref": c.ref,
                    "value": c.value,
                    "issue": f"Champs manquants: {', '.join(missing)}",
                }
            )
    return issues


def discover_datasheets(project_dir: Path) -> list[str]:
    """List PDF/document datasheets stored under Document/Datasheet/."""
    ds_dir = project_dir / "Document" / "Datasheet"
    if not ds_dir.is_dir():
        return []
    return sorted(
        str(p.relative_to(project_dir))
        for p in ds_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in {".pdf", ".md", ".txt"}
    )


def render_overview_md(
    project_name: str,
    repo: str,
    sha: str,
    schematics: list[str],
    pcb_specs: PcbSpecs | None,
    notes: list[dict[str, str]],
    datasheets: list[str],
    erc_data: dict[str, Any],
    drc_data: dict[str, Any],
    sourcing_data: dict[str, Any] | None,
    bom_lint: list[dict[str, str]],
) -> str:
    """Build 00_overview.md executive summary for AI hardware reviewers."""
    lines = [
        f"# Dossier de revue materielle — {project_name}",
        "",
        "## Identite & contexte",
        f"- **Projet** : `{project_name}`",
    ]
    if repo:
        lines.append(f"- **Depot** : `{repo}`")
    if sha:
        lines.append(f"- **Commit** : `{sha}`")
    lines.append(
        f"- **Feuilles schematiques ({len(schematics)})** : "
        + (", ".join(f"`{s}`" for s in schematics) if schematics else "aucune")
    )

    if pcb_specs is not None:
        lines.extend(
            [
                "",
                "## Caracteristiques PCB",
                f"- **Fichier** : `{pcb_specs.source_file}`",
                f"- **Dimensions** : `{pcb_specs.width_mm} x {pcb_specs.height_mm} mm` (`{pcb_specs.area_cm2:.2f} cm2`)",
                f"- **Couches cuivre** : `{pcb_specs.copper_layers}`",
                f"- **Assemblage** : `{pcb_specs.assembly_sides}` face(s) (`{pcb_specs.smd_top_count}` SMD Top, `{pcb_specs.smd_bottom_count}` SMD Bottom, `{pcb_specs.tht_count}` THT)",
            ]
        )

    lines.extend(
        [
            "",
            "## Etat qualite (ERC / DRC / Sourcing)",
            f"- **ERC** : `{erc_data['counts']['errors']}` erreurs, `{erc_data['counts']['warnings']}` warnings"
            + ("" if erc_data.get("available") else " *(rapport erc.json absent)*"),
            f"- **DRC** : `{drc_data['counts']['errors']}` erreurs, `{drc_data['counts']['warnings']}` warnings, `{drc_data['counts']['unconnected_items']}` pistes non connectees"
            + ("" if drc_data.get("available", True) else " *(rapport drc.json absent)*"),
            f"- **Lint proprietes BOM** : `{len(bom_lint)}` composant(s) actif(s) avec champs incomplets",
        ]
    )

    if sourcing_data:
        sm = sourcing_data.get("summary") or {}
        lines.append(
            f"- **BOM & Stock** : `{sm.get('active_bom_lines', 0)}` lignes actives "
            f"(`{sm.get('basic_count', 0)}` Basic, `{sm.get('extended_count', 0)}` Extended, "
            f"`{sm.get('oos_count', 0)}` en rupture, `{sm.get('lifecycle_risk_count', 0)}` alerte(s) EOL/NRND)"
        )
        estimates = sourcing_data.get("cost_estimates") or []
        if estimates:
            est_summary = " · ".join(
                f"x{e['board_qty']}: ${e['per_board_usd']:.2f}/carte (${e['total_usd']:.2f} lot)"
                for e in estimates
            )
            lines.append(f"- **Cout JLCPCB estime** : {est_summary}")

    if notes:
        lines.extend(["", "## Notes extraites des schemas"])
        for note in notes:
            cleaned = " ".join(note["text"].splitlines())
            lines.append(f"- `{note['sheet']}` : {cleaned}")

    if datasheets:
        lines.extend(["", f"## Index des datasheets locales ({len(datasheets)})"])
        for ds in datasheets:
            lines.append(f"- `{ds}`")

    lines.extend(
        [
            "",
            "## Guide d'analyse pour revue IA",
            "1. Verifier les rails d'alimentation, le decouplage et les protections dans `02_netlist_topology.md`.",
            "2. Controler les bus (I2C pull-ups, SPI CS, UART TX/RX croises, CAN terminaison, USB ESD) et les nets a 1 seule broche.",
            "3. Prioriser les erreurs ERC/DRC et ratsnest dans `03_erc_drc_findings.md`.",
            "4. Verifier les ruptures de stock, risques NRND/EOL et champs manquants dans `01_bom_sourcing.md`.",
            "5. Identifier les optimisations DFM et couts (passer des references Extended en Basic, assemblage simple face) dans `04_pcb_dfm_cost.md`.",
        ]
    )

    return "\n".join(lines) + "\n"


def render_bom_sourcing_md(
    components: list[Component],
    sourcing_data: dict[str, Any] | None,
    bom_lint: list[dict[str, str]],
) -> str:
    """Build 01_bom_sourcing.md with complete BOM, multi-supplier quotes, and field lint."""
    lines = ["# BOM complete & Sourcing multi-fournisseurs", ""]

    if sourcing_data and sourcing_data.get("lines"):
        lines.extend(
            [
                "| Refs | Qte | Valeur | Empreinte | MPN | LCSC | Statut | Quotes (Stock / PU x5) |",
                "| :--- | :---: | :--- | :--- | :--- | :---: | :--- | :--- |",
            ]
        )
        for ln in sourcing_data["lines"]:
            q_parts = []
            for pname, q in (ln.get("quotes") or {}).items():
                pbreaks = q.get("price_breaks") or []
                pu = pbreaks[0]["unit_price"] if pbreaks else None
                pu_str = f" ${pu:.4f}" if pu is not None else ""
                lc = f" [{q['lifecycle']}]" if q.get("lifecycle") and q["lifecycle"] != "Active" else ""
                q_parts.append(f"{pname}:{q.get('stock', 0)}{pu_str}{lc}")
            quotes_str = "; ".join(q_parts) if q_parts else "—"
            lines.append(
                f"| `{ln['refs_str']}` | {ln['qty']} | `{ln['value']}` | `{ln.get('footprint', '')}` | "
                f"`{ln['mpn']}` | `{ln['lcsc'] or '—'}` | {ln['status']} | {quotes_str} |"
            )
    else:
        lines.extend(
            [
                "| Ref | Valeur | Empreinte | Fabricant | MPN | LCSC | Mouser | DigiKey | DNP |",
                "| :--- | :--- | :--- | :--- | :--- | :---: | :---: | :---: | :---: |",
            ]
        )
        for c in components:
            if not c.in_bom:
                continue
            lines.append(
                f"| `{c.ref}` | `{c.value}` | `{c.footprint}` | `{c.manufacturer}` | "
                f"`{c.mpn}` | `{c.lcsc or '—'}` | `{c.mouser or '—'}` | `{c.digikey or '—'}` | "
                f"{'yes' if c.dnp else 'no'} |"
            )

    dnp_components = [c for c in components if c.in_bom and c.dnp]
    if dnp_components:
        lines.extend(["", f"## Composants DNP ({len(dnp_components)})"])
        for c in dnp_components:
            lines.append(f"- `{c.ref}` (`{c.value}` / `{c.footprint}` / `{c.mpn or 'sans MPN'}`)")

    if bom_lint:
        lines.extend(["", f"## Anomalies de proprietes BOM ({len(bom_lint)})"])
        for item in bom_lint:
            lines.append(f"- `{item['ref']}` (`{item['value']}`) : {item['issue']}")

    return "\n".join(lines) + "\n"


def render_netlist_md(netlist_data: dict[str, Any]) -> str:
    """Build 02_netlist_topology.md with power rails, buses, single-pin nets, and component pinouts."""
    lines = ["# Topologie electrique & Netlist", ""]
    if not netlist_data.get("available"):
        lines.append("Netlist XML absente (`netlist.xml` non fourni ou non genere).")
        return "\n".join(lines) + "\n"

    lines.extend(
        [
            f"- **Composants dans la netlist** : `{netlist_data['component_count']}`",
            f"- **Nets totaux** : `{netlist_data['net_count']}`",
            f"- **Rails d'alimentation detectes** : `{len(netlist_data['power_nets'])}`",
            f"- **Nets de bus/signaux nommes** : `{len(netlist_data['bus_nets'])}`",
            f"- **Nets a 1 seule broche (a verifier)** : `{len(netlist_data['single_pin_nets'])}`",
        ]
    )

    def fmt_nodes(nodes: list[dict[str, str]], limit: int = 30) -> str:
        parts = []
        for n in nodes[:limit]:
            fn = f"({n['pinfunction']})" if n.get("pinfunction") else ""
            parts.append(f"`{n['ref']}.{n['pin']}{fn}`")
        if len(nodes) > limit:
            parts.append(f"... (+{len(nodes) - limit} autres)")
        return ", ".join(parts)

    if netlist_data["power_nets"]:
        lines.extend(["", "## Rails d'alimentation et masses"])
        for net in netlist_data["power_nets"]:
            lines.append(f"- **`{net['name']}`** ({net['node_count']} broches) : {fmt_nodes(net['nodes'])}")

    if netlist_data["bus_nets"]:
        lines.extend(["", "## Bus de communication & signaux de controle"])
        for net in netlist_data["bus_nets"]:
            lines.append(f"- **`{net['name']}`** ({net['node_count']} broches) : {fmt_nodes(net['nodes'])}")

    if netlist_data["single_pin_nets"]:
        lines.extend(["", "## Nets a broche unique (potentiellement flottants)"])
        for net in netlist_data["single_pin_nets"]:
            lines.append(f"- **`{net['name']}`** : {fmt_nodes(net['nodes'])}")

    lines.extend(["", "## Connectivite par composant"])
    for comp in netlist_data["components"]:
        pins = comp.get("pins") or []
        if not pins:
            continue
        pin_desc = ", ".join(
            f"{p['pin']}{('(' + p['pinfunction'] + ')') if p.get('pinfunction') else ''}->{p['net']}"
            for p in pins
        )
        lines.append(f"- **`{comp['ref']}`** (`{comp['value']}`, `{comp['lib_part']}`) : {pin_desc}")

    return "\n".join(lines) + "\n"


def render_erc_drc_md(erc_data: dict[str, Any], drc_data: dict[str, Any]) -> str:
    """Build 03_erc_drc_findings.md summarizing ERC and DRC issues."""
    lines = ["# Resultats ERC & DRC", ""]

    lines.append("## ERC (Schema)")
    if not erc_data.get("available"):
        lines.append("- Rapport `erc.json` non disponible.")
    else:
        ec = erc_data["counts"]
        lines.append(f"- **Erreurs** : `{ec['errors']}` · **Warnings** : `{ec['warnings']}` · **Exclusions** : `{ec['exclusions']}`")
        for label, key in (("Erreurs ERC", "errors"), ("Warnings ERC", "warnings")):
            items = erc_data.get(key) or []
            if items:
                lines.extend(["", f"### {label}"])
                for it in items[:40]:
                    details = " ; ".join(it.get("items") or [])
                    lines.append(f"- `{it['type']}` (`{it['sheet']}`) : {it['description']}" + (f" [{details}]" if details else ""))

    lines.extend(["", "## DRC (PCB)"])
    if not drc_data.get("available", True):
        lines.append("- Rapport `drc.json` non disponible.")
    else:
        dc = drc_data["counts"]
        lines.append(
            f"- **Erreurs** : `{dc['errors']}` · **Warnings** : `{dc['warnings']}` · "
            f"**Ratsnest (non connectes)** : `{dc['unconnected_items']}`"
        )
        if drc_data.get("error_types"):
            lines.extend(["", "### Repartition des erreurs DRC", "| Type | Occurrences |", "| :--- | :---: |"])
            for t, c in drc_data["error_types"].items():
                lines.append(f"| `{t}` | {c} |")

        for label, key in (
            ("Detail des erreurs DRC", "errors"),
            ("Elements non connectes (ratsnest)", "unconnected_items"),
            ("Warnings DRC", "warnings"),
        ):
            items = drc_data.get(key) or []
            if items:
                lines.extend(["", f"### {label}"])
                for it in items[:40]:
                    descs = " ; ".join(sub.get("description", "") for sub in (it.get("items") or []))
                    lines.append(f"- `{it['type']}` : {it['description']}" + (f" [{descs}]" if descs else ""))

    return "\n".join(lines) + "\n"


def render_pcb_dfm_cost_md(
    pcb_specs: PcbSpecs | None,
    sourcing_data: dict[str, Any] | None,
) -> str:
    """Build 04_pcb_dfm_cost.md for DFM and JLCPCB cost optimization analysis."""
    lines = ["# DFM PCB & Estimation des couts", ""]

    if pcb_specs is not None:
        lines.extend(
            [
                "## Geometrie & assemblage PCB",
                f"- **Dimensions** : `{pcb_specs.width_mm} x {pcb_specs.height_mm} mm` (`{pcb_specs.area_cm2:.2f} cm2`)",
                f"- **Couches cuivre** : `{pcb_specs.copper_layers}`",
                f"- **Composants SMD Top** : `{pcb_specs.smd_top_count}`",
                f"- **Composants SMD Bottom** : `{pcb_specs.smd_bottom_count}`",
                f"- **Composants THT** : `{pcb_specs.tht_count}`",
                f"- **Faces d'assemblage SMT** : `{pcb_specs.assembly_sides}`",
                "",
            ]
        )
        if pcb_specs.smd_bottom_count > 0 and pcb_specs.smd_top_count > 0:
            lines.append(
                "- **Point DFM** : assemblage SMT double face detecte — basculer tous les SMD sur une seule face permet de rester en JLCPCB Economic PCBA."
            )
    else:
        lines.append("- Fichier `.kicad_pcb` non fourni.")

    if sourcing_data:
        estimates = sourcing_data.get("cost_estimates") or []
        if estimates:
            lines.extend(
                [
                    "",
                    "## Estimation JLCPCB par lot (USD)",
                    "| Qte | BOM | Frais Extended | PCB nu | Setup + Assemblage | Total | Prix/carte |",
                    "| :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
                ]
            )
            for e in estimates:
                asm = e["pcba_setup_usd"] + e["pcba_assembly_usd"]
                lines.append(
                    f"| {e['board_qty']} | ${e['bom_parts_usd']:.2f} | "
                    f"${e['extended_fee_usd']:.2f} ({e['extended_parts_count']}) | "
                    f"${e['pcb_fab_usd']:.2f} | ${asm:.2f} | "
                    f"**${e['total_usd']:.2f}** | **${e['per_board_usd']:.2f}** |"
                )

        extended_lines = [
            ln
            for ln in (sourcing_data.get("lines") or [])
            if not ln.get("dnp")
            and ((ln.get("quotes") or {}).get("jlcpcb") or {}).get("lib_type") == "Extended"
        ]
        if extended_lines:
            lines.extend(["", f"## Composants JLCPCB Extended ({len(extended_lines)} x $3.00 de chargement bobine)"])
            for ln in extended_lines:
                lines.append(
                    f"- `{ln['refs_str']}` (`{ln['value']}` / `{ln['footprint']}` / `{ln['lcsc']}` — `{ln['mpn']}`)"
                )

    return "\n".join(lines) + "\n"


def chunk_markdown_document(
    source_file: str,
    text: str,
    *,
    project_name: str,
    max_chars: int = 3000,
) -> list[dict[str, Any]]:
    """Split a Markdown document into RAG-friendly semantic chunks by headings and size."""
    sections: list[tuple[str, list[str]]] = []
    current_title = source_file
    current_lines: list[str] = []

    for line in text.splitlines():
        if line.startswith("# ") or line.startswith("## ") or line.startswith("### "):
            if current_lines:
                sections.append((current_title, current_lines))
            current_title = line.lstrip("#").strip()
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_lines:
        sections.append((current_title, current_lines))

    chunks: list[dict[str, Any]] = []
    seq = 1
    for title, sec_lines in sections:
        buf: list[str] = []
        buf_len = 0
        for ln in sec_lines:
            if buf and buf_len + len(ln) + 1 > max_chars:
                chunks.append(
                    {
                        "id": f"{Path(source_file).stem}-{seq:03d}",
                        "source_file": source_file,
                        "title": title,
                        "metadata": {
                            "project": project_name,
                            "section": title,
                            "source_file": source_file,
                        },
                        "text": "\n".join(buf).strip(),
                    }
                )
                seq += 1
                buf = [f"## {title} (suite)", ln]
                buf_len = sum(len(x) + 1 for x in buf)
            else:
                buf.append(ln)
                buf_len += len(ln) + 1
        if buf:
            content = "\n".join(buf).strip()
            if content:
                chunks.append(
                    {
                        "id": f"{Path(source_file).stem}-{seq:03d}",
                        "source_file": source_file,
                        "title": title,
                        "metadata": {
                            "project": project_name,
                            "section": title,
                            "source_file": source_file,
                        },
                        "text": content,
                    }
                )
                seq += 1
    return chunks


def build_ai_context_pack(
    *,
    project_dir: Path,
    build_dir: Path,
    output_dir: Path,
    project_name: str,
    repo: str = "",
    sha: str = "",
    sourcing_json: Path | None = None,
    drc_json: Path | None = None,
    erc_json: Path | None = None,
    netlist_xml: Path | None = None,
    zip_out: Path | None = None,
) -> dict[str, Any]:
    """Assemble the complete AI/RAG review directory and optional ZIP archive."""
    output_dir.mkdir(parents=True, exist_ok=True)
    reports_dir = build_dir / "Reports"

    sourcing_path = sourcing_json or (reports_dir / "bom_sourcing.json")
    drc_path = drc_json or (reports_dir / "drc.json")
    erc_path = erc_json or (reports_dir / "erc.json")
    netlist_path = netlist_xml or (reports_dir / "netlist.xml")

    candidate_root_sch = project_dir / f"{project_name}.kicad_sch"
    root_sch = candidate_root_sch if candidate_root_sch.is_file() else None
    schematics = (
        discover_schematics(project_dir, root_sch=root_sch) if project_dir.is_dir() else []
    )
    bom_kicad_csv = reports_dir / "bom_kicad.csv"
    if bom_kicad_csv.is_file():
        components = extract_bom_from_csv(bom_kicad_csv, include_non_bom=True)
    else:
        components = (
            extract_bom_from_schematics(project_dir, include_non_bom=True, root_sch=root_sch)
            if schematics
            else []
        )
    notes = extract_schematic_notes(project_dir, root_sch=root_sch) if schematics else []
    datasheets = discover_datasheets(project_dir) if project_dir.is_dir() else []

    candidate_pcb = project_dir / f"{project_name}.kicad_pcb"
    pcb_file = (
        candidate_pcb
        if candidate_pcb.is_file()
        else (discover_pcb_file(project_dir) if project_dir.is_dir() else None)
    )
    pcb_specs = parse_pcb_specs(pcb_file) if pcb_file else None

    sourcing_data: dict[str, Any] | None = None
    if sourcing_path.is_file():
        sourcing_data = json.loads(sourcing_path.read_text(encoding="utf-8"))
        if pcb_specs is None and sourcing_data.get("pcb_specs"):
            ps = sourcing_data["pcb_specs"]
            pcb_specs = PcbSpecs(
                width_mm=float(ps.get("width_mm", 0.0)),
                height_mm=float(ps.get("height_mm", 0.0)),
                copper_layers=int(ps.get("copper_layers", 2)),
                smd_top_count=int(ps.get("smd_top_count", 0)),
                smd_bottom_count=int(ps.get("smd_bottom_count", 0)),
                tht_count=int(ps.get("tht_count", 0)),
                total_footprints=int(ps.get("total_footprints", 0)),
                source_file=str(ps.get("source_file", "")),
            )

    erc_data = parse_erc_json(erc_path)
    if drc_path.is_file():
        drc_raw = json.loads(drc_path.read_text(encoding="utf-8"))
        drc_data = analyze_drc(drc_raw)
        drc_data["available"] = True
    else:
        drc_summary_fallback = reports_dir / "drc_summary.json"
        if drc_summary_fallback.is_file():
            drc_data = json.loads(drc_summary_fallback.read_text(encoding="utf-8"))
            drc_data["available"] = True
        else:
            drc_data = {
                "available": False,
                "counts": {"errors": 0, "warnings": 0, "exclusions": 0, "unconnected_items": 0, "schematic_parity": 0},
                "error_types": {},
                "errors": [],
                "warnings": [],
                "unconnected_items": [],
            }

    netlist_data = parse_netlist_xml(netlist_path)
    bom_lint = lint_bom_fields(components)

    # Render Markdown dossiers
    md_files: dict[str, tuple[str, str]] = {
        "00_overview.md": (
            "Executive hardware dossier, PCB specs, notes, datasheets, and review checklist",
            render_overview_md(
                project_name,
                repo,
                sha,
                schematics,
                pcb_specs,
                notes,
                datasheets,
                erc_data,
                drc_data,
                sourcing_data,
                bom_lint,
            ),
        ),
        "01_bom_sourcing.md": (
            "Complete BOM, multi-supplier stock/pricing/lifecycle, DNP list, and property lint",
            render_bom_sourcing_md(components, sourcing_data, bom_lint),
        ),
        "02_netlist_topology.md": (
            "Power rails, communication buses, single-pin nets, and component pin connectivity",
            render_netlist_md(netlist_data),
        ),
        "03_erc_drc_findings.md": (
            "Structured ERC and DRC errors, warnings, and unconnected ratsnest items",
            render_erc_drc_md(erc_data, drc_data),
        ),
        "04_pcb_dfm_cost.md": (
            "PCB geometry, assembly sides, Extended parts audit, and JLCPCB batch cost estimates",
            render_pcb_dfm_cost_md(pcb_specs, sourcing_data),
        ),
    }

    written_files: list[dict[str, Any]] = []
    all_chunks: list[dict[str, Any]] = []

    for filename, (role, content) in md_files.items():
        target = output_dir / filename
        target.write_text(content, encoding="utf-8")
        written_files.append({"path": filename, "role": role, "bytes": target.stat().st_size})
        all_chunks.extend(chunk_markdown_document(filename, content, project_name=project_name))

    # Write structured JSON companions
    json_outputs: dict[str, tuple[str, Any]] = {
        "netlist.json": ("Normalized XML netlist graph", netlist_data),
        "erc_drc.json": ("Normalized ERC and DRC reports", {"erc": erc_data, "drc": drc_data}),
        "bom_sourcing.json": (
            "Normalized BOM sourcing quotes, PCB specs, and cost estimates",
            sourcing_data
            if sourcing_data is not None
            else {"components": [c.to_dict() for c in components], "bom_lint": bom_lint},
        ),
    }
    for filename, (role, obj) in json_outputs.items():
        target = output_dir / filename
        target.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        written_files.append({"path": filename, "role": role, "bytes": target.stat().st_size})

    # Write RAG-ready chunks.jsonl
    chunks_path = output_dir / "chunks.jsonl"
    with chunks_path.open("w", encoding="utf-8") as fh:
        for ch in all_chunks:
            fh.write(json.dumps(ch, ensure_ascii=False) + "\n")
    written_files.append(
        {
            "path": "chunks.jsonl",
            "role": f"RAG-ready pre-chunked JSONL ({len(all_chunks)} chunks)",
            "bytes": chunks_path.stat().st_size,
        }
    )

    # Copy 3D PNG renders if available for multimodal LLM review
    renders_dir = build_dir / "3D"
    copied_renders: list[str] = []
    if renders_dir.is_dir():
        for png in sorted(renders_dir.glob("*.png")):
            dst = output_dir / png.name
            shutil.copy2(png, dst)
            copied_renders.append(png.name)
            written_files.append(
                {
                    "path": png.name,
                    "role": "3D PCB visual render for multimodal review",
                    "bytes": dst.stat().st_size,
                }
            )

    est_x5 = None
    if sourcing_data and sourcing_data.get("cost_estimates"):
        est_x5 = sourcing_data["cost_estimates"][0].get("per_board_usd")

    manifest = {
        "schema_version": "1.0",
        "generator": "KiLaunch/build_ai_context.py",
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "project_name": project_name,
        "repo": repo,
        "sha": sha,
        "metrics": {
            "schematics_count": len(schematics),
            "copper_layers": pcb_specs.copper_layers if pcb_specs else None,
            "board_mm": (
                f"{pcb_specs.width_mm}x{pcb_specs.height_mm}" if pcb_specs else None
            ),
            "erc_errors": erc_data["counts"]["errors"],
            "drc_errors": drc_data["counts"]["errors"],
            "drc_unconnected": drc_data["counts"]["unconnected_items"],
            "bom_lint_issues": len(bom_lint),
            "oos_count": (sourcing_data.get("summary") or {}).get("oos_count") if sourcing_data else None,
            "est_unit_cost_first_tier_usd": est_x5,
            "rag_chunks_count": len(all_chunks),
            "visual_renders": copied_renders,
        },
        "files": written_files,
    }

    manifest_path = output_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    if zip_out is not None:
        zip_out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            for item in sorted(output_dir.iterdir()):
                if item.is_file() and item.resolve() != zip_out.resolve():
                    zf.write(item, arcname=f"AI-Review/{item.name}")

    return manifest


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build RAG-friendly AI hardware review bundle from KiCad/KiLaunch artifacts."
    )
    parser.add_argument("--project-dir", default=".", help="KiCad hardware repository root.")
    parser.add_argument("--build-dir", default="build", help="KiBot/CI build directory.")
    parser.add_argument("--output-dir", default="build/AI-Review", help="Output directory for AI review pack.")
    parser.add_argument("--project-name", required=True, help="KiCad project base name.")
    parser.add_argument("--repo", default="", help="GitHub repository (owner/repo).")
    parser.add_argument("--sha", default="", help="Git commit SHA.")
    parser.add_argument("--sourcing-json", help="Explicit path to bom_sourcing.json.")
    parser.add_argument("--drc-json", help="Explicit path to drc.json.")
    parser.add_argument("--erc-json", help="Explicit path to erc.json.")
    parser.add_argument("--netlist-xml", help="Explicit path to netlist.xml.")
    parser.add_argument("--zip-out", help="Optional path to write a single ZIP bundle of AI-Review/.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    manifest = build_ai_context_pack(
        project_dir=Path(args.project_dir).resolve(),
        build_dir=Path(args.build_dir).resolve(),
        output_dir=Path(args.output_dir).resolve(),
        project_name=args.project_name,
        repo=args.repo,
        sha=args.sha,
        sourcing_json=Path(args.sourcing_json) if args.sourcing_json else None,
        drc_json=Path(args.drc_json) if args.drc_json else None,
        erc_json=Path(args.erc_json) if args.erc_json else None,
        netlist_xml=Path(args.netlist_xml) if args.netlist_xml else None,
        zip_out=Path(args.zip_out).resolve() if args.zip_out else None,
    )
    print(
        f"Built AI/RAG review pack in {args.output_dir} "
        f"({manifest['metrics']['rag_chunks_count']} RAG chunks, {len(manifest['files'])} files)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
