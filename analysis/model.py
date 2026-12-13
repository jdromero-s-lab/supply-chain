"""Modelo de consumo/costo del benchmark (solo stdlib).

Entradas (en --run-dir): k6_steps.jsonl, runtime_stats.jsonl, coldstart.jsonl, runs.jsonl,
azmon_replicas.json (opcional). Más profiles.json y pricing.json.
Salidas: profile.json (perfil teórico-medido) y report.md (hipótesis vs medido).
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

SLO_P95_MS = 100.0
MAX_FAIL_RATE = 0.01
MAX_DROP_RATE = 0.01
TRIM_START_S = 5.0  # se descartan los primeros segundos de cada paso (rampa de VUs/conexiones)
ENDPOINTS = ("ping", "echo", "cpu")


# ----------------------------------------------------------------------------- utilidades
def load_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def parse_ts(s: str) -> float:
    """RFC3339 con fracción de hasta 9 dígitos -> epoch seconds."""
    m = re.match(r"^(.*?)(\.\d+)?(Z|[+-]\d\d:\d\d)$", s)
    if not m:
        return datetime.fromisoformat(s).timestamp()
    base, frac, tz = m.groups()
    frac = (frac or ".0")[:7].ljust(7, "0")
    tz = "+00:00" if tz == "Z" else tz
    return datetime.fromisoformat(f"{base}{frac}{tz}").timestamp()


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    k = (len(v) - 1) * q
    lo, hi = math.floor(k), math.ceil(k)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def mib(b: float | None) -> float | None:
    return None if b is None else b / (1 << 20)


# ----------------------------------------------------------------------------- runtime stats
def group_stats(stats: list[dict]) -> dict[tuple[str, str], list[dict]]:
    g: dict[tuple[str, str], list[dict]] = {}
    for s in stats:
        g.setdefault((s["app"], s.get("replica", "")), []).append(s)
    for v in g.values():
        v.sort(key=lambda x: x["t"])
    return g


def window_usage(stats: list[dict], app: str, t0: float, t1: float) -> dict | None:
    """CPU (s), duración efectiva y memoria máxima de un app en [t0, t1], sumando réplicas."""
    cpu_s = 0.0
    span = 0.0
    n = 0
    rss = []
    mem = []
    heap = []
    for (a, _r), samples in group_stats([s for s in stats if s["app"] == app]).items():
        win = [s for s in samples if t0 <= s["t"] <= t1]
        if len(win) < 2:
            continue
        cpu_s += (win[-1]["cpu_usec"] - win[0]["cpu_usec"]) / 1e6
        span = max(span, win[-1]["t"] - win[0]["t"])
        n += 1
        rss += [s["rss_bytes"] for s in win]
        # el cgroup no es legible dentro de Container Apps: memoria = RSS del proceso
        mem += [s.get("cgroup_mem_bytes") or s["rss_bytes"] for s in win]
        heap += [s["heap_objects_bytes"] for s in win]
    if n == 0 or span <= 0:
        return None
    return {"cpu_s": cpu_s, "span_s": span, "replicas": n,
            "rss_max": max(rss), "mem_max": max(mem), "heap_max": max(heap),
            "rss_med": statistics.median(rss), "mem_med": statistics.median(mem)}


# ----------------------------------------------------------------------------- análisis de pasos
def step_passes(step: dict) -> bool:
    reqs = step.get("reqs") or 0
    dropped = step.get("dropped") or 0
    failed = step.get("failed") or 0
    if reqs <= 0 or step.get("p95Ms") is None:
        return False
    offered = reqs + dropped
    return (step["p95Ms"] <= SLO_P95_MS
            and failed / reqs <= MAX_FAIL_RATE
            and dropped / offered <= MAX_DROP_RATE)


def analyze_endpoint(steps: list[dict], stats: list[dict], app: str, vcpu: float,
                     predicted: float) -> dict:
    steps = sorted(steps, key=lambda s: s["step"])
    per_step = []
    knee_idx = -1
    for i, s in enumerate(steps):
        dur = (s["endMs"] - s["startMs"]) / 1000.0
        achieved = (s["reqs"] or 0) / dur if dur > 0 else 0.0
        u = window_usage(stats, app, s["startMs"] / 1000.0 + TRIM_START_S, s["endMs"] / 1000.0)
        cpu_per_req = util = None
        if u:
            reqs_est = achieved * u["span_s"]
            cpu_per_req = u["cpu_s"] / reqs_est if reqs_est > 0 else None
            util = u["cpu_s"] / u["span_s"] / vcpu
        ok = step_passes(s)
        per_step.append({"step": s["step"], "offeredRps": s["offeredRps"], "achievedRps": round(achieved, 1),
                         "reqs": s["reqs"] or 0,
                         "p50Ms": s["p50Ms"], "p95Ms": s["p95Ms"], "p99Ms": s["p99Ms"],
                         "failed": s["failed"], "dropped": s["dropped"], "pass": ok,
                         "cpuSecPerReq": cpu_per_req, "cpuUtil": util,
                         "rssMiB": mib(u["rss_max"]) if u else None,
                         "cgroupMemMiB": mib(u["mem_max"]) if u else None})
        if ok and knee_idx == i - 1:
            knee_idx = i
    if knee_idx < 0:
        knee_rps, k = 0.0, None
    else:
        k = per_step[knee_idx]
        knee_rps = k["achievedRps"]
    unsaturated = knee_idx == len(per_step) - 1 and knee_idx >= 0
    first_fail = per_step[knee_idx + 1] if 0 <= knee_idx + 1 < len(per_step) else (
        per_step[0] if knee_idx < 0 and per_step else None)
    generator_bound = False
    if first_fail is not None and first_fail["cpuUtil"] is not None:
        total = first_fail["reqs"] + (first_fail["dropped"] or 0)
        dropped_rate = (first_fail["dropped"] or 0) / total if total else 0.0
        generator_bound = dropped_rate > MAX_DROP_RATE and first_fail["cpuUtil"] < 0.6
    err = None if not predicted else round((knee_rps - predicted) / predicted * 100, 1)
    return {
        "kneeRps": round(knee_rps, 1),
        "unsaturated": unsaturated,  # el knee real es >= al medido (cota inferior)
        "generatorBound": generator_bound,
        "predictedKneeRps": predicted,
        "errorPct": err,
        "p95AtKneeMs": k["p95Ms"] if k else None,
        "cpuSecPerReq": k["cpuSecPerReq"] if k else None,
        "cpuUtilAtKnee": k["cpuUtil"] if k else None,
        "rssAtKneeMiB": k["rssMiB"] if k else None,
        "steps": per_step,
    }


# ----------------------------------------------------------------------------- costo
def pick_price(pricing: dict, key: str) -> float:
    if key not in pricing["meters"]:
        raise KeyError(f"falta el medidor de precio '{key}' en pricing.json")
    return float(pricing["meters"][key]["unitPrice"])


def cost_profile(vcpu: float, mem_gi: float, pricing: dict) -> dict:
    active_h = (vcpu * pick_price(pricing, "vcpu_active") + mem_gi * pick_price(pricing, "mem_active")) * 3600
    idle_h = (vcpu * pick_price(pricing, "vcpu_idle") + mem_gi * pick_price(pricing, "mem_idle")) * 3600
    return {"activePerHourUsd": active_h, "idlePerHourUsd": idle_h}


def cost_per_million(cost_h: float, knee_rps: float, req_price_per_million: float,
                     utilization: float = 0.7) -> float | None:
    if knee_rps <= 0:
        return None
    return cost_h / (knee_rps * utilization * 3600) * 1e6 + req_price_per_million


# ----------------------------------------------------------------------------- cold start / scale-out
def analyze_coldstart(rows: list[dict]) -> dict | None:
    ok = [r["coldMs"] for r in rows if r.get("status") == 200 and r.get("coldMs") is not None]
    warm = [r["warmMs"] for r in rows if r.get("warmMs") is not None]
    if not rows:
        return None
    return {"n": len(rows), "ok": len(ok),
            "p50Ms": percentile(ok, 0.5), "p95Ms": percentile(ok, 0.95), "maxMs": max(ok) if ok else None,
            "warmP50Ms": percentile(warm, 0.5)}


def usl_fit(points: list[tuple[float, float]]) -> dict | None:
    """Ajuste de la Universal Scalability Law X(N)=λN/(1+σ(N-1)+κN(N-1)) por búsqueda en rejilla."""
    pts = [(n, x) for n, x in points if n > 0 and x > 0]
    if len({n for n, _ in pts}) < 4:
        return None
    best = None
    for si in range(0, 101):
        sigma = si * 0.005
        for ki in range(0, 101):
            kappa = ki * 0.0001
            den = [1 + sigma * (n - 1) + kappa * n * (n - 1) for n, _ in pts]
            f = [n / d for (n, _), d in zip(pts, den)]
            lam = sum(x * fi for (_, x), fi in zip(pts, f)) / sum(fi * fi for fi in f)
            sse = sum((x - lam * fi) ** 2 for (_, x), fi in zip(pts, f))
            if best is None or sse < best[0]:
                best = (sse, lam, sigma, kappa)
    _, lam, sigma, kappa = best
    n_peak = math.sqrt((1 - sigma) / kappa) if kappa > 0 and sigma < 1 else None
    return {"lambda": lam, "sigma": sigma, "kappa": kappa, "peakReplicas": n_peak}


def analyze_scaleout(steps: list[dict], replicas: list[dict]) -> dict | None:
    if not steps:
        return None
    rows = []
    for s in sorted(steps, key=lambda x: x["step"]):
        dur = (s["endMs"] - s["startMs"]) / 1000.0
        reps = [r["avg"] for r in replicas
                if r.get("avg") is not None and s["startMs"] / 1000 <= r["t"] <= s["endMs"] / 1000]
        n = statistics.mean(reps) if reps else None
        rows.append({"step": s["step"], "offeredRps": s["offeredRps"],
                     "achievedRps": round((s["reqs"] or 0) / dur, 1) if dur else None,
                     "p95Ms": s["p95Ms"], "dropped": s["dropped"], "avgReplicas": n})
    fit = usl_fit([(r["avgReplicas"], r["achievedRps"]) for r in rows
                   if r["avgReplicas"] and r["achievedRps"]])
    return {"steps": rows, "usl": fit}


# ----------------------------------------------------------------------------- orquestación
def build_profile(run_dir: Path, profiles_cfg: dict, pricing: dict, quota_cores: float | None) -> dict:
    steps_all = load_jsonl(run_dir / "k6_steps.jsonl")
    stats = load_jsonl(run_dir / "runtime_stats.jsonl")
    runs = load_jsonl(run_dir / "runs.jsonl")
    cold = load_jsonl(run_dir / "coldstart.jsonl")
    replicas = json.loads((run_dir / "azmon_replicas.json").read_text()) if (run_dir / "azmon_replicas.json").exists() else []
    idle_win = next((r for r in runs if r.get("kind") == "idle"), None)
    per_vcpu = profiles_cfg["perVcpuRps"]
    req_price = pick_price(pricing, "requests_per_million")

    out_profiles = {}
    for p in profiles_cfg["profiles"]:
        app = f"ca-go-{p['id']}"
        idle = None
        if idle_win:
            u = window_usage(stats, app, idle_win["start"], idle_win["end"])
            if u:
                idle = {"cpuCores": u["cpu_s"] / u["span_s"], "rssMiB": mib(u["rss_med"]),
                        "cgroupMemMiB": mib(u["mem_med"]), "heapMiB": mib(u["heap_max"])}
        costs = cost_profile(p["cpu"], p["memGi"], pricing)
        endpoints = {}
        for ep in ENDPOINTS:
            ep_steps = [s for s in steps_all if s.get("profile") == p["id"] and s.get("endpoint") == ep
                        and s.get("scenario") == "saturation"]
            if not ep_steps:
                continue
            a = analyze_endpoint(ep_steps, stats, app, p["cpu"], per_vcpu[ep] * p["cpu"])
            a["costPerMillionReqUsd"] = cost_per_million(costs["activePerHourUsd"], a["kneeRps"], req_price)
            endpoints[ep] = a
        out_profiles[p["id"]] = {"vcpu": p["cpu"], "memGi": p["memGi"], "idle": idle,
                                 "cost": costs, "endpoints": endpoints}

    scale = analyze_scaleout([s for s in steps_all if s.get("scenario") == "scaleout"], replicas)
    knee_050 = (out_profiles.get("c050", {}).get("endpoints", {}).get("cpu", {}) or {}).get("kneeRps")
    limits = {
        "formula": "RPS_total_max = min(maxReplicasPerApp, floor(quotaCores / vcpu)) * kneeRps(profile, endpoint)",
        "quotaCores": quota_cores,
        "perProfileTotalRps": {},
    }
    for pid, pr in out_profiles.items():
        for ep, a in pr["endpoints"].items():
            if quota_cores:
                n = min(profiles_cfg["autoscale"]["maxReplicas"], math.floor(quota_cores / pr["vcpu"]))
                limits["perProfileTotalRps"].setdefault(pid, {})[ep] = {"replicas": n, "rps": round(n * a["kneeRps"])}
    return {"schema": "sf.profile/v1", "experiment": "EXP-001-go-api-base",
            "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "slo": {"p95Ms": SLO_P95_MS, "maxFailRate": MAX_FAIL_RATE, "maxDropRate": MAX_DROP_RATE},
            "profiles": out_profiles, "coldstart": analyze_coldstart(cold), "scaleout": scale,
            "limits": limits, "reference": {"cpuKneeRps_c050": knee_050}}


def fmt(v, nd=1, suffix=""):
    return "n/d" if v is None else f"{v:.{nd}f}{suffix}"


def render_report(profile: dict) -> str:
    L = ["# EXP-001 — Perfil base de consumo de la API Go en Container Apps (Consumption)", "",
         f"Generado: {profile['generatedAt']} · SLO p95 ≤ {profile['slo']['p95Ms']:.0f} ms, errores ≤ "
         f"{profile['slo']['maxFailRate']*100:.0f} %", "",
         "## Reposo (idle)", "", "| perfil | vCPU | Mem GiB | CPU idle (cores) | RSS MiB | mem proceso MiB | $/h activo | $/h idle |",
         "|---|---|---|---|---|---|---|---|"]
    for pid, p in profile["profiles"].items():
        i = p["idle"] or {}
        L.append(f"| {pid} | {p['vcpu']} | {p['memGi']} | {fmt(i.get('cpuCores'), 4)} | {fmt(i.get('rssMiB'))} | "
                 f"{fmt(i.get('cgroupMemMiB'))} | {p['cost']['activePerHourUsd']:.4f} | {p['cost']['idlePerHourUsd']:.4f} |")
    L += ["", "## Capacidad por réplica: hipótesis vs medido", "",
          "| perfil | endpoint | predicho rps | medido rps (knee) | error % | p95 ms | CPU·s/req | util CPU | $/1M req | notas |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for pid, p in profile["profiles"].items():
        for ep, a in p["endpoints"].items():
            notes = []
            if a["unsaturated"]:
                notes.append("cota inferior (no saturó)")
            if a["generatorBound"]:
                notes.append("limitado por generador")
            cpr = a["cpuSecPerReq"]
            L.append(f"| {pid} | {ep} | {a['predictedKneeRps']:.0f} | {a['kneeRps']:.0f} | {fmt(a['errorPct'])} | "
                     f"{fmt(a['p95AtKneeMs'])} | {'n/d' if cpr is None else f'{cpr*1e6:.1f} µs'} | "
                     f"{fmt(None if a['cpuUtilAtKnee'] is None else a['cpuUtilAtKnee']*100, 0, ' %')} | "
                     f"{fmt(a['costPerMillionReqUsd'], 4)} | {', '.join(notes)} |")
    cs = profile.get("coldstart")
    L += ["", "## Cold start (app con min=0)", ""]
    L.append("sin datos" if not cs else
             f"n={cs['n']} (ok={cs['ok']}) · p50 {fmt(cs['p50Ms'], 0, ' ms')} · p95 {fmt(cs['p95Ms'], 0, ' ms')} · "
             f"máx {fmt(cs['maxMs'], 0, ' ms')} · petición caliente p50 {fmt(cs['warmP50Ms'], 1, ' ms')}")
    so = profile.get("scaleout")
    L += ["", "## Scale-out", ""]
    if so:
        L += ["| paso | rps ofrecido | rps logrado | p95 ms | descartadas | réplicas (prom) |", "|---|---|---|---|---|---|"]
        for r in so["steps"]:
            L.append(f"| {r['step']} | {r['offeredRps']} | {fmt(r['achievedRps'], 0)} | {fmt(r['p95Ms'])} | "
                     f"{r['dropped']} | {fmt(r['avgReplicas'])} |")
        u = so["usl"]
        L += ["", "USL: " + ("datos insuficientes" if not u else
              f"λ={u['lambda']:.1f} rps/réplica, σ={u['sigma']:.3f}, κ={u['kappa']:.5f}, "
              f"pico ≈ {fmt(u['peakReplicas'], 0)} réplicas")]
    else:
        L.append("sin datos")
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--profiles", required=True, type=Path)
    ap.add_argument("--pricing", required=True, type=Path)
    ap.add_argument("--quota-cores", type=float, default=None)
    a = ap.parse_args(argv)
    profile = build_profile(a.run_dir, json.loads(a.profiles.read_text()),
                            json.loads(a.pricing.read_text()), a.quota_cores)
    (a.run_dir / "profile.json").write_text(json.dumps(profile, indent=2), encoding="utf-8")
    (a.run_dir / "report.md").write_text(render_report(profile), encoding="utf-8")
    print(f"escrito {a.run_dir / 'profile.json'} y report.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
