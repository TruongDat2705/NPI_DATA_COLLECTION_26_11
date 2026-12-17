# Phát hành qua SMB, database local cố định

## App Update

Từ mã nguồn 1.1.32, dùng quy trình này thay cho phát hành cặp. Các quy trình
ZIP thủ công và UI/Backend bên dưới chỉ dành cho bản cũ.

**Đổi Python 3.11 sang 3.15:** không chỉ thay ba file hay đổi đường dẫn Python.
App 1.1.31 yêu cầu Python 3.11; phải chuyển App, tooling và Host Manager cùng
nhau, giữ runtime 3.11 để phục hồi, và xác minh cấu hình tự khởi động. Công cụ
chuyển đổi đã publish; operator xác nhận host chạy 1.1.32 sau chuyển đổi. Không
khôi phục database cũ tự động và không sửa Python dùng chung của ứng dụng khác.

**Chuyển đổi 1.1.31 → 1.1.32:** trên server, chạy
`\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\host-tools\Update_NPI_1.1.32.bat`.
Batch tải ZIP đã ghim checksum, kiểm tra host, yêu cầu dừng và thoát Host
Manager, backup, chuyển App/tooling, cập nhật EXE tự khởi động, khởi động lại,
kiểm tra readiness rồi dọn SMB. Không bấm Prepare host. Nếu báo lỗi, giữ màn
hình lỗi và không chạy lại mù quáng. Sau khi hoàn tất, kiểm tra đăng nhập,
request và upload. Gói đã thử trên dữ liệu giả lập Python 3.15; ba module test
lịch sử và restart Python 3.11 thực tế chưa được xác minh.

Rollback của batch chuyển đổi chỉ dành cho lần chuyển đổi đó, không phải rollback
thường lệ sau các bản App tiếp theo. Chỉ thực hiện khi host và Manager đã dừng,
schema còn tương thích và trạng thái migration đã được kiểm tra: chạy cùng batch
với `--rollback`. Tool phục hồi code, tooling, cấu hình Python và EXE Manager cũ,
không phục hồi database. Nếu có lock hoặc journal báo lỗi, dừng để kiểm tra thủ
công; không tự xóa lock.

**Chuyển đổi host một lần trước bản App đầu tiên:** kiểm tra phiên bản thực tế,
Python và dependency trên host. Thử trước trên host tạm. Trong giờ bảo trì,
chờ hết job, dừng host qua Host Manager, xác nhận không còn tiến trình NPI.
Sao lưu và xác minh runtime, trạng thái và bộ công cụ hiện tại. Đồng bộ đúng
ba tệp từ cùng revision đã duyệt, kiểm tra SHA-256 trước khi khởi động lại:
`src/release_packages.py`, `src/web_update_engine.py`, `scripts/host_supervisor.py`.
ZIP Supervisor chỉ chứa script cuối, không thay được hai thư viện. Không chạy
Prepare lại, không ghi đè runtime, cấu hình hay dữ liệu. Kiểm tra phiên bản
đang chạy, readiness, đăng nhập và Check updates. Nếu chuyển đổi thất bại
trước khi cài App, dừng host và phục hồi cả ba tệp đã sao lưu. Sau khi đã
cài App phải giữ bộ đọc App; không tự khôi phục database. Nếu thay script
thủ công, Supervisor có thể hiện Unknown cho tới khi được xác minh qua controller.

**Mỗi lần phát hành được phê duyệt:** dùng đúng Python major/minor, schema và
dependency pins của host. `publish_release.bat --notes "..."` chạy test rồi
tăng patch từ SMB (lần đầu đọc pair cũ). Chỉ phát hành `NPI-App-vX.Y.Z.zip`
và `.zip.sha256`, không ghi đè. `--build-only` đọc SMB nhưng chỉ ghi local.
Chọn **Admin > Updates > Update App** và xác nhận, hoặc dùng `--install` khi
publish, `--install-only` để cài bản đã phát hành. Chạy BAT không tham số
sẽ chạy test và chỉ publish, không tự cài. Host sao lưu trước khi chuyển, thử phục hồi code
tương thích nếu lỗi. Xác minh phiên bản, đăng nhập, tạo request và upload sau restart.

