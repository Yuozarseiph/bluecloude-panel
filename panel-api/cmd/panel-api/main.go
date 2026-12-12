//go:build linux && phase1_auth

package main

import (
	"context"
	"crypto/tls"
	"errors"
	"flag"
	"fmt"
	"hosting-panel/contracts/protocol"
	"hosting-panel/panel-api/internal/api"
	"hosting-panel/panel-api/internal/auth"
	"hosting-panel/panel-api/internal/storage"
	"hosting-panel/panel-api/web"
	"io/fs"
	"log"
	_ "modernc.org/sqlite"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"
)

const version = "0.6.0"

func main() {
	port := flag.Int("port", 8443, "loopback HTTPS port")
	socket := flag.String("socket", "/run/hosting-panel/agent.sock", "agent Unix socket")
	contracts := flag.String("contracts", "contracts/agent/v1", "agent schemas")
	cert := flag.String("cert", "/etc/hosting-panel/tls/cert.pem", "TLS certificate")
	key := flag.String("key", "/etc/hosting-panel/tls/key.pem", "TLS key")
	state := flag.String("state-dir", "/var/lib/hosting-panel", "private SQLite state directory")
	showVersion := flag.Bool("version", false, "print version")
	flag.Parse()
	if *showVersion {
		fmt.Println(version)
		return
	}
	logger := log.New(os.Stderr, "panel-api ", log.LstdFlags|log.LUTC)
	if os.Geteuid() == 0 {
		logger.Fatal("API must not run as root")
	}
	if *port < 1024 || *port > 65535 {
		logger.Fatal("invalid port")
	}
	domain, err := api.LoadPanelDomain("/etc/hosting-panel/panel-domain")
	if err != nil {
		logger.Fatal(err)
	}
	host := api.PanelHost{Domain: domain, Port: *port}
	c, err := protocol.Load(*contracts)
	if err != nil {
		logger.Fatal(err)
	}
	assets := web.Files()
	if _, err = fs.Stat(assets, "index.html"); err != nil {
		logger.Fatal("UI not embedded; run installer/build.sh")
	}
	initCtx, cancelInit := context.WithTimeout(context.Background(), 30*time.Second)
	store, err := storage.Open(initCtx, *state)
	cancelInit()
	if err != nil {
		logger.Fatal(err)
	}
	defer store.Close()
	manager := api.NewManagerForDomain(store, *state, domain)
	srv := &http.Server{Addr: net.JoinHostPort("127.0.0.1", strconv.Itoa(*port)), Handler: api.NewAuthenticatedForHost(api.AgentClient{Socket: *socket, Contracts: c}, assets, logger, auth.NewLoginService(store), host, manager, api.NewPreviewSitesForDomain(domain)), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 115 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16 << 10, TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12}}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	recoveryDone := make(chan struct{})
	go func() {
		defer close(recoveryDone)
		manager.RunManagedDomainRecovery(ctx, logger)
	}()
	defer func() { stop(); <-recoveryDone }()
	done := make(chan error, 1)
	go func() {
		done <- srv.ListenAndServeTLS(*cert, *key)
	}()
	select {
	case err = <-done:
		if !errors.Is(err, http.ErrServerClosed) {
			logger.Fatal(err)
		}
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 10*time.Second)
		defer cancel()
		if err = srv.Shutdown(shutdown); err != nil {
			logger.Print(err)
			_ = srv.Close()
		}
		if err = <-done; err != nil && !errors.Is(err, http.ErrServerClosed) {
			logger.Fatal(err)
		}
	}
}
