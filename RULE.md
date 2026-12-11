# BlueCloude Panel — Mandatory Agent Rules

These rules apply to every coding agent, automated assistant and contributor working on BlueCloude Panel. They govern implementation, design, security, testing and delivery, not merely code style.

## 1. Read before working

- Read `RULE.md`, `AGENT.md`, `PLAN.md`, relevant ADRs in `docs/adr/`, `docs/production-roadmap.md`, and `docs/resource-limits.md` before implementing a change. Read the actual affected source and tests as well.
- `RULE.md` defines permanent owner requirements. `AGENT.md` supplies detailed engineering constraints. `PLAN.md` records current progress, failures and acceptance evidence. ADRs describe architectural decisions. Historical restrictions in these documents must be interpreted in their release context; do not treat an obsolete pilot restriction as a permanent product requirement or a planned feature as already implemented.
- If instructions conflict, follow the owner's latest explicit decision and the applicable security constraints. Document the conflict and resolve it with the owner before changing an architectural or security boundary. Do not silently relax isolation to meet a deadline.
- Establish the actual branch, commit, working-tree changes, installed version and schema when relevant. GitHub `Yuozarseiph/bluecloude-panel`, branch `main`, is the canonical shared repository. An exported ZIP or previous patch is a snapshot, not automatically the latest source.
- Never rewrite an existing file without inspecting its current contents. Use available verified files first. If source is missing, request only the necessary files, at most ten per message; do not request the same verified file again. Use a fresh export if many interdependent files are missing.
- Preserve unrelated work, structure, names, functionality and the existing design. Do not force-push, hard-reset, discard uncommitted changes, or perform destructive Git operations. Do not push or deploy without the owner's authorization.

## 2. Product and architecture

Build an independent, lightweight, secure, multi-user hosting panel with cPanel/WHM-class capabilities and simpler workflows. cPanel is a functional reference, not a dependency or a visual clone. Avoid unnecessary complexity, nested management panels and placeholder functionality.

| Directory | Responsibility |
| --- | --- |
| `panel-ui/` | React, TypeScript, Vite, Tailwind, Lucide; shared UI components and locale strings |
| `panel-api/` | Unprivileged Go HTTPS API; authentication, authorization, business rules, persistence, orchestration |
| `panel-agent/` | Separate privileged Go agent; narrow system operations, independent service drivers |
| `panel-cli/` | Go administration and diagnostics CLI |
| `contracts/` | Versioned API/OpenAPI and agent protocol contracts |
| `installer/` | Reproducible build, installation, upgrade, service configuration and recovery |
| `tests/` | Independent unit, integration, security and live acceptance tests |
| `docs/` | English architecture, ADRs, operational documentation and evidence |

- Preserve the Go API/agent privilege separation. Do not run the panel API as root or turn it into a shell runner. The browser communicates only with the HTTPS API. Privileged helpers use local restricted sockets and explicit operation allowlists.
- Use SQLite for the current panel persistence design; preserve migration history and storage abstraction. Hosted MariaDB databases are a separate service, not an automatic replacement for the panel's own storage.
- Keep the system management hostname, certificate and service independent of hosted websites. Reserve that hostname and descendants in the API, worker and installer. Keep loopback recovery available.
- Nginx and Apache must have independent drivers; do not advertise a driver until supported. PHP is a hosted workload, not a dependency for the panel UI. Panel access must survive hosted web-server or PHP failure.
- Installers automatically install/configure supported services, validate configuration, provision appropriate TLS and reconcile managed state. Do not require manual configuration for routine user operations. Preserve unrelated operator-managed services.
- Record significant architectural decisions as ADRs. Keep API contracts, implementation, UI, tests and documentation synchronized.

## 3. Account homes, domains and File Manager

### Target physical layout (required, not an assertion of current implementation)

```text
/home/
  <account-a>/
    public_html/           # explicitly designated primary domain
    sub.domain.com/        # default root for a subdomain
    another-domain.com/    # default root for an additional domain
  <account-b>/
    public_html/
    shop.example.com/
```

