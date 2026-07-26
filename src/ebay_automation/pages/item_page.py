"""Individual item page boundary."""

from __future__ import annotations

import logging
import re

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ebay_automation.config import Settings
from ebay_automation.errors import (
    AddToCartError,
    ItemUnavailableError,
    VariantSelectionError,
)
from ebay_automation.models import (
    AddToCartResult,
    ItemConfiguration,
    VariantOption,
)
from ebay_automation.pages.base_page import BasePage
from ebay_automation.utils import (
    VariantSelector,
    canonicalize_ebay_item_url,
)

_LOGGER = logging.getLogger(__name__)

_VARIANT_SELECTORS = {
    "size": (
        "select[data-variant-name='size' i]",
        "select[aria-label*='size' i]",
        "select[name*='size' i]",
        "select[id*='size' i]",
    ),
    "color": (
        "select[data-variant-name='color' i]",
        "select[data-variant-name='colour' i]",
        "select[aria-label*='color' i]",
        "select[aria-label*='colour' i]",
        "select[name*='color' i]",
        "select[name*='colour' i]",
        "select[id*='color' i]",
        "select[id*='colour' i]",
    ),
}
_QUANTITY_SELECTORS = (
    "select[name='quantity' i]",
    "select[id*='qty' i]",
    "input[name='quantity' i]",
    "input[id*='qty' i]",
)
_CUSTOM_VARIANT_CONTAINER = "div.vim.x-sku"
_CUSTOM_VARIANT_BUTTON = "button[aria-haspopup='listbox']"
_CUSTOM_VARIANT_LABEL = ".btn__label"
_CUSTOM_VARIANT_VALUE = ".btn__text"
_CUSTOM_VARIANT_OPTIONS = "[role='option'][data-sku-value-name]"
_PLACEHOLDER_VALUES = frozenset({"", "-1"})
_PLACEHOLDER_PREFIXES = ("select", "choose", "please select")
_ADD_TO_CART_SELECTOR = (
    "#atcBtn_btn_1:visible, "
    "[data-testid='x-atc-action']:visible, "
    "button:has-text('Add to cart'):visible, "
    "a:has-text('Add to cart'):visible"
)
_CART_COUNT_SELECTORS = (
    "#gh-cart-n",
    "[data-testid='cart-count']",
)
_CONFIRMATION_SELECTORS = (
    "[data-testid='add-to-cart-success']",
    "[role='dialog']",
    "[aria-live='polite']",
    "[aria-live='assertive']",
)
_UNAVAILABLE_TEXT = re.compile(
    r"this listing (?:has )?ended|listing was ended|"
    r"item is (?:currently )?unavailable|item is out of stock|"
    r"item is no longer available",
    re.IGNORECASE,
)
_CONFIRMATION_TEXT = re.compile(
    r"added to (?:your )?cart",
    re.IGNORECASE,
)
_CART_VERIFICATION_SCRIPT = """
before => {
  const visible = element => {
    if (!element) return false;
    const style = window.getComputedStyle(element);
    const rectangle = element.getBoundingClientRect();
    return style.visibility !== "hidden"
      && style.display !== "none"
      && rectangle.width > 0
      && rectangle.height > 0;
  };
  const confirmationSelectors = [
    "[data-testid='add-to-cart-success']",
    "[role='dialog']",
    "[aria-live='polite']",
    "[aria-live='assertive']"
  ];
  const confirmed = confirmationSelectors.some(selector =>
    [...document.querySelectorAll(selector)].some(element =>
      visible(element) && /added to (?:your )?cart/i.test(element.innerText || "")
    )
  );
  const countElement = document.querySelector(
    "#gh-cart-n, [data-testid='cart-count']"
  );
  const match = countElement
    ? (countElement.textContent || "").match(/\\d+/)
    : null;
  const current = match ? Number.parseInt(match[0], 10) : null;
  return confirmed || (before !== null && current !== null && current > before);
}
"""


