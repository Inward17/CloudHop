# Setup

Running Cloudhop yourself: locally, in Docker, against LocalStack, with GitHub sign-in, and the demo build.

## Run locally

Needs Python 3.11 or later and Node 22. Create `backend/.env` (gitignored) with long random values:

```
ENCRYPTION_KEY=...
ADMIN_TOKEN=...
PUBLIC_URL=http://localhost:5173
ANTHROPIC_API_KEY=...
```

`ANTHROPIC_API_KEY` is Cloudhop's own key for the LLM agent. A user can add their own key in Accounts (Claude, OpenAI, Google Gemini, Mistral, Groq, xAI, DeepSeek, Together AI or OpenRouter, with the model they choose), which is then used instead for that user. With neither, the commands box uses keyword rules and failure explanations are off. `ENCRYPTION_KEY` must be 32 random bytes written as hex or base64; use `openssl rand -hex 32`. A passphrase is refused. To replace a key, put the old one in `ENCRYPTION_KEY_PREVIOUS`: saved secrets still open, and each is stored under the new key when saved again. Run Cloudhop as one process (the default); extra workers would mark each other's running moves failed. Set `GITHUB_TOKEN` (any token, no scopes) so Analyze is not limited to GitHub's 60 anonymous requests an hour; results are cached for ten minutes per repo. `ADMIN_TOKEN` turns on token sign-in, only for using Cloudhop directly on your own computer: it is refused when `PUBLIC_URL` is https, and ten wrong tokens in 15 minutes from one address pause it for that address. `AGENT_DAILY_LIMIT` (default 500) caps model calls on Cloudhop's key across all users per day; one agent request makes up to 8. The database is `backend/data/cloudhop.db` (gitignored); set `DATABASE_PATH` to put it elsewhere. Install the backend once:

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

On Windows the venv's programs are in `.venv\Scripts` instead of `.venv/bin`. Then start each in its own terminal:

```bash
cd backend && .venv/bin/uvicorn cloudhop.main:app --host 127.0.0.1 --port 8787
```

```bash
cd frontend && npm run dev
```

Open http://localhost:5173. API docs are at http://localhost:8787/api/docs (turned off when `PUBLIC_URL` is https). Run the tests from `backend/`:

```bash
.venv/bin/python -m pytest
```

The `run.sh` tests need `bash` and `jq`; they are skipped without them.

### Run with Docker

One container runs the API, the background job, the dashboard and the homepage on one address. With `backend/.env` in place (as above):

```bash
docker compose up --build
```

Open http://localhost:8787. Inside Docker, `PUBLIC_URL` defaults to that address (set `CLOUDHOP_PUBLIC_URL` to change it), and the database is kept in the `cloudhop-data` volume. The image never contains `backend/.env` or the database: settings are passed in when the container starts. Without Compose:

```bash
docker build -t cloudhop .
docker run --rm -p 127.0.0.1:8787:8787 --env-file backend/.env -e PUBLIC_URL=http://localhost:8787 -v cloudhop-data:/data cloudhop
```

### AWS on LocalStack

Runs the real AWS steps against LocalStack instead of an AWS account. Needs Docker, plus `tofu`, `aws`, `jq` and `git`:

```bash
docker run -d --name cloudhop-localstack -p 4566:4566 -e SERVICES=iam,sts,s3,ec2,ssm,cloudformation localstack/localstack:4.14.0
```

```bash
cd backend && LOCALSTACK_URL=http://localhost:4566 .venv/bin/python -m pytest tests/test_localstack.py
```

