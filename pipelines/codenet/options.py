"""Typed inputs at the boundary between the CodeNet CLIs and their cores."""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, kw_only=True)
class IngestOptions:
    input: str
    output: str
    include_code: bool = False
    max_id: int | None = None
    languages: str | None = None
    shard_rows: int = 200_000
    shard_mb: int = 256
    compression: str = "zstd"
    no_hash: bool = False
    progress_every: int = 500_000
    force: bool = False


@dataclass(frozen=True, kw_only=True)
class CoverageOptions:
    staging: str
    output: str
    id_max: int = 2533
    git_sha: str | None = None
    check_japanese: bool = False
    real_error_statuses: str = "Wrong Answer,Runtime Error,Output Limit Exceeded"
    threads: int = 2
    memory_limit: str = "1GB"


@dataclass(frozen=True, kw_only=True)
class SnapshotOptions:
    staging_dir: Path = Path("/srv/guidelet/staging/codenet")
    output_dir: Path = Path("/srv/guidelet/snapshots/rl/v1")
    seeds_dir: Path = Path("./seeds")
    temp_directory: Path
    git_sha: str
    limit_problems: int | None = None
    memory_limit: str = "512MB"
