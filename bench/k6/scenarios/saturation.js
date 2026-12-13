// Saturación por endpoint: N pasos de tasa de llegada creciente (hasta RATE_<EP> = 2 x knee predicho).
// De cada paso se obtiene latencia/errores/descartes; el knee se calcula en analysis/model.py.
import http from 'k6/http';
import { env, buildSteps, emitSteps, trendStats, REQ_TIMEOUT } from './lib.js';

const TARGET = env('TARGET', 'http://localhost:8080');
const PROFILE = env('PROFILE', 'unknown');
const RUN_ID = env('RUN_ID', 'local');
const STEPS = parseInt(env('STEPS', '12'));
const STEP_SEC = parseInt(env('STEP_SECONDS', '30'));
const GAP_SEC = parseInt(env('GAP_SECONDS', '5'));
const MAX_RPS = parseInt(env('MAX_RPS', '60000'));
const ENDPOINTS = env('ENDPOINTS', 'ping,echo,cpu').split(',');

const RATE = {
  ping: Math.min(parseInt(env('RATE_PING', '1000')), MAX_RPS),
  echo: Math.min(parseInt(env('RATE_ECHO', '1000')), MAX_RPS),
  cpu: Math.min(parseInt(env('RATE_CPU', '1000')), MAX_RPS),
};

const plan = [];
let t = 0;
for (const ep of ENDPOINTS) {
  for (let i = 1; i <= STEPS; i++) {
    plan.push({
      name: `${ep}_s${String(i).padStart(2, '0')}`,
      exec: ep,
      endpoint: ep,
      step: i,
      rate: (RATE[ep] * i) / STEPS,
      startSec: t,
      durSec: STEP_SEC,
    });
    t += STEP_SEC + GAP_SEC;
  }
}
const built = buildSteps(plan);

export const options = {
  scenarios: built.scenarios,
  thresholds: built.thresholds,
  summaryTrendStats: trendStats,
  discardResponseBodies: true,
};

const echoBody = JSON.stringify({
  id: 'bench-0001',
  user: { name: 'lab', roles: ['a', 'b', 'c'], active: true },
  items: Array.from({ length: 12 }, (_, i) => ({ sku: `SKU-${i}`, qty: i + 1, note: 'x'.repeat(40) })),
});
const jsonHeaders = { headers: { 'Content-Type': 'application/json' }, timeout: REQ_TIMEOUT };
const getParams = { timeout: REQ_TIMEOUT };

export function ping() {
  http.get(`${TARGET}/v1/ping`, getParams);
}
export function echo() {
  http.post(`${TARGET}/v1/echo`, echoBody, jsonHeaders);
}
export function cpu() {
  http.get(`${TARGET}/v1/cpu?iters=1000`, getParams);
}

export function handleSummary(data) {
  return emitSteps(data, built.windows, { scenario: 'saturation', profile: PROFILE, runId: RUN_ID });
}
