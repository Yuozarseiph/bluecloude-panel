# ADR 0008 — Authenticated runtime preview and deployment

Status: Implemented in source; VM deployment and acceptance pending.

The API executable uses the already tested authenticated HTTP handler with the real SQLite driver and LoginService. No development HTTP fallback is included in the authenticated executable. Systemd provisions `/var/lib/hosting-panel` with mode 0700 for the unprivileged API identity. The database is mode 0600. The API remains HTTPS on loopback; the agent remains a separate root service on the existing Unix socket and protocol version 0.2.0.

The installer and updater bootstrap before activation using the service identity and inherited terminal descriptors. The ensure operation skips an existing enabled admin and refuses a non-empty database without an enabled admin. It never accepts a password on a command line or in an environment variable. Initial-admin creation and audit remain atomic. Account recovery is deferred.

The build prepares a disposable runtime Go module and verifies its checksum manifest against the VM's independently tested session graph. The original root Go module remains the isolated baseline; `phase1_auth` is required for the integrated executable. Runtime manifests are saved alongside the installed release. The canonical tracked runtime lockfile and Go security/license review remain open.

The upgrade is deliberately limited to 0.2.0 -> 0.3.0. The old privileged binary and agent contracts are copied unchanged; the API unit, release symlink and installed marker are updated under an exclusive lock. Caught failures attempt restoration, retaining any provisioned identity state. Abrupt power loss or SIGKILL is not transactionally recovered. An explicit rollback can restore the old unauthenticated development API only on loopback. A backup/checkpoint and manual recovery remain required before production. Clean install has no previous release to roll back to.

A live acceptance runner tests the installed API with real credentials over TLS, including a systemd API restart and a real Chromium session. Test secrets stay in memory and a temporary private tmpfs file, with capture artifacts disabled. The runner is independent of the build and update. Public exposure is prohibited until the release gates pass.
