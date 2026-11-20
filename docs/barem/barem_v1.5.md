# Barem chấm chất lượng code — v1.5 (khóa 20/11/2026)

Bản dành cho người chấm. Lý do thiết kế, số liệu và lịch sử quyết định nằm ở `barem_v1.5-ghi-chu-thiet-ke.md` và `Decision-log-2026-11-20-barem-v1.5.md`; khi chấm không cần mở các tài liệu đó.

---

## Đọc trước khi chấm

**Ba tiêu chí, chấm riêng từng cái:**
- **B1 Cấu trúc:** code có lặp không, có tách việc rõ ràng không.
- **B2 Đặt tên:** đọc tên có hiểu vai trò không.
- **B3 Trình bày:** thụt lề, code thừa, hằng số, kiểu chữ.

**Bốn mức:** 4 tốt hơn mức cần thiết · 3 đạt (mặc định) · 2 có lỗi cục bộ · 1 có lỗi khắp bài.

**Cách chấm mỗi tiêu chí:** đọc các bước **từ trên xuống, dừng ở bước đầu tiên đúng với bài**. Không bước nào đúng thì chấm mức 3.

**Bảy quy tắc chung:**
1. **Mọi lỗi phải ghi dòng.** Không chỉ ra được dòng thì không tính lỗi đó.
2. **Không chấm phần template thi đấu** (xem khung dưới).
3. Không chấm đúng/sai, tốc độ, độ phức tạp thuật toán.
4. Bài không biên dịch được vẫn chấm; bỏ qua lỗi cú pháp.
5. Chấm theo đúng ngôn ngữ và phiên bản của bài (kể cả Python 2). Không trừ điểm vì mình không quen cú pháp.
6. Dấu "?" liên tiếp thay cho chữ là lỗi mã hóa dữ liệu; bỏ qua.
7. Không chắc một điều kiện có đúng với bài không thì **bỏ qua điều kiện đó**: không dùng nó để hạ mức, cũng không dùng để nâng lên 4. Ghi câu hỏi vào ô Câu hỏi.

> **Template thi đấu** là code dán sẵn, không phụ thuộc đề: lớp đọc nhanh (`FastReader`), `input = sys.stdin.readline`, `#define rep`, `typedef long long ll`, hàm chung `gcd`, `power`, `chmin`.
> **Phép thử:** thay đoạn đó bằng `Scanner`/`cin`/`input()` hoặc phép toán thường, cách giải bài không đổi → là template.
> **Không phải template:** hàm đọc đã sửa riêng cho đề (trừ 1 để đổi chỉ số, đọc kèm dựng đồ thị); hàm tiện ích nằm lẫn giữa phần giải; `main`, `solve`.
> Vùng template của mỗi bài được hai người thống nhất trước khi chấm. Không đếm dòng, không xét tên, không xét trình bày trong vùng đó.

---

## B1. Cấu trúc

**Nhìn vào:** code lặp lại, và cách chia việc thành hàm hoặc khối.
**Không chấm ở đây:** dòng trống, khoảng trắng, thụt lề (→ B3); tên (→ B2).

### Các bước

| Bước | Nếu bài có… | Mức |
|---|---|---|
| 0 | **≤ 15 dòng code** và **không có đoạn lặp** | **N/A** |
| 1 | Một đoạn lặp **≥ 3 bản** và gộp được | **1** |
| | Một khối **trộn lẫn đọc, xử lý, in** nhiều lần, không tách được thành các phần liền nhau | **1** |
| 2 | Một đoạn lặp **đúng 2 bản** và gộp được | **2** |
| | Đoạn lặp **không gộp được** trong ngôn ngữ này (ghi lý do) | **2** |
| | Chia hàm **không nhất quán**, chỉ ra được chỗ (ví dụ một phần đã tách hàm, phần tương tự lại viết thẳng trong `main`) | **2** |
| 3 | **≥ 2 hàm tự viết**, và có hàm **được gọi ≥ 2 lần hoặc nhận tham số** | **4** |
| — | Không bước nào đúng | **3** |

### Giải thích từ

