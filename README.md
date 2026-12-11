# BlueCloude Panel

A lightweight, self-hosted web hosting control panel built with Go and React.

**Current development target:** v0.5.2 — hosting account quotas, domain ownership metadata and private personal site inventory. v0.5.1 passed actual installed-service, named management TLS, custom roles, browser site creation and Nginx HTTP/HTTPS checks at commit `bfef2ce69a64b1280a29e84a4b3adece19c6f4fa`. v0.5.2 is a local development preview; installed acceptance is pending.

The unprivileged Go HTTPS API embeds a React interface and communicates with a separate privileged Go agent using a Unix socket. SQLite stores identity state outside the release directory. No PHP, Laravel, Composer, Nginx or Apache is required for the panel itself.

## Status and scope

The preview implements first-administrator setup, Argon2id passwords, login/logout, persistent sessions, role enforcement for agent access, CSRF, login throttling, audit events, real account management, role/status changes, password reset/change, bulk session revocation and on-demand host metrics. The header remains visible while scrolling and all workspace pages use the full available width. Custom roles add server-side read grants for monitoring, domain inventory and global audit logs. Administrators can create static `.test` domains and subdomains from Domains. Hosting accounts provide an administrator-configured maximum number of assigned domains; the Hosting accounts page assigns existing sites, and My websites displays only sites assigned to the signed-in user. Existing sites remain administrator-managed until explicitly assigned. This grants no file access or execution rights. Physical account deletion, individual session listing, general service management, PHP-FPM, per-site Linux users and runtime tenant isolation, forgotten-admin recovery, TOTP and further hardening remain planned. See `PLAN.md` for verified evidence and outstanding acceptance gates. **Keep the panel bound to loopback and access via SSH.**

## Requirements

- Ubuntu Server 24.04 LTS with systemd, sudo and an interactive terminal
- Recommended test VM: 2 vCPUs, 4 GB RAM and 40 GB storage
- Internet access for dependencies; a clean VM checkpoint or backup before deployment
- Reviewed `panel-ui/package-lock.json` in the committed checkout

## Fresh installation

```bash
git clone https://github.com/Yuozarseiph/bluecloude-panel.git
cd bluecloude-panel
sudo bash installer/install.sh
```

The installer builds unprivileged, uses Node v22.24.0 and Go 1.27.5, checks the frontend lock and verified Go checksum manifest, creates a private SQLite directory and asks for the first administrator username (default `admin`), password and confirmation. Choose a password at least 15 characters long and no more than 256 UTF-8 bytes. Input is hidden, never passed as a command argument or saved to Git. The default HTTPS port is 8443; `sudo PANEL_PORT=9443 bash installer/install.sh` selects another port for initial installation. Installation failure attempts to remove newly created panel files and accounts; APT packages can remain.

## Upgrade from v0.5.1 or reconcile v0.5.2

From the regular SSH user, on the development VM only:

```bash
git pull --ff-only origin main
bash installer/update.sh
```

The updater builds the committed revision in a temporary directory, stops the hosting request socket, retains the existing ping agent and its schemas, and snapshots SQLite while the API is stopped. Schema v3 is additive. Failed activation restores the previous release only if schema v2 remains; otherwise the new release and current database are retained and the API is stopped for reviewed recovery. The first management-host setup prompts for a separate lowercase `.test` name (default `panel.bluecloude.test`), verifies it does not collide with existing site files or descendants, and issues a new panel-only self-signed certificate with localhost and 127.0.0.1 SANs. The previous panel TLS pair is retained in a root-only directory. Hosted website certificates, administrator accounts and site contents are preserved. Re-run update to reconcile an incomplete hosting/management-domain setup. Active v0.5.2 reconciliation does not rebuild binaries. Take a checkpoint before updating. Successful-release automatic downgrade remains disabled. The hosting-provision commit is tracked separately from the deployed build commit.

## Access

```bash
ssh -L 8443:127.0.0.1:8443 USER@SERVER_IP
```

With the SSH session running, use `https://panel.bluecloude.test:8443/` (or the configured name) after running `Panel-Domain-Access.bat` once on Windows. The helper adds only the validated loopback hosts mapping with UAC approval, preserves existing conflicting mappings, and reuses the already open panel tunnel. It never trusts a certificate automatically. The emergency URL `https://localhost:8443/` remains available. The certificate is replaced during first management-domain provisioning; verify its new fingerprint before trusting it:

```bash
openssl x509 -in /etc/hosting-panel/tls/cert.pem -noout -fingerprint -sha256
```

Sign in using the credentials chosen during setup. There is no default password. The dashboard retains its light/dark theme and feature layout; planned hosting actions are still disabled. The installer does not open firewall ports.

