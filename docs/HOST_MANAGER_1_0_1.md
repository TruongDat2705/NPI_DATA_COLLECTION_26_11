# Host Manager 1.0.1: cài trên host 1.1.1

Gói này nâng host đã xác minh UI 1.1.1 / Backend 1.1.1 lên UI 1.1.2 /
Backend 1.1.2 và cài tooling quản lý host. Bản mới được dựng từ chính hai ZIP
1.1.1 đã xác minh, chỉ tích hợp cập nhật cặp; không dùng code cũ để thay toàn
bộ ứng dụng và không tự migrate database hoặc dependency.

## Cài đặt

1. Thông báo gián đoạn, chờ update/upload hoàn tất, dừng host cũ bằng Ctrl+C.
   Giữ nguyên thư mục host và runtime. Dùng tài khoản Windows chạy host.
2. Copy EXE và checksum vào ổ local host; kiểm tra SHA-256 rồi mở EXE. Chọn
   thư mục host hiện có bằng Browse và chọn Prepare host.
3. Tool kiểm tra version, manifest, hash tooling, lock, port và gói. Tool lưu
   backup dữ liệu/secret/state và tooling rồi cài cặp mới. Sau thành công,
   kiểm tra trạng thái Running, UI 1.1.2 / Backend 1.1.2, đăng nhập, dữ liệu
   và Admin > Updates.
4. Thu nhỏ để chạy trong khay. Sau reboot, app chỉ tự chạy khi tài khoản
   Windows đã đăng nhập; đây không phải Windows service.

## Khôi phục

Nếu bất kỳ bước nào lỗi, không xóa runtime/lock và không chạy lại mù quáng.
Tooling backup nằm ở `host-tooling-backups`; backup runtime và secret nằm trong
`runtime\.npi-supervisor\backups`. Giữ các file này riêng tư.
Nếu tồn tại `data\auth_security.db`, nó được snapshot SQLite và kiểm tra riêng
thành `*.auth-security.db` trong cùng thư mục backup. Công cụ restore ZIP cũ
không tự khôi phục file riêng này; phục hồi cần review và phê duyệt thủ công.

Giữ ZIP baseline đi kèm ở local. Khi rollback ngay sau khi cài baseline,
dừng host và chạy lần lượt bằng portable Python của host:

```powershell
<host>\python_portable\python.exe -B <thu-muc-giai-nen>\upgrade_web_pair_111.py --host-root <host> --rollback
<host>\python_portable\python.exe -B <thu-muc-giai-nen>\patch_host_pair_updates.py --host-root <host> --rollback
```

Thay `<host>` và `<thu-muc-giai-nen>` bằng đường dẫn local có dấu ngoặc kép
nếu có khoảng trắng. Rollback chỉ khôi phục code/tooling tương thích, không
restore database. Sau khi có web update tiếp theo, không dùng rollback cặp
này nếu active pair không còn là 1.1.2 / 1.1.2; cần review riêng.

Nếu tooling đã cài nhưng pair chưa chuyển, chỉ chạy bước rollback tooling sau
khi kiểm tra lỗi và xác nhận host đã dừng. Không chạy lệnh tùy ý từ SMB.