package api

import (
	"fmt"
	"net"
	"os"
	"regexp"
	"strconv"
	"strings"
	"syscall"
)

// PanelHost is a fixed management origin. Never derive it from a forwarded
// header or a hosted website. Loopback recovery remains available.
type PanelHost struct {
	Domain string
	Port   int
}

var panelDNSLabel = regexp.MustCompile(`^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$`)

func ValidPanelDomain(domain string) bool {
	if len(domain) > 253 || !strings.HasSuffix(domain, ".test") {
		return false
	}
	for _, label := range strings.Split(domain, ".") {
		if !panelDNSLabel.MatchString(label) {
			return false
		}
	}
	return true
}

func (p PanelHost) Allows(host string) bool {
	if p.Port == 0 && p.Domain == "" {
		return localHost(host)
	} // legacy constructor used by existing tests
	if p.Port < 1024 || p.Port > 65535 {
		return false
	}
	port := strconv.Itoa(p.Port)
	if host == net.JoinHostPort("localhost", port) || host == net.JoinHostPort("127.0.0.1", port) {
		return true
	}
	return ValidPanelDomain(p.Domain) && host == net.JoinHostPort(p.Domain, port)
}

// ReservedPanelDomain also protects the management namespace below the hostname.
func ReservedPanelDomain(domain, panel string) bool {
	return panel != "" && (domain == panel || strings.HasSuffix(domain, "."+panel))
}

func LoadPanelDomain(path string) (string, error) {
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return "", nil
	} // first boot before provisioning
	if err != nil {
		return "", err
	}
	st, ok := info.Sys().(*syscall.Stat_t)
	if !ok || st.Uid != 0 || st.Nlink != 1 || !info.Mode().IsRegular() || info.Mode().Perm() != 0644 || info.Size() > 254 {
		return "", fmt.Errorf("unsafe panel-domain configuration")
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return "", err
	}
	domain := strings.TrimSuffix(string(raw), "\n")
	if !ValidPanelDomain(domain) {
		return "", fmt.Errorf("invalid panel-domain configuration")
	}
	return domain, nil
}
