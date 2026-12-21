"""Unit tests for scripts/build_ai_context.py and scripts/build_pages_site.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_ai_context  # noqa: E402
import build_pages_site  # noqa: E402


SAMPLE_NETLIST_XML = """<?xml version="1.0" encoding="UTF-8"?>
<export version="E">
  <components>
    <comp ref="U1">
      <value>STM32G431</value>
      <footprint>Package_QFP:LQFP-48</footprint>
      <libsource lib="MCU" part="STM32G431"/>
    </comp>
    <comp ref="R1">
      <value>4.7k</value>
      <footprint>Resistor_SMD:R_0603</footprint>
      <libsource lib="Device" part="R"/>
    </comp>
  </components>
  <nets>
    <net code="1" name="+3V3">
      <node ref="U1" pin="1" pinfunction="VDD" pintype="power_in"/>
      <node ref="R1" pin="1" pintype="passive"/>
    </net>
    <net code="2" name="/I2C1_SDA">
      <node ref="U1" pin="10" pinfunction="PB7" pintype="bidirectional"/>
      <node ref="R1" pin="2" pintype="passive"/>
    </net>
    <net code="3" name="/FLOATING_SIG">
      <node ref="U1" pin="12" pinfunction="PA0" pintype="bidirectional"/>
    </net>
  </nets>
