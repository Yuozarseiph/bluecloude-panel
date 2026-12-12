# BlueCloude Panel — Engineering Rules

## Purpose

Build a secure, lightweight, independent, multi-user web hosting control panel, initially for personal use on Ubuntu 24.04 LTS and eventually suitable for commercial distribution without rewriting the core. The project is not a wrapper around cPanel or DirectAdmin. Central multi-server management and billing are outside the current scope.

Read this file and `PLAN.md` before changing anything. Inspect the actual current checkout, not a remembered or assumed version. If required source is missing, request only the necessary files (at most ten per request). Do not ask for unchanged files that are already available and verified. Do not silently change architectural decisions; record significant changes as ADRs in `docs/adr/` and update the plan.

## Fixed architecture

- `panel-ui/`: React, TypeScript, Vite, Tailwind CSS, Lucide. All visual source belongs here. Build assets are embedded in the Go API; no backend-generated UI templates.
- `panel-api/`: unprivileged Go HTTPS API, authentication, RBAC, business logic, persistence and job orchestration. Use `net/http` and small reviewed dependencies where needed. SQLite first; keep the data access layer and migrations suitable for a later MariaDB option.
- `panel-agent/`: separate privileged Go process with explicit operation allowlists, validation, audit and system service drivers. `panel-agent/drivers/` holds independent drivers. No generic command runner.
- `panel-cli/`: Go CLI for administration and diagnostics.
- `contracts/`: shared versioned API/OpenAPI and agent JSON contracts. Keep implementations and tests consistent with these contracts.
- `installer/`: reproducible build, installation and deployment scripts, systemd units; add general upgrade, rollback and uninstall incrementally.
- `tests/`: independent unit/contract/integration/security/E2E entry points. Tests are never an implicit part of the build command.
- `docs/`: English architecture, ADRs, test reports and technical documentation. Root `PLAN.md` is the canonical roadmap and progress ledger.

Use Go for both API and agent, but never combine them into a single privileged process. PHP is a hosted workload only, not a panel dependency. The panel must remain usable when the hosted Nginx/Apache/PHP-FPM services fail. Release artifacts should ultimately run without Go, Node.js or Composer installed on the target server.

## Security invariants

- The browser talks only to the API over HTTPS. The API never runs as root and cannot execute arbitrary privileged commands. Agent access is restricted to a local Unix socket with least-privilege permissions and validated callers. No public agent listener.
- Allow only well-defined, bounded, validated operations and arguments. Never interpolate untrusted input into a shell. Validate domains, paths and identities; defend against symlink races, traversal, command injection and resource exhaustion. Use timeouts, locking and explicit errors.
- Use safe config templates, atomic writes, config validation, rollback and reconciliation. Make operations idempotent where possible. Record audit events without passwords, tokens or private keys.
- For authentication: Argon2id, secure HttpOnly SameSite session cookies, rotation and expiration, CSRF defenses, origin/fetch-metadata checks, login throttling, and deny-by-default server-side authorization. External top-level navigation to the UI must not weaken API or mutation protections. Add TOTP before public release.
- Each hosted site has its own Linux user, document root and PHP-FPM pool. Enforce filesystem permissions; `open_basedir` is supplementary, not a security boundary. Add cgroups v2 and further isolation before production.
- Keep the current unauthenticated alpha bound to `127.0.0.1`. Do not expose port 8443 publicly until authentication and security gates pass. Keep TLS verification enabled for automated checks. Never commit secrets, TLS keys, personal connection settings or real customer data.
- Use reviewed and pinned dependencies, lockfiles, checksums and eventually signed release artifacts. Prefer supported patched toolchain releases; verify compatibility rather than assuming an old baseline is safe forever.

## UI and language

Preserve the existing layout, components, navigation, spacing and visual identity unless the owner explicitly requests a redesign. Use Claude-inspired warm neutral surfaces, blue accents, soft edges, clear status text, light/dark themes and responsive layouts. Use CSS theme variables and logical properties. Keep English strings in locale files; prepare for RTL without adding Persian text to the default UI. Use local font assets. Use meaningful loading, error, empty and success states. Destructive operations require explicit confirmation; domain deletion requires typing its name.

