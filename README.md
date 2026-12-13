# BlueCloude Panel

A lightweight, self-hosted web hosting control panel built with Go and React.

**Current checkpoint:** v0.7.0, SQLite schema 13, independent agent 0.2.0. Server and disposable development installations now use separate explicit deployment profiles. The owner reported 42 runnable suites passing at `04c2961`, then 5 PASS, 0 FAIL, 1 BLOCKED in focused storage acceptance at `8c043eb`. Real filesystem quota enforcement and clean independent Ubuntu acceptance remain open. The server profile is a local-access release candidate, not an approved public production release. See [DEVELOPMENT.md](DEVELOPMENT.md) and [ADR 0036](docs/adr/0036-server-deployment-profile.md).

The unprivileged Go HTTPS API embeds a React interface and communicates with a separate privileged Go agent using a Unix socket. SQLite stores identity state outside the release directory. No PHP, Laravel, Composer, Nginx or Apache is required for the panel itself.

## Status and scope

The preview implements first-administrator setup, Argon2id passwords, login/logout, persistent sessions, role enforcement for agent access, CSRF, login throttling, audit events, real account management, role/status changes, password reset/change, bulk session revocation and on-demand host metrics. The header remains visible while scrolling and all workspace pages use the full available width. Custom roles add server-side read grants for monitoring, domain inventory and global audit logs. Administrators can create static `.test` domains and subdomains from Domains. Hosting accounts provide an administrator-configured maximum number of assigned domains; the Hosting accounts page assigns existing sites, and My websites displays only sites assigned to the signed-in user. Existing sites remain administrator-managed until explicitly assigned. This grants no file access or execution rights. Physical account deletion, individual session listing, general tenant management through CLI, additional service management, TOTP and further hardening remain planned. Existing-admin local recovery is implemented in the maintenance increment, pending acceptance. See `PLAN.md` for verified evidence and outstanding acceptance gates. **Keep the panel bound to loopback and access via SSH.**

## Requirements

- Ubuntu Server 24.04 LTS with systemd, sudo and an interactive terminal
- Recommended test VM: 2 vCPUs, 4 GB RAM and 40 GB storage
- Internet access for dependencies; a clean VM checkpoint or backup before deployment
- Reviewed `panel-ui/package-lock.json` in the committed checkout

## Install on a dedicated Ubuntu server (server profile)

Use a clean independent Ubuntu 24.04 LTS system with systemd, cgroup v2 controllers cpu/memory/pids/io, and an ext4 filesystem supporting active user quota for `/home`. WSL stays a development environment. The installer will not format, mount or activate quotas, change SSH/network/firewall settings, or take ownership of an existing hosting stack. Prepare storage separately. Keep the system private and take an independent backup before adding customer data.

As the regular SSH user, install prerequisites and clone the canonical source. Review the intended commit on your workstation; enter its full 40-character hash, not a floating branch name. Do not pipe downloaded scripts into a root shell.

```bash
sudo apt-get install -y git curl ca-certificates quota python3
git clone --branch main https://github.com/Yuozarseiph/bluecloude-panel.git ~/hosting-panel
cd ~/hosting-panel
git log -1 --oneline
git status --short
sudo bash installer/server-preflight.sh
read -r -p 'Reviewed 40-character commit: ' reviewed
sudo bash installer/install.sh --server "$reviewed"
```

Type `INSTALL`, create your administrator locally, and choose the management `.test` hostname. No demonstration site/runtime is created. The existing installer uses pinned Go/Node source builds; signed prebuilt releases are not yet available. Server mode does not imply public DNS, ACME or public web listeners. After successful provisioning:

```bash
bluecloude profile
bluecloude doctor
bluecloude urls
sudo bash installer/server-preflight.sh
```

Use an SSH forward of the configured HTTPS port (default 8443) to the same local port and access `https://localhost:8443/`. Verify the self-signed certificate fingerprint locally before trusting it. Sign in, create your own package/account/local domain, and verify ordinary non-destructive operations. Do not run QA scripts on this installation. The existing `test` commands are blocked by the CLI in server mode, not a sandbox against root running scripts manually. Actual EDQUOT testing belongs on a separate disposable independent Ubuntu environment with equivalent storage.

