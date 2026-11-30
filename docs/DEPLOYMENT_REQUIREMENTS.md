# NPI server release and deployment rules

[Documentation index](README.md). These requirements apply to developers
and AI assistants. Paths and commands refer to the project root.

## Target and scope

- Target is the Windows LAN server at `http://10.240.31.112:9172`, currently under `C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION`.
- Keep production port `9172` unless the user explicitly requests a change. Fail clearly if occupied; never silently select another port.
- The operator has no administrator rights. Do not require elevation or bypass corporate installation, execution, or firewall policies; request IT approval when blocked.
- Read [server deployment documentation](PROJECT_GUIDE.md#server-deployment) and the actual scripts before acting. `deploy_server.bat` currently prepares Python and starts the app; it is NOT a ZIP updater, rollback tool, Windows service, or automatic restart mechanism.
- Follow the shared [developer release runbook](PROJECT_GUIDE.md#developer-handoff-and-release-procedure); keep it and [project context](PROJECT_CONTEXT.md) consistent when deployment behavior changes.
- These instructions describe release requirements, not implemented capabilities. Implement and verify missing tooling before claiming a one-click ZIP update works.
- The manual [SMB workflow](SMB_RELEASES.md) builds/stages code and starts an operator-reviewed compatible release with local runtime data. The [supervised workflow](SUPERVISED_UPDATES.md) adds Admin activation and compatible code recovery, not automatic migrations, dependency upgrades or database restore.

## Version and release package

- Create releases only when requested, not after every edit. Reuse existing version conventions; otherwise establish one authoritative version source using `MAJOR.MINOR.PATCH`.
- Use PATCH for backward-compatible fixes, MINOR for backward-compatible features, and MAJOR for breaking changes. Never overwrite an already released version.
- Produce `release\NPI-v<version>.zip` with release notes, a manifest, and exact update instructions. Record version, source revision and any uncommitted changes included, tested Python version, dependency requirements, migration requirements, and packaged file hashes. Provide the ZIP SHA-256 alongside the package.
- Typed format-2 preparation additionally produces `release\NPI-ui-v<version>.zip`
  or `release\NPI-backend-v<version>.zip` with separate exact counterpart
  compatibility. Follow [typed package instructions](SMB_RELEASES.md#package-uibackend-riêng-và-update-qua-admin-web)
  and [supervised host adoption](SUPERVISED_UPDATES.md). Build/stage/check and
  supervised Admin activation are implemented; installation on the real host
  remains an operator action. Do not use the manual format-1 launcher for typed ZIPs.
- Build from an explicit code-file allowlist after inspecting runtime imports and assets. Never recursively ZIP the entire workspace or assume Git-tracked files are safe to ship.
- Exclude live `data\`, `storage\`, `config\`, databases and WAL/SHM files, secrets, credentials, logs, backups, `.git`, caches, `.venv`, and `python_portable`.
- Any required new configuration defaults must be packaged separately and applied non-destructively. Include offline dependencies only when needed, matching the server's Python version, architecture, and pinned requirements.

## Preserve production state

- Preserve all server data, uploaded files, accounts, runtime configuration, and the existing `SECRET_KEY`. Never replace them with development copies or generate new credentials during an update.
- Resolve actual runtime paths, including `NPI_APP_ROOT`, before backup or update. Keep mutable state outside versioned code when implementing release-directory switching.
- If an existing deployment's database is missing or inaccessible, stop with an explicit error; do not initialize a blank database and report update success.
- Never copy a running SQLite database as an ordinary file backup. Use SQLite's backup API, or stop all writers and use a verified consistent backup procedure.
- Reuse `scripts/backup_data.py` for database/config/storage backup and verification. It does not include the secret key, other data files, environment settings, code, or dependencies; preserve those separately in protected storage.
- A schema change needs a versioned migration, tested on a disposable database, plus an explicit compatibility and rollback plan.
- Never automatically restore an old database after users have written new data. Require operator approval for any potentially data-losing recovery.

## Update workflow

1. Inspect and validate the ZIP before changing the live app: manifest, version, hashes, allowed paths, and compatibility. Reject path traversal, absolute paths, and writes into preserved runtime directories.
2. Stage the candidate code and dependencies separately. Reconcile pinned dependency versions even if imports succeed; the current launcher's import-only check is not sufficient for dependency updates.
3. Test in an isolated environment with separate database, storage, configuration, and secret key. A test port such as `9173` must never point at production state; obtain approval before exposing it on LAN.
4. Announce a maintenance window. Serialize updates with a lock; stop only the identified NPI process and wait for termination. Never kill processes by name or merely because they own a port.
5. Back up consistent runtime state and retain the previous code, dependency environment, version, and configuration needed for recovery. Verify backup integrity before switching.
6. Apply required migrations and activate the new code. Start exactly one production instance on `9172`; do not promise zero downtime with the current single-server setup.
7. Verify the running version, an HTTP readiness check, database access, and critical flows: login, request creation, upload, and affected UI. An open port alone is not proof of a successful deployment.
8. On failure, report the failed step and logs. Roll back code and dependencies only when schema-compatible; otherwise stop for the documented recovery procedure. Never hide errors behind a success message.

## Verification and handoff

- Use existing relevant tests and verify the actual ZIP updater on a disposable deployment: successful update, unchanged runtime state and secret, dependency change, corrupt ZIP, occupied port, failed startup, and compatible rollback.
- Validate archive contents and hashes before handing over the package. Do not label an untested script or migration production-ready.
- Give concise Vietnamese instructions: version, ZIP path and checksum, prerequisites, exact server command, expected downtime, checks, backup location, and rollback steps.
- Clearly distinguish local verification from verification on the real server. Do not claim remote deployment, monitoring, or reboot persistence without evidence.
- Document related deployment changes in `docs/PROJECT_GUIDE.md`. Register the requested release ZIP as a deliverable; do not commit or push without a user request.
