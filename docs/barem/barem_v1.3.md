# PHỤ LỤC A — Barem v1.3

# Barem v1.3 (D1–D8 đã chốt 06/11/2026; bảng ký hiệu đề chờ đối chiếu)

Soạn 06/11/2026 từ v1.2, kết quả CAL-A (v1.1) và CAL-B (v1.2), và phân tích 60 bài lệch. Mọi quy tắc nằm **trong từng tiêu chí, tại từng mức**. Không có danh sách quy tắc chung bên ngoài; quy tắc dùng cho nhiều tiêu chí được nhắc lại ở mỗi tiêu chí.

**Không đổi:** 4 tiêu chí; 4 mức (4 Vượt mức cần thiết · 3 Đạt — mốc chuẩn · 2 Chưa đạt, vấn đề cục bộ · 1 Có vấn đề mang tính hệ thống); trọng số B1 1,5 · B2 1 · B3 0,5 · B4 1; B4 = `NO_TEST_DATA`; B2 xét ý nghĩa của tên, B3 xét kiểu chữ của tên (v1.2).

**Cách chấm mỗi tiêu chí (giống nhau cho B1, B2, B3):** đọc Phạm vi → trả lời các câu hỏi theo thứ tự → đọc bảng mức **từ mức 3** → hạ khi có bằng chứng, nâng lên 4 khi đủ mọi điều kiện mức 4 → nếu khớp nhiều mức, chọn **mức thấp nhất** khớp.

---

## B1. Cấu trúc & phân rã

### Phạm vi

| Chấm ở B1 | Không chấm ở B1 (chuyển sang) |
|---|---|
| Code lặp lại, kể cả lặp giữa các hàm | Dòng trống, "dính chùm", khoảng trắng, thụt lề (→ B3) |
| Khối gộp nhiều trách nhiệm | Tên (→ B2) |
| Cách tách đơn vị: hàm, hoặc khối logic trong `main` có ranh giới rõ | Đúng/sai, hiệu năng, độ phức tạp (không chấm) |

- Bài không biên dịch được vẫn chấm; bỏ qua lỗi cú pháp (kể cả tên không hợp lệ).
- Chấm theo ngôn ngữ và phiên bản thực tế của bài (gồm Python 2); không trừ điểm vì người chấm không quen cú pháp.

### Định nghĩa

| Thuật ngữ | Nghĩa |
|---|---|
| **Dòng code** | Dòng có lệnh. **Không đếm:** dòng trống; dòng chỉ có `{`, `}`, `)`, `end`; `#include`/`import`/`using`/`package`; dòng chỉ có chú thích; **khối template thi đấu** đặt sẵn đầu tệp (macro, `typedef`/`using` rút gọn kiểu, hàm tiện ích đặt sẵn, dòng fast IO) |
| **Đoạn lặp** | Hai hay nhiều đoạn code **giống nhau về cấu trúc**, chỉ khác hằng số, ký tự, chỉ số hoặc tên biến. Đoạn lặp phải có **≥ 2 dòng code**, hoặc chứa một rẽ nhánh hay vòng lặp. Ba lệnh đọc input riêng lẻ (`cin >> a; cin >> b; cin >> c;`) **không** là đoạn lặp |
| **Số lần lặp** | Đếm số bản của cùng một khuôn. Ví dụ: 4 vòng lặp giống nhau cho 4 chất bài S/H/C/D = **4 lần** |
| **Gộp hợp lý** | Gộp được thành một vòng lặp, một bảng tra, hoặc một hàm có tham số, mà code sau khi gộp không dài hơn và không khó đọc hơn. Hoán đổi số nguyên trong Java (phải chuyển sang mảng) là **khó gộp hợp lý** |
| **Đơn vị** | Một hàm tự viết, hoặc một khối liên tục trong `main` làm một việc nhận ra được bằng đọc lướt (đọc input / xử lý / in) |
| **Gộp nhiều trách nhiệm** | Một khối mà đọc, xử lý, in **đan xen nhau từng dòng**, không tách được thành các khối liên tục bằng đọc lướt |

### Câu hỏi — trả lời theo thứ tự

