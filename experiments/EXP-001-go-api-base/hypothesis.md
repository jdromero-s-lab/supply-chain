# EXP-001 — Hipótesis (escritas ANTES de la primera medición)

Fecha: 2026-12-13 · Commit de referencia: el que introduce este archivo.
Objeto: `apps/go-api-ref` (Go 1.27, stdlib `net/http`) sobre `base/go-runtime` (distroless static), en Azure Container Apps **Consumption**, eastus2.
SLO de capacidad: p95 ≤ 100 ms, errores ≤ 1 %, descartes del generador ≤ 1 %.

Las predicciones numéricas viven en `bench/infra/profiles.json` (`perVcpuRps` × vCPU) y `analysis/model.py` calcula el error contra lo medido.

## H1 — Capacidad por réplica (knee) escala linealmente con vCPU
Estimación desde primeros principios (sin medir):
- `ping`: ~100 µs de CPU por request incluyendo red y JSON mínimo → **10 000 rps por vCPU**.
- `echo` (~1 KB decode+encode): ~2× el costo de ping → **5 000 rps por vCPU**.
- `cpu` (iters=1000): sha256 de 32 B ≈ 150 ns × 1000 ≈ 150 µs + ~50 µs de HTTP → **5 000 rps por vCPU**.

| perfil | vCPU | ping | echo | cpu |
|---|---|---|---|---|
| c025 | 0.25 | 2 500 | 1 250 | 1 250 |
| c050 | 0.5 | 5 000 | 2 500 | 2 500 |
| c100 | 1 | 10 000 | 5 000 | 5 000 |
| c200 | 2 | 20 000 | 10 000 | 10 000 |
| c400 | 4 | 40 000 | 20 000 | 20 000 |

Riesgos de la predicción (qué esperamos ver fallar): (a) c025 pierde eficiencia por throttling de cuota CFS con `GOMAXPROCS` ≥ 2 (error esperado −10 % a −30 %); (b) c400 `ping` puede quedar limitado por el generador (k6 con 4 vCPU) o por el proxy de ingress, no por la app; el reporte lo marca como `generatorBound`/`unsaturated`.

## H2 — Costo de CPU por request
En el knee, utilización ≈ 90 %: `cpu·s/req ≈ 0.9 / rps_knee` → ping ≈ 90 µs, echo ≈ 180 µs, cpu ≈ 180 µs, independiente del tamaño del perfil (±20 %).

## H3 — Consumo en reposo
- CPU idle < 0.002 cores (ticker de 5 s + GC de fondo).
- RSS 8 MiB (rango 4–12 MiB); memoria del cgroup 20 MiB (rango 10–35 MiB, incluye page cache del binario).
- Sin relación con el tamaño del perfil (el límite de memoria no cambia el consumo base).

## H4 — Costo: el cargo por request domina
Con los precios de la Retail Prices API (vCPU activo 0.000024 $/s, memoria 0.000003 $/GiB·s, 0.40 $/M requests):
`$/h(c100) = (1×0.000024 + 2×0.000003)×3600 = 0.108`. A 70 % del knee de `ping`, el cómputo cuesta ≈ **0.004 $/1M req** frente a **0.40 $/1M** del cargo por requests → el cargo por requests es > 95 % del costo variable para endpoints livianos. Solo endpoints CPU-pesados (≥ 2 ms/req) hacen que el cómputo domine.

## H5 — Cold start (min=0)
p50 ≈ 8 s, p95 ≈ 15 s (imagen de 3.6 MB; el costo es de scheduling de réplica, no de pull). Petición caliente posterior p50 < 5 ms.

## H6 — Scale-out con regla HTTP por concurrencia
Regla `concurrentRequests=50`. Por la ley de Little, con latencia ≈ 5 ms a 20 000 rps la concurrencia es ≈ 100 → la regla pide ~2 réplicas, pero la CPU requiere ≈ 8 réplicas de 0.5 vCPU (2 500 rps c/u). Predicción: **la regla por concurrencia sub-aprovisiona para cargas CPU-bound**; el p95 supera el SLO cuando el rps ofrecido excede ≈ 2× la capacidad de 2–3 réplicas, y `maxReplicas=30` no es el límite efectivo (lo es la métrica de escala).

## Addendum post-smoke (2026-12-13) — NO es una hipótesis pre-medición
Un smoke test de **un solo perfil (c050, 3 pasos)** se ejecutó antes de la corrida completa. Se registra aquí, sin editar H1–H6, para no reescribir la historia:

- **Observado** (c050, GOMAXPROCS sin fijar): `ping`, `echo` y `cpu` toparon todos en ≈ 1 500–2 300 rps logrados y con p95 ≈ 95–100 ms ya en el primer paso. Predicción H1 para c050: 5 000 / 2 500 / 2 500 → **error ≈ −55 % a −10 %**, y el hecho de que tres endpoints con costos de CPU muy distintos topen en el mismo valor indica un límite que no es el costo del handler.
- **Observado** (todos los perfiles): `GOMAXPROCS` = 2 o 4 sin relación con el vCPU del perfil (incluido 0.25 vCPU) y los archivos del cgroup no existen dentro de Container Apps. Go no ve la cuota de CPU.
- **H7 (nueva, informada por el smoke — post-hoc):** con `GOMAXPROCS` sin fijar, los perfiles con vCPU < nº de CPUs visibles sufren throttling CFS (periodo 100 ms) que fija el p95 ≈ 95–100 ms y recorta la capacidad. Fijar `GOMAXPROCS = ceil(vCPU)` debe elevar el knee de c050 al menos 1.5× frente a `c050u` (control sin fijar) y reducir el p95 en carga baja por debajo de 20 ms. Si no ocurre, el cuello está en otra parte (ingress o generador).

H1 se mantiene sin cambios para los perfiles con `GOMAXPROCS` fijado; `c050u` mide el efecto de no fijarlo.

## Criterio de éxito del modelo
Error absoluto del knee ≤ 30 % en ≥ 70 % de las celdas (perfil × endpoint) medibles (no `generatorBound`). Si no se cumple, se corrige el modelo (no los datos) y se documenta en `docs/model/cost-model.md`.
