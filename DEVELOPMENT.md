# Current handoff — Server profile (baseline 8c043eb, 2026-12-13)

The owner requested a fresh independent Ubuntu installation and an ordinary server workflow, rather than a disposable DEV installation. The source baseline is the `04c2961` export plus the delivered storage acceptance and protected-root patches, matching the owner's `8c043eb` report. The reported focused storage run has 5 PASS, 0 FAIL, 1 BLOCKED: native active-root acceptance passed, while WSL's ext4 root did not report active quota. The owner then installed fresh Ubuntu 24.04.5 LTS on Hyper-V with four vCPUs and ~3.8 GiB RAM. Its dedicated management NIC uses 192.168.250.10/24; Windows VPN/Hyper-V routing is outside this patch and must not be changed by installer code. OS upgrades and quota package installation were reported, but active quota on the new server has not been verified.

- Use `sudo bash installer/server-preflight.sh` on the fresh Ubuntu server after preparing storage. It only reads state; it rejects WSL, missing cgroup controllers, unsupported filesystem and inactive quota. Install via `sudo bash installer/install.sh --server FULL_REVIEWED_COMMIT` in the clean reviewed canonical main checkout. Confirm INSTALL. The installer keeps HTTPS loopback-only, stores a root-owned server profile, initializes the administrator and provisions required hosting services without creating a demo site/runtime.
- `bluecloude profile`, `bluecloude doctor`, `bluecloude urls` are ordinary operator commands. Server menu omits QA items and `bluecloude test KIND` rejects server and unclassified installations. Direct standalone scripts are still available in the source and must never be run against customer data. No implicit tests run during build/install/update.
- Server update: obtain independent backups and choose a maintenance window; `git fetch origin main`, review and `git merge --ff-only FULL_REVIEWED_COMMIT`, then `bluecloude update FULL_REVIEWED_COMMIT` and confirm UPDATE. No automatic pull in server mode; reconcile requires the installed commit. The installer/update preflight is not a continuous runtime quota guarantee. Actual kernel EDQUOT remains a separate acceptance gate on disposable independent Ubuntu. No automatic mount changes, public listeners, firewall changes, credentials or Windows modifications.
- Existing DEV installs keep `bluecloude update` with DEV confirmation; the first explicit legacy development update records the development profile. Fresh DEV remains explicit `sudo env BLUECLOUDE_DEVELOPMENT_VM=1 bash installer/install.sh`; neither workflow converts a marked server. Missing/invalid profile blocks QA. Keep the marker intact. The previous historical handoffs below remain useful for disposable WSL QA only and do not override the server workflow.
- Release marker 0.7.0 and schema 13 unchanged. Source build, not a signed prebuilt artifact. Public DNS/ACME, TOTP, production security audit, actual EDQUOT, independent install/update/reboot/recovery and public hosting acceptance are not completed. No v1.0 or public production release claim. RULE.md and the root launcher are absent from this export; do not reconstruct unseen rules or overwrite an unseen launcher. Use the actual installer paths above.

---

# Current development handoff — 2026-12-13

Baseline: owner-supplied source export `90534af`. This combined hosting-core acceptance candidate retains version 0.7.0 and adds schema 13 over schema 12. The previous workflow is preserved below for history; this checkpoint takes precedence over older schema numbers and test instructions. No production release approval.

- Review and extract the root-relative source patch, commit to `main`, and push through the owner's normal Git workflow. Keep history and unrelated changes.
- Before schema migration or destructive QA, take an independent offline snapshot/export of the disposable Ubuntu 24.04 WSL distribution. Preserve the old database and homes/backups; do not downgrade a migrated DB using an old binary.
- On the existing disposable installation run `bluecloude update`, followed separately by `bluecloude test all`. Enter the panel administrator credentials once per aggregate run; the sudo prompt and dependency approval are separate. Return the final private QA summary and redacted relevant failure sections only. No tests run implicitly during build/update.
- Require matching source, active and provisioned commits, schema 13, full runnable QA pass, and review of MANUAL/skipped items. Real account termination, including interrupted cleanup/retry, and full backup/restore must be verified on actual systemd. Kernel user quotas need a supported Linux filesystem with active user quotas and quota tooling, actual EDQUOT and I/O-device enforcement tests. Do not remount or change Windows networking or databases automatically. Unsupported storage quota is not a pass.
- Independent clean install, upgrade, reboot, recovery and security acceptance remain mandatory. Public domain/DNS/ACME, SSH/SFTP, cron, mail, MFA, transfer and remote backup are not completed by this change. Do not label it v1.0 or production-ready.
- RULE.md and DEVELOPMENT.md were missing from the source export. The latter is restored using the previous delivered workflow below; RULE.md is not invented.

