# Implementation plan: Admin web updates

Status: Plan approved by user. Implementation verified locally; see
[runbook and verification evidence](../SUPERVISED_UPDATES.md).
Specification: [approved Web Update Spec](../WEB_UPDATE_SPEC.md).
Task tracker: [todo.md](todo.md). Plans live under `docs/tasks/`, rather than
root `tasks/`, because this project centralizes developer guidance in `docs/`.

## Outcome and limits

Developers publish typed packages and checksums to
`\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases`.
Admin uses the website to check, select a UI or Backend version and confirm.
A separately running supervisor performs the update and restarts Flask on
9172. No remote desktop or host command is needed for routine web updates.

One-time host adoption is still required. The supervisor console must remain
open; no service, reboot autostart, dependency upgrade or schema migration is
included. Never move SQLite WAL to SMB. Never deploy an arbitrary ZIP uploaded
through the website.

## Architecture decisions

### Stable supervisor outside replaceable releases

- `run_supervised_host.bat` starts `scripts/host_supervisor.py` using existing
  host Python. Supervisor/control code remains outside versioned app code.
- Reuse tested backup, validation and path helpers from `release_app.py`;
  do not call its blocking manual `run_release` as the supervisor.
- Supervisor owns one child and a host-instance lock. Spawn without a shell,
  retain the process object and terminate only that child.
- Crash retries: backoff 1, 2, 4 seconds, at most three restarts per 60 seconds.
  Exhaustion stops retries and records failure. Intentional update stops are
  not crashes. Reset budget only after 60 seconds of healthy operation.
- Readiness timeout 45 seconds; drain timeout 60 seconds. Do not force-kill
  unfinished writes to make an update succeed. Abort quiescing and restore
  availability if the drain deadline expires.

### Local authenticated control channel

- Use Windows named pipes via standard-library `multiprocessing.connection`
  with a fresh per-supervisor authentication key passed only to the app child.
  No additional LAN HTTP port and no token in browser responses.
- Send bounded UTF-8 JSON using `send_bytes`/`recv_bytes`, never pickle
  `send`/`recv`. Define strict operation/field allowlists, size limits,
  request deadlines and finite connections/workers.
- Verify same-host access, pipe permissions and auth rejection on Windows
  early. If these properties cannot be demonstrated, stop and revise the
  design rather than falling back to an unauthenticated file queue.
- Flask authorizes the Admin, enforces CSRF and supplies actor/idempotency
  metadata. The supervisor resolves package paths from its fixed allowlisted
  share; IPC cannot submit arbitrary executable paths or shell commands.
- Catalog/readiness work must not block the supervisor lifecycle loop.
  Publish explicit SMB timeout/unavailability and job errors.

### Typed immutable packages and deployment state

- Add a new typed manifest format while preserving existing manual format-1
  build/stage/run behavior. Do not reinterpret old combined ZIPs silently.
- Package names: `NPI-ui-v<version>.zip` and `NPI-backend-v<version>.zip`,
  with adjacent `.zip.sha256` files.
- UI allowlist: reviewed files under `static/`. Backend allowlist: `app/`,
  `src/`, `server.py`; requirements are compatibility metadata, not an
  instruction to install. Supervisor code is not updated through this feature.
- Declare exact compatible counterpart versions, Python major/minor,
  dependency pin fingerprint, schema compatibility ID, notes and test evidence.
  Initially use explicit supported-version lists, not a speculative version
  range engine. Same schema ID is a release assertion, not proof: require tests
  and reject undeclared automatic migrations.
- Keep immutable artifacts and composed deployment directories on local disk.
  Each composed directory contains one validated Backend and one validated UI.
  Copy files rather than use network links or mutable shared static folders.
- Store active/previous tuple and jobs in protected local supervisor state,
  outside the business DB. Use atomic replace, explicit state transitions,
  journal ownership and crash-recovery checks. Never clear another live lock.
- Staging is not activation. Commit active tuple only after matching readiness.
  On candidate failure recover previous compatible tuple once, retaining the
  candidate's failed job. Never restore an old DB automatically.

### Quiescing and readiness

- App factory gains an opt-in supervised runtime bridge; unsupervised startup
  retains current behavior and reports updates unavailable.
- Current app startup calls schema ensure helpers, and user loading calls
  `touch_session`. Validate supervised baseline schema before enabling updates;
  test that supported candidate startup leaves schema unchanged. Safe health
  paths must bypass session-touch writes. If a candidate unexpectedly changes
  schema, record a blocked recovery/manual intervention instead of claiming
  compatible automatic rollback.
- Admission gate tracks in-flight business requests, including GET handlers
  with side effects and streamed responses. Entering maintenance is atomic
  with admission. Decrement counters only after the response/stream completes,
  not prematurely in `after_request`.
- During maintenance admit only safe health/update-status traffic. Return
  explicit 503 with Retry-After for other requests; do not drop ongoing uploads.
  The confirmation response must finish before the supervisor stops the app.
