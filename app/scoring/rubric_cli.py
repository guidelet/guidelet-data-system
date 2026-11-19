"""Thin rubric commands: read-only matching is separate from human confirmation."""
import json
from pathlib import Path

import click
from flask import current_app
from flask.cli import with_appcontext

from app.extensions import db
from app.scoring.rubric_seed import (
    RubricSeedOptions,
    VerifySymbolsOptions,
    audit_rubric,
    seed_rubric,
    update_unverified_symbols,
    verify_symbols,
)
from app.scoring.symbols import LOOKUP_PATH, SymbolCheckOptions, check_symbols


@click.group("rubric")
def rubric_cli():
    """Versioned rubric resources and problem notation."""


@rubric_cli.command("audit")
@with_appcontext
def audit_command():
    click.echo("RUBRIC_READ_ONLY_AUDIT " + json.dumps(audit_rubric(db.session)))


@rubric_cli.command("seed-v13")
@with_appcontext
def seed_v13():
    try:
        report = seed_rubric(db.session, RubricSeedOptions(Path(current_app.root_path).parent / "seeds"))
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo("RUBRIC_SEED_AUDIT " + json.dumps(report))


@rubric_cli.command("seed-v14")
@with_appcontext
def seed_v14():
    """Add v1.4 only, auditing all existing scoring rows before and after."""
    try:
        report = seed_rubric(db.session, RubricSeedOptions(Path(current_app.root_path).parent / "seeds", version="v1.4"))
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo("RUBRIC_SEED_AUDIT " + json.dumps(report))


@rubric_cli.command("seed-v15")
@with_appcontext
def seed_v15():
    try:
        report = seed_rubric(db.session, RubricSeedOptions(Path(current_app.root_path).parent / "seeds", version="v1.5"))
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo("RUBRIC_SEED_AUDIT " + json.dumps(report))


@rubric_cli.command("check-symbols")
@click.option("--statements-dir", type=click.Path(exists=True, file_okay=False, path_type=Path), required=True)
@click.option("--lookup", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=LOOKUP_PATH)
@click.option("--context-chars", type=click.IntRange(min=0), default=100)
def check_symbol_command(statements_dir, lookup, context_chars):
    try:
        rows = check_symbols(SymbolCheckOptions(statements_dir, lookup, context_chars))
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    click.echo("READ_ONLY: statements and lookup only; verification unchanged")
    for row in rows:
        click.echo("SYMBOL_CHECK " + json.dumps(row, ensure_ascii=False))


@rubric_cli.command("verify-symbols")
@click.option("--problem-id", required=True)
@click.option("--by", "verified_by", required=True)
@click.option("--source", "source_reference", required=True)
@click.option("--symbol", "symbols", multiple=True, help="Repeat for every symbol reviewed; omit only for an empty list.")
@with_appcontext
def verify_symbol_command(**kwargs):
    try:
        report = verify_symbols(db.session, VerifySymbolsOptions(**kwargs))
    except ValueError as error:
        raise click.ClickException(str(error)) from error
    click.echo("SYMBOL_VERIFIED " + json.dumps(report, ensure_ascii=False))


@rubric_cli.command("update-symbols")
@click.option("--lookup", type=click.Path(exists=True, dir_okay=False, path_type=Path), default=LOOKUP_PATH)
@with_appcontext
def update_symbol_command(lookup):
    """Update unverified references only; print committed before/after audit."""
    try:
        report = update_unverified_symbols(db.session, lookup)
    except (OSError, ValueError) as error:
        raise click.ClickException(str(error)) from error
    for row in report.pop("updates"):
        click.echo("SYMBOL_UPDATED " + json.dumps(row, ensure_ascii=False))
    click.echo("SYMBOL_UPDATE_SUMMARY " + json.dumps(report))
