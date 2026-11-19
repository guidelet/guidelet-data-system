# Xuất dữ liệu SFT hint

```bash
flask warehouse export-finetune \
  --out _review/finetune.jsonl \
  --eval-codegen /path/to/eval-codegen-v1/selection.json \
  --eval-hint /path/to/eval-hint-v1/selection.json \
  --eval-50 /path/to/evaluation_holdout_50.json \
  --problem-flags /path/to/problem-flags.csv
```

Hai snapshot dùng `selection[].id`. Eval-50 dùng `problems[].problem_id`
trong `guidelet-testgen/config/evaluation_holdout_50.json`. Mã `pNNNNN`
khớp `Problem.sourceId` của CodeNet. Các mã Codeforces có dạng `cf107b`,
đổi sang `107/B` để khớp `Problem.sourceId`. Lệnh loại hợp của ba tập
ở cấp đề trước khi đọc bài nộp. Manifest báo riêng ID không khớp và số đề
khớp của từng tập, kể cả khi một đề thuộc nhiều tập.

`--problem-flags` nhận CSV hoặc JSONL với các trường `problem_id`,
`interactive`, `file_io`, `generated_checker`. Có thể dùng
`--openr1-raw` để cung cấp thêm nguồn cờ cho Codeforces. Các đề có bài
WA, TLE hoặc RTE trong phạm vi phải có đủ ba cờ đã xác nhận.
`--max-references` mặc định là 3, `--max-statement-chars` là 8000,
`--batch-size` là 1000. `--git-sha` nhận SHA 40 ký tự, mặc định lấy
`INGEST_GIT_SHA` hoặc Git HEAD.

## Thứ tự lọc

| Bước | Điều kiện giữ |
| --- | --- |
| 1. Verdict sai | Verdict chuẩn hóa là WA, TLE hoặc RTE. |
| 2. J11.1 | Chuẩn hóa xuống dòng kép một lần, loại mẫu xuống dòng kép một phần theo J11. |
| 3. J11.2 | Đề không có cờ interactive, file I/O hoặc generated checker. |
| 4. J11.3 | Ngôn ngữ là CPP, JAVA hoặc PYTHON. |
| 5. J11.4 | Code có tối đa 400 dòng có nội dung. |
| 6. J11.5 | Với mỗi hash code, giữ bài đầu tiên theo khóa nguồn và mã bài nộp. |
| 7. J11.6 | Bài không thuộc tập CAL hoặc GOLD. |
| 8. Đề đầy đủ | Đề có cả dấu hiệu Input và Output theo quy tắc không phân biệt hoa thường của testgen export. |
| 9. Độ dài đề | `len(statement) <= --max-statement-chars`. |
| 10. Có tham chiếu | Có ít nhất một bài AC cùng đề qua pipeline references-v1, từ learner khác. |

Tham chiếu dùng đúng thứ tự của references-v1. Bước bỏ trùng hash chạy
trước xếp hạng. Điểm HUMAN comparable có giá trị được lấy trung bình,
xếp giảm dần trước các bài không có điểm, rồi phân hạng đồng điểm theo
`(source, source_submission_id)`. Lệnh loại learner của bài sai trước
khi lấy tối đa số tham chiếu yêu cầu.

## Schema finetune-v1

| Khóa | Nội dung |
| --- | --- |
| `problem_id` | `Problem.id` trong Warehouse. |
| `source`, `source_submission_id` | Nguồn và mã bài nộp ở nguồn. |
| `language`, `verdict` | Ngôn ngữ và verdict nguồn đã chuẩn hóa. |
| `code`, `statement` | Code sau bước chuẩn hóa xuống dòng và nguyên văn đề trong Warehouse. |
| `failing_test` | Object có đúng `input` và `expected_output`, lấy từ TestCase đầu tiên theo `testCaseId` có TestResult khác AC. `expected_output` có thể là null với test chỉ có verdict. Cả trường là null nếu không có kết quả test lỗi tương ứng. |
| `references` | Danh sách từ một bài AC trở lên, mỗi object có đúng `source`, `source_submission_id`, `language`, `code`. |

Lệnh đọc trong một transaction PostgreSQL READ ONLY, REPEATABLE READ.
JSONL sắp theo `(problem_id, source, source_submission_id)`. Tệp JSONL
và `<out>.manifest.json` được thay thế nguyên tử từng tệp. Manifest ghi
SHA-256 của kết quả và các tệp đầu vào, tham số, số đếm từng bước và
phân bố theo verdict, ngôn ngữ, nguồn, test lỗi và số tham chiếu.
