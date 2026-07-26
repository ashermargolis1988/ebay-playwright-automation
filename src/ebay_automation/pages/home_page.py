"""eBay home and search-entry page boundary."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qs, urljoin, urlsplit

from playwright.sync_api import Locator
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ebay_automation.errors import SearchError
from ebay_automation.pages.base_page import BasePage

_ADVANCED_SEARCH_PATH = "/sch/ebayadvsearch"
_ADVANCED_QUERY_INPUT = "input#_nkw"
_ADVANCED_MAX_PRICE_INPUT = "input[name='_udhi']"
_ADVANCED_FORM = "xpath=ancestor::form[1]"
_FORM_SUBMIT = "button[type='submit']:visible, input[type='submit']:visible"
_GLOBAL_QUERY_INPUT = "input#gh-ac"
_GLOBAL_SUBMIT = "button#gh-search-btn"
_RESULT_PATH = "/sch/i.html"


class HomePage(BasePage):
    """Own search entry and verify that eBay accepted submitted filters."""

    def search(self, query: str, max_price: Decimal) -> bool:
        """Submit a search and report whether eBay's maximum filter was applied.

        When the site's maximum-price input is not available, a normal global
        search is submitted. Returning ``False`` tells the result collector to
        enforce price eligibility from each result card.

        Args:
            query: Non-empty product search text.
            max_price: Exact non-negative maximum item price.

        Returns:
            ``True`` when the advanced site price filter was submitted and
            verified in the result URL; otherwise ``False``.

        Raises:
            ValueError: If the query or price is invalid.
            SearchError: If search navigation or verification fails.
        """

        normalized_query = query.strip()
        if not normalized_query:
            raise ValueError("query must be a non-empty string.")
        if (
            not isinstance(max_price, Decimal)
            or not max_price.is_finite()
            or max_price < Decimal("0")
        ):
            raise ValueError("max_price must be a finite, non-negative Decimal.")

        # The advanced form is preferred because it exposes eBay's native
        # maximum-price input required by the assignment.
        self._navigate(urljoin(self.settings.base_url, _ADVANCED_SEARCH_PATH))
        keywords = self.page.locator(_ADVANCED_QUERY_INPUT)
        maximum = self.page.locator(_ADVANCED_MAX_PRICE_INPUT)
        keywords_available = self._is_visible(keywords)
        maximum_available = keywords_available and self._is_visible(maximum)
        if keywords_available and maximum_available:
            self._submit_advanced_search(
                keywords,
                maximum,
                normalized_query,
                max_price,
            )
            return True

        # Some regional or transient pages do not expose the advanced form.
        # The fallback still remains safe because SearchResultsPage applies the
        # same maximum again to each displayed result price.
        self._raise_if_challenge()
        self._submit_global_search(normalized_query)
        return False

    def _submit_advanced_search(
        self,
        keywords: Locator,
        maximum: Locator,
        query: str,
        max_price: Decimal,
    ) -> None:
        """Fill and submit the advanced query plus maximum-price controls."""

        keywords.fill(query, timeout=self.settings.action_timeout_ms)
        maximum.fill(
            format(max_price, "f"),
            timeout=self.settings.action_timeout_ms,
        )

        form = keywords.locator(_ADVANCED_FORM)
        submit = form.locator(_FORM_SUBMIT).first
        self._wait_until_visible(submit, "advanced-search submit button")
        submit.click(timeout=self.settings.action_timeout_ms)
        self._wait_for_results()
        self._verify_search_query(query, max_price)

    def _submit_global_search(self, query: str) -> None:
        """Submit the standard header search when advanced controls are absent."""

        self._navigate(self.settings.base_url)
        keywords = self.page.locator(_GLOBAL_QUERY_INPUT)
        submit = self.page.locator(_GLOBAL_SUBMIT)
        self._wait_until_visible(keywords, "global search input")
        self._wait_until_visible(submit, "global search submit button")
        keywords.fill(query, timeout=self.settings.action_timeout_ms)
        submit.click(timeout=self.settings.action_timeout_ms)
        self._wait_for_results()
        self._verify_search_query(query)

    def _navigate(self, url: str) -> None:
        """Navigate and immediately stop if eBay returns a challenge page."""

        self.page.goto(
            url,
            wait_until="domcontentloaded",
            timeout=self.settings.navigation_timeout_ms,
        )
        self._raise_if_challenge()

    def _wait_for_results(self) -> None:
        """Wait for the stable results path instead of using a fixed sleep."""

        try:
            self.page.wait_for_url(
                f"**{_RESULT_PATH}*",
                wait_until="domcontentloaded",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightTimeoutError as exc:
            self._raise_if_challenge()
            raise SearchError(
                "The eBay search results page did not finish navigation."
            ) from exc
        self._raise_if_challenge()

    def _verify_search_query(
        self,
        query: str,
        max_price: Decimal | None = None,
    ) -> None:
        """Confirm the result URL retained the submitted business inputs."""

        parameters = parse_qs(urlsplit(self.page.url).query)
        actual_query = _first_parameter(parameters, "_nkw")
        if actual_query != query:
            raise SearchError(
                "The eBay results URL did not preserve the submitted query."
            )

        if max_price is None:
            return

        raw_maximum = _first_parameter(parameters, "_udhi")
        try:
            actual_maximum = Decimal(raw_maximum)
        except (InvalidOperation, ValueError) as exc:
            raise SearchError(
                "The eBay results URL did not contain a valid maximum price."
            ) from exc
        if actual_maximum != max_price:
            raise SearchError(
                "The eBay results URL did not preserve the maximum-price filter."
            )

    def _is_visible(self, locator: Locator) -> bool:
        """Return whether an optional control becomes visible in time."""

        try:
            locator.wait_for(
                state="visible",
                timeout=self.settings.action_timeout_ms,
            )
        except PlaywrightTimeoutError:
            return False
        return True

    def _wait_until_visible(self, locator: Locator, description: str) -> None:
        """Wait for a required control and convert timeout into SearchError."""

        try:
            locator.wait_for(
                state="visible",
                timeout=self.settings.action_timeout_ms,
            )
        except PlaywrightTimeoutError as exc:
            self._raise_if_challenge()
            raise SearchError(f"The eBay {description} was not available.") from exc


def _first_parameter(parameters: dict[str, list[str]], name: str) -> str:
    """Return the first decoded query-string value or an empty string."""

    values = parameters.get(name)
    if not values:
        return ""
    return values[0]