## Independent tests

Build and test are separate. On the existing development VM after deployment:

```bash
bash tests/test-auth-live.sh
```

The interactive test checks installed TLS, real credentials, invalid credentials, forbidden origins, administrator-only agent access, CSRF, persistence across API systemd restart, logout/revocation, and real user creation, RBAC denial, password change, account disable/revocation, host metrics, audit listing and real Chromium login on the configured management hostname, dashboard, sticky header, reserved-domain rejection, actual static site creation, management navigation, theme and logout. A uniquely named synthetic user is disabled at the end and retained for audit. It asks for the administrator credentials again; a private temporary tmpfs file is used solely for the Playwright worker and removed when the runner exits. Browser screenshots, video and traces are disabled. The test briefly restarts only the panel API. Run `sudo bash tests/test-vm.sh` for the noncredential smoke checks alone.

To validate source separately (requires gcc for race tests):

```bash
bash tests/test-local.sh
bash tests/test-sessions.sh
bash installer/build.sh
```

The root Go module remains the dependency-free baseline; the full authenticated build uses the pinned generated manifest in an isolated source tree. Runtime manifests are retained in the release build manifest. Use the build script rather than building the authenticated API with an untagged `go build`. The frontend uses native Node tests and Playwright; audit the npm lock before installing. Do not use forced upgrades as an automatic repair.

## Rollback

For an existing upgraded development VM:

```bash
sudo bash installer/rollback.sh
```

**This intentionally refuses an unreviewed downgrade.** The release build manifests retain private cold snapshots. A failed v0.5.2 binary activation restores the previous release only if schema v2 remains; a committed or uncertain migration is preserved for reviewed recovery. A failed management-domain setup attempts to restore the previous TLS pair and removes the new domain setting. After successful activation, preserve current state and use a reviewed recovery procedure; never silently restore an older database. A VM checkpoint alone is not a production backup.

## Repository and installed paths

| Path | Purpose |
| --- | --- |
| `panel-ui/` | React, TypeScript, Vite, Tailwind, Lucide |
| `panel-api/` | HTTPS API, auth and SQLite storage |
| `panel-agent/` | Privileged agent and future drivers |
| `panel-cli/` | CLI |
| `contracts/` | API/agent contracts |
| `installer/` | Separate build, install, upgrade and rollback |
| `tests/` | Independent tests |
| `docs/`, `AGENT.md`, `PLAN.md` | Architecture, rules, roadmap and evidence |
| `/opt/hosting-panel/current/` | Active release |
| `/opt/hosting-panel/releases/` | Retained release directories |
| `/etc/hosting-panel/` | Configuration and TLS |
| `/var/lib/hosting-panel/panel.sqlite3` | Private persistent state |
| `/run/hosting-panel/agent.sock` | Local Unix socket |

Service diagnostics:

```bash
sudo systemctl status hosting-panel-api.service hosting-panel-agent.socket hosting-panel-agent.service --no-pager
sudo journalctl -u hosting-panel-api.service -u hosting-panel-agent.service -n 100 --no-pager
sudo -u hosting-panel-api /opt/hosting-panel/current/bin/panel-cli status
```

The status CLI reports public API health without bypassing authentication. The integrated preview keeps the agent protocol at 0.2.0. Public release, signed artifacts, full dependency security review and commercial licensing are not finalized.


## Automatically configured local static hosting preview (development VM only)

Fresh installation and update install the Ubuntu Nginx package if absent, configure and enable the independent `bluecloude-preview-nginx.service`, validate the loopback listener and prompt for an initial lowercase `.test` domain (default `demo.test`) only when both preview inventory and document root are empty. Each configured site receives a self-signed certificate automatically; the independent service verifies HTTPS on loopback port 8444 as well. No manual Nginx installation or configuration is required on a standard clean VM. Existing Nginx installations and configured preview sites are preserved. For a newly managed package installation, the distribution default `nginx.service` remains masked to prevent its public port-80 default listener; a temporary Nginx-only package service policy is removed after installation. An existing service policy, ambiguous configuration, occupied port or unknown override fails safely rather than being overwritten. APT packages and successfully created hosting configuration can remain after a failed provisioning attempt. The preview can be reconciled by rerunning update.

```bash
sudo bash tests/test-preview-live.sh
curl --noproxy '*' -fsS -H 'Host: demo.test' http://127.0.0.1:8080/
```

