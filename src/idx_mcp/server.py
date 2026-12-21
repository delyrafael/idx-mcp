"""MCP server exposing Indonesia Stock Exchange (IDX) market data.

All tools are read-only. Numbers come from Yahoo Finance or are computed in
code (see ``indicators.py``); the server never gives buy or sell advice.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta, timezone
from typing import Any, Literal

import httpx
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from idx_mcp import indicators
from idx_mcp.tickers import TickerError, code, index_symbol, normalize
from idx_mcp.yahoo import DataError, YahooClient

# httpx logs every request at INFO; on stdio that floods the client log.
logging.getLogger("httpx").setLevel(logging.WARNING)

WIB = timezone(timedelta(hours=7), "WIB")
SOURCE = "Yahoo Finance (unofficial, delayed). Not financial advice."
MAX_COMPARE = 5

mcp = MCPServer(
    name="idx-mcp",
    instructions=(
        "Market data for stocks listed on the Indonesia Stock Exchange (IDX/BEI). "
        "Stock codes are four letters such as BBCA, BBRI or TLKM; the .JK suffix is optional. "
        "Prices are in IDR and delayed. Report the numbers as information only: do not turn "
        "them into buy, sell or hold recommendations or price targets."
    ),
)

READ_ONLY = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=True)

_client: YahooClient | None = None


def get_client() -> YahooClient:
    global _client
    if _client is None:
        _client = YahooClient()
    return _client


def set_client(client: YahooClient | None) -> None:
    """Swap the data client (used by tests)."""
    global _client
    _client = client


def _ticker(value: str) -> str:
    try:
        return normalize(value)
    except TickerError as exc:
        raise ToolError(str(exc)) from exc


def _raw(value: Any) -> Any:
    """Yahoo wraps numbers as {"raw": 1.2, "fmt": "1.20"}; keep the raw value."""
    if isinstance(value, dict):
        return value.get("raw")
    return value


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _wib(ts: int | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, UTC).astimezone(WIB).isoformat()


def _bars(chart: dict[str, Any]) -> list[dict[str, Any]]:
    """Zip Yahoo's column arrays into rows, dropping bars without a close."""
    stamps = chart.get("timestamp") or []
    quote = ((chart.get("indicators") or {}).get("quote") or [{}])[0]
    rows = []
    for i, ts in enumerate(stamps):
        close = (quote.get("close") or [None] * len(stamps))[i]
        if close is None:
            continue
        rows.append(
            {
                "ts": ts,
                "open": (quote.get("open") or [None] * len(stamps))[i],
                "high": (quote.get("high") or [None] * len(stamps))[i],
                "low": (quote.get("low") or [None] * len(stamps))[i],
                "close": close,
                "volume": (quote.get("volume") or [None] * len(stamps))[i],
            }
        )
    return rows


def _snapshot(chart: dict[str, Any]) -> dict[str, Any]:
    """Last price and change against the previous trading day's close."""
    meta = chart.get("meta") or {}
    bars = _bars(chart)
    price = meta.get("regularMarketPrice")
    if price is None and bars:
        price = bars[-1]["close"]
    if price is None:
        raise DataError("No price available.")
    market_time = meta.get("regularMarketTime")
    prev = None
    if bars:
        last_day = datetime.fromtimestamp(bars[-1]["ts"], UTC).astimezone(WIB).date()
        mkt_day = (
            datetime.fromtimestamp(market_time, UTC).astimezone(WIB).date()
            if market_time
            else last_day
        )
        if last_day == mkt_day and len(bars) >= 2:
            prev = bars[-2]["close"]
        elif last_day != mkt_day:
            prev = bars[-1]["close"]
    change = None if prev is None else price - prev
    return {
        "price": price,
        "previous_close": prev,
        "change": _round(change),
        "change_pct": _round(None if not prev else change / prev * 100),
        "day_high": meta.get("regularMarketDayHigh"),
        "day_low": meta.get("regularMarketDayLow"),
        "volume": meta.get("regularMarketVolume"),
        "week52_high": meta.get("fiftyTwoWeekHigh"),
        "week52_low": meta.get("fiftyTwoWeekLow"),
        "currency": meta.get("currency"),
        "as_of": _wib(market_time),
    }


async def _call(coro: Any) -> Any:
    try:
        return await coro
    except DataError as exc:
        raise ToolError(str(exc)) from exc
    except httpx.HTTPError as exc:
        raise ToolError(f"Yahoo Finance request failed: {exc}") from exc


