#!/usr/bin/env bash
# Shared deployment profile validation. Root-owned state; never infer mode from an environment variable.
# Source this file for the functions. Existing unmarked releases are legacy development installations.
bluecloude_profile(){
    local file=${1:-/etc/hosting-panel/deployment-profile} value
    if [[ ! -e $file && ! -L $file ]]; then printf 'legacy\n'; return; fi
    [[ -f $file && ! -L $file && $(stat -c '%u:%g:%a:%h' -- "$file") == 0:0:644:1 ]] || { echo 'Unsafe deployment profile.' >&2; return 1; }
    if cmp -s "$file" <(printf 'server\n'); then printf 'server\n'
    elif cmp -s "$file" <(printf 'development\n'); then printf 'development\n'
    else echo 'Invalid deployment profile.' >&2; return 1; fi
}
bluecloude_write_profile(){
    local value=$1 file=${2:-/etc/hosting-panel/deployment-profile}
    [[ $EUID == 0 && ( $value == server || $value == development ) ]] || return 1
    [[ -d ${file%/*} && ! -L ${file%/*} && $(stat -c '%u:%g:%a' -- "${file%/*}") == 0:0:755 ]] || return 1
    [[ $(bluecloude_profile "$file") == legacy ]] || { echo 'Refusing to replace an existing profile.' >&2; return 1; }
    (umask 022; set -o noclobber; printf '%s\n' "$value" > "$file")
}
# Explicit adoption is only for the existing DEV update workflow. Never convert a marked server.
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
    set -Eeuo pipefail
    [[ $# == 1 && $1 == adopt-legacy-development && $EUID == 0 && -f /etc/hosting-panel/phase0-installed ]] || exit 1
    profile=$(bluecloude_profile)
    case $profile in
        legacy) bluecloude_write_profile development;;
        development) :;;
        *) echo 'Cannot enable development on a server installation.' >&2; exit 1;;
    esac
fi
