import pytest

from idx_mcp import indicators as ind


def test_sma():
    assert ind.sma([1, 2, 3, 4, 5], 5) == 3
    assert ind.sma([1, 2, 3, 4, 5], 2) == 4.5
    assert ind.sma([1, 2], 5) is None


def test_ema_seeded_with_sma():
    out = ind.ema_series([1, 2, 3, 4, 5], 3)
    # seed = mean(1,2,3) = 2; k = 0.5 -> 3, then 4
    assert out == [2, 3, 4]


def test_rsi_extremes():
    assert ind.rsi(list(range(1, 30)), 14) == 100.0
    assert ind.rsi(list(range(30, 1, -1)), 14) == pytest.approx(0.0)
    assert ind.rsi([5] * 20, 14) == 50.0
    assert ind.rsi([1, 2, 3], 14) is None


def test_rsi_reference_value():
    # Classic worked example (Wilder, 14 periods): first RSI is about 70.46.
    closes = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84,
              46.08, 45.89, 46.03, 45.61, 46.28, 46.28]
    assert ind.rsi(closes, 14) == pytest.approx(70.46, abs=0.05)


def test_macd_on_flat_series_is_zero():
    out = ind.macd([100.0] * 60)
    assert out == {"macd": 0.0, "signal": 0.0, "histogram": 0.0}


def test_macd_positive_in_uptrend():
    out = ind.macd([float(i) for i in range(1, 80)])
    assert out["macd"] > 0
    assert ind.macd([1.0] * 20) is None


def test_pct_change():
    assert ind.pct_change([100, 110], 1) == pytest.approx(10)
    assert ind.pct_change([100], 1) is None
    assert ind.pct_change([0, 5], 1) is None
