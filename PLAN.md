# BlueCloude Panel — Master Plan

Last recorded status: 2026-12-11. This is a living record, not a release certification. Read `AGENT.md` for mandatory engineering rules.

## 1. Product goal and scope

Deliver a lightweight, secure, multi-user hosting panel for Ubuntu 24.04 LTS first, with a path to Debian and AlmaLinux and Nginx/Apache drivers. The panel manages websites, domains, TLS, files, databases, cron, backups, DNS, mail and users. Target a reliable personal deployment first, then a commercial-quality single-server product installable with one command on a supported clean server. Billing and central multi-server management are deferred.

Architecture: React/TypeScript/Vite/Tailwind/Lucide UI, unprivileged Go HTTPS API, separate privileged Go agent, Go CLI, SQLite initially, versioned contracts, independent system drivers and systemd services. The original PHP/Laravel API proposal was superseded by the owner's decision to use Go. Hosted PHP remains supported in later phases.

## 2. Current checkpoint — Phase 0 / v0.2.0 alpha

**Status: Foundation remains OPEN for final acceptance. The owner authorized starting Phase 1.1 implementation in parallel; no authenticated release may be deployed or certified until the open gates pass.**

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
- [x] Root cause of R1/R2 deployment failure confirmed from VM trace and source: sourcing `/etc/os-release` overwrote installer variable `VERSION`, so both the release marker and directory contain `24.04.5 LTS (Noble Numbat)` instead of `0.2.0`. Installed API and agent report `0.2.0`. At that point cross-site navigation returned HTTP 403 (test exit 1). The subsequent release repair resolved both issues, as recorded below.

### Release repair and VM verification (owner-reported)

- [x] Git fast-forward to `1402f5f` on `main`; `bash installer/update.sh` returned 0. The installed marker and current release now use `0.2.0`; the legacy directory was retained.
- [x] UI recovery, API rebuild and deployment succeeded. The prior API binary was retained. Both API and agent report healthy; top-level cross-site navigation returned 200, while cross-site iframe and API access returned 403.
- [x] `sudo bash tests/test-vm.sh` returned 0 after deployment and again after the owner's reconnect. `git status --short` was empty and `systemctl --failed --no-pager` reported zero failed units. The reconnect alone does not establish a reboot; record uptime/boot ID or owner confirmation if needed.
- [x] Git Manager staging fix was reported working by the owner; Git clone/pull workflow is verified.

### Open blockers and pending acceptance

- [x] Independent tests passed on VM at `55bf898847974ea55f1e16c3a082db6d63b9fe45`: Go 1.22.2 race/unit/contract tests and vet; Node v22.24.0/npm 10.9.9; Vitest 3/3; live Chromium E2E 1/1 (dashboard, API, search, theme). `bash tests/test-foundation.sh --install-browser-deps` exited 0. Installed npm lockfile SHA-256: `ee04e46b7011a51199ac69990d86eddd4afce60714745e0dd541b385385c4165`. Owner terminal output is the evidence.
- [x] Public GitHub Actions listing checked on 2026-12-11: Foundation CI #4 at `55bf898` completed successfully (as did the three earlier runs). This CI used the previous fallback dependency installation logic, so a new CI run is required after locking dependencies.
- [x] Owner exported the installed lockfile, verified the recorded SHA-256, committed it, and pulled `ed624d8954c5bcb09882a3c9786850f62fc3ebdf`. The exact lockfile contents were not provided to the development container.
- [x] At `ed624d8`, owner reran VM smoke and independent foundation tests: exit 0 for both; Go race/unit/contract and vet; Vitest 3/3; live Playwright 1/1. Previous public CI verification reported Foundation CI #5 green for that commit.
- [x] **Historical security finding (resolved in workstation audit):** owner ran `npm audit --package-lock-only` and reported three vulnerable packages (one moderate, two critical). The Vitest development dependency tree contains `@vitest/mocker` (GHSA-82fw-gwwq-j7x9, GHSA-qxg6-89mg-rqv8) and `tinypool` (GHSA-5gmw-xhrv-c9v3, GHSA-85c8-ppgw-ccpr). This does not establish a compromise or an exposed production endpoint. Do not run `npm audit fix --force`.
- [x] Owner reported the replacement native Node tests passed 3/3, obsolete Vitest source/config removed, lockfile refreshed without force, `npm audit --package-lock-only` and `npm ci` both reported zero vulnerabilities, and TypeScript/Vite production build succeeded. Installed dependency count dropped from 173 to 138; JS/CSS output names and displayed sizes matched the previous VM build. The security patch commit ID and updated lockfile SHA-256 have not been supplied; new CI and fresh installation remain pending.
- [ ] Verify CI after the security change, review dependency/toolchain security and verify a clean-VM installation from the corrected Git source with the newly committed lockfile. Keep the existing working VM intact.
- [ ] Verify remaining English documentation coverage, including the legacy Persian roadmap. General cross-version update and explicit rollback commands remain pending; the current updater is phase-0-specific.
- [ ] Confirm reboot evidence, review phase security/documentation checklist, and obtain owner acceptance. Create `BlueCloude-v0.2.0-Foundation` checkpoint without deleting the clean Ubuntu checkpoint.

### Additional local verification (not VM acceptance)

