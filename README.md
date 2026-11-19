# guidelet-data-system

Hệ thống dữ liệu Python 3.12, Flask, SQLAlchemy 2, Alembic và PostgreSQL 16.

## Kiểm tra cục bộ

Docker Compose đọc `.env.development` và `.env.local` nếu có. Khởi động DB rồi
chạy kiểm tra trong image dev:

```sh
docker compose up -d db
docker compose run --rm --no-deps app ruff check .
docker compose run --rm --no-deps app flask db upgrade
docker compose run --rm --no-deps app flask db check
docker compose run --rm --no-deps app python -m pytest -q
```

Khi container app đang chạy, PowerShell có thể dùng `./scripts/dev/verify.ps1`.
Fixture tích hợp tạo DB test riêng và dùng migration thật, không dùng SQLite.
Các kiểm tra schema trên DB rỗng phải dùng DB riêng, không reset DB đang chấm.

Audit thụt lề và dấu hiệu hỏng encoding của chú thích dùng transaction READ ONLY:

```sh
flask scoring-audit-indentation --set EvalSetId --out _review/indentation-audit --check-encoding SubmissionId1 --check-encoding SubmissionId2
```

Thay các id ví dụ bằng id chính xác trong DB; `--check-encoding` cũng nhận danh
sách phân cách bằng dấu phẩy và có thể bỏ qua. Thư mục đầu ra chứa
`indentation-audit.json` và `indentation-audit.md`, gồm thống kê bài theo ngôn ngữ/
kind, 10 bài nhiều phát hiện nhất và dòng minh họa. Đây là gợi ý cho người chấm,
không tự chấm điểm hoặc sửa dữ liệu.

### Xuất bundle cho judge (`judge-bundle-v1`)

Lệnh CLI chỉ đọc DB trong transaction `READ ONLY`, phân trang theo lô khóa
`(source, sourceSubmissionId)`, cấm ghi vào `/srv` (D7) và xuất kèm
`<file>.manifest.json` + `<file>.rejected.jsonl`:

```sh
# Xuất tập hiệu chuẩn / đánh giá (chỉ áp bước 1 doubled-lf-v1; CAL-C-v1 bắt buộc đủ 40 dòng)
flask warehouse export-judge-bundle --mode measure --eval-set CAL-C-v1 --out _review/cal_c_v1.jsonl

# Xuất toàn bộ Warehouse theo 6 bước lọc J11 (bắt buộc nguồn cờ bước 2)
flask warehouse export-judge-bundle --mode bulk --out _review/bulk.jsonl --openr1-raw /path/to/openr1/raw --problem-flags /path/to/confirmed_flags.csv [--limit N]
```

Thứ tự lọc của chế độ `bulk`: (1) `doubled-lf-v1` (loại `selection_excluded` 80–99%,
sửa `repairable` chưa có `NormalizationJournal`), (2) loại đề interactive / đọc ghi
file / checker sinh tự động theo nguồn cờ tường minh (`--openr1-raw` và/hoặc
`--problem-flags`; thiếu cờ cho bất kỳ đề nào sẽ dừng báo lỗi theo E3), (3) giữ
`CPP`, `JAVA`, `PYTHON` (loại `C`), (4) giữ bài có `<= 400` dòng không trống trên code
đã sửa LF, (5) khử trùng `code_hash` giữ khóa `(source, source_submission_id)` nhỏ nhất,
(6) loại mọi bài thuộc tập `GOLD` hoặc `CAL*`.

Mỗi dòng của `<file>` tuân theo schema `judge-bundle-v1` và được sắp theo thứ tự tăng
dần `(source, source_submission_id)`:

```json
{
  "bundle_version": "judge-bundle-v1",
  "source": "CODENET | CODEFORCES",
  "source_submission_id": "str",
  "problem_id": "str",
  "language": "C | CPP | JAVA | PYTHON",
  "code": "str (sau doubled-lf-v1 nếu chưa journal)",
  "code_hash": "sha256:<hex của code.replace('\\r\\n', '\\n') mã hóa UTF-8>",
  "statement": "str",
  "template_candidates": [{"start": 1, "end": 5, "reason": "str"}],
  "eval_sets": ["str"]
}
```

