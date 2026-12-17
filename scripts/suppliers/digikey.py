"""DigiKey Product Information API v4 client (OAuth2 client credentials)."""

from __future__ import annotations

import os
import time
import urllib.parse
from typing import Any

from .base import SupplierClient, http_json_request, parse_int_value, parse_price_value
from .models import Component, PriceBreak, SupplierQuote


def parse_digikey_product(product: dict[str, Any], query_pn: str) -> SupplierQuote | None:
    """Normalize a DigiKey API v4 Product object into a SupplierQuote."""
    if not isinstance(product, dict):
        return None

    variations = product.get("ProductVariations") or []
    chosen_var: dict[str, Any] = {}
    if isinstance(variations, list) and variations:
        # Prefer Cut Tape / Digi-Reel over full reels for prototype batches
        def var_rank(v: dict[str, Any]) -> tuple[int, int]:
            pkg = str((v.get("PackageType") or {}).get("Name") or "").lower()
            is_cut = 1 if ("cut tape" in pkg or "digi-reel" in pkg or "bulk" in pkg or "tube" in pkg) else 0
            qty = parse_int_value(v.get("QuantityAvailableforPackageType"), 0)
            return (is_cut, qty)

        chosen_var = max(variations, key=var_rank)

    breaks: list[PriceBreak] = []
    for pb in chosen_var.get("StandardPricing") or []:
        if not isinstance(pb, dict):
            continue
        qty = parse_int_value(pb.get("BreakQuantity"), 0)
        unit_price = parse_price_value(pb.get("UnitPrice"))
        if qty > 0 and unit_price is not None:
            breaks.append(PriceBreak(qty=qty, unit_price=unit_price, currency="USD"))

    # Fallback to top-level UnitPrice if no StandardPricing tiers
    if not breaks and product.get("UnitPrice") is not None:
        unit_price = parse_price_value(product.get("UnitPrice"))
        if unit_price is not None:
            breaks.append(PriceBreak(qty=1, unit_price=unit_price, currency="USD"))

    dk_pn = str(chosen_var.get("DigiKeyProductNumber") or query_pn)
    stock = parse_int_value(
        product.get("QuantityAvailable")
        if product.get("QuantityAvailable") is not None
        else chosen_var.get("QuantityAvailableforPackageType"),
        0,
    )
    status_obj = product.get("ProductStatus") or {}
    lifecycle = str(status_obj.get("Status") if isinstance(status_obj, dict) else status_obj or "Active")
    if product.get("Discontinued"):
        lifecycle = "Discontinued"
    elif product.get("EndOfLife"):
        lifecycle = "Obsolete"

    mfr_obj = product.get("Manufacturer") or {}
    mfr_name = str(mfr_obj.get("Name") if isinstance(mfr_obj, dict) else mfr_obj or "")

    return SupplierQuote(
        provider="digikey",
        part_number=dk_pn,
        stock=stock,
        mpn=str(product.get("ManufacturerProductNumber") or ""),
        manufacturer=mfr_name,
        lib_type="",
        lifecycle=lifecycle,
        currency="USD",
        price_breaks=sorted(breaks, key=lambda b: b.qty),
        url=str(product.get("ProductUrl") or ""),
        datasheet_url=str(product.get("DatasheetUrl") or ""),
        extra={
            "normally_stocking": bool(product.get("NormallyStocking", False)),
            "rohs": str((product.get("Classifications") or {}).get("RohsStatus") or ""),
        },
    )


class DigiKeyClient(SupplierClient):
    """Queries DigiKey API v4 using OAuth2 client credentials."""

    name = "digikey"
    display_name = "DigiKey"
    rate_limit_delay = 0.2

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        *,
        sandbox: bool = False,
    ) -> None:
        super().__init__()
        self.client_id = (
            client_id if client_id is not None else os.environ.get("DIGIKEY_CLIENT_ID", "")
        ).strip()
        self.client_secret = (
            client_secret
            if client_secret is not None
            else os.environ.get("DIGIKEY_CLIENT_SECRET", "")
        ).strip()
        self.base_url = "https://sandbox-api.digikey.com" if sandbox else "https://api.digikey.com"
        self._access_token: str = ""
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def cache_key(self, component: Component) -> str | None:
        key = (component.digikey or component.mpn).strip()
        return key.upper() if key else None

    def _get_token(self) -> str:
        if self._access_token and time.time() < self._token_expires_at - 30:
            return self._access_token

        payload = http_json_request(
            f"{self.base_url}/v1/oauth2/token",
            method="POST",
            form_body={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "client_credentials",
            },
            timeout=15,
        )
        self._access_token = str(payload.get("access_token") or "")
        expires_in = parse_int_value(payload.get("expires_in"), 600)
        self._token_expires_at = time.time() + expires_in
        return self._access_token

    def _auth_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._get_token()}",
            "X-DIGIKEY-Client-Id": self.client_id,
            "X-DIGIKEY-Locale-Site": os.environ.get("DIGIKEY_LOCALE_SITE", "US"),
            "X-DIGIKEY-Locale-Language": os.environ.get("DIGIKEY_LOCALE_LANG", "en"),
            "X-DIGIKEY-Locale-Currency": os.environ.get("DIGIKEY_LOCALE_CURRENCY", "USD"),
        }

    def _lookup_uncached(self, component: Component) -> SupplierQuote | None:
        if not self.is_configured():
            return None

        headers = self._auth_headers()
        if component.digikey.strip():
            pn = urllib.parse.quote(component.digikey.strip(), safe="")
            url = f"{self.base_url}/products/v4/search/{pn}/productdetails"
            payload = http_json_request(url, method="GET", headers=headers, timeout=15)
            product = payload.get("Product")
            if isinstance(product, dict):
                return parse_digikey_product(product, component.digikey.strip())

        mpn = component.mpn.strip()
        if not mpn:
            return None

        url = f"{self.base_url}/products/v4/search/keyword"
        payload = http_json_request(
            url,
            method="POST",
            headers=headers,
            json_body={"Keywords": mpn, "Limit": 5},
            timeout=15,
        )
        products = payload.get("Products") or []
        if not isinstance(products, list) or not products:
            return None

        mpn_norm = mpn.lower()
        exact = [
            p
            for p in products
            if str(p.get("ManufacturerProductNumber") or "").strip().lower() == mpn_norm
        ]
        chosen = exact[0] if exact else products[0]
        return parse_digikey_product(chosen, mpn)
