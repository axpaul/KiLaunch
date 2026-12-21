#!/usr/bin/env python3
"""
Build a zero-dependency static HTML portal for GitHub Pages from KiBot outputs,
the DRC summary JSON, and multi-supplier BOM sourcing reports.

Design follows a quiet graphite engineering aesthetic (neutral surfaces, hairlines,
one accent, tabular numbers, no gradients/glows/emojis) with accessible navigation,
keyboard focus states, light/dark color-scheme support, and a dedicated detailed
DRC tab describing every error, warning, and CI-environment finding.

Usage:
    python3 scripts/build_pages_site.py \
        --build-dir build \
        --stock-report build/Reports/lcsc_stock_report.md \
        --drc-summary build/Reports/drc_summary.json \
        --sourcing-json build/Reports/bom_sourcing.json \
        --output-dir _site \
        --project-name BR-Motor \
        --repo axpaul/Avionic-Mastodonte \
        --sha abc1234
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

from drc_catalog import DESIGN, ENVIRONMENT, classify_scope, describe  # noqa: E402


def copy_tree_contents(src_dir, dst_dir):
    if not os.path.isdir(src_dir):
        return
    for root, _, files in os.walk(src_dir):
        rel_root = os.path.relpath(root, src_dir)
        target_root = dst_dir if rel_root == "." else os.path.join(dst_dir, rel_root)
        os.makedirs(target_root, exist_ok=True)
        for fn in files:
            shutil.copy2(os.path.join(root, fn), os.path.join(target_root, fn))


def find_first(site_dir, rel_candidates):
    for rel in rel_candidates:
        if os.path.isfile(os.path.join(site_dir, rel)):
            return rel
    return None


def find_by_suffix(site_dir, subdir, suffix):
    base = os.path.join(site_dir, subdir)
    if not os.path.isdir(base):
        return None
    for fn in sorted(os.listdir(base)):
        if fn.endswith(suffix):
            return f"{subdir}/{fn}"
    return None


def md_inline_to_html(text):
    """Convert simple Markdown inline syntax (`code`, **bold**, [label](url)) to HTML."""
    out = html.escape(text)
    out = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", out)
    out = re.sub(r"`([^`]+)`", r'<code translate="no">\1</code>', out)
    out = re.sub(
        r"\[([^\]]+)\]\((https?://[^)]+)\)",
        r'<a href="\2" target="_blank" rel="noopener">\1</a>',
        out,
    )
    return out


def parse_stock_markdown(md_path):
    """Parse summary bullets and Markdown tables from check_lcsc_stock.py output."""
    if not md_path or not os.path.isfile(md_path):
        return [], [], []
    with open(md_path, "r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f.readlines()]

    bullets = []
    headers = []
    rows = []
    in_cost_section = False
    for ln in lines:
        if ln.startswith("### "):
            in_cost_section = True
            continue
        if in_cost_section:
            continue
        if ln.startswith("- "):
            bullets.append(md_inline_to_html(ln[2:]))
        elif ln.startswith("|") and ln.endswith("|"):
            cells = [c.strip() for c in ln.strip("|").split("|")]
            if all(re.fullmatch(r":?-+:?", c) for c in cells):
                continue
            if not headers:
                headers = [md_inline_to_html(c) for c in cells]
            else:
                rows.append([md_inline_to_html(c) for c in cells])
    return bullets, headers, rows


def load_json_optional(path):
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _fmt_coord(value: Any) -> str:
    try:
        return f"{float(value):.2f}"
    except (TypeError, ValueError):
        return "?"


def _extract_drc_groups(drc_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return normalized DRC groups, falling back cleanly for legacy summaries."""
    raw_groups = drc_data.get("groups")
    if isinstance(raw_groups, list) and raw_groups:
        return raw_groups

    buckets: dict[tuple[str, str, str], list[dict[str, Any]]] = {}

    def add_item(severity_default: str, item: dict[str, Any]) -> None:
        vtype = str(item.get("type") or "unknown")
        severity = str(item.get("severity") or severity_default)
        desc = str(item.get("description") or "")
        scope = classify_scope(vtype, desc)
        buckets.setdefault((severity, vtype, scope), []).append(item)

    for err in drc_data.get("errors") or []:
        if isinstance(err, dict):
            add_item("error", err)
    for warn in drc_data.get("warnings") or []:
        if isinstance(warn, dict):
            add_item("warning", warn)
    for unc in drc_data.get("unconnected_items") or []:
        if isinstance(unc, dict):
            add_item("error", unc)

    groups: list[dict[str, Any]] = []
    if buckets:
        for (severity, vtype, scope), items in buckets.items():
            info = describe(vtype, fallback=str(items[0].get("description") or ""))
            occs = []
            for it in items[:50]:
                subs = []
                for sub in it.get("items") or []:
                    pos = sub.get("pos_mm") or sub.get("pos") or {}
                    subs.append(
                        {
                            "description": sub.get("description", ""),
                            "x_mm": pos.get("x"),
                            "y_mm": pos.get("y"),
                        }
                    )
                occs.append(
                    {
                        "description": it.get("description", ""),
                        "items": subs,
                    }
                )
            groups.append(
                {
                    "type": vtype,
                    "severity": severity,
                    "scope": scope,
                    "count": len(items),
                    "title": info["title"],
                    "why": info["why"],
                    "fix": info["fix"],
                    "known": info["known"],
                    "kicad_description": items[0].get("description", ""),
                    "occurrences": occs,
                    "truncated": max(0, len(items) - 50),
                }
            )
    else:
        for severity, key in (("error", "error_types"), ("warning", "warning_types")):
            mapping = drc_data.get(key) or {}
            if not isinstance(mapping, dict):
                continue
            for vtype, count in mapping.items():
                info = describe(str(vtype))
                scope = ENVIRONMENT if vtype == "lib_footprint_issues" else DESIGN
                groups.append(
                    {
                        "type": str(vtype),
                        "severity": severity,
                        "scope": scope,
                        "count": int(count),
                        "title": info["title"],
                        "why": info["why"],
                        "fix": info["fix"],
                        "known": info["known"],
                        "kicad_description": "",
                        "occurrences": [],
                        "truncated": 0,
                    }
                )

    severity_order = {"error": 0, "warning": 1, "exclusion": 2}
    groups.sort(
        key=lambda g: (
            g["scope"] == ENVIRONMENT,
            severity_order.get(g["severity"], 3),
            -int(g["count"]),
            g["type"],
        )
    )
    return groups


