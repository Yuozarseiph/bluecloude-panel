# BlueCloude production roadmap and capability inventory

Status: planned scope, not a feature-completion claim. This document complements PLAN.md and retains the existing Go API/agent, React UI and independent web-server architecture. Use upstream cPanel and WHM documentation as feature references, not as implementation or branding to copy:

- https://docs.cpanel.net/cpanel/
- https://docs.cpanel.net/whm/

## First production milestone (provisional v1.0, single Ubuntu server)

The first production target is a real multi-tenant web-hosting service with Nginx, not a demonstration site. The initial gate does not require every later cPanel/WHM convenience feature. Release only after each enabled service is tested end to end on a clean server and an upgrade from the previous accepted release. Version numbers before acceptance are provisional.

| Work package | Deliverables and acceptance |
| --- | --- |
| A — Tenant hosting core | Separate reserved management hostname; account/reseller-ready ownership model; hosting packages/feature limits; domain, subdomain, alias, redirect, suspension and safe deletion; root-owned driver state and reconciled operations. A tenant cannot read, change or remove another tenant's site. |
| B — Runtime | Automated Nginx and supported PHP-FPM install, dedicated Linux identity, isolated process/pool, document root, secure file permissions, PHP extensions/settings, web/error logs. Two independent dynamic sites, malicious path and cross-tenant negative tests, restart/reload recovery. |
| C — Public DNS and certificates | Explicit production listener configuration on 80/443, DNS/IP verification, domain ownership checks, ACME issuance/renewal, HTTPS redirects, failure/retry/revocation. Keep management service independently recoverable and limit admin exposure. Test staging ACME before live issuance. |
| D — Content and database services | Sandboxed file manager (upload/download, edit, move, safe archives, permissions); SFTP with restricted account access; MariaDB database/user/credential lifecycle and quotas; isolated database access and backups. Test path traversal, symlinks, archive bombs, SQL and cross-tenant boundaries. |
| E — Operations and resilience | Real resource monitoring, per-account usage, service health, bounded logs, scheduled jobs and backup/restore (off-server support), atomic and recoverable configuration changes. Independent restore drill, clean installation, upgrades, reboot and failed-operation reconciliation. |
| F — Production security and release | TOTP/MFA and recovery, audited role/permission and session management, brute-force protection, firewall and TLS policies, security scanning, dependency locks/audits, CI, signed artifacts, operator docs, incident/rollback plan, safe defaults. Confirm no outstanding release-blocking isolation or privilege defects. |

## Full staged cPanel/WHM-class backlog

| Area | Capability inventory |
| --- | --- |
| Administration / WHM-style | Accounts, resellers, roles and permissions, packages, feature lists, quotas, suspension/termination, transfers and migration, IP management, service profiles, updates, configuration, audit and API tokens |
| Websites | Primary/addon domains, subdomains, aliases, redirects, virtual hosts, PHP versions and extensions, PHP INI, error pages, MIME types, logs, indexes, static/dynamic apps, Node.js/Python app support, Git deployments, WordPress management |
| Files | File manager, SFTP/FTP where explicitly enabled, directory protection, quotas, backups, restore, Git version control |
| Databases | MySQL/MariaDB, database wizard, least-privilege users, remote-access allowlists, import/export, admin UI; PostgreSQL as a later optional service |
| DNS | Zone and template management, A/AAAA/CNAME/MX/TXT/CAA/SRV/PTR where authoritative, DNSSEC, dynamic DNS, DNS clustering later |
| TLS/security | Certificate management and AutoSSL-equivalent renewal, MFA, API tokens, IP restrictions, SSH keys, WAF, malware scanning, rate limits, secure headers, isolation, audit |
| Email | SMTP/IMAP, accounts, webmail, aliases, forwarding, autoresponders, filters, routing, spam/virus filtering, SPF/DKIM/DMARC, queues, deliverability and mail quotas |
| Monitoring | Service status, system and tenant CPU/RAM/storage/bandwidth, access/error logs, resource limits, alerts, health and diagnostics |
| Backups/jobs | Cron, account and server snapshots, scheduled encrypted backup, remote destinations, retention, restore, migration and disaster-recovery tests |
| Web servers / platforms | Nginx first; independent Apache + PHP-FPM driver and installer selection after the initial production gate; optional reverse-proxy hybrid only after separate validation; additional OS support later |
| UX / integrations | Shared custom controls, full-width workspace, sticky header, inline feedback, keyboard accessibility, theme, locales, extension/API integrations and optional installers; real backend contracts for every visible feature |

Local customer PHP execution and WordPress acceptance were reported on v0.5.26. Public listeners remain disabled. v0.5.27 is a security and routing hardening candidate, pending Ubuntu VM acceptance. Mail, authoritative DNS hosting, Apache selection and extra application integrations may follow the initial single-server web-hosting milestone. If advertised as enabled in any release, they must pass their own acceptance gates. Preserve the same UI design system and installer-owned configuration throughout.


The full package resource/feature quota and Statistics inventory is maintained in [resource-limits.md](resource-limits.md). Enforce each quota alongside the service it controls; unsupported limits must not appear operational. The v0.5.3 fixed-code local PHP-FPM pilot is a step toward Gate B, not acceptance of arbitrary tenant workloads.

The v0.5.3 single-runtime pilot passed live acceptance. v0.5.4 adds ownership-scoped live runtime statistics and a two-runtime acceptance path; the shared account enforcement and writable tenant workload gate remains open.


v0.5.4 passed actual two-runtime and ownership-scoped statistics acceptance. v0.5.5 prioritizes administrator-only static ZIP publication and rollback to enable real local website testing; it deliberately does not open tenant writes, general PHP execution, public listeners, or mark Gate B complete. Account-level resource enforcement and real Linux ownership remain prerequisites for the general File Manager and dynamic customer workloads.

The operator reports v0.5.5 live acceptance passed and demonstrated the uploaded static website in a browser. v0.5.6 adds administrator-only per-file management using the existing static publication boundary. Shared account resource enforcement, tenant-owned roots and safe general PHP remain mandatory before customer-controlled dynamic hosting; do not mark Gate B complete.

- v0.5.7 standalone administrator static File Manager, atomic multi-file operations, ZIP extract/export and shared contrast improvement; tenant filesystem and arbitrary PHP remain blocked by isolation and quota gates.

- v0.5.8: independent editor and navigation polish; selected inert dotfiles are permitted, while tenant ownership, account limits and dynamic PHP remain open.

- v0.5.9: customer File Manager for assigned static websites, fresh authorization under shared worker/transfer lock, administrator-only snapshots, concurrency and real customer browser tests. This does not satisfy the tenant Linux identity, shared account cgroup, storage quota, dynamic PHP, database or public hosting acceptance gates.

- v0.5.10: account-first managed website-folder navigation (not a physical Linux home), simplified domain workflow; release consistency correction. Next: physical account homes, explicit primary domain, safe relative document roots, migration and Linux isolation, then dynamic PHP and databases.

- v0.5.11: private hidden files/folders, root-only storage modes and authenticated owner-scoped operations, no hidden HTTP exposure. No change to physical account home, dynamic execution, storage quotas or production readiness gates.
