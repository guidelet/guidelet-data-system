"""Configuration at the open-r1 CLI/service boundary."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class OpenR1Options:
    raw_dir: Path
    language_map: Path
    status_map: Path
    manifests_dir: Path
    spill_dir: Path
    git_sha: str
    batch_size: int = 1000
    dry_run: bool = False
