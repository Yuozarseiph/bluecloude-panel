package api

import (
	"crypto/sha256"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"

	"hosting-panel/panel-api/internal/storage"
)

const previewConfigDir = "/etc/hosting-panel/preview-sites"
const previewDocumentRoot = "/var/lib/bluecloude-preview-sites"
const previewListener = "127.0.0.1:8080"

var previewLabel = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`)

func validPreviewDomain(domain string) bool {
	if len(domain) > 253 || !strings.HasSuffix(domain, ".test") {
		return false
	}
	for _, label := range strings.Split(domain, ".") {
		if !previewLabel.MatchString(label) {
			return false
		}
	}
	return true
}

type PreviewSite struct {
	Domain       string `json:"domain"`
	DocumentRoot string `json:"document_root"`
	PHPPreview   bool   `json:"php_preview"`
	PHPDynamic   bool   `json:"php_dynamic"`
	Managed      bool   `json:"managed"`
	Suspended    bool   `json:"suspended"`
	RoutePending bool   `json:"route_pending"`
	ManagedOwner int64  `json:"-"`
}

type PreviewSites struct {
	dir   string
	owner uint32
}

func NewPreviewSites() *PreviewSites { return &PreviewSites{previewConfigDir, 0} }
func NewPreviewSitesForDomain(domain string) Management {
	return &panelDomainInventory{NewPreviewSites(), domain}
}

type panelDomainInventory struct {
	sites  *PreviewSites
	domain string
}

func (p *panelDomainInventory) ServeManagement(w http.ResponseWriter, r *http.Request, s storage.Session, token string) bool {
	return p.sites.serve(w, r, s, token, p.domain)
}

func ownedPreviewPath(info os.FileInfo, owner uint32, directory bool) bool {
	st, ok := info.Sys().(*syscall.Stat_t)
	return ok && st.Uid == owner && info.Mode().Perm()&0022 == 0 && ((directory && info.IsDir()) || (!directory && info.Mode().IsRegular() && st.Nlink == 1))
}

// A marker records configuration, not service health. Only the root operator
// can publish it. Reject invalid marker paths and contents rather than treating
// an unsafe marker as a live runtime.
func phpPreviewConfigured(dir, domain string, owner uint32) (bool, error) {
	if !validPreviewDomain(domain) {
		return false, fmt.Errorf("invalid PHP preview domain")
	}
	info, err := os.Lstat(dir)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !ownedPreviewPath(info, owner, true) || info.Mode().Perm() != 0755 {
		return false, fmt.Errorf("unsafe PHP preview registry")
	}
	path := filepath.Join(dir, domain)
	info, err = os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return false, nil
	}
	if err != nil {
		return false, err
	}
	if !ownedPreviewPath(info, owner, false) || info.Mode().Perm() != 0644 || info.Size() != 27 {
		return false, fmt.Errorf("unsafe PHP preview marker")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return false, err
	}
	digest := sha256.Sum256([]byte(domain))
	if string(raw) != fmt.Sprintf("bcphp-%x\n", digest[:10]) {
		return false, fmt.Errorf("invalid PHP preview marker")
	}
	return true, nil
}

var activePreviewRoot = regexp.MustCompile(`^(bcacct-[1-9][0-9]{0,18}) ([a-z0-9][a-z0-9._/-]{0,252})\n$`)
var activeRootSegment = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]*$`)

func previewActiveRoot(dir, domain string, owner uint32) (string, bool, error) {
	marker := filepath.Join(dir, ".active-roots", domain)
	info, err := os.Lstat(marker)
	if errors.Is(err, os.ErrNotExist) {
		return filepath.Join(previewDocumentRoot, domain), false, nil
	}
	if err != nil {
		return "", false, err
	}
	if !ownedPreviewPath(info, owner, false) || info.Size() > 300 {
		return "", false, fmt.Errorf("unsafe active document root")
	}
	raw, err := os.ReadFile(marker)
	if err != nil {
		return "", false, err
	}
	parts := activePreviewRoot.FindStringSubmatch(string(raw))
	if len(parts) != 3 {
		return "", false, fmt.Errorf("invalid active document root")
	}
	segments := strings.Split(parts[2], "/")
	if len(segments) > 8 {
		return "", false, fmt.Errorf("nested document root")
	}
	for _, part := range segments {
		if !activeRootSegment.MatchString(part) {
			return "", false, fmt.Errorf("unsafe active document root component")
		}
	}
	return filepath.Join("/home", parts[1], parts[2]), true, nil
}

