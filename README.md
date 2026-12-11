# BlueCloude Panel

A lightweight, self-hosted web hosting control panel built with Go and React.

**Current development target:** v0.4.0 — Phase 1.2–1.3 account management and monitoring preview. v0.4.0 deployment and acceptance are pending; this is not a production release.

The unprivileged Go HTTPS API embeds a React interface and communicates with a separate privileged Go agent using a Unix socket. SQLite stores identity state outside the release directory. No PHP, Laravel, Composer, Nginx or Apache is required for the panel itself.

## Status and scope

The preview implements first-administrator setup, Argon2id passwords, login/logout, persistent sessions, role enforcement for agent access, CSRF, login throttling, audit events, real account management, role/status changes, password reset/change, bulk session revocation and on-demand host metrics. The header remains visible while scrolling. Physical account deletion, individual session listing, general service management, site provisioning, forgotten-admin recovery, TOTP and further hardening remain planned. See `PLAN.md` for verified evidence and outstanding acceptance gates. **Keep the panel bound to loopback and access via SSH.**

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

## Upgrade from v0.3.0

From the regular SSH user, on the development VM only:

```bash
git pull --ff-only origin main
bash installer/update.sh
```

The updater builds the committed revision in a temporary directory, retains the existing root agent and contracts, preserves TLS, SQLite state and the previous authenticated release, and restores the old API on a caught deployment failure. There is no new administrator prompt and no schema migration. The updater supports this specific transition, not arbitrary future upgrades.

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

For an existing upgraded development VM with the retained v0.3.0 release:

```bash
sudo bash installer/rollback.sh
```

**This restores authenticated v0.3.0.** It retains the SQLite database and archives the inactive authenticated release. It is not a production rollback mechanism or a database restore. Keep a VM checkpoint and an independent backup as appropriate. Keep both versions loopback-only.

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
