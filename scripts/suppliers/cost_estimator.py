"""Extract physical PCB attributes from .kicad_pcb and estimate JLCPCB BOM + PCB/PCBA costs."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .bom_parser import find_balanced
from .models import PcbSpecs, QuantityCostEstimate, SupplierQuote


def parse_pcb_specs(pcb_path: str | Path) -> PcbSpecs:
    """Parse board outline dimensions, copper layer count, and SMD/THT footprint counts from .kicad_pcb."""
    path = Path(pcb_path)
    txt = path.read_text(encoding="utf-8")

    # 1. Copper layer count from `(layers ...)` section
    copper_layers = 0
    layers_idx = txt.find("(layers")
    if layers_idx != -1:
        layers_end = find_balanced(txt, layers_idx)
        layers_blk = txt[layers_idx:layers_end]
        copper_layers = len(re.findall(r'"[A-Za-z0-9_]+\.Cu"', layers_blk))
    if copper_layers < 2:
        copper_layers = 4 if '"In1.Cu"' in txt else 2

    # 2. Board bounding box from Edge.Cuts graphic primitives
    xs: list[float] = []
    ys: list[float] = []
    edge_pattern = re.compile(r"\((?:gr_line|gr_rect|gr_arc|gr_poly|gr_circle|fp_line|fp_rect)\b")
    pos = 0
    for m in edge_pattern.finditer(txt):
        if m.start() < pos:
            continue
        end = find_balanced(txt, m.start())
        blk = txt[m.start() : end]
        pos = end
        if '"Edge.Cuts"' not in blk:
            continue

        if blk.startswith("(gr_circle"):
            cm = re.search(r"\(center\s+([-\d.]+)\s+([-\d.]+)\)", blk)
            em = re.search(r"\(end\s+([-\d.]+)\s+([-\d.]+)\)", blk)
            if cm and em:
                cx, cy = float(cm.group(1)), float(cm.group(2))
                ex, ey = float(em.group(1)), float(em.group(2))
                r = ((ex - cx) ** 2 + (ey - cy) ** 2) ** 0.5
                xs.extend([cx - r, cx + r])
                ys.extend([cy - r, cy + r])
        else:
            for pt in re.finditer(r"\((?:start|end|mid|xy)\s+([-\d.]+)\s+([-\d.]+)\)", blk):
                xs.append(float(pt.group(1)))
                ys.append(float(pt.group(2)))

    width_mm = round(max(xs) - min(xs), 2) if xs else 0.0
    height_mm = round(max(ys) - min(ys), 2) if ys else 0.0

    # 3. Footprint counts by side & mount type
    smd_top = 0
    smd_bottom = 0
    tht_count = 0
    total_fps = 0

    fp_pos = 0
    for m in re.finditer(r"\n\t\(footprint\b", txt):
        if m.start() < fp_pos:
            continue
        start = m.start() + 2  # points to '('
        end = find_balanced(txt, start)
        blk = txt[start:end]
        fp_pos = end

        if "exclude_from_bom" in blk or "dnp" in blk:
            continue

        layer_m = re.search(r'\(layer "([^"]+)"\)', blk)
        layer = layer_m.group(1) if layer_m else "F.Cu"
        is_bottom = layer == "B.Cu"

        has_smd_attr = bool(re.search(r"\(attr\b[^)]*\bsmd\b", blk))
        has_tht_attr = bool(re.search(r"\(attr\b[^)]*\bthrough_hole\b", blk))
        has_smd_pad = "(pad " in blk and " smd " in blk
        has_tht_pad = "(pad " in blk and " thru_hole " in blk

        if has_smd_attr or (has_smd_pad and not has_tht_attr):
            total_fps += 1
            if is_bottom:
                smd_bottom += 1
            else:
                smd_top += 1
        elif has_tht_attr or has_tht_pad:
            total_fps += 1
            tht_count += 1

    return PcbSpecs(
        width_mm=width_mm,
        height_mm=height_mm,
        copper_layers=copper_layers,
        smd_top_count=smd_top,
        smd_bottom_count=smd_bottom,
        tht_count=tht_count,
        total_footprints=total_fps,
        source_file=path.name,
    )


def estimate_jlcpcb_bare_pcb_usd(pcb_specs: PcbSpecs | None, board_qty: int) -> float:
    """Approximate JLCPCB standard FR4 1.6mm HASL bare PCB batch price in USD."""
    if pcb_specs is None:
        # Fallback nominal 50x50 mm 2-layer board
        area_cm2 = 25.0
        layers = 2
        fits_promo = True
    else:
        area_cm2 = max(pcb_specs.area_cm2, 4.0)
        layers = pcb_specs.copper_layers
        fits_promo = pcb_specs.width_mm <= 100.0 and pcb_specs.height_mm <= 100.0

    # Reference JLCPCB tier formulas (indicative, standard FR4 1.6mm, 1oz, HASL)
    if layers <= 2:
        if fits_promo and board_qty <= 5:
            return 2.00
        base = 2.00
        area_m2_total = (area_cm2 / 10000.0) * board_qty
        return round(max(base, 4.00 + area_m2_total * 55.0), 2)

    if layers <= 4:
        if fits_promo and board_qty <= 5:
            return 7.00
        area_m2_total = (area_cm2 / 10000.0) * board_qty
        return round(max(7.00, 14.00 + area_m2_total * 105.0), 2)

    # 6+ layers
    area_m2_total = (area_cm2 / 10000.0) * board_qty
    return round(max(35.00, 40.00 + area_m2_total * 195.0), 2)


def estimate_jlcpcb_costs(
    bom_lines: list[dict[str, Any]],
    *,
    pcb_specs: PcbSpecs | None = None,
    quantities: list[int] | None = None,
    extended_fee_per_part_usd: float = 3.0,
) -> list[QuantityCostEstimate]:
    """Estimate JLCPCB BOM + PCB + SMT assembly costs for each requested board batch quantity."""
    batch_qtys = quantities or [5, 10, 50]
    estimates: list[QuantityCostEstimate] = []

    # Count unique non-DNP extended JLCPCB parts
    extended_codes: set[str] = set()
    active_smd_placements_per_board = 0
    for line in bom_lines:
        if line.get("dnp"):
            continue
        qty_per_board = int(line.get("qty", 0))
        quotes: dict[str, SupplierQuote] = line.get("quotes") or {}
        jlc_quote = quotes.get("jlcpcb")
        if jlc_quote is not None:
            active_smd_placements_per_board += qty_per_board
            if jlc_quote.lib_type == "Extended":
                extended_codes.add(jlc_quote.part_number)

    extended_count = len(extended_codes)
    extended_fee = round(extended_count * extended_fee_per_part_usd, 2)

    sides = pcb_specs.assembly_sides if pcb_specs else 1
    if pcb_specs and (pcb_specs.smd_top_count + pcb_specs.smd_bottom_count) > 0:
        placements_per_board = pcb_specs.smd_top_count + pcb_specs.smd_bottom_count
    else:
        placements_per_board = active_smd_placements_per_board

    for board_qty in batch_qtys:
        bom_total = 0.0
        unpriced = 0
        fallback_priced = 0

        for line in bom_lines:
            if line.get("dnp"):
                continue
            qty_per_board = int(line.get("qty", 0))
            total_part_qty = qty_per_board * board_qty
            quotes = line.get("quotes") or {}

            unit_price: float | None = None
            jlc_q = quotes.get("jlcpcb")
            if jlc_q is not None:
                unit_price = jlc_q.unit_price_for(total_part_qty)

            if unit_price is None:
                # Fallback to best unit price among other configured providers
                other_prices = [
                    q.unit_price_for(total_part_qty)
                    for name, q in quotes.items()
                    if name != "jlcpcb" and q is not None
                ]
                valid_other = [p for p in other_prices if p is not None]
                if valid_other:
                    unit_price = min(valid_other)
                    fallback_priced += 1

            if unit_price is None:
                unpriced += 1
            else:
                bom_total += unit_price * total_part_qty

        bom_total = round(bom_total, 2)
        pcb_fab = estimate_jlcpcb_bare_pcb_usd(pcb_specs, board_qty)

        # PCBA setup + stencil + estimated solder joints (~3 pads avg/part * $0.0017)
        pcba_setup = round((8.00 if sides == 1 else 25.00) + (1.50 * sides), 2)
        estimated_joints = placements_per_board * 3 * board_qty
        pcba_assembly = round(estimated_joints * 0.0017, 2)

        total = round(bom_total + extended_fee + pcb_fab + pcba_setup + pcba_assembly, 2)
        per_board = round(total / board_qty, 2) if board_qty > 0 else 0.0

        notes: list[str] = []
        if unpriced > 0:
            notes.append(f"{unpriced} ligne(s) sans tarif unitaire")
        if fallback_priced > 0:
            notes.append(f"{fallback_priced} ligne(s) tarifee(s) hors JLCPCB")
        if sides > 1:
            notes.append("assemblage double face (Standard PCBA)")

        estimates.append(
            QuantityCostEstimate(
                board_qty=board_qty,
                bom_parts_usd=bom_total,
                extended_parts_count=extended_count,
                extended_fee_usd=extended_fee,
                pcb_fab_usd=pcb_fab,
                pcba_setup_usd=pcba_setup,
                pcba_assembly_usd=pcba_assembly,
                total_usd=total,
                per_board_usd=per_board,
                unpriced_lines=unpriced,
                notes=notes,
            )
        )

    return estimates
