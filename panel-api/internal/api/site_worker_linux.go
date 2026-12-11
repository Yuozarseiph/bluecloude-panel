package api

import (
	"bufio"
	"context"
	"io"
	"net"
	"time"
)

const siteCreateSocket = "/run/hosting-panel/site-create.sock"

// The privileged helper has exactly one operation and accepts a validated DNS
// name, not shell fragments, paths, or arbitrary configuration.
func createStaticSite(ctx context.Context, socket, domain string) (int, string) {
	if !validPreviewDomain(domain) {
		return 400, "invalid_domain"
	}
	ctx, cancel := context.WithTimeout(ctx, 105*time.Second)
	defer cancel()
	c, e := (&net.Dialer{Timeout: 2 * time.Second}).DialContext(ctx, "unix", socket)
	if e != nil {
		return 503, "hosting_unavailable"
	}
	defer c.Close()
	deadline, _ := ctx.Deadline()
	_ = c.SetDeadline(deadline)
	if _, e = io.WriteString(c, domain+"\n"); e != nil {
		return 503, "hosting_unavailable"
	}
	// The helper may finish even if the HTTP client disconnects.
	result, e := bufio.NewReaderSize(io.LimitReader(c, 32), 32).ReadString('\n')
	if e != nil {
		return 503, "hosting_result_unknown"
	}
	switch result {
	case "ok\n":
		return 201, "ok"
	case "conflict\n":
		return 409, "domain_exists"
	case "invalid\n":
		return 400, "invalid_domain"
	default:
		return 503, "hosting_incomplete"
	}
}
