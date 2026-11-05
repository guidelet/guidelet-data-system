# open-r1: kiểm tra VPS và nạp Warehouse (PR 1)

Nhánh `openr1-ingest`, base `main`. Push `main` triển khai production; PR này
không tự merge. Không cần raw thật để chạy test.

## Ngoại lệ đã được người dùng chốt

Ngoài reader `app/warehouse/inputs.py` và factory `app/__init__.py`, được sửa
`app/models/types.py` **chỉ** để thêm `License.OPENR1_ODC_BY`. Migration enum riêng:
`d13600000001`. `seeds/language_map.csv` là file mới, không tính vào giới hạn
ba file cũ. Không sửa CLI CodeNet, các tập v1 hoặc dữ liệu chấm.

Ngoại lệ test đã được chốt: `tests/models/test_b_h0.py` kiểm revision phase-one
nằm trong lịch sử từ base tới head hiện tại, thay vì yêu cầu nó luôn là head.
Roundtrip downgrade đến parent phase-one bằng revision cụ thể; giữ nguyên mọi
assertion bảng, enum, FK, số constraint và trạng thái sau roundtrip.

## Hợp đồng đầu vào

Chỉ đọc `codeforces/data/*.parquet`,
`codeforces-submissions/selected_accepted/*.parquet` và
`codeforces-submissions/selected_incorrect/*.parquet`. Không đọc submissions
`data`/`default`, test case, generated code hoặc CoT.

Schema dùng `submission_id`, `problem_id` dạng `contest_id/index`,
`programmingLanguage`, `verdict`, `passedTestCount`, `timeConsumedMillis`,
`memoryConsumedBytes`; `creationTimeSeconds` và `original_code` tùy chọn.
Đề dùng `id`, `aliases`, `contest_id`, `index`, `description`, `input_format`,
`output_format`, `examples` (list input/output), `note`, `title`, `rating`,
`time_limit`, `memory_limit`, `interaction_format`.

Theo đặc tả: `original_code` khác NULL được ưu tiên, nếu không dùng `source`.
Không suy diễn `og_source` thành `original_code`: dataset card liệt kê `og_source`
trong schema nhưng mô tả `original_code` trong phần Data fields; EDA hiện có đọc
`og_source`. Manifest ghi số bài thực sự dùng mỗi trường. Cần đối chiếu schema
raw VPS trước nghiệm thu dữ liệu thật.

