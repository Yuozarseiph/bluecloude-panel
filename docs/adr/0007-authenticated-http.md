# ADR 0007 — Authenticated HTTP boundary (staged)

Status: Implemented in an isolated handler; not yet connected to the installed API process. The existing public Foundation contract is unchanged until the runtime/UI delivery.

## Candidate endpoints

| Method | Path | Authorization |
| --- | --- | --- |
| GET / HEAD | `/api/v1/health` | Public liveness only |
| POST | `/api/v1/auth/login` | Exact HTTPS origin, JSON, login throttling |
| GET | `/api/v1/auth/session` | Valid session |
| POST | `/api/v1/auth/logout` | Valid session, exact HTTPS origin, JSON, session CSRF |
| GET / HEAD | `/api/v1/agent/ping` | Valid admin session, existing agent bounds |

Unknown API paths require authentication before returning 404. Reject non-TLS API requests, unapproved Host, cross-site/same-site Fetch Metadata and iframe requests. Preserve Foundation UI-shell navigation rules. Login input is `{"login":"...","password":"..."}`. Logout body is `{}` with `X-CSRF-Token` set to the session response's `csrf_token`. Limit JSON request bodies to 4096 bytes; reject unknown fields and trailing values. Return generic status codes and no-store JSON. Session responses explicitly select `user_id`, `login`, `role`, `csrf_token`, `idle_expires_at` and `absolute_expires_at` (Unix seconds). No credential struct or raw token is serialized.

Issue a `__Host-bluecloude_session` cookie with Secure, HttpOnly, SameSite=Lax, Path=/, no Domain, and 12-hour Max-Age; SQLite enforces idle and absolute expiry. After successful login with an existing validly formatted cookie, revoke the old token before returning the new cookie. Issuance and previous-token revocation are separate transactions; if revocation fails, withhold the new cookie and attempt revocation of the new token. This is not a claim of atomic rotation or guaranteed cleanup after failure. Logout revokes server-side before removing the cookie. Agent ping is admin-only until user-role capabilities are defined. No CORS or public bootstrap.

## Verification and release gates

The existing Phase 0 executable, UI, Go module and installer remain unchanged. Unit tests cover cookie attributes, session rotation/revocation, missing/invalid origin and CSRF, method/media/body limits, anonymous API denial and admin-only ping. The tagged real SQLite and Argon2id HTTP integration test also checks restart persistence and logout. Run the combined `tests/test-sessions.sh` on the VM. Local Go race/vet with a fake identity service passed; real dependency integration, updated production OpenAPI, browser login, CLI/runtime wiring, dependency lock/security review and safe release upgrade remain open. No public exposure is authorized.
