package api

import (
	"fmt"
	"path"
	"regexp"
	"sort"
	"strings"
)

var hostingRootSegment = regexp.MustCompile(`^[a-z0-9][a-z0-9._-]{0,62}[a-z0-9]$|^[a-z0-9]$`)

type hostingRootPlan struct {
	UserID        int64             `json:"user_id"`
	LinuxName     string            `json:"linux_name"`
	Home          string            `json:"home"`
	PrimaryDomain string            `json:"primary_domain"`
	Roots         map[string]string `json:"relative_roots"`
}

// planHostingRoots calculates proposed paths. Provisioning must verify Linux
// identity and filesystem collisions before applying the plan.
func planHostingRoots(userID int64, sites []string, primary string, custom map[string]string) (hostingRootPlan, error) {
	var plan hostingRootPlan
	if userID <= 0 || !validPreviewDomain(primary) || len(sites) > 100 {
		return plan, fmt.Errorf("invalid hosting layout input")
	}

	name := fmt.Sprintf("bcacct-%d", userID)
	plan = hostingRootPlan{userID, name, path.Join("/home", name), primary, make(map[string]string, len(sites))}
	for _, domain := range sites {
		if _, exists := plan.Roots[domain]; exists || !validPreviewDomain(domain) {
			return hostingRootPlan{}, fmt.Errorf("invalid or duplicate domain")
		}
		root := domain
		if domain == primary {
			root = "public_html"
		}
		plan.Roots[domain] = root
	}
	if _, exists := plan.Roots[primary]; !exists {
		return hostingRootPlan{}, fmt.Errorf("primary domain must belong to the account")
	}
	for domain, root := range custom {
		if _, exists := plan.Roots[domain]; !exists || !validHostingRoot(root) {
			return hostingRootPlan{}, fmt.Errorf("invalid domain root override")
		}
		plan.Roots[domain] = root
	}

	roots := make([]string, 0, len(plan.Roots))
	for _, root := range plan.Roots {
		roots = append(roots, root)
	}
	sort.Strings(roots)
	for i, root := range roots {
		if i+1 < len(roots) && roots[i+1] == root {
			return hostingRootPlan{}, fmt.Errorf("duplicate document root")
		}
		// Prefix search includes the slash, so similarly named siblings are valid.
		prefix := root + "/"
		j := sort.SearchStrings(roots, prefix)
		if j < len(roots) && strings.HasPrefix(roots[j], prefix) {
			return hostingRootPlan{}, fmt.Errorf("nested document roots")
		}
	}
	return plan, nil
}

func validHostingRoot(root string) bool {
	if len(root) > 240 {
		return false
	}
	segments := strings.Split(root, "/")
	if len(segments) > 8 {
		return false
	}
	for _, segment := range segments {
		if !hostingRootSegment.MatchString(segment) {
			return false
		}
	}
	return true
}
