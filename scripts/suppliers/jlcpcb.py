"""JLCPCB SMT & LCSC public API supplier client (stock, library tier, and volume price breaks)."""

from __future__ import annotations

import urllib.parse
from typing import Any

from .base import SupplierClient, http_json_request, parse_int_value, parse_price_value
from .models import Component, PriceBreak, SupplierQuote


def _parse_jlcpcb_prices(raw_prices: Any) -> list[PriceBreak]:
    breaks: list[PriceBreak] = []
    if not isinstance(raw_prices, list):
        return breaks
    for entry in raw_prices:
        if not isinstance(entry, dict):
            continue
        qty = parse_int_value(entry.get("startNumber") or entry.get("ladder"), default=0)
        price = parse_price_value(entry.get("productPrice") or entry.get("usdPrice"))
        if qty > 0 and price is not None:
            breaks.append(PriceBreak(qty=qty, unit_price=price, currency="USD"))
    return sorted(breaks, key=lambda pb: pb.qty)


class JlcpcbClient(SupplierClient):
    """Queries JLCPCB SMT component detail API with fallback to LCSC public product API."""

    name = "jlcpcb"
    display_name = "JLCPCB / LCSC"
    rate_limit_delay = 0.15

    def is_configured(self) -> bool:
        # Public endpoints: no API key required.
        return True

    def cache_key(self, component: Component) -> str | None:
        code = component.lcsc.strip().upper()
        return code if code else None

    def _query_jlcpcb(self, code: str) -> SupplierQuote | None:
        q = urllib.parse.quote(code, safe="")
        url = f"https://cart.jlcpcb.com/shoppingCart/smtGood/getComponentDetail?componentCode={q}"
        payload = http_json_request(url, timeout=15)
        data = payload.get("data")
        if not isinstance(data, dict) or not data.get("componentCode"):
            return None

        lib_raw = (data.get("componentLibraryType") or "").strip().lower()
        if lib_raw == "base":
            lib_type = "Basic"
        elif lib_raw == "preferred":
            lib_type = "Preferred"
        else:
            lib_type = "Extended"

        prices = _parse_jlcpcb_prices(data.get("jlcPrices") or data.get("prices"))
        part_code = str(data.get("componentCode") or code)
        return SupplierQuote(
            provider=self.name,
            part_number=part_code,
            stock=parse_int_value(data.get("stockCount"), default=0),
            mpn=str(data.get("componentModelEn") or ""),
            manufacturer=str(data.get("componentBrandEn") or ""),
            lib_type=lib_type,
            lifecycle="Active",
            currency="USD",
            price_breaks=prices,
            url=f"https://www.lcsc.com/product-detail/{part_code}.html",
            datasheet_url=str(data.get("dataManualUrl") or ""),
            extra={
                "source": "JLCPCB",
                "min_order_qty": parse_int_value(data.get("minPurchaseNum"), default=1),
                "package": str(data.get("componentSpecificationEn") or ""),
            },
        )

    def _query_lcsc(self, code: str) -> SupplierQuote | None:
        q = urllib.parse.quote(code, safe="")
        endpoints = (
            f"https://wmsc.lcsc.com/ftps/wm/product/detail?productCode={q}",
            f"https://wmsc.lcsc.com/ftps/internal/product/detail?productCode={q}",
        )
        for endpoint in endpoints:
            try:
                payload = http_json_request(endpoint, timeout=15)
            except Exception:
                continue
            res = payload.get("result")
            if isinstance(res, dict) and res.get("productCode"):
                part_code = str(res.get("productCode") or code)
                prices = _parse_jlcpcb_prices(res.get("productPriceList"))
                return SupplierQuote(
                    provider=self.name,
                    part_number=part_code,
                    stock=parse_int_value(res.get("stockNumber"), default=0),
                    mpn=str(res.get("productModel") or ""),
                    manufacturer=str(res.get("brandNameEn") or ""),
                    lib_type="LCSC-only",
                    lifecycle="Active",
                    currency="USD",
                    price_breaks=prices,
                    url=f"https://www.lcsc.com/product-detail/{part_code}.html",
                    datasheet_url=str(res.get("pdfUrl") or ""),
                    extra={
                        "source": "LCSC",
                        "min_order_qty": parse_int_value(res.get("minBuyNumber"), default=1),
                        "package": str(res.get("encapStandard") or ""),
                    },
                )
        return None

    def _lookup_uncached(self, component: Component) -> SupplierQuote | None:
        code = component.lcsc.strip().upper()
        if not code:
            return None
        for fn in (self._query_jlcpcb, self._query_lcsc):
            try:
                quote = fn(code)
                if quote is not None:
                    return quote
            except Exception:
                continue
        return None