Use a shared, accessible, theme-aware control library: no `window.alert`, `window.confirm`, `window.prompt`, default browser form-validation bubbles, unstyled select/checkbox/progress elements or duplicated focus outlines. Use custom in-panel confirmation dialogs, inline field errors directly below the relevant input, contextual success and failure messages beside the action, consistent input heights and spacing, and one deliberate keyboard-visible focus indicator. Do not remove keyboard accessibility. Verify light/dark, full-width layouts, sticky header, overflow and keyboard interaction on desktop and mobile. Native browser security warnings and password-manager/autofill surfaces are not controlled by the app.

The supported installer and updater must install and configure required hosting services automatically, prompt for needed deployment values with clear validation and retries, provision appropriate TLS, validate service configuration, and preserve existing operator-managed services and site data. For a local `.test` preview use a self-signed certificate, never describe it as publicly trusted. Public domain and ACME configuration belong to the production hosting/SSL phases. Provide independent drivers and a web-server selection path for Nginx and Apache when both are supported; do not present unsupported options as working. Keep the Go panel independent of either web server.

All default UI, CLI, logs, errors, source comments, READMEs, ADRs, commit suggestions and release notes are English. Persian is for collaboration with the owner and an optional future locale. Translate legacy Persian documentation without losing requirements; do not mark it translated until verified.

## Development and delivery workflow

1. Read `PLAN.md`, inspect source and Git status, identify the active phase and acceptance criteria. Fix blockers before adding unrelated features.
2. Make the smallest coherent change, preserving folder structure and backward compatibility where possible. Document migrations, new dependencies and operational effects.
3. Run relevant tests separately from the build. Include negative/security tests, and record actual commands, results and untested environments. Never claim a test, CI run or server deployment happened without evidence.
4. Provide a root-relative ZIP of only the changed/new files for updates (full source only when requested), plus individually accessible changed files, exact copy paths, an English commit message, update instructions and rollback/recovery instructions. Do not overwrite unrelated local configuration.
5. The owner extracts into the local Windows repository root, reviews changes and pushes to `main` on `https://github.com/Yuozarseiph/bluecloude-panel.git`. GitHub is the canonical source. Until v1.0, commit coherent development increments directly to `main` as requested by the owner; do not require a separate development branch. A source commit is not release acceptance or deployment approval. The test server pulls via `git pull --ff-only origin main`; never force push, hard reset, or silently overwrite divergent work.
6. Pulling source is not deployment. Use the explicit release-specific build/update procedure, keeping tests separate. Preserve existing TLS, config, data and user files. Privileged deployment must be narrow and explicit; build unprivileged. Do not treat `install.sh` as a general updater until implemented and tested.
7. Update `PLAN.md` with completed work, exact verified commit/version where known, evidence, remaining failures and the next step. Advance only after the current gate passes and the owner confirms it. Keep failures and pending tests visible.

## Test environment (development only)

- Primary development environment: disposable Ubuntu 24.04 LTS on WSL2 with systemd and native Linux filesystem. Keep source under `~/hosting-panel`, not `/mnt/c`. An independent Ubuntu VM or equivalent server remains required for production-like acceptance.
- The owner's WSL networking uses the Windows VPN without manual proxy exports. Preserve local settings; never stop or reconfigure Windows services. A mirrored-network port collision on 3306 was resolved by the operator using WSL `ignoredPorts=3306`; this is host-specific, not an installer action.
- Panel HTTPS remains loopback-only on 8443 (Windows localhost access where supported). On independent Linux VM use SSH local forwarding; optional SOCKS proxy is environment-specific, not a requirement.
- Server source: `~/hosting-panel`; installed releases: `/opt/hosting-panel/`; config and TLS: `/etc/hosting-panel/`; agent socket: `/run/hosting-panel/agent.sock`.
- Services: `hosting-panel-api.service`, `hosting-panel-agent.socket`, `hosting-panel-agent.service`.
- Take a verified WSL export or independent VM checkpoint before risky deployments and keep independent backups. Do not confuse a checkpoint with an independent backup.
- `Panel-SSH.bat` and `Panel-Git.bat` are workstation tools. Keep their local configuration and the tools themselves outside tracked product source unless the owner explicitly decides otherwise.

### Role and hosting extension rules

Role selection must be a reusable custom dropdown populated from the actual backend role catalog, never a two-option segmented switch. Preserve keyboard support and inline feedback. Built-in Administrator and User remain stable; custom roles grant only explicitly implemented server-side permissions. Add new permission definitions, UI controls and negative authorization tests with each real feature. Never infer authorization from navigation visibility. Custom role changes revoke assigned sessions. Do not silently downgrade a database schema or discard post-upgrade records.

