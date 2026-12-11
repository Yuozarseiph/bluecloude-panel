CREATE TABLE users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    login_name TEXT NOT NULL UNIQUE CHECK (
        length(login_name) BETWEEN 3 AND 64 AND
        login_name NOT GLOB '*[^a-z0-9._-]*' AND
        instr(login_name, char(0)) = 0 AND
        substr(login_name, 1, 1) GLOB '[a-z0-9]'
    ),
    password_hash TEXT NOT NULL CHECK (length(password_hash) BETWEEN 1 AND 1024),
    role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
    enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    created_at INTEGER NOT NULL CHECK (created_at > 0),
    updated_at INTEGER NOT NULL CHECK (updated_at >= created_at)
) STRICT;

CREATE TABLE sessions (
    token_digest BLOB PRIMARY KEY NOT NULL CHECK (length(token_digest) = 32),
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_secret BLOB NOT NULL CHECK (length(csrf_secret) = 32),
    created_at INTEGER NOT NULL CHECK (created_at > 0),
    last_seen_at INTEGER NOT NULL CHECK (last_seen_at >= created_at),
    idle_expires_at INTEGER NOT NULL CHECK (idle_expires_at > last_seen_at),
    absolute_expires_at INTEGER NOT NULL CHECK (absolute_expires_at >= idle_expires_at),
    revoked_at INTEGER CHECK (revoked_at IS NULL OR revoked_at >= created_at)
) STRICT;
CREATE INDEX sessions_user_idx ON sessions(user_id);
CREATE INDEX sessions_expiry_idx ON sessions(absolute_expires_at);

CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    target_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    event_code TEXT NOT NULL CHECK (length(event_code) BETWEEN 1 AND 64 AND event_code NOT GLOB '*[^a-z0-9._-]*' AND instr(event_code, char(0)) = 0),
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'failure', 'denied')),
    created_at INTEGER NOT NULL CHECK (created_at > 0)
) STRICT;
CREATE INDEX audit_events_time_idx ON audit_events(created_at, id);
CREATE INDEX audit_events_actor_idx ON audit_events(actor_user_id);
