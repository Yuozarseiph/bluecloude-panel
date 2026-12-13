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
	out, e := collectRuntimeStats(context.Background(), root, sites, map[string]int64{"app.test": 8}, nil, time.Millisecond)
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
	out, e = collectRuntimeStats(context.Background(), root, sites, nil, nil, time.Millisecond)
	if e != nil || out.Sites[0].State != "unavailable" {
		t.Fatal("malformed counter not rejected")
	}
}
func TestRuntimeCancellationAndInvalidDomain(t *testing.T) {
	root := t.TempDir()
	fixtureRuntime(t, root, "app.test")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	if _, e := collectRuntimeStats(ctx, root, []PreviewSite{{Domain: "app.test", PHPPreview: true}}, nil, nil, time.Second); e == nil {
		t.Fatal("cancelled request accepted")
	}
	if _, e := collectRuntimeStats(context.Background(), root, []PreviewSite{{Domain: "../app.test"}}, nil, nil, 0); e == nil {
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
	out, e := collectRuntimeStats(context.Background(), root, []PreviewSite{{Domain: "acct.test", PHPPreview: true}}, map[string]int64{"acct.test": 42}, map[int64]runtimeAccountTarget{42: {CPUPercent: 150, MemoryMB: 256, Tasks: 64, OwnedSites: 1}}, time.Millisecond)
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

func TestAccountLimitReadback(t *testing.T) {
	root := t.TempDir()
	uid := int64(42)
	dir := accountSliceCgroup(root, uid)
	if e := os.MkdirAll(dir, 0755); e != nil {
		t.Fatal(e)
	}
	write := func(dir, n, v string) {
		t.Helper()
		if e := os.WriteFile(filepath.Join(dir, n), []byte(v), 0644); e != nil {
			t.Fatal(e)
		}
	}
	write(dir, "cpu.max", "75000 100000")
	write(dir, "memory.max", "201326592")
	write(dir, "pids.max", "48")
	target := runtimeAccountTarget{CPUPercent: 75, MemoryMB: 192, Tasks: 48}
	check := func(expected string, sites []PreviewSite, owners map[string]int64) {
		t.Helper()
		v := accountLimitStatus(root, uid, target, sites, owners)
		if v.State != expected {
			t.Fatalf("want %s, got %+v", expected, v)
		}
	}
	check("idle", nil, nil)
	if v := accountLimitStatus(root, uid, target, nil, nil); v.Kernel == nil || *v.Kernel.CPUPercent != 75 || *v.Desired.MemoryBytes != 201326592 {
		t.Fatal("wrong caps")
	}
	target.OwnedSites = 2
	sites := []PreviewSite{{Domain: "one.test", PHPDynamic: true, Managed: true}, {Domain: "two.test", PHPDynamic: true, Managed: true}}
	owners := map[string]int64{"one.test": uid, "two.test": uid}
	check("membership_unverified", sites, owners)
	child := filepath.Join(dir, accountPHPUnitName(uid))
	if e := os.MkdirAll(child, 0755); e != nil {
		t.Fatal(e)
	}
	write(child, "cgroup.events", "populated 1")
	check("matched", sites, owners)
	// A legacy preview outside the slice must not inherit a matching claim.
	sites[1].PHPDynamic = false
	sites[1].PHPPreview = true
	check("membership_unverified", sites, owners)
	sites[1].PHPDynamic = true
	sites[1].PHPPreview = false
	write(dir, "cpu.max", "max 100000")
	check("mismatch", sites, owners)
	if v := accountLimitStatus(root, uid, target, sites, owners); v.Kernel == nil || v.Kernel.CPUPercent != nil {
		t.Fatal("unlimited confused with unavailable")
	}
	write(dir, "cpu.max", "74600 100000")
	check("mismatch", sites, owners)
	write(dir, "cpu.max", "75000 100000")
	check("unavailable", sites[:1], owners)
	sites[1].RoutePending = true
	check("transitioning", sites, owners)
	sites[1].RoutePending = false
	target.Transitioning = true
	check("transitioning", sites, owners)
	target.Transitioning = false
	if e := os.Remove(filepath.Join(dir, "pids.max")); e != nil {
		t.Fatal(e)
	}
	check("unavailable", sites, owners)
	if v := accountLimitStatus(root, uid, target, sites, owners); v.Kernel != nil {
		t.Fatal("partial kernel readback published")
	}
}

func TestSharedPHPAndEmptyAccountStatistics(t *testing.T) {
	root := t.TempDir()
	dir := accountSliceCgroup(root, 42)
	if e := os.MkdirAll(dir, 0755); e != nil {
		t.Fatal(e)
	}
	for n, v := range map[string]string{"cpu.stat": "usage_usec 5000\nnr_throttled 1\n", "cpu.max": "75000 100000", "memory.current": "12345", "memory.max": "201326592", "pids.current": "3", "pids.max": "48", "memory.events": "oom_kill 0", "pids.events": "max 0", "cgroup.events": "populated 1"} {
		if e := os.WriteFile(filepath.Join(dir, n), []byte(v), 0644); e != nil {
			t.Fatal(e)
		}
	}
	child := filepath.Join(dir, accountPHPUnitName(42))
	if e := os.MkdirAll(child, 0755); e != nil {
		t.Fatal(e)
	}
	if e := os.WriteFile(filepath.Join(child, "cgroup.events"), []byte("populated 1"), 0644); e != nil {
		t.Fatal(e)
	}
	sites := []PreviewSite{{Domain: "one.test", PHPDynamic: true}, {Domain: "two.test", PHPDynamic: true}, {Domain: "static.test"}}
	owners := map[string]int64{"one.test": 42, "two.test": 42, "static.test": 42}
	targets := map[int64]runtimeAccountTarget{42: {CPUPercent: 75, MemoryMB: 192, Tasks: 48, OwnedSites: 3}, 43: {CPUPercent: 50, MemoryMB: 128, Tasks: 32}}
	out, e := collectRuntimeStats(context.Background(), root, sites, owners, targets, time.Millisecond)
	if e != nil {
		t.Fatal(e)
	}
	if len(out.Accounts) != 2 || out.Accounts[0].UserID != 42 || out.Accounts[0].Metrics == nil || out.Accounts[0].Limits.State != "matched" || out.Accounts[0].Metrics.MemoryBytes != 12345 || out.Accounts[1].UserID != 43 || out.Accounts[1].Metrics != nil || out.Accounts[1].Limits.State != "unavailable" {
		t.Fatalf("unexpected account samples: %+v", out.Accounts)
	}
	for _, s := range out.Sites[:2] {
		if s.State != "shared" || s.Metrics != nil {
			t.Fatalf("double counted shared runtime: %+v", s)
		}
	}
	if out.Sites[2].State != "static" {
		t.Fatal("static route reported as dynamic")
	}
	// Only supplied authorized account IDs are sampled, even if another cgroup exists.
	out, e = collectRuntimeStats(context.Background(), root, nil, nil, map[int64]runtimeAccountTarget{43: {CPUPercent: 50, MemoryMB: 128, Tasks: 32}}, time.Millisecond)
	if e != nil || len(out.Accounts) != 1 || out.Accounts[0].UserID != 43 {
		t.Fatal("peer aggregate escaped authorization scope")
	}
}

func TestAccountIOLimitReadback(t *testing.T) {
	root := t.TempDir()
	uid := int64(42)
	dir := accountSliceCgroup(root, uid)
	if e := os.MkdirAll(dir, 0755); e != nil {
		t.Fatal(e)
	}
	write := func(name, value string) {
		t.Helper()
		if e := os.WriteFile(filepath.Join(dir, name), []byte(value), 0644); e != nil {
			t.Fatal(e)
		}
	}
	write("cpu.max", "50000 100000")
	write("memory.max", "134217728")
	write("pids.max", "32")
	write("io.max", "8:48 rbps=26214400 wbps=26214400 riops=250 wiops=250\n")
	target := runtimeAccountTarget{CPUPercent: 50, MemoryMB: 128, Tasks: 32, IOBandwidthMBps: 25, IOIOPSMax: 250}
	v := accountLimitStatus(root, uid, target, nil, nil)
	if v.State != "idle" || v.Kernel == nil || v.Kernel.IOBandwidthBytes == nil || *v.Kernel.IOBandwidthBytes != 25*1048576 || v.Kernel.IOIOPSMax == nil || *v.Kernel.IOIOPSMax != 250 {
		t.Fatalf("expected matching I/O readback: %+v", v)
	}
	write("io.max", "8:48 rbps=max wbps=max riops=max wiops=max\n")
	if got := accountLimitStatus(root, uid, target, nil, nil); got.State != "mismatch" {
		t.Fatalf("expected mismatch when kernel unlimited: %+v", got)
	}
	target.IOBandwidthMBps = 0
	target.IOIOPSMax = 0
	if got := accountLimitStatus(root, uid, target, nil, nil); got.State != "idle" || got.Kernel == nil || got.Kernel.IOBandwidthBytes != nil || got.Kernel.IOIOPSMax != nil {
		t.Fatalf("expected unlimited idle match: %+v", got)
	}
	write("io.max", "8:48 rbps=1048576 wbps=max riops=250 wiops=250\n")
	if got := accountLimitStatus(root, uid, target, nil, nil); got.State != "unavailable" || got.Kernel != nil {
		t.Fatalf("expected unavailable on asymmetric io.max: %+v", got)
	}
}
