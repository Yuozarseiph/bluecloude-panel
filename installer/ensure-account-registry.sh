#!/usr/bin/env bash
# Create only the missing private registry on a fresh/incomplete installation.
# Never recreate a lost registry over existing managed OS identities or homes.
set -Eeuo pipefail
[[ $EUID == 0 && $# == 0 ]] || { echo 'Run as root, without arguments.' >&2; exit 1; }
registry=/var/lib/hosting-panel-homes
if [[ ! -e $registry && ! -L $registry ]]; then
    [[ -d /var/lib && ! -L /var/lib && $(stat -c '%u:%g:%a' /var/lib) == 0:0:755 ]] || exit 1
    accounts=$(getent passwd)
    groups=$(getent group)
    if grep -Eq '^bcacct-[0-9]+:' <<< "$accounts" || grep -Eq '^bcacct-[0-9]+:' <<< "$groups" || compgen -G '/home/bcacct-*' >/dev/null; then
        echo 'Account registry missing but managed identities/homes exist; restore the registry from a verified backup. No changes made.' >&2
        exit 1
    fi
    mkdir -m 0700 -- "$registry"
fi
[[ -d $registry && ! -L $registry && $(stat -c '%u:%g:%a' "$registry") == 0:0:700 ]] || { echo 'Unsafe account registry; inspect ownership and mode, do not recursively chmod.' >&2; exit 1; }
echo '[accounts] Private account registry ready.'
