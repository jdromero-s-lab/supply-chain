# Modelo de costo computacional — Container Apps (Consumption)

Para cada perfil *p* (vCPU `v`, memoria `m` GiB) y endpoint *e*. Todas las magnitudes medibles salen de `analysis/model.py`; los precios de `analysis/pricing.py` (Azure Retail Prices API, sin hardcodear).

## 1. Capacidad por réplica
- `RPS_knee(p,e)`: mayor tasa sostenida donde **todos** los pasos hasta ella cumplen p95 ≤ SLO, errores ≤ 1 % y descartes ≤ 1 %. Si ningún paso falla, el valor es una **cota inferior** (`unsaturated`).
- `cpu_s_per_req(p,e) = Δcpu_cgroup / (rps_logrado · Δt)` en el paso del knee (CPU del contenedor leída de `cpu.stat`, cada 5 s).
- Predicción teórica: `RPS_pred = k_e · v`, con `k_e` rps por vCPU (`profiles.json`). El error `(medido − predicho)/predicho` es la métrica de calidad del modelo.

## 2. Costo
Facturación Consumption = **recursos asignados × tiempo** (no uso), con tarifa *active* o *idle* según la actividad de la réplica, más requests:

- `C_h^act(p) = (v·P_vcpu,act + m·P_mem,act)·3600`; `C_h^idle(p)` análogo con tarifas idle.
- `C_1M(p,e) = C_h^act(p) / (u·RPS_knee·3600) · 10^6 + P_req`, con utilización objetivo `u = 0.7`.
- No incluye el tier gratuito mensual (180 000 vCPU·s, 360 000 GiB·s, 2 M requests) ni ingress/egress/Log Analytics/ACR.
- Consecuencia: cuando `C_h/(u·RPS·3600)·10^6 ≪ P_req`, el cargo por requests domina y reducir CPU por request no baja la factura.

## 3. Ley de Little y escalado
- Concurrencia en vuelo `N = λ · W` (λ = rps, W = latencia media). La regla HTTP de ACA escala por `N / concurrentRequests`, **no** por CPU: para endpoints CPU-bound sub-aprovisiona (H6).
- Réplicas necesarias por CPU: `R_cpu = ⌈λ / (u·RPS_knee)⌉`; por concurrencia: `R_conc = ⌈λ·W / c⌉`. El mínimo seguro es `max(R_cpu, R_conc)`; `c` (concurrentRequests) debe fijarse de modo que `R_conc ≥ R_cpu`, es decir `c ≤ u·RPS_knee·W`.

## 4. Límites de escala
`RPS_total_max(p,e) = min(maxReplicas, ⌊Q/v⌋) · RPS_knee(p,e)` donde `Q` = cuota de cores del environment/suscripción (entrada explícita `--quota-cores`; hay que consultarla al ejecutar, no asumirla).
Más allá de ese punto el límite deja de ser la app: ingress (Envoy compartido), cuotas, o coordinación entre réplicas.

## 5. Universal Scalability Law (exploratoria)
`X(N) = λN / (1 + σ(N−1) + κN(N−1))` ajustada con (réplicas promedio, rps logrado) de los pasos de scale-out; pico en `N* = √((1−σ)/κ)`. Con autoscale las réplicas no están en equilibrio, así que el ajuste es indicativo.

## 6. Limitaciones conocidas
- Una sola réplica por perfil mide capacidad por réplica, no el efecto de ruido de vecinos en hosts compartidos de Consumption.
- Generador k6 de 4 vCPU: tasas > ~60 000 rps pueden no alcanzarse (se reporta como `generatorBound`).
- Las métricas de Azure Monitor tienen granularidad de 1 min; el análisis fino usa `cpu.stat` del cgroup y se contrasta con Monitor.
