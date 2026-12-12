# BlueCloude — Development workflow and AI handoff

Last handoff: 2026-12-12. Owner requested a pause in development after the resource-readback patch. This document records the established workflow; it does not authorize a release or further changes while paused.

## 1. Instructions for future AI assistants and contributors

- Read `AGENTS.md`, `RULE.md`, `AGENT.md`, `PLAN.md`, this file, and the relevant acceptance and architecture documents before editing. `RULE.md` was absent from the supplied source export; ask for it if needed, and do not invent its contents. Use the current committed source as the authority, not an earlier patch or an AI summary. GitHub is the canonical repository.
- Until v1.0, commit development increments directly to `main`. Do not create a development branch by default. Keep Git history; do not force-push, reset divergent changes, or overwrite unrelated owner work. Committing to main is not release acceptance.
- Preserve the existing panel design, light/dark themes, component conventions, folder hierarchy, API and worker security boundaries. Read the actual files before modifying them. Request at most 10 missing files in a message; do not request files already available and verified current.
- Deliver only new/changed files as individual downloads with exact root-relative placement paths, plus a ZIP whose contents can be extracted directly into the repository root. No extra enclosing directory. Label cumulative versus incremental patches and their baseline. Do not include secrets, live database files, dependency caches or build outputs in source patches.
- Keep build, deployment and tests separate. Do not add test execution to the build/install/update workflow. Run standalone checks where possible, then provide the owner with applicable Linux commands. Do not claim a test passed if it was skipped, mocked, interrupted, or not run. Distinguish local evidence from actual Ubuntu acceptance.
- Use the existing Linux installation by default. The project is currently a development candidate, not an approved production release. The opt-in `BLUECLOUDE_DEVELOPMENT_VM=1` is only for a disposable Ubuntu 24.04 LTS test VM or snapshot. Take a checkpoint before deploying a new migration or running fault-injection/live QA tests. Do not run overlapping updaters or destructive tests on production.
- Update `PLAN.md` with verified progress, source revision, remaining blockers and unrun acceptance gates. Do not bump version strings merely to claim a milestone. The owner wants the complete path through v0.7.0; the scope of v0.7 itself must be defined and its gates passed, not assumed complete.
- Never disclose or record administrator passwords, session tokens or private keys in documentation or logs. Owner enters interactive credentials locally.

## 2. Environment and current baseline

| Item | Value |
| --- | --- |
| Repository | `https://github.com/Yuozarseiph/bluecloude-panel` |
| Branch | `main` |
| Linux checkout | `~/hosting-panel` |
| OS | Ubuntu 24.04 LTS, systemd |
| Release marker | `0.6.0` (development) |
| SQLite schema | `10` |
| Agent | `0.2.0` |
| Go pinned for authenticated build/tests | `1.27.5` |
| Node.js pinned | `22.24.0` |
| Existing management URL | `https://panel.bluecloude.test:8443/` (SSH-forwarded) |
| Hosting preview | loopback HTTP 8080, HTTPS 8444 |
| Owner's Linux HTTPS proxy | `socks5h://127.0.0.1:10810` |

Use both uppercase and lowercase HTTPS proxy variables in the owner's Linux build/update/test commands. The proxy address is local to that Linux environment; do not assume it works on a fresh machine. Keep TLS and checksum verification enabled. Do not change pinned toolchains to work around an offline test environment.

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

Run as the regular SSH user (not as root; the updater requests sudo where necessary). First verify the checkout is on `main` with no unintended local changes, and take a disposable VM checkpoint. The following is the owner's standard command:

