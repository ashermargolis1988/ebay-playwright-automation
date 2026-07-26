"""Typed application settings loaded from YAML with environment overrides."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ebay_automation.models.authentication import AccountCredentials

_DEFAULT_CONFIG_PATH = Path("config/environments.yaml")
_SUPPORTED_AUTH_MODES = frozenset({"guest", "account"})


@dataclass(frozen=True, slots=True)
class Settings:
    """Validated technical settings shared by the complete browser flow.

    Business test data such as query, price, and limit belongs in
    ``test_data/search_cases.yaml`` rather than in this object.
    """

    profile: str
    base_url: str
    locale: str
    currency: str
    auth_mode: str
    headless: bool
    action_timeout_ms: int
    navigation_timeout_ms: int
    max_pages: int
    random_seed: int
    artifact_directory: Path
    account_credentials: AccountCredentials | None = field(
        default=None,
        repr=False,
    )


def load_settings(
    config_path: Path = _DEFAULT_CONFIG_PATH,
    environ: Mapping[str, str] | None = None,
) -> Settings:
    """Load one YAML profile and apply supported environment overrides.

    Resolution order is ``selected YAML profile -> environment variables``.
    Credentials are never read from YAML: Account Mode accepts them only from
    ``EBAY_USERNAME`` and ``EBAY_PASSWORD``.

    Args:
        config_path: YAML file containing ``default_profile`` and ``profiles``.
        environ: Optional environment mapping, primarily useful for controlled
            tests. The process environment is used when omitted.

    Returns:
        An immutable, fully validated :class:`Settings` instance.

    Raises:
        ValueError: If the file, selected profile, override, or credentials are
            missing or invalid.
    """

    source = _load_yaml_mapping(config_path)
    profiles = source.get("profiles")
    if not isinstance(profiles, Mapping) or not profiles:
        raise ValueError(f"{config_path}: 'profiles' must be a non-empty mapping.")

    environment = os.environ if environ is None else environ
    default_profile = _required_string(
        source.get("default_profile"),
        f"{config_path}: 'default_profile'",
    )
    profile_name = environment.get("EBAY_PROFILE", default_profile).strip()
    if not profile_name:
        raise ValueError("EBAY_PROFILE must not be blank.")

    raw_profile = profiles.get(profile_name)
    if not isinstance(raw_profile, Mapping):
        available = ", ".join(sorted(str(name) for name in profiles))
        raise ValueError(
            f"Unknown profile '{profile_name}'. Available profiles: {available}."
        )

    # Copy the selected profile so environment overrides never mutate the
    # parsed YAML document.
    values: dict[str, Any] = dict(raw_profile)
    overrides = {
        "base_url": "EBAY_BASE_URL",
        "locale": "EBAY_LOCALE",
        "currency": "EBAY_CURRENCY",
        "auth_mode": "EBAY_AUTH_MODE",
        "headless": "EBAY_HEADLESS",
        "action_timeout_ms": "EBAY_ACTION_TIMEOUT_MS",
        "navigation_timeout_ms": "EBAY_NAVIGATION_TIMEOUT_MS",
        "max_pages": "EBAY_MAX_PAGES",
        "random_seed": "EBAY_RANDOM_SEED",
        "artifact_directory": "EBAY_ARTIFACT_DIRECTORY",
    }
    for field_name, variable_name in overrides.items():
        if variable_name in environment:
            values[field_name] = environment[variable_name]

    base_url = _required_string(values.get("base_url"), "base_url")
    if not base_url.startswith(("https://", "http://")):
        raise ValueError("base_url must start with 'https://' or 'http://'.")

    auth_mode = _required_string(values.get("auth_mode"), "auth_mode").lower()
    if auth_mode not in _SUPPORTED_AUTH_MODES:
        supported = ", ".join(sorted(_SUPPORTED_AUTH_MODES))
        raise ValueError(f"auth_mode must be one of: {supported}.")
    account_credentials = _load_account_credentials(environment, auth_mode)

    action_timeout_ms = _parse_integer(
        values.get("action_timeout_ms"),
        "action_timeout_ms",
    )
    navigation_timeout_ms = _parse_integer(
        values.get("navigation_timeout_ms"),
        "navigation_timeout_ms",
    )
    max_pages = _parse_integer(values.get("max_pages"), "max_pages")
    random_seed = _parse_integer(
        values.get("random_seed"),
        "random_seed",
        positive=False,
    )

    return Settings(
        profile=profile_name,
        base_url=base_url,
        locale=_required_string(values.get("locale"), "locale"),
        currency=_required_string(values.get("currency"), "currency").upper(),
        auth_mode=auth_mode,
        headless=_parse_boolean(values.get("headless"), "headless"),
        action_timeout_ms=action_timeout_ms,
        navigation_timeout_ms=navigation_timeout_ms,
        max_pages=max_pages,
        random_seed=random_seed,
        artifact_directory=Path(
            _required_string(values.get("artifact_directory"), "artifact_directory")
        ),
        account_credentials=account_credentials,
    )


def _load_yaml_mapping(path: Path) -> Mapping[str, Any]:
    """Read YAML safely and require a mapping at the document root."""

    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"Unable to read configuration file '{path}': {exc}") from exc

    try:
        document = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise ValueError(f"Invalid YAML in configuration file '{path}': {exc}") from exc

    if not isinstance(document, Mapping):
        raise ValueError(f"{path}: YAML root must be a mapping.")
    return document


def _required_string(value: object, name: str) -> str:
    """Return stripped non-empty text or raise a field-specific error."""

    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string.")
    return value.strip()


def _parse_boolean(value: object, name: str) -> bool:
    """Accept YAML booleans and common environment-variable spellings."""

    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
    raise ValueError(
        f"{name} must be a boolean or one of: true/false, 1/0, yes/no, on/off."
    )


def _parse_integer(value: object, name: str, *, positive: bool = True) -> int:
    """Parse an integer without silently accepting booleans or fractions."""

    if isinstance(value, bool):
        raise ValueError(f"{name} must be an integer.")
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, str):
        normalized = value.strip()
        unsigned = (
            normalized[1:]
            if normalized.startswith(("+", "-"))
            else normalized
        )
        if not unsigned.isdecimal():
            raise ValueError(f"{name} must be an integer.")
        parsed = int(normalized)
    else:
        raise ValueError(f"{name} must be an integer.")
    if positive and parsed <= 0:
        raise ValueError(f"{name} must be greater than zero.")
    return parsed


def _load_account_credentials(
    environment: Mapping[str, str],
    auth_mode: str,
) -> AccountCredentials | None:
    """Load credentials only for Account Mode and only from the environment."""

    if auth_mode == "guest":
        return None

    missing = [
        variable
        for variable in ("EBAY_USERNAME", "EBAY_PASSWORD")
        if not environment.get(variable, "").strip()
    ]
    if missing:
        names = ", ".join(missing)
        raise ValueError(
            f"Account authentication requires non-empty environment variables: {names}."
        )

    return AccountCredentials(
        username=environment["EBAY_USERNAME"],
        password=environment["EBAY_PASSWORD"],
    )
