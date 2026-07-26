"""Focused browser tests for XPath result collection and pagination."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import Page, Route

from ebay_automation.config import Settings
from ebay_automation.pages import SearchResultsPage

pytestmark = [pytest.mark.component, pytest.mark.search]

_FIRST_PAGE = "https://www.ebay.com/sch/i.html?_nkw=shoes&_pgn=1"


def _load_result_fixture(page: Page, project_root: Path) -> None:
    html = (
        project_root / "tests" / "fixtures" / "search_results.html"
    ).read_text(encoding="utf-8")
    page.set_content(html, wait_until="domcontentloaded")


def _serve_pages(
    page: Page,
    project_root: Path,
    files_by_page: Mapping[str, str],
) -> list[str]:
    requested_pages: list[str] = []
    fixture_directory = project_root / "tests" / "fixtures" / "pagination"

    def handle(route: Route) -> None:
        page_number = parse_qs(urlsplit(route.request.url).query).get(
            "_pgn",
            ["1"],
        )[0]
        requested_pages.append(page_number)
        fixture_name = files_by_page[page_number]
        route.fulfill(
            status=200,
            content_type="text/html",
            body=(fixture_directory / fixture_name).read_text(encoding="utf-8"),
        )

    page.route("**/sch/i.html*", handle)
    page.goto(_FIRST_PAGE, wait_until="domcontentloaded")
    return requested_pages


def _three_pages() -> dict[str, str]:
    return {
        "1": "page_1.html",
        "2": "page_2.html",
        "3": "page_3.html",
    }


def test_collects_first_eligible_urls_in_order(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    _load_result_fixture(page, project_root)

    urls = SearchResultsPage(page, app_settings).collect_item_urls(
        Decimal("220.00"),
        limit=5,
    )

    assert urls == [
        "https://www.ebay.com/itm/111111111111",
        "https://www.ebay.com/itm/222222222222",
        "https://www.ebay.com/itm/666666666666",
    ]


def test_paginates_and_stops_at_the_limit(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    requested = _serve_pages(page, project_root, _three_pages())

    urls = SearchResultsPage(page, app_settings).collect_item_urls(
        Decimal("220.00"),
        limit=3,
    )

    assert urls == [
        "https://www.ebay.com/itm/100000000001",
        "https://www.ebay.com/itm/100000000002",
        "https://www.ebay.com/itm/100000000003",
    ]
    assert requested == ["1", "2"]


def test_returns_fewer_items_when_results_end(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    requested = _serve_pages(page, project_root, _three_pages())

    urls = SearchResultsPage(page, app_settings).collect_item_urls(
        Decimal("220.00"),
        limit=5,
    )

    assert len(urls) == 4
    assert requested == ["1", "2", "3"]


def test_empty_results_are_valid(
    page: Page,
    app_settings: Settings,
    project_root: Path,
) -> None:
    requested = _serve_pages(page, project_root, {"1": "empty.html"})

    assert SearchResultsPage(page, app_settings).collect_item_urls(
        Decimal("220.00"),
        limit=5,
    ) == []
    assert requested == ["1"]
