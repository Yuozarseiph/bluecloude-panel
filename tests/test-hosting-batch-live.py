#!/usr/bin/env python3
"""Installed batch activation, SIGKILL recovery, and rollback for disposable sites."""
import base64
import runpy
import http.client
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import ssl
import subprocess
import sys
import time
import urllib.parse

BASE = Path("/etc/hosting-panel")
INSTALLER = Path("/opt/hosting-panel/current/hosting-tools/installer")
SPEC = importlib.util.spec_from_file_location("batch_roots", INSTALLER / "batch-hosting-roots.py")
BATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BATCH)
OPERATOR = BATCH.SWITCH


class Panel:
    def __init__(self):
        self.port = int((BASE / "port").read_text())
        self.ssl = ssl.create_default_context(cafile=str(BASE / "tls/cert.pem"))
        self.cookie = self.csrf = None
        if sys.stdin.isatty() or "BLUECLOUDE_QA_SOCKET" in os.environ:
            login, password = runpy.run_path(str(Path(__file__).with_name('qa_credentials.py')))['credentials']()
            credentials = {"login": login, "password": password}
        else:
            credentials = json.load(sys.stdin)
        for attempt in range(6):
            try:
                _, header = self.call("POST", "auth/login", credentials, headers=True)
                break
            except RuntimeError as exc:
                if str(exc) != "auth/login returned 429, expected 200" or attempt == 5:
                    raise
                print("QA login rate limited; waiting 60 seconds (bounded retry).", flush=True)
                time.sleep(60)
        self.cookie = header.split(";", 1)[0]
        self.csrf = self.call("GET", "auth/session")["csrf_token"]

    def call(self, method, route, payload=None, expected=200, headers=False):
        request_headers = {}
        if payload is not None:
            payload = json.dumps(payload)
            request_headers.update({"Content-Type": "application/json",
                                    "Origin": f"https://127.0.0.1:{self.port}"})
        if self.cookie:
            request_headers["Cookie"] = self.cookie
        if self.csrf:
            request_headers["X-CSRF-Token"] = self.csrf
        conn = http.client.HTTPSConnection("127.0.0.1", self.port, context=self.ssl, timeout=100)
        try:
            conn.request(method, "/api/v1/" + route, payload, request_headers)
            reply = conn.getresponse()
            body = json.loads(reply.read())
            if reply.status != expected:
                raise RuntimeError(f"{route} returned {reply.status}, expected {expected}")
            return (body, reply.getheader("Set-Cookie")) if headers else body
        finally:
            conn.close()


def assert_roots(panel, domains, expected):
    live = {site["domain"]: site["document_root"] for site in panel.call("GET", "admin/preview-sites")["sites"]}
    for domain in domains:
        assert live[domain] == str(expected[domain]), (domain, live[domain])
        OPERATOR.verify(domain, expected[domain])


def kill_mid_batch(action, user_id, domains):
    child = os.fork()
    if child == 0:
        apply = BATCH.apply_entry

        def apply_then_terminate(entry):
            apply(entry)
            os.kill(os.getpid(), signal.SIGKILL)

        BATCH.apply_entry = apply_then_terminate
        try:
            BATCH.batch(action, user_id, domains)
        finally:
            os._exit(3)
    _, status = os.waitpid(child, 0)
    assert os.WIFSIGNALED(status) and os.WTERMSIG(status) == signal.SIGKILL, status
    guard, state = BATCH.paths()
    deadline = time.monotonic() + 55
    while time.monotonic() < deadline:
        if not guard.exists() and not (state / "pending.json").exists():
            recovered = json.loads((state / "last-recovered.json").read_bytes())
            assert [entry["domain"] for entry in recovered["entries"]] == domains
            return
        time.sleep(0.25)
    raise RuntimeError(f"timer did not recover interrupted {action}")


def remove_fixture_home(user_id):
    linux_name = f"bcacct-{user_id}"
    home = Path("/home") / linux_name
    identity = OPERATOR.HOME["lookup"](linux_name)
    if identity is None or identity.pw_dir != str(home) or identity.pw_gecos != f"BlueCloude managed account {user_id}":
        raise RuntimeError("unexpected disposable home identity")
    alias = OPERATOR.DOCS / ".account-homes" / linux_name
    mount_unit = OPERATOR.command("systemd-escape", "--path", "--suffix=mount", str(alias))
    system = Path("/etc/systemd/system")
    for unit in (OPERATOR.NGINX, "bluecloude-static-publish@.service"):
        (system / f"{unit}.d" / f"60-home-{linux_name}.conf").unlink(missing_ok=True)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", OPERATOR.NGINX], check=True)
    subprocess.run(["systemctl", "disable", "--now", mount_unit], check=True)
    (system / mount_unit).unlink()
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    alias.rmdir()
    subprocess.run(["/usr/sbin/userdel", "--", linux_name], check=True)
    (OPERATOR.HOME["REGISTRY"] / f"{user_id}.json").unlink()
    # This home was allocated for the freshly generated fixture ID above.
    shutil.rmtree(home)


