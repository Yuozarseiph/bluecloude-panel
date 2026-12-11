package main

import (
	"crypto/tls"
	"crypto/x509"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"
)

func run() error {
	if len(os.Args) > 1 && os.Args[1] == "bootstrap" {
		if len(os.Args) != 3 {
			return fmt.Errorf("usage: panel-cli bootstrap LOGIN (run as hosting-panel-api)")
		}
		exe, err := os.Executable()
		if err != nil {
			return err
		}
		exe, err = filepath.EvalSymlinks(exe)
		if err != nil {
			return err
		}
		bin := filepath.Join(filepath.Dir(exe), "panel-admin-bootstrap")
		return syscall.Exec(bin, []string{bin, "--state-dir", "/var/lib/hosting-panel", "--login", os.Args[2]}, os.Environ())
	}
	flag.Parse()
	if flag.NArg() != 1 {
		return fmt.Errorf("usage: panel-cli status | version | bootstrap LOGIN")
	}
	if flag.Arg(0) == "version" {
		fmt.Println("0.5.24")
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
	for _, path := range []string{"health"} {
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
