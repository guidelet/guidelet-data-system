
from __future__ import annotations

import base64
import binascii
import re


def encode_scorer_users(users: dict[str, str]) -> str:
    raw = ",".join(f"{name}:{users[name]}" for name in ("hau", "khoi"))
    return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")


def decode_scorer_users(value: str) -> dict[str, str]:
    if not value or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
        return {}
    try:
        raw = base64.b64decode(
            value + "=" * (-len(value) % 4),
            altchars=b"-_",
            validate=True,
        ).decode("utf-8")
        users = {}
        for item in raw.split(","):
            name, password_hash = item.split(":", 1)
            if name not in ("hau", "khoi") or name in users:
                return {}
            parts = password_hash.split("$")
            if (
                len(parts) != 3
                or not parts[0].startswith(("scrypt:", "pbkdf2:"))
                or not parts[1]
                or not parts[2]
            ):
                return {}
            users[name] = password_hash
        if set(users) != {"hau", "khoi"}:
            return {}
        if encode_scorer_users(users) != value:
            return {}
        return users
    except (ValueError, UnicodeError, binascii.Error):
        return {}


