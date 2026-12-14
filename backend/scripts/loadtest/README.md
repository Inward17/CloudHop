# Load tests

[k6](https://k6.io) scripts that measure how much one Cloudhop process can take. They run against a local server with a throwaway database. Never point them at a real deployment.

From `backend/`, in three terminals:

```bash
rm -f /tmp/cloudhop-load.db*
python scripts/loadtest/seed.py /tmp/cloudhop-load.db
python scripts/loadtest/serve.py /tmp/cloudhop-load.db
k6 run scripts/loadtest/load.js
```

Start every run from a fresh database: `seed.py` refuses a path that already exists. It adds 20 projects, 7 days of uptime checks every 5 minutes and 30 days of cost reports, plus 100 report-only projects owned by another user. `load.js` spreads its reports over those 100, so a 3-minute run sends each about 9, far under the 300-an-hour cap, and the dashboard projects stay the same. `serve.py` starts Cloudhop on `127.0.0.1:8799` with a fresh encryption key, a known admin token, no AI key and the background job off. It still reads `backend/.env` for anything else, so use a checkout without real keys.

| Script | What it does |
|---|---|
| `load.js` | Signed-in users load the dashboard (home, projects, a project's status and 7-day metrics) once a second, ramping to 200 over 3 minutes, while `/api/health` gets 50 requests a second and `/api/report` 5. Fails if more than 1% of requests fail, more than 1% of checks fail, any report is capped (429), or p95 is over 800 ms for the dashboard or 200 ms for health. Only report requests may answer 429 without counting as failed; accepted and capped reports are counted apart (`reports_accepted`, `reports_capped`). |
| `load.js` with `-e PROFILE=spike` | The same, jumping to 500 users for a minute, to see how it fails. |
| `bench.js` with `-e ENDPOINT=/api/home` | One endpoint alone, 10 users with no pause, to see what it costs. |

## Results on 2026-12-14

One process on a Windows development machine, k6 2.4.0. A Linux server behind Caddy will differ, so compare runs on the same machine.

| Endpoint alone (`bench.js`) | Requests/s | Median | p95 |
|---|---|---|---|
| `/api/health` | 631 | 9 ms | 39 ms |
| `/api/projects` | 604 | 16 ms | 19 ms |
| `/api/projects/{id}/status` | 349 | 28 ms | 33 ms |
| `/api/projects/{id}/metrics?range=24h` | 296 | 33 ms | 52 ms |
| `/api/home` | 284 | 34 ms | 59 ms |
| `/api/projects/{id}/metrics?range=7d` | 138 | 69 ms | 119 ms |

- **Ramp to 200 users, fresh database:** 22,254 requests, no failed requests or checks, 774 reports accepted and none capped, about 123 requests/s. It slowed down badly: p95 20 s for the dashboard and 3.8 s for health, so the latency thresholds failed.
- **Reports are expensive.** With 10 users loading `/api/home`, adding 5 accepted reports a second cut home requests by about a third (5,843 to 3,961 in 20 s), so one accepted report costs roughly 65 ms of server time. A first run of this test sent every report with one project's token, so most were capped at 429 and cheap; it showed about 230 requests/s, which overstated capacity.
- **Spike to 500 users** (first run, mostly capped reports): about half the requests were refused at connect ("No connection could be made"), none crashed the server, and it answered health checks again straight after.
- Without reports, one dashboard load is about 15 ms of server work, so one process serves about 60 a second. An open project page refreshes every 15 seconds.
- The 7-day metrics are the most expensive call: about 2,000 rows grouped in Python (`store.summarize_checks`).
