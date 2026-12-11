-- Durable lifecycle state for managed MariaDB databases across SQLite and MariaDB.
ALTER TABLE hosting_databases ADD COLUMN state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('creating','active','deleting','failed'));
