"""Thin Flask commands for ingest and the read-only VPS precheck."""

import json
from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.warehouse.inputs import WarehouseInputError
from app.warehouse.openr1.options import OpenR1Options
from app.warehouse.openr1.repository import source_counts
from app.warehouse.openr1.service import run_ingest
from app.warehouse.openr1.staging import inventory, language_counts


@click.command("load-openr1")
@click.option(
    "--raw-dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@click.option(
    "--language-map",
    default="seeds/language_map.csv",
    type=click.Path(exists=True, path_type=Path),
)
@click.option(
    "--status-map",
    default="seeds/status_map.csv",
    type=click.Path(exists=True, path_type=Path),
)
@click.option("--manifests-dir", default="manifests", type=click.Path(path_type=Path))
@click.option(
    "--spill-dir", default="/tmp/guidelet-openr1", type=click.Path(path_type=Path)
)
@click.option("--git-sha", envvar="INGEST_GIT_SHA", required=True)
@click.option("--batch-size", default=1000, type=click.IntRange(min=1, max=5000))
@click.option("--dry-run", is_flag=True)
@with_appcontext
def load_openr1(**kwargs):
    try:
        run_ingest(db.session, OpenR1Options(**kwargs))
    except (WarehouseInputError, ValueError) as error:
        raise click.ClickException(str(error)) from error


@click.command("check-openr1")
@click.option(
    "--raw-dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
)
@with_appcontext
def check_openr1(raw_dir):
    counts = source_counts(db.session)
    click.echo(json.dumps({"CODEFORCES": counts}, sort_keys=True))
    try:
        click.echo(
            json.dumps(
                {"files": inventory(raw_dir), "languages": language_counts(raw_dir)},
                indent=2,
                ensure_ascii=False,
            )
        )
    except (WarehouseInputError, OSError) as error:
        raise click.ClickException(str(error)) from error
    if any(counts.values()):
        raise click.ClickException(
            "CODEFORCES data exists: stop PR 1 and proceed to PR 2"
        )
