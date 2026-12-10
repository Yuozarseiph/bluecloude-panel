# BlueCloude Panel

A lightweight, self-hosted web hosting control panel built with Go and React.

**Current version:** 0.2.0 — Phase 0 (Foundation, alpha)

BlueCloude Panel separates the unprivileged HTTPS API from a privileged system agent using a local Unix socket. The React interface is embedded into the API binary after building. The panel itself does not require PHP, Laravel, Composer, Nginx or Apache at runtime.

## Project status

The foundation provides a dashboard, API health checks and real agent connectivity. Authentication, user management, site provisioning, databases, DNS, email, SSL management and backups are planned features, not available in this release.

The owner reported a successful release metadata repair, navigation hotfix, VM smoke checks, Go race/vet tests, frontend unit tests and live Chromium E2E. Foundation CI succeeded at commit `ed624d8` (as previously checked). The owner also repeated the independent VM and browser tests at this revision successfully. See `PLAN.md` for current acceptance status and `docs/test-report.md` for the historical report. The owner subsequently reported npm audit findings in development-only Vitest dependencies. The replacement Node.js test runner is being validated. A fresh audit, locked build, CI, clean installation and final checkpoint are still required.

**Development use only.** This release has no authentication. Do not expose it to a public network.

## Requirements

- Ubuntu Server 24.04 LTS with systemd and sudo access
- Recommended test VM: 2 vCPUs, 4 GB RAM and 40 GB storage
- Internet access for source builds and dependencies
- A clean VM checkpoint before installation

## Installation

Clone the repository into a clean directory and run the installer from its root:

```bash
git clone https://github.com/Yuozarseiph/bluecloude-panel.git
cd bluecloude-panel
sudo bash installer/install.sh
```

The installer obtains Go, the tested Node.js v22.24.0 distribution (with checksum verification), and the locked frontend dependencies for the source build. The tracked `panel-ui/package-lock.json` is required. No PHP, Nginx or MariaDB services are installed in Phase 0. A failed installation attempts to clean up panel files and services; APT packages may remain installed.

The default HTTPS port is 8443. To select a different port on initial installation:

```bash
sudo PANEL_PORT=9443 bash installer/install.sh
```

The installer is not a general upgrade or uninstall tool. Re-running it against a successful installation checks the existing release. Use a VM checkpoint for recovery.

## Accessing the panel

The HTTPS API binds only to `127.0.0.1`. Open an SSH tunnel from your workstation (replace the username and server address):

```bash
ssh -L 8443:127.0.0.1:8443 USER@SERVER_IP
```

Keep the SSH session open and navigate directly to `https://localhost:8443/` in your browser. The development TLS certificate is self-signed. Verify its fingerprint before accepting it:

```bash
openssl x509 -in /etc/hosting-panel/tls/cert.pem -noout -fingerprint -sha256
```

The installer does not open UFW ports. Do not expose the unauthenticated API publicly.

## Updating from Git

Review and commit changes on the development workstation, then update the server source checkout:

```bash
git pull --ff-only origin main
```

Pulling source changes does not replace the running binaries. For the Phase 0 navigation hotfix only, run the following as a regular user:

```bash
bash installer/update.sh
```

A general-purpose release updater and rollback command are planned. Follow the deployment instructions for each release.

## Testing

Tests are separate from builds. On an installed VM:

```bash
sudo bash tests/test-vm.sh
sudo -u hosting-panel-api /opt/hosting-panel/current/bin/panel-cli status
```

For this foundation build, use Go 1.22+ and Node.js v22.24.0 as a non-root user. This tested toolchain is not a production security certification:

```bash
bash installer/build.sh
bash tests/test-local.sh
(cd panel-ui && npm test)
```

Frontend unit tests use the built-in Node.js test runner and native TypeScript type stripping. Keep Playwright for browser E2E tests. Run `npm audit --package-lock-only --audit-level=moderate` before installing dependencies; do not use forced upgrades as an automatic repair.

For browser E2E tests in an environment with Node.js and access to the installed panel:

```bash
cd panel-ui
npm ci
npx playwright install chromium
npm run test:e2e
```

Prefer the independent VM runner, `bash tests/test-foundation.sh`, which verifies TLS and uses the installed development certificate for the local browser test. Set `PANEL_E2E_URL` for the target HTTPS URL and `PANEL_E2E_CERT` for the development public certificate if invoking Playwright directly.

## Local development

Run the following commands in separate terminals from the repository root:

```bash
mkdir -p -m 700 "$HOME/.hosting-panel-dev"
go run ./panel-agent/cmd/panel-agent --contracts contracts/agent/v1 --socket "$HOME/.hosting-panel-dev/agent.sock"
```

```bash
go run ./panel-api/cmd/panel-api --dev-http --port 8000 --socket "$HOME/.hosting-panel-dev/agent.sock"
```

```bash
cd panel-ui
npm run dev
```

The development UI is available at `http://127.0.0.1:5173`.

## Repository structure

```text
panel-ui/       React, TypeScript, Vite, Tailwind CSS and Lucide
panel-api/      Unprivileged Go HTTPS API and embedded frontend
panel-agent/    Privileged Go system agent and service drivers
panel-cli/      Go command-line interface
contracts/      API and agent protocol contracts
installer/      Build, installation and deployment scripts
tests/         Independent test scripts
docs/          Architecture, decisions and roadmap
```

## Installed paths

| Path | Purpose |
| --- | --- |
| `/opt/hosting-panel/current/bin/` | API, agent and CLI binaries |
| `/opt/hosting-panel/releases/0.2.0/` | Installed release and build manifest |
| `/etc/hosting-panel/` | Port and TLS configuration |
| `/run/hosting-panel/agent.sock` | Local agent socket (mode 0660) |

Service diagnostics:

```bash
sudo systemctl status hosting-panel-api.service hosting-panel-agent.socket hosting-panel-agent.service --no-pager
sudo journalctl -u hosting-panel-api.service -u hosting-panel-agent.service -n 100 --no-pager
```

## Development roadmap

Phase 0 establishes the foundation. Subsequent phases cover authentication and domains, TLS certificate management, file management, databases, cron and backups, DNS, email, additional web servers and distributions, and production hardening.

The production release process, signed artifacts, reviewed dependency lockfiles and commercial licensing are not finalized.
