# Temporary handoff: publish v1.1.23 to SMB

Use these steps from the project root in PowerShell on a machine with access
to the release share.

```powershell
git pull origin main
.\.venv\Scripts\python.exe scripts\publish_release.py --version 1.1.23 --skip-tests --notes "Request workflow, history, operator notes, and file management updates."
```

The publish script checks the current SMB pair, refuses an existing version,
uploads the UI/Backend ZIPs, checksums and pair descriptor, then verifies the
copied files. This publishes the release but does not install it on the host.
Use Python 3.11. After a successful publish, copy the reported SHA-256 values
into the `1.1.23` section of `docs/VERSION_TRACKING.md`.

## Remove this handoff after publishing

Run this cleanup only after the publisher succeeds and the checksums are
recorded:

```powershell
Remove-Item docs\SMB_PUBLISH_HANDOFF_1_1_23.md
git add -- docs\VERSION_TRACKING.md
git add -u -- docs\SMB_PUBLISH_HANDOFF_1_1_23.md
git commit -m "docs: record v1.1.23 SMB publish and remove handoff"
git push origin main
```
