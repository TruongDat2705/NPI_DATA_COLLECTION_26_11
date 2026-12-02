# Cập nhật supervisor qua web: 1.1.4

Trạng thái: đã tạo và kiểm thử local; chưa xác nhận cài trên host. Cổng host
giữ nguyên `9172`. Trước cập nhật, health endpoint trên host trả về UI
`1.1.3`, Backend `1.1.3`; hash `static/index.html` khớp UI đã phát hành.

## File và checksum

Kho `host-tools`:

- `NPI-host-manager-v1.0.4.zip`: `acb15ac1e9f18e7f6ae197f9b8b1fa2fc50ee2f0f41ab3b292eb9c591a71af7a`
- `NPI-supervisor-controller-v1.0.0.zip`: `b6871e3fdcd8ba886dc587ee10104c121fc49061aea68d2f4fe7831b6b1896e6`

Kho `releases`:

- `NPI-ui-v1.1.4.zip`: `ef957ab2e832545f255d71b9ed57fe50a85520c7608160ee5430ee4a578a977f`
- `NPI-backend-v1.1.4.zip`: `0617c450530f6b5363bd7b048085565d292055af3a41e96b50f3971bed19553a`
- `NPI-supervisor-v1.0.1.zip`: `dd8996ed25b5bc6cfbb431f5e651457904ceb77cf12d20b84429a6f6793e4288`
- `NPI-pair-v1.1.4.json`: `47058c25c6072d5ec7597b4462479a0ce3b2eaf3778d83f7d660ce0fc59a604f`

EXE trong gói Manager có SHA-256
`14ff5d11e77ce1de247f66a0ed68246c11752d44e430551bdfe1bca919c39a0a`.
Các checksum là kiểm tra toàn vẹn, không phải chữ ký nhà phát hành.

## Một lần trên host

1. Chọn thời gian bảo trì, thông báo người dùng và bảo đảm không còn upload
   hay update đang chạy. Giữ backup runtime, secret và bản Manager cũ; không
   xóa database, config, storage hoặc supervisor state. Dự kiến gián đoạn vài
   phút, tùy thời gian tải và kiểm tra trên host.
2. Trong Manager cũ chọn **Stop host**, chờ dừng hoàn toàn, rồi **Exit Host
   Manager** từ khay. Ghi lại đường dẫn host hiển thị trong Manager.
3. Từ SMB tải hai ZIP trong `host-tools` về ổ local trên host. Dùng
   `Get-FileHash <đường-dẫn-ZIP> -Algorithm SHA256` đối chiếu checksum ở trên,
   rồi giải nén mỗi ZIP vào thư mục local riêng. Không chạy từ SMB.
4. Mở PowerShell thường, đặt hai đường dẫn thực tế rồi chạy lệnh sau. Không
   dùng `NEW`, không chạy **Prepare host** trên host đã được adopt.

   ```powershell
   $HostRoot = 'C:\duong-dan-host-thuc-te'
   $Bundle = 'C:\duong-dan-thu-muc-controller-da-giai-nen'
   & "$HostRoot\python_portable\python.exe" "$Bundle\install_supervisor_controller.py" --host-root $HostRoot --bundle $Bundle
   ```

   Chỉ tiếp tục khi thấy `Controller tooling installed`. Nếu báo hash không
   khớp, lock, cổng bận hoặc lỗi khác, dừng và gửi nội dung lỗi cho developer;
   không xóa lock và không sửa manifest. Bốn hash baseline được suy ra từ
   artifact đã phát hành, chưa đọc trực tiếp từ host. Installer kiểm tra lại
   hash, cặp active, schema, Python và dependencies trước khi ghi file.
5. Giữ lại EXE Manager cũ để khôi phục. Thay EXE tại
   `%LOCALAPPDATA%\NPI Host Manager` bằng EXE 1.0.4 đã xác minh checksum.
   Nếu Manager thực tế được chạy từ vị trí khác, dùng đúng vị trí đã cài; không
   tạo mới host hay chuẩn bị lại baseline.
6. Mở Manager 1.0.4, chọn **Start host**. Kiểm tra Online, đăng nhập, dữ liệu
   và request/upload bằng dữ liệu kiểm thử phù hợp.

## Trên web từ máy Admin

1. Mở Admin → **Updates** → **Check updates**. Xác nhận đề xuất UI `1.1.4` /
   Backend `1.1.4`, rồi xác nhận cập nhật. Chờ app kết nối lại và job thành
   công; kiểm tra **Active** và dữ liệu.
2. Bấm **Check updates** lần nữa. Mở **Other packages**, chọn **Supervisor
   1.0.1**, review và xác nhận. Đây là bản smoke để kiểm tra cơ chế thay
   supervisor; chờ reconnect, xác nhận job `succeeded` và supervisor `1.0.1`.

Việc publish không tự kích hoạt update. Nếu browser mất kết nối, mở lại
Updates và kiểm tra job trước khi thử lại; không gửi nhiều lệnh mới khi kết
quả chưa rõ. HTTP LAN không mã hóa mật khẩu hoặc session; chỉ dùng mạng nội
bộ tin cậy và giới hạn quyền ghi SMB cho người phát hành.

## Lỗi và phục hồi

- Candidate không khởi động: controller/supervisor thử phục hồi bản trước nếu
  schema và trạng thái cho phép; đọc job/log, không tự restore database.
- Nếu cần hoàn tác cài controller ngay sau lần chuẩn bị, dừng host và chạy
  lệnh ở bước 4 với thêm `--rollback`, dùng cùng `$HostRoot` và `$Bundle`.
  Installer kiểm tra hash và giữ backup dưới `runtime\.npi-supervisor\backups`.
- Nếu đã cập nhật supervisor thành công, hoặc lỗi lock/journal/schema, không
  ép rollback hoặc xóa file. Giữ nguyên trạng thái và nhờ developer review;
  rollback UI/Backend sau khi job đã thành công cần kế hoạch code riêng.
- Không khôi phục database cũ tự động: dữ liệu mới có thể đã được ghi sau
  thời điểm backup.

## Đã kiểm thử

- Gói local chính xác được kiểm thử trên portable Python 3.11.9, với runtime
  và share giả lập: từ cặp 1.1.3 cài controller, nâng cặp 1.1.4 qua HTTP,
  cập nhật supervisor 1.0.1, dừng và rollback tooling; dữ liệu, secret giữ nguyên.
- Gói installer từ chối hash baseline sai, cổng bận và payload đã sửa trước
  khi thay supervisor. Kiểm thử failure/restart và kiểm tra manifest, checksum
  được chạy trên fixture, không phải host production.
- Build dùng revision `3eb29a8e96e3cb18a0973831d022ece1e614c3bf` cùng các thay
  đổi supervisor/update chưa commit; Python major/minor và dependency pins khớp
  cặp 1.1.3. Không có migration hoặc cài dependency tự động.