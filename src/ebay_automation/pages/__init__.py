"""Page Object Model boundaries for eBay browser interactions."""

from ebay_automation.pages.authentication_page import AuthenticationPage
from ebay_automation.pages.base_page import BasePage
from ebay_automation.pages.cart_page import CartPage
from ebay_automation.pages.home_page import HomePage
from ebay_automation.pages.item_page import ItemPage
from ebay_automation.pages.search_results_page import SearchResultsPage

__all__ = [
    "AuthenticationPage",
    "BasePage",
    "CartPage",
    "HomePage",
    "ItemPage",
    "SearchResultsPage",
]
