# BlueCloude Panel — Master Plan

Last recorded status: 2026-12-11. This is a living record, not a release certification. Read `AGENT.md` for mandatory engineering rules.

## 1. Product goal and scope

Deliver a lightweight, secure, multi-user hosting panel for Ubuntu 24.04 LTS first, with a path to Debian and AlmaLinux and Nginx/Apache drivers. The panel manages websites, domains, TLS, files, databases, cron, backups, DNS, mail and users. Target a reliable personal deployment first, then a commercial-quality single-server product installable with one command on a supported clean server. Billing and central multi-server management are deferred.

Architecture: React/TypeScript/Vite/Tailwind/Lucide UI, unprivileged Go HTTPS API, separate privileged Go agent, Go CLI, SQLite initially, versioned contracts, independent system drivers and systemd services. The original PHP/Laravel API proposal was superseded by the owner's decision to use Go. Hosted PHP remains supported in later phases.

## 2. Current checkpoint — Phase 0 / v0.2.0 alpha

**Status: Foundation remains OPEN for final acceptance. The owner authorized starting Phase 1.1 implementation in parallel; the owner has authorized an integrated authenticated preview on the existing isolated development VM. Public exposure and release acceptance remain blocked until the gates pass.**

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

### Phase 1.1.2 — VM integration evidence (owner-reported)

- [x] At `b5d2288498acbf681dee2546c465b4418ddf01f4`, `tests/test-identity.sh` exited 0 using the existing SOCKS5 tunnel and Go 1.27.5. Storage, Argon2id known vector/verification, limiter and cancellation, atomic/concurrent administrator bootstrap, audit rollback, policy, race and vet passed. The CLI refused noninteractive input and hid the synthetic password; private DB, normalized admin and audit verified. Measured hash time 85.75615 ms for one reported sample (not a load benchmark).
- [x] Test dependencies: modernc.org/sqlite v1.64.0, golang.org/x/crypto v0.61.0, golang.org/x/term v0.49.0; selected golang.org/x/sys v0.51.0. All modules verified; test go.sum SHA-256 `ffe7e4522a1bb51a781be0a56c2969b036f2d28e85962b71d9036696fc18419b`. No live files changed. Production lock and vulnerability/license review remain open.

### Phase 1.1.3–1.1.4 — VM integration evidence (owner-reported)

- [x] `56c000cc8289bedaf3ce4d4f270e2d5e0bc6562d`: `tests/test-sessions.sh` exited 0 with Go 1.27.5, real SQLite, Argon2id, session lifecycle, throttling, real HTTP identity integration, CSRF/authorization boundary checks, race/vet, and synthetic CLI bootstrap. Verified dependency manifest SHA-256 `ffe7e4522a1bb51a781be0a56c2969b036f2d28e85962b71d9036696fc18419b`. No live files changed by that test.

### Active delivery — v0.3.0 integrated authentication preview

- Implemented: authenticated API executable, private SQLite state under `/var/lib/hosting-panel`, English login/logout UI preserving the dashboard and themes, interactive initial-admin setup in fresh install and upgrade, CLI status/bootstrap, secure cookie/CSRF flow, API contract, pinned scratch build manifest, transactional release-switch recovery and explicit development rollback. Existing agent and its v0.2.0 contract remain unchanged during upgrade.
- Installer asks for a username (default `admin`) and hidden password twice only if the database is empty. Existing enabled administrator is retained. Non-empty databases without an enabled admin fail closed; password recovery is not included yet.
- Build resolves dependencies only in a scratch source tree and compares generated go.sum SHA-256 against the owner-verified manifest. The root module remains the dependency-free test baseline; generated runtime manifests are retained with the installed release. Committing runtime go.mod/go.sum as canonical lockfiles remains a follow-up; dependency vulnerability/license review remains open.
- Development checks for this delivery: untagged Go race tests and vet (Go 1.23.2), tagged storage test compilation, native Node tests 3/3 (Node v22.16.0), TypeScript transpilation syntax (not full type check), YAML and Bash/Python syntax, locale keys and actual SQLite bootstrap-state query passed. External module and npm registry DNS is unavailable in the development container. Full tagged Go build, Vite build, systemd deployment and browser acceptance have not run here.
- VM deployment and final acceptance are pending: `bash installer/update.sh` (from v0.2.0), then `bash tests/test-auth-live.sh` (real TLS API, invalid password, foreign origin, administrator agent ping, CSRF denial, systemd restart persistence, logout, live Chromium). Verify browser manually through SSH. Do not expose port publicly.
- The user requested fewer delivery round trips; combine implementation, deployment and real acceptance into one functional package. Do not claim a green deployed release until actual evidence is returned. Clean install, final CI, rollback and foundation checkpoint remain open. Next after authentication acceptance: user management/RBAC and monitoring.

Suggested commit: `feat: deploy integrated authentication preview v0.3.0`.

### Bootstrap UX correction (R2)

- Owner reported upgrade at `fef18b1` reached administrator setup after the Node download issue was resolved, but a short password aborted deployment (exit 1). The deployment reported restoration of the previous release; live version and state remain to be verified on retry.
- R2 retries invalid interactive usernames, weak passwords and mismatched confirmations; read errors, cancellation and database failures remain fatal. Existing administrator preservation is unchanged.
- Display English username and password requirements before input. Retain the 15-character minimum for single-factor authentication (NIST SP 800-63B-4); maximum 256 UTF-8 bytes, no mandatory character mixture. Consider minimum-length policy when MFA is implemented.
- Add prompt unit tests and extend the independent CLI PTY test to cover invalid input and mismatch retries. Live upgrade and actual browser acceptance remain pending.

### Active delivery — v0.4.0 account management and monitoring preview

- Owner VM evidence for `ff722429977fb8ce1556804a92572ac6e8171df2`: v0.3.0 build and update exit 0; first administrator created interactively. `tests/test-auth-live.sh` exit 0, including real TLS login/negative tests, SQLite permissions, privileged agent connection, actual systemd API restart with preserved session, CSRF, logout/revocation, and live Chromium login/dashboard/refresh/theme/logout. Authentication runtime acceptance is confirmed; clean install, explicit rollback, CI/security reviews and checkpoint remain open.
- v0.4.0 implements account listing, creation, role/status changes, admin password reset, own password change, bulk session revocation, audit listing and real Linux metrics. No physical deletion or arbitrary systemd commands. Existing agent and schema retained. Sticky header requested by owner and implemented for both desktop and mobile. Admin-only controls enforced server-side. No new dependencies. See ADR 0009.
- Delivery includes update from v0.3.0 and authenticated rollback to v0.3.0, a versioned clean installer, API contract, live acceptance runner and browser sticky-header checks. Existing administrator, TLS and state retained. Real v0.4.0 build, deployment, full tagged integration tests, CI and browser acceptance remain pending.
- Development tests: Go untagged race tests and vet (Go 1.23.2) passed, including real local Linux metric reading. External module and npm registry access is unavailable in this container; do not claim full dependency-based build or VM acceptance. No live server changes performed here.
- Next: deploy v0.4.0, run `tests/test-auth-live.sh` separately (creates and then disables a uniquely named synthetic user, preserving the audit record). Verify manually, then proceed to domain/site provisioning once accepted. Continue to keep management loopback-only.

### Active delivery — v0.4.1 full-width workspace and static hosting preview

- Owner screenshot confirms v0.4.0 dashboard connectivity and visible real CPU, RAM, disk, network and OS information; full management acceptance output has not been supplied. Authentication live acceptance at ff72242 remains confirmed. Do not mark the entire management phase accepted from this screenshot.
- Owner requested full-width inner workspace. Removed `max-w-6xl` from `main`, retaining spacing, sidebar, responsive grid and sticky header. Browser acceptance now measures main width versus its parent and tests header visibility and horizontal overflow at 1920, 1280 and 390 pixels.
- Added a deliberately scoped local static Nginx preview: root operator setup/create utility, independent unprivileged Nginx service, lowercase `.test` name validation, separate root-owned preview document roots, config-test/reload/response verification and failure cleanup. Admin-only read-only Domains inventory uses the existing authenticated API extension boundary. No new dependencies in the panel, no schema migration, no privileged browser operations. This is a development proof, not tenant isolation or a replacement for the planned agent-backed Nginx/PHP-FPM drivers. See ADR 0010.
- Upgrade v0.4.0 to v0.4.1 with existing SQLite, TLS, users and old agent preserved; authenticated rollback to v0.4.0. Optional preview is independent of panel rollback. Clean install and actual upgraded VM build, systemd preview setup, full management/browser acceptance, CI and security gates remain pending.
- Local validation: reconstructed checkout `go test -race ./...` and `go vet ./...` passed (Go 1.23.2, untagged); `tests/test-preview-nginx.sh` passed as an unprivileged user on real Nginx 1.26.3, serving two different Host headers and rejecting an unknown host, POST, hidden and PHP paths. Native Node contract tests 3/3; TS syntax transpilation (not complete type checking), Bash/Python and YAML syntax passed. No live VM changes; full tagged dependency build and browser acceptance remain pending.
- Next: deploy v0.4.1, configure optional Nginx preview on the VM, verify actual served page and Domains inventory, run one combined live acceptance. Then implement authenticated agent-backed site provisioning, per-site Linux user, PHP-FPM pools, deletion and isolation before phase 1.4 is accepted.

### Active delivery — v0.4.2 automatic hosting provisioning and UI consistency

- Owner VM evidence: commit `7cafc87d8fad6c793168c8e353f8b7f2393bb9a5` built and deployed v0.4.1 with `UPDATE EXIT CODE: 0`; previous v0.4.0 retained. This confirms deployment, not management/browser or hosting acceptance.
- Fresh install and update now provision Nginx automatically after the panel is healthy. Active v0.4.2 can reconcile hosting without rebuilding. On an empty preview, prompt for a valid lowercase `.test` name (default `demo.test`), create the fixed site, generate a per-domain self-signed TLS certificate and verify both HTTP and HTTPS. Existing accounts, panel certificate, sites and operator-managed Nginx configuration are preserved. Newly managed default nginx.service is masked to avoid an unintended public listener. Conflicts fail safely; hosting errors do not undo a healthy panel. Ports 8080 and 8444 are reserved for the loopback preview. Public DNS, publicly trusted ACME issuance, PHP-FPM, per-site isolation and privileged UI mutations remain open.
- UI: reusable theme-aware fields, inline validation, contextual feedback, styled role selector/toggle/meter and in-panel confirmation dialog. Remove browser confirm/prompt and default form-validation bubbles; retain keyboard focus visibility. Full width and sticky header remain. Shared UI and automatic provisioning requirements are recorded in AGENT.md.
- Web-server portability: complete Nginx driver first; implement Apache/PHP-FPM as a separate driver in Phase 8 with an installer choice. A combined reverse-proxy mode is a future option, not supported today. The panel remains independent of either server.
- Local validation: Nginx 1.26.3 ran as an unprivileged user with two independent preview roots; HTTP and certificate-verified HTTPS passed for both, and unknown host/SNI, POST and unsupported paths were rejected. Reconstructed checkout Go 1.23.2 untagged race/vet, native Node contract tests 3/3, TypeScript syntax/locale references and Bash syntax passed. No full tagged build, APT/systemd setup or browser run is claimed for v0.4.2.
- Owner VM evidence: commit `f14f91830088b5b5193ce5c0582ab738fd278f83` built and activated v0.4.2, and APT installed Nginx successfully. Provisioning stopped at the immediate listener assertion before initial domain/TLS creation (`UPDATE EXIT CODE: 1`).
- Readiness correction: wait for the loopback socket and default HTTP response after starting the dedicated service; reject unexpected bind addresses and report service status, journal and socket diagnostics on failure. Active v0.4.2 reconciliation requires no rebuild. Local validation passed: delayed socket readiness, wildcard/IPv6 rejection, missing listener and socket-inspection failure fixtures; Bash syntax and actual two-domain Nginx HTTP/HTTPS test as an unprivileged user. Exact initial listener timing cause was not independently isolated; subsequent VM recovery is verified below.
- Owner VM evidence: hosting reconciliation at `168911e` completed without rebuilding the API; selected `bluecloude.test`, provisioned local TLS, verified HTTP/HTTPS, UPDATE EXIT CODE 0. `tests/test-preview-live.sh` passed installed Nginx, private key mode, static restrictions, unprivileged loopback listeners. `tests/test-auth-live.sh` initially stopped because checkout 168911e differed from binary build f14f918. The owner ran it in a detached worktree at the actual build commit f14f918; real account management, role enforcement, metrics, audit, CSRF, persisted session after systemd restart, and Chromium passed; LIVE TEST EXIT CODE 0. This verifies v0.4.2 live scope, not the remaining production/clean-install/reboot/security gates.

### Active delivery — v0.5.0 reusable roles and local site creation

- Implemented additive SQLite migration 0002: custom role definitions and account assignments. Existing admin/user base roles remain immutable authority for privileged operations. Custom grants are explicit read-only monitoring, domain inventory and global audit. Server-side checks, session revocation on role changes, assignment validation, admin-only role CRUD, assigned-role deletion guard and audit records. Shared theme-aware, keyboard-accessible role dropdown; inline field errors; preserves full-width workspace and sticky header. New permissions must be code-defined alongside future features, not arbitrary strings.
- Implemented administrator-only browser creation of static `.test` domains/subdomains with CSRF, validated DNS labels, bounded request, fixed root-owned helper, separate systemd socket with restricted API-group access and serialized requests. Uses the existing verified Nginx static and local TLS provisioning scripts. The new Python standard-library shim is a narrow temporary hosting worker, not a general command runner; the existing Go agent v0.2.0 and ping contract are unchanged. Independent driver layout remains. No public exposure, PHP-FPM, per-site OS users, domain ownership, redirects, disable/delete sites or multi-tenant isolation yet (Phase 1.4 remains open). See ADR 0011.
- Release update v0.4.2 -> v0.5.0 stops the API, validates a private cold SQLite snapshot, migrates schema and attempts to restore the snapshot plus previous API on failed activation. The successful-release downgrade command refuses rather than discarding post-migration data. Hosting reconciliation and binary revisions are recorded separately. Test runner chooses the actual build commit automatically. Existing account and TLS preservation are intended and need owner VM verification.
- Local evidence: reconstructed latest source (overlaid owner-delivered archives through 168911e); Go 1.23.2 `go test -race ./...` and `go vet ./...` passed including real local Unix-socket protocol test. Tagged Go packages/tests compile-checked against temporary compile-only stubs, NOT tested against actual modernc/Argon2id. Python SQLite executed v1 -> v2 additive SQL, retained users/sessions, role lookup/constraint/revocation checks. Actual independent Nginx two-site HTTP/HTTPS test passed as nobody. Native Node tests 3/3, TypeScript syntax/locale references, YAML, Bash/Python syntax and worker allowlist passed. No dependency download or full production build is claimed.
- Pending: owner takes checkpoint, updates once, then runs `tests/test-auth-live.sh` (new live role grant/revocation and actual Chromium site-creation fixtures plus final installed Nginx checks). Full real dependency build, tagged SQLite integration, systemd worker sandbox behavior, migration rollback, fresh installation and reboot remain unverified. The live test retains one generated static domain and disabled accounts. Proceed with site lifecycle, PHP-FPM driver, OS-user isolation and domain ownership next; do not mark hosting phase complete before two-site isolation tests pass.

