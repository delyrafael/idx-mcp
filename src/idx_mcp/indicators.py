"""Technical indicators computed from closing prices.

Pure functions with no dependencies, so the numbers an LLM sees come from
code and can be tested, not from the model.
"""

from __future__ import annotations

from collections.abc import Sequence


def sma(values: Sequence[float], period: int) -> float | None:
    if period <= 0 or len(values) < period:
        return None
    return sum(values[-period:]) / period


def ema_series(values: Sequence[float], period: int) -> list[float]:
    """EMA seeded with the SMA of the first ``period`` values.

    Returns one value per input from index ``period - 1`` onwards.
    """
    if period <= 0 or len(values) < period:
        return []
    k = 2 / (period + 1)
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def rsi(values: Sequence[float], period: int = 14) -> float | None:
    """Wilder's RSI."""
    if len(values) <= period:
        return None
    gains, losses = [], []
    for prev, cur in zip(values[:-1], values[1:], strict=True):
        change = cur - prev
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for g, loss in zip(gains[period:], losses[period:], strict=True):
        avg_gain = (avg_gain * (period - 1) + g) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100 - 100 / (1 + rs)


def macd(
    values: Sequence[float], fast: int = 12, slow: int = 26, signal: int = 9
) -> dict[str, float] | None:
    """MACD line, signal line and histogram for the latest bar."""
    if len(values) < slow + signal - 1:
        return None
    fast_ema = ema_series(values, fast)
    slow_ema = ema_series(values, slow)
    # Align: slow EMA starts (slow - fast) bars later than the fast EMA.
    offset = slow - fast
    line = [f - s for f, s in zip(fast_ema[offset:], slow_ema, strict=True)]
    sig = ema_series(line, signal)
    if not sig:
        return None
    return {"macd": line[-1], "signal": sig[-1], "histogram": line[-1] - sig[-1]}


def pct_change(values: Sequence[float], bars: int) -> float | None:
    if len(values) <= bars or values[-1 - bars] == 0:
        return None
    return (values[-1] / values[-1 - bars] - 1) * 100