### Server updates

Keep `/etc/hosting-panel/deployment-profile` root-owned and unchanged. Never change profile by editing the marker. In a maintenance window, preserve independent backups of the entire server and account data, then as the regular user review the target revision and fast-forward explicitly:

```bash
cd ~/hosting-panel
git fetch origin main
read -r -p 'Reviewed 40-character commit: ' reviewed
# Inspect the target, and require it to be on the canonical main history.
git show --stat "$reviewed"
git merge-base --is-ancestor "$reviewed" origin/main && git merge --ff-only "$reviewed" && bluecloude update "$reviewed"
```

The CLI asks for `UPDATE`, not `DEV`, and does not fetch or pull automatically. It requires the exact clean checked-out commit and reruns the read-only server storage preflight before quiescing workers. `bluecloude reconcile` requires the matching installed revision. Failed partial provisioning retains panel/data; use `doctor`, `logs` and the matching `reconcile` path after addressing the specific failure. Do not blindly downgrade a migrated SQLite database; restore an independently verified backup or follow reviewed recovery. Signed release channels and full public production approval are still pending.

The following earlier DEV instructions are for disposable development environments only. Server installations must use the server commands above.

## Operator control center

On the reviewed development checkout, `bash ./bluecloude install` starts installation. Once installed, run `bluecloude` for the numbered Go CLI menu or use `bluecloude doctor`, `bluecloude reconcile`, `bluecloude update` and `bluecloude test backend`. The extended menu includes fixed Linux service management, local administrator reset, backup list/create/restore/delete, read-only account IDs, browser preflight, private reports and scoped logs. Use `bluecloude test all` (menu 23) for the full reviewed development QA manifest, with a private combined terminal/log report and per-suite PASS/FAIL/BLOCKED/MANUAL summary. Independent suites continue after failures; only run in a disposable development environment, not as production sign-off. Recovery guidance and uninstall inventory do not mutate data. Development updates and live QA remain separate; server updates use the reviewed-commit workflow above. See [DEVELOPMENT.md](DEVELOPMENT.md) and [ADR 0027](docs/adr/0027-operator-control-center.md) for the WSL workflow, safety limits, bootstrap and remaining acceptance gates; see also [ADR 0028](docs/adr/0028-operator-maintenance-and-backup-diagnostics.md).

## Fresh installation (disposable Ubuntu 24.04 VM only)

Use a clean committed development checkout; do not install on the working VM.

```bash
sudo env BLUECLOUDE_DEVELOPMENT_VM=1 bash installer/install.sh
```

The installer builds unprivileged with pinned Go 1.27.5 and Node v22.24.0, initializes SQLite schema 13 and asks for the first administrator username and password. Choose a password at least 15 characters long and no more than 256 UTF-8 bytes. The default HTTPS port is 8443. Keep the panel loopback-only.

## Upgrade from v0.5.27 or v0.6.0; refresh v0.7.0 (disposable clone only)

Retain a disposable WordPress fixture and take an independent backup/checkpoint first. From the regular SSH user, on a clean committed development checkout:

```bash
BLUECLOUDE_DEVELOPMENT_VM=1 bash installer/update.sh
```

This path builds the exact commit, verifies artifacts before stopping workers, and takes a cold SQLite snapshot before activating the reviewed schema-13 ledger. A running v0.7.0 rebuilds and deploys a different committed revision without a version bump; the identical revision only reconciles hosting. Refresh retains the previous artifact directory and a cold database backup; use a disposable VM checkpoint before updating. Never overwrite an installed database with an old snapshot as an automatic downgrade. Use the current commands in DEVELOPMENT.md; the historical v0.6.0 runbook documents earlier acceptance fixtures.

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

**This intentionally refuses an unreviewed downgrade.** The release build manifests retain private cold snapshots. A failed v0.5.7 binary activation restores the previous release only if schema v3 can be verified; uncertain state is preserved for reviewed recovery. A failed management-domain setup attempts to restore the previous TLS pair and removes the new domain setting. After successful activation, preserve current state and use a reviewed recovery procedure; never silently restore an older database. A VM checkpoint alone is not a production backup.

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

