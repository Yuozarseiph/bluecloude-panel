# ADR 0030: Confined home storage accounting and QA isolation

Status: development; WSL acceptance pending. No schema or release bump.

Use the existing authenticated home-files worker and existing account-home chroot for read-only, on-demand storage measurements. Check authorization and the account configuration before and after the operation. Count allocated and logical bytes and unique inodes by pinned directory descriptors, never following symlinks. Limit the scan and fail closed on unsafe/incomplete traversal. The measurement does not create missing directories. File Manager quota prechecks use the same accounting; copy estimates count distinct destination entries. PHP and other processes can still write outside File Manager prechecks. Do not equate mount options with enforced account quotas. Database and backup storage are outside the measurement.

Use random, prechecked IDs for disposable root QA instead of cleaning up existing fixed IDs. Recognize suspended and empty native routes using verified journal fingerprints, not legacy index assumptions. Collect scoped diagnostic evidence for failed backup/PHP tests without treating diagnostics as a fix. Retain the live production gate and authentication rate limiter. No mutation of Windows database settings or automatic filesystem quota activation.
