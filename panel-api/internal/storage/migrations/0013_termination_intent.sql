-- Durable termination intent: keep the account non-operational until verified OS cleanup.
ALTER TABLE hosting_account_lifecycle ADD COLUMN termination_pending INTEGER NOT NULL DEFAULT 0
    CHECK(termination_pending IN (0,1) AND (termination_pending=0 OR (phase='suspended' AND db_sync_pending=0)));
CREATE TRIGGER hosting_termination_delete_guard BEFORE DELETE ON hosting_account_lifecycle
WHEN OLD.termination_pending=1
BEGIN SELECT RAISE(ABORT,'hosting termination pending'); END;
