# ADR 0013 — Hosting accounts and explicit domain ownership

Status: implemented in v0.5.2 development preview; VM acceptance pending.

## Decision

Additive schema v3 stores named reusable hosting packages, a per-user effective site assignment limit and a unique domain-to-account mapping. Package assignment and quota propagation are transactional, and lowering a package limit beneath any linked account usage or deleting an in-use package is rejected. Manual quotas detach the named package. Personal inventory includes the account's own package name, not the administrative package catalog. The old schema and migration checksums remain unchanged. Existing Nginx static inventory is authoritative for configured sites. Unassigned sites remain administrator-managed; system management namespace stays reserved. Administrators may assign existing domains or remove the ownership row. Users see only their own assigned existing sites. Existing custom-role global read grants remain separate. A maximum of 100 hosting accounts and 100 assigned domains matches the bounded static preview. Setting a quota to zero removes only an unused hosting account, not the user. Missing inventory entries retain quota and ownership until explicitly cleared by an administrator. The metadata mutation is transactional with an audit event; the privileged worker remains unchanged.

## Security and operations

The API verifies administrator access and CSRF, validates domains, checks the reserved namespace and actual configuration inventory, then reauthorizes inside the SQLite transaction. Quota checks and writes share that transaction. Only active accounts may receive assignments. Disabling users revokes sessions as before; it does not stop public/static content. There is no tenant file or shell access, PHP execution, self-service site creation, DNS management or OS-level ownership change. Ownership and current configuration inventory are separate systems, so missing configuration is shown as stale metadata, not silently deleted. Account/ownership operations record actor and target IDs using the existing audit model; domain-specific audit details are a later extension.

A cold database snapshot precedes v3 activation. If activation fails and schema v2 remains, restore old release. If v3 may have committed, preserve the database and new release, stop API and require reviewed recovery; never overwrite possible new writes or automatically downgrade. Keep loopback-only hosting until production security and recovery gates pass.