### v0.5.0 — VM evidence and restricted worker TLS correction

- Owner reported source/build commit `085dc4567373ac5808e016c36aeaf15d87acb8fa` update exit 0. Production Go and Vite builds, database migration and dedicated site socket installation succeeded. Live API checks passed for authentication, account management, custom role creation/assignment/grants, denial of privileged operations, session revocation, actual Linux metrics, audit, CSRF, existing domain inventory and session persistence after systemd restart.
- Browser site creation failed (live test exit 1). The actual worker journal identified `runuser: cannot set user id: Operation not permitted` during TLS provisioning. The HTTP site `qa-34c5da93.test` and generated certificate were retained. No full v0.5.0 acceptance is claimed.
- Remove the redundant direct `runuser` validation from TLS reconciliation. The unchanged Nginx systemd unit executes `nginx -t` as www-data before HUP on every reload; failure still triggers the existing TLS rollback. No privilege expansion or systemd sandbox changes. Added a static reload-contract regression check to the independent Nginx test.
- Local validation: Bash syntax, the reload-contract assertion, actual independent unprivileged two-domain Nginx HTTP and verified HTTPS checks, static restrictions and worker request parser passed. This is not an execution of the installed systemd worker.
- Reconcile using the existing v0.5.0 hosting-only updater: it repairs retained HTTP-only sites, installs the corrected helper, and records the provisioning commit separately from the deployed binary. Re-run installed preview checks and live browser site creation; real sandbox execution of the corrected worker remains pending.

- Local Windows access: `Panel-Website-Access.bat` optionally adds a validated `.test` hosts mapping to 127.0.0.1 (with UAC approval, backup, and conflict refusal) and opens separate loopback SSH forwards for HTTP 8080 and HTTPS 8444. It does not expose public listeners, change the panel hostname, or trust certificates automatically. Windows execution pending. The `qa-*.test` sites are retained browser-test fixtures, not the operator-selected first site. Public DNS and trusted ACME issuance remain future work.

### Active delivery — v0.5.1 management namespace

- Owner observed the actual static demonstration page for `bluecloude.test` through the local Windows connection. The owner did not provide a complete passing v0.5.0 post-fix worker/browser test; keep that gate open.
- Source export `BlueCloude-source-085dc45-20261211-132233-310.zip` inspected: 130 entries, CRC check passed, frontend lock present, no .git, node_modules, .env, private-key or database file paths matched the basic filter. Content-level secret review is still required.
- Keep the system hostname distinct from hosted sites, initially `panel.bluecloude.test` (operator-selectable `.test`), reserve hostname and descendants across API, worker and operator create command. Apply fixed Host/port checks to UI and authenticated API; same-origin mutation checks and host-only session cookies remain. Root-owned panel-domain setting, replace only panel TLS pair with matching domain/localhost/IP SANs, retain private TLS backup and existing recovery endpoint. No site certificate changes from panel-domain selection. Domain setting is operator-only and not yet editable from UI.
- v0.5.0 -> v0.5.1 same-schema deployment; verified cold SQLite snapshot, caught activation failure restores previous release without discarding live identity data. Quiesce worker before activation; reconciliation repairs partial static sites using the v0.5.0 TLS correction. Existing Nginx service, accounts, domains and site TLS are retained. Windows mapping helper reuses existing SSH tunnel; no automatic certificate trust.
- Local verification: Go 1.23.2 `go test -race -count=1 ./...` and `go vet ./...` passed; new Host allowlist, reserved namespace and named-origin tests included. Independent Nginx test first failed when invoked as root (temporary root inaccessible to dropped-privilege worker); rerun as nobody passed actual two-domain HTTP/verified HTTPS, static restrictions, worker parser and reload contract. Added non-root guard. Native Node 22.16.0 tests passed 3/3. Bash/Python syntax, TypeScript syntax (not full typecheck), YAML/JSON parsing, and disposable OpenSSL SAN verification for selected hostname, localhost and 127.0.0.1 passed; the hosted parent domain failed certificate hostname verification as expected.
- Pending: full pinned Go/React build, systemd activation and TLS rotation, Windows helper, real named-origin Chromium, corrected worker site creation, fresh install and reboot on Ubuntu VM. A caught error has recovery logic; interruption/power-loss recovery is not proven. No schema migration in this release.
- Production scope: `docs/production-roadmap.md` expands the official cPanel/WHM feature inventory and defines first-production gates. Immediate next engineering work is tenant/site ownership and lifecycle plus isolated PHP-FPM, not additional cosmetic revisions. No tenant isolation, public DNS/ACME, or production-ready hosting is claimed here.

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

- [ ] SQLite database, migrations, data directory and permissions; future MariaDB compatibility considered. Initial migration/connection layer added and isolated real-driver integration passed at `55fc62f`; service provisioning and runtime integration passed at `ff72242`; canonical root dependency lock remains open.
- [ ] Secure first-admin bootstrap and Argon2id implemented in isolated development scope; real dependency/CLI test gate passed at `b5d2288`. Session lifecycle, login/logout service, rate limits and authenticated HTTP passed isolated VM integration at `56c000c`. Runtime wiring and live authentication acceptance passed at `ff72242`.
- [ ] Authentication UI and live browser/unauthenticated API acceptance passed at `ff72242`.
- [ ] Test persistence across restart, login failure, session fixation/rotation, expiry, logout, CSRF, origin checks, bootstrap reuse and concurrent requests.
- [ ] Deployment/rollback plan preserves existing settings and data. A general updater with atomic release switching and safe migration compatibility is needed before routine upgrades.

### 1.2 — User management and RBAC

- [ ] Admin/user roles, account creation/list/update/disable, password reset/change and bulk session revocation implemented in v0.4.0; live acceptance pending. Physical deletion and individual session listing/revocation deferred.
- [ ] Ownership enforcement and audit log; role escalation and cross-user negative tests.

### 1.3 — Server monitoring

- [ ] Real on-demand CPU, RAM, disk, cumulative network, uptime and existing API/agent connectivity implemented in v0.4.0; live acceptance pending. General service monitoring/control and historical charts deferred.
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

### v0.5.1 installed acceptance and v0.5.2 development

- Verified from operator logs: commit `bfef2ce69a64b1280a29e84a4b3adece19c6f4fa`, update exit 0, live exit 0. Management domain TLS/Host, reserved namespace, authentication, custom roles, browser creation and HTTP/HTTPS for all three configured sites passed.
- v0.5.2 adds migration 0003 (named hosting package, hosting account quota and domain owner metadata), admin-only assignment/reassignment, personal site inventory, existing-site preservation, custom dropdowns, inline validation and audit. New sites are administrator-managed until assigned. Explicit custom-role global inventory grants are unchanged.
- Local evidence: Go 1.23.2 `go test -race ./...` and `go vet ./...` passed (default build tags); storage integration tests compiled with `-tags sqlite_integration -run ^$` but were not executed with the external driver. SQLite 3.46.1 independently executed the original and new migrations, preserved identity/roles/sessions, and verified scoped SQL, package foreign-key restrictions, detection of quota reductions below assigned use, and linked quota update queries. Real independent unprivileged Nginx HTTP/HTTPS suite and worker version consistency check passed. Node tests 3/3, TypeScript syntax/transpilation (not a full typecheck), Bash syntax, embedded Python and OpenAPI YAML passed. External module build, tagged integration execution and browser acceptance remain pending.
- Corrected the site worker release gate to 0.5.2 and added a regression check comparing its release to the API binary source version.
- [x] v0.5.2 committed production build and VM update (operator evidence, commit c208a79).
- [x] Live authorization/ownership/package propagation/assignment quota and browser acceptance (operator evidence, exit 0).
- [ ] Independent backup/restore review.
- [ ] Linux per-site identities, PHP-FPM pools, filesystem/runtime isolation and user-owned provisioning (next production gate). No public exposure, file writes, PHP or self-service creation before isolation.
- Reusable hosting packages with enforced website count are included; disk/bandwidth quotas, domain lifecycle, public DNS/ACME, backup/restore and other production features remain open.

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


### v0.5.2 acceptance and v0.5.3 local PHP runtime pilot

- Operator logs verify commit `c208a79af4025aed8919a8d471ac7e63e0d55fdb`: production build, update exit 0, schema v3, actual hosting account/package propagation, ownership and quota denials, custom roles, real browser site creation, Nginx TLS and live test exit 0. Previous sites and the management hostname retained.
- v0.5.3 adds a separate per-site non-login Linux identity and unprivileged, on-demand PHP 8.3 FPM service behind a fixed `/runtime.php` route on an existing local domain. Installer automatically selects/provisions the first runtime; root operator can enable, disable and inspect others. PHP source is root-owned; no tenant uploads, arbitrary script execution or network egress. Same SQLite schema v3; cold backup before deployment and old release retained. See ADR 0014.
- Per-site pilot CPU (half a core), memory (128 MiB) and task (8) limits are declared in systemd; the live acceptance checks effective cgroup files. These are not per-account/package limits. `docs/resource-limits.md` records all required quota/counter/feature categories from the owner, with distinct zero/unlimited/unsupported semantics and actual enforcement requirements.
- Local evidence: Go 1.23.2 `go test -race ./...` and `go vet ./...` passed (default tags). Independent unprivileged Nginx HTTP/HTTPS static regression and new route test passed, including unavailable FastCGI returning 502 and other PHP paths/POST denied. PHP 8.4 CLI syntax/execution passed with non-root UID; it is not PHP-FPM execution. `systemd-analyze verify` reports missing `/usr/sbin/php-fpm8.3` in this environment (PID 1 is not systemd); full FPM configuration/runtime validation, tagged Go build and Chromium need the Ubuntu VM.
- [x] v0.5.3 production build and automated PHP-FPM package installation on Ubuntu (operator log, update exit 0).
- [x] Real FPM HTTP/TLS and sandbox/cgroup acceptance for one configured site (operator log, live exit 0).
- [ ] Multi-runtime negative tests; clean installation/reboot and reviewed recovery.
- [ ] Tenant-controlled PHP and filesystem isolation, account-level resource enforcement and site lifecycle remain release-blocking. Integrate with ownership before enabling writable content or public hosting.

### v0.5.3 acceptance and v0.5.4 development

- Operator evidence: commit `5999fa572355b206f093a808b79a5c04f0eaaddf`, update exit 0, PHP 8.3 FPM installed automatically, dedicated UID 996, CPUQuotaPerSecUSec=500ms, MemoryMax=134217728, TasksMax=8, HTTP/HTTPS, private network, access checks, browser and live exit 0. Only one PHP runtime was configured; peer tests remain open.
- v0.5.4 adds read-only ownership-scoped runtime statistics, per-site CPU rate, cgroup memory, tasks, caps, optional block I/O rates/IOPS and fault counters, explicit static/unavailable states, grouped account summaries and custom meters. Account sums are observational, not aggregate enforcement. No database or privileged unit changes.
- Two-runtime live acceptance creates a fresh QA site, enables its fixed PHP route, checks peer UID/socket isolation and owner-only API samples, then disables the QA runtime; static and audit fixtures retained. Existing customer data and operator-enabled runtime are preserved.
- [x] v0.5.4 production build and live API/Chromium/multi-runtime acceptance on Ubuntu (operator log, update exit 0, second live exit 0).
- [ ] Account-level shared cgroup and package propagation, disk/inode/I/O/bandwidth, domain lifecycle, tenant-controlled files and PHP, public TLS/DNS, backup/restore and production security.
- Local evidence: Go 1.23.2 default-tag `go test -race ./...` and `go vet ./...` passed. Statistics parser/state/cancellation/I/O delta tests passed; the actual current kernel cgroup read passed also in a non-root test process (`nobody`). Independent Nginx HTTP/HTTPS and PHP CLI route/denial regression passed, including unavailable FastCGI returning 502. Node unit tests 3/3, TypeScript syntax/transpilation (not dependency-backed full typecheck), Bash/Python/YAML/JSON validation passed. The Ubuntu systemd path, actual installed API under its sandbox, full dependency-backed Build, browser and multi-FPM acceptance are pending.


### v0.5.4 acceptance and v0.5.5 static file publication

- Operator evidence: commit `4e2a7147fcb07c23554c816028ab16bd9fe52527`, update exit 0; first live attempt failed administrator login (401), second passed all checks with exit 0, including two independent FPM runtimes, peer UID/socket isolation and owner-scoped actual statistics. No cause of the initial login failure was established.
- To unblock real website testing sooner, deliver administrator-only static ZIP publishing before account-level quota enforcement. This is a limited file-management milestone, not the general tenant File Manager. See ADR 0016.
- New dedicated bounded socket worker lists a root-owned site's static files, validates and stages ZIP contents, atomically exchanges document roots, retains one private previous version, and verifies the index through HTTP and certificate-verified local HTTPS. Restore exchanges the current and previous versions. The API reauthorizes administrators and audits mutations. The Domains page uses the existing controls and a confirmation dialog.
- Nginx serves allowlisted HTML/CSS/JS and assets under the existing loopback vhosts. Only exact known legacy configurations migrate; any legacy document root with unmanaged files is refused for operator review. Existing management domain, TLS pairs, PHP pilot route, identity/ownership and SQLite schema v3 remain unchanged.
- Local evidence: Go 1.23.2 default-tag `go test -race ./...` and `go vet ./...` passed, including socket protocol bounds. Five independent Python archive/exchange tests passed as `nobody`, including traversal, symlinks, invalid types, collisions, oversized entries, rollback after failed verification and interrupted-stage protection. Real unprivileged Nginx HTTP/HTTPS, CSS/JS MIME types, cross-site root separation, symlink/hidden/PHP/POST denial and PHP CLI/FastCGI routing regression passed. The old HTTP and TLS templates are compared against the v0.5.4 source. No tagged dependency-backed build, actual systemd socket activation or Chromium acceptance was run locally.
- [x] v0.5.5 installation and live tests passed (operator report; exact log not supplied). Browser screenshot confirms the uploaded demo page, stylesheet and loaded JavaScript.
- [ ] v0.5.5 reboot and recovery review. Test scripts remain separate from build.
- [ ] Shared account CPU/RAM/tasks/IO quotas and package propagation, disk/inode/bandwidth, tenant-writable Linux roots and safe dynamic PHP, full per-file manager, lifecycle, database services and production gates. Do not equate archive limits or static bytes listed with enforced storage quotas.

### v0.5.6 static File Manager

