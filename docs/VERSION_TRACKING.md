# Quản lý phiên bản NPI Data Collection

Cập nhật gần nhất: **2026-12-01**. Tài liệu này theo dõi phiên bản đã tạo,
đã publish và đã cài; ba trạng thái này không đồng nghĩa với nhau.

## Phiên bản mới nhất

| Nội dung | Trạng thái |
|---|---|
| UI mới nhất đã tạo & publish | **1.1.1** ([NPI-ui-v1.1.1.zip](../release/NPI-ui-v1.1.1.zip), mở slot `1.1.2`) |
| Backend mới nhất đã tạo & publish | **1.1.1** ([NPI-backend-v1.1.1.zip](../release/NPI-backend-v1.1.1.zip), mở slot `1.1.2`) |
| SHA-256 UI `1.1.1` | `de3d9f1c96d90c1d64f762cc46065db5eab363b2422ecd2caccddc953cb9aecf` |
| SHA-256 Backend `1.1.1` | `56efe7ddbb5bd6d802f195371ae4089e6f7787c50c7cd9ff6658cbbaa096eb09` |
| Gói nâng cấp cặp offline `1.0.4/1.0.3 -> 1.1.1/1.1.1` | `NPI-pair-upgrade-v1.1.1.zip`, SHA-256 `91907d324ecfc774316c503c48aa3752541cc8827f39f21b327dc8b04319252a` |
| Gói cập nhật `1.0.4 / 1.0.3` (từ `9eb78cc`) | `NPI-smb-share-update-v1.0.4.zip`, SHA-256 `a1c5676587c6b271779463d03713603246f004a905e86cf670255b661fd400ff` |
| Phát hành | **Đã publish lên SMB** (`NPI-backend-v1.1.1.zip`, `NPI-ui-v1.1.1.zip`, `NPI-pair-upgrade-v1.1.1.zip` + `.sha256` tại `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`) và xác minh lại qua `web_update_engine.catalog`; **chưa kích hoạt trên host thật** |
| Host | Người vận hành xác nhận host `vnbh01ws0004:9172` đang chạy **UI 1.0.4 / Backend 1.0.3**; chưa chạy nâng cấp lên `1.1.1` trên host thật |
| Cài đặt và rollback | [SMB releases](SMB_RELEASES.md), [Supervised updates](SUPERVISED_UPDATES.md), [SMB share update 1.0.4](SMB_SHARE_UPDATE_1_0_4.md) |

## Trạng thái host

Người vận hành xác nhận host `vnbh01ws0004:9172` (`10.240.31.112:9172`) đang chạy **UI v1.0.4 / Backend v1.0.3** (đã đọc được catalog `1.1.1` từ SMB mới). Vì `UI 1.0.4 / Backend 1.0.3` khóa tương thích chặt với nhau (chưa mở slot `1.1.1`), host cần chạy một lần gói offline `NPI-pair-upgrade-v1.1.1.zip` (`upgrade_pair_1_1_1.bat`) trên thư mục host đã dừng; sau khi lên `1.1.1 / 1.1.1` (đã mở sẵn slot `1.1.2`), các bản sau sẽ cập nhật trực tiếp qua Admin → Updates. Chưa có xác nhận đã bật `1.1.1` trên host thật; cần kiểm tra lại nhãn version trên web và Admin → Updates → Active sau khi áp dụng.

SMB mặc định mới: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`. Thư mục này hiện đọc/ghi được và đã chứa đầy đủ các gói từ `1.0.0` đến `1.0.4` cùng 3 gói `1.1.1` (`NPI-backend-v1.1.1.zip`, `NPI-ui-v1.1.1.zip`, `NPI-pair-upgrade-v1.1.1.zip` + `.sha256`).

## Lịch sử chính

| Ngày | UI / Backend | Nội dung | Tình trạng ghi nhận |
|---|---|---|---|
| 2026-12-01 | 1.1.1 / 1.1.1 | Gộp `9eb78cc` (SMB share copy UI) + P0–P2 + bảo mật (`auth_security.db` giữ nguyên `schema_digest`) + slot `1.1.2` + `NPI-pair-upgrade-v1.1.1.zip` | Đã test E2E local (`1.0.4/1.0.3 -> 1.1.1/1.1.1 -> rollback`) & đã publish lên SMB mới; chưa kích hoạt trên host thật |
| 2026-12-01 | 1.1.0 / 1.1.0 | Đóng gói cục bộ trước khi gộp `9eb78cc` | Đã tạo & test E2E local; giữ lại không ghi đè |
| 2026-12-01 | 1.0.4 / 1.0.3 | Đổi SMB, hiển thị và sao chép đường dẫn trong Updates | Gói offline local từ `9eb78cc`; chưa xác nhận cài host |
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