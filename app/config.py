"""Validate an environment snapshot once per application factory call."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote_plus

from app.common.credentials import decode_scorer_users


class ConfigurationError(ValueError):
    """Required startup configuration is absent."""


def _require(environment: Mapping[str, str], *names: str) -> None:
    missing = [name for name in names if name not in environment]
    if missing:
        raise ConfigurationError("Missing required environment variables: " + ", ".join(missing))


def _database_url(environment: Mapping[str, str] | None = None) -> str:
    environment = dict(os.environ) if environment is None else environment
    if url := environment.get("DATABASE_URL"):
        return url
    _require(environment, "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")
    user = environment["POSTGRES_USER"]
    password = quote_plus(environment["POSTGRES_PASSWORD"])
    host = environment.get("POSTGRES_HOST", "db")
    port = environment.get("POSTGRES_PORT", "5432")
    name = environment["POSTGRES_DB"]
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


@dataclass(frozen=True)
class Settings:
    secret_key: str
    database_url: str
    scorer_users: dict[str, str]

    @classmethod
    def from_environment(cls, environment: Mapping[str, str] | None = None) -> "Settings":
        snapshot = dict(os.environ if environment is None else environment)
        required = ["SECRET_KEY"]
        if not snapshot.get("DATABASE_URL"):
            required.extend(("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"))
        _require(snapshot, *required)
        return cls(snapshot["SECRET_KEY"], _database_url(snapshot),
                   decode_scorer_users(snapshot.get("SCORER_USERS_B64", "")))

    def flask_mapping(self) -> dict[str, object]:
        return {
            "SECRET_KEY": self.secret_key,
            "SQLALCHEMY_DATABASE_URI": self.database_url,
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
            "SCORER_USERS": self.scorer_users,
            "SESSION_COOKIE_SAMESITE": "Lax",
        }


def load_config() -> dict[str, object]:
    return Settings.from_environment().flask_mapping()
