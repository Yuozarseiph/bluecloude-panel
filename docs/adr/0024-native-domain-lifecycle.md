# ADR 0024 — Native domain lifecycle (development; release gate open)

## Decision

Native account routes are distinct from legacy root-operator preview routes.
The database reserves a domain and consumes a site slot before the root helper
changes the route. An account can choose one primary domain (`public_html` by
 default) and separate non-overlapping relative roots for other domains (default:
full hostname). A path switch retains existing files. Domain deletion removes
routing and ownership only after verification, never deletes user content.

The API checks session, role, owner, CSRF, reserved management namespace, quotas,
root syntax and the generation. The dedicated account socket carries only a
fixed operation, domain and generation. Its privileged worker validates the
recorded intent and the prior exact route pair. Before replacing either vhost,
it writes a root-owned journal; partial pairs matching the recorded old/new
versions are recoverable on explicit retry. Unknown configurations are not
adopted. The probe returns a route fingerprint to verify the applied configuration
on HTTP and TLS without executing tenant code. It does not certify application
health. Pending/failed operations are surfaced, and update preflight compares
root manifests to the database. The API now checks interrupted pending intents
every 30 seconds; it claims one generation only after a 120-second grace
period (longer than the 110-second worker service runtime). A durable claim
refreshes the timestamp before dispatch and shares the normal site slot and
hosting lock. The worker validates the requested account as well as generation
both before provisioning and under its lock. On shutdown a canceled recovery
remains pending; ordinary unconfirmed attempts become failed and require
explicit retry. Fresh pending generations reject manual retry with HTTP 409.
System audit events record the claim and completion outcome; UI pending rows
refresh every 15 seconds. No new schema migration is required. Existing preview creation/assignment/publish
operations must not bypass native reservations.

When a previously PHP route becomes suspended, static or deleted, the worker
checks the root journals (both sides of other pending operations) and both
managed Nginx include directories under the existing hosting lock. Any other
route referencing the same account runtime prevents retirement, including
legacy routes. After HTTP/TLS route verification, the worker stops and disables
only the unused account PHP-FPM instance and reads back its systemd active and
unit-file state. Configuration, home, databases, certificates, mounts and
resource settings are retained. Cleanup failure keeps the journal pending and
the replacement route in place; retry re-verifies it before repeating cleanup.
A staged retirement retry does not restore the old route on reload failure.
The normal PHP activation path enables/starts the instance again. No schema,
wire contract or UI change is required.

## Atomic primary designation replacement

The owner or administrator may promote an existing active, unsuspended native
route with `promote_primary`. Both the target and expected previous primary
route generations are checked inside the same authorized SQLite transaction,
under the common hosting mutation lock. Demotion and promotion commit together;
there is no intermediate committed primary-less state. Accounts with legacy
routes or unresolved domain operations are rejected. The unique partial index
continues to enforce at most one primary. The ordinary configure action may
not change the designation. The initial creation and explicit removal policies
are unchanged; a primary-less native account may explicitly promote a route.

This action preserves existing roots, content, TLS, PHP mode, suspension state
and serving generation. Primary metadata is not part of the root worker's
serving journal; changing a serving generation without a corresponding worker
operation would break the journal sequence. The expected previous designation
is compared explicitly, not via a new serving generation. Root moves/renames,
legacy migration and full account suspension remain separate operations.

## Boundaries

Local `.test`, loopback listeners and self-signed TLS only. No public hosting.
Static hosting uses an extension allowlist; PHP uses the existing hardened
account PHP-FPM routing. Domain suspension gates HTTP/TLS traffic, not every
account process. Removal retains files and certificates; shared PHP stays
active while other routes may need it. Retirement is event-driven for native
PHP transitions, not a general service garbage collector or full account
suspension. Existing orphaned instances without a native transition and
operator-managed routes outside the supported include directories are outside
this increment. Root Home permissions remain
unchanged until all privileged helpers are safe with a tenant-writable root.
No automatic ownership transfer, full account termination, or destructive
migration is offered. A failed operation may require operator review before it
can be retried; no new state is falsely marked active.

## Validation and release

See `tests/test-managed-domains.py`, `tests/test-native-domains-live.py`, tagged
storage integration and the release gate document. Fault injection is a local
journal unit test, not a systemd power-loss test. Gate 0.6.0 remains open. Use a
direct development commits to `main` until v1.0 and a disposable VM snapshot;
no normal release.