Ghi chú: `source` dùng đúng giá trị enum `SourcePlatform` của DB (`CODENET` hoặc
`CODEFORCES`); chế độ `bulk` chỉ giữ `CPP`/`JAVA`/`PYTHON`, còn chế độ `measure` giữ
nguyên `originalLanguage` (gồm cả `C` để bảo toàn đủ thành viên tập đã đóng băng).
`template_candidates` luôn được sinh từ chính `code` xuất ra (không dùng mặt nạ người
chấm).

### Xuất lời giải tham chiếu cho codegen (`export-references`)

`flask warehouse export-references` xuất tối đa 5 bài AC mỗi đề theo mặc định
và loại các đề thuộc eval-hint-v1. Lệnh ghi JSONL theo schema `references-v1`
và manifest. Xem [cách chạy và định dạng đầu ra](app/warehouse/judge_export/README.md).

### Xuất danh sách đề CodeNet cho testgen (`export-testgen-codenet`)

Lệnh chỉ đọc chạy lại đúng chuỗi 6 bước lọc J11 của `export-judge-bundle --mode bulk`
qua `FilterPipeline` dùng chung, giữ các đề `source = CODENET` còn ít nhất 1 bài nộp
(tối đa 12 đề; không xuất đề `CODEFORCES`) và ghi 4 file vào `--out-dir` (cấm `/srv`):

```sh
flask warehouse export-testgen-codenet \
  --out-dir _review/testgen-codenet \
  --codenet-problem-list /path/to/codenet/problem_list.parquet \
  --problem-flags /path/to/confirmed_flags.csv \
  [--openr1-raw /path/to/openr1/raw]
```

Các file đầu ra trong `--out-dir`:
1. `testgen_batch.json`: body gửi `POST /v1/batches` gồm khóa duy nhất `problems` (`[{"problem_id": "pNNNNN", "statement": "..."}]`, không có `options`), bỏ tiền tố `codenet-`, giữ nguyên `Problem.statement` sau khi kiểm đủ ≥ 80 ký tự (sau strip) và có cả mục Input lẫn Output, sắp tăng dần theo `problem_id`.
2. `testgen_batch_trial.json`: cùng schema nhưng chọn đúng **5 đề thử** theo `level_so_bo` trong `seeds/selected_problems.csv` (`L1 ×2`, `L2 ×1`, `L3 ×2`, chọn theo `problem_id` tăng dần trong mỗi mức; thiếu mức nào sẽ dừng báo lỗi, không tự bù).
3. `testgen_problems.csv` (UTF-8), các cột:
   - `problem_id`: mã đề dạng `pNNNNN` (đã bỏ `codenet-`).
   - `warehouse_problem_id`: khóa `Problem.id` trong Warehouse (`codenet-pNNNNN`).
   - `course`, `level_so_bo`: lấy từ `seeds/selected_problems.csv`.
   - `time_limit`, `memory_limit`: giữ nguyên giá trị thô từ `problem_list.parquet` (không quy đổi đơn vị; theo đặc tả Project CodeNet `problem_list.csv`, `time_limit` theo đơn vị nguồn/ms và `memory_limit` theo KB).
   - `ac_count`: số bài nộp có `sourceStatusNorm = AC` **tính trên tập bài nộp còn lại sau 6 bước J11**.
   - `wa_count`: số bài nộp có `sourceStatusNorm = WA` **tính trên tập bài nộp còn lại sau 6 bước J11**.
   - `submissions_after_j11`: tổng số bài nộp của đề đó còn lại sau J11.
   - `trial`: `true` nếu đề thuộc 5 đề thử trong `testgen_batch_trial.json`, ngược lại `false`.
