#!/usr/bin/env bash
# Run from the pinned, npm-ci-prepared panel-ui directory as the regular user.
# Test runtime dependencies are not production panel dependencies.
set -Eeuo pipefail
[[ $EUID != 0 && $# == 0 ]] || { echo 'Run browser preparation as the regular user.' >&2; exit 1; }
[[ -f package-lock.json && -x node_modules/.bin/playwright ]] || { echo 'Run npm ci first.' >&2; exit 1; }
./node_modules/.bin/playwright install chromium
launch() {
    node --input-type=module -e 'import { chromium } from "@playwright/test"; const browser = await chromium.launch({timeout:15000}); await browser.close();'
}
if result=$(launch 2>&1); then
    echo '[browser] Chromium launch verified.'
    exit 0
fi
printf '%s\n' "$result" >&2
# Only ask to install packages for known dependency errors; don't mask other
# browser failures or loosen sandbox/certificate security to force a pass.
if ! grep -Eqi 'error while loading shared libraries|host system is missing dependencies|missing libraries' <<< "$result"; then
    echo '[browser] Launch failed for a different reason. Inspect the error; no packages changed.' >&2
    exit 1
fi
[[ -t 0 ]] || { echo '[browser] Interactive approval required to install Linux browser dependencies.' >&2; exit 1; }
printf 'Install pinned Playwright Chromium Linux dependencies (sudo/apt)? Type YES: '
read -r answer
[[ $answer == YES ]] || { echo '[browser] Cancelled; no live QA accounts created.' >&2; exit 1; }
./node_modules/.bin/playwright install-deps chromium
launch
printf '[browser] Chromium launch verified after dependency installation.\n'