```bash
cd ~/hosting-panel
git pull --ff-only origin main && env BLUECLOUDE_DEVELOPMENT_VM=1 HTTPS_PROXY=socks5h://127.0.0.1:10810 https_proxy=socks5h://127.0.0.1:10810 bash installer/update.sh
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

At this checkpoint expect version `0.6.0`, schema `10`, all three commit IDs equal, and API `active`. Expected versions must be updated only when an actual reviewed migration/release is introduced. If any marker is absent or mismatched, investigate rather than forcing it.

## 5. Build only (optional, independent of deployment and testing)

```bash
cd ~/hosting-panel
env HTTPS_PROXY=socks5h://127.0.0.1:10810 https_proxy=socks5h://127.0.0.1:10810 bash installer/build.sh
echo "BUILD EXIT CODE: $?"
```

Run without sudo. Outputs under `build/`; no service activation and no implicit test execution. Do not commit generated artifacts.

## 6. Fresh install — exceptional path, clean disposable VM only

Do not use this instead of the normal update. A booted Ubuntu 24.04 VM, clean committed source, required network access and no conflicting existing install are required. On the existing configured test environment:

```bash
cd ~/hosting-panel
sudo env BLUECLOUDE_DEVELOPMENT_VM=1 HTTPS_PROXY=socks5h://127.0.0.1:10810 https_proxy=socks5h://127.0.0.1:10810 bash installer/install.sh
echo "INSTALL EXIT CODE: $?"
```

On a separate fresh VM where this local proxy is not configured, omit the two proxy variables or use that VM's approved proxy. Run interactively. Do not delete an existing installation or database to satisfy fresh-install guards. See `docs/0.6.0-vm-acceptance.md` for the separate clean-install and retained WordPress upgrade paths.

## 7. Standard tests — independent commands

Run sequentially; record the immediate exit code and stop on failure. The backend test is source-level and can also run before installation. Live tests require a matching deployed commit and a disposable VM; they create QA accounts/sites and may retain fixtures for inspection.

### Backend integration, race detector, vet and CLI

```bash
cd ~/hosting-panel
env HTTPS_PROXY=socks5h://127.0.0.1:10810 https_proxy=socks5h://127.0.0.1:10810 bash tests/test-sessions.sh
echo "BACKEND TEST EXIT CODE: $?"
```

### Main authenticated live suite, UI unit tests and Chromium

```bash
cd ~/hosting-panel
env HTTPS_PROXY=socks5h://127.0.0.1:10810 https_proxy=socks5h://127.0.0.1:10810 bash tests/test-auth-live.sh
echo "LIVE TEST EXIT CODE: $?"
```

### Native domain, recovery and account lifecycle — targeted regression

```bash
cd ~/hosting-panel
sudo python3 -I -B tests/test-native-domains-live.py --test-recovery --test-account-lifecycle
echo "ACCOUNT LIVE TEST EXIT CODE: $?"
```

The recovery flag intentionally simulates a lost completion on a QA domain and restarts the API. Account lifecycle tests cover native database-free accounts, not all legacy/database cases. Do not run on the normal working server. Exact `429 hosting_busy` can be retried by the test's bounded helper; it must still assert the expected authorization status.

### Resource readback — latest pending development checkpoint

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

These test scripts/flags require the resource-readback patch to be applied. The live mode verifies actual CPU, memory and task cap readback, package propagation to two QA accounts, idle accounts and shared PHP accounting. For regression across all three optional paths, the native test supports combining `--test-resource-readback --test-recovery --test-account-lifecycle`. Only run the extra modes when relevant. Do not rerun already accepted unchanged tests just to fill a report.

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

- `curl: (18) Transferred a partial file`: interrupted transfer, not proof of database failure. The Node download patch added bounded retries while retaining checksum/TLS checks. Inspect proxy connectivity if it persists. Do not disable checksum/TLS checks.
- `Development candidate ... BLUECLOUDE_DEVELOPMENT_VM=1`: check that this is a disposable VM, then use the exact canonical command. Do not remove the guard.
- `429 hosting_busy`: bounded retry only for known pre-operation busy responses, never blindly retry unknown mutation results. Inspect persistent contention.
- `__pycache__ ... Permission denied` on cleanup: historical bug fixed in updater/TLS scripts. Confirm actual deployment markers before deciding whether deployment succeeded. Do not broadly delete `/tmp` or change ownership of system paths.
- A failed activation after schema v10 commits must not start a schema-v9 API. Preserve the live database, cold backup, retained release and logs. No automatic DB restore, incompatible rollback, manual ledger edits or destructive recovery commands to force a test pass.

```bash
sudo systemctl status hosting-panel-api.service bluecloude-account.socket bluecloude-preview-nginx.service --no-pager
sudo journalctl -u hosting-panel-api.service -n 150 --no-pager
sudo journalctl -u 'bluecloude-account@*.service' -n 150 --no-pager
sudo python3 -I installer/managed-domain-request.py --verify-all
```

Use the runbook for recovery. Retained `.refresh-previous.*` releases and backups consume disk; inspect before any cleanup. Never include secret-bearing diagnostics in shared logs.

## 9. Paused development checkpoint (2026-12-12)

**Last operator-verified installed revision:** `3fb85de0dc23d595af1b348d461a1185edec5278` — update exit 0 and native recovery/account lifecycle live exit 0. The earlier `edb6b36542cfe3e516e0783373afe2f2e28a79a1` revision passed the actual schema-v9-to-v10 refresh, backend integration/race/vet/CLI, UI 23/23, Chromium 1/1 and both authenticated live runs. The root-owned lock fixture and populated cgroup Go fixture were skipped, not passed. The intervening busy-retry patch changed tests/docs, not production logic.

**Most recently delivered, not yet operator-accepted:** `BlueCloude-0.6.0-resource-readback-dev.zip` (14 root-relative files, baseline `3fb85de`). It adds desired versus actual local CPU/memory/task caps, shared account cgroup accounting and strict worker readback. Local reports: 6 worker tests, Go fixture/default-tag race/vet, 23 UI, 9 native domain, 3 account lifecycle, 8 busy-retry, 5 dynamic security, 14 static publisher and release consistency passed. The pinned tagged Go integration, production UI build, Chromium and real kernel/package acceptance are still pending for this patch. No newer deployed commit has been provided. Check Git and installed markers when development resumes; do not assume the patch was applied.

Resume from that actual repository state. If the resource patch has not been applied, review/extract it, then use sections 3–4 and the relevant tests in section 7. If it is already applied, avoid re-extracting old files. This documentation patch is independent of it and changes no application code, schema, version, or test behavior.

### Remaining scope before v0.7.0

| Milestone | Remaining work |
| --- | --- |
| 0.6.0 Account & Domain | Legacy/database-aware account suspension, termination, populated account/domain transfer, writable Home confinement, remaining acceptance gates |
| 0.6.1 Resource Enforcement & PHP | Resource readback live acceptance, automatic reconciliation, real disk/inode/I/O limits, PHP settings and package enforcement |
| 0.6.2 Database Manager | Complete database users/grants, password rotation, import/export, secure phpMyAdmin integration and acceptance |
| 0.6.3 Backup & Restore | Full/partial backup, schedules, retention/storage, restore center and real recovery tests |
| 0.7.0 | Complete prior gates; define explicit v0.7 scope and acceptance, including applicable clean install, upgrade, retained WordPress, reboot and security checks |

Native domain lifecycle, recovery, atomic primary designation, shared PHP retirement/resume, account inventory and native database-free account suspension have been tested in their implemented scopes. This does not certify complete account lifecycle or full resource enforcement. No final release of v0.6.0 or v0.7.0 is claimed. Keep development paused until the owner requests resumption.
