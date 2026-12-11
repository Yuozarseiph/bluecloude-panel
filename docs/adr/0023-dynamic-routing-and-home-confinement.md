# ADR 0023 — Dynamic routing and native home confinement

Status: implemented candidate v0.5.27; full VM acceptance pending.

## Context

Source baseline 1766975 (v0.5.26, schema v8). Tenant PHP and native home files are implemented, but a root provisioning path followed tenant-controlled directory paths, and TLS reconciliation assumed static vhosts. Ownership changes could leave an active PHP route associated with the previous account.

## Decision

- Root directory creation is restricted to missing immediate children of a verified, non-writable account home. Never change metadata of an existing tenant object as root. Walk nested paths with no-follow directory descriptors as the account UID/GID.
- PHP activation verifies live ownership under the shared hosting lock. Reject overlapping active roots, fixed-preview conversions, and unplanned active-root changes. Block assignment changes while a dynamic route exists. Existing static content is not moved or deleted by activation.
- Accept only exact managed legacy or hardened HTTP/TLS dynamic vhost pairs in the upgrade tool. Upgrade those pairs under lock, validate Nginx, reload, and restore old config on an ordinary failure. Partial or unknown mappings fail closed; an interrupted multi-file commit still requires operator recovery.
- Dynamic routes deny symlinks, hidden paths and alternate PHP/source-backup extensions; a stopped FPM must not serve PHP source. A dedicated 204 route verifies virtual host routing, not PHP or application health. TLS provisioning does not read or execute tenant application content as root.
- Native File Manager pins the verified home inode, locks it per worker, enters a filesystem chroot and permanently drops privileges. Limit regular-file reads and reject unsafe trash entries. PHP processes are not subject to this worker chroot or lock. File Manager quota checks are not kernel quotas.
- Preserve the existing UI; offer PHP activation for an enabled owner through Hosting accounts / My websites. The operator must explicitly select a relative document root. This is not a primary-domain selection or content migration feature.

## Acceptance and residual risk

Local tests exercise real unprivileged Nginx HTTP/TLS, stopped/missing FastCGI, unsafe path rejection, chroot file operations and ZIP/trash handling. VM acceptance must cover the existing auth suite, Gates 4–6, a retained dynamic site across update/reboot, and failed ownership/route mutations. Fresh install and rollback drills remain required. No public deployment is approved.

The account home is intentionally root-owned; unrestricted creation of top-level folders needs a separate safe provisioning design. Account suspension, domain removal/transfer, durable route recovery, kernel quota enforcement, network egress controls, account backup/restore and operational audit coverage are unfinished. RestrictAddressFamilies alone is not an outbound network restriction. Existing PHP isolation requires adversarial review before enabling public tenants.
