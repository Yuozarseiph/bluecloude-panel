# Hosting packages, resource limits and Statistics requirements

This contract records the complete owner-requested inventory, including cPanel/CloudLinux-style resource statistics. It is not a claim that the features are implemented. Current scope (schema v8): assigned website/database counts, account CPU/RAM/task cgroup limits, and native File Manager disk/inode checks are implemented. The table below retains the original requirement inventory; the status entries are updated where implementation is established. Kernel disk/inode enforcement for PHP writes remains unimplemented.

| Resource / feature | Units and semantics | Enforcement / source of usage | Status |
| --- | --- | --- | --- |
| Websites | Count | Transactional inventory/assignment cap | Enforced for assigned sites |
| Physical memory | Bytes (display MiB/GiB) | Account cgroup memory.max/current and memory.events; aggregate actual services | Account slice configured; verify actual runtime membership |
| CPU | Percent of one core, multicore allowed | Account cgroup cpu.max and sampled cpu.stat deltas; no host percentage substitution | Account slice configured; verify actual runtime membership |
| Number of processes (NPROC) | Count, clearly distinguish processes from kernel tasks/threads | Account cgroup pids.max/current; document task accounting and fault events | Account slice task cap; not an independent process count |
| Entry processes (EP) | Simultaneous admitted dynamic requests | Per-account admission/concurrency control at request gateway; PHP workers are not equivalent to EP | Planned |
| Disk usage / storage | Bytes | Supported filesystem project/user quota with hard cap and usage; distinguish allocated and logical bytes | File Manager checks only; kernel cap pending |
| Inodes | Count | Filesystem inode quota and real inode usage | File Manager checks only; kernel cap pending |
| Database disk usage | Bytes, separately report per database | Isolated DB storage/engine accounting and enforceable quota policy; define if included in total disk | Planned |
| Bandwidth | Bytes per billing period | Verified per-account traffic accounting and explicit traffic cap/suspension policy; persist reset period | Planned |
| IOPS | Operations per second, read/write semantics explicit | Account cgroup io.max per backing block device and sampled io.stat; verify controller support | Planned |
| I/O usage | Bytes per second | Account cgroup io.max read/write rate and sampled io.stat; no fabricated instantaneous values | Planned |
| Addon domains | Count distinct from primary domains | Transactional domain inventory cap | Planned |
| Subdomains | Count | Domain inventory cap | Planned |
| Alias domains | Count | Domain inventory cap | Planned |
| Mailing lists | Count | Mailing-list service inventory cap | Planned |
| Email accounts | Count | Mailbox creation cap, plus separate mailbox/storage limits | Planned |
| Autoresponders | Count | Mail service object cap | Planned |
| Forwarders | Count | Mail service object cap | Planned |
| Email filters | Count | Mail service object cap | Planned |
| FTP/SFTP accounts | Count | Restricted access account cap | Planned |
| Databases | Count | DB service transactional inventory cap | Planned |
| Cron jobs | Count | Owned schedule inventory cap | Planned |
| Backups | Count/bytes and retention | Owned backup inventory, storage and retention enforcement | Planned |

## Configuration and representation

- Package definitions, explicit per-account overrides, auditable revisions and linked-account propagation. Apply changes atomically where possible; reconcile external service state and expose actual effective limits/failures. Never lower a cap in a way that silently destroys existing content.
- Specify a finite integer limit in canonical units, an explicit unlimited state, or an explicitly disabled feature. Zero is zero allowed (for count quotas), not unlimited. For resource controllers that cannot represent zero, define the disabling behavior rather than inventing a numeric value. Unsupported capabilities remain unavailable; do not use zero to hide missing metrics. No default unlimited resource entitlement for a newly provisioned tenant.
- Statistics must show real usage, effective limit, percentage where meaningful, unit, scope, timestamp and unavailable/unsupported states. `0 / 0` has no percentage; `9.44 GB / ∞` is usage with unlimited cap, not 0%. Define CPU percentage relative to one core, and use IEC/SI units consistently. Rate metrics require a sampling window; historical charts and faults require bounded persistent counters. Show quota breach and threshold alerts at configurable 80%/90% defaults; do not claim historical usage without samples.
- Feature lists are independent of quotas and administrative role permissions. The backend must enforce both ownership and enabled feature/entitlement on every operation. Planned flags include File Manager, PHP selector/INI, database management/phpMyAdmin, email/webmail, DNS, SSL, subdomains, FTP/SFTP, SSH, cron, backup/restore, Git, Node.js, Python, WordPress and resource statistics. A visible UI toggle alone is not enforcement.
- Tests must show positive use, cap denial/actual resource enforcement, concurrent creation safety, propagation and rollback, scope isolation, actual consumption, restart/recovery and correct unsupported/unlimited rendering. Test against the real service/OS rather than just a mocked response.

## Implementation order

1. Establish real per-site runtime boundaries, then aggregate related workloads in account-level cgroups and map persisted account identities to site and filesystem ownership. Keep the system panel namespace separate.
2. Enforce CPU, memory, tasks, storage, inode and I/O caps with Linux and filesystem support checks; meter request concurrency and bandwidth independently. Add real per-account statistics and historical/fault counters.
3. Add domain lifecycle and domain-category counts; enforce service-specific quotas and feature lists as file, DB, DNS, mail and backup services are implemented.
4. Verify package updates, overrides, safe suspension, quotas, cross-tenant separation and recovery before customer-controlled code/public hosting. Full feature parity remains a staged backlog, not a production-readiness claim.

## v0.5.4 statistics milestone

Read-only cgroup CPU sampling, memory, tasks, per-site caps, optional accounted block I/O throughput/IOPS and CPU throttled periods/OOM kills/task-limit hits are exposed to the administrator or current site owner. Counters are cumulative over the cgroup lifetime and may reset on restart. A group sum is not a shared account cap. No cap, I/O, disk or bandwidth entitlement is added to packages in this release. The other resource categories remain planned; no synthetic counters are displayed.


## v0.5.5 static publication milestone

The static file manifest reports actual file sizes and total bytes for the selected site. The 8 MiB compressed/32 MiB expanded/256-entry import limits and one-version rollback retention are safety bounds for this operator-only upload operation, not a package storage entitlement, inode quota, or account-level resource limit. All required account-level CPU/RAM/process/EP, I/O/IOPS, disk/inode, bandwidth and service counts remain on the roadmap.

The v0.5.6 individual file transfer bound is 1 MiB and the browser text editor bound is 256 KiB. These are operation safety limits, not plan-level storage quota. Actual file manifest bytes and SHA-256 revision do not measure inode quota, account disk usage or account-level CPU/RAM/process enforcement.
