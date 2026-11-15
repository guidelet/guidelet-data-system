# Màn chấm gọn v1.4

Màn v1.4 dùng bố cục hai cột theo bản thử `ban-thu-man-cham-gon.html` do người
dùng cung cấp. Màn v1.1–v1.3 tiếp tục dùng template, CSS và các trình nhập cũ.
Không đổi barem, checklist schema 4, dữ liệu mặt nạ hoặc validator tính mức của
server. Không có migration hay seed trong PR này.

Thanh trên gom tập/lượt, bài, ngôn ngữ/đề, barem và điều hướng vào một dòng.
Hai cột cuộn riêng; code mặc định 58%, có thanh kéo và mũi tên để chỉnh 35–75%.
Tỷ lệ lưu bằng localStorage với try/catch. Ký hiệu đề chuyển vào tab Đề.

Số dòng ghim khi cuộn ngang. Gộp dòng trống (G) chỉ đổi hiển thị, tắt mặc định.
Bằng chứng hiện vạch màu và nhãn dễ đọc, mặc định theo tiêu chí đang mở; nút
Xem bằng chứng mọi tiêu chí bật các nhãn còn lại. Gợi ý gom thành chip ở đầu
tiêu chí, bấm lặp để nhảy từng dòng, không tự gắn bằng chứng.

Ô tick chỉ chọn/bỏ điều kiện. Nút Gắn dòng vào đây chọn đích riêng; đích đang
nhận dòng có chữ Đang gắn dòng trên nền đậm. Bỏ tick có bằng chứng/trường phụ,
hoặc chọn điều kiện sạch/Không điều kiện nào khớp gây mất dữ liệu, đều cần xác
nhận trên trang. Hủy giữ nguyên. Điều kiện lỗi thu các mức sạch vào Hiện lại.
Cảnh báo M2/M4 và M5/M10 chỉ nhắc kiểm lại, không đổi tick hay mức.

## Template và giải thích

Dải ứng viên, dải đã loại và dải Đã giữ để chấm nằm ngay tại khoảng nguồn.
Đã giữ để chấm có Xem lại, không biến mất. Đã xác nhận có Mở xem/Hủy xác nhận.
Khoanh tay có thanh vàng, Hủy và Esc; số dòng không gắn bằng chứng trong chế độ
này. Khoảng trùng bằng chứng bị chặn, không tự xóa.

Giải thích tính từ code thật qua tokenizer/declaration helpers hiện có:

- Dòng dấu hiệu luồng/buffer, đọc byte/ký tự, bỏ khoảng trắng/ghép số; có vạch lề.
- Lớp/hàm khai báo trong vùng và nơi gọi ngoài vùng. Không đếm chuỗi, chú thích,
  chữ ký abstract/interface hay prototype hàm như lời gọi. Các overload cùng
  tên gom chung nhưng vẫn liệt kê mọi dòng khai báo.
- Biến/mảng khai báo ngoài vùng có được dùng trong vùng hay không. Phạm vi khối
  và tham số giúp tránh nhầm tên bị che trong một method với biến dùng ở method
  khác. Trường hợp không đọc được có nhắc kiểm thủ công.
- Phép thử I/O cố định theo đặc tả, không phải kết luận của công cụ.

Endpoint giải thích chỉ đọc; không tham gia quyết định detector, mặt nạ, mức hay
validate bản ghi. Mọi thay đổi vùng đều lấy lại gợi ý và dựng mới toàn bộ dấu
thụt lề/số đếm, gồm khi hủy hoặc giữ để chấm. Phân tích trên nguồn gốc.

## Bàn phím

| Phím | Thao tác |
|---|---|
| Tab/Shift+Tab | Điều hướng ô như trình duyệt |
| ←/→ khi ở thanh B1/B2/B3 | Đổi tiêu chí qua cùng một sự kiện cập nhật panel, đích và nhãn bằng chứng |
| ↑/↓ trong số dòng | Di chuyển; cột số dòng có một điểm vào Tab |
| Enter/Space trong số dòng | Gắn/gỡ dòng cho đích được chọn rõ ràng |
| Shift+Enter | Thêm khoảng từ dòng neo |
| F6 | Chuyển giữa số dòng và cột chấm |
| Alt+←/→ | Đổi bài; mũi tên thường trong code không đổi bài |
| D / W / I / G | Code–Đề / khoảng trắng / dấu thụt lề / gộp dòng trống |
| Esc | Thoát khoanh template hoặc đóng trợ giúp |
| Ctrl+S / Ctrl+Enter | Lưu / Lưu và tiếp |

## Nghiệm thu

Tám tình huống review 15–22 được chạy trên đúng base `210daabd`: cả tám tái hiện
lỗi. Cùng kịch bản trên bản sửa đạt cả tám, cùng bảy tình huống bổ sung. Xem
[kết quả trước/sau](review/scoring-compact-ui/regressions.json).

Kiểm tra Linux: **855 passed, 5 skipped** (các browser test cần runtime riêng).
Kiểm tra Chromium 1366×768, giải thích/endpoint và luồng v1.4: **6 passed**.
Ruff, cú pháp JS và diff whitespace đạt. Bộ 18 neo lịch sử và neo M4 bổ sung
tiếp tục đạt; bản ghi v1.3 vẫn mở/sửa/xuất đúng phiên bản.

Ảnh dùng hai code/đề công khai thật trong DB dev, với learner/tài khoản thử;
không sao chép điểm hay bản ghi chấm production. Java
`codeforces:102086036` (1461F), C++ `codeforces:5508236` (375B). Bài Java dài
có FastReader 481–663 được người chấm khoanh tay vì detector bảo thủ hiện có
không đề xuất vùng đó. Detector không bị nới để tạo ảnh. Hash code hiển thị
khớp nguồn công khai ban đầu; không có thay đổi code.

| Bản thử do người dùng cung cấp | Bản triển khai với code thật |
|---|---|
| ![Bản thử](review/scoring-compact-ui/prototype-why-1366.png) | ![Giải thích từ code thật](review/scoring-compact-ui/java-why-1366.png) |

[Ảnh đặt cạnh nhau ở kích thước đầy đủ](review/scoring-compact-ui/comparison-1366.png).

| Java trước xác nhận | Java sau xác nhận |
|---|---|
| ![Java trước](review/scoring-compact-ui/java-before-1366.png) | ![Java sau](review/scoring-compact-ui/java-after-1366.png) |

[Phần cuối khung giải thích và phép thử](review/scoring-compact-ui/java-why-bottom-1366.png) ·
[C++ M2/M4, số chỗ và cảnh báo trung lập](review/scoring-compact-ui/cpp-dead-1366.png).

Các tick/bằng chứng trên ảnh là thao tác nghiệm thu mô phỏng trong DB dev,
không phải kết quả chấm production. File nguồn dev, log và bản thử đầy đủ giữ
ở `_review/scoring-compact-ui/` (gitignore). Không đăng số liệu production.

Chạy lại test bằng `python -m pytest -q`. Để chạy browser, đặt
`SCORING_BROWSER_NODE`, `SCORING_BROWSER_PLAYWRIGHT`,
`SCORING_BROWSER_EXECUTABLE`; test ảnh bài thật còn cần `SCORING_PUBLIC_CASES`
trỏ tới dữ liệu công khai dev và file bản thử trong `_review/scoring-compact-ui/`.

Trước merge phải kiểm production READ ONLY rằng chưa có bản ghi dùng v1.4.
Không tự merge hoặc ghi production trong PR này; kết quả kiểm production giữ
nội bộ, không đưa lên GitHub.