- Reconstructed the source from the original v0.2.0 archive, navigation R2 archive and release-fix archive. `go test -race ./...` and `go vet ./...` completed successfully in the development container (Go 1.23.2). This is not a live Git checkout or CI run.
- The acceptance runner is a separate test tool; it does not deploy or change the panel configuration. The browser configuration replaces unrestricted TLS-error suppression with an optional, local-only Chromium SPKI exception for the installed development public key. The live HTTPS certificate is verified independently with curl. Actual Chromium execution on the VM subsequently passed, as recorded above.
- Historical migration fixture checks passed for the known legacy layout, repeated execution, simulated restart failure, unknown marker, conflicting destination and wrong binary version. Real VM update and smoke checks are now also verified as above.

- Strict build/install/CI patch: Bash syntax and CI YAML parsing passed locally; unprivileged build preflight rejected a missing lockfile and mismatched Node version before producing any build output. At the time of that patch, the new clean install and locked CI had not run; the subsequent CI and VM results are recorded above. The actual lockfile is still not available in the development container.

- Security patch local verification: all three migrated Node.js unit tests passed using Node v22.16.0 and npm 10.9.2 against the existing API parser. CI YAML parsed successfully. The actual updated lockfile, fresh npm audit, full UI build, Node v22.24.0 test run and clean VM installation have not yet been verified.

- Phase 1.1.1 development verification: reconstructed checkout (not a verified remote checkout), Go 1.23.2 `go test -race ./...` and `go vet ./...` passed. The tagged integration tests compile with `CGO_ENABLED=0` when selected without executing them. Python SQLite 3.46.1 independently exercised the actual SQL migration, uniqueness/role/login constraints, token length, foreign keys, deletion behavior, transactional DDL rollback, reopen and integrity check successfully. Bash syntax passed. The modernc driver and Go 1.27.5 cannot be downloaded in this development environment (DNS/network unavailable); the Go SQLite integration suite, dependency graph/security review and runtime deployment are not yet verified.

### Phase 1.1.1 — VM integration evidence (owner-reported)

- [x] Source commit `55fc62f2b9248e2f46d39ec2c53b828a381c1be0`: initial download failed because Go attempted an unreachable HTTP proxy. The owner explicitly set both uppercase/lowercase proxy variables to the existing SOCKS5 tunnel and confirmed the toolchain metadata endpoint. The repeated independent storage test returned `STORAGE TEST EXIT CODE: 0`.
- [x] Go 1.27.5, modernc.org/sqlite v1.64.0, module verification, real SQLite fresh/repeat/reopen, constraints, ledger refusal, rollback, concurrent migration, path/file protection, race and vet passed. The test module used `go 1.26.0`; its `go.sum` SHA-256 was `24bf32b0b94b1fd084238b2df1c77a788bc0f503e647e2f6b534ac549d26af8a`. No live files changed. This does not certify dependency security or production storage integration.

### Immediate next step

The owner has authorized Phase 1.1 development while outstanding Foundation acceptance items remain open. Finish the separate clean-install/checkpoint and security/CI gates before release. Do not rerun the Phase 0 hotfix updater merely to test source changes; the deployed Foundation manifest still refers to the previous npm lockfile. Do not overwrite it manually.

**Active increment: Phase 1.1.2 — Argon2id and local administrator bootstrap.** Add strict login/password policy, a fixed and bounded Argon2id profile, atomic first-admin creation and its success audit, and a development-only hidden-input terminal command. The existing identity migration, root module, executable, service units, installer and UI are unchanged. See ADR 0005 for costs, staging, limitations and the independent test gate. `tests/test-identity.sh` builds and exercises the candidate dependencies and command only in an isolated temporary module/state directory. The command must not be installed or invoked on live state at this stage.

Development verification: on the reconstructed checkout (not a live Git checkout), Go 1.23.2 `go test -race ./...` and `go vet ./...` passed, including untagged password policy/PHC parser tests and existing storage tests. `go test -tags sqlite_integration -run '^$' ./panel-api/internal/storage` compiled the tagged storage tests without executing them. Python SQLite independently tested the actual bootstrap SQL for audit rollback, concurrent independent connections and persistence. The Argon2id known-answer fixture was generated independently with argon2-cffi. Bash and embedded Python syntax passed. The network cannot resolve proxy.golang.org in the development container; actual Go Argon2id, modernc integration for this increment, CLI build/PTY test and security review are pending on the VM.

Next: run the independent identity suite on the VM as the regular user through the verified proxy when needed. Record the actual hash timing, direct/transitive dependency versions and checksums, and review vulnerabilities. Then implement session storage, revocation and expiry, bounded global/account login throttling, and security audit policy. Integrate the production dependency lock, service state directory, HTTP and CLI authorization, CSRF, UI and migration-aware deployment before activating an authenticated release. Local administrative recovery and password resets remain planned; no web bootstrap is allowed.

Suggested commit: `feat: add Argon2id credentials and atomic administrator bootstrap`.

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

## 4. Phase 1 breakdown (implementation started; release gated)

Target series: v0.3.x, subject to acceptance.

### 1.1 — Authentication and persistent state

- [ ] SQLite database, migrations, data directory and permissions; future MariaDB compatibility considered. Initial migration/connection layer added and isolated real-driver integration passed at `55fc62f`; root dependency lock, service provisioning and runtime integration remain pending.
- [ ] Secure first-admin bootstrap and Argon2id implemented in isolated development scope; real dependency/CLI test gate pending. Login, logout, session lifecycle, rate limits, secure cookies and CSRF remain planned.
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
- [ ] Go unit tests, race detector, vet, relevant fuzz/contract tests and frontend Node.js unit tests pass; CI verified on the intended commit.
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
| HTTP routing, SQLite driver, migration tooling, queue | `database/sql` and embedded SQL migrations; modernc.org/sqlite v1.64.0 proposed for isolated tests; production lock and toolchain/security review pending (ADR 0004) |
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
