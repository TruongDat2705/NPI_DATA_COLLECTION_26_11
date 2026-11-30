# Workspace layout hotfix: UI 1.0.3 / Backend 1.0.2

Fixes the live UI 1.0.2 dashboard header border/padding cascade, action
alignment and excess attention-queue spacing. JavaScript/API workflows are
unchanged. Backend 1.0.2 has the same application payload as Backend 1.0.1;
only its reviewed UI compatibility changes. Schema/dependencies are unchanged.

## Why a manual pair upgrade

Existing immutable UI 1.0.2 allows only Backend 1.0.1; Backend 1.0.1 allows
only UI 1.0.1/1.0.2. Neither can accept the next counterpart on its own.
This exact mutual compatibility dead end was a release-design limitation.
Do not overwrite the published old ZIPs, edit cached manifests or bypass
validation. The new reviewed pair is UI 1.0.3 / Backend 1.0.2.
Future independent updates still require explicitly compatible manifests;
atomic paired web updates are not implemented by this package.

## Installation on the existing host

1. Copy `NPI-workspace-pair-v1.0.3.zip` from SMB `host-tools` to a local folder
   on the host and extract. This is not a fresh installation.
2. Ensure no update is running. Stop the existing host with Ctrl+C and wait
   for normal shutdown. Do not delete source/runtime or reset accounts.
3. Run `upgrade_workspace_pair.bat` normally, without Windows Admin rights.
   Enter the host folder containing `python_portable`, `start_host.bat` and
   `runtime`, e.g. `C:\Users\zbrzyy\NPI\NPI_DATA_COLLECTION`.
4. The installer requires current UI 1.0.2 / Backend 1.0.1, checks the lock,
   port, schema, original deployment, package hashes and mutual compatibility,
   stages locally and composes the new pair. It refuses blocked/unfinished jobs.
5. Before switching, it backs up runtime/database/uploads/config and the
   secret separately under `<runtime>\.npi-supervisor\backups`, and saves a
   private state snapshot. Keep all of these private.
6. After **Pair upgrade prepared successfully**, run the existing
   `start_host.bat`. Do not type `NEW`. Ctrl+F5 on the web and check badge
   **UI v1.0.3 · Backend v1.0.2**, login, dashboard and existing records.

The upgrade does not alter stable SMB tooling. Install its separate timeout
patch if needed; see [SMB host fix](HOST_SMB_FIX.md).
If a stale lock is reported, inspect the PID and port before archiving it;
never delete locks automatically or kill processes by name.

## Code rollback

Stop the host normally and run `rollback_workspace_pair.bat` with the same
host folder. The script verifies the recorded old deployment, creates another
runtime backup, and restores the original **code pair** while retaining current
database and job history. Restart the existing host and verify UI 1.0.2 /
Backend 1.0.1. No old database or saved journal is restored automatically.
Retain the offline package and old releases until acceptance.

If installation/rollback reports an error, do not reinstall or manually edit
state. Inspect the printed error and private state snapshots. A successful
script prepares persistent state; readiness is verified when the supervisor
starts, not by pretending the script has already activated the web host.

## Verification

- 55 JavaScript tests passed; layout regression failed before correction.
- Browser: real dashboard renderer/full CSS order for Owner/Operator/Admin at
  320/768/1024/1440/1920, no overflow, no legacy header border and correct
  action alignment. Screenshot verified.
- Offline pair package is separately verified on a disposable portable host
  before SMB publication. Publication does not activate production.

## Publication and artifact verification: 2026-11-30

Published without replacing old ZIPs; unique temporary names were hash-checked
and renamed, with adjacent checksum files last.

| Artifact | SHA-256 |
|---|---|
| `host-tools/NPI-workspace-pair-v1.0.3.zip` | `d2f94e80b4f9d5d0b7c44379c3beca23f266a75bb7966f4fab79da067712bf7f` |
| `releases/NPI-ui-v1.0.3.zip` | `a0fdadd68a9c3c9778d06e46f03ca21f985a462317460935281ae8b051346e49` |
| `releases/NPI-backend-v1.0.2.zip` | `44541b7cec5981b0d619a48f619bf166ec0ce169ee3958c1a0aeab09dc0962f3` |

All paths above are relative to
`\\10.240.32.42\osv\NPI\SharedData\NPI_DATA_COLLECTION`.
The offline ZIP contains both typed packages, their checksums, the installer,
upgrade/rollback batches and these installation steps.
Use the **offline ZIP**, not individual web selection from the old pair.

Full Python regression suite: **190 passed**. The exact offline ZIP was
extracted and run with the delivered portable Python **3.11.9** on synthetic
data. Real supervisor startup/readiness and HTTP version headers confirmed
the new pair, then the old pair after code rollback. Synthetic database rows
added after upgrade, upload bytes and secret survived. Both runtime backups
were verified. All temporary supervisors stopped and temporary hosts removed.
Published SMB bytes were re-staged and checked for exact mutual compatibility
and catalog validity. Backend application payload hashes match Backend 1.0.1.

Source UI fix was committed as `3f4df9a`; package metadata records that revision
plus the uncommitted manual-upgrade documentation/tooling at build time.
This release does not claim the production host has installed or activated it.
