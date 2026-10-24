"""EDA Giai đoạn 1: độ phủ và tính nhất quán của cột `accuracy` trong CodeNet.

Đọc kho Parquet do codenet_ingest.py tạo (tầng Staging), chỉ dùng DuckDB.

Đầu ra trong thư mục -o:
    coverage_by_dataset.csv   độ phủ accuracy theo dải AIZU / AtCoder
    tests_distribution.csv    phân bố số test case (mẫu số của accuracy), dải AIZU
    status_consistency.csv    đủ điểm / 0 điểm / một phần theo status, dải AIZU
    accuracy_top.csv          các giá trị accuracy phổ biến nhất
    dataset_boundary.csv      đối chiếu cột dataset với mốc --id-max
    summary.json              số liệu tổng hợp, tham số, phiên bản, nguồn dữ liệu

Cách gọi:
    python3 accuracy_coverage.py /srv/guidelet/staging/codenet -o /srv/guidelet/staging/eda_accuracy \\
        --id-max 2533 --git-sha $(git rev-parse --short HEAD)

Mã thoát: 0 = xong, 1 = lỗi đầu vào.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import platform
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import duckdb

from pipelines.codenet.options import CoverageOptions
from pipelines.common.files import atomic_json

SCRIPT_VERSION = "1.1.0"


JAPANESE_RE = "[぀-ヿ一-鿿]"  # Hiragana, Katakana, CJK; truyền qua tham số


log = logging.getLogger("accuracy_coverage")


@dataclass(frozen=True)
class BaseMetrics:
    boundary: list[tuple]
    coverage: list[tuple]
    tests: list[tuple]
    consistency: list[tuple]


@dataclass(frozen=True)
class ErrorMetrics:
    real_err: list[str]
    re_total: int
    re_with_acc: int
    q25: float | None
    q50: float | None
    q75: float | None
    lt5: float | None
    zero_share: float | None
    sensitivity: list[tuple]


@dataclass(frozen=True)
class AizuMetrics:
    aizu_acc: int
    single_test: int
    partial_total: int
    not_accepted: int
    anomalies: list[tuple]
    japanese: int | None


def run(args: CoverageOptions) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )

    staging = Path(args.staging)
    sub_glob = staging / "submissions" / "*.parquet"
    pl_path = staging / "problem_list.parquet"
    code_glob = staging / "code" / "*.parquet"
    ingest_manifest = staging / "ingest_manifest.json"
    for required in (pl_path, ingest_manifest):
        if not required.exists():
            log.error("Thiếu %s — kiểm tra lại đường dẫn Staging", required)
            return 1
    if not any((staging / "submissions").glob("*.parquet")):
        log.error("Không có file Parquet trong %s", staging / "submissions")
        return 1

    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()

    con = duckdb.connect()
    con.execute(f"SET threads = {int(args.threads)}")
    con.execute("SET memory_limit = ?", [args.memory_limit])
    # Staging giữ mọi cột dạng chuỗi; ép kiểu ở đây cho EDA
    con.execute(
        f"""CREATE VIEW sub AS
            SELECT *,
                   TRY_CAST(substr(problem_id, 2) AS INTEGER) AS pid,
                   NULLIF(accuracy, '') AS acc,
                   TRY_CAST(split_part(accuracy, '/', 1) AS INTEGER) AS acc_pass,
                   TRY_CAST(split_part(accuracy, '/', 2) AS INTEGER) AS acc_total
            FROM read_parquet('{sub_glob}')"""
    )
    con.execute(f"CREATE VIEW pl AS SELECT * FROM read_parquet('{pl_path}')")
    id_max = int(args.id_max)

    def export(name: str, sql: str) -> list[tuple]:
        path = out / f"{name}.csv"
        con.execute(f"COPY ({sql}) TO '{path}' (HEADER, DELIMITER ',')")
        rows = con.execute(sql).fetchall()
        log.info("%-22s %d dòng -> %s", name, len(rows), path)
        return rows

    base = _base_metrics(export, id_max)
    errors = _error_metrics(con, export, id_max, args)
    aizu = _aizu_metrics(con, id_max, base.consistency, args, code_glob)
    manifest = json.loads(ingest_manifest.read_text(encoding="utf-8"))
    summary = _summary(args, started, staging, manifest, base, errors, aizu)

    path = out / "summary.json"
    atomic_json(path, summary, ensure_ascii=False, indent=2)
    log.info("Xong sau %.1f giây. Tổng hợp: %s", summary["duration_seconds"], path)
    return 0


def _base_metrics(export: Callable, id_max: int) -> BaseMetrics:
    boundary = export(
        "dataset_boundary",
        "SELECT dataset, min(id) AS id_min, max(id) AS id_max, count(*) AS n_problems "
        "FROM pl GROUP BY 1 ORDER BY 2",
    )
    coverage = export(
        "coverage_by_dataset",
        f"""SELECT CASE WHEN pid <= {id_max} THEN 'AIZU' ELSE 'AtCoder' END AS range_name,
                   count(*) AS n_submissions,
                   count(acc) AS n_with_accuracy,
                   round(100.0 * count(acc) / count(*), 2) AS pct_with_accuracy
            FROM sub GROUP BY 1 ORDER BY 1""",
    )
    tests = export(
        "tests_distribution",
        f"""SELECT acc_total AS n_tests, count(*) AS n_submissions,
                   round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS pct
            FROM sub WHERE pid <= {id_max} AND acc IS NOT NULL GROUP BY 1 ORDER BY 1""",
    )
    consistency = export(
        "status_consistency",
        f"""SELECT status, count(*) AS n,
                   count(*) FILTER (WHERE acc_pass = acc_total) AS full_score,
                   count(*) FILTER (WHERE acc_pass = 0) AS zero_score,
                   count(*) FILTER (WHERE acc_pass > 0 AND acc_pass < acc_total) AS partial,
                   count(*) FILTER (WHERE acc_pass IS NULL OR acc_total IS NULL) AS unparsable
            FROM sub WHERE pid <= {id_max} AND acc IS NOT NULL GROUP BY 1 ORDER BY 2 DESC""",
    )
    export(
        "accuracy_top",
        "SELECT acc AS accuracy, count(*) AS n FROM sub WHERE acc IS NOT NULL GROUP BY 1 ORDER BY 2 DESC LIMIT 30",
    )
    return BaseMetrics(boundary, coverage, tests, consistency)


def _error_metrics(
    con: duckdb.DuckDBPyConnection,
    export: Callable,
    id_max: int,
    args: CoverageOptions,
) -> ErrorMetrics:
    real_err = [s.strip() for s in args.real_error_statuses.split(",") if s.strip()]
    # VIEW không nhận tham số prepared, nên ghép literal đã escape dấu nháy đơn
    status_list = (
        ", ".join("'" + x.replace("'", "''") + "'" for x in real_err) or "NULL"
    )
    con.execute(
        f"""CREATE VIEW real_err AS
            SELECT *, acc_pass::DOUBLE / NULLIF(acc_total, 0) AS pass_rate
            FROM sub WHERE pid <= {id_max} AND status IN ({status_list})"""
    )
    # (a) độ phủ accuracy trong nhóm lỗi thật
    re_total, re_with_acc = con.execute(
        "SELECT count(*), count(acc) FROM real_err"
    ).fetchone()
    # (b) độ phân giải: phân vị mẫu số
    q25, q50, q75, lt5 = con.execute(
        """SELECT quantile_cont(acc_total, 0.25), quantile_cont(acc_total, 0.5),
                  quantile_cont(acc_total, 0.75), avg((acc_total < 5)::INT)
           FROM real_err WHERE acc_total IS NOT NULL"""
    ).fetchone()
    # (c) phân bố tỉ lệ pass khi có từ 2 ca trở lên; dồn về 0 là dấu hiệu chấm dừng ở ca sai đầu tiên
    export(
        "real_error_pass_rate",
        """SELECT CASE WHEN acc_pass = 0 THEN '0'
                       WHEN acc_pass = acc_total THEN '1'
                       ELSE printf('%.1f-%.1f', floor(pass_rate*10)/10, floor(pass_rate*10)/10 + 0.1) END AS pass_rate_bin,
                  count(*) AS n, round(100.0 * count(*) / sum(count(*)) OVER (), 2) AS pct
           FROM real_err WHERE acc_total >= 2 GROUP BY 1 ORDER BY 1""",
    )
    zero_share = con.execute(
        "SELECT avg((acc_pass = 0)::INT) FROM real_err WHERE acc_total >= 2"
    ).fetchone()[0]
    # Bảng độ nhạy: tỉ lệ bài nộp bị xếp 'lan rộng' (pass_rate < t) theo ngưỡng t
    sensitivity = export(
        "threshold_sensitivity",
        """SELECT t AS threshold,
                  count(*) FILTER (WHERE pass_rate < t) AS n_widespread,
                  round(100.0 * count(*) FILTER (WHERE pass_rate < t) / count(*), 2) AS pct_widespread
           FROM real_err, (SELECT unnest([0.3, 0.4, 0.5, 0.6, 0.7]) AS t)
           WHERE acc_total >= 2 GROUP BY t ORDER BY t""",
    )
    return ErrorMetrics(
        real_err, re_total, re_with_acc, q25, q50, q75, lt5, zero_share, sensitivity
    )


def _aizu_metrics(
    con: duckdb.DuckDBPyConnection,
    id_max: int,
    consistency: list,
    args: CoverageOptions,
    code_glob: Path,
) -> AizuMetrics:
    aizu_acc = con.execute(
        f"SELECT count(*) FROM sub WHERE pid <= {id_max} AND acc IS NOT NULL"
    ).fetchone()[0]
    single_test = con.execute(
        f"SELECT count(*) FROM sub WHERE pid <= {id_max} AND acc_total = 1"
    ).fetchone()[0]
    partial_total = sum(r[4] for r in consistency)
    not_accepted = sum(r[1] for r in consistency if r[0] != "Accepted")
    # Bất thường: Accepted không đủ điểm, Compile Error có điểm, trạng thái lỗi mà đủ điểm
    anomalies = con.execute(
        f"""SELECT status, count(*) FROM sub
            WHERE pid <= {id_max} AND acc IS NOT NULL AND (
                  (status = 'Accepted' AND acc_pass <> acc_total)
               OR (status = 'Compile Error' AND acc_pass > 0)
               OR (status NOT IN ('Accepted') AND acc_pass = acc_total))
            GROUP BY 1 ORDER BY 2 DESC"""
    ).fetchall()

    japanese = None
    if args.check_japanese:
        log.info("Đang quét bảng code để đếm chữ Nhật (chậm)...")
        japanese = con.execute(
            f"SELECT count(*) FROM read_parquet('{code_glob}') "
            f"WHERE TRY_CAST(substr(problem_id, 2) AS INTEGER) <= {id_max} AND regexp_matches(code, ?)",
            [JAPANESE_RE],
        ).fetchone()[0]
    return AizuMetrics(
        aizu_acc, single_test, partial_total, not_accepted, anomalies, japanese
    )


def _summary(
    args: CoverageOptions,
    started: float,
    staging: Path,
    manifest: dict,
    base: BaseMetrics,
    errors: ErrorMetrics,
    aizu: AizuMetrics,
) -> dict:
    summary = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "duration_seconds": round(time.time() - started, 1),
        "parameters": {"id_max": args.id_max, "check_japanese": args.check_japanese},
        "versions": {
            "script": SCRIPT_VERSION,
            "git_sha": args.git_sha,
            "python": platform.python_version(),
            "duckdb": duckdb.__version__,
        },
        "source": {
            "staging": str(staging.resolve()),
            "ingest_status": manifest.get("status"),
            "ingest_script_version": manifest.get("versions", {}).get("script"),
            "tarball_sha256": manifest.get("input", {}).get("sha256"),
        },
        "dataset_boundary": [
            {"dataset": d, "id_min": a, "id_max": b, "n_problems": n}
            for d, a, b, n in base.boundary
        ],
        "coverage": [
            {"range": r, "n_submissions": n, "n_with_accuracy": k, "pct": p}
            for r, n, k, p in base.coverage
        ],
        "aizu": {
            "n_with_accuracy": aizu.aizu_acc,
            "single_test_submissions": aizu.single_test,
            "single_test_pct": round(100.0 * aizu.single_test / aizu.aizu_acc, 2)
            if aizu.aizu_acc
            else None,
            "partial_score_submissions": aizu.partial_total,
            "partial_pct_of_with_accuracy": round(
                100.0 * aizu.partial_total / aizu.aizu_acc, 2
            )
            if aizu.aizu_acc
            else None,
            "partial_pct_of_not_accepted": round(
                100.0 * aizu.partial_total / aizu.not_accepted, 2
            )
            if aizu.not_accepted
            else None,
            "n_test_levels": len(base.tests),
            "anomalies": [{"status": s, "n": n} for s, n in aizu.anomalies],
            "code_files_with_japanese": aizu.japanese,
        },
        "s4_tier2_assumptions": {
            "real_error_statuses": errors.real_err,
            "a_coverage": {
                "n_real_error": errors.re_total,
                "n_with_accuracy": errors.re_with_acc,
                "pct": round(100.0 * errors.re_with_acc / errors.re_total, 2)
                if errors.re_total
                else None,
            },
            "b_denominator": {
                "p25": errors.q25,
                "median": errors.q50,
                "p75": errors.q75,
                "share_below_5": round(errors.lt5, 4)
                if errors.lt5 is not None
                else None,
            },
            "c_pass_rate_ge2_tests": {
                "share_zero_pass": round(errors.zero_share, 4)
                if errors.zero_share is not None
                else None
            },
            "threshold_sensitivity": [
                {"threshold": float(t), "n_widespread": n, "pct": p}
                for t, n, p in errors.sensitivity
            ],
            "note": "Dữ liệu không tự chứng minh được có/không chấm dừng ở ca sai đầu tiên; share_zero_pass cao chỉ là dấu hiệu, cần đối chiếu cơ chế chấm của AOJ.",
        },
    }
    return summary
