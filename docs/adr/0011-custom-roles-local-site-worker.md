# ADR 0011 — Custom roles and restricted local site creation

Status: Implemented in v0.5.0 preview source; VM acceptance pending.

## Decision

Keep the original `users.role` check (admin/user) and add separate strict role tables in migration 0002. A custom role is a regular user with one explicit role assignment. Its grants are `metrics`, `domains`, and `audit` (global, read-only). The API returns the effective role as `custom:<name>` and permission flags. Account and role writes, and privileged agent/site operations, require the built-in Administrator. Role changes and reassignment revoke sessions transactionally; a role with any assigned account cannot be deleted. In-flight reads may finish under the previously resolved permission snapshot. New features need explicit new permission definitions, not wildcard grants.

Local site creation uses a separate socket-activated, root-owned Python standard-library shim and the existing shell Nginx driver. This is a deliberately bounded preview extension rather than a replacement of the Go agent. The API checks authentication, exact Origin, CSRF and admin authority, validates the domain, limits concurrency and records initiation/outcome. The helper independently validates a bounded ASCII DNS name ending `.test`, uses fixed paths and argv, refuses overwrite, limits runtime and records provisioning output to journald. The socket is owned by root with API-group access; arbitrary local users cannot connect. The existing Go ping agent and contract remain v0.2.0. No user-supplied configuration or arbitrary root command is accepted. The API service remains unprivileged. The dedicated Nginx process remains unprivileged and loopback-only. Site root and local TLS creation are managed by the same provisioning tools, independently of panel TLS. The operation has no distributed transaction: an HTTP site can remain after a TLS failure, and a disconnected browser can lose the result. Refresh inventory and reconcile using the updater. No site deletion/disable, ownership, PHP or tenant isolation is provided by this preview.

## Deployment and recovery

Migration 0002 is additive; the old binary rejects a newer ledger. Stop the API and retain a validated root-only cold snapshot before upgrading. Failed activation attempts to restore the old snapshot/release and archives failed state privately. An accepted deployment must not silently restore a stale database; explicit downgrade is refused pending a reviewed migration/recovery path. Keep a VM checkpoint. The helper is installed only from the root-approved committed installer into the root-owned active release and enabled after Nginx reconciliation. Future release switching must stop the helper socket and drain operations before switching its code. Record infrastructure and application build revisions separately.

## Validation and limits

Local SQL migration and role constraints, untagged Go race/vet, IPC framing, parser validation, independent Nginx HTTP/TLS and UI syntax checks passed. Full dependency build, systemd socket sandbox, role integration and actual Chromium domain creation require VM acceptance. No production authorization or sandbox certification is implied. Apache remains an independent future driver; public ACME, PHP-FPM and per-site OS-user isolation remain gated.
