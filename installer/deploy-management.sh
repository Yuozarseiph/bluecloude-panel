#!/usr/bin/env bash
# Root deployment from authenticated v0.4.2; schema v2 migration with cold SQLite backup.
set -Eeuo pipefail
umask 022
fail(){ echo "ERROR: $*" >&2; exit 1; }
[[ $EUID == 0 && $# == 3 ]] || fail 'Use installer/update.sh as your regular user.'
build=$1; commit=$2; unit_source=$3
[[ $commit =~ ^[0-9a-f]{40}$ ]] || fail 'Invalid Git revision.'
base=/opt/hosting-panel; etc=/etc/hosting-panel; old=$base/releases/0.4.2; new=$base/releases/0.5.0
unit=/etc/systemd/system/hosting-panel-api.service
state=/var/lib/hosting-panel
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another deployment is running.'
[[ $(cat "$etc/phase0-installed") == 0.4.2 && $(readlink -f "$base/current") == "$old" ]] || fail 'Expected active v0.4.2.'
[[ -d $old && ! -L $old && -f $unit && ! -L $unit ]] || fail 'Invalid installed paths.'
[[ ! -e $new && ! -L $new ]] || fail 'v0.5.0 release already exists; preserve it for review before redeployment.'
[[ $(stat -c '%U:%G' "$old") == root:root ]] || fail 'Previous release is not root-owned.'
[[ $(runuser -u hosting-panel-api -- "$old/bin/panel-api" --version) == 0.4.2 && $(runuser -u hosting-panel-api -- "$old/bin/panel-agent" --version) == 0.2.0 ]] || fail 'Unexpected existing binary version.'
port=$(cat "$etc/port"); [[ $port =~ ^[0-9]{4,5}$ ]] && ((10#$port >= 1024 && 10#$port <= 65535)) || fail 'Invalid port.'
[[ $(ss -H -ltn "sport = :$port" | awk '{print $4}') == "127.0.0.1:$port" ]] || fail 'Existing API must be loopback-only.'
[[ -d $state && ! -L $state && $(stat -c '%U:%G:%a' "$state") == hosting-panel-api:hosting-panel-api:700 ]] || fail 'Unexpected persistent state directory.'
[[ -f $state/panel.sqlite3 && ! -L $state/panel.sqlite3 && $(stat -c '%U:%G:%a' "$state/panel.sqlite3") == hosting-panel-api:hosting-panel-api:600 ]] || fail 'Existing SQLite database required.'
systemctl is-active --quiet hosting-panel-api.service
systemctl is-active --quiet hosting-panel-agent.socket
stage=$(mktemp -d "$base/releases/.management-stage.XXXXXXXX")
chmod 0755 "$stage"
activated=0; published=0; unit_changed=0; stopped=0; backup_ready=0
switch_to(){ ln -s "$1" "$base/.current-next.$$"; mv -Tf "$base/.current-next.$$" "$base/current"; }
metadata(){ printf '%s\n' "$1" > "$etc/.release-next.$$"; chmod 0644 "$etc/.release-next.$$"; mv -Tf "$etc/.release-next.$$" "$etc/phase0-installed"; }
cleanup(){
    rc=$?; trap - EXIT; set +e
    if (( rc != 0 )); then
        echo 'Deployment failed. Restoring the previous API release; persistent state is retained.' >&2
        restored=1
        if (( stopped )); then
            systemctl stop hosting-panel-api.service || restored=0
            # Restore only if the pre-migration snapshot was completed. Keep
            # the post-migration database (and any sidecars) for investigation.
            if (( backup_ready && restored )); then
                recovery="$new/build-manifest/migration-backup"
                install -d -m 0700 "$recovery/failed-state" || restored=0
                for suffix in '' -journal -wal -shm; do
                    if [[ -e $state/panel.sqlite3$suffix || -L $state/panel.sqlite3$suffix ]]; then
                        mv -- "$state/panel.sqlite3$suffix" "$recovery/failed-state/" || restored=0
                    fi
                done
                if (( restored )); then
                    install -m 0600 -o hosting-panel-api -g hosting-panel-api "$recovery/panel.sqlite3" "$state/panel.sqlite3" || restored=0
                fi
            fi
            if (( activated )); then switch_to "$old" || restored=0; metadata 0.4.2 || restored=0; fi
        fi
        if (( unit_changed )); then install -m 0644 "$new/build-manifest/previous-api.service" "$unit" || restored=0; systemctl daemon-reload || restored=0; fi
        if (( restored && (stopped || unit_changed) )); then systemctl start hosting-panel-api.service || restored=0; fi
        if (( published && restored )); then mv "$new" "$base/releases/.failed-0.5.0-$(date +%s)-$$"; fi
        (( restored )) || echo 'Automatic restore incomplete; inspect systemd and release paths before retrying.' >&2
    fi
    [[ ! -d $stage ]] || rm -rf -- "$stage"
    rm -f -- "$base/.current-next.$$" "$etc/.release-next.$$"
    exit "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
install -d -m 0755 "$stage/bin" "$stage/build-manifest"
install -m 0755 "$old/bin/panel-agent" "$stage/bin/panel-agent"
cp -a -- "$old/contracts" "$stage/"
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
install -m 0644 "$ROOT/contracts/api/v1/openapi.yaml" "$stage/contracts/api/v1/openapi.yaml"
# Only unprivileged API and CLI artifacts are taken from the new build.
for f in panel-api panel-cli panel-admin-bootstrap; do install -m 0755 "$build/$f" "$stage/bin/$f"; done
for f in go.mod go.sum package-lock.json; do install -m 0644 "$build/$f" "$stage/build-manifest/$f"; done
install -m 0644 "$unit" "$stage/build-manifest/previous-api.service"
install -m 0644 "$unit_source" "$stage/build-manifest/api.service"
printf '%s\n' "$commit" > "$stage/build-manifest/git-commit"
# Do not run newly built programs as root, even for version checks.
[[ $(runuser -u hosting-panel-api -- "$stage/bin/panel-api" --version) == 0.5.0 ]] || fail 'Wrong API version.'
[[ $(runuser -u hosting-panel-api -- "$stage/bin/panel-cli" version) == 0.5.0 ]] || fail 'Wrong CLI version.'
# Stop the API before copying SQLite. No live database file copy.
mv -T "$stage" "$new"; published=1
unit_changed=1
install -m 0644 "$new/build-manifest/api.service" "$unit"
systemctl daemon-reload
stopped=1
systemctl stop hosting-panel-api.service
for suffix in -journal -wal -shm; do [[ ! -e $state/panel.sqlite3$suffix && ! -L $state/panel.sqlite3$suffix ]] || fail 'SQLite sidecar exists after shutdown; do not migrate.'; done
[[ -f $state/panel.sqlite3 && ! -L $state/panel.sqlite3 && $(stat -c '%U:%G:%a:%h' "$state/panel.sqlite3") == hosting-panel-api:hosting-panel-api:600:1 ]] || fail 'Unsafe SQLite snapshot source.'
install -d -m 0700 "$new/build-manifest/migration-backup"
# Snapshot before the new binary can open/migrate the database.
runuser -u hosting-panel-api -- cat "$state/panel.sqlite3" > "$new/build-manifest/migration-backup/panel.sqlite3"
chmod 0600 "$new/build-manifest/migration-backup/panel.sqlite3"
python3 - "$new/build-manifest/migration-backup/panel.sqlite3" <<'BACKUPCHECK'
import sqlite3,sys
with sqlite3.connect('file:'+sys.argv[1]+'?mode=ro', uri=True) as db:
    assert db.execute('pragma quick_check').fetchone()==('ok',)
    assert db.execute('select max(version) from schema_migrations').fetchone()==(1,)
BACKUPCHECK
backup_ready=1
activated=1
switch_to "$new"
systemctl start hosting-panel-api.service
url="https://127.0.0.1:$port"; cert=$etc/tls/cert.pem
for attempt in {1..20}; do
    if curl --noproxy '*' --cacert "$cert" -fsS --max-time 5 "$url/api/v1/health" >/dev/null 2>&1; then break; fi
    (( attempt < 20 )) || fail 'New API health check failed.'
    sleep 1
done
[[ $(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/api/v1/agent/ping") == 401 ]] || fail 'Unauthenticated agent endpoint is not denied.'
[[ $(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/api/v1/auth/session") == 401 ]] || fail 'Unauthenticated session endpoint is not denied.'
[[ $(stat -c '%U:%G:%a' "$state/panel.sqlite3") == hosting-panel-api:hosting-panel-api:600 ]] || fail 'Invalid state file permissions.'
[[ $(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/api/v1/admin/users") == 401 ]] || fail 'Anonymous management access is not denied.'
[[ $(curl --noproxy '*' --cacert "$cert" -sS --max-time 8 -o /dev/null -w '%{http_code}' "$url/api/v1/admin/preview-sites") == 401 ]] || fail 'Anonymous preview inventory access is not denied.'
# Migration must have succeeded, not just HTTP startup.
runuser -u hosting-panel-api -- python3 -c 'import sqlite3; c=sqlite3.connect("file:/var/lib/hosting-panel/panel.sqlite3?mode=ro",uri=True); assert c.execute("select max(version) from schema_migrations").fetchone()==(2,)'
metadata 0.5.0
printf '[deploy] Active v0.5.0; v0.4.2 retained. Agent stays on 0.2.0.\n'
