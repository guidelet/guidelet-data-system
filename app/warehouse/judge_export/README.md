# Xuất lời giải tham chiếu

```bash
flask warehouse export-references \
  --out _review/references.jsonl \
  --eval-codegen /path/to/eval-codegen-v1/selection.json \
  --exclude-problems /path/to/eval-hint-v1/selection.json
```

`--per-problem` mặc định là 5, `--batch-size` mặc định là 1000. Dùng
`--git-sha` hoặc `INGEST_GIT_SHA` để ghi SHA 40 ký tự khi chạy ngoài checkout Git.
Cả hai tệp đầu vào phải có danh sách `selection` khác rỗng với các mã `id` duy nhất.

Lệnh hợp các đề eval-codegen-v1 đã khớp với các đề CODENET/CODEFORCES
trong Warehouse, rồi loại các đề eval-hint-v1. Lệnh chỉ đọc PostgreSQL
và lấy tối đa N bài AC sau lọc xuống dòng, ngôn ngữ, số dòng có nội dung
và mã băm code. Lệnh bỏ trùng hash trước khi xếp hạng và giữ bài có cặp
`(source, source_submission_id)` nhỏ nhất. Bài có điểm HUMAN so sánh
được đứng trước, theo trung bình `weightedTotal` giảm dần. Khi hòa hoặc không có điểm, xếp theo
`(source, source_submission_id)`.

## Schema references-v1

Mỗi dòng JSONL có đúng sáu khóa.

| Khóa | Kiểu | Giá trị |
| --- | --- | --- |
| `problem_id` | string | Mã từ eval-codegen-v1 nếu đề thuộc bộ đó, hoặc `Problem.id` của Warehouse. |
| `source` | string | Nguồn bài nộp trong Warehouse. |
| `source_submission_id` | string | Mã bài nộp ở nguồn. |
| `language` | string | `CPP`, `JAVA` hoặc `PYTHON`. |
| `code` | string | Mã nguồn sau lọc và chuẩn hóa xuống dòng. |
| `quality_tier` | null | Schema dành sẵn trường này. Export dùng điểm người chấm để xếp thứ tự và chưa có quy tắc phân tầng chất lượng. |

Mã Open-R1 `contest/index` khớp chính xác với `Problem.sourceId` của
CODEFORCES, ví dụ `1263/C` khớp `codeforces-1263C`. Với CodeNet,
`pNNNNN` khớp `Problem.sourceId` của CODENET và có `Problem.id` dạng
`codenet-pNNNNN`. Lệnh cũng chấp nhận mã đã ở dạng `Problem.id`.
Hai snapshot đã khảo sát dùng mã Open-R1 canonical.

Các dòng được sắp theo mã đề và thứ hạng. File JSONL và
`<out>.manifest.json` được thay thế nguyên tử từng file. Manifest ghi
tham số, SHA-256 đầu vào và đầu ra, số đếm qua các bước lọc, độ phủ,
đề bị loại, đề chưa khớp và quy tắc xếp hạng. `human_scored_submissions`
đếm số bài qua đủ năm bước lọc và có điểm HUMAN so sánh được, khác null,
trước khi giới hạn số bài mỗi đề.

Chạy test với PostgreSQL test của repo.

```bash
python -m pytest -q tests/warehouse/test_references_export.py
```