class ItemPage(BasePage):
    """Configure one listing and prove that eBay accepted it into the cart.

    eBay currently exposes variants in more than one DOM shape. This page
    object supports both native ``select`` controls and custom listboxes while
    keeping those selector details out of the orchestration layer.
    """

    def __init__(self, page: Page, settings: Settings) -> None:
        """Create a page object with an isolated seeded variant selector."""

        super().__init__(page, settings)
        self.variant_selector = VariantSelector(settings.random_seed)

    def configure_item(self) -> ItemConfiguration:
        """Select required size/color values and enforce quantity one.

        For each supported variant, the method first checks eBay's custom
        listbox structure and then falls back to a native HTML ``select``.
        Only enabled values may be selected. Missing controls are treated as
        "not applicable", while a present required control with no enabled
        value fails explicitly.

        Returns:
            The selected variant names/values and fixed quantity ``1``.

        Raises:
            VariantSelectionError: If a required variant or quantity cannot be
                selected and verified.
            ChallengeDetectedError: If eBay requests human verification.
        """

        self._raise_if_challenge()
        selections: list[tuple[str, str]] = []
        for name in ("size", "color"):
            # Current eBay listings use custom role=listbox controls. Older or
            # simpler listings may still expose native select elements.
            custom_selection = self._select_custom_variant(name)
            if custom_selection is not None:
                selections.append((name, custom_selection))
                continue

            control = self._find_variant_control(
                name,
                _VARIANT_SELECTORS[name],
            )
            if control is None:
                _LOGGER.info("No visible %s variant control; skipping it.", name)
                continue

            required = _is_required(control)
            if not required:
                _LOGGER.info("Optional %s variant control was skipped.", name)
                continue

            options = _read_variant_options(control)
            selected = self.variant_selector.choose(
                name,
                options,
                required=True,
            )
            if selected is None:
                raise VariantSelectionError(
                    f"Required variant {name!r} did not produce a selection."
                )
            control.select_option(
                value=selected.value,
                timeout=self.settings.action_timeout_ms,
            )
            # A successful click is not enough; verify the page retained the
            # selected value before continuing to the next variant.
            if control.input_value(
                timeout=self.settings.action_timeout_ms
            ) != selected.value:
                raise VariantSelectionError(
                    f"Required variant {name!r} did not retain the selected value."
                )
            selections.append((name, selected.label))
            _LOGGER.info(
                "Selected item variant %s=%s.",
                name,
                selected.label,
            )

        self._set_quantity_one()
        return ItemConfiguration(
            variants=tuple(selections),
            quantity=1,
        )

    def _select_custom_variant(self, name: str) -> str | None:
        """Select one enabled value from eBay's custom listbox structure.

        ``None`` means the requested custom control does not exist, allowing
        the caller to try a native ``select``. A present custom control is
        treated as required because eBay blocks Add to cart until it is set.
        """

        container = self._find_custom_variant_container(name)
        if container is None:
            return None

        option_locators = container.locator(_CUSTOM_VARIANT_OPTIONS)
        options: list[VariantOption] = []
        targets: dict[str, Locator] = {}
        for index in range(option_locators.count()):
            option = option_locators.nth(index)
            value = (
                option.get_attribute("data-sku-value-name") or ""
            ).strip()
            if not value:
                continue
            classes = (option.get_attribute("class") or "").casefold()
            aria_disabled = (
                option.get_attribute("aria-disabled") or ""
            ).casefold()
            enabled = (
                option.is_enabled()
                and aria_disabled != "true"
                and "disabled" not in classes
            )
            options.append(
                VariantOption(
                    value=value,
                    label=value,
                    enabled=enabled,
                )
            )
            targets[value] = option

        selected = self.variant_selector.choose(
            name,
            options,
            required=True,
        )
        if selected is None:
            raise VariantSelectionError(
                f"Required variant {name!r} did not produce a selection."
            )

        button = container.locator(_CUSTOM_VARIANT_BUTTON).first
        target = targets[selected.value]
        try:
            # A previous listbox can remain open after a selection and cover
            # the next button. If this menu is already open, select directly;
            # otherwise close any stale menu before opening this one.
            if target.is_visible():
                target.click(timeout=self.settings.action_timeout_ms)
            else:
                self._dismiss_open_custom_variant_listbox()
                button.click(timeout=self.settings.action_timeout_ms)
                target.wait_for(
                    state="visible",
                    timeout=self.settings.action_timeout_ms,
                )
                target.click(timeout=self.settings.action_timeout_ms)
            self._dismiss_open_custom_variant_listbox()
            # Read the visible button value rather than trusting the click.
            displayed = " ".join(
                button.locator(_CUSTOM_VARIANT_VALUE).inner_text(
                    timeout=self.settings.action_timeout_ms
                ).split()
            )
        except PlaywrightError as exc:
            raise VariantSelectionError(
                f"Required custom variant {name!r} could not be selected."
            ) from exc
        if displayed != selected.label:
            raise VariantSelectionError(
                f"Required custom variant {name!r} did not retain "
                "the selected value."
            )

        _LOGGER.info(
            "Selected item variant %s=%s.",
            name,
            selected.label,
        )
        return selected.label

    def _dismiss_open_custom_variant_listbox(self) -> None:
        """Close a visible custom menu so it cannot intercept the next click."""

        visible_options = self.page.locator(
            f"{_CUSTOM_VARIANT_OPTIONS}:visible"
        )
        if visible_options.count() == 0:
            return

        self.page.keyboard.press("Escape")
        try:
            visible_options.first.wait_for(
                state="hidden",
                timeout=min(self.settings.action_timeout_ms, 2_000),
            )
        except PlaywrightError:
            _LOGGER.debug(
                "A custom variant listbox remained visible after Escape."
            )

    def _find_custom_variant_container(
        self,
        name: str,
    ) -> Locator | None:
        """Find the visible custom container whose button label names a variant."""

        containers = self.page.locator(_CUSTOM_VARIANT_CONTAINER)
        for index in range(containers.count()):
            container = containers.nth(index)
            button = container.locator(_CUSTOM_VARIANT_BUTTON).first
            if button.count() == 0:
                continue
            try:
                if not button.is_visible(
                    timeout=self.settings.action_timeout_ms
                ):
                    continue
                label = button.locator(_CUSTOM_VARIANT_LABEL).inner_text(
                    timeout=self.settings.action_timeout_ms
                )
            except PlaywrightError:
                continue
            if name.casefold() in label.casefold():
                return container
        return None

    def add_to_cart(self, item_url: str) -> AddToCartResult:
        """Open one item, configure it, and require accepted-cart evidence.

        A click is counted as successful only when either the cart counter
        increases or a visible "Added to cart" confirmation appears. This
        prevents false positives where a button click is accepted by Playwright
        but rejected by the site.

        Args:
            item_url: An eBay item URL. Tracking parameters are removed first.

        Returns:
            Structured evidence including chosen variants and cart counts.

        Raises:
            ValueError: If ``item_url`` is not a supported eBay item URL.
            VariantSelectionError: If required item configuration fails.
            ItemUnavailableError: If the listing is no longer purchasable.
            AddToCartError: If navigation, clicking, or success verification
                fails.
            ChallengeDetectedError: If eBay requests human verification.
        """

        # Reject foreign/malformed URLs and remove tracking data before opening
        # a product page.
        canonical_url = canonicalize_ebay_item_url(
            item_url,
            base_url=self.settings.base_url,
        )
        try:
            self.page.goto(
                canonical_url,
                wait_until="domcontentloaded",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightError as exc:
            self._raise_if_challenge()
            self._raise_if_unavailable()
            raise AddToCartError("The item page could not be opened.") from exc

        self._raise_if_challenge()
        self._raise_if_unavailable()
        configuration = self.configure_item()
        cart_count_before = self._read_cart_count()
        button = self.page.locator(_ADD_TO_CART_SELECTOR).first
        try:
            button.wait_for(
                state="visible",
                timeout=self.settings.action_timeout_ms,
            )
            if not button.is_enabled(timeout=self.settings.action_timeout_ms):
                raise AddToCartError("The Add to cart control is disabled.")
            button.click(timeout=self.settings.action_timeout_ms)
        except AddToCartError:
            raise
        except PlaywrightError as exc:
            self._raise_if_challenge()
            self._raise_if_unavailable()
            raise AddToCartError(
                "The Add to cart control could not be activated."
            ) from exc

        try:
            # Waiting on real cart state is more reliable than sleeping for an
            # arbitrary amount of time after the click.
            self.page.wait_for_function(
                _CART_VERIFICATION_SCRIPT,
                arg=cart_count_before,
                timeout=self.settings.action_timeout_ms,
            )
        except PlaywrightTimeoutError:
            pass

        self._raise_if_challenge()
        self._raise_if_unavailable()
        cart_count_after = self._read_cart_count()
        confirmation_visible = self._has_add_confirmation()
        count_increased = (
            cart_count_before is not None
            and cart_count_after is not None
            and cart_count_after > cart_count_before
        )
        if not count_increased and not confirmation_visible:
            raise AddToCartError(
                "Add to cart was clicked but no accepted cart-state change "
                f"was observed (before={cart_count_before}, "
                f"after={cart_count_after})."
            )

        evidence = (
            "cart-count-increased"
            if count_increased
            else "visible-add-confirmation"
        )
        result = AddToCartResult(
            item_url=canonical_url,
            configuration=configuration,
            cart_count_before=cart_count_before,
            cart_count_after=cart_count_after,
            evidence=evidence,
        )
        _LOGGER.info(
            "Verified add to cart: url=%s before=%s after=%s evidence=%s.",
            canonical_url,
            cart_count_before,
            cart_count_after,
            evidence,
        )
        return result

    def _find_variant_control(
        self,
        name: str,
        selectors: tuple[str, ...],
    ) -> Locator | None:
        """Find a visible native variant control or report a hidden requirement."""

        for selector in selectors:
            controls = self.page.locator(selector)
            if controls.count() == 0:
                continue
            control = controls.first
            try:
                if control.is_visible(timeout=self.settings.action_timeout_ms):
                    return control
            except PlaywrightError:
                pass
            if _is_required(control):
                raise VariantSelectionError(
                    f"Required variant {name!r} is present but not visible."
                )
        return None

    def _find_visible_control(
        self,
        selectors: tuple[str, ...],
    ) -> Locator | None:
        """Return the first visible control from an ordered selector fallback."""

        for selector in selectors:
            controls = self.page.locator(selector)
            if controls.count() == 0:
                continue
            control = controls.first
            try:
                if control.is_visible(timeout=self.settings.action_timeout_ms):
                    return control
            except PlaywrightError:
                continue
        return None

    def _set_quantity_one(self) -> None:
        """Enforce the documented one-URL-equals-one-cart-item assumption."""

        control = self._find_visible_control(_QUANTITY_SELECTORS)
        if control is None:
            _LOGGER.info(
                "No visible quantity control; retaining the page default of 1."
            )
            return

        tag_name = control.evaluate(
            "element => element.tagName.toLowerCase()"
        )
        current_value = control.input_value(
            timeout=self.settings.action_timeout_ms
        )
        if not control.is_enabled(timeout=self.settings.action_timeout_ms):
            if current_value == "1":
                _LOGGER.info(
                    "Item quantity is already fixed to 1 by the page."
                )
                return
            raise VariantSelectionError(
                "The disabled quantity control is not fixed to 1 "
                f"(current value={current_value!r})."
            )

        if tag_name == "select":
            quantity_one = control.locator("option[value='1']")
            if quantity_one.count() == 0 or not quantity_one.first.is_enabled():
                raise VariantSelectionError(
                    "The quantity control has no enabled value for 1."
                )
            control.select_option(
                value="1",
                timeout=self.settings.action_timeout_ms,
            )
        elif tag_name == "input":
            control.fill("1", timeout=self.settings.action_timeout_ms)
        else:
            raise VariantSelectionError(
                f"Unsupported quantity control type {tag_name!r}."
            )

        if control.input_value(timeout=self.settings.action_timeout_ms) != "1":
            raise VariantSelectionError("The item quantity could not be fixed to 1.")
        _LOGGER.info("Item quantity fixed to 1.")

    def _read_cart_count(self) -> int | None:
        """Return the visible header cart count when eBay exposes one."""

        for selector in _CART_COUNT_SELECTORS:
            elements = self.page.locator(selector)
            for index in range(elements.count()):
                element = elements.nth(index)
                try:
                    if not element.is_visible(
                        timeout=self.settings.action_timeout_ms
                    ):
                        continue
                    text = element.inner_text(
                        timeout=self.settings.action_timeout_ms
                    )
                except PlaywrightError:
                    continue
                match = re.search(r"\d+", text)
                if match:
                    return int(match.group(0))
        return None

    def _has_add_confirmation(self) -> bool:
        """Return whether a visible live region/dialog confirms the add."""

        for selector in _CONFIRMATION_SELECTORS:
            elements = self.page.locator(selector)
            for index in range(elements.count()):
                element = elements.nth(index)
                try:
                    if not element.is_visible(
                        timeout=self.settings.action_timeout_ms
                    ):
                        continue
                    text = element.inner_text(
                        timeout=self.settings.action_timeout_ms
                    )
                except PlaywrightError:
                    continue
                if _CONFIRMATION_TEXT.search(text):
                    return True
        return False

    def _raise_if_unavailable(self) -> None:
        """Stop before counting success when the listing has ended."""

        try:
            title = self.page.title()
            body = self.page.locator("body").inner_text(
                timeout=min(self.settings.action_timeout_ms, 2_000)
            )
        except PlaywrightError:
            return
        match = _UNAVAILABLE_TEXT.search(f"{title}\n{body}")
        if match:
            raise ItemUnavailableError(
                "The item is unavailable; automation stopped before counting "
                f"an add-to-cart success (marker={match.group(0)!r})."
            )


def _is_required(control: Locator) -> bool:
    """Recognize common HTML and ARIA required-control markers."""

    return any(
        (
            control.get_attribute("required") is not None,
            (control.get_attribute("aria-required") or "").casefold() == "true",
            (control.get_attribute("data-required") or "").casefold() == "true",
        )
    )


def _read_variant_options(control: Locator) -> tuple[VariantOption, ...]:
    """Convert native option elements into validated selectable values."""

    options = control.locator("option")
    values: list[VariantOption] = []
    for index in range(options.count()):
        option = options.nth(index)
        value = (option.get_attribute("value") or "").strip()
        label = " ".join(option.inner_text().split())
        placeholder = (
            value in _PLACEHOLDER_VALUES
            or label.casefold().startswith(_PLACEHOLDER_PREFIXES)
        )
        if not value or not label:
            continue
        values.append(
            VariantOption(
                value=value,
                label=label,
                enabled=option.is_enabled() and not placeholder,
            )
        )
    return tuple(values)
