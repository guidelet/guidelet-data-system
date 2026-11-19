"""Pure unit tests for CodeNet testgen export (zero DB connection required)."""

from __future__ import annotations

import csv
import hashlib
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest

from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.judge_export import (
    ExportConfigError,
    ExportValidationError,
    TestgenExportOptions,
    export_testgen_codenet,
)
from app.warehouse.judge_export.models import ProblemKey, SubmissionRecord
from app.warehouse.judge_export.testgen_models import TESTGEN_NOTE

FIXED_SHA = "c" * 40
FIXED_NOW = datetime(2026, 11, 19, 14, 30, 0, tzinfo=UTC)
SELECTED_PROBLEMS_CSV = Path(__file__).resolve().parents[2] / "seeds" / "selected_problems.csv"

TWELVE_IDS = (
    ("p02393", "ITP1", "L1"),
    ("p02396", "ITP1", "L1"),
    ("p02398", "ITP1", "L1"),
    ("p02401", "ITP1", "L1"),
    ("p02408", "ITP1", "L2"),
    ("p02412", "ITP1", "L2"),
    ("p02417", "ITP1", "L2"),
    ("p02418", "ITP1", "L2"),
    ("p02257", "ALDS1", "L3"),
    ("p02258", "ALDS1", "L3"),
    ("p02268", "ALDS1", "L3"),
    ("p02269", "ALDS1", "L3"),
)


class FakeTestgenRepository:
    """In-memory ExportRepository returning batches sorted by `(source, id)`."""

    def __init__(self, records: Sequence[SubmissionRecord]) -> None:
        self._records = sorted(
            records, key=lambda item: (item.source, item.source_submission_id)
        )
        self.read_only_called = False

    def read_only(self) -> None:
        self.read_only_called = True

    def eval_set_exists(self, eval_set_id: str) -> bool:
        return False

    def list_problems_in_scope(
        self, mode: str, eval_set_id: str | None
    ) -> list[ProblemKey]:
        seen: dict[str, ProblemKey] = {}
        for rec in self._records:
            seen[rec.problem_id] = ProblemKey(
                problem_id=rec.problem_id,
                source_platform=rec.problem_source_platform,
                source_id=rec.problem_source_id,
            )
        return sorted(seen.values(), key=lambda item: item.problem_id)

    def iter_submission_batches(
        self, mode: str, eval_set_id: str | None, batch_size: int
    ) -> Iterator[list[SubmissionRecord]]:
        for start in range(0, len(self._records), batch_size):
            yield self._records[start : start + batch_size]


def _valid_statement(pid: str) -> str:
    return (
        f"<h1>Problem {pid}</h1>\n"
        f"<p>Compute exact solution for {pid} within strict resource limits.</p>\n"
        "<h2>Input</h2><p>Two integers A and B separated by spaces.</p>\n"
        "<h2>Output</h2><p>Print the required integer result followed by newline.</p>\n"
    )


def _make_record(
    *,
    source: str = "CODENET",
    source_submission_id: str,
    problem_id: str,
    problem_source_id: str | None = None,
    language: str = "CPP",
    code: str | None = None,
    statement: str | None = None,
    source_status_norm: str | None = "AC",
    has_journal: bool = False,
    eval_sets: tuple[str, ...] = (),
    eval_set_roles: tuple[str, ...] = (),
) -> SubmissionRecord:
    pid_short = problem_source_id or problem_id.removeprefix("codenet-")
    stmt = statement if statement is not None else _valid_statement(pid_short)
    src_code = code if code is not None else f"// {source_submission_id}\nint main() {{ return 0; }}\n"
    return SubmissionRecord(
        submission_id=f"{source.lower()}:{source_submission_id}",
        source=source,
        source_submission_id=source_submission_id,
        problem_id=problem_id,
        problem_source_platform=source,
        problem_source_id=pid_short,
        language=language,
        code=src_code,
        statement=stmt,
        has_doubled_lf_journal=has_journal,
        eval_sets=eval_sets,
        eval_set_roles=eval_set_roles,
        source_status_norm=source_status_norm,
    )


def _write_codenet_problem_list(
    path: Path,
    rows: list[tuple[str, str | None, str | None]] | None = None,
    *,
    drop_columns: tuple[str, ...] = (),
) -> Path:
    entries = (
        rows
        if rows is not None
        else [
            (pid, str(1000 + idx * 100), str(65536 + idx * 1024))
            for idx, (pid, _, _) in enumerate(TWELVE_IDS)
        ]
    )
    with duckdb.connect(":memory:") as con:
        con.execute(
            "CREATE TABLE problem_list (id VARCHAR, time_limit VARCHAR, memory_limit VARCHAR)"
        )
        if entries:
            con.executemany("INSERT INTO problem_list VALUES (?, ?, ?)", entries)
        if drop_columns:
            excluded = ", ".join(drop_columns)
            con.execute(
                f"COPY (SELECT * EXCLUDE ({excluded}) FROM problem_list) TO ? (FORMAT PARQUET)",
                [str(path)],
            )
        else:
            con.execute("COPY problem_list TO ? (FORMAT PARQUET)", [str(path)])
    return path


