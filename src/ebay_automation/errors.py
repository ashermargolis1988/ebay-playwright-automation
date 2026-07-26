"""Framework-specific errors with actionable, sanitized diagnostics."""

from __future__ import annotations

from ebay_automation.models import ChallengeDetails


class AutomationError(RuntimeError):
    """Base error for safe, actionable automation failures."""


class AuthenticationError(AutomationError):
    """Raised when authentication cannot complete safely."""


class SearchError(AutomationError):
    """Raised when a search cannot be submitted or verified safely."""


class VariantSelectionError(AutomationError):
    """Raised when required item options cannot be selected safely."""


class ItemUnavailableError(AutomationError):
    """Raised when eBay reports that an item cannot be purchased."""


class AddToCartError(AutomationError):
    """Raised when an add-to-cart action cannot be verified."""


class CartTotalError(AutomationError):
    """Raised when the displayed cart subtotal cannot be read safely."""


class ChallengeDetectedError(AutomationError):
    """Raised when eBay requests human or security verification."""

    def __init__(self, details: ChallengeDetails) -> None:
        self.details = details
        super().__init__(
            f"eBay challenge detected ({details.reason}) at {details.url}; "
            "automation stopped without attempting a bypass."
        )
