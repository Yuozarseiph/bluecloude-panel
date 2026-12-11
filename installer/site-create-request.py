#!/usr/bin/python3
"""One fixed, bounded operation on the dedicated systemd Unix socket.
The caller is the trusted panel API service; never accept command lines or paths.
"""
import os
import re
import signal
import subprocess
import sys

ROOT = '/opt/hosting-panel/current/hosting-tools'
RELEASE = '0.5.23'
LABEL = re.compile(rb'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?')


def valid(raw):
    return (3 <= len(raw) <= 253 and raw.endswith(b'.test') and
            all(LABEL.fullmatch(label) for label in raw.split(b'.')))


def main():
    # A slow local client cannot occupy the privileged worker indefinitely.
    signal.alarm(5)
    line = sys.stdin.buffer.readline(255)
    signal.alarm(0)
    if not line.endswith(b'\n') or not valid(line[:-1]):
        return 'invalid'
    domain = line[:-1].decode('ascii')
    with open('/etc/hosting-panel/phase0-installed', encoding='ascii') as version:
        if version.read(32).strip() != RELEASE:
            return 'failed'
    with open('/etc/hosting-panel/panel-domain', encoding='ascii') as reserved:
        panel = reserved.read(256).strip()
        if not valid(panel.encode('ascii')) or domain == panel or domain.endswith('.' + panel):
            return 'conflict'
    # Existing paths are never overwritten, even if a previous operation failed.
    if any(os.path.lexists(p) for p in (
        '/etc/hosting-panel/preview-sites/' + domain + '.conf',
        '/var/lib/bluecloude-preview-sites/' + domain,
    )):
        return 'conflict'
    env = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LC_ALL': 'C', 'HOME': '/root'}
    proc = subprocess.Popen(['/bin/bash', ROOT + '/installer/preview-sites.sh', 'create', domain],
                            stdin=subprocess.DEVNULL, stdout=sys.stderr, stderr=sys.stderr,
                            cwd='/', env=env, start_new_session=True)
    try:
        status = proc.wait(timeout=90)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        return 'failed'
    return 'ok' if status == 0 else 'failed'


if __name__ == '__main__':
    if os.geteuid() != 0:
        sys.exit(1)
    try:
        result = main()
    except Exception:
        print('Site creation helper failed.', file=sys.stderr)
        result = 'failed'
    print(result, flush=True)
