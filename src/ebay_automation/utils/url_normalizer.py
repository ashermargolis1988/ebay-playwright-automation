"""Canonical eBay item URL handling."""

from __future__ import annotations

import re
from urllib.parse import urljoin, urlsplit

_ITEM_PATH = re.compile(
    r"/itm/(?:[^/?#]+/)?(?P<item_id>\d{9,15})(?:[/?#]|$)",
    re.IGNORECASE,
)


def canonicalize_ebay_item_url(url: str, *, base_url: str) -> str:
    """Return ``<configured-origin>/itm/<item-id>`` for a valid eBay URL.

    Canonicalization removes titles, query parameters, fragments, and tracking
    data. It also rejects foreign hosts, allowing deduplication before the
    browser opens any product page.
    """

    if not isinstance(url, str) or not url.strip():
        raise ValueError("Item URL must be a non-empty string.")
    if not isinstance(base_url, str) or not base_url.strip():
        raise ValueError("Base URL must be a non-empty string.")

    base = urlsplit(base_url)
    resolved = urlsplit(urljoin(base_url.rstrip("/") + "/", url.strip()))
    if not base.scheme or not base.netloc or not base.hostname:
        raise ValueError("Base URL must contain a scheme and hostname.")
    if not resolved.hostname or resolved.hostname.lower() not in _allowed_hosts(
        base.hostname
    ):
        raise ValueError("Item URL host does not match the configured eBay site.")

    match = _ITEM_PATH.search(resolved.path)
    if match is None:
        raise ValueError("Item URL does not contain a valid numeric eBay item ID.")
    return f"{base.scheme}://{base.netloc}/itm/{match.group('item_id')}"


def _allowed_hosts(base_hostname: str) -> frozenset[str]:
    """Allow the configured eBay host with or without the ``www`` prefix."""

    normalized = base_hostname.lower()
    root = normalized.removeprefix("www.")
    return frozenset({root, f"www.{root}"})
