-- Metadata only. Filesystem ownership and runtime isolation are separate gates.
CREATE TABLE hosting_packages (
    name TEXT PRIMARY KEY NOT NULL CHECK(length(name) BETWEEN 3 AND 32 AND name NOT GLOB '*[^a-z0-9-]*' AND substr(name,1,1) GLOB '[a-z0-9]' AND substr(name,-1,1) GLOB '[a-z0-9]' AND instr(name,char(0))=0),
    max_sites INTEGER NOT NULL CHECK(max_sites BETWEEN 1 AND 100),
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
CREATE TABLE hosting_accounts (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,
    max_sites INTEGER NOT NULL CHECK(max_sites BETWEEN 1 AND 100),
    package_name TEXT REFERENCES hosting_packages(name) ON DELETE RESTRICT,
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
CREATE TABLE hosting_site_owners (
    domain TEXT PRIMARY KEY NOT NULL CHECK(length(domain) BETWEEN 6 AND 253 AND domain LIKE '%.test' AND domain NOT GLOB '*[^a-z0-9.-]*' AND instr(domain,char(0))=0),
    user_id INTEGER NOT NULL REFERENCES hosting_accounts(user_id) ON DELETE RESTRICT,
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
CREATE INDEX hosting_site_owners_user ON hosting_site_owners(user_id);
CREATE INDEX hosting_accounts_package ON hosting_accounts(package_name);
