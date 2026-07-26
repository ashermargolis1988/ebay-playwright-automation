"""Shopping cart page boundary."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4
from zipfile import is_zipfile

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page

from ebay_automation.config import Settings
from ebay_automation.errors import CartTotalError
from ebay_automation.pages.base_page import BasePage
from ebay_automation.utils import PriceParseError, parse_price

_CART_URL = "https://cart.ebay.com/"
_CART_OPEN_ATTEMPTS = 2
_TRANSIENT_CART_ERROR = re.compile(
    r"something went wrong on our end|please go back and try again",
    re.IGNORECASE,
)
_SUBTOTAL_SELECTORS = (
    "[data-test-id='SUBTOTAL'] [data-test-id='SUBTOTAL_AMOUNT']",
    "[data-testid='cart-subtotal']",
    "[data-testid='subtotal']",
    "#cart-subtotal",
    "[data-test-id='SUBTOTAL'] .val-col",
    "[data-test-id='SUBTOTAL'] span:last-child",
)


class CartPage(BasePage):
    """Read the item subtotal and own successful cart evidence lifecycle."""

    def __init__(self, page: Page, settings: Settings) -> None:
        """Track whether tracing belongs to this object or to pytest."""

        super().__init__(page, settings)
        self._trace_started_here = False
        self._trace_was_active = False

    def begin_success_trace(self) -> None:
        """Start trace capture before navigating to the cart.

        pytest-playwright may already be tracing the test. In that case this
        object records ownership instead of starting a conflicting trace, then
        later resumes pytest tracing after saving the mandatory cart trace.
        """

        if self._trace_started_here or self._trace_was_active:
            raise CartTotalError("Cart evidence tracing is already prepared.")
        try:
            self._start_trace()
            self._trace_started_here = True
        except PlaywrightError as exc:
            if "Tracing has been already started" not in str(exc):
                raise CartTotalError(
                    "The successful cart trace could not be started."
                ) from exc
            self._trace_was_active = True

    def read_total(self) -> Decimal:
        """Open the active eBay cart and return its item subtotal as Decimal.

        Selectors are ordered from the most semantic current candidate to
        conservative fallbacks. Only the item subtotal is read; separately
        displayed shipping and tax do not participate in the assignment's
        per-item budget formula.

        Raises:
            CartTotalError: If navigation fails, no subtotal is visible, or
                visible subtotal text cannot be parsed safely.
        """

        self._open_cart()
        # Keep parse failures separate from missing selectors so the final
        # diagnostic explains whether markup or monetary text was the problem.
        parse_failures: list[tuple[str, PriceParseError]] = []
        for selector in _SUBTOTAL_SELECTORS:
            subtotal = self.page.locator(selector).first
            try:
                if subtotal.count() == 0 or not subtotal.is_visible():
                    continue
                text = subtotal.inner_text(
                    timeout=self.settings.action_timeout_ms,
                ).strip()
            except PlaywrightError:
                continue

            try:
                return parse_price(
                    text,
                    currency=self.settings.currency,
                )
            except PriceParseError as exc:
                parse_failures.append((text, exc))

        if parse_failures:
            text, failure = parse_failures[0]
            raise CartTotalError(
                "The displayed cart subtotal could not be parsed as "
                f"{self.settings.currency}: {text!r}."
            ) from failure
        raise CartTotalError(
            "A visible cart subtotal was not found on the eBay cart page."
        )

    def _open_cart(self) -> None:
        """Open the cart, retrying once when eBay returns its transient error page."""

        last_error_marker: str | None = None
        for attempt in range(1, _CART_OPEN_ATTEMPTS + 1):
            try:
                self.page.goto(
                    _CART_URL,
                    wait_until="domcontentloaded",
                    timeout=self.settings.navigation_timeout_ms,
                )
            except PlaywrightError as exc:
                raise CartTotalError(
                    "The eBay cart page could not be opened."
                ) from exc

            self._raise_if_challenge()
            last_error_marker = self._transient_error_marker()
            if last_error_marker is None:
                return
            if attempt < _CART_OPEN_ATTEMPTS:
                # This is retry backoff for an eBay server error, not a wait
                # for page state. Normal interactions still use explicit waits.
                self.page.wait_for_timeout(1_000)

        raise CartTotalError(
            "eBay returned its transient cart error page after "
            f"{_CART_OPEN_ATTEMPTS} attempts "
            f"(marker={last_error_marker!r})."
        )

    def _transient_error_marker(self) -> str | None:
        """Return the visible eBay cart-error message when one is present."""

        try:
            body_text = self.page.locator("body").inner_text(
                timeout=min(self.settings.action_timeout_ms, 2_000),
            )
        except PlaywrightError:
            return None
        match = _TRANSIENT_CART_ERROR.search(body_text)
        return match.group(0) if match else None

    def capture_success_evidence(self) -> tuple[Path, Path]:
        """Save a non-empty screenshot and trace that share one run ID.

        Returns:
            ``(screenshot_path, trace_path)`` after both files are validated.

        Raises:
            CartTotalError: If tracing was not prepared or evidence cannot be
                written and validated.
        """

        if not (self._trace_started_here or self._trace_was_active):
            raise CartTotalError(
                "Cart evidence tracing must begin before successful capture."
            )

        run_id = _new_run_id()
        evidence_directory = self.settings.artifact_directory / "cart"
        evidence_directory.mkdir(parents=True, exist_ok=True)
        screenshot_path = evidence_directory / f"{run_id}_cart.png"
        trace_path = evidence_directory / f"{run_id}_cart_trace.zip"
        trace_was_active = self._trace_was_active

        try:
            self.page.screenshot(
                path=str(screenshot_path),
                full_page=True,
            )
        except PlaywrightError as exc:
            self.discard_owned_trace()
            raise CartTotalError(
                "The successful cart screenshot could not be captured."
            ) from exc

        try:
            self.page.context.tracing.stop(path=trace_path)
        except PlaywrightError as exc:
            self._reset_trace_state()
            raise CartTotalError(
                "The successful cart trace could not be finalized."
            ) from exc

        self._reset_trace_state()
        if trace_was_active:
            # Stopping the trace above also stopped pytest's trace. Restart it
            # so pytest can still retain later failure diagnostics.
            try:
                self._start_trace()
            except PlaywrightError as exc:
                raise CartTotalError(
                    "pytest tracing could not resume after cart evidence capture."
                ) from exc

        if (
            not screenshot_path.is_file()
            or screenshot_path.stat().st_size == 0
            or not trace_path.is_file()
            or trace_path.stat().st_size == 0
            or not is_zipfile(trace_path)
        ):
            raise CartTotalError(
                "Successful cart evidence files were not written correctly."
            )
        return screenshot_path, trace_path

    def discard_owned_trace(self) -> None:
        """Stop an application-owned trace after a failed cart assertion."""

        if self._trace_started_here:
            try:
                self.page.context.tracing.stop()
            except PlaywrightError:
                pass
        self._reset_trace_state()

    def _start_trace(self) -> None:
        """Start a trace containing screenshots, DOM snapshots, and sources."""

        self.page.context.tracing.start(
            screenshots=True,
            snapshots=True,
            sources=True,
        )

    def _reset_trace_state(self) -> None:
        """Clear local trace ownership flags after stop or failure."""

        self._trace_started_here = False
        self._trace_was_active = False


def _new_run_id() -> str:
    """Create a collision-resistant ID shared by cart evidence filenames."""

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return f"{timestamp}_{uuid4().hex[:8]}"
