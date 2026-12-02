# Supervisor updates from Admin web

Status: Manager 1.0.4, controller 1.0.0, UI/Backend 1.1.4 and supervisor 1.0.1
have been tested on a disposable portable host and published to SMB. The host
health endpoint reports UI/Backend 1.1.4; Manager, controller and supervisor
versions have not been independently verified. See the [1.1.4 host runbook](SUPERVISOR_WEB_RELEASE_114.md).

## Scope and trust

- Admin selects a supervisor ZIP from the configured SMB release folder.
  The host checks its manifest, hashes and exact UI/Backend, schema, Python,
  dependency and controller-protocol compatibility, then stages it locally.
- The controller keeps its owned supervisor process, drains the app, retains
  a tooling backup, restarts and checks readiness. A failed candidate is
  rolled back when safe. The database is never automatically restored.
- Only `scripts/host_supervisor.py` is replaceable by this workflow. The
  controller and its shared stable tooling cannot update themselves.
- Admin access is intentionally private-LAN HTTP at the operator's request.
  HTTP does not protect passwords, sessions or requests from network
  interception or modification. The app does not verify the Admin's computer.
- Restrict SMB write permission to trusted publishers. SHA-256 detects
  corruption, not an attacker who can change both the ZIP and its checksum.
  No publisher signature is implemented.

## Host Manager activity log

Manager 1.0.5 adds persistent activity logging. Its EXE has been built locally,
but it has not been published or installed on the host. Once installed, the log is
`%LOCALAPPDATA%\NPI Host Manager\logs\host-manager.jsonl` for the Windows
account running Manager. It records startup, shutdown, process exit codes,
update jobs and version changes. The current file and one rotated file are
limited to 2 MiB each; older events are discarded on rotation.

Log entries omit raw process output, exception messages, passwords, session
tokens, request contents and personal data. Errors retain their operation,
exception type and code. If a log write fails, Manager displays a warning in
its activity area; application hosting is not stopped solely for that reason.

## One-time preparation

This changes stable host tooling and requires the operator on the host once.
Do not use the older Host Manager **Prepare host** action on an already
adopted host. First verify the actual host directory, active UI/Backend pair,
Python/dependencies, schema and tooling hashes; the last documented host pair
is 1.1.2/1.1.2, not proof of the current live state. Announce downtime, stop
the Manager and supervisor normally, and make verified backups of runtime,
secret, code and Manager EXE separately.

The developer needs a reviewed local baseline directory containing only these
four files copied from the stopped host: `scripts/host_supervisor.py`,
`src/host_control.py`, `src/web_update_engine.py`, and
`src/release_packages.py`. Do not copy host data or secrets to the developer.
Build the one-time controller bundle only when a release is requested:

```powershell
.\.venv\Scripts\python.exe scripts\build_supervisor_controller_bundle.py --baseline <reviewed-baseline-directory> --version 1.0.0 --notes <release-notes-file> --tests "<actual-test-results>" --output .\release
```

Review the ZIP and its checksum and send them through the approved release
process. On the host, verify the ZIP checksum through a trusted channel,
extract the reviewed bundle to a local directory, and use the host's portable
Python with the actual paths substituted:

```powershell
& "$HostRoot\python_portable\python.exe" "$Bundle\install_supervisor_controller.py" --host-root $HostRoot --bundle $Bundle
```

The installer refuses a running/locked host, occupied port, unfinished job,
incompatible Python/dependencies, unexpected baseline or modified payload.
It backs up and replaces only the allowlisted tooling, including the control
helper in existing composed deployments. It does not modify runtime data or
the supervisor state.
Install the separately reviewed Host Manager 1.0.4 EXE once, then start the
host with it. Verify readiness, login and existing request/upload flows. The
supervisor version initially shows `Unknown` until the first verified web
update establishes its identity.

The old UI continues to see the old catalog until a compatible UI/Backend
pair with the new API is installed. The 1.1.4/1.1.4 pair is published and the
host health endpoint now reports that pair. The existing update procedure applies.

## Subsequent supervisor releases

Build and test the exact supervisor code and pair compatibility first. The
following creates an immutable local ZIP and checksum, not a deployment:

```powershell
.\.venv\Scripts\python.exe scripts\release_app.py build-supervisor --version 1.0.1 --schema-id <host-schema-id> --compatible-pair 1.1.4 1.1.4 --notes <release-notes-file> --tests "<actual-test-results>" --output .\release
```

Repeat `--compatible-pair` for every independently tested exact pair. The
builder records the current Python and pinned dependencies; they must match
the host. Publish the ZIP and adjacent checksum to the configured SMB release
folder. In Admin, open **Updates**, select **Supervisor** under **Other
packages**, review and confirm. Expect a short outage; reconnect and verify
the reported job and supervisor version, login and affected workflows.
Publication does not activate the package.

## Recovery

The bootstrap installer stores its journal and tooling backup under the
existing runtime's `.npi-supervisor` directory. To undo bootstrap after a
normal stop, use the same local bundle and host paths:

```powershell
& "$HostRoot\python_portable\python.exe" "$Bundle\install_supervisor_controller.py" --host-root $HostRoot --bundle $Bundle --rollback
```

An interrupted bootstrap or its rollback retains the host lock and journal.
Verify process ownership, port and journal before manual recovery; never
delete a lock based only on age. If a candidate cannot be stopped safely,
the schema changes, or the outcome is ambiguous, inspect the logs and journal.
Never kill by process name or restore an old database automatically.