### Các bước phát hành và cập nhật App

1. Kiểm tra host đang chạy và phiên bản hiện tại tại
   `http://10.240.31.112:9172/health/ready`. Kiểm tra code, schema, Python
   major/minor và dependency tương thích với host; không dùng workflow App để
   tự nâng dependency hoặc migrate schema. Báo người dùng về thời gian gián đoạn.
2. Từ project root trên máy dev, publish bản mới:

   ```powershell
   .\publish_release.bat --notes "Describe the release"
   ```

   Publisher chạy test, chọn patch tiếp theo trên SMB và tạo một App ZIP cùng
   SHA-256. Có thể chỉ định `--version X.Y.Z` cho một version mới hoặc dùng
   `--build-only` để chỉ build local. Không ghi đè version đã phát hành; publish
   không tự cài. `--skip-tests` ghi rằng developer đã chạy test trước đó, nên
   không dùng cờ này nếu thực tế chưa chạy test.
3. Đăng nhập web bằng Admin, mở **Updates**, bấm **Check updates**, sau đó
   **Update App** và xác nhận. Chờ job hoàn tất và web kết nối lại; không gửi
   lại yêu cầu khi job đang chạy. Supervisor sao lưu runtime trước khi chuyển
   và app có thể gián đoạn trong lúc restart.
4. Kiểm tra kết quả job và `/health/ready`: `ui` và `backend` phải là version
   mới. Đăng nhập, kiểm tra request và workbook/upload với dữ liệu phù hợp.
   Nếu job lỗi hoặc readiness không đạt, giữ thông báo và log, không retry mù.
   Host có thể thử phục hồi code cũ tương thích; không tự restore database.

Backup cập nhật nằm trong
`C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION\runtime\.npi-supervisor\backups`.
Không chạy lại Prepare host hoặc thay data, storage, config và secret trong một
bản cập nhật thông thường. Việc publish và việc kích hoạt trên host là hai bước
riêng; chỉ ghi nhận đã deploy sau khi kiểm tra thực tế.

**Host riêng:** `publish_release.bat --host-only --notes "..."` chỉ phát hành
Supervisor cho phiên bản App mới nhất trên SMB. Kiểm tra host đang chạy đúng
bản đó và có controller, chọn **Check updates > Manual updates and host packages**,
chọn Supervisor và xác nhận riêng. Không cập nhật Host Manager hay thư viện ổn định.

**Dọn SMB:** chỉ sau khi host kiểm tra thành công bản App mới nhất. Giữ hai
phiên bản theo thứ tự số, lần đầu giữ App và cặp cũ mới nhất đã xác minh.
Chỉ dọn ZIP App/UI/Backend cũ, checksum và JSON pair cũ trong thư mục releases.
Không dọn gói host, backup, cache hoặc dữ liệu. Nếu bản giữ lại không xác minh
được, SMB thay đổi hoặc thiếu quyền xóa, xem cảnh báo trong job/log; lỗi dọn
không rollback App. Kiểm tra quyền xóa của tài khoản chạy host với IT. Không
dùng chung kho với host khác còn phụ thuộc bản cũ. Chỉ publish không dọn SMB.

## Mô hình đã chọn

```text
Dev -> SMB: \\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases\NPI-v1.0.0.zip
                         + NPI-v1.0.0.zip.sha256
                            |
                            v kiểm tra checksum/manifest, copy local
Host: C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION\
      releases\1.0.0\       code và HTML/CSS/JS của version
      data\                 SQLite và secret key hiện có
      config\               thư viện runtime hiện có
      storage\              file upload hiện có
      python_portable\      Python của host
      backups\              backup trước khi chạy version
                            |
                            v
User -> http://10.240.31.112:9172/
```

SMB là kho phát hành, không phải database hoặc web server. Host không chạy
code trực tiếp từ SMB. DB/config/storage không nằm trong thư mục version và
không bị copy đè khi cập nhật. Không phải dời dữ liệu của deployment hiện có:
root runtime mặc định chính là thư mục app cũ.

