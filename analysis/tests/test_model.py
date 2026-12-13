import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import collect  # noqa: E402
import model  # noqa: E402

PRICING = {"meters": {
    "vcpu_active": {"unitPrice": 0.000024}, "mem_active": {"unitPrice": 0.000003},
    "vcpu_idle": {"unitPrice": 0.000003}, "mem_idle": {"unitPrice": 0.000003},
    "requests_per_million": {"unitPrice": 0.4}}}
PROFILES = {"perVcpuRps": {"ping": 10000, "echo": 5000, "cpu": 5000},
            "profiles": [{"id": "c100", "cpu": 1, "memGi": 2, "goMemLimitMiB": 1840}],
            "autoscale": {"maxReplicas": 30}}


def mk_step(i, offered, reqs, p95, dropped=0, failed=0, t0=1000.0, dur=30):
    s = t0 + (i - 1) * 35
    return {"type": "step", "scenario": "saturation", "profile": "c100", "endpoint": "ping", "step": i,
            "offeredRps": offered, "startMs": s * 1000, "endMs": (s + dur) * 1000, "reqs": reqs,
            "failed": failed, "dropped": dropped, "p50Ms": 1.0, "p95Ms": p95, "p99Ms": p95 * 1.5}


def mk_stats(t_start, t_end, cpu_per_s_usec, step=5.0):
    out, t, cpu = [], t_start, 0
    while t <= t_end:
        out.append({"app": "ca-go-c100", "replica": "r1", "t": t, "cpu_usec": int(cpu),
                    "rss_bytes": 20 << 20, "cgroup_mem_bytes": 0, "heap_objects_bytes": 5 << 20})
        t += step
        cpu += cpu_per_s_usec * step
    return out


STEP = {"type": "step", "runId": "1-1", "name": "cpu_s01", "endpoint": "cpu", "step": 1, "reqs": 47672}


class CollectTests(unittest.TestCase):
    def test_extract_sfk6_logfmt_as_emitted_by_k6(self):
        # formato real observado en Log Analytics (k6 envuelve console.log)
        line = 'time="2026-12-13T18:57:45Z" level=info msg="SFK6 ' + json.dumps(STEP).replace('"', '\\"') \
               + '" source=console'
        self.assertEqual(collect.extract_sfk6(line), STEP)

    def test_extract_sfk6_raw(self):
        self.assertEqual(collect.extract_sfk6("SFK6 " + json.dumps(STEP)), STEP)

    def test_extract_sfk6_ignores_noise(self):
        self.assertIsNone(collect.extract_sfk6("running (0m05.0s), 0000/0100 VUs"))
        self.assertIsNone(collect.extract_sfk6("SFK6 {no es json"))


class ModelTests(unittest.TestCase):
    def test_parse_ts_nanoseconds(self):
        a = model.parse_ts("2026-12-13T15:50:01.123456789Z")
        b = model.parse_ts("2026-12-13T15:50:02Z")
        self.assertAlmostEqual(b - a, 0.876543, places=3)

    def test_knee_is_last_contiguous_passing_step(self):
        # pasos 1-3 pasan, 4 falla por latencia, 5 pasa (no cuenta: no es contiguo)
        steps = [mk_step(1, 1000, 30000, 5), mk_step(2, 2000, 60000, 8), mk_step(3, 3000, 90000, 20),
                 mk_step(4, 4000, 100000, 250), mk_step(5, 5000, 120000, 30)]
        stats = mk_stats(990, 1300, 600_000)  # 0.6 cores
        a = model.analyze_endpoint(steps, stats, "ca-go-c100", 1.0, 10000)
        self.assertEqual(a["kneeRps"], 3000.0)
        self.assertFalse(a["unsaturated"])
        self.assertAlmostEqual(a["errorPct"], -70.0)

    def test_cpu_per_request_matches_synthetic_usage(self):
        # 0.6 cores constantes a 3000 rps => 200 µs de CPU por request
        steps = [mk_step(1, 3000, 90000, 5)]
        stats = mk_stats(990, 1100, 600_000)
        a = model.analyze_endpoint(steps, stats, "ca-go-c100", 1.0, 10000)
        self.assertAlmostEqual(a["cpuSecPerReq"], 200e-6, places=7)
        self.assertAlmostEqual(a["cpuUtilAtKnee"], 0.6, places=3)

    def test_unsaturated_flag(self):
        steps = [mk_step(1, 1000, 30000, 5), mk_step(2, 2000, 60000, 6)]
        a = model.analyze_endpoint(steps, mk_stats(990, 1100, 100_000), "ca-go-c100", 1.0, 1000)
        self.assertTrue(a["unsaturated"])

    def test_generator_bound_detection(self):
        # el generador no logra la tasa (descartes altos) y el servidor está casi ocioso
        steps = [mk_step(1, 1000, 30000, 5), mk_step(2, 2000, 30000, 6, dropped=30000)]
        a = model.analyze_endpoint(steps, mk_stats(990, 1100, 100_000), "ca-go-c100", 1.0, 1000)
        self.assertEqual(a["kneeRps"], 1000.0)
        self.assertTrue(a["generatorBound"])

    def test_cost(self):
        c = model.cost_profile(1, 2, PRICING)
        self.assertAlmostEqual(c["activePerHourUsd"], (1 * 0.000024 + 2 * 0.000003) * 3600)
        per_m = model.cost_per_million(c["activePerHourUsd"], 1000, 0.4)
        self.assertAlmostEqual(per_m, c["activePerHourUsd"] / (1000 * 0.7 * 3600) * 1e6 + 0.4)
        self.assertIsNone(model.cost_per_million(1.0, 0, 0.4))

    def test_usl_recovers_parameters(self):
        lam, sigma, kappa = 1000.0, 0.05, 0.001
        pts = [(n, lam * n / (1 + sigma * (n - 1) + kappa * n * (n - 1))) for n in (1, 2, 4, 8, 16, 24)]
        fit = model.usl_fit(pts)
        self.assertAlmostEqual(fit["sigma"], sigma, delta=0.01)
        self.assertAlmostEqual(fit["kappa"], kappa, delta=0.0002)
        self.assertIsNone(model.usl_fit(pts[:2]))

    def test_end_to_end_profile_and_report(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            rows = [mk_step(1, 1000, 30000, 5), mk_step(2, 2000, 60000, 300)]
            (d / "k6_steps.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
            (d / "runtime_stats.jsonl").write_text("\n".join(json.dumps(r) for r in mk_stats(900, 1200, 300_000)))
            (d / "runs.jsonl").write_text(json.dumps({"kind": "idle", "start": 900, "end": 980}))
            (d / "coldstart.jsonl").write_text(json.dumps({"status": 200, "coldMs": 6000, "warmMs": 3}))
            (d / "pricing.json").write_text(json.dumps(PRICING))
            (d / "profiles.json").write_text(json.dumps(PROFILES))
            rc = model.main(["--run-dir", str(d), "--profiles", str(d / "profiles.json"),
                             "--pricing", str(d / "pricing.json")])
            self.assertEqual(rc, 0)
            prof = json.loads((d / "profile.json").read_text())
            self.assertEqual(prof["schema"], "sf.profile/v1")
            self.assertEqual(prof["profiles"]["c100"]["endpoints"]["ping"]["kneeRps"], 1000.0)
            self.assertAlmostEqual(prof["profiles"]["c100"]["idle"]["cpuCores"], 0.3, places=3)
            self.assertEqual(prof["coldstart"]["p50Ms"], 6000)
            self.assertIn("| c100 | ping |", (d / "report.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
