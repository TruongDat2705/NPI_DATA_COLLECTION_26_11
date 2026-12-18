# Project Context

## 2026-12-17: App 1.1.32 (source only)

Use [App Update](SMB_RELEASES.md#app-update) instead of publishing pairs. One
App ZIP, a separate explicit supervisor channel, and host-side retention after
verified startup. Existing hosts need the one-time tooling transition first.
The internal pair protocol remains for Host Manager, previous deployments and recovery.

[Mục lục tài liệu](README.md). Các đường dẫn code và lệnh bên dưới tính từ
project root, không phải từ thư mục `docs/`.

> Tài liệu bàn giao nhanh cho các phiên phát triển mới. Đọc file này trước khi
> bắt đầu để nắm mục đích, kiến trúc, luồng nghiệp vụ và cách kiểm tra project;
> chỉ mở thêm mã nguồn liên quan trực tiếp đến yêu cầu đang làm. File này là
> bản tổng quan, không thay thế việc kiểm tra implementation cụ thể trước khi sửa.
>
> Sau mỗi công việc hoàn tất trong project, cập nhật file này trước khi bàn giao.
> Ghi ngắn gọn phần đã thay đổi, kết quả kiểm tra và việc còn vướng nếu có.
> Với phiên bản phát hành, ghi trạng thái và checksum trong VERSION_TRACKING.md.

## Bàn giao ngày 2026-12-18

- **Mã nguồn:** repository chính thức `TruongDat2705/NPI_DATA_COLLECTION_26_11`,
  nhánh `main`, đã đồng bộ qua `2df864a` (`App Update` một ZIP, Python `3.15`
  & `pillow==13.0.0`), `bfc5a29` (Review/Timeline UI), `4885d9c`/`2a01192`
  (`v1.1.34`), `2cc87e8`/`597d0d8` (`v1.1.35`) và `fc4afa5`
  ([VERSION](../VERSION) `1.1.36`).
- **Thay đổi trong đợt này (`v1.1.34`–`v1.1.36`):**
  - Đảo **Review Request** lên trên **Request Timeline** kèm khung cuộn
    `.request-timeline-list` (`max-height: 288px`, ~6 hoạt động) trong
    `static/js/combined-requests.js`, `static/js/request-details.js` và
    `static/css/product-refresh.css`.
  - Tách cột **Create date** sang bên trái **Due date** trong bảng Requests và
    hiển thị thêm dòng `Laserscribe` / các trường mở rộng theo công đoạn
    (`extra_fields` + `extra_field_labels` qua `workspaceExtraFieldEntries`)
    ở ô **Request / product** (`static/js/workspace-requests.js`) và chi tiết
    standalone request (`static/js/request-details.js`).
  - Sắp xếp lại bố cục gọn và đồng bộ giữa Main App và **Admin Console**
    (`static/css/product-refresh.css`, góc bo nhẹ `5px`–`10px`, topbar
    `54px`, thẻ KPI dạng ngang, `thead` sticky cho bảng Requests, lưới 2 cột
    cho 4 khối Data Requirement Management); thêm thanh nhảy nhanh theo công
    đoạn hiển thị tên Operator (`static/js/combined-requests.js`), bỏ thanh
    tiến trình 4 bước và ẩn badge tên template cạnh file upload
    (`static/js/submissions.js`) cũng như cạnh tiêu đề công đoạn, giữ nguyên
    toàn bộ tính năng và luồng nghiệp vụ.
- **Các thay đổi nghiệp vụ trước đó (`v1.1.25` → `v1.1.31`):**
  - Nộp từng process riêng lẻ trong request; Owner xem và duyệt/trả lại được
    ngay từng process đã nộp.
  - **Show Data Analysis** tự nhận diện bảng dữ liệu và vẽ biểu đồ X-Y cho
    các template Excel (kể cả template trống data chỉ có metadata).
  - Bảng **Requests** của Operator lọc theo trạng thái process được giao cho
    chính tài khoản đó và hiển thị tên process kèm **Status**, **Priority** và
    **Due Date** cho tất cả các process được giao.
  - Owner bình luận trực tiếp trên file đã nộp
    (`POST /api/submissions/<sid>/comments`) kèm thông báo tới Operator; giữ
    khối gập **`Previous File Comments (N)`** với nút **Preview** chỉ đọc cho
    file cũ đã gỡ có bình luận (RBAC chặt cho Admin, Owner sở hữu request,
    Operator được giao đúng process; chặn download/analysis/comment trên file
    `REMOVED`).
  - Operator được giao và Admin có thể chỉnh sửa file sau khi nộp
    (Add / Replace / Delete) khi process còn ở `PENDING_REVIEW`, hiển thị
    thời gian cập nhật gần nhất bên cạnh tên người upload.
  - **Operator Notes** và **Process Notes** (Owner) hỗ trợ nhiều ghi chú nối
    tiếp (Edit từng ghi chú + Add Note bên dưới kèm timestamp, không đổi schema
    SQLite).
  - Admin **User Management → All Accounts** có bộ lọc theo **Role**; khung
    **Assigned Operators** gọn có thanh cuộn dọc; tinh chỉnh giao diện theo
    luồng công việc (stepper 4 bước, thu gọn khoảng trống giữa các khung, tăng
    cỡ chữ Process Note và Owner file comment, ẩn nhãn `Pending` trên UI cạnh
    tên template nhưng giữ matching backend, đưa nút **Manage Templates** vào
    khung `Process Templates`, chuyển nhãn `File required` + nút `Update` sang
    bên phải).
- **Môi trường dev & kiểm thử:**
  - `.venv` local đã nâng cấp lên **Python 3.15.3** (`requirements.txt`:
    `argon2-cffi==25.1.0`, `Flask==3.1.3`, `Flask-Login==0.6.3`,
    `openpyxl==3.1.5`, `pillow==13.0.0`, `waitress==3.0.2`).
  - Kết quả kiểm thử trước publish `1.1.36` trên `.venv` Python `3.15.3`:
    `tests.test_typed_releases`, `tests.test_release_app`,
    `tests.test_owner_catalog_and_groups`, `tests.test_request_group_creation`,
    `tests.test_request_group_progress`, `tests.test_submission_workflow`,
    `tests.test_role_access` đạt **81** tests `OK` (`skipped=1`);
    `node --check` sạch và `node --test tests\*.js` đạt **85/85 PASS**. Full
    Python unittest discovery và `bandit` chưa chạy trong phiên này.
- **Local runtime & phát hành:**
  - Local test server `127.0.0.1:9173` và prototype `9174` đã dừng, thư mục
    test tạm đã dọn. Giữ nguyên hai file chưa track `Data Collection
    Workflow.pptx`, `Workflow of Data Collection APP.pptx`, prototype
    `docs/demos/npi-redesign-prototype.html` và file local-only
    `PROJECT_CONTEXT.md`.
  - Theo [Version Tracking](VERSION_TRACKING.md), `App 1.1.34` được quan sát
    hiển thị trên ảnh chụp host của operator; `App 1.1.35` và `App 1.1.36`
    (SHA-256
    `26809e50966a4a4d2a4fec016c4694f831ace838862ddec42697fead9038cf9f`) đã
    publish lên SMB và đọc lại khớp checksum + catalog (`recommendation: 1.1.36`),
    **chưa xác nhận cài lên production host**. Chỉ đóng gói/publish khi người
    dùng yêu cầu rõ `"publish"`.
- **Hướng dẫn trước khi phát hành/cập nhật host:** đọc
  [App Update](SMB_RELEASES.md#app-update),
  [Deployment Requirements](DEPLOYMENT_REQUIREMENTS.md),
  [Developer release runbook](PROJECT_GUIDE.md#developer-handoff-and-release-procedure)
  và [Supervised Updates](SUPERVISED_UPDATES.md). Publish không tự cài lên
  host; giữ nguyên runtime data, secret và schema migration safeguards.

Khi sửa **Requests** hoặc **Request details**, bắt đầu từ
[`combined-requests.js`](../static/js/combined-requests.js),
[`workspace-requests.js`](../static/js/workspace-requests.js) và
[`product-refresh.css`](../static/css/product-refresh.css). Hàng chờ theo phân
công lấy từ [`dashboard.py`](../app/routes/dashboard.py). Quyền xem và upload
file đi qua [`submissions.py`](../app/routes/submissions.py) và
[`activity.py`](../src/activity.py). Xem [mục 11](#11-nộp-request-theo-phân-công-từng-process-2026-12-09)
để biết chi tiết UI đã chốt.

## 1. Sản phẩm

NPI Data Collection Request System là ứng dụng web nội bộ chạy trên Windows,
dùng để quản lý yêu cầu thu thập dữ liệu NPI theo Product/Process, luân chuyển
workbook Excel giữa Project Owner và Operator, và cho phép Administrator quản
trị tài khoản cùng dữ liệu hệ thống. Có thể chạy trên máy chủ trong mạng LAN;
đây không phải cấu hình dành cho public Internet.

Ngôn ngữ giao diện/chính: tiếng Anh. Người dùng yêu cầu thay đổi thường bằng
tiếng Việt. Luôn giữ nguyên hành vi và quyền truy cập theo role nếu yêu cầu
không nói rõ cần thay đổi.

## 2. Công nghệ và chạy ứng dụng

- Backend: Python, Flask, Flask-Login; các endpoint được tổ chức theo Flask
  blueprints. SQLite là database; `openpyxl` xử lý workbook.
- Frontend: HTML/CSS/JavaScript thuần, không có frontend bundler. Tauri có
  `package.json` riêng cho thử nghiệm desktop, chưa dùng trong build phát hành.
  JavaScript của trang chính là các classic scripts dùng chung state và nạp
  theo thứ tự trong `static/index.html`.
- Server: Waitress; mặc định cổng `9172`, chỉ bind `127.0.0.1`, mặc định 24
  threads (`NPI_SERVER_THREADS` để điều chỉnh). Mặc định chỉ loopback; chạy
  `run_lan_http.bat` để bật LAN HTTP có chủ đích, bind một private IP cụ thể
  và tắt Secure flag của session cookie trong process đó.
- Chạy tại repo root: `.venv\Scripts\python.exe server.py` hoặc
  `run_demo.bat`. Cài dependencies bằng `python -m pip install -r requirements.txt`.
- Python tests: `python -m unittest ...` hoặc pytest nếu cần. JavaScript tests:
  `node tests\<test_file>.js`. Dùng đúng test nhỏ nhất bao phủ thay đổi; các
  test JS chạy trực tiếp bằng Node.
- Git repository chính thức (`origin`, nhánh `main`):
  `https://github.com/TruongDat2705/NPI_DATA_COLLECTION_26_11.git` — mọi thao
  tác `git commit` / `git push` đều thực hiện lên remote này.

## 3. Cấu trúc và điểm bắt đầu để tra cứu

### Triển khai và bàn giao cho dev

- Server: `http://10.240.31.112:9172/`. Deployment cũ tại
  `C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION` dùng `deploy_server.bat`.
  Deployment mới dùng full ZIP offline, `start_host.bat` và runtime riêng;
  không suy đoán thư mục giải nén thực tế trên host.
  Giữ console mở; chưa có service/autostart sau reboot. Không tự đổi cổng.
- **Bàn giao 2026-11-30:** người dùng chọn cài mới hoàn toàn và xác nhận
  thử update thành công. Baseline UI/Backend `1.0.0`; gói UI `1.0.1` có
  nhãn version đã publish lên SMB. Pair mục tiêu sau update:
  **UI `1.0.1` / Backend `1.0.0`**. Đây là xác nhận của người dùng,
  không phải agent đăng nhập kiểm tra trực tiếp production.
  Đọc [ghi chú phát triển tiếp](SUPERVISED_UPDATES.md#developer-handoff-2026-11-30)
  và [release UI 1.0.1](UI_RELEASE_1_0_1.md) trước khi tạo version mới.
- Operator không có quyền admin. Script dùng Python có sẵn hoặc Python
  portable; không copy `.venv` từ máy dev. Nếu chính sách chặn chạy chương
  trình hoặc mạng chặn cổng, cần IT hỗ trợ, không tìm cách vượt chính sách.
- Dev/AI phải đọc [quy trình release và cập nhật](PROJECT_GUIDE.md#developer-handoff-and-release-procedure)
  và [yêu cầu deployment](DEPLOYMENT_REQUIREMENTS.md)
  trước khi đóng gói hoặc thay đổi triển khai.
- Đã có startup script, backup/verify/restore và [quy trình SMB release](SMB_RELEASES.md):
  builder ZIP theo version, stage code về local, launcher dùng runtime root
  cố định và header kiểm tra release. Chưa có migration, database restore,
  dependency upgrade tự động hay service. Không dùng SQLite WAL trên SMB.
- Đã có `build-typed`/`stage-typed`/`check-typed-pair` cho UI/Backend riêng.
  Đã có [supervisor và Updates trên Admin](SUPERVISED_UPDATES.md), backup trước
  activation và phục hồi code tương thích. Cần adoption một lần trên host,
  console giữ mở; không tự khởi động sau reboot hoặc restore DB.
  Không dùng format-1 launcher để chạy typed package.
- SMB mặc định mới: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
  Host hiện có cần cập nhật stable supervisor tooling; không tự chuyển ZIP cũ.
- Gói offline local `NPI-smb-share-update-v1.0.4.zip` nâng pair UI 1.0.3 /
  Backend 1.0.2 lên UI 1.0.4 / Backend 1.0.3 và vá supervisor đã cài bản
  timeout. SHA-256 `a1c5676587c6b271779463d03713603246f004a905e86cf670255b661fd400ff`.
  Đã kiểm thử ZIP với portable host, đăng nhập Admin, status, rollback và dữ
  liệu giả lập; chưa publish SMB. Hướng dẫn:
  [SMB share update](SMB_SHARE_UPDATE_1_0_4.md).
- State và manifest host trước đây xác nhận cặp 1.1.1 / 1.1.1; operator sau đó
  chuẩn bị tới 1.1.2. Ngày 2026-12-02 health endpoint báo 1.1.4 / 1.1.4.
  Manager 1.0.4, controller 1.0.0 và supervisor 1.0.1 đã publish; version
  những thành phần này trên host chưa kiểm tra độc lập. Xem [version hiện tại](VERSION_TRACKING.md) và
  [quy trình supervisor](SUPERVISOR_WEB_RELEASE_114.md).
- Mục tiêu phát hành: ZIP code theo version, manifest/checksum, kiểm thử,
  backup nhất quán trước cập nhật, downtime có thông báo và rollback tương
  thích schema. `NPI_App.zip` là client desktop, không phải ZIP cập nhật server.
- Không đưa dữ liệu hoặc secret của dev lên production; giữ nguyên `data/`,
  `storage/`, `config/`, tài khoản và secret key server. Test phải dùng dữ liệu
  riêng. Thay đổi dependency phải cài đúng phiên bản pin; kiểm tra import của
  launcher hiện tại không phát hiện được mọi thay đổi phiên bản.
- Backup utility chỉ đóng gói database, `config/`, `storage/`; cần lưu secret,
  cấu hình môi trường, code và dependency riêng. Không khôi phục database cũ
  tự động sau khi người dùng đã ghi dữ liệu mới.

| Đường dẫn | Trách nhiệm |
|---|---|
| `server.py` | Tạo Flask app và khởi động Waitress. |
| `deploy_server.bat` | Chuẩn bị Python/dependencies và chạy server LAN; chưa phải updater ZIP. |
| `scripts/release_app.py`, `run_smb_release.bat` | Build/stage/run version từ SMB, DB/config/storage giữ ở runtime local. |
| `scripts/host_supervisor.py`, `run_supervised_host.bat` | Adopt UI/Backend baseline; Admin check/update, drain/backup/restart và phục hồi code tương thích. |
| `scripts/host_controller.py`, `scripts/install_supervisor_controller.py` | Controller ổn định và bootstrap một lần để cập nhật supervisor qua Admin web. |
| `scripts/build_host_bundle.py`, `scripts/install_fresh_host.py`, `start_host.bat` | Full ZIP offline cài mới: Python portable, baseline, Admin và runtime mới; không import dữ liệu cũ. |
| `static/js/app-version.js` | Nhãn UI đã load và Backend host báo; không hardcode version trong giao diện. |
| `.github/instructions/deployment.instructions.md` | Rule version, đóng gói, bảo toàn dữ liệu, kiểm thử và rollback. |
| `docs/` | Nguồn tài liệu chung cho dev và AI; bắt đầu tại `docs/README.md`. |
| `app/__init__.py` | App factory, cấu hình, khởi tạo và đăng ký blueprints. |
| `app/routes/` | HTTP endpoints theo domain: auth, admin, requests, request groups, submissions, requirements, notifications, tickets, dashboard. |
| `app/models.py`, `app/extensions.py`, `app/decorators.py` | Models, extensions và tiện ích/guard dùng chung. |
| `src/database.py` | Kết nối và khởi tạo schema SQLite. |
| `src/*_engine.py` | Logic nghiệp vụ/domain cho requests, submissions, requirements và process templates. |
| `src/activity.py`, `src/session_management.py`, `src/account_deletion.py` | Activity/audit, phiên đăng nhập và xóa/anonymize account. |
| `static/index.html` | Shell trang ứng dụng chính, điều hướng, dialogs và thứ tự nạp frontend scripts. |
| `static/admin.html`, `static/login.html`, `static/register.html` | Shell các trang admin, login và đăng ký. |
| `static/js/index-state.js`, `static/js/index-core.js` | State dùng chung và khởi tạo/logic nền trang chính. |
| `static/js/` | UI và workflow frontend: dashboard, requirements, request builder/list/details, submissions, analysis, templates, notifications và admin. |
| `static/css/`, `static/app-theme.css` | CSS nền/override theo trang và theme dùng chung. CSS nạp sau có thể ghi đè CSS nạp trước. |
| `tests/` | Regression tests Python và JavaScript. |
| `scripts/` | Công cụ vận hành, bao gồm backup/verify/restore dữ liệu. |
| `config/`, `storage/`, `data/` | Runtime libraries, workbook tải lên và SQLite database. Cần giữ đúng vị trí tương đối khi chạy/đóng gói. |
| `launcher.py`, `build_launcher.bat`, `Open_NPI_App.bat` | Windows desktop launcher, đóng gói và mở ứng dụng. |

`docs/PROJECT_GUIDE.md` là hướng dẫn chi tiết hơn về triển khai LAN, format workbook, account,
backup và các hành vi nghiệp vụ. Chỉ đọc các phần cần cho task; không cần quét
toàn bộ repository để bắt đầu.

## 4. Người dùng và nghiệp vụ chính

### Roles

- **ADMIN**: duyệt tài khoản và account-change requests, quản lý user/tickets,
  Product Library/Data Requirement libraries, Process Templates, audit history
  và các thao tác quản trị.
- **OWNER** (Project Owner): tìm requirement theo product/process, lập request,
  theo dõi tiến độ và duyệt/reject submission.
- **OPERATOR**: nhận request, tải template nếu có, upload workbook hoàn thành
  để Owner review.

Account đăng ký ban đầu ở trạng thái pending; Admin phê duyệt và gán role.
ADMIN không được đăng ký công khai; Admin hiện tại promote user đang hoạt động.
User có thể đổi password; profile changes của non-admin và yêu cầu xóa account
cần Admin review. Admin có thể cập nhật profile của chính mình trực tiếp.

### Request và workbook

- Owner tạo request qua một luồng duy nhất ở nút **Create Request**. Luồng này
  tạo một request group; Owner chọn nhiều process/data items và có thể gán một
  hoặc nhiều Operator bằng checkbox. Mỗi process giữ danh sách item và
  tiến độ/review riêng; trạng thái từng process là có thẩm quyền. Không dùng
  luồng tạo request đơn lẻ trên giao diện Owner.
- Operator upload `.xlsx` hoặc `.xlsm`; các submission versions được giữ để
  truy vết. Owner có thể xem workbook preview hoặc tải file gốc, sau đó approve
  hoặc reject. Các thao tác workflow cần bảo toàn kiểm soát stale/concurrent
  update trong SQLite, tránh ghi đè thay đổi từ thiết bị khác.
- Admin quản lý Product Library và Data Requirement workbook riêng theo product,
  cùng các Process Excel Templates.
- Analysis đọc `_AnalysisConfig` (hỗ trợ `_TemplateConfig` cũ), dùng X columns
  làm hierarchy, Y columns làm phép đo và bỏ qua IGNORE. Các công cụ gồm biểu
  đồ/thống kê chất lượng như trend, histogram, box plot, capability, Pareto,
  I-MR; có export CSV.

### Hoạt động bổ trợ

- In-app notifications, request/ticket counts và audit/activity history.
- Owner/Operator gửi Request Ticket cho Admin và xem phản hồi.
- Profile dialog, đổi mật khẩu, account-change/deletion requests.
- Admin dashboard, CSV report và các trang quản lý library/template.

## 5. Hành vi giao diện hiện tại đáng lưu ý

- Trang chính được dùng bởi cả ba role; UI theo role được điều chỉnh trong
  frontend nhưng quyền thật phải tiếp tục được xác thực ở backend/API.
- `static/js/index-state.js` định nghĩa `E` để HTML-escape giá trị và `J` để
  serialize chuỗi JavaScript dùng trong inline handler; không đưa dữ liệu
  không tin cậy trực tiếp vào `innerHTML`, HTML attribute hoặc JavaScript.
- Thanh account trên `static/index.html`: bấm tên account/role mở dropdown gồm
  My Profile, Notifications, Log Out; Admin Console chỉ hiện cho ADMIN.
  Notifications vẫn dùng notification panel riêng bên trong dropdown.
- CSS desktop/reference của trang chính được scope bằng `body:has(#mainNavigation)`.
  Kiểm tra cascade khi sửa UI vì stylesheet cuối có thể ghi đè style trước đó.
- `static/index.html` nạp scripts theo thứ tự; nếu thêm hàm/script, kiểm tra
  thứ tự khai báo và các global đang dùng trước khi đổi cấu trúc.

## 6. Kiểm tra và thay đổi code

- Sau sửa frontend: chạy `node --check static\js\<file>.js` và test JS liên quan.
- Sau sửa backend: chạy unittest/pytest phù hợp. Các nhóm test quan trọng hiện có
  bao gồm role access, submission/workflow, request concurrency, combined request,
  notification reminders, backup/restore, analysis/export và UI JS.
- `README.md` có một lệnh nhóm Python regression cùng các lệnh JS cho analysis
  và QC tools. Ưu tiên test tập trung trước; mở rộng suite nếu test liên quan lỗi.
- Giữ thay đổi nhỏ, theo conventions hiện tại. Trước khi sửa workflow, tìm route
  cùng engine/service của domain; không nhét nghiệp vụ vào frontend.
- Không đưa credentials/secrets vào repo. Khi thay đổi logic liên quan quyền,
  kiểm tra cả API backend lẫn UI; ẩn nút trên frontend không phải authorization.

## 7. Dữ liệu runtime và lưu ý môi trường

- Cẩn trọng với `data/npi_requests.db`, file `-wal`/`-shm`, workbook trong
  `storage/` và thư viện trong `config/`: đây là dữ liệu chạy thực tế/local,
  không phải file test để xóa hoặc reset tùy tiện.
- Không sửa/xóa dữ liệu runtime, build lại executable, cài dependencies hoặc
  thay đổi cấu hình triển khai trừ khi task cần.
- `NPI_URL.txt`, database, uploaded workbooks, `.venv`, EXE/ZIP có thể chứa cấu
  hình hoặc dữ liệu local; không đọc/đưa nội dung nhạy cảm vào tài liệu.
- Session cookie mặc định dùng `Secure`, `HttpOnly`, `SameSite=Lax`. Chỉ khi
  host chủ động chạy `run_lan_http.bat`, Secure flag bị tắt để HTTP session hoạt
  động. HTTP LAN truyền thông tin đăng nhập và cookie không mã hóa; chỉ dùng
  trên LAN tin cậy, không expose ra Internet.
- Python launcher chấp nhận URL HTTP LAN. Host chỉ cho bind private IP
  khi có `NPI_ALLOW_INSECURE_LAN_HTTP=1`, từ chối wildcard/public IP; firewall
  cần được giới hạn vào Private profile và local subnet.

## 8. Snapshot thay đổi gần đây

Các thay đổi gần đây gồm:

- Frontend account menu: các action tài khoản nằm trong dropdown mở bằng tên
  account cho mọi role; Admin Console chỉ dành cho Admin. UI desktop/theme,
  notification, process document owner upload/operator download cũng có thay đổi
  cục bộ cần giữ nguyên khi làm task khác.
- Bảo mật: `E` escape HTML và `J` serialize JavaScript literal. Workbook
  preview escape filename/sheet/header/cell. API kiểm tra Operator tham gia
  Request khi xem, phân tích, tải hoặc upload file, và kiểm tra phân công
  cấp Request khi gửi duyệt.
- Mạng: mặc định Waitress loopback-only và cookie Secure. LAN HTTP chỉ bật có
  chủ đích qua `run_lan_http.bat`; cảnh báo bảo mật nằm trong README.
- Regression checks gần nhất: `python -m unittest tests.test_submission_access
  tests.test_submission_workflow tests.test_role_access tests.test_server
  tests.test_launcher_startup`; `node tests\test_frontend_escape.js`,
  JS syntax checks cho các script đã sửa, `tests\test_analysis_export.js`,
  `tests\test_qc_tools.js`, `tests\test_requirement_process_documents.js`,
  và `git diff --check`.

Worktree có thể có SQLite database/WAL, uploaded process documents/submissions,
PyInstaller EXE và Python bytecode thay đổi cục bộ. Không stage dữ liệu người
dùng/runtime, cache hoặc binary build trừ khi có yêu cầu riêng; xem `git status`
trước khi commit.

## 9. Combined Request IDs và notifications (2026-11-05)

- Combined Request mới dùng ID có dạng `REQ-YYYYMMDD-<10 ký tự hex viết hoa>`;
  request đơn lẻ bên trong vẫn có ID riêng dạng `REQ-YYYYMMDD-<6 ký tự hex>`.
  Các group cũ có ID `GRP-...` vẫn được lưu trong database và tiếp tục hoạt động;
  không đổi ID dữ liệu cũ.
- Notification cho các thao tác trên Combined Request được tạo ở cấp group,
  lưu group ID trong `notifications.request_id`, và mô tả số lượng process thay
  vì tạo một notification riêng theo từng process. Bao gồm tạo group, gửi các
  submission của group để review, Owner review/reject group, và nhắc Owner review.
- API notification phân giải notification gắn với request con sang
  `request_group_id`; khi người dùng mở notification thuộc Combined Request,
  frontend mở toàn bộ Combined Request thay vì chi tiết riêng của một process.
- Khi thêm notification mới cho workflow group, giữ group ID làm đích và tránh
  tạo một bản ghi cho mỗi child request. Notification cho request độc lập vẫn
  dùng request ID đơn như trước.
- Các thay đổi nền tảng gần đây vẫn cần giữ nguyên: account menu theo role,
  escaping HTML/JavaScript ở frontend, kiểm tra quyền Operator được phân công ở
  backend, và backend Waitress mặc định chỉ bind loopback. Có thể chủ động bật
  LAN HTTP trực tiếp bằng `run_lan_http.bat`; chỉ dùng trên mạng LAN tin cậy vì
  thông tin đăng nhập và cookie không được mã hóa.
- Kiểm tra tập trung cho các thay đổi Combined Request/notification:
  `python -m unittest tests.test_request_group_creation tests.test_request_group_progress tests.test_notification_reminders`
  và `node tests\test_notification_panel.js`; kiểm tra cú pháp frontend bằng
  `node --check static\js\<file>.js`.

## 10. Owner Create Request và Operator assignment (2026-11-06)

- Owner chỉ sử dụng một luồng tạo request qua nút **Create Request**; đây là
  request group chứa một hoặc nhiều process, không còn luồng request đơn riêng
  trên UI.
- Trong form này, **Assigned Operators** là danh sách checkbox và hỗ trợ chọn
  nhiều Operator. Frontend gửi `assignedOperatorUserIds` tới
  `POST /api/request-groups`; backend lưu phân công group/child request và
  authorization của các Operator được giữ nguyên.
- Khi sửa luồng tạo request Owner, cập nhật form group này thay vì khôi phục
  request đơn hoặc dropdown Operator. Regression tests liên quan:
  `python -m unittest tests.test_request_group_creation`; kiểm tra cú pháp
  `node --check static\js\combined-requests.js`.

## 11. Nộp toàn bộ Request (2026-12-10)

- Operator được giao ít nhất một process trong Request có thể xem template,
  xem file và upload cho các process trong cùng Request. Mục **Assigned**
  hiển thị người được giao process. Mỗi file ghi **Uploaded by** theo tài
  khoản thực sự upload.
- Một Operator tham gia bấm **Submit Request** để gửi tất cả process còn
  mở và file đang hoạt động của các process yêu cầu Excel. Nếu cần Excel,
  Request cần ít nhất một file. Khi còn process thiếu file, hộp xác nhận
  báo rõ trước khi gửi. Owner nhận một thông báo và có thể duyệt cả Request.
- Request đã nộp một phần từ phiên bản cũ có thể hoàn tất bằng cùng nút.
  Hàng chờ và nhắc hạn Operator vẫn dựa trên phân công từng process.
- Đã kiểm tra trên Edge với hai Operator. Một người upload, người còn lại
  gửi toàn bộ Request và Owner có thể duyệt ngay. 79 test JavaScript và
  55 test Python liên quan pass. Đã xóa Request mẫu `REQ-20261210-7404380305`
  khỏi runtime test sau khi tạo và kiểm tra bản sao lưu.
- Sau khi khôi phục quyền upload chéo, 41 test Python liên quan và 77 test
  JavaScript pass. Trên Edge, Operator xem template và upload cho process của
  đồng nghiệp, file hiện đúng người upload, rồi người được giao nộp để Owner
  duyệt. Kiểm thử dùng gói giải nén. Supervisor thử nghiệm xác nhận
  UI/Backend 1.1.22, schema SQLite khớp commit gốc.
- Cặp 1.1.22 là bản dự kiến, đóng gói cục bộ tại
  `release/candidate-1.1.22-collaboration` từ `e0a2e52` cùng các thay đổi local. Chưa xác
  minh lại phiên bản đang chạy vì máy kiểm thử chưa truy cập được host và
  SMB. Chưa publish hoặc cài trên host. Xem [nhật ký phiên bản](VERSION_TRACKING.md#bản-kiểm-thử-local).

### Giao diện hiện tại

- Bản thử màu local dùng navy cho điều hướng, xanh dương cho thao tác chính
  và công việc đang mở, vàng hổ phách cho chờ duyệt, xanh lá cho đã duyệt,
  đỏ cho quá hạn/trả lại và xám cho đã hủy. Overview, bảng Requests, chi tiết
  process và nhãn nhận diện template dùng chung màu trạng thái. CSS chung
  áp dụng cho Login/Register/Admin. Edge đã kiểm tra ở 1440/390 px trên
  runtime thử, Admin dùng shell/renderer với tài khoản giả lập. Các cặp
  chữ/nền được đo đạt 4,5:1, focus trên sidebar đạt 3:1. 79 test JavaScript
  pass. Chưa đóng gói hoặc phát hành bản thử màu.
- Màn **Requests** bắt đầu bằng bộ lọc và bảng. Bảng có tên cho trình đọc
  màn hình. **Refresh** nằm cạnh **Clear filters**. Trong **More filters**,
  ô **Assigned Operator** chỉ hiện cho Owner và Admin.
- Bộ chọn Sort thêm **Due date · latest** và **Priority · lowest**.
  Request chưa có hạn hoặc mức ưu tiên được xếp cuối. Đã kiểm tra thứ tự
  và giữ lựa chọn sau Refresh trên Edge với dữ liệu giả lập. 11 kiểm thử
  JavaScript liên quan pass, kiểm tra cú pháp và `git diff --check` đạt.
- **Needs your attention** ở Overview của Operator chỉ đếm và hiện các
  process được giao cho tài khoản đang đăng nhập, kể cả khi cùng được giao
  với Operator khác. Mở Request vẫn xem được các process trong Request và
  dùng quyền upload chéo theo quy tắc trên. Đã khởi động lại local trên 9173,
  kiểm tra bằng hai tài khoản trên Edge, 14 test Python liên quan và 77 test
  JavaScript pass.
- Nút **Open request list** trong **Needs your attention** của Operator mở
  thẳng **Requests → New Assignments**. Đã kiểm tra trên Edge và 79 test
  JavaScript pass.
- **Request details** đã bỏ dòng **Next step** ở cấp Request và process.
  Trạng thái vẫn hiển thị ở tiêu đề. Đã kiểm tra trên Edge.
- **Request History** của Owner hiển thị Request của mọi Owner và dùng
  cột **Owner** thay cho **Approved**. Request của người khác mở ở chế độ
  chỉ xem, gồm template và file Operator đã nộp duyệt. Badge đỏ và
  **Awaiting Review** vẫn theo Request của tài khoản đang đăng nhập.
  Edge đã kiểm tra hai tài khoản Owner. 79 test JavaScript pass. Bộ
  kiểm thử Python mở rộng đạt 69/70, còn test launcher báo thiếu file
  `NPI Data Collection.exe` trong checkout.
- Priority trong cột **Status** của Operator lấy từ process được giao cho
  tài khoản đó, không lấy priority cao nhất của process Operator khác;
  khi được giao nhiều process, hiển thị mức ưu tiên cao nhất trong phạm vi
  process của Operator. Owner/Admin tiếp tục thấy priority tổng hợp của
  Request. Đã publish trong UI/Backend 1.1.24; test API pass, 10 test
  workspace JS pass và `git diff --check` sạch. Local server thử đã tắt.
- Đóng hộp chọn file bằng X hoặc Cancel giữ lại Request details. Drawer chỉ
  xử lý sự kiện cancel phát sinh từ chính drawer. Đã mô phỏng sự kiện từ ô
  chọn file trên Edge và xác nhận nút Back to queue vẫn đóng drawer.
  78 test JavaScript pass.
- Thông tin chung trong **Request details** bỏ **Next Due Date** và
  **Priority**. Hạn và mức ưu tiên hiển thị ở từng process.
- Ô Process Template trong Request details dùng toàn bộ chiều rộng. Đã
  giảm cỡ chữ, chiều cao nút và khoảng đệm. Edge đo chiều cao khoảng 50 px
  ở viewport 1440 px, và xác nhận ô không tràn ở 390 px.
  78 test JavaScript pass.
- Danh sách Process Templates có file được chọn giãn hết chiều ngang của
  khung, với nút Preview/Download ở bên phải khi đủ chỗ. Đã kiểm tra renderer
  và CSS thực trên Edge ở 1440/390 px với một, nhiều template và tên dài,
  không tràn ngang. Các test design refresh, template availability và
  request templates/product đều pass.
- **Cancel Request** có khối riêng trong Request details của Owner. Hủy
  yêu cầu nhập lý do và xác nhận. Đã hủy một Request mẫu trên Edge và
  kiểm tra trạng thái **Cancelled**.
- **Notes** trong Request details hiển thị ghi chú lúc tạo Request trước,
  sau đó là các ghi chú bổ sung theo thứ tự thêm, kèm ngày giờ theo múi giờ
  của trình duyệt. Ô nhập hai dòng và nút **Add Note** ở cuối khối, chỉ
  hiện với Owner. Dữ liệu lấy từ lịch sử Request. Đã kiểm tra trên Edge
  với dữ liệu test riêng ở 320, 768, 1024 và 1440 px, gồm thêm hai ghi chú,
  mở lại Request và xem bằng tài khoản Operator. 79 test JavaScript và
  18 test Python liên quan pass.
- Bước **Review & create** hiển thị **Lot ID** và **Quantity** trên hai dòng
  riêng. 79 test JavaScript pass và server local đã phục vụ script mới.
- **Overview** của Owner và Operator chỉ hiện ba thẻ **Active requests**,
  **Awaiting review** và **Overdue**. Đã kiểm tra hai vai trò trên Edge ở
  1440 và 390 px. 79 test JavaScript pass.
- **Operator Notes** trong mỗi process cho phép Operator được giao bất kỳ
  process nào của Request thêm và sửa ghi chú của mình. Ghi chú lưu riêng
  theo tài khoản, hiển thị người ghi và thời gian cập nhật. **Save Note**
  lưu ngay, kể cả sau khi đã nộp duyệt. Ghi chú từ luồng nộp cũ vẫn đọc
  được. Edge đã kiểm tra thao tác ghi chéo giữa hai Operator và Owner xem
  lại. 79 test JavaScript và 27 test Python liên quan pass.
- **Import File** đã bỏ phần hướng dẫn phụ. Các nút thao tác với file dùng
  nhãn **Preview** và **Download**, còn **Process Template** bỏ nhãn
  **Received**. Edge đã kiểm tra upload, xem và tải workbook. 79 test
  JavaScript pass.
- **Requests** và **Overview** của cả ba vai trò đã bỏ cột đếm tiến độ và
  thẻ **Approved**. Trạng thái **Approved** vẫn hiển thị ở cột **Status**.
  Owner bấm **Approve Request** một lần ở cuối chi tiết để duyệt toàn bộ
  Request. Edge đã xác nhận một lần bấm gửi một lượt duyệt cho hai process.
  79 test JavaScript và 38 test Python liên quan pass.
- Owner, Operator và Admin thấy ngày giờ tạo Request dưới thông tin lô
  trong danh sách và ở mục **Created at** trong chi tiết. Edge kiểm tra
  cùng một Request ở cả ba vai trò. 79 test JavaScript và 25 test Python
  liên quan pass.
- **Operator Notes** co theo nội dung và giữ xuống dòng trong phần ghi
  chú. Trong Requests, nội dung dài tự ngắt dòng, còn ô nhập nhiều dòng
  tự tăng chiều cao và cuộn bên trong khi đạt giới hạn. Edge đã kiểm tra
  ở 320, 390, 768 và 1440 px với ghi chú nhiều dòng và chuỗi dài liền
  mạch. Ghi chú ngắn đo được khoảng 50 px. 79 test JavaScript pass.
- **Operator Notes** nằm ngay dưới **Import File** trong từng process.
  Đã kiểm tra vị trí trên Edge và 79 test JavaScript pass.
- Danh sách file nằm giữa **Import File** và **Operator Notes**. Mọi
  Operator tham gia Request có thể bấm **Delete** để xóa file chưa nộp
  duyệt, kể cả file do đồng nghiệp upload. Đã kiểm tra trên Edge với hai
  Operator. 79 test JavaScript và 30 test Python liên quan pass.