For privileged operations use fixed allowlisted requests, root-owned code/config and strict validation at both API and worker boundaries. The v0.5.0 static preview helper has a single create-domain request; it must never accept a shell command, uploaded configuration, arbitrary filesystem path, or general service-control request. Keep PHP tenant isolation and public hosting closed until independently verified. Keep tests separate from builds and run live acceptance against the deployed revision, not an unrelated provisioning-only commit.

### Management namespace and production rules

Separate the system management hostname and certificate from administrator-owned and tenant-owned hosted websites. Reserve the management hostname and descendants in backend, privileged worker and installer. Never list or provision it as a website. Do not derive trusted origins from forwarded headers. Keep direct loopback recovery; changing a local development certificate requires a private backup, explicit verified SANs and a verified restart. Public certificate lifecycle and administrator-driven hostname changes require their own accepted implementation. Administrator-owned websites are not root-owned execution contexts.

Treat cPanel/WHM capability parity as a staged product backlog, not permission to expose unfinished services. See `docs/production-roadmap.md`. Tenant ownership, isolation, quotas, recoverability, TLS/DNS, security gates and real negative tests are release requirements. Keep automatic installation/configuration and shared UI controls; no placeholder features advertised as operational.

### Hosting ownership boundary

- Separate system management hostname, administrator-managed hosted sites, and explicit user-owned hosted sites. A hosted domain is not a management endpoint. Never silently assign existing sites to arbitrary users.
- Reauthorize administrative hosting mutations in the SQLite transaction. Scope personal inventory by authenticated user ID, not user-supplied identity. Global inventory read grants are explicit and separate from ownership.
- Metadata ownership does not confer Linux permissions, filesystem access, PHP execution or privileged commands. Enforce per-site runtime isolation before exposing uploads or tenant-controlled code.


### Resource enforcement and runtime rules

See `docs/resource-limits.md` for the complete package quota and statistics contract. Keep zero, unlimited, unsupported, unavailable and real zero consumption distinct. An editable quota is not operational unless actually enforced by the owning backend/service; never display fictional usage or claim a package cap from an unrelated host-level metric. Package propagation must update effective limits safely and be tested under concurrent operations, restart and failure. Per-site PHP pilot limits are not account quotas. Preserve the dedicated root-managed runtime/UID boundary, least privilege and static hosting recovery; tenant code, network access, uploads and public hosting remain gated until isolation and ownership are verified. All UI additions use the shared design system with sticky header, full-width workspace, custom controls and inline feedback.

### Runtime statistics scope

Read only the managed runtime cgroup for inventory domains authorized by the current session. Never accept caller paths, command arguments, or user IDs as statistics selectors. Revalidate ownership/session after sampling. Distinguish unavailable from actual zero and local cap from enforced account cap; grouped sums are not account-level quotas. No tenant PHP code, network access or file writes until the corresponding isolation and quota gates pass.


### Static publication boundary

- The v0.5.5 administrator-only static ZIP pilot is a narrow exception to the no-tenant-writes rule. It is not a general privileged filesystem API. Only the separate, bounded static socket (list/publish/restore plus v0.5.6 read/edit commands) is allowed; validate domains, reject the management namespace, reauthorize administrator mutations, audit and protect snapshots. Accept no caller OS paths, arbitrary commands, hidden files, special files, symlinks, PHP or arbitrary runtime configuration. Bound archive, expanded bytes, depth, entry count and retained versions. Preserve existing content if validation or live verification fails; an interrupted pending directory must be reviewed, never blindly deleted.
- Keep runtime code and private backup data outside served paths; static publication does not grant tenants Linux file ownership, execution rights or account-level quotas. Never enable arbitrary PHP or customer uploads until the shared account quota, filesystem/runtime isolation and recovery acceptance gates pass. Preserve the existing visual system and separate tests from builds.

- v0.5.6 static File Manager: keep administrator-only reauthorization, CSRF, strict relative paths and current content revision for file commands. Stage each mutation under the shared hosting lock, validate full bounded tree, atomically exchange, verify index HTTP/TLS, preserve one prior version; no tenant-writable paths, PHP or hidden files. Never expose an arbitrary privileged filesystem API.

- v0.5.7: keep File Manager as an independent sidebar workspace, not a Domains subsection. Batch operations must commit as one validated tree or leave the original intact. ZIP extraction must never overwrite existing files; use bounded archive export. Continue denying tenant/hidden/PHP filesystem access until ownership, rollback isolation and resource enforcement are independently proven. Keep shared light/dark contrast readable; enabled text targets at least 4.5:1 against its actual background, control boundaries at least 3:1. Preserve existing layout and single focus indication.

