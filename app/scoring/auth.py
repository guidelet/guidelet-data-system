
from __future__ import annotations

import click
from werkzeug.security import generate_password_hash

from app.common.credentials import encode_scorer_users


@click.group("scoring")
def scoring_cli() -> None:
    """Manage scoring authentication."""


@scoring_cli.command("hash-password")
def hash_password_command() -> None:
    users = {}
    for name in ("hau", "khoi"):
        password = click.prompt(
            f"Mật khẩu cho {name}",
            hide_input=True,
            confirmation_prompt=True,
        )
        users[name] = generate_password_hash(password)
    click.echo(f"SCORER_USERS_B64={encode_scorer_users(users)}")