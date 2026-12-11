# ADR 0020: Owner-scoped static file operations

Status: Implemented; installed acceptance pending.

The existing worker operates on root-owned, bounded static trees. Expose a separate account namespace for list, read, publish and edit. Reauthorize the session and domain ownership in SQLite before accepting uploads and again after the worker obtains the shared filesystem lock. The worker emits `ready` and accepts exactly `commit\n`; EOF, denial, or timeout prevents the operation. Domain assignment obtains the same verified root-owned lock using nonblocking flock. A read or write already authorized while the lock is held is allowed to finish; later operations after transfer or revocation must reauthorize. A disconnected browser does not cancel an already authorized filesystem operation.

Domain assignment grants access to current content. Previous snapshots remain administrator-only and their availability is not disclosed to customers. This release does not track snapshot owner provenance; an administrator must review historical content before restoring it after transfer. PHP pilot runtime paths, secrets and non-allowlisted content remain excluded.

This is panel-mediated static access, not OS-level tenant file ownership or per-account resource isolation. The single bounded worker deliberately rejects contention; throughput tests must distinguish expected 409/429 responses from corruption or server errors. The optional stress mode exercises 96 attempts across six rounds on a newly created QA domain, not live customer content.