- After drain, gracefully stop child, verify it has exited, then back up
  database/config/storage plus secret separately and verify backup.
- Readiness identifies both active versions and supervisor job, performs
  read-only DB access, and checks static asset identity. The control channel
  supplies operational status; unauthenticated HTTP health exposes no paths,
  secrets or Admin job details.
- Cache invalidation uses UI version in assets and response policy for HTML.
  Cover all shells, including admin/login/register, not only index.

### Admin API and compact interface

Proposed routes, all under `/api/admin/updates` and requiring active ADMIN:

| Route | Purpose |
|---|---|
| `GET /status` | Actual versions, supervisor availability, current/last job; obtain session CSRF token |
| `POST /check` | Explicit bounded SMB scan; return typed candidates with compatibility and reasons |
| `POST /apply` | Type, version, catalog identity, CSRF and idempotency key; return job ID / 202 |
| `GET /jobs/<job_id>` | Authenticated progress and terminal result after restart |

Catalog identity includes hashes; apply revalidates the snapshot so a replaced
SMB file cannot be installed based on stale confirmation. Separate lists for
UI and Backend; no auto-select or auto-install "latest".

Add one compact Updates section to Admin. Show current tuple, Check update,
version selection, notes/compatibility, confirmation, and one progress/status
area. No decorative dashboard or extensive help text. Poll with bounded
backoff during restart; reconnect never submits a second update. Session loss
prompts sign-in, then permits retrieval of persisted job status.

Reuse existing Admin tab/layout conventions and wire `admin.js` explicitly.
The existing `api` helper redirects on 401 and tolerates invalid JSON; update
polling needs a strict local adapter that distinguishes restart, invalid response
and authentication loss. Leave unrelated callers unchanged.

## Build order and checkpoints

1. Typed package validation → protected local state/control channel.
2. Baseline adoption and supervised app startup → real crash-restart proof.
3. Maintenance drain → transactional activation/backup/compatible recovery.
4. Admin API → compact UI → full integration and host runbook.

Details, exact dependencies and planned test names are in [todo.md](todo.md).
Do not mark a task complete from mocked success alone; lifecycle checks require
real disposable child processes and database writes.

Tasks 1 and 2 may run independently after agreeing the contracts. Tasks 4 and 5
can be tested independently but edit shared runtime code, so integrate serially.
All activation and API/UI tasks follow their stated dependencies; do not run
multiple release activation writers concurrently.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| Installing code from compromised SMB | Trusted publishers, bounded snapshots, checksums and strict allowlists; checksum is not a signature. Document residual publisher trust. |
| Authenticated Admin update request forged | Session CSRF token plus authorization on every API; control auth key never leaves server-side processes. |
| User upload interrupted | Atomic admission gate and real streamed/in-flight tests; abort update on drain timeout. |
| New app mutates schema during import | Explicit schema compatibility contract, schema regression tests and backup before import; migrations excluded; no blind data restore. |
| Mixed UI/Backend incompatible | Exact counterpart compatibility, immutable composed deployments, readiness verifies tuple. |
| Supervisor dies mid-update | Durable journal, startup reconciliation, manual recovery on ambiguous state; no guess/default that creates a blank DB. |
| Crash restart loops | Bounded retry budget and persisted failure; console closes means no guarantee of recovery. |
| SMB scan hangs | Bounded I/O workers/deadlines, leave healthy app running, no success-shaped empty result. |
| Backup contains secrets | Protected local ACLs, off-host backup policy; no secrets in manifest, browser or Git. |
| Unrelated uncommitted work | Preserve current UI demo and runtime DB; stage/commit only requested implementation when explicitly asked. |

## Verification and delivery

Planned focused command once tests exist:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_typed_releases tests.test_host_control tests.test_host_supervisor tests.test_update_maintenance tests.test_web_update_engine tests.test_admin_updates
node tests\test_admin_updates.js
```

Existing regression command:

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_release_app tests.test_runtime_root tests.test_backup_data tests.test_role_access tests.test_server tests.test_submission_workflow tests.test_ticket_attachments tests.test_process_documents
node tests\test_frontend_accessibility.js
```

Final verification uses an isolated runtime with sample users/uploads and two UI
and Backend versions. Test actual sequence: Admin check/select/apply → quiesce →
backup → restart → reconnect → correct tuple. Repeat with corrupt ZIP, invalid
compatibility, stale catalog, unavailable SMB, unauthorized/CSRF requests,
duplicate submission, occupied port, backup error and failing candidate.
Compare records/uploads/config/secret before and after; test recovery of previous
code with current data. Browser-check keyboard behavior and 320/768/1024/1440px.

No production deployment or SMB publishing of real artifacts without separate
approval. Deliver one-time host setup commands, developer package commands,
Admin steps, downtime/recovery limitations and verified local results in docs.

## Open questions

No user-scope questions remain. Windows pipe ACL/auth, request streaming drain
and Ctrl+C behavior are implementation proof gates, not assumed guarantees.
Approval received before implementation. Follow the checkpoints and record
verified progress in the task tracker.