def _write_flags(
    path: Path,
    *,
    include_codeforces: bool = False,
    exclude_pid: str | None = None,
) -> Path:
    lines = ["problem_id,interactive,file_io,generated_checker"]
    for pid, _, _ in TWELVE_IDS:
        inter = "true" if pid == exclude_pid else "false"
        lines.append(f"codenet-{pid},{inter},false,false")
    if include_codeforces:
        lines.append("codeforces-1A,false,false,false")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_full_twelve_problems_export_trial_csv_manifest_and_post_j11_counts(tmp_path):
    parquet_path = _write_codenet_problem_list(tmp_path / "problem_list.parquet")
    flags_path = _write_flags(tmp_path / "flags.csv", include_codeforces=True)

    records: list[SubmissionRecord] = []
    # Include Codeforces submissions (must NEVER leak into CodeNet outputs,
    # while participating in J11 dedup before CodeNet).
    shared_code = "int shared_solution() { return 42; }\n"
    records.append(
        _make_record(
            source="CODEFORCES",
            source_submission_id="cf-01",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            language="CPP",
            code=shared_code,
            source_status_norm="AC",
        )
    )

    over_400 = "\n".join(f"int v{i} = {i};" for i in range(401)) + "\n"
    for pid, _, _ in TWELVE_IDS:
        wid = f"codenet-{pid}"
        records.append(
            _make_record(
                source_submission_id=f"{pid}-ac-keep",
                problem_id=wid,
                language="CPP",
                source_status_norm="AC",
            )
        )
        records.append(
            _make_record(
                source_submission_id=f"{pid}-wa-keep",
                problem_id=wid,
                language="PYTHON",
                source_status_norm="WA",
            )
        )

    # Add non-AC/non-WA survivor + rejected AC/WA on p02401 to verify post-J11 counting:
    records.extend(
        [
            _make_record(
                source_submission_id="p02401-tle-keep",
                problem_id="codenet-p02401",
                language="JAVA",
                source_status_norm="TLE",
            ),
            _make_record(
                source_submission_id="p02401-c-ac-drop",
                problem_id="codenet-p02401",
                language="C",
                source_status_norm="AC",
            ),
            _make_record(
                source_submission_id="p02401-over400-wa-drop",
                problem_id="codenet-p02401",
                language="CPP",
                code=over_400,
                source_status_norm="WA",
            ),
            _make_record(
                source_submission_id="p02401-dup-ac-drop",
                problem_id="codenet-p02401",
                language="CPP",
                code=shared_code,
                source_status_norm="AC",
            ),
            _make_record(
                source_submission_id="p02401-gold-wa-drop",
                problem_id="codenet-p02401",
                language="PYTHON",
                source_status_norm="WA",
                eval_sets=("GOLD-v1",),
                eval_set_roles=("GOLD",),
            ),
        ]
    )

    out_dir = tmp_path / "out"
    manifest = export_testgen_codenet(
        FakeTestgenRepository(records),
        TestgenExportOptions(
            out_dir=out_dir,
            codenet_problem_list=parquet_path,
            problem_flags=flags_path,
            selected_problems=SELECTED_PROBLEMS_CSV,
            batch_size=5,
            git_sha=FIXED_SHA,
        ),
        now_utc=lambda: FIXED_NOW,
    )

    batch_data = json.loads((out_dir / "testgen_batch.json").read_text(encoding="utf-8"))
    trial_data = json.loads(
        (out_dir / "testgen_batch_trial.json").read_text(encoding="utf-8")
    )

    # Strict CreateBatchRequest schema without `options`:
    assert list(batch_data.keys()) == ["problems"]
    assert list(trial_data.keys()) == ["problems"]
    expected_all = sorted(pid for pid, _, _ in TWELVE_IDS)
    assert [item["problem_id"] for item in batch_data["problems"]] == expected_all
    for item in batch_data["problems"]:
        assert set(item.keys()) == {"problem_id", "statement"}
        assert not item["problem_id"].startswith("codenet-")
        assert item["statement"] == _valid_statement(item["problem_id"])
    assert "codeforces-1A" not in json.dumps(batch_data)

    # Exact L1×2, L2×1, L3×2 trial selection sorted ascending by problem_id:
    assert [item["problem_id"] for item in trial_data["problems"]] == [
        "p02257",
        "p02258",
        "p02393",
        "p02396",
        "p02408",
    ]

    with (out_dir / "testgen_problems.csv").open(encoding="utf-8", newline="") as stream:
        csv_rows = list(csv.DictReader(stream))
    assert len(csv_rows) == 12
    assert list(csv_rows[0].keys()) == [
        "problem_id",
        "warehouse_problem_id",
        "course",
        "level_so_bo",
        "time_limit",
        "memory_limit",
        "ac_count",
        "wa_count",
        "submissions_after_j11",
        "trial",
    ]
    by_pid = {row["problem_id"]: row for row in csv_rows}
    # p02401 kept only 1 AC + 1 WA + 1 TLE (4 other AC/WA rows eliminated by J11).
    assert by_pid["p02401"]["ac_count"] == "1"
    assert by_pid["p02401"]["wa_count"] == "1"
    assert by_pid["p02401"]["submissions_after_j11"] == "3"
    assert by_pid["p02401"]["trial"] == "false"
    assert by_pid["p02257"]["warehouse_problem_id"] == "codenet-p02257"
    assert by_pid["p02257"]["course"] == "ALDS1"
    assert by_pid["p02257"]["level_so_bo"] == "L3"
    assert by_pid["p02257"]["trial"] == "true"

    written_manifest = json.loads(
        (out_dir / "testgen_manifest.json").read_text(encoding="utf-8")
    )
    assert written_manifest == manifest
    assert manifest["note"] == TESTGEN_NOTE
    assert manifest["doubled_lf_rule"] == DOUBLED_LF_RULE
    assert manifest["git_sha"] == FIXED_SHA
    assert manifest["counts"]["input_submissions"] == 30
    assert manifest["counts"]["surviving_codenet_problems"] == 12
    assert manifest["counts"]["trial_codenet_problems"] == 5
    for fname in ("testgen_batch.json", "testgen_batch_trial.json", "testgen_problems.csv"):
        assert (
            manifest["outputs"][fname]["sha256"]
            == hashlib.sha256((out_dir / fname).read_bytes()).hexdigest()
        )


