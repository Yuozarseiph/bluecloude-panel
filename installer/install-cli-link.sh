#!/usr/bin/env bash
set -Eeuo pipefail
[[ $EUID == 0 && $# == 0 ]] || exit 1
link=/usr/local/bin/bluecloude
target=/opt/hosting-panel/current/bin/panel-cli
[[ -x $target ]] || { echo 'Panel CLI executable missing.' >&2; exit 1; }
if [[ -L $link && $(readlink "$link") == "$target" ]]; then exit 0; fi
[[ ! -e $link && ! -L $link ]] || { echo "Existing $link is not ours; refusing to overwrite it." >&2; exit 1; }
ln -s -- "$target" "$link"
