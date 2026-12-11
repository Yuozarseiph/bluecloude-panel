# ADR 0021: Account-first file navigation and physical home layout

Status: account-first navigation implemented; physical account homes pending.

The File Manager opens an account-level list of managed website folders, not a domain selector. Administrators may select a hosting account or the unassigned website pool. All other roles use the personal hosting and file endpoints. The existing server-side ownership checks and transfer lock remain authoritative; UI filtering is defense in depth. The secondary folder tree and free-form path input are removed. Bulk publication is grouped under Website tools. The Domains page shows the current real document root, without a nonfunctional edit control.

## Required target layout (not active in this release)

```text
/home/<account>/
  public_html/           # explicitly designated primary domain
  sub.domain.com/        # default root for a subdomain
  other-domain.com/      # default root for an additional domain
```

Account names are examples, not hardcoded values. Each domain belongs to one hosting account. The primary domain defaults to public_html; subdomains and additional domains default to their full domain names. Users may choose a safe relative document root in Domains, within their own home, subject to ownership and collision checks. Administrator access must remain account-scoped by default; neither account labels nor URL parameters may confer authorization. Management files and reserved panel domains are outside all tenant homes.

Physical migration requires a persistent primary-domain and document-root registry keyed by stable account ID, verified unique Linux identities, restrictive ownership, no symlink or traversal escapes, and reauthorization under the common hosting mutation lock. Update Nginx HTTP/TLS roots, PHP-FPM access, the publication worker, snapshots and ownership transfers together. Migrate existing site content without overwriting collisions; use a recoverable transaction/journal and verified rollback. Never expose a previous tenant's private snapshots after reassignment. Add live cross-account, traversal, symlink, ownership transfer, restart and restore tests before enabling editable roots or customer domain creation. Enforce hosting quotas on the server.

For this release, actual files still live in the existing managed per-domain directories. No filesystem migration, primary-domain designation, custom root mutation, unrestricted home access, or dynamic PHP upload has been enabled. Do not represent a website folder label as a physical /home path.

## Implementation handoff from v0.5.13

The administrator-only account layout planner provides an explicit primary domain and proposed relative roots from a single owned-domain snapshot. Its accepted VM baseline is in PLAN.md. The durable registry must distinguish a proposed layout from an applied one. Only the applied layout may affect site inventory, file access or serving paths. A missing applied layout continues to resolve to the existing per-domain preview directory.

The physical migration requires a journal under the common hosting mutation lock, a check of the source and destination against their recorded identity, and a rollback drill on a disposable account. Keep previous private snapshots inaccessible to a new owner. Update the implementation status and real VM evidence in PLAN.md as each acceptance gate is reached.

### Physical-home decision points

Use a root-controlled active mapping separate from the desired SQLite layout. Expose only its managed homes to service namespaces through explicit mounts. An account must be able to traverse its own home, while private snapshot directories stay under root-only storage. Evaluate bind mounts at the account-directory boundary so a document-root rename or atomic exchange remains visible to the serving processes. Avoid a bind mount on the document root itself, which pins an inode during file replacement.

Rollback must preserve edits that arrived after a cutover. Under the shared hosting lock, compare the live revision against the journal, preserve changed content and restore the old route only after verifying the rollback source. Keep per-site PHP process isolation and operator-managed sites outside this mapping. Finish and test synchronized cutover before enabling active-root changes in the UI.

### Operator checkpoints

Use `sudo python3 -I installer/provision-hosting-home.py ACCOUNT_ID` for an enabled hosting account. After confirming the layout through the administrator API, `sudo python3 -I installer/stage-hosting-layout.py ACCOUNT_ID` creates a root-only staged copy and returns the journal directory. An existing journal requires inspection before staging again. The stage does not represent an active hosting configuration. Run the independent disposable home and staging check with `sudo python3 -I -B tests/test-hosting-homes-live.py` on the Ubuntu development VM.

### Installed single-domain cutover

For a confirmed direct-child document root and a valid single-domain staging journal, run `sudo python3 -I installer/switch-hosting-root.py activate ACCOUNT_ID` from the reviewed checkout. Use `sudo python3 -I installer/switch-hosting-root.py rollback ACCOUNT_ID` to return the same site to the legacy route while copying the latest active content back. The previous legacy tree remains in private storage. A failed web or PHP check attempts to restore the previous route, and an interrupted journal that cannot be verified requires operator review before retrying.

The active mapping publishes the physical home path through the API. Nginx and File Manager reach it through a bind mount of the entire account directory. Ownership transfers are blocked while an active home root exists. The fixed PHP-FPM service remains isolated from hosted files. This operator procedure covers one primary domain with a direct-child root.

### Selecting a domain from a staged account

The command accepts an optional final domain argument for either activation or rollback. The default continues to select the journal's primary domain. Each selected site uses its own journal and a verified relative document root, including nested roots. A desired-layout change requires a matching stage before another activation. Existing active sites can be rolled back using their own verified journal while their ownership remains valid.

### Batch operations and interrupted recovery

Run `sudo python3 -I installer/batch-hosting-roots.py activate ACCOUNT_ID [DOMAIN ...]` against a confirmed prepared account. Omit domains to select the entire staged layout. The corresponding `rollback` command returns selected domains to the legacy route and carries forward their current content.

The root-batch journal is private under the preview document directory. A pending guard blocks hosting and File Manager mutations until the recovery timer restores and verifies the previous route set. A recorded directory identity distinguishes exchanged rollback trees from untouched trees, including during a recovery retry. Use `journalctl -u bluecloude-root-recovery.service` when an interrupted operation fails to recover. Preserve the journal and guard for inspection if verification fails.

Live acceptance uses `sudo python3 -I -B tests/test-hosting-batch-live.py` with a disposable account and two sites. The test terminates only its own batch child processes. It verifies timer recovery for half an activation and half a rollback, then returns both sites to the legacy path.