def _render_drc_group_card(group: dict[str, Any]) -> str:
    vtype = str(group.get("type") or "unknown")
    severity = str(group.get("severity") or "")
    scope = str(group.get("scope") or DESIGN)
    count = int(group.get("count") or 0)
    title = str(group.get("title") or vtype)
    why = str(group.get("why") or "")
    fix = str(group.get("fix") or "")
    kicad_desc = str(group.get("kicad_description") or "")
    occurrences = group.get("occurrences") or []
    truncated = int(group.get("truncated") or 0)

    if scope == ENVIRONMENT:
        sev_cls = "tag tag-muted"
        sev_lbl = "Env. CI"
    elif severity == "error":
        sev_cls = "tag tag-err"
        sev_lbl = "Erreur"
    elif severity == "warning":
        sev_cls = "tag tag-warn"
        sev_lbl = "Warning"
    else:
        sev_cls = "tag tag-muted"
        sev_lbl = severity or "Info"

    is_open = " open" if (severity == "error" and scope != ENVIRONMENT) else ""

    meta_rows = []
    if why:
        meta_rows.append(f"<dt>Explication</dt><dd>{html.escape(why)}</dd>")
    if fix:
        meta_rows.append(f"<dt>Correction</dt><dd>{html.escape(fix)}</dd>")
    if kicad_desc:
        meta_rows.append(
            f'<dt>Message KiCad</dt><dd><code translate="no">{html.escape(kicad_desc)}</code></dd>'
        )
    meta_html = f'<dl class="drc-dl">{"".join(meta_rows)}</dl>' if meta_rows else ""

    occ_html = ""
    if occurrences:
        occ_rows = []
        for occ in occurrences:
            desc = str(occ.get("description") or "")
            items = occ.get("items") or []
            if items:
                item_lines = []
                coords = []
                for sub in items:
                    sdesc = str(sub.get("description") or "").strip()
                    if sdesc:
                        item_lines.append(html.escape(sdesc))
                    if sub.get("x_mm") is not None and sub.get("y_mm") is not None:
                        coords.append(
                            f"({_fmt_coord(sub.get('x_mm'))}, {_fmt_coord(sub.get('y_mm'))}) mm"
                        )
                items_cell = "<br>".join(item_lines) if item_lines else "—"
                pos_cell = (
                    f'<code translate="no">{html.escape(coords[0])}</code>'
                    if coords
                    else "—"
                )
            else:
                items_cell = "—"
                pos_cell = "—"
            occ_rows.append(
                "<tr>"
                f'<td class="wrap">{html.escape(desc) if desc else "—"}</td>'
                f'<td class="wrap">{items_cell}</td>'
                f'<td class="num">{pos_cell}</td>'
                "</tr>"
            )
        trunc_note = ""
        if truncated > 0:
            trunc_note = (
                f'<p class="hint">{truncated} occurrence(s) supplémentaire(s) dans le rapport '
                f'<code translate="no">Reports/drc.json</code>.</p>'
            )
        occ_html = (
            '<div class="table-wrap table-inner"><table class="drc-table">'
            "<thead><tr><th>Message</th><th>Éléments concernés</th>"
            '<th class="num">Position</th></tr></thead>'
            f'<tbody>{"".join(occ_rows)}</tbody></table></div>{trunc_note}'
        )

    data_scope = "env" if scope == ENVIRONMENT else ("error" if severity == "error" else "warning")
    return (
        f'<details class="drc-group" data-drc-filter="{data_scope}"{is_open}>'
        "<summary>"
        f'<span class="{sev_cls}">{html.escape(sev_lbl)}</span>'
        '<span class="drc-group-title">'
        f"<span>{html.escape(title)}</span>"
        f'<code class="drc-code" translate="no">{html.escape(vtype)}</code>'
        "</span>"
        f'<span class="drc-count num">{count}</span>'
        "</summary>"
        f'<div class="drc-group-body">{meta_html}{occ_html}</div>'
        "</details>"
    )