The separate `bluecloude-preview-nginx.service` runs unprivileged as `www-data`, listens only on `127.0.0.1:8080` and `127.0.0.1:8444`, and serves root-owned generated static pages under `/var/lib/bluecloude-preview-sites/`. The command validates lowercase `.test` names, rejects existing paths, tests the configuration before reload and verifies the actual response; if HTTP site creation fails, its newly created files are removed and the prior configuration is reloaded. A failure during subsequent TLS reconciliation retains successfully created HTTP files for diagnosis. Setup is automatic and repeatable when the installed configuration is unchanged; it refuses to overwrite an unknown existing unit or configuration. Static site creation does not grant uploads, arbitrary configuration editing, deletion or runtime access. The optional fixed PHP route below is separate. A site is shown in Domains as **configured**, not healthy. Stop the optional preview with `sudo systemctl disable --now bluecloude-preview-nginx.service` (retains files). The static preview data remains independent of API release state.

For a browser check use SSH local forwards for ports 8080 and 8444 and a local development hosts-file entry mapping your chosen `.test` domain to `127.0.0.1`. The site certificates are local self-signed certificates, not publicly trusted. Verify the certificate fingerprint before trusting it. Public DNS/ACME is Phase 2; Apache driver and installer selection remain Phase 8. The control panel runs independently of the hosted web server. Do not expose any preview listener publicly.

All panel controls must follow the common theme; field validation appears beneath the relevant input and confirmation stays in the application. Browser TLS warnings are outside application control.

## Roles and permissions

The Users page keeps built-in Administrator and User choices and a keyboard-accessible shared role dropdown. The Roles and permissions section creates, edits and deletes custom role definitions and assigns them through the account form. Grants are explicitly allowlisted: read monitoring, read all local preview domains, read global audit log. Only the built-in Administrator can manage accounts/roles or request privileged operations. A role update revokes all assigned sessions; deleting an assigned role is rejected. Reassign or disable and reassign users before deleting a role. No arbitrary permission strings, wildcard grants or privilege inheritance are supported. Schema migration 0002 adds role definitions/assignments without replacing identity rows. More permissions will be added alongside the corresponding real features.

Run `bash tests/test-auth-live.sh` separately after update. The live test exercises role grants/revocation, denied root operations, custom dropdown keyboard behavior and real browser site creation; it retains generated static test domains and disabled synthetic accounts for audit. The final Nginx check verifies all configured preview sites over HTTP and HTTPS. A mismatched source checkout runs the UI/auth tests from the recorded deployed commit automatically. The worker and v0.5.2 production build passed on Ubuntu; v0.5.3 installed acceptance passed; v0.5.4 acceptance passed; v0.5.5 acceptance is operator-reported as passing; v0.5.6 acceptance passed; v0.5.7 acceptance is pending.

## Production milestone

See `docs/production-roadmap.md` for the first production acceptance scope and later cPanel/WHM-class feature inventory. This version remains loopback-only. Public DNS, trusted ACME, OS-level account/site ownership, per-tenant PHP-FPM pools, file/database services, backups and production security are not yet implemented.

## Hosting accounts (v0.5.2)

Upgrade from v0.5.1 using `installer/update.sh` from a committed checkout. Take a VM checkpoint first. The installer preserves a cold root-only SQLite backup before schema v3. Failed activation is rolled back only if schema v2 remains; if v3 may have committed the new API is stopped and state retained for reviewed recovery. A successful migration cannot be automatically downgraded.

1. Create a panel user using Users.
2. In Hosting accounts, optionally create a named package with a maximum website count (1–100). Configure the existing username with a package or a custom limit. Package updates propagate to all linked accounts; deleting an assigned package is blocked.
3. Create a static website in Domains, then assign it using the custom website and owner dropdowns.
4. Sign in as the user and open My websites. The user sees only their assigned domains, not administrative hosting metadata. Explicit global domain-inventory read grants from custom roles remain separate.
5. Unassign sites to return them to the administrator pool. Set the unused account's maximum to zero to remove hosting metadata without deleting the user.

