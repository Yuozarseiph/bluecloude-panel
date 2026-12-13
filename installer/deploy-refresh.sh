#!/usr/bin/env bash
# Refresh the management release, allowing the reviewed v9 through v13 migrations.
# Called by update.sh after the hosting sockets and recovery timer are paused.
set -Eeuo pipefail
umask 022
fail(){ echo "ERROR: $*" >&2; exit 1; }
[[ $EUID == 0 && $# == 4 ]] || fail 'Use installer/update.sh as your regular user.'
build=$1; commit=$2; unit_source=$3; expected_old=$4
[[ $commit =~ ^[0-9a-f]{40}$ && ( -z $expected_old || $expected_old =~ ^[0-9a-f]{40}$ ) && $commit != "$expected_old" ]] || fail 'Invalid or unchanged Git revision.'
base=/opt/hosting-panel; etc=/etc/hosting-panel; state=/var/lib/hosting-panel
release=$base/releases/0.7.0
unit=/etc/systemd/system/hosting-panel-api.service
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another deployment is running.'
[[ $(cat "$etc/phase0-installed") == 0.7.0 && $(readlink -f "$base/current") == "$release" ]] || fail 'Expected active v0.7.0.'
[[ -d $release && ! -L $release && $(stat -c '%U:%G' "$release") == root:root && -f $unit && ! -L $unit ]] || fail 'Invalid installed paths.'
read_commit(){ cat "$1/build-manifest/git-commit" 2>/dev/null || true; }
[[ $(read_commit "$release") == "$expected_old" ]] || fail 'Active revision changed; rerun update.'
# Legacy v0.7.0 releases did not have this marker; their only schema was v9.
previous_schema=9
if [[ -e $release/build-manifest/schema-version ]]; then
    previous_schema=$(cat "$release/build-manifest/schema-version")
fi
[[ $previous_schema == 9 || $previous_schema == 10 || $previous_schema == 11 || $previous_schema == 12 || $previous_schema == 13 ]] || fail 'Unsupported installed schema marker.'
target_schema=13
[[ $(runuser -u hosting-panel-api -- "$release/bin/panel-api" --version) == 0.7.0 && $(runuser -u hosting-panel-api -- "$release/bin/panel-agent" --version) == 0.2.0 ]] || fail 'Unexpected existing binary version.'
port=$(cat "$etc/port"); [[ $port =~ ^[0-9]{4,5}$ ]] && ((10#$port >= 1024 && 10#$port <= 65535)) || fail 'Invalid port.'
# Allow retry if the API is stopped (e.g. following a failed health check), but
# never replace a listening service on an unexpected interface.
if systemctl is-active --quiet hosting-panel-api.service; then
    [[ $(ss -H -ltn "sport = :$port" | awk '{print $4}') == "127.0.0.1:$port" ]] || fail 'Existing API must be loopback-only.'
fi
systemctl is-active --quiet hosting-panel-agent.socket
[[ -d $state && ! -L $state && $(stat -c '%U:%G:%a' "$state") == hosting-panel-api:hosting-panel-api:700 ]] || fail 'Unexpected persistent state directory.'
for worker in bluecloude-root-recovery.timer bluecloude-limits-reconcile.timer bluecloude-backup.timer bluecloude-site-create.socket bluecloude-static-publish.socket bluecloude-mariadb.socket bluecloude-account.socket bluecloude-home-files.socket; do
    if systemctl is-active --quiet "$worker"; then fail 'Hosting workers must be paused by the updater.'; fi
done
[[ -z $(systemctl list-units --type=service --state=running,activating 'bluecloude-site-create@*.service' 'bluecloude-static-publish@*.service' 'bluecloude-mariadb@*.service' 'bluecloude-account@*.service' 'bluecloude-home-files@*.service' 'bluecloude-root-recovery.service' 'bluecloude-limits-reconcile.service' 'bluecloude-backup.service' --no-legend --plain) ]] || fail 'Hosting worker still running.'
# Keep both directory names on the same filesystem and use a single Linux
# RENAME_EXCHANGE. The canonical release path is never absent, even on failure.
exchange(){
    python3 -I -B - "$1" "$2" <<'PYEXCHANGE'
import ctypes, os, sys
libc = ctypes.CDLL(None, use_errno=True)
rename = libc.renameat2
rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
rename.restype = ctypes.c_int
if rename(-100, os.fsencode(sys.argv[1]), -100, os.fsencode(sys.argv[2]), 2):
    err = ctypes.get_errno()
    raise OSError(err, os.strerror(err))
PYEXCHANGE
}
verify_ledger(){
    python3 -I -B - "$1" "$ROOT/panel-api/internal/storage/migrations" "$2" <<'PYLEDGER'
import hashlib, pathlib, sqlite3, sys
root = pathlib.Path(sys.argv[2])
files = sorted(root.glob('*.sql'))
if len(files) != 13 or [p.name[:4] for p in files] != [f'{i:04d}' for i in range(1,14)] or sys.argv[3] not in ('9','10','11','12','13'):
    raise SystemExit('Only the reviewed schema v9/v10/v11/v12/v13 path is supported.')
expected = [(i, hashlib.sha256(p.read_bytes().replace(b'\r\n', b'\n')).hexdigest()) for i,p in enumerate(files[:int(sys.argv[3])],1)]
with sqlite3.connect(pathlib.Path(sys.argv[1]).as_uri()+'?mode=ro', uri=True) as db:
    if db.execute('pragma quick_check').fetchall() != [('ok',)]:
        raise SystemExit('SQLite integrity check failed.')
    if db.execute('select version, checksum from schema_migrations order by version').fetchall() != expected:
        raise SystemExit('SQLite ledger differs from the expected schema; refusing refresh.')
PYLEDGER
}
check_state(){
    for suffix in -journal -wal -shm; do [[ ! -e $state/panel.sqlite3$suffix && ! -L $state/panel.sqlite3$suffix ]] || { echo 'SQLite sidecar exists after shutdown.' >&2; return 1; }; done
    [[ -f $state/panel.sqlite3 && ! -L $state/panel.sqlite3 && $(stat -c '%U:%G:%a:%h' "$state/panel.sqlite3") == hosting-panel-api:hosting-panel-api:600:1 ]] || { echo 'Unsafe SQLite snapshot source.' >&2; return 1; }
}
# Create a root-owned staging directory. After exchange it holds the previous
# complete release (including its original migration backup and worker files).
stage=$(mktemp -d "$base/releases/.refresh-previous.XXXXXXXX")
stopped=0; unit_changed=0
cleanup(){
    rc=$?; trap - EXIT; set +e
    if (( rc )); then
        restored=1
        if [[ $(read_commit "$release") == "$commit" ]]; then
            systemctl stop hosting-panel-api.service || restored=0
            # Never restore a database snapshot automatically or run the old
            # API against an unverified schema. Keep both releases on failure.
            if (( restored )) && check_state && verify_ledger "$state/panel.sqlite3" "$previous_schema" && [[ $(read_commit "$stage") == "$expected_old" ]]; then
                exchange "$release" "$stage" || restored=0
            else
                restored=0
            fi
        fi
        if (( restored && unit_changed )); then
            install -m 0644 "$stage/build-manifest/refresh-previous-api.service" "$unit" || restored=0
            systemctl daemon-reload || restored=0
        fi
        if (( restored && stopped )); then systemctl start hosting-panel-api.service || restored=0; fi
        if (( restored )); then
            echo "[refresh] Activation failed; previous API retained. Inspect $stage (if present)." >&2
        else
            echo "[refresh] Automatic recovery incomplete; preserve $release and $stage and inspect systemd/SQLite. No database was restored." >&2
        fi
        # Retain candidate artifacts and the cold snapshot for investigation.
    fi
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
cp -a -- "$release/." "$stage/"
chmod 0755 "$stage"
for f in panel-api panel-cli panel-admin-bootstrap; do install -m 0755 "$build/$f" "$stage/bin/$f"; done
for f in go.mod go.sum package-lock.json; do install -m 0644 "$build/$f" "$stage/build-manifest/$f"; done
install -m 0644 "$ROOT/contracts/api/v1/openapi.yaml" "$stage/contracts/api/v1/openapi.yaml"
install -m 0644 "$unit" "$stage/build-manifest/refresh-previous-api.service"
install -m 0644 "$unit_source" "$stage/build-manifest/api.service"
printf '%s\n' "$commit" > "$stage/build-manifest/git-commit"
printf '%s\n' "$target_schema" > "$stage/build-manifest/schema-version"
[[ $(runuser -u hosting-panel-api -- "$stage/bin/panel-api" --version) == 0.7.0 && $(runuser -u hosting-panel-api -- "$stage/bin/panel-cli" version) == 0.7.0 ]] || fail 'Wrong refreshed binary version.'
# Stop the API before snapshotting. Replace only the staged refresh backup,
# never the original v8 migration backup or the active release's backup.
stopped=1
systemctl stop hosting-panel-api.service
check_state
rm -rf -- "$stage/build-manifest/refresh-backup"
install -d -m 0700 "$stage/build-manifest/refresh-backup"
runuser -u hosting-panel-api -- cat "$state/panel.sqlite3" > "$stage/build-manifest/refresh-backup/panel.sqlite3"
chmod 0600 "$stage/build-manifest/refresh-backup/panel.sqlite3"
verify_ledger "$stage/build-manifest/refresh-backup/panel.sqlite3" "$previous_schema"
exchange "$release" "$stage"
unit_changed=1
install -m 0644 "$release/build-manifest/api.service" "$unit"
systemctl daemon-reload
systemctl start hosting-panel-api.service
url="https://127.0.0.1:$port"; cert=$etc/tls/cert.pem
for attempt in {1..20}; do
    if curl --noproxy '*' --cacert "$cert" -fsS --max-time 5 "$url/api/v1/health" >/dev/null 2>&1; then break; fi
    (( attempt < 20 )) || fail 'Refreshed API health check failed.'
    sleep 1
done
for endpoint in agent/ping auth/session admin/users admin/preview-sites; do
    [[ $(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/api/v1/$endpoint") == 401 ]] || fail "Anonymous access is not denied: $endpoint"
done
[[ $(stat -c '%U:%G:%a' "$state/panel.sqlite3") == hosting-panel-api:hosting-panel-api:600 ]] || fail 'Invalid state file permissions.'
[[ $(ss -H -ltn "sport = :$port" | awk '{print $4}') == "127.0.0.1:$port" ]] || fail 'Refreshed API must be loopback-only.'
verify_ledger "$state/panel.sqlite3" "$target_schema"
printf '[refresh] Active v0.7.0 commit %s; previous release retained at %s. Agent stays on 0.2.0.\n' "$commit" "$stage"