Nguồn đối chiếu schema/giấy phép:
[codeforces](https://huggingface.co/datasets/open-r1/codeforces/blob/main/README.md),
[codeforces-submissions](https://huggingface.co/datasets/open-r1/codeforces-submissions/blob/main/README.md).
Manifest ghi cả `ODC-By 4.0` và `CC-BY-4.0` theo yêu cầu.

Alias được gộp theo thành phần liên thông; ưu tiên id có hàng metadata thật,
chọn id nhỏ nhất theo thứ tự chuỗi nếu có nhiều hàng trong cùng nhóm. Manifest
lưu toàn bộ ánh xạ alias → Warehouse id. Có interaction format ở bất kỳ hàng
nào trong nhóm thì loại cả nhóm. Chỉ nạp đề có bài hợp lệ.

Ngôn ngữ ngoài bảng tra bị rejected cùng lý do. Code được giải mã UTF-8 strict;
không thay byte lỗi bằng dấu hỏi. Mỗi bài có learner `codeforces:anon:<id>` riêng.
Không có thời gian/attempt trong nguồn thì để NULL. CodeSize tính byte UTF-8.

Toàn bộ preflight hoàn tất trước batch đầu. Dừng nếu vượt 500.000 bài hợp lệ
hoặc 1.000.000.000 byte code. Identity được kiểm tra ở preflight và trong
transaction batch. Repository chỉ INSERT; bản ghi giống nhau được giữ nguyên,
khác nội dung hoặc identity thì dừng, không ghi đè. Batch lỗi được rollback;
các batch đã commit vẫn còn và manifest ghi `committed_rows`. Có thể chạy lại
cùng nguồn sau khi xử lý nguyên nhân lỗi; không tự xóa dữ liệu để chạy lại.

Migration upgrade chỉ thêm enum. Downgrade trên DB rỗng khôi phục đúng enum cũ;
nếu enum mới đang được dữ liệu sử dụng thì từ chối, không đổi/xóa dữ liệu.

## Mục 3.0: người dùng chạy trên VPS trong tmux

Các lệnh sau build image review riêng và chỉ đọc DB/raw. Không thay checkout
production, không khởi động lại dịch vụ, không migrate hay ingest. Network
`guidelet_default` theo Compose project `guidelet`; điều chỉnh nếu VPS có cấu
hình network riêng. `app.env` giữ nguyên tại VPS, không gửi nội dung tệp này.

```bash
tmux new -s openr1-review
set -euo pipefail
mkdir -p /srv/guidelet/review
cd /srv/guidelet/review
git clone --branch openr1-ingest --single-branch https://github.com/hauuto/guidelet-data-system.git openr1-ingest
cd openr1-ingest
review_sha=$(git rev-parse HEAD)
review_image="guidelet-openr1-review:${review_sha}"
docker build --target prod -t "$review_image" .
docker run --rm --network guidelet_default \
  --env-file /srv/guidelet/app/app.env \
  --mount type=bind,src=/srv/guidelet/lake/raw/open-r1/2026-10-15,dst=/raw,readonly \
  --entrypoint flask "$review_image" \
  warehouse check-openr1 --raw-dir /raw 2>&1 | tee check-openr1.log
```

`check-openr1` in số `problem` và `submission` CODEFORCES. Nếu một trong hai
khác 0, lệnh trả exit 1: dừng PR 1 và gửi log để chuyển PR 2. Nếu cả hai bằng 0,
lệnh in danh sách file Parquet thuộc phạm vi và số dòng mỗi file. Gửi
`check-openr1.log` về chat; chưa coi mục 3.0 là đạt trước khi nhận log này.

Thoát khỏi tmux bằng Ctrl-b rồi d; mở lại bằng `tmux attach -t openr1-review`.

## Preflight, migration và ingest sau review

Chỉ thực hiện sau khi đã đối chiếu kết quả mục 3.0 và schema raw. Trong cùng
tmux/image review ở trên, preflight không ghi DB:

```bash
mkdir -p /srv/guidelet/manifests/openr1
docker run --rm --network guidelet_default \
  --env-file /srv/guidelet/app/app.env \
  --mount type=bind,src=/srv/guidelet/lake/raw/open-r1/2026-10-15,dst=/raw,readonly \
  --mount type=bind,src=/srv/guidelet/manifests/openr1,dst=/out \
  --entrypoint flask "$review_image" warehouse load-openr1 \
  --raw-dir /raw --git-sha "$review_sha" --manifests-dir /out \
  --spill-dir /tmp/openr1 --dry-run 2>&1 | tee preflight-openr1.log
```

Image production chạy UID 10001; thư mục `/out` cần quyền ghi cho UID này.
Không đổi quyền raw. Manifest có tên `warehouse_openr1_<UTC timestamp>.json`,
hash file nguồn/bảng tra, số bài/byte, alias và danh sách ID theo subset × ngôn
ngữ × verdict; rejected nằm ở JSONL kế bên. Không xuất code vào rejected log.

Sau khi PR được review/merge và migration được triển khai, chạy cùng lệnh bỏ
`--dry-run` để ingest; lưu log riêng `load-openr1.log`. Nếu cần chạy migration
thủ công, trong container app đúng phiên bản: `flask db upgrade`, rồi
`flask db check`. Không downgrade trên DB chứa open-r1 để cố hoàn tác ingest.

## Kiểm chứng cục bộ

```powershell
docker compose up -d db app
./scripts/dev/verify.ps1
docker exec guidelet-app-1 python -m pytest -q -s tests/warehouse/test_openr1_migration.py tests/warehouse/test_openr1_ingest.py
```

Fixture tự tạo vài dòng Parquet đúng schema; có test alias, mapping, ngôn ngữ,
original_code/source, UTF-8 lỗi, chạy lại, giới hạn, hash input, CLI và rollback.
Test migration tạo DB PostgreSQL 16 rỗng riêng, upgrade/check/downgrade/upgrade/
check và kiểm tra từ chối downgrade khi có dữ liệu dùng enum. Không dùng
`create_all`, không reset DB đang chấm.

Số bài/raw, phân bố và đối chiếu trên VPS: **CHƯA CÓ BẰNG CHỨNG**.
