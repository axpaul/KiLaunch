#!/usr/bin/env python3
"""
Check live component stock, pricing, and lifecycle across JLCPCB/LCSC and optional
distributors (Mouser, DigiKey, Octopart/Nexar) for any KiCad 8/9/10 project,
and estimate JLCPCB BOM + PCB/PCBA manufacturing costs.

Usage:
    python3 scripts/check_lcsc_stock.py \
        [--project-dir .] \
        [--bom-csv path/to/bom.csv] \
        [--pcb-file path/to/board.kicad_pcb] \
        [--providers auto|jlcpcb,mouser,digikey,octopart] \
        [--low-threshold 500] \
        [--quantities 5,10,50] \
        [--fail-on-oos] \
        [--summary-file build/Reports/lcsc_stock_report.md] \
        [--json-out build/Reports/bom_sourcing.json] \
        [--export-carts-dir build/BOM/Carts]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

# Allow running both as `python3 scripts/check_lcsc_stock.py` and imported via `scripts.check_lcsc_stock`
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from suppliers import (  # noqa: E402
    Component,
    PcbSpecs,
    PriceBreak,
    QuantityCostEstimate,
    SupplierClient,
    SupplierQuote,
    discover_pcb_file,
    estimate_jlcpcb_costs,
    extract_bom_from_csv,
    extract_bom_from_schematics,
    parse_pcb_specs,
    resolve_providers,
)


def _md_escape(text: str) -> str:
    """Escape pipe characters so component values never break Markdown tables."""
    return str(text).replace("|", "\\|")


def parse_quantities(raw: str) -> list[int]:
    qtys: list[int] = []
    for token in raw.split(","):
        token = token.strip()
        if not token:
            continue
        val = int(token)
        if val > 0:
            qtys.append(val)
    return qtys or [5, 10, 50]


def group_components(components: list[Component]) -> list[dict[str, Any]]:
    """Group individual schematic references into unique BOM lines (retaining unreferenced parts)."""
    grouped: dict[tuple[str, str, str, str, str, str, bool], list[Component]] = defaultdict(list)
    for comp in components:
        key = (
            comp.lcsc,
            comp.value,
            comp.footprint,
            comp.mpn,
            comp.mouser,
            comp.digikey,
            comp.dnp,
        )
        grouped[key].append(comp)

    lines: list[dict[str, Any]] = []
    for (lcsc, value, footprint, mpn, mouser, digikey, is_dnp), items in sorted(
        grouped.items(),
        key=lambda x: (x[0][6], x[0][0] == "", sorted(c.ref for c in x[1])[0]),
    ):
        refs = sorted(c.ref for c in items)
        sample = items[0]
        unreferenced = not (lcsc or mpn or mouser or digikey)
        lines.append(
            {
                "refs": refs,
                "refs_str": ",".join(refs),
                "qty": len(refs),
                "value": value,
                "footprint": footprint,
                "description": sample.description,
                "manufacturer": sample.manufacturer,
                "mpn": mpn,
                "lcsc": lcsc,
                "mouser": mouser,
                "digikey": digikey,
                "dnp": is_dnp,
                "unreferenced": unreferenced,
                "sample_component": sample,
                "quotes": {},
            }
        )
    return lines


def load_supplier_cache(
    cache_path: Path,
    clients: list[SupplierClient],
    *,
    ttl_hours: float = 24.0,
) -> None:
    """Hydrate client in-memory caches from a persistent JSON cache file (within TTL)."""
    if not cache_path.is_file():
        return
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(raw, dict):
        return

    now = time.time()
    max_age = max(ttl_hours, 0.0) * 3600.0
    client_by_name = {c.name: c for c in clients}
    for pname, entries in raw.items():
        client = client_by_name.get(pname)
        if client is None or not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            ts = float(entry.get("ts", 0.0))
            if max_age > 0 and (now - ts) > max_age:
                continue
            qdata = entry.get("quote")
            if not isinstance(qdata, dict):
                continue
            breaks = [
                PriceBreak(
                    qty=int(pb.get("qty", 1)),
                    unit_price=float(pb.get("unit_price", 0.0)),
                    currency=str(pb.get("currency", "USD")),
                )
                for pb in (qdata.get("price_breaks") or [])
                if isinstance(pb, dict)
            ]
            client._cache[key] = SupplierQuote(
                provider=str(qdata.get("provider", pname)),
                part_number=str(qdata.get("part_number", "")),
                stock=int(qdata.get("stock", 0)),
                mpn=str(qdata.get("mpn", "")),
                manufacturer=str(qdata.get("manufacturer", "")),
                lib_type=str(qdata.get("lib_type", "")),
                lifecycle=str(qdata.get("lifecycle", "")),
                currency=str(qdata.get("currency", "USD")),
                price_breaks=breaks,
                url=str(qdata.get("url", "")),
                datasheet_url=str(qdata.get("datasheet_url", "")),
                extra=dict(qdata.get("extra") or {}),
            )


def save_supplier_cache(cache_path: Path, clients: list[SupplierClient]) -> None:
    """Persist successful supplier quotes to a JSON cache file for subsequent CI runs."""
    existing: dict[str, dict[str, Any]] = {}
    if cache_path.is_file():
        try:
            loaded = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                existing = loaded
        except Exception:
            existing = {}

    now = time.time()
    for client in clients:
        bucket = existing.setdefault(client.name, {})
        for key, quote in client._cache.items():
            if quote is not None:
                bucket[key] = {"ts": now, "quote": quote.to_dict()}

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(existing, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def query_all_suppliers(
    bom_lines: list[dict[str, Any]],
    clients: list[SupplierClient],
) -> None:
    """Populate `line['quotes']` for every BOM line across all active providers."""
    for line in bom_lines:
        comp: Component = line["sample_component"]
        quotes: dict[str, SupplierQuote] = {}
        for client in clients:
            quote, cached = client.lookup(comp)
            if not cached and client.rate_limit_delay > 0:
                time.sleep(client.rate_limit_delay)
            if quote is not None:
                quotes[client.name] = quote
        line["quotes"] = quotes


def export_distributor_carts(bom_lines: list[dict[str, Any]], out_dir: Path) -> list[Path]:
    """Generate Mouser and DigiKey ready-to-import BOM CSV files for active parts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    active_lines = [ln for ln in bom_lines if not ln["dnp"]]

    mouser_path = out_dir / "mouser-bom.csv"
    with mouser_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Mouser Part Number", "Mfr. No", "Manufacturer", "Quantity", "Reference", "Description"])
        for ln in active_lines:
            mq: SupplierQuote | None = ln["quotes"].get("mouser")
            mouser_pn = ln["mouser"] or (mq.part_number if mq else "")
            mpn = ln["mpn"] or (mq.mpn if mq else "")
            mfr = ln["manufacturer"] or (mq.manufacturer if mq else "")
            if mouser_pn or mpn:
                writer.writerow([mouser_pn, mpn, mfr, ln["qty"], ln["refs_str"], ln["description"] or ln["value"]])
    created.append(mouser_path)

    digikey_path = out_dir / "digikey-bom.csv"
    with digikey_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Quantity", "Manufacturer Part Number", "Digi-Key Part Number", "Customer Reference", "Description"])
        for ln in active_lines:
            dq: SupplierQuote | None = ln["quotes"].get("digikey")
            dk_pn = ln["digikey"] or (dq.part_number if dq else "")
            mpn = ln["mpn"] or (dq.mpn if dq else "")
            if dk_pn or mpn:
                writer.writerow([ln["qty"], mpn, dk_pn, ln["refs_str"], ln["description"] or ln["value"]])
    created.append(digikey_path)

    return created


