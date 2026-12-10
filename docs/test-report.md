# Foundation v0.2.0 — verification

Executed in the authoring Linux environment (Go 1.23.2, Node 22.16.0):

| Check | Result |
|---|---|
| `go test -race ./...` (contract fixtures, malformed frames, operation allowlist, HTTP routes, host/cross-site restrictions) | PASS |
| `go vet ./...` | PASS |
| Compile Go agent, API and CLI | PASS (API development build, without final embedded UI) |
| Actual unprivileged Go API HTTP → Unix socket → compiled Go agent | PASS, agent version 0.2.0 |
| Bash syntax of installer/build/local/VM scripts | PASS |
| npm offline dependency resolution | BLOCKED: @fontsource/inter not cached; no reviewed lockfile yet |
| Vite/TypeScript build and Vitest | NOT RUN |
| Ubuntu 24.04 systemd install and TLS smoke test | NOT RUN |
| Browser Playwright E2E and CI | NOT RUN |

This is a development source release, not a production-ready panel. The final API with embedded assets must be built and tested on the VM. Go toolchain and Node patch/dependency versions used by the installer may differ from the authoring environment. The installer uses the distro Go package and current Node 22 patch checked against its published SHA256; the release is not signed and npm dependencies are not locked until first resolution. Review and pin toolchains and lockfiles before a public release. The privileged agent is deliberately limited to ping. No database or authentication yet.
