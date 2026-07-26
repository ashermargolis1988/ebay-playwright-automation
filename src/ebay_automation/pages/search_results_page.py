"""Search results page boundary."""

from __future__ import annotations

import logging
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator

from ebay_automation.pages.base_page import BasePage
from ebay_automation.utils import (
    PriceParseError,
    UnsupportedCurrencyError,
    canonicalize_ebay_item_url,
    parse_price,
)

_LOGGER = logging.getLogger(__name__)

RESULT_CARD_XPATH = (
    "//li[contains(concat(' ', normalize-space(@class), ' '), ' s-card ')]"
    "[.//a[contains(@href, '/itm/')]]"
)
_ITEM_LINK_XPATH = "xpath=.//a[contains(@href, '/itm/')][1]"
_PRICE_XPATH = (
    "xpath=.//*[contains("
    "translate(@class, 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'),"
    " 'price')][1]"
)
_NEXT_PAGE_SELECTOR = "a.pagination__next"
_TRACKING_PARAMETERS = frozenset(
    {
        "_trkparms",
        "campid",
        "customid",
        "mkcid",
        "mkevt",
        "toolid",
    }
)


class SearchResultsPage(BasePage):
    """Collect valid item URLs while owning all result-page browser logic."""

    def collect_item_urls(
        self,
        max_price: Decimal,
        limit: int = 5,
    ) -> list[str]:
        """Collect eligible canonical URLs across bounded result pages.

        Each result card is discovered with the assignment-required XPath. A
        card is accepted only when its URL is canonicalizable and its displayed
        price is less than or equal to ``max_price``. Duplicate URLs are
        ignored while original DOM order is preserved.

        Pagination stops when the requested limit is reached, no usable next
        link exists, a page repeats, navigation fails, or ``max_pages`` is
        reached. Returning fewer items, including an empty list, is valid.

        Args:
            max_price: Exact maximum accepted item price.
            limit: Maximum number of URLs to collect.

        Returns:
            Up to ``limit`` canonical item URLs in discovery order.
        """

        _validate_collection_input(max_price, limit)
        collected: list[str] = []
        # ``seen`` deduplicates products across pages. ``visited_pages`` guards
        # against broken next links that send the browser into a loop.
        seen: set[str] = set()
        visited_pages: set[str] = set()

        for page_number in range(1, self.settings.max_pages + 1):
            self._raise_if_challenge()
            page_identity = _page_identity(self.page.url)
            if page_identity in visited_pages:
                _LOGGER.warning(
                    "Stopping pagination because the current result page was repeated."
                )
                break
            visited_pages.add(page_identity)

            self._collect_current_page(
                max_price=max_price,
                limit=limit,
                collected=collected,
                seen=seen,
            )
            if len(collected) >= limit:
                break
            if page_number >= self.settings.max_pages:
                _LOGGER.info(
                    "Stopping pagination at the configured max_pages=%d guard.",
                    self.settings.max_pages,
                )
                break

            next_url = self._next_page_url()
            if next_url is None:
                break
            if _page_identity(next_url) in visited_pages:
                _LOGGER.warning(
                    "Stopping pagination because the next result page was repeated."
                )
                break
            if not self._navigate_to_next_page(next_url):
                break

        return collected

    def _collect_current_page(
        self,
        *,
        max_price: Decimal,
        limit: int,
        collected: list[str],
        seen: set[str],
    ) -> None:
        """Append eligible rows from the current DOM to the shared result list."""

        rows = self.page.locator(f"xpath={RESULT_CARD_XPATH}")
        for index in range(rows.count()):
            if len(collected) >= limit:
                return
            row = rows.nth(index)
            canonical_url = self._read_item_url(row, index)
            if canonical_url is None or canonical_url in seen:
                continue

            price = self._read_price(row, index)
            if price is None or price > max_price:
                continue

            seen.add(canonical_url)
            collected.append(canonical_url)

    def _next_page_url(self) -> str | None:
        """Return a safe enabled next-page URL, or ``None`` at result end."""

        try:
            links = self.page.locator(_NEXT_PAGE_SELECTOR)
            if links.count() == 0:
                return None
            link = links.first
            if not link.is_visible(timeout=self.settings.action_timeout_ms):
                return None
            if not link.is_enabled(timeout=self.settings.action_timeout_ms):
                return None

            aria_disabled = (
                link.get_attribute(
                    "aria-disabled",
                    timeout=self.settings.action_timeout_ms,
                )
                or ""
            ).casefold()
            classes = (
                link.get_attribute(
                    "class",
                    timeout=self.settings.action_timeout_ms,
                )
                or ""
            ).casefold()
            if aria_disabled == "true" or "disabled" in classes:
                return None

            href = link.get_attribute(
                "href",
                timeout=self.settings.action_timeout_ms,
            )
            if not href:
                return None
            return _resolve_next_page_url(
                href,
                current_url=self.page.url,
                base_url=self.settings.base_url,
            )
        except (PlaywrightError, ValueError) as exc:
            _LOGGER.warning(
                "Stopping pagination because the next-page control was invalid (%s).",
                type(exc).__name__,
            )
            return None

    def _navigate_to_next_page(self, next_url: str) -> bool:
        """Navigate to one verified next URL without discarding partial results."""

        try:
            self.page.goto(
                next_url,
                wait_until="domcontentloaded",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightError as exc:
            _LOGGER.warning(
                "Stopping pagination because next-page navigation failed (%s).",
                type(exc).__name__,
            )
            return False
        self._raise_if_challenge()
        return True

    def _read_item_url(self, row: Locator, index: int) -> str | None:
        """Read and canonicalize one card URL; malformed cards are skipped."""

        try:
            link = row.locator(_ITEM_LINK_XPATH).first
            href = link.get_attribute(
                "href",
                timeout=self.settings.action_timeout_ms,
            )
            if not href:
                raise ValueError("item link has no href")
            return canonicalize_ebay_item_url(
                href,
                base_url=self.settings.base_url,
            )
        except (PlaywrightError, ValueError) as exc:
            _LOGGER.warning(
                "Skipping result row %d with invalid item URL: %s",
                index,
                exc,
            )
            return None

    def _read_price(self, row: Locator, index: int) -> Decimal | None:
        """Parse one displayed card price as Decimal; invalid cards are skipped."""

        try:
            price_elements = row.locator(_PRICE_XPATH)
            if price_elements.count() == 0:
                _LOGGER.warning(
                    "Skipping result row %d because no price element was found.",
                    index,
                )
                return None
            price_text = price_elements.first.inner_text(
                timeout=self.settings.action_timeout_ms
            )
            return parse_price(
                price_text,
                currency=self.settings.currency,
            )
        except (PlaywrightError, PriceParseError, UnsupportedCurrencyError) as exc:
            _LOGGER.warning(
                "Skipping result row %d with invalid price: %s",
                index,
                exc,
            )
            return None


def _validate_collection_input(max_price: Decimal, limit: int) -> None:
    """Validate public collection arguments before reading the page."""

    if (
        not isinstance(max_price, Decimal)
        or not max_price.is_finite()
        or max_price < Decimal("0")
    ):
        raise ValueError("max_price must be a finite, non-negative Decimal.")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("limit must be a positive integer.")


def _resolve_next_page_url(
    href: str,
    *,
    current_url: str,
    base_url: str,
) -> str:
    """Resolve a next link and reject navigation away from the eBay host."""

    navigation_base = (
        current_url
        if current_url.startswith(("https://", "http://"))
        else base_url
    )
    resolved = urlsplit(urljoin(navigation_base, href))
    configured = urlsplit(base_url)
    if resolved.scheme not in {"https", "http"} or not resolved.hostname:
        raise ValueError("Next-page URL must be an HTTP(S) URL.")
    if not configured.hostname:
        raise ValueError("Configured base URL must contain a hostname.")

    configured_root = configured.hostname.lower().removeprefix("www.")
    allowed_hosts = {configured_root, f"www.{configured_root}"}
    if resolved.hostname.lower() not in allowed_hosts:
        raise ValueError("Next-page URL host does not match the configured eBay site.")
    return resolved.geturl()


def _page_identity(url: str) -> str:
    """Normalize a results URL for loop detection.

    Marketing parameters and fragments do not identify a different result
    page, so they are removed before comparison.
    """

    parts = urlsplit(url)
    query = sorted(
        (name, value)
        for name, value in parse_qsl(parts.query, keep_blank_values=True)
        if name.casefold() not in _TRACKING_PARAMETERS
    )
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (
            parts.scheme.casefold(),
            parts.netloc.casefold(),
            path,
            urlencode(query, doseq=True),
            "",
        )
    )
