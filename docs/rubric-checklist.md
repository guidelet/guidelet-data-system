# Barem v1.3 — PR 3

Bản trình bày 07/11/2026 được cập nhật trong `scoring-display-fix`; các tham số
được kiểm giữ nguyên. Xem [ghi chú hiển thị](scoring-display-fix.md).

`docs/barem/barem_v1.3.md` chứa nguyên văn Phụ lục A đã cung cấp, gồm bảng
D1/D2/D3/D5/D6/D7/D8 (nguồn không có D4). Không biên tập câu chữ. Hash trong JSON
và test tính trên UTF-8 sau chuẩn hóa xuống dòng của Python, không đổi nội dung.

## Nguồn và dữ liệu

Sinh lại JSON bằng runtime dự án:

```sh
python -m app.scoring.rubric_source
```

`scoring_rubric_v1.3.json` đọc qua schema Pydantic. Test đối chiếu JSON được sinh
lại, từng id/nội dung của mức, câu hỏi, định nghĩa, M1–M11, ví dụ neo và quyết định
với Markdown; pin hash toàn Phụ lục A để phát hiện sửa cả nguồn lẫn JSON.

Các tham số có tên nằm trong `parameters`: `na_max_code_lines`,
`code_line_exclusions`, `b2_level1_ratio` (toán tử `>`),
`b2_level2_min_uninformative_names`, `dead_code_level2_max_sites`, `level_count`,
`template_excluded_from`, `misleading_name_level`, `hard_expression_criterion`,
`hard_expression_level`. Giá trị số được trích từ các quyết định trong Markdown
khi sinh JSON. PR 3 chưa thực thi bộ gợi ý mức hay bộ đếm dòng; PR 4 phải đọc các
tham số này, không lặp lại ngưỡng trong code.

File `scoring_rubric.json` v1.2 giữ nguyên. Tài nguyên v1.1 được dựng từ
`tests/fixtures/barem_v1_1_merged.md` trong repo và có test đối chiếu nguồn.
Service chọn nội dung đúng `rubricConfigId`; không fallback phiên bản không biết
sang barem hiện hành. Chỉ bản ghi mới mặc định v1.3. Sửa bản nháp và tạo bản sửa
sau khi nộp tiếp tục giữ phiên bản của bản ghi trước đó.

Trang chấm giữ các control hiện có. Nhãn bản ghi cũ ghi rõ phiên bản; liên kết
“Xem barem hiện hành (v1.3)” mở `/score/rubric/v1.3`, chỉ đọc và không có form.
PR này không có cột checklist, công cụ tự động hay giao diện checklist.

## Migration và seed

`d13600000005`, sau `d13600000004`, chỉ tạo bảng `problem_symbol_lookup`.
Không thay cột, CHECK hay dữ liệu của các bảng cũ. Bảng tra độc lập với warehouse,
khóa theo `problem_id` chuẩn (`codenet-p02257`); có thể seed trước khi nạp CodeNet.
Mỗi dòng mô tả một đề và toàn bộ danh sách ký hiệu của đề đó. `verified` áp dụng
cho toàn bộ danh sách; người xác nhận phải xác nhận đủ từng ký hiệu trong dòng.
Đề p02417 có danh sách rỗng theo nguồn, không tự suy ra ký hiệu mới.

`seeds/problem_symbols_v1.3.json` có 12 đề, tất cả `verified=false`, giữ nguyên cột
ký hiệu gốc trong `source_text` và nguồn Phụ lục A chưa xác minh trong
`source_reference`. `R_t` của p02258 cũng được đối chiếu, cùng với `n` và `R`.
Codeforces không có dòng bảng tra; hiển thị đề gốc được xử lý ở PR 4.

Lệnh seed dành riêng cho lần chuyển này:

```sh
flask rubric audit
flask rubric seed-v13
flask rubric audit
```