Domain quotas constrain assignment, not storage or bandwidth; tenant filesystem writes, tenant PHP execution and self-service creation remain unavailable. Do not expose this preview publicly. Test separately with `bash tests/test-sessions.sh` and `bash tests/test-auth-live.sh`.


## Local PHP-FPM pilot (v0.5.3)

Install and update automatically install Ubuntu 24.04's `php8.3-fpm` package if absent, suppressing startup of the newly installed distribution service, and ask which existing local hosted domain should receive the pilot. The default is the parent of the management hostname if it is an existing website. Existing managed PHP routes are reconciled on later updates; an explicit disable is retained. The panel and the static hosting root remain independent. Package installation or runtime failure does not erase the existing website, its certificate or SQLite state.

For the selected domain, the installer provisions a unique non-login Linux system user, a private root-managed code directory and a separate unprivileged PHP-FPM service with a Unix socket ACL for the Nginx identity only. The fixed `/runtime.php` route executes a small read-only diagnostic PHP program through FPM over the existing local HTTP and verified local HTTPS listeners. All other PHP paths and POST requests remain denied. The program reports the real runtime version, SAPI, effective UID and whether protected paths appear readable. The route is a local acceptance probe, not an arbitrary PHP application deployment interface.

The pilot unit requests `CPUQuota=50%` (half of one CPU core), `MemoryMax=128M`, `TasksMax=8`, private network and temporary directories, no capabilities, read-only host filesystem, and inaccessible panel state/config/agent paths. FPM uses two on-demand children, 64 MiB script memory limit and a bounded request timeout. These are **per-site pilot policy values, not hosting-package or tenant-account quotas**. Live cgroup files and process privileges are checked by `tests/test-php-live.sh`; the browser shows only whether the fixed PHP route is configured, not health or resource usage.

Root operator commands (existing local site only):

```bash
sudo bash installer/provision-php-preview.sh status
sudo bash installer/provision-php-preview.sh enable another.test
sudo bash installer/provision-php-preview.sh disable another.test
```

The status command reports real systemd CPU usage counters, memory and task counts. Disable restores the previous static virtual hosts and stops the corresponding service; it preserves the identity and root-owned runtime files for a later explicit enable. A failed operation attempts to restore prior vhosts and removes only newly created artifacts. If power loss interrupts the multi-file transaction, mismatches fail closed and require reviewed reconciliation; do not overwrite unknown config. No public listeners, writable tenant content, database connectivity, arbitrary PHP code, account-level cgroups, hard disk quotas or PHP-version selector are enabled. See `docs/resource-limits.md` for the full quota inventory and ADR 0014 for the boundary.

Run the real acceptance separately after update:

```bash
bash tests/test-auth-live.sh
```

This also runs the root-only `tests/test-php-live.sh` against the actual installed service, checking PHP-FPM over HTTP and HTTPS, effective UID, socket/key/code access, private network namespace, cgroup limits and denied requests. For explicit two-runtime peer tests, enable a second existing development site with the operator command and repeat `sudo bash tests/test-php-live.sh`. The independent `tests/test-php-config.sh` uses actual PHP CLI and Nginx, but is not FPM or systemd acceptance. No tests run as part of the build.

## Runtime statistics (v0.5.4)

Open Hosting accounts (administrator) or My websites (personal). The Runtime statistics section reads CPU rate over a roughly 250 ms sample, cgroup memory, tasks and the three local cgroup caps from the actual Linux kernel, plus cumulative throttled-period, OOM-kill and task-limit-hit counters. Optional I/O throughput and IOPS are computed from block-device counter deltas when available, not an I/O quota. Refresh manually. In the 0.6.0 development candidate, compare desired CPU/memory/task limits with account slice readback, including idle accounts. A matching status for active routed PHP also requires each expected runtime in its account cgroup. Native and legacy dynamic account PHP domains share a service; their per-domain usage is not separately measured. The account slice is sampled once, not multiplied by its domains. Missing controllers, missing membership, mismatched caps and transition states are explicit. The sum of per-site limits is **not** an enforced account or package quota. The account-slice readback is local, not a measurement of ancestor limits, disk quotas, database, Nginx or network usage. No new privileges or tenant code access are granted.

