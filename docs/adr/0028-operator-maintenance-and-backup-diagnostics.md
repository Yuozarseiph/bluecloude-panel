# ADR 0028 — Operator maintenance and backup diagnostics

Status: implemented development increment, live acceptance pending. Baseline: owner-deployed 79c9275; no version/schema change.

## Context

WSL installation and account provisioning were accepted at the preceding checkpoint. Browser E2E failed at launch due to a missing system library. Backup creation returned HTTP 503; the confined child previously discarded the actual exception. The precise root cause of that failure is not established.

## Decisions

- Retain the Go operator CLI and menu 1–13. Extend it with fixed Linux unit actions, narrowly scoped service repair, existing administrator recovery, backup operations, account inventory, private report, targeted logs and test readiness. Preserve regular-user source operations and use explicit sudo only for privileged actions. Never manipulate Windows services or settings.
- Administrator recovery requires an existing enabled admin, current exact schema ledger and private existing SQLite database. Reuse normal password policy/hidden input, Argon2id hashing, transactional session revocation and audit. No bootstrap, role escalation or migration through recovery.
- Reuse the installed backup worker, account and hosting locks and archive validation. Confirm mutations and identify the specific backup for restore/delete. Keep the prior archive and recovery-point retention protections. Chroot, tenant UID/GID and descriptor-relative traversal remain mandatory; warm runtime before confinement, close unrelated inherited descriptors and log only fixed diagnostic phases, error category and errno/signal. Do not expose paths or secrets via API errors.
- Browser tests launch the pinned Chromium before authenticated QA creates data. A recognized missing-library failure permits an explicitly approved Playwright install-deps action and a second launch check. Refusal or continued failure stops QA. Tests remain independent of installer and build.
- Keep destructive uninstall and automatic schema downgrade outside the menu; provide read-only inventory and recovery guidance instead. Standard test launcher is not a production release gate.

## Acceptance

Local tests exercise real confined filesystem work with mocked database calls, mocked browser/dependency actions, private SQLite inventory, CLI validation and existing deployment regression. Pinned tagged Go tests and WSL live backup/browser/systemd behavior remain to be verified. The exact original backup failure was not reproduced; new diagnostics support further investigation if necessary. No general tenant CRUD, full backup transaction, public hosting approval or production release is implied.