`rubric audit` chỉ đọc trong một snapshot REPEATABLE READ, READ ONLY. Lưu log
trước và sau migration, rồi trước và sau seed. Trước deploy có thể dùng code
review trong container riêng với cùng cấu hình DB; lệnh audit chỉ đọc bốn bảng
cũ, không cần bảng ký hiệu hay migration mới. Không in nội dung các dòng/secret.

Lệnh chỉ thêm v1.3 và trọng số B1/B2/B3/B4 = 1.5/1/0.5/1, thêm các dòng bảng tra
chưa tồn tại. Không update config/weight đã có; nếu v1.3 đã tồn tại mà khác seed
thì dừng và rollback. Không reset xác nhận ký hiệu đã có.

Seed khóa các bảng liên quan trong transaction, đếm và lấy SHA256 mọi dòng của
`calibration_record`, `quality_score`, `rubric_config`, `rubric_weight` trước/sau.
`RUBRIC_SEED_AUDIT` có `before`, `after`, `legacy_after`; hash/số dòng cũ phải bằng
nhau. Tổng config/weight chỉ tăng do những dòng v1.3 mới. Test migration có DB
PostgreSQL 16 riêng ở head cũ, dữ liệu v1.1/v1.2 khác rỗng, kiểm fingerprint trước
và sau upgrade, seed lặp và downgrade. Downgrade từ chối làm mất xác nhận người
dùng; khi chưa có xác nhận thì chỉ bỏ bảng mới, không xóa seed v1.3 hay dữ liệu cũ.

Production chưa chạy migration/seed của PR này. Sau khi review và duyệt deploy,
cần seed v1.3 trước khi nhận bài chấm mới; nếu seed thiếu, service chặn ghi bản
ghi mới thay vì tự ghi bằng phiên bản khác. Bản ghi cũ vẫn sửa/xuất bằng phiên bản
cũ. Không tự merge PR này.

## Đối chiếu statements trên VPS trong tmux

Chỉ chạy bằng code PR này khi đã sẵn sàng; chưa có log kiểm chứng raw thật.
Không suy đoán vị trí `statements/`. Tìm đường dẫn bằng lệnh chỉ đọc nếu cần:

```sh
find /srv/guidelet/lake/raw -type d -name statements -print
```

Trong môi trường Python của bản review/production tương ứng, thay đường dẫn
placeholder bằng thư mục đã kiểm:

```sh
tmux new-session -s rubric-symbol-check
set -o pipefail
flask rubric check-symbols --statements-dir /ABSOLUTE/PATH/statements \
  2>&1 | tee check-rubric-symbols.log
```

Lệnh không dùng kết nối DB: chỉ đọc file lookup và statements UTF-8, in từng đề,
từng ký hiệu, từng đoạn đề tìm được và đường dẫn. `found=false`/`statement_not_found`
báo không tìm thấy; `no_symbols_declared` cho danh sách rỗng. Có đoạn khớp không
có nghĩa vai trò ký hiệu đã đúng. Không tự đổi `verified`. Nếu dữ liệu bảng tra
sai, dừng để review điều chỉnh; không xác nhận danh sách chưa đúng.

Sau khi người làm xem đủ các đoạn đề và được phép ghi xác nhận, dùng lệnh riêng
(ví dụ cú pháp, không phải bằng chứng đã xác minh):

```sh
flask rubric verify-symbols --problem-id codenet-p02258 --by hau \
  --source '/ABSOLUTE/PATH/statements/p02258.html; sha256=<HASH_DA_KIEM>' \
  --symbol n --symbol R --symbol R_t
```

Lệnh bắt buộc danh tính, nguồn và danh sách ký hiệu đầy đủ khớp dòng đang lưu;
ghi thời điểm UTC từ hệ thống. Không cho thay thế một xác nhận đã tồn tại. Không
chạy lệnh xác nhận, migration hay seed production khi chưa được duyệt riêng.