## Công cụ và giới hạn

- [release_app.py](../scripts/release_app.py): `build`, `stage`, `run` cho
  package tổng format 1; thêm `build-typed`, `stage-typed`,
  `check-typed-pair` cho package UI/Backend format 2.
- [run_smb_release.bat](../run_smb_release.bat): chọn version từ share cố định,
  stage local, yêu cầu xác nhận bảo trì rồi backup/start trên port 9172.
- Version truyền bằng `--version`; manifest `release.json` là thông tin
  version của từng artifact. Chưa có registry hay tự chọn "latest".
- Launcher thủ công format 1 chỉ hỗ trợ release được review là tương thích schema. **Không** tự migrate,
  tự restart sau reboot, tự tắt server cũ hoặc tự rollback.
- Python major/minor và mọi dependency pin phải đúng manifest/requirements.
  Công cụ từ chối dependency khác version; không tự pip-install lên môi
  trường host. Nếu cần đổi dependency, chuẩn bị môi trường riêng và giữ
  môi trường cũ để phục hồi.
- Startup dùng dữ liệu thật nên có thể chạy các schema ensure hiện có;
  operator phải review thay đổi schema trước khi xác nhận. Bản có migration
  không được dùng quy trình "tương thích" này.
- Launcher giữ cửa sổ mở. Ctrl+C dừng release; không có cập nhật tự động
  giữa lúc user đang làm việc.

  ## Package UI/Backend riêng và update qua Admin web

  [Kế hoạch đã duyệt](tasks/plan.md) và [tiến độ](tasks/todo.md).
  Đã có builder/stager/check compatibility, supervisor và Updates trên Admin.
  Đọc [host adoption, backup và rollback](SUPERVISED_UPDATES.md) để bật trên host.
  Workflow format 1 vẫn chạy thủ công được. Không đưa ZIP format 2 vào
  `run_smb_release.bat`; các format không được tự chuyển đổi.

  - UI ZIP chỉ gồm asset allowlist dưới `static`, bắt buộc đủ index/admin/login/register.
  - Backend ZIP chỉ gồm Python dưới `app`, `src` và `server.py`.
    Không chứa `requirements.txt`, static, dữ liệu hoặc stable host tooling
    `src/release_packages.py`, `src/host_control.py`, `src/web_update_engine.py`.
    Runtime bridge/gate `src/supervised_runtime.py`, `src/update_maintenance.py`
    cũng là stable host tooling, không thay qua Backend ZIP.
  - Manifest `release.json`: `format: 2`, `type`, `version`, `files`/SHA-256,
    `sourceRevision`, `workingTreeChanges`, `createdAtUtc`, `python` major/minor,
    `dependencies` canonical exact pins, `dependencyFingerprint`, `schemaId`,
    `compatibleVersions`, `notes`, `tests`. Không có install/migration commands.
  - `compatibleVersions` là danh sách version **của thành phần còn lại**.
    Cả hai chiều phải cho phép nhau; Python và dependency phải khớp host.
    Mọi package phải khai cùng schema ID đã được review/adopt trên host.
    ID chỉ là khai báo tương thích, không chứng minh code không đổi schema.
  - Builder tạo ZIP hoàn chỉnh trong thư mục tạm rồi publish local theo cách
    không ghi đè version, cần filesystem hỗ trợ hard link (ví dụ NTFS).
    Output/cache phải local, không dùng UNC hoặc mapped network drive.
    Copy ZIP và checksum hoàn tất lên SMB theo bước publish ở trên.

  Ví dụ dưới đây dùng version/schema minh họa, **không phải** schema ID hay
  release production đã được adopt. Thay bằng thông tin đã review và test
  UI/API/role/upload/schema trước khi tạo release thật.

  ```powershell
  .\.venv\Scripts\python.exe -m unittest tests.test_typed_releases tests.test_release_app tests.test_runtime_root tests.test_backup_data
  .\.venv\Scripts\python.exe scripts\release_app.py build-typed --type ui --version 1.0.0 --schema-id reviewed-baseline-1 --compatible-version 1.0.0 --notes .\release-notes.txt --tests "Ghi command va ket qua thuc te"
  .\.venv\Scripts\python.exe scripts\release_app.py build-typed --type backend --version 1.0.0 --schema-id reviewed-baseline-1 --compatible-version 1.0.0 --notes .\release-notes.txt --tests "Ghi command va ket qua thuc te"
  .\.venv\Scripts\python.exe scripts\release_app.py stage-typed .\release\NPI-ui-v1.0.0.zip --cache .\releases
  .\.venv\Scripts\python.exe scripts\release_app.py stage-typed .\release\NPI-backend-v1.0.0.zip --cache .\releases
  .\.venv\Scripts\python.exe scripts\release_app.py check-typed-pair .\releases\ui\1.0.0 .\releases\backend\1.0.0 --schema-id reviewed-baseline-1
  ```

  Thêm `--compatible-version` nhiều lần để khai các counterpart đã kiểm thử.
  Ví dụ UI 1.0.1 hỗ trợ Backend 1.0.0 thì Backend 1.0.0 phải đã khai hỗ trợ
  UI 1.0.1; không sửa manifest của bản Backend đã publish. Nếu không có
  khai báo hai chiều, cần phát hành bản Backend mới tương thích.

  Kết quả `STAGED (not running)` hoặc `COMPATIBLE (not running)` chỉ xác nhận
  package/cache hoặc compatibility metadata với Python đang dùng, không khởi
  động app, không kiểm tra schema thực tế và không thay dữ liệu host.
  Typed cache tách `releases\ui\<version>` và `releases\backend\<version>`.
  Version đã stage được revalidate; file/manifest bị sửa hoặc có symlink/junction
  sẽ bị từ chối, không bị copy đè để che lỗi. Sau adoption, Admin chọn version
  trên web để supervisor backup/activate/restart và phục hồi code tương thích
  nếu candidate không khởi động được. Không tự restore DB.

