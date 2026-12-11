package api

import (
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
		sites = append(sites, PreviewSite{domain, filepath.Join(previewDocumentRoot, domain)})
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
