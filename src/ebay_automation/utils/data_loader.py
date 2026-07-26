"""Safe loader for external YAML test data."""

from __future__ import annotations

from collections.abc import Mapping
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml

from ebay_automation.models import SearchCase


def load_search_cases(path: Path) -> list[SearchCase]:
    """Load external YAML rows into validated :class:`SearchCase` objects.

    The loader converts price text directly to :class:`~decimal.Decimal`, keeps
    the default limit at five, and rejects duplicate IDs so a reviewer can
    identify each data row unambiguously.

    Args:
        path: YAML file containing a top-level ``search_cases`` list.

    Returns:
        Search cases in the same order as the YAML document.

    Raises:
        ValueError: If the YAML structure or any required field is invalid.
    """

    document = _load_yaml_mapping(path)
    raw_cases = document.get("search_cases")
    if not isinstance(raw_cases, list):
        raise ValueError(f"{path}: 'search_cases' must be a list.")

    cases: list[SearchCase] = []
    seen_ids: set[str] = set()
    for index, raw_case in enumerate(raw_cases):
        location = f"{path}: search_cases[{index}]"
        if not isinstance(raw_case, Mapping):
            raise ValueError(f"{location} must be a mapping.")

        case_id = _required_string(raw_case.get("id"), f"{location}.id")
        if case_id in seen_ids:
            raise ValueError(f"{location}.id duplicates '{case_id}'.")

        try:
            max_price = Decimal(str(raw_case.get("max_price")))
        except (InvalidOperation, ValueError) as exc:
            raise ValueError(
                f"{location}.max_price must be a valid decimal value."
            ) from exc

        enabled = raw_case.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError(f"{location}.enabled must be a boolean.")

        limit = raw_case.get("limit", 5)
        if isinstance(limit, bool) or not isinstance(limit, int):
            raise ValueError(f"{location}.limit must be an integer.")

        case = SearchCase(
            case_id=case_id,
            query=_required_string(raw_case.get("query"), f"{location}.query"),
            max_price=max_price,
            limit=limit,
            currency=_required_string(
                raw_case.get("currency", "USD"),
                f"{location}.currency",
            ).upper(),
            enabled=enabled,
        )
        cases.append(case)
        seen_ids.add(case_id)

    return cases


def _load_yaml_mapping(path: Path) -> Mapping[str, Any]:
    """Read YAML safely and require a mapping at the document root."""

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to read test data file '{path}': {exc}") from exc

    try:
        document = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in test data file '{path}': {exc}") from exc

    if not isinstance(document, Mapping):
        raise ValueError(f"{path}: YAML root must be a mapping.")
    return document


def _required_string(value: object, name: str) -> str:
    """Return stripped non-empty text with a field-specific failure message."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value.strip()
