# BlueCloude Panel — Master Plan

Last recorded status: 2026-12-11. This is a living record, not a release certification. Read `AGENT.md` for mandatory engineering rules.

## 1. Product goal and scope

Deliver a lightweight, secure, multi-user hosting panel for Ubuntu 24.04 LTS first, with a path to Debian and AlmaLinux and Nginx/Apache drivers. The panel manages websites, domains, TLS, files, databases, cron, backups, DNS, mail and users. Target a reliable personal deployment first, then a commercial-quality single-server product installable with one command on a supported clean server. Billing and central multi-server management are deferred.

Architecture: React/TypeScript/Vite/Tailwind/Lucide UI, unprivileged Go HTTPS API, separate privileged Go agent, Go CLI, SQLite initially, versioned contracts, independent system drivers and systemd services. The original PHP/Laravel API proposal was superseded by the owner's decision to use Go. Hosted PHP remains supported in later phases.

## 2. Current checkpoint — Phase 0 / v0.2.0 alpha

**Status: OPEN. Do not start Phase 1 implementation before the foundation acceptance gate.**

### Verified from the owner's reported terminal output

- [x] Ubuntu installed and updated; UFW and AppArmor active; no failed systemd units at baseline.
- [x] Hyper-V internal management switch with fixed private guest address; SSH connection confirmed, DHCP internet NIC retained.
- [x] HTTPS access to GitHub, Go and npm and successful APT update; optional SOCKS5 tunnel tested using curl. ICMP internet ping failed in this environment, but HTTPS worked.
- [x] Clean checkpoint `Ubuntu-24.04-Clean-Base` created and listed in Hyper-V.
- [x] Initial v0.2.0 installation on VM: Go 1.22 toolchain, Node 22, npm install and Vite production build completed.
- [x] Running API and agent, systemd socket activation, HTTPS listener restricted to `127.0.0.1:8443`, health and ping returned OK. Agent reported version `0.2.0`.
- [x] VM smoke checks passed before the cross-site regression test was added. Later trace verified socket ownership/mode, non-root API, root agent, unprivileged socket denial, sensitive path 404s and CLI status.
- [x] Owner confirmed dashboard opens by entering the address directly. The self-signed development certificate warning is expected; certificate trust for public usage is not finished.
- [x] GitHub initial push succeeded: `1e1fcbc`, `feat: initialize BlueCloude Panel Go foundation`, branch `main`. Owner's staged listing included the navigation hotfix R2 files. No live remote inspection is claimed here.

- [x] VM cloned the GitHub repository and switched to the Git checkout with the old ZIP source retained. Owner reported clean `main` at `c1dd299` (`Hello World`), tracking `origin/main`, with AGENT.md and PLAN.md present.
- [x] Root cause of R1/R2 deployment failure confirmed from VM trace and source: sourcing `/etc/os-release` overwrote installer variable `VERSION`, so both the release marker and directory contain `24.04.5 LTS (Noble Numbat)` instead of `0.2.0`. Installed API and agent report `0.2.0`. Cross-site navigation remains HTTP 403 (test exit 1).

### Open blockers and pending acceptance

- [ ] The R1 hotfix script exited silently. Latest observed VM security test still failed: cross-site top-level UI navigation returned 403 instead of 200 (`TEST EXIT CODE: 1`). R2 source was delivered and appears in the initial Git commit; successful deployment on VM is NOT yet confirmed.
- [ ] Git Manager v1.0 staging failed because an explicitly excluded path was already ignored. R2 workstation tool changes staging to `git add -A -- .`; the exact error and fix were reproduced in a temporary Git repository. Owner reported the fix worked; the next commit is present on the VM. Full menu execution remains unverified.
- [ ] Verify remaining English documentation coverage. Root engineering/plan documents were confirmed present in the Git checkout; older Persian documentation, including the legacy roadmap, still needs English translation and reconciliation with this plan.
- [ ] Apply the release metadata fix via `bash installer/update.sh` as the regular user; record its exit code. This phase-0-only entry point migrates the known legacy directory and marker, then invokes R2. Migration retains the original directory; R2 retains the previous API binary. The two steps have separate rollback boundaries. A general updater and explicit rollback command remain pending. Do not reinstall or disable security checks to bypass failures.
- [ ] Run `sudo bash tests/test-vm.sh` and record exit code 0; require external top-level UI navigation 200, cross-site iframe and API access 403, along with existing smoke checks. Browser navigation is not the same as a complete E2E run.
- [ ] Run independent Go/unit/contract/security tests, frontend Vitest and Playwright E2E on the current Git revision. Earlier assistant-reported local Go/race/vet checks are not a substitute for reproducible evidence on this revision.
- [ ] Verify CI, review and commit generated dependency lockfiles; ensure deterministic build and a successful clean-VM installation from the Git source. Verify supported toolchain versions and dependency security.
- [ ] Reboot VM; verify SSH, HTTPS, API, agent, socket activation, firewall and smoke tests again. Review security checklist and phase documentation. Create a Phase 0 checkpoint after acceptance.

