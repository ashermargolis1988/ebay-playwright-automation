"""Shared pytest configuration and foundation fixtures."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from ebay_automation.config import Settings, load_settings
from ebay_automation.models import SearchCase
from ebay_automation.utils import load_search_cases

_REPORT_DIRECTORIES = (
    Path("reports/html"),
    Path("reports/junit"),
    Path("reports/playwright"),
    Path("reports/artifacts"),
    Path("reports/screenshots"),
    Path("reports/traces"),
    Path("reports/logs"),
    Path("reports/pytest-temp"),
)


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("ebay")
    group.addoption(
        "--run-live-ebay",
        action="store_true",
        default=False,
        help="Run tests that contact live eBay and may modify a guest cart.",
    )


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config: pytest.Config) -> None:
    """Create report parents before report plugins attempt to write files."""

    for relative_path in _REPORT_DIRECTORIES:
        config.rootpath.joinpath(relative_path).mkdir(parents=True, exist_ok=True)


def pytest_collection_modifyitems(
    config: pytest.Config,
    items: list[pytest.Item],
) -> None:
    if config.getoption("--run-live-ebay"):
        return
    skip_live = pytest.mark.skip(
        reason="live eBay test requires the explicit --run-live-ebay option"
    )
    for item in items:
        if "live" in item.keywords:
            item.add_marker(skip_live)


@pytest.hookimpl(optionalhook=True)
def pytest_metadata(
    metadata: dict[str, Any],
    config: pytest.Config,
) -> None:
    settings = load_settings(config.rootpath / "config/environments.yaml")
    browsers = config.getoption("browser")
    metadata["eBay profile"] = settings.profile
    metadata["Authentication mode"] = settings.auth_mode
    metadata["Browser"] = ", ".join(browsers)
    metadata["Currency"] = settings.currency


@pytest.fixture(scope="session")
def project_root(pytestconfig: pytest.Config) -> Path:
    return pytestconfig.rootpath


@pytest.fixture(scope="session")
def app_settings(project_root: Path) -> Settings:
    return load_settings(project_root / "config/environments.yaml")


@pytest.fixture(scope="session")
def search_cases(project_root: Path) -> tuple[SearchCase, ...]:
    cases = load_search_cases(project_root / "test_data/search_cases.yaml")
    return tuple(case for case in cases if case.enabled)


@pytest.fixture(scope="session")
def base_url(app_settings: Settings) -> str:
    return app_settings.base_url


@pytest.fixture(scope="session")
def browser_context_args(
    browser_context_args: dict[str, Any],
    app_settings: Settings,
) -> dict[str, Any]:
    """Extend pytest-playwright context defaults without replacing lifecycle logic."""

    return {**browser_context_args, "locale": app_settings.locale}
