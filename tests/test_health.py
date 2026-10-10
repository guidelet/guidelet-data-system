import os

import pytest

from app import create_app

# CI đặt DATABASE_URL; container dev có POSTGRES_* từ env_file. Không có cả hai thì bỏ qua.
HAS_DB = "DATABASE_URL" in os.environ or "POSTGRES_USER" in os.environ
pytestmark = pytest.mark.skipif(not HAS_DB, reason="cần Postgres")


@pytest.fixture
def client():
    app = create_app({"TESTING": True})
    return app.test_client()


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.get_json()["db"] == "ok"
