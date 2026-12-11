-- Account and package disk storage (MiB) and inode quotas.
ALTER TABLE hosting_packages ADD COLUMN disk_quota_mb INTEGER NOT NULL DEFAULT 1024 CHECK(disk_quota_mb BETWEEN 64 AND 1048576);
ALTER TABLE hosting_packages ADD COLUMN inode_quota INTEGER NOT NULL DEFAULT 25000 CHECK(inode_quota BETWEEN 500 AND 10000000);

ALTER TABLE hosting_accounts ADD COLUMN disk_quota_mb INTEGER NOT NULL DEFAULT 1024 CHECK(disk_quota_mb BETWEEN 64 AND 1048576);
ALTER TABLE hosting_accounts ADD COLUMN inode_quota INTEGER NOT NULL DEFAULT 25000 CHECK(inode_quota BETWEEN 500 AND 10000000);
