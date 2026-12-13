#!/usr/bin/env python3
"""Check an installed site's reported root and reversible File Manager edit."""
import argparse
import base64
import getpass
import http.client
import json
from pathlib import Path
import re
import runpy
import subprocess
import ssl
import sys
import urllib.parse

BASE = Path("/etc/hosting-panel")


def automatic():
    """Use a fresh native domain and unique HTML probes, never guess a site."""
    fixtures = runpy.run_path(str(Path(__file__).with_name('qa-hosting-fixture.py')))
    with fixtures['disposable_fixture']() as f:
        domain = f'qa-root-{f.tag}.test'
        probe = f'qa-root-{f.tag}.html'
        content = f'BlueCloude root verification {f.tag}\n'
        f.call('POST', '/admin/hosting/domains', {
            'action': 'create', 'domain': domain, 'user_id': f.uid,
            'primary': True, 'mode': 'static'}, 201)

        def active_root(relative):
            expected = str(f.home / relative)
            sites = f.call('GET', '/admin/preview-sites')['sites']
            matches = [s for s in sites if s['domain'] == domain]
            if len(matches) != 1 or matches[0]['document_root'] != expected:
                raise AssertionError('Active document root differs from the independently expected account root.')
            rows = f.call('GET', '/admin/hosting/domains')['domains']
            matches = [r for r in rows if r['domain'] == domain and r['user_id'] == f.uid]
            if (len(matches) != 1 or matches[0]['relative_root'] != relative
                    or matches[0]['state'] != 'active' or matches[0]['mode'] != 'static'
                    or not matches[0]['primary'] or matches[0]['suspended']):
                raise AssertionError('Native domain ownership, state or root metadata differs.')
            return matches[0]['generation']

        def web(expected, text=None):
            for secure in (False, True):
                port = 8444 if secure else 8080
                scheme = 'https' if secure else 'http'
                args = ['/usr/bin/curl', '--noproxy', '*', '-sS', '--max-time', '8',
                        '--max-filesize', '65536', '--resolve', f'{domain}:{port}:127.0.0.1',
                        '-w', '\n%{http_code}']
                if secure:
                    args += ['--cacert', str(BASE / 'preview-tls' / domain / 'cert.pem')]
                result = subprocess.run(args + [f'{scheme}://{domain}:{port}/{probe}'],
                                        check=True, capture_output=True, timeout=12)
                body, status = result.stdout.rsplit(b'\n', 1)
                if int(status) != expected or (text is not None and body != text.encode('utf-8')):
                    raise AssertionError(f'{scheme} probe mismatch: HTTP {status.decode("ascii")}, expected {expected}.')

        def read_exact(path, text):
            if f.files('GET', 'read', path=path).get('content') != text:
                raise AssertionError('File Manager returned different probe content.')

        generation = active_root('public_html')
        web(404)
        old = 'public_html/' + probe
        f.files('POST', 'op', {'action': 'create', 'path': old, 'content': content})
        read_exact(old, content)
        web(200, content)
        # Explicit root switch on this new fixture only. Old content must remain
        # on disk, but must no longer be served by the active HTTP/TLS route.
        relative = 'qa-web-' + f.tag
        # A tenant may not create direct children of the root-owned home.
        # Assert that the File Manager refuses the operation with the existing
        # protected-path contract, then let the domain worker provision it.
        rejected = f.files('POST', 'op', {'action': 'mkdir', 'path': relative}, expected=400)
        if rejected != {'status': 'protected_path'}:
            raise AssertionError('File Manager did not explicitly reject a top-level mkdir.')
        f.call('POST', '/admin/hosting/domains', {
            'action': 'configure', 'domain': domain, 'user_id': f.uid,
            'generation': generation, 'relative_root': relative,
            'primary': True, 'mode': 'static'})
        if active_root(relative) <= generation:
            raise AssertionError('Root change did not advance native generation.')
        web(404)
        read_exact(old, content)
        new = relative + '/' + probe
        new_content = 'New document root: ' + content
        f.files('POST', 'op', {'action': 'create', 'path': new, 'content': new_content})
        read_exact(new, new_content)
        web(200, new_content)
        f.files('POST', 'op', {'action': 'delete', 'paths': [new]})
        web(404)
        f.files('POST', 'op', {'action': 'delete', 'paths': [old]})
        print(f'PASS: exact native roots {f.home / "public_html"} and {f.home / relative}; '
              'root switch, retained old content, File Manager create/read/delete and HTTP + trusted local TLS verified.', flush=True)
    return 0


