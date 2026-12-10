#!/usr/bin/env bash
# Phase 0 only: repair legacy release metadata, then deploy the navigation fix.
# General release updates and schema migration are not implemented yet.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as your regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
[[ $# == 0 ]] || { echo 'Usage: bash installer/update.sh' >&2; exit 1; }
for file in installer/migrate-phase0-release.sh installer/apply-navigation-hotfix.sh installer/recover-ui.py; do
    [[ -f $file ]] || { printf 'Missing source: %s\n' "$file" >&2; exit 1; }
done
printf '[update] Phase 0 release metadata check\n'
sudo bash "$ROOT/installer/migrate-phase0-release.sh"
printf '[update] Deploying navigation hotfix\n'
bash "$ROOT/installer/apply-navigation-hotfix.sh"
printf '[update] Phase 0 update completed. Run tests/test-vm.sh separately.\n'
