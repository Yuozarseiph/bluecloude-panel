#!/usr/bin/python3
"""Bounded authorization-gated static bundle publication and file management. No shell, user-selected OS paths,
PHP, symlinks, archive permissions, or executable server configuration are accepted."""
import base64
import binascii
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
import tempfile
import time
import zipfile

RELEASE = '0.7.0'
BASE = Path('/etc/hosting-panel')
DOCS = Path('/var/lib/bluecloude-preview-sites')
BACKUPS = DOCS / '.bluecloude-backups'
LOCK = Path('/run/lock/bluecloude-preview-sites.lock')
MAX_ARCHIVE = 8 * 1024**2
MAX_FILE = 8 * 1024**2
MAX_TOTAL = 32 * 1024**2
MAX_ENTRIES = 256
MAX_NODES = 1024
MAX_EDIT_FILE = 1024**2
MAX_COMMAND = 1500 * 1024
MAX_READ_COMMAND = 8192
MAX_BATCH = 16
LABEL = re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
COMPONENT = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,99}\Z')
LEGACY_HIDDEN_FILES = {'.htaccess', '.gitignore', '.editorconfig', '.user.ini'}
HIDDEN_COMPONENT = re.compile(r'[.][A-Za-z0-9][A-Za-z0-9._-]{0,98}\Z')
PHP_SUFFIX = re.compile(r'[.](?:php[0-9]*|phtml|pht|phar|phps)$', re.I)
EXTENSIONS = {'.html', '.css', '.js', '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.svg', '.woff', '.woff2', '.txt'}


class Invalid(Exception):
    pass


class Conflict(Exception):
    pass


def valid_domain(domain):
    return len(domain) <= 253 and domain.endswith('.test') and all(LABEL.fullmatch(s) for s in domain.split('.'))


def hidden_path(name):
    return any(s.startswith('.') for s in name.split('/'))


def parts(name, directory=False):
    if directory:
        name = name.removesuffix('/')
    segments = name.split('/')
    if len(segments) > 8 or len(name) > 240 or not all(COMPONENT.fullmatch(s) or HIDDEN_COMPONENT.fullmatch(s) for s in segments):
        raise Invalid('unsafe archive path')
    if not directory and (PHP_SUFFIX.search(segments[-1]) or (not hidden_path(name) and Path(segments[-1]).suffix not in EXTENSIONS)):
        raise Invalid('unsupported extension')
    return segments


def require_path(path, directory, mode, owner=0):
    info = path.lstat()
    if (info.st_uid != owner or info.st_gid != (0 if owner == 0 else os.getgid()) or
            stat.S_IMODE(info.st_mode) != mode or
            not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)):
        raise Conflict('unexpected filesystem object')
    return info


def content_mode(name, directory):
    if hidden_path(name):
        return 0o700 if directory else 0o600
    return 0o755 if directory else 0o644


def normalize_stage(root):
    # Only called on private, freshly constructed trees (never the live tree).
    # No links, special files, or archive-supplied modes are trusted.
    for directory, dirs, files in os.walk(root, followlinks=False):
        for entry in dirs + files:
            path = Path(directory) / entry
            name = path.relative_to(root).as_posix()
            info = path.lstat()
            is_dir = stat.S_ISDIR(info.st_mode)
            if not is_dir and not (stat.S_ISREG(info.st_mode) and info.st_nlink == 1):
                raise Conflict('unexpected staged filesystem object')
            parts(name, is_dir)
            path.chmod(content_mode(name, is_dir))


