# Barem v1.2 — ánh xạ Cách xét vào mức

### B1
| Đích | Thêm vào cuối mô tả |
|---|---|
| Phạm vi B1 (luôn hiện) | "Đánh giá theo quy mô và ranh giới logic thực tế; không mặc định phạt việc không tách hàm. Dòng trống không dùng làm căn cứ chấm B1." |
| Mức 3 | "Một khối logic trong `main` có thể tính là một đơn vị nếu ranh giới trách nhiệm của khối rõ ràng. Chỉ xuống dòng không tự chứng minh là đã phân rã." |
| Mức 2 | "Với code trùng lặp: xét điều kiện N/A trước; nếu khó gộp hợp lý trong chính ngôn ngữ đó thì tối đa mức 2, ghi lý do." |
| Mức 1 | "Không áp dụng nếu đoạn trùng lặp khó gộp hợp lý trong chính ngôn ngữ đó (tối đa mức 2, ghi lý do)." |

### B2
| Đích | Thêm vào cuối mô tả |
|---|---|
| Phạm vi B2 (luôn hiện) | "B2 chỉ xét ý nghĩa của tên: tên có cho biết vai trò không. Kiểu chữ của tên (camelCase, snake_case…) xét ở B3." |
| Mức 2 | "Không tính là tên chung chung: `i`, `j`, `k` cho biến đếm có phạm vi ngắn; tên lấy đúng từ đề bài và vai trò rõ ràng." |
| Mức 1 | Như mức 2 (cùng câu). |

### B3
| Đích | Thêm vào cuối mô tả |
|---|---|
| Phạm vi B3 (luôn hiện) | "\"Quy ước đặt tên\" ở B3 là kiểu chữ và cách nối từ của tên theo quy ước của ngôn ngữ. Không xét tên có mang thông tin hay không; việc đó thuộc B2." |
| Mức 4 | "Thiếu chú thích không loại mức 4, nhưng cũng không đủ để lên mức 4." |
| Mức 3 | "Hằng số hoặc tên lệnh lấy từ đề, có vai trò rõ, không bị phạt là magic number." |
| Mức 2 | "Thiếu chú thích không phải căn cứ để hạ xuống mức 2. Hằng số hoặc tên lệnh lấy từ đề, có vai trò rõ, không tính là magic number." |
| Mức 1 | "Thiếu chú thích không phải căn cứ để hạ xuống mức 1." |
