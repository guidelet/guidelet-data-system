import os
from urllib.parse import quote_plus

from .scoring.auth import decode_scorer_users


def _database_url() -> str:
    """Ưu tiên DATABASE_URL; nếu thiếu thì ghép từ POSTGRES_*."""
    if url := os.environ.get("DATABASE_URL"):
        return url
    user = os.environ["POSTGRES_USER"]
    password = quote_plus(os.environ["POSTGRES_PASSWORD"])
    host = os.environ.get("POSTGRES_HOST", "db")
    port = os.environ.get("POSTGRES_PORT", "5432")
    name = os.environ["POSTGRES_DB"]
    return f"postgresql+psycopg://{user}:{password}@{host}:{port}/{name}"


def load_config() -> dict:
    """Đọc biến môi trường lúc tạo app, không đọc lúc import module."""
    return {
        "SECRET_KEY": os.environ["SECRET_KEY"],
        "SQLALCHEMY_DATABASE_URI": _database_url(),
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "SCORER_USERS": decode_scorer_users(
            os.environ.get("SCORER_USERS_B64", "")
        ),
        "SESSION_COOKIE_SAMESITE": "Lax",
    }