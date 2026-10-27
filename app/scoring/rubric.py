"""Shared rubric content and current config id; no web or DB dependencies."""

import json
from pathlib import Path

RUBRIC = json.loads(
    Path(__file__).with_name("scoring_rubric.json").read_text(encoding="utf-8")
)
