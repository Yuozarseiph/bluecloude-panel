#!/usr/bin/env python3
"""Check an installed site's reported root and reversible File Manager edit."""
import argparse
import base64
import getpass
import http.client
import json
from pathlib import Path
import re
import ssl
import sys
import urllib.parse

BASE = Path("/etc/hosting-panel")


def main():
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
    main()
