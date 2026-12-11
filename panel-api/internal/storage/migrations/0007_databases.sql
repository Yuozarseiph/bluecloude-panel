-- Account and package database quotas plus managed MariaDB inventory.
ALTER TABLE hosting_packages ADD COLUMN max_databases INTEGER NOT NULL DEFAULT 2 CHECK(max_databases BETWEEN 0 AND 100);
ALTER TABLE hosting_accounts ADD COLUMN max_databases INTEGER NOT NULL DEFAULT 2 CHECK(max_databases BETWEEN 0 AND 100);

CREATE TABLE hosting_databases (
    db_name TEXT PRIMARY KEY NOT NULL CHECK(length(db_name) BETWEEN 5 AND 64 AND db_name GLOB 'bc_*' AND db_name NOT GLOB '*[^a-z0-9_]*' AND instr(db_name,char(0))=0),
    user_id INTEGER NOT NULL REFERENCES hosting_accounts(user_id) ON DELETE RESTRICT,
    db_user TEXT NOT NULL UNIQUE CHECK(length(db_user) BETWEEN 5 AND 32 AND db_user GLOB 'bc_*' AND db_user NOT GLOB '*[^a-z0-9_]*' AND instr(db_user,char(0))=0),
    created_at INTEGER NOT NULL CHECK(created_at > 0)
) STRICT;
CREATE INDEX hosting_databases_user ON hosting_databases(user_id);
