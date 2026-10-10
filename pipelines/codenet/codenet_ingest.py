#!/usr/bin/env python3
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
import csv
import datetime as dt
import hashlib
import io
import json
import logging
import os
import platform
import sys
import tarfile
import time
import zlib
from collections import Counter
from pathlib import Path, PurePosixPath

import pyarrow as pa
import pyarrow.parquet as pq

SCRIPT_VERSION = "1.0.1"
ROOT = "Project_CodeNet"

# Con số kỳ vọng khi KHÔNG lọc.
# metadata_files và descriptions lấy từ tài liệu và đã khớp danh mục tar (30/09).
# submission_rows lấy từ tài liệu CodeNet, CHƯA đối chiếu với CSV thật.
# code_files lấy từ danh mục tar thực tế (30/09): chỉ tính file, không tính thư mục
# data/pXXXXX/<ngôn ngữ>/ (lần đếm đầu 13.968.714 bị lẫn khoảng 51 nghìn mục thư mục).
EXPECTED = {
    "metadata_files": 4053,
    "descriptions": 3999,
    "submission_rows": 13_916_868,
    "code_files": 13_917_669,
}

# Cột metadata theo README CodeNet. Chỉ dùng để phát hiện lệch header, không để ép thứ tự.
KNOWN_SUBMISSION_COLUMNS = [
    "submission_id",
    "problem_id",
    "user_id",
    "date",
    "language",
    "original_language",
    "filename_ext",
    "status",
    "cpu_time",
    "memory",
    "code_size",
    "accuracy",
]

CODE_SCHEMA = pa.schema(
    [
        ("submission_id", pa.string()),
        ("problem_id", pa.string()),
        ("language_dir", pa.string()),  # tên thư mục ngôn ngữ trong data/
        ("filename_ext", pa.string()),
        ("size_bytes", pa.int64()),
        ("code", pa.string()),  # UTF-8; byte lỗi thay bằng U+FFFD
        ("decode_errors", pa.int32()),  # số ký tự U+FFFD sinh ra khi giải mã
        ("code_raw", pa.binary()),  # byte gốc, CHỈ lưu khi không phải UTF-8 hợp lệ
    ]
)

DESCRIPTION_SCHEMA = pa.schema(
    [
        ("problem_id", pa.string()),
        ("size_bytes", pa.int64()),
        ("html", pa.string()),
        ("decode_errors", pa.int32()),
    ]
)

log = logging.getLogger("codenet_ingest")


# --------------------------------------------------------------------------- tiện ích


class HashingReader(io.RawIOBase):
    """Bọc file đầu vào, tính sha256 và đếm byte trong lúc tarfile đọc (không đọc file thêm lần nữa)."""

    def __init__(self, raw, enabled: bool):
        self._raw = raw
        self._hash = hashlib.sha256() if enabled else None
        self.bytes_read = 0

    def readable(self) -> bool:
        return True

    def readinto(self, buffer) -> int:
        chunk = self._raw.read(len(buffer))
        n = len(chunk)
        buffer[:n] = chunk
        self.bytes_read += n
        if self._hash is not None and n:
            self._hash.update(chunk)
        return n

    def hexdigest(self) -> str | None:
        return self._hash.hexdigest() if self._hash is not None else None


def decode(data: bytes) -> tuple[str, int, bool]:
    """Trả (văn bản, số ký tự thay thế, có phải UTF-8 hợp lệ không). Không bao giờ bỏ dữ liệu."""
    try:
        return data.decode("utf-8"), 0, True
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
        # Trừ U+FFFD vốn có sẵn trong nguồn (hiếm) để chỉ đếm ký tự do giải mã sinh ra
        original = data.count("�".encode())
        return text, text.count("�") - original, False


def problem_number(problem_id: str) -> int | None:
    """'p02709' -> 2709. Trả None nếu không đúng dạng."""
    if len(problem_id) >= 2 and problem_id[0] == "p" and problem_id[1:].isdigit():
        return int(problem_id[1:])
    return None


