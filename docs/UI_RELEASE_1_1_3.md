# Paired update smoke release: UI 1.1.3 / Backend 1.1.3

This is a forward-version smoke package for testing the paired web updater on a
host prepared at UI 1.1.2 / Backend 1.1.2. The application payload is based on
the verified 1.1.1 pair plus the reviewed pair-update integration; it contains
no additional business behavior compared with the 1.1.2 baseline. Do not treat
the version increase as a product feature release.

| File | SHA-256 |
|---|---|
| `NPI-ui-v1.1.3.zip` | `5d81bb6e18938abd1f142c855ea17bd059c5b8c50a633c2c9566d5d6a6574511` |
| `NPI-backend-v1.1.3.zip` | `13042854d876658d82461983e5468a1e4065a67aa6a7ce7c88747354598de68e` |
| `NPI-pair-v1.1.3.json` | `6c3cd6c82b535e46a5553c03121e6b5a5e2a4025c4280ae28959368b081c9346` |

The pair was tested on a disposable portable host via Admin login, CSRF,
catalog selection, one paired update job, child restart and preserved security
database/uploads. The three release artifacts are present on the new SMB share;
ZIP checksums and the real supervisor catalog were read back successfully.
Production activation has not been performed by the developer.

Publish both ZIPs and adjacent checksum files first. Publish the pair descriptor
last; never overwrite an existing version. In Admin → Updates, check for the
latest pair, inspect 1.1.3 / 1.1.3, then explicitly confirm installation.