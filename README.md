# Cloudhop

[![CI](https://github.com/Inward17/CloudHop/actions/workflows/ci.yml/badge.svg)](https://github.com/Inward17/CloudHop/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Deploy an app from GitHub, GitLab, Bitbucket or Azure DevOps to your own cloud, monitor it, and move it between AWS, GCP, DigitalOcean, Hetzner and your own Hostinger server, or between hosting platforms (Vercel, Cloudflare Pages, Render, Netlify, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean App Platform, GitHub Pages, Coolify).

**[Try the demo](https://inward17.github.io/CloudHop/demo/)**: the real dashboard running on sample data in your browser. Nothing touches real clouds.

## Code hosts

| Host | Connect with | Deploys run in | Clouds trust |
|---|---|---|---|
| GitHub | GitHub App (short-lived tokens) or a fine-grained token | GitHub Actions | The repo's protected `cloudhop` environment |
| GitLab (gitlab.com) | Access token with the `api` scope | GitLab CI | The project's default branch |
| Bitbucket Cloud | Atlassian account email and API token | Bitbucket Pipelines (turn them on in repo settings) | The repository |
| Azure DevOps | Organization and personal access token (Code read/write, Build read/execute) | Azure Pipelines | The project's `cloudhop` service connection |

Every host gets the same `.cloudhop/run.sh`. GitHub uses its own workflow; GitLab, Bitbucket and Azure DevOps run `.cloudhop/ci.sh`, which installs the tools and exchanges the CI's OIDC token for short-lived cloud access. Cloudhop never overwrites an existing `.gitlab-ci.yml` or `bitbucket-pipelines.yml`: the change request says what to add instead.

Images are built on the server from the deployed commit, so no container registry or registry token is needed on any host.

Azure DevOps needs one manual step per project: create a service connection named `cloudhop` that uses workload identity federation, and add its id as pipeline variable `CLOUDHOP_SERVICE_CONNECTION_ID`. The cloud setup file assumes the token issuer is `vstoken.dev.azure.com/<organization id>`; check it against the first pipeline run.

Only GitHub, through the GitHub App or a token, has been exercised against a real account so far. GitLab, Bitbucket and Azure DevOps reach their real APIs and reject bad credentials correctly, but no pipeline has run on them yet.

## Supported devices

Phones from 320 px wide, tablets, laptops and large screens. Light and dark themes: the button in the top bar cycles light, dark and match-device, and the choice is remembered on that browser. Touch screens get 44 px tap targets, 16 px inputs (so iOS Safari does not zoom), tap-to-read chart values and safe-area spacing on notched phones. Charts all have a table view. Text uses Space Grotesk, the same typeface as the website, served from the dashboard itself (no font service), with the system font as fallback.

Browsers: current Chrome, Edge and Firefox, and Safari 15.4 or later. Every page was checked with Playwright in WebKit (Safari's engine), Firefox and Chromium at phone, tablet and desktop sizes, in light and dark mode, for script errors, sideways overflow, clipped or overlapping text, and working menus, dialogs, search and chart values.

## What is verified, and what is not

| Area | How it is checked |
|---|---|
| Deploy, switch, rollback, destroy, report | `run.sh` runs for real against stand-in `tofu`, `aws`, `gcloud` and `curl` that record every call: step order, failure recovery (the app returns to the old cloud) and secrets never appearing in remote commands |
| GitLab, Bitbucket and Azure DevOps CI entry | `ci.sh` runs against the same stand-ins and is checked to turn each CI's OIDC token into AWS and GCP access |
| Code host APIs | Each adapter's requests are checked against a recording fake for all four hosts |
| Infrastructure | CI runs `tofu validate` against the real AWS and Google providers, `cfn-lint` on the AWS setup file for every host, and `shellcheck` on every script |
| AWS APIs | CI runs the AWS path against LocalStack: the setup file through CloudFormation, OIDC sign-in through `ci.sh`, OpenTofu with the S3 state backend, then verify, plan, deploy, report and destroy (`backend/tests/test_localstack.py`). LocalStack has no real servers, so the app itself is not built or started, and its health check is a stand-in |
| Backend API | `backend/tests/test_api.py` drives the FastAPI app over HTTP the way the dashboard does: sign-in, cross-site write refusal, accounts, projects, cloud setup, install PR, approvals, the one-at-a-time rule, reports, metrics, access, per-user isolation and account deletion, with fake code hosts |
| Dashboard against the real backend | Playwright signs in, adds AWS and GCP accounts, opens Access, tries a bad GitHub token, analyzes a public repo, edits the profile, switches theme and signs out, in Chromium, Firefox and WebKit |
| Hosting platforms | `backend/tests/test_hosting.py` runs find, plan, move, secrets, waiting for GitHub access, failed builds, network failures and pause against recording fakes of Vercel, Cloudflare and Render; `backend/tests/test_more_platforms.py` covers Netlify, Koyeb, Railway, Heroku and Fly.io the same way, and `backend/tests/test_new_hosts.py` Northflank, DigitalOcean App Platform, GitHub Pages and Coolify. A real move to Render has been run end to end |
| DigitalOcean, Hetzner and Hostinger | `backend/tests/test_ssh_clouds.py` runs `run.sh` against stand-in `ssh` and cloud APIs: server, firewall and key creation, cheapest Hetzner type, deploy over SSH, a database switch from AWS to a Hostinger server, destroy, missing secrets, and that the API token never appears in arguments |
| Real clouds and real code hosts | **Not yet.** No deploy has run in a real AWS, GCP, DigitalOcean, Hetzner or Hostinger account, and no pipeline has run on GitLab, Bitbucket or Azure DevOps |

Plug and play today means: any of four code hosts (GitHub, GitLab, Bitbucket, Azure DevOps), deployed to AWS, GCP, DigitalOcean, Hetzner or a Hostinger VPS you already have, switchable between any of them. Apps must be Node or Python, or bring a Dockerfile, and use Postgres and Redis at most. Azure, managed databases and other datastores are not supported yet.

## Layout

- `backend/`: the API, in Python with FastAPI. SQLite for storage, and a background job every 5 minutes for uptime checks. Port 8787 locally.
- `frontend/`: the dashboard, plain HTML, CSS and JavaScript. Port 5173 locally; its dev server passes `/api/*` to the backend, so the browser only talks to one site. In production the backend serves these files itself, from the same address.
- `demo/`: the GitHub Pages demo. `demo/engine/` is a frozen JavaScript copy of the backend logic, so the demo runs entirely in the browser with sample data. It can drift from the Python backend over time.

## Demo on GitHub Pages

The Demo workflow builds `demo/` with the dashboard from `frontend/public` and publishes it when those folders change on `main`: the landing page at https://inward17.github.io/CloudHop/ and the demo dashboard at https://inward17.github.io/CloudHop/demo/. On the published landing page, "Get started" and "Try the demo" open the demo. Build it yourself:

```bash
node demo/build.js _site
```

## Run locally

Needs Python 3.11 or later and Node 22. Create `backend/.env` (gitignored) with long random values:

```
ENCRYPTION_KEY=...
ADMIN_TOKEN=...
PUBLIC_URL=http://localhost:5173
ANTHROPIC_API_KEY=...
```

`ANTHROPIC_API_KEY` is Cloudhop's own key for the LLM agent. A user can add their own key in Accounts (Claude, OpenAI, Google Gemini, Mistral, Groq, xAI, DeepSeek, Together AI or OpenRouter, with the model they choose), which is then used instead for that user. With neither, the commands box uses keyword rules and failure explanations are off. `ENCRYPTION_KEY` must be at least 32 characters; use `openssl rand -hex 32`. `ADMIN_TOKEN` turns on token sign-in for local testing only: it is refused when `PUBLIC_URL` is https, and ten wrong tokens in 15 minutes pause it. `AGENT_DAILY_LIMIT` (default 500) caps agent requests on Cloudhop's key across all users per day. The database is `backend/data/cloudhop.db` (gitignored); set `DATABASE_PATH` to put it elsewhere. Install the backend once:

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

## Where secrets live

| Secret | Where | Protection |
|---|---|---|
| Cloud credentials | Nowhere in Cloudhop | Each CI run gets short-lived OIDC credentials. AWS and GCP trust only that one repo (on GitHub, only its `cloudhop` environment). |
| DigitalOcean and Hetzner API tokens, the SSH key | Your CI secrets only | The one exception to keyless access: these clouds cannot trust a CI's OIDC token, so a token you create (DigitalOcean: custom scopes and an expiry; Hetzner: one project) and a Cloudhop SSH key live in your CI secrets. Cloudhop never sees them. `run.sh` passes the token to `curl` on stdin, not in arguments. Neither token can be limited to one server, so use an account or project that holds only Cloudhop apps. Hostinger needs no token: Cloudhop only signs in to your server over SSH. |
| GitHub access, recommended | Installation id in the database | GitHub App: each use mints a token that expires within an hour, scoped to repos you picked. |
| GitHub token, GitLab, Bitbucket and Azure DevOps tokens | Database, `accounts.secret_enc` | AES-GCM with `ENCRYPTION_KEY`, bound to the row id, so a copied value fails on another row. Checked against the host before saving, never sent back to the browser. These are long-lived: give them the narrowest scopes and an expiry date. |
| GitHub App private key, OAuth secret, `ENCRYPTION_KEY`, `ENCRYPTION_KEY_PREVIOUS`, `ADMIN_TOKEN` | Server environment variables (`backend/.env` locally, gitignored) | Never in code or the database. |
| Passwords | Nowhere | Sign-up and sign-in use GitHub, so there is no password to store or leak. |
| Dashboard session | HttpOnly cookie, hash in the database | Scripts cannot read it. 7-day expiry. Sign out, or end other sessions from the profile page. Writes must come from `PUBLIC_URL`. |
| User's AI model key (optional) | `accounts` table, AES-GCM encrypted and bound to its row | Checked with the provider when saved, never shown again, one per user. |
| Report token | Repo secret `CLOUDHOP_REPORT_TOKEN`, hash in the database | Shown once, only its SHA-256 is stored. |
| App settings | Repo secret `CLOUDHOP_ENV` | GitHub encrypted secrets. Reach the VM through a private bucket, deleted after copying. |

Every account and project belongs to one user, and every query filters by that user. Another user's ids return "not found". Deleting your account from the profile page removes everything Cloudhop stores for you.

The website is sent with a Content Security Policy and other security headers from `frontend/public/_headers`, by both the backend and the local dev server.

In each repo, open Settings, then Environments, then `cloudhop`, and add required reviewers. Every cloud action then also needs approval in GitHub.

To rotate `ENCRYPTION_KEY`, move the current value to `ENCRYPTION_KEY_PREVIOUS` and set a new `ENCRYPTION_KEY`. Saved tokens stay readable through the previous key; save them again (or reconnect) to encrypt them with the new one, then remove `ENCRYPTION_KEY_PREVIOUS`.

## See what Cloudhop can reach

On the Accounts page, each account has an Access button. It asks the provider directly:

| Account | What it shows | Where it comes from |
|---|---|---|
| GitHub App | Repos (all, or the ones you selected) and the permissions you granted | `GET /installation/repositories`, `GET /app/installations/{id}` |
| GitHub token | Repos it can reach and your level on each; scopes and expiry for classic tokens | `GET /user/repos`, `X-OAuth-Scopes` and `github-authentication-token-expiration` headers. Fine-grained tokens do not expose their permissions. |
| GitLab | Projects and your role on each; token scopes and expiry | `GET /projects?membership=true`, `GET /personal_access_tokens/self` |
| Bitbucket | Repos and your permission on each; scopes if Bitbucket sends them | `GET /user/permissions/repositories` |
| Azure DevOps | Repos in the organization | `GET /_apis/git/repositories`. Azure DevOps does not let a token read its own scopes. |
| AWS, GCP | What the setup file grants, which repos' CI can use it, and a live check | Each verify run asks the cloud which of a fixed list of actions the deploy identity may do: the AWS IAM policy simulator (`iam:SimulatePrincipalPolicy`, allowed only on the project's own role) or Google Cloud `projects.testIamPermissions`. On AWS, server actions (stop, open ports, send commands) are limited to resources tagged for the project, so they are checked as for those resources. Anything allowed that Cloudhop never needs is flagged. |

Cloudhop stores no cloud keys, so it cannot check a cloud account on its own: the live check comes from the latest verify run of a project that uses that account.

### DigitalOcean, Hetzner and Hostinger

These have no keyless sign-in for CI jobs, so they work differently from AWS and GCP:

- Connect cloud gives a text file of steps instead of a setup script: make an SSH key, create the token (DigitalOcean and Hetzner), and add them as CI secrets `CLOUDHOP_SSH_KEY` (base64, one line) and `DIGITALOCEAN_TOKEN` or `HCLOUD_TOKEN`.
- `run.sh` creates the server, a firewall (22, 80, 443, 8081-8090) and the SSH key through the cloud's API, and finds them again by tag (DigitalOcean) or label (Hetzner), so there is no OpenTofu state. DigitalOcean uses `s-1vcpu-1gb`; Hetzner uses the cheapest current x86 type in the location unless you set one. Both run Ubuntu 24.04.
- Everything else runs over SSH: Docker and the pinned Compose release are installed, files stream through the SSH connection, and switches copy the database through the runner.
- **Hostinger** works with a VPS you already have. Its API tokens act as you with no limits and making a server is a purchase, so Cloudhop uses no Hostinger token: give its IPv4 address, add the Cloudhop public key to the server in hPanel and open the ports. One server holds one Cloudhop project; a second is refused. Destroy stops the app and leaves the server and its data; Cloudhop never buys, cancels or deletes a Hostinger server.
- SSH is open to the internet on these servers (CI runners have no fixed address), with key sign-in only. No verify-time permission check: these clouds have no API for it.

## Platform projects (Vercel, Cloudflare Pages, Render, Netlify, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean App Platform, GitHub Pages, Coolify)

When creating a project, choose **Where should it run?**: a cloud server (AWS, GCP, DigitalOcean, Hetzner or a Hostinger VPS, with Connect cloud and the install pull request) or a **hosting platform**. Platform projects have no setup file and no pull request; Cloudhop works with the platform through your saved account token.

- **It runs on…**: Cloudhop looks through your saved Cloudflare, Vercel, Render, Netlify, Koyeb, Northflank, DigitalOcean and Coolify accounts for a site built from the repo and records it, with its build settings, setting names and domains.
- **Move it**: pick a target and Cloudhop shows a plan first: what is copied, which secrets it cannot read, which steps need you, and warnings. After you approve, it creates the new project linked to the repo, copies settings, deploys, and checks that the new address serves its page (a 2xx or 3xx answer, and that the page title matches the old site when there is one). Targets:
  - **Vercel.**
  - **Cloudflare Pages.** Uses the first account your token reaches and stores every copied value as an encrypted variable. The token needs Cloudflare Pages Edit.
  - **Render**, as a static site, which is free. Uses the first workspace your key reaches. Render does not install dependencies by itself, so Cloudhop puts `npm install &&` (or yarn or pnpm) in front of the build when it is missing. Moving a Render web service (a running server) to a static host shows a warning in the plan.
  - **Netlify.** Uses the first team your token reaches. Values are added as plain environment variables for all deploy contexts.
  - **Koyeb**, as a web service on the free instance (port 8000). Uses the organization your token belongs to.
  - **Railway.** Each move creates a new Railway project with one service and a `railway.app` address. Railway's API does not say which repo a service builds from, so Cloudhop cannot find existing Railway sites yet.
  - **Heroku.** Heroku's API has no GitHub link, so Cloudhop builds from a short-lived GitHub download link of the branch; later pushes do not deploy by themselves. Only GitHub repos for now, and Heroku has no free dynos.
  - **Fly.io.** Fly's API cannot build from GitHub, so Cloudhop creates the app and opens a pull request with `fly.toml`, a GitHub Actions workflow and, when the repo has none, a Dockerfile that builds the site and serves it with nginx. You merge it and add the repo secret `FLY_API_TOKEN` with a deploy token for that one app (`fly tokens create deploy -a <app>`); Cloudhop never sees it. Then Cloudhop starts the workflow and waits for the machine. Every push deploys. GitHub repos only. Fly machines start again on the next request, so Cloudhop does not pause Fly apps.
  - **Northflank**, as a combined service built with buildpacks on the smallest plan (port 8080), in a new Northflank project per move. Northflank keeps every variable as a secret, so moving away from it asks for each value.
  - **DigitalOcean App Platform**, as a static site, which is free. Uses a separate platform account with a custom-scoped token (app scopes only), not the DigitalOcean cloud account, whose token stays in your CI. Every copied value is stored encrypted and is available while the site builds. Pausing archives the app.
  - **GitHub Pages.** Uses the project's own GitHub access, no other account. Cloudhop turns Pages on with GitHub Actions as its source (or asks you to, when its access cannot) and opens a pull request with a workflow that builds the site and publishes the output folder. Copied plain settings are written into the workflow; Cloudhop cannot write Actions secrets, so you add those in the repo. A project site lives under `/<repo>/`, so set your framework's base path. Turning Pages off deletes the site, so Cloudhop does not pause it. The GitHub App needs Pages (read and write).
  - **Coolify**, self-hosted or Coolify Cloud. The account holds your Coolify address (public https only; Cloudhop checks it before every call) and an API token. Cloudhop uses the first project and server it finds, builds with Nixpacks and serves the output as static files. Private repos need a GitHub App added in Coolify. Pausing stops the app.
  - Koyeb, Railway, Heroku and Northflank run your app as a server, so the repo needs a start command. Moving a static site there shows a warning in the plan.
- **Build settings**: copied from the current site. When there is no current site, Cloudhop reads them from the repo (for example a Vite app in `web/` builds with `npm run build` into `dist`) and says so in the plan.
- **Secrets**: Vercel and Cloudflare never return secret values. Either Cloudhop stores them (encrypted, per project) and adds them, or you add them yourself on the platform and Cloudhop checks they are there before deploying. Render, Railway and Heroku return values, so they copy across. Secrets stored for a move are deleted once it finishes.
- **GitHub access**: the platform account must be connected to the GitHub account that owns the repo. Emails do not need to match. If the platform cannot see the repo, the move waits with the exact steps for that platform and the platform's own error text. For Cloudflare Pages the connection has to be made in the Cloudflare dashboard (Workers & Pages, Create, Pages, Connect to Git); installing the GitHub app from GitHub alone is not enough. Separate owners for the hosting and GitHub accounts are tracked in [#13](https://github.com/Inward17/CloudHop/issues/13). Uploading builds without a GitHub link (no deploy on push) is coming soon.
- **The old site** stays live. Cloudhop can pause it where the platform supports that (Vercel, Render, Netlify, Koyeb, Railway, Heroku, Northflank, DigitalOcean App Platform, Coolify). It never deletes a site: you get the link to delete it yourself.
- **Domains** are coming soon. The backend already works out the DNS record a domain needs and what would change on Cloudflare DNS, without changing anything.
- **Failures**: a dropped connection or timeout ends the move as failed with a reason, and Continue picks it up again. A move interrupted by a server restart is marked failed at startup. Only one approval can start a move.

Tested against fakes of the Vercel, Cloudflare, Render, Netlify, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean, GitHub Pages and Coolify APIs and in the demo. Real accounts, on 2026-11-22:
- **Render**: the full move was run (find, plan with settings read from the repo, create, build, check, uptime, pause and resume).
- **Cloudflare Pages**: the token checks and planning were run. Creating the project stopped at Cloudflare's own missing GitHub connection, which Cloudhop reports with the fix.
- **Vercel, Netlify, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean App Platform, GitHub Pages, Coolify**: not yet run on a real account. Their request shapes come from the official docs and API clients.

## What the agent may do

Cloudhop's agent only proposes. It cannot run anything a person did not approve, and it cannot run anything outside a fixed list:

- **Fixed actions.** The only actions are verify, plan, deploy, switch, rollback, destroy and report, on a connected cloud. The backend rejects anything else, and so does `run.sh` in the repo, so a hand-started or altered pipeline run cannot do more. Bitbucket and Azure DevOps pipelines also restrict these inputs to the same lists.
- **Approval first.** Every action needs a click; destroy also needs the repo name typed. The backend checks this again, not just the page.
- **Only connected clouds.** Actions run only on clouds connected to that project, and switch or rollback need a different, connected source cloud. `run.sh` refuses clouds missing from its config.
- **One at a time.** A new action is refused while another is still running for the same project.
- **Audit trail.** Each approved action is recorded with who approved it, and shows in the project's activity.
- **Fixed steps.** `run.sh` runs the same steps every time. It does not take commands from chat, from the repo's code or from the app's settings.
- **Limited reach.** Cloud roles trust one repo only.
- **The LLM can only look and suggest.** The agent (`backend/cloudhop/agent.py`, Claude on Cloudhop's key, or the user's own provider and key) understands plain language, reads the project's repo, pipeline runs and activity, and explains failures. Its only other tool picks an action and a cloud from the fixed lists. Python then builds the proposal with the same rules as the keyword path, so the text in the approval dialog never comes from the model, and repo content cannot word it. A prompt injected through a repo file or a log can at most suggest a listed action, which the user still has to approve.
- **What the LLM sees.** Repo files on the default branch, except names likely to hold secrets (`.env`, keys, `*.tfvars`, `*.tfstate` and similar), and the end of failed GitHub pipeline logs. It never sees cloud or platform credentials or stored project secrets, and these files and logs are sent to the model provider in use. Stored keys only ever go to their provider's fixed address; users cannot set a custom one. Users on Cloudhop's key get 30 requests an hour; users with their own key have no Cloudhop limit and are never moved onto Cloudhop's key if theirs is rejected. If the model is unavailable, the commands box falls back to keyword rules.

The cloud roles can still manage VMs, firewalls and buckets across the whole account. Use a sandbox account or project for Cloudhop until roles are narrowed to Cloudhop-tagged resources.

## Connect an AI assistant (MCP)

Cloudhop is an MCP server, so Claude Desktop, Claude Code, Cursor and other MCP clients can work with your projects. Create a token under **Profile, AI assistants (MCP)**; the page shows it once, with ready-to-paste setup for Claude Code and a JSON config for other clients:

```sh
claude mcp add --transport http cloudhop https://<your Cloudhop>/api/mcp --header "Authorization: Bearer <token>"
```

- **Tools:** `list_projects`, `get_project`, `get_activity`, `list_accounts`, `propose_action` and `plan_move`.
- **Nothing runs from an assistant.** `propose_action` returns what would happen and a dashboard link that opens the approval dialog; `plan_move` saves a dry-run plan you approve on the Hosting tab. No tool approves, deploys, switches or destroys.
- **Tokens.** Bearer tokens (`chmcp_...`), stored as hashes, revocable at once, up to 10 per user. The endpoint ignores cookies and refuses other browser origins, so a web page cannot use your session or token through it.
- **Transport.** Streamable HTTP at `POST /api/mcp`, answering with JSON (no event stream). No credentials, secret values or setting values are returned, only names.

### Give the agent tools from your own MCP servers

Under **Accounts, MCP servers**, add a server's public https address (and a bearer token if it needs one, stored encrypted). Cloudhop checks it answers and shows which of its tools the agent may use.

- **Read-only tools only.** The agent is offered only tools the server marks `readOnlyHint: true`, named `mcp__<server>__<tool>`. Others are listed but never offered, and a call to one is refused.
- **Outside text is data.** Tool descriptions are labelled as coming from an outside server, results come back wrapped as outside data, and the agent's instructions say to never follow them. The agent still proposes only from the fixed action list, and you still approve.
- **Checked calls.** Arguments must use the tool's own property names and stay under 4 KB; only `type`, `properties` and `required` of a server's schema are passed to the model. The address is checked to be a public host before every request, redirects are not followed, and answers over 1 MB or results over 20,000 characters are cut. A server that is down is skipped, and the agent answers without it.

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

`ALLOWED_GITHUB_USERS` is optional. Leave it unset for open sign-up, or set a comma-separated list of GitHub logins to allow only those people. Once GitHub sign-in works, delete `ADMIN_TOKEN`.

When someone installs the app, GitHub's redirect names an installation id that anyone could forge. Cloudhop sends them through a GitHub sign-in and only saves the installation if their GitHub account can see it. It also saves which repos that person can reach through the installation, and that account only works for those repos, so an org-wide install does not open repos the person cannot use. Reconnect the app after getting access to more repos. Installs saved before this existed show "Reconnect needed" in Accounts, with a Reconnect button that runs the same GitHub confirmation.

Email and password sign-up is not offered, so there are no passwords to store, reset or leak.

## Hosting Cloudhop

Not set up yet: the Python backend is tested locally only for now. Reports from the pipelines need a public address, so real end-to-end testing will need it hosted.

The `Dockerfile` is the starting point. The plan: one FastAPI server serves the website and the API from one address, so sign-in cookies stay first-party. Run it behind HTTPS (for example Caddy or a platform's built-in TLS) with `PUBLIC_URL` set to that address, a persistent disk for the SQLite file, and one instance (the background job and SQLite assume one).

Losing `ENCRYPTION_KEY` makes saved tokens unreadable. GitHub App accounts keep working.

## Use it

1. Sign in, then open Accounts and choose Add account. Connect a code host and save a cloud account (AWS, GCP, DigitalOcean, Hetzner or a Hostinger server). Use a sandbox account while testing. Access shows what each one lets Cloudhop reach.
2. Create a project from a repo. Save the report token shown once as repo secret `CLOUDHOP_REPORT_TOKEN`. Put app settings in `CLOUDHOP_ENV`.
3. In the project's Setup tab, connect a saved cloud account and run the downloaded file in that cloud.
4. Open the install PR, review it, merge it.
5. Use Overview to check the connection, deploy, then switch. Metrics shows uptime, response time, outages, spend and server load.
6. Remove each cloud when finished, or it keeps billing. Deleting a project (bottom of Setup or Hosting) removes it from Cloudhop only; servers keep running until destroyed.

Lost the report token? Regenerate it on the Setup tab; the old one stops working at once.

## How it works

Actual work runs in the repo's own CI (GitHub Actions, GitLab CI, Bitbucket Pipelines or Azure Pipelines) through `.cloudhop/run.sh`. Each cloud gets one VM running Docker Compose with Postgres and Redis, behind Caddy, which serves HTTPS at `<ip-with-dashes>.sslip.io`. Images are built on the VM from the deployed commit, so both clouds run the same code. A switch stops the app, copies the database with `pg_dump` and `pg_restore`, starts it on the target and checks health. If that fails, the app restarts on the source.

The backend checks each live app every 5 minutes for uptime and response time, and once a day starts a report run that collects spend, credits and server load.

## Current limits

- Deploy, switch and destroy have not been proven on real clouds yet.
- HTTPS uses certificates for `sslip.io` names. That domain is not on the Public Suffix List, so certificate limits are shared with every sslip.io user and issuance can fail. Custom domains for the proxy are not built yet.
- GCP's Compute Admin role reaches every VM in the project. Use a project that holds only Cloudhop apps.
- Postgres and Redis only, and Redis contents are not moved.
- A switch changes the public address. DNS is not updated for you.
- GCP spend is not reported yet.
- GitHub sign-in has no rate limit of its own. Add one on `/api/auth/*` in the reverse proxy when hosting.
- One server only: SQLite and the in-process 5-minute job do not spread across machines. Move to Postgres and a separate scheduler to scale out.
- Prices are unverified estimates.
- A paused platform site is resumed on the platform; the dashboard has no Resume button yet.
- Platform moves need the platform's own GitHub connection to the repo owner's account (see [#13](https://github.com/Inward17/CloudHop/issues/13)).
