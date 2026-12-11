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
