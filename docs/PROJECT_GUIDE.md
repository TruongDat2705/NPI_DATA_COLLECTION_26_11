# NPI Data Collection Request System

[Documentation index](README.md). All commands below run from the project
root, not from `docs/`.

## Project structure

- `app/` contains Flask application setup, models, shared extensions, and request guards. HTTP endpoints and their blueprints are grouped by domain under `app/routes/`.
- `src/` contains database access and the domain engines for requests, submissions, process templates, requirement libraries, audit activity, and account deletion.
- `static/js/` contains browser code grouped by page and workflow. `index-state.js` loads first; the remaining classic scripts load in order from `static/index.html` and share its page state.
- `static/css/` contains page-specific styles, the shared visual theme (`static/css/app-theme.css`), and shared refresh styles (`static/css/product-refresh.css`).
- `scripts/` contains administrative, maintenance, and host firewall helper utilities (`scripts/allow_lan_http_firewall.bat`).
- `config/`, `storage/`, and `data/` are application runtime directories for libraries, uploaded workbooks, and the SQLite database. Keep these paths in place when deploying or packaging the application.
- `packaging/` contains Windows client build files (`packaging/build_launcher.bat`, `packaging/NPI Data Collection.spec`, `packaging/launcher-requirements.txt`), while everyday launchers (`NPI Data Collection.exe`, `run_demo.bat`, `run_lan_http.bat`, `Open_NPI_App.bat`, `server.py`, `launcher.py`) remain at repo root.

## Server deployment

Human and AI-assisted releases and server updates must follow the [deployment requirements](DEPLOYMENT_REQUIREMENTS.md). These rules require versioned ZIP packages, preservation of runtime data, verified updates, and a rollback plan; they do not themselves implement a ZIP updater.

**Quick LAN deployment without administrator rights:** copy the project folder to the server and double-click `deploy_server.bat` (or run `deploy_server.bat <server-ip> <port>`; defaults are `10.240.31.112` and `9172`). The script uses an existing Python 3.10+ if available; otherwise it downloads a portable Python 3.11 into `python_portable/` (no installer, so it works where per-user MSI installs are blocked by policy), installs `requirements.txt` (from a local `wheels/` folder when present), keeps a persistent secret key in `data/secret_key.txt`, checks the IP and port, then starts the server over unencrypted private-LAN HTTP. Keep the window open while the app is in use. If other computers cannot connect, ask IT to allow inbound TCP on the chosen port.

### Current production environment

| Item | Current setup |
|---|---|
| URL | `http://10.240.31.112:9172/` |
| Server folder | `C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION` |
| Start command (PowerShell, from server folder) | `.\deploy_server.bat 10.240.31.112 9172` |
| Python | Existing Python or local `python_portable\python.exe`; copied virtual environments are not portable |
| Permissions | No administrator rights; blocked installation/execution or inbound network access requires IT approval |
| Lifecycle | Foreground process; closing the window or rebooting requires a manual restart |

The port remains `9172` unless explicitly changed. For readiness, open
`http://10.240.31.112:9172/login`; for network connectivity, run
`Test-NetConnection 10.240.31.112 -Port 9172` from a client. A successful TCP
connection alone does not verify database access or business workflows.
The initial deployment steps below are not an update procedure.

1. Install Python dependencies (Python 3.11+ recommended):
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
2. Prepare data and runtime directories (`config/`, `storage/`, `data/`):
   - **Fresh empty database:** run `.\.venv\Scripts\python.exe scripts\init_database.py` and then `.\.venv\Scripts\python.exe scripts\create_admin.py` to create the initial `ADMIN` account (or set `NPI_APP_ROOT` to an external runtime folder containing `config/`, `storage/`, and `data/`).
   - **Existing data:** keep or restore `config/`, `storage/`, and `data/npi_requests.db`.
