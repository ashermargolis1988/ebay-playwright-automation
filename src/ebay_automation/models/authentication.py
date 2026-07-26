"""Authentication values that must never expose credential contents."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class AccountCredentials:
    """Account credentials loaded exclusively from environment variables.

    ``repr=False`` prevents either secret from appearing in normal object
    representations, assertion output, or logs.
    """

    username: str = field(repr=False)
    password: str = field(repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.username, str) or not self.username.strip():
            raise ValueError("username must be a non-empty string.")
        if not isinstance(self.password, str) or not self.password.strip():
            raise ValueError("password must be a non-empty string.")


@dataclass(frozen=True, slots=True)
class ChallengeDetails:
    """Sanitized, non-secret evidence describing why automation stopped."""

    reason: str
    title: str
    url: str
    marker: str | None = None
