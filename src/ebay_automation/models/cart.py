"""Immutable evidence from one add-to-cart operation."""

from __future__ import annotations

from dataclasses import dataclass

from ebay_automation.models.variant import ItemConfiguration


@dataclass(frozen=True, slots=True)
class AddToCartResult:
    """Structured proof that one canonical item was accepted by the cart.

    Cart counts may be unavailable on some eBay layouts. In that case
    ``evidence`` records the visible confirmation used instead.
    """

    item_url: str
    configuration: ItemConfiguration
    cart_count_before: int | None
    cart_count_after: int | None
    evidence: str

    def __post_init__(self) -> None:
        if not self.item_url.startswith(("https://", "http://")):
            raise ValueError("Add-to-cart result requires an absolute item URL.")
        if self.cart_count_before is not None and self.cart_count_before < 0:
            raise ValueError("Cart count before must not be negative.")
        if self.cart_count_after is not None and self.cart_count_after < 0:
            raise ValueError("Cart count after must not be negative.")
        if not self.evidence.strip():
            raise ValueError("Add-to-cart evidence must not be blank.")
