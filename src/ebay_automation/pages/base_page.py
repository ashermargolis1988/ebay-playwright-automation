"""Shared state for page objects."""

from __future__ import annotations

import logging

from playwright.sync_api import Page

from ebay_automation.config import Settings
from ebay_automation.errors import ChallengeDetectedError
from ebay_automation.utils import ChallengeDetector

_LOGGER = logging.getLogger(__name__)


class BasePage:
    """Share browser state and challenge handling across all page objects.

    The class intentionally contains no eBay selectors. Concrete page objects
    own selectors for their specific page, which keeps responsibilities clear.
    """

    def __init__(self, page: Page, settings: Settings) -> None:
        """Store the shared Playwright tab and immutable runtime settings."""

        self.page = page
        self.settings = settings

    def _raise_if_challenge(self) -> None:
        """Stop safely when eBay requests human or security verification."""

        details = ChallengeDetector(
            self.page,
            timeout_ms=min(self.settings.action_timeout_ms, 2_000),
        ).detect()
        if details is not None:
            _LOGGER.warning(
                "eBay challenge detected: reason=%s title=%r url=%s",
                details.reason,
                details.title,
                details.url,
            )
            raise ChallengeDetectedError(details)