---

## Historical handoff (older schema and checkpoint values)

# BlueCloude — Development workflow and AI handoff

Last handoff: 2026-12-12, WSL2 operator maintenance increment on reconstructed owner checkpoint `79c9275`. This document records the established workflow and current development checkpoint; it does not authorize a production release. The prior handoff was absent from the new export, so the owner-approved commands were recovered from the previously delivered documentation. Review any newer local copy before replacement.

## 1. Instructions for future AI assistants and contributors

- Read `AGENTS.md`, `RULE.md`, `AGENT.md`, `PLAN.md`, this file, and the relevant acceptance and architecture documents before editing. `RULE.md` was absent from the supplied source export; ask for it if needed, and do not invent its contents. Use the current committed source as the authority, not an earlier patch or an AI summary. GitHub is the canonical repository.
- Until v1.0, commit development increments directly to `main`. Do not create a development branch by default. Keep Git history; do not force-push, reset divergent changes, or overwrite unrelated owner work. Committing to main is not release acceptance.
- Preserve the existing panel design, light/dark themes, component conventions, folder hierarchy, API and worker security boundaries. Read the actual files before modifying them. Request at most 10 missing files in a message; do not request files already available and verified current.
- Deliver only new/changed files as individual downloads with exact root-relative placement paths, plus a ZIP whose contents can be extracted directly into the repository root. No extra enclosing directory. Label cumulative versus incremental patches and their baseline. Do not include secrets, live database files, dependency caches or build outputs in source patches.
- Keep build, deployment and tests separate. Do not add test execution to the build/install/update workflow. Run standalone checks where possible, then provide the owner with applicable Linux commands. Do not claim a test passed if it was skipped, mocked, interrupted, or not run. Distinguish local evidence from actual Ubuntu acceptance.
- Use the existing Linux installation by default. The project is currently a development candidate, not an approved production release. The opt-in `BLUECLOUDE_DEVELOPMENT_VM=1` is only for a disposable Ubuntu 24.04 LTS test VM or snapshot. Take a checkpoint before deploying a new migration or running fault-injection/live QA tests. Do not run overlapping updaters or destructive tests on production.
- Update `PLAN.md` with verified progress, source revision, remaining blockers and unrun acceptance gates. Do not bump version strings merely to claim a milestone. The source carries v0.7.0 markers; earlier acceptance evidence is in PLAN.md. Full production acceptance remains open. Do not invent a next release number or bypass remaining gates.
- Never disclose or record administrator passwords, session tokens or private keys in documentation or logs. Owner enters interactive credentials locally.

## 2. Environment and current baseline

| Item | Value |
| --- | --- |
| Repository | `https://github.com/Yuozarseiph/bluecloude-panel` |
| Branch | `main` |
| Linux checkout | `~/hosting-panel` |
| OS | Ubuntu 24.04 LTS on WSL2, systemd, native ext4 |
| Release marker | `0.7.0` (development) |
| SQLite schema | `11` |
| Agent | `0.2.0` |
| Go pinned for authenticated build/tests | `1.27.5` |
| Node.js pinned | `22.24.0` |
| Existing management URL | `https://panel.bluecloude.test:8443/` (Windows localhost access where supported) |
| Hosting preview | loopback HTTP 8080, HTTPS 8444 |
| Network | Windows VPN, no manual proxy variables |

Do not add manual proxy variables to the owner's WSL commands. On other environments, configure a proxy only if actually required. Keep TLS and checksum verification enabled. Do not change pinned toolchains to work around an offline test environment.

## Operator CLI (current increment)

The global `bluecloude` command opens a numbered menu. It is an extension of the existing Go `panel-cli`; the installer creates `/usr/local/bin/bluecloude` as a symlink to the active release's binary and refuses an unrelated existing path. On a clean reviewed checkout, use `bash ./bluecloude install` and type `DEV`. For the first update from a release without the global command, run `git pull --ff-only origin main` and `bash ./bluecloude update` from `~/hosting-panel`, then `bluecloude`. The wrapper updates the already pulled checkout; the installed `bluecloude update` pulls `main` and uses the existing updater. The operator must remain the regular user; sudo is requested only for privileged actions.

