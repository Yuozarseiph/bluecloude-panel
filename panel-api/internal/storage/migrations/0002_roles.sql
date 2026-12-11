-- Custom roles are deliberately separate from the trusted built-in admin role.
CREATE TABLE custom_roles (
    name TEXT PRIMARY KEY NOT NULL CHECK (length(name) BETWEEN 3 AND 32 AND instr(name,char(0))=0 AND name NOT GLOB '*[^a-z0-9-]*' AND substr(name,1,1) GLOB '[a-z0-9]' AND substr(name,-1,1) GLOB '[a-z0-9]' AND name NOT IN ('admin','user')),
    metrics INTEGER NOT NULL CHECK (metrics IN (0,1)),
    domains INTEGER NOT NULL CHECK (domains IN (0,1)),
    audit INTEGER NOT NULL CHECK (audit IN (0,1))
) STRICT;
CREATE TABLE role_assignments (
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    role_name TEXT NOT NULL REFERENCES custom_roles(name) ON DELETE RESTRICT
) STRICT;
CREATE INDEX role_assignments_name_idx ON role_assignments(role_name);
