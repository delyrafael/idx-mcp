"""HTTP behaviour of the Yahoo client, with responses mocked by respx."""

from __future__ import annotations

import httpx
import pytest
import respx

from idx_mcp import yahoo
from idx_mcp.yahoo import DataError, YahooClient


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def instant(_):
        return None
    monkeypatch.setattr(yahoo.asyncio, "sleep", instant)


@respx.mock
async def test_chart_retries_on_429_then_succeeds():
    route = respx.get(yahoo.CHART_URL.format(symbol="BBCA.JK")).mock(side_effect=[
        httpx.Response(429),
        httpx.Response(200, json={"chart": {"result": [{"meta": {"symbol": "BBCA.JK"}}]}}),
    ])
    client = YahooClient()
    out = await client.chart("BBCA.JK", "1mo", "1d")
    assert out["meta"]["symbol"] == "BBCA.JK"
    assert route.call_count == 2
    await client.aclose()


@respx.mock
async def test_chart_caches_identical_requests():
    route = respx.get(yahoo.CHART_URL.format(symbol="BBCA.JK")).mock(
        return_value=httpx.Response(200, json={"chart": {"result": [{"meta": {}}]}})
    )
    client = YahooClient()
    await client.chart("BBCA.JK", "1mo", "1d")
    await client.chart("BBCA.JK", "1mo", "1d")
    assert route.call_count == 1
    await client.aclose()


@respx.mock
async def test_chart_not_found():
    respx.get(yahoo.CHART_URL.format(symbol="ZZZZ.JK")).mock(return_value=httpx.Response(404))
    client = YahooClient()
    with pytest.raises(DataError, match="not found"):
        await client.chart("ZZZZ.JK", "1mo", "1d")
    await client.aclose()


@respx.mock
async def test_chart_gives_up_after_three_attempts():
    route = respx.get(yahoo.CHART_URL.format(symbol="BBCA.JK")).mock(
        return_value=httpx.Response(503)
    )
    client = YahooClient()
    with pytest.raises(DataError, match="unavailable"):
        await client.chart("BBCA.JK", "1mo", "1d")
    assert route.call_count == 3
    await client.aclose()


@respx.mock
async def test_quote_summary_refreshes_crumb_once_on_401():
    respx.get(yahoo.COOKIE_URL).mock(return_value=httpx.Response(404))
    crumb = respx.get(yahoo.CRUMB_URL).mock(side_effect=[
        httpx.Response(200, text="old"), httpx.Response(200, text="new"),
    ])
    summary = respx.get(yahoo.SUMMARY_URL.format(symbol="BBCA.JK")).mock(side_effect=[
        httpx.Response(401),
        httpx.Response(200, json={"quoteSummary": {"result": [{"price": {}}]}}),
    ])
    client = YahooClient()
    out = await client.quote_summary("BBCA.JK", ["price"])
    assert out == {"price": {}}
    assert crumb.call_count == 2
    assert summary.calls[-1].request.url.params["crumb"] == "new"
    await client.aclose()


@respx.mock
async def test_quote_summary_rejects_html_crumb():
    respx.get(yahoo.COOKIE_URL).mock(return_value=httpx.Response(404))
    respx.get(yahoo.CRUMB_URL).mock(return_value=httpx.Response(200, text="<html>"))
    client = YahooClient()
    with pytest.raises(DataError, match="session"):
        await client.quote_summary("BBCA.JK", ["price"])
    await client.aclose()


SUMMARY_OK = {"quoteSummary": {"result": [{"price": {}}]}}


def mock_session():
    respx.get(yahoo.COOKIE_URL).mock(return_value=httpx.Response(404))
    respx.get(yahoo.CRUMB_URL).mock(return_value=httpx.Response(200, text="crumb"))


@respx.mock
@pytest.mark.parametrize("status", [429, 503])
async def test_quote_summary_retries_then_succeeds(status):
    mock_session()
    route = respx.get(yahoo.SUMMARY_URL.format(symbol="BBCA.JK")).mock(side_effect=[
        httpx.Response(status), httpx.Response(200, json=SUMMARY_OK),
    ])
    client = YahooClient()
    assert await client.quote_summary("BBCA.JK", ["price"]) == {"price": {}}
    assert route.call_count == 2
    await client.aclose()


@respx.mock
async def test_quote_summary_gives_up_after_three_attempts():
    mock_session()
    route = respx.get(yahoo.SUMMARY_URL.format(symbol="BBCA.JK")).mock(
        return_value=httpx.Response(503)
    )
    client = YahooClient()
    with pytest.raises(DataError, match="unavailable"):
        await client.quote_summary("BBCA.JK", ["price"])
    assert route.call_count == 3
    await client.aclose()


@respx.mock
async def test_quote_summary_caches_per_symbol_and_modules():
    mock_session()
    route = respx.get(yahoo.SUMMARY_URL.format(symbol="BBCA.JK")).mock(
        return_value=httpx.Response(200, json=SUMMARY_OK)
    )
    client = YahooClient()
    await client.quote_summary("BBCA.JK", ["price"])
    await client.quote_summary("BBCA.JK", ["price"])
    assert route.call_count == 1
    await client.quote_summary("BBCA.JK", ["financialData"])
    assert route.call_count == 2
    await client.aclose()
