//go:build linux

package storage

import (
	"context"
	"database/sql"
	"errors"
	"regexp"
	"strings"
	"time"
)

var ErrHostingQuota = errors.New("hosting site limit reached")
var ErrHostingInput = errors.New("invalid hosting account or domain")
var ErrHostingPackageInUse = errors.New("hosting package is assigned")
var hostingPackageName = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{1,30}[a-z0-9]$`)
var hostingLabel = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`)
var hostingDBIdent = regexp.MustCompile(`^bc_[0-9]+_[a-z0-9_]{1,20}$`)

type HostingResourceLimits struct {
	CPUQuotaPercent int `json:"cpu_quota_percent"`
	MemoryMaxMB     int `json:"memory_max_mb"`
	TasksMax        int `json:"tasks_max"`
	DiskQuotaMB     int `json:"disk_quota_mb"`
	InodeQuota      int `json:"inode_quota"`
	MaxDatabases    int `json:"max_databases"`
	IOBandwidthMBps int `json:"io_bandwidth_mbps"`
	IOIOPSMax       int `json:"io_iops_max"`
}

func DefaultHostingResourceLimits() HostingResourceLimits {
	return HostingResourceLimits{CPUQuotaPercent: 50, MemoryMaxMB: 128, TasksMax: 32, DiskQuotaMB: 1024, InodeQuota: 25000, MaxDatabases: 2}
}

func validResourceLimits(r HostingResourceLimits) bool {
	return r.CPUQuotaPercent >= 10 && r.CPUQuotaPercent <= 800 &&
		r.MemoryMaxMB >= 32 && r.MemoryMaxMB <= 65536 &&
		r.TasksMax >= 8 && r.TasksMax <= 4096 &&
		r.DiskQuotaMB >= 64 && r.DiskQuotaMB <= 1048576 &&
		r.InodeQuota >= 500 && r.InodeQuota <= 10000000 &&
		r.MaxDatabases >= 0 && r.MaxDatabases <= 100 &&
		r.IOBandwidthMBps >= 0 && r.IOBandwidthMBps <= 10240 &&
		(r.IOIOPSMax == 0 || (r.IOIOPSMax >= 10 && r.IOIOPSMax <= 1000000))
}

type HostingAccount struct {
	UserID            int64  `json:"user_id"`
	Login             string `json:"login"`
	Enabled           bool   `json:"enabled"`
	MaxSites          int    `json:"max_sites"`
	UsedSites         int    `json:"used_sites"`
	PackageName       string `json:"package_name"`
	CPUQuotaPercent   int    `json:"cpu_quota_percent"`
	MemoryMaxMB       int    `json:"memory_max_mb"`
	TasksMax          int    `json:"tasks_max"`
	DiskQuotaMB       int    `json:"disk_quota_mb"`
	InodeQuota        int    `json:"inode_quota"`
	MaxDatabases      int    `json:"max_databases"`
	IOBandwidthMBps   int    `json:"io_bandwidth_mbps"`
	IOIOPSMax         int    `json:"io_iops_max"`
	UsedDatabases     int    `json:"used_databases"`
	LifecycleState    string `json:"lifecycle_state"`
	LifecycleRevision int64  `json:"lifecycle_revision"`
	LifecycleFailed   int    `json:"lifecycle_failed"`
	LifecycleEligible bool   `json:"lifecycle_eligible"`
}
type SiteOwner struct {
	Domain string `json:"domain"`
	UserID int64  `json:"user_id"`
	Login  string `json:"login"`
}
type HostingPackage struct {
	Name            string `json:"name"`
	MaxSites        int    `json:"max_sites"`
	CPUQuotaPercent int    `json:"cpu_quota_percent"`
	MemoryMaxMB     int    `json:"memory_max_mb"`
	TasksMax        int    `json:"tasks_max"`
	DiskQuotaMB     int    `json:"disk_quota_mb"`
	InodeQuota      int    `json:"inode_quota"`
	MaxDatabases    int    `json:"max_databases"`
	IOBandwidthMBps int    `json:"io_bandwidth_mbps"`
	IOIOPSMax       int    `json:"io_iops_max"`
}
type HostingDatabase struct {
	DBName    string `json:"db_name"`
	UserID    int64  `json:"user_id"`
	Login     string `json:"login"`
	DBUser    string `json:"db_user"`
	State     string `json:"state"`
	CreatedAt int64  `json:"created_at"`
}
type HostingInventory struct {
	Packages []HostingPackage `json:"packages"`
	Accounts []HostingAccount `json:"accounts"`
	Owners   []SiteOwner      `json:"owners"`
}

