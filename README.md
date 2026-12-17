# NPI Data Collection Request System

Ứng dụng web nội bộ quản lý yêu cầu thu thập dữ liệu NPI và workbook Excel.

## Tài liệu cho developer và vận hành

Tất cả hướng dẫn và yêu cầu nằm trong **[docs/](docs/README.md)**:

- [Project Context](docs/PROJECT_CONTEXT.md): kiến trúc và bàn giao nhanh.
- [Project Guide](docs/PROJECT_GUIDE.md): chạy app, nghiệp vụ, backup, kiểm thử.
- [Deployment Requirements](docs/DEPLOYMENT_REQUIREMENTS.md): version,
  đóng gói ZIP, cập nhật an toàn và rollback.

## Server deployment

Production hiện tại: `http://10.240.31.112:9172/`.
Xem [hướng dẫn chạy server](docs/PROJECT_GUIDE.md#server-deployment).
Để cài mới hoàn toàn bằng ZIP offline và batch, xem
[Fresh host install](docs/FRESH_HOST_INSTALL.md).

## Developer handoff and release procedure

Xem [quy trình cập nhật](docs/PROJECT_GUIDE.md#developer-handoff-and-release-procedure).
Có [workflow App update qua SMB và web](docs/SMB_RELEASES.md#app-update):
publish một ZIP, sau đó Admin kích hoạt trên web với dữ liệu local được giữ lại.
Không tự nâng dependency, migrate schema hoặc khôi phục database cũ.

Các lệnh trong tài liệu chạy từ project root. Không ghi đè dữ liệu và secret
trên server bằng bản sao từ máy dev.
