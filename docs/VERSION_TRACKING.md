# Quản lý phiên bản NPI Data Collection

Cập nhật gần nhất: **2026-12-18**. Tài liệu này theo dõi phiên bản đã tạo,
đã publish và đã cài; ba trạng thái này không đồng nghĩa với nhau.

## Phiên bản mới nhất

**App 1.1.36**: đã build, xác minh đọc lại từ SMB và publish atomic lên SMB
(`NPI-App-v1.1.36.zip` + `.sha256`), **chưa xác nhận cài lên production host**.
Thay đổi chính: chuẩn hóa lại bố cục giao diện Main App và **Admin Console**
theo hướng gọn và đồng bộ (topbar `54px`, badge `#appVersion` đặt ngang hàng,
thẻ KPI dạng ngang, bảng Requests có `thead` sticky, chân wizard Create Request
sticky, lưới 2 cột cho 4 khối trong **Data Requirement Management**, góc bo nhẹ
`5px`–`10px`), thêm thanh nhảy nhanh theo công đoạn kèm tên Operator phụ trách
(`static/js/combined-requests.js`), bỏ thanh tiến trình 4 bước và ẩn badge tên
template thừa cạnh tên file upload (`static/js/submissions.js`) lẫn cạnh tiêu đề
công đoạn.

- App ZIP SHA-256: `26809e50966a4a4d2a4fec016c4694f831ace838862ddec42697fead9038cf9f` (`485,989` bytes, 81 files).
- Source revision: `fc4afa53c73acd028f83cbd472b365cba25eb8b4` (`Data Collection Workflow.pptx`, `Workflow of Data Collection APP.pptx` và `docs/demos/npi-redesign-prototype.html` chưa track không nằm trong ZIP).
- Môi trường & tương thích: Python `3.15`, `schemaId: npi-fresh-baseline-1`, `pillow==13.0.0`.
- Kiểm thử trước publish (Python `3.15.3`): `tests.test_typed_releases`, `tests.test_release_app`, `tests.test_owner_catalog_and_groups`, `tests.test_request_group_creation`, `tests.test_request_group_progress`, `tests.test_submission_workflow`, `tests.test_role_access` đạt **81** tests `OK` (`skipped=1`); `node --check` sạch cho `combined-requests.js`/`submissions.js` và `node --test tests\*.js` đạt **85/85** PASS; đọc lại từ SMB khớp SHA-256, `check_host_pair` đạt `1.1.36` và `catalog()` từ bản giả lập `1.1.35` đề xuất `1.1.36` (`invalidPairCount: 0`). Full `unittest discover` chưa chạy do máy dev không có `.NET SDK`.

**App 1.1.35**: đã build, xác minh đọc lại từ SMB và publish atomic lên SMB
(`NPI-App-v1.1.35.zip` + `.sha256`), **chưa xác nhận cài lên production host**.
Thay đổi chính: thêm cột **Create date** sang bên trái **Due date** trong bảng
Requests (`static/js/workspace-requests.js`) và hiển thị dòng `Laserscribe` cùng
các trường mở rộng theo công đoạn (`extra_fields` / `extra_field_labels`) trong
ô **Request / product** và chi tiết standalone request (`static/js/request-details.js`).

- App ZIP SHA-256: `e7d5ca1142e8f80a81ece174905d13fc5f6f1114234b5255fc0e90cc49cdb3e4` (`484,525` bytes, 81 files).
- Source revision: `2cc87e89c2e8ca080fe0b38eb95e5590ad4e3f1f` (2 file `.pptx` untracked không nằm trong ZIP).
- Môi trường & tương thích: Python `3.15`, `schemaId: npi-fresh-baseline-1`, `pillow==13.0.0`.
- Kiểm thử trước publish (Python `3.15.3`): `tests.test_typed_releases`, `tests.test_release_app`, `tests.test_owner_catalog_and_groups`, `tests.test_request_group_creation`, `tests.test_request_group_progress`, `tests.test_submission_workflow`, `tests.test_role_access` đạt **81** tests `OK` (`skipped=1`); `node --check` sạch và `node --test tests\*.js` đạt **85/85** PASS; đọc lại từ SMB khớp SHA-256, `check_host_pair` và `catalog()` từ bản giả lập `1.1.34` đề xuất `1.1.35` (`invalid: 0`). Full `unittest discover` chưa chạy do máy dev không có `.NET SDK`.
- Ảnh chụp từ operator trước đợt publish `1.1.35` cho thấy host đã hiển thị `App v1.1.34`; bản `1.1.35` mới chỉ publish lên SMB, chưa cài lên host.

**App 1.1.34**: đã build, xác minh đọc lại từ SMB và publish atomic lên SMB
(`NPI-App-v1.1.34.zip` + `.sha256`), **chưa xác nhận cài lên production host**.
Thay đổi chính: đảo **Review Request** lên trên **Request Timeline** và thêm
khung cuộn `.request-timeline-list` (`max-height: 288px`, ~6 hoạt động) trong
chi tiết Request.

- App ZIP SHA-256: `e87802a7859c4163505cec81f6d714f17f8d0d51c9b21b83f57d5be4b325d298` (`483,928` bytes, 81 files).
- Source revision: `4885d9c1ce721636e5088c7aaa6bcdfc86f69d53` (2 file `.pptx` untracked không nằm trong ZIP).
- Môi trường & tương thích: Python `3.15`, `schemaId: npi-fresh-baseline-1`, `pillow==13.0.0`.
- Kiểm thử trước publish (Python `3.15.3`): `tests.test_typed_releases`, `tests.test_release_app`, `tests.test_request_group_creation`, `tests.test_request_group_progress`, `tests.test_submission_workflow`, `tests.test_role_access` đạt **77** tests OK (`skipped=1`); `node --check` sạch và `node --test tests\*.js` đạt **84/84** PASS; đọc lại từ SMB khớp SHA-256, `check_host_pair` và `catalog()` từ bản giả lập `1.1.32` đề xuất `1.1.34` (`invalid: 0`). Full `unittest discover` chưa chạy do máy dev không có `.NET SDK`; kiểm tra tự động qua Chrome bị chặn do thiếu profile Google Chrome mặc định.
- Host production hiện vẫn ghi nhận **1.1.32** theo xác nhận gần nhất của operator; publish không tự cài lên host.

**App 1.1.33**: đã publish lên SMB để thử cập nhật qua web; chưa xác nhận
cài lên host. File App và dependency giống 1.1.32; không chạy test mới trước
khi publish theo yêu cầu. SHA-256:
`5c3f0616553b47764bf356be904c752a50728a28d407468eed296537d6677429`.
Operator đã xác nhận host chạy UI/Backend 1.1.32 và kiểm tra luồng thực tế.

