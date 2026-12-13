-- Block I/O bandwidth and IOPS quotas plus database-aware account lifecycle tracking.
ALTER TABLE hosting_packages ADD COLUMN io_bandwidth_mbps INTEGER NOT NULL DEFAULT 0 CHECK(io_bandwidth_mbps BETWEEN 0 AND 10240);
ALTER TABLE hosting_packages ADD COLUMN io_iops_max INTEGER NOT NULL DEFAULT 0 CHECK(io_iops_max = 0 OR (io_iops_max BETWEEN 10 AND 1000000));
ALTER TABLE hosting_accounts ADD COLUMN io_bandwidth_mbps INTEGER NOT NULL DEFAULT 0 CHECK(io_bandwidth_mbps BETWEEN 0 AND 10240);
ALTER TABLE hosting_accounts ADD COLUMN io_iops_max INTEGER NOT NULL DEFAULT 0 CHECK(io_iops_max = 0 OR (io_iops_max BETWEEN 10 AND 1000000));
ALTER TABLE hosting_account_lifecycle ADD COLUMN db_sync_pending INTEGER NOT NULL DEFAULT 0 CHECK(db_sync_pending IN (0, 1));
