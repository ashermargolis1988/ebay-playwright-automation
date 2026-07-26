"""Focused browser tests for variants, add-to-cart, and cart budget."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from html import escape
from pathlib import Path
from unittest.mock import MagicMock
from zipfile import is_zipfile

import pytest
from playwright.sync_api import Page, Route

from ebay_automation.config import Settings
from ebay_automation.errors import ChallengeDetectedError, VariantSelectionError
from ebay_automation.models import ItemConfiguration
from ebay_automation.pages import ItemPage
from ebay_automation.services import ShoppingFlow

pytestmark = [pytest.mark.component, pytest.mark.cart]

_ITEM_URL = "https://www.ebay.com/itm/100000000001"


def _load_fixture(page: Page, project_root: Path, name: str) -> None:
    page.set_content(
        (project_root / "tests" / "fixtures" / name).read_text(encoding="utf-8"),
        wait_until="domcontentloaded",
    )


def _serve_item(
    page: Page,
    project_root: Path,
    fixture_name: str,
) -> None:
    body = (
        project_root / "tests" / "fixtures" / fixture_name
    ).read_text(encoding="utf-8")

    def handle(route: Route) -> None:
        route.fulfill(status=200, content_type="text/html", body=body)

    page.route("**/itm/100000000001", handle)


def _route_cart(
    page: Page,
    subtotal: str,
    *,
    fail_first: bool = False,
) -> list[str]:
    requested_urls: list[str] = []
    encoded_subtotal = escape(subtotal)
    body = f"""
    <html>
      <body>
        <div data-test-id="SUBTOTAL">
          <span>Subtotal</span>
          <span data-test-id="SUBTOTAL_AMOUNT">{encoded_subtotal}</span>
        </div>
      </body>
    </html>
    """

    def serve_cart(route: Route) -> None:
        requested_urls.append(route.request.url)
        if fail_first and len(requested_urls) == 1:
            route.fulfill(
                status=200,
                content_type="text/html",
                body=(
                    "<html><body><h1>SORRY</h1>"
                    "<p>Something went wrong on our end.</p>"
                    "<p>Please go back and try again.</p></body></html>"
                ),
            )
            return
        route.fulfill(status=200, content_type="text/html", body=body)

    page.route("https://cart.ebay.com/**", serve_cart)
    return requested_urls


def test_selects_enabled_variants_and_quantity_one(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _load_fixture(page, project_root, "item_variants.html")

    configuration = ItemPage(page, app_settings).configure_item()
    selected = configuration.as_dict()

    assert selected["size"] in {"Medium", "Large"}
    assert selected["color"] in {"Red", "Green"}
    assert configuration.quantity == 1
    assert page.locator("select[name='quantity']").input_value() == "1"


def test_supports_current_ebay_custom_variant_lists(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _load_fixture(page, project_root, "item_custom_variants.html")

    selected = ItemPage(page, app_settings).configure_item().as_dict()

    assert selected["color"] == "Black"
    assert selected["size"] in {"40", "41"}
    assert page.locator("[role='option']:visible").count() == 0


def test_required_variant_without_enabled_value_fails(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _load_fixture(page, project_root, "item_no_enabled_variant.html")

    with pytest.raises(VariantSelectionError, match="No enabled values"):
        ItemPage(page, app_settings).configure_item()


def test_item_configuration_requires_integer_quantity_one() -> None:
    for invalid_quantity in (True, 1.0):
        with pytest.raises(ValueError, match="must be the integer 1"):
            ItemConfiguration(
                variants=(),
                quantity=invalid_quantity,  # type: ignore[arg-type]
            )


def test_add_to_cart_requires_accepted_state_change(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _serve_item(page, project_root, "item_add_success.html")

    result = ItemPage(page, app_settings).add_to_cart(_ITEM_URL)

    assert result.item_url == _ITEM_URL
    assert result.cart_count_before == 2
    assert result.cart_count_after == 3
    assert result.configuration.quantity == 1


def test_visible_challenge_stops_before_cart_click(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _serve_item(page, project_root, "item_challenge.html")

    with pytest.raises(ChallengeDetectedError):
        ItemPage(page, app_settings).add_to_cart(_ITEM_URL)

    assert page.evaluate("window.addToCartClicks || 0") == 0


def test_cart_total_at_budget_writes_screenshot_and_trace(
    page: Page,
    app_settings: Settings,
    tmp_path: Path,
) -> None:
    requested_urls = _route_cart(
        page,
        "US $440.00",
        fail_first=True,
    )
    settings = replace(
        app_settings,
        artifact_directory=tmp_path / "artifacts",
    )

    ShoppingFlow(page, settings).assert_cart_total_not_exceeds(
        Decimal("220.00"),
        2,
    )

    evidence_directory = tmp_path / "artifacts" / "cart"
    screenshots = list(evidence_directory.glob("*_cart.png"))
    traces = list(evidence_directory.glob("*_cart_trace.zip"))
    assert requested_urls == [
        "https://cart.ebay.com/",
        "https://cart.ebay.com/",
    ]
    assert len(screenshots) == 1
    assert len(traces) == 1
    assert screenshots[0].stat().st_size > 0
    assert traces[0].stat().st_size > 0
    assert is_zipfile(traces[0])


def test_cart_total_above_budget_fails(
    app_settings: Settings,
) -> None:
    flow = ShoppingFlow(MagicMock(spec=Page), app_settings)
    flow.cart_page = MagicMock()
    flow.cart_page.read_total.return_value = Decimal("440.01")

    with pytest.raises(
        AssertionError,
        match=r"actual=440\.01 expected_max=440\.00",
    ):
        flow.assert_cart_total_not_exceeds(Decimal("220.00"), 2)

    flow.cart_page.capture_success_evidence.assert_not_called()
