"""Unit tests for scripts/drc_summary.py."""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import drc_summary  # noqa: E402


SAMPLE_DRC = {
    "source": "Board.kicad_pcb",
    "kicad_version": "10.0.0",
    "violations": [
        {
            "type": "clearance",
            "severity": "error",
            "description": "Clearance violation",
            "items": [{"description": "Pad 1 of U1", "pos": {"x": 10.5, "y": 20.0}}],
        },
        {
            "type": "clearance",
            "severity": "error",
            "description": "Clearance violation 2",
            "items": [],
        },
        {
            "type": "silk_over_copper",
            "severity": "warning",
            "description": "Silkscreen clipped",
            "items": [],
        },
    ],
    "unconnected_items": [
        {
            "type": "unconnected_items",
            "severity": "error",
            "description": "Missing connection",
            "items": [{"description": "Pad 2 of R1"}],
        }
    ],
}


class TestDrcSummary(unittest.TestCase):
    def test_analyze_and_render_markdown(self) -> None:
        analysis = drc_summary.analyze_drc(SAMPLE_DRC)
        self.assertEqual(analysis["counts"]["errors"], 2)
        self.assertEqual(analysis["counts"]["warnings"], 1)
        self.assertEqual(analysis["counts"]["unconnected_items"], 1)
        self.assertEqual(analysis["error_types"], {"clearance": 2})

        md = drc_summary.render_markdown(analysis)
        self.assertIn("## KiCad 10 DRC Summary", md)
        self.assertIn("- **DRC Errors**: `2`", md)
        self.assertIn("| `clearance` | 2 |", md)

    def test_cli_non_strict_and_strict_modes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            drc_json = tmp_path / "drc.json"
            out_md = tmp_path / "drc_summary.md"
            out_json = tmp_path / "drc_summary.json"
            gh_sum = tmp_path / "gh_summary.md"
            drc_json.write_text(json.dumps(SAMPLE_DRC), encoding="utf-8")

            env = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(gh_sum)}
            with mock.patch.dict(os.environ, env, clear=False):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc_warn = drc_summary.main(
                        [
                            "--drc-json",
                            str(drc_json),
                            "--summary-file",
                            str(out_md),
                            "--json-out",
                            str(out_json),
                        ]
                    )
                self.assertEqual(rc_warn, 0)
                self.assertIn("::warning title=PCB DRC Issues::", buf.getvalue())
                self.assertTrue(out_md.is_file())
                self.assertTrue(out_json.is_file())
                self.assertIn("KiCad 10 DRC Summary", gh_sum.read_text(encoding="utf-8"))

                buf_strict = io.StringIO()
                with redirect_stdout(buf_strict):
                    rc_strict = drc_summary.main(
                        ["--drc-json", str(drc_json), "--strict"]
                    )
                self.assertEqual(rc_strict, 1)
                self.assertIn("::error title=Strict DRC Failed::", buf_strict.getvalue())

    def test_strict_passes_on_clean_drc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            drc_json = Path(tmp) / "drc.json"
            drc_json.write_text(
                json.dumps({"violations": [], "unconnected_items": []}),
                encoding="utf-8",
            )
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = drc_summary.main(["--drc-json", str(drc_json), "--strict"])
            self.assertEqual(rc, 0)

    def test_groups_and_environment_classification(self) -> None:
        drc = {
            "source": "Board.kicad_pcb",
            "kicad_version": "10.0.0",
            "violations": [
                {
                    "type": "silk_overlap",
                    "severity": "warning",
                    "description": "Silkscreen clearance",
                    "items": [
                        {
                            "description": "Reference field of R1",
                            "pos": {"x": 12.5, "y": 34.25},
                        }
                    ],
                },
                {
                    "type": "lib_footprint_issues",
                    "severity": "warning",
                    "description": "The current configuration does not include the footprint library 'Connector_JST'",
                    "items": [{"description": "Footprint J1"}],
                },
                {
                    "type": "lib_footprint_issues",
                    "severity": "warning",
                    "description": "Custom footprint issue not caused by missing table",
                    "items": [{"description": "Footprint U1"}],
                },
            ],
            "unconnected_items": [],
        }
        analysis = drc_summary.analyze_drc(drc)
        counts = analysis["counts"]
        self.assertEqual(counts["warnings"], 3)
        self.assertEqual(counts["design_warnings"], 2)
        self.assertEqual(counts["environment_findings"], 1)
        self.assertEqual(counts["design_errors"], 0)

        groups = analysis["groups"]
        self.assertEqual(len(groups), 3)
        by_key = {(g["type"], g["scope"]): g for g in groups}
        self.assertIn(("silk_overlap", "design"), by_key)
        self.assertIn(("lib_footprint_issues", "environment"), by_key)
        self.assertIn(("lib_footprint_issues", "design"), by_key)
        silk = by_key[("silk_overlap", "design")]
        self.assertTrue(silk["known"])
        self.assertEqual(silk["occurrences"][0]["items"][0]["x_mm"], 12.5)
        # Environment findings are sorted after design findings.
        self.assertEqual(groups[-1]["scope"], "environment")

        md = drc_summary.render_markdown(analysis)
        self.assertIn("`2` design, `1` CI environment", md)
        self.assertIn("Environnement CI", md)
        self.assertIn("Serigraphie qui se chevauche", md)

    def test_drc_catalog_unknown_type_fallback(self) -> None:
        info = drc_summary.describe("custom_future_rule", fallback="Custom rule")
        self.assertFalse(info["known"])
        self.assertEqual(info["title"], "Custom rule")
        self.assertTrue(info["why"])
        self.assertTrue(info["fix"])


if __name__ == "__main__":
    unittest.main()
