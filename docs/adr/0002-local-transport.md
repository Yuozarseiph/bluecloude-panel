# ADR 0002 — Local transport
Status: accepted.
Use a systemd-owned Unix socket at `/run/hosting-panel/agent.sock`, root:hosting-panel-api mode 0660. Separate unprivileged API and privileged agent. Loopback-only HTTPS on configurable port 8443 until authentication and access controls exist. Self-signed certificate for VM development only. No firewall opening. No generic shell execution or agent network endpoints. Both peers validate root-owned contracts; extend the narrow schema vocabulary with conformance tests before adding richer operations.