## Một lần chuẩn bị trên host

1. Giữ nguyên app cũ và Python hoạt động. Không copy `.venv` từ máy dev.
2. Copy `run_smb_release.bat` và `scripts\release_app.py` mới vào đúng vị trí
   trong thư mục host. Giữ `scripts\backup_data.py` hiện có.
3. Đảm bảo `data\npi_requests.db`, `data\secret_key.txt`, `config`, `storage`
   tồn tại. Script không tạo DB trắng và không tự đổi secret.
4. Tài khoản Windows chạy host phải đọc được share. Quyền trên máy dev
   không chứng minh quyền của host hoặc user khác.
5. Dành quyền ghi thư mục `releases` trên SMB cho người phát hành; user
   thường chỉ cần web. Checksum phát hiện hỏng/khác file, **không** xác thực
   người phát hành nếu ai đó có thể thay cả ZIP và checksum. Với yêu cầu
   mạnh hơn cần chữ ký artifact hoặc checksum gửi qua kênh tin cậy.
6. Bảo vệ quyền đọc `data`, `backups` và secret; không share database hoặc
   secret cho user. Backup key nằm cạnh backup ZIP, không nằm trong release.

## Dev tạo release

Chạy tests liên quan trước. Viết release notes nêu thay đổi, tương thích
schema, dependency, rollback và kết quả kiểm thử. Không ghi "tests passed"
nếu chưa chạy. Ví dụ dưới đây dùng version minh họa, chưa có bản production
1.0.0 được phát hành bởi task này:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_release_app tests.test_runtime_root tests.test_backup_data
.\.venv\Scripts\python.exe scripts\release_app.py build --version 1.0.0 --notes .\release-notes.txt --tests "unittest release/runtime/backup: passed"
```

Builder đóng gói `server.py`, `requirements.txt` và các file code/asset được
allowlist dưới `app`, `src`, `static`. Không chứa data/config/storage, secret,
Python, docs demo, desktop client hoặc backup. Notes, test results, revision,
dirty-tree status và file hashes nằm trong manifest. Các file asset mới ngoài
allowlist cần được review và bổ sung, không ZIP toàn bộ checkout.

Kết quả: `release\NPI-v1.0.0.zip` và `.zip.sha256`. Không ghi đè version đã có.
Copy cả hai vào SMB, checksum sau cùng:

```powershell
$share = '\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases'
# Tạo thư mục releases một lần nếu chưa có và bạn có quyền.
New-Item -ItemType Directory -Path $share -Force
# overwrite=false: refuse an existing version, including concurrent publishers.
[IO.File]::Copy((Resolve-Path .\release\NPI-v1.0.0.zip).Path, (Join-Path $share 'NPI-v1.0.0.zip'), $false)
[IO.File]::Copy((Resolve-Path .\release\NPI-v1.0.0.zip.sha256).Path, (Join-Path $share 'NPI-v1.0.0.zip.sha256'), $false)
```

Không thay version cũ; checksum phải copy sau cùng và chỉ công bố release
khi cả hai file đã hoàn tất. Giữ notes/checksum trong bàn giao release.

## Operator cập nhật

1. Thông báo maintenance, xác nhận candidate được test trên dữ liệu riêng.
2. Trên host, từ thư mục app cũ:

   ```powershell
   .\run_smb_release.bat 1.0.0
   ```

3. Script stage trước; nếu checksum/path/manifest sai sẽ dừng và không
   thay runtime. Version cache đã có chỉ được reuse khi nội dung khớp.
4. Dừng app cũ bằng Ctrl+C và đợi process thoát. Xác nhận không có writer
   khác vào runtime. Nhập `YES` khi script hỏi.
5. Script kiểm tra DB local, dependency, port, tạo lock cho host; backup
   database/config/storage bằng SQLite backup API, verify backup, sao lưu
   secret riêng. Sau đó mới chạy candidate.
6. Chỉ dòng `READY: v1.0.0 ...` chứng minh `/login` HTTP 200 và header
   `X-NPI-Release` khớp version. Tiếp tục smoke-test đăng nhập, tạo request,
   upload, template và quyền role bằng record kiểm thử đã thống nhất.
7. Giữ cửa sổ mở. Sau cập nhật UI nhấn Ctrl+F5. Ghi nhận version và backup
   path. Chuyển backup tới nơi bảo vệ/off-host theo chính sách tổ chức.

Mỗi lần chạy tạo backup mới; cần theo dõi dung lượng và retention.
Không có claim uptime hay hiệu năng chỉ từ readiness check.

## Dừng hoặc quay lại version cũ

Dừng version mới bằng Ctrl+C. Nếu schema và dependency còn tương thích:

```powershell
.\python_portable\python.exe scripts\release_app.py run 1.0.0 --cache .\releases --runtime . --host 10.240.31.112 --port 9172 --confirm-reviewed
```

Chọn đúng version cũ đã stage; dùng `.venv\Scripts\python.exe` nếu đó là
môi trường tương thích. Không restore database cũ khi đã có user ghi dữ liệu
mới. Nếu schema thay đổi, dùng kế hoạch recovery được review riêng.

Host lock `.npi-host.lock` ngăn hai launcher cùng runtime. Nếu cửa sổ bị
kill/reboot có thể còn lock: kiểm tra PID trong lock, process và port đã dừng
trước khi xóa **đúng file lock**. Không tự xóa lock hoặc kill process theo tên.

## Phạm vi kiểm chứng

Tests local bao phủ package loại trừ dữ liệu, checksum/path safety, cache
immutability, dependency mismatch, occupied port, failed startup, backup và
runtime-root wiring. Đã chạy app thực từ hai bản stage với runtime dùng thử
riêng. Đã thử publish ZIP/checksum và stage từ share SMB thật bằng file giả
lập; thư mục thử đã được dọn. Chưa cập nhật host 10.240.31.112 hay phát hành production lên SMB.
Không tự động chuyển account/data đang chạy.
