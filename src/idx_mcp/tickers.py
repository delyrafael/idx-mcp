"""Ticker normalisation for the Indonesia Stock Exchange (IDX)."""

from __future__ import annotations

import re

SUFFIX = ".JK"

# Index aliases accepted by get_index, mapped to Yahoo Finance symbols.
INDEXES: dict[str, str] = {
    "IHSG": "^JKSE",
    "COMPOSITE": "^JKSE",
    "JKSE": "^JKSE",
    "LQ45": "^JKLQ45",
}

_CODE = re.compile(r"^[A-Z]{4}$")


class TickerError(ValueError):
    """Raised when input cannot be read as an IDX stock code."""


def normalize(ticker: str) -> str:
    """Turn ``bbca``, ``BBCA`` or ``BBCA.JK`` into ``BBCA.JK``.

    IDX stock codes are four letters. Anything else is rejected before a
    network call is made.
    """
    raw = ticker.strip().upper()
    if raw.endswith(SUFFIX):
        raw = raw[: -len(SUFFIX)]
    if not _CODE.match(raw):
        raise TickerError(
            f"'{ticker}' is not an IDX stock code. Use four letters, e.g. BBCA or BBCA.JK."
        )
    return raw + SUFFIX


def code(symbol: str) -> str:
    """``BBCA.JK`` -> ``BBCA``."""
    return symbol[: -len(SUFFIX)] if symbol.endswith(SUFFIX) else symbol


def index_symbol(name: str) -> str:
    key = name.strip().upper().lstrip("^")
    if key not in INDEXES:
        known = ", ".join(sorted({"IHSG", "LQ45"}))
        raise TickerError(f"Unknown index '{name}'. Supported: {known}.")
    return INDEXES[key]
