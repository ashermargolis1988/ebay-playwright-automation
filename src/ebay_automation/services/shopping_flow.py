"""Public orchestration facade for the assignment's four required actions."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from decimal import Decimal
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from ebay_automation.config import Settings
from ebay_automation.errors import AddToCartError, ChallengeDetectedError
from ebay_automation.pages import (
    AuthenticationPage,
    CartPage,
    HomePage,
    ItemPage,
    SearchResultsPage,
)
from ebay_automation.utils import (
    ChallengeDetector,
    canonicalize_ebay_item_url,
)

_LOGGER = logging.getLogger(__name__)


class ShoppingFlow:
    """Expose the four assignment operations as one readable business flow.

    The facade coordinates page objects but does not contain selectors. Tests
    can therefore describe the scenario in business terms while each page
    object remains responsible for its own browser interactions.
    """

    def __init__(self, page: Page, settings: Settings) -> None:
        """Create all page objects over one shared browser tab and settings."""

        self.page = page
        self.settings = settings
        self.authentication_page = AuthenticationPage(page, settings)
        self.home_page = HomePage(page, settings)
        self.search_results_page = SearchResultsPage(page, settings)
        self.item_page = ItemPage(page, settings)
        self.cart_page = CartPage(page, settings)

    def authenticate(self) -> None:
        """Apply the configured authentication policy.

        Guest Mode is the default and intentionally submits no credentials.
        Account Mode delegates the sign-in interaction to
        :class:`AuthenticationPage`.
        """

        self.authentication_page.authenticate()

    def search_items_by_name_under_price(
        self,
        query: str,
        max_price: Decimal,
        limit: int = 5,
    ) -> list[str]:
        """Search eBay and return up to ``limit`` eligible canonical URLs.

        Args:
            query: Product text, for example ``"shoes"``.
            max_price: Maximum accepted item price represented exactly.
            limit: Maximum number of URLs to return. Fewer results are valid.

        Returns:
            Canonical eBay item URLs in their original result order.

        Raises:
            ValueError: If the request types or values are invalid.
            SearchError: If eBay cannot complete or preserve the search.
            ChallengeDetectedError: If eBay requests human verification.
        """

        normalized_query = _validate_search_request(
            query,
            max_price,
            limit,
        )
        site_filter_applied = self.home_page.search(
            normalized_query,
            max_price,
        )
        if not site_filter_applied:
            _LOGGER.info(
                "The site maximum-price control was unavailable; "
                "result-card eligibility filtering remains enforced."
            )
        return self.search_results_page.collect_item_urls(
            max_price,
            limit,
        )

    def add_items_to_cart(
        self,
        urls: Sequence[str],
    ) -> None:
        """Add every supplied item URL and capture per-item success evidence.

        The method preserves the search URL before opening the first item. It
        returns to that URL after every attempt, as required by the assignment.
        An empty URL sequence is a valid no-op.

        Args:
            urls: Ordered eBay item URLs returned by the search operation.

        Raises:
            ValueError: If ``urls`` is not a URL sequence.
            AddToCartError: If an item is not accepted or evidence cannot be
                captured.
            ChallengeDetectedError: If eBay requests human verification.
        """

        if isinstance(urls, (str, bytes)) or not isinstance(urls, Sequence):
            raise ValueError("urls must be a sequence of item URL strings.")

        # Canonicalization removes tracking data and rejects non-eBay URLs
        # before any browser state is changed.
        canonical_urls = tuple(
            canonicalize_ebay_item_url(
                url,
                base_url=self.settings.base_url,
            )
            for url in urls
        )
        if not canonical_urls:
            return

        # Item pages replace the current tab. Retaining the result URL lets the
        # flow restore the same search context after each add operation.
        search_url = _validated_search_url(
            self.page.url,
            base_url=self.settings.base_url,
        )
        screenshot_directory = (
            self.settings.artifact_directory / "items"
        )
        screenshot_directory.mkdir(parents=True, exist_ok=True)

        for index, url in enumerate(canonical_urls, start=1):
            result = self.item_page.add_to_cart(url)
            item_id = urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]
            screenshot_path = screenshot_directory / (
                f"item_{index:02d}_{item_id}_added.png"
            )
            try:
                self.page.screenshot(
                    path=str(screenshot_path),
                    full_page=True,
                )
                _LOGGER.info(
                    "item_add_success index=%d item_url=%s evidence=%s "
                    "cart_before=%s cart_after=%s screenshot=%s",
                    index,
                    result.item_url,
                    result.evidence,
                    result.cart_count_before,
                    result.cart_count_after,
                    screenshot_path.as_posix(),
                )
            except PlaywrightError as exc:
                raise AddToCartError(
                    "The successful add-to-cart screenshot could not be captured."
                ) from exc
            finally:
                # Restoration also runs when screenshot capture fails so the
                # next diagnostic starts from a known page.
                self._restore_search_page(search_url)

    def assert_cart_total_not_exceeds(
        self,
        budget_per_item: Decimal,
        items_count: int,
    ) -> None:
        """Verify the cart subtotal against the assignment budget formula.

        The canonical rule is::

            cart_subtotal <= budget_per_item * items_count

        Shipping and tax are excluded because the threshold is derived from
        item prices. On success, the method writes a cart screenshot and trace.

        Args:
            budget_per_item: Exact maximum price used for one searched item.
            items_count: Number of returned URLs that were added.

        Raises:
            ValueError: If the budget or count is invalid.
            AssertionError: If the displayed subtotal exceeds the threshold.
            CartTotalError: If the cart or its evidence cannot be read safely.
        """

        _validate_cart_budget(budget_per_item, items_count)
        self.cart_page.begin_success_trace()
        try:
            cart_total = self.cart_page.read_total()
            # Decimal avoids binary floating-point rounding in the comparison.
            allowed_total = budget_per_item * items_count
            if cart_total > allowed_total:
                raise AssertionError(
                    "Cart subtotal exceeds the allowed budget: "
                    f"actual={format(cart_total, 'f')} "
                    f"expected_max={format(allowed_total, 'f')}."
                )
            screenshot_path, trace_path = (
                self.cart_page.capture_success_evidence()
            )
        except Exception:
            self.cart_page.discard_owned_trace()
            raise
        _LOGGER.info(
            "cart_total_within_budget actual=%s allowed=%s items_count=%d "
            "screenshot=%s trace=%s",
            format(cart_total, "f"),
            format(allowed_total, "f"),
            items_count,
            screenshot_path.as_posix(),
            trace_path.as_posix(),
        )

    def _restore_search_page(self, search_url: str) -> None:
        """Return to the retained results page and verify the navigation."""

        try:
            self.page.goto(
                search_url,
                wait_until="domcontentloaded",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightError as exc:
            raise AddToCartError(
                "The retained search page could not be restored."
            ) from exc

        details = ChallengeDetector(
            self.page,
            timeout_ms=min(self.settings.action_timeout_ms, 2_000),
        ).detect()
        if details is not None:
            raise ChallengeDetectedError(details)
        if _normalized_page_url(self.page.url) != _normalized_page_url(search_url):
            raise AddToCartError(
                "The browser did not return to the retained search page."
            )


def _validate_search_request(
    query: str,
    max_price: Decimal,
    limit: int,
) -> str:
    """Validate public search arguments and normalize surrounding whitespace."""

    if not isinstance(query, str) or not query.strip():
        raise ValueError("query must be a non-empty string.")
    if (
        not isinstance(max_price, Decimal)
        or not max_price.is_finite()
        or max_price < Decimal("0")
    ):
        raise ValueError("max_price must be a finite, non-negative Decimal.")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("limit must be a positive integer.")
    return query.strip()


def _validated_search_url(url: str, *, base_url: str) -> str:
    """Require a same-site eBay search URL before item navigation begins."""

    if not isinstance(url, str):
        raise AddToCartError(
            "A retained eBay search page is required before adding items."
        )
    current = urlsplit(url)
    configured = urlsplit(base_url)
    if (
        current.scheme not in {"https", "http"}
        or not current.hostname
        or not configured.hostname
        or current.hostname.lower() != configured.hostname.lower()
        or not current.path.startswith("/sch/")
    ):
        raise AddToCartError(
            "A retained eBay search page is required before adding items."
        )
    return url


def _validate_cart_budget(
    budget_per_item: Decimal,
    items_count: int,
) -> None:
    """Validate the two operands used by the cart budget formula."""

    if (
        not isinstance(budget_per_item, Decimal)
        or not budget_per_item.is_finite()
        or budget_per_item < Decimal("0")
    ):
        raise ValueError(
            "budget_per_item must be a finite, non-negative Decimal."
        )
    if (
        isinstance(items_count, bool)
        or not isinstance(items_count, int)
        or items_count < 0
    ):
        raise ValueError("items_count must be a non-negative integer.")


def _normalized_page_url(url: str) -> str:
    """Ignore fragments when comparing the restored page with its source URL."""

    parts = urlsplit(url)
    return parts._replace(fragment="").geturl()
