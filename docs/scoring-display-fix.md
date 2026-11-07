# Scoring display fix

Barem v1.3 dùng nguyên văn bản trình bày 07/11/2026 đã được duyệt trong
`docs/barem/barem_v1.3.md`. Sinh JSON bằng `python -m app.scoring.rubric_source`.
Mỗi mức có `when`/`not_when` là danh sách, phần dẫn điều kiện và bằng chứng.
Test đối chiếu tất cả tham số với snapshot trước bản trình bày; ngưỡng và mức
không đổi. Dữ liệu v1.1/v1.2 vẫn được giữ để hiển thị đúng bản ghi cũ.

Trước khi cập nhật v1.3, phải kiểm chỉ đọc rằng chưa có quality_score,
criterion_score hay calibration_record dùng v1.3. Kiểm lại điều kiện này trước
merge/deploy nếu đã có người bắt đầu chấm. Log kiểm tra thực tế, raw và thống kê
nguồn nằm ở báo cáo local, không đăng lên GitHub.

## Hiển thị và an toàn

- Markdown dùng Mistune, sau đó sanitize bằng nh3 theo allowlist. Phạm vi chia
  Chấm ở / Không chấm ở / Lưu ý; mỗi điều kiện mức là một mục danh sách đầy đủ.
  Không dùng line clamp/ellipsis. Trang barem tham khảo dùng cùng các partial.
- Đề Codeforces được render Markdown, giữ khối code ví dụ nhiều dòng. Không
  suy đoán hay phục hồi số mũ đã mất trong dữ liệu. Có cảnh báo cố định về nguồn
  open-r1 theo yêu cầu. CodeNet giữ HTML đã sanitize.
- LaTeX `$...$`, `$$...$$`, `$$$...$$$`, `\(...\)`, `\[...\]` được giữ qua bước
  Markdown rồi render bằng KaTeX tự host. Entity HTML trong toán được decode
  một lần rồi escape lại để tránh hiển thị `&lt;` thành công thức lỗi.
- Iframe lấy tài liệu qua endpoint statement chỉ đọc, dùng `sandbox="allow-scripts"`,
  không có `allow-same-origin`. CSP chỉ cho script/font/CSS tự host; HTML dữ liệu
  không được giữ script, event handler hay URL nguy hiểm. CORS `*` chỉ áp dụng
  cho font KaTeX công khai để tải được từ iframe origin bị sandbox.
- KaTeX vendored cùng license và provenance/hash, không gọi CDN. Cấu hình
  `trust=false`, `throwOnError=false` và giới hạn mở rộng. Tham khảo
  [auto-render chính thức](https://katex.org/docs/autorender),
  [tùy chọn KaTeX](https://katex.org/docs/options),
  [Mistune](https://mistune.lepture.com/en/latest/api.html),
  [nh3](https://nh3.readthedocs.io/en/stable/).

## Tập lưu trữ và vòng/lượt

`CAL-0-v1`, `GOLD-v1` chuyển xuống mục Đã lưu trữ bằng chính sách hiển thị,
không sửa dữ liệu DB. Service chặn lưu, tạo bản sửa và nộp tập; trang chỉ đọc.
Xuất CSV và xem nội dung cũ vẫn dùng cơ chế hiện có.

CAL-0-v2 đọc `practiceRound` trong manifest, không dùng cột round của member.
CAL-C/CAL-D đọc cột round qua hàm repository đã có ở PR 2. Danh sách cho lọc
`?round=1`/`?round=2`, ghi rõ vòng/lượt từng bài. Chỉ shuffle bên trong một lượt,
tái lập theo seed/người chấm. Điều hướng và Lưu & tiếp giữ nguyên lượt, không tự
nhảy sang lượt khác; cuối lượt quay về danh sách đã lọc. Tiến độ trên trang bài
tính riêng trong lượt. Nộp tập vẫn yêu cầu đủ toàn bộ thành viên của tập.

## Đối chiếu ký hiệu sau deploy được duyệt

Nguồn đối chiếu được duyệt là **bản sao** tại
`/srv/guidelet/manifests/calib_20261013/statements`; không gọi đây là raw gốc.
Checker chuẩn hóa tiền tố `codenet-` ở cả problem_id và stem tên file/thư mục,
chấp nhận tên khớp chính xác, không khớp tên gần giống. Đuôi được giữ:
`.html`, `.htm`, `.txt`, `.md`.

Sau khi PR được duyệt merge và đã deploy đúng commit, chạy trong tmux:

```sh
tmux new-session -s rubric-symbol-check-fixed
set -o pipefail
flask rubric check-symbols \
  --statements-dir /srv/guidelet/manifests/calib_20261013/statements \
  2>&1 | tee check-rubric-symbols-fixed.log
```

Mỗi dòng `SYMBOL_CHECK` có `source_directory`, danh sách file, SHA256 của đúng
byte đã đọc và đoạn đề cho từng ký hiệu. Lệnh chỉ đọc và không tự thay verified.
Gửi log để người dùng review; không chạy `verify-symbols`. PR này chưa được
merge/deploy nên log đối chiếu bản sửa trên production chưa có bằng chứng.

Ảnh nghiệm thu và log browser nằm local `_review/scoring-display-fix/`, dùng
database tổng hợp riêng. Không đính kèm ảnh/số liệu production vào PR.
