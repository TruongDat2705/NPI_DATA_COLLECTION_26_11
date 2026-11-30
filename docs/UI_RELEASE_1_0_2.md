# Workspace UI 1.0.2 and Backend bridge 1.0.1

## Scope

This release integrates the approved [workspace demo](demos/workspace-demo.html)
into the real application. See [implementation notes](UI_AUDIT.md).

- UI `1.0.2`: compact sidebar/header, role-specific overview, clickable KPI,
  searchable/filterable/sortable request table, detail drawer, compact profile
  and real three-step request creation.
- Backend `1.0.1`: additive `approved_process_count` in the request list for
  grouped and standalone requests. No schema, dependency or configuration
  migration; accounts, uploads and secret key stay in the local runtime.
- These version slots follow the existing
  [exact compatibility bridge](SUPERVISED_UPDATES.md#how-to-continue-without-blocking-the-next-update).
  They are not an assertion that every future patch is interchangeable.

## Required update order

Current operator-reported pair: UI `1.0.1` / Backend `1.0.0`.
Publish both ZIPs and adjacent SHA-256 files to the release share:

`\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases`

1. Keep the existing host supervisor running. Do not extract the fresh-host
   ZIP again, recreate users, or delete the old runtime.
2. Allow users to finish uploads, announce maintenance, then sign in as Admin.
   Open **Updates**, click **Check update** and select **Backend 1.0.1**.
   Confirm once and wait for the persisted success/reconnect.
   Expected badge: **UI v1.0.1 · Backend v1.0.1**.
3. **Check update** again. Select **UI 1.0.2**, confirm once and wait.
   Reload with Ctrl+F5. Expected badge:
   **UI v1.0.2 · Backend v1.0.1**.
4. Verify existing accounts/data, Notifications, Requests/filter/drawer,
   My Profile and a designated Owner/Operator test workflow.
   Inspect the persisted job and host console if reconnect or versions fail.

Baseline Backend `1.0.0` does not permit UI `1.0.2`; skipping step 2 must be
rejected. Backend `1.0.1` permits UI `1.0.1` and `1.0.2`;
UI `1.0.2` permits Backend `1.0.1` only. Both updates drain, create a
consistent backup, restart and validate readiness. There is downtime.
Publication alone does not activate either package.

## Recovery and preservation

Retain all immutable old ZIPs. To intentionally recover the old pair, use
**Updates** to select **UI 1.0.1 first**, then **Backend 1.0.0**. The reverse
order is incompatible with UI `1.0.2`. Each candidate failure can recover the
previous compatible code pair through the existing supervisor.

Backups are under `<runtime>\.npi-supervisor\backups`; protect the adjacent
secret-key backup. Recovery never automatically restores an older database.
Do not restore old data after users have added new records.
Details: [supervised runbook](SUPERVISED_UPDATES.md).

## Source verification

- Full source regression: `node --test tests\*.js` **54 passed**;
  `python -m unittest discover -s tests` **180 passed**.
- Browser with disposable data: Owner three-step creation/back preservation,
  Operator completion without Excel, Owner approval with table count update
  and retained search; profile approval remains enforced.
- Owner/Operator/Admin navigation and drawer/Escape/focus; responsive widths
  320/768/1024/1440 without page overflow. Workbook upload/analysis covered by
  existing regression tests, not a full WCAG certification.
- A supervisor timing failure occurred in one full source run; the isolated
  test and subsequent full Python suite passed. See [audit notes](UI_AUDIT.md).

## Publication record: 2026-11-30

Prepared from local `b8ed42b` plus the uncommitted workspace implementation;
the manifest records both revision and working-tree changes. The pre-existing
dirty development database is excluded from the code allowlist, as are all
runtime data, configuration, uploads, keys and backups. No Git commit/push
or production activation is implied by this publication request.

Published without overwriting any existing ZIP, using unique temporary SMB
names, hash verification and checksum-last rename. Existing UI `1.0.1` was
verified unchanged before and after publication.

| Package | SHA-256 |
|---|---|
| `NPI-backend-v1.0.1.zip` | `638edcf5a809ec637ee200855c2c3aa6428dcb89e643c5d6951b71dc82f3c46e` |
| `NPI-ui-v1.0.2.zip` | `1c064217307b2b5ab2ad3bcf9b25c165135e44c9e1f789bb151b4d47287765bd` |
| `NPI-backend-v1.0.0.zip` (original rollback baseline) | `dee8a4a45de3c1b9c0288022395ef5ee2ebc11ba3f19f3cb6c8c3bce403864f6` |

The rollback Backend is extracted byte-for-byte from the delivered
`NPI-host-fresh-v1.0.0.zip`, whose recorded SHA-256 was checked before
extraction; it was not rebuilt from current source. Both new ZIPs have
adjacent `.zip.sha256` files. Original UI `1.0.1` remains on SMB.

### Exact package verification

- Ran the actual delivered offline Python **3.11.9** and original supervisor
  from an extracted fresh-host bundle, with synthetic SQLite/users/config
  and an isolated loopback port. No production runtime was used.
- Staged and checked the three real pairs: old UI/old Backend, old UI/new
  Backend bridge, and new UI/new Backend. Skipping Backend bridge is rejected.
- Each final package payload hash matches the previously browser-tested
  source, and archive contents contain no runtime data or secrets.
- Actual supervised Backend `1.0.1` → UI `1.0.2` updates succeeded.
  Login, existing workbook upload/submission/preview, Owner approval and exact
  approved counts worked. HTTP version headers and versioned HTML agreed.
- Intentional UI `1.0.1` → Backend `1.0.0` code recovery succeeded; the new
  approved record, uploaded workbook bytes, three users, database schema and
  secret key survived. **Four** automatic backup ZIPs passed the existing
  backup verification utility. The disposable supervisor shut down.
- After publication, the actual SMB catalog and staging worker re-read the
  packages/checksums. Backend `1.0.1` is compatible with the operator-reported
  current pair; UI `1.0.2` becomes compatible after the Backend bridge.
  UI-first rollback is available and reversing that order is rejected.
- Test harness initially used incorrect version-header names and backup
  directory; corrected to the actual existing contracts before the final
  successful run. No application/updater changes were needed.

These are local/disposable verification results and SMB publication, **not**
evidence that the real host has activated the new versions. The Admin still
performs the two explicit update actions above.
