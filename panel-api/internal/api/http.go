package api

import (
	"context"
	"encoding/json"
	"io/fs"
	"log"
	"net"
	"net/http"
	"path"
	"strings"
	"sync"
	"time"
)

type Pinger interface {
	Ping(context.Context) (map[string]any, error)
}

type limiter struct {
	mu    sync.Mutex
	start time.Time
	count int
}

func (l *limiter) allow() bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if time.Since(l.start) >= time.Minute {
		l.start = time.Now()
		l.count = 0
	}
	if l.count >= 120 {
		return false
	}
	l.count++
	return true
}
func localHost(host string) bool {
	if h, _, e := net.SplitHostPort(host); e == nil {
		host = h
	}
	return host == "localhost" || host == "127.0.0.1"
}
func send(w http.ResponseWriter, code int, v any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(code)
	_ = json.NewEncoder(w).Encode(v)
}
func New(p Pinger, assets fs.FS, logger *log.Logger) http.Handler {
	return NewForHost(p, assets, logger, PanelHost{})
}
func NewForHost(p Pinger, assets fs.FS, logger *log.Logger, host PanelHost) http.Handler {
	l := &limiter{}
	slots := make(chan struct{}, 16)
	files := http.FileServer(http.FS(assets))
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Referrer-Policy", "no-referrer")
		h.Set("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
		if !host.Allows(r.Host) {
			http.Error(w, "Invalid host", http.StatusForbidden)
			return
		}
		// A link from another site may navigate to the public UI shell.
		// Never extend this exception to API calls, subresources or iframes.
		uiNavigation := r.Method == http.MethodGet && r.URL.Path == "/" &&
			r.Header.Get("Sec-Fetch-Mode") == "navigate" &&
			r.Header.Get("Sec-Fetch-Dest") == "document"
		if r.Header.Get("Sec-Fetch-Site") == "cross-site" && !uiNavigation {
			http.Error(w, "Cross-site request rejected", http.StatusForbidden)
			return
		}
		if r.Method != http.MethodGet && r.Method != http.MethodHead {
			h.Set("Allow", "GET, HEAD")
			http.Error(w, "Method not allowed", 405)
			return
		}
		switch r.URL.Path {
		case "/api/v1/health":
			send(w, 200, map[string]string{"status": "ok"})
			return
		case "/api/v1/agent/ping":
			if !l.allow() {
				h.Set("Retry-After", "60")
				send(w, 429, map[string]string{"status": "rate_limited"})
				return
			}
			select {
			case slots <- struct{}{}:
				defer func() { <-slots }()
			default:
				send(w, 503, map[string]string{"status": "unavailable"})
				return
			}
			result, err := p.Ping(r.Context())
			if err != nil {
				logger.Print("agent ping failed")
				send(w, 503, map[string]string{"status": "unavailable"})
				return
			}
			send(w, 200, result)
			return
		}
		if strings.HasPrefix(r.URL.Path, "/api/") || r.URL.Path == "/api" {
			send(w, 404, map[string]string{"status": "not_found"})
			return
		}
		name := strings.TrimPrefix(r.URL.Path, "/")
		if name == "" {
			name = "index.html"
		}
		if !fs.ValidPath(name) || path.Clean(name) != name {
			http.NotFound(w, r)
			return
		}
		for _, part := range strings.Split(name, "/") {
			if strings.HasPrefix(part, ".") {
				http.NotFound(w, r)
				return
			}
		}
		if name != "index.html" && !strings.HasPrefix(name, "assets/") {
			http.NotFound(w, r)
			return
		}
		info, e := fs.Stat(assets, name)
		if e != nil || !info.Mode().IsRegular() {
			http.NotFound(w, r)
			return
		}
		if name == "index.html" {
			h.Set("Cache-Control", "no-store")
		} else {
			h.Set("Cache-Control", "public, max-age=31536000, immutable")
		}
		files.ServeHTTP(w, r)
	})
}