| # | Câu hỏi | Trả lời |
|---|---|---|
| Q1 | Số dòng code? | Màn chấm tự đếm theo định nghĩa trên |
| Q2 | Có đoạn lặp (theo định nghĩa) không? Bao nhiêu lần? Ghi dòng từng bản | Không / 2 lần / ≥ 3 lần |
| Q3 | Nếu Q2 có: gộp hợp lý được trong ngôn ngữ này không? | Có / Không (ghi lý do) |
| Q4 | Có khối "gộp nhiều trách nhiệm" (theo định nghĩa) không? | Có / Không |
| Q5 | Có bao nhiêu đơn vị tự viết? Có đơn vị nào được dùng lại (gọi ≥ 2 lần) hoặc nhận tham số không? | Số đơn vị; Có / Không |
| Q6 | **Phép thử dòng trống:** nếu thêm dòng trống giữa các khối, đánh giá của bạn có đổi không? | Nếu đổi → vấn đề thuộc B3, **không hạ B1** |

### Mức

| Mức | Chấm mức này khi | Không chấm mức này khi | Bằng chứng |
|---|---|---|---|
| **N/A** | Q1 ≤ 15 **và** Q2 = Không. Ghi `NOT_APPLICABLE_BY_RUBRIC`, để trống ô mức | Q1 ≤ 15 nhưng có đoạn lặp → chấm điểm. N/A **không** có nghĩa "không chắc" | Không cần |
| **4** | Đủ cả: (a) Q5 ≥ 2 đơn vị tự viết; (b) có ít nhất 1 đơn vị dùng lại hoặc nhận tham số; (c) Q2 = Không, Q4 = Không | Bài chỉ có `main` hoặc một hàm. "Không có lỗi" chưa đủ — đó là mức 3 | Không cần |
| **3** | **Mốc mặc định.** Q2 = Không, Q4 = Không; các đơn vị mỗi đơn vị một việc | **Không** hạ khỏi mức 3 chỉ vì: không tách hàm ở bài không có gì đáng tách; thiếu dòng trống, "dính chùm" (Q6); code dài | Không cần |
| **2** | Có **một** trong: (a) Q2 = 2 lần và Q3 = Có; (b) Q2 = 2 hoặc ≥ 3 lần nhưng Q3 = Không (**tối đa mức 2**, ghi lý do); (c) tách đơn vị chưa nhất quán — chỉ ra được chỗ | Lý do chỉ là dòng trống, khoảng trắng | **Bắt buộc**: dòng của từng bản lặp, hoặc chỗ tách chưa nhất quán |
| **1** | Có **một** trong: (a) Q2 = ≥ 3 lần và Q3 = Có; (b) Q4 = Có | Như mức 2 | **Bắt buộc** |

**Ví dụ neo** (hai người thống nhất ở vòng tập; tên bài là `sourceSubmissionId`):

| Ví dụ | Bài | Điểm neo cần thống nhất |
|---|---|---|
| Lặp 4 lần theo chất bài, gộp được bằng mảng → mức 1 | s394841154, s521878602 (CAL-A) | Trước đây lệch 2/1 vì "cùng khuôn khác ký tự" |
| Lặp giữa hai hàm find/insert | s097003483, s851709614 (CAL-B) | Đếm 2 lần → mức 2 |
| Ba khối hoán đổi trong Java, khó gộp → tối đa mức 2 | s571323675 (CAL-0) | Áp Q3 |
| Ba lệnh đọc riêng lẻ không phải đoạn lặp | s159244497, s412320163 (CAL-A) | Không hạ |
| Hạ sai vì "dính chùm" | s699155531 (CAL-B), s970580468 (CAL-A) | Q6 → B3 |
| N/A | s735640040 (CAL-0) | — |

---

## B2. Đặt tên & độ rõ

### Phạm vi

| Chấm ở B2 | Không chấm ở B2 (chuyển sang) |
|---|---|
| Tên có cho biết vai trò không | Kiểu chữ của tên: camelCase, snake_case, PascalCase (→ B3) |
| Tên có gây hiểu nhầm không | Cấu trúc, trùng lặp (→ B1) |
| Biểu thức có hiểu trong một lần đọc không | Đúng/sai, hiệu năng (không chấm) |

