//go:build linux

package api

import (
	"context"
	"crypto/sha256"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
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
	UserID  int64               `json:"user_id"`
	State   string              `json:"state"`
	Metrics *RuntimeValues      `json:"metrics,omitempty"`
	Limits  *AccountLimitStatus `json:"limits,omitempty"`
}

// Desired quotas are finite (or nil when an optional limit such as block I/O is
// disabled); kernel nil values mean unlimited only if readback succeeded.
type AccountLimits struct {
	CPUPercent       *float64 `json:"cpu_percent"`
	MemoryBytes      *uint64  `json:"memory_bytes"`
	Tasks            *uint64  `json:"tasks"`
	IOBandwidthBytes *uint64  `json:"io_bandwidth_bytes"`
	IOIOPSMax        *uint64  `json:"io_iops_max"`
}
type AccountLimitStatus struct {
	State   string         `json:"state"`
	Desired AccountLimits  `json:"desired"`
	Kernel  *AccountLimits `json:"kernel,omitempty"`
}
type runtimeAccountTarget struct {
	CPUPercent      int
	MemoryMB        int
	Tasks           int
	IOBandwidthMBps int
	IOIOPSMax       int
	OwnedSites      int
	Transitioning   bool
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

func readRuntimeIOCaps(dir string) (*uint64, *uint64, error) {
	s, e := readRuntimeText(dir, "io.max")
	if e != nil {
		if os.IsNotExist(e) {
			return nil, nil, nil
		}
		return nil, nil, e
	}
	if s == "" {
		return nil, nil, nil
	}
	var bps, iops *uint64
	devices := map[string]bool{}
	for _, line := range strings.Split(s, "\n") {
		fields := strings.Fields(line)
		if len(fields) == 0 {
			continue
		}
		dev := strings.Split(fields[0], ":")
		if len(dev) != 2 || devices[fields[0]] {
			return nil, nil, fmt.Errorf("invalid io.max device")
		}
		for _, part := range dev {
			if _, e := parseCounter(part); e != nil {
				return nil, nil, fmt.Errorf("invalid io.max device id")
			}
		}
		devices[fields[0]] = true
		vals := map[string]string{}
		for _, field := range fields[1:] {
			kv := strings.SplitN(field, "=", 2)
			if len(kv) != 2 {
				return nil, nil, fmt.Errorf("invalid io.max field")
			}
			vals[kv[0]] = kv[1]
		}
		parseAxis := func(rk, wk string) (*uint64, error) {
			rv, rok := vals[rk]
			wv, wok := vals[wk]
			if !rok || !wok || rv != wv {
				return nil, fmt.Errorf("invalid or asymmetric io.max axis")
			}
			if rv == "max" {
				return nil, nil
			}
			n, err := parseCounter(rv)
			if err != nil {
				return nil, fmt.Errorf("invalid io.max counter")
			}
			return &n, nil
		}
		rowBPS, e := parseAxis("rbps", "wbps")
		if e != nil {
			return nil, nil, e
		}
		rowIOPS, e := parseAxis("riops", "wiops")
		if e != nil {
			return nil, nil, e
		}
		if rowBPS != nil {
			if bps != nil && *bps != *rowBPS {
				return nil, nil, fmt.Errorf("inconsistent io.max bandwidth")
			}
			bps = rowBPS
		}
		if rowIOPS != nil {
			if iops != nil && *iops != *rowIOPS {
				return nil, nil, fmt.Errorf("inconsistent io.max iops")
			}
			iops = rowIOPS
		}
	}
	return bps, iops, nil
}

func sameOptUint64(a, b *uint64) bool {
	if a == nil || b == nil {
		return a == nil && b == nil
	}
	return *a == *b
}

// Read local kernel caps even for an empty slice; do not infer usage from them.
func readAccountCaps(dir string) (*AccountLimits, error) {
	before, err := os.Lstat(dir)
	if err != nil || !before.IsDir() {
		return nil, fmt.Errorf("account cgroup unavailable")
	}
	cpu, err := readRuntimeCPUCap(dir)
	if err != nil {
		return nil, err
	}
	mem, err := readRuntimeLimit(dir, "memory.max")
	if err != nil {
		return nil, err
	}
	tasks, err := readRuntimeLimit(dir, "pids.max")
	if err != nil {
		return nil, err
	}
	ioBPS, ioIOPS, err := readRuntimeIOCaps(dir)
	if err != nil {
		return nil, err
	}
	after, err := os.Lstat(dir)
	if err != nil || !os.SameFile(before, after) {
		return nil, fmt.Errorf("account cgroup changed")
	}
	return &AccountLimits{CPUPercent: cpu, MemoryBytes: mem, Tasks: tasks, IOBandwidthBytes: ioBPS, IOIOPSMax: ioIOPS}, nil
}

func accountPHPUnitName(uid int64) string {
	return fmt.Sprintf("bluecloude-php-account@bcacct-%d.service", uid)
}

func populatedRuntime(dir string) bool {
	st, err := os.Lstat(dir)
	if err != nil || !st.IsDir() {
		return false
	}
	n, err := readRuntimeKey(dir, "cgroup.events", "populated")
	return err == nil && n == 1
}

// A matching parent is not evidence that a running workload belongs to it.
// A native PHP service is shared: it must never be copied into every site's
// counters. Membership is verified only for expected, currently routed PHP.
func accountLimitStatus(root string, uid int64, target runtimeAccountTarget, sites []PreviewSite, owners map[string]int64) *AccountLimitStatus {
	cpu, mem, tasks := float64(target.CPUPercent), uint64(target.MemoryMB)*1048576, uint64(target.Tasks)
	var ioBPS, ioIOPS *uint64
	if target.IOBandwidthMBps > 0 {
		v := uint64(target.IOBandwidthMBps) * 1048576
		ioBPS = &v
	}
	if target.IOIOPSMax > 0 {
		v := uint64(target.IOIOPSMax)
		ioIOPS = &v
	}
	out := &AccountLimitStatus{State: "unavailable", Desired: AccountLimits{CPUPercent: &cpu, MemoryBytes: &mem, Tasks: &tasks, IOBandwidthBytes: ioBPS, IOIOPSMax: ioIOPS}}
	dir := accountSliceCgroup(root, uid)
	out.Kernel, _ = readAccountCaps(dir)
	if target.Transitioning {
		out.State = "transitioning"
		return out
	}
	seen, workloads := 0, 0
	missing := false
	checked := map[string]bool{}
	for _, site := range sites {
		if owners[site.Domain] != uid {
			continue
		}
		seen++
		if site.RoutePending {
			out.State = "transitioning"
			return out
		}
		if site.Suspended || (!site.PHPPreview && !site.PHPDynamic) {
			continue
		}
		unit := runtimeUnitName(site.Domain)
		if site.PHPDynamic {
			unit = accountPHPUnitName(uid)
		}
		if !checked[unit] {
			checked[unit] = true
			workloads++
			if !populatedRuntime(filepath.Join(dir, unit)) {
				missing = true
			}
		}
	}
	if seen != target.OwnedSites || out.Kernel == nil {
		return out
	}
	k := out.Kernel
	if k.CPUPercent == nil || k.MemoryBytes == nil || k.Tasks == nil || math.Abs(*k.CPUPercent-cpu) > 0.01 || *k.MemoryBytes != mem || *k.Tasks != tasks || !sameOptUint64(k.IOBandwidthBytes, ioBPS) || !sameOptUint64(k.IOIOPSMax, ioIOPS) {
		out.State = "mismatch"
		return out
	}
	if missing {
		out.State = "membership_unverified"
		return out
	}
	if workloads == 0 {
		out.State = "idle"
		return out
	}
	out.State = "matched"
	return out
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
func collectRuntimeStats(ctx context.Context, root string, sites []PreviewSite, owners map[string]int64, targets map[int64]runtimeAccountTarget, window time.Duration) (RuntimeStatistics, error) {
	out := RuntimeStatistics{Scope: "php_preview_per_site", Sites: make([]RuntimeSample, 0, len(sites))}
	first := map[int]runtimeReading{}
	siteDirs := map[int]string{}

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
		if s.RoutePending {
			item.State = "unavailable"
		} else if s.Suspended {
			item.State = "static"
		} else if s.PHPDynamic {
			item.State = "unavailable"
			if uid > 0 && populatedRuntime(filepath.Join(accountSliceCgroup(root, uid), accountPHPUnitName(uid))) {
				item.State = "shared"
			}
		} else if s.PHPPreview {
			item.State = "unavailable"
			dir := runtimeCgroupForSite(root, s.Domain, uid)
			if r, e := readRuntime(dir); e == nil {
				idx := len(out.Sites)
				first[idx] = r
				siteDirs[idx] = dir
			}
		}
		out.Sites = append(out.Sites, item)
	}
	ids := make([]int64, 0, len(targets))
	for uid := range targets {
		if uid < 1 || uid > 999999999 {
			return out, fmt.Errorf("invalid account inventory")
		}
		ids = append(ids, uid)
	}
	sort.Slice(ids, func(i, j int) bool { return ids[i] < ids[j] })
	for _, uid := range ids {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		idx := len(out.Accounts)
		out.Accounts = append(out.Accounts, AccountRuntimeSample{UserID: uid, State: "inactive"})
		if r, e := readRuntime(accountSliceCgroup(root, uid)); e == nil {
			accountFirst[idx] = r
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
	for i := range out.Accounts {
		if err := ctx.Err(); err != nil {
			return out, err
		}
		a := &out.Accounts[i]
		a.Limits = accountLimitStatus(root, a.UserID, targets[a.UserID], sites, owners)
	}
	// Recheck the shared service after the common sampling window; never expose
	// an aggregate as a per-domain measurement, even when it is the sole site.
	for i := range out.Sites {
		item := &out.Sites[i]
		if item.State == "shared" && !populatedRuntime(filepath.Join(accountSliceCgroup(root, item.UserID), accountPHPUnitName(item.UserID))) {
			item.State = "unavailable"
		}
	}
	out.SampledAt = time.Now().UTC()
	return out, nil
}
