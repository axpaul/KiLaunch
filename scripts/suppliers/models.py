"""Shared data structures for KiLaunch BOM parsing, multi-supplier sourcing, and cost estimation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Component:
    """Single placed schematic/BOM component instance."""

    ref: str
    value: str = ""
    footprint: str = ""
    datasheet: str = ""
    description: str = ""
    manufacturer: str = ""
    mpn: str = ""
    lcsc: str = ""
    mouser: str = ""
    digikey: str = ""
    dnp: bool = False
    in_bom: bool = True
    on_board: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PriceBreak:
    """Volume pricing tier (unit price in USD for quantity >= qty)."""

    qty: int
    unit_price: float
    currency: str = "USD"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SupplierQuote:
    """Normalized stock, pricing, and lifecycle quote from a distributor or aggregator."""

    provider: str
    part_number: str
    stock: int
    mpn: str = ""
    manufacturer: str = ""
    lib_type: str = ""  # JLCPCB: Basic / Preferred / Extended / LCSC-only
    lifecycle: str = ""  # Active / NRND / Obsolete / Discontinued / etc.
    currency: str = "USD"
    price_breaks: list[PriceBreak] = field(default_factory=list)
    url: str = ""
    datasheet_url: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def unit_price_for(self, total_qty: int) -> float | None:
        """Return the applicable unit price for `total_qty` units, or None if unavailable."""
        if not self.price_breaks:
            return None
        ordered = sorted(self.price_breaks, key=lambda pb: pb.qty)
        matched = ordered[0].unit_price
        for pb in ordered:
            if total_qty >= pb.qty:
                matched = pb.unit_price
            else:
                break
        return matched

    @property
    def is_lifecycle_risk(self) -> bool:
        lc = self.lifecycle.strip().lower()
        return any(
            token in lc
            for token in (
                "obsolete",
                "discontinued",
                "nrnd",
                "not recommended",
                "not for new designs",
                "end of life",
                "eol",
                "last time",
            )
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "part_number": self.part_number,
            "stock": self.stock,
            "mpn": self.mpn,
            "manufacturer": self.manufacturer,
            "lib_type": self.lib_type,
            "lifecycle": self.lifecycle,
            "currency": self.currency,
            "price_breaks": [pb.to_dict() for pb in self.price_breaks],
            "url": self.url,
            "datasheet_url": self.datasheet_url,
            "extra": self.extra,
        }


@dataclass(frozen=True)
class PcbSpecs:
    """Physical PCB attributes extracted from a KiCad .kicad_pcb file."""

    width_mm: float
    height_mm: float
    copper_layers: int
    smd_top_count: int
    smd_bottom_count: int
    tht_count: int
    total_footprints: int
    source_file: str = ""

    @property
    def area_cm2(self) -> float:
        return (self.width_mm * self.height_mm) / 100.0

    @property
    def assembly_sides(self) -> int:
        sides = 0
        if self.smd_top_count > 0:
            sides += 1
        if self.smd_bottom_count > 0:
            sides += 1
        return max(sides, 1)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["area_cm2"] = round(self.area_cm2, 2)
        data["assembly_sides"] = self.assembly_sides
        return data


@dataclass(frozen=True)
class QuantityCostEstimate:
    """Estimated JLCPCB manufacturing + BOM cost for a given board batch size."""

    board_qty: int
    bom_parts_usd: float
    extended_parts_count: int
    extended_fee_usd: float
    pcb_fab_usd: float
    pcba_setup_usd: float
    pcba_assembly_usd: float
    total_usd: float
    per_board_usd: float
    unpriced_lines: int
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