- The account name in any example is illustrative, never hardcoded. Persist a stable account identity and safely map it to its Linux identity and home; reject collisions with system users, existing unmanaged homes and other accounts. Do not rename or reuse a Linux identity merely because a display name changes.
- A hosting user enters their own home directly. The File Manager displays `/` as that account's virtual root; it is not the server's `/`. Administrators select a managed account and enter its home. Administrator File Manager is not a general root filesystem browser. Unassigned/operator-managed websites remain explicitly separate until migrated.
- Primary domains default to `public_html/`. Additional domains and subdomains default to the full domain-name folder. Primary domain identity must be explicit, not guessed from alphabetical order, first-created site or domain suffix. Aliases require an explicit mapping to a hosted site; do not invent a separate root for an alias.
- Allow a safe custom relative document root inside the owner's home. Configure it under Domains, not File Manager. Reject absolute OS paths, traversal, unsafe links, reserved system paths, cross-account targets and ambiguous/overlapping roots unless an explicitly supported sharing design has been reviewed and tested. Validate and apply the actual web-server mapping. Never pretend that a virtual folder label is a physical home.
- Creating an account must provision its own isolated home once the Linux-home feature is implemented. Creating a domain must automatically provision its root, ownership, web-server configuration and applicable TLS/runtime state. Keep forms simple; ask only for necessary values and put advanced choices behind optional controls.
- File Manager is one independent sidebar workspace. No domain-selection prerequisite for ordinary users, no extra permanent folder-tree or details sidebar, no cluttered toolbar. Use breadcrumbs, parent-folder navigation confined to home, a readable directory table, selection, search and contextual actions. Common actions (New File, New Folder, Upload) should be immediately accessible; context-dependent actions should appear only when useful.
- Target capabilities: multi-file upload/download, drag and drop, create, edit, rename, copy, move, delete, archive/extract, hidden files, search, permissions, trash/restore, size and modified-time information, full-screen text/code editor with unsaved-change protection. Implement each against real backend operations. Keep advanced tools contextual. Do not add a visible action with no functional backend.
- Support ordinary safe filenames, including extensionless names, dotfiles such as `.env`, `.env.local`, `.htaccess`, `.htpasswd`, `.user.ini`, and hidden folders. Do not reintroduce a narrow hidden-name whitelist. Current static-preview public-extension and PHP restrictions remain in force until safe general hosting is implemented. Hidden metadata is inert in the static pilot; `.htaccess` is not executed by Nginx.
- Hidden content must not be directly served over HTTP or HTTPS. Preserve private access modes and verify them in the actual serving environment. In the existing root-managed static pilot new hidden files/directories use 0600/0700. Future tenant ownership must deliberately adapt these modes without exposing secrets or breaking legitimate runtime access. Do not allow implicit hidden-to-public exposure by copy, rename, archive extraction, or document-root changes.
- Bound uploads, archive expansion, entry count, nesting, file size, processing time and retained snapshots. Reject unsafe paths, symlinks, hard links and special files unless a separately reviewed safe feature explicitly supports them. Validate in the API and worker, not just the UI. Prevent races using appropriate filesystem handles, locking and atomic updates. Never extract untrusted archives as unrestricted root operations.
- Keep current revision checks, atomic static edits, rollback and shared ownership locking. Do not let a previous owner access a site or its retained snapshots after transfer. A transfer of live files containing secrets requires explicit review and credential rotation policy.
- Migrate existing site data, TLS, ownership and backups without loss. Physical homes, tenant OS ownership, arbitrary PHP, configurable roots and storage quotas are separate acceptance requirements; a working static file browser does not prove them.

## 4. Security and authorization

