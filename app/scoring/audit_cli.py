"""Thin Flask/Click adapter for the read-only scoring audit service."""

from pathlib import Path

import click
from flask.cli import with_appcontext

from app.extensions import db
from app.scoring.audit import AuditSetNotFound, audit_indentation, write_audit_report


@click.command("scoring-audit-indentation")
@click.option("--set", "eval_set_id", required=True, help="EvalSetId chính xác trong DB.")
@click.option("--out", type=click.Path(path_type=Path, file_okay=False), required=True)
@click.option("--check-encoding", multiple=True, help="Submission id chính xác; lặp tùy chọn hoặc phân cách bằng dấu phẩy.")
@with_appcontext
def scoring_audit_indentation(eval_set_id: str, out: Path, check_encoding: tuple[str, ...]) -> None:
    """Xuất audit JSON/Markdown bằng transaction READ ONLY, không sửa DB."""
    identifiers = tuple(part.strip() for value in check_encoding for part in value.split(",") if part.strip())
    try:
        report = audit_indentation(db.session, eval_set_id, identifiers)
        write_audit_report(report, out)
    except (AuditSetNotFound, OSError) as error:
        raise click.ClickException(str(error)) from error
    click.echo(f"Đã audit {report.total_submissions} bài: {out / 'indentation-audit.json'}; {out / 'indentation-audit.md'}")
