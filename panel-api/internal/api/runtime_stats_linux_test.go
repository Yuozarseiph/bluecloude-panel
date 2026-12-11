//go:build linux

package api

import (
	"context"
	"os"
	"path/filepath"
	"testing"
	"time"
)

func fixtureRuntime(t *testing.T, root, domain string) string {
	t.Helper()
	dir := runtimeCgroup(root, domain)
	if e := os.MkdirAll(dir, 0755); e != nil {
		t.Fatal(e)
	}
	for n, v := range map[string]string{"cpu.stat": "usage_usec 2000\nnr_throttled 7\n", "cpu.max": "50000 100000", "memory.current": "12345", "memory.max": "134217728", "pids.current": "2", "pids.max": "8", "memory.events": "oom_kill 3", "pids.events": "max 4", "cgroup.events": "populated 1"} {
		if e := os.WriteFile(filepath.Join(dir, n), []byte(v), 0644); e != nil {
			t.Fatal(e)
		}
	}
	return dir
}
func TestRuntimeStatistics(t *testing.T) {
	root := t.TempDir()
	dir := fixtureRuntime(t, root, "app.test")
	fixtureRuntime(t, root, "not-visible.test")
	sites := []PreviewSite{{Domain: "app.test", PHPPreview: true}, {Domain: "static.test"}, {Domain: "missing.test", PHPPreview: true}}
	out, e := collectRuntimeStats(context.Background(), root, sites, map[string]int64{"app.test": 8}, time.Millisecond)
	if e != nil {
		t.Fatal(e)
	}
	if len(out.Sites) != 3 || out.Sites[0].State != "active" || out.Sites[0].Metrics == nil || out.Sites[0].UserID != 8 || *out.Sites[0].Metrics.CPULimitPercent != 50 || *out.Sites[0].Metrics.MemoryLimitBytes != 134217728 || out.Sites[0].Metrics.MemoryBytes != 12345 || out.Sites[0].Metrics.Tasks != 2 || *out.Sites[0].Metrics.TaskLimit != 8 || out.Sites[0].Metrics.CPUThrottledPeriods != 7 || out.Sites[0].Metrics.MemoryOOMKills != 3 || out.Sites[0].Metrics.TaskLimitHits != 4 || out.Sites[1].State != "static" || out.Sites[2].State != "unavailable" || out.Sites[1].Metrics != nil || out.Sites[2].Metrics != nil {
		t.Fatalf("unexpected result %+v", out)
	}
	if e = os.WriteFile(filepath.Join(dir, "cpu.max"), []byte("max 100000"), 0644); e != nil {
		t.Fatal(e)
	}
	r, e := readRuntime(dir)
	if e != nil || r.sample.CPULimitPercent != nil {
		t.Fatalf("unlimited CPU: %v", e)
	}
	if e = os.WriteFile(filepath.Join(dir, "memory.current"), []byte("invalid"), 0644); e != nil {
		t.Fatal(e)
	}
	out, e = collectRuntimeStats(context.Background(), root, sites, nil, time.Millisecond)
	if e != nil || out.Sites[0].State != "unavailable" {
		t.Fatal("malformed counter not rejected")
	}
}
func TestRuntimeCancellationAndInvalidDomain(t *testing.T) {
	root := t.TempDir()
	fixtureRuntime(t, root, "app.test")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, e := collectRuntimeStats(ctx, root, []PreviewSite{{Domain: "app.test", PHPPreview: true}}, nil, time.Second); e == nil {
		t.Fatal("cancelled request accepted")
	}
	if _, e := collectRuntimeStats(context.Background(), root, []PreviewSite{{Domain: "../app.test"}}, nil, 0); e == nil {
		t.Fatal("invalid domain accepted")
	}
}
func TestActualCgroupRead(t *testing.T) {
	// The container can expose the current cgroup at its root. If the required
	// controllers are unavailable this is not evidence of runtime integration.
	r, e := readRuntime("/sys/fs/cgroup")
	if e != nil {
		t.Skipf("no readable populated cgroup: %v", e)
	}
	t.Logf("actual kernel cgroup memory=%d tasks=%d CPU usec=%d", r.sample.MemoryBytes, r.sample.Tasks, r.cpu)
}

func TestRuntimeIO(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, "io.stat")
	if readRuntimeIO(dir) != nil {
		t.Fatal("missing I/O reported")
	}
	write := func(v string) {
		t.Helper()
		if e := os.WriteFile(path, []byte(v), 0644); e != nil {
			t.Fatal(e)
		}
	}
	write("8:0 rbytes=100 wbytes=200 rios=1 wios=2 dbytes=0 dios=0\n8:1 rbytes=10 wbytes=20 rios=3 wios=4\n")
	a := readRuntimeIO(dir)
	if a == nil || a.counters != [4]uint64{110, 220, 4, 6} {
		t.Fatalf("unexpected counters %v", a)
	}
	b := *a
	b.at = a.at.Add(2 * time.Second)
	b.counters = [4]uint64{210, 420, 8, 14}
	v := ioRate(a, &b)
	if v == nil || v.ReadBytesPerSecond != 50 || v.WriteBytesPerSecond != 100 || v.ReadOpsPerSecond != 2 || v.WriteOpsPerSecond != 4 || v.SampleMS != 2000 {
		t.Fatalf("unexpected rates %v", v)
	}
	b.counters[0] = 1
	if ioRate(a, &b) != nil {
		t.Fatal("counter reset accepted")
	}
	write("8:0 rbytes=1\n")
	if readRuntimeIO(dir) != nil {
		t.Fatal("incomplete device accepted")
	}
	write("")
	if v := readRuntimeIO(dir); v == nil || v.counters != [4]uint64{} {
		t.Fatal("empty kernel accounting should be real zero")
	}
}

func TestAccountSliceRuntimeStatistics(t *testing.T) {
	root := t.TempDir()
	sliceDir := accountSliceCgroup(root, 42)
	siteDir := filepath.Join(sliceDir, runtimeUnitName("acct.test"))
	for _, dir := range []string{sliceDir, siteDir} {
		if e := os.MkdirAll(dir, 0755); e != nil {
			t.Fatal(e)
		}
		for n, v := range map[string]string{
			"cpu.stat": "usage_usec 5000\nnr_throttled 1\n", "cpu.max": "150000 100000",
			"memory.current": "65536", "memory.max": "268435456",
			"pids.current": "4", "pids.max": "64",
			"memory.events": "oom_kill 0", "pids.events": "max 0", "cgroup.events": "populated 1",
		} {
			if e := os.WriteFile(filepath.Join(dir, n), []byte(v), 0644); e != nil {
				t.Fatal(e)
			}
		}
	}
	out, e := collectRuntimeStats(context.Background(), root, []PreviewSite{{Domain: "acct.test", PHPPreview: true}}, map[string]int64{"acct.test": 42}, time.Millisecond)
	if e != nil {
		t.Fatal(e)
	}
	if len(out.Sites) != 1 || out.Sites[0].State != "active" || out.Sites[0].Metrics == nil || *out.Sites[0].Metrics.CPULimitPercent != 150 {
		t.Fatalf("attached site not discovered in account slice: %+v", out.Sites)
	}
	if len(out.Accounts) != 1 || out.Accounts[0].UserID != 42 || out.Accounts[0].State != "active" || out.Accounts[0].Metrics == nil || *out.Accounts[0].Metrics.MemoryLimitBytes != 268435456 || *out.Accounts[0].Metrics.TaskLimit != 64 {
		t.Fatalf("account aggregate slice not collected: %+v", out.Accounts)
	}
}
