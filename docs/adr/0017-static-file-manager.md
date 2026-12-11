# ADR 0017: Bounded administrator-only static file management

Status: implemented for local preview; installed acceptance pending.

Extend the existing narrow static-publish socket rather than introduce arbitrary file paths or shell commands. Existing content is trusted only if every filesystem object passes root ownership, type, link, mode and bounded-tree checks. Every file command supplies the current manifest SHA-256 revision, covering paths and bytes. A stale revision is rejected. Reads return only one allowlisted file (at most 1 MiB), encoded as base64; no inline browser rendering of uploaded content on the management origin. The existing same-origin/CSRF/admin checks and post-upload authorization remain mandatory.

Each edit copies the bounded static tree into a private staging directory, applies a fixed operation (`mkdir`, `create`, `replace`, `move`, `copy`, `delete`), validates the complete tree, exchanges roots atomically and verifies HTTP and certificate-verified HTTPS index bytes. Keep one previous tree, not per-file history. Root index.html remains required. Failed verification exchanges the old tree back; interrupted pending paths require operator review. No tenant-writable roots or PHP source, and no new systemd privileges or schema change.

The UI reuses the Domains workspace, custom controls, confirmation dialog and theme. Individual transfer cap: 1 MiB; browser UTF-8 editor cap: 256 KiB; existing ZIP and tree caps remain. The general tenant File Manager, quota enforcement, PHP isolation for customer code, permissions, archive extraction per directory and Trash remain later milestones.
