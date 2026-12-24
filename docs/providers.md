# Providers

Code hosts, clouds and hosting platforms, and how each one is connected.

## Code hosts

| Host | Connect with | Deploys run in | Clouds trust |
|---|---|---|---|
| GitHub | GitHub App (short-lived tokens) or a fine-grained token | GitHub Actions | The repo's protected `cloudhop` environment |
| GitLab (gitlab.com) | Access token with the `api` scope | GitLab CI | The project's default branch |
| Bitbucket Cloud | Atlassian account email and API token | Bitbucket Pipelines (turn them on in repo settings) | The repository |
| Azure DevOps | Organization and personal access token (Code read/write, Build read/execute) | Azure Pipelines | The project's `cloudhop` service connection |

Every host gets the same `.cloudhop/run.sh`. GitHub uses its own workflow; GitLab, Bitbucket and Azure DevOps run `.cloudhop/ci.sh`, which installs the tools and exchanges the CI's OIDC token for short-lived cloud access. Cloudhop never overwrites an existing `.gitlab-ci.yml` or `bitbucket-pipelines.yml`: the change request says what to add instead.

GitHub names a repo to AWS and GCP in one of two ways: `repo:owner/name`, or `repo:owner@ID/name@ID` for repos created, renamed or transferred after 15 July 2026. Cloudhop asks GitHub which one the repo uses when you connect the cloud. If you connected a newer repo before Cloudhop did this, or you rename or transfer a repo later, the cloud refuses its runs. Connect the cloud again, then:

- **AWS:** update the CloudFormation stack with the new setup file.
- **GCP:** the setup script does not run twice. Copy the `--attribute-condition` line from the new one into `gcloud iam workload-identity-pools providers update-oidc ci --project PROJECT --location global --workload-identity-pool POOL --attribute-condition "..."`, where `POOL` is the script's `POOL` value.

Images are built on the server from the deployed commit, so no container registry or registry token is needed on any host.

Azure DevOps needs one manual step per project: create a service connection named `cloudhop` that uses workload identity federation, and add its id as pipeline variable `CLOUDHOP_SERVICE_CONNECTION_ID`. The cloud setup file assumes the token issuer is `vstoken.dev.azure.com/<organization id>`; check it against the first pipeline run.

Only GitHub, through the GitHub App or a token, has been exercised against a real account so far. GitLab, Bitbucket and Azure DevOps reach their real APIs and reject bad credentials correctly, but no pipeline has run on them yet.

## DigitalOcean, Hetzner and Hostinger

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

## Backend platforms (Convex, Supabase, Firebase)

Backends an app calls for functions, data and auth. They are not move targets: a site moves between hosts and keeps calling the same backend.

- **Accounts**: a Convex team access token (Team settings, Access tokens; project tokens and deploy keys are refused) a Supabase personal access token, or the JSON key of a Google service account with only the Firebase Viewer role. Cloudhop checks the credential and lists the projects it reaches on the Access view. For Firebase it signs a one-hour token request with read-only Firebase scope and sends it only to Google's token endpoint (the key's own `token_uri` is ignored). The Firebase web app config (`apiKey`, `authDomain`, `projectId`) is public and moves as plain variables; a service account key never goes into a site build.
- **Analysis** finds the client libraries (`convex`, `@supabase/supabase-js`, `@supabase/ssr`, `firebase`, `appwrite`, `node-appwrite`, `@nhost/nhost-js`, `pocketbase`, and the Python `convex`, `supabase`, `appwrite`, `pocketbase`) with file and line, and marks them portable with what to carry over: `CONVEX_DEPLOY_KEY` as a secret on the new host when the build runs `convex deploy`, Supabase's URL and anon key (never the service_role key), and the new domain in Firebase, Appwrite or Nhost settings. `firebase-admin` still needs redesign.
- Not added as accounts: Appwrite and Nhost (detection only for now: their project keys are per project, so one token cannot list a team's backends), PocketBase (self-hosted; deploy it as a server on a cloud or Coolify). Railway, Render and Fly.io were already hosting platforms.

Tested against fakes of the Convex, Supabase and Firebase management APIs and Google's token endpoint in `backend/tests/test_backend_platforms.py`; not yet run on a real account.
