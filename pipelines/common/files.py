"""Streaming hashes and atomic JSON writes with explicit serialization policy."""

import hashlib
import json
import os
from pathlib import Path
from typing import Any


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def atomic_json(path: Path, value: object, **options: Any) -> None:
    """Preserve each caller's JSON formatting and .json.tmp rename behavior."""
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(value, **options), encoding="utf-8")
    os.replace(temporary, path)
