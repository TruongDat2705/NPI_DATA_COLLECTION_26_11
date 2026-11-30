# Admin web updates: developer and host runbook

Status: Implemented and verified locally on Windows with disposable data.
Not installed on the production host or published as a production SMB release.
[Specification](WEB_UPDATE_SPEC.md) · [Plan and task progress](tasks/todo.md).

## What runs where

- SMB holds published UI/Backend ZIPs and adjacent checksums:
  `\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases`.
- The host keeps Python, supervisor, release cache, update state, backups,
  SQLite, configuration, uploads and secret on its local disk.
- One supervisor owns one Flask/Waitress child on `10.240.31.112:9172`.
  Admin uses the website, not the host desktop, for routine updates.
- Start the supervisor once on the host and keep its console open. This is
  not a service; closing the console/signing out/rebooting stops recovery.
- The existing unsupervised/manual launcher remains supported, but web
  updates require explicit baseline adoption and supervised startup.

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
.\run_supervised_host.bat adopt --ui-directory .\releases\ui\1.0.0 --backend-directory .\releases\backend\1.0.0 --runtime C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION --schema-id reviewed-baseline-1 --host 10.240.31.112 --port 9172 --share \\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases --confirm-reviewed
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
