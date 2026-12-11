# ADR 0019 — Full-screen editor and inert hidden metadata

Status: implemented for local preview; VM acceptance pending.

The existing revision-aware administrator-only static worker remains authoritative. The frontend uses a native text area and escaped, bounded token highlighting, never HTML execution. The editor opens as a full-screen modal workspace to retain context and prevent accidental navigation. Use row context menus and validated folder navigation.

Allow only `.htaccess`, `.gitignore`, `.editorconfig` and `.user.ini` as exact final-component regular filenames; no hidden directories or other secret files. Existing Nginx static route allowlist excludes all these filenames, and the PHP pilot uses an independent directory. The files are stored, not executed or interpreted. Any future Apache/dynamic PHP implementation must explicitly revisit this decision before using tenant configuration.

No schema, service units or Nginx configuration migration. All existing revision, ownership, size, snapshot and atomic exchange guards remain. Older file workers reject trees containing new hidden metadata; downgrades are not supported after introducing them.