var dynamicRootLine = regexp.MustCompile(`(?m)^    root /var/lib/bluecloude-preview-sites/\.account-homes/(bcacct-[1-9][0-9]{0,8})/([^;]+);$`)

// Derive the active route from root-controlled Nginx config, not the desired
// layout or the tenant filesystem. A malformed dynamic route fails closed.
func previewDynamicRoot(dir, domain string, owner uint32) (string, bool, error) {
	if !validPreviewDomain(domain) {
		return "", false, fmt.Errorf("invalid dynamic domain")
	}
	const signature = "fastcgi_pass unix:/run/bluecloude-php-bcacct-"
	read := func(file string) (string, error) {
		info, err := os.Lstat(file)
		if errors.Is(err, os.ErrNotExist) {
			return "", nil
		}
		if err != nil {
			return "", err
		}
		if !ownedPreviewPath(info, owner, false) || info.Size() > 32768 {
			return "", fmt.Errorf("unsafe dynamic site config")
		}
		raw, err := os.ReadFile(file)
		return string(raw), err
	}
	config, err := read(filepath.Join(dir, domain+".conf"))
	if err != nil {
		return "", false, err
	}
	tls, err := read(filepath.Join(filepath.Dir(dir), "preview-tls-conf", domain+".conf"))
	if err != nil {
		return "", false, err
	}
	if !strings.Contains(config, signature) && !strings.Contains(tls, signature) {
		return "", false, nil
	}
	parts := dynamicRootLine.FindStringSubmatch(config)
	tlsParts := dynamicRootLine.FindStringSubmatch(tls)
	if len(parts) != 3 || len(tlsParts) != 3 || parts[0] != tlsParts[0] || !validHostingRoot(parts[2]) {
		return "", false, fmt.Errorf("invalid dynamic site mapping")
	}
	for _, text := range []string{config, tls} {
		if !strings.Contains(text, "    server_name "+domain+";\n") || !strings.Contains(text, "fastcgi_pass unix:/run/bluecloude-php-"+parts[1]+"/fpm.sock;") || !strings.Contains(text, "fastcgi_param SCRIPT_FILENAME /home/"+parts[1]+"/"+parts[2]+"$fastcgi_script_name;") {
			return "", false, fmt.Errorf("invalid dynamic site mapping")
		}
	}
	return filepath.Join("/home", parts[1], parts[2]), true, nil
}

// A root-owned native route manifest is independent of the legacy static
// document root. During reconciliation never report a desired root as active.
func managedPreviewSite(dir, domain string, owner uint32) (PreviewSite, bool, error) {
	site := PreviewSite{Domain: domain, Managed: true}
	registry := filepath.Join(filepath.Dir(dir), "managed-domains")
	info, err := os.Lstat(registry)
	if errors.Is(err, os.ErrNotExist) {
		return site, false, nil
	}
	if err != nil {
		return site, false, err
	}
	if !ownedPreviewPath(info, owner, true) {
		return site, false, fmt.Errorf("unsafe native route registry")
	}
	marker := filepath.Join(registry, domain)
	info, err = os.Lstat(marker)
	if errors.Is(err, os.ErrNotExist) {
		return site, false, nil
	}
	if err != nil {
		return site, false, err
	}
	if !ownedPreviewPath(info, owner, false) || info.Size() > 4096 {
		return site, false, fmt.Errorf("unsafe native route manifest")
	}
	raw, err := os.ReadFile(marker)
	if err != nil {
		return site, false, err
	}
	type mapping struct {
		Domain    string `json:"domain"`
		UserID    int64  `json:"user_id"`
		Root      string `json:"relative_root"`
		Mode      string `json:"mode"`
		Suspended bool   `json:"suspended"`
	}
	var record struct {
		Generation int64    `json:"generation"`
		Pending    bool     `json:"pending"`
		Current    *mapping `json:"current"`
		Next       *mapping `json:"next"`
	}
	if err = json.Unmarshal(raw, &record); err != nil || record.Generation < 1 || record.Generation > 2147483647 {
		return site, false, fmt.Errorf("invalid native route manifest")
	}
	for _, v := range []*mapping{record.Current, record.Next} {
		if v != nil && (v.Domain != domain || v.UserID < 1 || v.UserID > 999999999 || !validHostingRoot(v.Root) || (v.Mode != "static" && v.Mode != "php")) {
			return site, false, fmt.Errorf("invalid native route mapping")
		}
	}
	if record.Pending {
		if record.Current != nil {
			site.ManagedOwner = record.Current.UserID
		} else if record.Next != nil {
			site.ManagedOwner = record.Next.UserID
		} else {
			return site, false, fmt.Errorf("missing pending native mapping")
		}
		site.RoutePending = true
		return site, true, nil
	}
	if record.Current == nil || record.Next != nil {
		return site, false, fmt.Errorf("invalid active native route")
	}
	site.ManagedOwner = record.Current.UserID
	site.DocumentRoot = filepath.Join("/home", fmt.Sprintf("bcacct-%d", record.Current.UserID), record.Current.Root)
	site.Suspended = record.Current.Suspended
	site.PHPDynamic = record.Current.Mode == "php" && !site.Suspended
	return site, true, nil
}

