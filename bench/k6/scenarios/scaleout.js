// Scale-out sobre la app con autoscale: pasos de tasa creciente de /v1/cpu (carga CPU-bound).
// El número de réplicas vs tiempo se toma de Azure Monitor (metric Replicas) en analysis/collect.py.
import http from 'k6/http';
import { env, buildSteps, emitSteps, trendStats } from './lib.js';

const TARGET = env('TARGET', 'http://localhost:8080');
const RUN_ID = env('RUN_ID', 'local');
const STEP_SEC = parseInt(env('STEP_SECONDS', '60'));
const RATES = env('RATES', '500,1500,3000,5000,8000,12000,16000,20000').split(',').map(Number);

const plan = RATES.map((r, i) => ({
  name: `scaleout_s${String(i + 1).padStart(2, '0')}`,
  exec: 'cpu',
  endpoint: 'cpu',
  step: i + 1,
  rate: r,
  startSec: i * (STEP_SEC + 5),
  durSec: STEP_SEC,
}));
const built = buildSteps(plan);

export const options = {
  scenarios: built.scenarios,
  thresholds: built.thresholds,
  summaryTrendStats: trendStats,
  discardResponseBodies: true,
  noUsageReport: true,
};

export function cpu() {
  http.get(`${TARGET}/v1/cpu?iters=1000`, { timeout: '30s' });
}

export function handleSummary(data) {
  return emitSteps(data, built.windows, { scenario: 'scaleout', profile: 'autoscale', runId: RUN_ID });
}
