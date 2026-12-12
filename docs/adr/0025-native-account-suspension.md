# ADR 0025 — Durable native-only account suspension

Status: development candidate; acceptance pending.

## Decision

Add a separate lifecycle record with revision and phases active, suspending, suspended, resuming. In the same SQLite transaction, snapshot the active native domains, disable login, revoke sessions and queue the existing generation-checked domain worker. Individual domain and generic user mutations must not bypass the account phase. Do not mark the transition complete until every selected route has verified success. Failed operations remain visible and retryable; pending operations survive API restart. Resume queues only the snapshot domains, and enables login only once all finish. Keep unrelated independently suspended domains unchanged. Home File Manager checks account phase both in API and privileged worker, and holds a shared hosting lock against lifecycle changes.

## Boundaries

Only enabled regular-user accounts with native managed routes, no legacy routes and no managed databases are eligible. No automatic changes to DB credentials, arbitrary processes or unsupported resource types. Traffic changes converge per route, not in a single Nginx reload; the transitional states make this explicit. File operations may report busy while hosting mutations hold the lock. No account data, certificates or credentials are removed. A failed route may still serve its previous traffic state until retry succeeds; login remains blocked. Generic password reset is still permitted for administrators and does not reopen login.

## Migration and acceptance

Migration 10 appends tables/triggers without editing historical migrations. The same-version refresher verifies the previous ledger before activation and the target ledger after activation. Incompatible automatic rollback is prohibited; preserve a full VM checkpoint. Tests: `tests/test-account-lifecycle.py`, Go storage integration via `tests/test-sessions.sh`, `tests/test-native-domains-live.py --test-recovery --test-account-lifecycle`, and normal VM acceptance. Full account lifecycle across databases/legacy, termination/transfer and further release gates remain open.
