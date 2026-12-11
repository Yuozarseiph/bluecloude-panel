#!/usr/bin/python3
"""One fixed, bounded account provisioning or cgroup limit operation on the
dedicated systemd Unix socket. Caller is the trusted panel API service.
"""
import json
import os
import signal
import subprocess
import sys

ROOT = "/opt/hosting-panel/current/hosting-tools"


def respond(payload: dict) -> None:
    print(json.dumps(payload), flush=True)


def run_tool(script: str, args: list[str]) -> subprocess.CompletedProcess:
    env = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C", "HOME": "/root"}
    return subprocess.run(
        ["/usr/bin/python3", "-I", ROOT + "/installer/" + script] + args,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        cwd="/",
        env=env,
        timeout=30,
    )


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
    if (
        action not in ("provision", "limits", "remove_limits")
        or not isinstance(account_id, int)
        or isinstance(account_id, bool)
        or account_id < 1
        or account_id > 999999999
    ):
        respond({"status": "error", "error": "invalid_request"})
        return

    aid = str(account_id)
    if action == "provision":
        home_res = run_tool("provision-hosting-home.py", [aid])
        if home_res.returncode != 0:
            print(home_res.stderr, file=sys.stderr)
            respond({"status": "error", "error": "home_provision_failed"})
            return
        lim_res = run_tool("apply-account-limits.py", [aid])
        if lim_res.returncode != 0:
            print(lim_res.stderr, file=sys.stderr)
            respond({"status": "error", "error": "limits_apply_failed"})
            return
        respond({"status": "ok", "action": "provision", "account_id": account_id})
        return

    if action == "limits":
        lim_res = run_tool("apply-account-limits.py", [aid])
        if lim_res.returncode != 0:
            print(lim_res.stderr, file=sys.stderr)
            respond({"status": "error", "error": "limits_apply_failed"})
            return
        respond({"status": "ok", "action": "limits", "account_id": account_id})
        return

    rm_res = run_tool("apply-account-limits.py", [aid, "--remove"])
    if rm_res.returncode != 0:
        print(rm_res.stderr, file=sys.stderr)
        respond({"status": "error", "error": "limits_remove_failed"})
        return
    respond({"status": "ok", "action": "remove_limits", "account_id": account_id})


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit(1)
    try:
        main()
    except Exception as exc:
        print(f"Account helper failed: {exc}", file=sys.stderr)
        respond({"status": "error", "error": "account_helper_failed"})
