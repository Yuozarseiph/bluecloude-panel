-- A confirmed desired layout remains separate from the roots used to serve sites.
CREATE TABLE hosting_layouts (
    user_id INTEGER PRIMARY KEY REFERENCES hosting_accounts(user_id) ON DELETE CASCADE,
    primary_domain TEXT NOT NULL REFERENCES hosting_site_owners(domain) ON DELETE CASCADE,
    relative_roots TEXT NOT NULL CHECK(json_valid(relative_roots) AND json_type(relative_roots) = 'object'),
    updated_at INTEGER NOT NULL CHECK(updated_at > 0)
) STRICT;

CREATE TRIGGER hosting_layout_domain_added AFTER INSERT ON hosting_site_owners
BEGIN
    DELETE FROM hosting_layouts WHERE user_id = NEW.user_id;
END;

CREATE TRIGGER hosting_layout_domain_removed AFTER DELETE ON hosting_site_owners
BEGIN
    DELETE FROM hosting_layouts WHERE user_id = OLD.user_id;
END;

CREATE TRIGGER hosting_layout_domain_transferred AFTER UPDATE OF user_id ON hosting_site_owners
WHEN NEW.user_id <> OLD.user_id
BEGIN
    DELETE FROM hosting_layouts WHERE user_id IN (OLD.user_id, NEW.user_id);
END;
