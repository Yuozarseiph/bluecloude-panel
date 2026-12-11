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
root manifests to the database. Existing preview creation/assignment/publish
operations must not bypass native reservations.

## Boundaries

Local `.test`, loopback listeners and self-signed TLS only. No public hosting.
Static hosting uses an extension allowlist; PHP uses the existing hardened
account PHP-FPM routing. Domain suspension gates HTTP/TLS traffic, not every
account process. Removal retains files, certificates and possibly the shared
account PHP service pending lifecycle completion. Root Home permissions remain
unchanged until all privileged helpers are safe with a tenant-writable root.
No automatic ownership transfer, full account termination, or destructive
migration is offered. A failed operation may require operator review before it
can be retried; no new state is falsely marked active.

## Validation and release

See `tests/test-managed-domains.py`, `tests/test-native-domains-live.py`, tagged
storage integration and the release gate document. Fault injection is a local
journal unit test, not a systemd power-loss test. Gate 0.6.0 remains open. Use a
separate development branch and a disposable VM snapshot; no normal release.
