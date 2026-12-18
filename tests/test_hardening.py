#!/usr/bin/env python3
"""Unit tests for KiLaunch v1.1 hardening: unified KiBot config, privacy guards, hierarchy, and hygiene."""

from __future__ import annotations

import os
import re
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
sys.path.insert(0, SCRIPTS_DIR)

import check_pcb_hygiene  # noqa: E402
from suppliers import bom_parser  # noqa: E402

EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")


class TestHardeningConfig(unittest.TestCase):
    def test_unified_kibot_yaml_structure(self):
        cfg_path = os.path.join(REPO_ROOT, "kibot", "kibot.yaml")
        self.assertTrue(os.path.isfile(cfg_path), "Unified kibot/kibot.yaml must exist")
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, "kibot", "kibot-2layer.yaml")))
        self.assertFalse(os.path.exists(os.path.join(REPO_ROOT, "kibot", "kibot-4layer.yaml")))

        with open(cfg_path, encoding="utf-8") as fh:
            txt = fh.read()
        self.assertIn("check_zone_fills: true", txt)
        self.assertIn("- copper", txt)
        self.assertIn("name: only_jlc_smt", txt)
        self.assertIn("exclude_tht: true", txt)
        self.assertIn("name: only_jlc_all", txt)
        self.assertIn("name: jlcpcb_bom_smt", txt)
        self.assertIn("name: jlcpcb_cpl_smt", txt)
        self.assertIn("name: jlcpcb_bom_all", txt)
        self.assertIn("name: jlcpcb_cpl_all", txt)

    def test_workflow_pinning_privacy_and_zero_emojis(self):
        wf_path = os.path.join(REPO_ROOT, ".github", "workflows", "kicad10-ci.yml")
        with open(wf_path, encoding="utf-8") as fh:
            txt = fh.read()

        self.assertNotIn("kicad10_auto_full:latest", txt)
        self.assertIn("ghcr.io/inti-cmnb/kicad10_auto_full:1.9.1", txt)
        for inp in ("project_dir:", "jlcpcb_assembly_mode:", "confidential:", "strict_sync:", "docker_image:"):
            self.assertIn(inp, txt)

        m = re.search(r"kilaunch_ref:[\s\S]{0,200}?default:\s*'([^']+)'", txt)
        self.assertIsNotNone(m)
        self.assertEqual(m.group(1), "v1")

        self.assertIn("!inputs.confidential", txt)
        self.assertIn("needs.bom-stock.outputs.is_private != 'true'", txt)

        for rel in (
            ".github/workflows/kicad10-ci.yml",
            ".github/workflows/test.yml",
            "scripts/check_pcb_hygiene.py",
        ):
            with open(os.path.join(REPO_ROOT, rel), encoding="utf-8") as fh:
                content = fh.read()
            self.assertEqual(EMOJI_RE.findall(content), [], f"Unexpected emoji in {rel}")


class TestHierarchicalDiscovery(unittest.TestCase):
    def test_ignores_orphan_sheets_and_deduplicates_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            sub = os.path.join(tmp, "sheets")
            os.makedirs(sub)

            with open(os.path.join(tmp, "Main.kicad_sch"), "w", encoding="utf-8") as fh:
                fh.write(
                    """(kicad_sch
\t(version 20260306)
\t(lib_symbols)
\t(sheet
\t\t(at 10 10)
\t\t(size 20 20)
\t\t(property "Sheetname" "Sub")
\t\t(property "Sheetfile" "sheets/Sub.kicad_sch")
\t)
\t(symbol
\t\t(lib_id "Device:R")
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(property "Reference" "R1")
\t\t(property "Value" "10k")
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric")
\t\t(property "MPN" "RC0603FR-0710KL")
\t\t(property "LCSC" "C25804")
\t)
)
"""
                )
            with open(os.path.join(sub, "Sub.kicad_sch"), "w", encoding="utf-8") as fh:
                fh.write(
                    """(kicad_sch
\t(version 20260306)
\t(lib_symbols)
\t(symbol
\t\t(lib_id "Logic:DualGate")
\t\t(unit 1)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(property "Reference" "U1")
\t\t(property "Value" "74HC14")
\t\t(property "Footprint" "Package_SO:SOIC-14_3.9x8.7mm_P1.27mm")
\t\t(property "MPN" "SN74HC14DR")
\t\t(property "LCSC" "C5613")
\t)
\t(symbol
\t\t(lib_id "Logic:DualGate")
\t\t(unit 2)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(property "Reference" "U1")
\t\t(property "Value" "74HC14")
\t\t(property "Footprint" "Package_SO:SOIC-14_3.9x8.7mm_P1.27mm")
\t\t(property "MPN" "SN74HC14DR")
\t\t(property "LCSC" "C5613")
\t)
)
"""
                )
            with open(os.path.join(tmp, "OrphanUnused.kicad_sch"), "w", encoding="utf-8") as fh:
                fh.write(
                    """(kicad_sch
\t(version 20260306)
\t(lib_symbols)
\t(symbol
\t\t(lib_id "Device:C")
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(property "Reference" "C99")
\t\t(property "Value" "100nF")
\t\t(property "LCSC" "C14663")
\t)
)
"""
                )

            sheets = bom_parser.discover_schematics(tmp, root_sch="Main.kicad_sch")
            self.assertEqual(len(sheets), 2)
            comps = bom_parser.extract_bom_from_schematics(tmp, root_sch="Main.kicad_sch")
            self.assertEqual([c.ref for c in comps], ["R1", "U1"])


