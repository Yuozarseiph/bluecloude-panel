//go:build linux

package api

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

type Metrics struct {
	CPUPercent      float64 `json:"cpu_percent"`
	CPUCount        int     `json:"cpu_count"`
	MemoryTotal     uint64  `json:"memory_total"`
	MemoryAvailable uint64  `json:"memory_available"`
	DiskTotal       uint64  `json:"disk_total"`
	DiskAvailable   uint64  `json:"disk_available"`
	NetworkRX       uint64  `json:"network_rx"`
	NetworkTX       uint64  `json:"network_tx"`
	UptimeSeconds   float64 `json:"uptime_seconds"`
	Hostname        string  `json:"hostname"`
	OS              string  `json:"os"`
	SampledAt       int64   `json:"sampled_at"`
}

func parseCPU(line string) (uint64, uint64, error) {
	f := strings.Fields(line)
	if len(f) < 9 || f[0] != "cpu" {
		return 0, 0, errors.New("invalid CPU counters")
	}
	var t, idle uint64
	for i := 1; i <= 8; i++ {
		n, e := strconv.ParseUint(f[i], 10, 64)
		if e != nil {
			return 0, 0, e
		}
		t += n
		if i == 4 || i == 5 {
			idle += n
		}
	}
	return t, idle, nil
}
func cpuCounters() (uint64, uint64, error) {
	f, e := os.Open("/proc/stat")
	if e != nil {
		return 0, 0, e
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	if !sc.Scan() {
		return 0, 0, errors.New("missing CPU counters")
	}
	return parseCPU(sc.Text())
}
func parseMemory(b string) (uint64, uint64, error) {
	var total, avail uint64
	var seen bool
	for _, line := range strings.Split(b, "\n") {
		f := strings.Fields(line)
		if len(f) != 3 || f[2] != "kB" {
			continue
		}
		if f[0] != "MemTotal:" && f[0] != "MemAvailable:" {
			continue
		}
		n, e := strconv.ParseUint(f[1], 10, 64)
		if e != nil {
			return 0, 0, e
		}
		if f[0] == "MemTotal:" {
			total = n * 1024
		} else {
			avail = n * 1024
			seen = true
		}
	}
	if total == 0 || !seen || avail > total {
		return 0, 0, errors.New("invalid memory counters")
	}
	return total, avail, nil
}
func parseNetwork(b string) (uint64, uint64, error) {
	var rx, tx uint64
	for _, line := range strings.Split(b, "\n") {
		name, rest, ok := strings.Cut(line, ":")
		if !ok || strings.TrimSpace(name) == "lo" {
			continue
		}
		f := strings.Fields(rest)
		if len(f) != 16 {
			return 0, 0, errors.New("invalid network counters")
		}
		r, e := strconv.ParseUint(f[0], 10, 64)
		if e != nil {
			return 0, 0, e
		}
		t, e := strconv.ParseUint(f[8], 10, 64)
		if e != nil {
			return 0, 0, e
		}
		rx += r
		tx += t
	}
	return rx, tx, nil
}
func readMetrics(ctx context.Context, stateDir string) (Metrics, error) {
	var m Metrics
	t1, i1, e := cpuCounters()
	if e != nil {
		return m, e
	}
	timer := time.NewTimer(250 * time.Millisecond)
	defer timer.Stop()
	select {
	case <-ctx.Done():
		return m, ctx.Err()
	case <-timer.C:
	}
	t2, i2, e := cpuCounters()
	if e != nil {
		return m, e
	}
	if t2 <= t1 || i2 < i1 || i2-i1 > t2-t1 {
		return m, errors.New("CPU counters reset")
	}
	m.CPUPercent = 100 * float64((t2-t1)-(i2-i1)) / float64(t2-t1)
	b, e := os.ReadFile("/proc/meminfo")
	if e != nil {
		return m, e
	}
	m.MemoryTotal, m.MemoryAvailable, e = parseMemory(string(b))
	if e != nil {
		return m, e
	}
	var disk syscall.Statfs_t
	if e = syscall.Statfs(stateDir, &disk); e != nil {
		return m, e
	}
	m.DiskTotal = disk.Blocks * uint64(disk.Bsize)
	m.DiskAvailable = disk.Bavail * uint64(disk.Bsize)
	b, e = os.ReadFile("/proc/net/dev")
	if e != nil {
		return m, e
	}
	m.NetworkRX, m.NetworkTX, e = parseNetwork(string(b))
	if e != nil {
		return m, e
	}
	b, e = os.ReadFile("/proc/uptime")
	if e != nil {
		return m, e
	}
	if _, e = fmt.Sscan(string(b), &m.UptimeSeconds); e != nil {
		return m, e
	}
	m.Hostname, e = os.Hostname()
	if e != nil {
		return m, e
	}
	m.CPUCount = runtime.NumCPU()
	m.OS = runtime.GOOS
	if b, e = os.ReadFile("/etc/os-release"); e == nil {
		for _, line := range strings.Split(string(b), "\n") {
			if v, ok := strings.CutPrefix(line, "PRETTY_NAME="); ok {
				m.OS = strings.Trim(v, "\"")
				break
			}
		}
	}
	m.SampledAt = time.Now().Unix()
	return m, nil
}
