package main

import (
	"flag"
	"fmt"
	"hosting-panel/contracts/protocol"
	"hosting-panel/panel-agent/internal/server"
	"log"
	"net"
	"os"
	"strconv"
)

func main() {
	dir := flag.String("contracts", "../contracts/agent/v1", "directory containing v1 JSON schemas")
	path := flag.String("socket", "", "development socket path; otherwise systemd socket activation")
	version := flag.Bool("version", false, "print version and exit")
	flag.Parse()
	if *version {
		fmt.Println(server.Version)
		return
	}
	logger := log.New(os.Stderr, "panel-agent ", log.LstdFlags|log.LUTC)
	contracts, e := protocol.Load(*dir)
	if e != nil {
		logger.Fatal(e)
	}
	var l net.Listener
	if *path != "" {
		if os.Geteuid() == 0 {
			logger.Fatal("development socket must run without root")
		}
		// Bind in a private directory; never remove a pre-existing path.
		l, e = net.Listen("unix", *path)
		if e == nil {
			e = os.Chmod(*path, 0600)
		}
	} else {
		pid, _ := strconv.Atoi(os.Getenv("LISTEN_PID"))
		if pid != os.Getpid() || os.Getenv("LISTEN_FDS") != "1" {
			logger.Fatal("expected exactly one systemd socket")
		}
		f := os.NewFile(3, "systemd socket")
		if f == nil {
			logger.Fatal("missing inherited socket")
		}
		l, e = net.FileListener(f)
		_ = f.Close()
		if e == nil && l.Addr().Network() != "unix" {
			logger.Fatal("non-Unix socket rejected")
		}
	}
	if e != nil {
		logger.Fatal(e)
	}
	defer l.Close()
	logger.Print("ready")
	if e = (server.Server{Contracts: contracts, Logger: logger}).Serve(l); e != nil {
		logger.Fatal(e)
	}
}
