#!/usr/bin/env bash
# Repair the phase-0 installer VERSION collision without changing panel code.
set -Eeuo pipefail
umask 022
readonly BASE=/opt/hosting-panel ETC=/etc/hosting-panel RELEASE=0.2.0
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run via installer/update.sh (sudo required for migration).'
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another installer or updater is running.'
marker=$ETC/phase0-installed
canonical=$BASE/releases/$RELEASE
[[ -f $marker && ! -L $marker && -L $BASE/current ]] || fail 'Missing or invalid installed release metadata.'
old_marker=$(cat "$marker")
old=$(readlink -f -- "$BASE/current")
# Accept only the known phase-0 Ubuntu 24.04 metadata bug, not arbitrary releases.
if [[ $old_marker == "$RELEASE" && $old == "$canonical" ]]; then
    printf '[migration] Release metadata already correct: %s\n' "$RELEASE"
    exit 0
fi
[[ $old_marker =~ ^24\.04(\.[0-9]+)?\ LTS\ \(Noble\ Numbat\)$ ]] || fail 'Unrecognized legacy release marker; no changes made.'
[[ $old == "$BASE/releases/$old_marker" && -d $old && ! -L $old ]] || fail 'Legacy release path does not match marker.'
[[ ! -e $canonical && ! -L $canonical ]] || fail 'Canonical release directory already exists; inspect before proceeding.'
for path in "$BASE" "$BASE/releases" "$ETC" "$marker"; do
    [[ $(stat -c %u -- "$path") == 0 && -z $(find "$path" -maxdepth 0 -perm /022 -print -quit) && ! -L $path ]] || fail "Unsafe ownership or permissions: $path"
done
[[ -z $(find "$old" \( ! -user root -o -perm /022 -o ! \( -type f -o -type d \) \) -print -quit) ]] || fail 'Unexpected ownership, permissions or file type in legacy release.'
for binary in panel-api panel-agent panel-cli; do
    [[ -f $old/bin/$binary && -x $old/bin/$binary ]] || fail "Missing installed binary: $binary"
done
for binary in panel-api panel-agent; do
    [[ $(runuser -u hosting-panel-api -- "$old/bin/$binary" --version) == "$RELEASE" ]] || fail "Unexpected installed $binary version."
done
port=$(cat "$ETC/port")
[[ $port =~ ^[0-9]{4,5}$ ]] && (( 10#$port >= 1024 && 10#$port <= 65535 )) || fail 'Invalid installed port.'
cert=$ETC/tls/cert.pem
url=https://127.0.0.1:$port
get(){ curl --noproxy '*' --cacert "$cert" -fsS --max-time 5 "$url$1"; }
ready(){
    local attempt
    for attempt in {1..15}; do
        if get /api/v1/health 2>/dev/null | python3 -c 'import json,sys; assert json.load(sys.stdin)=={"status":"ok"}' 2>/dev/null &&
           get /api/v1/agent/ping 2>/dev/null | python3 -c 'import json,sys; assert json.load(sys.stdin)=={"status":"ok","agent_version":"0.2.0"}' 2>/dev/null; then return 0; fi
        sleep 1
    done
    return 1
}
systemctl is-active --quiet hosting-panel-api.service || fail 'API service is not active.'
ready || fail 'Existing API/agent health check failed.'
work=''; meta=''; switched=0; published=0
cleanup(){
    rc=$?; trap - EXIT; set +e
    if (( rc != 0 && switched )); then
        echo '[migration] Failed; restoring original release pointer and marker.' >&2
        if ln -s -- "$old" "$work/restore-link" && mv -fT -- "$work/restore-link" "$BASE/current" && mv -fT -- "$meta/original" "$marker"; then
            systemctl restart hosting-panel-agent.service hosting-panel-api.service || echo 'ERROR: service restart after rollback failed.' >&2
            if ! ready; then echo 'ERROR: restored release failed readiness checks.' >&2; fi
        else
            echo "ERROR: rollback incomplete; original release: $old; metadata backup: $meta/original" >&2
            exit "$rc"
        fi
    fi
    # Remove only a newly created canonical copy on failure after the pointer is safe.
    if (( rc != 0 && published )) && [[ $(readlink -f -- "$BASE/current") == "$old" ]]; then rm -rf -- "$canonical"; fi
    [[ -z $work ]] || rm -rf -- "$work"
    [[ -z $meta ]] || rm -rf -- "$meta"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'printf "ERROR: migration failed at line %s\n" "$LINENO" >&2' ERR
work=$(mktemp -d "$BASE/.release-migration.XXXXXXXX")
meta=$(mktemp -d "$ETC/.release-migration.XXXXXXXX")
cp -p -- "$marker" "$meta/original"
printf '%s\n' "$RELEASE" > "$meta/new"
chmod 0644 "$meta/new"
printf '[migration] Copying installed release to %s\n' "$canonical"
cp -a -- "$old" "$work/release"
# Work and release are on the same filesystem in the supported installation layout.
mv -T -- "$work/release" "$canonical"
published=1
ln -s -- "$canonical" "$work/current"
switched=1
mv -fT -- "$work/current" "$BASE/current"
mv -fT -- "$meta/new" "$marker"
systemctl restart hosting-panel-agent.service hosting-panel-api.service
ready || fail 'Migrated API/agent readiness check failed.'
printf '[migration] Release metadata repaired: %s\n' "$RELEASE"
printf '[migration] Original release retained: %s\n' "$old"
