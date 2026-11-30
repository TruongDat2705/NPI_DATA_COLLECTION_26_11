# Existing-host SMB timeout patch

This is a **manual, one-time stable-tooling patch**, not a UI/Backend release.
It requires no Windows administrator rights and does not reinstall the app.
It targets the original tooling from the delivered fresh-host `1.0.0` bundle;
modified tooling is refused rather than overwritten.

## Operator steps

1. Download `NPI-host-smb-fix-v1.0.0.zip`, copy it to a **local** folder on the
   host and extract it. Do not execute the patch directly from SMB.
2. Make sure no web update is in progress. In the existing host console press
   **Ctrl+C**, wait for supervisor/child shutdown, and close the old batch.
   Do not delete the host folder or runtime.
3. Run `apply_host_smb_fix.bat` normally. Paste the existing extracted host
   folder containing `start_host.bat`, `python_portable` and `runtime`,
   without surrounding quotes. This is not the patch folder.
4. Wait for **SMB tooling patch complete**, then run the existing
   `start_host.bat`. Existing accounts/data are reused; do not type `NEW`.
5. On the web, Admin → Updates → Check. Allow up to **60 seconds** for SMB.
   Apply Backend `1.0.1` first, reconnect, then UI `1.0.2`.

If the installer reports a lock, occupied port, modified files or a blocked
update, stop and inspect that error. It deliberately does not kill processes,
remove stale locks or bypass release validation.

## Tooling backup and rollback

Before any replacement, the installer saves the exact original tooling under
`<host>\host-tooling-backups\smb-timeout-<unique-id>`, with per-file before/after
hashes. The backup includes helper copies in composed deployments, not SQLite
or other runtime data. The backup path is printed on successful installation.

To undo: stop the host normally, run `rollback_host_smb_fix.bat`, paste the
same host folder, wait for success and start the existing `start_host.bat`.
Rollback verifies the backed-up bytes and current patched files before
restoring. It retains the backup; it never restores an old database.
Helpers in deployments created by later web updates are also restored to the
verified original helper, so tooling rollback preserves startup validation.
Failed replacement attempts restore the pre-attempt code and report failure.

## Scope and limits

- Release catalog budget: **8 → 60 seconds**.
- Check control request budget: **10 → 70 seconds**, covering SMB plus pipe
  overhead. Other control operations keep their existing deadlines.
- Release staging budget: **30 → 60 seconds**, still bounded and before drain.
- Share-check failure is explicitly reported to Admin and logged on the host;
  stale catalog selections are invalidated.
- Patches only `scripts/host_supervisor.py`, `src/host_control.py` and copies of
  that stable helper inside existing composed deployments. This preserves
  startup verification and future compositions/rollback.
- Does not change release ZIPs/checksums, UI/Backend version, schema, accounts,
  configuration, uploads, secret, database or supervisor journal.
- Does **not** fix a genuinely disconnected, inaccessible or hanging SMB
  server. If it still times out after 60 seconds or reports path/access
  failure, verify the share from the host using the same Windows account.
  The browser user's SMB access is irrelevant to the host's access.
- The original fresh-host bundle manifest remains a baseline installation
  record; this separate patch records its own hashes/backup. Do not reuse a
  patched host folder as an unmodified fresh-install distribution.

## Developer verification

Regression tests cover the 60/70-second contracts, a real named-pipe response
delayed beyond the former 10-second API deadline, explicit API errors,
stale-catalog invalidation, backup/rollback, modified-file/running-host refusal
and recovery from failed writes. Verify the delivered ZIP on disposable
portable-host data before distribution; never use the production database.

## Published artifact and verified evidence: 2026-11-30

- Manual patch ZIP:
  `\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\host-tools\NPI-host-smb-fix-v1.0.0.zip`
  (separate from the Admin's typed `releases` catalog).
- SHA-256:
  `b2b0a2f75e8a4962986851239471d08d4941e979de2833b4511c5dffd0afffb4`.
  The adjacent `.zip.sha256` is published checksum-last without overwriting.
- Full Python regression suite: **187 passed**. Subsequent tooling-rollback
  fix and deadline verification: **5 focused tests passed**, including a new
  regression for deployments created after patch installation.
- The exact ZIP was applied using the original delivered portable Python
  **3.11.9** on an extracted fresh-host bundle with disposable data.
  A real protected control Check completed despite an injected **11-second**
  SMB delay, exceeding both previous deadlines.
- On that patched portable host, actual SMB Backend `1.0.1` then UI `1.0.2`
  updates succeeded; both generated backup ZIPs passed verification.
- Tooling rollback after those web updates restored both original and
  newly-created deployment helpers. The host restarted successfully at
  UI `1.0.2` / Backend `1.0.1`, retaining synthetic database rows, uploaded
  bytes and secret. Patch/rollback did not change supervisor journal bytes.
- The initial unpublished candidate exposed the later-deployment rollback
  problem; it was discarded after hash verification and fixed before the
  final candidate above was tested and published.
- Inverting the Check-only timeout condition failed its regression test;
  the correct source was restored and verified against the published ZIP.
- All disposable supervisors/children were stopped and temporary hosts
  removed. Production installation and real-host SMB stability remain
  operator actions; publication is not installation or activation.