func validHostingDomain(domain string) bool {
	if len(domain) > 253 || !strings.HasSuffix(domain, ".test") {
		return false
	}
	for _, label := range strings.Split(domain, ".") {
		if !hostingLabel.MatchString(label) {
			return false
		}
	}
	return true
}

// HostingDomainsForPlan rechecks administrator access and returns all domains
// for one enabled hosting account from a single database snapshot.
func (s *Store) HostingDomainsForPlan(ctx context.Context, d [32]byte, userID int64, now time.Time) ([]string, error) {
	tx, err := s.db.BeginTx(ctx, nil)
	if err != nil {
		return nil, err
	}
	defer tx.Rollback()
	if _, _, err = actor(ctx, tx, d, true, now.Unix()); err != nil {
		return nil, err
	}
	var exists int
	if err = tx.QueryRowContext(ctx, `SELECT 1 FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=? AND u.enabled=1`, userID).Scan(&exists); err != nil {
		if errors.Is(err, sql.ErrNoRows) {
			return nil, ErrAccountNotFound
		}
		return nil, err
	}
	var native bool
	if err = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE user_id=?)`, userID).Scan(&native); err != nil {
		return nil, err
	}
	if native {
		return nil, ErrAccountConflict
	}
	rows, err := tx.QueryContext(ctx, `SELECT domain FROM hosting_site_owners WHERE user_id=? ORDER BY domain LIMIT 101`, userID)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var domains []string
	for rows.Next() {
		var domain string
		if err = rows.Scan(&domain); err != nil {
			return nil, err
		}
		domains = append(domains, domain)
	}
	return domains, rows.Err()
}

// Admin manages all hosting metadata. All other users receive only their own
// account and ownership rows, regardless of a separately delegated read role.
func (s *Store) HostingInventory(ctx context.Context, d [32]byte, admin bool, now time.Time) (HostingInventory, error) {
	out := HostingInventory{Packages: []HostingPackage{}, Accounts: []HostingAccount{}, Owners: []SiteOwner{}}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return out, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return out, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT u.id,u.login_name,u.enabled,h.max_sites,COALESCE(h.package_name,''),h.cpu_quota_percent,h.memory_max_mb,h.tasks_max,h.disk_quota_mb,h.inode_quota,h.max_databases,h.io_bandwidth_mbps,h.io_iops_max,(SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=u.id),(SELECT count(*) FROM hosting_databases db WHERE db.user_id=u.id),CASE WHEN l.termination_pending=1 THEN 'terminating' ELSE COALESCE(l.phase,'active') END,COALESCE(l.revision,0),
    (SELECT count(*) FROM hosting_account_resume_domains r JOIN hosting_managed_domains m ON m.domain=r.domain WHERE r.user_id=u.id AND m.state='failed') + COALESCE(l.db_sync_pending, 0),
    (u.enabled=1 AND u.role='user' AND NOT EXISTS(SELECT 1 FROM role_assignments WHERE user_id=u.id)
     AND (EXISTS(SELECT 1 FROM hosting_managed_domains WHERE user_id=u.id) OR EXISTS(SELECT 1 FROM hosting_databases WHERE user_id=u.id))
     AND NOT EXISTS(SELECT 1 FROM hosting_site_owners o WHERE o.user_id=u.id AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains m WHERE m.domain=o.domain AND m.user_id=o.user_id))
     AND NOT EXISTS(SELECT 1 FROM hosting_databases WHERE user_id=u.id AND state<>'active')
     AND NOT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE user_id=u.id AND (state<>'active' OR operation<>'apply' OR generation>=2147483646)))
    FROM hosting_accounts h JOIN users u ON u.id=h.user_id LEFT JOIN hosting_account_lifecycle l ON l.user_id=u.id WHERE (? OR u.id=?) ORDER BY u.login_name LIMIT 101`, admin, a.ID)
	if e != nil {
		return out, e
	}
	for rows.Next() {
		var v HostingAccount
		if e = rows.Scan(&v.UserID, &v.Login, &v.Enabled, &v.MaxSites, &v.PackageName, &v.CPUQuotaPercent, &v.MemoryMaxMB, &v.TasksMax, &v.DiskQuotaMB, &v.InodeQuota, &v.MaxDatabases, &v.IOBandwidthMBps, &v.IOIOPSMax, &v.UsedSites, &v.UsedDatabases, &v.LifecycleState, &v.LifecycleRevision, &v.LifecycleFailed, &v.LifecycleEligible); e != nil {
			rows.Close()
			return out, e
		}
		out.Accounts = append(out.Accounts, v)
	}
	if e = rows.Err(); e != nil {
		rows.Close()
		return out, e
	}
	if e = rows.Close(); e != nil {
		return out, e
	}
	rows, e = tx.QueryContext(ctx, `SELECT o.domain,u.id,u.login_name FROM hosting_site_owners o JOIN users u ON u.id=o.user_id WHERE (? OR u.id=?) ORDER BY o.domain LIMIT 101`, admin, a.ID)
	if e != nil {
		return out, e
	}
	defer rows.Close()
	for rows.Next() {
		var v SiteOwner
		if e = rows.Scan(&v.Domain, &v.UserID, &v.Login); e != nil {
			return out, e
		}
		out.Owners = append(out.Owners, v)
	}
	if e = rows.Err(); e != nil {
		return out, e
	}
	if e = rows.Close(); e != nil {
		return out, e
	}
	if admin {
		rows, e = tx.QueryContext(ctx, `SELECT name,max_sites,cpu_quota_percent,memory_max_mb,tasks_max,disk_quota_mb,inode_quota,max_databases,io_bandwidth_mbps,io_iops_max FROM hosting_packages ORDER BY name LIMIT 101`)
		if e != nil {
			return out, e
		}
		defer rows.Close()
		for rows.Next() {
			var p HostingPackage
			if e = rows.Scan(&p.Name, &p.MaxSites, &p.CPUQuotaPercent, &p.MemoryMaxMB, &p.TasksMax, &p.DiskQuotaMB, &p.InodeQuota, &p.MaxDatabases, &p.IOBandwidthMBps, &p.IOIOPSMax); e != nil {
				return out, e
			}
			out.Packages = append(out.Packages, p)
		}
		if e = rows.Err(); e != nil {
			return out, e
		}
		if e = rows.Close(); e != nil {
			return out, e
		}
	}
	if len(out.Accounts) > 100 || len(out.Owners) > 100 || len(out.Packages) > 100 {
		return out, ErrHostingQuota
	}
	return out, tx.Commit()
}