def main():
    if os.geteuid() != 0:
        raise SystemExit("Run as root, passing administrator credentials via stdin.")
    subprocess.run(["systemctl", "is-active", "--quiet", "bluecloude-root-recovery.timer"], check=True)
    panel = Panel()
    token = secrets.token_hex(4)
    login = f"qa-batch-{token}"
    domains = [f"qa-batch-{token}-{suffix}.test" for suffix in ("one", "two")]
    user_id = panel.call("POST", "admin/users/create",
                         {"login": login, "role": "user", "password": secrets.token_urlsafe(32)}, expected=201)["id"]
    assigned = []
    account_created = home_created = False
    try:
        panel.call("POST", "admin/hosting/account", {"login": login, "max_sites": 2})
        account_created = True
        for domain in domains:
            panel.call("POST", "admin/preview-sites/create", {"domain": domain}, expected=201)
            panel.call("POST", "admin/hosting/assign", {"domain": domain, "user_id": user_id})
            assigned.append(domain)
        roots = {domains[0]: "apps/one/public", domains[1]: "apps/two/public"}
        panel.call("POST", "admin/hosting/layout",
                   {"user_id": user_id, "primary_domain": domains[0], "relative_roots": roots})
        OPERATOR.STAGE["stage_layout"](user_id)
        home_created = True
        legacy = {domain: OPERATOR.DOCS / domain for domain in domains}
        homes = {domain: Path("/home") / f"bcacct-{user_id}" / roots[domain] for domain in domains}
        assert_roots(panel, domains, legacy)
        kill_mid_batch("activate", user_id, domains)
        assert_roots(panel, domains, legacy)
        print("PASS: systemd timer recovered a killed activation after the first route changed.", flush=True)

        BATCH.batch("activate", user_id, domains)
        assert_roots(panel, domains, homes)
        domain = domains[0]
        query = "?" + urllib.parse.urlencode({"domain": domain})
        manifest = panel.call("GET", "admin/preview-sites/files" + query)
        message = b"Disposable batch rollback fixture"
        panel.call("POST", "admin/preview-sites/edit" + query,
                   {"action": "create", "path": "batch-probe.txt", "revision": manifest["revision"],
                    "content": base64.b64encode(message).decode("ascii")})

        kill_mid_batch("rollback", user_id, domains)
        assert_roots(panel, domains, homes)
        assert (homes[domain] / "batch-probe.txt").read_bytes() == message
        assert not (legacy[domain] / "batch-probe.txt").exists()
        print("PASS: systemd timer recovered a killed rollback after the first tree exchange.", flush=True)

        BATCH.batch("rollback", user_id, domains)
        assert_roots(panel, domains, legacy)
        assert (legacy[domain] / "batch-probe.txt").read_bytes() == message
        manifest = panel.call("GET", "admin/preview-sites/files" + query)
        panel.call("POST", "admin/preview-sites/edit" + query,
                   {"action": "delete", "path": "batch-probe.txt", "revision": manifest["revision"]})
        print("PASS: batch rollback returned both domains and preserved the post-cutover edit.", flush=True)
    finally:
        guard, _ = BATCH.paths()
        if guard.exists():
            raise SystemExit("Recovery pending, retained test fixtures for inspection.")
        active = [domain for domain in assigned if (OPERATOR.DOCS / ".active-roots" / domain).exists()]
        if active:
            BATCH.batch("rollback", user_id, active)
        for domain in assigned:
            panel.call("POST", "admin/hosting/assign", {"domain": domain, "user_id": 0})
        if account_created:
            panel.call("POST", "admin/hosting/account", {"login": login, "max_sites": 0})
        panel.call("POST", "admin/users/update", {"id": user_id, "role": "user", "enabled": False})
        panel.call("POST", "auth/logout", {})
        if home_created:
            remove_fixture_home(user_id)
        print("Disposable domains returned to the legacy pool; login disabled.")


if __name__ == "__main__":
    main()
