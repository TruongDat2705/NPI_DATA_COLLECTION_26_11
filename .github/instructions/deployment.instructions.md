---
description: "Use when deploying NPI Data Collection, releasing a new version, building a release ZIP, updating the server or UI, implementing an updater, or planning rollback. Vietnamese triggers: deploy app, dong goi ZIP, phat hanh version, cap nhat server, rollback."
applyTo: "deploy*.bat,run_smb_release.bat,run_supervised_host.bat,packaging/**,scripts/*deploy*,scripts/*release*,scripts/*update*,scripts/*rollback*,scripts/host_supervisor.py,src/host_control.py,src/web_update_engine.py,src/supervised_runtime.py,src/update_maintenance.py,src/release_packages.py,app/routes/updates.py"
---

# Deployment instructions

Before release or deployment work, read and follow:

1. [Deployment requirements](../../docs/DEPLOYMENT_REQUIREMENTS.md).
2. [Developer release runbook](../../docs/PROJECT_GUIDE.md#developer-handoff-and-release-procedure).

Read [SMB release tooling and limits](../../docs/SMB_RELEASES.md) for implemented
capabilities and the [supervised host runbook](../../docs/SUPERVISED_UPDATES.md).
Distinguish compatible code recovery from database restore: never automatically
restore an old database or claim automatic migrations/reboot persistence.
Keep documentation in
`docs/`; use [the documentation index](../../docs/README.md) for navigation.