@mcp.tool(annotations=READ_ONLY)
async def search_stocks(query: str, limit: int = 10) -> list[dict[str, Any]]:
    """Find IDX-listed stocks by company name or code, e.g. "bank rakyat" or "TLKM"."""
    limit = max(1, min(limit, 25))
    quotes = await _call(get_client().search(query, limit))
    out = []
    for q in quotes:
        symbol = q.get("symbol", "")
        if q.get("exchange") != "JKT" or not symbol.endswith(".JK"):
            continue
        if q.get("quoteType") != "EQUITY":
            continue
        out.append(
            {
                "code": code(symbol),
                "name": q.get("longname") or q.get("shortname"),
                "sector": q.get("sectorDisp") or q.get("sector"),
                "industry": q.get("industryDisp") or q.get("industry"),
            }
        )
        if len(out) >= limit:
            break
    return out


@mcp.tool(annotations=READ_ONLY)
async def get_quote(ticker: str) -> dict[str, Any]:
    """Latest delayed price, daily change, volume and 52-week range for one IDX stock."""
    symbol = _ticker(ticker)
    chart = await _call(get_client().chart(symbol, "1mo", "1d"))
    meta = chart.get("meta") or {}
    try:
        snap = _snapshot(chart)
    except DataError as exc:
        raise ToolError(f"{code(symbol)}: {exc}") from exc
    return {"code": code(symbol), "name": meta.get("longName") or meta.get("shortName"),
            **snap, "source": SOURCE}


@mcp.tool(annotations=READ_ONLY)
async def get_price_history(
    ticker: str,
    period: Literal["1mo", "3mo", "6mo", "1y", "2y", "5y"] = "3mo",
    interval: Literal["1d", "1wk", "1mo"] = "1d",
) -> dict[str, Any]:
    """Daily, weekly or monthly OHLCV bars for one IDX stock (at most 260 most recent bars)."""
    symbol = _ticker(ticker)
    chart = await _call(get_client().chart(symbol, period, interval))
    bars = _bars(chart)[-260:]
    return {
        "code": code(symbol),
        "period": period,
        "interval": interval,
        "bars": [
            {
                "date": datetime.fromtimestamp(b["ts"], UTC).astimezone(WIB).date().isoformat(),
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": b["volume"],
            }
            for b in bars
        ],
        "source": SOURCE,
    }


@mcp.tool(annotations=READ_ONLY)
async def get_technical_indicators(ticker: str) -> dict[str, Any]:
    """SMA 20/50/200, RSI 14, MACD (12, 26, 9) and recent returns, computed from daily closes.

    The trend fields only state where the price sits relative to its moving averages;
    they are not trading signals.
    """
    symbol = _ticker(ticker)
    chart = await _call(get_client().chart(symbol, "2y", "1d"))
    closes = [b["close"] for b in _bars(chart)]
    if len(closes) < 30:
        raise ToolError(f"{code(symbol)}: not enough price history ({len(closes)} days).")
    last = closes[-1]
    sma = {p: indicators.sma(closes, p) for p in (20, 50, 200)}
    macd = indicators.macd(closes)
    year = closes[-252:]

    def above(p: int) -> bool | None:
        return None if sma[p] is None else last > sma[p]

    return {
        "code": code(symbol),
        "last_close": last,
        "days_of_data": len(closes),
        "sma_20": _round(sma[20]),
        "sma_50": _round(sma[50]),
        "sma_200": _round(sma[200]),
        "rsi_14": _round(indicators.rsi(closes, 14)),
        "macd": None if macd is None else {k: _round(v, 3) for k, v in macd.items()},
        "return_pct": {
            "1w": _round(indicators.pct_change(closes, 5)),
            "1m": _round(indicators.pct_change(closes, 21)),
            "3m": _round(indicators.pct_change(closes, 63)),
            "1y": _round(indicators.pct_change(closes, 252)),
        },
        "high_1y": max(year),
        "low_1y": min(year),
        "price_above_sma_50": above(50),
        "price_above_sma_200": above(200),
        "sma_50_above_sma_200": (
            None if sma[50] is None or sma[200] is None else sma[50] > sma[200]
        ),
        "source": SOURCE,
    }


_FUNDAMENTAL_MODULES = [
    "price",
    "summaryDetail",
    "defaultKeyStatistics",
    "financialData",
    "assetProfile",
]