class ShardWriter:
    """Gom dòng vào bộ đệm, ghi ra part-NNNNN.parquet khi đủ số dòng hoặc đủ số byte."""

    def __init__(
        self,
        out_dir: Path,
        schema: pa.Schema | None,
        max_rows: int,
        max_bytes: int,
        compression: str,
    ):
        self.out_dir = out_dir
        self.schema = schema
        self.max_rows = max_rows
        self.max_bytes = max_bytes
        self.compression = compression
        self.columns: dict[str, list] | None = (
            {name: [] for name in schema.names} if schema is not None else None
        )
        self.buffered_rows = 0
        self.buffered_bytes = 0
        self.shards = 0
        self.rows_written = 0

    def set_schema(self, schema: pa.Schema) -> None:
        """Dùng cho submissions: schema lấy từ header CSV đầu tiên gặp được."""
        self.schema = schema
        self.columns = {name: [] for name in schema.names}

    def add(self, row: dict, approx_bytes: int = 0) -> None:
        for name in self.schema.names:
            self.columns[name].append(row.get(name))
        self.buffered_rows += 1
        self.buffered_bytes += approx_bytes
        if self.buffered_rows >= self.max_rows or self.buffered_bytes >= self.max_bytes:
            self.flush()

    def flush(self) -> None:
        if not self.buffered_rows:
            return
        self.out_dir.mkdir(parents=True, exist_ok=True)
        table = pa.table(self.columns, schema=self.schema)
        path = self.out_dir / f"part-{self.shards:05d}.parquet"
        tmp = path.with_suffix(".parquet.tmp")
        pq.write_table(table, tmp, compression=self.compression)
        os.replace(tmp, path)  # file part-*.parquet nào tồn tại cũng là file hoàn chỉnh
        self.shards += 1
        self.rows_written += self.buffered_rows
        self.columns = {name: [] for name in self.schema.names}
        self.buffered_rows = 0
        self.buffered_bytes = 0


# --------------------------------------------------------------------------- xử lý chính


