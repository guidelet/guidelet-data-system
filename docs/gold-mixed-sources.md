# GOLD-v2 và CAL-C/CAL-D

## Round cố định CAL-C và CAL-D

Migration add-only `d13600000004` (sau CHECK migration) thêm cột nullable
`EvalSetMember.round`, CHECK NULL hoặc 1/2, không backfill member cũ.
CAL-C/D có round cố định dùng chung cho mọi người chấm, mỗi round đúng 20.
Gán sau khi chọn thành viên, bằng RNG riêng seed 20261106: chia đều tối đa
trong từng ô nguồn × ngôn ngữ thực tế (C và CPP tách riêng) × AC/không AC;
ô lẻ luân phiên phần dư giữa hai round. Việc này không đổi membership đã chọn.

Manifest lưu members[].round; khi tạo tập, service từ chối thiếu round hoặc
19/21, và yêu cầu vai trò khác để NULL. Repository lưu cột rồi đối chiếu với
manifest trong transaction; sai khác thì rollback. Hàm members_for_round
cung cấp membership cố định theo tập/round cho PR 4. PR 4 sẽ chỉ xáo bên trong
từng round theo người chấm, không trộn giữa round. Dry-run chưa tạo tập nên
không khẳng định đã đối chiếu cột production; chỉ có bằng chứng test dev về
sai khác bằng 0. Downgrade từ chối nếu cột round đã có giá trị.

## Phương án bù đã duyệt 06/11/2026

Bật tường minh `--redistribute-same-verdict` để áp đúng quota sau bù:
C_CPP AC/không AC = 21/14, JAVA = 10/5, PYTHON = 20/30. Tổng vẫn là
100 bài open-r1, gồm 51 AC và 49 không AC. Java AC thiếu 7 chuyển 4 sang
C_CPP AC, 3 sang PYTHON AC; C_CPP không AC thiếu 3 và Java không AC thiếu 11
chuyển cùng nhóm sang PYTHON không AC (16+14=30).

Manifest lưu original_cells, quota gốc/hiện tại, số thiếu gốc, các ô cho/nhận
bù và số lượng với lý do `redistribute_same_verdict`, tham chiếu manifest
thiếu hụt đã review. Đây là phương án cố định được duyệt, không phải cơ chế
tự động phân phối khi thiếu ô khác. Nếu quota sau bù vẫn thiếu do giới hạn
đề toàn cục thì dừng trước ghi như cũ, không tự bù tiếp. Rating vẫn ≤1600,
seed review vẫn 20261106 và tối đa một bài/đề trong toàn phần open-r1.

Các quota và quy tắc bên dưới là phương án gốc, vẫn dùng khi không bật cờ bù.

Sampler mới: `flask evalset sample-gold-mixed`. Không sửa `gold_sampler.py` v1,
không cập nhật tập v1, QualityScore hay CalibrationRecord cũ.

CodeNet: giữ đúng 100 thành viên GOLD-v1 không thuộc CAL-0/A/B-v1, gồm nguyên
snapshot thuộc tính thành viên. Sai số lượng thì dừng, không ghi tập mới.

open-r1: C/CPP gộp 34, Java 33, Python 33. Chỉ tiêu AC/không AC lần lượt là
17/17, 17/16, 17/16 (AC nhận phần lẻ). Loại SKIPPED trước lọc rating, báo tổng
loại và số trước/sau từng bước cho mỗi ô. Các nhóm kết quả giữ định nghĩa v1:
ERR=WA/RTE/OLE, TLE_MLE=TLE/MLE, CE; verdict ngoài các nhóm này (như ILE) được
loại với lý do riêng, không nhập ngầm vào ERR. Rating phải có, hợp lệ và ≤
`--rating-max` (mặc định 1600). Loại tương tác đã được thực hiện ở ingest open-r1.