- **Luôn phải cho điểm.** N/A ở B2 là lỗi chấm.
- Bài không biên dịch được vẫn chấm; bỏ qua lỗi cú pháp.
- **Bắt buộc mở đề** trước khi trừ điểm tên ngắn: tên trùng ký hiệu của đề thì không bị trừ.
- Chữ trong chú thích bị lỗi mã hóa ("?" liên tiếp) → bỏ qua, ghi `questionsAsked`.

### Định nghĩa

| Thuật ngữ | Nghĩa |
|---|---|
| **Tên ở chỗ quan trọng** | Tên của: dữ liệu đầu vào chính, kết quả, cấu trúc lưu trữ (mảng, danh sách, bảng băm), hàm tự viết, hằng tự định nghĩa, biến điều khiển luồng (cờ, biến dừng) |
| **Biến đếm** | Biến chỉ dùng làm chỉ số hoặc đếm vòng lặp trong phạm vi vòng lặp đó. `i`, `j`, `k` **kể cả lồng nhau** là hợp lệ. Biến tên `j` nhưng giữ giá trị input hoặc quyết định dừng thì **không** phải biến đếm |
| **Lấy từ đề** | Tên trùng ký hiệu đề dùng (`n`, `q`, `R`, `S`, `T`, `x`, `a`, `b`…) và dùng đúng vai trò đề nêu. Mở đề để kiểm — xem bảng tra ở cuối |
| **Không mang thông tin** | Người đọc **không đoán được vai trò** từ tên và ngữ cảnh, gồm: một chữ cái không phải biến đếm và không lấy từ đề; viết tắt không đoán được (`fc`, `sc`, `ddd`, `my`); tên chỉ nói kiểu dữ liệu (`arr`, `list`, `str`, `data`, `temp`, `tmp`, `L`); tên phiên âm hay ngôn ngữ khác mà không đoán được nghĩa |
| **Gây hiểu nhầm** | (a) Trùng tên hàm, lớp, kiểu hoặc gần trùng từ khóa có sẵn của ngôn ngữ (`max`, `min`, `list`, `str`, `sum` trong Python; `getchar` tự viết trong C; biến tên `Math`, `Enum` trong Java); (b) viết tắt trùng một nghĩa phổ biến khác (`ip` cho "là số nguyên tố"); (c) tên nói vai trò khác hẳn vai trò thật (`_temp` giữ toàn bộ dữ liệu chính) |
| **Biểu thức khó đọc** | Một dòng có ≥ 3 phép toán lồng nhau mà không đặt biến trung gian, hoặc dùng mẹo bit/toán mà không có tên hay chú thích giải thích |

### Câu hỏi — trả lời theo thứ tự

| # | Câu hỏi | Trả lời |
|---|---|---|
| Q1 | Liệt kê tên ở chỗ quan trọng | Màn chấm gợi ý danh sách tên trích từ code; bỏ chọn tên không quan trọng |
| Q2 | Gắn nhãn từng tên: *biến đếm* / *lấy từ đề* / *rõ vai trò* / *không mang thông tin* / *gây hiểu nhầm* | Theo định nghĩa |
| Q3 | Có biểu thức khó đọc không? Ghi dòng | Có / Không |

### Mức

Gọi **N** = số tên ở Q1; **K** = số tên nhãn *không mang thông tin*; **H** = số tên nhãn *gây hiểu nhầm*.

| Mức | Chấm mức này khi | Không chấm mức này khi | Bằng chứng |
|---|---|---|---|
| **4** | Đủ cả: K = 0, H = 0, Q3 = Không, **và** có ít nhất 1 tên nói được ý nghĩa nghiệp vụ, không chỉ vai trò kỹ thuật (ví dụ `maxProfit`, `isPrime`, `missingCards`) | Mọi tên chỉ "hợp lệ" vì là biến đếm hoặc lấy từ đề → mức 3 | Không cần |
| **3** | **Mốc mặc định.** K = 0, H = 0, Q3 = Không | **Không** hạ khỏi mức 3 chỉ vì tên ngắn thuộc nhãn *biến đếm* hoặc *lấy từ đề* | Không cần |
| **2** | Có **một** trong: (a) 1 ≤ K ≤ N/2 và H = 0; (b) Q3 = Có | Lý do là kiểu chữ sai quy ước (→ B3) | **Bắt buộc**: dòng khai báo hoặc dùng các tên đó |
| **1** | Có **một** trong: (a) K > N/2; (b) H ≥ 1 | Như mức 2 | **Bắt buộc** |

