"""Unit tests for BOM parsing, multi-supplier clients (JLCPCB, Mouser, DigiKey, Octopart), and cost estimation."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import check_lcsc_stock  # noqa: E402
from suppliers import (  # noqa: E402
    Component,
    DigiKeyClient,
    JlcpcbClient,
    MouserClient,
    OctopartClient,
    PriceBreak,
    SupplierQuote,
    estimate_jlcpcb_costs,
    extract_bom_from_schematics,
    parse_pcb_specs,
    resolve_providers,
)
from suppliers.digikey import parse_digikey_product  # noqa: E402
from suppliers.mouser import parse_mouser_response  # noqa: E402
from suppliers.octopart import parse_nexar_response  # noqa: E402


SAMPLE_SCHEMATIC = """(kicad_sch
\t(version 20231120)
\t(lib_symbols
\t\t(symbol "Device:R"
\t\t\t(property "Reference" "R")
\t\t)
\t)
\t(text_box "Input rail: 24V nominal, max 30V" (at 10 10 0))
\t(symbol
\t\t(lib_id "Device:R")
\t\t(in_bom yes)
\t\t(dnp no)
\t\t(property "Reference" "R1")
\t\t(property "Value" "10k")
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric")
\t\t(property "Manufacturer" "UNI-ROYAL")
\t\t(property "MPN" "0603WAF1002T5E")
\t\t(property "LCSC" "C25804")
\t\t(property "Mouser" "603-RC0603FR-0710KL")
\t)
\t(symbol
\t\t(lib_id "Device:R")
\t\t(in_bom yes)
\t\t(dnp no)
\t\t(property "Reference" "R2")
\t\t(property "Value" "10k")
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric")
\t\t(property "Manufacturer" "UNI-ROYAL")
\t\t(property "MPN" "0603WAF1002T5E")
\t\t(property "LCSC" "C25804")
\t\t(property "Mouser" "603-RC0603FR-0710KL")
\t)
\t(symbol
\t\t(lib_id "MCU:STM32")
\t\t(in_bom yes)
\t\t(dnp no)
\t\t(property "Reference" "U1")
\t\t(property "Value" "STM32G431")
\t\t(property "Footprint" "Package_QFP:LQFP-48")
\t\t(property "Manufacturer" "STMicroelectronics")
\t\t(property "MPN" "STM32G431CBU6")
\t\t(property "LCSC" "C529098")
\t\t(property "DigiKey" "497-STM32G431CBU6-ND")
\t)
\t(symbol
\t\t(lib_id "Device:R")
\t\t(in_bom yes)
\t\t(dnp yes)
\t\t(property "Reference" "R99")
\t\t(property "Value" "0R")
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric")
\t\t(property "MPN" "0603WAF0000T5E")
\t\t(property "LCSC" "C21189")
\t)
\t(symbol
\t\t(lib_id "Mechanical:MountingHole")
\t\t(in_bom no)
\t\t(property "Reference" "H1")
\t\t(property "Value" "M3")
\t)
)
"""

SAMPLE_PCB = """(kicad_pcb
\t(layers
\t\t(0 "F.Cu" signal)
\t\t(1 "In1.Cu" power)
\t\t(2 "In2.Cu" power)
\t\t(31 "B.Cu" signal)
\t\t(44 "Edge.Cuts" user)
\t)
\t(gr_rect (start 100 50) (end 180 100) (layer "Edge.Cuts"))
\t(footprint "Resistor_SMD:R_0603" (layer "F.Cu") (attr smd) (pad "1" smd rect))
\t(footprint "Resistor_SMD:R_0603" (layer "F.Cu") (attr smd) (pad "1" smd rect))
\t(footprint "Package_QFP:LQFP-48" (layer "F.Cu") (attr smd) (pad "1" smd rect))
\t(footprint "Connector:PinHeader" (layer "F.Cu") (attr through_hole) (pad "1" thru_hole circle))
)
"""


class TestSuppliersAndCosts(unittest.TestCase):
    def test_extract_bom_from_schematics(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Board.kicad_sch").write_text(SAMPLE_SCHEMATIC, encoding="utf-8")
            comps = extract_bom_from_schematics(root)
            refs = [c.ref for c in comps]
            self.assertEqual(refs, ["R1", "R2", "U1", "R99"])
            self.assertEqual(comps[0].mouser, "603-RC0603FR-0710KL")
            self.assertEqual(comps[2].digikey, "497-STM32G431CBU6-ND")
            self.assertTrue(comps[3].dnp)

    def test_parse_pcb_specs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pcb = Path(tmp) / "Board.kicad_pcb"
            pcb.write_text(SAMPLE_PCB, encoding="utf-8")
            specs = parse_pcb_specs(pcb)
            self.assertEqual(specs.width_mm, 80.0)
            self.assertEqual(specs.height_mm, 50.0)
            self.assertEqual(specs.copper_layers, 4)
            self.assertEqual(specs.smd_top_count, 3)
            self.assertEqual(specs.smd_bottom_count, 0)
            self.assertEqual(specs.tht_count, 1)
            self.assertEqual(specs.assembly_sides, 1)

    def test_mouser_digikey_octopart_parsers(self) -> None:
        mouser_payload = {
            "SearchResults": {
                "Parts": [
                    {
                        "MouserPartNumber": "603-RC0603FR-0710KL",
                        "ManufacturerPartNumber": "0603WAF1002T5E",
                        "Manufacturer": "Yageo",
                        "AvailabilityInStock": "45000",
                        "LifecycleStatus": "Active",
                        "ProductDetailUrl": "https://www.mouser.com/ProductDetail/test",
                        "PriceBreaks": [
                            {"Quantity": 1, "Price": "$0.10", "Currency": "USD"},
                            {"Quantity": 100, "Price": "$0.012", "Currency": "USD"},
                        ],
                    }
                ]
            }
        }
        mq = parse_mouser_response(mouser_payload, "0603WAF1002T5E")
        self.assertIsNotNone(mq)
        assert mq is not None
        self.assertEqual(mq.stock, 45000)
        self.assertAlmostEqual(mq.unit_price_for(10) or 0.0, 0.10)
        self.assertAlmostEqual(mq.unit_price_for(200) or 0.0, 0.012)

        dk_product = {
            "ManufacturerProductNumber": "STM32G431CBU6",
            "Manufacturer": {"Name": "STMicroelectronics"},
            "QuantityAvailable": 3200,
            "ProductStatus": {"Status": "Not For New Designs"},
            "ProductUrl": "https://www.digikey.com/en/products/detail/test",
            "ProductVariations": [
                {
                    "DigiKeyProductNumber": "497-STM32G431CBU6-ND",
                    "PackageType": {"Name": "Cut Tape (CT)"},
                    "QuantityAvailableforPackageType": 3200,
                    "StandardPricing": [
                        {"BreakQuantity": 1, "UnitPrice": 2.95},
                        {"BreakQuantity": 25, "UnitPrice": 2.40},
                    ],
                }
            ],
        }
        dq = parse_digikey_product(dk_product, "STM32G431CBU6")
        self.assertIsNotNone(dq)
        assert dq is not None
        self.assertEqual(dq.stock, 3200)
        self.assertTrue(dq.is_lifecycle_risk)
        self.assertAlmostEqual(dq.unit_price_for(25) or 0.0, 2.40)

        nexar_payload = {
            "data": {
                "supSearchMpn": {
                    "results": [
                        {
                            "part": {
                                "mpn": "STM32G431CBU6",
                                "manufacturer": {"name": "STMicroelectronics"},
                                "octopartUrl": "https://octopart.com/stm32g431cbu6",
                                "specs": [
                                    {"attribute": {"shortname": "lifecyclestatus"}, "displayValue": "Active"}
                                ],
                                "sellers": [
                                    {
                                        "company": {"name": "Mouser"},
                                        "offers": [
                                            {
                                                "sku": "511-STM32G431CBU6",
                                                "inventoryLevel": 1200,
                                                "prices": [
                                                    {"quantity": 1, "convertedPrice": 3.10, "convertedCurrency": "USD"},
                                                    {"quantity": 10, "convertedPrice": 2.55, "convertedCurrency": "USD"},
                                                ],
                                            }
                                        ],
                                    },
                                    {
                                        "company": {"name": "DigiKey"},
                                        "offers": [
                                            {
                                                "sku": "497-STM32G431CBU6-ND",
                                                "inventoryLevel": 800,
                                                "prices": [
                                                    {"quantity": 1, "convertedPrice": 2.95, "convertedCurrency": "USD"},
                                                ],
                                            }
                                        ],
                                    },
                                ],
                            }
                        }
                    ]
                }
            }
        }
        oq = parse_nexar_response(nexar_payload, "STM32G431CBU6")
        self.assertIsNotNone(oq)
        assert oq is not None
        self.assertEqual(oq.stock, 2000)
        self.assertAlmostEqual(oq.unit_price_for(1) or 0.0, 2.95)
        self.assertAlmostEqual(oq.unit_price_for(10) or 0.0, 2.55)

    def test_cost_estimation_and_end_to_end_cli(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "Board.kicad_sch").write_text(SAMPLE_SCHEMATIC, encoding="utf-8")
            (root / "Board.kicad_pcb").write_text(SAMPLE_PCB, encoding="utf-8")
            out_md = root / "stock.md"
            out_json = root / "bom_sourcing.json"
            carts_dir = root / "Carts"

            fake_jlc_quotes = {
                "C25804": SupplierQuote(
                    provider="jlcpcb",
                    part_number="C25804",
                    stock=500000,
                    mpn="0603WAF1002T5E",
                    manufacturer="UNI-ROYAL",
                    lib_type="Basic",
                    lifecycle="Active",
                    price_breaks=[PriceBreak(1, 0.002), PriceBreak(100, 0.001)],
                    url="https://www.lcsc.com/product-detail/C25804.html",
                ),
                "C529098": SupplierQuote(
                    provider="jlcpcb",
                    part_number="C529098",
                    stock=1500,
                    mpn="STM32G431CBU6",
                    manufacturer="ST",
                    lib_type="Extended",
                    lifecycle="Active",
                    price_breaks=[PriceBreak(1, 2.10), PriceBreak(10, 1.90)],
                    url="https://www.lcsc.com/product-detail/C529098.html",
                ),
                "C21189": SupplierQuote(
                    provider="jlcpcb",
                    part_number="C21189",
                    stock=999999,
                    mpn="0603WAF0000T5E",
                    manufacturer="UNI-ROYAL",
                    lib_type="Basic",
                    lifecycle="Active",
                    price_breaks=[PriceBreak(1, 0.002)],
                    url="https://www.lcsc.com/product-detail/C21189.html",
                ),
            }

            def fake_lookup(self_client: JlcpcbClient, comp: Component) -> SupplierQuote | None:
                return fake_jlc_quotes.get(comp.lcsc)

            with mock.patch.object(JlcpcbClient, "_lookup_uncached", fake_lookup):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = check_lcsc_stock.main(
                        [
                            "--project-dir",
                            str(root),
                            "--providers",
                            "jlcpcb",
                            "--quantities",
                            "5,10",
                            "--summary-file",
                            str(out_md),
                            "--json-out",
                            str(out_json),
                            "--export-carts-dir",
                            str(carts_dir),
                        ]
                    )

            self.assertEqual(rc, 0)
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["summary"]["basic_count"], 1)
            self.assertEqual(payload["summary"]["extended_count"], 1)
            self.assertEqual(len(payload["cost_estimates"]), 2)
            # x5 batch: 1 extended part ($3 fee), 4-layer <=100x100mm PCB ($7)
            est5 = payload["cost_estimates"][0]
            self.assertEqual(est5["board_qty"], 5)
            self.assertAlmostEqual(est5["extended_fee_usd"], 3.00)
            self.assertAlmostEqual(est5["pcb_fab_usd"], 7.00)
            self.assertGreater(est5["bom_parts_usd"], 10.0)
            self.assertTrue((carts_dir / "mouser-bom.csv").is_file())
            self.assertTrue((carts_dir / "digikey-bom.csv").is_file())

    def test_provider_auto_resolution_without_keys(self) -> None:
        with mock.patch.dict("os.environ", {}, clear=True):
            providers = resolve_providers("auto")
            self.assertEqual([p.name for p in providers], ["jlcpcb"])


if __name__ == "__main__":
    unittest.main()
