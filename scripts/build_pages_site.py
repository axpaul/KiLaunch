#!/usr/bin/env python3
"""
Build a clean, zero-dependency static HTML portal for GitHub Pages from KiBot outputs
and the live JLCPCB / LCSC stock report.

Usage:
    python3 scripts/build_pages_site.py \
        --build-dir build \
        --stock-report build/Reports/lcsc_stock_report.md \
        --output-dir _site \
        --project-name BR-Motor \
        --repo axpaul/Avionic-Mastodonte \
        --sha abc1234
"""

import argparse
import datetime
import html
import json
import os
import re
import shutil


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
    out = re.sub(r"`([^`]+)`", r"<code>\1</code>", out)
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
            action_btn(ibom, "Ouvrir l'iBoM interactive", primary=True),
            action_btn(sch_pdf, "Schéma PDF"),
            action_btn(gerbers_zip, "Gerbers JLCPCB (.zip)"),
            action_btn(step_3d, "Modèle 3D (.step)"),
            action_btn(ai_zip or ai_overview, "Pack revue IA / RAG"),
        ]
        if b
    )

    renders_html = ""
    if top_png or bot_png:
        cards = []
        if top_png:
            cards.append(
                f'<figure class="render-card"><a href="{html.escape(top_png)}" target="_blank">'
                f'<img src="{html.escape(top_png)}" alt="Rendu 3D Top"></a>'
                f"<figcaption>Face dessus (Top)</figcaption></figure>"
            )
        if bot_png:
            cards.append(
                f'<figure class="render-card"><a href="{html.escape(bot_png)}" target="_blank">'
                f'<img src="{html.escape(bot_png)}" alt="Rendu 3D Bottom"></a>'
                f"<figcaption>Face dessous (Bottom)</figcaption></figure>"
            )
        renders_html = f'<section><h2>Rendus 3D</h2><div class="renders">{"".join(cards)}</div></section>'

    downloads = [
        ("Schéma électrique (PDF)", sch_pdf),
        ("BOM interactive (HTML)", ibom),
        ("BOM ingénierie (HTML)", bom_html),
        ("BOM ingénierie (CSV)", bom_csv),
        ("Pack Gerbers + Drill JLCPCB (ZIP)", gerbers_zip),
        ("BOM assemblage JLCPCB (CSV)", jlc_bom),
        ("Pick & Place CPL JLCPCB (CSV)", jlc_cpl),
        ("Panier BOM Mouser (CSV)", mouser_csv),
        ("Panier BOM DigiKey (CSV)", digikey_csv),
        ("Modèle 3D mécanique (STEP)", step_3d),
    ]
    dl_items = "".join(
        f'<li><a href="{html.escape(path)}">{html.escape(label)}</a> <code>{html.escape(path)}</code></li>'
        for label, path in downloads
        if path
    )
    downloads_html = (
        f'<section><h2>Livrables de fabrication &amp; documentation</h2><ul class="file-list">{dl_items}</ul></section>'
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
        f'<li><a href="{html.escape(path)}">{html.escape(label)}</a> <code>{html.escape(path)}</code></li>'
        for label, path in ai_links
        if path
    )
    ai_html = (
        f'<section><h2>Pack d\'analyse IA / RAG</h2><ul class="file-list">{ai_items}</ul></section>'
        if ai_items
        else ""
    )

    drc_html = ""
    if isinstance(drc_data, dict) and isinstance(drc_data.get("counts"), dict):
        counts = drc_data["counts"]
        errs = int(counts.get("errors", 0))
        warns = int(counts.get("warnings", 0))
        unconn = int(counts.get("unconnected_items", 0))
        status_cls = "badge-ok" if (errs == 0 and unconn == 0) else "badge-err"
        status_lbl = "Conforme" if (errs == 0 and unconn == 0) else "Actions requises"
        drc_html = (
            "<section><h2>Contrôle DRC PCB</h2>"
            f'<ul class="summary-list">'
            f'<li>Statut : <span class="badge {status_cls}">{status_lbl}</span></li>'
            f"<li><strong>Erreurs DRC</strong> : <code>{errs}</code> · "
            f"<strong>Warnings</strong> : <code>{warns}</code> · "
            f"<strong>Ratsnest (non connectés)</strong> : <code>{unconn}</code></li>"
            "</ul></section>"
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
                f"<td><code>{est['board_qty']}</code></td>"
                f"<td><code>~${est['bom_parts_usd']:.2f}</code></td>"
                f"<td><code>${est['extended_fee_usd']:.2f}</code> ({est['extended_parts_count']})</td>"
                f"<td><code>~${est['pcb_fab_usd']:.2f}</code></td>"
                f"<td><code>~${setup_asm:.2f}</code></td>"
                f"<td><code>~${low_est:.0f} - ${high_est:.0f}</code></td>"
                f"<td><code>~${est['per_board_usd']:.2f}</code></td>"
                "</tr>"
            )
        pcb_line = ""
        ps = sourcing_data.get("pcb_specs")
        if isinstance(ps, dict):
            pcb_line = (
                f'<ul class="summary-list"><li><strong>PCB détecté</strong> : '
                f'<code>{ps.get("width_mm", 0)} x {ps.get("height_mm", 0)} mm</code> · '
                f'<code>{ps.get("copper_layers", 2)}</code> couches · '
                f'<code>{ps.get("smd_top_count", 0)}</code> SMD Top / '
                f'<code>{ps.get("smd_bottom_count", 0)}</code> SMD Bottom · '
                f'<code>{ps.get("tht_count", 0)}</code> THT</li>'
                f'<li><em>Ordre de grandeur indicatif en USD (MOQ inclus ; hors frais de port, taxes, gâche bobine et assemblage THT).</em></li></ul>'
            )
        cost_html = (
            "<section><h2>Ordre de grandeur des coûts JLCPCB (indicatif, USD)</h2>"
            f"{pcb_line}"
            '<div class="table-wrap"><table><thead><tr>'
            "<th>Qté cartes</th><th>Composants BOM (est.)</th><th>Frais Extended</th>"
            "<th>PCB nu (est.)</th><th>Setup + Assemblage SMD (est.)</th><th>Fourchette lot (est.)</th><th>Ordre de grandeur / carte</th>"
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
        return f'<span class="{cls}">{cell_html}</span>'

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
            return None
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
            f"<strong>Fournisseurs actifs</strong> : <code>{html.escape(', '.join(provider_display.get(p, p) for p in providers) or 'Aucun')}</code>",
            (
                f"<strong>Lignes BOM actives</strong> : <code>{int(summary.get('active_bom_lines', 0))}</code> "
                f"(<code>{int(summary.get('basic_count', 0))}</code> Basic · "
                f"<code>{int(summary.get('extended_count', 0))}</code> Extended · "
                f"<code>{int(summary.get('no_lcsc_count', 0))}</code> sans LCSC"
                + (
                    f" · <code>{int(summary.get('unreferenced_count', 0))}</code> sans référence d'achat"
                    if summary.get("unreferenced_count")
                    else ""
                )
                + ")"
            ),
            (
                f"<strong>Disponibilité JLCPCB/LCSC</strong> : <code>{int(summary.get('ok_lines', 0))}</code> en stock · "
                f"<code>{int(summary.get('low_stock_count', 0))}</code> stock faible · "
                f"<code>{int(summary.get('oos_count', 0))}</code> en rupture"
                + (
                    f" · <code>{int(summary.get('api_error_count', 0))}</code> API indisponible"
                    if summary.get("api_error_count")
                    else ""
                )
            ),
        ]

        j_headers = ["Réfs", "Qté", "Valeur", "MPN", "LCSC", "Type", "Stock LCSC", "PU (x5)"]
        for p in extra_providers:
            j_headers.append(provider_display.get(p, p))
        j_headers.append("Statut")

        j_rows = []
        for ln in lines:
            quotes = ln.get("quotes") or {}
            jlc_q = quotes.get("jlcpcb")
            code = ln.get("lcsc") or ""
            qty = int(ln.get("qty", 0))
            if code:
                lcsc_url = (jlc_q or {}).get("url") or f"https://www.lcsc.com/product-detail/{code}.html"
                lcsc_cell = f'<a href="{html.escape(lcsc_url)}" target="_blank" rel="noopener">{html.escape(code)}</a>'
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
                f"<code>{html.escape(str(ln.get('refs_str', '')))}</code>",
                str(qty),
                f"<code>{html.escape(str(ln.get('value', '')))}</code>",
                f"<code>{html.escape(str(ln.get('mpn', '')))}</code>" if ln.get("mpn") else "—",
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
        return j_bullets, j_headers, j_rows

    if isinstance(sourcing_data, dict):
        from_json = _build_stock_table_from_json(sourcing_data)
        if from_json is not None:
            bullets, headers, rows = from_json

    stock_html = ""
    if headers and rows:
        bullet_html = "".join(f"<li>{b}</li>" for b in bullets)
        th_html = "".join(f"<th>{h}</th>" for h in headers)
        tr_parts = []
        for r in rows:
            tds = []
            for idx, c in enumerate(r):
                if idx == len(r) - 1:
                    tds.append(f"<td>{format_status_cell(c)}</td>")
                else:
                    tds.append(f"<td>{c}</td>")
            tr_parts.append("<tr>" + "".join(tds) + "</tr>")
        tr_html = "".join(tr_parts)
        stock_html = (
            f"<section><h2>Statut BOM &amp; Stock Multi-Fournisseurs</h2>"
            f'<ul class="summary-list">{bullet_html}</ul>'
            f'<div class="table-wrap"><table><thead><tr>{th_html}</tr></thead>'
            f"<tbody>{tr_html}</tbody></table></div></section>"
        )

    meta_parts = []
    if repo_url:
        meta_parts.append(f'<a href="{html.escape(repo_url)}" target="_blank" rel="noopener">{html.escape(repo)}</a>')
    if short_sha:
        commit_link = f"{repo_url}/commit/{sha}" if repo_url else "#"
        meta_parts.append(f'Commit <a href="{html.escape(commit_link)}" target="_blank" rel="noopener"><code>{html.escape(short_sha)}</code></a>')
    meta_parts.append(f"Généré le {built_at} via <a href=\"https://github.com/axpaul/KiLaunch\" target=\"_blank\" rel=\"noopener\">KiLaunch</a>")
    meta_html = " · ".join(meta_parts)

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{html.escape(project_name)} — Livrables matériels (KiLaunch)</title>
  <style>
    :root {{
      --bg: #0d1117;
      --surface: #161b22;
      --border: #30363d;
      --text: #e6edf3;
      --muted: #8b949e;
      --accent: #2f81f7;
      --accent-hover: #58a6ff;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
      line-height: 1.55;
    }}
    main {{
      max-width: 1120px;
      margin: 0 auto;
      padding: 2rem 1.25rem 4rem;
    }}
    header {{
      border-bottom: 1px solid var(--border);
      padding-bottom: 1.5rem;
      margin-bottom: 2rem;
    }}
    h1 {{ margin: 0 0 0.4rem; font-size: 2rem; }}
    h2 {{ margin: 2rem 0 1rem; font-size: 1.25rem; border-bottom: 1px solid var(--border); padding-bottom: 0.4rem; }}
    .meta {{ color: var(--muted); font-size: 0.9rem; margin-bottom: 1.25rem; }}
    a {{ color: var(--accent-hover); text-decoration: none; }}
    a:hover {{ text-decoration: underline; }}
    .actions {{ display: flex; flex-wrap: wrap; gap: 0.75rem; }}
    .btn {{
      display: inline-block;
      padding: 0.6rem 1.05rem;
      border-radius: 8px;
      border: 1px solid var(--border);
      background: var(--surface);
      color: var(--text);
      font-weight: 600;
      font-size: 0.95rem;
    }}
    .btn:hover {{ border-color: var(--accent-hover); text-decoration: none; }}
    .btn-primary {{ background: var(--accent); border-color: var(--accent); color: #fff; }}
    .btn-primary:hover {{ background: var(--accent-hover); border-color: var(--accent-hover); }}
    .renders {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(300px, 1fr));
      gap: 1rem;
    }}
    .render-card {{
      margin: 0;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
      overflow: hidden;
    }}
    .render-card img {{ width: 100%; height: auto; display: block; background: #fff; }}
    .render-card figcaption {{ padding: 0.6rem 0.9rem; color: var(--muted); font-size: 0.9rem; }}
    .file-list, .summary-list {{ padding-left: 1.25rem; }}
    .file-list li {{ margin: 0.45rem 0; }}
    code {{
      background: rgba(110,118,129,0.2);
      padding: 0.15rem 0.35rem;
      border-radius: 5px;
      font-size: 0.85em;
    }}
    .table-wrap {{
      overflow-x: auto;
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 10px;
    }}
    table {{ width: 100%; border-collapse: collapse; font-size: 0.88rem; }}
    th, td {{ padding: 0.55rem 0.75rem; border-bottom: 1px solid var(--border); text-align: left; white-space: nowrap; }}
    th {{ background: rgba(255,255,255,0.03); font-weight: 600; }}
    tr:last-child td {{ border-bottom: none; }}
    .badge {{
      display: inline-block;
      padding: 0.15rem 0.55rem;
      border-radius: 999px;
      font-size: 0.8rem;
      font-weight: 600;
      border: 1px solid transparent;
    }}
    .badge-ok {{ color: #3fb950; background: rgba(63,185,80,0.12); border-color: rgba(63,185,80,0.35); }}
    .badge-warn {{ color: #d29922; background: rgba(210,153,34,0.12); border-color: rgba(210,153,34,0.35); }}
    .badge-err {{ color: #f85149; background: rgba(248,81,73,0.14); border-color: rgba(248,81,73,0.4); }}
    .badge-muted {{ color: var(--muted); background: rgba(139,148,158,0.12); border-color: rgba(139,148,158,0.3); }}
  </style>
</head>
<body>
  <main>
    <header>
      <h1>{html.escape(project_name)}</h1>
      <div class="meta">{meta_html}</div>
      <div class="actions">{buttons_html}</div>
    </header>
    {renders_html}
    {drc_html}
    {downloads_html}
    {ai_html}
    {cost_html}
    {stock_html}
  </main>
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
    open(os.path.join(args.output_dir, ".nojekyll"), "w").close()
    print(f"Built GitHub Pages portal in {args.output_dir}/index.html")


if __name__ == "__main__":
    main()