Tam phân vị độ dài được tính trong từng nhóm ngôn ngữ của quần thể đã lọc.
Ưu tiên phủ nhóm kết quả × tam phân vị bên trong từng ô AC/không AC, không đặt
chỉ tiêu giả cho nhóm không có dữ liệu. Ghép cực đại giữa 100 vị trí có quota
và các đề, mỗi đề tối đa một vị trí. Có thể chuyển lựa chọn sang đề khác để
giữ chỉ tiêu; không chuyển quota giữa các ô. Cùng seed và Warehouse cho cùng
kết quả, không phụ thuộc thứ tự trả hàng của DB.

Nếu bất kỳ ô nào thiếu sau lọc hoặc do dùng chung đề giữa các ô: **dừng trước
khi ghi DB**, kể cả khi không có `--dry-run`. Manifest ghi target, warehouse,
sau ngôn ngữ, sau SKIPPED, sau nhóm verdict, sau rating, sau code size, số đề
phân biệt, số chọn sau ràng buộc đề toàn cục và shortfall/sparseCell. Không tạo
GOLD-v2 nhỏ hơn 200; không bù từ ô khác. Dry-run bị chặn trả exit 1 và vẫn xuất
manifest để review. Không tự thay rating/quota rồi chạy lại để bù.

C có 0 bài trong open-r1 đã ingest: toàn bộ bài C của GOLD-v2 đến từ CodeNet.
Manifest và output ghi số C trong quần thể open-r1 và nguồn các bài C được chọn.

Khi đủ chỉ tiêu: GOLD-v2 có 100+100; CAL-0-v2 gồm hai vòng, mỗi vòng 5+5;
CAL-C-v1 và CAL-D-v1 mỗi tập 20+20, rời nhau và nằm trong GOLD-v2. Phần còn
lại 50+50. Chọn phủ luân phiên ngôn ngữ × AC/không AC và nhóm verdict × tam
phân vị theo từng nguồn; manifest liệt kê mọi ô chi tiết chưa phủ.

CAL-D dùng role CALD, phase CAL-D, measurementNumber=4; CAL-C dùng 3.
Migration `d13600000002` chỉ thêm CALD. Downgrade khi đã có tập CALD thì từ
chối để giữ dữ liệu. Trong `app/models/types.py` chỉ thêm giá trị enum này.
Ngoại lệ được duyệt: migration riêng `d13600000003` (down_revision
`d13600000002`) chỉ mở rộng ba CHECK của calibration_record. Giữ mọi tổ hợp
cũ, thêm đúng CAL-D/4; CAL-C/4, CAL-D/3 và số 5 vẫn bị chặn. Migration khóa
bảng trong transaction DDL, đếm/log số dòng trước và sau và yêu cầu bằng nhau.
Downgrade khôi phục chính xác CHECK cũ; từ chối nếu có CAL-D hoặc số đo 4,
không sửa/xóa bản ghi. Model `app/models/calibration.py` cập nhật đồng bộ.
Các tập mới có marker `sampler=mixed-v2` được xáo thứ tự riêng, tái lập theo
seed/tập/người chấm; thứ tự và bản ghi v1 giữ nguyên.

## Kiểm tra trong dev

```powershell
docker compose up -d db app
./scripts/dev/verify.ps1
docker exec guidelet-app-1 flask evalset sample-gold-mixed --seed 20261106 --git-sha <full-sha> --rating-max 1600 --manifests-dir /tmp/mixed-review --dry-run
```

Mỗi lần đều xuất `gold_mixed_<UTC timestamp>.json`. Với dữ liệu production,
chỉ chạy dry-run qua container review, raw/DB chỉ đọc (`PGOPTIONS=-c
default_transaction_read_only=on`); không migrate production để chạy review.
Chỉ gọi chế độ ghi sau khi PR, migration và manifest đã được duyệt riêng.

GOLD-v2/CAL mới chưa được tạo trên production. Các ô thiếu phải chờ người dùng
quyết định phương án bù, không được coi một manifest provisional là tập GOLD.
