# Scoring template v1.4

Các bản ghi mới dùng rubric v1.4 và checklist schema 4. Bản ghi v1.1–v1.3
tiếp tục chọn nội dung, trình nhập, phiên bản sửa và xuất CSV theo phiên bản gốc.
Các hằng dữ liệu v1.3 trong checklist/compact được giữ để phục vụ màn lịch sử;
`LATEST_RUBRIC` là nguồn phiên bản mặc định của bản ghi mới.

## Nguồn barem và seed

`docs/barem/barem_v1.4.md` giữ nội dung được cung cấp, với hai dòng neo B3 đã
chốt lại: M2 cần từ hai chỗ, M4 là một khối chú thích liên tục kể cả cả hàm.
Neo M4 mới đặt cuối bảng để giữ ID của 18 neo lịch sử. Fixture B3.A4 không đổi.

Sinh lại tài nguyên bằng cơ chế Markdown → schema → JSON hiện có:

```sh
python -m app.scoring.rubric_source --version v1.4
```

Không cần DDL migration: mặt nạ nằm trong cột JSON checklist hiện có. Lệnh thêm
rubric riêng, có khóa và fingerprint trước/sau, không viết lại bản ghi chấm:

```sh
flask rubric seed-v14
```

Lệnh so sánh toàn bộ dòng cũ của calibration_record, quality_score,
criterion_score, evidence_line, rubric_config, rubric_weight; khác dữ liệu cũ
thì rollback. `seed-v13` vẫn thêm riêng v1.3. Không chạy seed trên production
trong quá trình chuẩn bị PR.

## Phạm vi và lưu mặt nạ

Detector chỉ đề xuất khoảng có lý do. Biên không chắc chắn, Python không parse
được hoặc helper đọc trạng thái ngoài tham số/biến cục bộ sẽ được giữ để người
chấm khoanh tay. Người chấm xác nhận mới loại vùng khỏi gợi ý B1/B2/B3.

Schema 4 thêm `template_mask` vào checklist của chính bản ghi/người chấm:

```json
{
  "confirmed": [{"start": 1, "end": 5, "source": "candidate"}],
  "kept": ["7:9"]
}
```

`source` là `candidate` hoặc `manual`. Khoảng bao gồm hai đầu, dùng số dòng gốc,
không được chồng nhau hoặc vượt nguồn. Các vùng nghi template chưa quyết định
vẫn được chấm. Thu gọn chỉ ảnh hưởng hiển thị, không đổi code gốc.

Xung đột bằng chứng được chặn cả tại giao diện và server; không tự xóa dòng.
Đổi mặt nạ gọi endpoint advice chỉ đọc, phân tích thụt lề trên nguồn gốc rồi lọc
kết quả. Server tiếp tục tính mức từ điều kiện người chấm chọn.

M2/M4 hiển thị số chỗ từ bằng chứng người chấm gắn cho từng điều kiện. Dòng
trống và chú thích xen giữa không tách chỗ; dòng có code xen giữa tách chỗ.
Định danh chưa dùng/chú thích giống code được trình bày riêng, không tự tick.

Tab/Shift+Tab dùng điều hướng mặc định. Thanh B1/B2/B3 hỗ trợ mũi tên trái/phải,
Home/End và một điểm vào Tab. Mũi tên trong input không đổi bài/tiêu chí.
Chọn điều kiện sạch hoặc Không điều kiện nào khớp có thể xóa bằng chứng/trường
phụ phải qua hộp xác nhận ngay trên trang.

## Kiểm tra dev và cổng trước merge

```sh
ruff check .
python -m pytest -q
```

Đặt `SCORING_BROWSER_NODE`, `SCORING_BROWSER_PLAYWRIGHT`,
`SCORING_BROWSER_EXECUTABLE` theo runtime dev có sẵn rồi chạy:

```sh
python -m pytest -q tests/scoring/test_template_v14_browser.py
```

Test Chromium dùng ba bài tổng hợp trong DB test, chụp Java trước/sau xác nhận,
C++ và số chỗ code chết vào `_review/scoring-template-v14/screenshots/`.
Ảnh nghiệm thu đã lưu trong repo: [Java trước](review/scoring-template-v14/java-before.png),
[Java sau](review/scoring-template-v14/java-after.png),
[C++](review/scoring-template-v14/cpp-template.png),
[hai chỗ code chết](review/scoring-template-v14/dead-sites.png).
Fixture lịch sử giữ mặc định v1.3 để chạy nguyên các assertion cũ; marker
`rubric_v14` bỏ toàn bộ patch lịch sử và kiểm tra mặc định thật v1.4.

Trước merge, người vận hành phải kiểm tra production ở transaction READ ONLY:

```sql
BEGIN TRANSACTION READ ONLY;
SELECT count(*) FROM quality_score WHERE "rubricConfigId" = 'v1.4';
ROLLBACK;
```

Điều kiện chấp nhận là chưa có bản ghi v1.4. Kết quả kiểm production chỉ giữ
nội bộ, không đưa vào PR/GitHub. PR này không tự merge, triển khai hay seed
production.