- Enforce deny-by-default authorization server-side on every read and mutation, including download, export, search, restore, statistics and privileged jobs. Resolve the authenticated identity from the current session, not a caller-supplied user ID. Recheck relevant ownership and entitlement under the same lock/transaction used by transfers and mutations.
- Separate Administrator, User, custom roles, account ownership and package entitlements. A global inventory-read permission never grants access to another account's files. Hiding UI controls is not security. Do not permit a custom role to elevate itself. Preserve session revocation on role/password/status changes.
- A tenant must never escape its own home, access other tenants, management configuration, SQLite data, sockets, private keys or backups. An administrator-managed website must not execute as root. The privileged helper is not a generic filesystem, shell, SQL or service-control API.
- Preserve Argon2id, secure session cookies, CSRF, trusted origins, expiration, throttling and audit. Add MFA/TOTP and other production hardening before public release. Never log passwords, tokens, private keys, `.env` contents or sensitive request bodies.
- Use least privilege, dedicated Linux identities and appropriate filesystem/runtime isolation. `open_basedir` is supplementary, not a security boundary. Before general tenant PHP, verify process identity, peer isolation, protected paths, network policy, account resource enforcement and recovery. No arbitrary tenant code or public listener merely to make a demonstration work.
- Keep local development services loopback-only unless an explicitly accepted phase changes that policy. Local `.test` certificates are self-signed, not public trust. Never disable TLS verification in automated acceptance to hide certificate problems.
- Pin reviewed dependencies and preserve lockfiles. Do not commit credentials, private configuration, generated secrets or real customer data. Use fixed command argument arrays and validated templates, not shell interpolation of untrusted input.

## 5. Hosting packages and real statistics

`docs/resource-limits.md` is the complete resource and feature inventory. Implement actual limits, not decorative inputs.

- Required resources include CPU, physical memory, NPROC/tasks, entry processes, disk, inodes, bandwidth, database disk, I/O, IOPS, domain categories, databases, email accounts, mailing lists, autoresponders, forwarders, filters, FTP/SFTP, cron and backups. Track feature flags independently of numerical caps and role permissions.
- Enforce effective package limits and account overrides using the owning service, database transactions, cgroups v2 or supported filesystem quotas as appropriate. Shared account caps must cover the aggregate workload, not just individual PHP sites. Propagate package changes safely, report failures and reconcile real state. Do not silently delete content when a cap is reduced.
- Distinguish zero, unlimited, disabled, unavailable and unsupported. Show actual measured usage, unit, scope, timestamp, effective cap and relevant fault counters. Do not use host utilization as tenant usage or fake quota enforcement. A pilot transfer-size cap is not a package storage quota.
- Use bounded and meaningful sampling for rates and history. Validate controller/filesystem support. Verify enforcement, concurrent creation, override propagation, cross-tenant separation and restart behavior on real services.

## 6. UI, accessibility and language

- Preserve the approved BlueCloude design: warm neutral Claude-inspired light/dark themes, blue accent, restrained borders, consistent spacing, sticky header and full-width workspace. Do not replace the global design system for one page. Keep workflows simple and discoverable.
- Use existing shared controls, icons, dialogs, theme variables and locale files. Maintain responsive behavior, keyboard navigation, one visible focus indicator, inline field errors and meaningful loading/empty/error/success states. No browser alert/confirm/prompt or native validation bubbles; no unstyled native dropdowns, checkboxes or progress indicators.
- Enabled normal text should meet at least 4.5:1 contrast against its actual background; meaningful control boundaries/focus indicators at least 3:1. Check both themes, including secondary text, placeholders, table headers, selected rows, errors and disabled states. Keep contrast regression tests.
- Destructive operations require confirmation; domain deletion requires typing its name. Make ordinary navigation and non-destructive actions straightforward. Avoid duplicate controls, unnecessary notices, modal nesting and extra sidebars.
- All product UI, API errors, CLI output, logs, source comments, technical documentation and commit messages are English. Persian is for collaboration with the owner and an optional future locale. Keep locale strings centralized and RTL-ready.
- If the owner requests source updates, deliver actual source changes; do not substitute a mockup, generated image or invented screenshot for implementation.

## 7. Build, deployment and versioning