### Release repair verification (local, not VM acceptance)

- Installer release variable changed to `PANEL_RELEASE_VERSION`; shell syntax checks passed for all changed scripts.
- Migration fixture checks passed in a temporary filesystem with mocked systemd, curl and runuser: known legacy layout migrates, repeated execution is a no-op, simulated restart failure restores the original marker and symlink, unknown marker / conflicting target / wrong installed binary version are rejected. The certificate and original release are preserved in these fixtures.
- Real migration, deployment and full smoke checks on the Ubuntu VM remain pending. Migration and R2 have separate rollback boundaries; a successful metadata migration remains applied if the later hotfix fails. No general cross-version upgrade or explicit rollback command is delivered yet.

### Immediate next step

Extract the release metadata fix into the Windows checkout, review, commit, push and pull on the VM. Run `bash installer/update.sh` and separately `sudo bash tests/test-vm.sh`. Verify marker, current symlink and all navigation checks. Do not claim Phase 0 complete until the exit codes and remaining gate checks are verified.

Suggested commit: `fix: repair phase zero release metadata and update flow`.

## 3. Roadmap and phase gates

All phases below are planned unless explicitly recorded as accepted. Version numbers after v0.2.0 are provisional; do not use them to imply features have shipped.

| Phase | Deliverables | Acceptance evidence |
| --- | --- | --- |
| 0 — Foundation | Monorepo, CI, contracts, ping agent, Go HTTPS API, embedded React UI, initial installer, ADRs | Clean Ubuntu installation, UI/API/agent connectivity, negative security tests, independent tests and CI green; reboot verified |
| 1 — Core, authentication, users and domains | SQLite, login/logout, admin and user RBAC, dashboard, user management, domains/subdomains/redirects, Nginx and per-site Linux user/PHP-FPM pool | Unauthorized access denied; real sites served; deletion cleans owned resources; failure rollback and multi-user isolation tested |
| 2 — SSL | ACME/Let's Encrypt issuance, renewal, HTTPS redirects, status; separate panel TLS trust/config plan | Valid certificate issued and renewal dry-run succeeds on a real test domain |
| 3 — Files | Browse, upload/download, edit, permissions, archive/extract | Users confined to their authorized roots; traversal, symlink and archive escape tests pass |
| 4 — Databases | MariaDB and PostgreSQL creation/deletion, per-database users, site linkage and basic administration | Real site connects with least privilege; isolation and confirmed deletion tested |
| 5 — Cron and backups | Per-user scheduled jobs, scheduled file/database backups, restore, encryption and retention | Restore to a clean VM and verify working site and database; cron isolation tested |
| 6 — DNS | Independent DNS driver, A/AAAA/CNAME/MX/TXT records | Real authoritative queries return configured records; validation and rollback verified |
| 7 — Email | Domains/mailboxes, SMTP/IMAP, SPF/DKIM/DMARC and anti-spam | Real send/receive, authentication and relay protection tests; delivery evidence on suitable public IP/domain (inbox placement is not guaranteed) |
| 8 — Apache and distributions | Apache driver, Debian and AlmaLinux OS drivers, compatibility CI | Phases 1–5 pass on supported web server/distribution combinations |
| 9 — Hardening and release | One-command install, signed updates, rollback/uninstall, cgroups v2, reseller role, API tokens, TOTP, final security review and licensing decision | Verified clean-server installation, upgrade and rollback; independent security review with no unresolved release-blocking findings |