def test_problem_eliminated_by_j11_is_excluded_and_logged_in_manifest(tmp_path):
    parquet_path = _write_codenet_problem_list(tmp_path / "problem_list.parquet")
    flags_path = _write_flags(tmp_path / "flags.csv")

    records: list[SubmissionRecord] = []
    # p02401 has ONLY a Language.C submission -> eliminated at step 3!
    # Note L1 still has 3 survivors (p02393, p02396, p02398) so trial 2/1/2 still succeeds!
    for pid, _, _ in TWELVE_IDS:
        lang = "C" if pid == "p02401" else "CPP"
        records.append(
            _make_record(
                source_submission_id=f"{pid}-sub",
                problem_id=f"codenet-{pid}",
                language=lang,
                source_status_norm="AC",
            )
        )

    out_dir = tmp_path / "out_11"
    manifest = export_testgen_codenet(
        FakeTestgenRepository(records),
        TestgenExportOptions(
            out_dir=out_dir,
            codenet_problem_list=parquet_path,
            problem_flags=flags_path,
            selected_problems=SELECTED_PROBLEMS_CSV,
            git_sha=FIXED_SHA,
        ),
        now_utc=lambda: FIXED_NOW,
    )
    assert manifest["counts"]["surviving_codenet_problems"] == 11
    steps = {step["step"]: step for step in manifest["counts"]["steps"]}
    assert steps["step_1_doubled_lf_v1"]["codenet_problems_in"] == 12
    assert steps["step_3_language"]["codenet_problems_in"] == 12
    assert steps["step_3_language"]["codenet_problems_out"] == 11
    assert steps["step_3_language"]["eliminated_codenet_problems"] == [
        {"problem_id": "p02401", "warehouse_problem_id": "codenet-p02401"}
    ]
    assert manifest["counts"]["eliminated_codenet_problems"] == [
        {
            "problem_id": "p02401",
            "warehouse_problem_id": "codenet-p02401",
            "eliminated_at_step": "step_3_language",
        }
    ]
    batch = json.loads((out_dir / "testgen_batch.json").read_text(encoding="utf-8"))
    assert "p02401" not in [p["problem_id"] for p in batch["problems"]]


