# Admin web updates: developer and host runbook

Status: Implemented and verified locally on Windows with disposable data.
Fresh offline host ZIP delivered; UI 1.0.1 published to SMB. On 2026-11-30
the user confirmed the update test worked. Actual production installation
was performed by the operator, not independently inspected by the agent.
[Specification](WEB_UPDATE_SPEC.md) · [Plan and task progress](tasks/todo.md).
Current supervisor release and host status: [1.1.4 runbook](SUPERVISOR_WEB_RELEASE_114.md)
and [version tracking](VERSION_TRACKING.md). The historical handoff below is
not proof of the active production version.

## What runs where

The dashboard hotfix uses a one-time
[offline UI 1.0.3 / Backend 1.0.2 pair upgrade](UI_RELEASE_1_0_3.md).
The old pair's exact mutual declarations block either independent next
version. Do not overwrite old packages or edit cached manifests to bypass it.

If SMB checks intermittently fail on the host, see the separate
[existing-host timeout patch](HOST_SMB_FIX.md). This is stable tooling, so a
Backend ZIP alone cannot install the fix.

- SMB holds published UI/Backend ZIPs and adjacent checksums:
  `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
- Updated supervisor tooling maps the former default share to this new path at
  startup; custom shares remain unchanged. Admin > Updates displays the actual
  supervisor share and can copy it for File Explorer. Existing hosts need the
  updated stable tooling and UI installed separately; a Backend ZIP alone does
  not update the supervisor. Existing published ZIPs are not moved automatically.
- The host keeps Python, supervisor, release cache, update state, backups,
  SQLite, configuration, uploads and secret on its local disk.
- One supervisor owns one Flask/Waitress child on `10.240.31.112:9172`.
  Admin uses the website, not the host desktop, for routine updates.
- Start the supervisor once on the host and keep its console open. This is
  not a service; closing the console/signing out/rebooting stops recovery.
- The existing unsupervised/manual launcher remains supported, but web
  updates require explicit baseline adoption and supervised startup.

## Developer handoff: 2026-11-30

### Delivered state and evidence

- Full install artifact: `NPI-host-fresh-v1.0.0.zip`, source `d059913`,
  SHA-256 `53d45408eeaa15cbdd1c041d7b8838dabe6cddcca3d98acd95c98f17d1703a8d`.
  It contains portable Python 3.11.9 x64, server dependencies, stable tooling
  and paired UI/Backend baseline. It deliberately contains no old database,
  accounts, secret, configuration/templates or uploads.
- The user chose a fresh installation, not migration of old data. The batch
  asks for `NEW` and a new Admin account; subsequent starts reuse adopted
  state. Do not rerun fresh setup or delete source/runtime to install patches.
  See [fresh installation](FRESH_HOST_INSTALL.md).
- UI patch `1.0.1` adds the version badge on all four entry pages, without
  Backend/schema changes. Published ZIP and checksum are on the approved SMB
  share. [Release identity and test details](UI_RELEASE_1_0_1.md).
- Expected active pair after the accepted test: UI `1.0.1`, Backend `1.0.0`,
  schema ID `npi-fresh-baseline-1`. Ask the operator/check live Updates before
  future releases; do not infer production state from a dev checkout.
- Full host implementation: 178 Python tests and 40 JavaScript tests passed.
  Subsequent UI patch: all 46 JavaScript tests and 31 focused Python update
  tests passed. Real disposable baseline update retained accounts, uploads
  and secret, verified the generated backup, and stopped gracefully.
  Browser checked all four pages at 320/768/1024/1440 without overflow.
  User reported acceptance; host's exact install directory is not recorded.

### How to continue without blocking the next update

**Workspace publication, 2026-11-30:** Backend `1.0.1` and UI `1.0.2` are now
on SMB, verified on the delivered portable host with disposable data.
The original Backend `1.0.0` was also copied unchanged from the full-host ZIP
for web-selectable rollback. Old UI `1.0.1` was not overwritten.
Update Backend first, then UI; recover old UI first, then old Backend.
See [workspace release notes/checksums](UI_RELEASE_1_0_2.md).
Publication is not activation: the latest operator-confirmed live pair is
still UI `1.0.1` / Backend `1.0.0` until the host Admin confirms otherwise.

Compatibility is **mutual and exact**, not a semantic-version range:
the current UI must allow the candidate Backend, and the current Backend
must allow the candidate UI. Every published ZIP is immutable.

- Baseline Backend `1.0.0` allows UI `1.0.0` and `1.0.1` only.
  Therefore publishing UI `1.0.2` alone will be incompatible with that Backend.
- Active UI `1.0.1` allows Backend `1.0.0` and `1.0.1`.
  A reviewed Backend `1.0.1` can be used as the next compatibility bridge:
  declare support for active UI `1.0.1` and planned UI `1.0.2`, review/test
  those pairs, then update Backend first. A subsequent UI `1.0.2` must
  explicitly allow Backend `1.0.1`. These are planning examples, not built
  releases or permission to publish untested future code.
- Future slots do not prove schema/API compatibility. Before publication,
  inspect the live pair, existing immutable manifests and source behavior,
  run `check-typed-pair` and functional tests for each actual pair being shipped.
- UI changes use `build-typed --type ui`; Backend Python changes use
  `--type backend`. Keep Python/dependency pins and schema ID unchanged for
  this web workflow. Dependency/schema/config migrations need a separately
  reviewed manual procedure and backups.
- Build locally, record real notes/tests/revision, verify/stage locally.
  Publish a complete ZIP via a unique temporary name, verify its hash,
  rename without overwrite, then publish its checksum last. Re-read using
  the catalog. Never silently replace a previously published version.
- Publishing does not activate production. The Admin explicitly checks,
  selects, confirms and verifies the persisted outcome/actual versions.

### Implementation pitfalls worth retaining

- Stable supervisor/control/release/runtime-gate helpers are excluded from
  Backend ZIPs. Changing them requires a separate host-tooling deployment;
  publishing only a Backend ZIP cannot update those helpers.
- Fresh bootstrap sets `NPI_APP_ROOT` before importing database/app modules.
  It initializes the normal app schema before adoption. Confirmation and
  Admin/getpass run in one process to avoid buffered stdin loss.
- The fresh launcher runs supervisor in-process after adoption, so console
  stop waits for drain/child shutdown rather than leaving a wrapper's child.
  Preserve this ownership; tests cover it.
- Runtime/state uses absolute adopted paths. Do not move/rename the extracted
  folder afterwards or copy dev `.npi-supervisor` state to the host.
- Version badge uses the loaded script's `ui` query and HEAD `/login` response
  headers, not a hardcoded release string or current checkout version. It
  warns when the host UI differs from this loaded page; Backend is a snapshot
  at page load. Ordinary dev is explicitly unversioned.
- Shared `product-refresh.css` remains the final stylesheet. Versioned shell
  HTML ignores conditional/range headers to avoid stale partial metadata.
- Checksums are corruption checks, not publisher signatures. Only trusted
  devs write SMB; the host user needs read access, ordinary users need browser
  access only. LAN HTTP remains unencrypted.
- Keep old host folders/backups private. Do not commit local SQLite,
  secrets, runtime/config/uploads, portable environment or generated ZIPs.
  Local Git commits and SMB artifacts are separate deliverables; verify
  remote Git state explicitly when push is requested.

## One-time host adoption

For a **fresh empty installation** using the full offline ZIP and one batch,
follow [Fresh host install](FRESH_HOST_INSTALL.md). That workflow creates a new
runtime/Admin and does not import any old host data or templates.

Do this in a maintenance window with the host operator. Do not run a second
app against the same runtime while the old launcher is still running.

1. Back up the existing app code and Python environment, plus database,
   config/storage and the existing secret separately. Protect all backup
   access. Keep the old launcher available for operator recovery.
2. Prepare the current reviewed app schema through the existing bootstrap.
   Adoption needs a real, initialized database with accounts and a stable
   schema; it does not create a blank database or perform migrations.
3. Copy stable supervisor/tooling files to the host, retaining their relative
   locations: the supervised launcher, supervisor, release/backup helpers,
   release package/control/engine modules, runtime bridge and maintenance gate.
   Do not place stable tooling inside a replaceable release directory.
4. Build and stage a mutually compatible UI+Backend baseline from reviewed
   code using the [typed package commands](SMB_RELEASES.md).
5. Stop the old app with Ctrl+C. Adopt only the reviewed baseline tuple and
   existing local runtime; start the supervisor using the commands below.
6. Confirm readiness, log in, check request/upload flows, then open Admin
   Updates and verify both current version identities.

From the host app directory, using the existing portable Python or venv:

```powershell
.\run_supervised_host.bat adopt --ui-directory .\releases\ui\1.0.0 --backend-directory .\releases\backend\1.0.0 --runtime C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION --schema-id reviewed-baseline-1 --host 10.240.31.112 --port 9172 --share \\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases --confirm-reviewed
.\run_supervised_host.bat run --runtime C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION
```

Version/schema above are examples, not a production baseline prepared here.
Adopt is a one-time explicit operation, not a command to reset deployment state.
The run command reuses the adopted share, host, port, schema and active tuple.
State is under `<runtime>\.npi-supervisor`; the host-instance lock is
`<runtime>\.npi-host.lock`. Keep both private and never copy them from dev to host.

Never manually delete a lock based only on its age. Verify the recorded PID,
host instance and port are no longer owned by a live process first. A journal
with an ambiguous interrupted activation requires operator review, not a
guessed successful state or automatic restore.

## Publishing subsequent versions

1. Review UI/API/role behavior and ensure no dependency, configuration or
   schema changes. These changes require a separate manual release procedure.
2. Run tests on a disposable database and upload directory; record actual
   commands/results in release notes.
3. Build `NPI-ui-v<version>.zip` or `NPI-backend-v<version>.zip`.
   Declare exact supported counterpart versions, reviewed schema ID, Python
   major/minor and dependency pins. Both components must allow each other.
4. Stage locally and run `check-typed-pair` against the candidate and currently
   active counterpart. This checks metadata/environment, not real schema/API
   correctness; do not substitute it for functional tests.
5. Publish the complete ZIP to SMB without overwriting an existing version,
   then publish its checksum last. Do not change an existing published manifest.

Only trusted developers may write releases. A checksum detects corruption,
not authenticity against a writer who can replace both files. Ordinary users
need only browser access, not SMB access or host credentials. Existing LAN HTTP
is an explicit insecure-network concession: credentials/cookies are not
encrypted; never expose this listener publicly.

## Admin workflow

1. Open **Updates** and check the current UI and Backend versions.
2. Click **Check update**. An SMB failure is an error, not an empty successful
   catalog. Check does not install anything.
3. Choose a specific compatible package; read notes and downtime warning.
4. Confirm once. Duplicate submissions use the same intent/job rather than
   installing twice. Do not refresh to submit another update.
5. The host stages/validates while the app remains available. It then rejects
   new business requests and drains existing work before stopping the child.
6. After stopping writers, it creates and verifies a backup, retaining the
   previous immutable code tuple. Then it starts and verifies the candidate.
7. The browser reconnects and shows persisted success, recovered failure or
   blocked/manual-recovery status plus the actual running tuple.

If a user was in the middle of an upload, let it finish. If the drain deadline
expires, the update must abort rather than force-kill unfinished writes.
Notify users of the maintenance window; this is not zero-downtime deployment.

## Backups and rollback

- Every activation retains the previous working UI+Backend tuple and local
  executable environment, with a consistent data/config/storage backup and
  separate protected secret backup.
- Update backups are under `<runtime>\.npi-supervisor\backups`.
  Existing verification/restore tools must accept the data ZIP; restore into
  a new, empty destination only, then review before switching runtime.

  ```powershell
  .\python_portable\python.exe scripts\backup_data.py verify C:\path\to\job-backup.zip
  .\python_portable\python.exe scripts\backup_data.py restore C:\path\to\job-backup.zip --restore-to C:\Users\zbrzyy\NPI\recovery-review
  ```

  The secret is separate; preserve it in protected storage. These commands
  do not restore the secret, code or Python environment.
- Startup/readiness failure attempts the previous compatible code once.
  A schema mismatch blocks recovery for operator review.
- **Never automatically restore a database backup.** Users may have written
  newer records; code rollback must run against current data when compatible.
- For an intentional rollback, select an older compatible package through the
  same checked update workflow. If its pair is not mutually compatible, use
  operator recovery after reviewing both components and the current schema.
- Backup retention is an operator policy. Do not delete the last known-good
  tuple/environment or unverified backups to save disk space.
- If both candidate and recovery fail, read the supervisor error/journal,
  keep all artifacts/backups and stop for manual repair. Never retry forever.

For local work before this implementation, a verified backup is under
`backups\before-web-update-20261130`: old code ZIP, database/config/storage ZIP
and separate secret when present; Git history is in
`backups\before-web-update-20261130.bundle`. These are private local backups,
not committed, published to SMB or a backup of the remote production host.

## Verification evidence

- Complete Python suite: 165 tests passed. Complete native JavaScript suite:
  40 tests passed. The existing desktop test dependency `pywebview==6.2.1`
  was restored locally from its declared packaging pin; server dependencies
  were not changed.
- Windows real-process tests cover crash restart, UI and Backend activation,
  candidate failure and compatible recovery, bounded drain, schema blocking,
  occupied port/stale lock refusal, idempotency, SMB/checksum failures and
  backup failure. Canonical backup verification and restore into an empty
  destination are tested.
- Real Flask/browser: Admin check/select/confirm, UI-only update, Backend-only
  update, reconnect and persisted outcomes; selecting a prior compatible UI
  version preserves current accounts/uploads/key. Corrected final backups
  passed `scripts.backup_data.verify_backup`, with no leftover snapshot files.
- UI tested at 320/768/1024/1440px without page overflow. Escape closes the
  confirmation without submitting and restores focus. A fresh reconnected page
  shows actual versions and persisted result; OWNER control access is denied.
- Core HTML asset URLs include the active UI identity. HTML/assets use
  no-store; versioned shells ignore conditional/range requests so response
  bytes and metadata stay consistent.
- Independent correctness review found no remaining significant issues after
  fixing dynamic HTML range handling. Windows pipe current-user ACL and wrong
  key/idle-client rejection were tested; remote-client rejection is configured
  in the Windows pipe but was not tested from another machine.

All tests used synthetic data/local disposable release folders. No production
ZIP was published to SMB and no remote host database was accessed. Verify the
actual host Windows account can read the SMB release directory during adoption.
