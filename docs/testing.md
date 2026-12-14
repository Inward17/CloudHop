# Testing and limits

What is verified and how, supported devices, and current limits.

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
| Hosting platforms | `backend/tests/test_hosting.py` runs find, plan, move, secrets, waiting for GitHub access, failed builds, network failures and pause against recording fakes of Vercel, Cloudflare and Render; `backend/tests/test_more_platforms.py` covers Netlify, Koyeb, Railway, Heroku and Fly.io the same way, and `backend/tests/test_new_hosts.py` Northflank, DigitalOcean App Platform, GitHub Pages and Coolify. `backend/tests/test_backend_platforms.py` checks Convex, Supabase and Firebase credentials and the detection of hosted backends. A real move to Render has been run end to end |
| DigitalOcean, Hetzner and Hostinger | `backend/tests/test_ssh_clouds.py` runs `run.sh` against stand-in `ssh` and cloud APIs: server, firewall and key creation, cheapest Hetzner type, deploy over SSH, a database switch from AWS to a Hostinger server, destroy, missing secrets, and that the API token never appears in arguments |
| Real clouds and real code hosts | **Not yet.** No deploy has run in a real AWS, GCP, DigitalOcean, Hetzner or Hostinger account, and no pipeline has run on GitLab, Bitbucket or Azure DevOps |

Plug and play today means: any of four code hosts (GitHub, GitLab, Bitbucket, Azure DevOps), deployed to AWS, GCP, DigitalOcean, Hetzner or a Hostinger VPS you already have, switchable between any of them. Apps must be Node or Python, or bring a Dockerfile, and use Postgres and Redis at most. Azure, managed databases and other datastores are not supported yet.

## Load

One Cloudhop process serves about 60 dashboard loads a second before it slows down, fewer while pipeline reports arrive: each accepted report costs about 65 ms of server time. The k6 scripts, how to run them and the latest results are in [backend/scripts/loadtest](../backend/scripts/loadtest/README.md).

## Supported devices

Phones from 320 px wide, tablets, laptops and large screens. Light and dark themes: the first visit follows the device's setting, and the button in the top bar switches between light and dark and remembers the choice on that browser. Touch screens get 44 px tap targets, 16 px inputs (so iOS Safari does not zoom), tap-to-read chart values and safe-area spacing on notched phones. Charts all have a table view. Text uses Space Grotesk, the same typeface as the website, served from the dashboard itself (no font service), with the system font as fallback.

Browsers: current Chrome, Edge and Firefox, and Safari 15.4 or later. Every page was checked with Playwright in WebKit (Safari's engine), Firefox and Chromium at phone, tablet and desktop sizes, in light and dark mode, for script errors, sideways overflow, clipped or overlapping text, and working menus, dialogs, search and chart values.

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
