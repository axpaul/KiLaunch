"""Base provider interface and zero-dependency HTTP JSON helpers."""

from __future__ import annotations

import abc
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .models import Component, SupplierQuote

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def http_json_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    json_body: dict[str, Any] | None = None,
    form_body: dict[str, str] | None = None,
    timeout: int = 15,
    retries: int = 2,
) -> dict[str, Any]:
    """Perform an HTTP request using urllib with retry backoff on transient errors."""
    req_headers = dict(DEFAULT_HEADERS)
    if headers:
        req_headers.update(headers)

    data: bytes | None = None
    if json_body is not None:
        data = json.dumps(json_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    elif form_body is not None:
        data = urllib.parse.urlencode(form_body).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/x-www-form-urlencoded")

    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8")
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            last_err = exc
            if 400 <= exc.code < 500 and exc.code != 429:
                raise
            if attempt < retries:
                time.sleep(0.5 * (2**attempt))
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(0.5 * (2**attempt))
    assert last_err is not None
    raise last_err


def parse_price_value(raw: Any) -> float | None:
    """Parse distributor price strings such as '$0.123', '0,45 €', or float/int values."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    text = str(raw).strip()
    if not text:
        return None
    cleaned = "".join(ch for ch in text if ch.isdigit() or ch in ".,")
    if not cleaned:
        return None
    # Handle European decimal comma when no dot is present
    if "," in cleaned and "." not in cleaned:
        cleaned = cleaned.replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    try:
        return float(cleaned)
    except ValueError:
        return None


def parse_int_value(raw: Any, default: int = 0) -> int:
    """Parse integer stock counts from strings like '1,234 In Stock' or numeric values."""
    if raw is None:
        return default
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)
    digits = "".join(ch for ch in str(raw) if ch.isdigit())
    return int(digits) if digits else default


class SupplierClient(abc.ABC):
    """Abstract interface implemented by every distributor / aggregator client."""

    name: str = ""
    display_name: str = ""
    rate_limit_delay: float = 0.15

    def __init__(self) -> None:
        self._cache: dict[str, SupplierQuote | None] = {}

    @abc.abstractmethod
    def is_configured(self) -> bool:
        """Return True when required credentials (if any) are available."""

    @abc.abstractmethod
    def cache_key(self, component: Component) -> str | None:
        """Return a deterministic lookup key for caching, or None if component cannot be queried."""

    @abc.abstractmethod
    def _lookup_uncached(self, component: Component) -> SupplierQuote | None:
        """Perform the remote lookup for a component."""

    def lookup(self, component: Component) -> tuple[SupplierQuote | None, bool]:
        """Lookup a component with in-memory caching. Returns (quote, from_cache)."""
        key = self.cache_key(component)
        if not key:
            return None, True
        if key in self._cache:
            return self._cache[key], True
        try:
            quote = self._lookup_uncached(component)
        except Exception:
            quote = None
        self._cache[key] = quote
        return quote, False