@pytest.mark.parametrize("shortage_level", ["L1", "L2", "L3"])
def test_trial_quota_shortage_fails_without_backfill_or_writing(tmp_path, shortage_level):
    parquet_path = _write_codenet_problem_list(tmp_path / "problem_list.parquet")
    flags_path = _write_flags(tmp_path / "flags.csv")

    records = [
        _make_record(
            source_submission_id=f"{pid}-s",
            problem_id=f"codenet-{pid}",
            language=(
                "C"
                if (
                    (shortage_level == "L1" and pid in {"p02398", "p02401", "p02396"})
                    or (shortage_level == "L2" and level == "L2")
                    or (shortage_level == "L3" and pid in {"p02258", "p02268", "p02269"})
                )
                else "CPP"
            ),
        )
        for pid, _, level in TWELVE_IDS
    ]

    out_dir = tmp_path / "shortage"
    with pytest.raises(ExportValidationError, match=shortage_level):
        export_testgen_codenet(
            FakeTestgenRepository(records),
            TestgenExportOptions(
                out_dir=out_dir,
                codenet_problem_list=parquet_path,
                problem_flags=flags_path,
                selected_problems=SELECTED_PROBLEMS_CSV,
                git_sha=FIXED_SHA,
            ),
        )
    assert not out_dir.exists()


@pytest.mark.parametrize(
    "bad_statement",
    [
        "Input output too short.",  # < 80 chars
        ("A" * 90) + "\nOutput: only output here.",  # missing Input section
        ("A" * 90) + "\nInput: only input here.",  # missing Output section
    ],
)
def test_invalid_statement_fails_naming_problem_id_without_modifying(tmp_path, bad_statement):
    parquet_path = _write_codenet_problem_list(tmp_path / "problem_list.parquet")
    flags_path = _write_flags(tmp_path / "flags.csv")
    records = [
        _make_record(
            source_submission_id=f"{pid}-s",
            problem_id=f"codenet-{pid}",
            statement=bad_statement if pid == "p02408" else None,
        )
        for pid, _, _ in TWELVE_IDS
    ]
    out_dir = tmp_path / "bad_stmt"
    with pytest.raises(ExportValidationError, match="p02408"):
        export_testgen_codenet(
            FakeTestgenRepository(records),
            TestgenExportOptions(
                out_dir=out_dir,
                codenet_problem_list=parquet_path,
                problem_flags=flags_path,
                selected_problems=SELECTED_PROBLEMS_CSV,
                git_sha=FIXED_SHA,
            ),
        )
    assert not out_dir.exists()


def test_missing_time_or_memory_limit_fails_loudly(tmp_path):
    flags_path = _write_flags(tmp_path / "flags.csv")
    records = [
        _make_record(source_submission_id=f"{pid}-s", problem_id=f"codenet-{pid}")
        for pid, _, _ in TWELVE_IDS
    ]

    missing_col = _write_codenet_problem_list(
        tmp_path / "no_tl.parquet", drop_columns=("time_limit",)
    )
    out1 = tmp_path / "out_no_col"
    with pytest.raises(ExportValidationError, match="time_limit"):
        export_testgen_codenet(
            FakeTestgenRepository(records),
            TestgenExportOptions(
                out_dir=out1,
                codenet_problem_list=missing_col,
                problem_flags=flags_path,
                selected_problems=SELECTED_PROBLEMS_CSV,
                git_sha=FIXED_SHA,
            ),
        )
    assert not out1.exists()

    empty_val = _write_codenet_problem_list(
        tmp_path / "empty_tl.parquet",
        rows=[
            (pid, None if pid == "p02412" else "1000", "65536")
            for pid, _, _ in TWELVE_IDS
        ],
    )
    out2 = tmp_path / "out_empty_val"
    with pytest.raises(ExportValidationError, match="p02412"):
        export_testgen_codenet(
            FakeTestgenRepository(records),
            TestgenExportOptions(
                out_dir=out2,
                codenet_problem_list=empty_val,
                problem_flags=flags_path,
                selected_problems=SELECTED_PROBLEMS_CSV,
                git_sha=FIXED_SHA,
            ),
        )
    assert not out2.exists()


def test_srv_out_dir_is_forbidden(tmp_path):
    parquet_path = _write_codenet_problem_list(tmp_path / "problem_list.parquet")
    flags_path = _write_flags(tmp_path / "flags.csv")
    with pytest.raises(ExportConfigError, match="/srv"):
        export_testgen_codenet(
            FakeTestgenRepository([]),
            TestgenExportOptions(
                out_dir=Path("/srv/guidelet/testgen_out"),
                codenet_problem_list=parquet_path,
                problem_flags=flags_path,
                selected_problems=SELECTED_PROBLEMS_CSV,
                git_sha=FIXED_SHA,
            ),
        )
