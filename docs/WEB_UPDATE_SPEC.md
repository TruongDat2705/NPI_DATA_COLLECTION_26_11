# Spec: Admin web updates with a host supervisor

Current workspace extension: [paired web updates](WEB_PAIR_UPDATES.md) adds an
explicitly confirmed latest-compatible pair. The original single-package
specification below remains the historical baseline. The extension has not
been deployed to the operator host as an active 1.1.3 update. The 1.1.3 smoke
pair is published and verified in the SMB catalog; the operator activates it.

Status: Specification and [implementation plan](tasks/plan.md) approved by user.
Implementation verified locally with disposable Windows runtime and releases.
See [host/dev runbook and limits](SUPERVISED_UPDATES.md).
Not deployed to the production host or published as a production SMB release.

## Objective

Admin selects an explicit UI or Backend version from the approved SMB release
folder and confirms an update in the web interface. The host stages the package
locally, verifies it, backs up runtime state, restarts the app and reports the
actual running versions. Database/config/uploads/accounts/secret stay on local
host storage, independent of code releases.

Current default SMB source: `\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`.
Production URL: `http://10.240.31.112:9172/`.

## Approved capability map

| Module id | Responsibility | Depends on |
|---|---|---|
| host-supervisor | Own one app child process, restart after update/crash, bounded retry and host status | — |
| typed-release-updater | Validate UI/Backend packages, compatibility, stage, backup, activate and recover compatible code | host-supervisor |
| admin-update-console | Admin-only list/check/select/confirm/status UI and authenticated update requests | typed-release-updater |

Build order: host-supervisor → typed-release-updater → admin-update-console.
No separate unauthenticated network control endpoint. A protected local job/status
channel joins the Flask process to its supervisor; exact IPC design belongs in
the implementation plan.

## Package types and compatibility

| Type | Allowed changes | Forbidden automatic changes |
|---|---|---|
| UI | HTML/CSS/JS and reviewed static assets | Python, dependencies, database schema, runtime configuration |
| Backend | Reviewed Python application/logic | Dependencies, database schema, runtime configuration, static assets |

- JavaScript may implement business logic. UI releases still require API,
  role and interaction tests, not just visual inspection.
- Each package declares type/version, exact files/hashes, tested Python and
  dependency pins, source revision, notes and tests, schema compatibility ID,
  and compatible UI/Backend versions. Incompatible pairings fail before downtime.
- Maintain a persistent active tuple: UI version, Backend version and last
  successful previous tuple. Never label only one half as the whole app version.
- Existing combined ZIP releases are not silently treated as typed packages.
  Bootstrap/adoption must verify and record both baseline versions first.
- No arbitrary paths, commands, URLs, migrations or install scripts from the
  browser or package manifest. Use a strict allowlist of package types/files.
- Copy a bounded SMB snapshot, validate archive paths and hashes, and stage
  immutable local code. Reject duplicates, traversal, symlinks and runtime writes.
- Checksums detect corruption, not authenticity if a writer can replace both
  ZIP and checksum. Restrict publishing to trusted developers; document this
  trust boundary. Do not expose SMB write permissions through the web console.

## Update behavior

1. Admin opens Updates: show actual UI/Backend versions, supervisor availability,
   previous job status, and available packages by type. SMB errors are explicit;
   do not render an empty list as a successful check.
2. Admin selects a specific version and sees notes, compatibility and downtime.
   Confirmation is explicit; no automatic latest-version deployment.
3. Backend validates Admin authorization and CSRF protection, then submits a
   serialized job. Only one update can run; duplicate clicks are idempotent.
   Log actor, type/version, timestamps and outcome without credentials/secrets.
4. Stage and validate before stopping the running app. Refuse unsupported
   dependency/schema changes and incompatible package combinations.
5. Quiesce writes: reject new mutations with a clear maintenance response,
   allow in-flight work a bounded drain period, then stop the child. If writers
   cannot stop safely, abort before modifying live runtime state.
