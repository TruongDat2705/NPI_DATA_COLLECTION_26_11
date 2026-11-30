# Audit giao diện và HTML demo

## Phạm vi và giới hạn

Audit ngày 30/11/2026: đọc shell, CSS đang được nạp, dashboard theo role,
request history, luồng tạo request và trang admin. Quan sát trực tiếp bản
local với role ADMIN ở Dashboard và Requests. Owner/Operator được đánh giá
từ code; chưa kiểm thử toàn bộ nghiệp vụ của hai role hay app trên server.
Đây là audit UX tổng quan, không phải kết luận đạt WCAG hay benchmark hiệu năng.

Mở [HTML demo](demos/workspace-demo.html) bằng trình duyệt; không cần Python.
Toàn bộ dữ liệu là giả lập, không lấy từ database và không gọi API.
Demo dùng ngày tham chiếu cố định 30/11/2026, không giả vờ cung cấp thông tin
realtime. Đổi role chỉ thay đổi cách trình bày demo, không mô phỏng bảo mật server.

## Điểm tốt nên giữ

- Theme navy/neutral, trạng thái có nhãn bằng chữ và focus style.
- Dashboard **đã có** "Needs your attention", có ưu tiên overdue.
- Request history **đã có** bộ lọc và master/detail; không cần xây lại từ đầu.
- Admin đã chia People & Support / System & Data; giữ phân nhóm này.
- Process status là nguồn chính; parent progress chỉ là tóm tắt.

## Gợi ý theo thứ tự ưu tiên

| Ưu tiên | Quan sát có căn cứ | Cải tiến đề xuất |
|---|---|---|
| P1 | Dashboard local hiển thị queue dài với scrollbar bên trong; quick actions nằm dưới queue, phải cuộn mới thấy. [Dashboard](../static/js/dashboard.js) nạp queue trước welcome/actions. | Đưa tiêu đề và CTA theo role lên đầu, thêm số liệu có thể bấm lọc, chỉ hiển thị các việc quan trọng trong overview. Queue dài chuyển sang Requests. |
| P1 | Requests local xếp nhiều input lọc phía trên danh sách hẹp; cả danh sách và detail có vùng cuộn riêng. Người dùng khó quét ID/product/status/progress ngang hàng. [Request history](../static/js/combined-requests.js). | Bộ lọc gọn theo hàng; bảng có cột ổn định cho màn hình rộng. Detail mở drawer và giữ nguyên search/filter/selection khi đóng. Mobile dùng bảng cuộn riêng hoặc card, không làm cả trang tràn ngang. |
| P1 | Queue gắn nhãn overdue cùng thông tin trạng thái hành động. Cả hai đều quan trọng nhưng cần phân biệt ý nghĩa. [Queue renderer](../static/js/dashboard.js). | Tách nhãn lifecycle khỏi due date; overdue là thời hạn, returned là trạng thái. Cột tiến độ ghi rõ "Approved x/y", không dùng một progress bar vô nghĩa. |
| P2 | Main app dùng navigation ngang và subnavigation theo role, admin dùng sidebar riêng. [Main shell](../static/index.html), [admin shell](../static/admin.html). | Một ngôn ngữ navigation thống nhất; sidebar desktop, navigation gọn trên màn hình nhỏ. Admin vẫn là phạm vi riêng, chỉ hiện khi có quyền. Không tăng số mục menu nếu không cần. |
| P2 | Workload dùng pie chart với màu priority khác token semantic, ví dụ vàng sáng. [rolePie](../static/js/dashboard.js). | Thử thanh ngang có số lượng và nhãn priority; tiết kiệm chiều cao và dễ so sánh. Giữ pie nếu dữ liệu thực tế chứng minh nó hữu ích. |
| P2 | Tạo request đi từ package/product sang nhiều process và bảng editable. [Owner workflow](../static/js/owner-workflow.js), [combined request](../static/js/combined-requests.js). | Chia 3 bước: thông tin → process/data → xác nhận. Giữ draft khi quay lại, chỉ validate trường của bước hiện tại, hiển thị lỗi ngay trong form. Chưa thay nghiệp vụ chọn package hay data collection thật. |
| P2 | Main shell nạp 9 stylesheet, có nhiều lớp override theme. [CSS links](../static/index.html), [theme override cuối](../static/css/product-refresh.css). | Sau khi chốt thiết kế, gom token và component style vào nguồn thống nhất; tránh thêm một stylesheet override nữa. Đây là đề xuất maintainability, chưa có phép đo để khẳng định tải trang sẽ nhanh hơn. |

