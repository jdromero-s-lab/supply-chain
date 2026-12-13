#!/usr/bin/env bash
# Lanza una ejecución del Container Apps Job de k6, espera a que termine y la registra en runs.jsonl.
# Uso: run-job.sh <job> <rg> <image> <runs.jsonl> <profile> <scenario> [KEY=VAL ...]
#   scenario = nombre del script en /scripts (saturation | coldstart | scaleout)
# Variables opcionales: JOB_TIMEOUT_S (def. 7200), POLL_S (def. 15)
set -euo pipefail

JOB=$1; RG=$2; IMAGE=$3; RUNS=$4; PROFILE=$5; SCENARIO=$6; shift 6
TIMEOUT=${JOB_TIMEOUT_S:-7200}
POLL=${POLL_S:-15}

HERE=$(cd "$(dirname "$0")" && pwd)
RELOGIN_EVERY=${RELOGIN_EVERY_S:-420}   # el token de az caduca en ~10 min; se renueva antes
"$HERE/relogin.sh"
last_login=$(date +%s)

start=$(date +%s)
# K6_QUIET: sin barra de progreso (inundaba Log Analytics con decenas de miles de líneas).
# Va por variable de entorno porque `az` interpretaría --quiet como opción propia.
exec_name=$(az containerapp job start -n "$JOB" -g "$RG" \
  --image "$IMAGE" --container-name k6 \
  --args run "/scripts/${SCENARIO}.js" \
  --env-vars K6_QUIET=true K6_NO_USAGE_REPORT=true K6_LOG_FORMAT=raw "$@" \
  --query name -o tsv)
echo "[$(date -u +%FT%TZ)] ${SCENARIO}/${PROFILE}: ejecución ${exec_name}"

status=""
while :; do
  if [ $(( $(date +%s) - last_login )) -gt "$RELOGIN_EVERY" ]; then
    "$HERE/relogin.sh"; last_login=$(date +%s)
  fi
  status=$(az containerapp job execution show -n "$JOB" -g "$RG" --job-execution-name "$exec_name" \
    --query properties.status -o tsv 2>/dev/null || echo "Unknown")
  case "$status" in
    Succeeded|Failed|Stopped|Degraded) break ;;
  esac
  if [ $(( $(date +%s) - start )) -gt "$TIMEOUT" ]; then
    echo "::error::timeout esperando ${exec_name} (último estado: ${status})"
    status="Timeout"
    break
  fi
  sleep "$POLL"
done
end=$(date +%s)

printf '{"kind":"job","scenario":"%s","profile":"%s","execution":"%s","status":"%s","start":%s,"end":%s}\n' \
  "$SCENARIO" "$PROFILE" "$exec_name" "$status" "$start" "$end" >> "$RUNS"
echo "[$(date -u +%FT%TZ)] ${SCENARIO}/${PROFILE}: ${status} en $((end - start)) s"

[ "$status" = "Succeeded" ]
