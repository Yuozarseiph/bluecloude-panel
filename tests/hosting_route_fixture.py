#!/usr/bin/env python3
"""Exercise an isolated Nginx route cutover and rollback on the development VM."""
import base64
import fcntl
import json
import os
from pathlib import Path
import pwd
import shutil
import socket
import subprocess
import time

ROOT = Path(__file__).resolve().parents[1]
NGINX = "/usr/sbin/nginx"
HOST = "example.test"
PEER = "second.test"


def loopback_ports():
    with socket.socket() as http, socket.socket() as https:
        for listener in (http, https):
            listener.bind(("127.0.0.1", 0))
        return http.getsockname()[1], https.getsockname()[1]


def exercise_route_change(base, identity, legacy, stage, publisher, candidate):
    """Use only the disposable account, site and loopback listeners supplied by the test."""
    account = pwd.getpwnam("www-data")
    home = Path(identity["home"])
    relative = candidate.relative_to(home)
    (stage / HOST).rename(candidate)
    if publisher["manifest"](candidate) != publisher["manifest"](legacy):
        raise AssertionError("candidate differs from legacy before cutover")

    etc = base / "route-config"
    sites = etc / "sites"
    tls = etc / "tls"
    cert_dir = etc / "certs" / HOST
    runtime = etc / "runtime"
    exposed = etc / "mounted-home"
    for directory in (sites, tls, cert_dir, runtime, exposed):
        directory.mkdir(mode=0o755, parents=True)
    os.chown(runtime, account.pw_uid, account.pw_gid)
    port, tls_port = loopback_ports()
    key, cert = cert_dir / "key.pem", cert_dir / "cert.pem"
    subprocess.run(
        ["/usr/bin/openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
         "-subj", "/CN=BlueCloude disposable migration", "-addext", f"subjectAltName=DNS:{HOST}",
         "-keyout", str(key), "-out", str(cert)],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    os.chown(key, 0, account.pw_gid)
    key.chmod(0o640)
    cert.chmod(0o644)

    generate = """
set -euo pipefail
source "$1"
preview_main_config "$2" "$3" "$4" "$5"
"""
    control = etc / "nginx.conf"
    with control.open("w", encoding="ascii") as output:
        subprocess.run(["bash", "-c", generate, "bash",
                        str(ROOT / "panel-agent/drivers/nginx/preview-config.sh"),
                        str(sites), str(runtime), str(port), str(tls)], stdout=output, check=True)

    def render(root):
        combined = subprocess.check_output(
            ["bash", "-c", """
set -euo pipefail
source "$1"
preview_site_config "$2" "$3" "$4"
preview_tls_site_config "$2" "$3" "$5" "$6"
""", "bash", str(ROOT / "panel-agent/drivers/nginx/preview-config.sh"), HOST, str(legacy.parent),
             str(port), str(tls_port), str(cert_dir.parent)], text=True,
        )
        expected = f"    root {legacy};"
        if combined.count(expected) != 2:
            raise AssertionError("unexpected template roots")
        return combined.replace(expected, f"    root {root};")

    peer = legacy.parent / PEER
    with (sites / f"{PEER}.conf").open("w", encoding="ascii") as output:
        subprocess.run(["bash", "-c", 'source "$1"; preview_site_config "$2" "$3" "$4"', "bash",
                        str(ROOT / "panel-agent/drivers/nginx/preview-config.sh"),
                        PEER, str(legacy.parent), str(port)], stdout=output, check=True)

    site_config = sites / f"{HOST}.conf"

    def install_route(config):
        staged = sites / "route.pending"
        with staged.open("x", encoding="ascii") as output:
            output.write(config)
            output.flush()
            os.fsync(output.fileno())
        staged.replace(site_config)

    def fetch(scheme, route, host=HOST):
        listener = port if scheme == "http" else tls_port
        cmd = ["/usr/bin/curl", "--noproxy", "*", "-sS", "--max-time", "2", "-w", "\n%{http_code}",
               "--resolve", f"{host}:{listener}:127.0.0.1"]
        if scheme == "https":
            cmd += ["--cacert", str(cert)]
        proc = subprocess.run(cmd + [f"{scheme}://{host}:{listener}{route}"], capture_output=True)
        if proc.returncode:
            return 0, proc.stderr
        body, code = proc.stdout.rsplit(b"\n", 1)
        return int(code), body

    def verify(expected, probe_status, timeout=5):
        deadline = time.monotonic() + timeout
        checks = ()
        while time.monotonic() < deadline:
            checks = tuple((fetch(scheme, "/"), fetch(scheme, "/proof.txt"), fetch(scheme, "/.env"))
                           for scheme in ("http", "https"))
            if all(index == (200, expected) and probe[0] == probe_status and hidden[0] == 404
                   for index, probe, hidden in checks):
                if fetch("http", "/", PEER) != (200, (peer / "index.html").read_bytes()):
                    raise AssertionError("peer vhost changed during route operation")
                if fetch("http", "/proof.txt", PEER)[0] != 404:
                    raise AssertionError("peer vhost exposed the migrated site's file")
                return
            time.sleep(0.1)
        raise AssertionError(f"HTTP/TLS route verification failed: {checks!r}")

    unit = f"bluecloude-route-qa-{identity['user_id']}.service"
    original = (legacy / "index.html").read_bytes()
    install_route(render(legacy))

    def reload_route():
        subprocess.run(["/usr/sbin/runuser", "-u", "www-data", "--", NGINX, "-t", "-q",
                        "-c", str(control), "-p", str(etc)], check=True)
        subprocess.run(["systemctl", "kill", "--signal=HUP", "--kill-whom=main", unit], check=True)

    def switch(root, expected, probe_status, timeout=5):
        previous = site_config.read_text(encoding="ascii")
        install_route(render(root))
        try:
            reload_route()
            verify(expected, probe_status, timeout)
        except BaseException:
            install_route(previous)
            reload_route()
            raise

    try:
        subprocess.run(
            ["systemd-run", "--quiet", "--collect", "--unit", unit, "--property=User=www-data",
             "--property=Group=www-data", f"--property=SupplementaryGroups={identity['gid']}",
             "--property=ProtectHome=yes", "--property=ProtectSystem=strict",
             "--property=NoNewPrivileges=yes", f"--property=BindReadOnlyPaths={home}:{exposed}",
             f"--property=ReadWritePaths={runtime}", NGINX, "-c", str(control), "-p", str(etc), "-g", "daemon off;"],
            check=True,
        )
        verify(original, 404)
        marked = b"<p>fixture after staged cutover</p>"
        (candidate / "index.html").write_bytes(marked)
        (candidate / "proof.txt").write_bytes(b"only the current root has this file")
        (candidate / "proof.txt").chmod(0o644)
        switch(exposed / relative, marked, 200)
        print("PASS: verified HTTP and HTTPS switched to the bound account home.")

        changed = b"<p>data written after cutover</p>"
        edit = {
            "action": "replace", "path": "index.html",
            "revision": publisher["manifest"](candidate)["revision"],
            "content": base64.b64encode(changed).decode("ascii"),
        }
        with (base / "lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            publisher["edit"](
                candidate, stage / "file-manager-snapshot", stage / "pending",
                json.dumps(edit).encode("ascii"), lambda: verify(changed, 200),
            )
        print("PASS: atomic File Manager edit reached both listeners through the account-directory mount.")
        subprocess.run(["systemctl", "restart", unit], check=True)
        verify(changed, 200)
        print("PASS: the cutover stayed active after restarting the disposable Nginx service.")
        try:
            switch(exposed / "missing", changed, 200, timeout=1)
        except AssertionError:
            verify(changed, 200)
        else:
            raise AssertionError("broken route did not activate rollback")
        print("PASS: failed route verification restored the previous HTTP and HTTPS route.")

        previous_legacy = base / "legacy-before-rollback"
        shutil.copytree(candidate, previous_legacy)
        if publisher["manifest"](previous_legacy) != publisher["manifest"](candidate):
            raise AssertionError("rollback would lose edits")
        with (base / "lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            publisher["exchange"](previous_legacy, legacy)
            try:
                switch(legacy, changed, 200)
            except BaseException:
                publisher["exchange"](previous_legacy, legacy)
                raise
        if publisher["manifest"](previous_legacy)["revision"] == publisher["manifest"](legacy)["revision"]:
            raise AssertionError("rollback failed to preserve the original legacy tree")
        if (previous_legacy / "index.html").read_bytes() != original:
            raise AssertionError("rollback backup differs from the original source")
        print("PASS: rollback reactivated the legacy path with post-cutover edits and retained the original.")
    finally:
        subprocess.run(["systemctl", "stop", unit], check=False)
