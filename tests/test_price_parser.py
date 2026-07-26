"""Focused tests for the money formats used by the shopping flow."""

from __future__ import annotations

from decimal import Decimal

import pytest

from ebay_automation.utils import (
    PriceParseError,
    UnsupportedCurrencyError,
    parse_price,
)

pytestmark = [pytest.mark.unit, pytest.mark.search]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$220.00", Decimal("220.00")),
        ("US $1,234.56", Decimal("1234.56")),
        ("$1.32 to $2.65", Decimal("2.65")),
    ],
)
def test_parses_ebay_price_formats(text: str, expected: Decimal) -> None:
    assert parse_price(text, currency="USD") == expected


def test_preserves_the_exact_budget_boundary() -> None:
    price = parse_price("$220.00", currency="USD")

    assert price == Decimal("220.00")
    assert price.as_tuple().exponent == -2


@pytest.mark.parametrize("text", ["N/A", "From $20.00"])
def test_rejects_ambiguous_or_missing_prices(text: str) -> None:
    with pytest.raises(PriceParseError):
        parse_price(text, currency="USD")


def test_rejects_a_conflicting_currency() -> None:
    with pytest.raises(UnsupportedCurrencyError):
        parse_price("EUR 20,00", currency="USD")