The full live acceptance creates a distinct QA website, enables its PHP pilot, verifies peer access denial and scoped statistics with two runtimes, then disables the QA runtime. Its static site, dedicated identity and operator-owned runtime files remain for audit/reuse. The existing browser test also retains a generated static site. Review QA inventory periodically; this is not a production cleanup/termination mechanism. A PHP runtime must already be active before acceptance.


## Static website files (v0.5.5)

As an Administrator, open **File Manager → Static website files** (in v0.5.5 this was under Domains). Create a local `.test` domain or select an existing one. Choose a ZIP whose root contains a nonempty `index.html`, then confirm **Publish ZIP**. The server checks the archive, atomically replaces the whole static document root, and verifies the index on HTTP and local certificate-verified HTTPS. The file list and byte count describe actual static files; this is not a disk quota. Choose **Restore previous version** to exchange the live tree with the previous snapshot. Each successful new publication replaces the older snapshot; this is not a production backup service. PHP's fixed `/runtime.php` remains unchanged.

The archive limits are 8 MiB compressed, 8 MiB per file, 32 MiB expanded, 256 archive entries, 1,024 filesystem objects and eight path components. Names are ASCII letters/digits/dot/underscore/hyphen, with an alphanumeric first character in every component and lowercase allowlisted extensions (`html`, `css`, `js`, `png`, `jpg`, `jpeg`, `gif`, `webp`, `ico`, `svg`, `woff`, `woff2`, `txt`). No parent wrapper folder, hidden files, PHP, ZIP inside ZIP, special files, links, or arbitrary server configuration. Only same-origin assets and external-to-document local scripts are supported (inline scripts, remote assets, and form submissions are blocked by the preview CSP). Do not upload secrets, even as HTML, JS or text. The website remains loopback-only; for Windows access use the existing `Panel-Website-Access.bat` for the chosen domain and keep its SSH tunnel open. The local certificate is self-signed.

Upgrading expands the old known vhost templates to allow static assets. Existing legacy document roots must contain only the original managed `index.html`; unknown files or vhosts stop reconciliation for review instead of becoming public silently. Existing PHP pilot routes and certificates are preserved. No new SQLite migration. Take a VM checkpoint first. A failed operation attempts to exchange the old root back; if a process or power interruption leaves `.pending-*` in `/var/lib/bluecloude-preview-sites/.bluecloude-backups`, stop publication and inspect both trees with the operator. Do not delete the pending path or restore an old database automatically. Private rollback trees are root-only; they are not served. Use `sudo journalctl -u 'bluecloude-static-publish@*.service' -n 100 --no-pager` for diagnostics.

Independent tests: `python3 -B tests/test-static-publish.py`, `bash tests/test-preview-nginx.sh` (non-root), `go test -race ./...`, `go vet ./...`. Installed acceptance: `bash tests/test-auth-live.sh` separately after update. The API and browser tests upload and restore a synthetic QA bundle, never an operator's existing website. The full tenant File Manager, arbitrary PHP execution, per-account resource caps, databases and public hosting remain pending.

## Static File Manager (v0.5.6)

In v0.5.6, the workflow was **Domains → Static website files → File Manager** (now the standalone File Manager page), select a website and enter a relative new or destination path such as `assets/logo.png`. Select a listed item for download, UTF-8 editing, copy, move/rename or deletion. Create parent folders first. Upload can create or explicitly replace a file after confirmation; create an empty file with New file. Search filters paths locally. Every edit stages a private copy of the bounded static tree, validates it and exchanges it atomically, verifies the index through HTTP and local HTTPS, and retains the preceding tree. Restore previous version swaps these trees (one snapshot only). Root `index.html` must always remain nonempty; it cannot be deleted or moved. Folder deletion is recursive after confirmation. A stale manifest revision returns a conflict; refresh and reopen the editor rather than overwriting another operator's changes.

