"""Thin Flask CLI adapter for read-only judge bundle export."""

from __future__ import annotations

from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.warehouse.judge_export.models import ExportError, ExportOptions
from app.warehouse.judge_export.service import run_export


@click.command("export-judge-bundle")
@click.option(
    "--mode",
    required=True,
    type=click.Choice(["measure", "bulk"], case_sensitive=False),
    help="Export an eval set (measure) or full filtered Warehouse (bulk).",
)
@click.option(
    "--eval-set",
    default=None,
    help="Target eval_set id when --mode is measure (e.g. CAL-C-v1).",
)
@click.option(
    "--out",
    required=True,
    type=click.Path(dir_okay=False, path_type=Path),
    help="Output JSONL path; forbids paths inside /srv.",
)
@click.option(
    "--limit",
    default=None,
    type=click.IntRange(min=1),
    help="Optional max kept rows in bulk mode.",
)
@click.option(
    "--batch-size",
    default=1000,
    show_default=True,
    type=click.IntRange(min=1, max=10000),
    help="Keyset pagination batch size.",
)
@click.option(
    "--git-sha",
    envvar="INGEST_GIT_SHA",
    default=None,
    help="40-hex commit SHA recorded in manifest (defaults to current git HEAD).",
)
@click.option(
    "--openr1-raw",
    default=None,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Read-only open-r1 raw directory containing codeforces/data/*.parquet.",
)
@click.option(
    "--problem-flags",
    default=None,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Confirmed CSV or JSONL mapping problem_id -> interactive, file_io, generated_checker.",
)
@with_appcontext
def export_judge_bundle(
    mode: str,
    eval_set: str | None,
    out: Path,
    limit: int | None,
    batch_size: int,
    git_sha: str | None,
    openr1_raw: Path | None,
    problem_flags: Path | None,
) -> None:
    """Export submissions to judge-bundle-v1 JSONL in a PostgreSQL READ ONLY transaction."""
    normalized_mode = mode.lower()
    assert normalized_mode in ("measure", "bulk")
    options = ExportOptions(
        mode=normalized_mode,  # type: ignore[arg-type]  # narrowed by assert above
        out=out,
        eval_set=eval_set,
        limit=limit,
        batch_size=batch_size,
        git_sha=git_sha,
        openr1_raw=openr1_raw,
        problem_flags=problem_flags,
    )
    try:
        manifest = run_export(db.session, options)
    except (ExportError, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(
        f"EXPORT PASS: mode={manifest['mode']}; rows={manifest['output']['final_rows']}; "
        f"rejected={manifest['output']['rejected_rows']}; "
        f"manifest={out.with_name(out.name + '.manifest.json')}"
    )
