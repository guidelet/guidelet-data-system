import os

import pytest
import sqlalchemy as sa
from flask_migrate import upgrade
from sqlalchemy.exc import OperationalError, ProgrammingError

from app import create_app
from app.extensions import db


def _create_test_db(base_url):
    parts = base_url.rsplit("/", 1)
    base_uri = parts[0]
    db_name = parts[1].split("?")[0]
    test_db_name = f"{db_name}_test"

    engine = sa.create_engine(f"{base_uri}/postgres", isolation_level="AUTOCOMMIT")
    try:
        with engine.connect() as conn:
            try:
                conn.execute(sa.text(f"CREATE DATABASE {test_db_name}"))
            except ProgrammingError as e:
                if "already exists" not in str(e):
                    if "permission denied" in str(e).lower():
                        pytest.exit(
                            f"LỖI: User DB không có quyền CREATEDB. Chi tiết: {e}"
                        )
                    raise
    except OperationalError as e:
        pytest.exit(f"Không thể kết nối DB để tạo test DB: {e}")

    return f"{base_uri}/{test_db_name}"


@pytest.fixture(scope="session")
def app():
    base_url = os.environ.get("DATABASE_URL")
    if not base_url:
        from app.config import _database_url

        base_url = _database_url()

    test_url = _create_test_db(base_url)
    app = create_app({"SQLALCHEMY_DATABASE_URI": test_url, "TESTING": True})

    with app.app_context():
        upgrade()
        yield app


@pytest.fixture
def db_session(app):
    with app.app_context():
        session = db.session
        session.begin_nested()
        yield session
        session.rollback()
        session.remove()



@pytest.fixture
def transaction_connection(app):
    """One external transaction; domain fixtures keep their original savepoints."""
    with db.engine.connect() as connection:
        transaction = connection.begin()
        try:
            yield connection
        finally:
            transaction.rollback()
