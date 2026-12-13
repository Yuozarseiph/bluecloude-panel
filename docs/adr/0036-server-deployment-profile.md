# ADR 0036 — Server deployment profile and development separation

Status: implemented for local-access server candidate; public release acceptance pending.

## Context

Owner WSL acceptance at 8c043eb resolved active-root failure; real quota is blocked by inactive WSL user quota. The owner wants to exercise a clean independent Ubuntu installation as a normal operator, not reuse disposable DEV state. Existing layout, privileges, schema 13 and 0.7.0 version remain unchanged.

## Decision

- Fresh server install is explicit `install.sh --server REVIEWED_COMMIT` on clean committed main. Require supported Ubuntu/systemd, CPU/memory/pids/io cgroup v2, ext4 and active user quota on the actual `/home` filesystem. The check reads existing quota state and cannot certify real writes. Existing unrelated web/database stack prevents fresh automatic server installation.
- Record `server` or `development` in `/etc/hosting-panel/deployment-profile` (root:root 0644, regular one-link file). No automatic conversion. Unmarked historical installs are legacy; explicit DEV update can adopt development, but CLI QA is refused until explicitly marked. Do not delete the marker. Root is trusted and could bypass guards by changing files or executing old scripts; this is an operational protection, not an anti-root boundary.
- Server CLI uses reviewed exact commit and UPDATE confirmation, no automatic pull. Existing deployment/SQLite rollback, provisioning and independent backup workflow retained. Require an independent full backup and maintenance window. Source review is operator trust, not a signature verification mechanism. No implicit tests. Server menu and help omit QA; test dispatcher and runners enforce profile.
- Empty managed inventory is valid for server profile. Start loopback Nginx with reject-default HTTP/TLS; install PHP-FPM dependencies but create no demonstration runtime. Existing explicitly configured sites are preserved. Normal account/domain creation remains the supported path. The default TLS helper copies its profile dependency into the installed root-owned tool tree.
- Remove outdated development/phase UI labels, not feature limitations or security protections. Public listeners, DNS and ACME remain out of scope. Keep localhost management via SSH, local TLS and private DB.

## Validation and consequences

Local CLI tests, profile/admission regressions, relocated mocked preflight, real nginx config validation for empty inventory, updater cleanup and release consistency passed. Actual installation, pinned build, server update, reboot, EDQUOT and disaster recovery are still unverified in a live independent Ubuntu. Server preflight blocks inactive quota but does not continuously guarantee quota enforcement after host changes; existing per-account accounting/readback remains unchanged. No disk formatting, fstab changes, Windows changes, network reset, test suppression or auto release acceptance. Signed binary delivery and public exposure require further work.
