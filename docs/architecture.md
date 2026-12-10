# Architecture — Go foundation
Browser → loopback HTTPS (unprivileged Go API, embedded React assets) → Unix socket → separate root Go agent.
- API cannot run as root. The root agent exposes ping only; no shell, no network listener. systemd owns its socket (root:hosting-panel-api 0660). Agent has an empty capability bounding set in phase 0.
- UI source remains exclusively in panel-ui. API embeds only compiled assets and exposes JSON endpoints. Host and cross-site checks, bounded requests and concurrency, and security headers are enabled. Authentication is not yet implemented; no public listener.
- Both Go peers validate against the same root-owned JSON schemas under contracts/agent/v1. The schema implementation handles only the supported subset; unsupported keywords must fail closed. Messages are newline-delimited, capped at 4096 bytes, with correlated request IDs and deadlines.
- Installation on a clean Ubuntu VM only. Build as an unprivileged user, seal agent and contracts before UI dependencies are executed. Service logs are in journald. Nginx and PHP-FPM are future hosted-site services, not panel dependencies.
