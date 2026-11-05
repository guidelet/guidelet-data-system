"""Stable, atomic manifests and spool serialization for open-r1."""

import hashlib
import json
import os
from datetime import datetime
from enum import Enum

from app.models.types import Language, SourcePlatform, Verdict


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def json_default(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def save_manifest(path, manifest):
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, default=json_default) + "\n",
        encoding="utf-8",
    )
    os.replace(temporary, path)


def decode_submission(values):
    values["source"] = SourcePlatform(values["source"])
    values["originalLanguage"] = Language(values["originalLanguage"])
    values["sourceStatusNorm"] = Verdict(values["sourceStatusNorm"])
    if values["submittedAt"] is not None:
        values["submittedAt"] = datetime.fromisoformat(values["submittedAt"])
    return values
