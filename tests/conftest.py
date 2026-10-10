import pytest
from flask import Flask
from app.extensions import db
import app.models  # Import để SQLAlchemy đọc MetaData


@pytest.fixture(scope="session")
def app():
    app = Flask(__name__)
    # Thay đổi URL tùy vào cấu hình dev. Mặc định postgres docker compose
    app.config["SQLALCHEMY_DATABASE_URI"] = "postgresql://postgres:postgres@localhost:5432/postgres"
    app.config["TESTING"] = True

    db.init_app(app)
    with app.app_context():
        db.create_all()
        yield app
        db.drop_all()


@pytest.fixture
def db_session(app):
    with app.app_context():
        # Dùng SAVEPOINT để rollback toàn bộ thay đổi sau mỗi test
        session = db.session
        session.begin_nested()
        yield session
        session.rollback()