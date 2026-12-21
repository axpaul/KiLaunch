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


VIEWER_3D_IMPORTMAP = r"""  <script type="importmap">
  {
    "imports": {
      "three": "https://cdn.jsdelivr.net/npm/three@0.170.0/build/three.module.js",
      "three/addons/": "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/"
    }
  }
  </script>"""

VIEWER_3D_SCRIPT = r"""  <script type="module">
    (function () {
      var card = document.getElementById('viewer-3d-card');
      if (!card) return;

      var stage = document.getElementById('viewer-3d-stage');
      var idleOverlay = card.querySelector('[data-viewer-idle]');
      var loadingOverlay = card.querySelector('[data-viewer-loading]');
      var errorOverlay = card.querySelector('[data-viewer-error]');
      var progressText = card.querySelector('[data-viewer-progress-text]');
      var progressBar = card.querySelector('[data-viewer-progress-bar]');
      var errorText = card.querySelector('[data-viewer-error-text]');
      var loadBtn = card.querySelector('[data-viewer-load]');
      var presetBtns = Array.prototype.slice.call(card.querySelectorAll('[data-view-preset]'));
      var resetBtn = card.querySelector('[data-view-action="reset"]');
      var fsBtn = card.querySelector('[data-view-action="fullscreen"]');
      var closeBtn = card.querySelector('[data-view-action="close"]');
      var glbUrl = card.dataset.glbUrl || '';
      var texTopUrl = card.dataset.texTopUrl || '';
      var texBottomUrl = card.dataset.texBottomUrl || '';

      if (fsBtn && !card.requestFullscreen) {
        fsBtn.hidden = true;
      }

      var reducedMotionQuery = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
      var lightQuery = window.matchMedia ? window.matchMedia('(prefers-color-scheme: light)') : null;

      var loadPromise = null;
      var isReady = false;
      var isVisible = true;
      var isClosed = false;
      var rafId = 0;
      var pendingFrames = 0;
      var tween = null;
      var viewer = null;
      var resizeObserver = null;
      var lastW = 0;
      var lastH = 0;
      var currentPreset = 'iso';

      function getBgColor() {
        return lightQuery && lightQuery.matches ? 0xf4f4f5 : 0x19191b;
      }

      function showState(state) {
        card.dataset.viewerState = state;
        if (idleOverlay) idleOverlay.hidden = state !== 'idle';
        if (stage) stage.hidden = state === 'idle';
        if (loadingOverlay) loadingOverlay.hidden = state !== 'loading';
        if (errorOverlay) errorOverlay.hidden = state !== 'error';
        if (viewer && viewer.renderer) {
          viewer.renderer.domElement.hidden = state !== 'ready';
        }
      }

      function updatePresetButtons(preset) {
        currentPreset = preset;
        presetBtns.forEach(function (b) {
          b.setAttribute('aria-pressed', b.dataset.viewPreset === preset ? 'true' : 'false');
        });
      }

      function setSize() {
        if (!viewer || !stage || !isReady || isClosed || !isVisible || stage.hidden || card.dataset.viewerState !== 'ready') {
          return;
        }
        var w = stage.clientWidth;
        var h = stage.clientHeight;
        if (w <= 0 || h <= 0 || (w === lastW && h === lastH)) return;
        lastW = w;
        lastH = h;
        viewer.camera.aspect = w / h;
        viewer.camera.updateProjectionMatrix();
        viewer.renderer.setSize(w, h, false);
        requestRender(2);
      }

      function getPresetPosition(preset) {
        if (!viewer) return null;
        var d = viewer.fitDist;
        var THREE = viewer.THREE;
        if (preset === 'top') return new THREE.Vector3(0, 1.12 * d, 0.001 * d);
        if (preset === 'bottom') return new THREE.Vector3(0, -1.12 * d, 0.001 * d);
        return new THREE.Vector3(0.62 * d, 0.72 * d, 0.72 * d);
      }

      function setView(preset, instant) {
        if (!viewer) return;
        updatePresetButtons(preset);
        var targetPos = getPresetPosition(preset);
        var targetCenter = new viewer.THREE.Vector3(0, 0, 0);
        if (!targetPos) return;
        var snap = instant || (reducedMotionQuery && reducedMotionQuery.matches);
        if (snap) {
          tween = null;
          viewer.camera.position.copy(targetPos);
          viewer.controls.target.copy(targetCenter);
          viewer.controls.update();
          requestRender(2);
          return;
        }
        tween = {
          startTime: performance.now(),
          duration: 280,
          fromPos: viewer.camera.position.clone(),
          toPos: targetPos,
          fromTarget: viewer.controls.target.clone(),
          toTarget: targetCenter
        };
        requestRender(2);
      }

      function tick(now) {
        rafId = 0;
        if (!viewer || !isReady || !isVisible || isClosed || document.hidden) return;
        if (tween) {
          var t = Math.min(1, (now - tween.startTime) / tween.duration);
          var ease = 1 - Math.pow(1 - t, 3);
          viewer.camera.position.lerpVectors(tween.fromPos, tween.toPos, ease);
          viewer.controls.target.lerpVectors(tween.fromTarget, tween.toTarget, ease);
          if (t >= 1) tween = null;
        }
        var moved = viewer.controls.update();
        viewer.renderer.render(viewer.scene, viewer.camera);
        if (pendingFrames > 0) pendingFrames -= 1;
        if (tween !== null || moved || pendingFrames > 0) {
          rafId = window.requestAnimationFrame(tick);
        }
      }

      function requestRender(extraFrames) {
        if (typeof extraFrames === 'number' && extraFrames > pendingFrames) {
          pendingFrames = extraFrames;
        }
        if (!isReady || !isVisible || isClosed || document.hidden || rafId) return;
        rafId = window.requestAnimationFrame(tick);
      }

      function stopLoop() {
        if (rafId) {
          window.cancelAnimationFrame(rafId);
          rafId = 0;
        }
      }

      function closeViewer() {
        isClosed = true;
        isVisible = false;
        tween = null;
        pendingFrames = 0;
        lastW = 0;
        lastH = 0;
        if (resizeObserver && stage) {
          resizeObserver.unobserve(stage);
        }
        stopLoop();
        if (document.fullscreenElement === card && document.exitFullscreen) {
          document.exitFullscreen().catch(function () {});
        }
        showState('idle');
        if (loadBtn) {
          loadBtn.textContent = isReady ? 'Rouvrir la vue 3D' : 'Charger la vue 3D';
        }
      }

      function loadTextureOptional(THREE, loader, url, maxAnisotropy) {
        if (!url) return Promise.resolve(null);
        return new Promise(function (resolve) {
          loader.load(
            url,
            function (tex) {
              tex.colorSpace = THREE.SRGBColorSpace;
              tex.anisotropy = Math.min(8, maxAnisotropy || 1);
              tex.minFilter = THREE.LinearMipmapLinearFilter;
              tex.magFilter = THREE.LinearFilter;
              resolve(tex);
            },
            undefined,
            function () {
              resolve(null);
            }
          );
        });
      }

      function normalizeForMerge(THREE, geom, worldMatrix, keepColor) {
        var g = geom.index ? geom.toNonIndexed() : geom.clone();
        g.applyMatrix4(worldMatrix);
        if (!g.getAttribute('normal')) {
          g.computeVertexNormals();
        }
        var attrNames = Object.keys(g.attributes);
        for (var i = 0; i < attrNames.length; i++) {
          var name = attrNames[i];
          if (name === 'position' || name === 'normal') continue;
          if (name === 'color' && keepColor) continue;
          g.deleteAttribute(name);
        }
        if (keepColor && !g.getAttribute('color')) {
          var count = g.getAttribute('position').count;
          var white = new Float32Array(count * 3);
          white.fill(1);
          g.setAttribute('color', new THREE.BufferAttribute(white, 3));
        }
        return g;
      }

      function applyBoardTextures(THREE, mergeGeometries, root, texTop, texBottom) {
        if (!texTop && !texBottom) return [];
        var protectedMeshes = [];
        try {
          var pcbMeshes = [];
          root.traverse(function (obj) {
            if (!obj.isMesh || !obj.geometry) return;
            var parentName = (obj.parent && obj.parent.name) || '';
            if (/_PCB(_\d+)?$/i.test(obj.name || '') || /_PCB$/i.test(parentName)) {
              pcbMeshes.push(obj);
            }
          });
          if (pcbMeshes.length === 0) return [];

          root.updateMatrixWorld(true);
          var boardBox = new THREE.Box3();
          pcbMeshes.forEach(function (m) {
            boardBox.expandByObject(m);
          });
          var spanX = boardBox.max.x - boardBox.min.x;
          var spanZ = boardBox.max.z - boardBox.min.z;
          if (!(spanX > 1e-6 && spanZ > 1e-6)) return [];

          var topPos = [];
          var topNorm = [];
          var topUv = [];
          var botPos = [];
          var botNorm = [];
          var botUv = [];
          var edgeGeoms = [];
          var edgeMat = pcbMeshes[0].material;

          var a = new THREE.Vector3();
          var b = new THREE.Vector3();
          var c = new THREE.Vector3();
          var ab = new THREE.Vector3();
          var ac = new THREE.Vector3();
          var fn = new THREE.Vector3();

          pcbMeshes.forEach(function (m) {
            var g = m.geometry.index ? m.geometry.toNonIndexed() : m.geometry.clone();
            g.applyMatrix4(m.matrixWorld);
            if (!g.getAttribute('normal')) g.computeVertexNormals();
            var pos = g.getAttribute('position');
            var norm = g.getAttribute('normal');
            var ePos = [];
            var eNorm = [];
            var triCount = Math.floor(pos.count / 3);
            for (var t = 0; t < triCount; t++) {
              var i0 = t * 3;
              var i1 = i0 + 1;
              var i2 = i0 + 2;
              a.fromBufferAttribute(pos, i0);
              b.fromBufferAttribute(pos, i1);
              c.fromBufferAttribute(pos, i2);
              ab.subVectors(b, a);
              ac.subVectors(c, a);
              fn.crossVectors(ab, ac).normalize();

              if (fn.y > 0.7 && texTop) {
                topPos.push(a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z);
                topNorm.push(
                  norm.getX(i0), norm.getY(i0), norm.getZ(i0),
                  norm.getX(i1), norm.getY(i1), norm.getZ(i1),
                  norm.getX(i2), norm.getY(i2), norm.getZ(i2)
                );
                topUv.push(
                  (a.x - boardBox.min.x) / spanX, (boardBox.max.z - a.z) / spanZ,
                  (b.x - boardBox.min.x) / spanX, (boardBox.max.z - b.z) / spanZ,
                  (c.x - boardBox.min.x) / spanX, (boardBox.max.z - c.z) / spanZ
                );
              } else if (fn.y < -0.7 && texBottom) {
                botPos.push(a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z);
                botNorm.push(
                  norm.getX(i0), norm.getY(i0), norm.getZ(i0),
                  norm.getX(i1), norm.getY(i1), norm.getZ(i1),
                  norm.getX(i2), norm.getY(i2), norm.getZ(i2)
                );
                botUv.push(
                  (boardBox.max.x - a.x) / spanX, (boardBox.max.z - a.z) / spanZ,
                  (boardBox.max.x - b.x) / spanX, (boardBox.max.z - b.z) / spanZ,
                  (boardBox.max.x - c.x) / spanX, (boardBox.max.z - c.z) / spanZ
                );
              } else {
                ePos.push(a.x, a.y, a.z, b.x, b.y, b.z, c.x, c.y, c.z);
                eNorm.push(
                  norm.getX(i0), norm.getY(i0), norm.getZ(i0),
                  norm.getX(i1), norm.getY(i1), norm.getZ(i1),
                  norm.getX(i2), norm.getY(i2), norm.getZ(i2)
                );
              }
            }
            if (ePos.length > 0) {
              var eg = new THREE.BufferGeometry();
              eg.setAttribute('position', new THREE.Float32BufferAttribute(ePos, 3));
              eg.setAttribute('normal', new THREE.Float32BufferAttribute(eNorm, 3));
              edgeGeoms.push(eg);
            }
            g.dispose();
          });

          if (topPos.length === 0 && botPos.length === 0) {
            edgeGeoms.forEach(function (eg) { eg.dispose(); });
            return [];
          }

          pcbMeshes.forEach(function (m) {
            if (m.parent) m.parent.remove(m);
            m.geometry.dispose();
          });

          if (topPos.length > 0 && texTop) {
            var tg = new THREE.BufferGeometry();
            tg.setAttribute('position', new THREE.Float32BufferAttribute(topPos, 3));
            tg.setAttribute('normal', new THREE.Float32BufferAttribute(topNorm, 3));
            tg.setAttribute('uv', new THREE.Float32BufferAttribute(topUv, 2));
            var tm = new THREE.Mesh(
              tg,
              new THREE.MeshStandardMaterial({ map: texTop, roughness: 0.42, metalness: 0.08 })
            );
            root.add(tm);
            protectedMeshes.push(tm);
          }
          if (botPos.length > 0 && texBottom) {
            var bg = new THREE.BufferGeometry();
            bg.setAttribute('position', new THREE.Float32BufferAttribute(botPos, 3));
            bg.setAttribute('normal', new THREE.Float32BufferAttribute(botNorm, 3));
            bg.setAttribute('uv', new THREE.Float32BufferAttribute(botUv, 2));
            var bm = new THREE.Mesh(
              bg,
              new THREE.MeshStandardMaterial({ map: texBottom, roughness: 0.42, metalness: 0.08 })
            );
            root.add(bm);
            protectedMeshes.push(bm);
          }
          if (edgeGeoms.length > 0) {
            var mergedEdge = edgeGeoms.length > 1 ? mergeGeometries(edgeGeoms, false) : edgeGeoms[0];
            if (mergedEdge) {
              if (edgeGeoms.length > 1) {
                edgeGeoms.forEach(function (eg) { eg.dispose(); });
              }
              root.add(new THREE.Mesh(mergedEdge, edgeMat));
            }
          }
        } catch (_) {
          return [];
        }
        return protectedMeshes;
      }

      function mergeStaticMeshes(THREE, mergeGeometries, root, protectedMeshes) {
        try {
          var protectedSet = new Set(protectedMeshes || []);
          var buckets = new Map();
          var toRemove = [];
          root.updateMatrixWorld(true);

          root.traverse(function (obj) {
            if (!obj.isMesh || !obj.geometry || !obj.material) return;
            if (protectedSet.has(obj)) return;
            if (Array.isArray(obj.material)) return;
            var mat = obj.material;
            var hasColor = Boolean(obj.geometry.getAttribute('color'));
            var key = mat.uuid + '|' + (hasColor ? '1' : '0');
            if (!buckets.has(key)) {
              buckets.set(key, { mat: mat, hasColor: hasColor, items: [] });
            }
            buckets.get(key).items.push(obj);
            toRemove.push(obj);
          });

          if (toRemove.length < 2) return;

          var mergedGroup = new THREE.Group();
          var ok = true;
          buckets.forEach(function (bucket) {
            if (!ok) return;
            var geoms = bucket.items.map(function (m) {
              return normalizeForMerge(THREE, m.geometry, m.matrixWorld, bucket.hasColor);
            });
            var merged = geoms.length > 1 ? mergeGeometries(geoms, false) : geoms[0];
            if (!merged) {
              geoms.forEach(function (g) { g.dispose(); });
              ok = false;
              return;
            }
            if (geoms.length > 1) {
              geoms.forEach(function (g) { g.dispose(); });
            }
            mergedGroup.add(new THREE.Mesh(merged, bucket.mat));
          });

          if (!ok) {
            mergedGroup.traverse(function (o) {
              if (o.isMesh && o.geometry) o.geometry.dispose();
            });
            return;
          }

          toRemove.forEach(function (m) {
            if (m.parent) m.parent.remove(m);
            m.geometry.dispose();
          });
          while (mergedGroup.children.length > 0) {
            root.add(mergedGroup.children[0]);
          }
        } catch (_) {
          // Keep original meshes on any unexpected geometry layout.
        }
      }

      function ensureLoaded() {
        isClosed = false;
        isVisible = true;
        if (isReady && viewer) {
          showState('ready');
          lastW = 0;
          lastH = 0;
          if (resizeObserver && stage) {
            resizeObserver.observe(stage);
          }
          setSize();
          requestRender(2);
          return Promise.resolve();
        }
        if (loadPromise) {
          showState('loading');
          return loadPromise;
        }
        if (!glbUrl) {
          showState('error');
          if (errorText) errorText.textContent = 'Fichier GLB introuvable pour cette carte';
          return Promise.resolve();
        }
        showState('loading');
        if (progressText) progressText.textContent = 'Chargement du moteur 3D…';
        if (progressBar) progressBar.style.width = '5%';

        loadPromise = Promise.all([
          import('three'),
          import('three/addons/controls/OrbitControls.js'),
          import('three/addons/loaders/GLTFLoader.js'),
          import('three/addons/environments/RoomEnvironment.js'),
          import('three/addons/utils/BufferGeometryUtils.js')
        ]).then(function (mods) {
          var THREE = mods[0];
          var OrbitControls = mods[1].OrbitControls;
          var GLTFLoader = mods[2].GLTFLoader;
          var RoomEnvironment = mods[3].RoomEnvironment;
          var mergeGeometries = mods[4].mergeGeometries;

          var renderer = new THREE.WebGLRenderer({
            antialias: true,
            alpha: false,
            powerPreference: 'high-performance'
          });
          renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
          renderer.outputColorSpace = THREE.SRGBColorSpace;
          renderer.toneMapping = THREE.ACESFilmicToneMapping;
          renderer.toneMappingExposure = 1.08;
          renderer.domElement.setAttribute('aria-label', 'Modèle 3D interactif du PCB');
          renderer.domElement.hidden = true;
          stage.appendChild(renderer.domElement);

          var scene = new THREE.Scene();
          scene.background = new THREE.Color(getBgColor());

          var pmrem = new THREE.PMREMGenerator(renderer);
          var envTarget = pmrem.fromScene(new RoomEnvironment(), 0.04);
          scene.environment = envTarget.texture;
          pmrem.dispose();

          scene.add(new THREE.HemisphereLight(0xffffff, 0xb8c0cc, 0.75));
          var topKey = new THREE.DirectionalLight(0xffffff, 1.15);
          topKey.position.set(1.5, 2.5, 1.8);
          scene.add(topKey);
          var botFill = new THREE.DirectionalLight(0xeef4ff, 0.85);
          botFill.position.set(-1.5, -2.2, -1.5);
          scene.add(botFill);

          var width = Math.max(stage.clientWidth, 1);
          var height = Math.max(stage.clientHeight, 1);
          var camera = new THREE.PerspectiveCamera(35, width / height, 0.001, 1000);
          var controls = new OrbitControls(camera, renderer.domElement);
          controls.enableDamping = true;
          controls.dampingFactor = 0.08;
          controls.screenSpacePanning = true;
          controls.addEventListener('start', function () {
            tween = null;
          });
          controls.addEventListener('change', function () {
            requestRender(2);
          });

          renderer.setSize(width, height, false);

          if (lightQuery) {
            var onThemeChange = function () {
              scene.background.setHex(getBgColor());
              requestRender(2);
            };
            if (lightQuery.addEventListener) lightQuery.addEventListener('change', onThemeChange);
            else if (lightQuery.addListener) lightQuery.addListener(onThemeChange);
          }

          var texLoader = new THREE.TextureLoader();
          var maxAniso = renderer.capabilities.getMaxAnisotropy ? renderer.capabilities.getMaxAnisotropy() : 1;
          var texPromise = Promise.all([
            loadTextureOptional(THREE, texLoader, texTopUrl, maxAniso),
            loadTextureOptional(THREE, texLoader, texBottomUrl, maxAniso)
          ]);

          return new Promise(function (resolve, reject) {
            var loader = new GLTFLoader();
            loader.load(
              glbUrl,
              function (gltf) {
                texPromise.then(function (textures) {
                  var model = gltf.scene;
                  var root = new THREE.Group();
                  root.add(model);

                  var initialBox = new THREE.Box3().setFromObject(model);
                  var initialSize = initialBox.getSize(new THREE.Vector3());
                  if (initialSize.z < initialSize.x * 0.5 && initialSize.z < initialSize.y * 0.5) {
                    model.rotation.x = -Math.PI / 2;
                  }

                  root.updateMatrixWorld(true);
                  var box = new THREE.Box3().setFromObject(root);
                  var center = box.getCenter(new THREE.Vector3());
                  var size = box.getSize(new THREE.Vector3());
                  model.position.sub(center);

                  var protectedMeshes = applyBoardTextures(
                    THREE,
                    mergeGeometries,
                    root,
                    textures[0],
                    textures[1]
                  );
                  mergeStaticMeshes(THREE, mergeGeometries, root, protectedMeshes);

                  scene.add(root);

                  var sphere = new THREE.Box3().setFromObject(root).getBoundingSphere(new THREE.Sphere());
                  var radius = Math.max(sphere.radius, 1e-4);
                  var maxDim = Math.max(size.x, size.y, size.z, 1e-4);

                  camera.near = Math.max(maxDim * 0.01, 1e-4);
                  camera.far = maxDim * 40;
                  camera.updateProjectionMatrix();

                  var halfFovRad = THREE.MathUtils.degToRad(camera.fov) / 2;
                  var fitDist = (radius / Math.sin(halfFovRad)) * 1.18;

                  controls.minDistance = maxDim * 0.15;
                  controls.maxDistance = maxDim * 8;

                  viewer = {
                    THREE: THREE,
                    renderer: renderer,
                    scene: scene,
                    camera: camera,
                    controls: controls,
                    fitDist: fitDist
                  };
                  isReady = true;
                  if (typeof ResizeObserver !== 'undefined') {
                    resizeObserver = new ResizeObserver(function () {
                      setSize();
                    });
                    if (!isClosed) {
                      resizeObserver.observe(stage);
                    }
                  } else {
                    window.addEventListener('resize', setSize);
                  }
                  if (isClosed) {
                    showState('idle');
                    if (loadBtn) loadBtn.textContent = 'Rouvrir la vue 3D';
                  } else {
                    showState('ready');
                    lastW = 0;
                    lastH = 0;
                    setSize();
                    setView('iso', true);
                    requestRender(3);
                  }
                  resolve();
                });
              },
              function (ev) {
                if (ev && ev.lengthComputable && ev.total > 0) {
                  var pct = Math.min(100, Math.round((ev.loaded / ev.total) * 100));
                  if (progressText) progressText.textContent = 'Chargement du modèle 3D… ' + pct + ' %';
                  if (progressBar) progressBar.style.width = pct + '%';
                }
              },
              function (err) {
                reject(err);
              }
            );
          });
        }).catch(function () {
          if (!isClosed) {
            showState('error');
            if (errorText) {
              errorText.textContent = 'Impossible de charger la vue 3D interactive (réseau, WebGL ou fichier GLB indisponible)';
            }
          }
          loadPromise = null;
        });

        return loadPromise;
      }

      if (loadBtn) {
        loadBtn.addEventListener('click', function () {
          ensureLoaded();
        });
      }

      if (closeBtn) {
        closeBtn.addEventListener('click', function () {
          closeViewer();
        });
      }

      card.addEventListener('keydown', function (ev) {
        if (ev.key === 'Escape' && document.fullscreenElement !== card && card.dataset.viewerState !== 'idle') {
          closeViewer();
        }
      });

      presetBtns.forEach(function (btn) {
        btn.addEventListener('click', function () {
          if (!isReady) return;
          setView(btn.dataset.viewPreset || 'iso', false);
        });
      });

      if (resetBtn) {
        resetBtn.addEventListener('click', function () {
          if (!isReady) return;
          setView('iso', false);
        });
      }

      if (fsBtn) {
        fsBtn.addEventListener('click', function () {
          if (!document.fullscreenElement) {
            if (card.requestFullscreen) {
              card.requestFullscreen().catch(function () {});
            }
          } else if (document.exitFullscreen) {
            document.exitFullscreen().catch(function () {});
          }
        });
        document.addEventListener('fullscreenchange', function () {
          var isFs = document.fullscreenElement === card;
          fsBtn.textContent = isFs ? 'Quitter' : 'Plein écran';
          setSize();
        });
      }

      window.addEventListener('kilaunch:tabchange', function (ev) {
        var key = (ev && ev.detail && ev.detail.tab) || 'all';
        if (key === 'rendus') {
          ensureLoaded();
        } else if (key === 'all') {
          if (isReady && !isClosed) {
            isVisible = true;
            setSize();
            requestRender(2);
          }
        } else {
          isVisible = false;
          stopLoop();
        }
      });

      document.addEventListener('visibilitychange', function () {
        if (document.hidden) stopLoop();
        else if (isReady && isVisible && !isClosed) requestRender(2);
      });

      if (window.__kilaunchActiveTab === 'rendus' || window.location.hash === '#rendus') {
        ensureLoaded();
      }
    })();
  </script>"""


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
    glb_3d = find_by_suffix(site_dir, "3D", ".glb")
    tex_top = find_by_suffix(site_dir, "3D", "-top-tex.png")
    tex_bot = find_by_suffix(site_dir, "3D", "-bottom-tex.png")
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

    def action_btn(href, label, primary=False, new_tab=False, download=False):
        if not href:
            return ""
        cls = "btn btn-primary" if primary else "btn"
        if new_tab:
            attrs = ' target="_blank" rel="noopener"'
        elif download:
            attrs = " download"
        else:
            attrs = ""
        return f'<a class="{cls}" href="{html.escape(href)}"{attrs}>{html.escape(label)}</a>'

    buttons_html = "\n".join(
        b
        for b in [
            action_btn(ibom, "Ouvrir l'iBoM", primary=True, new_tab=True),
            action_btn(sch_pdf, "Schéma PDF", new_tab=True),
            action_btn(gerbers_zip, "Gerbers JLCPCB", download=True),
            action_btn(step_3d, "Modèle 3D STEP", download=True),
            action_btn(
                ai_zip or ai_overview,
                "Pack revue IA",
                new_tab=not bool(ai_zip),
                download=bool(ai_zip),
            ),
        ]
        if b
    )

    renders_html = ""
    if top_png or bot_png or glb_3d:
        viewer_card_html = ""
        if glb_3d:
            escaped_glb = html.escape(glb_3d)
            escaped_step = html.escape(step_3d) if step_3d else ""
            escaped_tex_top = html.escape(tex_top) if tex_top else ""
            escaped_tex_bot = html.escape(tex_bot) if tex_bot else ""
            step_fallback_html = (
                f'<a class="btn" href="{escaped_step}" download>Télécharger le modèle STEP</a>'
                if step_3d
                else ""
            )
            viewer_card_html = (
                f'<div class="viewer-card" id="viewer-3d-card" data-viewer-state="idle" '
                f'data-glb-url="{escaped_glb}" data-step-url="{escaped_step}" '
                f'data-tex-top-url="{escaped_tex_top}" data-tex-bottom-url="{escaped_tex_bot}">'
                '<div class="viewer-idle" data-viewer-idle>'
                '<div class="viewer-idle-row">'
                "<div>"
                '<div class="viewer-idle-title">Modèle 3D interactif disponible (Three.js)</div>'
                '<div class="hint">Chargement automatique dans l\'onglet Rendus 3D, ou cliquez pour l\'activer ici</div>'
                "</div>"
                '<button type="button" class="btn btn-primary" data-viewer-load>Charger la vue 3D</button>'
                "</div>"
                "</div>"
                '<div class="viewer-bar">'
                '<div class="viewer-title-group">'
                '<span class="viewer-title">Vue 3D interactive</span>'
                '<span class="viewer-hint">Glisser : pivoter · Molette : zoom · Clic droit : déplacer</span>'
                "</div>"
                '<div class="viewer-controls" role="group" aria-label="Contrôles de la vue 3D">'
                '<button type="button" class="filter-btn" data-view-preset="iso" aria-pressed="true">Iso</button>'
                '<button type="button" class="filter-btn" data-view-preset="top" aria-pressed="false">Dessus</button>'
                '<button type="button" class="filter-btn" data-view-preset="bottom" aria-pressed="false">Dessous</button>'
                '<button type="button" class="filter-btn" data-view-action="reset">Réinitialiser</button>'
                '<button type="button" class="filter-btn" data-view-action="fullscreen">Plein écran</button>'
                '<button type="button" class="filter-btn" data-view-action="close">Fermer</button>'
                "</div>"
                "</div>"
                '<div class="viewer-stage" id="viewer-3d-stage" hidden>'
                '<div class="viewer-overlay viewer-loading" data-viewer-loading hidden>'
                '<div class="viewer-status-text" aria-live="polite" data-viewer-progress-text>Chargement du modèle 3D…</div>'
                '<div class="viewer-progress"><div class="viewer-progress-bar" data-viewer-progress-bar></div></div>'
                "</div>"
                '<div class="viewer-overlay viewer-error" data-viewer-error hidden>'
                '<div class="viewer-status-text" aria-live="polite" data-viewer-error-text>Impossible de charger la vue 3D interactive</div>'
                '<div class="viewer-error-actions">'
                f'<a class="btn" href="{escaped_glb}" download>Télécharger le modèle GLB</a>'
                f"{step_fallback_html}"
                "</div>"
                "</div>"
                "</div>"
                "</div>"
            )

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
        cards_grid_html = f'<div class="renders">{"".join(cards)}</div>' if cards else ""
        renders_html = (
            '<section id="rendus" class="panel" data-tab-panel="rendus">'
            "<h2>Rendus 3D</h2>"
            f'<div class="renders-stack">{viewer_card_html}{cards_grid_html}</div>'
            "</section>"
        )

    drc_html, drc_badge_count = _render_drc_section(drc_data, site_dir)

    def _file_list_items(entries):
        items = []
        for label, path, mode in entries:
            if not path:
                continue
            attrs = ' target="_blank" rel="noopener"' if mode == "tab" else " download"
            items.append(
                f'<li><a href="{html.escape(path)}"{attrs}>{html.escape(label)}</a>'
                f'<code translate="no">{html.escape(path)}</code></li>'
            )
        return "".join(items)

    downloads = [
        ("Schéma électrique (PDF)", sch_pdf, "tab"),
        ("BOM interactive (HTML)", ibom, "tab"),
        ("BOM ingénierie (HTML)", bom_html, "tab"),
        ("BOM ingénierie (CSV)", bom_csv, "download"),
        ("Pack Gerbers et perçage JLCPCB (ZIP)", gerbers_zip, "download"),
        ("BOM assemblage JLCPCB (CSV)", jlc_bom, "download"),
        ("Pick & Place CPL JLCPCB (CSV)", jlc_cpl, "download"),
        ("Panier BOM Mouser (CSV)", mouser_csv, "download"),
        ("Panier BOM DigiKey (CSV)", digikey_csv, "download"),
        ("Modèle 3D mécanique (STEP)", step_3d, "download"),
        ("Modèle 3D Web (GLB)", glb_3d, "download"),
    ]
    dl_items = _file_list_items(downloads)
    downloads_html = (
        '<section id="livrables" class="panel" data-tab-panel="livrables">'
        "<h2>Livrables de fabrication et documentation</h2>"
        f'<ul class="file-list">{dl_items}</ul>'
        "</section>"
        if dl_items
        else ""
    )

    ai_links = [
        ("Archive complète revue IA / RAG (ZIP)", ai_zip, "download"),
        ("Dossier de synthèse (Markdown)", ai_overview, "tab"),
        ("Manifeste structuré (JSON)", ai_manifest, "tab"),
        ("Chunks RAG pré-découpés (JSONL)", ai_chunks, "tab"),
    ]
    ai_items = _file_list_items(ai_links)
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

    viewer_importmap_html = (
        f'\n  <link rel="preconnect" href="https://cdn.jsdelivr.net" crossorigin>\n{VIEWER_3D_IMPORTMAP}'
        if glb_3d
        else ""
    )
    viewer_script_html = f"\n{VIEWER_3D_SCRIPT}" if glb_3d else ""

    return f"""<!DOCTYPE html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="color-scheme" content="dark light">
  <meta name="theme-color" content="#141415" media="(prefers-color-scheme: dark)">
  <meta name="theme-color" content="#fafafa" media="(prefers-color-scheme: light)">
  <title>{html.escape(project_name)} — Livrables matériels (KiLaunch)</title>{viewer_importmap_html}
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
    .renders-stack {{
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    .viewer-card {{
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 12px;
      overflow: hidden;
      box-shadow: var(--shadow-sm);
      display: flex;
      flex-direction: column;
    }}
    .viewer-card[data-viewer-state="idle"] {{ order: 2; }}
    .viewer-card:not([data-viewer-state="idle"]) {{ order: 0; }}
    .viewer-card:fullscreen {{
      border-radius: 0;
      border: none;
      height: 100vh;
    }}
    .viewer-card:fullscreen .viewer-stage {{
      flex: 1;
      height: auto;
      min-height: 0;
    }}
    .viewer-bar {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      padding: 12px 16px;
      border-bottom: 1px solid var(--border);
      background: var(--surface);
    }}
    .viewer-card[data-viewer-state="idle"] .viewer-bar {{
      display: none;
    }}
    .viewer-title-group {{
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 8px 12px;
    }}
    .viewer-title {{
      font-size: 13px;
      font-weight: 500;
      color: var(--text);
    }}
    .viewer-hint {{
      font-size: 12px;
      color: var(--muted);
    }}
    .viewer-controls {{
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }}
    .viewer-stage {{
      position: relative;
      width: 100%;
      height: 520px;
      background: var(--raised);
      overscroll-behavior: contain;
    }}
    .viewer-stage[hidden],
    .viewer-idle[hidden],
    .viewer-card[data-viewer-state="idle"] .viewer-stage {{
      display: none;
    }}
    .viewer-stage canvas {{
      position: absolute;
      inset: 0;
      display: block;
      width: 100%;
      height: 100%;
      touch-action: none;
    }}
    .viewer-stage canvas:focus-visible {{
      outline: 2px solid var(--focus);
      outline-offset: -2px;
    }}
    .viewer-card[data-viewer-state="idle"] .viewer-stage canvas {{
      display: none;
    }}
    .viewer-overlay[hidden] {{ display: none !important; }}
    .viewer-idle-row {{
      padding: 16px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }}
    .viewer-idle-title {{
      font-size: 13px;
      font-weight: 500;
      color: var(--text);
      margin-bottom: 4px;
    }}
    .viewer-loading,
    .viewer-error {{
      position: absolute;
      inset: 0;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 12px;
      padding: 24px;
      text-align: center;
      background: var(--raised);
    }}
    .viewer-status-text {{
      font-size: 13px;
      color: var(--text-secondary);
      font-variant-numeric: tabular-nums;
    }}
    .viewer-progress {{
      width: min(260px, 80%);
      height: 3px;
      background: var(--border-strong);
      border-radius: 999px;
      overflow: hidden;
    }}
    .viewer-progress-bar {{
      height: 100%;
      width: 0%;
      background: var(--accent);
      transition: width 120ms linear;
    }}
    .viewer-error-actions {{
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      gap: 8px;
    }}
    .renders {{
      order: 1;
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
      aspect-ratio: 4 / 3;
      object-fit: contain;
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
      .viewer-stage {{ height: 380px; }}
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
        window.__kilaunchActiveTab = key;
        tabs.forEach(function (t) {{
          if (t.dataset.tab === key) t.setAttribute('aria-current', 'page');
          else t.removeAttribute('aria-current');
        }});
        panels.forEach(function (p) {{
          p.hidden = key !== 'all' && p.dataset.tabPanel !== key;
        }});
        window.dispatchEvent(new CustomEvent('kilaunch:tabchange', {{ detail: {{ tab: key }} }}));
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
  </script>{viewer_script_html}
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
