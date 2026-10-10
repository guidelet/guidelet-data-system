import pytest
from app import create_app
from app.extensions import db
import app.models  # Import để SQLAlchemy đọc MetaData


@pytest.fixture(scope="session")
def app():
    # Sử dụng luôn factory app với config đã load từ môi trường dev
    app = create_app()
    app.config["TESTING"] = True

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