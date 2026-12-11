#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 && $# == 0 ]] || { echo 'Usage: sudo bash installer/rollback.sh' >&2; exit 1; }
echo 'Schema v2 introduced custom roles. Automatic downgrade of a successful v0.5.0/v0.5.1 deployment is disabled to avoid losing new accounts, role changes or audit records.' >&2
echo 'Failed activation is automatically restored by deploy-management.sh. A pre-migration SQLite snapshot is retained in /opt/hosting-panel/releases/0.5.0/build-manifest/migration-backup/ (root-only).' >&2
echo 'For recovery, preserve current state and use a reviewed downgrade/restore procedure or a VM checkpoint. No files or services changed.' >&2
echo "v0.5.1 also introduces an independent panel domain; use a reviewed restore procedure for manual recovery." >&2
exit 1
