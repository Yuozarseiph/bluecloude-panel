#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 && $# == 0 ]] || { echo 'Usage: sudo bash installer/rollback.sh' >&2; exit 1; }
echo 'Schema v3 introduced hosting ownership. Automatic downgrade is disabled to avoid losing account and hosting changes.' >&2
echo 'A failed v0.5.12 activation is restored only if schema v3 can be verified. The cold SQLite snapshot is retained in /opt/hosting-panel/releases/0.5.12/build-manifest/migration-backup/ (root-only).'
echo 'To remove only a local PHP route without changing panel data: sudo bash installer/provision-php-preview.sh disable DOMAIN.' >&2
echo 'For recovery, preserve current state and use a reviewed restore procedure or a VM checkpoint. No files or services changed.' >&2
exit 1
