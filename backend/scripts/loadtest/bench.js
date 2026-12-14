// What one endpoint costs on its own: 10 users requesting it with no pause for 15 seconds, against serve.py.
//   k6 run -e ENDPOINT=/api/home bench.js
import http from 'k6/http';

const BASE = __ENV.BASE || 'http://localhost:8799';
const ORIGIN = { Origin: BASE };
export const options = { vus: 10, duration: '15s', summaryTrendStats: ['avg', 'med', 'p(95)'] };

export function setup() {
  const login = http.post(`${BASE}/api/auth/login`, JSON.stringify({ token: 'load-admin-token' }), { headers: { ...ORIGIN, 'Content-Type': 'application/json' } });
  if (login.status !== 200) throw new Error(`Sign-in failed with ${login.status}. Is serve.py running?`);
  return Object.entries(login.cookies).map(([name, values]) => `${name}=${values[0].value}`).join('; ');
}

export default function (cookie) {
  http.get(`${BASE}${__ENV.ENDPOINT || '/api/health'}`, { headers: { ...ORIGIN, Cookie: cookie } });
}