| Command | Behavior |
| --- | --- |
| `bluecloude` | Interactive numbered menu |
| `bluecloude doctor` | Read-only checks for required services, API TLS, PHP binaries, account registry, cgroups and matching provisioning marker; warns about missing GCC |
| `bluecloude repair` | Narrow account registry repair using the root-owned installed helper; refuses lost registry with existing managed identities/homes or unsafe permissions |
| `bluecloude reconcile` | Re-run the updater without a Git pull, using the exact matching committed source |
| `bluecloude update` | Fast-forward main and deploy, after explicit DEV confirmation |
| `bluecloude services` / `bluecloude logs` | Fixed service status / local journal diagnostics |
| `bluecloude restart-api` | Confirmed restart of only the panel API |
| `bluecloude urls` | Local URLs |
| `bluecloude test backend` | Independent backend tests, optional confirmed installation of build-essential if GCC missing |
| `bluecloude test live` / `bluecloude test native` / `bluecloude test backup` | Explicit disposable-environment confirmation and matching source/build/provision markers, then real QA scripts |

Tests never run during build/install/update. For the new offline regression, run `sudo python3 -I -B tests/test-operator-provision.py` (root-owned temporary fixture with mocked services); operator Go unit tests are also in the backend suite. Keep the existing status/version/bootstrap commands compatible. The maintenance CLI is not a full tenant/account management interface or arbitrary command runner.

### WSL-specific troubleshooting

- Use Ubuntu 24.04 WSL2 with systemd, cgroup v2, and the Linux ext4 filesystem. The owner has confirmed the Windows VPN handles Linux downloads without a manual proxy.
- On mirrored networking the Windows MariaDB listener on port 3306 conflicted with WSL despite an empty Linux `ss` result. The operator added `ignoredPorts=3306` under `[experimental]` in the existing Windows `.wslconfig`, shut down and restarted WSL, and verified the Linux MariaDB service and SQL query. Do not automate this Windows setting, change the host database, or overwrite existing ignored ports. Other hosts may need a different operator decision.
- The original fresh install ran phpMyAdmin before php8.3-fpm existed, giving status 203/EXEC and HTTP 502; manual ordered provisioning fixed it. It also duplicated phpMyAdmin on resume. The new shared provisioning path orders PHP CLI/extensions, FPM and phpMyAdmin and records the provision marker only after success.
- The original account socket reported 226/NAMESPACE because `/var/lib/hosting-panel-homes` was missing. The owner created it with mode 0700. The initial native retry did not authenticate because the login contained unintended characters. On deployed commit `79c9275`, the owner confirmed native account creation, lifecycle and recovery via option 7. Never change authentication or bypass tests for that error.
- WSL is not a production hosting acceptance environment; independent Ubuntu clean-install/reboot, resource limits and end-to-end gates remain required.

## 3. Git workflow — workstation / source checkout

Extract the delivered patch into the existing repository root. Review the intended files first. The established owner command uses `git add .`; only run it after checking that no unrelated changes or secrets will be staged.

```bash
git status --short
git diff
git add .
git diff --cached --stat
git diff --cached
git commit -m "Describe the actual development change"
git push origin main
```

Replace the example commit message with a specific description of the patch. These Git commands also work from PowerShell. No force-push. If there are unrelated changes, stage only the intended paths instead of `git add .`.

## 4. Canonical update — existing Linux installation

Run as the regular SSH user (not as root; the updater requests sudo where necessary). First verify the checkout is on `main` with no unintended local changes, and take a disposable VM checkpoint. The preferred owner command is now `bluecloude update` (type DEV). The equivalent lower-level fallback is:

```bash
cd ~/hosting-panel
git pull --ff-only origin main && env BLUECLOUDE_DEVELOPMENT_VM=1 bash installer/update.sh
echo "UPDATE EXIT CODE: $?"
```

Expected: `UPDATE EXIT CODE: 0`. If it fails, stop and inspect the log before any live acceptance. Do not treat successful `git pull` as proof of deployment. A different committed revision rebuilds and refreshes the API/UI even at the same release version; an identical revision normally reconciles hosting. No separate build is needed for an ordinary update. Never bypass the development opt-in or migration guards.

### Confirm matching deployed source and schema

```bash
cd ~/hosting-panel
cat /etc/hosting-panel/phase0-installed
cat /opt/hosting-panel/current/build-manifest/schema-version
git rev-parse HEAD
cat /opt/hosting-panel/current/build-manifest/git-commit
cat /etc/hosting-panel/hosting-provision-commit
sudo systemctl is-active hosting-panel-api.service
```

At this checkpoint expect version `0.7.0`, schema `11`, all three commit IDs equal, and API `active`. Expected versions must be updated only when an actual reviewed migration/release is introduced. If any marker is absent or mismatched, investigate rather than forcing it.

## 5. Build only (optional, independent of deployment and testing)

```bash
cd ~/hosting-panel
bash installer/build.sh
echo "BUILD EXIT CODE: $?"
```

Run without sudo. Outputs under `build/`; no service activation and no implicit test execution. Do not commit generated artifacts.

