"""KiLaunch multi-supplier BOM sourcing and cost estimation package."""

from __future__ import annotations

from .base import SupplierClient
from .bom_parser import (
    discover_pcb_file,
    discover_schematics,
    extract_bom_from_csv,
    extract_bom_from_schematics,
    extract_schematic_notes,
)
from .cost_estimator import estimate_jlcpcb_costs, parse_pcb_specs
from .digikey import DigiKeyClient
from .jlcpcb import JlcpcbClient
from .models import Component, PcbSpecs, PriceBreak, QuantityCostEstimate, SupplierQuote
from .mouser import MouserClient
from .octopart import OctopartClient

PROVIDER_REGISTRY: dict[str, type[SupplierClient]] = {
    "jlcpcb": JlcpcbClient,
    "mouser": MouserClient,
    "digikey": DigiKeyClient,
    "octopart": OctopartClient,
}


def resolve_providers(spec: str = "auto") -> list[SupplierClient]:
    """Instantiate supplier clients from 'auto', 'none', or a comma-separated provider list."""
    raw = (spec or "auto").strip().lower()
    if raw in ("none", "off", "disabled"):
        return []
    if raw == "auto":
        clients: list[SupplierClient] = []
        for cls in PROVIDER_REGISTRY.values():
            client = cls()
            if client.is_configured():
                clients.append(client)
        return clients

    clients = []
    seen: set[str] = set()
    for token in raw.split(","):
        name = token.strip()
        if not name or name in seen:
            continue
        if name == "lcsc":
            name = "jlcpcb"
        elif name == "nexar":
            name = "octopart"
        cls = PROVIDER_REGISTRY.get(name)
        if cls is None:
            raise ValueError(
                f"Unknown supplier provider '{name}'. Valid options: {', '.join(PROVIDER_REGISTRY)}"
            )
        seen.add(name)
        client = cls()
        if client.is_configured():
            clients.append(client)
    return clients


__all__ = [
    "Component",
    "DigiKeyClient",
    "JlcpcbClient",
    "MouserClient",
    "OctopartClient",
    "PROVIDER_REGISTRY",
    "PcbSpecs",
    "PriceBreak",
    "QuantityCostEstimate",
    "SupplierClient",
    "SupplierQuote",
    "discover_pcb_file",
    "discover_schematics",
    "estimate_jlcpcb_costs",
    "extract_bom_from_csv",
    "extract_bom_from_schematics",
    "extract_schematic_notes",
    "parse_pcb_specs",
    "resolve_providers",
]
