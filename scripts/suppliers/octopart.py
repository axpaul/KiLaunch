"""Octopart / Nexar GraphQL API aggregator client (OAuth2 client credentials)."""

from __future__ import annotations

import os
import time
from typing import Any

from .base import SupplierClient, http_json_request, parse_int_value, parse_price_value
from .models import Component, PriceBreak, SupplierQuote

NEXAR_MPN_QUERY = """
query SearchByMpn($mpn: String!) {
  supSearchMpn(q: $mpn, limit: 3) {
    results {
      part {
        mpn
        manufacturer {
          name
        }
        octopartUrl
        bestDatasheet {
          url
        }
        specs {
          attribute {
            shortname
          }
          displayValue
        }
        sellers(authorizedOnly: true) {
          company {
            name
          }
          offers {
            sku
            inventoryLevel
            clickUrl
            prices {
              quantity
              convertedPrice
              convertedCurrency
              price
              currency
            }
          }
        }
      }
    }
  }
}
"""


def parse_nexar_response(payload: dict[str, Any], query_mpn: str) -> SupplierQuote | None:
    """Aggregate best authorized stock and lowest USD price breaks from a Nexar GraphQL response."""
    results = (((payload.get("data") or {}).get("supSearchMpn") or {}).get("results")) or []
    if not isinstance(results, list) or not results:
        return None

    query_norm = query_mpn.strip().lower()
    chosen_part: dict[str, Any] | None = None
    for entry in results:
        part = (entry or {}).get("part") or {}
        if str(part.get("mpn") or "").strip().lower() == query_norm:
            chosen_part = part
            break
    if chosen_part is None:
        chosen_part = (results[0] or {}).get("part") or {}
    if not chosen_part:
        return None

    total_stock = 0
    best_seller = ""
    best_seller_stock = -1
    best_sku = str(chosen_part.get("mpn") or query_mpn)
    best_breaks_by_qty: dict[int, float] = {}
    sellers_summary: list[dict[str, Any]] = []

    for seller in chosen_part.get("sellers") or []:
        company_name = str(((seller or {}).get("company") or {}).get("name") or "")
        seller_stock = 0
        for offer in (seller or {}).get("offers") or []:
            inv = parse_int_value((offer or {}).get("inventoryLevel"), 0)
            seller_stock += inv
            total_stock += inv
            if inv > best_seller_stock:
                best_seller_stock = inv
                best_seller = company_name
                if (offer or {}).get("sku"):
                    best_sku = str(offer["sku"])

            for price_entry in (offer or {}).get("prices") or []:
                qty = parse_int_value((price_entry or {}).get("quantity"), 0)
                price = parse_price_value(
                    (price_entry or {}).get("convertedPrice")
                    if (price_entry or {}).get("convertedPrice") is not None
                    else (price_entry or {}).get("price")
                )
                if qty > 0 and price is not None:
                    prev = best_breaks_by_qty.get(qty)
                    if prev is None or price < prev:
                        best_breaks_by_qty[qty] = price

        if company_name and seller_stock > 0:
            sellers_summary.append({"seller": company_name, "stock": seller_stock})

    lifecycle = "Active"
    for spec in chosen_part.get("specs") or []:
        short = str(((spec or {}).get("attribute") or {}).get("shortname") or "").lower()
        if "lifecycle" in short:
            val = str((spec or {}).get("displayValue") or "").strip()
            if val:
                lifecycle = val
                break

    price_breaks = [
        PriceBreak(qty=q, unit_price=p, currency="USD")
        for q, p in sorted(best_breaks_by_qty.items())
    ]

    return SupplierQuote(
        provider="octopart",
        part_number=best_sku,
        stock=total_stock,
        mpn=str(chosen_part.get("mpn") or query_mpn),
        manufacturer=str(((chosen_part.get("manufacturer") or {}).get("name")) or ""),
        lib_type="",
        lifecycle=lifecycle,
        currency="USD",
        price_breaks=price_breaks,
        url=str(chosen_part.get("octopartUrl") or ""),
        datasheet_url=str(((chosen_part.get("bestDatasheet") or {}).get("url")) or ""),
        extra={
            "top_seller": best_seller,
            "authorized_sellers": sorted(sellers_summary, key=lambda s: -s["stock"])[:5],
        },
    )


class OctopartClient(SupplierClient):
    """Queries Octopart via the Nexar GraphQL API (NEXAR_CLIENT_ID / NEXAR_CLIENT_SECRET)."""

    name = "octopart"
    display_name = "Octopart (Nexar)"
    rate_limit_delay = 0.25

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
    ) -> None:
        super().__init__()
        self.client_id = (
            client_id
            if client_id is not None
            else (
                os.environ.get("NEXAR_CLIENT_ID")
                or os.environ.get("OCTOPART_CLIENT_ID")
                or ""
            )
        ).strip()
        self.client_secret = (
            client_secret
            if client_secret is not None
            else (
                os.environ.get("NEXAR_CLIENT_SECRET")
                or os.environ.get("OCTOPART_CLIENT_SECRET")
                or ""
            )
        ).strip()
        self._access_token: str = ""
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def cache_key(self, component: Component) -> str | None:
        mpn = component.mpn.strip()
        return mpn.upper() if mpn else None

    def _get_token(self) -> str:
        if self._access_token and time.time() < self._token_expires_at - 30:
            return self._access_token

        payload = http_json_request(
            "https://identity.nexar.com/connect/token",
            method="POST",
            form_body={
                "grant_type": "client_credentials",
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "scope": "supply.domain",
            },
            timeout=15,
        )
        self._access_token = str(payload.get("access_token") or "")
        expires_in = parse_int_value(payload.get("expires_in"), 3600)
        self._token_expires_at = time.time() + expires_in
        return self._access_token

    def _lookup_uncached(self, component: Component) -> SupplierQuote | None:
        if not self.is_configured():
            return None
        mpn = component.mpn.strip()
        if not mpn:
            return None

        payload = http_json_request(
            "https://api.nexar.com/graphql",
            method="POST",
            headers={"Authorization": f"Bearer {self._get_token()}"},
            json_body={
                "query": NEXAR_MPN_QUERY,
                "variables": {"mpn": mpn},
            },
            timeout=20,
        )
        return parse_nexar_response(payload, mpn)
