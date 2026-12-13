# ADR 0031 — Local database transport and confined backup identity

Status: implemented development increment; live acceptance pending. Baseline: owner WSL commit b45b4d1, release 0.7.0/schema 11.

## Context
The owner retains a Windows database on TCP port 3306. Linux MariaDB binds its own loopback port using WSL mirrored networking. On b45b4d1, root local SQL, tenant import, provision and fixture guards succeeded but TCP tenant login and PHP connection returned 1045. WordPress setup returned HTTP 500. This suggests ambiguous local TCP routing but does not prove which server answered. Backup failed at the broad identity-drop stage with EPERM; the exact denied syscall is not established.

## Decision
Advertise `localhost` for newly created/rotated database credentials, use the canonical Ubuntu MariaDB Unix socket, and verify generated credentials and current SQL identity/database before returning them. Force fixed administrative MariaDB clients, dumps and confined import/restore clients to the local socket, rather than inheriting client host defaults. Configure phpMyAdmin and newly generated FPM pools accordingly. Existing TCP listener, grants, application files, passwords and Windows configuration remain untouched unless an operator explicitly performs their existing authorized operation. No automatic password reset, port change or TCP fallback. A failed create remains tracked for recovery; a failed explicit rotation verification may require retry after fixing the local service. WSL TCP authentication is not an accepted gate; native Linux still verifies TCP compatibility. Existing apps explicitly using TCP may need an operator-reviewed host change.

Clear supplementary groups before chroot when needed; set real/effective/saved GID and UID permanently within the pinned chroot; verify all IDs and group list before reading/writing tenant data. On failure report only fixed syscall phases, errno and pre-drop capability booleans. Keep all existing systemd security boundaries. Never retry as root. The change is an attempted correction plus improved diagnostics; no live root-cause claim until the real systemd worker passes.

Use the existing separate QA runner with a reviewed focused `test hosting` subset; retain the complete `test all` manifest, private reports and guards. Do not disable auth rate limits. No build-time tests, schema or release version changes. Full WSL Backup, PHP, WordPress, SQL and E2E acceptance, native production TCP compatibility, and remaining production gates are open.