class TestPcbHygiene(unittest.TestCase):
    def test_copper_layers_2_4_6_and_silkscreen_false_positive(self):
        pcb_2l = """(kicad_pcb
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(2 "B.Cu" signal)
\t\t(25 "Edge.Cuts" user)
\t)
\t(gr_text "Note mentioning \\"In1.Cu\\" on silkscreen" (layer "F.SilkS"))
)
"""
        pcb_6l = """(kicad_pcb
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(4 "In1.Cu" power)
\t\t(6 "In2.Cu" signal)
\t\t(8 "In3.Cu" signal)
\t\t(10 "In4.Cu" power)
\t\t(2 "B.Cu" signal)
\t)
)
"""
        self.assertEqual(check_pcb_hygiene.parse_pcb_copper_layers(pcb_2l), ["F.Cu", "B.Cu"])
        self.assertEqual(
            check_pcb_hygiene.parse_pcb_copper_layers(pcb_6l),
            ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"],
        )

    def test_sync_on_board_and_custom_footprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            sch_path = os.path.join(tmp, "Board.kicad_sch")
            pcb_path = os.path.join(tmp, "Board.kicad_pcb")
            with open(sch_path, "w", encoding="utf-8") as fh:
                fh.write(
                    """(kicad_sch
\t(version 20260306)
\t(lib_symbols)
\t(symbol
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(property "Reference" "R1")
\t\t(property "Value" "10k")
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric")
\t\t(property "LCSC" "C25804")
\t)
\t(symbol
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(property "Reference" "Q1")
\t\t(property "Value" "MOSFET")
\t\t(property "Footprint" "Library:CustomMosfet")
\t\t(property "LCSC" "C3291030")
\t)
\t(symbol
\t\t(in_bom yes)
\t\t(on_board no)
\t\t(dnp no)
\t\t(property "Reference" "C99")
\t\t(property "Value" "100nF")
\t\t(property "Footprint" "Capacitor_SMD:C_0603_1608Metric")
\t\t(property "LCSC" "C14663")
\t)
)
"""
                )
            with open(pcb_path, "w", encoding="utf-8") as fh:
                fh.write(
                    """(kicad_pcb
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(2 "B.Cu" signal)
\t)
\t(footprint "Resistor_SMD:R_0603_1608Metric"
\t\t(property "Reference" "R1")
\t\t(property "Value" "10K")
\t\t(attr smd)
\t)
\t(footprint "Library:CustomMosfet"
\t\t(property "Reference" "Q1")
\t\t(property "Value" "MOSFET")
\t\t(attr smd)
\t)
)
"""
                )
            rep = check_pcb_hygiene.analyze_hygiene(tmp, "Board.kicad_sch", pcb_path)
            self.assertEqual(len(rep["sync_issues"]), 1)
            self.assertEqual(rep["sync_issues"][0][0], "R1")
            self.assertEqual(len(rep["custom_fp_parts"]), 1)
            self.assertEqual(rep["custom_fp_parts"][0][0], "Q1")


if __name__ == "__main__":
    unittest.main()
