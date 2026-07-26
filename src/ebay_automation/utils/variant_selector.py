"""Seeded selection of enabled product variants."""

from __future__ import annotations

import random
from collections.abc import Sequence

from ebay_automation.errors import VariantSelectionError
from ebay_automation.models import VariantOption


class VariantSelector:
    """Choose only enabled variants using a reproducible private RNG.

    A seed makes failures repeatable while preserving the assignment's random
    choice requirement. The private generator avoids changing global random
    state used by other tests or libraries.
    """

    def __init__(self, seed: int) -> None:
        if isinstance(seed, bool) or not isinstance(seed, int):
            raise ValueError("Variant selection seed must be an integer.")
        self._random = random.Random(seed)

    def choose(
        self,
        name: str,
        options: Sequence[VariantOption],
        *,
        required: bool,
    ) -> VariantOption | None:
        """Choose one enabled option or fail when a required control has none.

        Optional controls return ``None`` when no enabled value exists.
        Required controls raise :class:`VariantSelectionError` instead of
        silently continuing to an Add-to-cart click that eBay would reject.
        """

        normalized_name = name.strip()
        if not normalized_name:
            raise ValueError("Variant name must not be blank.")

        enabled = tuple(option for option in options if option.enabled)
        if not enabled:
            if required:
                raise VariantSelectionError(
                    "No enabled values are available for required "
                    f"variant {normalized_name!r}."
                )
            return None
        return self._random.choice(enabled)