**Ví dụ neo:**

| Ví dụ | Bài | Điểm neo cần thống nhất |
|---|---|---|
| Tên lấy từ đề, không trừ | s951224613 (`n`, `R` của p02258), s743229286 (`n`, `x` của p02412) | Trước đây Hậu trừ |
| `i`, `j`, `k` lồng nhau hợp lệ | s743229286 | — |
| Gây hiểu nhầm | s793802691 (`ip`), s097003483 (`getchar`), s678888298 (`Enum`) | → mức 1 |
| Một tên không mang thông tin trong vài tên | s070683275 (`a`), s737733022 (`t`) | → mức 2 |
| Phần lớn tên không mang thông tin | s622263223 (`b`, `s`, `r` — kiểm `r` với đề) | → mức 1 hoặc 2 tùy K/N |

---

## B3. Trình bày & tài liệu

### Phạm vi

| Chấm ở B3 | Không chấm ở B3 (chuyển sang) |
|---|---|
| Thụt lề, dòng trống, khoảng trắng, vị trí ngoặc | Ý nghĩa của tên (→ B2) |
| Kiểu chữ của tên theo quy ước ngôn ngữ | Code lặp (→ B1) |
| Magic number | Đúng/sai, hiệu năng (không chấm) |
| Code chết, code bị chú thích lại, chú thích | |

- **Luôn phải cho điểm.** N/A ở B3 là lỗi chấm.
- Bài không biên dịch được vẫn chấm; **lỗi cú pháp** (kể cả tên lớp không hợp lệ làm bài không biên dịch) **không** tính vào B3.
- Chấm theo ngôn ngữ và phiên bản thực tế (gồm Python 2); không trừ điểm vì người chấm không quen cú pháp.
- **"?" liên tiếp thay cho chữ không phải Latin** là lỗi mã hóa của dữ liệu → bỏ qua, ghi `questionsAsked`.

### Định nghĩa

| Thuật ngữ | Tính | Không tính |
|---|---|---|
| **Code chết** | Biến, hằng, `#define`, hàm khai báo mà không dùng; lệnh không bao giờ chạy tới (sau `return`, sau vòng lặp vô hạn không có `break`) | `#include`/`import` thừa; **khối template thi đấu** đặt sẵn đầu tệp (macro, `typedef`, hàm tiện ích, fast IO) dù không dùng hết |
| **Code bị chú thích lại** | Dòng code hợp lệ bị biến thành chú thích, kể cả `printf`/`print`/`System.out` debug | Chú thích bằng lời; chú thích TODO |
| **Một chỗ** | Một khối liên tục, hoặc một dòng rời | — |
| **Magic number** | Hằng số ảnh hưởng logic chính, không có tên, **không suy ra được từ đề** | Hằng hoặc tên lệnh lấy từ đề; giới hạn, kích thước mảng, giá trị chặn suy ra từ ràng buộc đề; 0, 1, 2 (chỉ số, bước nhảy, khởi tạo, số nguyên tố đầu tiên); 26 (số chữ cái), 128/256 (bảng mã ký tự), 10 (cơ số) |
| **Đọc sai cấp khối** | Lệnh trông như ngoài `if`/vòng lặp nhưng thực ra ở trong, hoặc ngược lại; dấu đóng khối lệch khiến không biết khối nào kết thúc | Thụt lệch nhưng vẫn nhìn ra đúng cấp khối |
| **Không thụt lề** | Mọi dòng thân khối lồng nhau nằm cùng cột với dòng mở khối | — |

### Quy ước kiểu chữ theo ngôn ngữ

