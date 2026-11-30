# Tasks: Admin web updates

Status: Implementation complete and verified locally on Windows. Production
adoption/publishing was not performed. [Runbook and evidence](../SUPERVISED_UPDATES.md).
Read [plan](plan.md) and [approved spec](../WEB_UPDATE_SPEC.md) first.
Commands run at project root; new test modules are planned, not available yet.

## 1. Validating typed release packages

- [x] Deliver UI/Backend manifest schemas, allowlists, immutable builder/stager
  and exact compatibility checks; preserve manual format-1 behavior.
- Acceptance: invalid files/paths/hashes/types and incompatible tuple,
  Python/dependency/schema are rejected; artifact identity survives staging.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_typed_releases tests.test_release_app`
- Depends on: none.
- Files: `src/release_packages.py`, `scripts/release_app.py`,
  `tests/test_typed_releases.py`, `tests/test_release_app.py`. Scope: M.
- Delivered CLI: `build-typed`, `stage-typed`, `check-typed-pair`.
  Verified real CLI against disposable output/cache, hostile archives and
  Windows junctions. Reverse-compatibility mutation was detected by tests and
  restored. This task does not activate a release or enable web updates.
- Validation: 29 tests passed with
  `.\.venv\Scripts\python.exe -m unittest tests.test_typed_releases tests.test_release_app tests.test_runtime_root tests.test_backup_data`.

## 2. Establishing protected host control

- [x] Implement authenticated Windows named pipe with bounded JSON, durable
  local job/tuple state and single-instance ownership.
- Acceptance: wrong auth, malformed/oversized messages and unexpected
  operations fail; concurrent jobs serialize; state survives process restart.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_host_control`
  plus real Windows pipe/ACL rejection proof.
- Depends on: none; may develop against the plan's fixed contract.
- Files: `src/host_control.py`, `tests/test_host_control.py`. Scope: S.

## Checkpoint A: Safe release/control boundaries

- [x] Package rejection tests and Windows control authentication pass.
- [x] No network control port, browser secret or arbitrary command execution.

## 3. Adopting a supervised baseline

- [x] Add one-time operator baseline adoption, stable launcher, composition
  and app bridge for actual tuple identity/readiness.
- Acceptance: adopt verified UI+Backend baseline without moving live data;
  one child uses external runtime; unsupervised app behavior remains unchanged.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_host_supervisor tests.test_runtime_root`
- Depends on: 1, 2.
- Files: `scripts/host_supervisor.py`, `run_supervised_host.bat`,
  `src/supervised_runtime.py`, `app/__init__.py`,
  `tests/test_host_supervisor.py`. Scope: M.

## 4. Recovering from app crashes

- [x] Extend supervisor lifecycle with bounded crash retries, child readiness,
  intentional-stop distinction and graceful console shutdown.
- Acceptance: real child crash restarts at most three times per 60 seconds;
  exhausted retries persist error; no unrelated PID is terminated.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_host_supervisor tests.test_server`
- Depends on: 3.
- Files: `scripts/host_supervisor.py`, `src/supervised_runtime.py`,
  `tests/test_host_supervisor.py`. Scope: M.

## Checkpoint B: Host lifecycle proven

- [x] Real process startup/crash/retry/stop tests pass, port conflicts refuse.
- [x] Operator can start baseline and verify correct UI/Backend identities.

## 5. Draining requests before maintenance

- [x] Add supervised admission gate and in-flight accounting through response
  completion, including streaming and upload.
- Acceptance: request admission and quiesce are atomic; maintenance rejects
  new business traffic; timeout aborts update without killing unfinished writes.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_update_maintenance tests.test_submission_workflow`
- Depends on: 3.
- Files: `src/update_maintenance.py`, `src/supervised_runtime.py`,
  `app/__init__.py`, `tests/test_update_maintenance.py`. Scope: M.

## 6a. Staging a selected release

- [x] Catalog from fixed SMB path, snapshot/revalidate selection and compose
  immutable local UI/Backend deployments without stopping the app.
- Acceptance: stale catalogs, SMB failures and incompatible selections return
  explicit errors; staging never changes the active tuple or runtime data.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_web_update_engine tests.test_typed_releases`
- Depends on: 1, 2, 3.
- Files: `src/web_update_engine.py`, `src/release_packages.py`,
  `tests/test_web_update_engine.py`. Scope: M.

