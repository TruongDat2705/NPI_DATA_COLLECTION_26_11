# Audit giao diện và HTML demo

## Dashboard layout correction after UI 1.0.2

The live screenshot exposed a CSS cascade conflict: the older desktop rule
`body:has(#mainNavigation) #dashboard .dashboard-welcome` retained its border
and background while the newer workspace rule removed padding. The old
two-column grid also positioned actions in the middle; Admin retained a
1100px maximum width. This was reproduced in a browser using the real shell,
full stylesheet order and actual Owner/Operator/Admin dashboard renderers.

The final workspace layer now targets the dashboard ID, removes the legacy
card chrome/width limit, and uses a wrapping flex header with right-aligned
desktop actions and left-aligned mobile actions. Attention-queue heading and
empty-state margins are compact. No JavaScript workflow or data changes.

Verification: 55 JavaScript tests passed, including a new layout regression
that failed before the fix. Browser measurements at 320/768/1024/1440/1920
confirmed no page overflow, no welcome border, actions inside the header,
desktop right alignment and four real zero-state KPI cards for every role.
Owner screenshot checked after the fix. Existing font inheritance resolved
to Segoe UI/Arial, so no speculative font replacement was made.
This correction was subsequently published in
[UI 1.0.3 / Backend 1.0.2](UI_RELEASE_1_0_3.md) with an offline pair-upgrade
bundle. Published immutable UI 1.0.2 is unchanged; host activation is manual.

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

## Triển khai vào app thật

Giao diện workspace đã được tích hợp vào source app; demo vẫn là tài liệu
offline, không được dùng làm backend hay nguồn dữ liệu.

- Sidebar desktop, navigation cuộn ngang trên mobile; Requests mở danh sách
  thay vì đưa Owner thẳng vào form tạo. My Profile hiện trực tiếp ở header.
  Notifications, account menu, unread badge và quyền Admin giữ nguyên.
- Overview đặt CTA theo role trước bốn KPI. KPI lấy từ toàn bộ response
  `/api/request-groups`, không suy ra tổng từ action queue bị giới hạn.
  Đây là **request có quyền xem**, không phải tất cả đều do người đang đăng
  nhập tạo: scope Owner của API cũ được giữ nguyên. Action queue chỉ hiển thị
  tối đa sáu việc quan trọng, kèm nút mở danh sách đầy đủ.
- Bảng request tìm theo ID, process, product, lot, operator; giữ filter
  product/operator/date/overdue và thêm status, sort due/priority/name.
  Due date và lifecycle status là hai thông tin riêng.
- Drawer dùng detail/upload/review/preview/timeline hiện có. Escape hoặc
  Back to queue trả focus về request; mở/đóng giữ filter và scroll.
  Refresh lịch/status giữ filter, detail mới cập nhật lại dòng và KPI;
  response async cũ không được ghi đè lựa chọn mới.
- Tạo request thật: details → process/data → confirmation. DOM các bước
  được giữ để Previous không mất input, custom row hay lựa chọn Excel.
  Validate từng bước, submit qua payload/API cũ, disable submit trong khi
  gửi, giữ form và hiển thị lỗi nếu gửi thất bại. Draft chỉ tồn tại trong
  wizard đang mở; rời form hoặc reload không lưu draft.
- Profile gọn hơn, password thu trong một mục mở rộng. Non-Admin vẫn gửi
  yêu cầu thay đổi và chờ duyệt; không dùng hành vi save sample của demo.

### Contract và điểm mở rộng cho dev

- `static/js/workspace-requests.js`: KPI, filter/sort/table và drawer state.
- `static/js/combined-request-wizard.js`: step state, validation và confirmation.
  Nạp sau `combined-requests.js`; payload/data collection vẫn ở module cũ.
- Sections chính nằm dưới `#workspaceContent`; navigation không còn tìm
  `.page > section`. Style workspace nằm trong layer cuối
  `static/css/product-refresh.css`, scope riêng, không đổi layout Admin.
- GET `/api/request-groups` thêm integer `approved_process_count`:
  số child request có status `APPROVED`; standalone là 0 hoặc 1.
  Không thay field cũ, quyền truy cập hay schema. **Upload không đồng nghĩa
  với approved**. UI không giả định số approved khi backend chưa có field.
- Đã publish [UI 1.0.2 và Backend 1.0.1](UI_RELEASE_1_0_2.md) lên SMB theo
  yêu cầu tiếp theo. Chưa kích hoạt trên host. Vì có additive Backend change,
  Admin phải update Backend trước rồi UI; không phát hành UI-only lên Backend
  baseline rồi coi là đủ tính năng. Đọc compatibility bridge trong
  [supervised updates](SUPERVISED_UPDATES.md) và
  [yêu cầu deployment](DEPLOYMENT_REQUIREMENTS.md).

### Kiểm tra implementation

- Kết quả cuối: **180 Python tests + 54 Node tests passed**; mutation đổi
  điều kiện review count làm hai test thất bại, đã restore điều kiện đúng.
- Node tests: KPI/process-level review, search/filter/sort/escaping,
  shell/script order, wizard validation, stale response, refresh giữ filter,
  selection/template và preview/review/upload regression.
- Python tests: approved counts của group hỗn hợp và standalone, request
  creation/progress, cùng full regression suite.
- Browser dùng SQLite/config/account test riêng: Owner tạo request qua ba
  bước, Previous giữ input; Operator hoàn tất process không cần Excel;
  Owner approve và bảng cập nhật Approved 1/1, giữ search. Profile Owner
  vẫn pending/khóa field, tên tài khoản chưa đổi trước khi Admin duyệt.
- Owner/Operator/Admin navigation, drawer/Escape/focus return, empty filter,
  mở Admin console; viewport 320/768/1024/1440 không tràn ngang trang.
  Workbook upload/analysis được kiểm tra bằng regression tests; không tuyên
  bố đã audit WCAG đầy đủ hoặc kiểm tra production host.
- Một lượt full suite gặp timing ở test supervisor
  `test_schema_change_blocks_automatic_rollback`: test thấy state `blocked`
  trong memory trước khi journal disk hoàn tất. Chạy riêng và full Python
  sau khi dừng browser fixture đều pass. Không sửa updater hoặc nới assertion
  trong task UI này.