Individual upload/download limit: 1 MiB; UTF-8 text editor: 256 KiB. Existing ZIP limits remain unchanged. Files above the individual limit may still be managed as part of ZIP publication (and copied, moved or deleted within existing limits). Read operations require an administrator, same origin and CSRF, and return encoded bytes, never HTML rendered in the panel. File mutations are audited; the worker logs operation/domain, not file contents. All static files remain root-owned and non-writable by tenants. This release adds no tenant file access, PHP source upload, account-level cgroups, real storage quota, trash history, file permissions UI, or public hosting. No database or systemd unit changes. Keep the existing loopback/SSH configuration.

Independent tests: `python3 -B tests/test-static-publish.py`, `bash tests/test-preview-nginx.sh` as a regular user, `go test -race ./...`, `go vet ./...`. Installed acceptance separately: `bash tests/test-auth-live.sh`. The new live and browser cases operate only on generated QA domains and exercise authorization, revision rejection, file CRUD and restoration. Operator sites remain untouched by the tests.

## Standalone File Manager (v0.5.7)

Open **File Manager** in the sidebar (Administrator). The Domains page now contains domain management only. Choose a site, browse the folder tree or breadcrumbs, select files with the custom checkboxes, upload multiple files or drag them into the current folder, edit UTF-8 text, copy/move/rename/delete, extract a ZIP into an existing folder or download a selection as a ZIP. Batch mutations are atomic and retain one previous root. ZIP extract rejects existing file collisions; full Publish ZIP remains an explicit replacement of the website. Refresh before retrying stale revisions. Up to 16 selected items, 1 MiB total per upload batch or extract ZIP, 8 MiB per single download/ZIP export, 256 KiB for the text editor. Export preserves relative root paths; ZIP entry count is bounded to 256. Existing document-root limits still apply. The shared light/dark theme increases text, table heading, input and accent contrast without altering the panel layout.

This remains an administrator-only static document-root manager; user filesystem ownership, hidden files, arbitrary PHP, SFTP, quota enforcement and full backup history are not enabled. No schema or unit changes.

### v0.5.8 — File Manager navigation and code editor

Upgrade from v0.5.7 with `installer/update.sh`; acceptance remains separate (`tests/test-auth-live.sh`). The File Manager now has a right-click menu (also Shift+F10 or the row actions button), expandable folders, Back/Forward, an editable folder address, destination folder picker, and Show hidden files. Double-click supported text files to open the independent full-screen code editor. Ctrl+S saves and closes; Ctrl+F opens literal Find/Replace. The editor includes line numbers, go to line, Tab indentation, undo/redo and font zoom. Files above 40,000 characters use plain text rather than syntax coloring; the 256 KiB editor limit remains. Mixed line endings normalize to LF on save.

The exact hidden regular filenames `.htaccess`, `.gitignore`, `.editorconfig` and `.user.ini` may be stored, edited, included in ZIPs and restored. Nginx neither serves nor interprets those files; the existing PHP pilot uses an independent root. Apache rewrite rules do not take effect. Other hidden files (including `.env` and `.htpasswd`), hidden directories, PHP and links are still refused. This narrowly supersedes earlier hidden-file prohibitions. No changes to Nginx templates, SQLite schema, permissions or site roots. Administrator only, local development preview.

### v0.5.9 — Customer File Manager
Administrators retain the existing File Manager. Assigned hosting users now see only their own websites and can publish static ZIPs, browse, download and edit allowed files through `/api/v1/account/files` endpoints. Previous versions remain administrator-only to prevent cross-owner snapshot disclosure. Assignment transfers access to current website content: review it first. This release retains the static safety limits and does not allow arbitrary PHP code or shell access.

Upgrade from v0.5.8 using `installer/update.sh`. Run `tests/test-auth-live.sh` separately. For a stronger concurrency regression, set `BLUECLOUDE_STRESS=1` on that test command. The suite creates disposable QA sites and disables synthetic accounts for audit; QA sites are retained and count toward the preview inventory. A successful test is not a production load benchmark.