def manifest(root, owner=0, require_index=True):
    require_path(root, True, 0o755, owner)
    files, directories = [], []
    digest = hashlib.sha256()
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
            mode = content_mode(name, is_dir)
            # Accept exact legacy metadata in existing sites and rollback trees.
            # A subsequent staged edit tightens it to 0600; no new secret may
            # be admitted with public permissions.
            if not is_dir and path.name in LEGACY_HIDDEN_FILES and not any(s.startswith('.') for s in name.split('/')[:-1]) and stat.S_IMODE(info.st_mode) == 0o644:
                mode = 0o644
            require_path(path, is_dir, mode, owner)
            digest.update(json.dumps([name, is_dir, info.st_size if not is_dir else 0], separators=(',', ':')).encode() + b"\n")
            if is_dir:
                directories.append(name)
                walk(path)
            else:
                total += info.st_size
                if info.st_size > MAX_FILE or total > MAX_TOTAL or len(files) >= MAX_ENTRIES:
                    raise Conflict('existing content exceeds pilot limits')
                with path.open('rb') as src:
                    digest.update(hashlib.file_digest(src, 'sha256').digest())
                files.append({'path': name, 'size': info.st_size})
    walk(root)
    if require_index and not any(x['path'] == 'index.html' and x['size'] > 0 for x in files):
        raise Conflict('missing nonempty index.html')
    return {'files': files, 'directories': directories, 'total_bytes': total, 'revision': digest.hexdigest()}


def unpack(data, root, owner=0, require_index=True):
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
        if require_index and known.get('index.html') != ('index.html', False):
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
    normalize_stage(root)
    return manifest(root, owner, require_index)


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


def change_tree(site, backup, pending, prepare, check, owner=0):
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
        prepare(pending)
        normalize_stage(pending)
        manifest(pending, owner)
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


def publish(site, backup, pending, data, check, owner=0):
    change_tree(site, backup, pending, lambda root: unpack(data, root, owner), check, owner)


def command(data, current, reading=False):
    try:
        obj = json.loads(data)
    except (ValueError, UnicodeError) as err:
        raise Invalid('invalid command JSON') from err
    if not isinstance(obj, dict) or not all(isinstance(v, str) for v in obj.values()):
        raise Invalid('invalid command fields')
    action = obj.get('action')
    fields = {'revision', 'action', 'path'}
    extra = {'read': set(), 'mkdir': set(), 'delete': set(), 'create': {'content'},
             'replace': {'content'}, 'move': {'destination'}, 'copy': {'destination'}, 'extract': {'content'}}
    if action not in extra or set(obj) != fields | extra[action] or reading != (action == 'read'):
        raise Invalid('unknown command')
    if obj['revision'] != current['revision']:
        raise Conflict('stale file inventory; refresh before retrying')
    files = {f['path']: f['size'] for f in current['files']}
    dirs = set(current['directories'])
    path = obj['path']
    # Path components are validated independently of existence; no dot paths,
    # absolute names, backslashes, traversal or special objects.
    is_dir = action in ('mkdir', 'extract') or path in dirs
    if path.endswith('/'):
        raise Invalid('noncanonical path')
    if action != 'extract' or path:
        parts(path, is_dir)
    if action == 'extract' and path and path not in dirs:
        raise Conflict('extraction folder not found')
    if action in ('read', 'replace') and path not in files:
        raise Conflict('file not found')
    if action in ('delete', 'move', 'copy') and path not in files and path not in dirs:
        raise Conflict('source not found')
    if action == 'read' and files[path] > MAX_FILE:
        raise Invalid('individual file download limit')
    if action in ('create', 'mkdir') and (path in files or path in dirs):
        raise Conflict('destination exists')
    if action in ('create', 'mkdir', 'move', 'copy'):
        dest = obj.get('destination', path)
        if dest.endswith('/'):
            raise Invalid('noncanonical destination')
        parts(dest, is_dir)
        if action in ('move', 'copy') and hidden_path(path) and not hidden_path(dest):
            raise Invalid('hidden content cannot be moved or copied to a public path')
        if dest in files or dest in dirs or dest.startswith(path + '/') and action in ('move', 'copy'):
            raise Conflict('destination exists or is within source')
        parent = dest.rpartition('/')[0]
        if parent and parent not in dirs:
            raise Conflict('parent directory not found')
    if action in ('create', 'replace', 'extract'):
        try:
            content = base64.b64decode(obj['content'], validate=True)
        except (ValueError, binascii.Error) as err:
            raise Invalid('invalid file content') from err
        if len(content) > MAX_EDIT_FILE:
            raise Invalid('individual file size limit')
        obj['decoded'] = content
    # The canonical root index is mandatory; never delete or move it.
    if path == 'index.html' and action in ('delete', 'move'):
        raise Invalid('root index cannot be removed')
    return obj


