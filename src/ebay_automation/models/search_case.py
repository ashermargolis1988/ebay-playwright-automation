"""Data-driven search case model."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True, slots=True)
class SearchCase:
    """One immutable data-driven search scenario loaded from YAML.

    Keeping these values together prevents the test from passing loosely
    related strings and numbers through every layer of the flow.
    """

    case_id: str
    query: str
    max_price: Decimal
    limit: int = 5
    currency: str = "USD"
    enabled: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.case_id, str) or not self.case_id.strip():
            raise ValueError("case_id must not be blank.")
        if not isinstance(self.query, str) or not self.query.strip():
            raise ValueError("query must not be blank.")
        if not isinstance(self.max_price, Decimal):
            raise ValueError("max_price must be a Decimal.")
        if not self.max_price.is_finite() or self.max_price < Decimal("0"):
            raise ValueError("max_price must be a finite, non-negative Decimal.")
        if isinstance(self.limit, bool) or not isinstance(self.limit, int):
            raise ValueError("limit must be an integer.")
        if self.limit <= 0:
            raise ValueError("limit must be greater than zero.")
        if not isinstance(self.currency, str) or not self.currency.strip():
            raise ValueError("currency must not be blank.")
        if not isinstance(self.enabled, bool):
            raise ValueError("enabled must be a boolean.")
