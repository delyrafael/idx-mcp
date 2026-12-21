"""Tool behaviour against a fake data client (no network)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from idx_mcp import server
from idx_mcp.yahoo import DataError


def ts(day: int) -> int:
    # 16:00 WIB = 09:00 UTC on 2026-12-<day>
    return int(datetime(2026, 12, day, 9, tzinfo=UTC).timestamp())


def chart(closes: list[float | None], market_day: int | None = None, **meta) -> dict:
    stamps = [ts(1 + i) for i in range(len(closes))]
    return {
        "meta": {
            "regularMarketPrice": meta.pop("price", next(c for c in reversed(closes) if c)),
            "regularMarketTime": ts(market_day) if market_day else stamps[-1],
            "longName": "PT Contoh Tbk",
            "currency": "IDR",
            **meta,
        },
        "timestamp": stamps,
        "indicators": {"quote": [{
            "open": closes, "high": closes, "low": closes, "close": closes,
            "volume": [1000] * len(closes),
        }]},
    }


class FakeClient:
    def __init__(self, charts=None, summary=None, search=None, fail=False):
        self.charts = charts or {}
        self.summary = summary or {}
        self.results = search or []
        self.fail = fail
        self.calls: list[tuple] = []

    async def chart(self, symbol, range_, interval):
        self.calls.append(("chart", symbol, range_, interval))
        if self.fail or symbol not in self.charts:
            raise DataError(f"No price data for {symbol}.")
        return self.charts[symbol]

    async def quote_summary(self, symbol, modules):
        self.calls.append(("summary", symbol))
        if self.fail or symbol not in self.summary:
            raise DataError(f"No fundamentals for {symbol}.")
        return self.summary[symbol]

    async def search(self, query, limit):
        return self.results


@pytest.fixture
def use():
    def _set(client):
        server.set_client(client)
        return client
    yield _set
    server.set_client(None)


async def call(name: str, args: dict):
    result = await server.mcp.call_tool(name, args)
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


async def test_quote_change_against_previous_day(use):
    use(FakeClient(charts={"BBCA.JK": chart([100, 102, 105])}))
    out = await call("get_quote", {"ticker": "bbca"})
    assert out["code"] == "BBCA"
    assert out["price"] == 105
    assert out["previous_close"] == 102
    assert out["change_pct"] == pytest.approx(2.94, abs=0.01)
    assert out["as_of"].endswith("+07:00")
    assert "Not financial advice" in out["source"]


async def test_quote_when_today_bar_not_published_yet(use):
    # Market time is a day after the last bar: the last bar is the previous close.
    use(FakeClient(charts={"BBCA.JK": chart([100, 102], market_day=3, price=110)}))
    out = await call("get_quote", {"ticker": "BBCA"})
    assert out["previous_close"] == 102
    assert out["change"] == 8


async def test_invalid_ticker_is_rejected_before_network(use):
    client = use(FakeClient())
    with pytest.raises(server.ToolError, match="not an IDX stock code"):
        await server.mcp.call_tool("get_quote", {"ticker": "AAPL.US"})
    assert client.calls == []


async def test_upstream_error_becomes_tool_error(use):
    use(FakeClient(fail=True))
    with pytest.raises(server.ToolError, match="No price data"):
        await server.mcp.call_tool("get_quote", {"ticker": "ZZZZ"})


async def test_history_skips_missing_bars_and_uses_wib_dates(use):
    use(FakeClient(charts={"TLKM.JK": chart([10, None, 12])}))
    out = await call("get_price_history", {"ticker": "TLKM", "period": "1mo"})
    assert [b["close"] for b in out["bars"]] == [10, 12]
    assert out["bars"][0]["date"] == "2026-12-01"


async def test_technical_indicators_need_history(use):
    use(FakeClient(charts={"BBRI.JK": chart([float(i) for i in range(1, 11)])}))
    with pytest.raises(server.ToolError, match="not enough price history"):
        await server.mcp.call_tool("get_technical_indicators", {"ticker": "BBRI"})


async def test_technical_indicators_values(use):
    closes = [float(i) for i in range(1, 31)]
    use(FakeClient(charts={"BBRI.JK": chart(closes)}))
    out = await call("get_technical_indicators", {"ticker": "BBRI"})
    assert out["sma_20"] == pytest.approx(20.5)
    assert out["sma_200"] is None
    assert out["price_above_sma_200"] is None
    assert out["rsi_14"] == 100.0
    assert out["high_1y"] == 30 and out["low_1y"] == 1


def summary(pe=12.3, roe=0.212):
    return {
        "price": {"longName": "PT Bank Central Asia Tbk", "currency": "IDR"},
        "summaryDetail": {"marketCap": {"raw": 7.3e14}, "trailingPE": {"raw": pe},
                          "dividendYield": {"raw": 0.0604}},
        "defaultKeyStatistics": {"priceToBook": {"raw": 2.58}},
        "financialData": {"returnOnEquity": {"raw": roe}},
        "assetProfile": {"sectorDisp": "Financial Services", "longBusinessSummary": "x " * 400},
    }


async def test_fundamentals_unwraps_and_converts_percent(use):
    use(FakeClient(summary={"BBCA.JK": summary()}))
    out = await call("get_fundamentals", {"ticker": "BBCA"})
    assert out["pe_trailing"] == 12.3
    assert out["roe_pct"] == 21.2
    assert out["dividend_yield_pct"] == 6.04
    assert out["debt_to_equity"] is None
    assert len(out["business_summary"]) <= 603


async def test_compare_keeps_going_when_one_stock_fails(use):
    use(FakeClient(charts={"BBCA.JK": chart([1, 2])}, summary={"BBCA.JK": summary()}))
    out = await call("compare_stocks", {"tickers": ["BBCA", "BBRI", "bbca"]})
    codes = [s["code"] for s in out["stocks"]]
    assert codes == ["BBCA", "BBRI"]  # duplicates removed, order kept
    assert out["stocks"][0]["roe_pct"] == 21.2
    assert "error" in out["stocks"][1]


async def test_compare_bounds(use):
    use(FakeClient())
    with pytest.raises(server.ToolError, match="between 2 and 5"):
        await server.mcp.call_tool("compare_stocks", {"tickers": ["BBCA"]})


async def test_search_keeps_only_idx_equities(use):
    use(FakeClient(search=[
        {"symbol": "BBRI.JK", "exchange": "JKT", "quoteType": "EQUITY", "longname": "BRI"},
        {"symbol": "BKRKY", "exchange": "PNK", "quoteType": "EQUITY"},
        {"symbol": "^JKSE", "exchange": "JKT", "quoteType": "INDEX"},
    ]))
    result = await server.mcp.call_tool("search_stocks", {"query": "bank rakyat"})
    rows = [json.loads(c.text) for c in result.content]
    assert rows == [{"code": "BBRI", "name": "BRI", "sector": None, "industry": None}]


async def test_index_alias(use):
    use(FakeClient(charts={"^JKSE": chart([5000, 5100])}))
    out = await call("get_index", {"name": "ihsg"})
    assert out["symbol"] == "^JKSE"
    assert out["change"] == 100


async def test_every_tool_is_read_only():
    tools = await server.mcp.list_tools()
    assert len(tools) == 7
    assert all(t.annotations and t.annotations.read_only_hint for t in tools)
