"""Verify the approved CLI defaults using the PostgreSQL app fixture."""

from app.warehouse_loader import load_codenet


def test_cli_resource_defaults(app):
    defaults = {
        parameter.name: parameter.default
        for parameter in load_codenet.params
    }

    assert defaults["memory_limit"] == "512MB"
    assert defaults["threads"] == 1
    assert defaults["batch_size"] == 2000
    assert defaults["spill_dir"] == "/app/manifests/duckdb_tmp"