| Ngôn ngữ | Biến, hàm/method | Lớp | Hằng | Ghi chú |
|---|---|---|---|---|
| Java | camelCase | PascalCase | UPPER_SNAKE | Biến hoặc method viết flatcase (`sortnum`) hay PascalCase (`Math`) là sai quy ước |
| Python | snake_case | PascalCase | UPPER_SNAKE | `if`/`for` một dòng hợp lệ; tên một từ chữ thường đều hợp lệ |
| C/C++ | **Không bắt buộc kiểu nào** | — | `#define` thường UPPER | **Chỉ xét nhất quán trong tệp.** Không bắt camelCase hay snake_case |

### Câu hỏi — đánh dấu mọi mục gặp phải, ghi dòng cho từng mục

| Mục | Nhóm |
|---|---|
| M1. Không thụt lề (theo định nghĩa) ở **hầu hết** khối lồng nhau | Hệ thống |
| M2. Code chết hoặc code bị chú thích lại ở **≥ 2 chỗ** | Hệ thống |
| M3. Thụt lề sai ở một số chỗ làm **đọc sai cấp khối** | Cục bộ |
| M4. Code chết hoặc code bị chú thích lại ở **1 chỗ** | Cục bộ |
| M5. **≥ 2** magic number khác nhau ở chỗ quan trọng | Cục bộ |
| M6. Kiểu chữ của tên **không nhất quán** trong tệp, hoặc sai quy ước ngôn ngữ (bảng trên) | Cục bộ |
| M7. Thiếu dòng trống đến mức **khó nhận ra các khối** | Cục bộ |
| M8. Thụt lề lệch hoặc khác quy ước phổ biến nhưng nhất quán, **không** đọc sai cấp khối | Chỉ ngăn mức 4 |
| M9. Thiếu dòng trống nhẹ; khoảng trắng quanh toán tử không đều; ngoặc đặt sát; nhiều lệnh trên một dòng | Chỉ ngăn mức 4 |
| M10. Đúng 1 magic number | Chỉ ngăn mức 4 |
| M11. Chú thích thừa (TODO, lặp lại code) | Chỉ ngăn mức 4 |

### Mức

| Mức | Chấm mức này khi | Không chấm mức này khi | Bằng chứng |
|---|---|---|---|
| **4** | **Không** đánh dấu mục nào (M1–M11); nhất quán quy ước ngôn ngữ ở mọi chỗ; chú thích (nếu có) đúng chỗ | Thiếu chú thích **không đủ** để lên mức 4 (nhưng cũng không loại mức 4) | Không cần |
| **3** | **Mốc mặc định.** Chỉ đánh dấu các mục M8–M11, hoặc không đánh dấu mục nào nhưng chưa đủ điều kiện mức 4 | **Không** hạ khỏi mức 3 vì: thiếu chú thích; thụt lệch mà vẫn đọc đúng cấp khối; lỗi mã hóa | Không cần |
| **2** | Có ít nhất một mục **cục bộ** (M3–M7), không có mục hệ thống | Lý do là tên không mang thông tin (→ B2); code lặp (→ B1) | **Bắt buộc**: dòng của từng mục |
| **1** | Có ít nhất một mục **hệ thống** (M1, M2). "Không thụt lề nhưng vẫn đọc được" **vẫn là mức 1** nếu khớp M1 | Như mức 2 | **Bắt buộc** |

**Ví dụ neo:**

| Ví dụ | Bài | Điểm neo cần thống nhất |
|---|---|---|
| M1 không thụt lề → mức 1 | s767321770, s950870413, s415731616 (CAL-B) | Trước đây lệch 2/1, 3/1 |
| M3 đọc sai cấp khối → mức 2 | s549543966, s875495182 (CAL-B) | — |
| M8 thụt lệch nhưng đọc đúng → mức 3 | s293943991 (CAL-B) | — |
| M2 cả hàm bị chú thích lại → mức 1 | s673451868 (CAL-A) | Trước đây lệch 4/1 |
| Không phải magic number | `j = 2` khi xét nguyên tố (s699155531); giới hạn theo đề (s820142468) | — |
| C++ không bắt camelCase | s243349107 (`binaryserch`) | Chỉ xét nhất quán |
| Lỗi mã hóa bỏ qua | s373603600, s521878602 (CAL-A) | — |

---

## Bảng tra ký hiệu đề (dùng cho B2) — **cần đối chiếu với `statements/` trước khi khóa**

