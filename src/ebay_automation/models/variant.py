"""Immutable item-variant selection models."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class VariantOption:
    """One size/color value discovered in a product control.

    ``value`` is used for browser interaction, while ``label`` is the readable
    value stored in logs and evidence.
    """

    value: str
    label: str
    enabled: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.value, str) or not self.value.strip():
            raise ValueError("Variant option value must not be blank.")
        if not isinstance(self.label, str) or not self.label.strip():
            raise ValueError("Variant option label must not be blank.")
        if not isinstance(self.enabled, bool):
            raise ValueError("Variant option enabled must be a boolean.")


@dataclass(frozen=True, slots=True)
class ItemConfiguration:
    """The verified configuration selected for one cart item.

    Quantity is deliberately fixed to one so each returned URL represents one
    item in ``budget_per_item * items_count``.
    """

    variants: tuple[tuple[str, str], ...]
    quantity: int = 1

    def __post_init__(self) -> None:
        if type(self.quantity) is not int or self.quantity != 1:
            raise ValueError("Item quantity must be the integer 1.")
        names = [name for name, _ in self.variants]
        if len(names) != len(set(names)):
            raise ValueError("Item configuration contains duplicate variant names.")
        if any(
            not name.strip() or not value.strip()
            for name, value in self.variants
        ):
            raise ValueError("Selected variant names and values must not be blank.")

    def as_dict(self) -> dict[str, str]:
        """Return selected variants as a convenient presentation-only mapping."""

        return dict(self.variants)
