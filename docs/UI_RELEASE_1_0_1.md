# UI 1.0.1: version badge and update test

## Delivery status: 2026-11-30

Published to SMB and read back through the actual catalog as compatible with
the delivered baseline. SHA-256:
`8034801818a364ffcbb9b47c7b87e12b8b4abe0b9979506a6053815fddc8d61d`.
Source commit: `7a4b395`. On 2026-11-30 the user confirmed the update test
worked. This is operator-reported acceptance, not an independent production
inspection by the agent. Do not overwrite this ZIP or checksum.
Next developer: read [handoff notes](SUPERVISED_UPDATES.md#developer-handoff-2026-11-30).

## Added

- A compact version badge under the title on Login, Register, Application and
  Admin pages: `UI v1.0.1 · Backend v1.0.0` on the expected host pair.
- Loaded UI identity comes from the supervisor-versioned script URL; Backend
  identity comes from a bounded, no-cache HEAD request to `/login`.
- If the host UI changes after this page loaded, the badge keeps the loaded
  version and tells the user to reload. Network/invalid-header errors display
  explicit unavailability; ordinary development is labeled unversioned.

## Compatibility and scope

This is a **UI-only update**, not a fresh install or Backend deployment.
Python/dependencies/schema, accounts, uploads and configuration are unchanged.
Schema ID: `npi-fresh-baseline-1`. Compatible Backend versions: `1.0.0`,
`1.0.1`. The full fresh-host `1.0.0` baseline already permits UI `1.0.1`.
Only the actual `1.0.0` Backend pairing is exercised in this release test;
any future Backend `1.0.1` still requires separate review and functional tests.

Artifact: `NPI-ui-v1.0.1.zip` and adjacent `.zip.sha256`, published without
overwriting any existing version to:
`\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION\releases`.

## Host Admin test

1. Keep the supervisor from the [fresh host setup](FRESH_HOST_INSTALL.md) running.
   Do not delete/extract source again or recreate the database.
2. Log in as Admin, open **Updates**, click **Check update**.
3. Select **UI 1.0.1**, review notes, confirm once. Allow users to finish uploads
   first; the host drains, backs up and restarts during a maintenance window.
4. After reconnect, reload the page. The title badge should show
   **UI v1.0.1 · Backend v1.0.0**. The Updates current-version display should agree.
5. Login, Register and the main app should show the same version identities.

If the badge reports unavailability, do not assume the update succeeded:
check the persisted job outcome and host console.
If Check update fails, check the host Windows account's SMB read access.
Recovery limits and backup locations: [supervised runbook](SUPERVISED_UPDATES.md).

## Verification

- All Node frontend tests: **46 passed**, including version rendering, stale
  loaded UI, unsupervised host, malformed headers and network/HTTP failures.
- Focused Python runtime/typed/maintenance/Admin update tests: **31 passed**.
- Real delivered full-host baseline updated from UI `1.0.0` to `1.0.1`;
  Backend stayed `1.0.0`, accounts/uploads/key survived and the automatic
  backup passed the existing verification utility.
- Browser confirmed the version badge on all four pages at widths
  320/768/1024/1440 with no page overflow. Login and Admin screenshots checked.
- Mutation of the loaded/host version comparison failed two regression tests;
  the correct comparison was restored.
- Disposable host stopped gracefully, released its lock and left no listener.
  Production activation is left to the host Admin; publication alone does
  not update the live app.