</export>
"""


class TestAiContextAndPages(unittest.TestCase):
    def test_build_ai_context_and_pages_portal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj_dir = root / "repo"
            build_dir = root / "build"
            reports_dir = build_dir / "Reports"
            ai_dir = build_dir / "AI-Review"
            site_dir = root / "_site"

            proj_dir.mkdir()
            (proj_dir / "Document" / "Datasheet").mkdir(parents=True)
            (proj_dir / "Document" / "Datasheet" / "STM32G431.pdf").write_bytes(b"%PDF-1.4")
            reports_dir.mkdir(parents=True)
            (build_dir / "3D").mkdir(parents=True)
            (build_dir / "3D" / "Demo-top.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (build_dir / "BOM" / "Carts").mkdir(parents=True)
            (build_dir / "BOM" / "Carts" / "mouser-bom.csv").write_text("Mfr. No\nSTM32G431\n", encoding="utf-8")

            (reports_dir / "netlist.xml").write_text(SAMPLE_NETLIST_XML, encoding="utf-8")
            (reports_dir / "erc.json").write_text(
                json.dumps({"sheets": [{"path": "/", "violations": []}]}),
                encoding="utf-8",
            )
            (reports_dir / "drc.json").write_text(
                json.dumps(
                    {
                        "violations": [
                            {"type": "clearance", "severity": "error", "description": "Pad clearance", "items": []}
                        ],
                        "unconnected_items": [],
                    }
                ),
                encoding="utf-8",
            )
            (reports_dir / "drc_summary.json").write_text(
                json.dumps({"counts": {"errors": 1, "warnings": 0, "unconnected_items": 0}}),
                encoding="utf-8",
            )
            (reports_dir / "bom_sourcing.json").write_text(
                json.dumps(
                    {
                        "providers": ["jlcpcb"],
                        "summary": {"active_bom_lines": 2, "basic_count": 1, "extended_count": 1, "oos_count": 0},
                        "pcb_specs": {
                            "width_mm": 80.0,
                            "height_mm": 50.0,
                            "copper_layers": 4,
                            "smd_top_count": 2,
                            "smd_bottom_count": 0,
                            "tht_count": 0,
                        },
                        "cost_estimates": [
                            {
                                "board_qty": 5,
                                "bom_parts_usd": 12.5,
                                "extended_parts_count": 1,
                                "extended_fee_usd": 3.0,
                                "pcb_fab_usd": 7.0,
                                "pcba_setup_usd": 9.5,
                                "pcba_assembly_usd": 0.05,
                                "total_usd": 32.05,
                                "per_board_usd": 6.41,
                            }
                        ],
                        "lines": [],
                    }
                ),
                encoding="utf-8",
            )
            stock_md = reports_dir / "lcsc_stock_report.md"
            stock_md.write_text(
                "## Statut BOM\n\n- **Lignes BOM actives** : `2`\n\n| Réfs | Statut |\n| :--- | :--- |\n| `R1` | En stock |\n",
                encoding="utf-8",
            )

            zip_path = ai_dir / "Demo-ai-review.zip"
            manifest = build_ai_context.build_ai_context_pack(
                project_dir=proj_dir,
                build_dir=build_dir,
                output_dir=ai_dir,
                project_name="Demo",
                repo="axpaul/Demo",
                sha="abcdef1234567",
                zip_out=zip_path,
            )

            self.assertEqual(manifest["metrics"]["drc_errors"], 1)
            self.assertGreater(manifest["metrics"]["rag_chunks_count"], 0)
            self.assertTrue((ai_dir / "manifest.json").is_file())
            self.assertTrue((ai_dir / "00_overview.md").is_file())
            self.assertTrue((ai_dir / "02_netlist_topology.md").is_file())
            self.assertTrue((ai_dir / "chunks.jsonl").is_file())
            self.assertTrue(zip_path.is_file())

            # Verify netlist classification caught power rail, I2C bus, and single-pin net
            netlist_md = (ai_dir / "02_netlist_topology.md").read_text(encoding="utf-8")
            self.assertIn("+3V3", netlist_md)
            self.assertIn("/I2C1_SDA", netlist_md)
            self.assertIn("/FLOATING_SIG", netlist_md)

            # Verify valid JSONL chunks
            chunks = [
                json.loads(line)
                for line in (ai_dir / "chunks.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertTrue(all("id" in c and "text" in c and "metadata" in c for c in chunks))

            # Verify ZIP archive contains AI-Review files
            with zipfile.ZipFile(zip_path) as zf:
                names = set(zf.namelist())
                self.assertIn("AI-Review/manifest.json", names)
                self.assertIn("AI-Review/chunks.jsonl", names)
                self.assertIn("AI-Review/00_overview.md", names)

            # Build GitHub Pages portal and verify DRC, cost, Mouser cart, and AI pack appear
            build_pages_site.copy_tree_contents(str(build_dir), str(site_dir))
            html_out = build_pages_site.render_html(
                "Demo",
                "axpaul/Demo",
                "abcdef1234567",
                str(site_dir),
                str(stock_md),
            )
            self.assertIn("Contrôle DRC PCB", html_out)
            self.assertIn("Ordre de grandeur des coûts JLCPCB", html_out)
            self.assertIn("Pack d'analyse IA / RAG", html_out)
            self.assertIn("Demo-ai-review.zip", html_out)
            self.assertIn("mouser-bom.csv", html_out)

    def test_pages_portal_renders_bom_from_json_with_pipes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site_dir = Path(tmp) / "site"
            reports = site_dir / "Reports"
            reports.mkdir(parents=True)
            sourcing_json = reports / "bom_sourcing.json"
            sourcing_json.write_text(
                json.dumps(
                    {
                        "providers": ["jlcpcb"],
                        "summary": {
                            "active_bom_lines": 1,
                            "basic_count": 1,
                            "extended_count": 0,
                            "ok_lines": 1,
                            "low_stock_count": 0,
                            "oos_count": 0,
                            "no_lcsc_count": 0,
                            "unreferenced_count": 0,
                            "api_error_count": 0,
                        },
                        "lines": [
                            {
                                "refs_str": "R1",
                                "qty": 1,
                                "value": "10k | 1% | 0.1W",
                                "mpn": "RC0603|10K",
                                "lcsc": "C25804",
                                "lib_type": "Basic",
                                "status": "En stock",
                                "quotes": {
                                    "jlcpcb": {
                                        "stock": 50000,
                                        "url": "https://www.lcsc.com/product-detail/C25804.html",
                                        "lib_type": "Basic",
                                        "price_breaks": [{"qty": 1, "unit_price": 0.002}],
                                    }
                                },
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            html_out = build_pages_site.render_html(
                "PipeDemo",
                "axpaul/PipeDemo",
                "1234567",
                str(site_dir),
                "",
                sourcing_json_path=str(sourcing_json),
            )
            self.assertIn('<code translate="no">10k | 1% | 0.1W</code>', html_out)
            self.assertIn('<code translate="no">RC0603|10K</code>', html_out)
            self.assertIn("50,000", html_out)
            self.assertIn("badge-ok", html_out)

    def test_pages_portal_renders_detailed_drc_groups_and_a11y(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site_dir = Path(tmp) / "site"
            reports = site_dir / "Reports"
            reports.mkdir(parents=True)
            (reports / "drc.json").write_text("{}", encoding="utf-8")
            (reports / "drc_summary.md").write_text("## DRC\n", encoding="utf-8")
            drc_summary_json = reports / "drc_summary.json"
            drc_summary_json.write_text(
                json.dumps(
                    {
                        "kicad_version": "10.0.0",
                        "counts": {
                            "errors": 0,
                            "warnings": 2,
                            "exclusions": 0,
                            "unconnected_items": 0,
                            "schematic_parity": 0,
                            "design_errors": 0,
                            "design_warnings": 1,
                            "environment_findings": 1,
                        },
                        "groups": [
                            {
                                "type": "silk_overlap",
                                "category": "violation",
                                "severity": "warning",
                                "scope": "design",
                                "count": 1,
                                "title": "Serigraphie qui se chevauche",
                                "why": "Deux elements de serigraphie se touchent.",
                                "fix": "Deplacer les references.",
                                "known": True,
                                "kicad_description": "Silkscreen clearance (0.08 mm)",
                                "occurrences": [
                                    {
                                        "description": "Silkscreen clearance (0.08 mm)",
                                        "items": [
                                            {
                                                "description": "Reference field of R12",
                                                "x_mm": 10.5,
                                                "y_mm": 20.25,
                                            }
                                        ],
                                    }
                                ],
                                "truncated": 0,
                            },
                            {
                                "type": "lib_footprint_issues",
                                "category": "violation",
                                "severity": "warning",
                                "scope": "environment",
                                "count": 1,
                                "title": "Librairie d empreintes introuvable",
                                "why": "Librairie absente du conteneur CI.",
                                "fix": "Verifier fp-lib-table.",
                                "known": True,
                                "kicad_description": "The current configuration does not include the footprint library 'Connector_JST'",
                                "occurrences": [],
                                "truncated": 0,
                            },
                        ],
                    }
                ),
                encoding="utf-8",
            )
            html_out = build_pages_site.render_html(
                "DrcDemo",
                "axpaul/DrcDemo",
                "abcdef1234",
                str(site_dir),
                "",
                drc_json_path=str(drc_summary_json),
            )
            # Detailed DRC content
            self.assertIn("Contrôle DRC PCB", html_out)
            self.assertIn("Serigraphie qui se chevauche", html_out)
            self.assertIn("Reference field of R12", html_out)
            self.assertIn("(10.50, 20.25) mm", html_out)
            self.assertIn("Environnement CI", html_out)
            self.assertIn("Reports/drc.json", html_out)
            self.assertIn("Reports/drc_summary.md", html_out)
            self.assertIn('href="#drc"', html_out)
            # Design & accessibility baseline
            self.assertIn('class="skip-link"', html_out)
            self.assertIn("tabular-nums", html_out)
            self.assertIn("prefers-reduced-motion", html_out)
            self.assertIn("prefers-color-scheme: light", html_out)
            self.assertIn(":focus-visible", html_out)
            self.assertIn('name="theme-color"', html_out)

    def test_pages_portal_new_tabs_and_3d_glb_viewer(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            site_dir = Path(tmp) / "site"
            (site_dir / "BOM").mkdir(parents=True)
            (site_dir / "Schematic").mkdir(parents=True)
            (site_dir / "JLCPCB").mkdir(parents=True)
            (site_dir / "3D").mkdir(parents=True)
            (site_dir / "BOM" / "Demo-ibom.html").write_text("<html></html>", encoding="utf-8")
            (site_dir / "BOM" / "Demo-bom.html").write_text("<html></html>", encoding="utf-8")
            (site_dir / "Schematic" / "Demo-schematic.pdf").write_bytes(b"%PDF-1.4")
            (site_dir / "JLCPCB" / "Demo-JLCPCB-Gerbers.zip").write_bytes(b"PK\x03\x04")
            (site_dir / "3D" / "Demo.step").write_text("ISO-10303-21;", encoding="utf-8")
            (site_dir / "3D" / "Demo.glb").write_bytes(b"glTF\x02\x00\x00\x00")
            (site_dir / "3D" / "Demo-top-tex.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (site_dir / "3D" / "Demo-bottom-tex.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (site_dir / "3D" / "Demo-top.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            (site_dir / "3D" / "Demo-bottom.png").write_bytes(b"\x89PNG\r\n\x1a\n")

            html_with_glb = build_pages_site.render_html(
                "Demo",
                "axpaul/Demo",
                "abcdef1234",
                str(site_dir),
                "",
            )
            # Header buttons: viewables open in new tab, binaries download
            self.assertIn(
                '<a class="btn btn-primary" href="BOM/Demo-ibom.html" target="_blank" rel="noopener">Ouvrir l&#x27;iBoM</a>',
                html_with_glb,
            )
            self.assertIn(
                '<a class="btn" href="Schematic/Demo-schematic.pdf" target="_blank" rel="noopener">Schéma PDF</a>',
                html_with_glb,
            )
            self.assertIn(
                '<a class="btn" href="JLCPCB/Demo-JLCPCB-Gerbers.zip" download>Gerbers JLCPCB</a>',
                html_with_glb,
            )
            self.assertIn(
                '<a class="btn" href="3D/Demo.step" download>Modèle 3D STEP</a>',
                html_with_glb,
            )
            # Deliverables list: GLB download + HTML/PDF new tab
            self.assertIn('<a href="3D/Demo.glb" download>Modèle 3D Web (GLB)</a>', html_with_glb)
            self.assertIn(
                '<a href="BOM/Demo-bom.html" target="_blank" rel="noopener">BOM ingénierie (HTML)</a>',
                html_with_glb,
            )
            # Both 2D PNG renders preserved alongside interactive viewer (not *-tex.png!)
            self.assertIn('src="3D/Demo-top.png"', html_with_glb)
            self.assertIn('src="3D/Demo-bottom.png"', html_with_glb)
            self.assertNotIn('src="3D/Demo-top-tex.png"', html_with_glb)
            self.assertNotIn('src="3D/Demo-bottom-tex.png"', html_with_glb)
            self.assertIn('id="viewer-3d-card"', html_with_glb)
            self.assertIn('data-glb-url="3D/Demo.glb"', html_with_glb)
            self.assertIn('data-tex-top-url="3D/Demo-top-tex.png"', html_with_glb)
            self.assertIn('data-tex-bottom-url="3D/Demo-bottom-tex.png"', html_with_glb)
            self.assertIn('type="importmap"', html_with_glb)
            self.assertIn('rel="preconnect"', html_with_glb)
            self.assertIn("three@0.170.0", html_with_glb)
            self.assertIn("RoomEnvironment", html_with_glb)
            self.assertIn("GLTFLoader", html_with_glb)
            self.assertIn("OrbitControls", html_with_glb)
            self.assertIn("BufferGeometryUtils.js", html_with_glb)
            self.assertIn("mergeGeometries", html_with_glb)
            self.assertIn("requestRender", html_with_glb)
            self.assertNotIn("logarithmicDepthBuffer", html_with_glb)
            self.assertIn('aria-live="polite"', html_with_glb)
            self.assertIn("overscroll-behavior: contain", html_with_glb)
            self.assertIn('<div class="viewer-stage" id="viewer-3d-stage" hidden>', html_with_glb)
            self.assertIn('.viewer-card[data-viewer-state="idle"] .viewer-stage', html_with_glb)
            self.assertIn("position: absolute;", html_with_glb)
            self.assertIn("resizeObserver", html_with_glb)
            self.assertIn('.viewer-card[data-viewer-state="idle"] .viewer-stage canvas', html_with_glb)
            self.assertIn("kilaunch:tabchange", html_with_glb)
            self.assertIn('data-view-action="close"', html_with_glb)
            for label in ("Iso", "Dessus", "Dessous", "Réinitialiser", "Plein écran", "Fermer"):
                self.assertIn(f">{label}</button>", html_with_glb)

            # Without GLB: no importmap, no viewer card, static PNGs still rendered
            (site_dir / "3D" / "Demo.glb").unlink()
            html_no_glb = build_pages_site.render_html(
                "Demo",
                "axpaul/Demo",
                "abcdef1234",
                str(site_dir),
                "",
            )
            self.assertNotIn('type="importmap"', html_no_glb)
            self.assertNotIn('id="viewer-3d-card"', html_no_glb)
            self.assertIn("3D/Demo-top.png", html_no_glb)
            self.assertIn("3D/Demo-bottom.png", html_no_glb)


if __name__ == "__main__":
    unittest.main()
