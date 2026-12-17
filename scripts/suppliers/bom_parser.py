"""Parse KiCad 8/9/10 schematics (.kicad_sch) and CSV BOM files into normalized Component objects."""

from __future__ import annotations

import csv
import os
import re
from pathlib import Path

from .models import Component


def find_balanced(text: str, start: int) -> int:
    """Find the index immediately after the closing parenthesis matching text[start]."""
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return i + 1
    return len(text)


def discover_schematics(repo_root: str | Path) -> list[str]:
    """Auto-discover all .kicad_sch files in the project root (excluding backups)."""
    root = Path(repo_root)
    return sorted(
        entry.name
        for entry in root.iterdir()
        if entry.is_file() and entry.name.endswith(".kicad_sch") and not entry.name.startswith("~")
    )


def discover_pcb_file(repo_root: str | Path) -> Path | None:
    """Auto-discover the primary .kicad_pcb file in the project root."""
    root = Path(repo_root)
    candidates = sorted(
        entry
        for entry in root.iterdir()
        if entry.is_file() and entry.name.endswith(".kicad_pcb") and not entry.name.startswith("~")
    )
    return candidates[0] if candidates else None


def extract_bom_from_schematics(
    repo_root: str | Path,
    *,
    include_non_bom: bool = False,
) -> list[Component]:
    """Parse placed symbols from KiCad .kicad_sch files (deduplicating multi-unit symbols)."""
    root = Path(repo_root)
    components: list[Component] = []
    seen_refs: set[str] = set()

    for fn in discover_schematics(root):
        path = root / fn
        txt = path.read_text(encoding="utf-8")
        ls_idx = txt.find("\t(lib_symbols")
        body = txt[find_balanced(txt, ls_idx + 1) :] if ls_idx != -1 else txt

        pos = 0
        for m in re.finditer(r"\t\(symbol\r?\n", body):
            if m.start() < pos:
                continue
            end = find_balanced(body, m.start() + 1)
            blk = body[m.start() : end]
            pos = end

            ref_m = re.search(r'\(reference "([^"]+)"\)', blk) or re.search(
                r'\(property "Reference" "([^"]+)"', blk
            )
            ref = ref_m.group(1) if ref_m else ""
            if not ref or ref.startswith("#") or ref in seen_refs:
                continue

            in_bom = "(in_bom no)" not in blk
            if not in_bom and not include_non_bom:
                continue
            seen_refs.add(ref)

            def prop(*names: str) -> str:
                for name in names:
                    pm = re.search(
                        r'\(property "' + re.escape(name) + r'" "((?:[^"\\]|\\.)*)"',
                        blk,
                    )
                    if pm:
                        val = pm.group(1).replace('\\"', '"').strip()
                        if val:
                            return val
                return ""

            components.append(
                Component(
                    ref=ref,
                    value=prop("Value"),
                    footprint=prop("Footprint"),
                    datasheet=prop("Datasheet"),
                    description=prop("Description"),
                    manufacturer=prop("Manufacturer", "Manufacturer_Name"),
                    mpn=prop("MPN", "Manufacturer_Part_Number"),
                    lcsc=prop("LCSC", "LCSC Part #", "JLCPCB Part #"),
                    mouser=prop("Mouser", "Mouser Part Number", "Mouser PN"),
                    digikey=prop("DigiKey", "Digi-Key", "DigiKey Part Number", "Digi-Key_PN"),
                    dnp="(dnp yes)" in blk,
                    in_bom=in_bom,
                )
            )

    return components


def extract_bom_from_csv(csv_path: str | Path) -> list[Component]:
    """Parse a BOM CSV file into normalized Component entries."""
    components: list[Component] = []
    with open(csv_path, "r", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            refs_raw = row.get("Reference") or row.get("Designator") or row.get("References") or ""
            refs = [x.strip() for x in refs_raw.split(",") if x.strip()]
            dnp_val = (row.get("DNP") or "").strip().lower()
            is_dnp = dnp_val not in ("", "no", "false", "0")

            for ref in refs:
                components.append(
                    Component(
                        ref=ref,
                        value=(row.get("Value") or row.get("Comment") or "").strip(),
                        footprint=(row.get("Footprint") or "").strip(),
                        datasheet=(row.get("Datasheet") or "").strip(),
                        description=(row.get("Description") or "").strip(),
                        manufacturer=(row.get("Manufacturer") or "").strip(),
                        mpn=(row.get("MPN") or "").strip(),
                        lcsc=(
                            row.get("LCSC")
                            or row.get("LCSC Part #")
                            or row.get("JLCPCB Part #")
                            or ""
                        ).strip(),
                        mouser=(
                            row.get("Mouser")
                            or row.get("Mouser Part Number")
                            or row.get("Mouser PN")
                            or ""
                        ).strip(),
                        digikey=(
                            row.get("DigiKey")
                            or row.get("Digi-Key")
                            or row.get("DigiKey Part Number")
                            or ""
                        ).strip(),
                        dnp=is_dnp,
                        in_bom=True,
                    )
                )

    return components


def extract_schematic_notes(repo_root: str | Path) -> list[dict[str, str]]:
    """Extract top-level (text ...) and (text_box ...) annotations from KiCad schematics."""
    root = Path(repo_root)
    notes: list[dict[str, str]] = []
    for fn in discover_schematics(root):
        txt = (root / fn).read_text(encoding="utf-8")
        ls_idx = txt.find("\t(lib_symbols")
        body = txt[find_balanced(txt, ls_idx + 1) :] if ls_idx != -1 else txt
        for match in re.finditer(r'\t\((?:text|text_box)\s+"((?:[^"\\]|\\.)*)"', body):
            content = (
                match.group(1)
                .replace("\\n", "\n")
                .replace('\\"', '"')
                .strip()
            )
            if content:
                notes.append({"sheet": fn, "text": content})
    return notes