### v0.5.10 account-first File Manager
Administrators enter a hosting account or Administrator websites; other users start in their own managed website-folder view. Open a folder to manage its files. Website tools contains bulk publication; administrator-only restore remains restricted. The actual document root remains visible in Domains. This release does not move files to Linux account homes or enable custom document roots. See ADR 0021. Upgrades from 0.5.7, 0.5.8 and 0.5.9 use the unchanged schema v3 ledger and a cold backup. All required release markers are committed; the old preparation BAT/script is retired. Run the updater directly and the live tests separately.

### v0.5.11 — Hidden files and folders
The File Manager accepts safe dotfiles such as `.env`, `.env.local`, `.htaccess`, `.htpasswd`, and hidden folders such as `.git` or `.config`. Files under a hidden path may be extensionless. PHP and special objects remain prohibited; publicly served files still require a supported static extension. Newly staged private files use mode 0600 and private folders 0700, owned by the root worker. Existing approved metadata at 0644 remains compatible until staged edits tighten its mode. Hidden paths are denied by the existing Nginx route allowlist and are not interpreted by PHP or Apache. Copy/move from hidden to public paths is refused. Use Show hidden files to browse private entries; creating or uploading hidden content reveals it automatically. Authenticated ZIP downloads and administrator snapshots may contain secrets; review and rotate secrets before domain ownership transfer, which transfers current files. No Linux account-home migration, dynamic PHP or additional package quota is implemented. Use the normal updater from v0.5.7 through v0.5.10 and run acceptance separately. Older releases do not support the new private trees; do not downgrade manually.

### v0.5.27 security candidate

Existing owned, non-preview static domains may be explicitly switched to account PHP using **Enable PHP** in Hosting accounts / My websites. Choose a safe relative document root; old static content stays in its previous storage. Existing migrated static roots and fixed PHP preview sites require a separate conversion. Dynamic routing is preserved during update; the 204 runtime route tests Nginx routing only. See ADR 0023 and PLAN.md for remaining limitations. After an independent build/update, run `sudo python3 -I -B tests/test-dynamic-security.py` and the existing VM acceptance suites. Public hosting is not yet approved.

### Target v0.6.0 development checkpoint — not release-ready

Native account domains add a desired-state database and privileged route journal,
with a separate owner/admin UI, safe local `.test` routes, primary/root selection,
static/PHP mode switching, suspend/resume, removal retaining content,
automatic recovery of stale pending generations and explicit failed-operation retry. The Make primary action atomically replaces the primary designation among active native domains, preserving both document roots and route generations. Accounts with legacy routes or unresolved operations cannot use that action. When the last native PHP route is suspended, deleted or switched to static, its account runtime is stopped and disabled if no other native or legacy route depends on it. Existing previews are preserved. This is a source checkpoint on the path
to the complete account/domain management gate, not a released upgrade. The
remaining work and evidence are recorded in PLAN.md. Do not run install/update
on the working VM. A disposable clone can opt in using
`BLUECLOUDE_DEVELOPMENT_VM=1` after a snapshot; acceptance is still required.

### Native account suspension (development candidate)

The administrator Hosting accounts table supports durable Suspend hosting / Resume hosting / Retry hosting operation for enabled regular-user accounts with native managed routes only and no databases. Login and Home File Manager access are blocked immediately; routes converge asynchronously through the existing generation-checked worker. Resume restores only the originally active domains. Mixed legacy, custom-role and database-bearing accounts are intentionally unsupported. This is not completion of the v0.6.0 or v0.7.0 release gates. See [ADR 0025](docs/adr/0025-native-account-suspension.md).

Resource Statistics supports on-demand tenant home storage measurement (logical bytes, allocated bytes and inodes). This is readback, not kernel quota enforcement. Database and backup sizes are excluded. The bounded scan may be unavailable for very large or concurrently changing homes. See DEVELOPMENT.md for QA and production limitations.

