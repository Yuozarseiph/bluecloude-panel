-- Account and package cgroup v2 resource limits (CPU %, physical memory MiB, max tasks).
ALTER TABLE hosting_packages ADD COLUMN cpu_quota_percent INTEGER NOT NULL DEFAULT 50 CHECK(cpu_quota_percent BETWEEN 10 AND 800);
ALTER TABLE hosting_packages ADD COLUMN memory_max_mb INTEGER NOT NULL DEFAULT 128 CHECK(memory_max_mb BETWEEN 32 AND 65536);
ALTER TABLE hosting_packages ADD COLUMN tasks_max INTEGER NOT NULL DEFAULT 32 CHECK(tasks_max BETWEEN 8 AND 4096);

ALTER TABLE hosting_accounts ADD COLUMN cpu_quota_percent INTEGER NOT NULL DEFAULT 50 CHECK(cpu_quota_percent BETWEEN 10 AND 800);
ALTER TABLE hosting_accounts ADD COLUMN memory_max_mb INTEGER NOT NULL DEFAULT 128 CHECK(memory_max_mb BETWEEN 32 AND 65536);
ALTER TABLE hosting_accounts ADD COLUMN tasks_max INTEGER NOT NULL DEFAULT 32 CHECK(tasks_max BETWEEN 8 AND 4096);
