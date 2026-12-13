#!/usr/bin/python3
"""One fixed, bounded account provisioning or cgroup limit operation on the
dedicated systemd Unix socket. Caller is the trusted panel API service.
"""
import json
import os
import signal
import stat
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
        timeout=95 if script in ("managed-domain-request.py", "manage-backups.py", "terminate-hosting-account.py") else 30,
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
        action not in ("provision", "limits", "remove_limits", "enable_php", "managed_domain", "php_settings", "php_reload", "backup_list", "backup_create", "backup_restore", "backup_delete", "backup_download", "terminate")
        or not isinstance(account_id, int)
        or isinstance(account_id, bool)
        or account_id < 1
        or account_id > 999999999
    ):
        respond({"status": "error", "error": "invalid_request"})
        return

    aid = str(account_id)
    if action == "terminate":
        res = run_tool("terminate-hosting-account.py", [aid])
        if res.returncode != 0:
            print(res.stderr, file=sys.stderr)
            respond({"status": "error", "error": "account_terminate_failed"})
            return
        respond({"status": "ok", "action": "terminate", "account_id": account_id})
        return
    if action == "backup_download":
        bid = req.get("backup_id")
        if not isinstance(bid, str) or not bid or len(bid) > 32:
            respond({"status": "error", "error": "invalid_request"})
            return
        res = run_tool("manage-backups.py", ["verify_download", aid, bid])
        if res.returncode != 0:
            print(res.stderr, file=sys.stderr)
            err = "backup_not_found" if "not found" in res.stderr.lower() else "backup_download_failed"
            respond({"status": "error", "error": err})
            return
        meta = json.loads(res.stdout)
        archive_path = meta["archive_path"]
        size_bytes = int(meta["size_bytes"])
        fd = os.open(archive_path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid != 0 or st.st_size != size_bytes:
                respond({"status": "error", "error": "backup_download_failed"})
                return
            header = json.dumps({"status": "ok", "filename": meta["filename"], "size_bytes": size_bytes, "sha256": meta["sha256"]}) + "\n"
            sys.stdout.buffer.write(header.encode("utf-8"))
            sys.stdout.buffer.flush()
            remaining = size_bytes
            while remaining > 0:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    raise OSError("unexpected EOF streaming backup archive")
                sys.stdout.buffer.write(chunk)
                remaining -= len(chunk)
            sys.stdout.buffer.flush()
        finally:
            os.close(fd)
        return
    if action in ("backup_list", "backup_create", "backup_restore", "backup_delete"):
        sub = action.removeprefix("backup_")
        cmd_args = [sub, aid]
        if sub in ("restore", "delete"):
            bid = req.get("backup_id")
            if not isinstance(bid, str) or not bid or len(bid) > 32:
                respond({"status": "error", "error": "invalid_request"})
                return
            cmd_args.append(bid)
        res = run_tool("manage-backups.py", cmd_args)
        if res.returncode != 0:
            print(res.stderr, file=sys.stderr)
            respond({"status": "error", "error": f"{action}_failed"})
            return
        data = json.loads(res.stdout)
        data["status"] = "ok"
        respond(data)
        return
    if action in ("php_settings", "php_reload"):
        flag = "--apply-settings" if action == "php_settings" else "--reload-php"
        res = run_tool("enable-account-php.py", [flag, aid])
        if res.returncode != 0:
            print(res.stderr, file=sys.stderr)
            respond({"status": "error", "error": f"{action}_failed"})
            return
        respond({"status": "ok", "action": action, "account_id": account_id})
        return
    if action == "managed_domain":
        domain, generation = req.get("domain"), req.get("generation")
        if not isinstance(domain, str) or type(generation) is not int or not 1 <= generation <= 2147483647:
            respond({"status": "error", "error": "invalid_request"})
            return
        result = run_tool("managed-domain-request.py", [domain, str(generation), aid])
        if result.returncode:
            print(result.stderr, file=sys.stderr)
            respond({"status": "error", "error": "domain_operation_failed"})
            return
        respond({"status": "ok", "action": action, "account_id": account_id})
        return
    if action == "enable_php":
        domain = req.get("domain")
        rel_root = req.get("relative_root", "public_html")
        if not isinstance(domain, str) or not isinstance(rel_root, str) or not domain or not rel_root:
            respond({"status": "error", "error": "invalid_request"})
            return
        php_res = run_tool("enable-account-php.py", [aid, domain, rel_root])
        if php_res.returncode != 0:
            print(php_res.stderr, file=sys.stderr)
            respond({"status": "error", "error": "php_enable_failed"})
            return
        respond({"status": "ok", "action": "enable_php", "account_id": account_id, "domain": domain, "relative_root": rel_root})
        return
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