def apply_command(root, obj, owner):
    action, path = obj['action'], obj['path']
    target = root.joinpath(*path.split('/'))
    if action == 'mkdir':
        target.mkdir(mode=0o755)
    elif action in ('create', 'replace'):
        with target.open('xb' if action == 'create' else 'wb') as out:
            out.write(obj['decoded'])
            out.flush()
            os.fsync(out.fileno())
    elif action == 'delete':
        if target.is_dir():
            shutil.rmtree(target)
        else:
            target.unlink()
    elif action in ('move', 'copy'):
        dest = root.joinpath(*obj['destination'].split('/'))
        if action == 'move':
            target.rename(dest)
        elif target.is_dir():
            shutil.copytree(target, dest)
        else:
            shutil.copyfile(target, dest)
    elif action == 'extract':
        # Extract to a private temporary directory, never directly into the
        # live tree. Existing directories can be merged, files cannot be overwritten.
        with tempfile.TemporaryDirectory(prefix='.extract-', dir=root.parent) as temp:
            fragment = Path(temp) / 'files'
            fragment.mkdir(mode=0o755)
            unpack(obj['decoded'], fragment, owner, require_index=False)
            def merge(src, dest):
                for item in src.iterdir():
                    out = dest / item.name
                    if item.is_dir() and out.is_dir():
                        merge(item, out)
                    elif os.path.lexists(out):
                        raise Conflict('archive destination exists')
                    else:
                        item.rename(out)
            merge(fragment, target)


def edit(site, backup, pending, data, check, owner=0):
    current = manifest(site, owner)
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeError) as err:
        raise Invalid('invalid command JSON') from err
    if isinstance(payload, dict) and payload.get('action') == 'batch':
        if set(payload) != {'action', 'revision', 'commands'} or not isinstance(payload['commands'], list) or not 1 <= len(payload['commands']) <= MAX_BATCH:
            raise Invalid('invalid batch')
        if payload['revision'] != current['revision']:
            raise Conflict('stale file inventory; refresh before retrying')
        commands = payload['commands']
        if not all(isinstance(item, dict) and 'revision' not in item and item.get('action') != 'extract' for item in commands):
            raise Invalid('invalid batch member')
    else:
        # Legacy single command remains supported.
        commands = None
        single = command(data, current)
    def prepare(root):
        shutil.copytree(site, root, dirs_exist_ok=True)
        if commands is None:
            apply_command(root, single, owner)
        else:
            # Validate each step against the staged tree, not the live tree.
            # A failing member discards the entire stage; one snapshot per batch.
            staged = current
            uploaded = 0
            for item in commands:
                obj = command(json.dumps(dict(item, revision=staged['revision'])).encode(), staged)
                uploaded += len(obj.get('decoded', b''))
                if uploaded > MAX_EDIT_FILE:
                    raise Invalid('batch upload size limit')
                apply_command(root, obj, owner)
                normalize_stage(root)
                staged = manifest(root, owner)
    change_tree(site, backup, pending, prepare, check, owner)


def read_file(site, data, owner=0):
    current = manifest(site, owner)
    try:
        payload = json.loads(data)
    except (ValueError, UnicodeError) as err:
        raise Invalid('invalid command JSON') from err
    if isinstance(payload, dict) and payload.get('action') == 'archive':
        paths = payload.get('paths')
        if set(payload) != {'action', 'paths', 'revision'} or not isinstance(paths, list) or not 1 <= len(paths) <= MAX_BATCH or not all(isinstance(p, str) for p in paths):
            raise Invalid('invalid archive selection')
        if payload['revision'] != current['revision']:
            raise Conflict('stale file inventory')
        names = {f['path'] for f in current['files']} | set(current['directories'])
        if any(p not in names and p != '' for p in paths) or ('' in paths and paths != ['']):
            raise Invalid('unknown archive path')
        chosen = sorted(n for n in names if any(p == '' or n == p or n.startswith(p + '/') for p in paths))
        if len(chosen) > MAX_ENTRIES:
            raise Invalid('archive export entry limit')
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            for name in chosen:
                archive.write(site.joinpath(*name.split('/')), arcname=name)
                if out.tell() > MAX_ARCHIVE:
                    raise Invalid('archive export size limit')
        content = out.getvalue()
        if len(content) > MAX_ARCHIVE:
            raise Invalid('archive export size limit')
    else:
        obj = command(data, current, reading=True)
        path = site.joinpath(*obj['path'].split('/'))
        with path.open('rb') as src:
            content = src.read(MAX_FILE + 1)
        if len(content) > MAX_FILE:
            raise Invalid('individual file download limit')
    current['content'] = base64.b64encode(content).decode('ascii')
    return current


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