## 6. Fresh install — exceptional path, clean disposable VM only

Do not use this instead of the normal update. A booted Ubuntu 24.04 VM, clean committed source, required network access and no conflicting existing install are required. On the existing configured test environment:

```bash
cd ~/hosting-panel
sudo env BLUECLOUDE_DEVELOPMENT_VM=1 bash installer/install.sh
echo "INSTALL EXIT CODE: $?"
```

On a separate fresh VM use only its approved network configuration. Run interactively. Do not delete an existing installation or database to satisfy fresh-install guards. See `docs/0.6.0-vm-acceptance.md` for the separate clean-install and retained WordPress upgrade paths.

## 7. Standard tests — independent commands

Run sequentially; record the immediate exit code and stop on failure. The backend test is source-level and can also run before installation. Live tests require a matching deployed commit and a disposable VM; they create QA accounts/sites and may retain fixtures for inspection.

### Backend integration, race detector, vet and CLI

```bash
cd ~/hosting-panel
bash tests/test-sessions.sh
echo "BACKEND TEST EXIT CODE: $?"
```

### Main authenticated live suite, UI unit tests and Chromium

```bash
cd ~/hosting-panel
bash tests/test-auth-live.sh
echo "LIVE TEST EXIT CODE: $?"
```

### Native domain, recovery and account lifecycle — targeted regression

```bash
cd ~/hosting-panel
sudo python3 -I -B tests/test-native-domains-live.py --test-recovery --test-account-lifecycle
echo "ACCOUNT LIVE TEST EXIT CODE: $?"
```

The recovery flag intentionally simulates a lost completion on a QA domain and restarts the API. Account lifecycle tests cover native database-free accounts, not all legacy/database cases. Do not run on the normal working server. Exact `429 hosting_busy` can be retried by the test's bounded helper; it must still assert the expected authorization status.

### Resource readback — targeted regression

```bash
cd ~/hosting-panel
python3 -I -B tests/test-account-limit-readback.py
echo "RESOURCE UNIT TEST EXIT CODE: $?"
```

```bash
cd ~/hosting-panel
sudo python3 -I -B tests/test-native-domains-live.py --test-resource-readback
echo "RESOURCE LIVE TEST EXIT CODE: $?"
```

These scripts/flags are already present in the current export. The live mode verifies actual CPU, memory and task cap readback, package propagation to two QA accounts, idle accounts and shared PHP accounting. For regression across all three optional paths, the native test supports combining `--test-resource-readback --test-recovery --test-account-lifecycle`. Only run the extra modes when relevant. Do not rerun already accepted unchanged tests just to fill a report.

### Other independent regression checks (as appropriate to the change)

Run each line separately and inspect its exit code before continuing. Some tests use real local Nginx or require root-owned fixtures. Do not run these indiscriminately on a production server.

```bash
python3 tests/test-release-consistency.py
python3 -I -B tests/test-update-cleanup.py
python3 -I -B tests/test-deploy-refresh.py
python3 -I -B tests/test-node-download.py
python3 -I -B tests/test-native-domains-busy.py
sudo python3 -I -B tests/test-account-lifecycle.py
sudo python3 -I -B tests/test-managed-domains.py
sudo python3 -I -B tests/test-dynamic-security.py
sudo python3 -I -B tests/test-static-publish.py
sudo bash tests/test-vm.sh
```

Broader release gates and exact test prerequisites are documented in `docs/0.6.0-vm-acceptance.md`, `docs/release-gates-0.6.md`, `docs/stabilization-and-clean-install-plan.md` and `docs/resource-limits.md`. Consult the current scripts before supplying commands for MariaDB, Home, disk quota, WordPress, or other specialized gates. The above is not a substitute for the complete release gate matrix.

## 8. Failure handling and diagnostics

- `curl: (18) Transferred a partial file`: interrupted transfer, not proof of database failure. The Node download patch added bounded retries while retaining checksum/TLS checks. Inspect VPN/network connectivity if it persists. Do not disable checksum/TLS checks.
- `Development candidate ... BLUECLOUDE_DEVELOPMENT_VM=1`: check that this is a disposable VM, then use the exact canonical command. Do not remove the guard.
- `429 hosting_busy`: bounded retry only for known pre-operation busy responses, never blindly retry unknown mutation results. Inspect persistent contention.
- `__pycache__ ... Permission denied` on cleanup: historical bug fixed in updater/TLS scripts. Confirm actual deployment markers before deciding whether deployment succeeded. Do not broadly delete `/tmp` or change ownership of system paths.
- A failed activation must not start an API against an incompatible SQLite ledger. Preserve the live database, cold backup, retained release and logs. No automatic DB restore, incompatible rollback, manual ledger edits or destructive recovery commands to force a test pass.