## Hợp đồng thiết kế cho demo

- Cập nhật theo feedback: compact, chuyên nghiệp, hiện đại, ưu tiên thao tác
  của user. Giảm padding header/card/table; danh sách dùng toàn chiều rộng,
  không dành một cột cho hướng dẫn. Help thu gọn, chỉ mở khi cần.
- Hồ sơ có nút My profile ngay trên header; form ngắn với tên/email.
  Lưu chỉ cập nhật sample local. Khi triển khai thật phải giữ quy trình
  Admin approval hiện có, không bỏ approval để làm UX có vẻ nhanh hơn.
- Mục tiêu: trong một màn hình, biết việc cần làm và mở request đúng.
- Giữ navy/neutral hiện tại; không đổi sang dark theme, gradient hay card
  trang trí lớn. Không thêm biểu đồ không phục vụ quyết định.
- CTA theo role: Owner tạo request, Operator mở việc được giao, Admin mở
  administration. Summary filter không cấp thêm quyền.
- Overview là điểm vào; Requests là nơi lọc và kiểm tra chi tiết.
- Nội dung dài xuống hàng hoặc cuộn trong vùng bảng; navigation không
  phụ thuộc icon hoặc màu. Dialog có tên, Escape và focus return.
- Tất cả dữ liệu/notification/status đều ghi rõ là sample; không hiển thị
  đèn "server online" giả.

## Có thể thử trong demo

1. Bấm số Active / Awaiting review / Overdue / Approved để lọc tương ứng.
2. Tìm theo request, product, lot hoặc operator; kết hợp product/status,
   đổi sort, reset filters và thử trường hợp không có kết quả.
3. Bấm tên request để mở drawer; Escape hoặc Back to queue để trở lại.
4. Đổi Preview role và xem action queue/CTA thay đổi. Quyền production
   vẫn phải do backend quyết định.
5. Owner bấm Create request, đi qua 3 bước và tạo một record **local**.
   Reload sẽ xóa record. Không có upload/approve thật.
6. Mở Prototype controls để xem loading, empty, error và retry.
7. Data Requirements/Administration chỉ minh họa cấu trúc và thông báo,
   không phải bản chức năng hoàn chỉnh.
8. Bấm My profile, sửa tên/email và lưu sample. Dữ liệu giữ trong phiên
   demo, reload sẽ reset; không sửa tài khoản thật.

## Kết quả kiểm tra demo

- Node regression: role queues, KPI filters, search/filter kết hợp,
  sorting và escaping.
- Browser: không có page error lúc reload; kiểm tra loading/empty/error/retry,
  tạo sample qua 3 bước, drawer/Escape/focus return và hồ sơ local.
- Viewport 320, 768, 1024, 1440px: không tràn ngang toàn trang; bảng hẹp
  được cuộn trong vùng riêng. Không có kết luận WCAG đầy đủ.

## Nếu triển khai thật

Chốt bố cục với người dùng trước, sau đó làm từng lát: dashboard/CTA,
queue/detail, rồi form tạo request. Reuse API và helper hiện có, không
copy script giả lập vào app. Giữ quyền role, unread badge, navigation state,
validation workbook và semantics process-level. Cần cache version cho asset
và kiểm thử role/accessibility thực tế trước release.

Chưa có thay đổi vào giao diện production trong task này. Đóng gói/deploy
phải theo [yêu cầu deployment](DEPLOYMENT_REQUIREMENTS.md).
