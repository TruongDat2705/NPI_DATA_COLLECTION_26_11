# Quản lý phiên bản NPI Data Collection

Cập nhật gần nhất: **2026-12-01**. Tài liệu này theo dõi phiên bản đã tạo,
đã publish và đã cài; ba trạng thái này không đồng nghĩa với nhau.

## Phiên bản mới nhất

| Nội dung | Trạng thái |
|---|---|
| UI mới nhất đã tạo | **1.0.4** |
| Backend mới nhất đã tạo | **1.0.3** |
| Gói cập nhật | [NPI-smb-share-update-v1.0.4.zip](../release/NPI-smb-share-update-v1.0.4.zip), chứa cả UI, Backend và bản vá supervisor |
| SHA-256 | `a1c5676587c6b271779463d03713603246f004a905e86cf670255b661fd400ff` |
| Phát hành | Đã tạo và kiểm thử local; chưa publish lên SMB |
| Host | Chưa có xác nhận host đã cài cặp mới |
| Cài đặt và rollback | [Hướng dẫn SMB share update](SMB_SHARE_UPDATE_1_0_4.md) |

Gói này yêu cầu host đang chạy **UI 1.0.3 / Backend 1.0.2** và đã cài bản
vá SMB timeout. Đây là cập nhật offline cho host, không phải gói để chọn trực
tiếp trong Admin → Updates. Hai ZIP UI/Backend mới nằm *bên trong* gói offline.

## Trạng thái host

Trước khi nhận gói 1.0.4, người vận hành xác nhận host dùng **UI 1.0.3 /
Backend 1.0.2** và đã cài các bản vá mới nhất. Chưa có xác nhận sau khi cài
gói 1.0.4; kiểm tra lại nhãn version trên web hoặc Admin → Updates → Active.

SMB mặc định mới: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Tại thời điểm tạo gói, thư mục gốc truy cập được từ máy dev nhưng chưa thấy
thư mục con `releases`. Không suy ra rằng các gói cũ đã được chuyển sang đó.

## Lịch sử chính

| Ngày | UI / Backend | Nội dung | Tình trạng ghi nhận |
|---|---|---|---|
| 2026-12-01 | 1.0.4 / 1.0.3 | Đổi SMB, hiển thị và sao chép đường dẫn trong Updates | Gói offline local đã kiểm thử; chưa xác nhận cài host |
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