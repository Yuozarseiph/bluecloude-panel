#!/usr/bin/env bash
# Install required PHP 8.3 extensions for dynamic tenant PHP and WordPress hosting.
# Never starts or unmasks the distribution php8.3-fpm service.
set -Eeuo pipefail
umask 022
export LC_ALL=C
fail(){ printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 ]] || fail 'Run as root.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 with systemd required.'

PKGS=(
    php8.3-cli
    php8.3-mysql
    php8.3-xml
    php8.3-mbstring
    php8.3-curl
    php8.3-gd
    php8.3-zip
    php8.3-intl
)
missing=()
for p in "${PKGS[@]}"; do
    if ! dpkg -s "$p" >/dev/null 2>&1; then
        missing+=("$p")
    fi
done

if (( ${#missing[@]} > 0 )); then
    echo "[php-ext] Installing PHP 8.3 extensions: ${missing[*]}"
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends "${missing[@]}"
else
    echo '[php-ext] Required PHP 8.3 extensions already installed.'
fi

mods=$(php8.3 -m 2>/dev/null)
for mod in mysqli pdo_mysql mbstring xml gd zip curl intl; do
    grep -iqx "$mod" <<<"$mods" || fail "Missing PHP 8.3 extension: $mod"
done
echo '[php-ext] Verified PHP 8.3 extensions (mysqli, pdo_mysql, mbstring, xml, gd, zip, curl, intl).'