```bash
sudo systemctl status hosting-panel-api.service bluecloude-account.socket bluecloude-preview-nginx.service --no-pager
sudo journalctl -u hosting-panel-api.service -n 150 --no-pager
sudo journalctl -u 'bluecloude-account@*.service' -n 150 --no-pager
sudo python3 -I installer/managed-domain-request.py --verify-all
```

Use the runbook for recovery. Retained `.refresh-previous.*` releases and backups consume disk; inspect before any cleanup. Never include secret-bearing diagnostics in shared logs.

## 9. Current development checkpoint (2026-12-12)

**Source baseline:** supplied ZIP `BlueCloude-source-85e042a-20261212-214944-665.zip`. No `.git` metadata or live VM access in the review environment; the filename identifies the export. PLAN.md records v0.7.0 / schema 11 upgrade and regression at the previous agent checkpoint, including PHP settings, MariaDB, backups, scheduler, phpMyAdmin and native resource/account lifecycle. These are historical agent-reported results, not independent live evidence for `85e042a` or this new patch. `RULE.md` and the prior `DEVELOPMENT.md` were not in the supplied export. Do not reconstruct RULE.md; check its actual repository location/export exclusions.

**Current increment:** backup file collection and restore run with a pinned home, chroot and tenant UID/GID; archive and private storage validation, source/recovery retention, bounded dump output, and noninteractive SQL client protection. No new migration or version bump. Read [ADR 0026](docs/adr/0026-backup-and-sql-client-confinement.md). Update and confirm matching commit before new live acceptance. Old archives are not retroactively certified; they remain listed and are not automatically pruned or restored. Review them offline, retain independent copies and create new verified backups. Backup/restore is not a whole-account transaction and live application writes are not paused.

### Targeted regression for the current increment

```bash
cd ~/hosting-panel
sudo python3 -I -B tests/test-backups.py
echo "BACKUP UNIT TEST EXIT CODE: $?"
python3 -I -B tests/test-mariadb-manager.py
echo "MARIADB UNIT TEST EXIT CODE: $?"
```

After the canonical update, on the disposable VM only, verify that the existing standalone MariaDB QA fixture IDs 999901/999902 are unused before running its live test. The backup API live test creates its own unique QA account and retains fixtures on failure.

```bash
sudo python3 -I -B tests/test-mariadb-live.py
echo "MARIADB LIVE TEST EXIT CODE: $?"
sudo python3 -I -B tests/test-backups-live.py
echo "BACKUP LIVE TEST EXIT CODE: $?"
```

Also run the standard backend and authenticated live suites in section 7 if accepting this checkpoint. No production deployment. On failures preserve the source and recovery backups; do not automatically restore the VM database or modify a migration ledger. See PLAN.md for actual test counts and remaining issues.

### Remaining scope before production acceptance

- Verify the newly hardened backup and SQL paths on Ubuntu/MariaDB with matching deployed commit; complete durable job/recovery, consistency, storage budgets, alternate/off-server restore and backup acceptance.
- Complete real kernel disk/inode/I/O quota on a suitable disposable filesystem, and remaining account termination/transfer/legacy/database-aware suspension.
- Real phpMyAdmin tenant isolation/session acceptance, retained WordPress upgrade/reboot and independent clean-install drill. The existing installer retains its development opt-in; do not claim these gates passed based solely on a source version marker or historical smoke tests.
- Follow `docs/production-roadmap.md` toward v1.0; public DNS/ACME, SFTP, monitoring, MFA/security and other production features need explicit scoped milestones. Continue on `main` and preserve the current panel design.


## 10. Operator maintenance checkpoint (2026-12-12)

Owner evidence for `79c92754c6d3a3c5b3d368e6eb9a71edf08f8434`: production build, update, re-provision, all 14 required units, backend (including integration/race/vet), 23 UI unit tests, live API/PHP/security tests through logout, and native account/lifecycle/recovery succeeded. Chromium launch failed because libnspr4.so was absent; the E2E suite did not pass. Backup creation returned HTTP 503; worker journal only recorded the generic confined-child failure, not its underlying cause. Do not mark Backup accepted yet.

The next incremental patch retains version 0.7.0/schema 11 and adds the following commands (all old menu numbers remain stable):

