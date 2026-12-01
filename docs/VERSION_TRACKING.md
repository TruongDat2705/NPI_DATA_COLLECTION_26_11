# Quản lý phiên bản NPI Data Collection

Cập nhật gần nhất: **2026-12-01**. Tài liệu này theo dõi phiên bản đã tạo,
đã publish và đã cài; ba trạng thái này không đồng nghĩa với nhau.

## Phiên bản mới nhất

| Nội dung | Trạng thái |
|---|---|
| UI mới nhất đã tạo & publish | **1.1.3**; smoke pair trên SMB đã xác minh |
| Backend mới nhất đã tạo & publish | **1.1.3**; smoke pair trên SMB đã xác minh |
| SHA-256 UI `1.1.3` | `5d81bb6e18938abd1f142c855ea17bd059c5b8c50a633c2c9566d5d6a6574511` |
| SHA-256 Backend `1.1.3` | `13042854d876658d82461983e5468a1e4065a67aa6a7ce7c88747354598de68e` |
| Gói nâng cấp cặp offline `1.1.1 -> 1.1.2` | `NPI-pair-upgrade-v1.1.1.zip`, SHA-256 `91907d324ecfc774316c503c48aa3752541cc8827f39f21b327dc8b04319252a` |
| Host Manager | `1.0.3`, checksum fix tại `host-tools/NPI-host-manager-v1.0.3.zip`; SHA-256 `6f0459087c6a213734e00082c575480aa7134497ff3a5a4194cef8a5279e3e2e` |
| Baseline nhúng trong Host Manager | UI/Backend `1.1.2`; SHA-256 `ee9bf740ef8ec716518f30b24d39c951e9032130ef7d1a2f34946242e9c9c238` |
| Host Manager 1.0.3 EXE | SHA-256 `52534d4fb6deddea0623b0211c2cdc51684fc7efacf9e75177ba882f1fb7ee4c` |
| Phát hành | Cặp `1.1.3` và Host Manager `1.0.3` đã có trên SMB; ZIP/hash/catalog đọc lại thành công |
| Host | Operator xác nhận Host Manager đang chạy UI `1.1.2` / Backend `1.1.2`; chưa xác nhận web smoke update `1.1.3` |
| Cài đặt và rollback | [Host Manager 1.0.2](HOST_MANAGER_1_0_2.md); thay EXE lỗi resource bằng [1.0.3](HOST_MANAGER_1_0_3.md) |

## Trạng thái host

Operator cung cấp ảnh Host Manager báo **Running, UI 1.1.2 / Backend 1.1.2**
sau khi chuẩn bị host. Trạng thái ban đầu `1.1.1 / 1.1.1` cũng được xác minh
từ supervisor state và manifest; các hash tooling khớp gói đã phát hành.

SMB mặc định mới: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Agent đã đọc được share sau khi VS Code được reload. Catalog thật đề xuất
`1.1.3 / 1.1.3`, không có pair descriptor lỗi.
Các ZIP UI/Backend và updater cũ đã được dọn khỏi catalog SMB; giữ lại cặp
`1.1.3 / 1.1.3` và fresh-host installer. Local `release/` cũng đã bỏ các gói
UI/Backend/pair/Host Manager cũ; chỉ giữ baseline tooling cần cho reproducible
build và test, không được catalog trên host quét.

Git `origin/main` đã fast-forward tới `90f3476` (sync security/workflow 1.1.1).
Revision manifest `483ab42` không tồn tại như Git object riêng, nhưng đã so
74 file source trong typed UI/Backend 1.1.1 với `origin/main`: nội dung khớp
100% sau khi chuẩn hóa CRLF/LF. Các thay đổi pair updater/Host Manager sau đó
vẫn local và chưa commit.

## Lịch sử chính

| Ngày | UI / Backend | Nội dung | Tình trạng ghi nhận |
|---|---|---|---|
| 2026-12-01 | 1.1.3 / 1.1.3 | Smoke test cập nhật cặp qua web; không đổi hành vi nghiệp vụ so với baseline | Đã publish SMB mới, checksum/catalog xác minh; chờ operator test |
| 2026-12-01 | Host Manager 1.0.3 | Sửa tên WPF checksum resource trong Prepare host | Đã publish `host-tools`; thay EXE, không Prepare lại |
| 2026-12-01 | 1.1.2 / 1.1.2 | Tích hợp cập nhật cặp từ mã 1.1.1; backup security DB | Operator xác nhận host đang chạy |
| 2026-12-01 | 1.1.1 / 1.1.1 | Revision `483ab42`; security/workflow changes và slot tương thích `1.1.2` | Đã publish; state và manifest host đã xác minh |
| 2026-12-01 | 1.1.0 / 1.1.0 | Đóng gói cục bộ trước khi gộp `9eb78cc` | Đã tạo và test E2E local; không ghi đè |
| 2026-12-01 | 1.0.5 / 1.0.4 | Pair updater prototype | Local only; superseded by 1.1.1-derived baseline |
| 2026-12-01 | 1.0.4 / 1.0.3 | Đổi SMB, hiển thị và sao chép đường dẫn trong Updates | Host đã nâng tiếp lên 1.1.1/1.1.2 |
| 2026-11-30 | 1.0.3 / 1.0.2 | Sửa bố cục dashboard, nâng cấp cặp offline | Đã publish trên SMB cũ; người vận hành xác nhận cặp này trên host |
| 2026-11-30 | 1.0.2 / 1.0.1 | Cập nhật workspace | Đã publish trên SMB cũ |
| 2026-11-30 | 1.0.1 / 1.0.0 | Nhãn version trên các trang | Đã publish UI trên SMB cũ; người vận hành xác nhận thử update |
| Trước đó | 1.0.0 / 1.0.0 | Baseline host cài mới | Gói host offline đã bàn giao |

Chi tiết: [UI 1.0.3 / Backend 1.0.2](UI_RELEASE_1_0_3.md),
[UI 1.0.2 / Backend 1.0.1](UI_RELEASE_1_0_2.md),
[UI 1.0.1](UI_RELEASE_1_0_1.md) và [bản vá SMB timeout](HOST_SMB_FIX.md).

## Cách cập nhật tài liệu này

1. Sau khi tạo gói, ghi cặp UI/Backend, tên gói, checksum, ngày, thay đổi và
   trạng thái **đã tạo local**. Không gọi là đã publish hay đã cài.
2. Sau khi publish, ghi nơi publish và kết quả kiểm tra; không mặc định host
   đã cập nhật.
3. Sau khi người vận hành xác nhận hoặc kiểm tra host, ghi cặp đang chạy và
   ngày xác nhận. Nếu chưa xác minh, ghi rõ là chưa xác nhận.
4. Giữ lịch sử cũ; không ghi đè ZIP đã phát hành. UI và Backend có version
   riêng và phải khai báo tương thích hai chiều trước khi cập nhật.

Quy trình đầy đủ: [yêu cầu deployment](DEPLOYMENT_REQUIREMENTS.md) và
[SMB releases](SMB_RELEASES.md).