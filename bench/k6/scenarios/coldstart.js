// Cold start: la app autoscale escala a 0 tras `cooldownSeconds` sin tráfico. Cada repetición espera
// SLEEP_SECONDS (> cooldown + polling), mide el tiempo hasta la primera respuesta y luego una petición
// "caliente" de referencia. Un solo VU, una iteración por repetición.
import http from 'k6/http';
import { sleep } from 'k6';
import { env } from './lib.js';

const TARGET = env('TARGET', 'http://localhost:8080');
const RUN_ID = env('RUN_ID', 'local');
const REPS = parseInt(env('REPS', '6'));
const SLEEP = parseInt(env('SLEEP_SECONDS', '240'));

export const options = {
  scenarios: {
    coldstart: {
      executor: 'per-vu-iterations',
      vus: 1,
      iterations: REPS,
      maxDuration: `${REPS * (SLEEP + 180)}s`,
    },
  },
  noUsageReport: true,
};

export default function () {
  sleep(SLEEP); // asegura escala a cero antes de cada medición
  const startMs = Date.now();
  const cold = http.get(`${TARGET}/healthz`, { timeout: '120s' });
  const warm = http.get(`${TARGET}/healthz`, { timeout: '30s' });
  console.log(
    'SFK6 ' +
      JSON.stringify({
        type: 'coldstart',
        runId: RUN_ID,
        rep: __ITER + 1,
        startMs,
        status: cold.status,
        coldMs: cold.timings.duration,
        warmMs: warm.timings.duration,
      }),
  );
}
