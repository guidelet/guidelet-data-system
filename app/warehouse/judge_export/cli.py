"""Thin Flask CLI adapter for read-only judge bundle export."""

from __future__ import annotations

from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.warehouse.judge_export.finetune_cli import export_finetune
from app.warehouse.judge_export.models import ExportError, ExportOptions
from app.warehouse.judge_export.references_cli import export_references
from app.warehouse.judge_export.service import run_export
from app.warehouse.judge_export.testgen_export import run_testgen_codenet_export
from app.warehouse.judge_export.testgen_models import TestgenExportOptions
from app.warehouse.loader import warehouse_cli

warehouse_cli.add_command(export_references)
warehouse_cli.add_command(export_finetune)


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


@click.command("export-testgen-codenet")
@click.option(
    "--out-dir",
    required=True,
    type=click.Path(file_okay=False, path_type=Path),
    help="Directory where testgen_batch*.json, testgen_problems.csv and testgen_manifest.json are written.",
)
@click.option(
    "--codenet-problem-list",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Read-only CodeNet problem_list.parquet providing time_limit and memory_limit.",
)
@click.option(
    "--problem-flags",
    required=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="Confirmed CSV or JSONL mapping problem_id -> interactive, file_io, generated_checker.",
)
@click.option(
    "--openr1-raw",
    default=None,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Optional read-only open-r1 raw directory when Warehouse also holds CODEFORCES submissions.",
)
@click.option(
    "--selected-problems",
    default=TestgenExportOptions.__dataclass_fields__["selected_problems"].default,
    show_default=True,
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="CSV defining course and level_so_bo (L1/L2/L3) for CodeNet problems.",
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
@with_appcontext
def export_testgen_codenet(
    out_dir: Path,
    codenet_problem_list: Path,
    problem_flags: Path,
    openr1_raw: Path | None,
    selected_problems: Path,
    batch_size: int,
    git_sha: str | None,
) -> None:
    """Export post-J11 CodeNet problems for guidelet-testgen in a PostgreSQL READ ONLY transaction."""
    options = TestgenExportOptions(
        out_dir=out_dir,
        codenet_problem_list=codenet_problem_list,
        problem_flags=problem_flags,
        openr1_raw=openr1_raw,
        selected_problems=selected_problems,
        batch_size=batch_size,
        git_sha=git_sha,
    )
    try:
        manifest = run_testgen_codenet_export(db.session, options)
    except (ExportError, OSError) as error:
        raise click.ClickException(str(error)) from error
    counts = manifest["counts"]
    click.echo(
        f"TESTGEN EXPORT PASS: problems={counts['surviving_codenet_problems']}; "
        f"trial={counts['trial_codenet_problems']}; dir={out_dir}"
    )
