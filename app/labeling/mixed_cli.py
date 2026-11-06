"""Thin mixed-source sampler CLI; never writes partial/undersized sets."""

from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.labeling.mixed_service import MixedSampleOptions, run_mixed_sample


@click.command("sample-gold-mixed")
@click.option("--seed", type=int, required=True)
@click.option("--git-sha", envvar="INGEST_GIT_SHA", required=True)
@click.option(
    "--rating-max", type=click.IntRange(min=0), default=1600, show_default=True
)
@click.option(
    "--manifests-dir",
    type=click.Path(path_type=Path),
    default="manifests",
    show_default=True,
)
@click.option("--dry-run", is_flag=True)
@click.option(
    "--redistribute-same-verdict",
    is_flag=True,
    help="Apply only the user-approved fixed redistribution plan.",
)
@with_appcontext
def sample_gold_mixed(**kwargs):
    try:
        report = run_mixed_sample(db.session, MixedSampleOptions(**kwargs))
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo("MANIFEST " + report["manifest_path"])
    click.echo(f"EXCLUDED SKIPPED={report['population']['excluded_SKIPPED']}")
    click.echo(report["C_note"])
    click.echo("QUOTA_POLICY " + report["quota_policy"]["reason"])
    for transfer in report["quota_policy"]["transfers"]:
        click.echo(
            f"TRANSFER {transfer['from_cell']} -> {transfer['to_cell']} count={transfer['count']} reason={transfer['reason']}"
        )
    click.echo(
        "CELL language|outcome | target | warehouse | after_language | after_skipped | after_supported_verdict | after_rating | after_code_size | distinct_problems | selected | shortfall"
    )
    for cell in report["cells"]:
        keys = (
            "target",
            "warehouse_rows",
            "after_language",
            "after_skipped",
            "after_supported_verdict",
            "after_rating",
            "after_code_size",
            "after_unique_problem",
            "selected_after_global_problem_uniqueness",
            "shortfall",
        )
        click.echo(
            f"{cell['language_group']}|{cell['outcome']} | "
            + " | ".join(str(cell[key]) for key in keys)
        )
    click.echo("CODE_NET_REMAINDER " + str(report["codenet_remaining_count"]))
    for name, info in report["sets"].items():
        click.echo(f"{name} size={info['size']}")
    click.echo("STATUS " + report["status"])
    if report["status"].startswith("blocked"):
        raise click.ClickException(report["error"])
