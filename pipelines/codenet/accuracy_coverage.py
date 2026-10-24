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

import argparse
import sys
from pathlib import Path

# Support the established direct-file invocation as well as python -m.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipelines.codenet.coverage import run
from pipelines.codenet.options import CoverageOptions


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("staging", help="Thư mục đầu ra của codenet_ingest.py")
    p.add_argument("-o", "--output", required=True, help="Thư mục ghi kết quả")
    p.add_argument(
        "--id-max",
        type=int,
        default=2533,
        help="Số hiệu bài cuối của dải AIZU (mặc định 2533)",
    )
    p.add_argument(
        "--git-sha", default=None, help="Commit của repo khi chạy, ghi vào summary.json"
    )
    p.add_argument(
        "--check-japanese",
        action="store_true",
        help="Đếm file mã nguồn AIZU có chữ Nhật (quét bảng code, chậm)",
    )
    p.add_argument(
        "--real-error-statuses",
        default="Wrong Answer,Runtime Error,Output Limit Exceeded",
        help="Status thuộc nhóm 'lỗi thật' của 01_THANG_DO C.4 (WA, RTE, OLE), phân tách bằng dấu phẩy",
    )
    p.add_argument(
        "--threads", type=int, default=2, help="Số luồng DuckDB (VPS có 2 vCPU)"
    )
    p.add_argument(
        "--memory-limit", default="1GB", help="Giới hạn RAM của DuckDB (VPS có 3,8 GB)"
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    return run(CoverageOptions(**vars(parse_args(argv))))


if __name__ == "__main__":
    raise SystemExit(main())
