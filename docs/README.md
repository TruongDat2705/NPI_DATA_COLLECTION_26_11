# Tài liệu NPI Data Collection

Đây là nơi đọc hướng dẫn và yêu cầu chung cho developer, người vận hành và AI.
Các lệnh trong tài liệu chạy tại **project root**, không chạy trong `docs/`.

## Dev mới bắt đầu ở đây

1. Đọc [Project Context](PROJECT_CONTEXT.md): mục đích, kiến trúc, role,
   luồng nghiệp vụ và cách tìm code liên quan.
2. Đọc [Project Guide](PROJECT_GUIDE.md): setup, chạy app, nghiệp vụ,
   format workbook, backup và regression tests.
3. Trước khi phát hành, đọc [yêu cầu deployment](DEPLOYMENT_REQUIREMENTS.md)
   và [quy trình cập nhật](PROJECT_GUIDE.md#developer-handoff-and-release-procedure).

## Tra cứu nhanh

| Cần tìm | Tài liệu |
|---|---|
| Version mới nhất, lịch sử và trạng thái host | [Quản lý phiên bản](VERSION_TRACKING.md) |
| Kiến trúc, công nghệ, vị trí code | [Project Context](PROJECT_CONTEXT.md) |
| Server hiện tại, cổng, cách chạy, kiểm tra hoạt động | [Server deployment](PROJECT_GUIDE.md#server-deployment) |
| Quy trình phối hợp dev, kiểm thử, cập nhật và rollback | [Developer handoff](PROJECT_GUIDE.md#developer-handoff-and-release-procedure) |
| Yêu cầu version, ZIP, checksum, bảo toàn dữ liệu, migration | [Deployment requirements](DEPLOYMENT_REQUIREMENTS.md) |
| Backup, verify và recovery drill | [Backup commands](PROJECT_GUIDE.md#backup-commands-on-the-current-portable-deployment) |
| Chính sách dữ liệu và file upload | [Retention and backups](PROJECT_GUIDE.md#submission-retention-and-backups) |
| Các kiểm thử sẵn có | [Regression tests](PROJECT_GUIDE.md#regression-tests) |
| Audit UX, workspace thật và demo tham chiếu | [UI audit và implementation](UI_AUDIT.md), [HTML demo](demos/workspace-demo.html) |
| Cập nhật workspace qua SMB (Backend trước, UI sau) | [UI 1.0.2 / Backend 1.0.1](UI_RELEASE_1_0_2.md) |
| Vá bố cục dashboard, nâng cấp cặp version trên host | [UI 1.0.3 / Backend 1.0.2](UI_RELEASE_1_0_3.md) |
| Dev phát hành qua SMB, host chạy code local | [SMB releases](SMB_RELEASES.md) |
| Update UI/Backend từ Admin web | [Host/dev runbook](SUPERVISED_UPDATES.md), [approved spec](WEB_UPDATE_SPEC.md) |
| Cập nhật supervisor từ Admin web; log Manager | [Hướng dẫn 1.1.4](SUPERVISOR_WEB_RELEASE_114.md), [Supervisor web updates](SUPERVISOR_WEB_UPDATES.md) |
| Đề xuất và cập nhật cặp mới nhất qua web | [Web pair updates](WEB_PAIR_UPDATES.md) |
| Web smoke release UI/Backend 1.1.3 | [Pair update test release](UI_RELEASE_1_1_3.md) |
| Cửa sổ quản lý host và khởi động sau đăng nhập | [Host Manager](HOST_MANAGER.md) |
| Sửa lỗi Prepare host của Host Manager 1.0.2 | [Host Manager 1.0.3](HOST_MANAGER_1_0_3.md) |
| Check update bị timeout SMB trên host | [Bản vá host, backup và hoàn tác](HOST_SMB_FIX.md) |
| Cài mới hoàn toàn bằng ZIP offline và batch | [Fresh host install](FRESH_HOST_INSTALL.md) |
| Gói UI test 1.0.1 và nhãn version | [UI release 1.0.1](UI_RELEASE_1_0_1.md) |
| Kế hoạch triển khai Admin web update | [Plan](tasks/plan.md), [task checklist](tasks/todo.md) |

## Trạng thái triển khai

- Production: `http://10.240.31.112:9172/`; cổng cố định `9172`.
- Đã có launcher server và utility backup/verify/restore.
- Đã có builder ZIP theo version, stage từ SMB về local và launcher dùng
  runtime cố định; xem [giới hạn và quy trình](SMB_RELEASES.md).
- Đã có gói UI/Backend riêng: build/stage/check compatibility.
  Full ZIP offline và batch setup đã có; người dùng xác nhận update thử
  thành công ngày 2026-11-30. Gói UI `1.0.1` đã publish lên SMB.
  Xem [bàn giao dev tiếp theo](SUPERVISED_UPDATES.md#developer-handoff-2026-11-30).
- Đã có backup và phục hồi code tương thích; không restore DB tự động.
- Chưa có migration/dependency upgrade tự động hoặc service/reboot autostart.
- Yêu cầu trong tài liệu không có nghĩa là mọi công cụ đã được triển khai.
- Không đưa database, file upload, tài khoản hay secret từ máy dev lên server.

## Cách duy trì tài liệu

- Sửa hướng dẫn chi tiết tại đây, không tạo thêm bản sao ở project root.
- Cập nhật [quản lý phiên bản](VERSION_TRACKING.md) khi tạo, publish hoặc xác nhận cài phiên bản mới.
- Cập nhật tài liệu liên quan khi hành vi hoặc quy trình đổi; giữ trạng thái
  "đã có/chưa có" đúng với code và kết quả kiểm thử.
- Giữ Project Context là bản tổng quan; chỉ cập nhật theo yêu cầu bàn giao
  hoặc khi thay đổi liên quan cần phản ánh, không sau mọi prompt.
- Không lưu mật khẩu, secret, database hay log chứa dữ liệu nhạy cảm trong docs.
- [Rule AI](../.github/instructions/deployment.instructions.md) trỏ tới yêu cầu
  chung ở đây; không duy trì một bộ yêu cầu deployment khác cho AI.