- Administrator-only file manager within the existing Domains/Static website files workspace: searchable file/folder paths, new file/folder, bounded single-file upload/download, UTF-8 editing, copy, move/rename and confirmed recursive deletion. Uses the existing restricted static worker and private snapshot directory. No change to existing vhosts, API service unit, SQLite schema, domain reservation or PHP pilot.
- SHA-256 revision includes validated names, object types and file content; stale per-file reads/mutations fail with conflict. All mutation operations use private staging, whole-tree validation, atomic exchange, HTTP/TLS index verification, rollback and one prior tree. No tenant writes, hidden paths, PHP, links, special files, archive metadata, arbitrary OS paths or shell execution. Individual transfer limit 1 MiB, editor 256 KiB, existing site/ZIP bounds unchanged.
- Local evidence: eight independent Python file/archive/atomic rollback tests passed (including unprivileged runs); actual unprivileged Nginx HTTP and verified HTTPS served an edited index and newly uploaded file, restored the previous tree and preserved the peer website. Default-tag Go tests, Race Detector and Vet passed; Node health tests 3/3, TypeScript syntax/transpilation and JSON/YAML/shell validation passed. Offline npm dependency installation failed (ENOTCACHED), so full UI typecheck/build and authenticated tagged Go dependency-backed build remain unverified.
- [x] Installed v0.5.6 build/API/systemd and Chromium acceptance on Ubuntu (operator log, update/live exit 0, commit `dc42054e56a9223f45a382a857f704e6547c139f`). Clean installation/reboot/recovery gates remain open.
- [ ] Tenant-writable per-account roots, shared cgroup limits and per-package enforcement, safe customer PHP execution, full file lifecycle, disk/inode quota and database/public hosting remain release blockers. The static File Manager is not the final tenant File Manager.

### v0.5.7 standalone File Manager and shared contrast

- Owner requested independent File Manager navigation and stronger text/color contrast across the entire panel. Domains is now inventory/create only; separate File Manager retains publication, rollback and editing.
- Folder tree, breadcrumbs, current-directory table, multi-selection, atomic batch mutations, drag/drop, ZIP extraction and ZIP download. API remains administrator-only and uses bounded static worker with CSRF and revision checks. No schema or systemd unit changes.
- Shared color tokens for light/dark, readable table headings and control boundaries. Theme/layout remain unchanged.
- [ ] Installed v0.5.7 build and authenticated live/browser acceptance; tenant isolation, storage quota, arbitrary PHP and production gates remain open.
- Local evidence: ten Python worker tests, default-tag Go race/vet, independent Nginx real HTTP/HTTPS and peer isolation, Node health and contrast tests (5/5), TypeScript transpilation, Bash/Python/YAML/JSON validation. Enabled shared text token combinations exceed 4.5:1; control boundary tokens exceed 3:1. npm ci --offline failed because the locked yallist tarball is not cached; full React typecheck/build and authenticated VM/browser acceptance remain pending.

### v0.5.8 — File Manager navigation and code editor
- v0.5.7 acceptance reported passing by operator. Preserve static-only, administrator-only boundary and schema v3.
- Add keyboard-accessible right-click and row actions menu, expandable folder tree, editable root-relative address, back/forward navigation, destination folder picker and hidden-file toggle.
- Full-screen code editor: UTF-8 text, bounded syntax highlighting, line numbers, find/replace, font zoom, go to line, Tab indentation, undo/redo, Ctrl+S, unsaved-change protection and revision-aware atomic saves. Large files fall back to plain text highlighting; preserve uniform CRLF or LF.
- Permit only exact `.htaccess`, `.gitignore`, `.editorconfig`, `.user.ini` regular files. No serving or interpretation via Nginx; no `.env`, `.htpasswd`, dot directories, PHP or links. Existing storage and operation limits unchanged.
- Local tests: independent Python file tests (11/11), real unprivileged Nginx HTTP/TLS including encoded dotfile denial, source syntax and default Go tests. Live VM/Chromium and complete dependency-backed frontend build remain acceptance gates.
- Next: tenant-owned files, real account-level limits and dynamic PHP hosting.

### v0.5.9 — Tenant static File Manager (implementation; VM acceptance pending)
- v0.5.7 acceptance was reported passed by the operator. v0.5.8 source is the base; its complete VM log has not been supplied.
- Add owner-scoped list, publish, read and atomic edit endpoints and customer File Manager navigation. Reauthorize sessions and ownership after worker lock acquisition. Serialize ownership transfer against the same root-owned lock. Keep restore and backup metadata administrator-only.
- Extend the real VM suite with unauthorized access, tenant publication, revocation after transfer, simultaneous same-revision edits and separate customer Chromium session. Optional stress mode: 6 rounds, 16 concurrent requests each.
- No schema migration. Retain root-owned static files, existing static safety bounds and isolated fixed PHP pilot. This is not general tenant Linux ownership, account resource enforcement, unrestricted PHP, MariaDB or production hosting. Next gates remain per-account OS identities and quotas, secure dynamic PHP execution, database lifecycle, and real application acceptance.

## v0.5.10 — account-first navigation
- Account-scoped folder navigation and simplified file actions; retain existing API authorization, revision checks and locks. Browser acceptance pending.
- Initial deployment at f2cb594 failed before activation: API and CLI were still 0.5.9 while deployment expected 0.5.10. Correct all release markers directly in tracked source, preserve schema v3, and validate both binaries before quiescing sockets. Live acceptance pending.
- Next mandatory hosting milestone: real Linux account homes, explicit primary domain, default public_html and subdomain folders, safe configurable roots, transactional migration of existing content, Nginx/TLS/PHP/worker integration, and cross-account tests. Do not enable customer-created roots or arbitrary PHP until the isolation boundary is verified. See ADR 0021.

### v0.5.11 — Private hidden file management
- Operator reproduced `.env` creation rejected by the former four-name allowlist. Allow safe hidden path components in the File Manager and privileged worker, including ZIP upload/extract/export; show new hidden files automatically after creation. Root-owned private file/directory permissions and hidden-to-public transfer prohibition; retain existing authorization, atomic staging and rollback, public static extension limits, and unchanged Nginx allowlist.
- Preserve schema v3. Direct upgrade supported from 0.5.7/0.5.8/0.5.9/0.5.10; new UI requires a new release. Existing approved legacy dotfiles and snapshots remain readable; staged mutations tighten modes. No physical account-home migration or arbitrary PHP.
- Local evidence: Python worker 14/14; Node 16/16; actual unprivileged Nginx HTTP and verified HTTPS deny stored hidden files, nested hidden paths and encoded dots; default-tag Go race/vet and release consistency passed. Installed VM and Chromium acceptance pending.

#### Development baseline — 2026-12-11

- Source: `main` at `c8c47cd3906f34c6c4f95453b8af8a2a02105a1e`, release 0.5.11. The baseline uses the existing checkout and the repository's independent test commands.
- Windows, Node 22.20.0 / npm 11.7.0: `cd panel-ui` then `npm.cmd test` passed 16/16 (exit 0). Windows, Python 3.13.11: `python tests/test-release-consistency.py` passed (exit 0).
- Local WSL Ubuntu 26.04, Python 3.14.4: `python3 -B tests/test-static-publish.py` passed 13 tests and skipped the root-owned fixture as a regular user (exit 0). `wsl.exe --user root --exec python3 -B tests/test-static-publish.py` passed all 14 (exit 0), including the authorization fixture in a temporary directory.
- Ubuntu 24.04.5 development VM: the running API is active, and the installed release marker, build manifest and VM checkout match 0.5.11 at c8c47cd. With Go 1.22.2, `bash tests/test-local.sh` (race tests and vet) passed (exit 0). `sudo bash tests/test-preview-live.sh` passed (exit 0), including certificate-verified HTTPS and static restrictions on all 14 configured preview domains. Full authenticated/Chromium acceptance and owner confirmation remain pending. No update was performed.
- Next acceptance gate: verify v0.5.11 on the Ubuntu development VM with the existing live suite. The first implementation slice after acceptance is the persistent registry for stable account-to-Linux identity, explicit primary domain and relative document roots (ADR 0021). Keep current serving paths until the migration, ownership and recovery work can be verified together.

#### Live acceptance — 2026-12-11

- Ubuntu 24.04.5 VM, deployed 0.5.11 at `c8c47cd3906f34c6c4f95453b8af8a2a02105a1e`: `bash tests/test-auth-live.sh` exited 1. Release preflight, installed smoke, Node unit tests (16/16), administrator and standard-user login, role checks and the first static manifest request passed. The ZIP rejection check returned HTTP 503 where 400 was expected. Chromium was not reached. Earlier attempts lost the SSH observer during startup, including one Windows console encoding error.
- The systemd journal records the static publication socket dropping the incoming connection while the previous list worker was still active (`Too many incoming connections (1), dropping connection`). The source socket specifies `MaxConnections=1`. Reproduce the worker handoff in isolation and validate a correction that preserves serialization through the common hosting lock before rerunning live acceptance. Account identity and document-root changes remain gated on a passing live run.

#### Hosting worker and live acceptance corrections — 2026-12-11

- Increased the static worker socket connection/backlog limits to 17 so a retiring service instance can coexist with the bounded 16-request test burst. The common worker flock continues to serialize hosting operations. Installer reconciliation upgrades only an exact match for the former socket configuration. The VM socket was verified with systemd, updated in place and restarted with MaxConnections=17.
- After the socket change, the original ZIP rejection returned HTTP 400 as expected. A later suite failure exposed test-local port shadowing. The live test now uses a separate preview port and trusts the generated site's certificate explicitly. The negative login assertion uses the synthetic account to conserve the operator's login allowance.
- The next run reached ownership assignment after File Manager and multi-PHP isolation passed. The root-owned shared lock was mode 0600; the API service account could not read it, producing HTTP 503. Management provisioning now creates the lock with mode 0644 and reconciles an existing root-owned 0600 lock while holding the same inode. Applied this reconciliation on the VM and verified the API service account can read the lock.
- Local Bash syntax and release consistency checks passed (exit 0).

#### v0.5.12 — File Manager context menu

- The v0.5.11 corrected VM run passed authenticated API checks, shared-lock ownership transfer, eight concurrent edits with exactly one successful revision, and peer PHP-FPM isolation. Chromium reached the File Manager, then timed out when the context menu disappeared between right-click and selecting Edit.
- v0.5.12 prevents programmatic focus from scrolling the workspace. Its context menu still dismisses on outside pointer input, outside wheel input, or viewport resize. Retain the existing Chromium right-click and editor assertions. Schema v3 is retained and direct upgrade from v0.5.11 is supported.

- Ubuntu 24.04.5 VM at `c5c6ab9ba27f44bcc843c34dfb7b02ba6396feb2`: `bash installer/update.sh` built and activated v0.5.12 (exit 0). `bash tests/test-auth-live.sh` passed (exit 0), including Chromium 1/1 in 10.2 seconds, File Manager, concurrent edits, ownership transfer, session restart, Nginx and two-site PHP-FPM isolation.

#### v0.5.13 — Account home and domain layout planning

- Add an administrator-only, CSRF-protected layout planner scoped to one enabled hosting account. Resolve site ownership in an authorized SQLite snapshot. Calculate a stable Linux login candidate from the account ID, require an explicit primary domain, default to public_html or full domain name, and reject unsafe, duplicate and nested custom roots. Keep the existing schema and record no proposed paths as active.
- Go race/vet and the pinned SQLite/auth integration suite passed in a disposable Ubuntu 24.04.5 workspace (both exit 0). The generic cgroup unit probe skipped because that environment lacked a readable CPU controller entry. Installed PHP worker cgroups were covered separately in v0.5.12 live acceptance.
- Remaining implementation: persist confirmed layout and identity, provision physical homes, reconcile Nginx/FPM/File Manager paths, and migrate live files with rollback before exposing root changes in the UI.

- Ubuntu 24.04.5 VM at `6adf21978ac3f2a1357d8da33063faf1e3deca49`: production build and direct v0.5.12 to v0.5.13 update exited 0. Full `bash tests/test-auth-live.sh` exited 0. The installed planner accepted the assigned primary-domain layout (200), denied tenant and missing-CSRF requests (403), and rejected an unsafe root (400). Chromium passed 1/1 in 10.0 seconds; Nginx, PHP-FPM, ownership transfer, concurrent edits and session restart passed in the same run.

### Account home and domain migration

Baseline: v0.5.13, deployed build `6adf219`, acceptance recorded in `67fe07c`. Read ADR 0021 before changing the serving paths.

| Step | State | Acceptance evidence required |
| --- | --- | --- |
| 1. Inventory and isolation review | Reviewed for persistence; physical mount design pending | Identify every path consumer, the existing owner and snapshot model, the shared hosting lock, and the VM build revision. |
| 2. Confirm and persist account layouts | Passed on the VM | Add a forward-only SQLite migration. Verify preservation of v3 data, administrator authorization, explicit primary domain, conflict handling and restart persistence. |
| 3. Provision Linux identities and homes | Operator helper tested with disposable VM identities | Verify stable identity, UID and home collisions, idempotency, restrictive permissions and separation of two synthetic accounts. |
| 4. Stage and switch existing site roots | Disposable static cutover and rollback passed on the VM; installed route integration pending | Journal changes under the shared lock. Preserve source files, snapshots, TLS and owner identity. Switch HTTP, HTTPS, PHP and File Manager together. Verify rollback and crash recovery on synthetic sites first. |
| 5. Expose active roots and complete VM acceptance | Pending | Verify two-account isolation, transfers, cross-account snapshot denial, restart, backup and rollback, full authentication and Chromium. Record exact commands and revisions, then synchronize Git. |

Initial inventory: the static worker and API currently derive paths from the legacy preview directory. Nginx, the static worker, and PHP-FPM currently have systemd home-directory isolation. A path change therefore requires an explicit service visibility design and a consistent journaled switch across all consumers. The per-site PHP diagnostic uses a dedicated identity and separate runtime files. Keep this boundary during any document-root change. Review unassigned/operator-managed sites separately from SQLite-owned domains and never infer their owner.

#### v0.5.14 — Persist desired account layouts

- New SQLite migration 0004 and administrator-only confirmation/read API. Save rechecks the full assigned-domain set in the write transaction and records an audit event. Assignment changes invalidate a saved desired layout. Stored configurations have no effect on existing paths.
- Isolated Ubuntu VM: `bash tests/test-local.sh` and `bash tests/test-sessions.sh` passed (exit 0) after adjusting the corrupted-ledger fixture for migration v4. The integration suite verifies save/reopen, tenant and stale-ownership denial, and invalidation on transfer. Bash syntax and release consistency passed. Installed persistence and Chromium acceptance pending.
- Upgrade from schema v3 takes a checked cold backup. Automatic startup of the old API is permitted only while the live schema is v3. If v4 is already committed and activation fails, the new release and database remain intact for operator recovery.

- Ubuntu 24.04.5 VM at `96df7eb65bead2e74add5af4513d7af8dff0990d`: production build, v0.5.13 to v0.5.14 upgrade and `bash tests/test-auth-live.sh` all exited 0. Installed schema v4 saved and returned the desired layout, denied tenant and missing-CSRF requests, and invalidated the layout after transfer. Chromium passed 1/1 in 10.0 seconds. The same run exercised File Manager, Nginx, PHP-FPM, concurrent edits and session persistence after restart.

#### Operator home provisioning

