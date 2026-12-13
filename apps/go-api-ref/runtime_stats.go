package main

import (
	"bufio"
	"context"
	"log/slog"
	"os"
	"runtime"
	"runtime/metrics"
	"strconv"
	"strings"
	"syscall"
	"time"
)

var sampleNames = []string{
	"/memory/classes/heap/objects:bytes",
	"/memory/classes/total:bytes",
	"/sched/goroutines:goroutines",
	"/gc/cycles/total:gc-cycles",
	"/sched/gomaxprocs:threads",
}

// startStats emite cada interval una linea JSON con metricas de runtime y del cgroup.
// Llega a Log Analytics (ContainerAppConsoleLogs) y permite correlacionar con las metricas de Azure Monitor.
func startStats(ctx context.Context, log *slog.Logger, interval time.Duration) {
	samples := make([]metrics.Sample, len(sampleNames))
	for i, n := range sampleNames {
		samples[i].Name = n
	}
	go func() {
		t := time.NewTicker(interval)
		defer t.Stop()
		for {
			select {
			case <-ctx.Done():
				return
			case <-t.C:
				metrics.Read(samples)
				var ms runtime.MemStats
				runtime.ReadMemStats(&ms)
				log.Info("runtime_stats",
					"heap_objects_bytes", u64(samples[0]),
					"runtime_total_bytes", u64(samples[1]),
					"goroutines", u64(samples[2]),
					"gc_cycles", u64(samples[3]),
					"gomaxprocs", u64(samples[4]),
					"num_cpu", runtime.NumCPU(),
					"gc_pause_total_ns", ms.PauseTotalNs,
					"rss_bytes", procRSS(),
					// CPU del proceso (getrusage): funciona en cualquier sandbox. Los archivos del cgroup
					// NO existen dentro de Container Apps (valores 0), por eso no son la fuente primaria.
					"cpu_usage_usec", processCPUUsec(),
					"cgroup_mem_bytes", readUint("/sys/fs/cgroup/memory.current"),
					"cgroup_cpu_usage_usec", cgroupCPUUsec(),
				)
			}
		}
	}()
}

func processCPUUsec() uint64 {
	var ru syscall.Rusage
	if err := syscall.Getrusage(syscall.RUSAGE_SELF, &ru); err != nil {
		return 0
	}
	return uint64(ru.Utime.Sec)*1_000_000 + uint64(ru.Utime.Usec) +
		uint64(ru.Stime.Sec)*1_000_000 + uint64(ru.Stime.Usec)
}

func u64(s metrics.Sample) uint64 {
	if s.Value.Kind() == metrics.KindUint64 {
		return s.Value.Uint64()
	}
	return 0
}

func procRSS() uint64 {
	f, err := os.Open("/proc/self/status")
	if err != nil {
		return 0
	}
	defer f.Close()
	sc := bufio.NewScanner(f)
	for sc.Scan() {
		if rest, ok := strings.CutPrefix(sc.Text(), "VmRSS:"); ok {
			fields := strings.Fields(rest)
			if len(fields) > 0 {
				kb, _ := strconv.ParseUint(fields[0], 10, 64)
				return kb << 10
			}
		}
	}
	return 0
}

func readUint(path string) uint64 {
	b, err := os.ReadFile(path)
	if err != nil {
		return 0
	}
	n, _ := strconv.ParseUint(strings.TrimSpace(string(b)), 10, 64)
	return n
}

func cgroupCPUUsec() uint64 {
	b, err := os.ReadFile("/sys/fs/cgroup/cpu.stat")
	if err != nil {
		return 0
	}
	for _, line := range strings.Split(string(b), "\n") {
		if rest, ok := strings.CutPrefix(line, "usage_usec "); ok {
			n, _ := strconv.ParseUint(strings.TrimSpace(rest), 10, 64)
			return n
		}
	}
	return 0
}
