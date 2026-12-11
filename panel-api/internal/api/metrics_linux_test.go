//go:build linux

package api

import (
	"context"
	"testing"
)

func TestMetricParsers(t *testing.T) {
	total, idle, e := parseCPU("cpu  10 2 3 20 5 1 4 5 99 99")
	if e != nil || total != 50 || idle != 25 {
		t.Fatalf("cpu counters: %d %d %v", total, idle, e)
	}
	if _, _, e = parseCPU("cpu 1 2"); e == nil {
		t.Fatal("accepted truncated CPU counters")
	}
	total, avail, e := parseMemory("MemTotal: 100 kB\nMemAvailable: 45 kB\n")
	if e != nil || total != 102400 || avail != 46080 {
		t.Fatal("invalid memory calculation", e)
	}
	if _, _, e = parseMemory("MemTotal: 1 kB\nMemAvailable: 2 kB\n"); e == nil {
		t.Fatal("accepted invalid memory")
	}
	rx, tx, e := parseNetwork("eth0: 123 0 0 0 0 0 0 0 456 0 0 0 0 0 0 0\nlo: 999 0 0 0 0 0 0 0 999 0 0 0 0 0 0 0")
	if e != nil || rx != 123 || tx != 456 {
		t.Fatal("network aggregation", rx, tx, e)
	}
}
func TestRealLinuxMetrics(t *testing.T) {
	m, e := readMetrics(context.Background(), t.TempDir())
	if e != nil {
		t.Fatal(e)
	}
	if m.CPUPercent < 0 || m.CPUPercent > 100 || m.MemoryTotal == 0 || m.MemoryAvailable > m.MemoryTotal || m.DiskTotal == 0 || m.DiskAvailable > m.DiskTotal || m.Hostname == "" || m.CPUCount < 1 || m.UptimeSeconds < 0 || m.SampledAt <= 0 {
		t.Fatalf("invalid metrics: %+v", m)
	}
}
