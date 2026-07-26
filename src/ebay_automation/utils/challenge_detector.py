"""Detect eBay security challenges without interacting with or bypassing them."""

from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from ebay_automation.models import ChallengeDetails

_CHALLENGE_TEXT = re.compile(
    r"captcha|security measure|verify (?:that )?you are human|"
    r"pardon our interruption|robot check|confirm your identity",
    re.IGNORECASE,
)
_CHALLENGE_URL_MARKERS = (
    "/challenge",
    "/splashui/",
    "captcha",
    "secmeasure",
)
_CHALLENGE_SELECTORS = (
    "iframe[src*='captcha' i]",
    "iframe[src*='challenge' i]",
    "[id*='captcha' i]",
    "[class*='captcha' i]",
    "[data-testid*='captcha' i]",
)


class ChallengeDetector:
    """Detect security pages without interacting with or bypassing them.

    Detection combines four independent signals: title text, URL markers,
    visible CAPTCHA-related elements, and visible body text. Hidden CAPTCHA
    markup is deliberately ignored to avoid false positives.
    """

    def __init__(self, page: Page, timeout_ms: int = 2_000) -> None:
        """Store the page and a short diagnostic-only lookup timeout."""

        self.page = page
        self.timeout_ms = timeout_ms

    def detect(self) -> ChallengeDetails | None:
        """Return sanitized challenge details, or ``None`` for a normal page."""

        title = self._safe_title()
        safe_url = _sanitize_url(self.page.url)
        lowered_url = safe_url.lower()

        if _CHALLENGE_TEXT.search(title):
            return ChallengeDetails(
                reason="page title",
                title=title,
                url=safe_url,
            )

        url_marker = next(
            (marker for marker in _CHALLENGE_URL_MARKERS if marker in lowered_url),
            None,
        )
        if url_marker:
            return ChallengeDetails(
                reason="URL marker",
                title=title,
                url=safe_url,
                marker=url_marker,
            )

        for selector in _CHALLENGE_SELECTORS:
            try:
                matches = self.page.locator(selector)
                for index in range(matches.count()):
                    if matches.nth(index).is_visible(timeout=self.timeout_ms):
                        return ChallengeDetails(
                            reason="DOM marker",
                            title=title,
                            url=safe_url,
                            marker=selector,
                        )
            except PlaywrightError:
                continue

        body_text = self._safe_body_text()
        match = _CHALLENGE_TEXT.search(body_text)
        if match:
            return ChallengeDetails(
                reason="visible page text",
                title=title,
                url=safe_url,
                marker=match.group(0).lower(),
            )
        return None

    def _safe_title(self) -> str:
        try:
            return self.page.title()
        except PlaywrightError:
            return ""

    def _safe_body_text(self) -> str:
        try:
            return self.page.locator("body").inner_text(timeout=self.timeout_ms)
        except PlaywrightError:
            return ""


def _sanitize_url(url: str) -> str:
    """Remove query parameters and fragments before writing a URL to logs."""

    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
