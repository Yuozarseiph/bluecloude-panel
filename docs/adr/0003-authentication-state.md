# ADR 0003 — Authentication and persistent panel state

- Status: Proposed (Phase 1.1 design; no runtime implementation yet)
- Target: v0.3.x after Foundation acceptance
- Related: `AGENT.md`, `PLAN.md`, ADR 0001 and ADR 0002

## Context

The existing Go API embeds the React interface and listens only on loopback HTTPS. It has a host check, Fetch Metadata check, read-only method gate, bounded agent ping and no persistent state or identity. The separate root agent accepts only its validated ping operation over the systemd Unix socket. Phase 1.1 adds identity without enlarging that privileged interface. The API's systemd unit currently has `ProtectSystem=strict`, `ProtectHome=yes`, no Linux capabilities and `UMask=0077`; these restrictions must remain in force.

## Proposed design

### Storage and migrations

- Keep persistent panel data outside `/opt/hosting-panel/releases/` in `/var/lib/hosting-panel/`. Use `StateDirectory=hosting-panel` and `StateDirectoryMode=0700` in the API unit, and restrict SQLite files (including WAL/SHM and backups) to the API service account. Do not grant the service write access to TLS private keys, release files or agent contracts.
- Access SQLite through Go `database/sql` with an isolated storage package inside `panel-api/internal/`. Select a maintained, pinned SQLite driver after verifying Go-version compatibility, licenses and vulnerabilities. Prefer a pure-Go driver to preserve the existing `CGO_ENABLED=0` build; if not feasible, record a separate decision and verify packaging implications before changing the build.
- Embed ordered SQL migrations in the Go API; use a migration ledger, foreign keys, explicit transactions and a bounded busy timeout. Choose and test connection-pool behavior for SQLite's single-writer model. Refuse unknown/newer schemas; preserve data across process restart and release switches.
- Initial logical tables: `schema_migrations`, `users`, `sessions`, `audit_events`; add bounded login-throttling state if needed for persistence. User IDs are stable; normalize and uniquely constrain login names. Store password hashes, not plaintext. Sessions reference a user and have creation, idle and absolute expiry timestamps and revocation state. Never persist raw bearer tokens. Role, enabled status and revocation are checked server-side; user CRUD belongs to Phase 1.2.

### Identity and request boundaries

- Create the first admin through an explicit local administrative CLI operation run under the API service identity with an authorized operator (no password in arguments, environment, logs or source). Read a password without terminal echo, confirm it, reject default credentials, and use an atomic transaction to prevent duplicate/concurrent bootstrap. No unauthenticated web bootstrap endpoint. Define explicit local recovery separately.
- Use Argon2id with cryptographically random per-password salts, versioned parameters and bounded verification costs. Select reviewed parameters and concurrency limits on the actual 2-vCPU/4-GB test VM. Limit request size and password length before hashing; do not silently truncate. Avoid account enumeration and unbounded work on invalid logins; throttle attempts globally and by normalized account identifier with bounded storage. Do not trust client-supplied forwarding headers or treat the SSH tunnel's loopback address as a unique user identity.
- Generate opaque high-entropy session tokens using `crypto/rand`; store only token digests. Issue a new token after successful login, expire and revoke sessions server-side, and clear the cookie on logout. Use a host-only `__Host-` prefixed cookie with `Path=/`, `Secure`, `HttpOnly`, and `SameSite=Lax`; no Domain attribute. No session tokens in localStorage or URLs. Establish documented idle/absolute timeout policies and verify expiry and revocation across restart.
- Use a synchronizer CSRF token bound to the session for authenticated mutations. Require exact allowed origin and JSON media type for browser login and mutation endpoints, and fail closed on missing/invalid origin as appropriate for the browser contract. Keep existing Host, CSP, frame, and Fetch Metadata protections; never extend the top-level UI navigation exception to API calls. Do not add permissive CORS. Keep a narrow explicit allowlist of public API routes and deny other requests by default.
- Initial proposed routes under `/api/v1`: `GET /health` (minimal public liveness); `POST /auth/login` (same-origin only, throttled); `GET /auth/session` (authenticated, identity and CSRF token); `POST /auth/logout` (authenticated and CSRF-protected); `GET /agent/ping` (authenticated, role policy defined explicitly). Update OpenAPI, CLI and frontend together. No sensitive details in public liveness responses. Existing Phase 0 CLI and smoke tests must be revised for the new authenticated contract, not weakened.
- Record login success/failure, logout, bootstrap, session revocation and security-relevant changes with timestamps and safe identifiers. Never log passwords, tokens, CSRF values or TLS keys. Bound retention and define audit access. No public registration, mail delivery, TOTP, user management or generic agent execution in this increment.

### UI and operations

- Reuse the current React/Tailwind theme tokens, local Inter font, blue accents, English locale and responsive layout. Add login, loading, error and session-expired states; show the current dashboard only after the session check succeeds. Keep the existing feature navigation and search. Treat client-side guards only as UI convenience; API authorization is mandatory.
- Build as an unprivileged user, pin dependencies and keep tests separate. Keep the agent protocol and root agent unchanged except for explicitly necessary release metadata compatibility.
- General cross-version deployment must be implemented and tested before activating the authenticated release. Stage a distinct immutable release, preserve config/TLS, coordinate API shutdown and consistent SQLite backups, apply migrations transactionally, switch the current symlink atomically, and verify health. A database rollback requires explicit compatible-schema handling or restore from a verified backup, not only a symlink switch. Never silently fall back to the unauthenticated v0.2.0 API after accepting user data; gate such development-only recovery and keep the listener on loopback.

## Implementation order

1. Review the Go toolchain and dependency versions; add the storage layer, schema migrations and persistent state directory with independent migration tests.
2. Add password verification, admin bootstrap, login throttling, session storage and audit events.
3. Wire HTTP authorization, CSRF and endpoint contracts. Add frontend authentication flow and CLI changes while preserving existing layout.
4. Implement migration-aware update/rollback, then test on the checkpointed VM and a clean installation.

## Required acceptance tests

- Empty/new database, migration repeat, failed migration rollback, newer schema refusal, concurrent bootstrap, restart persistence and restrictive database/backup permissions.
- Wrong password/unknown user responses, bounded concurrent hashes, throttling and correct password acceptance. No password or raw token in files/logs.
- Unauthenticated agent ping denied; protected APIs deny expired/revoked/disabled sessions; login rotates tokens; logout revokes the old token; idle/absolute expiry and restart behavior.
- Same-origin login/logout succeed; cross-site requests, invalid origin, missing/invalid CSRF, non-JSON mutations and iframe requests fail; external top-level navigation to the UI remains possible.
- Cookie attributes verified in live HTTPS browser; login/logout and theme/search verified in Playwright. CLI status and administration work with the intended authorization boundaries.
- Clean install and upgrade from accepted Foundation; restart, failed deployment recovery and data-preserving rollback tested. CI and independent Go race/vet, frontend and integration tests pass.

## Unresolved before implementation

Exact dependency versions, Argon2id cost parameters, timeouts, audit retention, administrative recovery and authenticated CLI protocol are not finalized. Do not advertise authentication or public readiness until implemented and verified. Keep `127.0.0.1:8443` binding and SSH access; public release still requires TOTP, TLS trust and further hardening.
