"""Complete data-driven shopping flows for local and opt-in live execution."""

from __future__ import annotations

import logging
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from zipfile import ZipFile, is_zipfile

import pytest
from playwright.sync_api import Page, Route

from ebay_automation.config import Settings
from ebay_automation.models import SearchCase
from ebay_automation.services import ShoppingFlow

pytestmark = pytest.mark.e2e


def _shoes_case(search_cases: tuple[SearchCase, ...]) -> SearchCase:
    return next(case for case in search_cases if case.case_id == "shoes_under_budget")


def _route_complete_store(page: Page, project_root: Path) -> None:
    search_results = (
        project_root / "tests" / "fixtures" / "search_results.html"
    ).read_text(encoding="utf-8")
    item = (
        project_root / "tests" / "fixtures" / "item_add_success.html"
    ).read_text(encoding="utf-8")
    advanced_search = """
    <html>
      <body>
        <form action="/sch/i.html" method="get">
          <input id="_nkw" name="_nkw" aria-label="Search keywords">
          <input name="_udhi" aria-label="Maximum price">
          <button type="submit">Search</button>
        </form>
      </body>
    </html>
    """
    cart = """
    <html>
      <body>
        <div data-test-id="SUBTOTAL">
          <span>Subtotal (3 items)</span>
          <span data-test-id="SUBTOTAL_AMOUNT">US $272.65</span>
        </div>
      </body>
    </html>
    """

    def fulfill(body: str):
        def handler(route: Route) -> None:
            route.fulfill(status=200, content_type="text/html", body=body)

        return handler

    page.route("**/sch/ebayadvsearch", fulfill(advanced_search))
    page.route("**/sch/i.html*", fulfill(search_results))
    page.route("**/itm/*", fulfill(item))
    page.route("https://cart.ebay.com/**", fulfill(cart))


def test_complete_data_driven_guest_flow(
    page: Page,
    app_settings: Settings,
    search_cases: tuple[SearchCase, ...],
    project_root: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    case = _shoes_case(search_cases)
    assert (case.query, case.max_price, case.limit) == (
        "shoes",
        Decimal("220.00"),
        5,
    )
    _route_complete_store(page, project_root)
    settings = replace(
        app_settings,
        artifact_directory=tmp_path / "artifacts",
    )
    flow = ShoppingFlow(page, settings)

    with caplog.at_level(logging.INFO):
        flow.authenticate()
        urls = flow.search_items_by_name_under_price(
            case.query,
            case.max_price,
            case.limit,
        )
        flow.add_items_to_cart(urls)
        flow.assert_cart_total_not_exceeds(case.max_price, len(urls))

    assert urls == [
        "https://www.ebay.com/itm/111111111111",
        "https://www.ebay.com/itm/222222222222",
        "https://www.ebay.com/itm/666666666666",
    ]
    item_screenshots = list(
        (tmp_path / "artifacts" / "items").glob("*_added.png")
    )
    cart_screenshots = list(
        (tmp_path / "artifacts" / "cart").glob("*_cart.png")
    )
    cart_traces = list(
        (tmp_path / "artifacts" / "cart").glob("*_cart_trace.zip")
    )
    assert len(item_screenshots) == len(urls)
    assert len(cart_screenshots) == 1
    assert len(cart_traces) == 1
    assert is_zipfile(cart_traces[0])
    with ZipFile(cart_traces[0]) as archive:
        assert any(name.endswith(".trace") for name in archive.namelist())
    assert caplog.text.count("item_add_success") == len(urls)
    assert "cart_total_within_budget actual=272.65 allowed=660.00" in caplog.text


@pytest.mark.live
def test_live_data_driven_guest_flow(
    page: Page,
    app_settings: Settings,
    search_cases: tuple[SearchCase, ...],
) -> None:
    """Contact live eBay only after the reviewer supplies --run-live-ebay."""

    case = _shoes_case(search_cases)
    flow = ShoppingFlow(page, app_settings)
    flow.authenticate()
    urls = flow.search_items_by_name_under_price(
        case.query,
        case.max_price,
        case.limit,
    )
    if not urls:
        pytest.skip(
            "eBay returned no eligible items; zero results are valid by assignment."
        )
    flow.add_items_to_cart(urls)
    flow.assert_cart_total_not_exceeds(case.max_price, len(urls))
