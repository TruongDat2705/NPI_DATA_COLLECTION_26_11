# Cập nhật cặp UI/Backend qua web

Host đã được operator chuẩn bị tới UI/Backend 1.1.2; ngày 2026-12-02 health
endpoint báo UI/Backend 1.1.4 sau khi operator thực hiện cập nhật.
Chuẩn bị controller và cập nhật theo [hướng dẫn 1.1.4](SUPERVISOR_WEB_RELEASE_114.md).
Tình trạng/version chi tiết ở [version tracking](VERSION_TRACKING.md).

## Cách hoạt động

Admin mở Updates và bấm **Check updates**. Supervisor kiểm tra các bản phát
hành cặp, chọn version phát hành `MAJOR.MINOR.PATCH` cao nhất có UI và Backend
tương thích hai chiều, đúng schema/Python/dependency và không hạ version của
bất kỳ thành phần nào. Web hiển thị cả hai version để Admin xem và xác nhận;
không tự cài. Bản bị lỗi hoặc không tương thích mới hơn được báo cho Admin.
Các gói riêng trước đây vẫn nằm trong **Other packages**.

Supervisor kiểm tra lại checksum và nội dung trước khi dừng ứng dụng, stage cả
hai thành phần local, drain, tạo backup đã xác minh và khởi động lại một lần.
Nếu candidate không khởi động, supervisor thử khôi phục cặp code cũ; database
không được tự động restore. Phần xác thực Admin, CSRF, journal và khóa một job
vẫn áp dụng. Bảo vệ nguồn SMB bằng quyền ghi cho developer đáng tin cậy:
checksum không chứng minh người phát hành.

## Host một lần và trạng thái hiện tại

Host Manager 1.0.4 và controller bootstrap đã publish trong SMB `host-tools`;
version các thành phần này trên host chưa kiểm tra độc lập. Xem [hướng dẫn 1.1.4](SUPERVISOR_WEB_RELEASE_114.md).
Host Manager 1.0.2 có lỗi tra cứu
checksum khi bấm **Prepare host**; thay EXE bằng 1.0.3 theo
[hướng dẫn sửa](HOST_MANAGER_1_0_3.md), dừng host trước khi thay và **không
chạy Prepare lại** trên host đã ở 1.1.2.

Nếu cài host 1.1.1 mới, dùng gói baseline 1.1.2 được nhúng trong Host Manager
1.0.3 và làm theo [runbook](HOST_MANAGER_1_0_2.md). Preflight xác minh revision,
manifest từng file, schema, dependency, lock và port trước khi backup/patch.
Không chạy `NEW`, không cài lại, không ghi đè database hoặc security DB.

Nếu bước pair thất bại, bản vá tooling có thể đã được cài: dừng, xem lỗi và
không thử lại mù quáng. Nếu cần rollback ngay sau khi cài baseline, dừng host,
chạy `rollback_web_pair_baseline.bat` rồi `rollback_web_pair_tooling.bat`.
Hai bước kiểm tra trạng thái/hash và không restore database. Sau các lần web
update tiếp theo, không dùng rollback baseline này khi cặp active không còn
đúng baseline; cần review phương án khôi phục phù hợp.

## Quy trình developer cho các cặp tiếp theo

**Cách nhanh (một lệnh):** chạy `publish_release.bat --notes "Mô tả thay đổi"`.
Script chạy toàn bộ test JS/Python, lấy version mới nhất trên SMB và tăng
patch, build UI/Backend tương thích hai chiều với cặp hiện tại, build thêm
supervisor (khai báo cặp hiện tại và cặp mới) chỉ khi `host_supervisor.py`
đã đổi, rồi copy lên SMB không ghi đè, đọc lại hash và publish pair cuối cùng.
Dùng `--build-only` để build local không copy. Sau đó Admin mở Admin → Updates
và bấm **Update all**: web tự cài supervisor mới (nếu có), rồi cặp UI/Backend;
bước sau chỉ chạy khi bước trước `succeeded`.

**Publish và cài luôn (không cần mở web):** `publish_release.bat --install --notes "..."`
hỏi username/mật khẩu Admin (chỉ giữ trong bộ nhớ), publish như trên rồi gọi
Admin API của host (`--host-url`, mặc định `http://10.240.31.112:9172`) theo đúng
thứ tự Update all và chờ từng job. `--install-only` chỉ cài bản mới nhất đã
publish. Submission không rõ kết quả không bao giờ được gửi lại tự động.

Quy trình thủ công tương đương:

1. Bắt đầu từ `main` đã fetch; kiểm tra `git status` và đọc commit/revision của
   host active trước khi thay code. Giữ các thay đổi local chưa commit; không
   dùng zip cũ làm source chính khi source đã có trong Git.
2. Tăng UI và Backend version. Giữ dependency/Python/schema tương thích nếu
   dùng web pair; khai `compatibleVersions` hai chiều cho active pair và pair
   mới. Viết test trên DB/storage/config/secret giả lập.
3. Build typed packages riêng với `scripts/release_app.py build-typed`, ghi
   đúng test command/kết quả trong manifest, rồi tạo descriptor bằng
   `scripts/release_app.py build-pair`. Không ghi `workingTreeChanges` rỗng
   khi package có sửa đổi chưa commit; dùng source revision và mô tả thay đổi.
4. Kiểm tra checksum, archive path/hash, schema/dependency/pair compatibility;
   chạy `tests.test_host_manager_install` cho luồng portable host khi sửa
   installer/supervisor. Chạy đúng các JS/Python focused tests khi chỉ đổi UI.
5. Publish ZIP UI và Backend cùng sidecar trước, đọc lại hash từ SMB, rồi
   publish `NPI-pair-v<release-version>.json` cuối cùng. Không ghi đè version.
   Catalog phải khuyến nghị đúng cặp mới nhất trước khi mời operator test.
6. Operator mở Admin → Updates, kiểm tra cặp được đề xuất, đọc cả hai version,
   xác nhận và kiểm tra job/Active/data sau restart. Publish không tự kích hoạt.

Chỉ cập nhật code tương thích schema và dependency. Thay đổi stable tooling,
Python, dependencies hoặc database schema vẫn cần quy trình host/migration
được review riêng; không hứa tự nâng cấp các phần đó.