# SMB share update: UI 1.0.4 / Backend 1.0.3

Offline update for an existing portable host at UI 1.0.3 / Backend 1.0.2
with the previously delivered SMB timeout patch installed. It keeps runtime
data and accounts. It does not create or copy packages to the new share.

The release folder is
`\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Create it and copy reviewed release ZIPs and their checksums separately before
using Admin > Updates > Check. The Windows account running the host must have
read access. The old default is mapped to the new path at runtime; custom
shares are left unchanged.

## Install

1. Copy the offline ZIP and its checksum to a local folder on the host. Verify
   `Get-FileHash .\NPI-smb-share-update-v1.0.4.zip -Algorithm SHA256` against
   the adjacent `.sha256`, then extract the ZIP locally.
2. Notify users. Make sure no update is running. Stop the host with Ctrl+C and
   wait for the supervisor and app to exit. Do not delete any host files.
3. Run `apply_smb_share.bat`. Paste the existing host folder containing
   `start_host.bat`, `python_portable`, and `runtime`, without quotes.
4. The supervisor patch checks the exact previously patched supervisor hash,
   checks lock and port, and backs up that file. The pair upgrade checks the
   current versions, packages, compatibility and schema, then backs up runtime,
   secret and supervisor state before preparing the new pair.
5. After `Update prepared`, run the existing `start_host.bat`; do not type
   `NEW`. Refresh the browser and verify UI 1.0.4 / Backend 1.0.3, login,
   existing records, and Admin > Updates > SMB release folder.

If the pair step fails, the supervisor patch remains installed. Do not restart,
retry or edit state blindly; inspect the error and contact the developer. If
the pair was not switched, `rollback_smb_share_tooling.bat` can restore the
old supervisor after the host is stopped. Do not run pair rollback unless the
new pair was successfully prepared.

## Rollback

Stop the host normally. Run `rollback_smb_share_pair.bat` first, then
`rollback_smb_share_tooling.bat`, using the same host folder. Both verify their
expected state and refuse unexpected changes. Restart `start_host.bat` and
verify UI 1.0.3 / Backend 1.0.2 and existing records. Runtime data and jobs
remain current; old databases are never restored automatically. The original
timeout patch and its independent rollback record are retained. The original
configured SMB path is not overwritten by this update.

Keep the offline ZIP and private backups until the update has been accepted.