| Menu | Command / purpose |
| --- | --- |
| 14 | `bluecloude service start\|stop\|restart ALIAS` — fixed Linux service allowlist, explicit YES |
| 15 | `bluecloude reset-admin LOGIN` — existing enabled admin only, RESET confirmation, hidden password and session revocation |
| 16 | `bluecloude backup list\|create ACCOUNT_ID`; `bluecloude backup restore\|delete ACCOUNT_ID BACKUP_ID` — root-only existing backup worker; confirm mutations; retention and archive validation apply |
| 17 | `bluecloude test browser` — pinned browser launch preflight, optional YES to install missing Chromium OS dependencies |
| 18 | `bluecloude report` — private mode-0600 doctor report, no raw journal |
| 19 | `bluecloude repair services` — start inactive managed units, excludes MariaDB and Windows |
| 20 | `bluecloude recovery` — recovery guidance, no automatic downgrade |
| 21 | `bluecloude uninstall-plan` — inventory only, no removal |
| 22 | `bluecloude logs backup` (also all/account/php/database/api) — targeted local journal |
| 23 | `bluecloude test all` — complete reviewed development suite manifest, sequential, private combined report, continue independent tests after failure |
| 24 | `bluecloude accounts` — read-only account IDs and state |

Use the existing installation; after committing the reviewed patch to main, run `bluecloude update`, then `bluecloude` and options 2, 5, 6, 8. Type DEV for disposable live QA and YES only to approve the browser dependency installation. Option 6 now performs browser launch preflight before authenticated QA mutations. If backup fails, use option 22 then 2, or `bluecloude logs backup`, and share only relevant sanitized errors. The confined child now reports a fixed phase, exception category and errno/signal; the old 503 was not reproduced locally, so the repair is not yet proven on WSL. Do not weaken confinement or use root to read tenant files to force acceptance. Option 7 already passed on the prior checkpoint; rerun as needed for a new full acceptance cycle. Option 23 is not a complete production release gate. Password recovery integration tests run in option 5 using synthetic data; do not reset the real admin just to test it.

See ADR 0028 and PLAN.md. Next panel development priorities remain filesystem quota/inode/I/O enforcement and account termination/transfer, then the documented production roadmap. No public deployment, automatic destructive rollback, actual uninstall or general tenant CRUD through CLI in this increment.


## Consolidated development QA

Run `bluecloude test all` (or menu 23) from the regular Linux development user after updating to the matching committed revision. Confirm `DEV` once for the full disposable-environment run. This executes the reviewed manifest in `panel-cli/cmd/panel-cli/test_all.go` (41 runnable suites, four historical/covered/parameterized entries reported as MANUAL). Go foundation, storage/auth/API/CLI/race/vet, frontend unit, Python regression, root confinement, provisioning, Nginx/PHP, installed smoke, real API/Chromium, native resource/account lifecycle, MariaDB and backup recovery, batch fault recovery, and WordPress are covered. The frontend unit suite is independent of browser launch readiness. The current backend suite covers the older standalone identity/storage suites; the 0.2.0 foundation gate and operator-selected active-root probe are not automatically run. New unregistered test scripts are reported BLOCKED rather than executed as privileged commands; add reviewed entries when extending the test inventory.

All independent suites run sequentially after failures; unsafe revision mismatch or occupied fixed fixtures are BLOCKED. The historical fixed-ID tests have a read-only collision guard for their reserved IDs. This is not a reservation: use an idle disposable VM/WSL environment and do not run concurrent QA or hosting changes. Ctrl+C requests stopping further suites; let the running child perform cleanup. Sudo, dependency confirmation and network downloads remain interactive. The aggregate runner now verifies the administrator once per invocation and shares the credentials in memory with the reviewed authenticated suites through private, one-shot Unix sockets; standalone tests still prompt locally. Some live tests restart services or retain disposable accounts/data. Never run on production or on a machine containing real hosting customers. No Windows settings/services are changed by this runner.

The terminal and `~/bluecloude-qa-*.log` receive detailed output, source/install/provision revisions, suite exit status, duration and a final summary. The file is created mode 0600; it is raw test output and may include sensitive fixture/error details, so review/redact it locally before sharing (prefer just the summary or relevant errors). PASS is a successful suite exit, not a count of individual assertions; any internal skips remain in the detailed output. FAIL/BLOCKED make the command exit nonzero; MANUAL scope is listed explicitly and is not claimed to pass. Reports remain local. This command never installs/updates the panel itself and is not called by the build. Independent clean installation, actual reboot and production security/acceptance still require separate operator-controlled drills.

### Resource accounting and QA follow-up (0.7.0)

The reported WSL run of 2e3a14a had 33 PASS, 5 FAIL, 3 BLOCKED and 4 MANUAL entries. Browser dependency preparation and native lifecycle/readback succeeded. Backup 503 and PHP Gate 5 HTTP 500 remain unverified; the next QA report collects the worker journal and sanitized PHP failure stage/errno. Wrong credentials (401) are not retried; selected Python live gates respect the existing 60-second rate-limit response with at most five waits. Never disable login throttling for QA.