def _fmt_quote_cell(quote: SupplierQuote | None, qty_ref: int = 10) -> str:
    if quote is None:
        return "—"
    stock_str = f"{quote.stock:,}"
    price = quote.unit_price_for(qty_ref)
    price_str = f" (${price:.4f})" if price is not None else ""
    label = f"{stock_str}{price_str}"
    if quote.is_lifecycle_risk:
        label += f" [{quote.lifecycle}]"
    if quote.url:
        return f"[{label}]({quote.url})"
    return label


def evaluate_and_render(
    bom_lines: list[dict[str, Any]],
    clients: list[SupplierClient],
    *,
    low_threshold: int = 500,
    pcb_specs: PcbSpecs | None = None,
    cost_estimates: list[QuantityCostEstimate] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Evaluate stock/lifecycle status and build both Markdown report and structured JSON payload."""
    active_provider_names = [c.name for c in clients]
    has_jlcpcb = "jlcpcb" in active_provider_names
    extra_providers = [c for c in clients if c.name != "jlcpcb"]

    oos_items: list[dict[str, Any]] = []
    low_items: list[dict[str, Any]] = []
    no_lcsc_items: list[dict[str, Any]] = []
    unreferenced_items: list[dict[str, Any]] = []
    api_err_items: list[dict[str, Any]] = []
    lifecycle_risk_items: list[dict[str, Any]] = []
    basic_count = 0
    preferred_count = 0
    extended_count = 0
    lcsc_only_count = 0

    table_rows: list[list[str]] = []
    json_lines: list[dict[str, Any]] = []

    for ln in bom_lines:
        refs_str = ln["refs_str"]
        qty = ln["qty"]
        value = ln["value"]
        mpn = ln["mpn"]
        code = ln["lcsc"]
        is_dnp = ln["dnp"]
        is_unreferenced = bool(ln.get("unreferenced")) or not (
            code or mpn or ln.get("mouser") or ln.get("digikey")
        )
        quotes: dict[str, SupplierQuote] = ln["quotes"]
        jlc_q = quotes.get("jlcpcb")

        # Check lifecycle risks across any provider
        risks: list[str] = []
        for pname, q in quotes.items():
            if q.is_lifecycle_risk:
                risks.append(f"{pname}:{q.lifecycle}")
        if risks and not is_dnp:
            lifecycle_risk_items.append(
                {"refs": refs_str, "value": value, "mpn": mpn, "risks": risks}
            )

        best_mpn = mpn
        for q in quotes.values():
            if q.mpn:
                best_mpn = best_mpn or q.mpn

        if is_unreferenced:
            if not is_dnp:
                unreferenced_items.append(
                    {
                        "refs": refs_str,
                        "qty": qty,
                        "value": value,
                        "footprint": ln["footprint"],
                    }
                )
            status = "DNP (sans ref)" if is_dnp else "Sans reference d'achat"
            lcsc_cell = "—"
            lib_type = "—"
            stock_cell = "—"
            unit_price_cell = "—"
        elif not code:
            if not is_dnp:
                no_lcsc_items.append(
                    {"refs": refs_str, "qty": qty, "value": value, "mpn": mpn, "dnp": is_dnp}
                )
            alt_available = any(q.stock > 0 for name, q in quotes.items() if name != "jlcpcb")
            if is_dnp:
                status = "DNP (sans LCSC)"
            elif not clients:
                status = "Verification desactivee"
            elif alt_available:
                status = "Hors LCSC (dispo autre)"
            else:
                status = "Sans code LCSC"
            lcsc_cell = "—"
            lib_type = "—"
            stock_cell = "—"
            unit_price_cell = "—"
        elif not has_jlcpcb:
            lcsc_cell = f"[{code}](https://www.lcsc.com/product-detail/{code}.html)"
            lib_type = "—"
            stock_cell = "—"
            unit_price_cell = "—"
            status = "DNP (verification desactivee)" if is_dnp else "Verification desactivee"
        elif jlc_q is None:
            if not is_dnp:
                api_err_items.append({"refs": refs_str, "code": code, "value": value})
            lcsc_cell = f"[{code}](https://www.lcsc.com/product-detail/{code}.html)"
            lib_type = "?"
            stock_cell = "?"
            unit_price_cell = "—"
            status = "DNP (API indisponible)" if is_dnp else "API indisponible"
        else:
            stock = jlc_q.stock
            lib_type = jlc_q.lib_type
            if not is_dnp:
                if lib_type == "Basic":
                    basic_count += 1
                elif lib_type == "Preferred":
                    preferred_count += 1
                elif lib_type == "Extended":
                    extended_count += 1
                else:
                    lcsc_only_count += 1

            if is_dnp:
                status = f"DNP ({stock:,})"
            elif stock == 0:
                status = "**RUPTURE (0)**"
                oos_items.append({"refs": refs_str, "code": code, "value": value, "mpn": best_mpn})
            elif stock < low_threshold:
                status = f"Stock faible ({stock:,})"
                low_items.append(
                    {"refs": refs_str, "code": code, "value": value, "mpn": best_mpn, "stock": stock}
                )
            else:
                status = "En stock"

            if risks and not is_dnp:
                status += f" ({', '.join(risks)})"

            lcsc_cell = f"[{code}]({jlc_q.url})"
            stock_cell = f"{stock:,}"
            unit_p = jlc_q.unit_price_for(qty * 5)
            unit_price_cell = f"${unit_p:.4f}" if unit_p is not None else "—"
            best_mpn = jlc_q.mpn or mpn

        row_cells = [
            f"`{_md_escape(refs_str)}`",
            str(qty),
            f"`{_md_escape(value)}`",
            f"`{_md_escape(best_mpn)}`" if best_mpn else "—",
            lcsc_cell,
            _md_escape(lib_type),
            stock_cell,
            unit_price_cell,
        ]
        for client in extra_providers:
            row_cells.append(_fmt_quote_cell(quotes.get(client.name), qty_ref=qty * 5))
        row_cells.append(_md_escape(status))
        table_rows.append(row_cells)

        json_lines.append(
            {
                "refs": ln["refs"],
                "refs_str": refs_str,
                "qty": qty,
                "value": value,
                "footprint": ln["footprint"],
                "description": ln["description"],
                "manufacturer": ln["manufacturer"],
                "mpn": best_mpn,
                "lcsc": code,
                "mouser": ln["mouser"],
                "digikey": ln["digikey"],
                "dnp": is_dnp,
                "unreferenced": is_unreferenced,
                "lib_type": lib_type,
                "status": status.replace("**", ""),
                "lifecycle_risks": risks,
                "quotes": {k: v.to_dict() for k, v in quotes.items()},
            }
        )

    total_bom_lines = sum(1 for ln in bom_lines if not ln["dnp"])
    if has_jlcpcb:
        ok_lines = max(
            0,
            total_bom_lines
            - len(oos_items)
            - len(low_items)
            - len(no_lcsc_items)
            - len(unreferenced_items)
            - len(api_err_items),
        )
    else:
        ok_lines = 0

    provider_labels = ", ".join(c.display_name for c in clients) or "Aucun (mode hors ligne / confidentiel)"
    lib_parts = [f"`{basic_count}` Basic"]
    if preferred_count:
        lib_parts.append(f"`{preferred_count}` Preferred")
    lib_parts.append(f"`{extended_count}` Extended")
    if lcsc_only_count:
        lib_parts.append(f"`{lcsc_only_count}` LCSC-only")
    lib_parts.append(f"`{len(no_lcsc_items)}` sans LCSC")
    if unreferenced_items:
        lib_parts.append(f"`{len(unreferenced_items)}` sans reference d'achat")

    md_lines = [
        "## Statut BOM, Stock & Coûts Multi-Fournisseurs",
        "",
        f"- **Fournisseurs actifs** : `{provider_labels}`",
        f"- **Lignes BOM actives** : `{total_bom_lines}` ({' · '.join(lib_parts)})",
    ]
    if has_jlcpcb:
        avail_line = (
            f"- **Disponibilité JLCPCB/LCSC** : `{ok_lines}` en stock · "
            f"`{len(low_items)}` stock faible (`< {low_threshold}`) · `{len(oos_items)}` en rupture"
        )
        if api_err_items:
            avail_line += f" · `{len(api_err_items)}` API indisponible"
        md_lines.append(avail_line)
    else:
        md_lines.append(
            "- **Disponibilité fournisseurs** : vérification externe désactivée (aucun appel réseau sortant)."
        )
    if unreferenced_items:
        md_lines.append(
            f"- **Composants sans référence d'achat** : `{len(unreferenced_items)}` ligne(s) sans LCSC, MPN, Mouser ni DigiKey"
        )
    if lifecycle_risk_items:
        md_lines.append(
            f"- **Alertes cycle de vie (NRND/EOL)** : `{len(lifecycle_risk_items)}` référence(s)"
        )

    headers = ["Réfs", "Qté", "Valeur", "MPN", "LCSC", "Type", "Stock LCSC", "PU (x5)"]
    aligns = [":---", ":---:", ":---", ":---", ":---:", ":---:", ":---:", ":---:"]
    for client in extra_providers:
        headers.append(client.display_name)
        aligns.append(":---:")
    headers.append("Statut")
    aligns.append(":---")

    md_lines.extend(
        [
            "",
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(aligns) + " |",
        ]
    )
    for row in table_rows:
        md_lines.append("| " + " | ".join(row) + " |")

    if cost_estimates:
        md_lines.extend(
            [
                "",
                "### Ordre de grandeur des coûts JLCPCB (indicatif, USD)",
                "",
            ]
        )
        if pcb_specs is not None:
            md_lines.append(
                f"- **PCB détecté** : `{pcb_specs.width_mm} x {pcb_specs.height_mm} mm` "
                f"(`{pcb_specs.copper_layers}` couches · `{pcb_specs.smd_top_count}` SMD Top · "
                f"`{pcb_specs.smd_bottom_count}` SMD Bottom · `{pcb_specs.tht_count}` THT)"
            )
        md_lines.extend(
            [
                "- *Ordre de grandeur indicatif en USD (intègre les MOQ fournisseurs ; hors frais de port, taxes, pertes/gâche bobine, assemblage THT et composants non chiffrés).*",
                "",
                "| Qté cartes | Composants BOM (est.) | Frais Extended | PCB nu (est.) | Setup + Assemblage SMD (est.) | Fourchette lot (est.) | Ordre de grandeur / carte |",
                "| :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
            ]
        )
        for est in cost_estimates:
            setup_asm = est.pcba_setup_usd + est.pcba_assembly_usd
            low_est = max(0.0, est.total_usd * 0.9)
            high_est = est.total_usd * 1.15
            md_lines.append(
                f"| `{est.board_qty}` | `~${est.bom_parts_usd:.2f}` | "
                f"`${est.extended_fee_usd:.2f}` ({est.extended_parts_count}) | "
                f"`~${est.pcb_fab_usd:.2f}` | `~${setup_asm:.2f}` | "
                f"`~${low_est:.0f} - ${high_est:.0f}` | `~${est.per_board_usd:.2f}` |"
            )

    report_md = "\n".join(md_lines) + "\n"
    payload = {
        "providers": active_provider_names,
        "summary": {
            "active_bom_lines": total_bom_lines,
            "basic_count": basic_count,
            "preferred_count": preferred_count,
            "extended_count": extended_count,
            "lcsc_only_count": lcsc_only_count,
            "ok_lines": ok_lines,
            "low_stock_threshold": low_threshold,
            "low_stock_count": len(low_items),
            "oos_count": len(oos_items),
            "no_lcsc_count": len(no_lcsc_items),
            "unreferenced_count": len(unreferenced_items),
            "api_error_count": len(api_err_items),
            "lifecycle_risk_count": len(lifecycle_risk_items),
        },
        "alerts": {
            "oos": oos_items,
            "low_stock": low_items,
            "no_lcsc": no_lcsc_items,
            "unreferenced": unreferenced_items,
            "api_errors": api_err_items,
            "lifecycle_risks": lifecycle_risk_items,
        },
        "pcb_specs": pcb_specs.to_dict() if pcb_specs else None,
        "cost_estimates": [e.to_dict() for e in (cost_estimates or [])],
        "lines": json_lines,
    }
    return report_md, payload


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check live multi-supplier BOM stock, pricing, lifecycle, and JLCPCB costs."
    )
    parser.add_argument(
        "--project-dir",
        help="KiCad project root directory (default: parent of scripts/).",
    )
    parser.add_argument(
        "--root-sch",
        help="Root .kicad_sch filename or path (traverses hierarchy and ignores orphan sheets).",
    )
    parser.add_argument(
        "--bom-csv",
        help="Optional BOM CSV path (default: auto-discover *.kicad_sch).",
    )
    parser.add_argument(
        "--pcb-file",
        help="Optional .kicad_pcb path for PCB/PCBA cost estimation (default: auto-discover).",
    )
    parser.add_argument(
        "--providers",
        default="auto",
        help="Comma-separated providers (jlcpcb,mouser,digikey,octopart), 'auto', or 'none' (default: auto).",
    )
    parser.add_argument(
        "--low-threshold",
        type=int,
        default=500,
        help="Warn when JLCPCB/LCSC stock < threshold (default: 500).",
    )
    parser.add_argument(
        "--quantities",
        default="5,10,50",
        help="Comma-separated board batch quantities for cost estimation (default: 5,10,50).",
    )
    parser.add_argument(
        "--fail-on-oos",
        action="store_true",
        help="Exit non-zero if any non-DNP LCSC part has 0 stock or if the JLCPCB/LCSC API is unreachable.",
    )
    parser.add_argument(
        "--fail-on-api-error",
        action="store_true",
        help="Exit non-zero if any active LCSC part lookup fails due to API unavailability.",
    )
    parser.add_argument(
        "--cache-file",
        help="Optional persistent JSON cache file for supplier quotes across CI runs.",
    )
    parser.add_argument(
        "--cache-ttl-hours",
        type=float,
        default=24.0,
        help="Maximum age in hours for cached supplier quotes (default: 24).",
    )
    parser.add_argument(
        "--summary-file",
        help="Optional Markdown report output path (also appends to GITHUB_STEP_SUMMARY).",
    )
    parser.add_argument(
        "--json-out",
        help="Optional structured JSON output path (stock, quotes, PCB specs, and cost estimates).",
    )
    parser.add_argument(
        "--export-carts-dir",
        help="Optional directory where Mouser and DigiKey CSV cart files are exported.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    repo_root = (
        Path(args.project_dir).resolve()
        if args.project_dir
        else Path(__file__).resolve().parent.parent
    )

    components = (
        extract_bom_from_csv(args.bom_csv)
        if args.bom_csv
        else extract_bom_from_schematics(repo_root, root_sch=args.root_sch)
    )
    bom_lines = group_components(components)
    clients = resolve_providers(args.providers)

    cache_path = Path(args.cache_file) if args.cache_file else None
    if cache_path and clients:
        load_supplier_cache(cache_path, clients, ttl_hours=args.cache_ttl_hours)

    query_all_suppliers(bom_lines, clients)

    if cache_path and clients:
        save_supplier_cache(cache_path, clients)

    pcb_path = Path(args.pcb_file) if args.pcb_file else discover_pcb_file(repo_root)
    pcb_specs = parse_pcb_specs(pcb_path) if (pcb_path and pcb_path.is_file()) else None
    quantities = parse_quantities(args.quantities)
    cost_estimates = (
        estimate_jlcpcb_costs(
            bom_lines,
            pcb_specs=pcb_specs,
            quantities=quantities,
        )
        if clients
        else []
    )

    report_md, payload = evaluate_and_render(
        bom_lines,
        clients,
        low_threshold=args.low_threshold,
        pcb_specs=pcb_specs,
        cost_estimates=cost_estimates,
    )
    print(report_md, end="")

    if args.export_carts_dir:
        export_distributor_carts(bom_lines, Path(args.export_carts_dir))

    if os.environ.get("GITHUB_ACTIONS") == "true":
        for item in payload["alerts"]["oos"]:
            print(
                f"::warning title=LCSC Out of Stock ({item['code']})::"
                f"{item['refs']} ({item['value']} / {item['mpn']}) has 0 stock on JLCPCB/LCSC."
            )
        for item in payload["alerts"]["api_errors"]:
            print(
                f"::warning title=LCSC API Unavailable ({item['code']})::"
                f"{item['refs']} ({item['value']}) could not be verified (JLCPCB/LCSC API unreachable)."
            )
        for item in payload["alerts"]["low_stock"]:
            print(
                f"::warning title=LCSC Low Stock ({item['code']})::"
                f"{item['refs']} ({item['value']} / {item['mpn']}) has only {item['stock']} units left on JLCPCB/LCSC."
            )
        for item in payload["alerts"]["lifecycle_risks"]:
            print(
                f"::warning title=Component Lifecycle Risk ({item['mpn']})::"
                f"{item['refs']} ({item['value']}) flagged {', '.join(item['risks'])}."
            )
        for item in payload["alerts"]["unreferenced"]:
            print(
                f"::warning title=Unreferenced BOM Component::"
                f"{item['refs']} ({item['value']} / {item['footprint']}) has no LCSC, MPN, Mouser, or DigiKey identifier."
            )
        for item in payload["alerts"]["no_lcsc"]:
            print(
                f"::notice title=Missing LCSC Code::"
                f"{item['refs']} ({item['value']} / {item['mpn']}) has no LCSC code (manual sourcing / alternative distributor)."
            )

    if args.summary_file:
        out_md = Path(args.summary_file)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(report_md, encoding="utf-8")

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )

    gh_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh_summary:
        with open(gh_summary, "a", encoding="utf-8") as fh:
            fh.write("\n" + report_md)

    if args.fail_on_oos and (payload["alerts"]["oos"] or payload["alerts"]["api_errors"]):
        return 1
    if args.fail_on_api_error and payload["alerts"]["api_errors"]:
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
