#!/usr/bin/env python3
"""Actual account filesystem quota acceptance, not an accounting simulation.
Requires an operator-prepared user-quota-enabled hosting filesystem. Does not
install packages, remount filesystems, or modify quotas outside the new QA account.
Exit 77 means a preflight prerequisite is unavailable, never a successful test.
"""
import argparse
import ctypes
import errno
import importlib.util
import os
import pathlib
import runpy
import shutil
import stat
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
MIB = 1024 * 1024
DISK_MIB = 64
INODES = 500


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'installer' / (name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def preflight(path, applier):
    mount = subprocess.run(['/usr/bin/findmnt', '-no', 'TARGET,FSTYPE', '-T', str(path)],
                           capture_output=True, text=True, timeout=5, check=False)
    if mount.returncode or len(mount.stdout.splitlines()) != 1:
        return 'Unable to identify the hosting filesystem.'
    print('Hosting filesystem: ' + mount.stdout.strip(), flush=True)
    if not shutil.which('setquota') or not shutil.which('quotaon'):
        return 'Linux quota tools missing (install the quota package on the disposable VM).'
    target, active = applier._home_quota_mount(path)
    print(f'Hosting filesystem mount: {target or "unknown"}; recognized active user quota: {active}', flush=True)
    if not active:
        return 'Hosting mount does not report active user quota; prepare a dedicated supported filesystem.'
    v = os.statvfs(path)
    if v.f_bavail * v.f_frsize < 128 * MIB or v.f_favail < 1024:
        return 'Insufficient free blocks/inodes for the bounded disposable probe.'
    return None


def deny_unless_edquot(exc):
    if exc.errno != errno.EDQUOT:
        raise exc


def disk_probe(limit=DISK_MIB, minimum=DISK_MIB-6):
    total = 0
    denied = False
    fd = os.open('disk.bin', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_SYNC, 0o600)
    try:
        chunk = b'\xa5' * MIB
        try:
            for _ in range(limit + 1):
                n = os.write(fd, chunk)
                total += n
                os.fsync(fd)
                if n != len(chunk):
                    # A partial write may precede EDQUOT; demand the actual errno.
                    os.write(fd, chunk[:4096])
                    os.fsync(fd)
            # Never regard a mere short write or reaching the safety cap as proof.
        except OSError as exc:
            deny_unless_edquot(exc)
            denied = True
        if not denied or total < minimum * MIB or total > limit * MIB:
            raise AssertionError(f'Disk EDQUOT not proven near hard limit (bytes written={total}, denied={denied}).')
    finally:
        try:
            os.close(fd)
        finally:
            os.unlink('disk.bin')
    print(f'PASS: kernel returned EDQUOT for real allocated disk writes ({total} bytes).', flush=True)


def inode_probe(limit=INODES, minimum=INODES-20):
    count = 0
    denied = False
    try:
        for i in range(limit + 1):
            try:
                fd = os.open(f'i-{i}', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except OSError as exc:
                deny_unless_edquot(exc)
                denied = True
                break
            os.close(fd)
            count += 1
        if not denied or not minimum <= count <= limit:
            raise AssertionError(f'Inode EDQUOT not proven near hard limit (created={count}, denied={denied}).')
    finally:
        for i in range(count):
            os.unlink(f'i-{i}')
    print(f'PASS: kernel returned EDQUOT for actual inode allocation ({count} files).', flush=True)


def drop_identity(uid, gid):
    os.setgroups([])
    os.setresgid(gid, gid, gid)
    os.setresuid(uid, uid, uid)
    if os.getresuid() != (uid,)*3 or os.getresgid() != (gid,)*3 or os.getgroups():
        raise RuntimeError('Permanent QA tenant identity drop failed.')
    # Linux capability ABI v3: effective and permitted must both be empty.
    class Header(ctypes.Structure):
        _fields_ = [('version', ctypes.c_uint32), ('pid', ctypes.c_int)]
    class Data(ctypes.Structure):
        _fields_ = [('effective', ctypes.c_uint32), ('permitted', ctypes.c_uint32), ('inheritable', ctypes.c_uint32)]
    header, data = Header(0x20080522, 0), (Data * 2)()
    if ctypes.CDLL(None, use_errno=True).capget(ctypes.byref(header), ctypes.byref(data)) != 0 or any(d.effective or d.permitted for d in data):
        raise RuntimeError('QA writer has unexpected Linux capabilities.')


def tenant_probe(home, uid, gid, tag):
    # Parent validated the fresh reservation; pin the directory and chroot before
    # any tenant writes. The child never runs as root while touching probe data.
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        st = os.fstat(fd)
        if st.st_uid != 0 or st.st_gid != gid or stat.S_IMODE(st.st_mode) != 0o750 or uid < 1000:
            raise RuntimeError('Unexpected fixture home boundary.')
        os.fchdir(fd)
        os.chroot('.')
        os.chdir('/')
        drop_identity(uid, gid)
    finally:
        os.close(fd)
    pub = os.open('/public_html', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        pst = os.fstat(pub)
        if pst.st_dev != st.st_dev or pst.st_uid != uid or pst.st_gid != gid:
            raise RuntimeError('Unexpected QA public_html boundary.')
        os.fchdir(pub)
        name = '.qa-quota-' + tag
        os.mkdir(name, 0o700)
        try:
            probe = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            try:
                os.fchdir(probe)
                disk_probe()
                inode_probe()
                # Verify freeing quota permits a subsequent real write.
                with open('recovery.bin', 'xb') as f:
                    f.write(b'quota-released')
                    f.flush()
                    os.fsync(f.fileno())
                os.unlink('recovery.bin')
                print('PASS: allocation succeeds again after deleting disposable probe files.', flush=True)
            finally:
                os.fchdir(pub)
                os.close(probe)
        finally:
            os.rmdir(name)
    finally:
        os.close(pub)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--disposable', action='store_true', required=True)
    parser.parse_args()
    fixtures = runpy.run_path(str(HERE / 'qa-hosting-fixture.py'))
    fixtures['require_disposable_revision']()
    applier = load('apply-account-limits')
    reason = preflight(pathlib.Path('/home'), applier)
    if reason:
        print('BLOCKED: ' + reason, flush=True)
        return 77
    scanner = load('check-account-storage')
    with fixtures['disposable_fixture']() as f:
        user = f.identity()
        # Check the actual account mount again (never rely on /home alone).
        reason = preflight(f.home, applier)
        if reason:
            raise RuntimeError(reason)
        q = scanner.kernel_quota_record(f.home, user.pw_uid)
        if (q.valid & 15 != 15 or q.bhard != DISK_MIB*1024 or q.bsoft != q.bhard
                or q.ihard != INODES or q.isoft != q.ihard):
            raise AssertionError('The newly provisioned account kernel limits do not match its assigned quota.')
        if q.space > 4*MIB or q.inodes > 16:
            raise AssertionError('New UID already has unexpected quota usage; refusing to write.')
        usage = f.files('GET', 'usage')
        if (usage.get('kernel_quota_enforced') is not True or usage.get('disk_quota_bytes') != DISK_MIB*MIB
                or usage.get('inode_quota') != INODES):
            raise AssertionError('Live API does not verify the matching kernel quota.')
        print('PASS: exact kernel soft/hard block and inode limits match live account API.', flush=True)
        # fork into a fresh Python process with no inherited application socket
        # or directory FDs. Code is fixed; only the validated synthetic identity
        # is passed, never the administrator credentials.
        code = ('import runpy,sys; m=runpy.run_path(sys.argv[1]); '
                'm["tenant_probe"](sys.argv[2],int(sys.argv[3]),int(sys.argv[4]),sys.argv[5])')
        subprocess.run([sys.executable, '-I', '-B', '-c', code, str(pathlib.Path(__file__).resolve()),
                        str(f.home), str(user.pw_uid), str(user.pw_gid), f.tag],
                       check=True, timeout=120, stdin=subprocess.DEVNULL, close_fds=True)
        after = scanner.kernel_quota_record(f.home, user.pw_uid)
        if after.valid & 15 != 15 or after.space > q.space + MIB or after.inodes != q.inodes:
            raise AssertionError('Kernel quota usage did not return to the fresh account baseline.')
        print('PASS: kernel inode and disk usage released after probe cleanup.', flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
