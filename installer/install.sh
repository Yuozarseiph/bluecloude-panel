#!/usr/bin/env bash
set -Eeuo pipefail
umask 022
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
BASE=/opt/hosting-panel
ETC=/etc/hosting-panel
PORT=${PANEL_PORT:-8443}
readonly PANEL_RELEASE_VERSION=0.7.0
readonly PANEL_NODE_VERSION=v22.24.0
UNITS=(hosting-panel-agent.socket hosting-panel-agent.service hosting-panel-api.service)
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
source "$ROOT/installer/deployment-profile.sh"
profile=development
if [[ $# == 2 && $1 == --server && $2 =~ ^[0-9a-f]{40}$ ]]; then
    profile=server
    [[ ${BLUECLOUDE_DEVELOPMENT_VM:-} != 1 ]] || fail 'Server and development flags cannot be combined.'
    [[ $(git -c safe.directory="$ROOT" -C "$ROOT" rev-parse HEAD) == "$2" && -z $(git -c safe.directory="$ROOT" -C "$ROOT" status --porcelain --untracked-files=no) ]] || fail 'Use the exact reviewed, clean committed source.'
    [[ $(git -c safe.directory="$ROOT" -C "$ROOT" branch --show-current) == main ]] || fail 'Use the reviewed main checkout.'
elif [[ $# != 0 || ${BLUECLOUDE_DEVELOPMENT_VM:-} != 1 ]]; then
    fail 'Usage: sudo bash installer/install.sh --server REVIEWED_COMMIT (or explicit DEV on a disposable VM).'
fi
[[ -t 0 ]] || fail 'Run interactively to initialize the administrator.'
[[ $EUID == 0 ]] || fail 'Run with sudo on a clean Ubuntu 24.04 VM.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 ]] || fail 'Ubuntu 24.04 only.'
[[ -d /run/systemd/system ]] || fail 'A booted systemd VM is required.'
[[ $PORT =~ ^[0-9]{4,5}$ ]] && (( 10#$PORT >= 1024 && 10#$PORT <= 65535 )) || fail 'Invalid PANEL_PORT.'
PORT=$((10#$PORT))
[[ $PORT != 8080 && $PORT != 8444 && $PORT != 8445 ]] || fail "Ports 8080, 8444 and 8445 are reserved for the local web hosting preview."
exec 9>/run/lock/hosting-panel-install.lock
flock -n 9 || fail 'Another installer is running.'
if [[ $profile == server ]]; then
    bash "$ROOT/installer/server-preflight.sh"
fi
if [[ -f $ETC/phase0-installed && -L $BASE/current ]]; then
    existing_profile=$(bluecloude_profile) || fail 'Invalid installed profile.'
    [[ $existing_profile == "$profile" || ( $existing_profile == legacy && $profile == development ) ]] || fail 'Installed profile differs; no automatic mode conversion.'
    [[ $(cat "$ETC/phase0-installed") == "$PANEL_RELEASE_VERSION" && $(readlink -f "$BASE/current") == "$BASE/releases/$PANEL_RELEASE_VERSION" ]] || fail 'Existing release needs migration or upgrade; run bash installer/update.sh as your regular user.'
    [[ -z ${PANEL_PORT:-} || $PORT == "$(cat "$ETC/port")" ]] || fail 'Port change not supported.'
    runuser -u hosting-panel-api -- "$BASE/current/bin/panel-cli" status
    commit=$(cat "$BASE/current/build-manifest/git-commit" 2>/dev/null || true)
    if [[ -n $commit ]]; then
        [[ $(git -c safe.directory="$ROOT" -C "$ROOT" rev-parse HEAD) == "$commit" && -z $(git -c safe.directory="$ROOT" -C "$ROOT" status --porcelain --untracked-files=no) ]] || fail 'Use the matching clean source or installer/update.sh.'
    fi
    if [[ $existing_profile == legacy ]]; then bluecloude_write_profile development; fi
    bash "$ROOT/installer/provision-hosting.sh" "$commit"
    exit 0
fi
[[ ! -e $BASE && ! -L $BASE && ! -e $ETC && ! -L $ETC && ! -e /var/lib/hosting-panel && ! -L /var/lib/hosting-panel ]] || fail 'Existing or partial installation detected.'
if [[ $profile == server ]]; then
    # A fresh server installation must not reconfigure a separate existing hosting stack.
    for unit in nginx mariadb mysql apache2 php8.3-fpm; do
        [[ $(systemctl show -p LoadState --value "$unit.service") == not-found ]] || fail "Existing $unit service; use a clean dedicated server."
    done
    for path in /etc/nginx /etc/mysql /etc/apache2 /etc/php/8.3/fpm /var/lib/mysql /var/lib/bluecloude-preview-sites /var/lib/hosting-panel-homes /var/lib/bluecloude-backups; do
        [[ ! -e $path && ! -L $path ]] || fail "Existing hosting data/configuration: $path"
    done
    printf 'Install BlueCloude Server on this dedicated Ubuntu host (local access only)? Type INSTALL: '
    read -r answer; [[ $answer == INSTALL ]] || fail 'Cancelled.'
fi
for unit in "${UNITS[@]}"; do [[ ! -e /etc/systemd/system/$unit && ! -L /etc/systemd/system/$unit ]] || fail "Existing unit: $unit"; done
for name in hosting-panel-api hosting-panel-build; do
    ! getent passwd "$name" >/dev/null && ! getent group "$name" >/dev/null || fail "Existing account or group: $name"
done
[[ -z $(ss -H -ltn "sport = :$PORT") ]] || fail "Port $PORT occupied."
for d in panel-ui panel-api panel-agent panel-cli contracts; do
    [[ -d $ROOT/$d && -z $(find "$ROOT/$d" -type l -print -quit) ]] || fail "Missing source or symlink: $d"
done
[[ ! -e $ROOT/panel-ui/node_modules && ! -e $ROOT/panel-ui/dist && ! -e $ROOT/build ]] || fail 'Use a fresh source archive.'
[[ -f $ROOT/panel-ui/package-lock.json ]] || fail "Missing panel-ui/package-lock.json; use a checkout with the reviewed lockfile."
case $(dpkg --print-architecture) in amd64) arch=x64;; arm64) arch=arm64;; *) fail 'Unsupported architecture';; esac
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends ca-certificates curl openssl golang-go git unzip xz-utils python3
created_accounts=()
created_paths=false
stage=''
rollback(){
    rc=$?; trap - EXIT
    if [[ -n $stage && -d $stage ]]; then rm -rf -- "$stage"; fi
    if (( rc != 0 )); then
        echo 'Installation failed; rolling back panel files. APT packages remain.' >&2
        if $created_paths; then
            systemctl stop hosting-panel-api.service hosting-panel-agent.socket hosting-panel-agent.service 2>/dev/null || true
            systemctl disable hosting-panel-api.service hosting-panel-agent.socket 2>/dev/null || true
            for unit in "${UNITS[@]}"; do rm -f -- "/etc/systemd/system/$unit"; done
            systemctl daemon-reload || true
            rm -rf -- "$BASE" "$ETC" /var/lib/hosting-panel
        fi
        for name in "${created_accounts[@]}"; do userdel "$name" 2>/dev/null || true; if getent group "$name" >/dev/null; then groupdel "$name" 2>/dev/null || true; fi; done
    fi
    exit "$rc"
}
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for name in hosting-panel-api hosting-panel-build; do
    useradd --system --user-group --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$name"
    created_accounts+=("$name")
done
created_paths=true
release=$BASE/releases/$PANEL_RELEASE_VERSION
install -d -m 0755 "$release/bin" "$release/build-manifest" "$ETC"
bluecloude_write_profile "$profile" || fail 'Cannot persist deployment profile.'
stage=$(mktemp -d /var/tmp/hosting-panel.XXXXXXXX)
chmod 0755 "$stage"
install -d -o hosting-panel-build -g hosting-panel-build -m 0750 "$stage/work" "$stage/home"
cp -a -- "$ROOT/go.mod" "$ROOT/panel-ui" "$ROOT/panel-api" "$ROOT/panel-agent" "$ROOT/panel-cli" "$ROOT/contracts" "$ROOT/installer" "$stage/work/"
chown -R hosting-panel-build:hosting-panel-build "$stage/work"
node_url=https://nodejs.org/dist/$PANEL_NODE_VERSION
node_file=node-$PANEL_NODE_VERSION-linux-$arch.tar.xz
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "$node_url/SHASUMS256.txt" -o "$stage/SHASUMS256.txt"
node_line=$(awk -v f="$node_file" '$2==f && $1 ~ /^[a-f0-9]+$/ && length($1)==64 {print $1 "  " $2}' "$stage/SHASUMS256.txt")
[[ -n $node_line && $(printf '%s\n' "$node_line" | wc -l) == 1 ]] || fail 'No unique pinned Node checksum.'
curl --proto '=https' --tlsv1.2 -fsSL --retry 2 "$node_url/$node_file" -o "$stage/$node_file"
(cd "$stage" && printf '%s\n' "$node_line" | sha256sum --check --strict)
install -d -m 0755 "$stage/node"
tar -xJf "$stage/$node_file" -C "$stage/node" --strip-components=1 --no-same-owner
BUILD_PATH="$stage/node/bin:/usr/local/bin:/usr/bin:/bin"
build(){ runuser -u hosting-panel-build -- env HOME="$stage/home" PATH="$BUILD_PATH" GOTOOLCHAIN=go1.27.5 CGO_ENABLED=0 ${HTTPS_PROXY:+HTTPS_PROXY="$HTTPS_PROXY"} ${https_proxy:+https_proxy="$https_proxy"} ${HTTP_PROXY:+HTTP_PROXY="$HTTP_PROXY"} ${http_proxy:+http_proxy="$http_proxy"} ${NO_PROXY:+NO_PROXY="$NO_PROXY"} "$@"; }
cd "$stage/work"
build bash -c 'source installer/prepare-auth-go.sh'
# Seal the privileged executable and its contracts before npm can run.
build go build -mod=readonly -trimpath -o agent-bin ./panel-agent/cmd/panel-agent
build cat agent-bin > "$release/bin/panel-agent"
chmod 0755 "$release/bin/panel-agent"
cp -a "$ROOT/contracts" "$release/"
chown -R root:root "$release/contracts"
chmod -R go-w "$release/contracts"
(cd panel-ui && build npm ci --no-audit --no-fund && build npm run build)
[[ -f panel-ui/dist/index.html && -z $(find panel-ui/dist -type l -print -quit) ]] || fail 'Invalid UI build output.'
build bash -c 'rm -rf panel-api/web/dist; mkdir -p panel-api/web/dist; cp -a panel-ui/dist/. panel-api/web/dist/; go build -mod=readonly -tags phase1_auth -trimpath -o api-bin ./panel-api/cmd/panel-api; go build -mod=readonly -tags phase1_auth -trimpath -o admin-bootstrap-bin ./panel-api/cmd/panel-admin-bootstrap; go build -mod=readonly -trimpath -o cli-bin ./panel-cli/cmd/panel-cli'
# Read the output as the build user rather than following build-controlled paths as root.
for name in api cli admin-bootstrap; do
    build cat "$name-bin" > "$release/bin/panel-$name"
    chmod 0755 "$release/bin/panel-$name"
done
build cat panel-ui/package-lock.json > "$release/build-manifest/package-lock.json"
build cat go.mod > "$release/build-manifest/go.mod"
build cat go.sum > "$release/build-manifest/go.sum"
cmp -s "$ROOT/panel-ui/package-lock.json" "$release/build-manifest/package-lock.json" || fail 'Build lockfile differs from source.'
# A source archive may not carry Git metadata. Only stamp a clean checkout.
if [[ -d $ROOT/.git || -f $ROOT/.git ]]; then
    [[ -z $(git -c safe.directory="$ROOT" -C "$ROOT" status --porcelain --untracked-files=no) ]] || fail 'Fresh installation requires clean tracked source.'
    git -c safe.directory="$ROOT" -C "$ROOT" rev-parse HEAD > "$release/build-manifest/git-commit"
fi
# Retire build account and any remaining build processes before activating services.
pkill -KILL -u hosting-panel-build 2>/dev/null || true
userdel hosting-panel-build
if getent group hosting-panel-build >/dev/null; then groupdel hosting-panel-build; fi
cd /
install -d -m 0750 -o root -g hosting-panel-api "$ETC/tls"
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 365 -subj '/CN=localhost' -addext 'subjectAltName=DNS:localhost,IP:127.0.0.1' -keyout "$ETC/tls/key.pem" -out "$ETC/tls/cert.pem"
chown root:hosting-panel-api "$ETC/tls/key.pem"; chmod 0640 "$ETC/tls/key.pem"; chmod 0644 "$ETC/tls/cert.pem"
# Certificate is readable to local CLI users, not the private key.
chmod 0755 "$ETC/tls"
printf 'PANEL_PORT=%s\n' "$PORT" > "$ETC/api.env"
printf '%s\n' "$PORT" > "$ETC/port"
install -d -o hosting-panel-api -g hosting-panel-api -m 0700 /var/lib/hosting-panel
printf '\n[install] Administrator account setup\n'
runuser -u hosting-panel-api -- "$release/bin/panel-admin-bootstrap" --state-dir /var/lib/hosting-panel --ensure
ln -s "$release" "$BASE/current"
for unit in "${UNITS[@]}"; do install -m 0644 "$ROOT/installer/systemd/$unit" "/etc/systemd/system/$unit"; done
systemctl daemon-reload
systemctl enable --now hosting-panel-agent.socket hosting-panel-api.service
for attempt in {1..15}; do
    if curl --noproxy '*' -fsS --max-time 5 --cacert "$ETC/tls/cert.pem" "https://127.0.0.1:$PORT/api/v1/health" >/dev/null; then break; fi
    (( attempt < 15 )) || fail 'API/agent smoke check failed.'
    sleep 1
done
[[ $(curl --noproxy '*' -sS --max-time 8 -o /dev/null -w '%{http_code}' --cacert "$ETC/tls/cert.pem" "https://127.0.0.1:$PORT/api/v1/agent/ping") == 401 ]] || fail 'Agent endpoint must require authentication.'
[[ $(stat -c '%U:%G:%a' /var/lib/hosting-panel/panel.sqlite3) == hosting-panel-api:hosting-panel-api:600 ]] || fail 'Invalid SQLite state permissions.'
printf '13\n' > "$release/build-manifest/schema-version"
printf '%s\n' "$PANEL_RELEASE_VERSION" > "$ETC/phase0-installed"
# Commit the healthy panel before provisioning the independent web server.
# A hosting setup failure must not remove working API, identity or TLS state.
rm -rf -- "$stage"
stage=''
trap - EXIT INT TERM
printf '\nBlueCloude v0.7.0 (%s) installed: https://127.0.0.1:%s\nAdministrator configured. Keep access local.\n' "$profile" "$PORT"

commit=$(cat "$release/build-manifest/git-commit" 2>/dev/null || true)
bash "$ROOT/installer/provision-hosting.sh" "$commit"
