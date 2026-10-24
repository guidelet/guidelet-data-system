# g2a/scoring-screen-barem-merge

Màn chấm hiện làm mất khả năng đối chiếu thụt lề và buộc người chấm cuộn giữa code, mức điểm và các quy tắc R. G2a tô màu phía server bằng Pygments đã ghim, giữ nguyên văn mã nguồn, thêm đối chiếu text/plain và đưa barem cạnh code với các R được gắn theo ánh xạ đã xác nhận. Không thêm điều kiện chấm hay chặn điểm theo R.

## Thay đổi và phạm vi

| File | Lý do |
|---|---|
| `app/scoring_display.py` | Lexer chỉ theo ngôn ngữ DB; ngôn ngữ lạ dùng TextLexer, không đoán; HTML do Pygments escape. Giữ tab, dòng trắng, CRLF; nhận diện thụt lề trộn. Bảng màu nền sáng có tương phản; màn hiện có không có chế độ tối. |
| `app/scoring_rubric.json` | Nguồn dữ liệu runtime duy nhất cho toàn văn mức B1–B3, N/A, R1–R10, quy tắc bắt buộc và ánh xạ; nhãn hiển thị `v1.1-merged`. |
| `app/scoring_routes.py` | Cấp dữ liệu hiển thị; endpoint bản gốc dùng kiểm tra đăng nhập và thành viên tập như màn chấm, trả UTF-8 text/plain, nosniff, no-store. |
| `app/templates/scoring/score.html` | Code trái, bảng chấm phải; từng tiêu chí thu gọn được; giữ nguyên tên/value của input, CSRF, action và bước nhận xét trước khi mở barem. |
| `app/templates/scoring/rubric.html` | Render toàn văn quy tắc, gồm mã R và vị trí; khối quy tắc bắt buộc nằm ngoài các tiêu chí thu gọn. |
| `app/templates/scoring/base.html` | Cột barem sticky và cuộn độc lập; dưới 1024px xếp barem trên code, có nút quay về thang đo. Code dùng pre, white-space: pre, tab-size: 4, monospace. |
| `app/static/scoring.js` | Bật/tắt dấu cách · và tab → trên DOM hiển thị, giữ màu cú pháp và độ rộng tab; khôi phục nguyên văn khi tắt. Mở tiêu chí khi native form validation cần focus; không thêm hay đổi phím tắt. |
| `requirements.txt`, `requirements.lock` | Thêm `Pygments==2.19.2`, không dùng CDN. |
| `tests/test_scoring_display.py` | Kiểm tra nguyên văn, escape, lexer, cảnh báo, toàn văn nguồn, từng vị trí R đúng số lần; đối chiếu toàn bộ báo cáo kappa với baseline trước G2a. |
| `tests/test_scoring_presentation_web.py` | Bản CAL-A fixture đã chấm mở lại đúng mọi mức B1/N/A; lưu giữ nguyên nội dung/định danh bản ghi, điểm và bằng chứng; bản gốc đúng byte và có bảo vệ truy cập. |
| `tests/fixtures/rubric_v1_1.html` | Snapshot nguyên bản của template nguồn tại `ad069e6` chỉ dùng kiểm thử đối chiếu từng ký tự, không là nguồn runtime thứ hai. |
| `tests/fixtures/g2a_hau_CAL-A.csv`, `tests/fixtures/g2a_khoi_CAL-A.csv` | Cặp fixture tổng hợp 28 bài để kiểm tra kappa; không phải dữ liệu CAL-A thật. |
| `tests/fixtures/g2a_kappa_before.json`, `tests/fixtures/README.md` | Baseline chạy từ module kappa ở `ad069e6` và thông tin nguồn, SHA, cách so sánh. |
| `docs/g2a/python.png`, `docs/g2a/cpp.png`, `docs/g2a/whitespace.png`, `docs/g2a/narrow.png` | Bốn ảnh từ chính template màn chấm với dữ liệu minh họa. |
| `docs/g2a/browser-checks.json` | Kết quả kiểm tra Chromium: nguyên văn DOM, màu, bật/tắt khoảng trắng, cuộn, quy tắc bắt buộc, phím mũi tên, thu gọn và màn hẹp. |
| `G2a-PR-proposal.md` | Nội dung mô tả PR và điều kiện merge. |

## Ánh xạ hiển thị đã xác nhận

Mỗi lần hiển thị đều chứa toàn văn R cùng mã, không cắt hoặc viết lại. Nguồn câu chữ là `ad069e6:app/templates/scoring/rubric.html`, giữ nguyên từng ký tự sau khi giải mã HTML của nội dung chữ. Bao gồm toàn bộ sáu quy tắc bắt buộc.

