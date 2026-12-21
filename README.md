# idx-mcp

An [MCP](https://modelcontextprotocol.io) server that gives AI assistants market data for stocks
listed on the **Indonesia Stock Exchange (IDX / BEI)**: quotes, price history, technical
indicators, fundamentals and the IHSG and LQ45 indexes.

Ask Claude (or any MCP client) things like *"Bandingkan BBCA, BBRI dan BMRI dari sisi valuasi"*
or *"Bagaimana posisi TLKM terhadap SMA 200?"* and it answers from live (delayed) data instead
of from memory.

```text
> get_technical_indicators("BBRI")
{
  "code": "BBRI", "last_close": 2990.0, "days_of_data": 474,
  "sma_20": 3019.0, "sma_50": 2946.8, "sma_200": 3111.1,
  "rsi_14": 50.21,
  "macd": {"macd": -15.899, "signal": -6.288, "histogram": -9.611},
  "return_pct": {"1w": 3.46, "1m": -2.92, "3m": -6.27, "1y": -19.41},
  "price_above_sma_50": true, "price_above_sma_200": false,
  "source": "Yahoo Finance (unofficial, delayed). Not financial advice."
}
```

## Tools

| Tool | What it returns |
|---|---|
| `search_stocks(query, limit)` | IDX stocks matching a company name or code, with sector and industry |
| `get_quote(ticker)` | Last price, change against the previous close, volume, day and 52-week range |
| `get_price_history(ticker, period, interval)` | OHLCV bars (1d / 1wk / 1mo, up to 5 years, at most 260 bars) |
| `get_technical_indicators(ticker)` | SMA 20/50/200, RSI 14, MACD (12, 26, 9), 1w/1m/3m/1y returns, 1-year high and low |
| `get_fundamentals(ticker)` | Market cap, P/E, P/BV, EPS, dividend yield, payout, ROE, ROA, margins, growth, DER, business profile |
| `get_index(name)` | IHSG or LQ45 level, change and 1w/1m returns |
| `compare_stocks(tickers)` | Price and key fundamentals for 2 to 5 stocks side by side |

Tickers are four-letter IDX codes; `bbca`, `BBCA` and `BBCA.JK` all work. Invalid codes are
rejected before any network call. All tools are marked read-only.

## Install

Requires Python 3.11+.

```bash
git clone https://github.com/delyrafael/idx-mcp
cd idx-mcp
uv sync            # or: python -m venv .venv && .venv/bin/pip install -e .
```

### Claude Code

```bash
claude mcp add idx -- uv --directory /path/to/idx-mcp run idx-mcp
```

### Claude Desktop

Add to `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "idx": {
      "command": "uv",
      "args": ["--directory", "/path/to/idx-mcp", "run", "idx-mcp"]
    }
  }
}
```

No API key is needed.

## Design notes

- **Numbers come from code, not the model.** Indicators are computed in
  [`indicators.py`](src/idx_mcp/indicators.py) from daily closes (RSI uses Wilder's smoothing,
  checked against the textbook example), so the assistant only interprets them.
- **No advice by construction.** The server instructions tell the model to treat output as
  information, every response carries a "not financial advice" source note, trend fields only
  state where price sits relative to its moving averages, and analyst ratings and price
  targets are deliberately left out.
- **Missing means null.** Metrics Yahoo does not report for a company come back as `null`, never
  estimated.
- **Partial results.** `compare_stocks` still returns the stocks that worked when one fails, with
  the error on that row.
- **Polite to the upstream.** Responses are cached for 60 seconds, 429 and 5xx responses are
  retried with backoff (3 attempts), and the fundamentals session (cookie and crumb) is refreshed
  once on a 401.

## Data source and limits

Data comes from Yahoo Finance's public JSON endpoints. They are **unofficial and undocumented**:
they can change, rate-limit or stop without notice, and IDX prices are **delayed**. The official
IDX website (idx.co.id) blocks automated clients with a bot challenge; this project does not
try to get around it.

Use the output for research and learning only. It is not investment advice, and the data may be
incomplete or out of date.

## Development

```bash
uv sync
uv run pytest              # 43 offline tests: indicators, tickers, HTTP retry/crumb logic, tools
uv run pytest -m live      # 4 smoke tests against the real endpoints
uv run ruff check .
```

Offline tests use a fake data client and [respx](https://lundberg.github.io/respx/) for HTTP,
so they run without network access.

## License

MIT