def _render_drc_section(
    drc_data: dict[str, Any] | None,
    site_dir: str,
) -> tuple[str, int]:
    """Return (section_html, badge_count) for the DRC section."""
    if not isinstance(drc_data, dict) or not isinstance(drc_data.get("counts"), dict):
        return "", 0

    counts = drc_data["counts"]
    errs = int(counts.get("errors", 0))
    warns = int(counts.get("warnings", 0))
    unconn = int(counts.get("unconnected_items", 0))
    parity = int(counts.get("schematic_parity", 0))
    design_errs = int(counts.get("design_errors", errs))
    design_warns = int(counts.get("design_warnings", warns))
    env_count = int(counts.get("environment_findings", 0))
    kicad_ver = str(drc_data.get("kicad_version") or "").strip()

    groups = _extract_drc_groups(drc_data)
    if env_count == 0 and any(g.get("scope") == ENVIRONMENT for g in groups):
        env_count = sum(int(g.get("count", 0)) for g in groups if g.get("scope") == ENVIRONMENT)
        design_warns = max(0, warns - env_count)

    is_ok = design_errs == 0 and unconn == 0
    status_cls = "badge badge-ok" if is_ok else "badge badge-err"
    status_lbl = "Conforme" if is_ok else "Actions requises"

    stat_cards = [
        ("Erreurs DRC", design_errs, "stat-err" if design_errs else ""),
        ("Warnings conception", design_warns, "stat-warn" if design_warns else ""),
        ("Non connectés", unconn, "stat-err" if unconn else ""),
    ]
    if parity > 0:
        stat_cards.append(("Parité schéma", parity, "stat-warn"))
    if env_count > 0:
        stat_cards.append(("Environnement CI", env_count, ""))

    stats_html = "".join(
        f'<div class="stat-card">'
        f'<div class="stat-label">{html.escape(label)}</div>'
        f'<div class="stat-value num {tone}">{value}</div>'
        f"</div>"
        for label, value, tone in stat_cards
    )

    design_groups = [g for g in groups if g.get("scope") != ENVIRONMENT]
    env_groups = [g for g in groups if g.get("scope") == ENVIRONMENT]

    report_links = []
    drc_json_rel = find_first(site_dir, ["Reports/drc.json"])
    drc_summary_md_rel = find_first(site_dir, ["Reports/drc_summary.md"])
    hygiene_md_rel = find_first(site_dir, ["Reports/pcb_hygiene.md"])
    if drc_json_rel:
        report_links.append(
            f'<a href="{html.escape(drc_json_rel)}" target="_blank" rel="noopener">Rapport brut (JSON)</a>'
        )
    if drc_summary_md_rel:
        report_links.append(
            f'<a href="{html.escape(drc_summary_md_rel)}" target="_blank" rel="noopener">Synthèse (Markdown)</a>'
        )
    if hygiene_md_rel:
        report_links.append(
            f'<a href="{html.escape(hygiene_md_rel)}" target="_blank" rel="noopener">Hygiène SCH/PCB</a>'
        )
    links_html = (
        f'<div class="section-links">{" · ".join(report_links)}</div>' if report_links else ""
    )

    filter_html = ""
    if len(groups) > 1:
        filter_btns = [
            f'<button type="button" class="filter-btn" data-filter="all" aria-pressed="true">Tout ({len(groups)})</button>'
        ]
        if any(g.get("scope") != ENVIRONMENT and g.get("severity") == "error" for g in groups):
            cnt_e = sum(
                1 for g in groups if g.get("scope") != ENVIRONMENT and g.get("severity") == "error"
            )
            filter_btns.append(
                f'<button type="button" class="filter-btn" data-filter="error" aria-pressed="false">Erreurs ({cnt_e})</button>'
            )
        if any(g.get("scope") != ENVIRONMENT and g.get("severity") != "error" for g in groups):
            cnt_w = sum(
                1 for g in groups if g.get("scope") != ENVIRONMENT and g.get("severity") != "error"
            )
            filter_btns.append(
                f'<button type="button" class="filter-btn" data-filter="warning" aria-pressed="false">Warnings ({cnt_w})</button>'
            )
        if env_groups:
            filter_btns.append(
                f'<button type="button" class="filter-btn" data-filter="env" aria-pressed="false">Environnement CI ({len(env_groups)})</button>'
            )
        filter_html = f'<div class="filter-bar" role="group" aria-label="Filtrer les résultats DRC">{"".join(filter_btns)}</div>'

    groups_html = ""
    if design_groups:
        groups_html += (
            '<div class="drc-block" data-drc-block="design">'
            '<h3 class="subhead">Conception PCB</h3>'
            + "".join(_render_drc_group_card(g) for g in design_groups)
            + "</div>"
        )
    if env_groups:
        groups_html += (
            '<div class="drc-block" data-drc-block="env">'
            '<h3 class="subhead">Environnement CI</h3>'
            '<p class="hint">Ces messages proviennent de la configuration du conteneur KiCad '
            "(tables de librairies globales absentes), pas du routage de la carte.</p>"
            + "".join(_render_drc_group_card(g) for g in env_groups)
            + "</div>"
        )
    if not groups:
        groups_html = (
            '<p class="empty-state">Aucune erreur, aucun warning et aucune connexion manquante '
            "dans le rapport DRC.</p>"
        )

    ver_html = (
        f'<span class="meta-inline">KiCad <code translate="no">{html.escape(kicad_ver)}</code></span>'
        if kicad_ver
        else ""
    )

    section_html = (
        '<section id="drc" class="panel" data-tab-panel="drc">'
        '<div class="section-head">'
        '<div><h2>Contrôle DRC PCB</h2>'
        f'<div class="section-status"><span class="{status_cls}">'
        f'<span class="dot" aria-hidden="true"></span>{html.escape(status_lbl)}</span>'
        f"{ver_html}</div></div>"
        f"{links_html}"
        "</div>"
        f'<div class="stat-grid">{stats_html}</div>'
        f"{filter_html}"
        f'<div class="drc-list">{groups_html}</div>'
        "</section>"
    )
    badge_count = design_errs + unconn + design_warns
    return section_html, badge_count


