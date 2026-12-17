"""Mouser Search API v1 supplier client (requires MOUSER_API_KEY env var)."""

from __future__ import annotations

import os
import urllib.parse
from typing import Any

from .base import SupplierClient, http_json_request, parse_int_value, parse_price_value
from .models import Component, PriceBreak, SupplierQuote


def parse_mouser_response(payload: dict[str, Any], query_pn: str) -> SupplierQuote | None:
    """Extract the best matching SupplierQuote from a Mouser Search API response."""
    search_results = payload.get("SearchResults") or {}
    parts = search_results.get("Parts") or []
    if not isinstance(parts, list) or not parts:
        return None

    query_norm = query_pn.strip().lower()

    def score(part: dict[str, Any]) -> tuple[int, int]:
        mpn = str(part.get("ManufacturerPartNumber") or "").strip().lower()
        mouser_pn = str(part.get("MouserPartNumber") or "").strip().lower()
        exact = 1 if (mpn == query_norm or mouser_pn == query_norm) else 0
        stock = parse_int_value(part.get("AvailabilityInStock") or part.get("Availability"), 0)
        return (exact, stock)

    best = max(parts, key=score)

    breaks: list[PriceBreak] = []
    currency = "USD"
    for pb in best.get("PriceBreaks") or []:
        if not isinstance(pb, dict):
            continue
        qty = parse_int_value(pb.get("Quantity"), 0)
        unit_price = parse_price_value(pb.get("Price"))
        if pb.get("Currency"):
            currency = str(pb["Currency"])
        if qty > 0 and unit_price is not None:
            breaks.append(PriceBreak(qty=qty, unit_price=unit_price, currency=currency))

    stock = parse_int_value(best.get("AvailabilityInStock") or best.get("Availability"), 0)
    lifecycle = str(best.get("LifecycleStatus") or "Active").strip()

    return SupplierQuote(
        provider="mouser",
        part_number=str(best.get("MouserPartNumber") or query_pn),
        stock=stock,
        mpn=str(best.get("ManufacturerPartNumber") or ""),
        manufacturer=str(best.get("Manufacturer") or ""),
        lib_type="",
        lifecycle=lifecycle,
        currency=currency,
        price_breaks=sorted(breaks, key=lambda b: b.qty),
        url=str(best.get("ProductDetailUrl") or ""),
        datasheet_url=str(best.get("DataSheetUrl") or ""),
        extra={
            "availability": str(best.get("Availability") or ""),
            "lead_time": str(best.get("LeadTime") or ""),
            "rohs": str(best.get("ROHSStatus") or ""),
        },
    )


class MouserClient(SupplierClient):
    """Queries Mouser Search API v1 by Mouser PN (if set) or Manufacturer Part Number (MPN)."""

    name = "mouser"
    display_name = "Mouser"
    rate_limit_delay = 0.25

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__()
        self.api_key = (api_key if api_key is not None else os.environ.get("MOUSER_API_KEY", "")).strip()

    def is_configured(self) -> bool:
        return bool(self.api_key)

    def cache_key(self, component: Component) -> str | None:
        key = (component.mouser or component.mpn).strip()
        return key.upper() if key else None

    def _lookup_uncached(self, component: Component) -> SupplierQuote | None:
        if not self.is_configured():
            return None
        query_pn = (component.mouser or component.mpn).strip()
        if not query_pn:
            return None

        url = (
            "https://api.mouser.com/api/v1/search/partnumber"
            f"?apiKey={urllib.parse.quote(self.api_key, safe='')}"
        )
        body = {
            "SearchByPartRequest": {
                "mouserPartNumber": query_pn,
                "partSearchOptions": "Exact" if component.mouser else "None",
            }
        }
        payload = http_json_request(url, method="POST", json_body=body, timeout=15)
        return parse_mouser_response(payload, query_pn)
