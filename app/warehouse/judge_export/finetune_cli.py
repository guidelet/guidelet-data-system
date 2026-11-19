"""Flask adapter for the finetune-v1 export."""

from pathlib import Path

import click
from flask.cli import with_appcontext
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.warehouse.judge_export.finetune_export import (
    FinetuneOptions,
    run_finetune_export,
)
from app.warehouse.judge_export.models import ExportError

_INPUT = click.Path(exists=True, dir_okay=False, readable=True, path_type=Path)


@click.command("export-finetune")
@click.option("--out", required=True, type=click.Path(dir_okay=False, path_type=Path))
@click.option("--eval-codegen", required=True, type=_INPUT)
@click.option("--eval-hint", required=True, type=_INPUT)
@click.option("--eval-50", "eval_50", required=True, type=_INPUT)
@click.option("--problem-flags", required=True, type=_INPUT)
@click.option(
    "--openr1-raw",
    type=click.Path(exists=True, file_okay=False, readable=True, path_type=Path),
)
@click.option(
    "--max-references", type=click.IntRange(min=1), default=3, show_default=True
)
@click.option(
    "--max-statement-chars", type=click.IntRange(min=1), default=8000, show_default=True
)
@click.option(
    "--batch-size", type=click.IntRange(1, 10000), default=1000, show_default=True
)
@click.option(
    "--git-sha", envvar="INGEST_GIT_SHA", help="40-hex commit SHA (default: HEAD)."
)
@with_appcontext
def export_finetune(
    out: Path,
    eval_codegen: Path,
    eval_hint: Path,
    eval_50: Path,
    problem_flags: Path,
    openr1_raw: Path | None,
    max_references: int,
    max_statement_chars: int,
    batch_size: int,
    git_sha: str | None,
) -> None:
    """Export wrong submissions and accepted references from a READ ONLY snapshot."""
    options = FinetuneOptions(
        out,
        eval_codegen,
        eval_hint,
        eval_50,
        problem_flags,
        openr1_raw,
        max_references,
        max_statement_chars,
        batch_size,
        git_sha,
    )
    try:
        count = run_finetune_export(db.session, options)
    except (ExportError, OSError) as error:
        raise click.ClickException(str(error)) from error
    except SQLAlchemyError as error:
        raise click.ClickException("Warehouse read failed") from error
    click.echo(f"FINETUNE EXPORT PASS: rows={count}; manifest={out}.manifest.json")
