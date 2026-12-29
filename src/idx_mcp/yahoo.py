"""Minimal async client for Yahoo Finance's public JSON endpoints.

These endpoints are unofficial and undocumented: they can change or be rate
limited without notice. Prices for IDX are delayed. The official IDX website
sits behind a bot challenge, which this project deliberately does not try to
get around.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import httpx

CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
SEARCH_URL = "https://query2.finance.yahoo.com/v1/finance/search"
SUMMARY_URL = "https://query2.finance.yahoo.com/v10/finance/quoteSummary/{symbol}"
COOKIE_URL = "https://fc.yahoo.com"
CRUMB_URL = "https://query2.finance.yahoo.com/v1/test/getcrumb"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

CACHE_TTL_SECONDS = 60


class DataError(RuntimeError):
    """Upstream returned no usable data."""


class YahooClient:
    def __init__(self, http: httpx.AsyncClient | None = None) -> None:
        self._http = http or httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True
        )
        self._crumb: str | None = None
        self._crumb_lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, Any]] = {}

    async def aclose(self) -> None:
        await self._http.aclose()

    def _cached(self, key: str) -> Any | None:
        hit = self._cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
        return None

    async def _get(self, url: str, params: dict[str, Any]) -> httpx.Response:
        """GET with backoff on transport errors, 429 and 5xx. Other statuses are returned."""
        last: Exception | None = None
        for attempt in range(3):
            try:
                resp = await self._http.get(url, params=params)
            except httpx.TransportError as exc:
                last = exc
            else:
                if resp.status_code == 429 or resp.status_code >= 500:
                    last = DataError(f"Yahoo Finance returned HTTP {resp.status_code}")
                else:
                    return resp
            await asyncio.sleep(0.5 * 2**attempt)
        raise DataError(f"Yahoo Finance is unavailable: {last}")

    async def _get_json(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
        if (hit := self._cached(key)) is not None:
            return hit
        resp = await self._get(url, params)
        if resp.status_code == 404:
            raise DataError("Symbol not found on Yahoo Finance.")
        resp.raise_for_status()
        data = resp.json()
        self._cache[key] = (time.monotonic(), data)
        return data

    async def chart(self, symbol: str, range_: str, interval: str) -> dict[str, Any]:
        data = await self._get_json(
            CHART_URL.format(symbol=symbol),
            {"range": range_, "interval": interval, "includePrePost": "false"},
        )
        result = (data.get("chart") or {}).get("result")
        if not result:
            err = (data.get("chart") or {}).get("error") or {}
            raise DataError(err.get("description") or f"No price data for {symbol}.")
        return result[0]

    async def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        data = await self._get_json(
            SEARCH_URL,
            {"q": query, "quotesCount": max(limit * 3, 10), "newsCount": 0},
        )
        return data.get("quotes") or []

    async def _ensure_crumb(self, refresh: bool = False) -> str:
        async with self._crumb_lock:
            if self._crumb and not refresh:
                return self._crumb
            # fc.yahoo.com answers 404 but sets the session cookie the crumb needs.
            await self._http.get(COOKIE_URL)
            resp = await self._http.get(CRUMB_URL)
            crumb = resp.text.strip()
            if resp.status_code != 200 or not crumb or "<" in crumb:
                raise DataError("Could not get a Yahoo Finance session for fundamentals.")
            self._crumb = crumb
            return crumb

    async def quote_summary(self, symbol: str, modules: list[str]) -> dict[str, Any]:
        url = SUMMARY_URL.format(symbol=symbol)
        # The crumb is left out of the key: it changes without the data changing.
        key = url + "?modules=" + ",".join(modules)
        if (hit := self._cached(key)) is not None:
            return hit
        for refresh in (False, True):
            crumb = await self._ensure_crumb(refresh=refresh)
            resp = await self._get(url, {"modules": ",".join(modules), "crumb": crumb})
            if resp.status_code == 401 and not refresh:
                continue
            if resp.status_code == 404:
                raise DataError(f"No fundamentals for {symbol}.")
            resp.raise_for_status()
            result = (resp.json().get("quoteSummary") or {}).get("result")
            if not result:
                raise DataError(f"No fundamentals for {symbol}.")
            self._cache[key] = (time.monotonic(), result[0])
            return result[0]
        raise DataError("Yahoo Finance rejected the session for fundamentals.")
