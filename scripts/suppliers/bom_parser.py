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


def extract_child_sheetfiles(sch_text: str) -> list[str]:
    """Extract child Sheetfile paths declared inside (sheet ...) blocks of a .kicad_sch."""
    ls_idx = sch_text.find("\t(lib_symbols")
    body = sch_text[find_balanced(sch_text, ls_idx + 1) :] if ls_idx != -1 else sch_text
    children: list[str] = []
    pos = 0
    for m in re.finditer(r"\t\(sheet\b", body):
        if m.start() < pos:
            continue
        end = find_balanced(body, m.start() + 1)
        blk = body[m.start() : end]
        pos = end
        sf = re.search(r'\(property "(?:Sheetfile|Sheet file)" "((?:[^"\\]|\\.)*)"', blk)
        if sf:
            rel = sf.group(1).replace('\\"', '"').strip()
            if rel:
                children.append(rel)
    return children


def discover_schematics(
    repo_root: str | Path,
    *,
    root_sch: str | Path | None = None,
) -> list[str]:
    """
    Discover .kicad_sch files belonging to the project (returns paths relative to repo_root when possible).

    If root_sch is provided, recursively traverses its hierarchical (sheet ...) references so
    orphan/backup .kicad_sch files in the directory are ignored.
    """
    root = Path(repo_root).resolve()
    if root_sch:
        root_path = Path(root_sch)
        if not root_path.is_absolute():
            root_path = root / root_path
        root_path = root_path.resolve()
        if not root_path.is_file():
            raise FileNotFoundError(f"Root schematic not found: {root_path}")

        ordered: list[str] = []
        visited: set[Path] = set()

        def walk(sch_path: Path) -> None:
            resolved = sch_path.resolve()
            if resolved in visited or not resolved.is_file():
                return
            visited.add(resolved)
            try:
                ordered.append(str(resolved.relative_to(root)))
            except ValueError:
                ordered.append(str(resolved))
            txt = resolved.read_text(encoding="utf-8")
            for rel in extract_child_sheetfiles(txt):
                walk(resolved.parent / rel)

        walk(root_path)
        return ordered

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
    root_sch: str | Path | None = None,
) -> list[Component]:
    """Parse placed symbols from KiCad .kicad_sch files (deduplicating multi-unit symbols)."""
    root = Path(repo_root)
    components: list[Component] = []
    seen_refs: set[str] = set()

    for fn in discover_schematics(root, root_sch=root_sch):
        path = Path(fn) if os.path.isabs(fn) else root / fn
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

            instance_refs = re.findall(r'\(reference "([^"]+)"\)', blk)
            if not instance_refs:
                prop_ref_m = re.search(r'\(property "Reference" "([^"]+)"', blk)
                if prop_ref_m:
                    instance_refs = [prop_ref_m.group(1)]

            in_bom = "(in_bom no)" not in blk
            if not in_bom and not include_non_bom:
                continue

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

            value = prop("Value")
            footprint = prop("Footprint")
            datasheet = prop("Datasheet")
            description = prop("Description")
            manufacturer = prop("Manufacturer", "Manufacturer_Name")
            mpn = prop("MPN", "Manufacturer_Part_Number")
            lcsc = prop("LCSC", "LCSC Part #", "JLCPCB Part #")
            mouser = prop("Mouser", "Mouser Part Number", "Mouser PN")
            digikey = prop("DigiKey", "Digi-Key", "DigiKey Part Number", "Digi-Key_PN")
            is_dnp = "(dnp yes)" in blk
            on_board = "(on_board no)" not in blk

            for ref in instance_refs:
                if not ref or ref.startswith("#") or ref in seen_refs:
                    continue
                seen_refs.add(ref)
                components.append(
                    Component(
                        ref=ref,
                        value=value,
                        footprint=footprint,
                        datasheet=datasheet,
                        description=description,
                        manufacturer=manufacturer,
                        mpn=mpn,
                        lcsc=lcsc,
                        mouser=mouser,
                        digikey=digikey,
                        dnp=is_dnp,
                        in_bom=in_bom,
                        on_board=on_board,
                    )
                )

    return components


def _is_truthy_flag(raw: str | None) -> bool:
    val = (raw or "").strip().lower()
    return val not in ("", "no", "false", "0")


def extract_bom_from_csv(
    csv_path: str | Path,
    *,
    include_non_bom: bool = False,
) -> list[Component]:
    """Parse a KiCad CLI or KiBot BOM CSV file into normalized Component entries."""
    components: list[Component] = []
    seen_refs: set[str] = set()
    with open(csv_path, "r", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            refs_raw = row.get("Reference") or row.get("Designator") or row.get("References") or ""
            refs = [x.strip() for x in refs_raw.split(",") if x.strip()]
            is_dnp = _is_truthy_flag(row.get("DNP"))
            excl_bom = _is_truthy_flag(row.get("ExcludeFromBOM") or row.get("Exclude from BOM"))
            excl_board = _is_truthy_flag(
                row.get("ExcludeFromBoard") or row.get("Exclude from Board")
            )
            in_bom = not excl_bom
            if not in_bom and not include_non_bom:
                continue

            for ref in refs:
                if ref.startswith("#") or ref in seen_refs:
                    continue
                seen_refs.add(ref)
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
                        in_bom=in_bom,
                        on_board=not excl_board,
                    )
                )

    return components


def extract_schematic_notes(
    repo_root: str | Path,
    *,
    root_sch: str | Path | None = None,
) -> list[dict[str, str]]:
    """Extract top-level (text ...) and (text_box ...) annotations from KiCad schematics."""
    root = Path(repo_root)
    notes: list[dict[str, str]] = []
    for fn in discover_schematics(root, root_sch=root_sch):
        path = Path(fn) if os.path.isabs(fn) else root / fn
        txt = path.read_text(encoding="utf-8")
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