The Resource Statistics screen now has on-demand account-home usage. The GET worker scans as the account UID in its chroot, without creating directories; it returns logical/allocated bytes and unique inodes, including Trash and excluding database and backup storage. A scan is best effort, not a consistent snapshot; the current limit is 1,000,000 visited entries, depth 64 and a 20-second periodic time check. Failed or oversized scans are unavailable, never partial success. These limits also apply to File Manager quota prechecks. Only two API storage measurements may run concurrently. File Manager quota checks are not kernel-wide enforcement; no filesystem, mount or kernel configuration is changed. Kernel Disk/Inode quotas and I/O/IOPS enforcement remain development tasks.

Randomized fixtures for live kernel and MariaDB tests are checked against existing panel, OS, systemd and SQL state before use. They do not reserve IDs against concurrent external operators. Run only on a quiescent disposable Linux QA environment. No existing fixture is deleted to clear a collision. Continue to run `bluecloude test all` separately from builds and updates; review private reports before sharing. WSL is not production acceptance.

## Local database endpoint and focused hosting regression

The owner report at `b45b4d1` confirmed the build and 35 suites; six still failed, with no blocked suites and four manual entries. The Linux MariaDB socket is the canonical application endpoint for newly created or rotated credentials: use `localhost` (PHP/MySQL client Unix socket `/run/mysqld/mysqld.sock`), not `127.0.0.1`. This avoids ambiguous Windows/WSL TCP loopback routing. The existing Linux loopback TCP listener and existing accounts are preserved for compatibility; no Windows changes are performed. Native Linux TCP authentication remains in the SQL acceptance test, but WSL TCP authentication is not claimed or attempted. Existing applications using TCP are not silently modified; their owner may need to change only the hosted Linux application's database host to `localhost` after verifying the local endpoint. Never rotate existing credentials merely to test.

After the reviewed update, use `bluecloude test hosting` for the sixteen focused regression suites (the original eleven plus managed domain journal, native lifecycle/resource readback, account lifecycle, native File Manager and batch recovery). It shares the full QA manifest, revision guard, DEV confirmation and private summary. `bluecloude test all` remains the full separate QA command. Enter the actual nonempty administrator login and password locally once per aggregate run; no security throttle is disabled. Neither test command is production acceptance. The remaining WSL Backup identity-drop failure is logged with individual phases and capability hints. No root backup fallback is allowed.


## Single-prompt development QA

Run `bluecloude test hosting` (16 suites) or `bluecloude test all` (42 runnable suites and four MANUAL entries) as the regular Linux development user. Confirm DEV, then enter the panel administrator name and hidden password once. The runner verifies a real HTTPS administrator login and logs that preliminary session out with CSRF protection. It retains the credentials in process memory for this invocation only. Each reviewed authenticated suite makes its own genuine login using a private, one-shot Unix socket in a mode-0700 directory and peer UID checks (root for sudo suites, the invoking user otherwise). No password is passed in command arguments, environment variables, sudo stdin, or the combined report. Only the ephemeral socket pathname is passed to the intended test. The browser test retains its existing short-lived mode-0600 Playwright credential handoff in private tmpfs, removed by the test cleanup. No password is persistently cached by the CLI. The OS/root and the invoking account are trusted; this is not a defense against compromised local accounts, tracing or memory/swap access. Forced termination can leave empty socket directories or existing browser tmpfs artifacts for inspection; never include these in reports.

Invalid or unavailable credentials block authenticated suites rather than repeatedly prompting or replaying HTTP 401. Independent non-authenticated suites still run. The real login rate limit is unchanged; bounded 60-second waits for HTTP 429 can still occur (the preliminary verification consumes a login attempt). Sudo may still request the Linux password and browser dependency installation may require YES. Direct `test live`, `test native`, `test backup` and standalone scripts still use their own local prompt; no production login/session behavior is modified.

The owner run at `bc86f20f0289d274d695fb735acd5f6c3aa52ed6` confirmed 10/11 focused hosting suites, including real Chromium E2E, MariaDB socket isolation and rotation, database recovery, native PHP and WordPress database recovery. Full account Backup remained HTTP 503; worker diagnostics established `drop-uid`, `errno=1`, `setuid_cap=0`, `setgid_cap=1`. The reason the effective UID capability is absent from that worker is not yet established. On backup failures the live test now also captures read-only effective account/home-files unit capability policy and PID 1 capability booleans. No service permissions or capability bounds are relaxed and no root data-access fallback is introduced. Use the existing normal update and run the focused QA again; inspect the new private report. WSL is not production acceptance.


