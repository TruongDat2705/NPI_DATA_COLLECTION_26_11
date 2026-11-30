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
| Kiến trúc, công nghệ, vị trí code | [Project Context](PROJECT_CONTEXT.md) |
| Server hiện tại, cổng, cách chạy, kiểm tra hoạt động | [Server deployment](PROJECT_GUIDE.md#server-deployment) |
| Quy trình phối hợp dev, kiểm thử, cập nhật và rollback | [Developer handoff](PROJECT_GUIDE.md#developer-handoff-and-release-procedure) |
| Yêu cầu version, ZIP, checksum, bảo toàn dữ liệu, migration | [Deployment requirements](DEPLOYMENT_REQUIREMENTS.md) |
| Backup, verify và recovery drill | [Backup commands](PROJECT_GUIDE.md#backup-commands-on-the-current-portable-deployment) |
| Chính sách dữ liệu và file upload | [Retention and backups](PROJECT_GUIDE.md#submission-retention-and-backups) |
| Các kiểm thử sẵn có | [Regression tests](PROJECT_GUIDE.md#regression-tests) |

## Trạng thái triển khai

- Production: `http://10.240.31.112:9172/`; cổng cố định `9172`.
- Đã có launcher server và utility backup/verify/restore.
- Chưa có builder ZIP server, updater ZIP, rollback tự động, nguồn version
  release chính thức hoặc service tự restart.
- Yêu cầu trong tài liệu không có nghĩa là mọi công cụ đã được triển khai.
- Không đưa database, file upload, tài khoản hay secret từ máy dev lên server.

## Cách duy trì tài liệu

- Sửa hướng dẫn chi tiết tại đây, không tạo thêm bản sao ở project root.
- Cập nhật tài liệu liên quan khi hành vi hoặc quy trình đổi; giữ trạng thái
  "đã có/chưa có" đúng với code và kết quả kiểm thử.
- Giữ Project Context là bản tổng quan; chỉ cập nhật theo yêu cầu bàn giao
  hoặc khi thay đổi liên quan cần phản ánh, không sau mọi prompt.
- Không lưu mật khẩu, secret, database hay log chứa dữ liệu nhạy cảm trong docs.
- [Rule AI](../.github/instructions/deployment.instructions.md) trỏ tới yêu cầu
  chung ở đây; không duy trì một bộ yêu cầu deployment khác cho AI.