def active_paths(domain):
    marker = DOCS / '.active-roots' / domain
    if not os.path.lexists(marker):
        return DOCS / domain, BACKUPS
    require_path(marker.parent, True, 0o755)
    info = require_path(marker, False, 0o644)
    if info.st_size > 300:
        raise Conflict('invalid active document root')
    value = marker.read_text(encoding='ascii')
    match = re.fullmatch(r'(bcacct-[1-9][0-9]{0,18}) ([a-z0-9][a-z0-9._/-]{0,252})\n', value)
    if not match:
        raise Conflict('invalid active document root')
    identity, relative = match.groups()
    segments = relative.split('/')
    if len(segments) > 8 or not all(re.fullmatch(r'[a-z0-9][a-z0-9._-]*', part) for part in segments):
        raise Conflict('unsafe active document root')
    mounted = DOCS / '.account-homes' / identity
    if subprocess.run(['/usr/bin/mountpoint', '-q', str(mounted)], check=False).returncode != 0:
        raise Conflict('account home mount unavailable')
    info = mounted.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o750:
        raise Conflict('unsafe account home')
    target = mounted
    for part in segments:
        target /= part
        require_path(target, True, 0o755)
    snapshots = mounted / '.bluecloude-backups'
    require_path(snapshots, True, 0o700)
    return target, snapshots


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
    if (op not in {'list', 'publish', 'restore', 'edit', 'read'} or not valid_domain(domain) or
            not (0 < size <= MAX_ARCHIVE if op == 'publish' else 0 < size <= MAX_COMMAND if op == 'edit' else 0 < size <= MAX_READ_COMMAND if op == 'read' else size == 0)):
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
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    with os.fdopen(fd, 'rb') as lock:
        info = os.fstat(fd)
        if info.st_uid != 0 or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o022:
            raise Conflict('unsafe hosting lock')
        for attempt in range(30 if op in {'list', 'read'} else 1):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as err:
                if op not in {'list', 'read'} or attempt == 29:
                    raise Conflict('hosting operation busy') from err
                time.sleep(0.1)
        if os.path.lexists(DOCS / '.root-batch-pending'):
            raise Conflict('document root recovery pending')
        for directory in ('preview-sites', 'preview-tls-conf'):
            require_path(BASE / directory, True, 0o755)
            require_path(BASE / directory / (domain + '.conf'), False, 0o644)
        if os.path.lexists(BASE / 'managed-domains' / domain):
            raise Conflict('native managed domain; use account home files')
        if any(b'fastcgi_pass unix:/run/bluecloude-php-bcacct-' in (BASE / folder / (domain + '.conf')).read_bytes() for folder in ('preview-sites', 'preview-tls-conf')):
            raise Conflict('dynamic site requires account Home File Manager')
        site, snapshots = active_paths(domain)
        backup = snapshots / domain
        pending = snapshots / ('.pending-' + hashlib.sha256(domain.encode()).hexdigest())
        if os.path.lexists(pending):
            raise Conflict('interrupted publication; operator review required')
        # Hold the same lock as ownership transfer until the operation finishes.
        print('ready', flush=True)
        signal.alarm(10)
        decision = sys.stdin.buffer.readline(16)
        signal.alarm(0)
        if decision != b'commit\n':
            raise Conflict('authorization not granted')
        if op == 'publish':
            publish(site, backup, pending, data, lambda: verify(domain, site))
        elif op == 'restore':
            restore(site, backup, pending, lambda: verify(domain, site))
        elif op == 'edit':
            edit(site, backup, pending, data, lambda: verify(domain, site))
        result = read_file(site, data) if op == 'read' else manifest(site)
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