def main():
    if sys.argv[1:] == ['--automatic', '--disposable']:
        return automatic()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("domain")
    parser.add_argument("expected_root")
    parser.add_argument("action", choices=("create", "check", "remove"))
    parser.add_argument("probe")
    opts = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9.-]+\.test", opts.domain):
        parser.error("a local .test domain is required")
    if not re.fullmatch(r"qa-root-[a-f0-9]{12}\.txt", opts.probe):
        parser.error("a unique QA probe filename is required")
    if sys.stdin.isatty():
        credentials = {"login": input("Panel administrator: "), "password": getpass.getpass()}
    else:
        credentials = json.load(sys.stdin)
    port = int((BASE / "port").read_text())
    context = ssl.create_default_context(cafile=str(BASE / "tls/cert.pem"))
    cookie = None
    csrf = None
    probe = f"BlueCloude root verification {opts.probe}\n".encode("ascii")
    query = "?" + urllib.parse.urlencode({"domain": opts.domain})

    def call(method, route, payload=None):
        headers = {}
        if payload is not None:
            payload = json.dumps(payload)
            headers.update({"Content-Type": "application/json", "Origin": f"https://127.0.0.1:{port}"})
        if cookie:
            headers["Cookie"] = cookie
        if csrf:
            headers["X-CSRF-Token"] = csrf
        connection = http.client.HTTPSConnection("127.0.0.1", port, context=context, timeout=30)
        try:
            connection.request(method, "/api/v1/" + route, payload, headers)
            reply = connection.getresponse()
            body = json.loads(reply.read())
            if reply.status != 200:
                raise RuntimeError(f"{route} returned HTTP {reply.status} ({body.get('error', '')})")
            return body, reply.getheader("Set-Cookie")
        finally:
            connection.close()

    def check_http(present):
        connection = http.client.HTTPConnection("127.0.0.1", 8080, timeout=5)
        try:
            connection.request("GET", "/" + opts.probe, headers={"Host": opts.domain})
            reply = connection.getresponse()
            data = reply.read()
            if present and (reply.status != 200 or data != probe):
                raise RuntimeError("HTTP served neither the expected probe nor its exact content")
            if not present and reply.status != 404:
                raise RuntimeError("HTTP probe remained visible after cleanup")
        finally:
            connection.close()

    _, header = call("POST", "auth/login", credentials)
    cookie = header.split(";", 1)[0]
    try:
        session, _ = call("GET", "auth/session")
        csrf = session["csrf_token"]
        inventory, _ = call("GET", "admin/preview-sites")
        site = next(site for site in inventory["sites"] if site["domain"] == opts.domain)
        if site["document_root"] != opts.expected_root:
            raise RuntimeError(f"unexpected active document root: {site['document_root']}")
        manifest_route = "admin/preview-sites/files" + query
        manifest, _ = call("GET", manifest_route)
        exists = any(item["path"] == opts.probe for item in manifest["files"])
        if opts.action == "create":
            if exists:
                raise RuntimeError("probe already exists")
            call("POST", "admin/preview-sites/edit" + query,
                 {"action": "create", "path": opts.probe, "revision": manifest["revision"],
                  "content": base64.b64encode(probe).decode("ascii")})
            manifest, _ = call("GET", manifest_route)
        result, _ = call("POST", "admin/preview-sites/read" + query,
                         {"action": "read", "path": opts.probe, "revision": manifest["revision"]})
        if base64.b64decode(result["content"], validate=True) != probe:
            raise RuntimeError("File Manager probe content differs")
        check_http(True)
        if opts.action == "remove":
            call("POST", "admin/preview-sites/edit" + query,
                 {"action": "delete", "path": opts.probe, "revision": manifest["revision"]})
            check_http(False)
        print(f"PASS: {opts.action} via File Manager at {opts.expected_root}")
    finally:
        if csrf:
            call("POST", "auth/logout", {})


if __name__ == "__main__":
    raise SystemExit(main())
