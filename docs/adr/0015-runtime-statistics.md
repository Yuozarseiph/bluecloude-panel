# ADR 0015: Read-only PHP runtime statistics

Status: implemented, VM acceptance pending.

- Keep per-site fixed-code PHP 8.3 runtime and existing unprivileged API. Read managed cgroup v2 counters from the default systemd template slice under `/sys/fs/cgroup/system.slice`; no root helper, subprocess, new capability or writable cgroup. The service identity is derived from the validated inventory domain.
- Administrator gets full hosting inventory; other users get their currently assigned sites. Session and ownership are rechecked after sampling. At most two simultaneous samplers; the shared 250 ms window avoids per-site sleeps. Missing or malformed counters, stopped or replaced cgroups produce unavailable, not zero.
- Active samples report local kernel caps, not ancestor caps. CPU is percentage of one core; memory is cgroup usage (includes cache), tasks are processes plus threads. Cumulative limit counters reset with cgroup lifetime. Optional I/O rates sum accounted device counters; missing/malformed/reset counters omit I/O statistics. There is no I/O limit configuration. Grouped totals are shown only for complete runtime samples and exclude shared infrastructure.
- Full acceptance exercises a fresh temporary PHP-enabled QA site alongside the existing operator pilot, then restores it to static routing. Existing site/identity/config files are retained; site termination is a future lifecycle feature.
- No account-level aggregate enforcement, package resource editing, arbitrary tenant PHP, public listeners, writable customer files or historical storage in this release.