- **Dòng code:** dòng có lệnh. Không đếm dòng trống, dòng chỉ có `{` `}`, `import`/`#include`, dòng chú thích, template.
- **Đoạn lặp:** hai đoạn trở lên **cùng khuôn**, chỉ khác hằng số, ký tự, chỉ số hoặc tên biến. Mỗi đoạn có **≥ 2 dòng code** hoặc chứa `if`/vòng lặp.
- **Đếm bản:** ghi dòng **từng bản riêng** (bản 1: dòng 5–8; bản 2: dòng 12–15…). Số bản = số khoảng dòng đã ghi. 4 vòng lặp giống nhau cho 4 chất bài = 4 bản.
- **Gộp được:** gộp thành một vòng lặp, một mảng tra hoặc một hàm có tham số mà code không dài hơn, không khó đọc hơn.
- **Trộn lẫn đọc, xử lý, in:** **không** tính vòng lặp xử lý từng test hoặc từng truy vấn theo thứ tự đọc → xử lý → in. Đó là dạng đề bắt buộc.
- **Hàm tự viết:** hàm hoặc method do người viết bài định nghĩa. **Không tính** `main` (và hàm chỉ gọi `solve()` rồi thoát), hàm trong template, lambda.

### Không hạ mức vì
- Bài không tách hàm khi không có gì đáng tách.
- Code dài.
- Code "dính chùm", thiếu dòng trống: hỏi "thêm dòng trống vào thì có hết vấn đề không?". Có → đó là việc của B3.

### Ví dụ

| Code | Mức |
|---|---|
| `cin >> a; cin >> b; cin >> c;` | Không phải đoạn lặp (mỗi lệnh 1 dòng, không có `if`/vòng lặp) |
| 4 vòng `for` giống nhau cho `S`, `H`, `C`, `D`, gộp được bằng mảng `"SHCD"` | 1 (4 bản) |
| Hàm `find` và `insert` có cùng đoạn tìm vị trí | 2 (2 bản) |
| Ba khối hoán đổi số nguyên trong Java (phải đổi sang mảng mới gộp được) | 2 (khó gộp) |
| `for t in range(T): n = int(input()); ...; print(ans)` | Không phải trộn lẫn (xử lý theo test) |
| `main` + một hàm `solve(n, a)` | 3 (chỉ 1 hàm tự viết) |

---

## B2. Đặt tên

**Nhìn vào:** đọc tên có đoán được vai trò không; có dạng biểu thức khó đọc không.
**Không chấm ở đây:** kiểu chữ camelCase/snake_case (→ B3); code lặp (→ B1).
**Trước khi chấm:** mở đề bài để biết các ký hiệu đề dùng.

### Chuẩn bị: gắn nhãn các tên quan trọng

Tên quan trọng là tên của: dữ liệu đầu vào chính, kết quả, mảng/danh sách/bảng băm, hàm tự viết, hằng tự đặt, biến cờ. Gắn mỗi tên một nhãn:

| Nhãn | Khi nào | Ví dụ |
|---|---|---|
| **Ổn** | Biến đếm vòng lặp (`i`, `j`, `k`, kể cả lồng nhau); tên trùng ký hiệu đề và đúng vai trò; tên nói rõ vai trò; tên chỉ dùng trong ≤ 5 dòng liền nhau | `n`, `q` theo đề; `total`, `visited`; `t` khi hoán đổi |
| **Không mang thông tin** | Không đoán được vai trò: chữ cái đơn không thuộc loại trên; viết tắt khó đoán; tên chỉ nói kiểu dữ liệu | `x` giữ kết quả; `fc`, `ddd`; `arr`, `tmp`, `data` giữ dữ liệu chính |
| **Gây hiểu nhầm** | Tên nói một vai trò **khác hẳn** vai trò thật, và ghi ra được người đọc sẽ hiểu nhầm thành gì | `ip` dùng cho "là số nguyên tố"; `count` giữ tổng |
| **Che tên có sẵn** | Tên trùng hàm, kiểu, lớp có sẵn của ngôn ngữ, **kể cả khi trùng ký hiệu đề**. Chỉ chặn mức 4 | Python `input`, `list`, `str`, `max`, `sum`; C tự viết `getchar`; Java biến `Math`, `String` |

Từ khóa (`if`, `for`, `class`, `int`) không đặt làm tên được vì lỗi biên dịch, nên không thuộc nhãn nào.