- `installer/provision-hosting-home.py` checks an enabled hosting account, reserves a stable Linux login under the common flock, creates a locked non-login identity and records its UID/GID in a private root-owned registry. The home is root-owned and only its account group can traverse it. Existing unmanaged users, groups, homes and symlinks are refused.
- On the same Ubuntu VM, `sudo python3 -I -B tests/test-hosting-homes-live.py` passed (1/1, exit 0). The fixture created two real Linux identities under a disposable home parent and verified repeated provision, account traversal, peer denial and symlink collision rejection. The synthetic identities were removed by the test. The operator helper has no automatic account-lifecycle or serving integration.

#### Prepare site content for migration

- `installer/stage-hosting-layout.py` opens the confirmed desired layout under the shared lock, rejects changed ownership and destination collisions, checks the legacy site with the existing worker manifest, copies it into one private staging directory per account, verifies the content revision, and syncs files and a journal before returning. Existing serving paths and their rollback sources remain active.
- On the same Ubuntu VM, `sudo python3 -I -B tests/test-hosting-homes-live.py` passed (1/1, exit 0) with an extended fixture that verified the private copy and secret-file mode, preserved the legacy content, and rejected a second staging attempt. No working website was cut over.
- Read-only VM inventory found 2 enabled hosting accounts, 0 assigned domains and 0 saved layouts outside disposable test execution. Existing preview sites remain operator-managed. Explicit account and primary-domain selections are needed before migration of any existing site. The service namespace mapping, synchronized cutover and rollback drill remain open.

#### Disposable route cutover and rollback

- Ubuntu 24.04.5 VM with v0.5.14 installed: `sudo python3 -I -B tests/test-hosting-homes-live.py` passed (1/1, exit 0). The fixture starts a disposable unprivileged Nginx systemd service with an explicit read-only account-directory bind mount, isolated loopback ports and a hostname-verified TLS certificate.
- The check switched HTTP and HTTPS from the legacy fixture root to the staged account home. Hidden-file requests returned 404. The existing File Manager tree exchange served the new revision through both listeners, including after a service restart. An inaccessible destination forced automatic route rollback. Returning to the legacy path preserved post-cutover edits and retained the original content separately.
- The disposable service, paths and Linux identities were removed. The installed vhosts and ownership records were outside the fixture. The test did not cover migration of an existing installed vhost, PHP routing cutover and coordinated activation of the installed API/worker; keep these gates open.

#### Existing preview site staging — 2026-12-11

- The operator confirmed ownership of the existing preview site. The installed v0.5.14 administrator API assigned it to the designated hosting account, confirmed it as the primary domain and saved the desired `public_html` root. The current service route still points to the legacy document root.
- The operator staging command created the account's Linux home and verified a private staging copy with a journal. The stage directory has mode 0700. The installed API and Nginx remained active, and the existing site's HTTP check passed. The staged content and journal remain on the VM for the next step.
- The next gate is a coordinated switch of the installed API/worker and Nginx paths with the existing PHP isolation and rollback behavior preserved. Recheck the stored ownership and content revision before switching. Reuse the disposable route test as regression coverage.

#### Requested installed cutover for bluecloude.test

| Step | State | Acceptance |
| --- | --- | --- |
| Review saved ownership, staging journal and deployed configuration | Passed | Confirm staged and active revisions match. Inventory every listener and file consumer. |
| Integrate the active path and recovery | Installed in v0.5.15 | Nginx HTTP/TLS, File Manager path and inventory must agree. Keep the existing PHP service isolated and guard ownership transfer. |
| Apply to the VM and drill rollback | Passed for bluecloude.test | Exercise the live site over HTTP/TLS, fixed PHP runtime and a reversible File Manager edit. Verify a return to the old route and then the intended final route. |

The tested disposable design mounts the account directory, so an atomic exchange of a child document root remains visible. The installed service must use the same boundary. Mounting the document-root inode itself would break File Manager atomic edits.

- v0.5.15 integrates an operator-published active root, a persistent account-directory bind mount, and a narrow Nginx supplementary group. The PHP diagnostic remains on its original isolated service and socket. Static workers use the same mounted home with private snapshots, the API reports the physical root, and ownership transfers of a migrated site are rejected until its root is rolled back.
- The operator cutover checks the staged and current revisions, verified managed vhost templates, and confirmed ownership under the shared lock. Route changes are journaled and check HTTP, verified TLS and any configured PHP diagnostic. Rollback copies the current active content to the legacy path while preserving the original legacy tree in private storage.
- Bash syntax and v0.5.15 release consistency passed. Installed cutover, rollback and File Manager verification pending.

- VM production build and v0.5.14 to v0.5.15 update from `5b39c10` passed. The installed smoke suite passed while the site was still on the legacy route. The operator then activated the new root and the switch command verified HTTP, certificate-verified HTTPS and the isolated PHP-FPM diagnostic. The File Manager write and rollback drill are next.

- Installed target drill for the live preview site passed. The administrator API reported `/home/bcacct-1/public_html`. A reversible File Manager probe was created there, remained readable over HTTP and through File Manager after rollback to the legacy path, and was removed after reactivating the account root. The test confirmed the removed probe returned 404 on the active site.
- The full installed Nginx suite and the independent installed PHP-FPM suite passed, as did `bash tests/test-local.sh` (all exit 0). The PHP diagnostic remains the fixed isolated pilot. The live Linux mount identifies `/home/bcacct-1` as its source; API, Nginx and the static socket are active.

- Full `bash tests/test-auth-live.sh` after the cutover passed on the Ubuntu VM against deployed build `5b39c10` (exit 0). It covered authenticated ownership, concurrent edits, two PHP-FPM runtimes and peer isolation, session survival across restart, installed Nginx HTTP/TLS checks and Chromium (1/1 in 11.0 s).
- The hardened operator tool from `9d705f5` then passed a separate installed rollback and reactivation. The active journal points to a verified retained private rollback directory. The final live document root for bluecloude.test is `/home/bcacct-1/public_html`. The operator tool is limited to one primary domain and a direct-child root; bulk and nested-root cutovers remain open.

#### Nested roots and per-domain cutover

- The operator CLI accepts an optional domain from a staged account layout. Omit it for the primary domain and existing primary journal. Other domains use separate state files, so activating or restoring one site does not rewrite another site's journal or paths.
- Nested roots use verified root-owned parents within the account home. Symlinks and filesystem boundaries in parent paths are rejected. Activation still requires the complete saved layout to match the staged journal. Rollback checks current ownership and the active route against that site's journal so a desired-layout change cannot strand a live root.
- Ubuntu 24.04.5 VM: `sudo python3 -I -B tests/test-hosting-homes-live.py` passed (1/1, exit 0). The fixture staged two domains, served one from `apps/web/public`, kept the second vhost unchanged, verified atomic edits over HTTP and HTTPS and tested restart and rollback. It also checked domain selection, ownership refusal and symlink rejection. The installed bluecloude.test root was outside the fixture.
- The operator procedure applies one confirmed site at a time. A batch cutover and recovery after an interrupted switch remain separate acceptance items.

#### Batch cutover and interruption recovery

| Step | State | Acceptance |
| --- | --- | --- |
| Journal and start-to-finish batch operation | Passed on the VM | Preflight every candidate, record all previous routes and reversible file replacements, then apply one batch under the shared lock. |
| Automatic interrupted-operation recovery | Passed for killed activation and rollback | Recovery detects which file exchanges completed, restores the previous routes and verifies every domain before reopening mutations. |
| Ubuntu VM acceptance and Git sync | Passed on the VM | Exercise batch activation and rollback on two disposable sites, terminate the batch mid-switch, and verify recovery and cleanup. Record the exact test and commit. |

- v0.5.16 implements per-account batch activation and rollback. The complete route and file metadata is journaled before changes, all routes switch during one Nginx restart, and a pending guard blocks File Manager, ownership and hosting configuration mutations during recovery. The recovery timer retries a root-owned pending journal under the shared lock. Installed VM and interruption validation are pending.

- Ubuntu 24.04.5 VM at installed v0.5.16 build `44f2bd2`: build, update, VM smoke, and recovery timer checks passed. The installed `sudo python3 -I -B tests/test-hosting-batch-live.py` from `807f89c` exited 0 on two disposable vhosts. The timer recovered an activation killed after the first route update and a rollback killed after the first directory exchange. A normal batch rollback then retained and served a post-cutover File Manager edit from the legacy route. The test disabled the disposable login and removed its home mount. Static test vhosts were returned to the legacy pool.
- Full v0.5.16 regression passed on 2026-12-11 against deployed build `44f2bd2`: on the Ubuntu VM, `bash tests/test-local.sh` exited 0 and `bash tests/test-auth-live.sh` exited 0 (release consistency, `test-vm.sh`, `panel-ui` 16/16, authenticated roles/ownership, static ZIP publication/rollback, File Manager and concurrent edit protection, multi-runtime isolation, session survival across systemd restart, Playwright Chromium `e2e/dashboard.spec.ts` 1/1 in 10.1 s, installed Nginx HTTP/TLS checks on all configured preview domains, and live PHP-FPM preview with cgroup limits). Local Windows `python tests/test-release-consistency.py` (0.5.16) and `panel-ui` `npm.cmd test` (16/16) also exited 0. Next acceptance gate: owner confirmation of v0.5.16, then proceed to the next staged hosting slice (active-root/layout controls in UI/API, ownership transfer with active home roots, or account-level resource/quota enforcement).

#### v0.5.17 — Account home layout UI