`4.14.0` is the last LocalStack Community image that runs without an account. Newer images need a free LocalStack account and `LOCALSTACK_AUTH_TOKEN`. The same tests run against [Floci](https://floci.io) (`floci/floci` on port 4566), which also has the IAM policy simulator, so the live access check runs there. What LocalStack cannot show: the app running on a real server, OIDC token signatures (it does not check them), the IAM policy simulator (not in Community, so the live access check is skipped there), and the GitHub OIDC provider resource (a Pro CloudFormation type).

## Sign-up, sign-in and the GitHub App

Users sign up by continuing with GitHub: the first sign-in creates their account. One GitHub App handles both sign-in and repo access.

**Quick setup (local):** from `backend/`, run the script below and open the address it prints. It sends GitHub a ready-made app description (GitHub's App Manifest flow); check it and click Create GitHub App. The script then saves the app's id, slug, client id, client secret and private key to `backend/.env`. Restart the backend.

```bash
python scripts/create_github_app.py
```

Add `--org NAME` to create it under an organization. The app is private to its owner, has webhooks off, and asks for Contents, Pull requests, Actions and Workflows (read and write) plus Metadata (read).

**By hand:** create the app in Settings, Developer settings, GitHub Apps with:

- Callback URL: `<PUBLIC_URL>/api/auth/callback`
- Setup URL: `<PUBLIC_URL>/api/github/setup`, with "Redirect on update" checked
- Repository permissions: Contents, Pull requests, Actions and Workflows set to read and write. Metadata read. Add Pages (read and write) to move sites to GitHub Pages.
- Webhook: off

Then set `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY`, `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` as environment variables on the server, or in `backend/.env` locally. The private key works as GitHub downloads it; in `.env`, put it on one line in quotes with `
` for each line break.

`ALLOWED_GITHUB_USERS` is optional. Leave it unset for open sign-up, or set a comma-separated list of GitHub user ids or logins to allow only those people. Ids are safer: a login that is renamed or deleted can be taken by someone else. Find an id at `https://api.github.com/users/<login>`. Once GitHub sign-in works, delete `ADMIN_TOKEN`.

When someone installs the app, GitHub's redirect names an installation id that anyone could forge. Cloudhop sends them through a GitHub sign-in and only saves the installation if their GitHub account can see it. It also saves which repos that person can reach through the installation, and that account only works for those repos, so an org-wide install does not open repos the person cannot use. Reconnect the app after getting access to more repos. Installs saved before this existed show "Reconnect needed" in Accounts, with a Reconnect button that runs the same GitHub confirmation.

Email and password sign-up is not offered, so there are no passwords to store, reset or leak.

## Hosting Cloudhop

Not set up yet: the Python backend is tested locally only for now. Reports from the pipelines need a public address, so real end-to-end testing will need it hosted.

The `Dockerfile` is the starting point. The plan: one FastAPI server serves the website and the API from one address, so sign-in cookies stay first-party. Run it behind HTTPS (for example Caddy or a platform's built-in TLS) with `PUBLIC_URL` set to that address, a persistent disk for the SQLite file, and one instance (the background job and SQLite assume one).

Losing `ENCRYPTION_KEY` makes saved tokens unreadable. GitHub App accounts keep working.

### Health check and operator log

`GET /api/health` needs no sign-in, for a load balancer or uptime monitor. It answers 200 when the process is up, the database answers a query and the background job is running, and 503 otherwise, with one word per check: `{"ok": true, "checks": {"process": "ok", "database": "ok", "backgroundJobs": "ok"}, "lastJobRunAt": ...}`. `backgroundJobs` is `starting` until the first 5-minute run, `late` after two missed runs, `stopped` if the job ended, and `off` with `CLOUDHOP_SCHEDULER=off`. The Docker image checks `/api/health/container` instead: the same, but `late` counts as healthy, as restarting a busy Cloudhop would not help. The Docker image's health check uses it too, so a host set to restart unhealthy containers restarts Cloudhop when any of the three stops working. The background job checks 20 sites at a time and sends at most 5 daily report requests at a time, on separate limits. A site that never answers takes about 10 seconds, so one run gets through about 600 unreachable sites in its 5 minutes; past that, runs start late. Reachable sites answer much faster.

The Operator log page (`#/ops`, API `GET /api/ops/logs`) shows problems in Cloudhop itself: failed requests (5xx), exceptions, errors and rate limits from the platforms Cloudhop calls, warnings from the background job, and requests slower than 3 seconds. Only operators see it: set `OPERATOR_GITHUB_USERS` to a comma-separated list of GitHub user ids (safer: a renamed login can be claimed by someone else) or logins. The local admin is an operator while `ADMIN_TOKEN` sign-in is allowed. Secrets, tokens and env values are removed before an entry is stored, request query strings are never kept, and the log holds the newest 5,000 entries. Entries older than 14 days are deleted whenever the log is written or read, when Cloudhop starts, and by the daily background job; until one of those happens an expired entry can stay in the database, but it is never shown.

The Platform status page (`#/status`, API `GET /api/status/platforms`) shows each supported platform's public status page, read on the server from a fixed list in `backend/cloudhop/status.py` and cached for 5 minutes. Platforms with no public status API (Hetzner, Railway, Google Gemini, xAI, DeepSeek, Together AI, OpenRouter) show a link instead.

## Demo on GitHub Pages

The Demo workflow builds `demo/` with the dashboard from `frontend/public` and publishes it when those folders change on `main`: the landing page at https://inward17.github.io/CloudHop/ and the demo dashboard at https://inward17.github.io/CloudHop/demo/. On the published landing page, "Get started" and "Try the demo" open the demo. Build it yourself:

```bash
node demo/build.js _site
```

## Layout

- `backend/`: the API, in Python with FastAPI. SQLite for storage, and a background job every 5 minutes for uptime checks. Port 8787 locally.
- `frontend/`: the dashboard, plain HTML, CSS and JavaScript. Port 5173 locally; its dev server passes `/api/*` to the backend, so the browser only talks to one site. In production the backend serves these files itself, from the same address.
- `demo/`: the GitHub Pages demo. `demo/engine/` is a frozen JavaScript copy of the backend logic, so the demo runs entirely in the browser with sample data. It can drift from the Python backend over time.

## Your first project

1. Sign in, then open Accounts and choose Add account. Connect a code host and save a cloud account (AWS, GCP, DigitalOcean, Hetzner or a Hostinger server). Use a sandbox account while testing. Access shows what each one lets Cloudhop reach.
2. Create a project from a repo. Save the report token shown once as repo secret `CLOUDHOP_REPORT_TOKEN`. Put app settings in `CLOUDHOP_ENV`, one `NAME=value` per line. Values are used exactly as typed, including `$` and `#`. Put quotes around a value that spans several lines; quoted values follow the Docker Compose rules.
3. In the project's Setup tab, connect a saved cloud account and run the downloaded file in that cloud.
4. Open the install PR, review it, merge it.
5. Use Overview to check the connection, deploy, then switch. Metrics shows uptime, response time, outages, spend and server load.
6. Remove each cloud when finished, or it keeps billing. Deleting a project (bottom of Setup or Hosting) removes it from Cloudhop only; servers keep running until destroyed.

Lost the report token? Regenerate it on the Setup tab; the old one stops working at once.
