"""Authentication page boundary."""

from __future__ import annotations

import logging

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from ebay_automation.errors import AuthenticationError
from ebay_automation.pages.base_page import BasePage

_LOGGER = logging.getLogger(__name__)

_SIGN_IN_LINK = "a[href*='signin.ebay.com']"
_USER_ID_INPUT = "#userid"
_CONTINUE_BUTTON = "#signin-continue-btn"
_PASSWORD_INPUT = "#pass"
_SUBMIT_BUTTON = "#sgnBt"


class AuthenticationPage(BasePage):
    """Apply Guest Mode or the optional environment-backed account login."""

    def authenticate(self) -> None:
        """Authenticate according to ``settings.auth_mode``.

        Guest Mode is an intentional no-op because the assignment supplies no
        credentials. Account Mode performs the two-step username/password flow
        without writing secret values to logs or object representations.
        """

        self._raise_if_challenge()
        if self.settings.auth_mode == "guest":
            _LOGGER.info("Guest Mode selected; no credentials will be submitted.")
            return

        credentials = self.settings.account_credentials
        if credentials is None:
            raise AuthenticationError(
                "Account mode requires credentials loaded from environment variables."
            )

        self._open_sign_in_page()
        self._raise_if_challenge()

        user_id = self.page.locator(_USER_ID_INPUT)
        try:
            user_id.wait_for(
                state="visible",
                timeout=self.settings.action_timeout_ms,
            )
        except PlaywrightTimeoutError as exc:
            self._raise_if_challenge()
            raise AuthenticationError(
                "The eBay username step did not become available."
            ) from exc
        user_id.fill(credentials.username)
        self.page.locator(_CONTINUE_BUTTON).click(
            timeout=self.settings.action_timeout_ms
        )

        password = self.page.locator(_PASSWORD_INPUT)
        try:
            password.wait_for(
                state="visible",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightTimeoutError as exc:
            self._raise_if_challenge()
            raise AuthenticationError(
                "The eBay password step did not become available."
            ) from exc
        self._raise_if_challenge()

        password.fill(credentials.password)
        self.page.locator(_SUBMIT_BUTTON).click(
            timeout=self.settings.action_timeout_ms
        )
        try:
            password.wait_for(
                state="hidden",
                timeout=self.settings.navigation_timeout_ms,
            )
        except PlaywrightTimeoutError as exc:
            self._raise_if_challenge()
            raise AuthenticationError(
                "The eBay sign-in form remained visible after submission."
            ) from exc
        self._raise_if_challenge()
        _LOGGER.info("Account authentication completed without logging credentials.")

    def _open_sign_in_page(self) -> None:
        """Navigate to the sign-in target exposed by the current eBay page."""

        if "signin.ebay." in self.page.url.lower():
            return

        if not self.page.url.startswith(self.settings.base_url):
            self.page.goto(
                self.settings.base_url,
                wait_until="domcontentloaded",
                timeout=self.settings.navigation_timeout_ms,
            )
            self._raise_if_challenge()

        links = self.page.locator(_SIGN_IN_LINK)
        if links.count() == 0:
            raise AuthenticationError(
                "The eBay sign-in link was not found on the current page."
            )

        href = links.first.get_attribute("href")
        if not href:
            raise AuthenticationError("The eBay sign-in link has no target URL.")
        self.page.goto(
            href,
            wait_until="domcontentloaded",
            timeout=self.settings.navigation_timeout_ms,
        )
