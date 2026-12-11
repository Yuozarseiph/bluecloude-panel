# BlueCloude Panel

A lightweight, self-hosted web hosting control panel built with Go and React.

**Current development target:** v0.5.0 — reusable roles and administrator-driven local static site creation. The owner confirmed v0.4.2 authentication, management, Nginx, local TLS and Chromium acceptance. The new release is not yet deployed or accepted; it is not production-ready.

The unprivileged Go HTTPS API embeds a React interface and communicates with a separate privileged Go agent using a Unix socket. SQLite stores identity state outside the release directory. No PHP, Laravel, Composer, Nginx or Apache is required for the panel itself.

## Status and scope

The preview implements first-administrator setup, Argon2id passwords, login/logout, persistent sessions, role enforcement for agent access, CSRF, login throttling, audit events, real account management, role/status changes, password reset/change, bulk session revocation and on-demand host metrics. The header remains visible while scrolling and all workspace pages use the full available width. Custom roles add server-side read grants for monitoring, domain inventory and global audit logs. Administrators can create static `.test` domains and subdomains from Domains. Physical account deletion, individual session listing, general service management, PHP-FPM, per-site Linux users and tenant ownership, forgotten-admin recovery, TOTP and further hardening remain planned. See `PLAN.md` for verified evidence and outstanding acceptance gates. **Keep the panel bound to loopback and access via SSH.**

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

## Upgrade from v0.4.2 or reconcile v0.5.0

From the regular SSH user, on the development VM only:

```bash
git pull --ff-only origin main
bash installer/update.sh
```

The updater builds the committed revision in a temporary directory, retains the existing ping agent and its schemas, preserves TLS and the previous authenticated release, and migrates SQLite from schema v1 to v2. It stops the API before taking a root-only database snapshot and verifies that snapshot before activation. A caught failed activation attempts to restore the prior database and API; any failed migrated database is archived privately for review. Existing administrators and accounts are preserved; no password prompt is needed. Take a VM checkpoint before updating. Once v0.5.0 is active, automatic downgrade is blocked because restoring an old database would lose later role/account/audit changes. Hosting provisioning follows API deployment; a hosting failure retains the healthy panel and can be reconciled with update. Active v0.5.0 reconciliation does not rebuild the UI/API; use a new version for binary changes. The hosting-provision commit is tracked separately from the deployed build commit.

## Access

```bash
ssh -L 8443:127.0.0.1:8443 USER@SERVER_IP
```

Open `https://localhost:8443/` with the SSH session running. Verify the development TLS certificate fingerprint before trusting it:

```bash
openssl x509 -in /etc/hosting-panel/tls/cert.pem -noout -fingerprint -sha256
```

Sign in using the credentials chosen during setup. There is no default password. The dashboard retains its light/dark theme and feature layout; planned hosting actions are still disabled. The installer does not open firewall ports.

## Independent tests

Build and test are separate. On the existing development VM after deployment:

```bash
bash tests/test-auth-live.sh
```

The interactive test checks installed TLS, real credentials, invalid credentials, forbidden origins, administrator-only agent access, CSRF, persistence across API systemd restart, logout/revocation, and real user creation, RBAC denial, password change, account disable/revocation, host metrics, audit listing and real Chromium UI login, dashboard, sticky header, management navigation, theme and logout. A uniquely named synthetic user is disabled at the end and retained for audit. It asks for the administrator credentials again; a private temporary tmpfs file is used solely for the Playwright worker and removed when the runner exits. Browser screenshots, video and traces are disabled. The test briefly restarts only the panel API. Run `sudo bash tests/test-vm.sh` for the noncredential smoke checks alone.

To validate source separately (requires gcc for race tests):

```bash
bash tests/test-local.sh
bash tests/test-sessions.sh
bash installer/build.sh
```

The root Go module remains the dependency-free baseline; the full authenticated build uses the pinned generated manifest in an isolated source tree. Runtime manifests are retained in the release build manifest. Use the build script rather than building the authenticated API with an untagged `go build`. The frontend uses native Node tests and Playwright; audit the npm lock before installing. Do not use forced upgrades as an automatic repair.

## Rollback

For an existing upgraded development VM with the retained v0.4.1 release:

```bash
sudo bash installer/rollback.sh
```

**This intentionally refuses a schema-changing downgrade.** The upgrade keeps a pre-migration snapshot in `/opt/hosting-panel/releases/0.5.0/build-manifest/migration-backup/` (root-only). Failed activation attempts automatic restoration; after successful activation, preserve the current database and use a reviewed recovery procedure or checkpoint. No destructive downgrade or silent database restore is offered.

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