// Upsert a quota for an existing, enabled panel user. Zero removes the
// hosting account only when no domains are assigned.
func (s *Store) PutHostingAccount(ctx context.Context, d [32]byte, login string, max int, now time.Time) error {
	return s.PutHostingAccountPackageLimits(ctx, d, login, max, "", DefaultHostingResourceLimits(), now)
}

// A named package supplies the effective quota. Manual quotas detach the package.
func (s *Store) PutHostingAccountPackage(ctx context.Context, d [32]byte, login string, max int, packageName string, now time.Time) error {
	return s.PutHostingAccountPackageLimits(ctx, d, login, max, packageName, DefaultHostingResourceLimits(), now)
}

func (s *Store) PutHostingAccountPackageLimits(ctx context.Context, d [32]byte, login string, max int, packageName string, limits HostingResourceLimits, now time.Time) error {
	if max < 0 || max > 100 || login == "" || (packageName != "" && (max != 0 || !hostingPackageName.MatchString(packageName))) {
		return ErrHostingInput
	}
	if packageName == "" && max > 0 && !validResourceLimits(limits) {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return e
	}
	var id int64
	var enabled bool
	e = tx.QueryRowContext(ctx, `SELECT id,enabled FROM users WHERE login_name=?`, login).Scan(&id, &enabled)
	if errors.Is(e, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if e != nil {
		return e
	}
	var selected any
	if packageName != "" {
		e = tx.QueryRowContext(ctx, `SELECT max_sites,cpu_quota_percent,memory_max_mb,tasks_max,disk_quota_mb,inode_quota,max_databases,io_bandwidth_mbps,io_iops_max FROM hosting_packages WHERE name=?`, packageName).Scan(&max, &limits.CPUQuotaPercent, &limits.MemoryMaxMB, &limits.TasksMax, &limits.DiskQuotaMB, &limits.InodeQuota, &limits.MaxDatabases, &limits.IOBandwidthMBps, &limits.IOIOPSMax)
		if errors.Is(e, sql.ErrNoRows) {
			return ErrAccountNotFound
		}
		if e != nil {
			return e
		}
		selected = packageName
	}
	phase, _, e := lifecycleState(ctx, tx, id)
	if e != nil {
		return e
	}
	if phase != "active" || (!enabled && max != 0) {
		return ErrAccountConflict
	}
	var used, count, exists, usedDBs int
	if e = tx.QueryRowContext(ctx, `SELECT (SELECT count(*) FROM hosting_site_owners WHERE user_id=?),(SELECT count(*) FROM hosting_accounts),(SELECT count(*) FROM hosting_accounts WHERE user_id=?),(SELECT count(*) FROM hosting_databases WHERE user_id=?)`, id, id, id).Scan(&used, &count, &exists, &usedDBs); e != nil {
		return e
	}
	if used > max || (max == 0 && usedDBs > 0) || (max > 0 && usedDBs > limits.MaxDatabases) || max > 0 && count >= 100 && exists == 0 {
		return ErrHostingQuota
	}
	if max == 0 {
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_accounts WHERE user_id=?`, id); e != nil {
			return e
		}
		if e = audit(ctx, tx, a.ID, id, "hosting.account.remove", now.Unix()); e != nil {
			return e
		}
		return tx.Commit()
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_accounts(user_id,max_sites,package_name,cpu_quota_percent,memory_max_mb,tasks_max,disk_quota_mb,inode_quota,max_databases,io_bandwidth_mbps,io_iops_max,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET max_sites=excluded.max_sites,package_name=excluded.package_name,cpu_quota_percent=excluded.cpu_quota_percent,memory_max_mb=excluded.memory_max_mb,tasks_max=excluded.tasks_max,disk_quota_mb=excluded.disk_quota_mb,inode_quota=excluded.inode_quota,max_databases=excluded.max_databases,io_bandwidth_mbps=excluded.io_bandwidth_mbps,io_iops_max=excluded.io_iops_max,updated_at=MAX(hosting_accounts.updated_at,excluded.updated_at)`, id, max, selected, limits.CPUQuotaPercent, limits.MemoryMaxMB, limits.TasksMax, limits.DiskQuotaMB, limits.InodeQuota, limits.MaxDatabases, limits.IOBandwidthMBps, limits.IOIOPSMax, now.Unix()); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, id, "hosting.account.update", now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

// Only the administrator may assign/reassign an existing verified inventory
// entry. Zero returns the site to the administrator-managed unassigned pool.
// This grants metadata visibility only, never OS-level file access.
func (s *Store) AssignHostingSite(ctx context.Context, d [32]byte, domain string, userID int64, now time.Time) error {
	if !validHostingDomain(domain) || userID < 0 {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return e
	}
	var managed bool
	if e = tx.QueryRowContext(ctx, `SELECT EXISTS(SELECT 1 FROM hosting_managed_domains WHERE domain=?)`, domain).Scan(&managed); e != nil {
		return e
	}
	if managed {
		return ErrAccountConflict
	}
	if userID == 0 {
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_site_owners WHERE domain=?`, domain); e != nil {
			return e
		}
		if e = audit(ctx, tx, a.ID, a.ID, "hosting.site.unassign", now.Unix()); e != nil {
			return e
		}
		return tx.Commit()
	}
	var max, used, total int
	var enabled bool
	e = tx.QueryRowContext(ctx, `SELECT h.max_sites,u.enabled,(SELECT count(*) FROM hosting_site_owners WHERE user_id=h.user_id AND domain<>?),(SELECT count(*) FROM hosting_site_owners WHERE domain<>?) FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE u.id=?`, domain, domain, userID).Scan(&max, &enabled, &used, &total)
	if errors.Is(e, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if e != nil {
		return e
	}
	if !enabled {
		return ErrAccountConflict
	}
	if used >= max || total >= 100 {
		return ErrHostingQuota
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_site_owners(domain,user_id,updated_at) VALUES (?,?,?) ON CONFLICT(domain) DO UPDATE SET user_id=excluded.user_id,updated_at=MAX(hosting_site_owners.updated_at,excluded.updated_at)`, domain, userID, now.Unix()); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, userID, "hosting.site.assign", now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

// PutHostingPackage updates the package and all attached effective quotas in
// one transaction. Refuse lowering a quota beneath any attached account's use.
func (s *Store) PutHostingPackage(ctx context.Context, d [32]byte, name string, max int, remove bool, now time.Time) error {
	return s.PutHostingPackageLimits(ctx, d, name, max, DefaultHostingResourceLimits(), remove, now)
}

func (s *Store) PutHostingPackageLimits(ctx context.Context, d [32]byte, name string, max int, limits HostingResourceLimits, remove bool, now time.Time) error {
	if !hostingPackageName.MatchString(name) || (!remove && (max < 1 || max > 100 || !validResourceLimits(limits))) || (remove && max != 0) {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, true, now.Unix())
	if e != nil {
		return e
	}
	var count, exists, linked, over, overDB int
	if e = tx.QueryRowContext(ctx, `SELECT (SELECT count(*) FROM hosting_packages),(SELECT count(*) FROM hosting_packages WHERE name=?),(SELECT count(*) FROM hosting_accounts WHERE package_name=?),(SELECT count(*) FROM hosting_accounts h WHERE h.package_name=? AND (SELECT count(*) FROM hosting_site_owners o WHERE o.user_id=h.user_id)>?),(SELECT count(*) FROM hosting_accounts h WHERE h.package_name=? AND (SELECT count(*) FROM hosting_databases db WHERE db.user_id=h.user_id)>?)`, name, name, name, max, name, limits.MaxDatabases).Scan(&count, &exists, &linked, &over, &overDB); e != nil {
		return e
	}
	// Do not change desired limits while a linked account is suspended: the
	// normal package worker deliberately skips login-disabled accounts.
	var suspended int
	if e = tx.QueryRowContext(ctx, `SELECT count(*) FROM hosting_account_lifecycle l JOIN hosting_accounts h ON h.user_id=l.user_id WHERE h.package_name=? AND l.phase<>'active'`, name).Scan(&suspended); e != nil {
		return e
	}
	if suspended != 0 && !remove {
		return ErrAccountConflict
	}
	code := "hosting.package.update"
	if remove {
		if exists == 0 {
			return ErrAccountNotFound
		}
		if linked > 0 {
			return ErrHostingPackageInUse
		}
		if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_packages WHERE name=?`, name); e != nil {
			return e
		}
		code = "hosting.package.delete"
	} else {
		if over > 0 || overDB > 0 || count >= 100 && exists == 0 {
			return ErrHostingQuota
		}
		if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_packages(name,max_sites,cpu_quota_percent,memory_max_mb,tasks_max,disk_quota_mb,inode_quota,max_databases,io_bandwidth_mbps,io_iops_max,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET max_sites=excluded.max_sites,cpu_quota_percent=excluded.cpu_quota_percent,memory_max_mb=excluded.memory_max_mb,tasks_max=excluded.tasks_max,disk_quota_mb=excluded.disk_quota_mb,inode_quota=excluded.inode_quota,max_databases=excluded.max_databases,io_bandwidth_mbps=excluded.io_bandwidth_mbps,io_iops_max=excluded.io_iops_max,updated_at=MAX(hosting_packages.updated_at,excluded.updated_at)`, name, max, limits.CPUQuotaPercent, limits.MemoryMaxMB, limits.TasksMax, limits.DiskQuotaMB, limits.InodeQuota, limits.MaxDatabases, limits.IOBandwidthMBps, limits.IOIOPSMax, now.Unix()); e != nil {
			return e
		}
		if _, e = tx.ExecContext(ctx, `UPDATE hosting_accounts SET max_sites=?,cpu_quota_percent=?,memory_max_mb=?,tasks_max=?,disk_quota_mb=?,inode_quota=?,max_databases=?,io_bandwidth_mbps=?,io_iops_max=?,updated_at=MAX(updated_at,?) WHERE package_name=?`, max, limits.CPUQuotaPercent, limits.MemoryMaxMB, limits.TasksMax, limits.DiskQuotaMB, limits.InodeQuota, limits.MaxDatabases, limits.IOBandwidthMBps, limits.IOIOPSMax, now.Unix(), name); e != nil {
			return e
		}
	}
	if e = audit(ctx, tx, a.ID, a.ID, code, now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

// ListHostingDatabases returns managed MariaDB databases visible to the caller
// (all for admin, strictly own databases for ordinary accounts).
func (s *Store) ListHostingDatabases(ctx context.Context, d [32]byte, admin bool, now time.Time) ([]HostingDatabase, error) {
	out := []HostingDatabase{}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return out, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return out, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT db.db_name,u.id,u.login_name,db.db_user,db.state,db.created_at FROM hosting_databases db JOIN users u ON u.id=db.user_id WHERE (? OR u.id=?) ORDER BY db.db_name LIMIT 201`, admin, a.ID)
	if e != nil {
		return out, e
	}
	defer rows.Close()
	for rows.Next() {
		var v HostingDatabase
		if e = rows.Scan(&v.DBName, &v.UserID, &v.Login, &v.DBUser, &v.State, &v.CreatedAt); e != nil {
			return out, e
		}
		out = append(out, v)
	}
	return out, rows.Err()
}

// CreateHostingDatabase reserves a managed database name in 'creating' state
// under the account's max_databases quota. Ordinary users may only create for themselves.
func (s *Store) CreateHostingDatabase(ctx context.Context, d [32]byte, admin bool, targetUserID int64, dbName, dbUser string, now time.Time) error {
	if len(dbName) > 32 || len(dbUser) > 32 || !hostingDBIdent.MatchString(dbName) || !hostingDBIdent.MatchString(dbUser) {
		return ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return e
	}
	uid := a.ID
	if admin && targetUserID > 0 {
		uid = targetUserID
	} else if !admin && targetUserID != 0 && targetUserID != a.ID {
		return ErrForbidden
	}
	var enabled bool
	var maxDBs, usedDBs, exists int
	e = tx.QueryRowContext(ctx, `SELECT u.enabled,h.max_databases,(SELECT count(*) FROM hosting_databases WHERE user_id=h.user_id),(SELECT count(*) FROM hosting_databases WHERE db_name=? OR db_user=?) FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.user_id=?`, dbName, dbUser, uid).Scan(&enabled, &maxDBs, &usedDBs, &exists)
	if errors.Is(e, sql.ErrNoRows) {
		return ErrAccountNotFound
	}
	if e != nil {
		return e
	}
	if !enabled {
		return ErrAccountConflict
	}
	if exists > 0 {
		return ErrAccountConflict
	}
	if usedDBs >= maxDBs {
		return ErrHostingQuota
	}
	if _, e = tx.ExecContext(ctx, `INSERT INTO hosting_databases(db_name,user_id,db_user,state,created_at) VALUES (?,?,?,'creating',?)`, dbName, uid, dbUser, now.Unix()); e != nil {
		return e
	}
	if e = audit(ctx, tx, a.ID, uid, "hosting.database.create", now.Unix()); e != nil {
		return e
	}
	return tx.Commit()
}

// SetHostingDatabaseState transitions a managed database's durable lifecycle
// state after verifying ownership. Preserves the tracking record across worker failures.
func (s *Store) SetHostingDatabaseState(ctx context.Context, d [32]byte, admin bool, dbName, state string, now time.Time) (int64, error) {
	if len(dbName) > 32 || !hostingDBIdent.MatchString(dbName) {
		return 0, ErrHostingInput
	}
	switch state {
	case "active", "deleting", "failed":
	default:
		return 0, ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return 0, e
	}
	var ownerID int64
	e = tx.QueryRowContext(ctx, `SELECT user_id FROM hosting_databases WHERE db_name=?`, dbName).Scan(&ownerID)
	if errors.Is(e, sql.ErrNoRows) {
		return 0, ErrAccountNotFound
	}
	if e != nil {
		return 0, e
	}
	if !admin && ownerID != a.ID {
		return 0, ErrForbidden
	}
	if _, e = tx.ExecContext(ctx, `UPDATE hosting_databases SET state=? WHERE db_name=?`, state, dbName); e != nil {
		return 0, e
	}
	return ownerID, tx.Commit()
}

// DeleteHostingDatabase removes a managed database record after verifying ownership
// and after the MariaDB drop has been confirmed.
func (s *Store) DeleteHostingDatabase(ctx context.Context, d [32]byte, admin bool, dbName string, now time.Time) (int64, error) {
	if len(dbName) > 32 || !hostingDBIdent.MatchString(dbName) {
		return 0, ErrHostingInput
	}
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	a, _, e := actor(ctx, tx, d, admin, now.Unix())
	if e != nil {
		return 0, e
	}
	var ownerID int64
	e = tx.QueryRowContext(ctx, `SELECT user_id FROM hosting_databases WHERE db_name=?`, dbName).Scan(&ownerID)
	if errors.Is(e, sql.ErrNoRows) {
		return 0, ErrAccountNotFound
	}
	if e != nil {
		return 0, e
	}
	if !admin && ownerID != a.ID {
		return 0, ErrForbidden
	}
	if _, e = tx.ExecContext(ctx, `DELETE FROM hosting_databases WHERE db_name=?`, dbName); e != nil {
		return 0, e
	}
	if e = audit(ctx, tx, a.ID, ownerID, "hosting.database.delete", now.Unix()); e != nil {
		return 0, e
	}
	return ownerID, tx.Commit()
}

// HostingAccountIDByLogin resolves a panel login to its stable user ID.
func (s *Store) HostingAccountIDByLogin(ctx context.Context, d [32]byte, login string, now time.Time) (int64, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return 0, e
	}
	defer tx.Rollback()
	if _, _, e = actor(ctx, tx, d, true, now.Unix()); e != nil {
		return 0, e
	}
	var id int64
	e = tx.QueryRowContext(ctx, `SELECT id FROM users WHERE login_name=?`, login).Scan(&id)
	if errors.Is(e, sql.ErrNoRows) {
		return 0, ErrAccountNotFound
	}
	return id, e
}

// HostingAccountIDsByPackage returns all enabled hosting account user IDs linked to a package.
func (s *Store) HostingAccountIDsByPackage(ctx context.Context, d [32]byte, packageName string, now time.Time) ([]int64, error) {
	tx, e := s.db.BeginTx(ctx, nil)
	if e != nil {
		return nil, e
	}
	defer tx.Rollback()
	if _, _, e = actor(ctx, tx, d, true, now.Unix()); e != nil {
		return nil, e
	}
	rows, e := tx.QueryContext(ctx, `SELECT h.user_id FROM hosting_accounts h JOIN users u ON u.id=h.user_id WHERE h.package_name=? AND u.enabled=1 ORDER BY h.user_id LIMIT 101`, packageName)
	if e != nil {
		return nil, e
	}
	defer rows.Close()
	var ids []int64
	for rows.Next() {
		var id int64
		if e = rows.Scan(&id); e != nil {
			return nil, e
		}
		ids = append(ids, id)
	}
	return ids, rows.Err()
}

// HostingAccountOperational reports whether the account has enabled login and an
// active hosting lifecycle phase, refusing DB maintenance on suspended accounts.
func (s *Store) HostingAccountOperational(ctx context.Context, userID int64) (bool, error) {
	var enabled bool
	var phase string
	err := s.db.QueryRowContext(ctx, `SELECT u.enabled,COALESCE(l.phase,'active') FROM hosting_accounts h JOIN users u ON u.id=h.user_id LEFT JOIN hosting_account_lifecycle l ON l.user_id=u.id WHERE h.user_id=?`, userID).Scan(&enabled, &phase)
	if errors.Is(err, sql.ErrNoRows) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	return enabled && phase == "active", nil
}
