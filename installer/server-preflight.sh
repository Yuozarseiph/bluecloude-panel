#!/usr/bin/env bash
# Read-only server readiness checks. No formatting, quota activation, package install or service changes.
set -Eeuo pipefail
fail(){ printf 'Server preflight: %s\n' "$*" >&2; exit 1; }
[[ $EUID == 0 && $# == 0 ]] || fail 'Run with sudo.'
. /etc/os-release
[[ $ID == ubuntu && $VERSION_ID == 24.04 && -d /run/systemd/system ]] || fail 'Ubuntu 24.04 LTS with systemd required.'
! grep -qi microsoft /proc/sys/kernel/osrelease || fail 'WSL is supported only in development mode.'
for controller in cpu memory pids io; do
    grep -qw "$controller" /sys/fs/cgroup/cgroup.controllers || fail "Missing cgroup v2 controller: $controller"
done
for tool in quotaon setquota; do command -v "$tool" >/dev/null || fail 'Install Ubuntu quota package first: sudo apt install quota'; done
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
python3 -I -B - "$ROOT/installer/apply-account-limits.py" <<'PY'
import pathlib, runpy, subprocess, sys
home = pathlib.Path('/home')
if not home.is_dir() or home.is_symlink():
    raise SystemExit('Server preflight: unsafe or missing /home.')
mount = subprocess.run(['/usr/bin/findmnt', '-no', 'TARGET,SOURCE,FSTYPE,OPTIONS', '-T', str(home)],
                       check=True, capture_output=True, text=True, timeout=5).stdout.strip()
print('Hosting filesystem:', mount, flush=True)
if len(mount.splitlines()) != 1 or len(mount.split()) < 4 or mount.split()[2] != 'ext4':
    raise SystemExit('Server preflight: supported ext4 hosting filesystem required.')
mod = runpy.run_path(sys.argv[1])
target, active = mod['_home_quota_mount'](home)
if not active:
    raise SystemExit('Server preflight: active user quota required on /home filesystem. Prepare storage separately; no mounts were changed.')
print('Server preflight: active user quota reported on', target, '(actual EDQUOT acceptance remains separate).')
PY
printf 'Server preflight: PASS (local managed server; public hosting acceptance remains pending).\n'
