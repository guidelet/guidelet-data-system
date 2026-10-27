"""Validated CLI values passed to the open-r1 analysis core."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, kw_only=True)
class AnalysisOptions:
    raw_dir: Path
    output: Path
    codenet_problems: Path
    git_sha: str
    threads: int = 1
    memory_limit: str = "1GB"
    temp_directory: Path | None = None