Four delivery waves: Foundation & core (0–1); hosting essentials (2–5); network services (6–7); portability & commercial readiness (8–9). Each wave must pass its exit gate before the next. Each individual phase also requires its own acceptance gate. Public release requires authentication, TLS trust, TOTP and hardening; features alone do not authorize public exposure.

## 4. Phase 1 breakdown (next, after Phase 0 acceptance)

Target series: v0.3.x, subject to acceptance.

### 1.1 — Authentication and persistent state

- [ ] SQLite database, migrations, data directory and permissions; future MariaDB compatibility considered.
- [ ] Secure first-admin bootstrap (no default password or password in source); login, logout and session lifecycle, Argon2id hashing, rate limits, secure cookies and CSRF.
- [ ] Authentication UI matching existing design, i18n and access controls; unauthenticated API requests denied except explicitly public endpoints.
- [ ] Test persistence across restart, login failure, session fixation/rotation, expiry, logout, CSRF, origin checks, bootstrap reuse and concurrent requests.
- [ ] Deployment/rollback plan preserves existing settings and data. A general updater with atomic release switching and safe migration compatibility is needed before routine upgrades.

### 1.2 — User management and RBAC

- [ ] Admin/user roles with server-side authorization, user CRUD, password reset/change, disable accounts and session revocation.
- [ ] Ownership enforcement and audit log; role escalation and cross-user negative tests.

### 1.3 — Server monitoring

- [ ] Real CPU, RAM, disk, network, uptime and service status; sensible bounded refresh and error states.
- [ ] Test permissions, sampling accuracy, missing services and resource cost. No invented operational data.

### 1.4 — Domain and site management

- [ ] Domain, subdomain, redirect CRUD; independent Nginx, PHP-FPM and OS-user drivers.
- [ ] Per-site system user, document root, isolated pool, permissions and safe config validation/reload.
- [ ] Idempotent provisioning, ownership, audit, locking, rollback and reconciliation; deletion confirmation by name.
- [ ] Verify real HTTP/PHP pages, two-user isolation, malicious inputs, failed provisioning and deletion cleanup on VM.

## 5. Definition of done (every phase)

- [ ] Requirements and API/agent contracts implemented; no unapproved architectural drift.
- [ ] Go unit tests, race detector, vet, relevant fuzz/contract tests and frontend Vitest pass; CI verified on the intended commit.
- [ ] Real service integration tests and Playwright E2E pass in a supported environment; clean installation and reboot verified.
- [ ] Security review closes release-blocking issues; least privilege, ownership, rollback and negative cases tested.
- [ ] Install/update/rollback behavior verified; config, data and unrelated system services preserved. Removal cleans only owned artifacts.
- [ ] Documentation, ADRs, dependency locks and test evidence updated in English; builds and tests remain separate.
- [ ] Owner accepts phase; checkpoint or backup created as appropriate. Record version and Git revision before advancing.

## 6. Open architecture decisions

| Topic | Decision / timing |
| --- | --- |
| API / agent language | Go / Go, separate processes — confirmed |
| UI | React + TypeScript + Vite + Tailwind + Lucide — confirmed |
| Panel data | SQLite first, migration path to MariaDB — planned in 1.1 |
| Panel HTTPS port | 8443 by default, configurable — implemented in phase 0 |
| HTTP routing, SQLite driver, migration tooling, queue | Select reviewed dependencies when needed; record ADRs in phase 1 |
| Web server | Nginx first; Apache independent driver in phase 8 |
| ACME | Certbot or lego; choose in phase 2 |
| DNS | PowerDNS or BIND; choose in phase 6 |
| Mail | Postfix + Dovecot + Rspamd proposed; finalize in phase 7 |
| Licensing / signed release channel | Decide commercial licensing before phase 8; signed releases and production security before publication |

## 7. Progress record template

Append/update after each verified change. Do not replace historical failures with unverified success.

```text
Date:
Phase / version:
Git commit:
Change summary:
Tests actually run (command, environment, exit code):
Deployment verification:
Known issues / untested scope:
Owner acceptance:
Next action:
```
