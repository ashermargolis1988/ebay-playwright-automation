"""Strict locale-aware parsing for displayed eBay monetary values."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum


class PriceParseError(ValueError):
    """Raised when displayed price text cannot be interpreted safely."""


class UnsupportedCurrencyError(PriceParseError):
    """Raised for unsupported or conflicting currency information."""


class PriceRangePolicy(str, Enum):
    """Select which endpoint represents a displayed price range."""

    LOWER = "lower"
    UPPER = "upper"
    REJECT = "reject"


@dataclass(frozen=True, slots=True)
class _CurrencyFormat:
    decimal_separator: str
    grouping_separator: str


_CURRENCY_FORMATS = {
    "USD": _CurrencyFormat(decimal_separator=".", grouping_separator=","),
    "EUR": _CurrencyFormat(decimal_separator=",", grouping_separator="."),
    "GBP": _CurrencyFormat(decimal_separator=".", grouping_separator=","),
}
_CURRENCY_PATTERNS = {
    "USD": re.compile(r"(?<![A-Z])US\s*\$|(?<![A-Z])USD(?![A-Z])|\$", re.I),
    "EUR": re.compile(r"(?<![A-Z])EUR(?![A-Z])|€", re.I),
    "GBP": re.compile(r"(?<![A-Z])GBP(?![A-Z])|£", re.I),
}
_NUMBER_PATTERN = re.compile(r"(?<!\d)\d(?:[\d\s.,]*\d)?")
_RANGE_CONNECTOR = re.compile(r"(?:to|[-–—])", re.I)
_NORMALIZED_SPACES = str.maketrans({"\u00a0": " ", "\u202f": " "})


def parse_price(
    text: str,
    *,
    currency: str = "USD",
    range_policy: PriceRangePolicy = PriceRangePolicy.UPPER,
) -> Decimal:
    """Return a comparable price without ever converting through ``float``.

    A price range uses its upper endpoint by default. This conservative policy
    prevents an item from being accepted merely because the lower end of its
    displayed range is within the search budget.

    Args:
        text: Displayed price text such as ``"US $220.00"``.
        currency: Expected ISO currency code.
        range_policy: Which endpoint to use when eBay displays a range.

    Returns:
        A finite non-negative :class:`~decimal.Decimal`.

    Raises:
        PriceParseError: If the text is missing, ambiguous, or malformed.
        UnsupportedCurrencyError: If currency information conflicts.
    """

    normalized = _normalize_text(text)
    currency_code = _normalize_currency(currency)
    policy = _normalize_range_policy(range_policy)
    _validate_detected_currency(normalized, currency_code)

    # Extract at most two numbers. Extra text is validated below rather than
    # silently ignored (for example "or Best Offer").
    matches = list(_NUMBER_PATTERN.finditer(normalized))
    if not matches:
        raise PriceParseError("Price text does not contain a monetary value.")
    if len(matches) > 2:
        raise PriceParseError("Price text contains more than two numeric values.")

    values = tuple(
        _parse_numeric_value(match.group(0), currency_code)
        for match in matches
    )
    residual = _residual_text(normalized)

    if len(values) == 1:
        if residual:
            raise PriceParseError(
                f"Price text contains unsupported content: {residual!r}."
            )
        return values[0]

    if not _RANGE_CONNECTOR.fullmatch(residual):
        raise PriceParseError("Two prices require a supported range connector.")
    lower, upper = values
    if lower > upper:
        raise PriceParseError("Price range lower endpoint exceeds upper endpoint.")
    if policy is PriceRangePolicy.REJECT:
        raise PriceParseError("Price ranges are disabled by the selected policy.")
    if policy is PriceRangePolicy.LOWER:
        return lower
    return upper


def _normalize_text(text: str) -> str:
    """Normalize non-breaking whitespace without changing monetary symbols."""

    if not isinstance(text, str) or not text.strip():
        raise PriceParseError("Price text must be a non-empty string.")
    return " ".join(text.translate(_NORMALIZED_SPACES).split())


def _normalize_currency(currency: str) -> str:
    """Validate and normalize the supported ISO currency code."""

    if not isinstance(currency, str) or not currency.strip():
        raise UnsupportedCurrencyError(
            "Currency must be a non-empty ISO currency code."
        )
    normalized = currency.strip().upper()
    if normalized not in _CURRENCY_FORMATS:
        supported = ", ".join(sorted(_CURRENCY_FORMATS))
        raise UnsupportedCurrencyError(
            f"Unsupported currency {normalized!r}. Supported currencies: {supported}."
        )
    return normalized


def _normalize_range_policy(
    policy: PriceRangePolicy,
) -> PriceRangePolicy:
    """Reject arbitrary strings so range behavior is always explicit."""

    if isinstance(policy, PriceRangePolicy):
        return policy
    raise PriceParseError("range_policy must be a PriceRangePolicy value.")


def _validate_detected_currency(text: str, expected: str) -> None:
    """Reject mixed currencies or a symbol that conflicts with configuration."""

    detected = {
        currency
        for currency, pattern in _CURRENCY_PATTERNS.items()
        if pattern.search(text)
    }
    if len(detected) > 1:
        found = ", ".join(sorted(detected))
        raise UnsupportedCurrencyError(
            f"Price text contains conflicting currencies: {found}."
        )
    if detected and expected not in detected:
        actual = next(iter(detected))
        raise UnsupportedCurrencyError(
            f"Expected currency {expected}, but price text uses {actual}."
        )


def _parse_numeric_value(token: str, currency: str) -> Decimal:
    """Parse one locale-formatted numeric token directly into Decimal."""

    format_spec = _CURRENCY_FORMATS[currency]
    normalized = token.strip()
    decimal_separator = format_spec.decimal_separator
    if normalized.count(decimal_separator) > 1:
        raise PriceParseError(
            f"Malformed {currency} decimal separators in {token!r}."
        )

    if decimal_separator in normalized:
        integer_part, fraction = normalized.rsplit(decimal_separator, 1)
        if not fraction.isdecimal() or len(fraction) not in {1, 2}:
            raise PriceParseError(
                f"Malformed {currency} fractional digits in {token!r}."
            )
    else:
        integer_part = normalized
        fraction = ""

    digits = _normalize_grouped_integer(
        integer_part,
        format_spec.grouping_separator,
        currency,
        token,
    )
    canonical = digits if not fraction else f"{digits}.{fraction}"
    try:
        value = Decimal(canonical)
    except InvalidOperation as exc:
        raise PriceParseError(f"Malformed monetary value {token!r}.") from exc
    if not value.is_finite() or value < Decimal("0"):
        raise PriceParseError("Price must be finite and non-negative.")
    return value


def _normalize_grouped_integer(
    integer_part: str,
    grouping_separator: str,
    currency: str,
    original: str,
) -> str:
    """Validate thousands grouping and return only integer digits."""

    uses_symbol_grouping = grouping_separator in integer_part
    uses_space_grouping = " " in integer_part
    if uses_symbol_grouping and uses_space_grouping:
        raise PriceParseError(
            f"Mixed {currency} grouping separators in {original!r}."
        )

    if uses_symbol_grouping:
        groups = integer_part.split(grouping_separator)
    elif uses_space_grouping:
        groups = integer_part.split(" ")
    else:
        if not integer_part.isdecimal():
            raise PriceParseError(f"Malformed monetary value {original!r}.")
        return integer_part

    if (
        not groups
        or not groups[0].isdecimal()
        or not 1 <= len(groups[0]) <= 3
        or any(not group.isdecimal() or len(group) != 3 for group in groups[1:])
    ):
        raise PriceParseError(
            f"Malformed {currency} digit grouping in {original!r}."
        )
    return "".join(groups)


def _residual_text(text: str) -> str:
    """Return unparsed text after removing recognized currencies and numbers."""

    residual = text
    for pattern in _CURRENCY_PATTERNS.values():
        residual = pattern.sub(" ", residual)
    residual = _NUMBER_PATTERN.sub(" ", residual)
    return " ".join(residual.split())
