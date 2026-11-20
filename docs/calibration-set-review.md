# Duyệt bộ hiệu chỉnh

Migration tạo bảng đề xuất và role `CALIBRATION`. Sau khi triển khai schema,
người vận hành nạp manifest nội bộ vào DB bằng lệnh:

```sh
flask scoring load-calibration-proposal /private/pending-proposal.json
```

Manifest có các trường `id`, `target_set_id`, `gold_set_id`, `seed`,
`rubric_id` (v1.5), `require_template_agreement` (true), `filters` và
`items`. Trường `filters` gồm `excluded_set_prefix` (CAL-), `languages`
(CPP, JAVA, PYTHON) và `doubled_lf` (unaffected). Mỗi phần tử `items` có
`submission_id` và `reason`. Giữ manifest có mã bài thật ngoài repository.

Lệnh in đường dẫn duyệt. Nạp lại cùng manifest giữ nguyên tiến độ duyệt.
Danh sách thay thế tối đa ba bài cùng ô và được xếp theo seed. Nếu chỉ còn
một hoặc hai bài, trang hiện số ứng viên còn lại. Đổi bài yêu cầu duyệt lại
vị trí đó. Các bài đã chọn được kiểm lại với quần thể khi tạo bộ.

Tạo bộ là một giao dịch ghi bộ, thành viên, cấu hình chấm, manifest và trạng
thái khóa. Role hiệu chỉnh dùng phase SMOKE không có số đo và bị chặn xuất
CSV đồng thuận. Barem v1.5 phải được seed trước khi tạo bộ.

Trước merge, kiểm production chỉ đọc để xác nhận CAL-D-v1 có 0 bản ghi chấm
và chưa có bộ hiệu chỉnh. Không đăng mã bài hoặc số liệu production lên PR.
