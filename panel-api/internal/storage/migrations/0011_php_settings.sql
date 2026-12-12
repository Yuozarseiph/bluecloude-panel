-- Per-account PHP-FPM runtime settings (validated and bounded against account caps).
CREATE TABLE hosting_account_php_settings (
    user_id INTEGER PRIMARY KEY REFERENCES hosting_accounts(user_id) ON DELETE CASCADE,
    memory_limit_mb INTEGER NOT NULL DEFAULT 128 CHECK(memory_limit_mb BETWEEN 32 AND 4096),
    upload_max_filesize_mb INTEGER NOT NULL DEFAULT 32 CHECK(upload_max_filesize_mb BETWEEN 1 AND 256),
    post_max_size_mb INTEGER NOT NULL DEFAULT 32 CHECK(post_max_size_mb BETWEEN 1 AND 256),
    max_execution_time INTEGER NOT NULL DEFAULT 30 CHECK(max_execution_time BETWEEN 5 AND 300),
    pm_max_children INTEGER NOT NULL DEFAULT 4 CHECK(pm_max_children BETWEEN 1 AND 64),
    display_errors INTEGER NOT NULL DEFAULT 0 CHECK(display_errors IN (0, 1)),
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
