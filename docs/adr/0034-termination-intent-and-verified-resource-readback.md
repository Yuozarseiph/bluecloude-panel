# ADR 0034 — Durable termination intent and verified resource readback

Status: implemented for development; live acceptance pending.

Account deletion spans SQLite, MariaDB, filesystem, PHP and systemd. Persist a separate termination intent on the suspended lifecycle row before side effects. Keep worker guards based on the suspended phase, expose terminating to management clients, and refuse cascade deletion while the intent is active. Only verified cleanup followed by transactional finalization removes the hosting record; disabled login and audit survive. Explicit retry resumes cleanup, never normal resume. Verify managed identities and reservations, refuse mounts and unexpected artifacts, pin process identities and serialize archive operations. Do not bypass these guards for QA cleanup.

Read Linux user quota values using quotactl_fd on supported 64-bit Linux ABIs, compare soft/hard block and inode limits exactly, and require active user quota on the relevant mount. Reconcile drift where supported and report unavailable enforcement separately. Verify matching I/O limit values together. This does not provision/remount a filesystem, prove device selection on every layout, or guarantee EDQUOT on unsupported platforms. Real quota and I/O enforcement and interruption recovery remain acceptance gates.

Migration 13 is additive; prior migration contents are preserved. No production release, version bump, Windows service changes or UI redesign.