6. Back up consistent SQLite/config/storage and the existing secret separately;
   verify backups. Preserve the previous tuple and its executable environment.
7. Activate the new tuple and start the child on 9172. Verify actual version
   identity, HTTP readiness and database access with bounded timeouts.
8. On startup failure, activate the previous compatible tuple once. Do not
   restore a database automatically; do not retry forever or hide failed rollback.
9. Browser shows maintenance/reconnect state while Flask is unavailable. After
   reconnect, show persisted job outcome and actual versions, with actionable
   error details appropriate for Admin. Bust static cache using UI version.

## Supervisor lifecycle

- Host operator starts the supervisor once; its console stays open.
- Supervisor owns only its app child. Never kill by process name or port owner.
- Restart the child after crashes with backoff and bounded attempts; persistent
  failure stops retries and reports an error, rather than a restart loop.
- Ctrl+C performs an orderly stop. Crash/reboot stale locks require ownership
  validation, not automatic broad deletion.
- Closing supervisor, signing out or rebooting is not covered by automatic
  recovery. No service or Scheduled Task is requested in this scope.
- Preserve existing LAN bind restrictions and port 9172. Occupied port is an
  explicit error, never an instruction to stop an unrelated process.

## Stack, structure and style

Use existing Python 3.11, Flask, Flask-Login, Waitress, SQLite and plain
HTML/CSS/JS. Prefer standard library; no new dependencies required by this spec.
Provider code belongs in `scripts/` or a focused shared module in `src/`;
authenticated routes in `app/routes/`; Admin UI in `static/`; tests in `tests/`.
Deployment docs and approved design live in `docs/`.

Follow repository snake_case Python and existing frontend helpers. Separate
supervisor lifecycle from authenticated HTTP handlers. Example boundary:

```python
def validate_update_selection(package_type, version, active_versions):
    """Return a validated release selection or raise an explicit error."""
```

Reuse release validation and backup helpers where safe; do not execute existing
manual launcher subprocesses as a substitute for supervised lifecycle management.
The current launcher alone cannot restart itself after its process exits.

## Validation commands and acceptance criteria

Existing related checks (project root):

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_release_app tests.test_runtime_root tests.test_backup_data tests.test_role_access tests.test_server
node tests\test_frontend_accessibility.js
```

Implemented focused checks:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_host_control tests.test_host_supervisor tests.test_web_update_engine tests.test_update_maintenance tests.test_supervised_runtime tests.test_admin_updates tests.test_typed_releases
node tests\test_admin_updates.js
```

The host bootstrap launcher is `run_supervised_host.bat`; follow the
[one-time adoption instructions](SUPERVISED_UPDATES.md).

- Real disposable-process tests prove crash restart, bounded failure, clean stop,
  occupied port refusal, successful update and failed-candidate recovery.
- UI update changes only UI identity/content; Backend update changes only Backend.
  Active tuple survives restart. Broken compatibility is rejected.
- Across updates/rollback, keep existing users, records, uploads, config and secret.
  Do not use production data for tests or publish a test release as production.
- Test corrupt packages, hostile paths, SMB unavailable, duplicate requests,
  non-Admin access, missing CSRF, schema/dependency change refusal, and backup failure.
- Test in-flight write draining and visibility of job outcome after reconnect.
- Browser verification covers Admin selection/confirmation/status, keyboard
  accessibility and non-Admin denial. No new UI control may imply a fake success.

## Boundaries and approval gate

Always: validate authorization and input, protect the local control channel,
retain explicit errors/audit, test independently of production, update runbooks.

Ask first: dependencies, database migrations, exposing another network port,
service/task installation, production adoption or publishing a release.

Never: put SQLite WAL on SMB, overwrite runtime data from development, restore
old data automatically, execute browser-supplied commands or bypass IT policy.

No additional user decisions are outstanding for this initial scope.
Spec approval is required before the implementation plan; plan approval is
required before code changes.