**App 1.1.32**: đã publish lên SMB và operator xác nhận cài lên host. Một ZIP cho
toàn bộ App, Supervisor riêng, giữ hai bản sau khi cài thành công. Gói chuyển
Python 3.15 và batch chạy một lần cũng đã publish trong `host-tools`.
Xem [chuyển đổi host](SMB_RELEASES.md#app-update). Bảng dưới là lịch sử phát hành.

- App ZIP SHA-256: `93602fb6333f69888af63d3704704429583709a2d41291dcbf49c1559e1d2553`.
- Gói chuyển đổi SHA-256: `62c9af07f8ef1531406d509487568bf21226bbdce7f8ef2cb6854895063d43b8`.
- Batch khởi chạy SHA-256: `312bddcb5f6a3630510b8a253b016e2705979b4e658002290527af9de38f6a64`.
- Source revision `55086aec0a87d55a075e792cbd85cd9321290c02`, có thay đổi chưa commit; App manifest ghi chi tiết.
- Python 3.15: 335 test và 130 subtest đạt trong lần hồi quy một phần; JavaScript 84 test đạt. Các test migration tập trung đạt; ba module test lịch sử bị loại, chưa diễn tập restart Python 3.11.
- Health production do operator kiểm tra báo UI/Backend `1.1.32`; publish không đồng nghĩa deploy.

| Nội dung | Trạng thái |
|---|---|
| UI mới nhất đã tạo & publish | **1.1.31**; pair descriptor và ZIP/checksum đã đọc lại từ SMB; tương thích UI/Backend `1.1.29`, `1.1.30`, `1.1.31`, schema `npi-fresh-baseline-1`, Python 3.11 |
| Backend mới nhất đã tạo & publish | **1.1.31**; pair descriptor và ZIP/checksum đã đọc lại từ SMB; tương thích UI/Backend `1.1.29`, `1.1.30`, `1.1.31`, schema `npi-fresh-baseline-1`, Python 3.11 |
| SHA-256 UI `1.1.31` | `e8677b8aae2354bfa9a97fce4009049e5fded03efb58c14efe600942046b9a5c` |
| SHA-256 Backend `1.1.31` | `b2b01cf1aee3c273bab0670bfefc1424824f528a01c0dc95f10d26fd91ccbfd6` |
| SHA-256 Pair `1.1.31` (`NPI-pair-v1.1.31.json`) | `95c99a3140e3ae89db13aa0ed37d0294fda5ee0874d92cb135a4cc7239466bca` |
| SHA-256 UI `1.1.30` | `83a6abad47d9bb99dfca0dcbed72a6240b4364db56e235bcfe4992718b6bf1a7` |
| SHA-256 Backend `1.1.30` | `a95cb90c08cff780e6d1d7232c77a8d712cf1422f48207815f205caeb557913b` |
| SHA-256 Pair `1.1.30` (`NPI-pair-v1.1.30.json`) | `3b5a330e79cef70ab4763da14b20de5e2f37a691758ddd6233148ef4a6278086` |
| SHA-256 UI `1.1.29` | `33f4f4b8cb70288bf3668e3bf3a4310c449f5b1b1de31457bc67f0201fe1bffe` |
| SHA-256 Backend `1.1.29` | `2648117e4f70bbe8b9f668796acaf8b8bda5a6d2c919e74ccfe9bf2436df43d7` |
| SHA-256 Pair `1.1.29` (`NPI-pair-v1.1.29.json`) | `5d69e57c79d3df671d6046cd6040e060105c3d7aa382afddd0e44f673ea44657` |
| SHA-256 UI `1.1.28` | `a8c7104f1477688b16ce61c06fc36880f5df3884404a0819638a2df1aacaaa3d` |
| SHA-256 Backend `1.1.28` | `64387e494dbd3d48ee317de6d82b4e29b37d4d300b269a507f7b67dbd52b2291` |
| SHA-256 Pair `1.1.28` (`NPI-pair-v1.1.28.json`) | `5ffd2304bae43fac7c3247c8e9ae7a80a69eee6dbc96e1da0dce652d380c5b75` |
| SHA-256 UI `1.1.27` | `6fef5c139c065428224395fa64dc86e3ba5f3de71ad8c1f5e5b09b026fea98f4` |
| SHA-256 Backend `1.1.27` | `d04594b13020917d46025613c428cb902f75782322d409f853766ded60234929` |
| SHA-256 Pair `1.1.27` (`NPI-pair-v1.1.27.json`) | `b90758f543ef415177702a5c6514437982457ccfa76532a56631cff2ce1c2e04` |
| SHA-256 UI `1.1.26` | `468c1a94466e85b2c0b6c95f0e412f07698ef28d72a145402bda565bde5541e7` |
| SHA-256 Backend `1.1.26` | `a208aa95007dfc184c2f2a7108594506ddb255e066f4594b83f14619dc302a73` |
| SHA-256 Pair `1.1.26` (`NPI-pair-v1.1.26.json`) | `a99d2d799e33ba83526aa9bef5499e4427973144158def0696b69736a40390b6` |
| SHA-256 UI `1.1.25` | `3f29747873757492a1f7b5db7e1402609006226277b9c73a93a799dd0d16c541` |
| SHA-256 Backend `1.1.25` | `0a2cd68130ec5a9c45266fd5a003258871ffb1add4e0d204f203690a3d22882b` |
| SHA-256 Pair `1.1.25` (`NPI-pair-v1.1.25.json`) | `2f3b93cd95356389341db9f880cec914ba94017e22124b51b7d678b5327a8789` |
| SHA-256 UI `1.1.24` | `673bee8dd34b3edad16f2d0b576c596eceea8aee422650fdcea162f9ab641173` |
| SHA-256 Backend `1.1.24` | `c586ef383adb3d4b614a66f17a2583a48027801afbd954583aeb811bf2af5e60` |
| SHA-256 Pair `1.1.24` (`NPI-pair-v1.1.24.json`) | `3d05305e14eb753cc63b2c94d963701531c25e53474466bd75dabe8f207544eb` |
| SHA-256 UI `1.1.23` | `c562eb4281e741915566cbfbc62f3c21ca6b500c469bd7a451b66ed649c97d35` |
| SHA-256 Backend `1.1.23` | `fa81176ea1a4ce669f0133e466d0b285078d2829ee72def2fc7eb099b70c9807` |
| SHA-256 Pair `1.1.23` (`NPI-pair-v1.1.23.json`) | `012afecd37f67008dcbb4507d55094b0c936d4c2c60e906c77d25e8900613df7` |
| SHA-256 UI `1.1.22` | `d856bac5190a38a87aa24f20e846ce6e139fdfe6712c6baa92ebbaa3a8e5c08d` |
| SHA-256 Backend `1.1.22` | `4151a93f497c2160a5d2db8083d6262b05f12bac5e2574971e9ff9b8e40d3f5a` |
| SHA-256 Pair `1.1.22` (`NPI-pair-v1.1.22.json`) | `a022dc029b7d80c1bd0851b9663af7ca6380e47bc27d90218d9a45c739f83c89` |
| SHA-256 UI `1.1.21` | `1e1b101a612da923e779e48d824a20bbb09327c2e716b595b00ee1e178e37906` |
| SHA-256 Backend `1.1.21` | `280aa8dd9ed9fd452dcdd376e7854a783e52736404d1bcf3787a6286e0a43471` |
| SHA-256 Pair `1.1.21` (`NPI-pair-v1.1.21.json`) | `bb88911b08e042ddee719c41408dfb55a0753618617e80961742d1637aa45f8a` |
| SHA-256 UI `1.1.20` | `0017ef3a6edbd9cbbb424e08fbe124734e19af79039c3c775a0b59d4c73c5aa9` |
| SHA-256 Backend `1.1.20` | `93fb067cffd3f0bd232b982c67bc4bd438ed38e82e7ea6c95bbd30929e6009f9` |
| SHA-256 Pair `1.1.20` (`NPI-pair-v1.1.20.json`) | `b7c9ddf69ebb3c482f88203a558ba5f768549c483de7ffb49aaf7d4444d3017b` |
| SHA-256 UI `1.1.19` | `b790c4ecb7ebb6a539ce16ec7a91fe15b9bc73c196bca9f000dedc5949ce3a83` |
| SHA-256 Backend `1.1.19` | `341015efa0043bdafcbe5d70d5aff983342d990a91c65a920634e73d6110b262` |
| SHA-256 Pair `1.1.19` (`NPI-pair-v1.1.19.json`) | `7b6f5561b14bd643a391864a487cc946fa72e7a5ef059a00c8e936d8c57b31ab` |
| SHA-256 UI `1.1.18` | `ff03f2bbc1f90091254586df92e93565c839ca5c9f2d3b2fb579c4413cd1ae9c` |
| SHA-256 Backend `1.1.18` | `54f1476d897e4e4f852084224e4fb4273fce12eadeedfee33848785a031c2090` |
| SHA-256 Pair `1.1.18` (`NPI-pair-v1.1.18.json`) | `73d2cc352a6561f34e1ef42704b5a0a07264724b3c8e4b70068ce798543c649d` |
| SHA-256 UI `1.1.17` | `aa085f061c4f7d4308ea969b7e270723e3111f3c83cb3807d6732d2e01ebb22f` |
| SHA-256 Backend `1.1.17` | `c235813402ddb512e667baedbce36fa0305b1d023cfb838618965e22d1e97b32` |
| SHA-256 Pair `1.1.17` (`NPI-pair-v1.1.17.json`) | `88696b0a5626cac735f556518527c69c3c086e4967e51ff7522e038acb6173ec` |
| SHA-256 UI `1.1.16` | `fff0ebd8e9ba084cf3d8836b364b8d62f38e7ec58c31aa1b512b74fc8f68d663` |
| SHA-256 Backend `1.1.16` | `2784759c0713c4c6cdd303658172aec8f3fcbd3628048ec62266a837f356cc24` |
| SHA-256 Pair `1.1.16` (`NPI-pair-v1.1.16.json`) | `a86998d60a250484fc98e9a2ea84e4634db095d5d63027bbcfda58e760487b43` |
| SHA-256 UI `1.1.15` | `c5e3702cf2630242e6ba78cd7eae550e1f301e7f4677ff8a3e9ae561a7e994e2` |
| SHA-256 Backend `1.1.15` | `171fd5ab9eb697694cc5f04717694d820343e1b09f10c70a5d0ca2af1fb411d2` |
| SHA-256 Pair `1.1.15` (`NPI-pair-v1.1.15.json`) | `a0e4f48bf2e83e41fb097d7c9bb86c815af86f824ffe13e36c2fe720d1555238` |
| SHA-256 UI `1.1.14` (superseded, Python 3.14 build) | `5ee3630fed9cc7871f81253744fdfd9f24682ccac778288ba5250b4a9f896f7b` |
| SHA-256 Backend `1.1.14` (superseded, Python 3.14 build) | `5ea70940d3585edf090e4277207d32d01090fe06429c0d3da5cde8af981a31c9` |
| SHA-256 Pair `1.1.14` (`NPI-pair-v1.1.14.json`, superseded) | `536a347bab97d3807bfbb155c15542e56f9c94b2a6b99fca19c5ed00bb061874` |
| SHA-256 UI `1.1.13` | `7c2834fb1d9a7242e136c893a1b5735fd25b26f2868c283f06a07643e3a41210` |
| SHA-256 Backend `1.1.13` | `dd6bf3bdb43e86d19c267477ad51cc5c7db235bc7dec7714af3deb447235a927` |
| SHA-256 Pair `1.1.13` (`NPI-pair-v1.1.13.json`) | `505c2959752d6a0604ca05b277f2000accd80219cae5d18c6d501efda39b115f` |
| SHA-256 UI `1.1.12` | `2a909a171982366aabdf505e54c7e818ec7c46ca1a9610f5d80d313fd6ca9584` |
| SHA-256 Backend `1.1.12` | `25252f2cc21ef8a693ed549c32be708b14ac1332e376214d1eb68524a011267b` |
| SHA-256 Pair `1.1.12` (`NPI-pair-v1.1.12.json`) | `7f29bb592aa5b0a7e404ccb278fc604876d64abef31ec9273204c80fa7a47dd8` |
| SHA-256 UI `1.1.11` | `f1959614f40bb7d284f99832e76aede1225a0c6ef96673de4dc84634d74b0d37` |
| SHA-256 Backend `1.1.11` | `9d2cb119a861c1dff0e270faccc32edd259a5c32daa74b7a93bc4762d2491653` |
| SHA-256 Pair `1.1.11` (`NPI-pair-v1.1.11.json`) | `bfb7e6df3bf1b8502b1d2ccacefe9d9c73be53238be844534584c3f84edd491a` |
| SHA-256 UI `1.1.10` | `9c131aa6d5fa57cc082de280f20f55b433bc6e09b043deffce049a47a2271a4d` |
| SHA-256 Backend `1.1.10` | `8450f5aaef619d31620500354534ec6337979d7ca8a3e521c632a62ed772b105` |
| SHA-256 Pair `1.1.10` (`NPI-pair-v1.1.10.json`) | `2680c4878768ed759694256ef2c53da6ad1d1d1b1bd6cbeff6fd4040577eb2b5` |
| SHA-256 UI `1.1.9` | `6e9a6b8e6fee78e2ab6f543bf886d4e95a973a07eb73942f6ce88376a092bb89` |
| SHA-256 Backend `1.1.9` | `ddfad7411e28a42f47666648db127f6afa8c1c5eff77f489ee2c18ee4b6ecb64` |
| SHA-256 Pair `1.1.9` (`NPI-pair-v1.1.9.json`) | `da3695e37a6368c3fff77beed248ac7e6d3cab3c1a96fe89a41879e3422ee903` |
| SHA-256 UI `1.1.8` | `cbbb9a41cdcea938ea3f2222aebd75dcabc33c6fa2ee6434172c7394057a329f` |
| SHA-256 Backend `1.1.8` | `44fcbe692a177a602ed30eb573b6affe8d84b60db2196f231f5f124df5e92028` |
| SHA-256 Pair `1.1.8` (`NPI-pair-v1.1.8.json`) | `5227c1f2fbb31c7de0de3fe06c6995f228faa6a3a58046f4bc5dbfb27ab62352` |
| SHA-256 UI `1.1.7` | `d75b5393abff7a9d965d2c9abca3a156c6d0f18f23f73b6cc2b1a9f98dbf3910` |
| SHA-256 Backend `1.1.7` | `33578915e9bf3a0944e71a5d270cb4e66da6ee0f61f712705873059889a83e4f` |
| SHA-256 Pair `1.1.7` (`NPI-pair-v1.1.7.json`) | `d5200db883a9b6790836c5f0ee57abf8f346357108708936bb38188917aecfdf` |
| SHA-256 UI `1.1.4` | `ef957ab2e832545f255d71b9ed57fe50a85520c7608160ee5430ee4a578a977f` |
| SHA-256 Backend `1.1.4` | `0617c450530f6b5363bd7b048085565d292055af3a41e96b50f3971bed19553a` |
| SHA-256 UI `1.1.3` | `5d81bb6e18938abd1f142c855ea17bd059c5b8c50a633c2c9566d5d6a6574511` |
| SHA-256 Backend `1.1.3` | `13042854d876658d82461983e5468a1e4065a67aa6a7ce7c88747354598de68e` |
| Gói nâng cấp cặp offline `1.1.1 -> 1.1.2` | `NPI-pair-upgrade-v1.1.1.zip`, SHA-256 `91907d324ecfc774316c503c48aa3752541cc8827f39f21b327dc8b04319252a` |
| Host Manager | `1.0.4` đã publish `host-tools/NPI-host-manager-v1.0.4.zip`; SHA-256 `acb15ac1e9f18e7f6ae197f9b8b1fa2fc50ee2f0f41ab3b292eb9c591a71af7a` |
| Controller bootstrap | `1.0.0` đã publish `host-tools/NPI-supervisor-controller-v1.0.0.zip`; SHA-256 `b6871e3fdcd8ba886dc587ee10104c121fc49061aea68d2f4fe7831b6b1896e6` |
| Supervisor smoke | `1.0.1` đã publish `releases/NPI-supervisor-v1.0.1.zip`; SHA-256 `dd8996ed25b5bc6cfbb431f5e651457904ceb77cf12d20b84429a6f6793e4288` |
| Host Manager 1.0.4 EXE | SHA-256 `14ff5d11e77ce1de247f66a0ed68246c11752d44e430551bdfe1bca919c39a0a`; operator báo thao tác hoàn tất, version chưa kiểm tra độc lập |
| Host Manager 1.0.5 | EXE thêm log bền vững đã build local; SHA-256 `ed0f8e642638935df27748d5d1419c16c230298f8b5553b0380e4205a30b539f`; chưa publish hoặc cài host |
| Host Manager 1.0.6 | Hỗ trợ cấu hình Python local ngoài host và chặn journal chuyển đổi chưa hoàn tất; đã build candidate, chưa publish hoặc cài host |
| Baseline nhúng trong Host Manager | UI/Backend `1.1.2`; SHA-256 `ee9bf740ef8ec716518f30b24d39c951e9032130ef7d1a2f34946242e9c9c238` |
| Host Manager 1.0.3 EXE | SHA-256 `52534d4fb6deddea0623b0211c2cdc51684fc7efacf9e75177ba882f1fb7ee4c` |
| Phát hành | Cặp `1.1.21`, `1.1.20`, `1.1.19`, `1.1.18`, `1.1.17`, `1.1.16` & `1.1.15` (UI/Backend, Python 3.11), `1.1.14` (superseded do đóng gói nhầm Python 3.14), cùng các bản trước `1.1.3`–`1.1.13`, controller `1.0.0`, supervisor `1.0.1` và Manager `1.0.4` đã publish trên SMB; ZIP/hash/catalog đọc lại thành công |
| Host | Operator xác nhận cập nhật lên `1.1.13` ngày 2026-12-04; `/health/ready` tại `http://vnbh01ws0004:9172` trả `200 OK` (`ui: "1.1.13"`, `backend: "1.1.13"`, `schemaDigest: 5f5f75ed...`). Bản `1.1.22` **đã publish, chưa cài lên host** |
| Cài đặt và rollback | [Supervisor web release 1.1.4](SUPERVISOR_WEB_RELEASE_114.md) |

## Chuẩn bị phát hành 1.1.23

Cặp UI/Backend `1.1.23` đã sẵn sàng trong Git, nhưng chưa build hoặc publish
lên SMB vì máy phát triển không có quyền truy cập share. Cặp này giữ schema
`npi-fresh-baseline-1`, không đổi dependency và tương thích với cặp `1.1.22`
theo khai báo của builder. Chưa cài phiên bản này lên host.

Thay đổi gồm gửi toàn bộ Request để Owner duyệt một lần; Operator Notes lưu
riêng theo tài khoản; xóa file đang chờ duyệt trong Request; và cập nhật
Request History, Request details, Overview, trạng thái cùng điều hướng.

Kiểm tra local bằng Python 3.11.9: JavaScript `79/79` pass; 64 test Python
nghiệp vụ liên quan pass; bộ `test_typed_releases`, `test_release_app`,
`test_runtime_root` và `test_backup_data` đạt `42` test, có `1` skip có điều
kiện; `git diff --check` sạch. `test_backend_security` còn một lỗi fixture
`/api/operators` và một test cần file `NPI Data Collection.exe` không có
trong checkout. Bandit không cài trong môi trường.

## Phát hành 1.1.25

Ngày 2026-12-14, cặp UI/Backend `1.1.25` được build bằng Python 3.11.9 từ
revision `bd03d0dbb6888a2dc33451c3d82122b5f37eadb0` và publish lên SMB. Thay
đổi gồm nộp từng process ngay trong chi tiết Request (`POST /api/request-groups/<group_id>/processes/<request_id>/submit`
và nút **Submit Process**), hiển thị ngay các process đã nộp cho Owner tại
Overview/Awaiting Review/Notifications/Preview, và sửa truy vấn duyệt
`Approve Request` chỉ xét submission `SUBMITTED` mới nhất (tránh kẹt bởi file
mới hơn đã `REMOVED`/`UPLOADED`). Schema không đổi; cặp khai báo tương thích
`1.1.24`/`1.1.25`.

| Artifact | SHA-256 |
|---|---|
| `NPI-ui-v1.1.25.zip` | `3f29747873757492a1f7b5db7e1402609006226277b9c73a93a799dd0d16c541` |
| `NPI-backend-v1.1.25.zip` | `0a2cd68130ec5a9c45266fd5a003258871ffb1add4e0d204f203690a3d22882b` |
| `NPI-pair-v1.1.25.json` | `2f3b93cd95356389341db9f880cec914ba94017e22124b51b7d678b5327a8789` |

Kiểm tra trước publish: `node --check` cho `static\js\workspace-requests.js`,
`static\js\combined-requests.js`, `static\js\submissions.js` và
`node --test tests\*.js` **80/80 pass**; 10 module Python liên quan (`63/63`
test) pass; `git diff --check` sạch. Publisher chạy với `--skip-tests` bằng
`.venv\Scripts\python.exe` (Python 3.11.9). ZIP, sidecar `.sha256`, pair
descriptor và `src.web_update_engine.catalog()` đọc lại từ SMB khớp build local
(`invalidPairCount: 0`, `recommendation: 1.1.25`). **Đã publish, chưa cài trên
host**; publish không tự kích hoạt release.

## Phát hành 1.1.24

Ngày 2026-12-11, cặp UI/Backend `1.1.24` được build bằng Python 3.11.9 từ
revision `1bc2f100f7e58e06c0151c18dbc4480cceb3fe93` cùng thay đổi local chưa
commit để Operator thấy priority theo các process được giao trong Request
History. API danh sách trả phân công từng process; Owner/Admin tiếp tục thấy
priority tổng hợp. Schema không đổi; cặp khai báo tương thích `1.1.23`/`1.1.24`.

| Artifact | SHA-256 |
|---|---|
| `NPI-ui-v1.1.24.zip` | `673bee8dd34b3edad16f2d0b576c596eceea8aee422650fdcea162f9ab641173` |
| `NPI-backend-v1.1.24.zip` | `c586ef383adb3d4b614a66f17a2583a48027801afbd954583aeb811bf2af5e60` |
| `NPI-pair-v1.1.24.json` | `3d05305e14eb753cc63b2c94d963701531c25e53474466bd75dabe8f207544eb` |

Kiểm tra trước publish: `tests.test_per_process_operator_priority_dashboard`
pass; `node --check` cho hai script workspace và
`node --test tests\test_workspace_requests.js` **10/10 pass**; `git diff --check`
sạch. Publisher dùng `--skip-tests` sau khi chạy các kiểm tra tập trung này.
ZIP, checksum file và pair descriptor đã được đọc lại từ SMB và khớp build
local. **Đã publish, chưa cài trên host**; publish không tự kích hoạt release.

## Phát hành 1.1.23

Ngày 2026-12-11, cặp UI/Backend `1.1.23` được build bằng Python 3.11.9 từ
revision `1bc2f100f7e58e06c0151c18dbc4480cceb3fe93` và publish lên SMB.
Thay đổi gồm luồng gửi Request, ghi chú Operator, quản lý file và các màn hình
Requests/Overview. Schema không đổi; cặp khai báo tương thích `1.1.22`/`1.1.23`.
Ba file PowerPoint untracked trong worktree được ghi trong provenance metadata,
không nằm trong các ZIP phát hành.

| Artifact | SHA-256 |
|---|---|
| `NPI-ui-v1.1.23.zip` | `c562eb4281e741915566cbfbc62f3c21ca6b500c469bd7a451b66ed649c97d35` |
| `NPI-backend-v1.1.23.zip` | `fa81176ea1a4ce669f0133e466d0b285078d2829ee72def2fc7eb099b70c9807` |
| `NPI-pair-v1.1.23.json` | `012afecd37f67008dcbb4507d55094b0c936d4c2c60e906c77d25e8900613df7` |

Kiểm tra trước publish theo handoff: 79 test JavaScript, 64 test Python nghiệp vụ
và 42 test build/runtime/backup pass (1 skip có điều kiện); `git diff --check`
sạch. Publisher chạy với `--skip-tests`, nên không chạy lại test trong lần
publish này. ZIP, checksum file và pair descriptor đã được đọc lại từ SMB.
**Đã publish, chưa cài trên host**; publish không tự kích hoạt release.

## Phát hành 1.1.22

Ngày 2026-12-10, cặp UI/Backend `1.1.22` được build bằng Python 3.11.9 từ
revision `71ac8de7fbcf654730915615e7a437368753ba5d` và publish lên SMB.
Thay đổi gồm nộp theo phân công từng process, upload cộng tác trong cùng
Request với **Assigned** và **Uploaded by** tách biệt, cùng cập nhật workspace
Requests và trạng thái workflow. Pair `1.1.21` hiện hành được giữ nguyên và
cặp mới khai báo tương thích `1.1.21`/`1.1.22`; không có thay đổi schema.

| Artifact | SHA-256 |
|---|---|
| `NPI-ui-v1.1.22.zip` | `d856bac5190a38a87aa24f20e846ce6e139fdfe6712c6baa92ebbaa3a8e5c08d` |
| `NPI-backend-v1.1.22.zip` | `4151a93f497c2160a5d2db8083d6262b05f12bac5e2574971e9ff9b8e40d3f5a` |
| `NPI-pair-v1.1.22.json` | `a022dc029b7d80c1bd0851b9663af7ca6380e47bc27d90218d9a45c739f83c89` |

Kiểm tra trước publish: JavaScript `79/79` pass; 66 Python regression tests
liên quan pass. Full Python suite đã chạy 338 test nhưng không xanh
(12 failures, 17 errors, 10 skipped); output có lỗi ở các test Host Manager
cần .NET SDK, công cụ này không có trong môi trường build. ZIP và SHA-256 đã
được đọc lại từ SMB và khớp artifact local. **Đã publish, chưa cài trên host**;
publish không tự kích hoạt release.

## Trạng thái host

Operator cung cấp ảnh Host Manager báo **Running, UI 1.1.2 / Backend 1.1.2**
sau khi chuẩn bị host. Ngày 2026-12-02, health endpoint host sau cập nhật báo
UI/Backend `1.1.4`; người vận hành báo thao tác hoàn tất không thấy lỗi.
Health endpoint không xác nhận version Manager, controller hay supervisor.

SMB mặc định mới: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Agent đọc lại share ngày 2026-12-02: catalog giả lập active `1.1.3` đề xuất
`1.1.4 / 1.1.4`, không có pair descriptor lỗi. Đây không phải xác nhận đã cài.
Trước ngày 2026-12-02, catalog đã được dọn để giữ cặp `1.1.3 / 1.1.3` và
fresh-host installer. Các gói `1.1.4` và supervisor `1.0.1` hiện được publish
thêm; bản cũ không bị ghi đè.

Git `origin/main` đã fast-forward tới `90f3476` (sync security/workflow 1.1.1).
Revision manifest `483ab42` không tồn tại như Git object riêng, nhưng đã so
74 file source trong typed UI/Backend 1.1.1 với `origin/main`: nội dung khớp
100% sau khi chuẩn hóa CRLF/LF. Các thay đổi pair updater/Host Manager sau đó
vẫn local và chưa commit.

## Lịch sử chính

| Ngày | UI / Backend | Nội dung | Tình trạng ghi nhận |
|---|---|---|---|
| 2026-12-09 | UI/Backend `1.1.21` | Thêm khu vực upload Excel template (`.xlsx`/`.xlsm`, tùy chọn tên và chọn nhiều file) ngay trong hộp thoại **Add Process / Step** (`static/js/requirements.js`) khi thêm Process tạm thời hoặc vĩnh viễn; bổ sung nút **`+ Add Template`** và nút **`Delete`** cho từng template ngay trên Bước 1 của **Create Request** (`static/js/combined-requests.js`, `static/css/product-refresh.css`), tự bật `Excel file required` và tự tick sẵn các template vừa upload | Đã push `origin/main` (`ab0a4cd`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node tests\test_temporary_process_wizard.js` + `node --test tests\*.js` **73/73 PASS**; `git diff --check` sạch; đọc lại SMB `_catalog` từ cả active `1.1.13` và `1.1.20` (`invalidPairCount: 0`, `recommendation: 1.1.21`, `schemaId: npi-fresh-baseline-1`). UI SHA-256 `1e1b101a612da923e779e48d824a20bbb09327c2e716b595b00ee1e178e37906`, Backend SHA-256 `280aa8dd9ed9fd452dcdd376e7854a783e52736404d1bcf3787a6286e0a43471`, Pair SHA-256 `bb88911b08e042ddee719c41408dfb55a0753618617e80961742d1637aa45f8a` |
| 2026-12-08 | UI/Backend `1.1.20` | Sửa lỗi UI mất danh sách file khi Operator upload từ file thứ 2/3 trở đi hoặc bấm **Remove** (tách `#submission-actions-<requestId>` làm sibling đứng trước `#uploadResult-...` và render sẵn khung trống trong `static/js/combined-requests.js` / `static/js/request-details.js`, thêm `text-transform: none` cho `.upload-status-tag` và `.template-match-tag`); đồng thời cải tiến engine `src/template_matcher.py` loại cột placeholder `columnA`..`columnAL`, không cho fixed profile của group gây nhiễu khi process đã có template upload, tăng trọng số cột (`0.60`) + metadata (`0.20`), giảm lệ thuộc tên sheet/tên file (`0.12`/`0.08`) và thêm điểm phân biệt cột để nhận diện chính xác các file kết quả như `KH5CZ1HX-01(40mm-s).xlsx` từ `Form mẫu đo chipping hàng bình thường.xlsx` | Đã push `origin/main` (`60d0cd7`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --test tests\*.js` **73/73 PASS**; 3 module Python (`test_template_matcher_and_request_templates` bao gồm test trên 3 file chipping thật, `test_template_inspector_and_multi`, `test_process_template_images`) **14/14 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB `_catalog` từ cả active `1.1.13` và `1.1.19` (`invalidPairCount: 0`, `recommendation: 1.1.20`, `schemaId: npi-fresh-baseline-1`). UI SHA-256 `0017ef3a6edbd9cbbb424e08fbe124734e19af79039c3c775a0b59d4c73c5aa9`, Backend SHA-256 `93fb067cffd3f0bd232b982c67bc4bd438ed38e82e7ea6c95bbd30929e6009f9`, Pair SHA-256 `b7c9ddf69ebb3c482f88203a558ba5f768549c483de7ffb49aaf7d4444d3017b` |
| 2026-12-08 | UI/Backend `1.1.19` | Tách quy trình Add/Edit/Remove process tạm thời theo từng Request trong Create Request vs. Add/Edit/Delete process vĩnh viễn trong Data Requirements; hiển thị tên Product trên màn chi tiết Request; sửa lỗi `submitCombinedRequest` giữ nguyên mảng `templateIds` khi tạo nhiều template cho 1 process; bổ sung nút **Manage Templates** và API `POST /api/request-groups/<gid>/processes/<rid>/templates` cho phép Owner thêm/đổi/xóa/upload template sau khi tạo Request; thêm `src/template_matcher.py` gắn flag ẩn (`NPI_TPL:v1:...`) vào `docProps/core.xml` khi tải template theo Request (giữ nguyên master download) và tự nhận diện file Excel Operator upload (ưu tiên flag ẩn 100%, fallback so khớp cấu trúc/cột/metadata kể cả `.xlsm`) kèm badge kết quả và sửa lỗi `activeSubmissionIds == []` trên request `REJECTED` | Đã push `origin/main` (`27356c7`, `01c79f8`, `bb0850e`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng: `node --test tests\*.js` **72/72 PASS**; các module trọng tâm Python (`test_process_template_images`, `test_template_matcher_and_request_templates`, `test_template_inspector_and_multi`) **13/13 PASS** sau lần sửa cuối (trước bản sửa `admin_templates.py`, `discover` 330 test ghi nhận 12 lỗi môi trường `No .NET SDKs were found` ở `test_host_manager_protocol.py` + 10 skipped); `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB `_catalog` từ cả active `1.1.13` và `1.1.18` (`invalidPairCount: 0`, `recommendation: 1.1.19`, `schemaId: npi-fresh-baseline-1`). UI SHA-256 `b790c4ecb7ebb6a539ce16ec7a91fe15b9bc73c196bca9f000dedc5949ce3a83`, Backend SHA-256 `341015efa0043bdafcbe5d70d5aff983342d990a91c65a920634e73d6110b262`, Pair SHA-256 `7b6f5561b14bd643a391864a487cc946fa72e7a5ef059a00c8e936d8c57b31ab` |
| 2026-12-08 | UI/Backend `1.1.18` | Giữ hiển thị và lựa chọn Excel template tách biệt tuyệt đối theo từng process (upload ở process nào chỉ hiện ở process đó, bỏ kế thừa form cố định theo group giữa các process như `WAFER_SAW_WASH` với `AOI_POST_SAW`), ẩn cụm chọn/xem template trên các process chưa có template khi Create Request, gộp cụm nút header Process Templates trong Data Requirements thành một danh sách thống nhất, và hỗ trợ `templateId` trong `preview-draft` | Đã push `origin/main` (`86bbf53`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check` & `node --test tests\*.js` **68/68 PASS**; 4 module Python (`test_template_inspector_and_multi`, `test_chipping_form_parser`, `test_owner_catalog_and_groups`, `test_process_template_images`) **20/20 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB `_catalog` từ cả active `1.1.13` và `1.1.17` (`invalidPairCount: 0`, `recommendation: 1.1.18`, `schemaId: npi-fresh-baseline-1`). UI SHA-256 `ff03f2bbc1f90091254586df92e93565c839ca5c9f2d3b2fb579c4413cd1ae9c`, Backend SHA-256 `54f1476d897e4e4f852084224e4fb4273fce12eadeedfee33848785a031c2090`, Pair SHA-256 `73d2cc352a6561f34e1ef42704b5a0a07264724b3c8e4b70068ce798543c649d` |
| 2026-12-08 | UI/Backend `1.1.17` | Chuyển Process Group sang code-driven (`WAFER_SAW`: `WAFER_SAW_WASH` + `AOI_POST_SAW`, bật `Laserscribe`, bỏ highlight Top/Back Max), tìm Request History theo `Laserscribe` & rút gọn nhãn `Search request`, cho phép Owner bật/tắt `Excel file required` sau khi giao request, hỗ trợ Operator upload nhiều file đa định dạng (Data Analysis chỉ chạy Excel; preview inline ảnh/PDF/CSV/TXT hoặc Download cho Office), hỗ trợ Owner/Admin upload & chọn nhiều Excel template cho mỗi process, đồng thời thêm engine `src/template_inspector.py` tự quét metadata, cột X/Y và bảng công thức khi upload (cho phép Inspect/Edit sau upload), giữ nguyên schema SQLite | Đã push `origin/main` (`08aa968`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check` & `node --test tests\*.js` **68/68 PASS**; 10 module Python (`test_template_inspector_and_multi`, `test_multi_file_submissions`, `test_owner_process_template_upload`, `test_process_template_images`, `test_submission_workflow`, `test_submission_access`, `test_request_group_creation`, `test_request_priority_and_specs`, `test_chipping_form_parser`, `test_backend_security`) **77/77 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB `_catalog` từ cả active `1.1.13` và `1.1.16` (`invalidPairCount: 0`, `recommendation: 1.1.17`, `schemaId: npi-fresh-baseline-1`). UI SHA-256 `aa085f061c4f7d4308ea969b7e270723e3111f3c83cb3807d6732d2e01ebb22f`, Backend SHA-256 `c235813402ddb512e667baedbce36fa0305b1d023cfb838618965e22d1e97b32`, Pair SHA-256 `88696b0a5626cac735f556518527c69c3c086e4967e51ff7522e038acb6173ec` |
| 2026-12-07 | UI/Backend `1.1.16` | Dời nút `+ Add Process / Step` vào bên trong bước `1 · Processes & data` sau khi bấm `Create Request` (giữ nguyên dữ liệu Step 1/Step 2 sau khi thêm process mới), ẩn badge tên group khỏi danh sách process ở 3 màn hình để group chạy ngầm gọn mắt, và nâng cấp modal **Manage Process Groups & Rules** với bộ chọn checkbox có lọc tìm nhanh + chống gán trùng giữa các group + nút **Export JSON / Import JSON** (`parseImportedProcessGroupsPayload`) | Đã push `origin/main` (`b1e2d26`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check` trên `requirements.js`, `owner-workflow.js`, `combined-requests.js` + `node --test tests\*.js` **68/68 PASS**; 3 module Python mục tiêu (`test_owner_catalog_and_groups`, `test_chipping_form_parser`, `test_request_priority_and_specs`) trên `.venv` Python 3.11.9 **10/10 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB catalog từ cả active `1.1.13` và `1.1.15` (`invalidPairCount: 0`, `recommendation: 1.1.16`) & `check_host_pair` trên `.venv` Python 3.11 đạt hợp lệ. UI SHA-256 `fff0ebd8e9ba084cf3d8836b364b8d62f38e7ec58c31aa1b512b74fc8f68d663`, Backend SHA-256 `2784759c0713c4c6cdd303658172aec8f3fcbd3628048ec62266a837f356cc24`, Pair SHA-256 `a86998d60a250484fc98e9a2ea84e4634db095d5d63027bbcfda58e760487b43` |
| 2026-12-07 | UI/Backend `1.1.15` | Process Groups & Rule Engine (`WAFER_SAW_WASH_GROUP` + `DEFAULT`), trường `Laserscribe` theo group rule, quyền Owner chỉnh Priority/Spec (kể cả `PENDING_REVIEW`) và thêm Product/Step vào catalog, đảo thứ tự wizard tạo Request (`1 · Processes & data` -> `2 · Request details`), 2 mẫu Chipping Excel cố định (`CHIPPING_STANDARD`, `CHIPPING_BACKSIDE_LENGTH`, nhúng payload trong `src/fixed_template_assets.py`) kèm parser header-driven, Top/Back Max PASS/FAIL & gallery sheet `PHOTO`; dùng **Phương án A** (`src/request_metadata_store.py` lưu JSON dưới `storage/request_metadata/`) để **giữ nguyên 100% schema SQLite (`schemaDigest: 5f5f75ed...`)** và hỗ trợ Web Update 1-click | Đã push `origin/main` (`1fb7062`), publish SMB bằng `.venv\Scripts\python.exe` (Python 3.11.9, `--skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check static\js\*.js` + `node --test tests\*.js` **66/66 PASS**; 10 module Python (`test_chipping_form_parser`, `test_owner_catalog_and_groups`, `test_request_priority_and_specs`, `test_request_group_creation`, `test_request_group_progress`, `test_submission_workflow`, `test_submission_access`, `test_role_access`, `test_dashboard_workload`, `test_backend_security`) **88/88 PASS** + test mục tiêu trên `.venv` Python 3.11.9 **10/10 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; `git diff --check` sạch; đọc lại SMB catalog từ active `1.1.13` (`invalidPairCount: 0`, `recommendation: 1.1.15`) & `check_host_pair` trên `.venv` Python 3.11 đạt hợp lệ (`src/request_metadata_store.py`, `src/fixed_template_assets.py`, `src/chipping_form_parser.py`, `src/process_group_engine.py` có đủ trong Backend ZIP). UI SHA-256 `c5e3702cf2630242e6ba78cd7eae550e1f301e7f4677ff8a3e9ae561a7e994e2`, Backend SHA-256 `171fd5ab9eb697694cc5f04717694d820343e1b09f10c70a5d0ca2af1fb411d2`, Pair SHA-256 `a0e4f48bf2e83e41fb097d7c9bb86c815af86f824ffe13e36c2fe720d1555238` |
| 2026-12-07 | UI/Backend `1.1.14` | Bản đóng gói đầu tiên của commit `1fb7062` bị build nhầm bằng Python 3.14 hệ thống thay vì `.venv` Python 3.11.9 nên host `[3, 11]` từ chối (`invalidPairCount: 1`); được thay thế ngay bằng bản `1.1.15` chuẩn Python 3.11 | Đã publish SMB (giữ nguyên bất biến trên share, **không cài host**, đã bị thay thế bởi `1.1.15`). UI SHA-256 `5ee3630fed9cc7871f81253744fdfd9f24682ccac778288ba5250b4a9f896f7b`, Backend SHA-256 `5ea70940d3585edf090e4277207d32d01090fe06429c0d3da5cde8af981a31c9`, Pair SHA-256 `536a347bab97d3807bfbb155c15542e56f9c94b2a6b99fca19c5ed00bb061874` |
| 2026-12-04 | UI/Backend `1.1.13` | Lọc phần **Workload and statistics** (`Workload by Priority` & `Requests by Priority`) theo trạng thái chưa kết thúc flow của từng role, loại bỏ `APPROVED` & `CANCELLED` và gộp truy vấn `priorityCounts` đồng bộ trực tiếp từ `requestsByPriority` (`OWNER`: `PENDING_REQUEST`, `ASSIGNED`, `PENDING_REVIEW`, `REJECTED`; `OPERATOR`: `PENDING_REQUEST`, `ASSIGNED`, `REJECTED`) | Đã push `origin/main` (`53ac9c5`, `0564172`), publish SMB (`publish_release.py --version 1.1.13 --skip-tests`) và **đã cài lên host** (2026-12-04, `/health/ready` xác nhận `ui: "1.1.13"`, `backend: "1.1.13"`, `schemaDigest: 5f5f75ed...`). Kiểm chứng trước publish: `tests.test_dashboard_workload`, `tests.test_role_access`, `tests.test_request_group_progress` **25/25 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; đọc lại catalog từ active `1.1.7` (`invalidPairCount: 0`, `recommendation: 1.1.13`) & `check_host_pair` từ SMB hợp lệ. UI SHA-256 `7c2834fb1d9a7242e136c893a1b5735fd25b26f2868c283f06a07643e3a41210`, Backend SHA-256 `dd6bf3bdb43e86d19c267477ad51cc5c7db235bc7dec7714af3deb447235a927`, Pair SHA-256 `505c2959752d6a0604ca05b277f2000accd80219cae5d18c6d501efda39b115f` |
| 2026-12-04 | UI/Backend `1.1.12` | Sửa cơ chế phối hợp 2 Operator chung Request: sửa nút `Refresh` và `Submit Request` trong ngăn kéo (`requestHistoryDetail`) giữ đúng `targetId` để không render đè ra `#work` phía sau; gửi thông báo `SUBMISSION_UPLOADED` tới các co-Operator khác khi có ≥2 Operator cùng phụ trách Request; thêm kiểm tra `expectedSubmissionIds` chống nộp nhầm file cũ và tự refresh ngăn kéo khi đồng nghiệp vừa upload bản mới hơn | Đã push `origin/main` (`d3c43a2`) và publish SMB (`publish_release.py --version 1.1.12 --skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check static\js\combined-requests.js` + `node --test tests\*.js` **65/65 PASS**; 11 module Python (`test_submission_workflow`, `test_submission_access`, `test_request_group_creation`, `test_request_group_progress`, `test_request_concurrency`, `test_notification_reminders`, `test_owner_request_notes`, `test_role_access`, `test_database_concurrency`, `test_admin_user_lifecycle`, `test_backend_security`) **87/87 PASS**; `bandit -r app src -ll` **0** lỗi Medium/High; đọc lại catalog từ active `1.1.7` (`invalidPairCount: 0`, `recommendation: 1.1.12`) & `check_host_pair` từ SMB hợp lệ. UI SHA-256 `2a909a171982366aabdf505e54c7e818ec7c46ca1a9610f5d80d313fd6ca9584`, Backend SHA-256 `25252f2cc21ef8a693ed549c32be708b14ac1332e376214d1eb68524a011267b`, Pair SHA-256 `7f29bb592aa5b0a7e404ccb278fc604876d64abef31ec9273204c80fa7a47dd8` |
| 2026-12-04 | UI/Backend `1.1.11` | Mở rộng hitbox bấm mở Request ra toàn bộ dòng `<tr>` (`tr.request-history-tr` + `openWorkspaceRequestRow`) trong bảng Requests kèm hiệu ứng hover cả dòng, giữ nguyên nút `<button class="request-history-row">` cho điều hướng bàn phím, tránh kích hoạt đúp nút con và bảo toàn bôi đen văn bản | Đã push `origin/main` (`e3e29ea`) và publish SMB (`publish_release.py --version 1.1.11 --skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check static\js\workspace-requests.js` + `node --test tests\*.js` **65/65 PASS**; đọc lại catalog từ active `1.1.7` (`invalidPairCount: 0`, `recommendation: 1.1.11`) & `check_host_pair` từ SMB hợp lệ. UI SHA-256 `f1959614f40bb7d284f99832e76aede1225a0c6ef96673de4dc84634d74b0d37`, Backend SHA-256 `9d2cb119a861c1dff0e270faccc32edd259a5c32daa74b7a93bc4762d2491653`, Pair SHA-256 `bfb7e6df3bf1b8502b1d2ccacefe9d9c73be53238be844534584c3f84edd491a` |
| 2026-12-03 | UI/Backend `1.1.10` | Bỏ hoàn toàn trường Email khỏi Register, My Profile, giao diện Admin (Pending Accounts / All Accounts / Account Change Requests) và các API auth/users/operators, đồng thời giữ nguyên schema bảng `users` (`email TEXT NOT NULL UNIQUE`) bằng placeholder nội bộ `no-email+<hex>@local.invalid` để giữ nguyên `schemaDigest` | Đã push `origin/main` (`de26bab`) và publish SMB (`publish_release.py --version 1.1.10 --skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --check` + `node --test tests\*.js` **64/64 PASS**; `python -m unittest discover -s tests` **286 PASS**, 10 skip có điều kiện, 12 fail chỉ thuộc `test_host_manager_protocol.py` do máy build không có `.NET SDK`; `bandit -r app src -ll` **0** lỗi Medium/High; đọc lại catalog từ active `1.1.7` (`invalidPairCount: 0`, `recommendation: 1.1.10`) & `check_host_pair` từ SMB hợp lệ. UI SHA-256 `9c131aa6d5fa57cc082de280f20f55b433bc6e09b043deffce049a47a2271a4d`, Backend SHA-256 `8450f5aaef619d31620500354534ec6337979d7ca8a3e521c632a62ed772b105`, Pair SHA-256 `2680c4878768ed759694256ef2c53da6ad1d1d1b1bd6cbeff6fd4040577eb2b5` |
| 2026-12-03 | UI/Backend `1.1.9` | Rà soát trước phát hành: sửa Data Analysis không chế limit `0`; dọn queue khi xóa user `PENDING_APPROVAL` & `account_change_requests`; kiểm tra trùng `username`/`email` không phân biệt hoa-thường; giữ khóa `must_change_password` qua `auth_version >=`; đồng bộ min 5 ký tự & `maxlength`; refresh Admin All Users + ghi `audit_logs` + bỏ gọi đúp template; refresh My Profile & hiện review note; khóa modal `must_change_password` & redirect `/admin`; thu hồi quyền Operator đã gỡ trên child `APPROVED`; đếm badge theo Request phân biệt; thêm Add Note cho Owner & sửa fallback `packageCode`/ảnh `jpg`; thống nhất khái niệm `Combined Request` -> `Request`; gộp Submit/Review/Note/Admin Override theo trọn bộ Request; bỏ tự tick mặc định `Excel file required` | Đã push `origin/main` (`6a14d85`) và publish SMB (`publish_release.py --version 1.1.9 --skip-tests`), **chưa cài host**. Kiểm chứng trước publish: `node --test tests\*.js` **64/64 PASS**; 28 module web-app Python **184 chạy, 183 PASS, 1 skip có điều kiện** (`test_build_supervisor_release_set_from_verified_host_artifacts`); `bandit -r app src -ll` **0** lỗi Medium/High; independent security diff review không phát hiện lỗ hổng; đọc lại catalog (`invalidPairCount: 0`, `recommendation: 1.1.9`) & `check_host_pair` từ SMB hợp lệ. UI SHA-256 `6e9a6b8e6fee78e2ab6f543bf886d4e95a973a07eb73942f6ce88376a092bb89`, Backend SHA-256 `ddfad7411e28a42f47666648db127f6afa8c1c5eff77f489ee2c18ee4b6ecb64`, Pair SHA-256 `da3695e37a6368c3fff77beed248ac7e6d3cab3c1a96fe89a41879e3422ee903` |
| 2026-12-03 | UI/Backend `1.1.8` | Sửa lỗi xếp lớp CSS (`.top` `z-index: 30`, `#mainNavigation` `position: static; z-index: auto`) để thanh menu trái không đè lên header khi cuộn trang | Đã push `origin/main` (`48486c9`) và publish SMB (`publish_release.py --skip-tests`), chưa cài host. `node --test tests\*.js` đạt **64/64 PASS** (gồm assertion mới trong `tests/test_dashboard_layout.js`); đọc lại catalog & `check_host_pair` từ SMB đạt `COMPATIBLE`. UI SHA-256 `cbbb9a41cdcea938ea3f2222aebd75dcabc33c6fa2ee6434172c7394057a329f`, Backend SHA-256 `44fcbe692a177a602ed30eb573b6affe8d84b60db2196f231f5f124df5e92028`, Pair SHA-256 `5227c1f2fbb31c7de0de3fe06c6995f228faa6a3a58046f4bc5dbfb27ab62352` |
| 2026-12-03 | UI/Backend `1.1.7` | Đăng ký mật khẩu tối thiểu 5 ký tự; điều hướng thông báo theo loại & role (Admin/Owner/Operator) + Admin hash tabs; cho phép chọn process 0 Data Requirement; sửa lỗi mất/ẩn custom data khi bấm Done ở Step 2; web favicon `/favicon.ico` & `static/npi_app.ico`; kèm native Desktop Launcher `.exe` | Đã push `origin/main` (`893c6dd`), publish SMB và cài lên host qua Admin **Update all**; `/health/ready` ngày 2026-12-03 xác nhận `ui: "1.1.7"`, `backend: "1.1.7"`, `schemaDigest: 5f5f75ed...`. Kiểm chứng trước publish: `node --test tests\*.js` **64/64 PASS**; `unittest discover -s tests` **279 PASS**, 10 skip, 12 test HostManager `.NET SDK` không chạy được do máy build không có `.NET SDK`; `bandit -r app src -ll` **0** lỗi Medium/High. UI SHA-256 `d75b5393abff7a9d965d2c9abca3a156c6d0f18f23f73b6cc2b1a9f98dbf3910`, Backend SHA-256 `33578915e9bf3a0944e71a5d270cb4e66da6ee0f61f712705873059889a83e4f`, Pair SHA-256 `d5200db883a9b6790836c5f0ee57abf8f346357108708936bb38188917aecfdf` |
| 2026-12-02 | UI/Backend `1.1.6`, Supervisor `1.0.1` | Cùng source 1.1.5 + lệnh publish/cài một chạm (`publish_release.bat`, `install_latest.bat`) | Đã publish và cài qua `--install`; health host xác nhận UI/Backend `1.1.6`, status báo Supervisor `1.0.1`. UI SHA-256 `99bbd676d5714c5e8c0b57da49b3a440d275d81ff398ec54c9d12c005d42fb62`, Backend `ff8ae930de8a86690ed617f58fdc82264530ac126afcecbc47c4113560d398ef` |
| 2026-12-02 | UI/Backend `1.1.5` | Tinh chỉnh giao diện: bỏ KPI/nút trùng, quick filter gọn trên Requests, empty state nhẹ hơn, tiêu đề và hướng dẫn cho Data Requirements, nút header dạng ghost; nút **Update all** trong Admin → Updates; lệnh `publish_release.bat` | Đã publish SMB bằng `publish_release.py` (JS 64 pass, Python 296 OK); UI SHA-256 `7231e8e0cb6e007e276a6d8882a1b3b16a84e660997145592db717a857910a94`, Backend `a51eed9b59496db35a78c0a93f0e4e65f75f5a72133c14c9a27dcb1e73fd03db`; chưa cài host |
| 2026-12-02 | UI/Backend `1.1.4`, Supervisor `1.0.1`, Manager `1.0.4` | Cập nhật supervisor qua web; controller bootstrap một lần | Đã publish; health host xác nhận cặp `1.1.4`, các thành phần host chưa kiểm tra version độc lập |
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
