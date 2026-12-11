# Cloudhop

[![CI](https://github.com/Inward17/CloudHop/actions/workflows/ci.yml/badge.svg)](https://github.com/Inward17/CloudHop/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Deploy an app from your repo to your own cloud, watch it, and move it to another cloud or hosting platform when you want to. Every change waits for your approval.

**[Try the demo](https://inward17.github.io/CloudHop/demo/)**: the real dashboard on sample data, in your browser. Nothing touches real clouds.

## What it does

- **Deploy** from GitHub, GitLab, Bitbucket or Azure DevOps to AWS, GCP, DigitalOcean, Hetzner or your own Hostinger server.
- **Move** between those clouds with the database copied, or between 12 hosting platforms (Vercel, Netlify, Cloudflare Pages, Render, Fly.io and more), settings included.
- **Watch** uptime, response time, spend and server load, with a log of every action, and see when AWS, GCP, a hosting platform, a code host or an AI provider you use is having trouble.
- **Ask** in plain words ("switch to gcp"). Plain commands use built-in rules; an AI model only helps with questions, longer requests and failed runs.
- **Connect AI assistants** such as Claude or Cursor over MCP. They can read and propose, never approve.

## Quick start

```bash
docker compose up --build
```

Then open http://localhost:8787. It needs a `backend/.env` file first; [docs/setup.md](docs/setup.md) explains it, and how to run without Docker.

## How it works

1. Connect a code host and a cloud account. Cloudhop never stores cloud keys: your CI gets short-lived access through OIDC.
2. Cloudhop opens a pull request with the pipeline, a Compose file and the server setup. You merge it.
3. You approve a deploy or a move. It runs in your own CI (`.cloudhop/run.sh`), on one VM running Docker Compose behind HTTPS.
4. Cloudhop checks the app every 5 minutes, and a switch keeps the old server as a standby you can roll back to.

## Documentation

| | |
|---|---|
| [Setup](docs/setup.md) | Run locally or in Docker, GitHub sign-in and the GitHub App, hosting, your first project |
| [Providers](docs/providers.md) | Code hosts, clouds and hosting platforms, and how each is connected |
| [Security model](docs/security.md) | Where secrets live, what Cloudhop can reach, what the AI agent may do, MCP |
| [Testing and limits](docs/testing.md) | What is verified and how, supported devices, current limits |

## Status

Early and in testing. Everything is covered by automated tests against fakes and LocalStack, and a real move to Render has run end to end, but deploys and switches have **not** yet run on real cloud accounts. Use sandbox accounts.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). To report a security issue, see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE)
