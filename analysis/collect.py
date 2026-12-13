"""Recolecta los datos de una corrida del benchmark (solo stdlib + Azure CLI ya autenticada).

Escribe en --run-dir:
  k6_steps.jsonl       una línea por paso de k6 (SFK6 type=step)
  coldstart.jsonl      una línea por repetición de cold start
  runtime_stats.jsonl  muestras de runtime/cgroup de la API (cada 5 s por réplica)
  azmon_replicas.json  serie de Replicas por minuto de la app autoscale (Azure Monitor)
  azmon_*.json         métricas de Azure Monitor para contraste (UsageNanoCores, WorkingSetBytes...)
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

try:  # permite ejecutar como script o como módulo
    from model import parse_ts
except ImportError:  # pragma: no cover
    from analysis.model import parse_ts


def az(*args: str) -> object:
    p = subprocess.run(["az", *args, "-o", "json"], capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"az {' '.join(args[:3])} falló: {p.stderr.strip()[:500]}")
    return json.loads(p.stdout or "null")


def kql(workspace_customer_id: str, query: str, timespan: str) -> list[dict]:
    rows = az("monitor", "log-analytics", "query", "--workspace", workspace_customer_id,
              "--analytics-query", query, "--timespan", timespan)
    return rows or []


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r) for r in rows) + ("\n" if rows else ""), encoding="utf-8")


_LOGFMT = re.compile(r'msg="SFK6 (.*)"(?: source=\w+)?\s*$')


def extract_sfk6(line: str) -> dict | None:
    """Extrae el JSON de una línea SFK6. k6 envuelve console.log en formato logfmt
    (time=... level=info msg="SFK6 {\\"type\\":...}" source=console) salvo con --log-format raw."""
    i = line.find("SFK6 ")
    if i < 0:
        return None
    m = _LOGFMT.search(line)
    try:
        if m:
            return json.loads(json.loads('"' + m.group(1) + '"'))
        return json.loads(line[i + 5:])
    except ValueError:
        return None


def collect_k6(ws: str, timespan: str, run_id: str, out: Path) -> None:
    q = ("ContainerAppConsoleLogs_CL | where Log_s has 'SFK6 ' "
         "| project TimeGenerated, Log_s | order by TimeGenerated asc")
    steps, cold = [], []
    for r in kql(ws, q, timespan):
        d = extract_sfk6(r.get("Log_s") or "")
        if d is None:
            continue
        if d.get("runId") != run_id:
            continue
        (steps if d.get("type") == "step" else cold if d.get("type") == "coldstart" else []).append(d)
    write_jsonl(out / "k6_steps.jsonl", steps)
    write_jsonl(out / "coldstart.jsonl", cold)
    print(f"k6: {len(steps)} pasos, {len(cold)} cold starts")


def collect_runtime(ws: str, timespan: str, out: Path) -> None:
    q = ("ContainerAppConsoleLogs_CL | where ContainerAppName_s startswith 'ca-go-' "
         "| where Log_s has '\"msg\":\"runtime_stats\"' "
         "| project app=ContainerAppName_s, replica=ContainerGroupName_s, Log_s")
    rows = []
    for r in kql(ws, q, timespan):
        try:
            d = json.loads(r["Log_s"])
            rows.append({"app": r["app"], "replica": r["replica"], "t": parse_ts(d["time"]),
                         "heap_objects_bytes": d["heap_objects_bytes"], "rss_bytes": d["rss_bytes"],
                         "cgroup_mem_bytes": d.get("cgroup_mem_bytes", 0),
                         # CPU del proceso (getrusage); fallback al cgroup para imágenes antiguas
                         "cpu_usec": d.get("cpu_usage_usec") or d.get("cgroup_cpu_usage_usec", 0),
                         "goroutines": d["goroutines"], "gc_cycles": d["gc_cycles"],
                         "gomaxprocs": d["gomaxprocs"], "num_cpu": d.get("num_cpu")})
        except (ValueError, KeyError):
            continue
    write_jsonl(out / "runtime_stats.jsonl", rows)
    print(f"runtime: {len(rows)} muestras")


def collect_azmon(rg: str, apps: list[str], sub: str, start: str, end: str, out: Path) -> None:
    groups = [("UsageNanoCores,WorkingSetBytes,Replicas", ["Average", "Maximum"]),
              ("Requests", ["Total"]), ("RestartCount", ["Maximum"])]
    allm = {}
    for app in apps:
        rid = f"/subscriptions/{sub}/resourceGroups/{rg}/providers/Microsoft.App/containerApps/{app}"
        for metrics, aggs in groups:
            try:
                allm[f"{app}:{metrics}"] = az("monitor", "metrics", "list", "--resource", rid, "--metrics",
                                              *metrics.split(","), "--interval", "PT1M", "--aggregation", *aggs,
                                              "--start-time", start, "--end-time", end)
            except RuntimeError as e:  # las métricas de Azure Monitor son contraste, no bloquean
                print(f"aviso: {e}", file=sys.stderr)
    (out / "azmon_raw.json").write_text(json.dumps(allm), encoding="utf-8")
    series = []
    for key, val in allm.items():
        if key.startswith("ca-go-autoscale:UsageNanoCores") and val:
            for m in val.get("value", []):
                if m["name"]["value"] == "Replicas":
                    for ts in m["timeseries"]:
                        for d in ts["data"]:
                            series.append({"t": parse_ts(d["timeStamp"]), "avg": d.get("average"),
                                           "max": d.get("maximum")})
    (out / "azmon_replicas.json").write_text(json.dumps(series), encoding="utf-8")
    print(f"azmon: {len(series)} puntos de Replicas")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", required=True, type=Path)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--workspace-customer-id", required=True)
    ap.add_argument("--resource-group", required=True)
    ap.add_argument("--subscription", required=True)
    ap.add_argument("--start", required=True, help="ISO8601 inicio de la corrida")
    ap.add_argument("--end", required=True, help="ISO8601 fin de la corrida")
    ap.add_argument("--apps", nargs="+", required=True)
    a = ap.parse_args(argv)
    a.run_dir.mkdir(parents=True, exist_ok=True)
    timespan = f"{a.start}/{a.end}"
    collect_k6(a.workspace_customer_id, timespan, a.run_id, a.run_dir)
    collect_runtime(a.workspace_customer_id, timespan, a.run_dir)
    collect_azmon(a.resource_group, a.apps, a.subscription, a.start, a.end, a.run_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