### Các bước

| Bước | Nếu bài có… | Mức |
|---|---|---|
| 1 | **≥ 2 tên** *không mang thông tin*, và số đó **hơn một nửa** số tên quan trọng | **1** |
| | **≥ 2 tên** *gây hiểu nhầm* | **1** |
| 2 | **≥ 2 tên** *không mang thông tin* | **2** |
| | **Đúng 1** tên *gây hiểu nhầm* | **2** |
| | **≥ 2 chỗ** biểu thức khó đọc (bảng dưới) | **2** |
| 3 | Mọi tên đều *ổn* (không có tên nào thuộc ba nhãn còn lại), **không có** biểu thức khó đọc nào, và có **≥ 1 tên nói ý nghĩa của bài toán** (`maxProfit`, `isPrime`, `missingCards`) | **4** |
| — | Không bước nào đúng (kể cả khi có đúng 1 tên không mang thông tin, tên che tên có sẵn, hoặc 1 chỗ khó đọc) | **3** |

### Biểu thức khó đọc: chỉ 5 dạng sau

Dạng không có trong bảng thì **không tính**, dù thấy khó đọc (ghi vào ô Barem chưa bao phủ).

| Dạng | Tính | Không tính |
|---|---|---|
| Ba ngôi **lồng nhau** | `a if x else b if y else c` | `ans = a if a > b else b` |
| Comprehension có **≥ 2 `for`** hoặc **≥ 2 `if`**, hoặc nằm trong comprehension khác | `[x*y for x in a for y in b]` | `[x for x in a if x % 2]`; `[[0]*m for _ in range(n)]` |
| Lambda chứa ba ngôi, comprehension hoặc lambda khác | `key=lambda p: p[1] if p[0] else -p[1]` | `key=lambda p: (p[1], -p[0])` |
| Dùng `and`/`or`/`&&` **thay cho `if`**: để gọi hàm, hoặc để chọn giữa hai giá trị | `x and print(y)`; `cond && f();`; `r = a and b or c` | `if a and b:`; giá trị mặc định `v = s or 0` |
| `++`/`--` hoặc phép gán **nằm trong biểu thức khác** | `a[i++] = x`; `if ((k = f(x)) > 0)` | `i++;` đứng riêng; `while (cin >> x)`; `while ((c = getchar()) != EOF)`; gán nhiều biến `a = b = 0`, `a, b = b, a` |

Cũng **không tính:** dòng đọc input như `list(map(int, input().split()))`; phép bit, `%`, `//`; biểu thức dài nhưng chỉ một tầng.

---

## B3. Trình bày

**Nhìn vào:** thụt lề, code thừa, hằng số không tên, kiểu chữ của tên.
**Không chấm ở đây:** ý nghĩa tên (→ B2); code lặp (→ B1).

### Các bước

| Bước | Nếu bài có… | Mức |
|---|---|---|
| 1 | **Không thụt lề** ở hầu hết khối lồng nhau (thân khối nằm cùng cột với dòng mở khối), kể cả khi vẫn đọc được | **1** |
| | Code chết hoặc code bị comment lại ở **≥ 2 chỗ** | **1** |
| 2 | Thụt lề sai làm **hiểu sai lệnh nằm trong khối nào** | **2** |
| | Code chết hoặc code bị comment lại ở **đúng 1 chỗ** | **2** |
| | **≥ 2 tên** sai kiểu chữ hoặc không nhất quán kiểu chữ | **2** |
| 3 | **Không có lỗi nào ở trên**, **không có magic number**, và **không có lỗi nhỏ lặp lại** (cùng một loại lỗi nhỏ ở ≥ 3 dòng hoặc ≥ 3 chỗ) | **4** |
| — | Không bước nào đúng | **3** |

### Giải thích từ