4. `testgen_manifest.json`: `git_sha`, thời điểm UTC, tham số, `sha256` của 3 file xuất và file nguồn, số bài nộp vào/ra và số đề CodeNet còn ≥ 1 bài ở từng bước J11, danh sách đề bị loại hết bài ở mỗi bước, quy tắc chọn đề thử và ghi chú J5.

Các entrypoint pipeline giữ nguyên, hỗ trợ `python -m` và chạy file trực tiếp:

```sh
python -m pipelines.calibration.kappa --help
python -m pipelines.codenet.codenet_ingest --help
python -m pipelines.codenet.accuracy_coverage --help
python -m pipelines.codenet.rl_snapshot --help
python -m pipelines.openr1.eda --help
```

Ingest tar CodeNet cần runtime riêng đã có tại
`pipelines/codenet/ingest-requirements.lock`; cài vào môi trường chạy ingest bằng
`python -m pip install -r pipelines/codenet/ingest-requirements.lock`.
Hai test ingest tar được bỏ qua có ghi lý do nếu môi trường không có PyArrow;
các test PostgreSQL, snapshot, EDA và calibration vẫn chạy với requirements dev.

## Cấu trúc và quy ước

```text
web → service → repository → models
          ↑
     pipelines (CLI → options dataclass → lõi)

app/
  common/       complexity, credentials, Unit of Work
  warehouse/    adapter, mapping, staging, preflight/load, repository/upsert
  scoring/      routes, service, repository, schemas, export, display, tài nguyên web
  labeling/     lấy mẫu GOLD/CAL và repository candidate
  seeding/      nạp seed
  models/       schema SQLAlchemy hiện có
  config.py     Settings và kiểm tra biến môi trường lúc tạo app
pipelines/
  common/       hashing, atomic JSON, SQL literal
  calibration/  CLI kappa, input validation, metrics, rendering, report
  codenet/      CLI và lõi ingest/coverage/snapshot, options dataclass
  openr1/       CLI EDA và lõi analysis, options dataclass
tests/          cùng miền với app; thêm calibration, openr1, infrastructure
```

Route xử lý HTTP/session/CSRF và trả response; SQL nằm trong repository. Service
giữ quy tắc nghiệp vụ và trả dataclass cho trang. Không import tầng trên từ tầng
dưới. Pipeline gọi service khi đã có nghiệp vụ tương ứng; DuckDB xử lý Raw/Staging
ở lõi pipeline, truy vấn Warehouse PostgreSQL đi qua repository.

Session do caller cấp. `UnitOfWork` sở hữu commit/rollback: transaction cho batch,
savepoint cho thao tác chấm và transaction request cho lưu/nộp. Không tự mở session
khác bên trong repository. JSON, CSV và spool giữ hợp đồng serialization của từng
pipeline; không đổi seed ngẫu nhiên, thứ tự dòng hoặc định dạng khi refactor.