- Keep build, update and tests as separate explicit commands. Never make live acceptance or unrelated test runs an implicit part of a build. Lightweight release-integrity preflight checks are allowed; they do not substitute for tests.
- Build from a clean, known committed revision as an unprivileged user. Preserve pinned toolchains and lockfiles. Synchronize API/CLI, UI version, installer, workers, release metadata and test expectations. Verify built binary versions before stopping services. Run `python3 tests/test-release-consistency.py` separately where present.
- Never assume the immediately preceding version is installed. Explicitly support verified source-version/schema upgrade paths, including skipped releases when compatible. Check installed marker, active binary and schema/migration checksums. Never fake an installed version, edit an applied migration or bypass a safety gate to make deployment proceed.
- Add new ordered migrations rather than altering applied ones. Preserve existing accounts, domains, packages, files, TLS and sessions where compatible. Back up persistent data before incompatible changes; validate backups. Quiesce relevant workers, validate staged config, activate only coherent releases and recover safely on failure. Never auto-downgrade incompatible data. A failed update must have explicit recovery instructions.
- Deploy supported services idempotently; avoid overwriting unmanaged configuration. Verify actual service identity, permissions and health after deployment. Keep previous compatible release and restore procedures. Preserve the independent panel endpoint even if hosting provisioning fails.

## 8. Testing, evidence and acceptance

- Every change needs appropriate positive, negative, regression and security tests. Test real authorization, real filesystem operations, actual service enforcement and browser behavior where relevant. Include traversal, archive abuse, stale revisions, concurrent changes, peer access, privilege escalation and failed-update recovery when affected.
- Separate unit/mock tests from full integration and real VM acceptance. Use dedicated QA accounts/sites and bounded fixtures, never mutate an owner's active website or secrets for tests. Clean up temporary state safely or explicitly record retained fixtures.
- Record exact commands, exit codes, version/commit and environment. Report unavailable toolchains/dependencies and tests not run. Syntax/transpilation is not a production build; a mock is not proof of systemd, PHP-FPM, Nginx or Chromium behavior. Never fabricate results.
- `UPDATE EXIT CODE: 0` proves an update completed, not full acceptance. `LIVE TEST EXIT CODE: 1`, HTTP 503 or any unexpected failure is a blocker until investigated and retested. Do not mark the release verified just because earlier versions passed or the owner reports a successful unrelated operation.
- Fix active blockers before expanding unrelated scope. Use actual response/error logs and service journals; do not weaken security or adjust a test to accept an unexplained error. Update `PLAN.md` with verified progress, failed/pending tests, limitations and the next acceptance gate. Advance release acceptance only with evidence and owner confirmation.

## 9. Delivery and owner workflow

- Deliver an actual root-relative ZIP containing only changed/new source files unless the owner explicitly requests a full export. Include each changed file independently accessible, with its exact repository-relative path. No nested extra release directory inside the ZIP, no unrelated local settings, credentials, dependency caches or build outputs.
- Verify archive integrity and compare its content against the intended source diff. Include any required deletion/rename instructions; extraction alone cannot delete obsolete files. Never require an extra source-mutation script to synchronize release numbers.
- The owner's Windows repository root is `D:\Projects-ALL\Hosting Panel\`. Keep workstation-specific tools/configuration separate from product runtime. The owner's established workflow is extract into root, review, commit/push using `Panel-Git.bat`, then pull on the VM. Do not change their network, SSH, VPN or Hyper-V settings as a side effect of panel development.
- Provide the English commit suggestion, exact update commands, separate test commands, operational impact, recovery instructions and explicit limitations. Do not claim a file was created or a command executed unless verified. If a docs-only change needs no deployment, say so.
- Prefer substantial coherent milestones over repeated cosmetic previews. Follow the owner's priorities: real account homes and domain roots, usable file management, safe dynamic PHP, database management and real website acceptance, with isolation and quota prerequisites. Continue toward the full staged hosting roadmap without declaring production readiness prematurely.

## 10. Definition of done

A change is ready for delivery only when the actual source is inspected, implementation and security boundaries are consistent, relevant tests are run or explicitly marked pending, release artifacts are internally consistent, and documentation describes what is truly implemented. A release is accepted only after the required real environment gates pass. Production readiness requires all applicable security, tenancy, service, backup/restore and recovery gates, not just a successful build or an attractive UI.
