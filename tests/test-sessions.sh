#!/usr/bin/env bash
# Independent session and identity tests; no installation, service restarts or live DB writes.
set -Eeuo pipefail
[[ $EUID != 0 ]] || { echo 'Run as the regular SSH user, without sudo.' >&2; exit 1; }
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)
cd "$ROOT"
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    printf '[sessions] Source commit: %s\n' "$(git rev-parse HEAD)"
fi
for tool in go gcc python3; do command -v "$tool" >/dev/null || { echo "Missing test prerequisite: $tool" >&2; exit 1; }; done
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir -p "$work/panel-api/internal" "$work/panel-api/cmd"
cp -a -- panel-api/internal/storage panel-api/internal/auth panel-api/internal/api "$work/panel-api/internal/"
cp -a -- contracts panel-cli "$work/"
cp -a -- panel-api/cmd/panel-admin-bootstrap "$work/panel-api/cmd/"
cd "$work"
export GOTOOLCHAIN=go1.27.5 GOWORK=off GOFLAGS='' GOPROXY=https://proxy.golang.org GOSUMDB=sum.golang.org GOPRIVATE='' GONOSUMDB='' GONOPROXY=''
cat > go.mod <<'MOD'
module hosting-panel

go 1.27.5

require (
    modernc.org/sqlite v1.64.0
    golang.org/x/crypto v0.61.0
    golang.org/x/term v0.49.0
)
MOD
cat > panel-api/internal/storage/sqlite_driver_test.go <<'GO'
//go:build linux && sqlite_integration
package storage
import _ "modernc.org/sqlite"
GO
printf '\n[sessions] Resolve pinned test dependencies\n'
go version
[[ $(go env GOVERSION) == go1.27.5 ]]
go mod tidy
for pair in 'modernc.org/sqlite v1.64.0' 'golang.org/x/crypto v0.61.0' 'golang.org/x/term v0.49.0'; do
    read -r module version <<< "$pair"
    [[ $(go list -m -f '{{.Version}}' "$module") == "$version" ]] || { echo "Unexpected version of $module" >&2; exit 1; }
done
go mod verify
printf '\n[sessions] Storage, Argon2id, session and throttling integration tests\n'
CGO_ENABLED=0 go test -mod=readonly -count=1 -tags 'sqlite_integration phase1_auth' -v ./panel-api/internal/storage ./panel-api/internal/auth ./panel-api/internal/api ./panel-api/cmd/panel-admin-bootstrap
printf '\n[sessions] Race detector and static analysis\n'
CGO_ENABLED=1 go test -mod=readonly -race -count=1 -tags 'sqlite_integration phase1_auth' ./panel-api/internal/storage ./panel-api/internal/auth ./panel-api/internal/api ./panel-api/cmd/panel-admin-bootstrap
CGO_ENABLED=0 go vet -mod=readonly -tags 'sqlite_integration phase1_auth' ./panel-api/...
printf '\n[sessions] Operator CLI tests\n'
CGO_ENABLED=0 go test -mod=readonly -count=1 -v ./panel-cli/...
CGO_ENABLED=0 go vet -mod=readonly ./panel-cli/...
printf '\n[sessions] Build development-only bootstrap CLI\n'
CGO_ENABLED=0 go build -mod=readonly -tags phase1_auth -trimpath -o "$work/bootstrap" ./panel-api/cmd/panel-admin-bootstrap
printf '\n[sessions] CLI terminal safety and persistence (synthetic password)\n'
python3 - "$work/bootstrap" "$work/cli-state" <<'PY'
import errno, os, pty, select, sqlite3, subprocess, sys, termios, time
binary, directory = sys.argv[1:]
os.mkdir(directory, 0o700)
args = [binary, '--state-dir', directory, '--ensure']
p = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
assert p.returncode != 0 and b'interactive terminal required' in p.stderr
assert not os.path.exists(os.path.join(directory, 'panel.sqlite3'))
password = b'independent CLI fixture passphrase'
pid, fd = pty.fork()
if pid == 0:
    os.execv(binary, args)
