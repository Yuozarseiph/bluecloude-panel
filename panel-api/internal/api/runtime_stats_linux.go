//go:build linux

package api

import (
	"context"
	"crypto/sha256"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// Read-only kernel accounting. No systemctl, privileged helper or caller path.
// A nil limit represents kernel "max" only in an active sample.
type RuntimeSample struct {
	Domain  string         `json:"domain"`
	UserID  int64          `json:"user_id"`
	State   string         `json:"state"`
	Metrics *RuntimeValues `json:"metrics,omitempty"`
}
type RuntimeValues struct {
	CPUPercent          float64    `json:"cpu_percent"`
	CPULimitPercent     *float64   `json:"cpu_limit_percent"`
	MemoryBytes         uint64     `json:"memory_bytes"`
	MemoryLimitBytes    *uint64    `json:"memory_limit_bytes"`
	Tasks               uint64     `json:"tasks"`
	TaskLimit           *uint64    `json:"task_limit"`
	CPUThrottledPeriods uint64     `json:"cpu_throttled_periods"`
	MemoryOOMKills      uint64     `json:"memory_oom_kills"`
	TaskLimitHits       uint64     `json:"task_limit_hits"`
	SampleMS            int64      `json:"sample_ms"`
	IO                  *RuntimeIO `json:"io,omitempty"`
}

type AccountRuntimeSample struct {
	UserID  int64          `json:"user_id"`
	State   string         `json:"state"`
	Metrics *RuntimeValues `json:"metrics,omitempty"`
}

type RuntimeStatistics struct {
	Scope     string                 `json:"scope"`
	SampledAt time.Time              `json:"sampled_at"`
	Sites     []RuntimeSample        `json:"sites"`
	Accounts  []AccountRuntimeSample `json:"accounts,omitempty"`
}

// Block-device accounting is optional; missing controller/counters are not zero.
type RuntimeIO struct {
	ReadBytesPerSecond  float64 `json:"read_bytes_per_second"`
	WriteBytesPerSecond float64 `json:"write_bytes_per_second"`
	ReadOpsPerSecond    float64 `json:"read_ops_per_second"`
	WriteOpsPerSecond   float64 `json:"write_ops_per_second"`
	SampleMS            int64   `json:"sample_ms"`
}
type ioReading struct {
	at       time.Time
	counters [4]uint64
}

func readRuntimeIO(dir string) *ioReading {
	text, e := readRuntimeText(dir, "io.stat")
	if e != nil {
		return nil
	}
	out := &ioReading{at: time.Now()}
	devices := map[string]bool{}
	for _, line := range strings.Split(text, "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		dev := strings.Split(fields[0], ":")
		if len(dev) != 2 || devices[fields[0]] {
			return nil
		}
		for _, v := range dev {
			if _, e := parseCounter(v); e != nil {
				return nil
			}
		}
		devices[fields[0]] = true
		keys := [4]string{"rbytes", "wbytes", "rios", "wios"}
		found := [4]bool{}
		for _, field := range fields[1:] {
			kv := strings.SplitN(field, "=", 2)
			if len(kv) != 2 {
				return nil
			}
			for i, k := range keys {
				if kv[0] != k {
					continue
				}
				n, e := parseCounter(kv[1])
				if e != nil || found[i] || math.MaxUint64-out.counters[i] < n {
					return nil
				}
				found[i] = true
				out.counters[i] += n
			}
		}
		for _, ok := range found {
			if !ok {
				return nil
			}
		}
	}
	return out
}
func ioRate(a, b *ioReading) *RuntimeIO {
	if a == nil || b == nil {
		return nil
	}
	elapsed := b.at.Sub(a.at)
	if elapsed.Milliseconds() < 1 {
		return nil
	}
	var rate [4]float64
	for i := range rate {
		if b.counters[i] < a.counters[i] {
			return nil
		}
		rate[i] = float64(b.counters[i]-a.counters[i]) / elapsed.Seconds()
	}
	return &RuntimeIO{rate[0], rate[1], rate[2], rate[3], elapsed.Milliseconds()}
}

type runtimeReading struct {
	stat   os.FileInfo
	at     time.Time
	cpu    uint64
	sample RuntimeValues
	io     *ioReading
}

func accountSliceCgroup(root string, userID int64) string {
	return filepath.Join(root, "bluecloude.slice", "bluecloude-acct.slice", fmt.Sprintf("bluecloude-acct-%d.slice", userID))
}
func runtimeUnitName(domain string) string {
	hash := sha256.Sum256([]byte(domain))
	return fmt.Sprintf("bluecloude-php-preview@bcphp-%x.service", hash[:10])
}
func runtimeCgroup(root, domain string) string {
	return filepath.Join(root, "system.slice", `system-bluecloude\x2dphp\x2dpreview.slice`, runtimeUnitName(domain))
}
func runtimeCgroupForSite(root, domain string, userID int64) string {
	if userID > 0 {
		attached := filepath.Join(accountSliceCgroup(root, userID), runtimeUnitName(domain))
		if st, err := os.Lstat(attached); err == nil && st.IsDir() {
			return attached
		}
	}
	return runtimeCgroup(root, domain)
}
func readRuntimeText(dir, name string) (string, error) {
	b, e := os.ReadFile(filepath.Join(dir, name))
	if e != nil {
		return "", e
	}
	if len(b) > 65536 {
		return "", fmt.Errorf("oversized cgroup counter")
	}
	return strings.TrimSpace(string(b)), nil
}
func parseCounter(v string) (uint64, error) { return strconv.ParseUint(v, 10, 64) }
func readRuntimeLimit(dir, name string) (*uint64, error) {
	s, e := readRuntimeText(dir, name)
	if e != nil {
		return nil, e
	}
	if s == "max" {
		return nil, nil
	}
	v, e := parseCounter(s)
	if e != nil {
		return nil, fmt.Errorf("invalid cgroup limit")
	}
	return &v, nil
}
func readRuntimeCounter(dir, name string) (uint64, error) {
	s, e := readRuntimeText(dir, name)
	if e != nil {
		return 0, e
	}
	return parseCounter(s)
}
func readRuntimeKey(dir, name, key string) (uint64, error) {
	s, e := readRuntimeText(dir, name)
	if e != nil {
		return 0, e
	}
	for _, line := range strings.Split(s, "\n") {
		f := strings.Fields(line)
		if len(f) == 2 && f[0] == key {
			return parseCounter(f[1])
		}
	}
	return 0, fmt.Errorf("missing cgroup counter")
}
func readRuntimeCPUCap(dir string) (*float64, error) {
	s, e := readRuntimeText(dir, "cpu.max")
	if e != nil {
		return nil, e
	}
	f := strings.Fields(s)
	if len(f) != 2 {
		return nil, fmt.Errorf("invalid cpu.max")
	}
	period, e := parseCounter(f[1])
	if e != nil || period == 0 {
		return nil, fmt.Errorf("invalid CPU period")
	}
	if f[0] == "max" {
		return nil, nil
	}
	q, e := parseCounter(f[0])
	if e != nil || q == 0 {
		return nil, fmt.Errorf("invalid CPU quota")
	}
	v := 100 * float64(q) / float64(period)
	return &v, nil
}
func readRuntime(dir string) (r runtimeReading, e error) {
	r.stat, e = os.Lstat(dir)
	if e != nil {
		return
	}
	if !r.stat.IsDir() {
		return r, fmt.Errorf("invalid cgroup directory")
	}
	if r.cpu, e = readRuntimeKey(dir, "cpu.stat", "usage_usec"); e != nil {
		return
	}
	r.at = time.Now()
	if r.sample.CPULimitPercent, e = readRuntimeCPUCap(dir); e != nil {
		return
	}
	if r.sample.MemoryBytes, e = readRuntimeCounter(dir, "memory.current"); e != nil {
		return
	}
	if r.sample.MemoryLimitBytes, e = readRuntimeLimit(dir, "memory.max"); e != nil {
		return
	}
	if r.sample.Tasks, e = readRuntimeCounter(dir, "pids.current"); e != nil {
		return
	}
	if r.sample.TaskLimit, e = readRuntimeLimit(dir, "pids.max"); e != nil {
		return
	}
	if r.sample.CPUThrottledPeriods, e = readRuntimeKey(dir, "cpu.stat", "nr_throttled"); e != nil {
		return
	}
	if r.sample.MemoryOOMKills, e = readRuntimeKey(dir, "memory.events", "oom_kill"); e != nil {
		return
	}
	if r.sample.TaskLimitHits, e = readRuntimeKey(dir, "pids.events", "max"); e != nil {
		return
	}
	r.io = readRuntimeIO(dir)
	populated, e := readRuntimeKey(dir, "cgroup.events", "populated")
	if e != nil || populated != 1 {
		return r, fmt.Errorf("runtime is not populated")
	}
	end, e := os.Lstat(dir)
	if e != nil || !os.SameFile(r.stat, end) {
		return r, fmt.Errorf("runtime changed during sampling")
	}
	return r, nil
}

// Caller supplies only its already-authorized inventory. The same sampling
// window is used for all running sites and active account slices; no per-site
// sleep or unbounded goroutine.
func collectRuntimeStats(ctx context.Context, root string, sites []PreviewSite, owners map[string]int64, window time.Duration) (RuntimeStatistics, error) {
	out := RuntimeStatistics{Scope: "php_preview_per_site", Sites: make([]RuntimeSample, 0, len(sites))}
	first := map[int]runtimeReading{}
	siteDirs := map[int]string{}
	seenAccounts := map[int64]bool{}
	accountFirst := map[int]runtimeReading{}
	for _, s := range sites {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		if !validPreviewDomain(s.Domain) {
			return out, fmt.Errorf("invalid inventory domain")
		}
		uid := owners[s.Domain]
		item := RuntimeSample{Domain: s.Domain, UserID: uid, State: "static"}
		if s.PHPPreview {
			item.State = "unavailable"
			dir := runtimeCgroupForSite(root, s.Domain, uid)
			if r, e := readRuntime(dir); e == nil {
				idx := len(out.Sites)
				first[idx] = r
				siteDirs[idx] = dir
			}
		}
		out.Sites = append(out.Sites, item)
		if uid > 0 && !seenAccounts[uid] {
			seenAccounts[uid] = true
			if r, e := readRuntime(accountSliceCgroup(root, uid)); e == nil {
				idx := len(out.Accounts)
				accountFirst[idx] = r
				out.Accounts = append(out.Accounts, AccountRuntimeSample{UserID: uid, State: "inactive"})
			}
		}
	}
	if len(first) > 0 || len(accountFirst) > 0 {
		timer := time.NewTimer(window)
		defer timer.Stop()
		select {
		case <-ctx.Done():
			return out, ctx.Err()
		case <-timer.C:
		}
	}
	for i, a := range first {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		item := out.Sites[i]
		b, e := readRuntime(siteDirs[i])
		if e != nil || !os.SameFile(a.stat, b.stat) || b.cpu < a.cpu {
			continue
		}
		elapsed := b.at.Sub(a.at)
		if elapsed.Microseconds() <= 0 {
			continue
		}
		pct := 100 * float64(b.cpu-a.cpu) / float64(elapsed.Microseconds())
		item.State = "active"
		b.sample.CPUPercent = pct
		b.sample.SampleMS = elapsed.Milliseconds()
		b.sample.IO = ioRate(a.io, b.io)
		item.Metrics = &b.sample
		out.Sites[i] = item
	}
	for i, a := range accountFirst {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		acct := out.Accounts[i]
		b, e := readRuntime(accountSliceCgroup(root, acct.UserID))
		if e != nil || !os.SameFile(a.stat, b.stat) || b.cpu < a.cpu {
			continue
		}
		elapsed := b.at.Sub(a.at)
		if elapsed.Microseconds() <= 0 {
			continue
		}
		pct := 100 * float64(b.cpu-a.cpu) / float64(elapsed.Microseconds())
		acct.State = "active"
		b.sample.CPUPercent = pct
		b.sample.SampleMS = elapsed.Milliseconds()
		b.sample.IO = ioRate(a.io, b.io)
		acct.Metrics = &b.sample
		out.Accounts[i] = acct
	}
	out.SampledAt = time.Now().UTC()
	return out, nil
}
