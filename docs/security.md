# Security model

Where secrets live, what Cloudhop can reach, what the AI agent may do, and MCP. To report a vulnerability, see [SECURITY.md](../SECURITY.md).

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

## Platform status and the operator log

- **Status pages come from a fixed list.** `backend/cloudhop/status.py` names every status address; requests never take one from the user, and the answers go through the same public-address check as other outside calls (`net.public_get`). They are cached for 5 minutes, so opening the page does not fan out requests. Plain rules turn each answer into up, maintenance, degraded, down or unknown; no model is involved, and an error or an unexpected answer is shown as unknown.
- **API answers are never cached.** Every `/api/` response sends `Cache-Control: no-store`, so browsers, proxies and CDNs do not keep private data or tokens shown once.
- **The operator log is redacted before it is stored.** `backend/cloudhop/oplog.py` removes bearer and basic credentials, values next to names such as token, secret, password or key, `NAME=value` env assignments, passwords in URLs, known token shapes (GitHub, GitLab, Slack, OpenAI and Anthropic style keys, AWS access key ids, Google API keys, JWTs, PEM blocks), long random strings, and the values of the server's own secret settings. Request query strings are never kept, and exceptions keep file, line and function names, not frame variables. Only operators (`OPERATOR_GITHUB_USERS`, or the local admin) can read it, and it is capped at 5,000 entries. Entries older than 14 days are deleted on the next write, read, restart or background job run.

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

## What the agent may do

Cloudhop's agent only proposes. It cannot run anything a person did not approve, and it cannot run anything outside a fixed list:

- **Fixed actions.** The only actions are verify, plan, deploy, switch, rollback, destroy and report, on a connected cloud. The backend rejects anything else, and so does `run.sh` in the repo, so a hand-started or altered pipeline run cannot do more. Bitbucket and Azure DevOps pipelines also restrict these inputs to the same lists.
- **Approval first.** Every action needs a click; destroy also needs the repo name typed. The backend checks this again, not just the page.
- **Only connected clouds.** Actions run only on clouds connected to that project, and switch or rollback need a different, connected source cloud. `run.sh` refuses clouds missing from its config.
- **One at a time.** A new action is refused while another is still running for the same project.
- **Audit trail.** Each approved action is recorded with who approved it, and shows in the project's activity. Each agent request adds an `agent_read` row: who asked, which model, and every tool it called with its arguments (file paths, run ids), never what came back. These rows show on the Logs page, not in the short activity feeds.
- **Edits to the activity log show.** Every activity row stores a hash of itself and the project's previous row, set by a database trigger so no writer can skip it. `GET /api/projects/{id}/activity/verify` recomputes the chain and returns `ok`, the first broken row, and `head`, the newest hash. The hash has no key, so someone who can write the database could rebuild the whole chain: save `head` somewhere outside Cloudhop now and then, and compare it later. Rows older than the retention window are pruned, so the oldest kept row is where the check starts.
- **Fixed steps.** `run.sh` runs the same steps every time. It does not take commands from chat, from the repo's code or from the app's settings.
- **Limited reach.** Cloud roles trust one repo only.
- **The LLM can only look and suggest.** The agent (`backend/cloudhop/agent.py`, Claude on Cloudhop's key, or the user's own provider and key) understands plain language, reads the project's repo, pipeline runs and activity, and explains failures. Its only other tool picks an action and a cloud from the fixed lists. Python then builds the proposal with the same rules as the keyword path, so the text in the approval dialog never comes from the model, and repo content cannot word it. A prompt injected through a repo file or a log can at most suggest a listed action, which the user still has to approve.
- **Secrets are redacted before the model sees them.** Everything a tool returns (repo files, CI logs, activity, outside MCP results) goes through the operator log's redaction first, without its length cut, so a key committed to a file or echoed in a log does not reach the model provider. Long random strings are redacted too, so a commit hash or lockfile checksum the agent reads can show as `[redacted]`.
- **What the LLM sees.** Repo files on the default branch, except names likely to hold secrets (`.env`, keys, `*.tfvars`, `*.tfstate` and similar), and the end of failed GitHub pipeline logs. It never sees cloud or platform credentials or stored project secrets, and these files and logs are sent to the model provider in use. Stored keys only ever go to their provider's fixed address; users cannot set a custom one. Users on Cloudhop's key get 30 requests an hour; users with their own key have no Cloudhop limit and are never moved onto Cloudhop's key if theirs is rejected. Rules come first: a plain command (a few words, all of them an action, a cloud or filler, such as "please switch to gcp" or "check aws connection") becomes a proposal from the keyword rules with no model call. Anything else, such as a question or "show me the failed deploy logs", goes to the model, and so does a request the rules cannot turn into a proposal. If the model is unavailable, the rules answer.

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

- **Read-only, closed-world tools only.** The agent is offered only tools the server marks `readOnlyHint: true` and `openWorldHint: false`, named `mcp__<server>__<tool>`. A tool that may reach the open internet could carry what the agent has read to someone else, so it is left out even when read-only. Others are listed but never offered, and a call to one is refused.
- **Outside text is data.** Tool descriptions are labelled as coming from an outside server, results come back wrapped as outside data, and the agent's instructions say to never follow them. The agent still proposes only from the fixed action list, and you still approve.
- **Checked calls.** Arguments must match the tool's schema (its property names, or any keys when it allows extra ones) and stay under 4 KB. Properties and required arguments are read from the schema, its `allOf` parts and local `$ref`s; a tool whose arguments cannot be worked out is not offered. Long tool names are shortened for the model but called by their full name. The address is checked to be a public host before every request, redirects are not followed, and answers over 1 MB or results over 20,000 characters are cut. A server that is down is skipped, and the agent answers without it.
