#!/usr/bin/python3
"""Bounded admin-only static bundle publication. No shell, user-selected OS paths,
PHP, symlinks, archive permissions, or arbitrary configuration are accepted."""
import ctypes
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import zipfile

RELEASE = '0.5.5'
BASE = Path('/etc/hosting-panel')
DOCS = Path('/var/lib/bluecloude-preview-sites')
BACKUPS = DOCS / '.bluecloude-backups'
MAX_ARCHIVE = 8 * 1024**2
MAX_FILE = 8 * 1024**2
MAX_TOTAL = 32 * 1024**2
MAX_ENTRIES = 256
MAX_NODES = 1024
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
COMPONENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')
EXTENSIONS = {'.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.svg', '.woff', '.woff2', '.txt'}


class Invalid(Exception):
    pass


class Conflict(Exception):
    pass


def valid_domain(domain):
    return len(domain) <= 253 and domain.endswith('.test') and all(LABEL.fullmatch(s) for s in domain.split('.'))


def parts(name, directory=False):
    if directory:
        name = name.removesuffix('/')
    segments = name.split('/')
    if len(segments) > 8 or len(name) > 240 or not all(COMPONENT.fullmatch(s) for s in segments):
        raise Invalid('unsafe archive path')
    if not directory and Path(segments[-1]).suffix not in EXTENSIONS:
        raise Invalid('unsupported extension')
    return segments


def require_path(path, directory, mode, owner=0):
    info = path.lstat()
    if (info.st_uid != owner or info.st_gid != (0 if owner == 0 else os.getgid()) or
            stat.S_IMODE(info.st_mode) != mode or
            not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise Conflict('unexpected filesystem object')
    return info


def manifest(root, owner=0):
    require_path(root, True, 0o755, owner)
    files = []
    total = nodes = 0
    seen = set()
    def walk(directory):
        nonlocal total, nodes
        for path in sorted(directory.iterdir()):
            nodes += 1
            if nodes > MAX_NODES:
                raise Conflict('too many filesystem objects')
            name = path.relative_to(root).as_posix()
            info = path.lstat()
            is_dir = stat.S_ISDIR(info.st_mode)
            parts(name, is_dir)
            if name.casefold() in seen:
                raise Conflict('ambiguous file names')
            seen.add(name.casefold())
            require_path(path, is_dir, 0o755 if is_dir else 0o644, owner)
            if is_dir:
                walk(path)
            else:
                total += info.st_size
                if info.st_size > MAX_FILE or total > MAX_TOTAL or len(files) >= MAX_ENTRIES:
                    raise Conflict('existing content exceeds pilot limits')
                files.append({'path': name, 'size': info.st_size})
    walk(root)
    if not any(x['path'] == 'index.html' and x['size'] > 0 for x in files):
        raise Conflict('missing nonempty index.html')
    return {'files': files, 'total_bytes': total}


def unpack(data, root, owner=0):
    if not 0 < len(data) <= MAX_ARCHIVE:
        raise Invalid('archive size')
    # root is freshly created under a private, root-owned backup directory.
    # No extraction of metadata, links or special files, and no extractall().
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        if not 0 < len(entries) <= MAX_ENTRIES:
            raise Invalid('archive entry count')
        explicit, known = set(), {}
        total = 0
        for item in entries:
            directory = item.is_dir()
            if item.orig_filename != item.filename or item.flag_bits & 1:
                raise Invalid('encrypted or truncated name')
            segments = parts(item.filename, directory)
            typ = stat.S_IFMT(item.external_attr >> 16)
            if typ not in (0, stat.S_IFDIR if directory else stat.S_IFREG):
                raise Invalid('special file or symlink')
            if item.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                raise Invalid('unsupported compression')
            name = '/'.join(segments)
            if name.casefold() in explicit:
                raise Invalid('duplicate name')
            explicit.add(name.casefold())
            for i in range(1, len(segments)+1):
                prefix = '/'.join(segments[:i])
                key = prefix.casefold()
                expected = (prefix, i < len(segments) or directory)
                if key in known and known[key] != expected:
                    raise Invalid('path collision')
                known[key] = expected
                if len(known) > MAX_NODES:
                    raise Invalid('too many paths')
            total += item.file_size
            if item.file_size > MAX_FILE or total > MAX_TOTAL or (directory and item.file_size):
                raise Invalid('uncompressed size limit')
        if known.get('index.html') != ('index.html', False):
            raise Invalid('root index.html required')
        for item in entries:
            directory = item.is_dir()
            target = root.joinpath(*parts(item.filename, directory))
            if directory:
                target.mkdir(mode=0o755, parents=True, exist_ok=True)
                continue
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            count = 0
            with archive.open(item) as source, target.open('xb') as dest:
                while chunk := source.read(65536):
                    count += len(chunk)
                    if count > item.file_size or count > MAX_FILE:
                        raise Invalid('invalid expanded size')
                    dest.write(chunk)
                if count != item.file_size:
                    raise Invalid('truncated archive')
                dest.flush()
                os.fsync(dest.fileno())
    return manifest(root, owner)


def exchange(a, b):
    # Linux RENAME_EXCHANGE: no interval with a missing document root.
    libc = ctypes.CDLL(None, use_errno=True)
    rename = libc.renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def verify(domain, site):
    expected = (site / 'index.html').read_bytes()
    for scheme, port in [('http', 8080), ('https', 8444)]:
        cmd = ['/usr/bin/curl', '--noproxy', '*', '-fsS', '--max-time', '4', '--max-filesize', str(MAX_FILE),
               '--resolve', f'{domain}:{port}:127.0.0.1']
        if scheme == 'https':
            cmd += ['--cacert', str(BASE / 'preview-tls' / domain / 'cert.pem')]
        cmd += [f'{scheme}://{domain}:{port}/']
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5, check=True,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, cwd='/')
        if result.stdout != expected:
            raise Conflict('served content mismatch')


