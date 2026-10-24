"""Check production ingest paths without accessing VPS staging."""

from pathlib import Path

from sqlalchemy import text

from app.extensions import db

ROOT = Path(__file__).resolve().parents[2]


def test_production_ingest_mounts(app):
    with app.app_context():
        assert db.engine.dialect.name == "postgresql"
        with db.engine.connect() as connection:
            assert connection.scalar(
                text("SELECT count(*) FROM alembic_version")
            ) == 1

    production = (ROOT / "docker-compose.prod.yml").read_text(
        encoding="utf-8"
    )
    app_service = production.split("\n  app:\n", 1)[1].split(
        "\n  metabase:\n", 1
    )[0]

    assert "\n      STAGING_DIR: /data/staging\n" in app_service
    assert (
        "\n      - /srv/guidelet/staging:/data/staging:ro\n"
        in app_service
    )
    assert (
        "\n      - /srv/guidelet/manifests:/app/manifests:rw\n"
        in app_service
    )

    development = (ROOT / "docker-compose.override.yml").read_text(
        encoding="utf-8"
    )
    assert "/srv/guidelet/staging" not in development
    assert "/srv/guidelet/manifests" not in development
    assert "STAGING_DIR" not in development