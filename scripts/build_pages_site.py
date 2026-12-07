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
    """Parse summary bullets and Markdown table from check_lcsc_stock.py output."""
    if not md_path or not os.path.isfile(md_path):
        return [], [], []
    with open(md_path, "r", encoding="utf-8") as f:
        lines = [ln.strip() for ln in f.readlines()]

    bullets = []
    headers = []
    rows = []
    for ln in lines:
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


def render_html(project_name, repo, sha, site_dir, stock_md):
    ibom = find_by_suffix(site_dir, "BOM", "-ibom.html")
    sch_pdf = find_by_suffix(site_dir, "Schematic", "-schematic.pdf")
    gerbers_zip = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-Gerbers.zip")
    jlc_bom = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-BOM.csv")
    jlc_cpl = find_by_suffix(site_dir, "JLCPCB", "-JLCPCB-CPL.csv")
    bom_html = find_by_suffix(site_dir, "BOM", "-bom.html")
    bom_csv = find_by_suffix(site_dir, "BOM", "-bom.csv")
    step_3d = find_by_suffix(site_dir, "3D", ".step")
    top_png = find_by_suffix(site_dir, "3D", "-top.png")
    bot_png = find_by_suffix(site_dir, "3D", "-bottom.png")

    bullets, headers, rows = parse_stock_markdown(stock_md)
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

    def format_status_cell(cell_html):
        plain = re.sub(r"<[^>]+>", "", cell_html).strip()
        if plain == "En stock":
            cls = "badge badge-ok"
        elif plain.startswith("RUPTURE"):
            cls = "badge badge-err"
        elif plain.startswith("Stock faible") or plain.startswith("API"):
            cls = "badge badge-warn"
        else:
            cls = "badge badge-muted"
        return f'<span class="{cls}">{cell_html}</span>'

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
            f"<section><h2>Statut BOM &amp; Stock JLCPCB / LCSC</h2>"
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
    {downloads_html}
    {stock_html}
  </main>
</body>
</html>
"""


def main():
    parser = argparse.ArgumentParser(description="Build static GitHub Pages portal from KiBot outputs.")
    parser.add_argument("--build-dir", required=True, help="Directory containing KiBot outputs")
    parser.add_argument("--stock-report", default="", help="Path to lcsc_stock_report.md")
    parser.add_argument("--output-dir", required=True, help="Target directory for static site (_site)")
    parser.add_argument("--project-name", required=True, help="KiCad project name")
    parser.add_argument("--repo", default="", help="GitHub repository (owner/repo)")
    parser.add_argument("--sha", default="", help="Git commit SHA")
    args = parser.parse_args()

    if os.path.isdir(args.output_dir):
        shutil.rmtree(args.output_dir)
    os.makedirs(args.output_dir, exist_ok=True)

    copy_tree_contents(args.build_dir, args.output_dir)
    page_html = render_html(args.project_name, args.repo, args.sha, args.output_dir, args.stock_report)

    with open(os.path.join(args.output_dir, "index.html"), "w", encoding="utf-8") as f:
        f.write(page_html)
    # Prevent GitHub Pages Jekyll from ignoring files/folders
    open(os.path.join(args.output_dir, ".nojekyll"), "w").close()
    print(f"Built GitHub Pages portal in {args.output_dir}/index.html")


if __name__ == "__main__":
    main()
