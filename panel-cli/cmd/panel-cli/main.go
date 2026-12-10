package main

import (
	"crypto/tls"
	"crypto/x509"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"strconv"
	"strings"
	"time"
)

func run() error {
	flag.Parse()
	if flag.NArg() != 1 {
		return fmt.Errorf("usage: panel-cli status | version")
	}
	if flag.Arg(0) == "version" {
		fmt.Println("0.2.0")
		return nil
	}
	if flag.Arg(0) != "status" {
		return fmt.Errorf("unknown command")
	}
	b, e := os.ReadFile("/etc/hosting-panel/port")
	if e != nil {
		return e
	}
	port, e := strconv.Atoi(strings.TrimSpace(string(b)))
	if e != nil || port < 1024 || port > 65535 {
		return fmt.Errorf("invalid port")
	}
	pem, e := os.ReadFile("/etc/hosting-panel/tls/cert.pem")
	if e != nil {
		return e
	}
	roots := x509.NewCertPool()
	if !roots.AppendCertsFromPEM(pem) {
		return fmt.Errorf("invalid certificate")
	}
	client := &http.Client{Timeout: 6 * time.Second, Transport: &http.Transport{TLSClientConfig: &tls.Config{RootCAs: roots, MinVersion: tls.VersionTLS12}}, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	for _, path := range []string{"health", "agent/ping"} {
		res, e := client.Get(fmt.Sprintf("https://127.0.0.1:%d/api/v1/%s", port, path))
		if e != nil {
			return e
		}
		raw, e := io.ReadAll(io.LimitReader(res.Body, 4096))
		res.Body.Close()
		if e != nil {
			return e
		}
		fmt.Printf("%s: %s", path, raw)
		if res.StatusCode != 200 {
			return fmt.Errorf("%s: HTTP %d", path, res.StatusCode)
		}
	}
	return nil
}
func main() {
	if e := run(); e != nil {
		fmt.Fprintln(os.Stderr, e)
		os.Exit(1)
	}
}
