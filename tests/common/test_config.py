"""Configuration precedence, snapshot isolation and actionable startup errors."""

import pytest

from app.config import ConfigurationError, Settings


@pytest.mark.parametrize("environment, missing", [
    ({}, ["SECRET_KEY", "POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB"]),
    ({"DATABASE_URL": "postgresql://example/db"}, ["SECRET_KEY"]),
    ({"SECRET_KEY": "private", "POSTGRES_USER": "user"}, ["POSTGRES_PASSWORD", "POSTGRES_DB"]),
])
def test_missing_configuration_names_all_missing_variables(environment, missing):
    with pytest.raises(ConfigurationError) as error:
        Settings.from_environment(environment)
    assert str(error.value) == "Missing required environment variables: " + ", ".join(missing)
    assert "private" not in str(error.value)


def test_database_url_precedence_and_snapshot():
    environment = {"SECRET_KEY": "first", "DATABASE_URL": "postgresql://example/db"}
    settings = Settings.from_environment(environment)
    environment["SECRET_KEY"] = "second"
    assert settings.secret_key == "first"
    assert settings.flask_mapping()["SQLALCHEMY_DATABASE_URI"] == "postgresql://example/db"
    assert settings.scorer_users == {}


def test_postgres_password_encoding_and_defaults():
    settings = Settings.from_environment({
        "SECRET_KEY": "test", "POSTGRES_USER": "reader",
        "POSTGRES_PASSWORD": "p@ss word/+", "POSTGRES_DB": "warehouse",
    })
    assert settings.database_url == "postgresql+psycopg://reader:p%40ss+word%2F%2B@db:5432/warehouse"
