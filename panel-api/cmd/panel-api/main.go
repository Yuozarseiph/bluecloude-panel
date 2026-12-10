package main

import (
	"context"
	"crypto/tls"
	"errors"
	"flag"
	"fmt"
	"hosting-panel/contracts/protocol"
	"hosting-panel/panel-api/internal/api"
	"hosting-panel/panel-api/web"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"
)

const version = "0.2.0"

func main() {
	port := flag.Int("port", 8443, "loopback HTTPS port")
	socket := flag.String("socket", "/run/hosting-panel/agent.sock", "agent Unix socket")
	contracts := flag.String("contracts", "contracts/agent/v1", "agent schemas")
	cert := flag.String("cert", "/etc/hosting-panel/tls/cert.pem", "TLS certificate")
	key := flag.String("key", "/etc/hosting-panel/tls/key.pem", "TLS key")
	dev := flag.Bool("dev-http", false, "development loopback HTTP only")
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
	c, err := protocol.Load(*contracts)
	if err != nil {
		logger.Fatal(err)
	}
	assets := web.Files()
	if _, err = fs.Stat(assets, "index.html"); err != nil && !*dev {
		logger.Fatal("UI not embedded; run installer/build.sh")
	}
	srv := &http.Server{Addr: net.JoinHostPort("127.0.0.1", strconv.Itoa(*port)), Handler: api.New(api.AgentClient{Socket: *socket, Contracts: c}, assets, logger), ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 12 * time.Second, IdleTimeout: 30 * time.Second, MaxHeaderBytes: 16 << 10, TLSConfig: &tls.Config{MinVersion: tls.VersionTLS12}}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	done := make(chan error, 1)
	go func() {
		if *dev {
			done <- srv.ListenAndServe()
		} else {
			done <- srv.ListenAndServeTLS(*cert, *key)
		}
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
