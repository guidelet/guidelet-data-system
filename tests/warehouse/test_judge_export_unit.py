"""Pure unit tests for judge bundle export (zero DB connection required)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pytest
from sqlalchemy.dialects import postgresql

from app.warehouse.doubled_newlines import RULE as DOUBLED_LF_RULE
from app.warehouse.doubled_newlines import preview_doubled_lf
from app.warehouse.judge_export import (
    BUNDLE_VERSION,
    ExportConfigError,
    ExportOptions,
    ExportValidationError,
    FlagSourceError,
    export_judge_bundle,
)
from app.warehouse.judge_export.filters import (
    apply_doubled_lf,
    compute_code_hash,
    count_non_empty_lines,
    extract_template_candidates,
)
from app.warehouse.judge_export.flag_sources import (
    CompositeProblemFlagProvider,
    load_openr1_raw_flags,
    load_problem_flags_file,
)
from app.warehouse.judge_export.models import (
    JudgeBundleItem,
    ProblemKey,
    SubmissionRecord,
)
from app.warehouse.judge_export.repository import build_batch_query
from app.warehouse.judge_export.service import validate_output_path

FIXED_SHA = "b" * 40
FIXED_NOW = datetime(2026, 11, 19, 12, 0, 0, tzinfo=UTC)


class FakeExportRepository:
    """In-memory ExportRepository double streaming sorted batches."""

    def __init__(
        self,
        records: Sequence[SubmissionRecord],
        existing_eval_sets: set[str] | None = None,
    ) -> None:
        self._records = sorted(
            records, key=lambda r: (r.source, r.source_submission_id)
        )
        self._eval_sets = existing_eval_sets or set()
        self.read_only_called = False
        self.batches_yielded = 0

    def read_only(self) -> None:
        self.read_only_called = True

    def eval_set_exists(self, eval_set_id: str) -> bool:
        return eval_set_id in self._eval_sets

    def list_problems_in_scope(
        self, mode: str, eval_set_id: str | None
    ) -> list[ProblemKey]:
        seen: dict[str, ProblemKey] = {}
        for rec in self._records:
            if mode == "measure" and eval_set_id not in rec.eval_sets:
                continue
            seen[rec.problem_id] = ProblemKey(
                problem_id=rec.problem_id,
                source_platform=rec.problem_source_platform,
                source_id=rec.problem_source_id,
            )
        return sorted(seen.values(), key=lambda item: item.problem_id)

    def iter_submission_batches(
        self, mode: str, eval_set_id: str | None, batch_size: int
    ) -> Iterator[list[SubmissionRecord]]:
        filtered = [
            rec
            for rec in self._records
            if mode != "measure" or eval_set_id in rec.eval_sets
        ]
        for start in range(0, len(filtered), batch_size):
            self.batches_yielded += 1
            yield filtered[start : start + batch_size]


def _make_record(
    *,
    source: str = "CODEFORCES",
    source_submission_id: str,
    problem_id: str = "codeforces-1A",
    problem_source_id: str = "1/A",
    language: str = "CPP",
    code: str = "int main() { return 0; }\n",
    statement: str = "Solve",
    has_journal: bool = False,
    eval_sets: tuple[str, ...] = (),
    eval_set_roles: tuple[str, ...] = (),
) -> SubmissionRecord:
    platform = source
    return SubmissionRecord(
        submission_id=f"{source.lower()}:{source_submission_id}",
        source=source,
        source_submission_id=source_submission_id,
        problem_id=problem_id,
        problem_source_platform=platform,
        problem_source_id=problem_source_id,
        language=language,
        code=code,
        statement=statement,
        has_doubled_lf_journal=has_journal,
        eval_sets=eval_sets,
        eval_set_roles=eval_set_roles,
    )


def _write_openr1_parquet(
    raw_dir: Path,
    rows: list[tuple],
    *,
    drop_columns: tuple[str, ...] = (),
) -> Path:
    data_dir = raw_dir / "codeforces" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "train-00000.parquet"
    with duckdb.connect(":memory:") as con:
        con.execute(
            """
            CREATE TABLE problems (
                id VARCHAR,
                aliases VARCHAR[],
                contest_id VARCHAR,
                "index" VARCHAR,
                interaction_format VARCHAR,
                input_mode VARCHAR,
                generated_checker VARCHAR
            )
            """
        )
        if rows:
            con.executemany(
                "INSERT INTO problems VALUES (?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
        if drop_columns:
            excluded = ", ".join(f'"{name}"' for name in drop_columns)
            con.execute(
                f"COPY (SELECT * EXCLUDE ({excluded}) FROM problems) TO ? (FORMAT PARQUET)",
                [str(path)],
            )
        else:
            con.execute("COPY problems TO ? (FORMAT PARQUET)", [str(path)])
    return path


def _doubled_cpp_with_template() -> str:
    raw = (
        "#include <iostream>\n"
        "typedef long long ll;\n"
        "int main() {\n"
        "  int x = 1;\n"
        "  int y = 2;\n"
        "  int z = 3;\n"
        "  int a = 4;\n"
        "  int b = 5;\n"
        "  int c = 6;\n"
        "  std::cout << x + y + z + a + b + c;\n"
        "  return 0;\n"
        "}\n"
    )
    return raw.replace("\n", "\n\n")


def _selection_excluded_code() -> str:
    # 401 non-empty lines (>400) AND 90% blank even lines (selection_excluded).
    parts = [
        part
        for idx in range(401)
        for part in (f"int v{idx} = {idx};", "" if idx < 360 else "// kept")
    ]
    return "\n".join(parts) + "\n"


def test_code_hash_normalizes_crlf_and_matches_utf8_sha256():
    lf = "int main() {\n    return 0;\n}\n"
    crlf = "int main() {\r\n    return 0;\r\n}\r\n"
    expected = "sha256:" + hashlib.sha256(lf.encode("utf-8")).hexdigest()
    assert compute_code_hash(lf) == expected
    assert compute_code_hash(crlf) == expected


def test_non_empty_line_count_boundary_400_vs_401():
    lines_400 = "\n".join(f"x{i} = {i}" for i in range(400)) + "\n\n   \n"
    lines_401 = "\n".join(f"x{i} = {i}" for i in range(401)) + "\n"
    assert count_non_empty_lines(lines_400) == 400
    assert count_non_empty_lines(lines_401) == 401


def test_apply_doubled_lf_respects_journal_and_computes_templates_on_repaired_code():
    doubled = _doubled_cpp_with_template()
    repaired, was_repaired, excluded = apply_doubled_lf(doubled, has_journal=False)
    assert was_repaired is True
    assert excluded is False
    assert repaired == preview_doubled_lf(doubled)

    candidates = extract_template_candidates(repaired, "CPP")
    assert len(candidates) == 1
    # Macro #define rep sits on line 2 after doubled-LF repair (was line 3 before repair).
    assert (candidates[0].start, candidates[0].end) == (2, 2)
    assert set(candidates[0].model_dump().keys()) == {"start", "end", "reason"}

    # Already-journaled all-blank input must never undergo a second preview pass.
    already_repaired = "\n" * 20
    second_code, second_repaired, second_excluded = apply_doubled_lf(
        already_repaired, has_journal=True
    )
    assert second_code == already_repaired
    assert second_repaired is False
    assert second_excluded is False


def test_openr1_raw_flags_alias_propagation_and_digest(tmp_path):
    parquet_path = _write_openr1_parquet(
        tmp_path,
        [
            ("1/A", ["2/A"], "1", "A", "", "stdio", ""),
            ("3/B", [], "3", "B", "interactive", "stdin", ""),
            ("4/C", ["4/C2"], "4", "C", "", "file", ""),
            ("5/D", [], "5", "D", "", "stdio", "def check(): pass"),
        ],
    )
    flags, digests = load_openr1_raw_flags(tmp_path)
    assert [Path(item.path) for item in digests] == [parquet_path]
    assert len(digests[0].sha256) == 64
    assert flags["1/A"] == (False, False, False)
    assert flags["2/A"] == (False, False, False)  # inherited via aliases
    assert flags["3/B"] == (True, False, False)
    assert flags["4/C2"] == (False, True, False)  # inherited via aliases
    assert flags["5/D"] == (False, False, True)


def test_openr1_raw_missing_column_or_unexpected_input_mode_fails_loudly(tmp_path):
    raw_missing = tmp_path / "missing_col"
    _write_openr1_parquet(
        raw_missing,
        [("1/A", [], "1", "A", "", "stdio", "")],
        drop_columns=("input_mode",),
    )
    with pytest.raises(FlagSourceError, match="input_mode"):
        load_openr1_raw_flags(raw_missing)

    raw_unexpected = tmp_path / "unexpected_mode"
    _write_openr1_parquet(
        raw_unexpected,
        [
            ("1/A", [], "1", "A", "", "stdio", ""),
            ("2/B", [], "2", "B", "", "weird_mode", ""),
            ("3/C", [], "3", "C", "", None, ""),
        ],
    )
    with pytest.raises(FlagSourceError) as err:
        load_openr1_raw_flags(raw_unexpected)
    msg = str(err.value)
    assert "Distinct input_mode counts" in msg
    assert '"weird_mode": 1' in msg
    assert '"<NULL>": 1' in msg
    assert '"stdio": 1' in msg


def test_problem_flags_file_and_composite_fail_closed(tmp_path):
    flags_csv = tmp_path / "codenet_flags.csv"
    flags_csv.write_text(
        "problem_id,interactive,file_io,generated_checker\n"
        "codenet-p02393,false,false,false\n",
        encoding="utf-8",
    )
    parsed, digest = load_problem_flags_file(flags_csv)
    assert parsed == {"codenet-p02393": (False, False, False)}
    assert len(digest.sha256) == 64

    bad_csv = tmp_path / "bad.csv"
    bad_csv.write_text(
        "problem_id,interactive,file_io,generated_checker\n"
        "codenet-p02393,maybe,false,false\n",
        encoding="utf-8",
    )
    with pytest.raises(FlagSourceError, match="expected true/false"):
        load_problem_flags_file(bad_csv)

    raw_dir = tmp_path / "raw"
    _write_openr1_parquet(raw_dir, [("1/A", [], "1", "A", "", "stdio", "")])
    provider = CompositeProblemFlagProvider(openr1_raw=raw_dir, problem_flags=None)
    with pytest.raises(FlagSourceError, match="codenet-p02393"):
        provider.resolve(
            [
                ProblemKey("codeforces-1A", "CODEFORCES", "1/A"),
                ProblemKey("codenet-p02393", "CODENET", "p02393"),
            ]
        )

    # Conflict between openr1_raw and problem_flags must abort.
    conflict_jsonl = tmp_path / "conflict.jsonl"
    conflict_jsonl.write_text(
        json.dumps(
            {
                "problem_id": "codeforces-1A",
                "interactive": True,
                "file_io": False,
                "generated_checker": False,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    conflict_provider = CompositeProblemFlagProvider(
        openr1_raw=raw_dir, problem_flags=conflict_jsonl
    )
    with pytest.raises(FlagSourceError, match="Conflicting flags"):
        conflict_provider.resolve([ProblemKey("codeforces-1A", "CODEFORCES", "1/A")])

    # Empty warehouse without flag sources must still fail closed.
    with pytest.raises(FlagSourceError, match="Missing step-2 flag sources"):
        CompositeProblemFlagProvider().resolve([])


def test_bulk_pipeline_step_order_counts_dedup_and_manifest(tmp_path):
    raw_dir = tmp_path / "raw"
    _write_openr1_parquet(
        raw_dir,
        [
            ("1/A", [], "1", "A", "", "stdio", ""),
            ("2/A", [], "2", "A", "interactive", "stdio", ""),
            ("3/A", [], "3", "A", "", "file", ""),
            ("4/A", [], "4", "A", "", "stdio", "def check(): pass"),
        ],
    )
    flags_csv = tmp_path / "flags.csv"
    flags_csv.write_text(
        "problem_id,interactive,file_io,generated_checker\n"
        "codenet-p1,false,false,false\n",
        encoding="utf-8",
    )

    doubled_with_template = _doubled_cpp_with_template()
    exact_400_code = "\n".join(f"int v{i} = {i};" for i in range(400)) + "\n\n"
    over_400_code = "\n".join(f"int v{i} = {i};" for i in range(401)) + "\n"
    shared_code = "def solve():\n    return 42\n"
    crlf_shared_code = "def solve():\r\n    return 42\r\n"
    py2_code = 'print "hello python 2"\n'

    records = [
        # Step 1 rejection ALSO violates Step 3 (C) & Step 4 (>400) -> MUST be rejected ONLY at Step 1.
        _make_record(
            source="CODEFORCES",
            source_submission_id="01-excl",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            language="C",
            code=_selection_excluded_code(),
        ),
        # Step 2 rejections:
        _make_record(
            source="CODEFORCES",
            source_submission_id="02-inter",
            problem_id="codeforces-2A",
            problem_source_id="2/A",
        ),
        _make_record(
            source="CODEFORCES",
            source_submission_id="03-file",
            problem_id="codeforces-3A",
            problem_source_id="3/A",
        ),
        _make_record(
            source="CODEFORCES",
            source_submission_id="04-chk",
            problem_id="codeforces-4A",
            problem_source_id="4/A",
        ),
        # Step 3 rejection (C):
        _make_record(
            source="CODEFORCES",
            source_submission_id="05-c",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            language="C",
        ),
        # Step 4 rejection (>400) vs boundary kept (400):
        _make_record(
            source="CODEFORCES",
            source_submission_id="06-over400",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            code=over_400_code,
        ),
        _make_record(
            source="CODEFORCES",
            source_submission_id="07-exact400",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            code=exact_400_code,
        ),
        # Step 1 repairs doubled LF + kept -> template_candidates reflect repaired line numbers:
        _make_record(
            source="CODEFORCES",
            source_submission_id="08-repaired",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            code=doubled_with_template,
        ),
        # Step 5 dedup: CODEFORCES < CODENET keeps CODEFORCES "09-dup-keep" (CRLF hash matches LF):
        _make_record(
            source="CODEFORCES",
            source_submission_id="09-dup-keep",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            language="PYTHON",
            code=crlf_shared_code,
        ),
        # Step 6 exclusion (CALA):
        _make_record(
            source="CODEFORCES",
            source_submission_id="10-cala",
            problem_id="codeforces-1A",
            problem_source_id="1/A",
            language="JAVA",
            code="class Main {}\n",
            eval_sets=("GOLD-v2", "CAL-C-v1"),
            eval_set_roles=("GOLD", "CALC"),
        ),
        # Step 5 rejection (CODENET duplicate of CODEFORCES 09-dup-keep):
        _make_record(
            source="CODENET",
            source_submission_id="01-dup-drop",
            problem_id="codenet-p1",
            problem_source_id="p1",
            language="PYTHON",
            code=shared_code,
        ),
        # Step 6 rejection (GOLD only):
        _make_record(
            source="CODENET",
            source_submission_id="02-gold",
            problem_id="codenet-p1",
            problem_source_id="p1",
            language="PYTHON",
            code="x = 123\n",
            eval_sets=("GOLD-v1",),
            eval_set_roles=("GOLD",),
        ),
        # Kept Python 2 code:
        _make_record(
            source="CODENET",
            source_submission_id="03-py2",
            problem_id="codenet-p1",
            problem_source_id="p1",
            language="PYTHON",
            code=py2_code,
        ),
    ]

    repo = FakeExportRepository(records)
    out = tmp_path / "bulk.jsonl"
    manifest = export_judge_bundle(
        repo,
        ExportOptions(
            mode="bulk",
            out=out,
            batch_size=3,
            git_sha=FIXED_SHA,
            openr1_raw=raw_dir,
            problem_flags=flags_csv,
        ),
        now_utc=lambda: FIXED_NOW,
    )

    assert repo.read_only_called is True
    assert repo.batches_yielded == 5  # 13 records / batch_size 3

    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 4
    assert [
        (row["source"], row["source_submission_id"]) for row in rows
    ] == [
        ("CODEFORCES", "07-exact400"),
        ("CODEFORCES", "08-repaired"),
        ("CODEFORCES", "09-dup-keep"),
        ("CODENET", "03-py2"),
    ]
    for row in rows:
        item = JudgeBundleItem.model_validate(row)
        assert item.bundle_version == BUNDLE_VERSION

    repaired_row = rows[1]
    assert repaired_row["code"] == preview_doubled_lf(doubled_with_template)
    assert repaired_row["template_candidates"] == [
        {"start": 2, "end": 2, "reason": "Macro hoặc bí danh kiểu trước phần giải"}
    ]

    # Verify manifest checksum & step accounting
    assert manifest["doubled_lf_rule"] == DOUBLED_LF_RULE
    assert manifest["git_sha"] == FIXED_SHA
    assert manifest["exported_at_utc"] == FIXED_NOW.isoformat()
    assert manifest["output"]["jsonl_sha256"] == hashlib.sha256(out.read_bytes()).hexdigest()
    assert manifest["counts"]["repaired_doubled_lf_rows"] == 1
    assert manifest["counts"]["by_source"] == {"CODEFORCES": 3, "CODENET": 1}

    steps = manifest["counts"]["steps"]
    assert [step["step"] for step in steps] == [
        "step_1_doubled_lf_v1",
        "step_2_problem_flags",
        "step_3_language",
        "step_4_non_empty_lines",
        "step_5_code_hash_dedup",
        "step_6_eval_set_exclusion",
    ]
    assert [(s["input"], s["output"], s["rejected"]) for s in steps] == [
        (13, 12, 1),  # 1 excluded at step 1
        (12, 9, 3),   # 3 dropped by flags
        (9, 8, 1),    # 1 C dropped
        (8, 7, 1),    # 1 >400 dropped
        (7, 6, 1),    # 1 dup hash dropped
        (6, 4, 2),    # 2 GOLD/CAL dropped
    ]

    rejected = [
        json.loads(line)
        for line in out.with_name("bulk.jsonl.rejected.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert len(rejected) == 9
    assert rejected[0]["step"] == "step_1_doubled_lf_v1"
    dup_reject = next(r for r in rejected if r["reason"] == "duplicate_code_hash")
    assert dup_reject["source_submission_id"] == "01-dup-drop"
    assert dup_reject["kept_natural_key"] == ["CODEFORCES", "09-dup-keep"]

    # Check --limit stops early without error
    limited_out = tmp_path / "limited.jsonl"
    limited_manifest = export_judge_bundle(
        FakeExportRepository(records),
        ExportOptions(
            mode="bulk",
            out=limited_out,
            limit=2,
            git_sha=FIXED_SHA,
            openr1_raw=raw_dir,
            problem_flags=flags_csv,
        ),
        now_utc=lambda: FIXED_NOW,
    )
    assert limited_manifest["counts"]["final_rows"] == 2
    assert limited_manifest["counts"]["truncated_by_limit"] is True


def test_measure_mode_preserves_c_and_enforces_40_rows_on_cal_c_v1(tmp_path):
    records = [
        _make_record(
            source="CODENET" if idx < 20 else "CODEFORCES",
            source_submission_id=f"sub-{idx:02d}",
            problem_id="codenet-p1" if idx < 20 else "codeforces-1A",
            problem_source_id="p1" if idx < 20 else "1/A",
            language="C" if idx == 0 else "CPP",
            code="int x = 1;\n",  # identical hashes + long C kept in measure!
            eval_sets=("GOLD-v2", "CAL-C-v1"),
            eval_set_roles=("GOLD", "CALC"),
        )
        for idx in range(40)
    ]
    repo = FakeExportRepository(records, existing_eval_sets={"CAL-C-v1"})
    out = tmp_path / "cal_c_v1.jsonl"
    manifest = export_judge_bundle(
        repo,
        ExportOptions(
            mode="measure",
            eval_set="CAL-C-v1",
            out=out,
            git_sha=FIXED_SHA,
        ),
        now_utc=lambda: FIXED_NOW,
    )
    assert manifest["output"]["final_rows"] == 40
    assert manifest["counts"]["by_language"] == {"C": 1, "CPP": 39}
    assert manifest["problem_flags"] is None

    # Removing one member causes CAL-C-v1 validation failure and leaves no output files.
    bad_out = tmp_path / "cal_c_39.jsonl"
    with pytest.raises(ExportValidationError, match="exactly 40 rows, got 39"):
        export_judge_bundle(
            FakeExportRepository(records[:39], existing_eval_sets={"CAL-C-v1"}),
            ExportOptions(
                mode="measure",
                eval_set="CAL-C-v1",
                out=bad_out,
                git_sha=FIXED_SHA,
            ),
        )
    assert not bad_out.exists()
    assert not bad_out.with_name("cal_c_39.jsonl.manifest.json").exists()
    assert not bad_out.with_name("cal_c_39.jsonl.rejected.jsonl").exists()


@pytest.mark.parametrize(
    "bad_path",
    [
        Path("/srv/out.jsonl"),
        Path("/srv/guidelet/bundle.jsonl"),
        Path("/tmp/../srv/bundle.jsonl"),
    ],
)
def test_srv_output_path_is_forbidden(bad_path):
    with pytest.raises(ExportConfigError, match="/srv"):
        validate_output_path(bad_path)


def test_sqlalchemy_query_compiles_with_c_collation_and_bound_params():
    sql = str(
        build_batch_query("bulk", None, 100, cursor=("CODEFORCES", "99")).compile(
            dialect=postgresql.dialect()
        )
    )
    assert 'CAST(submission.source AS TEXT) COLLATE "C"' in sql
    assert 'submission."sourceSubmissionId" COLLATE "C"' in sql
    assert "ORDER BY" in sql
    assert "LIMIT" in sql


def test_duplicate_natural_key_in_stream_fails_without_writing_outputs(tmp_path):
    records = [
        _make_record(source="CODENET", source_submission_id="dup-1", eval_sets=("ANY-SET",)),
        _make_record(source="CODENET", source_submission_id="dup-1", eval_sets=("ANY-SET",)),
    ]
    out = tmp_path / "dup_key.jsonl"
    with pytest.raises(ExportValidationError, match="without duplicate keys"):
        export_judge_bundle(
            FakeExportRepository(records, existing_eval_sets={"ANY-SET"}),
            ExportOptions(
                mode="measure",
                eval_set="ANY-SET",
                out=out,
                git_sha=FIXED_SHA,
            ),
        )
    assert not out.exists()

