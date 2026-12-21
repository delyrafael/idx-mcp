import pytest

from idx_mcp.tickers import TickerError, code, index_symbol, normalize


@pytest.mark.parametrize("raw", ["bbca", "BBCA", " BBCA ", "BBCA.JK", "bbca.jk"])
def test_normalize_accepts_common_forms(raw):
    assert normalize(raw) == "BBCA.JK"


@pytest.mark.parametrize("raw", ["", "XX", "BBCAA", "BBC1", "AAPL.US", "^JKSE"])
def test_normalize_rejects_non_idx_codes(raw):
    with pytest.raises(TickerError):
        normalize(raw)


def test_code_strips_suffix():
    assert code("TLKM.JK") == "TLKM"
    assert code("^JKSE") == "^JKSE"


@pytest.mark.parametrize("name,symbol", [("IHSG", "^JKSE"), ("ihsg", "^JKSE"),
                                         ("^JKSE", "^JKSE"), ("lq45", "^JKLQ45")])
def test_index_aliases(name, symbol):
    assert index_symbol(name) == symbol


def test_unknown_index():
    with pytest.raises(TickerError):
        index_symbol("NIKKEI")
