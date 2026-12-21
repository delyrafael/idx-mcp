"""Smoke tests against the real Yahoo Finance endpoints.

Skipped by default. Run with: pytest -m live
"""

from __future__ import annotations

import json

import pytest

from idx_mcp import server

pytestmark = pytest.mark.live


@pytest.fixture(autouse=True)
async def fresh_client():
    server.set_client(None)
    yield
    await server.get_client().aclose()
    server.set_client(None)


async def call(name, args):
    result = await server.mcp.call_tool(name, args)
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


async def test_live_quote():
    out = await call("get_quote", {"ticker": "BBCA"})
    assert out["currency"] == "IDR" and out["price"] > 0


async def test_live_fundamentals():
    out = await call("get_fundamentals", {"ticker": "TLKM"})
    assert out["name"] and out["market_cap"]


async def test_live_indicators():
    out = await call("get_technical_indicators", {"ticker": "BBRI"})
    assert 0 <= out["rsi_14"] <= 100 and out["sma_200"] is not None


async def test_live_index():
    out = await call("get_index", {"name": "IHSG"})
    assert out["price"] > 0