- Added administrator-only Account Home Layout controls in `panel-ui/src/HostingLayoutPanel.tsx` (mounted in `panel-ui/src/HostingAccounts.tsx`) backed by the existing `GET`/`POST /api/v1/admin/hosting/layout` endpoints, with shared client-side validation in `panel-ui/src/hostingLayout.ts` and unit tests in `panel-ui/tests/hostingLayout.test.mjs`. Also surfaced `Document root` in the Assigned websites table and an explicit error message for `active_document_root` (HTTP 409) when reassigning a migrated site. Saving updates the desired layout registry; physical cutover remains an explicit operator step. Schema v4 is retained and direct upgrade from v0.5.16 is supported.
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build` (`tsc --noEmit && vite build`), and `python tests/test-release-consistency.py` (0.5.17).
- Ubuntu 24.04.5 VM at `48804d6`: `bash installer/update.sh` built and activated v0.5.17 from v0.5.16 (exit 0, v0.5.16 retained). `bash tests/test-local.sh` exited 0 and `bash tests/test-auth-live.sh` exited 0 (release consistency 0.5.17, `test-vm.sh`, `panel-ui` 19/19, authenticated roles/ownership, static ZIP publication/rollback, File Manager and concurrent edits, multi-runtime isolation, session survival across systemd restart, Playwright Chromium `e2e/dashboard.spec.ts` 1/1 in 11.4 s, installed Nginx HTTP/TLS checks, and live PHP-FPM preview with cgroup limits).

#### v0.5.18 — Package and account cgroup v2 resource limits (schema v5)

- Added ordered SQLite migration `0005_resource_limits.sql` adding `cpu_quota_percent` (10–800%), `memory_max_mb` (32–65536 MiB), and `tasks_max` (8–4096) to `hosting_packages` and `hosting_accounts`, with transactional package-to-account propagation in `panel-api/internal/storage/hosting.go`, API support in `panel-api/internal/api/hosting_linux.go`, and UI controls/display in `panel-ui/src/HostingAccounts.tsx`.
- Added root-owned account cgroup v2 slice enforcer `installer/apply-account-limits.py` (`bluecloude-acct-<id>.slice` with `CPUQuota`, `MemoryMax`, `TasksMax`, `IOAccounting=yes`) and independent live kernel verification test `tests/test-account-limits-live.py`.
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build`, and `python tests/test-release-consistency.py` (0.5.18).
- Ubuntu 24.04.5 VM at `82557ea` / `0ada8bf`: `bash tests/test-local.sh` exited 0 (including schema v5 and package resource propagation tests). `bash installer/update.sh` upgraded v0.5.17 to v0.5.18 with cold SQLite backup and schema v5 verification (exit 0, v0.5.17 retained). `sudo python3 -I -B tests/test-account-limits-live.py` exited 0, verifying real kernel `cpu.max`, `memory.max`, and `pids.max` on a live `systemd-run` process inside `bluecloude-acct-999901.slice` and live propagation after limit update. `bash tests/test-auth-live.sh` exited 0 (`test-vm.sh` schema v5, `panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 10.8 s, Nginx HTTP/TLS, PHP-FPM cgroup preview).

#### v0.5.19 — Account slice PHP-FPM attachment and aggregate cgroup statistics

- Extended `installer/apply-account-limits.py` to attach owned PHP-FPM preview units to `bluecloude-acct-<id>.slice` via systemd drop-ins (`10-account-slice.conf`) and clean them up on `--remove`.
- Extended `panel-api/internal/api/runtime_stats_linux.go` (with `TestAccountSliceRuntimeStatistics` in `runtime_stats_linux_test.go`) to discover PHP-FPM units inside account slices and collect real aggregate account-slice kernel cgroup v2 counters (`cpu.stat`, `cpu.max`, `memory.current`, `memory.max`, `memory.events`, `pids.current`, `pids.max`, `pids.events`, `io.stat`) in the same sampling window.
- Updated `panel-ui/src/RuntimeStatistics.tsx` to display the enforced account cgroup v2 slice aggregate when active.
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build`, and `python tests/test-release-consistency.py` (0.5.19).
- Ubuntu 24.04.5 VM at `583e04e`: `bash tests/test-local.sh` exited 0 (`panel-api/internal/api` 1.296s), `bash installer/update.sh` upgraded v0.5.18 to v0.5.19 (exit 0, v0.5.18 retained, schema v5 verified), `sudo python3 -I -B tests/test-account-limits-live.py` exited 0, and `bash tests/test-auth-live.sh` exited 0 (`panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 10.7 s, Nginx HTTP/TLS, PHP-FPM cgroup preview).

#### v0.5.20 — Account disk and inode quotas (schema v6) and storage accounting

- Added ordered SQLite migration `0006_disk_quotas.sql` adding `disk_quota_mb` (64–1048576 MiB) and `inode_quota` (500–10000000) to `hosting_packages` and `hosting_accounts`, with transactional package-to-account propagation in `panel-api/internal/storage/hosting.go`, API support in `panel-api/internal/api/hosting_linux.go`, and UI controls/display in `panel-ui/src/HostingAccounts.tsx`.
- Added root-owned storage accounting script `installer/check-account-storage.py` (exact allocated 512-byte blocks, logical bytes, inode count, hardlink deduplication, same-device/no-symlink traversal, and honest `findmnt` kernel quota mount detection) and live acceptance test `tests/test-account-storage-live.py`.
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build`, and `python tests/test-release-consistency.py` (0.5.20).
- Ubuntu 24.04.5 VM at `c35e4c0`: `bash tests/test-local.sh` exited 0 (`panel-api/internal/storage` 1.008s), `bash installer/update.sh` upgraded v0.5.19 to v0.5.20 with cold SQLite backup and schema v6 verification (exit 0, v0.5.19 retained), `sudo python3 -I -B tests/test-account-storage-live.py` exited 0, `sudo python3 -I -B tests/test-account-limits-live.py` exited 0, and `bash tests/test-auth-live.sh` exited 0 (`test-vm.sh` schema v6, `panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 10.8 s, Nginx HTTP/TLS, PHP-FPM cgroup preview).

#### v0.5.21 — MariaDB provisioning, database quotas (schema v7), and SQL isolation

- Added ordered SQLite migration `0007_databases.sql` adding `max_databases` (0–100, where 0 disables database creation) to `hosting_packages` and `hosting_accounts`, and `hosting_databases` table with `bc_*` namespace constraints. Extended `panel-api/internal/storage/hosting.go`, `panel-api/internal/api/hosting_linux.go` (`GET /api/v1/admin/hosting/databases`, `GET /api/v1/account/databases`), and `panel-ui/src/HostingAccounts.tsx`.
- Added idempotent loopback-only MariaDB provisioner `installer/provision-mariadb.sh` (`bind-address = 127.0.0.1`, `local_infile = 0`), root-only least-privilege lifecycle script `installer/manage-mariadb.py`, and live cross-tenant SQL isolation test `tests/test-mariadb-live.py`.
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build`, and `python tests/test-release-consistency.py` (0.5.21).
- Ubuntu 24.04.5 VM at `f473602`: `bash tests/test-local.sh` exited 0 (`panel-api/internal/storage` 1.008s), `bash installer/update.sh` upgraded v0.5.20 to v0.5.21 with cold SQLite backup and schema v7 verification (exit 0, v0.5.20 retained), `sudo bash installer/provision-mariadb.sh` installed and locked MariaDB to `127.0.0.1:3306` (exit 0), `sudo python3 -I -B tests/test-mariadb-live.py` exited 0 (verified loopback-only port 3306, isolated own-DB queries, cross-tenant DB denial, `mysql.user` denial, and cleanup), and `bash tests/test-auth-live.sh` exited 0 (`test-vm.sh` schema v7, `panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 11.1 s, Nginx HTTP/TLS, PHP-FPM cgroup preview).

#### v0.5.22 — Self-service MariaDB socket worker, API, and browser UI

- Added restricted systemd socket worker (`bluecloude-mariadb.socket` on `/run/hosting-panel/mariadb.sock` `root:hosting-panel-api:660`, `bluecloude-mariadb@.service`, `installer/mariadb-request.py`) installed and enabled by `installer/install-site-worker.sh`.
- Added owner-scoped transactional database create/delete in `panel-api/internal/storage/hosting.go` (enforcing `max_databases` including `0` = disabled, with storage integration tests in `hosting_integration_test.go`), API endpoints (`POST /api/v1/admin/hosting/databases/{create,delete}`, `POST /api/v1/account/databases/{create,delete}`) in `panel-api/internal/api/hosting_linux.go` + `mariadb_worker_linux.go`, and browser UI in `panel-ui/src/DatabasesPanel.tsx` (mounted in `HostingAccounts.tsx`, displaying generated password once).
- Local Windows verification passed (exit 0): `panel-ui` `npm.cmd test` (19/19), `npm.cmd run build`, and `python tests/test-release-consistency.py` (0.5.22).
- Ubuntu 24.04.5 VM at `b8e28a1`: `bash tests/test-local.sh` exited 0, `bash installer/update.sh` upgraded v0.5.21 to v0.5.22 (exit 0, v0.5.21 retained, schema v7 verified, `bluecloude-mariadb.socket` active), `sudo python3 -I -B tests/test-mariadb-live.py` exited 0, and `bash tests/test-auth-live.sh` exited 0 (`test-vm.sh` verified `/run/hosting-panel/mariadb.sock` permissions and `nobody` denial, `panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1, Nginx HTTP/TLS, PHP-FPM cgroup preview).

#### v0.5.23 — Stabilization (Gate 1 & Gate 2) and Clean Installation Drill

- **Gate 1 (MariaDB security & durability, schema v8):**
  - Fixed database-level `GRANT` underscore wildcard vulnerability in `installer/manage-mariadb.py` by escaping `_` as `\_` in `GRANT ALL PRIVILEGES ON \`<escaped_db>\`.*` for both `localhost` and `127.0.0.1`.
  - Added ordered migration `0008_database_states.sql` adding durable `state` (`creating`, `active`, `deleting`, `failed`) to `hosting_databases`. Updated `panel-api/internal/storage/hosting.go` and `panel-api/internal/api/hosting_linux.go` so creation transitions `creating -> active|failed` and deletion transitions `-> deleting` BEFORE calling the MariaDB worker and removes the SQLite row ONLY after MariaDB drop succeeds (never losing the tracking record on worker failure). Displayed `state` in `panel-ui/src/DatabasesPanel.tsx`.
  - Extended `tests/test-mariadb-live.py` to verify raw `SHOW GRANTS` escaping and test an adversarial underscore-wildcard lookalike schema (`bc_999901_a_b` vs `bc_999901_axb`).
- **Gate 2 (Uninstaller, Installer MariaDB integration, Clean Install Drill on VM `yuozy`):**
  - Created `installer/uninstall.sh` with `--dry-run`, `--keep-data`, and `--purge --confirm-hostname <hostname>`, bounded path/symlink guards, unresolved `.root-batch-pending` refusal, verified BlueCloude-only MariaDB/mount/user/drop-in/unit cleanup, and idempotency.
  - Integrated `provision-mariadb.sh`, `bluecloude-mariadb.socket`, and proxy environment forwarding into `installer/install.sh` and `installer/update.sh`.
  - **Clean-install drill defects caught & fixed:** (1) `uninstall.sh` updated (`38f73fc`) to remove stale `bluecloude-preview-nginx.service.d/60-home-bcacct-*.conf` and `bluecloude-static-publish@.service.d/60-home-bcacct-*.conf` drop-ins; (2) `provision-nginx.sh` updated to ignore internal dotfiles (`! -name '.*'`) when checking an empty preview document directory during fresh install.
  - **Pre-purge backup:** verified cold SQLite (`PRAGMA quick_check` ok), `/etc/hosting-panel`, and `/home/bcacct-*` archived under `/var/backups/bluecloude-pre-clean-20261211` (mode `0700`/`0600`).
  - **Uninstall + Idempotency:** `--dry-run` (exit 0), `--purge --confirm-hostname yuozy` run twice back-to-back (both exit 0, `POST_PURGE_CLEAN_OK`, zero stale panel paths/homes/users; SSH, `yousef`, `~/hosting-panel`, and backups preserved).
  - **Fresh install:** `sudo bash installer/install.sh` on Ubuntu 24.04.5 VM `yuozy` at `0cd6a55`+fixes installed `v0.5.23` (schema v8, fresh admin ID 1, Nginx 8080/8444, MariaDB loopback 3306 `local_infile=0`, PHP 8.3 FPM UID 996, all 3 worker sockets + recovery timer) with exit 0.
  - **Full acceptance on clean install (all exit 0):**
    - `python3 tests/test-release-consistency.py` (0.5.23)
    - `bash tests/test-local.sh` (`panel-api/internal/storage` 1.007s)
    - `sudo bash tests/test-vm.sh` (`hosting schema v8`, `/run/hosting-panel/mariadb.sock` 660, `nobody` denied)
    - `sudo python3 -I -B tests/test-mariadb-live.py` (loopback 3306, escaped `SHOW GRANTS`, lookalike `bc_999901_axb` denied, cross-tenant & `mysql.user` denied)
    - `sudo python3 -I -B tests/test-account-limits-live.py` (kernel cgroup v2 `cpu.max`/`memory.max`/`pids.max`)
    - `sudo python3 -I -B tests/test-account-storage-live.py` (allocated/logical bytes, inodes, hardlink dedup, no symlink traversal)
    - `sudo python3 -I -B tests/test-hosting-homes-live.py` (1/1 in 2.118s)
    - `sudo python3 -I -B tests/test-hosting-batch-live.py` (killed activation & rollback timer recovery)
    - `bash tests/test-auth-live.sh` (`panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 9.9 s, Nginx HTTP/TLS, PHP-FPM cgroup preview)
- **Next gates (Gate 3 & Gate 4):** automatic Linux home/identity provisioning on account creation and domain provisioning, automatic cgroup slice reconciliation on package/account changes, real account-first physical File Manager, then isolated customer PHP & WordPress hosting.

#### Preflight checks and v0.5.24 — Gate 3 Automatic Account Provisioning & Package Propagation

- **Preflight (all exit 0):**
  - Committed `RULE.md` and fixed link in `AGENTS.md` (`c9f741a`).
  - Real VM reboot test (`yuozy`: boot `2026-12-11 15:48:12` -> `2026-12-11 19:55:15`): all 9 services/sockets/timers (`hosting-panel-api.service`, `hosting-panel-agent.socket`, `bluecloude-preview-nginx.service`, `bluecloude-site-create.socket`, `bluecloude-static-publish.socket`, `bluecloude-mariadb.socket`, `bluecloude-root-recovery.timer`, `mariadb.service`, `bluecloude-php-preview@bcphp-a0cea7e1fb83a435c707.service`) came up `active` automatically and `tests/test-vm.sh` passed.
  - Caught & fixed reboot lock persistence defect (`3a8c534`): installed `/etc/tmpfiles.d/bluecloude-panel.conf` (`f /run/lock/bluecloude-preview-sites.lock 0644 root root -`) so the shared hosting lock survives `/run/lock` tmpfs reboots.
  - `sudo python3 -I -B tests/test-mariadb-recovery-live.py` passed (exit 0): verified isolated `v0.5.22 (schema v7) -> v0.5.23 (schema v8)` upgrade preserving existing DB rows as `active`, verified MariaDB logical `mariadb-dump` + drop + restore drill (`bc_999903_bak`), and verified API-to-MariaDB worker-down recovery (`failed` and `deleting` durable states retained while `bluecloude-mariadb.socket` stopped, then cleaned up cleanly after restart).
- **Gate 3 (`v0.5.24`, commits `ed4b3b9` & `4d39eed`):**
  - Added restricted account provisioning socket worker (`bluecloude-account.socket` on `/run/hosting-panel/account.sock` `root:hosting-panel-api:660`, `bluecloude-account@.service`, `installer/account-request.py`, `panel-api/internal/api/account_worker_linux.go`).
  - Wired `POST /api/v1/admin/hosting/account` to automatically provision `bcacct-<id>` Linux UID/GID, `/home/bcacct-<id>`, and `bluecloude-acct-<id>.slice` (and remove slice on `max_sites: 0`), and wired `POST /api/v1/admin/hosting/package` to automatically propagate live kernel cgroup v2 slice limits to every linked account.
  - Ubuntu 24.04.5 VM: `bash tests/test-local.sh` exited 0, `bash installer/update.sh` upgraded v0.5.23 to v0.5.24 (exit 0, v0.5.23 retained, schema v8 verified), `sudo python3 -I -B tests/test-gate3-account-lifecycle-live.py` exited 0 (`bcacct-9`, `/home/bcacct-9`, `bluecloude-acct-9.slice`: verified kernel `cpu.max`/`memory.max`/`pids.max` `80%/192MiB/40` -> live package propagation `125%/256MiB/64`), and `bash tests/test-auth-live.sh` exited 0 (`test-vm.sh` verified `/run/hosting-panel/account.sock` `660` & `nobody` denial, `panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 8.5 s, Nginx HTTP/TLS, PHP-FPM cgroup preview).
- **Gate 5 (`v0.5.25`, commits `9613b1d` & `45ea8fb`) — Dynamic Isolated Account PHP-FPM Hosting:**
  - Added `installer/provision-php-extensions.sh` (installs `php8.3-mysql`, `xml`, `mbstring`, `curl`, `gd`, `zip`, `intl` without touching or starting distribution `php8.3-fpm`), `installer/systemd/bluecloude-php-account@.service` (per-account `User=%i`/`Group=%i`, `Slice=bluecloude-acct-<id>.slice` drop-in, `ReadWritePaths=/home/%i`, `InaccessiblePaths` for panel & peers, `RestrictAddressFamilies=AF_UNIX AF_INET`), and `installer/enable-account-php.py` (per-account FPM pool, Nginx `SupplementaryGroups` + `BindReadOnlyPaths`, WordPress `try_files $uri $uri/ /index.php?$args;`, dotfile block, FastCGI `.php` routing so stopped FPM returns HTTP 502 and never downloads `.php` source).
  - Ubuntu 24.04.5 VM: `bash tests/test-local.sh` (exit 0), `bash installer/update.sh` upgraded v0.5.24 to v0.5.25 (exit 0, schema v8 verified, 8 PHP extensions verified), `sudo python3 -I -B tests/test-gate5-dynamic-php-live.py` exited 0 (`qa-dyn-2d4af8e3.test`: verified MariaDB CRUD over loopback, UID isolation, cross-tenant/panel denial, rewrites, `.env` 404, 502-on-FPM-stop without source leak, and `bluecloude-acct-<id>.slice` membership), and `bash tests/test-auth-live.sh` exited 0 (`panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 10.5 s).
- **Gate 4 (`v0.5.26`, commits `85c5c7f`, `0b06a6e`, `630b086`, `1d0412f`, `53dd6cf`, `1d7f6b4`) — Native Account File Manager & Zero-SSH PHP Enablement:**
  - Added dedicated socket worker (`bluecloude-home-files.socket` on `/run/hosting-panel/home-files.sock` `root:hosting-panel-api:660`, `bluecloude-home-files@.service`, `installer/home-files-request.py`) that validates `account_id` and drops OS privileges (`setgroups([])`, `setgid`, `setuid`) to `bcacct-<id>:bcacct-<id>` before touching any file, enforcing strict path containment, symlink denial, and account `disk_quota_mb`/`inode_quota` limits.
  - Added streaming binary upload (64 MiB), streaming download (128 MiB), UTF-8 read/edit (2 MiB), `mkdir`, `create`, `chmod`, `rename`, `move`, `copy`, `compress` (ZIP), `extract` (safe ZIP up to 10,000 entries / 256 MiB with ZipSlip & symlink checks), and `.bluecloude-trash/` Trash/Restore/Empty in `panel-api/internal/api/home_files_linux.go` and `panel-ui/src/AccountFileManager.tsx`.
  - Updated `panel-ui/src/FileManagerPage.tsx` so regular users open directly at `/home/bcacct-<id>` with no domain dropdown or artificial Document Root list, while administrators select an account to manage its real Home (retaining unassigned static pool separately).
  - Wired zero-SSH dynamic PHP enablement (`POST /api/v1/admin/hosting/php/enable` and `POST /api/v1/account/php/enable` via `account-request.py` -> `enable-account-php.py`), upgraded Nginx account-home mounting to reboot-safe read-only `BindReadOnlyPaths`, and synchronized `contracts/api/v1/openapi.yaml` (`0.5.26`, 51 paths) and `README.md`.
  - Ubuntu 24.04.5 VM: `bash tests/test-local.sh` (exit 0), `bash installer/update.sh` upgraded v0.5.25 to v0.5.26 (exit 0, `tsc --noEmit && vite build` passed, schema v8 verified), `sudo python3 -I -B tests/test-gate4-home-files-live.py` exited 0 (`qa-fm-29c718f2.test`: all file ops, native Linux UID/GID, path traversal 400, symlink escape 400, cross-tenant 403, inode quota 409, and zero-SSH PHP enablement verified), and `bash tests/test-auth-live.sh` exited 0 (`panel-ui` 19/19, Chromium `e2e/dashboard.spec.ts` 1/1 in 9.2 s including real tenant Native Account File Manager flow).
- **Gate 6 (`v0.5.26`, commit `cd9d931`) — Real Official WordPress Live Acceptance:**
  - `sudo python3 -I -B tests/test-gate6-wordpress-live.py` exited 0 (`qa-wp-1ec365fb.test`): zero-SSH panel provisioning (account + domain + MariaDB database), 43 MiB official `wordpress.org/latest.zip` streaming upload & extraction via Native Account File Manager, zero-SSH dynamic PHP-FPM enablement, real HTTPS `setup-config.php` + `install.php` (`wp-config.php` owned by `bcacct-<id>`), WordPress Dashboard login, Themes & Plugins screens, real Media Upload (PNG stored in `wp-content/uploads` as `bcacct-<id>`), Pretty Permalinks (`/%postname%/` -> `/hello-world/` HTTP 200), kernel cgroup v2 `bluecloude-acct-<id>.slice` verification, service restart persistence (`mariadb` + `bluecloude-preview-nginx` + `bluecloude-php-account@`), and live `mariadb-dump` backup/restore recovery.
- **Next milestones:** Account-level backup/restore UI, SFTP/cron/mail/DNS/ACME public hosting readiness, and independent Apache driver (per `docs/production-roadmap.md`).

#### v0.5.27 — Dynamic routing and native-home security candidate

- Baseline: exported commit `1766975`, v0.5.26, schema v8; prior VM acceptance is reported by the owner's agent. No new schema migration.
- Harden managed dynamic Nginx pairs, preserve them during TLS reconciliation, prevent active-route ownership changes, and reject unsafe or overlapping activation roots. Provide explicit PHP enablement in the existing hosting UI. No automatic move of legacy static content.
- Native home File Manager uses a pinned directory, chroot, permanent UID/GID drop, and per-home advisory lock. This does not confine PHP processes or make file changes transactional.
- Locally verified: release consistency, Go race and vet (default tags), 19 frontend unit tests, 14 static publisher tests, five security tests (real Nginx HTTP/TLS plus chroot and directory boundaries), TypeScript transpilation. Full React build blocked by missing offline yallist dependency; tagged authentication/SQLite build and actual systemd/FPM remain VM acceptance.
- VM gate: backup/snapshot first; upgrade from v0.5.26 with a retained dynamic fixture, verify HTTP/TLS and actual PHP response after update and reboot; run full auth acceptance, Gate 4, Gate 5 (including new negative cases) and Gate 6. Verify fresh install separately.
- Next release blockers: durable domain/account lifecycle and suspension/transfer, recoverable routing transactions, kernel disk/inode quotas for PHP writes, PHP egress/isolation hardening and account backup/restore. Then SFTP/Cron and public DNS/ACME; email and independent Apache driver remain on the roadmap.

#### v0.5.27 VM evidence and 0.6 release gate preparation

- Owner-provided VM log, deployed commit `b39d3cbe521e6520c58a27a76965faf85aaa0769`: production frontend build and update exited 0; schema v8 and 19 UI unit tests passed. Auth API acceptance passed through logout, but Chromium exited 1 on obsolete Domains scope text. Full acceptance is not green. Dynamic security 5/5, Gate 4, Gate 5 and Gate 6 passed in separate live runs; WordPress disposable fixture was cleaned up. Update hardened 0 existing dynamic vhosts; upgrade/reboot with an existing dynamic site remains unverified.
- Preparatory source changes (not a release): align the browser assertion with the actual English locale; add opt-in WordPress `--retain-on-success` and read-only `--verify-retained DOMAIN` acceptance modes to support live-site upgrade/reboot testing. Syntax and text matching locally checked; new live modes and Chromium rerun pending on VM. Do not bypass deployed commit checks in `test-auth-live.sh`. The next complete release must contain the updated browser test.
- Owner requires complete vertical milestones, not fragmented feature previews. Detailed mandatory scope and acceptance criteria: `docs/release-gates-0.6.md`. Next milestone is v0.6.0 Account & Domain Management; do not bump the version or label it complete until its implementation and mandatory acceptance are complete.

#### Target v0.6.0 — account/domain lifecycle development checkpoint (not a release)

- Base: owner-reported `b39d3cb` v0.5.27 on Ubuntu VM, with release-gate test preparation overlaid. The previous browser suite failed only on the obsolete Domains scope assertion; its corrected test is included, not yet rerun on the VM. Dynamic security, Gate 4/5/6 and build/update passed as reported by the owner.
- Implemented: native domain SQLite v9 desired-operation reservation; owner/admin CRUD of routes, explicit primary designation, relative document roots, static/PHP selection, per-domain suspend/resume, removal retaining files, durable generation retry, root journal and exact route-pair checking; route-specific HTTP/HTTPS verification; legacy lifecycle bypass guards; account/package errors surfaced and database-count quota checks. Native Domains UI uses existing controls and scopes normal users to their own account. Existing preview sites remain separate.
- Local evidence: release-marker consistency, default-tag Go race tests and vet, 19 frontend unit tests, TypeScript syntax transpilation, 5 prior dynamic security tests, 5 new native tests including SQLite v8-to-v9 migration, root journal fault injection, real certificate generation, real Nginx HTTP/TLS and suspend behavior. Syntax and OpenAPI YAML validation. No actual installed systemd/PHP-FPM or authenticated build in this environment.
- Added `tests/test-native-domains-live.py` and tagged storage integration coverage. Both still require VM acceptance. The retained WordPress acceptance option and repaired Chromium test from the release-gates package are included.
- OPEN before release: full account suspend/resume/termination and service cleanup (including dormant shared PHP services), safe populated cross-account transfer and legacy-to-native migration, atomic primary replacement, writable account Home root with all privileged helpers audited, automatic restart recovery/retry orchestration, quota reconciliation state across all linked accounts, complete real UI end-to-end account/domain workflow, clean install and actual upgrade with retained WordPress and reboot. Do not certify v0.6.0 or merge/deploy this candidate to the normal VM. Explicit development opt-in protects install/update; only a disposable cloned snapshot is appropriate. The target version is synchronized for candidate builds, not a release approval.
- Final local check also passed all 14 static-file tests. The tagged authenticated/SQLite Go test attempt was blocked by the missing pinned `golang.org/x/crypto/argon2` dependency; offline `npm ci` was blocked by uncached `yallist` 3.1.1. Neither full build nor tagged test success is claimed.


#### Target v0.6.0 — interrupted domain operation recovery (development, not a release)

- Source: owner-provided export labeled `4cd7fbd` (no Git metadata in ZIP; exact committed revision not independently verified). `RULE.md` referenced by AGENTS.md is absent from the export; AGENT.md, PLAN.md, ADRs and release-gate constraints were applied. No conflicting architectural change or version/schema bump.
- Implemented: API checks pending generations every 30 seconds, claims at most one after the 120-second worker grace period under the existing hosting slot/lock, persists the claim timestamp and audits system claim/results. No automatic replay of failed rows. Manual retries of fresh pending rows return HTTP 409. Shutdown cancellation retains unresolved pending state. Worker rechecks requested account ID before provisioning and under lock. UI polls only pending domain inventory (15 seconds); existing layout is unchanged. No new endpoint or migration.
- Added: tagged SQLite claim/age/audit/stale-generation coverage; root worker wrong-account rejection; opt-in disposable live lost-completion simulation (`tests/test-native-domains-live.py --test-recovery`) with a matching deployed commit. The latter is not a real power-loss test. See `docs/0.6.0-vm-acceptance.md` for fresh/install, retained WordPress upgrade, reboot, acceptance and recovery commands. README install commands now match the development opt-in guard.
- Local evidence: `bash tests/test-local.sh` exit 0 (default tags, race and vet); `python3 -I -B tests/test-managed-domains.py` 6/6; `python3 -I -B tests/test-dynamic-security.py` 5/5; `python3 -I -B tests/test-static-publish.py` 14/14; `python3 tests/test-release-consistency.py` exit 0; `cd panel-ui && npm test` 19/19. Python AST, English JSON and OpenAPI YAML parse checks passed. TypeScript 5.8.3 transpileModule for changed TSX reported 0 syntax errors (not a full type check). Pinned Go toolchain check (`GOTOOLCHAIN=go1.27.5 GOPROXY=off go version`) exit 1, toolchain unavailable in this sandbox; disposable `npm ci --offline` exit 1, missing cached yallist 3.1.1. Authenticated Go/SQLite integration, full frontend build, actual systemd recovery, full browser and WordPress/upgrade/reboot acceptance remain unverified.
- OPEN: complete account provisioning/suspend/resume/termination, service cleanup, populated transfer and legacy migration, atomic primary replacement, writable account Home confinement, account/package reconciliation, crash/power-loss and concurrent real-worker acceptance, full UI flows, fresh install and retained WordPress upgrade/reboot. This increment is not release acceptance. Do not merge to normal release or deploy to the working VM; the development candidate retains its explicit opt-in. Same-version updater does not replace API/UI binaries. Next: verify this checkpoint on disposable VM, fix failures, then continue account lifecycle and resource cleanup under the 0.6.0 gate.


#### Target v0.6.0 — unused shared PHP runtime retirement (development, not a release)

- Owner workflow clarification: development increments go directly to `main` until v1.0. This supersedes previous separate-branch guidance; release gates and disposable VM deployment safeguards remain unchanged. The source is the `4cd7fbd` export plus the previous domain-recovery ZIP; no independently verified new Git commit is available in this environment. `RULE.md` is still absent.
- Implemented: after verifying the replacement native route, stop and disable only the account PHP-FPM instance that is no longer needed following PHP suspension, deletion or a switch to static. Under the existing hosting lock, preserve other active/pending native consumers (both journal sides) and legacy consumers found in either Nginx include directory. Verify `ActiveState=inactive` and `UnitFileState=disabled` before recording completion. A cleanup failure retains the replacement pair and pending root journal, and a staged retirement retry never reopens the prior PHP route on reload failure. Existing PHP activation restores the service. No files, DBs, TLS, mounts, configuration or quota state are deleted. No version, schema, API or UI change.
- Local evidence: `python3 -I -B tests/test-managed-domains.py` 8/8 (includes mocked systemd retirement, sibling/legacy protection, fault/retry and real Nginx static HTTP/TLS); `python3 -I -B tests/test-dynamic-security.py` 5/5; `python3 -I -B tests/test-static-publish.py` 14/14; `python3 tests/test-release-consistency.py` exit 0. The dynamic suite emitted its existing Python fork deprecation warning. The live test now requires matching deployed commit and checks two PHP domains sharing one runtime, last-domain stop/disable, resume, static switch, removal and retained files. Real systemd/PHP-FPM execution is not verified here.
- OPEN: full account-level suspend/resume (generic Users disable currently revokes login/session access only), coordinated termination, dormant runtimes without a native transition, legacy migration and populated transfer, atomic primary replacement, writable account Home confinement, package reconciliation and all remaining VM/build/browser/upgrade/reboot gates. Retirement conservatively preserves runtime if another pending route might need it; it is not periodic orphan cleanup. Same-version updater still does not replace API/UI; use the documented disposable baseline or clean VM. Continue account lifecycle coordination within v0.6.0, not v0.6.1. No release acceptance claimed.


#### Target v0.6.0 — verified base VM and same-version development refresh

- Owner-provided Ubuntu log for `4cd7fbdb3a53d76b97a30a66685e02a841b3ad0a`: upgrade built and activated v0.6.0; final temporary-bytecode cleanup caused exit 1 despite active API. Owner removed the leftover directory and confirmed version 0.6.0 and active API. Authenticated live suite exited 0, including 19 UI unit tests, real Chromium 1/1, hosting ownership, static publication/rollback, concurrent file edits, runtime isolation, TLS and sessions surviving API restart. This is base-commit evidence only, not acceptance of subsequent recovery/runtime patches or the complete milestone.
- Include prior domain recovery, PHP runtime retirement and cleanup fixes in the cumulative root-relative patch against the supplied source export. Same-version update now compares the committed revision to the deployed manifest: build before pausing workers if different; otherwise reconcile hosting. Pause the root recovery timer too. New schema-v9 refresh stages the management release, retains the existing agent/agent contract and original migration backup, checks a cold SQLite snapshot against all nine migration checksums, exchanges the directory atomically at the canonical path, verifies API/anonymous denial and loopback listener, and retains the previous release. On failed activation, restore artifacts/unit only if the DB remains compatible; never overwrite live DB. Independent hosting provisioning still follows management activation and can fail separately. No version, schema or UI design change.
- Local evidence: seven offline refresh regression cases passed using real temporary SQLite files and directory exchange, mocked systemd/network/identity; two cleanup tests passed (including exit-trap combinations), shell syntax and release consistency passed. Actual Ubuntu deployment, reboot, same-version repeated update, retained WordPress, new domain recovery and shared runtime acceptance remain open. No automatic pruning of old release/backup directories; take checkpoints, check disk space, do not overlap updaters. `RULE.md` absent from supplied export. Next: verify current cumulative commit on disposable VM, then complete account-level suspend/resume and remaining account/domain gates.


#### Target v0.6.0 — verified development refresh and atomic primary designation

- Owner provided the Ubuntu update log for `f1c064e5d94099614af6488595b0cd57ea49f77a`: same-version update exit 0, identical source/build/provision commit markers, authenticated live suite exit 0, UI unit tests 19/19 and Chromium E2E 1/1. This verifies the actual refresh path and regression suite, not a clean install, failed activation rollback, WordPress retention/reboot or the separate native domain recovery/shared runtime live acceptance (not shown in the log).
- Owner requests completion through v0.7. Existing `docs/release-gates-0.6.md` defines full vertical milestones v0.6.0, v0.6.1, v0.6.2 and v0.6.3; no standalone v0.7.0 scope is defined in the supplied export. Preserve the existing milestone criteria and release/version markers rather than inventing acceptance or advancing version numbers early. This increment is a partial development delivery against the supplied 4cd7fbd export plus the cumulative patch deployed by the owner at f1c064e; exact Git tree identity is not independently established.
- Implemented: atomic primary designation replacement for eligible native routes via owner/admin API and existing Domains UI. Compare target and expected previous primary serving generations and designation in a single authorized SQLite transaction, with unique-primary constraint and rollback. Preserve actual route generation, runtime, root, content and ownership. Block unresolved or mixed legacy/native accounts; ordinary configure cannot change primary designation. No migration or version bump. Read-only worker SQLite connections are explicitly closed. The ADR and OpenAPI describe the exact behavior.
- Local evidence: default-tag `bash tests/test-local.sh` (race + vet) passed; native journal tests 9/9 (including real SQLite schema, journal continuity after primary metadata replacement and real Nginx HTTP/TLS), dynamic security 5/5, static publisher 14/14, UI unit tests 19/19, release consistency, TypeScript syntax, Python/JSON/YAML parsing passed. New tagged Go SQLite coverage includes rollback injection, competing promotions, authorization and stale requests; not executed because pinned Go 1.27.5 is unavailable here. Authenticated API build, production UI typecheck/bundle and new native live scenarios require matching Ubuntu deployment. RULE.md is absent from the source export.
- OPEN before v0.6.0 acceptance: actual native lifecycle/recovery and promotion live acceptance; full account provisioning, suspend/resume and coordinated termination, safe populated cross-account transfer and legacy migration, writable account Home confinement, package reconciliation, end-to-end account/domain browser workflow, retained WordPress upgrade and reboot, fresh install and recovery tests. Primary designation replacement is implemented, not accepted; explicit root switches remain existing independent operations. Full account suspension cannot be substituted with user login disable. New schema work requires a separately reviewed migration/rollback path because same-version refresh currently verifies exactly schema v9. Subsequent v0.6.1 resource/PHP, v0.6.2 database/phpMyAdmin and v0.6.3 backup/restore gates remain open. No v0.7 release or full-series completion is claimed.

### v0.6.0 — Administrator hosting account inventory (development increment)

- Owner-reported same-version deployment at `f1c064e5d94099614af6488595b0cd57ea49f77a`: update exit 0, all three revision markers match, live authentication and Chromium passed. The subsequently supplied live log again has 19/19 UI tests, one Chromium test and exit 0; it does not identify the deployed revision or contain native domain acceptance output. Do not mark the Primary designation, domain recovery or shared runtime acceptance complete from that log.
- Added case-insensitive search by username, exact numeric account ID or package, panel-login status filtering, and ten-row client pagination of the existing complete authorized inventory (API limit 100; no API/schema expansion). Existing tenant views, database/runtime panels and owner selectors retain their original inventory. Reused the existing administrator account settings form for selected-account edit; username is locked, current quotas/package are populated, disabled/missing accounts cannot be submitted from edit mode, and zero-site removal is blocked within edit mode. The legacy direct configuration/removal endpoint and its authorization remain unchanged. Login status is not hosting suspension.
- Added four frontend unit tests for full-inventory filtering, page boundaries, combined login filters and stale page handling. Extended the existing live Chromium test using its disposable tenant to verify filtering, edit form binding, zero-limit rejection, successful quota update and clearing the form. Local `cd panel-ui && npm test`: 23/23 passed with Node 22.16.0. TypeScript transpile syntax checks (not full type checking) for the three affected TS/TSX files and `python3 tests/test-release-consistency.py` passed. `npm ci --offline --ignore-scripts --no-audit --no-fund` failed because `yallist-3.1.1.tgz` was not cached; full production build and extended live Chromium not run here.
- OPEN: same existing v0.6.0 gates, including native domain live acceptance, full account lifecycle, writable Home confinement, transfer, retained WordPress upgrade and reboot. No schema or version change; no v0.7 completion claim. Next lifecycle work requires safe schema migration and recovery support before introducing durable account suspension state.

### v0.6.0 — Account inventory E2E and historical migration test corrections

- Owner's Ubuntu evidence: committed source `69af6a8487c48751df28f298f3d6a4590ad94cff` built and refreshed successfully (update exit 0); all 23 UI unit tests and preceding live API checks passed. Both full live runs failed at the newly added account inventory Chromium row assertion (exit 1). The separate native-domain acceptance passed with recovery, atomic primary designation, shared PHP retirement/resume, HTTP/TLS and retained files (exit 0; also passed in the prior supplied log). These native scenarios are accepted on the development VM; the full v0.6.0 gate remains open.
- The backend session suite at `d2cbd7a2e13aa24d060b6a4016eb260e1f2e74b2` failed two historical migration fixtures (`TestHostingMigrationRetainsRoleAndSession` and `TestRoleMigrationRetainsIdentity`) because incomplete reverse DDL left migration-7 tables in place. The fixtures also expected schema v4 after reopening. Managed-domain lifecycle, recovery and atomic designation integration tests passed; the first backend stage nevertheless exited 1, so the subsequent race/vet/CLI gates were not run by that script. Root-only lock and populated-cgroup tests were skipped in that log.
- Fix: use a row-relative cell locator in the inventory E2E test, retaining the search/filter/edit/validation/save assertions. Add a test-only historical database helper using the genuine embedded migration prefix in a fresh private directory; create fixtures at schema v1 and v2, then reopen through production Open and expect the latest registered version. Preserve session/CSRF, admin identity and custom role assertions. No production code, SQL migrations, checksum ledger, schema, version markers, installed data or UI design changes.
- Local verification: all 23 UI unit tests passed; a real Chromium minimal HTML reproduction using Playwright confirmed the original nested locator finds zero rows and the fixed locator finds exactly one within the intended region despite an outside duplicate. Independent Python SQLite 3.46.1 SQL replay v1->v9 and v2->v9 passed integrity/foreign-key checks and preserved identity, session and role data. Tagged Go storage test package compile-only with local Go 1.23.2 passed without registering the SQLite driver; this is NOT execution of the pinned Go 1.27.5/modernc integration tests. Release consistency passed. RULE.md remains absent from the source export. Reconstructed base from the supplied source plus ordered patches; exact remote Git tree was not fetched.
- OPEN: rerun `tests/test-sessions.sh` (including race/vet/CLI) and `tests/test-auth-live.sh` on the updated matching commit. No full-browser acceptance or backend integration pass is claimed for this patch until then. Account lifecycle, safe schema evolution, transfer, writable Home, resource/database/backup milestones and retained WordPress/clean-install/reboot gates remain open before v0.7.0. No production release approval.

### Native account lifecycle and migration-aware refresh (v0.6.0 candidate, not release-complete)

- Operator evidence for `3c0e193ea69433da03fbaed013c9e59c055ba47f`: updater, backend integration/race/vet and authenticated live suite exited 0; UI 23/23, Chromium 1/1. Root-fixture and populated-cgroup Go tests skipped. Earlier operator logs verified native routes, primary designation, recovery and shared PHP.
- Added append-only migration 10, revision-checked administrator account suspend/resume/retry, durable per-domain snapshot and pending generation replay. Revoke login sessions immediately; restore login only after every selected route is verified. Refuse mixed legacy, custom-role, database-bearing and disabled accounts. Root file worker holds a shared hosting lock and independently checks lifecycle state.
- Same-version refresh supports the reviewed v9-to-v10 transition and v10 refresh. Preserve a cold backup; no automatic database restore or incompatible API rollback.
- Local evidence: SQLite and worker authorization 3/3, native domain 9/9, dynamic security 5/5, static publisher 14/14, cleanup 2/2, UI 23/23, release consistency. Deploy refresh tests use simulated systemd. Pinned Go/SQLite integration, production UI build and the new live lifecycle test require operator acceptance.
- Remaining: full account suspension for databases/legacy, safe termination/transfer, Home-level creation, whole-account UI acceptance and WordPress retention; v0.6.1 through v0.6.3 gates and a scoped v0.7.0 gate remain open. No version bump or release-complete claim.

### v0.6.0 — Interrupted Node toolchain download (development blocker)

- Operator log: Git updated to `a53ae7a93dad5a34fcc1bd61ba45cf9cb788eca2`; Go modules verified, but the Node preparation curl transfer exited 18 before deployment. Schema v10 installation has not been demonstrated; backend test was interrupted by the operator. Do not mark the lifecycle gate accepted.
- `installer/prepare-node.sh` now retries all curl transfer errors (up to four retries, with retry time budget and existing per-attempt timeouts) for both the manifest and archive. Preserve HTTPS, minimum TLS version, pinned Node version and mandatory SHA-256 verification; no shared toolchain cache, production data, migrations or UI changes.
- Local evidence: `bash -n installer/prepare-node.sh` passed; `python3 tests/test-node-download.py` passed 2/2 with real curl and a local TLS fixture, including truncated manifest/archive responses followed by successful downloads, and refusal to extract a checksum mismatch. The test uses a synthetic archive, not the actual Node distribution. Live SOCKS proxy, actual Node distribution download and full Ubuntu build/migration remain unverified. Source reconstructed from supplied export and subsequent patches, not an independently fetched Git tree; RULE.md remains absent.

### v0.6.0 — Native lifecycle live-test contention regression

- Operator evidence for `edb6b36542cfe3e516e0783373afe2f2e28a79a1`: Node download and checksum, production build, refresh and actual schema v9->v10 upgrade passed (update exit 0); commit markers match. Backend integration (including both account lifecycle tests), race/vet and CLI passed (exit 0; root-lock and cgroup fixtures skipped). Both authenticated live runs passed (23/23 UI unit tests and Chromium 1/1). Separate native lifecycle run recovered a lost completion successfully, but failed at the peer primary-promotion check: expected 403, received 429 `hosting_busy`; account suspension was not reached. QA routes were retained. Exact source of lock contention is not established by the log; the five-second recovery poll shares the single mutation slot and hosting lock.
- Fix only the live-test request helper: retry exact 429 `hosting_busy` on explicitly audited domain/lifecycle/assignment POST paths, or `file_busy` on Home operation POST, for up to 30 seconds of retry scheduling and at most 61 attempts. These responses occur before the operation; do not retry unknown outcomes, 503, 409, other rate limits, transport errors or auth failures. The original exact expected-status assertion remains mandatory, including 403 for peer access; persistent contention and unexpected successful mutations fail the test. No production authorization, lock, recovery, database, schema, version or UI changes.
- Local verification: `python3 -I -B tests/test-native-domains-busy.py` passed 8/8 (mocked responses, including bounded retry, denial, unexpected success and unknown outcome); `python3 tests/test-release-consistency.py` passed. Live systemd/HTTP/PHP acceptance not run here. Reconstructed source from supplied export and subsequent patches; RULE.md absent. Rerun the dedicated native lifecycle test on the matching deployed commit after update; no need to rerun unrelated suites merely to validate this test-only change. Native account lifecycle gate and all remaining 0.6/0.7 release requirements stay open until separately verified.


### v0.6.0 candidate — account lifecycle accepted in native scope; local resource cap readback

- Owner's Ubuntu evidence for `3fb85de0dc23d595af1b348d461a1185edec5278`: update/build exit 0, explicit native live test with recovery and account lifecycle exit 0. Exact busy response retried successfully; peer/stale/CSRF checks, atomic primary designation, shared PHP retirement/resume, account login/home blocking and independent suspension restoration passed. This accepts the implemented native-only, database-free lifecycle, not mixed legacy or database-bearing accounts. Prior `edb6b36` logs confirm actual schema v10 installation, pinned backend integration/race/vet and browser acceptance; root-only lock and populated-cgroup fixture tests skipped there.
- Implemented desired versus actual local CPU/memory/task cap readback for every authorized account, including idle ones; explicit mismatch, missing membership, missing controller and transition states. Native and legacy dynamic routes sharing account PHP no longer appear as static or have duplicated per-domain counters. Sample the shared slice once and validate route, account and ownership snapshots before response. The existing worker fails closed when the expected kernel cgroup or controller readback is absent or mismatched. Reused the current Runtime statistics UI; no new sidebar, schema or release version.
- Local evidence: six independent worker readback tests, new Go fixture coverage for kernel cap mismatch/unlimited/unavailable, active shared and idle account scopes; default-tag Go race/vet, 23 UI unit tests, 8 busy-retry tests, 3 account lifecycle Python tests, 9 managed-domain tests, 5 dynamic security tests, 14 static publisher tests, release consistency, JSON/YAML and TypeScript/Python syntax passed. Go 1.27.5 is unavailable offline here; tagged authenticated integration and full production UI/browser build require VM acceptance. The new live package propagation scenario and full real kernel controller behavior are unverified here. Source reconstructed from supplied export and patches; RULE.md absent.
- Remaining: full account termination, populated transfer, legacy/database-aware suspension, writable Home confinement; automatic resource reconciliation, real disk/inode/IO limits and PHP settings; database grants/rotation/import/export/phpMyAdmin; backup/restore/scheduler; retained WordPress upgrade/reboot/clean-install and complete milestone acceptance. No 0.7 release claim. This checkpoint exposes readback and scope, not full 0.6.1 enforcement. The version remains 0.6.0, schema 10.


### v0.6.1 increment — resource readback live acceptance and automatic cgroup limit reconciliation

- Verified live acceptance of `6851bc1` (resource readback): `tests/test-account-limit-readback.py` 6/6 OK, `tests/test-native-domains-live.py --test-resource-readback` exit 0 (live/idle kernel slice propagation, shared-runtime accounting, peer isolation, atomic primary designation, shared PHP retirement/resume), and `tests/test-sessions.sh` exit 0.
- Added `installer/reconcile-account-limits.py` and `bluecloude-limits-reconcile.service`/`.timer` (started after update/install completes, acquires `/run/lock/bluecloude-preview-sites.lock` only per drifted account, re-checks active state and sync inside the lock, skips concurrently disabled/suspended accounts, and records `busy` without failing on lock contention). Fixed `tests/test-preview-live.sh` to inspect native account domain roots from `/etc/hosting-panel/managed-domains/` and handle native domains without `index.html`.
- Verified deployment and acceptance at `b3396d9` on Ubuntu 24.04 VM: `tests/test-account-limit-reconcile.py` 4/4 OK, `installer/update.sh` exit 0, all three commit markers match `b3396d9281ab5eb474771da4e3743d4bd2bb1b91`, schema `10`, `hosting-panel-api` active, `bluecloude-limits-reconcile.timer` active and enabled. Real slice-stop drift recovery on `bluecloude-acct-79.slice` passed (`reapplied: [79]`, `failed: []`, then `in_sync`). Full `tests/test-auth-live.sh` passed (`LIVE_EXIT=0`, including UI unit tests, Chromium E2E, and `tests/test-preview-live.sh`).
- Remaining open scope: real disk/inode/I/O limits, PHP settings page, full account termination/transfer/legacy-DB suspension, v0.6.2 (Database Manager & phpMyAdmin), v0.6.3 (Backup & Restore), and v0.7.0 (clean install, retained WordPress upgrade, reboot, security gates). Version remains `0.6.0`, schema `10`.


### v0.6.1 increment — per-account PHP settings, cap enforcement, and runtime inventory (schema v11)

- Added append-only SQLite migration `0011_php_settings.sql` (`hosting_account_php_settings` table) and updated schema markers to `11` across `migrations.go`, `deploy-refresh.sh`, `deploy-management.sh`, `install.sh`, `test-vm.sh`, `test-deploy-refresh.py`, `test-account-lifecycle.py`, and `test-managed-domains.py`.
- Added Go storage (`panel-api/internal/storage/php_settings.go` + `php_settings_integration_test.go`), restricted PHP worker modes (`installer/enable-account-php.py` `--apply-settings`/`--reload-php` with `php-fpm8.3 -t -y` validation and `account-request.py` `php_settings`/`php_reload`), API endpoints (`panel-api/internal/api/php_settings_linux.go`, `hosting_linux.go`, `openapi.yaml`), and `PHPSettingsPanel.tsx` in `HostingAccounts.tsx`.
- Verified deployment and acceptance on Ubuntu 24.04 VM (`d73ae80`): `tests/test-php-settings.py` 2/2 OK, `tests/test-deploy-refresh.py` 9/9 OK, `installer/update.sh` exit 0 (actual schema v10 -> v11 upgrade), `tests/test-sessions.sh` exit 0 (including `TestPHPSettingsDefaultsAndCaps`, race, vet, CLI), `tests/test-auth-live.sh` exit 0 (UI unit tests, Chromium E2E, `test-preview-live.sh`), and live PHP settings API smoke check (`GET` 8.3.6 / 50 extensions / `cap_mem: 192`, `POST` over-cap 400, valid `POST` 200).
- Remaining open scope: real disk/inode/I/O limits, full account termination/transfer/legacy-DB suspension, v0.6.2 (Database Manager & phpMyAdmin), v0.6.3 (Backup & Restore), and v0.7.0. Version remains `0.6.0`, schema `11`.


### v0.6.2 increment — MariaDB password rotation, real size readback, and bounded SQL export

- Extended `installer/manage-mariadb.py` and `installer/mariadb-request.py` with `sizes` (read-only `information_schema.tables` byte sum), `rotate` (`ALTER USER` for `@localhost` and `@127.0.0.1` + `FLUSH PRIVILEGES`), and `export` (`mariadb-dump --single-transaction --routines --triggers --no-tablespaces --quick`, 16 MiB cap).
- Extended `panel-api/internal/api/mariadb_worker_linux.go`, `hosting_linux.go`, and `openapi.yaml` with `size_bytes` enrichment on `GET .../databases` and `POST .../databases/rotate` + `POST .../databases/export` (admin and tenant, CSRF + ownership + active-state checked). Updated `panel-ui/src/DatabasesPanel.tsx` and `locales/en.json` with Size column, Rotate password (with `ConfirmDialog`), and Export SQL download.
- Verified deployment and acceptance on Ubuntu 24.04 VM (`069d5fc`): `tests/test-mariadb-manager.py` 2/2 OK, `installer/update.sh` exit 0, `tests/test-sessions.sh` `BACKEND_EXIT=0`, `tests/test-auth-live.sh` `LIVE_EXIT=0`, and live MariaDB smoke test (create `bc_79_qa_rot`, verify `size_bytes >= 0`, rotate password with old-password denial and new-password login, export valid SQL dump, delete cleanup).
- Remaining open scope: real disk/inode/I/O limits (v0.6.1), SQL import & phpMyAdmin integration (v0.6.2), Backup & Restore Center (v0.6.3), and v0.7.0 gates. Version remains `0.6.0`, schema `11`.


### v0.6.2 increment — isolated least-privilege MariaDB SQL import

- Extended `installer/manage-mariadb.py` and `installer/mariadb-request.py` with `import`: reads 1 B..16 MiB SQL over stdin, creates an ephemeral least-privilege MariaDB user (`bc_imp_<hex>`) granted ONLY on the target `bc_<id>_<suffix>` database, executes `mariadb --batch --local-infile=0`, and always drops the ephemeral user in `finally`.
- Extended `panel-api/internal/api/mariadb_worker_linux.go`, `hosting_linux.go`, and `openapi.yaml` with `POST /api/v1/admin/hosting/databases/import` and `POST /api/v1/account/databases/import` (CSRF, ownership, active-state, and 16 MiB cap checked; worker import error returns HTTP 422 `sql_import_failed`). Updated `panel-ui/src/DatabasesPanel.tsx` and `locales/en.json` with `Import SQL`.
- Verified deployment and acceptance on Ubuntu 24.04 VM (`de84293`): `tests/test-mariadb-manager.py` 3/3 OK, `installer/update.sh` exit 0, `tests/test-sessions.sh` `BACKEND_EXIT=0`, `tests/test-auth-live.sh` `LIVE_EXIT=0`, and live SQL import smoke test (valid `CREATE TABLE`/`INSERT` imported and verified with `size_bytes > 0`, malicious `CREATE DATABASE bc_evil;` rejected with HTTP 422, and disposable DB deleted).
- Remaining open scope: real disk/inode/I/O limits (v0.6.1), phpMyAdmin integration (v0.6.2), Backup & Restore Center (v0.6.3), and v0.7.0 gates. Version remains `0.6.0`, schema `11`.


### v0.6.3 increment — Account Backup & Restore Center

- Added `installer/manage-backups.py` (atomic `.tar.gz` + SHA-256 manifest in `/var/lib/bluecloude-backups/bcacct-<id>/`, retention cap 5, 10k files / 64 MiB uncompressed limits, strict archive member & path-traversal validation, pre-restore recovery snapshot, and least-privilege ephemeral MariaDB user for DB restore). Wired into `account-request.py`, `bluecloude-account@.service`, and `install-site-worker.sh`.
- Added Go worker helper `callAccountWorkerJSON` (`account_worker_linux.go`), 8 admin/tenant API routes (`backups_linux.go`, `hosting_linux.go`, `openapi.yaml`), and `BackupsPanel.tsx` in `HostingAccounts.tsx` + `locales/en.json`.
- Verified deployment and acceptance on Ubuntu 24.04 VM (`857c5e1`): `tests/test-backups.py` 3/3 OK, `installer/update.sh` exit 0, `tests/test-sessions.sh` `BACKEND_EXIT=0`, `tests/test-auth-live.sh` `LIVE_EXIT=0`, and real backup/corrupt/restore drill on account 79 (`Backup created: 20261212-171640-cd26eb46`, file + MariaDB table restored intact after corruption, and cleaned up).
- Remaining open scope before v0.7.0 release sign-off: real disk/inode/I/O limits (filesystem quota-capable mount), phpMyAdmin integration, scheduled backup timer, and v0.7.0 reboot/clean-install/WordPress retention gates. Version remains `0.6.0`, schema `11`.


### v0.6.3 / v0.7.0 readiness checkpoint — scheduled backups, FPM config validation fix, and full regression

- Added daily scheduled per-account backup systemd timer (`bluecloude-backup.timer` / `bluecloude-backup.service`, `manage-backups.py scheduled`) wired into `install-site-worker.sh`, `update.sh`, `deploy-refresh.sh`, `install.sh`, and `uninstall.sh`.
- Fixed `installer/enable-account-php.py` `write_fpm_config()` to validate `php-fpm8.3 -t` with `error_log = /dev/null` (`d3e4b5c`), preventing `php-fpm -t` from creating a root-owned `php-fpm.log` inside tenant `.logs/` or failing under `NoNewPrivileges=yes`.
- Verified on Ubuntu 24.04 VM (`98de01d` / `d3e4b5c`):
  - `tests/test-backups.py`: 4/4 OK
  - `manage-backups.py scheduled`: backed up all 10 active accounts with `failed: []`
  - `tests/test-vm.sh`: exit 0 (schema v11, anonymous denial, loopback/TLS host policy)
  - `tests/test-sessions.sh`: `BACKEND_EXIT=0`
  - `tests/test-auth-live.sh`: `LIVE_EXIT=0` (UI unit tests, Chromium E2E, PHP preview, `test-preview-live.sh`)
  - `tests/test-native-domains-live.py --test-resource-readback --test-account-lifecycle`: `NATIVE_EXIT=0`
- Remaining platform-gated items before a formal `0.7.0` release tag: quota-capable filesystem mount for kernel disk/inode enforcement, isolated phpMyAdmin deployment, and clean disposable VM install + reboot drill. Version remains `0.6.0`, schema `11`.


## v0.7.0 — Verified Release Checkpoint (schema v11)

- Implemented isolated loopback-only phpMyAdmin (`bluecloude-phpmyadmin.service` + `bluecloude-phpmyadmin-nginx.service` on `https://127.0.0.1:8445/`, `AllowRoot=false`, cookie auth, dedicated `bluecloude-pma` user) and surfaced availability in `DatabasesPanel.tsx`.
- Bumped release markers from `0.6.0` to `0.7.0` (`39c698c`, `tests/test-release-consistency.py` passed) and executed a real `0.6.0 -> 0.7.0` upgrade via `installer/update.sh` (`UPDATE_EXIT=0`, cold SQLite backup, schema `11` retained).
- Verified all suites on Ubuntu 24.04 VM at `0.7.0`:
  - `tests/test-home-quota.py`: 1/1 OK, `tests/test-deploy-refresh.py`: 9/9 OK
  - `tests/test-vm.sh`: exit 0 (`Release metadata: 0.7.0 (OK)`, schema `11`, anonymous denial, loopback/TLS host policy)
  - `tests/test-sessions.sh`: `BACKEND_EXIT=0`
  - `tests/test-auth-live.sh`: `LIVE_EXIT=0` (UI unit tests, Chromium E2E, PHP preview, `test-preview-live.sh`)
  - `tests/test-native-domains-live.py --test-resource-readback --test-account-lifecycle`: `NATIVE_EXIT=0`
  - Active services/timers verified: `hosting-panel-api`, `bluecloude-phpmyadmin.service`, `bluecloude-phpmyadmin-nginx.service`, `bluecloude-limits-reconcile.timer`, `bluecloude-backup.timer`.


## v0.7.0 — Backup and SQL client security hardening (development increment)

- Source baseline: owner supplied `BlueCloude-source-85e042a-20261212-214944-665.zip`. Its version markers are 0.7.0, schema 11 and independent agent 0.2.0. The preceding agent's recorded Ubuntu results are historical evidence, not independent live acceptance of this export or the new patch. `RULE.md` and `DEVELOPMENT.md` were absent from the export; the latter is restored from the previously delivered owner-approved handoff and updated to this checkpoint. Review any newer local copy before replacing it. No `.git` metadata or live VM access here.
- Implemented: pin and lock the managed home; verify the root-owned UID/GID reservation, chroot and permanently drop privilege for file collection and restoration; no-follow descriptor-relative opens, inode/type checks, tenant-owned restore output, bounded home traversal and archive validation. The parent only handles private archives and MariaDB. Verify private storage ownership/permissions and lock backup mutations per account. Do not follow symlinks or special files. Bound DB dump output while the child runs, and discard untrusted SQL client output. Prevent retention from deleting a selected restore source or its new recovery point. New archives carry a confinement marker; legacy archives are retained (not auto-pruned), listed as review-required and cannot automatically restore, even as admin. No files are automatically migrated or marked trusted. Manual deletion remains explicit. Update UI wording without changing design. See ADR 0026.
- SQL import and DB restore now invoke MariaDB batch `--binary-mode`, `--local-infile=0`, local socket, and a private temporary client option file instead of putting the password in argv. Keep exact escaped per-database grants and attempt ephemeral-user cleanup even after partial grant failure; do not log the credential or untrusted SQL. No new migration, version bump or dependency.
- Local evidence: `python3 -I -B tests/test-backups.py` 16/16 (including actual temporary root-owned homes, actual chroot/UID/GID, simulated deterministic directory swap, symlink/FIFO/root-only file denial, real restore ownership, retention/recovery/legacy handling and real RLIMIT_FSIZE child; database calls mocked); `python3 -I -B tests/test-mariadb-manager.py` 5/5 (mocked MariaDB); `python3 -I -B tests/test-account-lifecycle.py` 3/3; `node --experimental-strip-types --test panel-ui/tests/*.test.mjs` 23/23 using local Node 22.16.0; release consistency, JSON/YAML, Python AST and TSX transpile syntax passed. Python 3.13 emitted a fork deprecation warning in the test harness; actual Ubuntu 24.04 worker is a separate single-purpose process and must be tested. No Go production code changed. Full pinned UI production build/typecheck, real MariaDB behavior, worker/scheduler under systemd and the new live tests have not run here.
- OPEN: deploy this exact patch on the existing disposable Ubuntu VM through the normal update; run unit tests, `tests/test-mariadb-live.py` (verify standalone fixture IDs unused), `tests/test-backups-live.py`, normal authenticated regressions and confirm matching commit. The live test creates its own account, verifies actual file UID/GID and SQL data after backup/corruption/restore, retains QA data if a failure occurs. No release sign-off. Live writes are not quiesced, restore is not a transaction across files and DB, the selected archives are preserved but recovery is not automatic, and old backups require offline review. Real filesystem kernel disk/inode/I/O quotas, full account termination/transfer/DB-aware suspension, complete backup job lifecycle/consistency, clean install, retained WordPress upgrade/reboot and production gates remain open. Next focus after this security gate: real resource enforcement on a disposable quota-capable filesystem and remaining lifecycle acceptance; do not bump release markers only to claim progress.

## v0.7.0 — WSL2 migration and operator control center (development increment)

- Owner moved development to Ubuntu 24.04.5 LTS on WSL2, systemd running, ext4 and cgroup v2 available, Windows VPN supplies internet without manual proxy. Windows port 3306 conflict resolved by owner via mirrored-network ignoredPorts, without modifying Windows database service. Owner completed installation of base commit `85e042a84b7ea23c9ee4d1a26bb8a6ead7275b71` with manual FPM-before-phpMyAdmin workaround (`INSTALL EXIT CODE: 0`). Version/schema 0.7.0/11 and binary/source commits match; provisioning marker missing. Backend exit 0 after build-essential installed (integration/race/vet/bootstrap; root lock fixture skipped). UI 23/23 and live authentication/authorization passed until `/admin/hosting/account` HTTP 503. Journal confirms `226/NAMESPACE` for absent `/var/lib/hosting-panel-homes`. Owner created it with 0700; subsequent native test failed login because of unintended username characters. Real account creation after repair remains unverified.
- New Go operator CLI `bluecloude` numbered menu and fixed subcommands: status, doctor, services, logs, narrow repair, reconcile/update, confirmed API restart, URLs and explicit backend/live/native/backup tests. Source bootstrap `bash ./bluecloude install|update` requires DEV confirmation. Global symlink tracks active release. Existing CLI status/version/bootstrap preserved; source operations regular user, root actions narrowly allowed, no arbitrary privileged shell/Windows edits. Reconcile uses matching committed source without pulling, update fast-forwards main. Live QA requires matching source/build/provision markers. See ADR 0027 and DEVELOPMENT.md.
- Shared install/update provisioning fixes PHP CLI/FPM order, duplicate phpMyAdmin, missing private registry and missing provisioning marker; named step errors and WSL conflict hints. Registry helper refuses unsafe paths and missing registry with existing managed accounts/homes; does not overwrite identity state. Provisioning lock and atomic marker only on success. Build remains separate from tests. Cumulative patch includes preceding Backup/SQL security changes, which were not in the owner's checkout.
- Local evidence: Go CLI 3 tests, go vet, 5 relocated provisioning/registry tests (mocked service commands), update cleanup 2/2, deployment refresh 9/9, backup 16/16, MariaDB mocked 5/5, release consistency and shell syntax. No new real WSL systemd deployment, full production build or live suite run here. Verify this exact committed patch with normal update (not reinstall), doctor, backend/live/native/backup tests, independent clean install and reboot; previous production gates remain open. No schema or version bump. RULE.md still absent from supplied export.
