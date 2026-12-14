// Cloudhop load test for k6, against a local server from serve.py only. Never point it at a real deployment.
// Signed-in dashboard reads ramp up while health checks and pipeline reports arrive at a steady rate.
//   k6 run load.js                    ramp to 200 users over 3 minutes
//   k6 run -e PROFILE=spike load.js   jump to 500 users for a minute
import http from 'k6/http';
import { check, sleep } from 'k6';

const BASE = __ENV.BASE || 'http://localhost:8799';
const ORIGIN = { Origin: BASE };
const SPIKE = __ENV.PROFILE === 'spike';
const length = SPIKE ? '70s' : '3m';

export const options = {
  scenarios: {
    dashboard: {
      executor: 'ramping-vus', exec: 'dashboard', startVUs: 0,
      stages: SPIKE
        ? [{ duration: '15s', target: 500 }, { duration: '45s', target: 500 }, { duration: '10s', target: 0 }]
        : [{ duration: '30s', target: 20 }, { duration: '1m', target: 100 }, { duration: '1m', target: 200 }, { duration: '30s', target: 0 }],
    },
    health: { executor: 'constant-arrival-rate', exec: 'health', rate: 50, timeUnit: '1s', duration: length, preAllocatedVUs: 20, maxVUs: 100 },
    reports: { executor: 'constant-arrival-rate', exec: 'report', rate: 5, timeUnit: '1s', duration: length, preAllocatedVUs: 5, maxVUs: 20 },
  },
  thresholds: {
    http_req_failed: ['rate<0.01'],
    'http_req_duration{scenario:dashboard}': ['p(95)<800'],
    'http_req_duration{scenario:health}': ['p(95)<200'],
  },
};

// 429 from the report cap (REPORTS_PER_HOUR per project) is the cap working, not a failure.
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 299 }, 429));

export function setup() {
  const login = http.post(`${BASE}/api/auth/login`, JSON.stringify({ token: 'load-admin-token' }), { headers: { ...ORIGIN, 'Content-Type': 'application/json' } });
  if (login.status !== 200) throw new Error(`Sign-in failed with ${login.status}. Is serve.py running?`);
  const cookie = Object.entries(login.cookies).map(([name, values]) => `${name}=${values[0].value}`).join('; ');
  const projects = http.get(`${BASE}/api/projects`, { headers: { ...ORIGIN, Cookie: cookie } }).json('projects').map((project) => project.id);
  return { cookie, projects };
}

export function dashboard(data) {
  const params = { headers: { ...ORIGIN, Cookie: data.cookie } };
  const id = data.projects[Math.floor(Math.random() * data.projects.length)];
  const responses = http.batch([
    ['GET', `${BASE}/api/home`, null, { ...params, tags: { name: 'home' } }],
    ['GET', `${BASE}/api/projects`, null, { ...params, tags: { name: 'projects' } }],
    ['GET', `${BASE}/api/projects/${id}/status`, null, { ...params, tags: { name: 'status' } }],
    ['GET', `${BASE}/api/projects/${id}/metrics?range=7d`, null, { ...params, tags: { name: 'metrics-7d' } }],
  ]);
  check(responses, { 'all 200': (list) => list.every((response) => response.status === 200) });
  sleep(1);
}

export function health() {
  check(http.get(`${BASE}/api/health`, { tags: { name: 'health' } }), { 'health 200': (response) => response.status === 200 });
}

export function report() {
  const body = JSON.stringify({ event: 'report', cloud: 'aws', costMonthToDate: 4.2 });
  const response = http.post(`${BASE}/api/report`, body, { headers: { Authorization: 'Bearer load-report-token', 'Content-Type': 'application/json' }, tags: { name: 'report' } });
  check(response, { 'report accepted or capped': (r) => r.status === 200 || r.status === 429 });
}
