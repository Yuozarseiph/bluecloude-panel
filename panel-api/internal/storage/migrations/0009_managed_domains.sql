-- A native domain owns its lifecycle and document root. Legacy sites remain
-- separate until explicitly migrated. Pending rows reserve the name and quota.
CREATE TABLE hosting_managed_domains (
    domain TEXT PRIMARY KEY NOT NULL REFERENCES hosting_site_owners(domain) ON DELETE RESTRICT,
    user_id INTEGER NOT NULL REFERENCES hosting_accounts(user_id) ON DELETE RESTRICT,
    relative_root TEXT NOT NULL CHECK(length(relative_root) BETWEEN 1 AND 240),
    is_primary INTEGER NOT NULL CHECK(is_primary IN (0,1)),
    mode TEXT NOT NULL CHECK(mode IN ('static','php')),
    suspended INTEGER NOT NULL CHECK(suspended IN (0,1)),
    operation TEXT NOT NULL CHECK(operation IN ('apply','delete')),
    generation INTEGER NOT NULL CHECK(generation BETWEEN 1 AND 2147483647),
    state TEXT NOT NULL CHECK(state IN ('pending','active','failed')),
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
CREATE UNIQUE INDEX hosting_managed_primary ON hosting_managed_domains(user_id) WHERE is_primary=1;
CREATE INDEX hosting_managed_owner ON hosting_managed_domains(user_id);
CREATE TRIGGER hosting_managed_owner_insert BEFORE INSERT ON hosting_managed_domains
WHEN NOT EXISTS(SELECT 1 FROM hosting_site_owners WHERE domain=NEW.domain AND user_id=NEW.user_id)
BEGIN SELECT RAISE(ABORT,'managed domain owner mismatch'); END;
CREATE TRIGGER hosting_managed_owner_update BEFORE UPDATE OF user_id,domain ON hosting_managed_domains
WHEN NEW.user_id<>OLD.user_id OR NEW.domain<>OLD.domain
BEGIN SELECT RAISE(ABORT,'managed domain transfer requires migration'); END;
CREATE TRIGGER hosting_managed_prevent_legacy_transfer BEFORE UPDATE OF user_id ON hosting_site_owners
WHEN OLD.user_id<>NEW.user_id AND EXISTS(SELECT 1 FROM hosting_managed_domains WHERE domain=OLD.domain)
BEGIN SELECT RAISE(ABORT,'managed domain transfer requires migration'); END;