output = bytearray()
deadline = time.monotonic() + 60
reaped = False
try:
    def read_more():
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not select.select([fd], [], [], remaining)[0]:
            raise TimeoutError('bootstrap CLI timed out')
        try:
            data = os.read(fd, 4096)
        except OSError as err:
            if err.errno == errno.EIO:
                return False
            raise
        if not data:
            return False
        output.extend(data)
        return True
    cursor = 0
    def await_prompt(prompt):
        global cursor
        while output.find(prompt, cursor) < 0:
            if not read_more():
                raise AssertionError('bootstrap exited before expected prompt')
        cursor = output.index(prompt, cursor) + len(prompt)
    def reply(prompt, value):
        await_prompt(prompt)
        while termios.tcgetattr(fd)[3] & termios.ECHO:
            if time.monotonic() > deadline:
                raise TimeoutError('terminal echo was not disabled')
            time.sleep(0.01)
        os.write(fd, value + b'\n')
    await_prompt(b'Administrator username [admin]: ')
    os.write(fd, b'!invalid\n')
    await_prompt(b'Administrator username [admin]: ')
    os.write(fd, b'AdMin\n')
    reply(b'New administrator password: ', b'short')
    reply(b'New administrator password: ', password)
    reply(b'Confirm password: ', b'mismatching fixture passphrase')
    reply(b'New administrator password: ', password)
    reply(b'Confirm password: ', password)
    while read_more():
        pass
    _, status = os.waitpid(pid, 0)
    reaped = True
    assert os.waitstatus_to_exitcode(status) == 0, 'bootstrap failed'
    assert b'Initial administrator created' in output
    assert password not in output and b'mismatching fixture passphrase' not in output, 'password was echoed'
    assert b'At least 15 characters' in output and b'passwords do not match' in output
    assert output.count(b'New administrator password: ') == 3
finally:
    os.close(fd)
    if not reaped:
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
path = os.path.join(directory, 'panel.sqlite3')
assert os.stat(path).st_mode & 0o777 == 0o600
with sqlite3.connect(path) as db:
    row = db.execute('SELECT login_name, password_hash, role, enabled FROM users').fetchall()
    assert len(row) == 1 and row[0][0] == 'admin' and row[0][2:] == ('admin', 1)
    assert row[0][1].startswith('$argon2id$v=19$m=65536,t=3,p=2$')
    assert password.decode() not in row[0][1]
    assert db.execute("SELECT count(*) FROM audit_events WHERE event_code='auth.bootstrap' AND outcome='success'").fetchone()[0] == 1
pid, fd = pty.fork()
if pid == 0:
    os.execv(binary, args)
repeat = bytearray()
try:
    deadline = time.monotonic() + 30
    while True:
        if not select.select([fd], [], [], max(0, deadline-time.monotonic()))[0]:
            raise TimeoutError('repeat bootstrap unexpectedly prompted or stalled')
        try: data = os.read(fd, 4096)
        except OSError as err:
            if err.errno == errno.EIO: break
            raise
        if not data: break
        repeat.extend(data)
    _, status = os.waitpid(pid, 0)
    pid = 0
    assert os.waitstatus_to_exitcode(status) == 0
    assert b'Existing enabled administrator retained.' in repeat
    assert b'password:' not in repeat.lower()
finally:
    os.close(fd)
    if pid:
        try: os.kill(pid, 9)
        except ProcessLookupError: pass
        os.waitpid(pid, 0)
print('CLI: invalid username/password retries, mismatch retry, hidden input, repeat setup preserves administrator, private DB and audit PASS')
PY
printf '\n[sessions] Test dependency manifest (not installed)\n'
cat go.mod
sha256sum go.sum
printf '\nPhase 1.1 session and HTTP authentication tests passed. No live panel files were changed.\n'