- **Code chết:** biến, hàm, `#define` khai báo mà không dùng; lệnh không bao giờ chạy tới. **Không tính:** `import` thừa; biến vòng lặp không dùng (`for _ in range(t)`, `for (int i = 0; i < t; i++)` chỉ để lặp t lần); tham số bắt buộc theo chữ ký (`String[] args`, tham số của comparator).
- **Code bị comment lại:** dòng code hợp lệ bị biến thành chú thích, kể cả lệnh in debug. Không tính chú thích bằng lời, TODO.
- **Một chỗ:** một khối liền nhau hoặc một dòng rời. Dòng trống hoặc chú thích bằng lời xen giữa **không** tách chỗ. Có dòng code đang chạy xen giữa thì là hai chỗ. Cả một hàm bị comment = 1 chỗ.
- **Magic number:** **cùng một giá trị** hằng số không đặt tên xuất hiện ở **≥ 2 nơi** trong code (`1000000007` và `1e9+7` là cùng giá trị). Tính cả giới hạn lấy từ đề. Không tính `-1`, `0`, `1`, `2`, `10`, `26`, `128`, `256`. Hằng số chỉ xuất hiện một lần thì không tính. Magic number **chỉ chặn mức 4**.
- **Kiểu chữ:** **tên lấy đúng ký hiệu của đề** (`N`, `M`, `K` viết hoa trong Python hoặc Java) giữ theo đề, **không tính** sai kiểu chữ. **Không nhất quán** (C/C++): xác định kiểu chữ dùng nhiều nhất trong bài; tên theo kiểu khác là tên không nhất quán.
- **Lỗi nhỏ:** thụt lệch nhưng vẫn đọc đúng khối; khoảng trắng quanh toán tử không đều; ngoặc đặt sát; nhiều lệnh trên một dòng; thiếu dòng trống giữa các khối; chú thích thừa. Một loại lỗi nhỏ chỉ tính khi gặp ở **≥ 3 dòng hoặc ≥ 3 chỗ**; ít hơn thì **bỏ qua**. Đúng 1 tên sai kiểu chữ cũng bỏ qua.

### Kiểu chữ theo ngôn ngữ

| Ngôn ngữ | Biến, hàm | Lớp | Hằng |
|---|---|---|---|
| Java | `camelCase` | `PascalCase` | `UPPER_SNAKE` |
| Python | `snake_case` (tên một từ chữ thường đều đúng) | `PascalCase` | `UPPER_SNAKE` |
| C/C++ | Kiểu nào cũng được, **chỉ cần nhất quán trong bài** | | `#define` thường viết hoa |

### Ví dụ

| Code | Mức |
|---|---|
| Thân `for`, `if` đều sát lề trái | 1 |
| Hai dòng `// printf("debug")` ở hai hàm khác nhau | 1 (2 chỗ) |
| Một hàm cũ bị comment toàn bộ | 2 (1 chỗ) |
| Lệnh sau `if` không ngoặc nhưng thụt như nằm trong `if` | 2 |
| `% 1000000007` ở 3 dòng, không đặt `MOD`; không có lỗi nào khác | 3 (magic number chặn mức 4) |
| `if (s.length() > 7)` chỉ một lần | Không tính |
| Python `N = int(input())`, đề dùng `N` | Không phải lỗi kiểu chữ |
| Thụt 2 khoảng thay vì 4 nhưng đều nhau | Không phải lỗi |
| C++ đặt tên `binaryserch`, cả bài cùng kiểu chữ thường | Không phải lỗi kiểu chữ |

---

## Phụ lục: ký hiệu trong đề CodeNet (tra khi chấm B2)

Đã đối chiếu với đề gốc ngày 20/11/2026. Đề Codeforces: xem trực tiếp trên màn chấm.

| Đề | Tên đề | Ký hiệu |
|---|---|---|
| p02257 | Prime Numbers | `N` |
| p02258 | Maximum Profit | `n`, `R_t` (code thường đặt `R` cho mảng R_t) |
| p02268 | Search II | `n`, `S`, `q`, `T`, `C` |
| p02269 | Dictionary | `n`, `str`, `insert`, `find` |
| p02393 | Sorting Three Numbers | Không đặt tên |
| p02396 | Print Test Cases | `x`, `i` |
| p02398 | How Many Divisors | `a`, `b`, `c` |
| p02401 | Simple Calculator | `a`, `op`, `b` |
| p02408 | Finding Missing Cards | `n`, `S`, `H`, `C`, `D` |
| p02412 | How many ways? | `n`, `x` |
| p02417 | Counting Characters | — |
| p02418 | Ring | `s`, `p` |