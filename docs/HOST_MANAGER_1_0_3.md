# Host Manager 1.0.3: checksum resource fix

This is a small replacement for Host Manager 1.0.2. It fixes the **Prepare
host** lookup so the embedded checksum resource name matches the WPF package.
It uses the same verified 1.1.1-to-1.1.2 baseline; it does not change host or
application versions.

The prepared host is already UI/Backend 1.1.2. The 1.1.3 paired smoke release
is separately published for Admin → Updates; it has no business behavior
change from 1.1.2.

1. Schedule brief downtime. In Host Manager 1.0.2, click **Stop host** and wait
   until status is Stopped. Then choose **Exit Host Manager** from the tray and
   confirm; the manager is already stopped, so this does not stop it again.
2. Verify the new EXE checksum against the adjacent sidecar. Replace the old
   manager EXE in `%LOCALAPPDATA%\NPI Host Manager` with version 1.0.3.
3. Open the new EXE. The saved host folder is retained. Click **Start host**;
   do **not** click Prepare again. Confirm the host is Online, then use
   **Check updates** to test UI/Backend 1.1.3.

If the old EXE is not installed under `%LOCALAPPDATA%\NPI Host Manager`, use
the EXE from the package directly; it reads the saved host-folder setting.

The host remains UI 1.1.2 / Backend 1.1.2. To test web updates, open Admin →
Updates, check for the published 1.1.3 pair, review both versions, then confirm.