- v0.5.8: preserve independent File Manager workspace. Use a full-screen text-only editor with unsaved-change protection, revision validation, keyboard-accessible context menu and explicit folder navigation. The only exception to previous hidden-file bans is the exact regular-file basenames `.htaccess`, `.gitignore`, `.editorconfig`, `.user.ini`, at the final path component only. They are inert metadata under the current static Nginx allowlist; never execute or serve them. Do not permit `.env`, `.htpasswd`, hidden directories, arbitrary PHP, symlinks, or tenant writes. Revisit the allowlist and Apache/PHP configuration policy before enabling dynamic tenant hosting.

### v0.5.9 — Static customer file authorization
- File Manager is a separate workspace for both administrators and assigned hosting users. The customer API must authorize current ownership for every read, upload, edit and archive request; global read roles never imply file access. The root worker must hold the common hosting flock while requesting a fresh API authorization before any operation; ownership transfer must use the same lock.
- Current live files are transferred with the domain. Previous snapshots are administrator-only, and must not be restored across ownership boundaries without operator review. Never expose PHP source, secrets or arbitrary filesystem paths through the static worker.
- Keep build/update separate from tests. `BLUECLOUDE_STRESS=1` enables a bounded 96-attempt concurrent-edit acceptance scenario on a newly created QA domain, never on existing customer sites. Do not claim systemd or browser acceptance until the VM reports success.

## Account home layout requirement
Keep File Manager account-first; never require a domain dropdown. The target physical home is `/home/<account>/`, with `public_html/` for the explicitly designated primary domain and full domain-name folders for subdomains/additional domains. Custom roots are safe relative paths within that home, configured in Domains only. Enforce account ownership server-side; never trust a UI path or delegated global read permission. See ADR 0021. Physical migration is not active in v0.5.10.

Release integrity: commit all release markers and matching browser tests together. Never depend on an operator running a separate source mutation tool before deployment. The updater must verify built API and CLI versions before stopping hosting sockets. Run `python3 tests/test-release-consistency.py` independently to catch marker drift.

### v0.5.11 — Private hidden paths (supersedes earlier dotfile restrictions)
- Accept safe dot-prefixed file and directory components, including `.env`, `.env.local`, `.htaccess`, `.htpasswd` and `.git/config`, only through the existing authenticated static worker. Reject `.` / `..`, malformed paths, PHP suffixes, links and special files. Keep public file extension allowlist, limits, authorization handshake and shared ownership lock unchanged.
- Private paths (any dot-prefixed component) have root-owned 0600 files and 0700 directories in new staged trees; exact old metadata files at 0644 remain compatible with existing snapshots. Never serve or interpret hidden content in Nginx or the PHP pilot; refuse hidden-to-public copy/move. ZIP exports and retained snapshots include private files; administrators must review/rotate secrets before transferring a website. Real tenant OS ownership and dynamic PHP are not active.

## v0.5.27 security invariants

- Read ADR 0023 before modifying tenant routing or native home files. Never recursively chown/chmod tenant-controlled paths as root. Keep the root-owned home boundary and verify account identity.
- Do not use a static publisher on a dynamic route or transfer ownership while its route remains active. Require an explicit, recoverable migration or teardown.
- Distinguish routing probes, application health, and kernel quota enforcement. A passed 204 probe or File Manager quota check is not a production security guarantee.

### Native domain lifecycle development (target v0.6.0; release gate OPEN)

Native domain metadata uses migration 0009 and is independent of the legacy
preview route registry. Only the authenticated account owner or an administrator
may request operations. Reserve ownership and quota in SQLite before contacting
the fixed account worker. The worker must reread the exact pending generation,
validate both old vhost templates, persist the root-owned journal before changes,
and verify the new route-specific HTTP/TLS probe. Failed or pending generations
are not active. Reconcile only an already authorized pending generation after
the 120-second worker grace period; use the same hosting lock, single site
slot and independent root-side owner/generation validation. A failed operation
requires explicit owner/admin retry. Never create new intent during recovery. Legacy reassignment, static
publication and operator layout tools must not bypass native lifecycle guards.
Root changes retain old files; they are not implicit file moves. No populated
cross-account transfer or destructive account deletion is authorized by this
checkpoint. Keep install/update restricted to an explicitly opted-in disposable
VM until every criterion in `docs/release-gates-0.6.md` is met.
