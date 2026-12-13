// Utilidades compartidas. Cada "paso" es un scenario constant-arrival-rate de duración fija con su
// propio nombre; asi k6 produce metricas por paso (sub-metricas por tag `scenario`) sin tags custom.
// El resultado se emite como UNA linea JSON por paso con prefijo SFK6 (Container Apps trunca
// lineas largas; una linea por paso evita perder datos) y llega a Log Analytics.

export const env = (k, d) => (__ENV[k] !== undefined && __ENV[k] !== '' ? __ENV[k] : d);

export function stepScenario(name, execName, rate, startSec, durSec) {
  const pre = Math.min(Math.max(Math.ceil(rate * 0.02), 10), 1500);
  const max = Math.min(Math.max(Math.ceil(rate * 0.4), 50), 3000);
  return {
    executor: 'constant-arrival-rate',
    exec: execName,
    rate: Math.max(Math.round(rate), 1),
    timeUnit: '1s',
    duration: `${durSec}s`,
    startTime: `${startSec}s`,
    preAllocatedVUs: pre,
    maxVUs: max,
    gracefulStop: '5s',
  };
}

// Construye escenarios + thresholds vacios (los thresholds vacios crean las sub-metricas por scenario).
export function buildSteps(plan) {
  const scenarios = {};
  const thresholds = {};
  const windows = [];
  for (const p of plan) {
    scenarios[p.name] = stepScenario(p.name, p.exec, p.rate, p.startSec, p.durSec);
    for (const m of ['http_req_duration', 'http_reqs', 'http_req_failed', 'dropped_iterations']) {
      thresholds[`${m}{scenario:${p.name}}`] = [];
    }
    windows.push(p);
  }
  return { scenarios, thresholds, windows };
}

export function emitSteps(data, windows, tags) {
  const startMs = Date.now() - (data.state ? data.state.testRunDurationMs : 0);
  const val = (key, field) => {
    const m = data.metrics[key];
    return m && m.values && m.values[field] !== undefined ? m.values[field] : null;
  };
  for (const w of windows) {
    const sel = `{scenario:${w.name}}`;
    const line = {
      type: 'step',
      ...tags,
      name: w.name,
      endpoint: w.endpoint,
      step: w.step,
      offeredRps: Math.round(w.rate),
      startMs: Math.round(startMs + w.startSec * 1000),
      endMs: Math.round(startMs + (w.startSec + w.durSec) * 1000),
      reqs: val('http_reqs' + sel, 'count'),
      failed: val('http_req_failed' + sel, 'passes'),
      dropped: val('dropped_iterations' + sel, 'count') || 0,
      avgMs: val('http_req_duration' + sel, 'avg'),
      p50Ms: val('http_req_duration' + sel, 'med'),
      p90Ms: val('http_req_duration' + sel, 'p(90)'),
      p95Ms: val('http_req_duration' + sel, 'p(95)'),
      p99Ms: val('http_req_duration' + sel, 'p(99)'),
      maxMs: val('http_req_duration' + sel, 'max'),
    };
    console.log('SFK6 ' + JSON.stringify(line));
  }
  return { stdout: '' };
}

export const trendStats = ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'];
