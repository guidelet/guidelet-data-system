"""Flask adapter for the references-v1 export."""

from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.warehouse.judge_export.models import ExportError
from app.warehouse.judge_export.references_export import (
    ReferencesOptions,
    run_references_export,
)


@click.command("export-references")
@click.option("--out", required=True, type=click.Path(dir_okay=False, path_type=Path))
@click.option(
    "--eval-codegen",
    required=True,
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Pinned eval-codegen-v1 selection.json.",
)
@click.option(
    "--exclude-problems",
    required=True,
    type=click.Path(exists=True, dir_okay=False, readable=True, path_type=Path),
    help="Pinned eval-hint-v1 selection.json.",
)
@click.option("--per-problem", default=5, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--batch-size", default=1000, show_default=True, type=click.IntRange(1, 10000)
)
@click.option(
    "--git-sha", envvar="INGEST_GIT_SHA", help="40-hex commit SHA (default: HEAD)."
)
@with_appcontext
def export_references(
    out: Path,
    eval_codegen: Path,
    exclude_problems: Path,
    per_problem: int,
    batch_size: int,
    git_sha: str | None,
) -> None:
    """Export accepted solutions for retrieval from a READ ONLY transaction."""
    try:
        count = run_references_export(
            db.session,
            ReferencesOptions(
                out, eval_codegen, exclude_problems, per_problem, batch_size, git_sha
            ),
        )
    except (ExportError, OSError) as error:
        raise click.ClickException(str(error)) from error
    except SQLAlchemyError as error:
        raise click.ClickException("Warehouse read failed") from error
    click.echo(f"REFERENCES EXPORT PASS: rows={count}; manifest={out}.manifest.json")
