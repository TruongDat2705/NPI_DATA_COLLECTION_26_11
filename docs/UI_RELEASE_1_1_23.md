# UI/Backend 1.1.23 — chuẩn bị publish SMB

Phiên bản này cập nhật luồng gửi Request, ghi chú Operator, quản lý file và
các màn hình Requests/Overview. Schema database và dependency không đổi.
Release builder dùng Python 3.11 và schema ID của cặp hiện hành trên SMB.

## Nội dung

- Một Operator tham gia Request có thể gửi toàn bộ process còn mở để Owner
  duyệt cả Request trong một lượt. Request từng gửi một phần vẫn tiếp tục được.
- Operator Notes được lưu riêng theo tài khoản, có thể cập nhật sau khi gửi
  duyệt và Owner xem được trong chi tiết Request.
- Operator tham gia Request có thể xóa file chưa gửi duyệt, kể cả file do
  Operator khác tải lên.
- Request History của Owner xem được Request do Owner khác tạo ở chế độ chỉ
  đọc; chi tiết có template, file, thời điểm tạo và ghi chú.
- Overview, Request details, trạng thái, điều hướng, Review & create và nhãn
  thao tác file được tinh gọn.

## Kiểm tra

- JavaScript: `node --test tests/*.js` — 79/79 pass.
- Python 3.11.9: 64 test nghiệp vụ liên quan — pass.
- Bộ kiểm tra phát hành/runtime/backup: 42 test — pass, 1 skip có điều kiện.
- `git diff --check` — sạch.
- `test_backend_security` chưa xanh: fixture `/api/operators` đọc nhầm database;
  test launcher cần `NPI Data Collection.exe`, file này không có trong checkout.
  Bandit chưa cài trong môi trường.

## Trạng thái và publish

Chưa build ZIP hoặc ghi lên SMB vì máy phát triển không có quyền truy cập
share. Chưa cài lên host. Sau khi pull commit mới nhất trên máy có quyền SMB,
chạy publisher từ project root bằng Python 3.11:

```powershell
.\.venv\Scripts\python.exe scripts\publish_release.py --version 1.1.23 --skip-tests --notes "Request workflow, history, operator notes, and file management updates."
```

Publisher xác nhận version hiện hành, từ chối ghi đè, tạo UI/Backend ZIP,
checksum và pair descriptor, rồi kiểm tra lại bản sao trên SMB. Sau publish,
ghi SHA-256 thật của các artifact vào [Version Tracking](VERSION_TRACKING.md).
Publish không cài hoặc kích hoạt release trên host.
