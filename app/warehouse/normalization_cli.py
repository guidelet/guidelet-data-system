"""Explicit data migration command; never invoked by deployment or schema upgrade."""
import json
from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.warehouse.normalization import migrate_manifest


@click.command("normalize-doubled-lf")
@click.option("--approved-manifest", required=True, type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--report", required=True, type=click.Path(dir_okay=False, path_type=Path))
@click.option("--apply", is_flag=True, help="Apply only after approval of the migration PR.")
@with_appcontext
def normalize_doubled_lf(approved_manifest, report, apply):
    try:
        manifest = json.loads(approved_manifest.read_text(encoding="utf-8"))
        # Fail before DB work if the private report cannot be created.
        with report.open("x", encoding="utf-8") as output:
            result = migrate_manifest(db.session, manifest, apply=apply)
            output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    except (ValueError, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo("Normalization " + ("applied" if apply else "read-only preview complete") + "; private report written")