An administrator can add a local site from the Domains page or explicitly with `sudo bash installer/preview-sites.sh create other.test`. The API sends a validated DNS name to a dedicated root-owned Unix socket worker (`bluecloude-site-create.socket`, mode 0660, API group). The worker accepts only one bounded create request; it executes fixed root-owned provisioning scripts with no arbitrary commands or paths. It automatically verifies HTTP and local TLS. A partially completed HTTP site may remain if TLS provisioning fails; refresh inventory and reconcile through update rather than overwriting it. The original Go ping agent remains unchanged. Custom roles with the domains grant can read the entire local preview inventory, not create sites. There is no public DNS or tenant provisioning yet.

The separate `bluecloude-preview-nginx.service` runs unprivileged as `www-data`, listens only on `127.0.0.1:8080` and `127.0.0.1:8444`, and serves root-owned generated static pages under `/var/lib/bluecloude-preview-sites/`. The command validates lowercase `.test` names, rejects existing paths, tests the configuration before reload and verifies the actual response; if HTTP site creation fails, its newly created files are removed and the prior configuration is reloaded. A failure during subsequent TLS reconciliation retains successfully created HTTP files for diagnosis. Setup is automatic and repeatable when the installed configuration is unchanged; it refuses to overwrite an unknown existing unit or configuration. There is no upload, arbitrary config editing, PHP, deletion, user ownership or tenant isolation in this preview. A site is shown in Domains as **configured**, not healthy. Stop the optional preview with `sudo systemctl disable --now bluecloude-preview-nginx.service` (retains files). The static preview data remains independent of API release state.

For a browser check use SSH local forwards for ports 8080 and 8444 and a local development hosts-file entry mapping your chosen `.test` domain to `127.0.0.1`. The site certificates are local self-signed certificates, not publicly trusted. Verify the certificate fingerprint before trusting it. Public DNS/ACME is Phase 2; Apache driver and installer selection remain Phase 8. The control panel runs independently of the hosted web server. Do not expose any preview listener publicly.

All panel controls must follow the common theme; field validation appears beneath the relevant input and confirmation stays in the application. Browser TLS warnings are outside application control.

## Roles and permissions

The Users page keeps built-in Administrator and User choices and a keyboard-accessible shared role dropdown. The Roles and permissions section creates, edits and deletes custom role definitions and assigns them through the account form. Grants are explicitly allowlisted: read monitoring, read all local preview domains, read global audit log. Only the built-in Administrator can manage accounts/roles or request privileged operations. A role update revokes all assigned sessions; deleting an assigned role is rejected. Reassign or disable and reassign users before deleting a role. No arbitrary permission strings, wildcard grants or privilege inheritance are supported. Schema migration 0002 adds role definitions/assignments without replacing identity rows. More permissions will be added alongside the corresponding real features.

Run `bash tests/test-auth-live.sh` separately after update. The live test exercises role grants/revocation, denied root operations, custom dropdown keyboard behavior and real browser site creation; it retains one generated static test domain and disabled synthetic accounts for audit. The final Nginx check verifies all configured preview sites over HTTP and HTTPS. A mismatched source checkout runs the UI/auth tests from the recorded deployed commit automatically. The new systemd worker and full tagged SQLite/Argon2id/React build still need validation on Ubuntu.

## Production milestone

See `docs/production-roadmap.md` for the first production acceptance scope and later cPanel/WHM-class feature inventory. This version remains loopback-only. Public DNS, trusted ACME, OS-level account/site ownership, per-tenant PHP-FPM pools, file/database services, backups and production security are not yet implemented.

## Hosting accounts (v0.5.2)

Upgrade from v0.5.1 using `installer/update.sh` from a committed checkout. Take a VM checkpoint first. The installer preserves a cold root-only SQLite backup before schema v3. Failed activation is rolled back only if schema v2 remains; if v3 may have committed the new API is stopped and state retained for reviewed recovery. A successful migration cannot be automatically downgraded.

1. Create a panel user using Users.
2. In Hosting accounts, optionally create a named package with a maximum website count (1–100). Configure the existing username with a package or a custom limit. Package updates propagate to all linked accounts; deleting an assigned package is blocked.
3. Create a static website in Domains, then assign it using the custom website and owner dropdowns.
4. Sign in as the user and open My websites. The user sees only their assigned domains, not administrative hosting metadata. Explicit global domain-inventory read grants from custom roles remain separate.
5. Unassign sites to return them to the administrator pool. Set the unused account's maximum to zero to remove hosting metadata without deleting the user.

Domain quotas constrain assignment, not storage or bandwidth; no filesystem writes, PHP or tenant self-service creation are provided. Do not expose this preview publicly. Test separately with `bash tests/test-sessions.sh` and `bash tests/test-auth-live.sh`.
