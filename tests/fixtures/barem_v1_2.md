# Barem v1.2

Phiên bản: v1.2 (28/10/2026). Bằng v1.1-merged, thêm hai câu làm rõ ranh giới B2/B3 về đặt tên (phương án A, chốt 27/10/2026). Không đổi mô tả mức, trọng số hay quy tắc khác.

Mức: 4 Vượt mức cần thiết · 3 Đạt — mốc chuẩn · 2 Chưa đạt, vấn đề cục bộ · 1 Có vấn đề mang tính hệ thống.

## Quy tắc chung (mọi tiêu chí)

1. Mức 1 hoặc 2 phải ghi số dòng bằng chứng.
2. Bài không biên dịch được vẫn chấm B1–B3.
3. Không để đúng/sai hay hiệu năng ảnh hưởng điểm.
4. Chấm theo ngôn ngữ và phiên bản thực tế của bài. Không trừ điểm vì người chấm không quen cú pháp.
5. N/A khác "không chắc". N/A chỉ dùng cho B1; để N/A ở B2, B3 là lỗi chấm.

## B1 Cấu trúc & phân rã

| Mức | Mô tả |
| --- | --- |
| 4 | Phân rã theo ranh giới logic rõ ràng, phù hợp quy mô bài; tái sử dụng khi có lợi. |
| 3 | Tách đơn vị hợp lý, mỗi đơn vị một việc; không trùng lặp đáng kể. |
| 2 | Tách chưa nhất quán, hoặc trùng lặp cục bộ vài dòng. Code trùng lặp gộp được hợp lý và lặp nguyên dạng 2 lần → mức 2. |
| 1 | Trùng lặp cả khối, hoặc gộp nhiều trách nhiệm không có ranh giới. Code trùng lặp gộp được hợp lý và lặp nguyên dạng ≥ 3 lần → mức 1. |
| N/A | Chỉ khi đồng thời bài dưới \~15 dòng và không có ranh giới nào đáng tách. Bài ngắn nhưng có đoạn trùng lặp thực sự gộp được hợp lý thì vẫn cho điểm. |

Cách xét B1:

- Đánh giá theo quy mô và ranh giới logic thực tế; không mặc định phạt việc không tách hàm.
- Một khối logic trong `main` có thể tính là một đơn vị nếu ranh giới trách nhiệm của khối rõ ràng. Chỉ xuống dòng không tự chứng minh là đã phân rã.
- Với code trùng lặp, xét điều kiện N/A trước. Nếu khó gộp hợp lý trong chính ngôn ngữ đó thì tối đa mức 2, ghi lý do.
- Dòng trống không dùng làm căn cứ chấm B1.

## B2 Đặt tên & độ rõ

Luôn phải cho điểm.

| Mức | Mô tả |
| --- | --- |
| 4 | Tên phản ánh đúng vai trò; đọc hiểu không cần chú thích, nghĩa là vai trò của khối và thao tác đã rõ từ mã nguồn, tên và ngữ cảnh đề. |
| 3 | Tên đọc ra được vai trò; biểu thức hiểu trong một lần đọc. |
| 2 | Có tên chung chung (`temp`, `data`) ở chỗ quan trọng. |
| 1 | Phần lớn tên không mang thông tin, hoặc gây hiểu nhầm. |

Cách xét B2:

- B2 chỉ xét ý nghĩa của tên: tên có cho biết vai trò không. Kiểu chữ của tên (camelCase, snake_case…) xét ở B3.
- `i`, `j`, `k` được chấp nhận cho biến đếm có phạm vi ngắn.
- Tên lấy đúng từ đề bài và vai trò rõ ràng thì không tính là tên chung chung.

## B3 Trình bày & tài liệu

Luôn phải cho điểm.

| Mức | Mô tả |
| --- | --- |
| 4 | Nhất quán quy ước ngôn ngữ ở mọi chỗ: đặt tên, thụt lề, khoảng trắng; chú thích đúng chỗ, không thừa. Thiếu dòng trống nhẹ thì không đạt mức 4. |
| 3 | Đúng quy ước cơ bản; không magic number ở chỗ quan trọng. |
| 2 | Quy ước không nhất quán trong cùng tệp; nhiều magic number. Thụt lề sai làm khó theo dõi khối, hoặc thiếu dòng trống đến mức khó nhận ra các khối → mức 2. |
| 1 | Không theo quy ước nào; còn code chết hoặc bị chú thích lại. |

Cách xét B3:

- "Quy ước đặt tên" ở B3 là kiểu chữ và cách nối từ của tên theo quy ước của ngôn ngữ. Không xét tên có mang thông tin hay không; việc đó thuộc B2.
- Thiếu chú thích không phải căn cứ để hạ xuống mức 1–2. Thiếu chú thích không loại mức 4, nhưng cũng không đủ để lên mức 4.
- Hằng số hoặc tên lệnh lấy từ đề, có vai trò rõ, không bị phạt là magic number.

---

## Thay đổi so với v1.1-merged

| Vị trí | Thay đổi |
| --- | --- |
| Cách xét B2, ý 1 | Thêm câu: B2 chỉ xét ý nghĩa của tên; kiểu chữ xét ở B3 |
| Cách xét B3, ý 1 | Thêm câu: "quy ước đặt tên" ở B3 là kiểu chữ và cách nối từ |

Lý do: CAL-A (lần đo 1) cho thấy hai người chấm xét quy ước đặt tên ở hai tiêu chí khác nhau. Câu B3 mức 4 đã ghi "đặt tên" trong quy ước ngôn ngữ, nên giữ quy ước đặt tên ở B3 và làm rõ ranh giới với B2.