3. Configure environment variables and start the Waitress WSGI server (`server.py`):
   - **Reverse-proxy HTTPS (recommended):** set a persistent `SECRET_KEY`, leave `HOST=127.0.0.1` and `PORT=9172` with `NPI_ALLOW_INSECURE_LAN_HTTP` unset (so session cookies remain `Secure`), and proxy TLS from IIS, Nginx, or Caddy to `http://127.0.0.1:9172`.
   - **Direct trusted private LAN HTTP:** run `run_lan_http.bat` (or set `SECRET_KEY`, `HOST=<private-lan-ip>`, `PORT=9172`, `NPI_ALLOW_INSECURE_LAN_HTTP=1`) and allow TCP `9172` in the private Windows Firewall profile. Never expose unencrypted HTTP outside a trusted private network.

### Developer handoff and release procedure

**App 1.1.32 onward (source, not confirmation of deployment).** Follow the
[App update runbook](SMB_RELEASES.md#app-update). The default publisher sends
one complete App ZIP plus SHA-256. Host tooling is a separate operator action.
Earlier paired instructions below are for legacy hosts only.

Read [PROJECT_CONTEXT.md](PROJECT_CONTEXT.md) for architecture and
[deployment requirements](DEPLOYMENT_REQUIREMENTS.md)
for the release contract. These instructions apply to human developers as
well as AI-assisted changes.

**Available now:** startup script, data backup/verification/restore utilities,
and [SMB release workflow](SMB_RELEASES.md): versioned code ZIP builder,
validated local staging and a foreground host launcher with release header.
Typed UI/Backend format-2 build/stage/host-compatibility checks plus
[supervised Admin updates](SUPERVISED_UPDATES.md) are available. Adopt a
reviewed baseline once on the host before using the web console.
The workspace also implements [latest-compatible paired web updates](WEB_PAIR_UPDATES.md);
the operator prepared the host at UI/Backend 1.1.2. The host health endpoint
reported UI/Backend 1.1.4 on 2026-12-02. The separate C# [Host Manager](HOST_MANAGER.md) manages that
supervisor and can start it when the current Windows user logs in; it is not a
Windows service. Host Manager 1.0.3 fixes a Prepare resource lookup; replace the
EXE only and never Prepare an already-updated 1.1.2 host again.
Supervisor web updates and Host Manager 1.0.4 are published to SMB; Manager,
controller and supervisor versions have not been independently confirmed on
the host. See [controller preparation and recovery](SUPERVISOR_WEB_RELEASE_114.md).
Host Manager 1.0.5 adds persistent activity logging; its EXE is built locally
only and has not been published or installed on the host.
The current default release share is
`\\Saigon\osv\Operations\public_folder\TRINH_CAO\SharedApps\NPI_DATA_COLLECTION\releases`;
existing hosts require updated stable supervisor tooling to use it.
**Not implemented:** automatic migrations, database restore, dependency upgrades,
automatic latest-version deployment or restart service. Use the SMB runbook for compatible
releases; the manual procedure below is an alternative, not the ZIP updater.
`NPI_App.zip` is a desktop CLIENT bundle, not a server update package.

1. Develop in a separate checkout. When several developers contribute, use
   individual Git branches and review changes before release. Do not edit
   production files as the development workflow.
2. Test relevant Python/JavaScript regressions and affected user flows. Use a
   disposable test database and separate `config/`, `storage/`, and secret key;
   never run a test instance against live production state. Prefer loopback
   test port `9173`. Check `NPI_APP_ROOT` and actual script behavior first:
   the current batch launcher manages its database and key relative to its
   own folder, so it is not an external-runtime-root updater.
3. For a requested release, choose an unused `MAJOR.MINOR.PATCH` version.
   The release builder produces `release\NPI-v<version>.zip` from an
   explicit code allowlist, with a manifest, release notes, file hashes,
   ZIP SHA-256, tested Python/dependency versions, migration requirements,
   and exact update/rollback commands. Exclude runtime state and secrets.
   Do not use a ZIP of the entire checkout.
4. Before a manual update, announce downtime, stage the candidate separately,
   retain the old code and dependency environment, then stop the production
   app with Ctrl+C and wait until it has exited. Back up and verify the runtime
   data using the commands below. Keep the backup outside the release package.
5. Copy only reviewed code changes; never overwrite `data/`, `storage/`,
   `config/`, `.venv/`, `python_portable/`, or the server secret. Changes to
   configuration defaults require a non-destructive merge. Schema changes
   require an explicitly tested migration; do not run fresh-database setup
   against an existing deployment.
6. If `requirements.txt` changes, reconcile the pinned dependencies explicitly
   using the active server Python, for example
   `.\python_portable\python.exe -m pip install -r requirements.txt`, or use
   `--no-index --find-links wheels` with matching offline wheels.
   The launcher only checks imports and may skip changed package versions.
   Prepare a recoverable dependency environment before making such changes.
7. Start the app on `9172`, verify `/login`, and smoke-test login, request
   creation, upload, and affected UI with designated test records. Refresh
   browsers with Ctrl+F5 after frontend changes. Record the deployed version,
   maintenance time, test results, and backup location.
8. If verification fails, stop the new instance. Restore the previous code and
   dependency environment only if compatible with the current schema. Never
   automatically restore an old database after new user writes; use the
   approved migration/recovery procedure and assess potential data loss.

#### Backup commands on the current portable deployment

Run from the server folder after stopping writers so the database snapshot
and uploaded files describe the same point in time:

```powershell
.\python_portable\python.exe scripts\backup_data.py backup
# Replace the example filename with the archive path printed above.
.\python_portable\python.exe scripts\backup_data.py verify ".\backups\npi-backup-<timestamp>.zip"
```

Use `.\.venv\Scripts\python.exe` instead if that is the active environment.
The utility uses SQLite's backup API and includes the database, `config/`,
and `storage/`; it does **not** back up `data\secret_key.txt`, other files
under `data/`, environment variables, code, or Python dependencies. Preserve
the secret and any other required settings separately in protected storage;
never put them in a release ZIP or Git. Keep a protected off-server backup.

For a recovery drill, restore to a new empty directory, not over live data:

```powershell
.\python_portable\python.exe scripts\backup_data.py restore ".\backups\npi-backup-<timestamp>.zip" --restore-to "C:\Users\zbrzyy\NPI\NPI_RECOVERY_TEST"
```

This restores data only, not a runnable release or its secret/dependencies.
Review the [backup policy](#submission-retention-and-backups) before recovery.

## Combined process requests

Owners create a Request from a product's process view. The wizard goes through
**Processes & data**, **Request details**, then **Review & create**. Each
process has its own data items, assigned Operators, priority, optional due
date, note and Excel requirement. Adding a template in the wizard selects it
and enables **Excel file required** for that process.

An Operator assigned to any process in a Request can view templates, preview
files and upload files for other processes in the same Request. **Assigned**
shows the process assignee. **Uploaded by** identifies the account that
uploaded each file.

Any Operator assigned to the Request can use **Submit Request** to send all
open processes for review. If a process requires Excel, the Request needs at
least one file. The confirmation identifies when some open processes will be
submitted without files. The Owner receives one notification and can approve
or reject the full Request. The review reminder starts 24 hours after submission.

## Functions
- Data Requirement is retained.
- Project Owner creates requests by selecting process data items.
- Operator uploads a free-form `.xlsx` or `.xlsm` workbook.
- Owner can optionally inspect the workbook in an Excel-like preview, copy a
  selected cell range to Minitab/JMP, or download the original. Approve/Reject
  actions are at the end of request details and do not require previewing first.
  A Combined Request uses one decision for all processes.
- Request details include an activity timeline, newest first. Project Owners and
  Administrators can reassign the Operator; the transfer is recorded and both
  Operators are notified.
- In-app notifications highlight request activity, review decisions, and
  Administrator changes. Users can mark notifications as read.
- Role dashboards show a short action queue, placing overdue items and nearer
  due dates first. Request History can be filtered by product, due-date range,
  and assigned Operator.
- Operator request details check whether a Process Template exists for that
  product/process and explain how to get one if it has not been uploaded.
- Administrators can inspect system Audit History from the User Management
  page.
- Administrators can download a process-level request report as CSV from the
  Dashboard. The report includes request status, Owner/Operator, due date,
  review details, and the latest submission version; optional `product` and
  `status` query parameters filter the report.
- Project Owners and Operators can use **Request Ticket** beside the Data
  Collection Request tab to contact Administrators and track replies. New
  account registrations and incoming tickets notify active Administrators.
- Read notifications are automatically removed after three days; unread
  notifications remain available.

## UI theme
- The application uses a shared enterprise palette: navy/blue for primary actions,
  neutral surfaces for work areas, and separate semantic colors for success and
  errors. Keyboard focus remains visibly outlined.
- The approach follows color guidance from
  [Atlassian Design System](https://atlassian.design/foundations/color) and
  [IBM Carbon](https://carbondesignsystem.com/building-blocks/foundations/color/overview/).

## Run
1. Install dependencies: `python -m pip install -r requirements.txt`
2. Double-click `run_demo.bat`, or run `.venv\Scripts\python.exe server.py`.
   The server uses Waitress with a default of 24 worker threads instead of
   Flask's development server, leaving headroom for 20 users. Set `NPI_SERVER_THREADS` to change the thread
   count when needed.
3. On the host computer, open `http://127.0.0.1:9172`.
4. On the host, open `http://127.0.0.1:9172` for local use. For direct LAN use without a reverse proxy, follow the HTTP setup below and run `run_lan_http.bat`.

## Account registration
- Users register with a display name, username, password, and requested role.
  New accounts remain pending until an Administrator approves them; sign-in is
  enabled after approval.
- To add another Administrator, an existing Administrator opens **User
  Management**, finds an active approved Owner or Operator, and selects
  **Promote to Admin**. The action requires confirmation and is recorded in
  Audit History; Administrator is not available through public registration.
- Users can open **My Profile** in the application to request changes to their
  display name or username, or request account deletion. Changes remain
  pending until an Administrator reviews them in **Account Change Requests**.
  Approved deletion anonymizes the account and disables sign-in; users can
  cancel a pending request.
- Users can change their password immediately in **My Profile** by confirming
  their current password and entering a new password of at least 10 characters.
  The change is recorded in Audit History and signs out other active sessions.
- Active sign-in sessions are managed internally to maintain authentication,
  but are not listed or managed from **My Profile**.
- Administrators can update their own display name and username
  immediately in **My Profile** without approval. These changes are recorded in
  Audit History; profile changes requested by other roles still require Admin
  review.
- Administrators can still delete another account directly from **All
  Accounts**. Admin-initiated deletion is recorded in Audit History.
- Red badges on work-queue tabs show pending registrations, account change
  requests, unresolved tickets, and requests in each workflow status.
- Workflow request badges count requests the signed-in user has not viewed in
  that tab. Opening a tab marks its current requests as read for that account;
  requests arriving afterward remain unread across later sign-ins until viewed.
- Each Administrator sees a red badge for new pending account-change requests
  until opening **Account Change Requests**. Requests that arrive afterward
  display a badge again.

## Account deletion
- A signed-in user can request deletion from **My Profile** after confirming
  their current password. The account stays active until another Administrator
  approves the request in **Account Change Requests**. Users can cancel a
  pending request.
- Approved deletion anonymizes account identifiers and personal profile fields,
  disables sign-in, removes any legacy verification tokens and notifications, and
  records the deletion in the audit log. Request and approval history is
  retained for operational traceability. This action cannot be undone.
- Administrators can still delete another account directly from **All
  Accounts**. The last active Administrator account cannot be deleted.

## Use this computer as a LAN host
- On the current production server, use the [startup and update runbook](#server-deployment).
  The firewall helper below requires administrator rights and covers only
  the Private profile and local subnet. Corporate Domain networks or clients
  on another subnet need an IT-approved rule for the actual client networks;
  the operator cannot open that rule with the no-admin deployment script.
- By default `server.py` binds only to `127.0.0.1:9172`. For direct LAN HTTP,
  run `run_lan_http.bat`, enter the host's private LAN IP (currently
  `10.240.31.112`), and leave the server window open. The server binds only to
  that private IP; it rejects wildcard and public-IP binds. Set up an inbound
  Windows Firewall rule for TCP `9172` on the Private profile, scoped to the
  local subnet, if connections are blocked: right-click
  `scripts/allow_lan_http_firewall.bat` and run it as administrator. Remove the rule
  afterward by running `netsh advfirewall firewall delete rule name="NPI Data Collection LAN HTTP"`
  from an elevated prompt.
- HTTP is unencrypted: passwords, session cookies, and downloaded/uploaded
  files can be intercepted by devices that can observe the network. Use this
  mode only on a trusted private LAN; never use public Wi-Fi or expose port
  `9172` to the Internet. This opt-in mode disables the session cookie's
  `Secure` flag only for the server process started by `run_lan_http.bat`.
  Authentication and role-based permissions are unchanged.
- In the client build, enter the host URL, for example
  `http://10.240.31.112:9172`. The build creates `NPI_App.zip` with the
  `onedir` client bundle (`NPI Data Collection.exe`, `_internal\`, and client
  `NPI_URL.txt`); share that ZIP with users and extract the full archive
  together. Client EXEs connect to the host and do not start a server. Rebuild
  the ZIP if the host's IP changes.
- For a one-click Windows launcher, share `Open_NPI_App.bat` with users on the
  same trusted network after setting its `NPI_URL` to the host's LAN URL. It
  opens the site in a Chrome app-style window when available, or in the default
  browser.
- Build the Windows client release by double-clicking `packaging/build_launcher.bat`.
  The build uses the existing Python/PyInstaller launcher and installs its
  dependencies from `packaging/launcher-requirements.txt`; it does not require Rust,
  Node.js, or C++ Build Tools. Enter the host's HTTP LAN URL when prompted.
  The build creates `NPI_App.zip` containing the `onedir` bundle
  (`NPI Data Collection.exe`, `_internal\`, and `NPI_URL.txt`); extract the
  full ZIP so `_internal\` stays beside the EXE and share it with users (this
  avoids per-launch temporary extraction). It also leaves a staged copy in
  `release\NPI_App\`. The client EXE connects to the host and does not
  start a server. The build leaves the project's root `NPI_URL.txt` unchanged.
  Client computers need network access to the host and Microsoft Edge WebView2
  Runtime. The launcher uses WebView2 downloads inside the EXE.
  The separate Tauri project under `src-tauri/` is experimental and is not
  used by the supported release build.
  To keep the NPI icon visible after closing the app, right-click its taskbar
  button while it is running and choose **Pin to taskbar**. After rebuilding,
  unpin any old taskbar shortcut and pin the new app again so Windows refreshes
  its cached icon.
- The desktop EXE enables WebView2 downloads. When an Owner or Operator
  selects **Download Excel Template**, the download/save flow opens from
  inside the EXE instead of requiring a separate browser.
- Keep the host computer and server running.
- The application uses a randomly generated session secret when `SECRET_KEY`
  is not set. Set a persistent, unique `SECRET_KEY` in the server environment
  if sessions must remain valid across restarts.
- Do not expose the HTTP backend to the public Internet. Direct LAN HTTP is
  unencrypted and should be used only on a trusted private network.

## Important
Administrators upload a separate compatible `.xlsx` Data Requirement library for
each Product Code from **Data Requirement Management**. Active product libraries
are stored under `config/products/`; previous versions are archived under
`config/product-archives/<ProductCode>/`. Sheet names and columns must remain
compatible. Requirement searches use the product-specific active workbook.
Before uploading product Data Requirement workbooks, upload `Product_Library.xlsx`
in the same Admin tab. It must contain `PackageLibrary` and `ProductLibrary`
sheets; the latter provides the recognized Product Code, Product Name, and Status
values used by the product selector and autocomplete.

## Process templates and analysis
- Administrators can upload an Excel template for a Product and Process from the **Process Templates** tab.
- A process template may contain separate sheets for its data-collection items. Operators can download the matching template from a request and upload the completed workbook through the existing submission workflow.
- Generated templates include a visible `_AnalysisConfig` sheet instead of an instructions sheet. Its `Axis` column accepts `X`, `Y`, or `IGNORE`; X columns use positive `Level` values to define a JMP-style hierarchy (for example `LOT_ID` level 1, `UNIT_ID` level 2, and `POINT_ID` level 3). Y columns are measurement fields used by Data Analysis, while `IGNORE` columns are excluded. The configuration sheet is read first during analysis, and legacy `_TemplateConfig` sheets remain supported for older workbooks. The generated layouts are based on the structure of `ONSZ ALR data collection form.xlsx` without copying its legacy formulas.
- The analysis engine reads these flags first, so a Wire Bond row can represent `LOT_ID`, `UNIT_ID`, `WIRE`, followed by all mapped measurement data codes without assuming a fixed number of wires or points.
- Workbook analysis ignores empty sheets and columns. Numeric Y-columns can be explored with Trend Chart, Histogram, Box Plot, Capability analysis, Pareto, and I-MR Control Chart. Grouped tools use configured X columns. Capability analysis requires valid specification limits and varying samples.
- Data Analysis can export the selected Y parameter and its observation rows as CSV, including X hierarchy, spec status/limits, summary and capability metrics when available, plus request/submission version and uploader metadata. The original workbook remains available separately.
- The Admin dashboard compares active Owner/Operator accounts and ticket statuses. Owner and Operator dashboards show request status distributions according to their visibility.

## Submission retention and backups
- Submission versions are retained; the application does not automatically prune older uploads. A replacement uploaded before submission, or after rejection, becomes the active version; each submission retains its version, filename, uploader, and timestamp for traceability.
- Combined-request views show files uploaded and processes pending Owner review, alongside each process's status and latest submission details. Parent progress is a summary; the per-process status is authoritative.
- When multiple people use the same account, workflow updates are serialized in SQLite and checked against the state each screen loaded. If another device changes the request first, the stale action is rejected with a conflict instead of overwriting it; refresh the request to continue. This applies when both devices connect to the same hosted application/database.
- SQLite is configured for WAL mode, which allows readers to proceed while a
  write is active; writes themselves still run one at a time. A competing write
  waits up to 30 seconds for the lock. The 24-thread server pool helps serve
  overlapping requests, but is not a guarantee that 20 heavy operations finish
  at once. Keep the database on the host's local disk, not a network share. If
  users routinely see slow requests or database-lock errors, measure the host
  under real use and consider a client/server database such as PostgreSQL.
- Back up the SQLite database and all files under `config/` and `storage/`
  together: `python scripts/backup_data.py backup`. The archive is written
  under `backups/` and verified with SQLite `integrity_check` and ZIP CRC checks.
- Verify an archive with `python scripts/backup_data.py verify <archive.zip>`.
  Restore to a new, empty directory with
  `python scripts/backup_data.py restore <archive.zip> --restore-to <new-directory>`;
  restore refuses to overwrite an existing database, `config/`, or `storage/`.
- Keep backup archives on a separate protected drive or backup service and define an organization-approved retention schedule. Do not rely on the application folder as the only backup copy.

## Regression tests
- In-app notifications include assignment/reassignment, rejection, and review events. Owners also receive a once-per-submission reminder when an item has remained in `PENDING_REVIEW` for more than 24 hours; reminders appear in the existing notification center, with no email delivery.
- Request and process details show role-specific next steps. For combined requests, each process status controls its own upload/review actions; the group status is a summary. Administrator status changes are explicitly labeled overrides and do not replace Owner review.
- Run focused workflow, reminder, role-access, combined-request progress, backup/restore, and CSV-export checks with:
  - `python -m unittest tests.test_launcher_startup tests.test_submission_workflow tests.test_request_concurrency tests.test_notification_reminders tests.test_role_access tests.test_request_group_progress tests.test_backup_data`
  - `node tests/test_analysis_export.js`
  - `node tests/test_qc_tools.js`
