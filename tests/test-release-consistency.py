#!/usr/bin/env python3
"""Check release gates without building or changing the installed system."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERSION = r"[0-9]+\.[0-9]+\.[0-9]+"

def read(name):
    return (ROOT / name).read_text(encoding="utf-8")

def capture(name, pattern):
    match = re.search(pattern, read(name), re.M)
    if match is None:
        raise SystemExit(f"FAIL: missing release marker: {name}")
    return match.group(1)

def check(name, actual):
    if actual != expected:
        raise SystemExit(f"FAIL: {name}: {actual!r}; expected {expected}")
    print(f"PASS: {name}: {actual}")

# The destination is independent of the source binaries and the previous releases.
expected = capture("installer/deploy-management.sh", rf"new=\$base/releases/({VERSION})\s*$")
for name, pattern in {
    "panel-api/cmd/panel-api/main.go": rf'^const version = "({VERSION})"$',
    "panel-cli/cmd/panel-cli/main.go": rf'fmt\.Println\("({VERSION})"\)',
    "installer/install.sh": rf'^readonly PANEL_RELEASE_VERSION=({VERSION})$',
    "installer/site-create-request.py": rf"^RELEASE = '({VERSION})'$",
    "installer/static-publish-request.py": rf"^RELEASE = '({VERSION})'$",
    "installer/update.sh": rf"^    ({VERSION})\) upgrade=0 ;;$",
    "installer/install-site-worker.sh": rf'\$release == /opt/hosting-panel/releases/({VERSION})\s',
    "panel-ui/src/locales/en.json": rf'"phaseNote"\s*:\s*"Phase 1 · ({VERSION})"',
}.items():
    check(name, capture(name, pattern))

# These gates and messages describe the current release only. Prior-version
# eligibility is intentionally checked separately, not rewritten globally.
for name in (
    "installer/build.sh", "installer/preview-sites.sh",
    "installer/provision-nginx.sh", "installer/provision-panel-domain.sh",
    "installer/provision-php-preview.sh", "installer/provision-preview-tls.sh",
    "installer/rollback.sh", "tests/test-auth-live.sh", "tests/test-php-live.sh",
    "tests/test-vm.sh",
):
    versions = set(re.findall(r"(?<![\d.])" + VERSION + r"(?![\d.])", read(name)))
    # The independent agent remains 0.2.0; only panel release markers are relevant.
    versions = {v for v in versions if v.startswith("0.5.")}
    if versions != {expected}:
        raise SystemExit(f"FAIL: {name}: {sorted(versions)}; expected only {expected}")
    print(f"PASS: {name}: {expected}")

for name in ("installer/update.sh", "installer/deploy-management.sh"):
    source = read(name)
    if "0.5.7|0.5.8|0.5.9|0.5.10|0.5.11|0.5.12|0.5.13|0.5.14|0.5.15|0.5.16|0.5.17|0.5.18|0.5.19|0.5.20|0.5.21|0.5.22|0.5.23|0.5.24|0.5.25|0.5.26)" not in source:
        raise SystemExit(f"FAIL: {name}: missing supported upgrade path")
    if name.endswith("update.sh"):
        guard = f'[[ $(build/panel-api --version) == {expected} && $(build/panel-cli version) == {expected} ]]'
        if guard not in source or source.index(guard) > source.index('sudo systemctl stop'):
            raise SystemExit("FAIL: version preflight must precede socket shutdown")
    else:
        for binary, flag in (("panel-api", "--version"), ("panel-cli", "version")):
            gate = f'"$stage/bin/{binary}" {flag}) == {expected} ]]'
            if gate not in source:
                raise SystemExit(f"FAIL: missing deployment {binary} version check")
    print(f"PASS: {name}: upgrade path and target guards")
print(f"Release consistency checks passed ({expected}).")