class Ingestor:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        self.out = Path(args.output)
        self.languages = (
            {x.strip() for x in args.languages.split(",") if x.strip()}
            if args.languages
            else None
        )
        self.counts: Counter = Counter()
        self.skipped: Counter = Counter()
        self.filtered: Counter = Counter()
        self.decode_stats: Counter = Counter()
        self.header_variants: Counter = Counter()
        self.problem_list_rows: list[dict] = []
        self.problem_list_header: list[str] | None = None
        self.descriptions: list[dict] = []

        self.submissions = ShardWriter(
            self.out / "submissions", None, args.shard_rows, 1 << 62, args.compression
        )
        self.code = ShardWriter(
            self.out / "code",
            CODE_SCHEMA,
            args.shard_rows,
            args.shard_mb * 1024 * 1024,
            args.compression,
        )
        self.submission_header: list[str] | None = None

    # ----- bộ lọc (chỉ khi người dùng bật --max-id / --languages)

    def _keep_problem(self, problem_id: str) -> bool:
        if self.args.max_id is None:
            return True
        num = problem_number(problem_id)
        return num is not None and num <= self.args.max_id

    def _keep_language(self, language: str | None) -> bool:
        return self.languages is None or (language or "") in self.languages

    # ----- từng loại file

    def handle(self, member: tarfile.TarInfo, tar: tarfile.TarFile) -> None:
        parts = PurePosixPath(member.name).parts
        if not member.isfile():
            self.skipped["not_regular_file"] += 1
            return
        if len(parts) < 2 or parts[0] != ROOT:
            self.skipped["outside_root"] += 1
            return

        section = parts[1]
        if section == "data" and len(parts) == 5:
            self._code(member, tar, parts)
        elif section == "metadata" and len(parts) == 3 and parts[2].endswith(".csv"):
            if parts[2] == "problem_list.csv":
                self._problem_list(member, tar)
            else:
                self._metadata(member, tar, parts[2])
        elif (
            section == "problem_descriptions"
            and len(parts) == 3
            and parts[2].endswith(".html")
        ):
            self._description(member, tar, parts[2])
        elif section == "derived":
            self.skipped["derived"] += 1
        elif section == "README.md":
            self.skipped["readme"] += 1
        else:
            self.skipped[f"unexpected:{section}"] += 1
            log.warning("Bỏ qua file không nhận dạng được: %s", member.name)

    def _read(self, member: tarfile.TarInfo, tar: tarfile.TarFile) -> bytes:
        fh = tar.extractfile(member)
        if fh is None:
            raise tarfile.ReadError(f"Không đọc được {member.name}")
        return fh.read()

    def _code(self, member, tar, parts) -> None:
        self.counts["code_files_seen"] += 1
        _, _, problem_id, language_dir, filename = parts
        if not self._keep_problem(problem_id):
            self.filtered["code_by_max_id"] += 1
            return
        if not self._keep_language(language_dir):
            self.filtered["code_by_language"] += 1
            return
        if not self.args.include_code:
            return  # vẫn đếm code_files_seen để đối chiếu, chỉ không lưu nội dung

        data = self._read(member, tar)
        text, errors, valid = decode(data)
        stem, dot, ext = filename.partition(".")
        if errors or not valid:
            self.decode_stats["code_files_not_utf8"] += 1
            self.decode_stats["code_replacement_chars"] += errors
        self.code.add(
            {
                "submission_id": stem,
                "problem_id": problem_id,
                "language_dir": language_dir,
                "filename_ext": ext if dot else None,
                "size_bytes": len(data),
                "code": text,
                "decode_errors": errors,
                "code_raw": None if valid else data,
            },
            approx_bytes=len(data) * (1 if valid else 2),
        )
        self.counts["code_rows"] += 1

    def _metadata(self, member, tar, filename: str) -> None:
        self.counts["metadata_files"] += 1
        problem_id = filename[:-4]
        if not self._keep_problem(problem_id):
            self.filtered["metadata_files_by_max_id"] += 1
            return

        text, errors, _ = decode(self._read(member, tar))
        if errors:
            self.decode_stats["metadata_files_not_utf8"] += 1
        reader = csv.reader(io.StringIO(text, newline=""))
        header = next(reader, None)
        if header is None:
            self.skipped["metadata_empty_file"] += 1
            return
        header = [h.strip() for h in header]
        self.header_variants[",".join(header)] += 1

        if self.submission_header is None:
            self.submission_header = header
            unknown = [h for h in header if h not in KNOWN_SUBMISSION_COLUMNS]
            if unknown:
                log.warning("Header metadata có cột ngoài README: %s", unknown)
            self.submissions.set_schema(pa.schema([(h, pa.string()) for h in header]))
            self.submissions.max_bytes = 1 << 62

        lang_idx = header.index("language") if "language" in header else None
        for values in reader:
            if not values:
                continue
            if len(values) != len(header):
                self.skipped["metadata_row_wrong_width"] += 1
                continue
            row = dict(zip(header, values, strict=True))  # độ dài đã kiểm ở trên
            if lang_idx is not None and not self._keep_language(values[lang_idx]):
                self.filtered["submission_rows_by_language"] += 1
                continue
            # Cột thiếu so với header đầu tiên thành NULL; cột thừa bị bỏ và đã ghi ở header_variants
            self.submissions.add(row)
            self.counts["submission_rows"] += 1

    def _problem_list(self, member, tar) -> None:
        text, _, _ = decode(self._read(member, tar))
        reader = csv.DictReader(io.StringIO(text, newline=""))
        self.problem_list_header = [h.strip() for h in (reader.fieldnames or [])]
        for row in reader:
            row = {k.strip(): v for k, v in row.items() if k is not None}
            if not self._keep_problem(row.get("id", "")):
                self.filtered["problem_list_by_max_id"] += 1
                continue
            self.problem_list_rows.append(row)
        self.counts["problem_list_rows"] = len(self.problem_list_rows)

    def _description(self, member, tar, filename: str) -> None:
        problem_id = filename[:-5]
        if not self._keep_problem(problem_id):
            self.filtered["descriptions_by_max_id"] += 1
            return
        data = self._read(member, tar)
        text, errors, _ = decode(data)
        if errors:
            self.decode_stats["descriptions_not_utf8"] += 1
        self.descriptions.append(
            {
                "problem_id": problem_id,
                "size_bytes": len(data),
                "html": text,
                "decode_errors": errors,
            }
        )
        self.counts["descriptions"] += 1

    # ----- ghi các bảng nhỏ và manifest

    def write_small_tables(self) -> None:
        if self.descriptions:
            pq.write_table(
                pa.Table.from_pylist(self.descriptions, schema=DESCRIPTION_SCHEMA),
                self.out / "descriptions.parquet",
                compression=self.args.compression,
            )
        if self.problem_list_rows:
            cols = self.problem_list_header or list(self.problem_list_rows[0])
            schema = pa.schema([(c, pa.string()) for c in cols])
            pq.write_table(
                pa.Table.from_pylist(self.problem_list_rows, schema=schema),
                self.out / "problem_list.parquet",
                compression=self.args.compression,
            )

    def checks(self) -> dict:
        if self.args.max_id is not None or self.languages is not None:
            return {"skipped": "có bộ lọc, không so với con số kỳ vọng"}
        actual = {
            "metadata_files": self.counts["metadata_files"],
            "descriptions": self.counts["descriptions"],
            "submission_rows": self.counts["submission_rows"],
            "code_files": self.counts["code_files_seen"],
        }
        return {
            key: {
                "expected": EXPECTED[key],
                "actual": actual[key],
                "ok": actual[key] == EXPECTED[key],
            }
            for key in EXPECTED
        }