def publish(site, backup, pending, data, check, owner=0):
    manifest(site, owner)
    if os.path.lexists(backup):
        manifest(backup, owner)
    if os.path.lexists(pending):
        raise Conflict('interrupted operation requires operator review')
    if shutil.disk_usage(site.parent).free < MAX_TOTAL + 64 * 1024**2:
        raise Conflict("insufficient disk reserve")
    pending.mkdir(mode=0o755)
    swapped = committed = False
    try:
        unpack(data, pending, owner)
        exchange(pending, site)
        swapped = True
        check()
        if os.path.lexists(backup):
            exchange(pending, backup)
            committed = True
            shutil.rmtree(pending)
        else:
            pending.rename(backup)
            committed = True
    except BaseException:
        if swapped and not committed:
            # If exchange fails, leave both trees for the operator; never erase
            # the only old copy or claim a successful rollback.
            exchange(pending, site)
        if not committed and os.path.lexists(pending):
            shutil.rmtree(pending)
        raise


def restore(site, backup, pending, check, owner=0):
    if os.path.lexists(pending) or not os.path.lexists(backup):
        raise Conflict('no usable rollback snapshot')
    manifest(site, owner)
    manifest(backup, owner)
    exchange(site, backup)
    try:
        check()
    except BaseException:
        exchange(site, backup)
        raise


def main():
    signal.alarm(20)
    raw = sys.stdin.buffer.readline(512)
    if not raw.endswith(b'\n'):
        raise Invalid('invalid header')
    try:
        op, domain, n = raw.decode('ascii').strip().split(' ')
        size = int(n)
    except (ValueError, UnicodeError) as err:
        raise Invalid('invalid header') from err
    if (op not in {'list', 'publish', 'restore'} or not valid_domain(domain) or
            not (0 < size <= MAX_ARCHIVE if op == 'publish' else size == 0)):
        raise Invalid('invalid operation')
    data = sys.stdin.buffer.read(size)
    signal.alarm(0)
    if len(data) != size:
        raise Invalid('truncated request')
    require_path(BASE, True, 0o755)
    require_path(BASE / 'phase0-installed', False, 0o644)
    if (BASE / 'phase0-installed').read_text().strip() != RELEASE:
        raise Conflict('release mismatch')
    require_path(BASE / 'panel-domain', False, 0o644)
    panel = (BASE / 'panel-domain').read_text().strip()
    if not valid_domain(panel) or domain == panel or domain.endswith('.' + panel):
        raise Conflict('reserved domain')
    require_path(DOCS, True, 0o755)
    require_path(BACKUPS, True, 0o700)
    fd = os.open('/run/lock/bluecloude-preview-sites.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    with os.fdopen(fd, 'rb') as lock:
        info = os.fstat(fd)
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o022:
            raise Conflict('unsafe hosting lock')
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as err:
            raise Conflict('hosting operation busy') from err
        for directory in ('preview-sites', 'preview-tls-conf'):
            require_path(BASE / directory, True, 0o755)
            require_path(BASE / directory / (domain + '.conf'), False, 0o644)
        site, backup = DOCS / domain, BACKUPS / domain
        pending = BACKUPS / ('.pending-' + hashlib.sha256(domain.encode()).hexdigest())
        if os.path.lexists(pending):
            raise Conflict('interrupted publication; operator review required')
        if op == 'publish':
            publish(site, backup, pending, data, lambda: verify(domain, site))
        elif op == 'restore':
            restore(site, backup, pending, lambda: verify(domain, site))
        result = manifest(site)
        result['backup_available'] = os.path.lexists(backup)
        result['status'] = 'ok'
        print(f'Static bundle {op}: {domain}', file=sys.stderr)
        return result


if __name__ == '__main__':
    if os.geteuid() != 0:
        sys.exit(1)
    try:
        result = main()
    except (Invalid, zipfile.BadZipFile, NotImplementedError, UnicodeError, RuntimeError) as err:
        print(f'Static bundle rejected: {type(err).__name__}', file=sys.stderr)
        result = {'status': 'invalid_archive'}
    except Conflict as err:
        print(f'Static bundle conflict: {err}', file=sys.stderr)
        result = {'status': 'hosting_conflict'}
    except Exception as err:
        print(f'Static bundle failed: {type(err).__name__}', file=sys.stderr)
        result = {'status': 'hosting_result_unknown'}
    print(json.dumps(result, separators=(',', ':')), flush=True)
