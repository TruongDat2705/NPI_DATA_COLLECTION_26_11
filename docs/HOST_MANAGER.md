# NPI Host Manager

Health host ngày 2026-12-02 báo UI/Backend 1.1.4; xem
[trạng thái hiện tại](VERSION_TRACKING.md) và [hướng dẫn supervisor](SUPERVISOR_WEB_RELEASE_114.md).
Phần bên dưới mô tả bản Manager 1.0.0 cũ và chỉ áp dụng cho host 1.0.4 / 1.0.3.

Host Manager là ứng dụng Windows C# WPF quản lý supervisor hiện có. Bản trong
workspace chưa đồng nghĩa với việc đã cài trên host. Theo dõi phiên bản và
trạng thái phát hành tại [quản lý version](VERSION_TRACKING.md).

Từ mã nguồn Host Manager 1.0.6, host có thể chọn Python local bên ngoài bằng
file `python-executable.txt` trong thư mục host, chứa đường dẫn tuyệt đối đến
`python.exe`. Khi không có file này, Manager tiếp tục dùng
`python_portable\python.exe` trong host. Chỉ cấu hình Python mới sau khi đã
kiểm thử và chuyển App, tooling và dependencies tương thích; bản 1.1.31 yêu cầu
Python 3.11 và không thể khởi động với Python 3.15. Giữ Python cũ để phục hồi.
Tính năng trong mã nguồn chưa đồng nghĩa đã được phát hành hoặc cài trên host.

## Trước khi cài

- Host Windows x64 dùng runtime portable hiện có, UI **1.0.4** / Backend
  **1.0.3**, và đã cài bản vá SMB share trước đó. Cần biết thư mục host chứa
  `start_host.bat`, `python_portable` và `runtime`.
- Đảm bảo không có update đang chạy. Thông báo gián đoạn, dừng host hiện có
  bằng Ctrl+C và chờ dừng hoàn toàn. Không xóa hay cài lại runtime.
- EXE là ứng dụng C# tự chứa; nó điều khiển supervisor Python đã có trong
  portable host, không cài Python mới hoặc ghi đè database/config/uploads.
- EXE bao gồm gói chuẩn bị host đã review; kiểm tra checksum EXE trước khi
  chạy. Giữ ZIP baseline và checksum riêng để phục hồi nếu cần.

## Dùng lần đầu

1. Copy EXE vào ổ local của host và mở bằng chính tài khoản Windows sẽ chạy
   host. Không chạy EXE từ SMB và không cần quyền Administrator.
2. Bấm **Browse**, chọn thư mục host hiện có; bấm **Prepare host** và xác
   nhận. Ứng dụng kiểm tra gói đi kèm, chạy các bước vá được review, backup
   tooling và runtime, sau đó khởi động supervisor.
3. Kiểm tra trạng thái `Running`, UI `1.0.5` / Backend `1.0.4`, đăng nhập,
   dữ liệu hiện có và đường dẫn SMB trong Admin → Updates.
4. Sau khi chuẩn bị thành công, ứng dụng lưu bản EXE tại
   `%LOCALAPPDATA%\NPI Host Manager` và đăng ký khởi động **cho tài khoản hiện
   tại**. Sau reboot, ứng dụng và host chỉ chạy lại sau khi tài khoản này đăng
   nhập. Không phải Windows service và không chạy khi chưa đăng nhập.

Thu nhỏ hoặc đóng cửa sổ sẽ ẩn xuống khay, không dừng host. Double-click biểu
tượng khay để mở lại; menu khay có lệnh thoát. Thoát ứng dụng sẽ yêu cầu xác
nhận và dừng host an toàn. Không thoát khi update đang chạy hoặc kết quả gửi
update còn chưa rõ.

## Cập nhật sau này

Developer publish các ZIP, checksum và descriptor cặp đã review lên thư mục
`releases` trên SMB theo [quy trình pair](WEB_PAIR_UPDATES.md). Trong Host
Manager bấm **Check updates**, xem version, rồi **Install latest** và xác
nhận. Supervisor kiểm tra lại gói, drain, backup, khởi động lại và báo kết quả.
Không tự cài chỉ vì phát hiện bản mới. Admin cũng có thể cập nhật qua web.

Host Manager không chạy CMD hay script tùy ý từ SMB. Bước chuẩn bị chỉ gọi hai
script cố định trong gói nhúng có checksum và allowlist. Patch stable tooling
khác, dependency, Python hoặc schema vẫn cần gói/quy trình riêng được review;
không tự migrate hoặc tự restore database. Chỉ developer được tin cậy mới có
quyền ghi SMB: checksum không phải chữ ký nhà phát hành.

## Sự cố và rollback

- Nếu host đang chạy ngoài Manager, lock/port làm bước chuẩn bị từ chối; dừng
  host bình thường, không xóa lock mù quáng hoặc kill tiến trình theo tên.
- Nếu bước tooling thành công nhưng bước pair thất bại, không khởi động lại
  ngay. Giữ log và backup, giải nén ZIP baseline vào thư mục local, xem
  [hướng dẫn rollback](WEB_PAIR_UPDATES.md#chuẩn-bị-host-một-lần).
- Backup runtime/secret/state nằm dưới `runtime\.npi-supervisor\backups` và
  `.npi-supervisor`; backup tooling nằm dưới `host-tooling-backups` trong host.
  Các file này có dữ liệu nhạy cảm, phải giữ riêng tư.
- Nếu app hoặc máy tắt bất thường, không tự xóa lock/journal. Kiểm tra tiến
  trình, cổng và trạng thái job trước khi phục hồi thủ công.