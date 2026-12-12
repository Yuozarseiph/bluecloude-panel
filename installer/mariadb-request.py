#!/usr/bin/python3
"""One fixed, bounded MariaDB operation on the dedicated systemd Unix socket.
The caller is the trusted panel API service; never accept raw SQL or shell commands.
"""
import json
import os
import re
import signal
import subprocess
import sys

ROOT = "/opt/hosting-panel/current/hosting-tools"
SUFFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_]{0,19}$")


def respond(payload: dict) -> None:
    print(json.dumps(payload), flush=True)


def main() -> None:
    signal.alarm(5)
    raw = sys.stdin.buffer.readline(512)
    signal.alarm(0)
    if not raw.endswith(b"\n"):
        respond({"status": "error", "error": "invalid_request"})
        return
    req = json.loads(raw[:-1].decode("utf-8"))
    if not isinstance(req, dict):
        respond({"status": "error", "error": "invalid_request"})
        return
    action = req.get("action")
    account_id = req.get("account_id")
    suffix = req.get("suffix", "")
    if (
        action not in ("create", "drop", "rotate", "sizes", "export")
        or not isinstance(account_id, int)
        or isinstance(account_id, bool)
    ):
        respond({"status": "error", "error": "invalid_request"})
        return
    if action == "sizes":
        if account_id < 0 or account_id > 999999999:
            respond({"status": "error", "error": "invalid_request"})
            return
        cmd_args = [action, str(account_id)]
    else:
        if (
            account_id < 1
            or account_id > 999999999
            or not isinstance(suffix, str)
            or not SUFFIX_RE.match(suffix)
            or len(f"bc_{account_id}_{suffix}") > 32
        ):
            respond({"status": "error", "error": "invalid_request"})
            return
        cmd_args = [action, str(account_id), suffix, "--skip-quota"]

    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root"}
    cmd = ["/usr/bin/python3", "-I", ROOT + "/installer/manage-mariadb.py"] + cmd_args
    res = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, cwd="/", env=env, timeout=60 if action == "export" else 20)
    if res.returncode != 0:
        respond({"status": "error", "error": "mariadb_operation_failed"})
        return
    data = json.loads(res.stdout)
    data["status"] = "ok"
    respond(data)


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit(1)
    try:
        main()
    except Exception:
        print("MariaDB helper failed.", file=sys.stderr)
        respond({"status": "error", "error": "mariadb_operation_failed"})
