"""Nạp tarball Project CodeNet vào các bảng Parquet (tầng Staging).

Đọc tarball ĐÚNG MỘT LƯỢT, dạng luồng. Không bung 13,9 triệu file rời ra đĩa.

Thứ tự thực tế trong tar (đã kiểm 30/09/2026):
    README.md -> problem_descriptions/ -> data/ (~13,97 triệu file) -> metadata/ -> derived/
Metadata nằm SAU mã nguồn, nên script không nối hai bảng trong lúc đọc.
Mỗi loại file ghi thành bảng riêng; việc nối để DuckDB làm ở bước kiểm (B7).

Đầu ra trong thư mục -o:
    problem_list.parquet           metadata/problem_list.csv, giữ nguyên dạng chuỗi
    descriptions.parquet           problem_descriptions/*.html
    submissions/part-*.parquet     gộp metadata/pXXXXX.csv, giữ nguyên dạng chuỗi
    code/part-*.parquet            data/pXXXXX/<ngôn ngữ>/<file> (chỉ khi --include-code)
    ingest_manifest.json           số liệu, tham số, trạng thái complete/incomplete

Staging giữ giá trị gốc dạng chuỗi. Ép kiểu (int, timestamp) là việc của tầng Warehouse.

Cách gọi:
    python3 codenet_ingest.py Project_CodeNet.tar.gz -o staging/codenet --include-code
    pigz -dc Project_CodeNet.tar.gz | python3 codenet_ingest.py - -o staging/codenet --include-code

Mã thoát: 0 = complete, 1 = lỗi tham số/đầu ra, 2 = luồng tar hỏng (manifest ghi incomplete).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# Support the established direct-file invocation as well as python -m.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from pipelines.codenet.ingestion import run
from pipelines.codenet.options import IngestOptions


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "input",
        help="Đường dẫn Project_CodeNet.tar.gz, hoặc '-' để đọc từ stdin (tar hoặc tar.gz)",
    )
    p.add_argument(
        "-o",
        "--output",
        required=True,
        help="Thư mục đầu ra (phải trống, trừ khi --force)",
    )
    p.add_argument(
        "--include-code", action="store_true", help="Lưu nội dung mã nguồn vào code/"
    )
    p.add_argument(
        "--max-id",
        type=int,
        default=None,
        help="Chỉ giữ bài có số hiệu <= giá trị này (vd 2533)",
    )
    p.add_argument(
        "--languages", default=None, help="Danh sách ngôn ngữ, phân tách bằng dấu phẩy"
    )
    p.add_argument(
        "--shard-rows",
        type=int,
        default=200_000,
        help="Số dòng tối đa mỗi shard (mặc định 200000)",
    )
    p.add_argument(
        "--shard-mb",
        type=int,
        default=256,
        help="Dung lượng mã nguồn tối đa mỗi shard code, MB",
    )
    p.add_argument(
        "--compression", default="zstd", choices=["zstd", "snappy", "gzip", "none"]
    )
    p.add_argument(
        "--no-hash", action="store_true", help="Không tính sha256 của đầu vào"
    )
    p.add_argument(
        "--progress-every",
        type=int,
        default=500_000,
        help="In tiến độ sau mỗi N mục tar",
    )
    p.add_argument(
        "--force", action="store_true", help="Cho phép ghi vào thư mục đã có dữ liệu"
    )
    args = p.parse_args(argv)
    if args.shard_rows <= 0 or args.shard_mb <= 0:
        p.error("--shard-rows và --shard-mb phải > 0")
    return args


def main(argv: list[str] | None = None) -> int:
    return run(IngestOptions(**vars(parse_args(argv))))


if __name__ == "__main__":
    raise SystemExit(main())
