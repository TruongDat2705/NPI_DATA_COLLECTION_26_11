# Supervisor updates from Admin web

Status: implemented locally; not released or deployed. Operational details:
[Supervisor web updates](../SUPERVISOR_WEB_UPDATES.md).

## Objective

An Administrator on another computer selects a reviewed supervisor release
from the configured SMB share in Admin Updates. The host stages it locally,
restarts safely and reports the actual outcome. The browser never supplies a
filesystem path or command. Publishing a package does not activate it.

The recorded production host uses Host Manager 1.0.3 to own the supervisor.
Its actual installed state must be verified before an initial installation.
Adding this capability requires a one-time operator-assisted installation of
reviewed host tooling; the existing Host Manager cannot perform this update.

## Boundaries

- Keep port 9172 and existing runtime data, accounts, configuration, uploads,
  secret, Python environment and adopted UI/Backend releases unchanged.
- No schema migration, dependency installation, automatic database restore,
  Windows elevation, service installation or automatic release publication.
- Only authenticated Administrators can initiate an update. Require CSRF
  protection, explicit confirmation and a recorded actor and outcome.
- The operator has explicitly selected private-LAN HTTP for this feature.
  HTTP does not protect passwords, sessions or update requests against an
  observer or active attacker on the network. Restrict network access and
  use only trusted Admin workstations; the application does not authenticate
  the workstation itself. HTTPS remains the recommended deployment.
- SMB write access must remain restricted to trusted publishers. A checksum
  detects corruption but does not authenticate a publisher who can replace
  both package and checksum. The publisher-authentication policy must be
  resolved before production use.

## Update contract

1. A reviewed, immutable, versioned supervisor package and checksum are
   published to the configured release share. Its manifest identifies allowed
   files, file hashes, version and supported host-tooling, Python, dependencies
   and UI/Backend compatibility. Reject links, traversal, extra files,
   incompatible packages and writes to runtime data.
2. Admin checks the catalog and confirms an exact version and checksum. The
   host rechecks that selection and copies it to a protected local staging
   directory before activation; it never executes code directly from SMB.
3. Serialize this operation with UI/Backend updates. Drain active requests and
   stop only the supervisor and app processes owned by the host controller.
   Never terminate processes by name or by port.
4. An independently running host controller starts the staged supervisor,
   verifies its identity and app readiness, and records the outcome. It keeps
   the previous reviewed tooling and can restart it after a failed candidate.
   Never restore an old database automatically.
5. Journal each transition durably. A crash, ambiguous ownership, failure to
   stop, or failed recovery must stop further activation and request operator
   review rather than guessing that an update succeeded. The web UI must
   explain temporary disconnection and show the final outcome after reconnect.

The controller must integrate with Host Manager ownership and shutdown. It
must not leave the existing Manager tracking an exited supervisor while a
second unmanaged supervisor is running. The bootstrap/controller itself is a
separate stable component and cannot be assumed to update itself.

## Verification

- Test valid update, identity and readiness, data and secret preservation,
  compatible rollback, failed rollback and interrupted journal recovery on a
  disposable Windows host using the same ownership model as Host Manager.
- Test unprivileged access, CSRF, concurrent requests,
  replay, incompatible metadata, altered archives, unsafe paths, unreachable
  SMB and occupied port. Verify no real production runtime is used.
- Test browser reconnect and actual displayed result with a disposable app.
- Document initial host installation, package publication, downtime, status,
  manual recovery and the limitations of checksums and reboot behavior.

## Production prerequisite

Confirm that the configured SMB share is writable only by trusted release
publishers. An attacker who can replace both a package and its checksum can
publish arbitrary supervisor code; the initial implementation does not claim
publisher signature verification.