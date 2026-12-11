# ADR 0010 — Local static hosting preview

Status: development preview; not a production hosting driver.

The control plane remains the unprivileged Go HTTPS API and its existing root agent with a narrowly scoped ping contract. Do not introduce a generic privileged command runner. To prove actual website serving independently, add an opt-in root-operator utility under installer and fixed Nginx configuration templates under panel-agent/drivers/nginx. The utility is not callable by the API or browser. It starts an independent Nginx process as www-data on 127.0.0.1:8080, refuses unknown configurations, accepts only validated lowercase .test domains, and generates root-owned fixed static pages. Creation validates config through the service reload and verifies the HTTP response, removing only newly created paths on failure. No existing default Nginx configuration is edited.

The administrator-only Domains UI reads an inventory of root-owned configuration filenames from the fixed panel preview directory; no privileged mutation, raw config content, credentials, or general filesystem API is exposed. Status means configured, not operational. There is no new database schema; rolling back the panel retains the separate preview service and its files. The full-width UI change preserves the existing design.

This scope intentionally defers site user ownership, per-site Unix user, PHP-FPM pool, uploads, delete, audit-backed tenant provisioning, DNS, SSL and public access. The eventual agent-backed implementation must have validated explicit contracts, locking, least-privilege site execution, rollback and isolation tests. This preview is not phase 1.4 acceptance.