`Settings.from_environment()` chụp môi trường một lần mỗi lần gọi factory.
`SECRET_KEY` là bắt buộc; DB dùng `DATABASE_URL` hoặc bộ
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` với host/port mặc định `db:5432`.
Lỗi khởi động liệt kê tên biến thiếu. Credentials người chấm không hợp lệ tiếp tục
chỉ vô hiệu hóa màn chấm, theo hành vi hiện có.

| Pattern | Vị trí | Mục đích |
|---|---|---|
| Application Factory + blueprint | `app/__init__.py`, `scoring/routes.py` | Tạo app, đăng ký CLI/route; URL và endpoint ổn định |
| Adapter | `warehouse/adapters.py` | `SourceAdapter` và `CodeNetAdapter`; mở đường cho nguồn open-r1 đã được lên kế hoạch |
| Bảng tra verdict | `warehouse/inputs.py`, `seeds/status_map.csv` | Đọc ánh xạ nguồn, không viết nhánh theo verdict |
| Pipeline các bước | `warehouse/loader.py` | `preflight_step` rồi `load_step`, chung `IngestContext`; kiểm tra toàn bộ trước khi ghi batch |
| Repository | `scoring/repository.py`, `warehouse/repository.py`, `warehouse/codenet_upsert.py`, `labeling/repository.py` | Truy vấn, khóa và persistence theo nhóm thực thể |
| Unit of Work | `common/uow.py` | Một nơi quản lý transaction trên session của caller |
| Service layer | `scoring/service.py`, `scoring/export.py` | Quy tắc chấm, tiến độ, nộp tập, quyền xuất CSV |
| Strategy | `pipelines/calibration/metrics.py` | `AgreementMetric`, kappa tuyến tính/bậc hai và bootstrap nhận metric |
| Đối tượng cấu hình | `app/config.py`, `pipelines/*/options.py` | Kiểu dữ liệu rõ ở biên khởi động và CLI/lõi |

### Thêm một nguồn dữ liệu mới

1. Thêm module adapter/mapping của nguồn mới, thực hiện `SourceAdapter`; trả kết quả
   chuẩn hóa với đầy đủ lỗi nguồn, không sửa dữ liệu thô để làm hợp lệ.
2. Thêm reader và các bước preflight/load của nguồn trong module mới; dùng session
   của caller và `UnitOfWork`, giữ kiểm tra identity trong repository. Các quy tắc
   ID/metadata CodeNet vẫn nằm riêng trong các module CodeNet.
3. Bổ sung bảng tra `seeds/status_map.csv` khi hợp đồng nguồn đã được duyệt; mở rộng
   reader trong `warehouse/inputs.py` nhận nguồn, giữ mặc định CodeNet và thông báo
   hiện có. Dùng bảng tra thay cho chuỗi `if/elif` theo verdict.
4. Thêm CLI mỏng cho nguồn mới và đăng ký command trong `create_app`; không sửa CLI
   CodeNet. Options và dữ liệu trao đổi giữa các tầng dùng dataclass/Pydantic.
5. Thêm test adapter, repository và chạy lại/rollback trong `tests/warehouse/`;
   đối chiếu đầu ra với dữ liệu nguồn. Tối đa ba file cũ: bảng tra, reader và factory.

### Thêm một chỉ số đồng thuận mới

1. Thêm implementation `AgreementMetric.compute(pairs)` trong module metric mới;
   định nghĩa rõ dữ liệu đầu vào và trường hợp không xác định.
2. Truyền instance vào `bootstrap_ci(pairs, seed, metric=...)`; giữ nguyên cách lấy
   mẫu theo cặp, số vòng và seed nếu dùng cùng hợp đồng bootstrap.
3. Thêm test công thức, dữ liệu suy biến và tái lập trong `tests/calibration/`.
4. Thêm orchestration/báo cáo riêng; chỉ thêm lời gọi vào `report.py` hiện có khi
   thay đổi hợp đồng đầu ra đã được duyệt. Không sửa Strategy kappa hiện tại.

### Bảo toàn hành vi khi refactor

Chạy toàn bộ test trên PostgreSQL 16, upgrade/check trên DB rỗng riêng, lint và
so sánh `flask routes`, năm `--help`, báo cáo kappa từ `tests/fixtures/g2a_*.csv`.
Giữ assertion cũ; chỉ cập nhật import và đường dẫn tương ứng với vị trí file mới.
Fixture chia sẻ đặt trong `conftest.py` đúng miền; transaction connection dùng
chung ở `tests/conftest.py`. Tài liệu tạm, log và diff đặt trong `_review/` đã ignore.

Push `main` triển khai production. **Không merge các PR G2b trước khi người dùng
xác nhận đã chấm xong CAL-A.** CI hiện chỉ kích hoạt với PR có base `main`; các PR
nối tiếp vẫn phải kiểm chứng cục bộ đầy đủ trước khi review theo thứ tự.