| Đề | Tên (AOJ) | Ký hiệu trong đề [chưa xác minh] |
|---|---|---|
| p02257 | Prime Numbers | `N` |
| p02258 | Maximum Profit | `n`, `R` (R_t) |
| p02268 | Search II (Binary Search) | `n`, `S`, `q`, `T` |
| p02269 | Dictionary | `n`, `str`, lệnh `insert`, `find` |
| p02393 | Sorting Three Numbers | `a`, `b`, `c` |
| p02396 | Print Test Cases | `x`, `i` (Case i) |
| p02398 | How Many Divisors | `a`, `b`, `c` |
| p02401 | Simple Calculator | `a`, `op`, `b` |
| p02408 | Finding Missing Cards | `n`, chất `S`, `H`, `C`, `D`, số |
| p02412 | How many ways? | `n`, `x` |
| p02417 | Counting Characters | — |
| p02418 | Ring | `s`, `p` |
| Đề Codeforces (open-r1) | — | Màn chấm hiển thị đề; người chấm tra trực tiếp |

---

## Thay đổi so với v1.2

| # | Thay đổi | Lỗ hổng xử lý (CAL-A, CAL-B) |
|---|---|---|
| 1 | Bỏ danh sách quy tắc chung; quy tắc nằm trong Phạm vi, Định nghĩa, cột "Không chấm mức này khi" của từng tiêu chí | Quy tắc đặt ngoài bị bỏ sót (cả hai người) |
| 2 | B1: định nghĩa dòng code, đoạn lặp (gồm cùng khuôn khác tham số, ngưỡng ≥ 2 dòng), số lần lặp, gộp hợp lý, đơn vị, gộp nhiều trách nhiệm | 1.3, 1.4, 1.5 |
| 3 | B1: N/A = ≤ 15 dòng code **và** không lặp (bỏ phán đoán "ranh giới đáng tách") | 1.2 (CAL-B 27/40) — **đổi nghĩa N/A, ghi trong báo cáo** |
| 4 | B1, B2, B3: điều kiện **đủ** cho mức 4 viết dương tính | 1.6, 2.6, 3.6 (Khôi dùng mức 4 nhiều hơn hẳn) |
| 5 | B1: phép thử dòng trống thành câu hỏi Q6 bắt buộc | 1.1 |
| 6 | B2: định nghĩa tên quan trọng, biến đếm (gồm lồng nhau), lấy từ đề (bắt buộc mở đề, bảng tra), không mang thông tin, gây hiểu nhầm, biểu thức khó đọc; ngưỡng K/N | 2.1–2.5, 2.7 |
| 7 | B3: danh sách M1–M11 chia ba nhóm; định nghĩa code chết (trừ template), code bị chú thích lại, magic number (danh sách không tính), đọc sai cấp khối, không thụt lề | 3.1–3.3, 3.5 |
| 8 | B3: quy ước kiểu chữ theo ngôn ngữ; C/C++ chỉ xét nhất quán | 3.4 |
| 9 | Lỗi mã hóa, lỗi cú pháp, template thi đấu (open-r1) | 3.7, 3.8, nguồn dữ liệu mới |

## Các điểm đã chốt (Hậu, 06/11/2026)

| # | Điểm | Đã chốt | Phương án đã loại |
|---|---|---|---|
| D1 | N/A B1 | ≤ 15 dòng code (**không** tính dòng trống, dòng chỉ có ngoặc, include/import, chú thích, template) và không lặp | Giữ "không có ranh giới đáng tách": khó định nghĩa "ranh giới" |
| D2 | Ngưỡng B2 | K > N/2 → 1; 1 ≤ K ≤ N/2 → 2 | ≥ 3 tên → 1 |
| D3 | Code chết | 1 chỗ → 2; ≥ 2 chỗ → 1 | Bất kỳ → 1 (v1.2) |
| D6 | Template thi đấu | Không đếm dòng ở B1, không tính code chết ở B3 | Tính như code thường |
| D7 | Gây hiểu nhầm | → mức 1 | → mức 2 |
| D8 | Biểu thức khó đọc | Giữ trong B2 (→ mức 2) | Bỏ khỏi B2 |
| D5 | Số mức | Giữ 4 | Gộp 3 |