For locally hosted applications, newly created/rotated MariaDB credentials advertise `localhost` (Unix socket `/run/mysqld/mysqld.sock`); use that host in PHP/WordPress, particularly on WSL with a Windows database. The Linux loopback TCP listener and existing database credentials remain unchanged. `bluecloude test hosting` runs the focused sixteen-suite hosting regression with a private report; use `bluecloude test all` for the complete development QA manifest. See ADR 0031 for the transport and backup identity decision and unverified live gates.


Aggregate development QA (`bluecloude test all` or `bluecloude test hosting`) now prompts for panel administrator credentials once per invocation. The verification login uses the real local TLS API and is logged out before the independent live tests. A private one-shot socket handoff avoids repeated prompts without persistent password caching or disabling login throttling. Linux sudo/dependency confirmations are separate. See DEVELOPMENT.md and ADR 0032; full account backup live acceptance is still open.


### Hosting-core acceptance candidate (schema 13)
The development release marker remains 0.7.0. Schema 13 records pending termination durably, and storage statistics verify kernel user quotas against the configured account values. Unsupported or unverified quotas are reported explicitly. Review PLAN.md and DEVELOPMENT.md, take an independent snapshot before updating, and run `bluecloude update` and `bluecloude test all` separately on a disposable environment. This is not a production release.


### Schema 13 acceptance follow-up
The focused `bluecloude test hosting` now also covers native domains/resources, managed-route journal, lifecycle, File Manager and batch recovery. Valid native peer routes are verified with their own journal before legacy PHP conversion. Run `bluecloude test all` for the full development QA result. Full account archive download/restore, the remaining live regressions, actual filesystem quota enforcement and production gates are not yet accepted. See PLAN.md.

### Storage acceptance after the 04c2961 WSL checkpoint

The owner reported 42 PASS, no failed or blocked suites on the matching 04c2961 WSL development install. The full account backup/restore and native PHP/WordPress regressions passed. The old temporary storage accounting fixture intentionally reports no kernel quota; its result is not the installed filesystem's quota status. See PLAN.md and ADR 0035 for the limits of this evidence.

After a reviewed update, use `bluecloude test storage` (menu 25) for six focused checks: Doctor, storage/config regression, storage probe regression, temporary storage accounting, actual kernel disk/inode enforcement, and automatic native active-root verification. The aggregate still prompts for credentials only once. The native root check creates a disposable account/domain, changes its root, verifies exact HTTP/TLS content and terminates that fixture via the API. Existing domains are not chosen automatically. `bluecloude test hosting` covers 20 reviewed suites; `bluecloude test all` contains 45 runnable and three historical MANUAL entries. Run on a disposable install only, never on production.

The actual quota gate requires a supported, operator-prepared user-quota-enabled hosting filesystem, installed quota tools, and sufficient capacity. It compares the fresh account's configured 64 MiB/500 inode quota with kernel/API readback and demands actual EDQUOT from confined unprivileged writes/allocations. No automatic filesystem setup, remount, fstab or Windows changes are performed. An unavailable prerequisite produces BLOCKED (nonzero aggregate), not PASS. A read-only diagnosis is `findmnt -T /home -o TARGET,FSTYPE,OPTIONS`; if the quota tools are absent or quota is off, prepare a supported independent disposable Ubuntu VM before the production-like quota gate. See ADR 0035. The previous parameterized legacy root probe remains available to operators who explicitly select their own disposable domain. Full pinned build and live QA of this increment remain required after deployment; this is not production acceptance.

### Storage QA prerequisite and protected home
On a disposable Ubuntu development installation, if the storage QA preflight reports missing quota tools, install the `quota` package explicitly. This alone does not establish active quota enforcement on the hosting filesystem. Do not remount or enable quotas automatically; a supported, prepared hosting mount is required for actual EDQUOT acceptance. `bluecloude test storage` distinguishes a blocked prerequisite from a test failure. The root-owned account home is not tenant-writable: top-level document roots are created by the native domain configuration worker, while the File Manager operates inside tenant-owned directories. A top-level mkdir returns `protected_path`. The native root acceptance probe verifies that denial before switching to a new root.
