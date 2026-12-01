# Cai moi host offline voi supervisor

Goi `NPI-host-fresh-v1.0.0.zip` danh cho Windows x64, khong can quyen Admin,
Python installer hay Internet tren host. Co Python portable 3.11.9, thu vien
server, code/tooling, UI + Backend baseline va checksum. Khong co database,
tai khoan, password, secret, uploads hay thu vien/template hien tai.

## Operator: giai nen va chay

1. Bao nguoi dung bao tri; cho upload hoan tat, Ctrl+C dung app cu.
2. **Giu nguyen thu muc app cu lam backup, khong xoa ngay.**
   Goi nay khong backup host cu va khong import du lieu cu.
3. Kiem tra SHA256 ZIP so voi file checksum di kem:

   ```powershell
   Get-FileHash .\NPI-host-fresh-v1.0.0.zip -Algorithm SHA256
   Get-Content .\NPI-host-fresh-v1.0.0.zip.sha256
   ```

4. Giai nen ZIP vao thu muc local **moi, rong**, vi du
   `C:\Users\zbrzyy\NPI\NPI_HOST_1_0_0`. Khong giai nen de len app cu,
   khong chay ZIP truc tiep, khong giai nen tren SMB.
5. Double-click [start_host.bat](../start_host.bat).
   Go `NEW` de xac nhan cai moi. Nhap username, email, display name,
   password va confirm password cho Admin. Password khong hien khi go.
6. Script kiem tra goi/IP/port, stage baseline, tao runtime moi,
   tao Admin, adopt baseline va bat supervisor.
7. Mo `http://10.240.31.112:9172`, dang nhap, kiem tra Admin > Updates:
   UI va Backend `1.0.0`. Upload/cau hinh lai thu vien/template can thiet
   tren Admin; goi khong mang theo cac Excel/config hien tai.

Neu IP khac, mo PowerShell tai thu muc da giai nen:

```powershell
.\start_host.bat --host 10.240.31.112 --port 9172
```

Tham so IP/port/share chi dung khi adopt lan dau. Lan sau dung gia tri da luu.
Mac dinh share:
`\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Tai khoan Windows chay host can doc share; user chi can browser.
Neu may khac khong truy cap duoc port, can IT cho phep inbound TCP 9172.
HTTP chi danh cho LAN tin cay, khong ma hoa password/cookie.

## Chay lai, loi va rollback

- Double-click cung batch de chay lai: khong tao lai DB, Admin hay secret;
  khong adopt lai, khong reset version.
- Giu cua so mo. Ctrl+C dung app. Day khong phai service/autostart:
  sau reboot/dang xuat phai chay batch lai, bang cung tai khoan Windows.
- Runtime nam trong `runtime` ben trong thu muc giai nen; bao gom
  `data`, `config`, `storage`, secret va `.npi-supervisor`.
  **Khong doi ten/di chuyen thu muc sau adopt** vi state luu duong dan tuyet doi.
- Loi giua setup: script bao loi va khong xoa/de len runtime da tao.
  Giu folder loi de review; giai nen ZIP vao folder rong khac de cai moi.
  Khong xoa lock hay state de thu lai neu chua kiem tra process.
- Muon quay ve app cu: dung supervisor moi, kiem tra port da duoc giai phong,
  chay launcher cu tu folder backup cu. Du lieu cua hai ban la rieng biet;
  ban cu khong co cac cap nhat du lieu sau khi chuyen sang ban moi.
- Sau baseline, dung [quy trinh Updates/backup/rollback](SUPERVISED_UPDATES.md).
  Khong can giai nen lai full ZIP cho moi UI/Backend update.
- Baseline `1.0.0` cua goi da khai bao counterpart `1.0.0` va `1.0.1`,
  theo lua chon cua operator. Day la slot cho patch tuong thich ke tiep,
  khong phai xac nhan mot code tuong lai chua review. Dev chi publish
  `1.0.1` sau khi test, khong doi schema/dependency, va khai counterpart
  `1.0.0`/`1.0.1` theo cac pair da review. Khi chuan bi `1.0.1`, phai
  lap tiep danh sach version duoc ho tro cho lan update sau.
  Chi khai `1.0.0` trong ca hai baseline se khong co duong update version
  moi qua web; builder mac dinh bao thu nhu vay neu khong truyen option.

## Dev: tao lai full ZIP

Dung Python portable x64 3.11 voi dependencies dung `requirements.txt`.
Giu cac license di kem Python va wheel. File `python311._pth` can co
`python311.zip`, `.`, `Lib\site-packages`, `..`, `import site` moi dong.
Builder kiem tra Python va dependency pins truoc khi dong goi; khong copy venv,
runtime, config, storage hay secrets. Khong overwrite version da xuat ban.

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_host_bundle tests.test_typed_releases
.\.venv\Scripts\python.exe scripts\build_host_bundle.py --python-directory .\python_portable --version 1.0.0 --schema-id npi-fresh-baseline-1 --compatible-version 1.0.1 --notes .\release-notes.txt --tests "Command va ket qua thuc te"
```

Builder tao ZIP va SHA256 trong `release`, kem `host-bundle.json` ghi revision,
dirty-tree status, notes, test results va hashes. Checksum khong phai chu ky:
chi nhan goi tu dev/publisher tin cay. Package UI/Backend trong `release` cua
goi co the publish len SMB theo [SMB_RELEASES.md](SMB_RELEASES.md).

## Bang chung kiem thu local

- Full Python unittest discovery: **178 passed**; JavaScript Node tests:
  **40 passed**.
- ZIP da giai nen vao folder co khoang trang, dung Python portable voi PATH
  chi co Windows System32: bootstrap database/Admin, login, readiness va
  Updates/catalog thanh cong. Harness headless dung getpass pipe fallback;
  operator thuc te nhap password an trong console.
- Batch `--prepare-only` chay lai khong tao lai Admin hay secret.
- Update UI `1.0.0` -> `1.0.1` tren share local gia lap thanh cong; Backend
  giu `1.0.0`, backup tu dong duoc verify bang utility hien co.
- Ctrl+Break dung supervisor/child, lock duoc giai phong, khong con listener;
  tai khoan va secret duoc giu nguyen.
- Mutation guard runtime hien co lam regression test fail; da restore guard.

Khong phai kiem thu tren host that. Khong tu publish package production len
SMB va khong thay the app dang chay tu may dev.