| R | Tiêu chí | Mức / vị trí | Căn cứ |
|---|---|---|---|
| R1 | B1 | 4; 3 | Đã xác nhận 24/10/2026 |
| R2 | B1 | N/A | Đã xác nhận 24/10/2026 |
| R3 | B3; B2 | B3 Quy tắc chung; B2 mức 4 | Đã xác nhận 24/10/2026 |
| R4 | B3 | 3; 2 | Đã xác nhận 24/10/2026 |
| R5 | B2 | 2; 1 | Đã xác nhận 24/10/2026 |
| R6 | Toàn barem | Quy tắc chung toàn barem | Đã xác nhận 24/10/2026 |
| R7 | B2 | 2 | Đã xác nhận 24/10/2026 |
| R8 | B3 | 4 | Đã xác nhận 24/10/2026 |
| R9 | B3; B1 | B3 mức 2 và 4; B1 Quy tắc chung | Đã xác nhận 24/10/2026 |
| R10 | B1 | 1; 2; Quy tắc chung | Đã xác nhận 24/10/2026 |
| Quy tắc bắt buộc (1)–(6) | Toàn barem | Khối đầu cột thang đo, ngoài các tiêu chí thu gọn; sticky khi cuộn cột desktop | Đã xác nhận 24/10/2026 |

## Ảnh giao diện

Dữ liệu minh họa được render qua `scoring/score.html`, không phải bài CAL-A thật và không thay đổi các tập đánh giá.

Python, có cảnh báo thụt lề trộn:

![Python](docs/g2a/python.png)

C++:

![C++](docs/g2a/cpp.png)

Chế độ hiện khoảng trắng:

![Khoảng trắng](docs/g2a/whitespace.png)

Bố cục 390px (ảnh toàn trang, thu gọn B1–B3 để đối chiếu vị trí hai phần):

![Bố cục hẹp](docs/g2a/narrow.png)

## Kiểm thử

`python -m pytest -q --tb=short` trên PostgreSQL test riêng, Python 3.14 cục bộ: **383 passed, 0 failed**, 79.97 giây. Toàn bộ 24 file test cũ giữ nguyên; thêm 2 file regression. Test kappa baseline được chạy lại sau khi chuẩn hóa CSV LF: **1 passed**.

- `ruff check .`: pass; `git diff --check`: pass.
- Chromium: Python/C++ textContent khớp nguồn, có lớp Pygments; bật/tắt trả lại đúng DOM và chuỗi; cột barem cuộn độc lập, quy tắc bắt buộc vẫn thấy; phím mũi tên radio và đóng/mở tiêu chí hoạt động. 390px: barem trên code, không tràn ngang trang, nút quay về thang đo hoạt động.
- Fixture kappa so với module trước G2a tại `ad069e6`: toàn bộ JSON khớp (chỉ bỏ tiền tố đường dẫn đầu vào). Linear kappa: B1 = 1.0, B2 = 0.6571428571428571, B3 = 1.0; gồm cả bootstrap, ma trận, quyết định và hash đầu vào. Không sửa `pipelines/calibration/kappa.py`.
- DB phát triển cục bộ không có EvalSet hay CalibrationRecord; không có cặp dữ liệu chấm thật để chạy kappa trước/sau. Chưa xác minh trên dữ liệu thật. Bộ fixture hiện có và bộ regression tổng hợp đã được dùng để kiểm tra.
- GET không ghi dữ liệu. Khi lưu bản chưa nộp, nội dung CalibrationRecord, định danh, điểm, bằng chứng, weightedTotal và rubricConfigId giữ nguyên; `QualityScore.scoredAt` vẫn được cập nhật theo hành vi lưu hiện có. Bản đã nộp vẫn tạo correction theo luồng cũ, được test cũ kiểm tra.

## Không làm

- Không đổi model CalibrationRecord, EvalSet, EvalSetMember; không thêm migration.
- Không đổi cấu trúc payload lưu, phiên bản lưu điểm `v1.1`, logic chấm hoặc tính kappa; `v1.1-merged` chỉ là nhãn hiển thị.
- Không đổi nội dung GOLD, CAL-0, CAL-A, CAL-B; không sửa test cũ.
- Không sửa `pipelines/`, `scripts/`, `migrations/`; không refactor ngoài màn chấm (để G2b).
- Không triển khai dark mode mới; màn hiện có chỉ dùng nền sáng.

## Điều kiện MERGE

- [x] Ánh xạ hiển thị được xác nhận trong yêu cầu ngày 24/10/2026.
- [x] Toàn văn mức, R và quy tắc bắt buộc khớp nguồn; vị trí R được test chính xác.
- [x] Các kiểm tra tự động nêu trên qua.
- [ ] Người chấm thứ hai mở ít nhất 3 bài CAL-A thật và xác nhận thụt lề khớp “Xem bản gốc”.
- [ ] Hoàn tất kiểm tra dữ liệu thật / CI và review trước khi merge.

PR để draft trong khi còn bước xác nhận thực tế của người chấm thứ hai.
