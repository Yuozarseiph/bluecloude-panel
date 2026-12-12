-- Independent, durable hosting lifecycle. The Users login flag alone is not
-- evidence of hosting suspension. Restore only routes that were active before it.
CREATE TABLE hosting_account_lifecycle (
    user_id INTEGER PRIMARY KEY REFERENCES hosting_accounts(user_id) ON DELETE CASCADE,
    phase TEXT NOT NULL CHECK(phase IN ('active','suspending','suspended','resuming')),
    revision INTEGER NOT NULL CHECK(revision BETWEEN 1 AND 2147483647),
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;
CREATE TABLE hosting_account_resume_domains (
    domain TEXT PRIMARY KEY REFERENCES hosting_managed_domains(domain) ON DELETE RESTRICT,
    user_id INTEGER NOT NULL REFERENCES hosting_account_lifecycle(user_id) ON DELETE RESTRICT
) STRICT;
CREATE INDEX hosting_account_resume_owner ON hosting_account_resume_domains(user_id);
CREATE TRIGGER hosting_account_resume_owner_insert BEFORE INSERT ON hosting_account_resume_domains
WHEN NOT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE domain=NEW.domain AND user_id=NEW.user_id)
BEGIN SELECT RAISE(ABORT,'account resume domain owner mismatch'); END;
-- Generic user management must never reopen login during a hosting transition.
CREATE TRIGGER hosting_account_lifecycle_login_guard BEFORE UPDATE OF enabled,role ON users
WHEN (NEW.enabled=1 OR NEW.role<>OLD.role) AND EXISTS(
    SELECT 1 FROM hosting_account_lifecycle WHERE user_id=OLD.id AND phase<>'active')
BEGIN SELECT RAISE(ABORT,'hosting lifecycle blocks login or role change'); END;