def render_html(project_name, repo, sha, site_dir, stock_md, drc_json_path="", sourcing_json_path=""):
    ibom = find_by_suffix(site_dir, "BOM", "-ibom.html")
    sch_pdf = find_by_suffix(site_dir, "Schematic", "-schematic.pdf")
    gerbers_zip = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-Gerbers.zip")
    jlc_bom = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-BOM.csv")
    jlc_cpl = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-CPL.csv")
    bom_html = find_by_suffix(site_dir, "BOM", "-bom.html")
    bom_csv = find_by_suffix(site_dir, "BOM", "-bom.csv")
    mouser_csv = find_first(site_dir, ["BOM/Carts/mouser-bom.csv"])
    digikey_csv = find_first(site_dir, ["BOM/Carts/digikey-bom.csv"])
    step_3d = find_by_suffix(site_dir, "3D", ".step")
    top_png = find_by_suffix(site_dir, "3D", "-top.png")
    bot_png = find_by_suffix(site_dir, "3D", "-bottom.png")
    ai_zip = find_by_suffix(site_dir, "AI-Review", "-ai-review.zip")
    ai_overview = find_first(site_dir, ["AI-Review/00_overview.md"])
    ai_manifest = find_first(site_dir, ["AI-Review/manifest.json"])
    ai_chunks = find_first(site_dir, ["AI-Review/chunks.jsonl"])

    bullets, headers, rows = parse_stock_markdown(stock_md)
    drc_data = load_json_optional(
        drc_json_path or os.path.join(site_dir, "Reports", "drc_summary.json")
    )
    sourcing_data = load_json_optional(
        sourcing_json_path or os.path.join(site_dir, "Reports", "bom_sourcing.json")
    )

    built_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    short_sha = sha[:7] if sha else ""
    repo_url = f"https://github.com/{repo}" if repo else ""

    def action_btn(href, label, primary=False):
        if not href:
            return ""
        cls = "btn btn-primary" if primary else "btn"
        return f'<a class="{cls}" href="{html.escape(href)}">{html.escape(label)}</a>'

    buttons_html = "\n".join(
        b
        for b in [
            action_btn(ibom, "Ouvrir l'iBoM", primary=True),
            action_btn(sch_pdf, "Schéma PDF"),
            action_btn(gerbers_zip, "Gerbers JLCPCB"),
            action_btn(step_3d, "Modèle 3D STEP"),
            action_btn(ai_zip or ai_overview, "Pack revue IA"),
        ]
        if b
    )

    renders_html = ""
    if top_png or bot_png:
        cards = []
        if top_png:
            cards.append(
                f'<figure class="render-card"><a href="{html.escape(top_png)}" target="_blank" rel="noopener">'
                f'<img src="{html.escape(top_png)}" alt="Rendu 3D face dessus du PCB" loading="eager"></a>'
                f"<figcaption>Face dessus</figcaption></figure>"
            )
        if bot_png:
            cards.append(
                f'<figure class="render-card"><a href="{html.escape(bot_png)}" target="_blank" rel="noopener">'
                f'<img src="{html.escape(bot_png)}" alt="Rendu 3D face dessous du PCB" loading="eager"></a>'
                f"<figcaption>Face dessous</figcaption></figure>"
            )
        renders_html = (
            '<section id="rendus" class="panel" data-tab-panel="rendus">'
            "<h2>Rendus 3D</h2>"
            f'<div class="renders">{"".join(cards)}</div>'
            "</section>"
        )

    drc_html, drc_badge_count = _render_drc_section(drc_data, site_dir)

    downloads = [
        ("Schéma électrique (PDF)", sch_pdf),
        ("BOM interactive (HTML)", ibom),
        ("BOM ingénierie (HTML)", bom_html),
        ("BOM ingénierie (CSV)", bom_csv),
        ("Pack Gerbers et perçage JLCPCB (ZIP)", gerbers_zip),
        ("BOM assemblage JLCPCB (CSV)", jlc_bom),
        ("Pick & Place CPL JLCPCB (CSV)", jlc_cpl),
        ("Panier BOM Mouser (CSV)", mouser_csv),
        ("Panier BOM DigiKey (CSV)", digikey_csv),
        ("Modèle 3D mécanique (STEP)", step_3d),
    ]
    dl_items = "".join(
        f'<li><a href="{html.escape(path)}">{html.escape(label)}</a>'
        f'<code translate="no">{html.escape(path)}</code></li>'
        for label, path in downloads
        if path
    )
    downloads_html = (
        '<section id="livrables" class="panel" data-tab-panel="livrables">'
        "<h2>Livrables de fabrication et documentation</h2>"
        f'<ul class="file-list">{dl_items}</ul>'
        "</section>"
        if dl_items
        else ""
    )

    ai_links = [
        ("Archive complète revue IA / RAG (ZIP)", ai_zip),
        ("Dossier de synthèse (Markdown)", ai_overview),
        ("Manifeste structuré (JSON)", ai_manifest),
        ("Chunks RAG pré-découpés (JSONL)", ai_chunks),
    ]
    ai_items = "".join(
        f'<li><a href="{html.escape(path)}">{html.escape(label)}</a>'
        f'<code translate="no">{html.escape(path)}</code></li>'
        for label, path in ai_links
        if path
    )
    ai_html = (
        '<section id="ia" class="panel" data-tab-panel="livrables">'
        "<h2>Pack d'analyse IA / RAG</h2>"
        f'<ul class="file-list">{ai_items}</ul>'
        "</section>"
        if ai_items
        else ""
    )

    cost_html = ""
    if isinstance(sourcing_data, dict) and sourcing_data.get("cost_estimates"):
        est_rows = []
        for est in sourcing_data["cost_estimates"]:
            setup_asm = float(est.get("pcba_setup_usd", 0.0)) + float(est.get("pcba_assembly_usd", 0.0))
            total_usd = float(est.get("total_usd", 0.0))
            low_est = max(0.0, total_usd * 0.9)
            high_est = total_usd * 1.15
            est_rows.append(
                "<tr>"
                f'<td class="num"><code>{int(est["board_qty"])}</code></td>'
                f'<td class="num">~${est["bom_parts_usd"]:.2f}</td>'
                f'<td class="num">${est["extended_fee_usd"]:.2f} <span class="muted">({int(est["extended_parts_count"])})</span></td>'
                f'<td class="num">~${est["pcb_fab_usd"]:.2f}</td>'
                f'<td class="num">~${setup_asm:.2f}</td>'
                f'<td class="num">~${low_est:.0f}–${high_est:.0f}</td>'
                f'<td class="num">~${est["per_board_usd"]:.2f}</td>'
                "</tr>"
            )
        pcb_line = ""
        ps = sourcing_data.get("pcb_specs")
        if isinstance(ps, dict):
            pcb_line = (
                '<p class="section-note">'
                f'<code translate="no">{ps.get("width_mm", 0)} × {ps.get("height_mm", 0)}&nbsp;mm</code> · '
                f'{ps.get("copper_layers", 2)} couches · '
                f'{ps.get("smd_top_count", 0)} CMS dessus / '
                f'{ps.get("smd_bottom_count", 0)} CMS dessous · '
                f'{ps.get("tht_count", 0)} traversants. '
                "Ordre de grandeur indicatif en USD (MOQ inclus ; hors port, taxes, gâche bobine et assemblage THT)."
                "</p>"
            )
        cost_html = (
            '<section id="couts" class="panel" data-tab-panel="bom">'
            "<h2>Ordre de grandeur des coûts JLCPCB (indicatif, USD)</h2>"
            f"{pcb_line}"
            '<div class="table-wrap"><table class="data-table"><thead><tr>'
            '<th class="num">Qté cartes</th><th class="num">Composants BOM</th>'
            '<th class="num">Frais Extended</th><th class="num">PCB nu</th>'
            '<th class="num">Setup + CMS</th><th class="num">Fourchette lot</th>'
            '<th class="num">Par carte</th>'
            f'</tr></thead><tbody>{"".join(est_rows)}</tbody></table></div></section>'
        )

    def format_status_cell(cell_html):
        plain = re.sub(r"<[^>]+>", "", cell_html).strip()
        if plain == "En stock":
            cls = "badge badge-ok"
        elif plain.startswith("RUPTURE"):
            cls = "badge badge-err"
        elif (
            plain.startswith("Stock faible")
            or plain.startswith("API")
            or plain.startswith("Sans reference")
            or "NRND" in plain
            or "Obsolete" in plain
        ):
            cls = "badge badge-warn"
        else:
            cls = "badge badge-muted"
        return f'<span class="{cls}"><span class="dot" aria-hidden="true"></span>{cell_html}</span>'

    def _unit_price_from_quote_dict(qdict, qty_ref):
        breaks = qdict.get("price_breaks") or []
        if not breaks:
            return None
        ordered = sorted(breaks, key=lambda pb: int(pb.get("qty", 1)))
        matched = float(ordered[0].get("unit_price", 0.0))
        for pb in ordered:
            if qty_ref >= int(pb.get("qty", 1)):
                matched = float(pb.get("unit_price", 0.0))
            else:
                break
        return matched

    def _build_stock_table_from_json(data):
        lines = data.get("lines")
        if not isinstance(lines, list) or not lines:
            return None, set()
        providers = data.get("providers") or []
        extra_providers = [p for p in providers if p != "jlcpcb"]
        provider_display = {
            "jlcpcb": "JLCPCB / LCSC",
            "mouser": "Mouser",
            "digikey": "DigiKey",
            "octopart": "Octopart (Nexar)",
        }
        summary = data.get("summary") or {}
        j_bullets = [
            f"Fournisseurs actifs : <code translate=\"no\">{html.escape(', '.join(provider_display.get(p, p) for p in providers) or 'Aucun')}</code>",
            (
                f"Lignes BOM actives : <code class=\"num\">{int(summary.get('active_bom_lines', 0))}</code> "
                f"({int(summary.get('basic_count', 0))} Basic · "
                f"{int(summary.get('extended_count', 0))} Extended · "
                f"{int(summary.get('no_lcsc_count', 0))} sans LCSC"
                + (
                    f" · {int(summary.get('unreferenced_count', 0))} sans référence d'achat"
                    if summary.get("unreferenced_count")
                    else ""
                )
                + ")"
            ),
            (
                f"Disponibilité JLCPCB / LCSC : {int(summary.get('ok_lines', 0))} en stock · "
                f"{int(summary.get('low_stock_count', 0))} stock faible · "
                f"{int(summary.get('oos_count', 0))} en rupture"
                + (
                    f" · {int(summary.get('api_error_count', 0))} API indisponible"
                    if summary.get("api_error_count")
                    else ""
                )
            ),
        ]

        j_headers = ["Réfs", "Qté", "Valeur", "MPN", "LCSC", "Type", "Stock LCSC", "PU (x5)"]
        num_cols = {1, 6, 7}
        for idx, p in enumerate(extra_providers):
            j_headers.append(provider_display.get(p, p))
            num_cols.add(8 + idx)
        j_headers.append("Statut")

        j_rows = []
        for ln in lines:
            quotes = ln.get("quotes") or {}
            jlc_q = quotes.get("jlcpcb")
            code = ln.get("lcsc") or ""
            qty = int(ln.get("qty", 0))
            if code:
                lcsc_url = (jlc_q or {}).get("url") or f"https://www.lcsc.com/product-detail/{code}.html"
                lcsc_cell = (
                    f'<a href="{html.escape(lcsc_url)}" target="_blank" rel="noopener" translate="no">'
                    f"{html.escape(code)}</a>"
                )
            else:
                lcsc_cell = "—"

            lib_type = ln.get("lib_type") or ((jlc_q or {}).get("lib_type") if jlc_q else "—")
            if isinstance(jlc_q, dict):
                stock_cell = f"{int(jlc_q.get('stock', 0)):,}"
                up = _unit_price_from_quote_dict(jlc_q, qty * 5)
                pu_cell = f"${up:.4f}" if up is not None else "—"
            else:
                stock_cell = "?" if (code and "jlcpcb" in providers) else "—"
                pu_cell = "—"

            row = [
                f'<code translate="no">{html.escape(str(ln.get("refs_str", "")))}</code>',
                str(qty),
                f'<code translate="no">{html.escape(str(ln.get("value", "")))}</code>',
                f'<code translate="no">{html.escape(str(ln.get("mpn", "")))}</code>' if ln.get("mpn") else "—",
                lcsc_cell,
                html.escape(str(lib_type or "—")),
                stock_cell,
                pu_cell,
            ]
            for p in extra_providers:
                pq = quotes.get(p)
                if isinstance(pq, dict):
                    p_stock = f"{int(pq.get('stock', 0)):,}"
                    p_up = _unit_price_from_quote_dict(pq, qty * 5)
                    p_lbl = f"{p_stock} (${p_up:.4f})" if p_up is not None else p_stock
                    p_url = pq.get("url") or ""
                    row.append(
                        f'<a href="{html.escape(p_url)}" target="_blank" rel="noopener">{html.escape(p_lbl)}</a>'
                        if p_url
                        else html.escape(p_lbl)
                    )
                else:
                    row.append("—")
            row.append(html.escape(str(ln.get("status", ""))))
            j_rows.append(row)
        return (j_bullets, j_headers, j_rows), num_cols

    numeric_bom_cols: set[int] = set()
    if isinstance(sourcing_data, dict):
        from_json, numeric_bom_cols = _build_stock_table_from_json(sourcing_data)
        if from_json is not None:
            bullets, headers, rows = from_json

    stock_html = ""
    if headers and rows:
        bullet_html = "".join(f"<li>{b}</li>" for b in bullets)
        th_html = "".join(
            f'<th class="num">{h}</th>' if i in numeric_bom_cols else f"<th>{h}</th>"
            for i, h in enumerate(headers)
        )
        tr_parts = []
        for r in rows:
            tds = []
            for idx, c in enumerate(r):
                if idx == len(r) - 1:
                    tds.append(f"<td>{format_status_cell(c)}</td>")
                elif idx in numeric_bom_cols:
                    tds.append(f'<td class="num">{c}</td>')
                else:
                    tds.append(f"<td>{c}</td>")
            tr_parts.append("<tr>" + "".join(tds) + "</tr>")
        tr_html = "".join(tr_parts)
        stock_html = (
            '<section id="bom" class="panel" data-tab-panel="bom">'
            "<h2>Statut BOM et stock multi-fournisseurs</h2>"
            f'<ul class="summary-list">{bullet_html}</ul>'
            f'<div class="table-wrap"><table class="data-table"><thead><tr>{th_html}</tr></thead>'
            f"<tbody>{tr_html}</tbody></table></div></section>"
        )

    tabs = [("#tout", "Tout", "all")]
    if renders_html:
        tabs.append(("#rendus", "Rendus 3D", "rendus"))
    if drc_html:
        lbl = f"Contrôle DRC ({drc_badge_count})" if drc_badge_count else "Contrôle DRC"
        tabs.append(("#drc", lbl, "drc"))
    if downloads_html or ai_html:
        tabs.append(("#livrables", "Livrables", "livrables"))
    if cost_html or stock_html:
        tabs.append(("#bom", "Coûts et BOM", "bom"))

    tabs_html = "".join(
        f'<a class="tab" href="{href}" data-tab="{key}">{html.escape(label)}</a>'
        for href, label, key in tabs
    )

    meta_parts = []
    if repo_url:
        meta_parts.append(
            f'<a href="{html.escape(repo_url)}" target="_blank" rel="noopener" translate="no">{html.escape(repo)}</a>'
        )
    if short_sha:
        commit_link = f"{repo_url}/commit/{sha}" if repo_url else "#"
        meta_parts.append(
            f'Commit <a href="{html.escape(commit_link)}" target="_blank" rel="noopener">'
            f'<code translate="no">{html.escape(short_sha)}</code></a>'
        )
    meta_parts.append(
        f'Généré le {built_at} via <a href="https://github.com/axpaul/KiLaunch" target="_blank" rel="noopener">KiLaunch</a>'
    )
    meta_html = " · ".join(meta_parts)

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <meta name="theme-color" content="#141415" media="(prefers-color-scheme: dark)">
  <meta name="theme-color" content="#fafafa" media="(prefers-color-scheme: light)">
  <title>{html.escape(project_name)} — Livrables matériels (KiLaunch)</title>
  <style>
    :root {{
      --bg: #141415;
      --surface: #19191b;
      --raised: #232325;
      --border: rgba(237, 237, 237, 0.08);
      --border-strong: rgba(237, 237, 237, 0.16);
      --text: #ededed;
      --text-secondary: #a1a1a6;
      --muted: #85858b;
      --accent: #3b82f6;
      --primary-bg: #ededed;
      --primary-fg: #141415;
      --ok: #4cc38a;
      --ok-bg: rgba(76, 195, 138, 0.10);
      --warn: #d9a036;
      --warn-bg: rgba(217, 160, 54, 0.10);
      --err: #e5484d;
      --err-bg: rgba(229, 72, 77, 0.11);
      --code-bg: rgba(237, 237, 237, 0.07);
      --focus: #60a5fa;
      --shadow-sm: none;
      --ease: cubic-bezier(0.22, 1, 0.36, 1);
      --font-sans: -apple-system, BlinkMacSystemFont, "Segoe UI", "Inter", Roboto, Helvetica, Arial, sans-serif;
      --font-mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, "Liberation Mono", monospace;
    }}
    @media (prefers-color-scheme: light) {{
      :root {{
        --bg: #fafafa;
        --surface: #ffffff;
        --raised: #f4f4f5;
        --border: rgba(23, 23, 23, 0.09);
        --border-strong: rgba(23, 23, 23, 0.18);
        --text: #171717;
        --text-secondary: #525252;
        --muted: #737373;
        --accent: #1d4ed8;
        --primary-bg: #171717;
        --primary-fg: #fafafa;
        --ok: #15803d;
        --ok-bg: rgba(21, 128, 61, 0.08);
        --warn: #a16207;
        --warn-bg: rgba(161, 98, 7, 0.09);
        --err: #dc2626;
        --err-bg: rgba(220, 38, 38, 0.08);
        --code-bg: rgba(23, 23, 23, 0.06);
        --focus: #2563eb;
        --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.04);
      }}
    }}
    * {{ box-sizing: border-box; }}
    html {{
      background: var(--bg);
      color: var(--text);
      -webkit-tap-highlight-color: transparent;
    }}
    body {{
      margin: 0;
      font-family: var(--font-sans);
      font-size: 14px;
      line-height: 1.5;
      background: var(--bg);
      color: var(--text);
      -webkit-font-smoothing: antialiased;
    }}
    .skip-link {{
      position: absolute;
      left: 16px;
      top: -48px;
      padding: 8px 16px;
      background: var(--primary-bg);
      color: var(--primary-fg);
      border-radius: 8px;
      font-weight: 500;
      z-index: 50;
      text-decoration: none;
      transition: transform 140ms var(--ease);
    }}
    .skip-link:focus {{
      top: 12px;
      outline: 2px solid var(--focus);
      outline-offset: 2px;
    }}
    .wrap {{
      max-width: 1280px;
      margin: 0 auto;
      padding: 32px 24px 64px;
    }}
    header {{
      padding-bottom: 24px;
      border-bottom: 1px solid var(--border);
    }}
    h1 {{
      margin: 0 0 8px;
      font-size: 32px;
      line-height: 1.15;
      font-weight: 500;
      letter-spacing: -0.02em;
      text-wrap: balance;
    }}
    h2 {{
      margin: 0;
      font-size: 18px;
      line-height: 1.3;
      font-weight: 500;
      letter-spacing: -0.01em;
      text-wrap: balance;
      scroll-margin-top: 72px;
    }}
    h3.subhead {{
      margin: 0 0 8px;
      font-size: 13px;
      font-weight: 500;
      color: var(--text-secondary);
    }}
    p {{ margin: 0; }}
    .meta {{
      color: var(--muted);
      font-size: 13px;
      margin-bottom: 20px;
    }}
    a {{
      color: var(--text);
      text-decoration: underline;
      text-decoration-color: var(--border-strong);
      text-underline-offset: 3px;
      transition: color 140ms var(--ease), text-decoration-color 140ms var(--ease);
    }}
    a:hover {{
      color: var(--accent);
      text-decoration-color: var(--accent);
    }}
    :focus-visible {{
      outline: 2px solid var(--focus);
      outline-offset: 2px;
    }}
    code {{
      font-family: var(--font-mono);
      font-size: 0.88em;
      background: var(--code-bg);
      padding: 2px 6px;
      border-radius: 4px;
    }}
    .num {{
      font-variant-numeric: tabular-nums;
      text-align: right;
    }}
    .muted {{ color: var(--muted); }}
    .actions {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .btn {{
      display: inline-flex;
      align-items: center;
      min-height: 36px;
      padding: 0 16px;
      border-radius: 8px;
      border: 1px solid var(--border-strong);
      background: var(--raised);
      color: var(--text);
      font-size: 13px;
      font-weight: 500;
      text-decoration: none;
      touch-action: manipulation;
      box-shadow: var(--shadow-sm);
      transition: background-color 140ms var(--ease), border-color 140ms var(--ease), transform 120ms var(--ease);
    }}
    .btn:hover {{
      color: var(--text);
      border-color: var(--text-secondary);
      text-decoration: none;
    }}
    .btn:active {{ transform: scale(0.98); }}
    .btn-primary {{
      background: var(--primary-bg);
      border-color: var(--primary-bg);
      color: var(--primary-fg);
    }}
    .btn-primary:hover {{
      color: var(--primary-fg);
      opacity: 0.9;
    }}
    .tabs {{
      position: sticky;
      top: 0;
      z-index: 20;
      display: flex;
      gap: 4px;
      overflow-x: auto;
      padding: 12px 0;
      margin-bottom: 24px;
      background: var(--bg);
      border-bottom: 1px solid var(--border);
    }}
    .tab {{
      display: inline-flex;
      align-items: center;
      min-height: 32px;
      padding: 0 12px;
      border-radius: 6px;
      color: var(--text-secondary);
      font-size: 13px;
      font-weight: 500;
      white-space: nowrap;
      text-decoration: none;
      touch-action: manipulation;
      transition: background-color 140ms var(--ease), color 140ms var(--ease);
    }}
    .tab:hover {{
      background: var(--raised);
      color: var(--text);
      text-decoration: none;
    }}
    .tab[aria-current="page"] {{
      background: var(--raised);
      color: var(--text);
      box-shadow: inset 0 0 0 1px var(--border-strong);
    }}
    main {{
      display: flex;
      flex-direction: column;
      gap: 32px;
    }}
    .panel {{
      scroll-margin-top: 72px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    .panel[hidden] {{ display: none; }}
    .section-head {{
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 12px;
    }}
    .section-status {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 12px;
      margin-top: 8px;
    }}
    .meta-inline {{
      font-size: 12px;
      color: var(--muted);
    }}
    .section-links {{
      font-size: 13px;
      color: var(--text-secondary);
    }}
    .section-note {{
      font-size: 13px;
      color: var(--text-secondary);
      max-width: 72ch;
    }}
    .renders {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(280px, 1fr));
      gap: 16px;
    }}
    .render-card {{
      margin: 0;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 8px;
      overflow: hidden;
      box-shadow: var(--shadow-sm);
    }}
    .render-card a {{ display: block; border-radius: 8px; overflow: hidden; }}
    .render-card img {{
      width: 100%;
      height: auto;
      display: block;
      background: #ffffff;
    }}
    .render-card figcaption {{
      padding: 8px 4px 2px;
      color: var(--text-secondary);
      font-size: 12px;
    }}
    .stat-grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
      gap: 12px;
    }}
    .stat-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px 20px;
      box-shadow: var(--shadow-sm);
    }}
    .stat-label {{
      font-size: 12px;
      color: var(--muted);
      margin-bottom: 8px;
    }}
    .stat-value {{
      font-size: 28px;
      line-height: 1;
      font-weight: 500;
      text-align: left;
    }}
    .stat-err {{ color: var(--err); }}
    .stat-warn {{ color: var(--warn); }}
    .filter-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .filter-btn {{
      min-height: 32px;
      padding: 0 12px;
      border-radius: 6px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text-secondary);
      font-family: inherit;
      font-size: 12px;
      font-weight: 500;
      cursor: pointer;
      font-variant-numeric: tabular-nums;
      touch-action: manipulation;
      transition: background-color 140ms var(--ease), color 140ms var(--ease), border-color 140ms var(--ease);
    }}
    .filter-btn:hover {{
      color: var(--text);
      border-color: var(--border-strong);
    }}
    .filter-btn[aria-pressed="true"] {{
      background: var(--raised);
      color: var(--text);
      border-color: var(--border-strong);
    }}
    .drc-list {{
      display: flex;
      flex-direction: column;
      gap: 24px;
    }}
    .drc-block {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}
    .drc-block[hidden] {{ display: none; }}
    .drc-group {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      box-shadow: var(--shadow-sm);
    }}
    .drc-group[hidden] {{ display: none; }}
    .drc-group summary {{
      display: flex;
      align-items: center;
      gap: 12px;
      min-height: 44px;
      padding: 12px 16px;
      cursor: pointer;
      list-style: none;
      transition: background-color 140ms var(--ease);
    }}
    .drc-group summary::-webkit-details-marker {{ display: none; }}
    .drc-group summary:hover {{ background: var(--raised); }}
    .drc-group[open] summary {{ border-bottom: 1px solid var(--border); }}
    .drc-group-title {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 8px;
      min-width: 0;
      flex: 1;
      font-weight: 500;
      font-size: 14px;
    }}
    .drc-code {{
      font-size: 12px;
      font-weight: 400;
      color: var(--muted);
    }}
    .drc-count {{
      font-family: var(--font-mono);
      font-size: 13px;
      font-weight: 500;
      color: var(--text-secondary);
      padding-left: 8px;
    }}
    .drc-group-body {{
      padding: 16px;
      display: flex;
      flex-direction: column;
      gap: 12px;
    }}
    .drc-dl {{
      margin: 0;
      display: grid;
      grid-template-columns: max-content 1fr;
      gap: 8px 16px;
      font-size: 13px;
    }}
    .drc-dl dt {{
      color: var(--muted);
      font-weight: 500;
    }}
    .drc-dl dd {{
      margin: 0;
      color: var(--text-secondary);
      min-width: 0;
      overflow-wrap: anywhere;
    }}
    .hint, .empty-state {{
      font-size: 13px;
      color: var(--muted);
    }}
    .file-list {{
      list-style: none;
      margin: 0;
      padding: 0;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      box-shadow: var(--shadow-sm);
    }}
    .file-list li {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 16px;
      min-height: 40px;
      padding: 8px 16px;
      border-bottom: 1px solid var(--border);
    }}
    .file-list li:last-child {{ border-bottom: none; }}
    .file-list code {{
      font-size: 12px;
      color: var(--muted);
    }}
    .summary-list {{
      margin: 0;
      padding-left: 20px;
      color: var(--text-secondary);
      font-size: 13px;
    }}
    .summary-list li {{ margin: 4px 0; }}
    .table-wrap {{
      overflow-x: auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      box-shadow: var(--shadow-sm);
    }}
    .table-inner {{
      border-radius: 8px;
      box-shadow: none;
    }}
    table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 13px;
      font-variant-numeric: tabular-nums;
    }}
    th, td {{
      padding: 8px 12px;
      border-bottom: 1px solid var(--border);
      text-align: left;
      white-space: nowrap;
      vertical-align: top;
    }}
    td.wrap {{
      white-space: normal;
      min-width: 180px;
      overflow-wrap: anywhere;
    }}
    th {{
      background: var(--raised);
      color: var(--text-secondary);
      font-weight: 500;
      font-size: 12px;
    }}
    tr:last-child td {{ border-bottom: none; }}
    tbody tr:hover {{ background: rgba(255, 255, 255, 0.02); }}
    @media (prefers-color-scheme: light) {{
      tbody tr:hover {{ background: rgba(0, 0, 0, 0.02); }}
    }}
    .tag, .badge {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 2px 8px;
      border-radius: 6px;
      font-size: 12px;
      font-weight: 500;
      white-space: nowrap;
    }}
    .dot {{
      width: 6px;
      height: 6px;
      border-radius: 999px;
      background: currentColor;
      flex-shrink: 0;
    }}
    .badge-ok {{ color: var(--ok); background: var(--ok-bg); }}
    .badge-warn, .tag-warn {{ color: var(--warn); background: var(--warn-bg); }}
    .badge-err, .tag-err {{ color: var(--err); background: var(--err-bg); }}
    .badge-muted, .tag-muted {{ color: var(--text-secondary); background: var(--code-bg); }}
    @media (max-width: 640px) {{
      .wrap {{ padding: 20px 16px 48px; }}
      h1 {{ font-size: 24px; }}
      .btn {{ min-height: 44px; }}
      .tab {{ min-height: 40px; }}
      .filter-btn {{ min-height: 40px; }}
      .drc-dl {{ grid-template-columns: 1fr; gap: 4px; }}
      .drc-dl dt {{ margin-top: 8px; }}
      .drc-dl dt:first-child {{ margin-top: 0; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      *, *::before, *::after {{
        transition-duration: 0.01ms !important;
        scroll-behavior: auto !important;
      }}
    }}
  </style>
</head>
<body>
  <a class="skip-link" href="#contenu">Aller au contenu</a>
  <div class="wrap">
    <header>
      <h1 translate="no">{html.escape(project_name)}</h1>
      <p class="meta">{meta_html}</p>
      <div class="actions">{buttons_html}</div>
    </header>
    <nav class="tabs" aria-label="Sections du portail">{tabs_html}</nav>
    <main id="contenu">
      {renders_html}
      {drc_html}
      {downloads_html}
      {ai_html}
      {cost_html}
      {stock_html}
    </main>
  </div>
  <script>
    (function () {{
      var tabs = Array.prototype.slice.call(document.querySelectorAll('.tab[data-tab]'));
      var panels = Array.prototype.slice.call(document.querySelectorAll('[data-tab-panel]'));
      var hashToTab = {{ '#tout': 'all', '#rendus': 'rendus', '#drc': 'drc', '#livrables': 'livrables', '#ia': 'livrables', '#couts': 'bom', '#bom': 'bom' }};

      function applyTab(key) {{
        tabs.forEach(function (t) {{
          if (t.dataset.tab === key) t.setAttribute('aria-current', 'page');
          else t.removeAttribute('aria-current');
        }});
        panels.forEach(function (p) {{
          p.hidden = key !== 'all' && p.dataset.tabPanel !== key;
        }});
      }}

      function syncFromHash() {{
        var h = window.location.hash || '#tout';
        applyTab(hashToTab[h] || 'all');
      }}

      window.addEventListener('hashchange', syncFromHash);
      syncFromHash();

      var filterBtns = Array.prototype.slice.call(document.querySelectorAll('.filter-btn[data-filter]'));
      var groups = Array.prototype.slice.call(document.querySelectorAll('.drc-group[data-drc-filter]'));
      var blocks = Array.prototype.slice.call(document.querySelectorAll('.drc-block[data-drc-block]'));

      filterBtns.forEach(function (btn) {{
        btn.addEventListener('click', function () {{
          var mode = btn.dataset.filter;
          filterBtns.forEach(function (b) {{
            b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
          }});
          groups.forEach(function (g) {{
            g.hidden = mode !== 'all' && g.dataset.drcFilter !== mode;
          }});
          blocks.forEach(function (blk) {{
            var visible = blk.querySelectorAll('.drc-group:not([hidden])').length;
            blk.hidden = visible === 0;
          }});
        }});
      }});
    }})();
  </script>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Build static GitHub Pages portal from KiBot outputs.")
    parser.add_argument("--build-dir", required=True, help="Directory containing KiBot outputs")
    parser.add_argument("--stock-report", default="", help="Path to lcsc_stock_report.md")
    parser.add_argument("--drc-summary", default="", help="Optional path to drc_summary.json")
    parser.add_argument("--sourcing-json", default="", help="Optional path to bom_sourcing.json")
    parser.add_argument("--output-dir", required=True, help="Target directory for static site (_site)")
    parser.add_argument("--project-name", required=True, help="KiCad project name")
    parser.add_argument("--repo", default="", help="GitHub repository (owner/repo)")
    parser.add_argument("--sha", default="", help="Git commit SHA")
    args = parser.parse_args()

    if os.path.isdir(args.output_dir):
        shutil.rmtree(args.output_dir)
    os.makedirs(args.output_dir, exist_ok=True)

    copy_tree_contents(args.build_dir, args.output_dir)
    page_html = render_html(
        args.project_name,
        args.repo,
        args.sha,
        args.output_dir,
        args.stock_report,
        drc_json_path=args.drc_summary,
        sourcing_json_path=args.sourcing_json,
    )

    with open(os.path.join(args.output_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page_html)
    # Prevent GitHub Pages Jekyll from ignoring files/folders
    with open(os.path.join(args.output_dir, ".nojekyll"), "w", encoding="utf-8"):
        pass
    print(f"Built GitHub Pages portal in {args.output_dir}/index.html")


if __name__ == "__main__":
    main()