def library_versions() -> dict:
    import numpy  # noqa: PLC0415 — chỉ để ghi phiên bản vào manifest

    return {
        "python": platform.python_version(),
        "pyarrow": pa.__version__,
        "numpy": numpy.__version__,
        "script": SCRIPT_VERSION,
    }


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
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        stream=sys.stderr,
    )

    out = Path(args.output)
    if out.exists() and any(out.iterdir()) and not args.force:
        log.error(
            "Thư mục %s không trống. Dùng --force nếu chắc chắn muốn ghi đè.", out
        )
        return 1
    out.mkdir(parents=True, exist_ok=True)

    started = time.time()
    started_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    if args.input == "-":
        raw, input_size = sys.stdin.buffer, None
    else:
        raw, input_size = open(args.input, "rb"), os.path.getsize(args.input)  # noqa: SIM115
    reader = HashingReader(raw, enabled=not args.no_hash)
    # r|* : đọc tuần tự dạng luồng, tự nhận tar thường hoặc tar.gz
    stream = io.BufferedReader(reader, buffer_size=4 * 1024 * 1024)

    ing = Ingestor(args)
    status, error = "complete", None
    members = 0
    try:
        with tarfile.open(fileobj=stream, mode="r|*") as tar:
            for member in tar:
                ing.handle(member, tar)
                # tarfile giữ MỌI TarInfo đã đọc trong tar.members, kể cả ở chế độ luồng.
                # Với ~14 triệu mục, danh sách này chiếm vài GB RAM (đã gây OOM ngày 30/09).
                # Chế độ luồng không quay lại mục cũ nên xóa sau mỗi mục là an toàn.
                tar.members = []
                members += 1
                if members % args.progress_every == 0:
                    elapsed = time.time() - started
                    pct = f" {reader.bytes_read / input_size:.1%}" if input_size else ""
                    log.info(
                        "%d mục,%s code=%d sub=%d, %.0f mục/giây",
                        members,
                        pct,
                        ing.counts["code_rows"],
                        ing.counts["submission_rows"],
                        members / max(elapsed, 1e-9),
                    )
    except (tarfile.TarError, EOFError, zlib.error, OSError) as exc:
        status, error = "incomplete", f"{type(exc).__name__}: {exc}"
        log.error(
            "Luồng tar hỏng sau %d mục: %s. Phần đã đọc vẫn được ghi; cần nạp lại.",
            members,
            error,
        )
    finally:
        if raw is not sys.stdin.buffer:
            raw.close()

    # Ghi phần còn lại trong bộ đệm, kể cả khi luồng hỏng
    if ing.submissions.schema is not None:
        ing.submissions.flush()
    ing.code.flush()
    ing.write_small_tables()

    checks = ing.checks()
    manifest = {
        "status": status,
        "error": error,
        "started_at": started_iso,
        "finished_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "duration_seconds": round(time.time() - started, 1),
        "input": {
            "path": None if args.input == "-" else str(Path(args.input).resolve()),
            "size_bytes": input_size,
            "bytes_read": reader.bytes_read,
            "sha256": reader.hexdigest() if status == "complete" else None,
        },
        "parameters": {
            k: v for k, v in vars(args).items() if k not in {"progress_every"}
        },
        "tar_members": members,
        "counts": dict(ing.counts),
        "shards": {"submissions": ing.submissions.shards, "code": ing.code.shards},
        "skipped": dict(ing.skipped),
        "filtered": dict(ing.filtered),
        "decode": dict(ing.decode_stats),
        "submission_header": ing.submission_header,
        "submission_header_variants": dict(ing.header_variants),
        "problem_list_header": ing.problem_list_header,
        "checks": checks,
        "versions": library_versions(),
    }
    manifest_path = out / "ingest_manifest.json"
    tmp = manifest_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, manifest_path)

    log.info("Trạng thái: %s. Manifest: %s", status, manifest_path)
    if isinstance(checks, dict) and "skipped" not in checks:
        for key, c in checks.items():
            log.info(
                "  %-16s kỳ vọng %-11s thực tế %-11s %s",
                key,
                c["expected"],
                c["actual"],
                "OK" if c["ok"] else "LỆCH",
            )
    return 0 if status == "complete" else 2


if __name__ == "__main__":
    sys.exit(main())
