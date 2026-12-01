# Host Manager 1.0.2: chuẩn bị host 1.1.1

Gói này dành cho host đã xác minh UI 1.1.1 / Backend 1.1.1. Nó giữ nguyên
toàn bộ file UI/Backend hiện có, chỉ tích hợp luồng đề xuất và cập nhật cặp,
đồng thời backup riêng database `auth_security.db` nếu có. Cặp sau khi chuẩn
bị là UI 1.1.2 / Backend 1.1.2; không có migration hoặc thay đổi dependency.

## Cài đặt một lần

1. Copy `NPI-host-manager-v1.0.2.zip` và `.sha256` sang host, giải nén local,
   kiểm tra SHA-256. Không chạy EXE từ SMB.
2. Báo gián đoạn, chờ update/upload hoàn tất. Dừng host cũ bằng Ctrl+C và chờ
   thoát hoàn toàn; giữ nguyên host folder/runtime.
3. Mở `NPI Host Manager.exe`, bấm **Browse** và chọn thư mục host hiện có,
   sau đó **Prepare host**. Không cần quyền Administrator.
4. Chờ hoàn tất. Kiểm tra UI `1.1.2` / Backend `1.1.2`, đăng nhập, dữ liệu
   hiện có và Admin → Updates. Sau đó **Check updates** đề xuất cặp mới nhất;
   cặp `1.1.3` là bản smoke để xác nhận web update.

Host Manager được lưu theo tài khoản trong `%LOCALAPPDATA%` và chạy lại sau
khi tài khoản Windows đăng nhập. Đây không phải Windows service.

## Dữ liệu và rollback

Trước khi đổi code, installer kiểm tra đúng manifest/hash của host `1.1.1`,
lock, port, schema, dependencies và database. Nó backup database chính,
`config`, `storage`, secret, supervisor state, host tooling và snapshot SQLite
riêng cho `auth_security.db`. Nếu preflight hoặc integrity check lỗi, sẽ dừng
trước khi thay stable tooling. Không xóa lock/journal hoặc cài `NEW`.

Giữ package ZIP và backup. Nếu cần rollback ngay sau khi cài baseline, dừng
host và dùng hai script có trong ZIP theo hướng dẫn in trên Host Manager.
Rollback chỉ khôi phục code/tooling, không tự restore database; security DB
riêng cần được xử lý thủ công sau review. Không dùng rollback baseline này
sau khi đã cài cặp khác nếu chưa xác minh trạng thái.

Sau cài đặt, các lần update UI/Backend tương thích dùng Admin → Updates: kiểm
tra cặp, xem version và xác nhận. Chỉ developer được tin cậy ghi SMB; checksum
không thay thế chữ ký nhà phát hành.