func listPreviewSites(dir string, owner uint32) ([]PreviewSite, error) {
	sites := []PreviewSite{}
	info, err := os.Lstat(dir)
	if errors.Is(err, os.ErrNotExist) {
		return sites, nil
	}
	if err != nil {
		return nil, err
	}
	if !ownedPreviewPath(info, owner, true) {
		return nil, fmt.Errorf("unsafe preview inventory directory")
	}
	entries, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	for _, entry := range entries {
		if !strings.HasSuffix(entry.Name(), ".conf") {
			continue
		}
		domain := strings.TrimSuffix(entry.Name(), ".conf")
		if !validPreviewDomain(domain) {
			return nil, fmt.Errorf("invalid preview domain inventory")
		}
		info, err := entry.Info()
		if err != nil {
			return nil, err
		}
		if !ownedPreviewPath(info, owner, false) {
			return nil, fmt.Errorf("unsafe preview inventory entry")
		}
		native, found, err := managedPreviewSite(dir, domain, owner)
		if err != nil {
			return nil, err
		}
		if found {
			sites = append(sites, native)
			if len(sites) > 100 {
				return nil, fmt.Errorf("preview inventory limit exceeded")
			}
			continue
		}
		phpEnabled, err := phpPreviewConfigured(filepath.Join(filepath.Dir(dir), "preview-php-enabled"), domain, owner)
		if err != nil {
			return nil, err
		}
		root, _, err := previewActiveRoot(previewDocumentRoot, domain, owner)
		if err != nil {
			return nil, err
		}
		dynamicRoot, dynamic, err := previewDynamicRoot(dir, domain, owner)
		if err != nil {
			return nil, err
		}
		if dynamic {
			root = dynamicRoot
		}
		sites = append(sites, PreviewSite{Domain: domain, DocumentRoot: root, PHPPreview: phpEnabled && !dynamic, PHPDynamic: dynamic})
		if len(sites) > 100 {
			return nil, fmt.Errorf("preview inventory limit exceeded")
		}
	}
	return sites, nil
}

func (p *PreviewSites) ServeManagement(w http.ResponseWriter, r *http.Request, s storage.Session, _ string) bool {
	return p.serve(w, r, s, "", "")
}
func (p *PreviewSites) serve(w http.ResponseWriter, r *http.Request, s storage.Session, _ string, domain string) bool {
	if r.URL.Path != "/api/v1/admin/preview-sites" {
		return false
	}
	if s.Role != "admin" && !s.Permissions.Domains {
		authStatus(w, 403, "forbidden")
		return true
	}
	if !requireMethod(w, r, http.MethodGet) {
		return true
	}
	sites, err := listPreviewSites(p.dir, p.owner)
	if err != nil {
		authStatus(w, 503, "preview_inventory_unavailable")
		return true
	}
	send(w, 200, map[string]any{"sites": sites, "listener": previewListener, "panel_domain": domain})
	return true
}