def _fundamentals(symbol: str, data: dict[str, Any]) -> dict[str, Any]:
    price = data.get("price") or {}
    detail = data.get("summaryDetail") or {}
    stats = data.get("defaultKeyStatistics") or {}
    fin = data.get("financialData") or {}
    profile = data.get("assetProfile") or {}

    def pct(v: Any) -> float | None:
        v = _raw(v)
        return None if v is None else round(v * 100, 2)

    summary = profile.get("longBusinessSummary")
    if summary and len(summary) > 600:
        summary = summary[:600].rsplit(" ", 1)[0] + "..."
    return {
        "code": code(symbol),
        "name": price.get("longName") or price.get("shortName"),
        "sector": profile.get("sectorDisp") or profile.get("sector"),
        "industry": profile.get("industryDisp") or profile.get("industry"),
        "currency": price.get("currency"),
        "market_cap": _raw(detail.get("marketCap")),
        "pe_trailing": _round(_raw(detail.get("trailingPE"))),
        "pe_forward": _round(_raw(detail.get("forwardPE"))),
        "price_to_book": _round(_raw(stats.get("priceToBook"))),
        "eps_trailing": _round(_raw(stats.get("trailingEps"))),
        "book_value_per_share": _round(_raw(stats.get("bookValue"))),
        "dividend_yield_pct": pct(detail.get("dividendYield")),
        "payout_ratio_pct": pct(detail.get("payoutRatio")),
        "roe_pct": pct(fin.get("returnOnEquity")),
        "roa_pct": pct(fin.get("returnOnAssets")),
        "profit_margin_pct": pct(fin.get("profitMargins")),
        "revenue_growth_pct": pct(fin.get("revenueGrowth")),
        "earnings_growth_pct": pct(fin.get("earningsGrowth")),
        "debt_to_equity": _round(_raw(fin.get("debtToEquity"))),
        "total_revenue": _raw(fin.get("totalRevenue")),
        "employees": profile.get("fullTimeEmployees"),
        "website": profile.get("website"),
        "business_summary": summary,
        "note": "Metrics Yahoo does not report for this company are null, not estimated.",
        "source": SOURCE,
    }


@mcp.tool(annotations=READ_ONLY)
async def get_fundamentals(ticker: str) -> dict[str, Any]:
    """Valuation and profitability for one IDX stock: market cap, P/E, P/BV, EPS, dividend
    yield, ROE, ROA, margins, growth, debt-to-equity and a short business profile."""
    symbol = _ticker(ticker)
    data = await _call(get_client().quote_summary(symbol, _FUNDAMENTAL_MODULES))
    return _fundamentals(symbol, data)


@mcp.tool(annotations=READ_ONLY)
async def get_index(name: str = "IHSG") -> dict[str, Any]:
    """Level and change of an IDX index: IHSG (Jakarta Composite) or LQ45."""
    try:
        symbol = index_symbol(name)
    except TickerError as exc:
        raise ToolError(str(exc)) from exc
    chart = await _call(get_client().chart(symbol, "3mo", "1d"))
    closes = [b["close"] for b in _bars(chart)]
    try:
        snap = _snapshot(chart)
    except DataError as exc:
        raise ToolError(f"{name}: {exc}") from exc
    return {
        "index": name.upper(),
        "symbol": symbol,
        **snap,
        "return_pct": {
            "1w": _round(indicators.pct_change(closes, 5)),
            "1m": _round(indicators.pct_change(closes, 21)),
        },
        "source": SOURCE,
    }


@mcp.tool(annotations=READ_ONLY)
async def compare_stocks(tickers: list[str]) -> dict[str, Any]:
    """Side-by-side price and key fundamentals for 2 to 5 IDX stocks."""
    if not 2 <= len(tickers) <= MAX_COMPARE:
        raise ToolError(f"Give between 2 and {MAX_COMPARE} stock codes.")
    symbols = list(dict.fromkeys(_ticker(t) for t in tickers))
    client = get_client()

    async def one(symbol: str) -> dict[str, Any]:
        try:
            chart, summary = await asyncio.gather(
                client.chart(symbol, "1mo", "1d"),
                client.quote_summary(symbol, _FUNDAMENTAL_MODULES),
            )
            f = _fundamentals(symbol, summary)
            s = _snapshot(chart)
        except (DataError, httpx.HTTPError) as exc:
            return {"code": code(symbol), "error": str(exc)}
        keep = (
            "name", "sector", "market_cap", "pe_trailing", "price_to_book",
            "dividend_yield_pct", "roe_pct", "debt_to_equity",
        )
        return {
            "code": code(symbol),
            "price": s["price"],
            "change_pct": s["change_pct"],
            **{k: f[k] for k in keep},
        }

    rows = await asyncio.gather(*(one(s) for s in symbols))
    return {"stocks": list(rows), "source": SOURCE}


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