## 6b. Activating a staged release safely

- [x] Execute journaled drain/backup/activation/readiness/recovery for a staged
  compatible tuple.
- Acceptance: one serialized update changes only chosen component; verified
  backup precedes candidate start; failure recovers compatible previous code once
  and preserves current business data/secret.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_web_update_engine tests.test_backup_data`
  with real candidate and previous app processes.
- Depends on: 4, 5, 6a.
- Files: `src/web_update_engine.py`, `scripts/host_supervisor.py`,
  `src/release_packages.py`, `tests/test_web_update_engine.py`,
  `tests/test_host_supervisor.py`. Scope: M.

## Checkpoint C: Update/recovery proven without web UI

- [x] Successful UI and Backend updates, backup failure and failed startup tested.
- [x] Active tuple and job survive restart; ambiguous journal never auto-restores DB.

## 7. Exposing authorized Admin operations

- [x] Implement status/check/apply/job routes and control client with session
  CSRF, strict selections, idempotency and actor audit.
- Acceptance: active ADMIN only; no CSRF/arbitrary paths/stale catalog accepted;
  job ID persists and unavailable supervisor/SMB returns explicit errors.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_admin_updates tests.test_role_access`
- Depends on: 6b.
- Files: `app/routes/updates.py`, `app/__init__.py`,
  `src/host_control.py`, `tests/test_admin_updates.py`. Scope: M.

## 8. Adding a compact Updates console

- [x] Add Admin Updates section with current tuple, explicit Check update,
  per-type version selection, notes, confirmation and reconnect/job status.
- Acceptance: no implicit latest install; duplicate clicks do not resubmit;
  errors, sign-in loss and rollback outcome remain visible and keyboard usable.
- Verify: `node tests\test_admin_updates.js` plus real-browser E2E with isolated
  Admin/Owner/Operator sessions and 320/768/1024/1440px.
- Depends on: 7.
- Files: `static/admin.html`, `static/js/admin.js`, `static/js/admin-updates.js`,
  `static/css/admin-updates.css`, `tests/test_admin_updates.js`. Scope: M.

## 9. Versioning browser asset delivery

- [x] Ensure all UI shells/assets identify active UI version and avoid stale
  HTML/script mixes after an update.
- Acceptance: UI-only change visibly loads new content without stale cached JS;
  old-compatible Backend remains intact; ordinary unsupervised serving still works.
- Verify: `.\.venv\Scripts\python.exe -m unittest tests.test_admin_updates tests.test_server`
  and browser reload/cache/network checks after two UI releases.
- Depends on: 3, 8.
- Files: `src/supervised_runtime.py`, `app/__init__.py`,
  `tests/test_admin_updates.py`, `tests/test_host_supervisor.py`. Scope: M.

## Checkpoint D: Complete Admin flow

- [x] Web check/select/confirm updates both types separately, reconnects and reports
  actual tuple; read/write drain and preserved user data proven end-to-end.
- [x] Non-Admin/CSRF protection, compatibility failures and browser cache verified.

## 10. Documenting host adoption and release handoff

- [x] Sync spec status, SMB guide and index with tested implementation; include
  baseline adoption, typed build/publish commands and crash/manual recovery.
- Acceptance: dev publishes approved packages; Admin works only on web after
  one-time setup; no unverified autostart/migration/security guarantee.
- Verify: run focused new tests and listed existing regressions from the plan,
  inspect local doc links, and execute runbook on a disposable host runtime.
- Depends on: 4, 6b, 7, 8, 9.
- Files: `docs/SMB_RELEASES.md`, `docs/WEB_UPDATE_SPEC.md`,
  `docs/README.md`, `docs/PROJECT_CONTEXT.md`. Scope: M.

## Final gate

- [x] Reviewed implementation and tests; no production data used in tests.
- [x] Supervisor processes/test folders cleaned; real host untouched without approval.
- [x] Document test results, remaining limits and one-time setup for the user.
- [x] Commit/push/publish only when requested.

Final verification: full Python suite 165 tests passed; full JavaScript suite
40 tests passed. Independent correctness review plus real Flask/browser
updates/reconnect/compatible code rollback completed. Canonical backup ZIPs
were verified with existing helper; account/upload/key retention was checked.
UI URLs carry active version; dynamic shell range/conditional behavior tested.