## Schema 13 acceptance follow-up

The owner report for `e137fabc3c9da9b94fea7386d2a2ac3d7d8ef4b8` confirms the pinned build and TypeScript check, matching deployment/provision revisions, Schema 13, one-prompt QA on WSL, API/browser E2E, local SQL isolation/recovery, actual cgroup CPU/RAM/task and I/O controller configuration/readback, and Gate 3 full termination. The partial aggregate log has 36 PASS and four FAIL entries; it ends during suite 41 (batch recovery) on HTTP 429 waits. No final summary or Gate 6 result was supplied. Backup creation reached download but the test raised NameError before that request, so download/restore are still unverified. Storage fixture reports `kernel_quota_enforced=False`; a supported independent Linux filesystem is required to prove filesystem quota enforcement.

The follow-up fixes the strict native limits test expectation to include the schema 12 nullable I/O fields, restores the missing JSON import in the backup live test, and validates native peer route journals through the native worker before legacy PHP root conflict checks. This avoids treating a valid native probe as unrecognized legacy PHP. Pending, drifted, unsafe and same-account native routes remain rejected; no configuration is rewritten by the check. The reported Gate 4/5 errors lacked the underlying helper stderr, so the exact live cause remains to be confirmed. Both gates now collect bounded failure diagnostics. The focused hosting suite contains 16 reviewed entries; the full manifest remains 46. Run `bluecloude update` and `bluecloude test all` on the disposable VM to obtain a complete report. Account login admission permits five attempts in five minutes; a successful login also consumes an attempt. Bounded HTTP 429 waits are intentional and are not bypassed or changed by this patch. No additional panel credential prompt is introduced.

## 04c2961 complete WSL QA and next storage acceptance checkpoint

The owner reported the complete matching `04c29617fa54cd1527b0e6c4fced64d3b62187e9` run: 42 PASS, 0 FAIL, 0 BLOCKED, 4 MANUAL. Native PHP, full account archive backup/restore, Gate 3 termination, Gate 4/5, real Chromium, batch recovery and real WordPress acceptance passed. The temporary accounting fixture intentionally expects `kernel_quota_enforced=False`; do not infer real mount enforcement from it. PLAN.md is the current evidence ledger. The owner ZIP labeled 04c2961 did not include this handoff, RULE.md or the root launcher; this handoff is recovered from the previous delivered documentation and updated, without fabricating RULE.md or replacing the launcher.

After extracting the reviewed patch and committing it to `main`, use the existing disposable installation, not a reinstall. Retain an independent backup/checkpoint. Run `bluecloude update`, followed separately by `bluecloude test storage` (menu 25). The new six-suite focus uses one administrator credential prompt and a combined private report; both new live probes are also included in the 20-suite `test hosting` and the complete 48-entry `test all` (45 runnable plus three historical MANUAL). Tests remain separate from build/update. The explicit `DEV` confirmation covers the synthetic account creations and cleanup. No additional password cache is introduced.

The kernel quota probe requires an operator-prepared, quota-capable actual hosting filesystem with active user quota and quota tools, not merely a temporary filesystem image. The test does not enable quotas, remount filesystems, install software, or change Windows. If BLOCKED, inspect the reported mount and prerequisites; do not modify the WSL disk automatically. Prepare a disposable independent Ubuntu VM with active quotas on its hosting filesystem and rerun the same gate. A FAIL after creation is not a prerequisite skip; inspect the exact failure and retained fixture if cleanup fails. The root probe verifies the default and custom native root with real TLS/HTTP and preserves old contents through the root switch. Cleanup uses the existing confirmed termination API for the newly created fixture only. See ADR 0035. Live execution of the new probes is still required; no production sign-off, no schema/version/UI change.

### Storage acceptance follow-up (6c56d9c)
The owner confirmed build/update and four storage suites; quota tooling was absent and the native root probe incorrectly attempted mkdir directly under the protected account home. The new probe explicitly requires `protected_path` (HTTP 400) and then uses native domain configuration to create the requested root; existing permissions and content retention checks are unchanged. On the disposable Ubuntu distribution, install missing quota tooling explicitly with `sudo apt-get update && sudo apt-get install -y quota`, inspect `findmnt -T /home -o TARGET,SOURCE,FSTYPE,OPTIONS` and `sudo quotaon -pu "$(findmnt -n -o TARGET -T /home)"` (print status only). Do not enable quotas or modify mounts merely to make QA pass. Run the normal update and `bluecloude test storage`. Active user quota and actual EDQUOT must still be demonstrated; an inactive mount stays BLOCKED. No changes to the Windows database or filesystem.
