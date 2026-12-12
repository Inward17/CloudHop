// Static guide pages for the GitHub Pages site, one HTML file each at <out>/<slug>/index.html, built by demo/build.js.
// Every claim here must match docs/ in this repo: say only what Cloudhop does today, and what is not tested yet.
export const SITE = 'https://inward17.github.io/CloudHop/';
const DOCS = 'https://github.com/Inward17/CloudHop/blob/main/docs/';

const untested = `<p class="note">Cloudhop is early and in testing. Deploys and switches are covered by automated tests against stand-ins and LocalStack, but have not yet run on real cloud accounts. Use sandbox accounts. <a href="${DOCS}testing.md">What is tested</a>.</p>`;
const platformsUntested = `<p class="note">Cloudhop is early and in testing. One platform move, to Render, has run end to end on a real account. Moves to and from the other platforms are tested against fakes of their APIs but have not yet run on a real account. <a href="${DOCS}providers.md">Provider status</a>.</p>`;
const sslip = '<li>HTTPS uses certificates for <code>sslip.io</code> names. Custom domains for the server are not built yet.</li>';

export const PAGES = [
  {
    slug: 'how-it-works',
    nav: 'How it works',
    title: 'How Cloudhop works: deploy from your repo to your own cloud',
    description: 'Connect a code host and a cloud, merge one pull request, then approve the deploy. It runs in your own CI with short-lived cloud access, and Cloudhop watches the app.',
    heading: 'How Cloudhop works',
    lead: 'Cloudhop deploys an app from your repo to your own cloud account, watches it, and moves it to another cloud or hosting platform when you ask. Every change waits for your approval.',
    body: `
<h2>Four steps</h2>
<ol>
<li><strong>Connect a code host and a cloud account.</strong> GitHub, GitLab, Bitbucket or Azure DevOps, and AWS, GCP, DigitalOcean, Hetzner or a Hostinger VPS you already have.</li>
<li><strong>Merge the pull request.</strong> Cloudhop reads your repo and opens a pull request with the pipeline (<code>.cloudhop/run.sh</code>), a Compose file and the server setup.</li>
<li><strong>Approve the deploy.</strong> It runs in your own CI, on one server running Docker Compose behind HTTPS.</li>
<li><strong>Cloudhop watches it.</strong> It checks the app every 5 minutes and shows uptime, response time, spend and server load. A switch to another cloud keeps the old server as a standby you can roll back to.</li>
</ol>
<h2>What runs where</h2>
<div class="table"><table>
<tr><th>Where</th><th>What</th></tr>
<tr><td>Cloudhop</td><td>The dashboard, plans, approvals, health checks and the activity log. It stores no cloud keys.</td></tr>
<tr><td>Your CI</td><td>Every deploy, switch, rollback and destroy, through the same <code>run.sh</code>. AWS and GCP access comes from the CI's OIDC token, short-lived and trusted for that one repo.</td></tr>
<tr><td>Your cloud</td><td>One server running your app with Docker Compose, with Caddy serving HTTPS. Images are built on the server from the deployed commit, so no container registry is needed.</td></tr>
</table></div>
<h2>What it can deploy</h2>
<p>Apps in Node or Python, or anything with a Dockerfile, using Postgres and Redis at most. Azure, managed databases and other datastores are not supported yet.</p>
<h2>Sites on hosting platforms</h2>
<p>A project can also live on a hosting platform instead of a server. Cloudhop finds the site built from your repo on Vercel, Netlify, Cloudflare Pages, Render and others, and moves it to another platform with its settings. See <a href="../providers/">supported providers</a>.</p>
<h2>Plain words, with rules first</h2>
<p>You can type a command such as "switch to gcp". Plain commands become a proposal through built-in rules with no model call. An AI model only helps with questions, longer requests and reading failed runs, and it can only suggest an action you then approve. See the <a href="../approval-model/">approval model</a>.</p>
${untested}`,
  },
  {
    slug: 'approval-model',
    nav: 'Approval model',
    title: 'Cloudhop approval model: nothing runs until you approve it',
    description: 'Every Cloudhop action needs a click, runs from a fixed list in your own CI, and is recorded with who approved it. The AI agent and MCP assistants can only propose.',
    heading: 'Nothing runs until you approve it',
    lead: 'Cloudhop proposes. You approve. Your CI runs a fixed set of steps. Here is what that means in practice.',
    body: `
<h2>The rules</h2>
<ul>
<li><strong>Fixed actions.</strong> The only actions are verify, plan, deploy, switch, rollback, destroy and report. The backend rejects anything else, and so does <code>run.sh</code> in your repo, so a hand-started or altered pipeline run cannot do more.</li>
<li><strong>Approval first.</strong> Every action needs a click. Destroy also needs the repo name typed. The backend checks this again, not just the page.</li>
<li><strong>Only connected clouds.</strong> Actions run only on clouds connected to that project.</li>
<li><strong>One at a time.</strong> A new action is refused while another is still running for the same project.</li>
<li><strong>Audit trail.</strong> Each approved action is recorded with who approved it.</li>
<li><strong>Fixed steps.</strong> <code>run.sh</code> runs the same steps every time. It takes no commands from chat, from your repo's code or from your app's settings.</li>
</ul>
<h2>A second approval in GitHub</h2>
<p>On GitHub, deploys run in the repo's <code>cloudhop</code> environment. Add required reviewers to it, and every cloud action also needs approval in GitHub.</p>
<h2>What the AI agent can do</h2>
<p>The agent understands plain language, reads the repo, pipeline runs and activity, and explains failures. Its only other tool picks an action and a cloud from the fixed lists. Cloudhop's own code then builds the proposal, so the text in the approval dialog never comes from the model. A prompt hidden in a repo file or a log can at most suggest a listed action, which you still have to approve. The agent never sees cloud or platform credentials or stored project secrets.</p>
<h2>AI assistants over MCP</h2>
<p>Claude, Cursor and other MCP clients can list projects, read activity, propose an action or plan a move. No tool approves, deploys, switches or destroys: a proposal comes back as a dashboard link that opens the approval dialog.</p>
<h2>Where the keys are</h2>
<ul>
<li>AWS and GCP: no stored keys. Each CI run gets short-lived OIDC credentials trusted for one repo.</li>
<li>DigitalOcean and Hetzner: an API token and an SSH key in your CI secrets. Cloudhop never sees them.</li>
<li>Hostinger: no token. Cloudhop signs in to your existing server over SSH.</li>
<li>Code host and platform tokens: encrypted with AES-GCM, bound to their database row, never sent back to the browser.</li>
</ul>
<p>The cloud roles can still manage servers, firewalls and buckets across the whole account, so use a sandbox account or project for Cloudhop for now. Full details are in the <a href="${DOCS}security.md">security model</a>.</p>
${untested}`,
  },
  {
    slug: 'providers',
    nav: 'Providers',
    title: 'Cloudhop supported providers: code hosts, clouds and hosting platforms',
    description: 'Cloudhop deploys from GitHub, GitLab, Bitbucket and Azure DevOps to AWS, GCP, DigitalOcean, Hetzner and Hostinger, and moves sites between 12 hosting platforms.',
    heading: 'Supported providers',
    lead: 'Where Cloudhop deploys from, where it deploys to, and what has been tested on a real account.',
    body: `
<h2 id="code-hosts">Code hosts</h2>
<div class="table"><table>
<tr><th>Host</th><th>Deploys run in</th></tr>
<tr><td>GitHub</td><td>GitHub Actions</td></tr>
<tr><td>GitLab (gitlab.com)</td><td>GitLab CI</td></tr>
<tr><td>Bitbucket Cloud</td><td>Bitbucket Pipelines</td></tr>
<tr><td>Azure DevOps</td><td>Azure Pipelines</td></tr>
</table></div>
<p>Only GitHub has been used with a real account so far. GitLab, Bitbucket and Azure DevOps reach their real APIs, but no pipeline has run on them yet.</p>
<h2 id="clouds">Clouds</h2>
<div class="table"><table>
<tr><th>Cloud</th><th>How CI gets access</th></tr>
<tr><td>AWS, GCP</td><td>Keyless: the CI's OIDC token is exchanged for short-lived access.</td></tr>
<tr><td>DigitalOcean, Hetzner</td><td>An API token and SSH key in your CI secrets. <code>run.sh</code> creates the server, firewall and key. See <a href="../deploy-to-hetzner/">Hetzner</a> and <a href="../docker-compose-to-digitalocean/">DigitalOcean</a>.</td></tr>
<tr><td>Hostinger</td><td>A VPS you already have, reached over SSH. No Hostinger token, and Cloudhop never buys, cancels or deletes a server.</td></tr>
</table></div>
<p>Deploys can switch between any of these clouds, with Postgres copied. See <a href="../aws-to-hetzner/">AWS to Hetzner</a>.</p>
<h2 id="platforms">Hosting platforms</h2>
<p>Sites move between Vercel, Netlify, Cloudflare Pages, Render, Koyeb, Railway, Heroku, Fly.io, Northflank, DigitalOcean App Platform, GitHub Pages and Coolify. Cloudhop shows a plan first, copies build settings and plain variables, asks for secrets the platform hides, deploys, and checks the new address. The old site stays live. See <a href="../vercel-to-netlify/">Vercel to Netlify</a>.</p>
<p>Some platforms have limits: Railway sites cannot be found yet, Heroku and Fly.io work with GitHub repos only, and Fly.io deploys through a pull request you merge.</p>
<h2 id="backends">Backend platforms</h2>
<p>Convex, Supabase and Firebase accounts can be connected and are detected in your code. They are not move targets: a site moves between hosts and keeps calling the same backend.</p>
<h2>Tested on real accounts</h2>
<ul>
<li>A full move to Render, on 2026-11-22.</li>
<li>Cloudflare Pages token checks and planning.</li>
<li>Everything else is tested against fakes of each provider's API, and AWS also against LocalStack.</li>
</ul>
<p>Full details per provider are in <a href="${DOCS}providers.md">docs/providers.md</a>.</p>`,
  },
  {
    slug: 'deploy-to-hetzner',
    nav: 'Deploy to Hetzner',
    title: 'Deploy to Hetzner Cloud from your repo, with approval | Cloudhop',
    description: 'Deploy a Node, Python or Dockerfile app from GitHub, GitLab, Bitbucket or Azure DevOps to a Hetzner Cloud server, with HTTPS and Postgres. Every step waits for your approval.',
    heading: 'Deploy to Hetzner Cloud',
    lead: 'Cloudhop sets up a Hetzner Cloud server for your app from your own CI, and nothing runs until you approve it.',
    body: `
<h2>What you do</h2>
<ol>
<li>Connect your repo and add Hetzner as a cloud. Cloudhop gives you a short text file of steps.</li>
<li>Make an SSH key and a Hetzner API token for one project, and add them as CI secrets <code>CLOUDHOP_SSH_KEY</code> and <code>HCLOUD_TOKEN</code>. Cloudhop never sees them.</li>
<li>Merge the pull request Cloudhop opens, then approve the deploy.</li>
</ol>
<h2>What Cloudhop does</h2>
<ul>
<li>Creates the server, a firewall (ports 22, 80, 443 and 8081 to 8090) and the SSH key through Hetzner's API, and finds them again by label, so there is no OpenTofu state to keep.</li>
<li>Uses the cheapest current x86 server type in the location unless you set one, running Ubuntu 24.04.</li>
<li>Installs Docker and a pinned Compose release over SSH, builds your images on the server and starts the app behind HTTPS.</li>
<li>Checks the app every 5 minutes and can switch it to another cloud later.</li>
</ul>
<h2>Good to know</h2>
<ul>
<li>A Hetzner token cannot be limited to one server, so use a project that holds only Cloudhop apps.</li>
<li>SSH stays open to the internet with key sign-in only, because CI runners have no fixed address.</li>
<li>Hetzner has no API to check a token's permissions, so there is no permission check at verify time.</li>
${sslip}
<li>Postgres and Redis are supported. Other datastores are not yet.</li>
</ul>
${untested}`,
  },
  {
    slug: 'aws-to-hetzner',
    nav: 'AWS to Hetzner',
    title: 'Move from AWS to Hetzner with the database included | Cloudhop',
    description: 'Switch an app from an AWS server to Hetzner Cloud in one approval. Postgres is copied, the AWS server stays as a standby, and you can roll back.',
    heading: 'Move from AWS to Hetzner, database included',
    lead: 'Cloudhop switches an app it deployed on AWS to a Hetzner Cloud server in one approval, and keeps the AWS server as a standby until you remove it.',
    body: `
<h2>How the switch works</h2>
<ol>
<li>Connect Hetzner to the project as a second cloud. AWS keeps using keyless OIDC access; Hetzner uses a token and SSH key in your CI secrets.</li>
<li>Ask for the switch ("switch to hetzner") and read the plan: what moves, the downtime and the estimated cost while both servers run.</li>
<li>Approve it. Your CI creates the Hetzner server, deploys the app, and copies Postgres through the runner. Writes stop for the whole copy.</li>
<li>The AWS server stays as a standby. Roll back to it with one approval, or destroy it when you are sure.</li>
</ol>
<h2>Good to know</h2>
<ul>
<li>Downtime lasts while Postgres copies. Cloudhop times it and reports it.</li>
<li>Redis contents are not moved.</li>
<li>The public address changes. Cloudhop does not update DNS for you.</li>
<li>Prices in the plan are estimates and have not been checked against real bills.</li>
${sslip}
<li>The same switch works between any of AWS, GCP, DigitalOcean, Hetzner and a Hostinger VPS.</li>
</ul>
${untested}`,
  },
  {
    slug: 'vercel-to-netlify',
    nav: 'Vercel to Netlify',
    title: 'Move a site from Vercel to Netlify, settings included | Cloudhop',
    description: 'Cloudhop finds your Vercel site, plans the move, copies build settings and variables to Netlify, asks for secrets Vercel hides, deploys, and checks the new address.',
    heading: 'Move a site from Vercel to Netlify',
    lead: 'Cloudhop copies your Vercel site to Netlify with its build settings and variables, and keeps the Vercel site live until you decide.',
    body: `
<h2>How the move works</h2>
<ol>
<li>Save a Vercel and a Netlify token in Cloudhop. It finds the Vercel site built from your repo and records its build settings, setting names and domains.</li>
<li>Pick Netlify. The plan shows what is copied, which secrets Cloudhop cannot read, which steps need you, and any warnings.</li>
<li>Approve it. Cloudhop creates the Netlify site linked to your repo, copies the settings, deploys, and checks that the new address answers and its page title matches the old site.</li>
</ol>
<h2>Secrets</h2>
<p>Vercel never returns secret values. Either you give them to Cloudhop once, stored encrypted for this move and deleted when it finishes, or you add them on Netlify yourself and Cloudhop checks they are there before deploying. On Netlify, values are added as plain environment variables for all deploy contexts, in the first team your token reaches.</p>
<h2>Good to know</h2>
<ul>
<li>Netlify must be connected to the GitHub account that owns the repo. If it cannot see the repo, the move waits and shows the exact steps.</li>
<li>The Vercel site stays live. Cloudhop can pause it, and never deletes it: you get a link to delete it yourself.</li>
<li>Custom domains are not moved yet.</li>
<li>The move also works the other way, and between 10 other platforms. See <a href="../providers/#platforms">supported platforms</a>.</li>
</ul>
${platformsUntested}`,
  },
  {
    slug: 'docker-compose-to-digitalocean',
    nav: 'Compose to DigitalOcean',
    title: 'Deploy a Docker Compose app to a DigitalOcean Droplet | Cloudhop',
    description: 'Cloudhop reads your repo, writes a Compose setup with HTTPS, and deploys it to a DigitalOcean Droplet from your own CI. Postgres and Redis included, every step approved by you.',
    heading: 'Deploy a Compose app to DigitalOcean',
    lead: 'Cloudhop runs your app on a DigitalOcean Droplet with Docker Compose, set up from your own CI.',
    body: `
<h2>How Cloudhop uses your Compose file</h2>
<p>Cloudhop does not run your existing <code>docker-compose.yml</code> as it is. It reads it, along with <code>package.json</code>, <code>requirements.txt</code> or your Dockerfile, to find your services and the databases they use. Then it writes its own <code>.cloudhop/compose.yml</code> with your services, Postgres or Redis when you use them, and Caddy for HTTPS, and opens a pull request with it.</p>
<p>Apps must be in Node or Python, or bring a Dockerfile. Postgres and Redis are supported; other images found in a Compose file, such as MySQL or MongoDB, are reported but not deployed yet.</p>
<h2>What you do</h2>
<ol>
<li>Connect your repo and add DigitalOcean as a cloud. Cloudhop gives you a short text file of steps.</li>
<li>Make an SSH key and a DigitalOcean token with custom scopes and an expiry, and add them as CI secrets <code>CLOUDHOP_SSH_KEY</code> and <code>DIGITALOCEAN_TOKEN</code>. Cloudhop never sees them.</li>
<li>Merge the pull request, then approve the deploy.</li>
</ol>
<h2>What Cloudhop does</h2>
<ul>
<li>Creates an <code>s-1vcpu-1gb</code> Droplet on Ubuntu 24.04, a firewall and the SSH key, and finds them again by tag.</li>
<li>Installs Docker and a pinned Compose release over SSH and builds your images on the Droplet, so no container registry is needed.</li>
<li>Checks the app every 5 minutes and can switch it to another cloud later, with Postgres copied.</li>
</ul>
<h2>Good to know</h2>
<ul>
<li>A DigitalOcean token cannot be limited to one Droplet, so use an account that holds only Cloudhop apps.</li>
${sslip}
<li>For a static site, DigitalOcean App Platform is also a move target, on its free static tier.</li>
</ul>
${untested}`,
  },
  {
    slug: 'compare',
    nav: 'Compare',
    title: 'Cloudhop vs Coolify, Dokku and Kamal',
    description: 'How Cloudhop differs from Coolify, Dokku and Kamal: where each one runs, how you deploy, and when another tool is the better pick.',
    heading: 'Cloudhop, Coolify, Dokku and Kamal',
    lead: 'All four put your app on servers you control. They differ in where the tool runs, how you deploy, and what they focus on.',
    body: `
<div class="table"><table>
<tr><th></th><th>What it is</th><th>How you deploy</th><th>License</th></tr>
<tr><td><strong>Cloudhop</strong></td><td>A dashboard that opens a pull request with a pipeline for your own CI, then deploys to your cloud account and moves apps between clouds and hosting platforms.</td><td>Approve in the dashboard. The deploy runs in your CI.</td><td>MIT</td></tr>
<tr><td><a href="https://coolify.io/docs/get-started/introduction">Coolify</a></td><td>An open-source, self-hostable platform with a dashboard and API. It connects to your servers over SSH and runs apps, databases and services in Docker. Self-hosted or Coolify Cloud.</td><td>From its dashboard or API.</td><td>Apache-2.0</td></tr>
<tr><td><a href="https://dokku.com/docs/getting-started/installation/">Dokku</a></td><td>An open-source, Docker-powered platform on a single server.</td><td><code>git push</code> to the server.</td><td>MIT</td></tr>
<tr><td><a href="https://kamal-deploy.org/docs/installation/">Kamal</a></td><td>A command-line tool. It reads <code>config/deploy.yml</code>, connects to your servers over SSH, installs Docker if missing, pushes your image to a registry and routes traffic through kamal-proxy.</td><td><code>kamal setup</code>, then <code>kamal deploy</code>.</td><td>MIT</td></tr>
</table></div>
<h2>What Cloudhop adds</h2>
<ul>
<li><strong>It creates the server.</strong> On AWS, GCP, DigitalOcean and Hetzner, your CI creates the server and firewall. You do not bring a server first, except on Hostinger.</li>
<li><strong>Deploys run in your CI.</strong> Cloudhop stores no AWS or GCP keys; each run gets short-lived access through OIDC.</li>
<li><strong>Moves between providers.</strong> Switch between clouds with Postgres copied and the old server kept as a standby, or move a site between 12 hosting platforms with its settings.</li>
<li><strong>Every action needs approval</strong>, from a fixed list, recorded with who approved it.</li>
</ul>
<h2>When another tool fits better</h2>
<ul>
<li><strong>Coolify</strong> if you want to run many apps, databases and one-click services on servers you already have, from one dashboard. Coolify is also one of Cloudhop's move targets, so the two can work together.</li>
<li><strong>Dokku</strong> if you want a Heroku-style <code>git push</code> on a single server.</li>
<li><strong>Kamal</strong> if you prefer a command-line tool and a config file in your repo, and already use a container registry.</li>
<li>Any of them if you need something proven in production today: Cloudhop's deploys have not yet run on real cloud accounts.</li>
</ul>
<p>Descriptions of Coolify, Dokku and Kamal come from their own documentation and repositories, checked on 2026-12-12. Something out of date? <a href="https://github.com/Inward17/CloudHop/issues">Open an issue</a>.</p>`,
  },
];

for (const page of PAGES) {
  for (const key of ['title', 'description']) {
    if (page[key].includes('"') || page[key].includes('<')) throw new Error(`${page.slug}: ${key} must not contain " or <`);
  }
}

export function renderPage(page) {
  const url = `${SITE}${page.slug}/`;
  const link = (other) => `<a href="../${other.slug}/"${other === page ? ' aria-current="page"' : ''}>${other.nav}</a>`;
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>${page.title}</title>
<meta name="description" content="${page.description}">
<link rel="canonical" href="${url}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="Cloudhop">
<meta property="og:url" content="${url}">
<meta property="og:title" content="${page.title}">
<meta property="og:description" content="${page.description}">
<meta property="og:image" content="${SITE}og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:card" content="summary_large_image">
<link rel="icon" href="../demo/logo.svg" type="image/svg+xml">
<link rel="preload" href="../demo/space-grotesk.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="../pages.css">
</head>
<body>
<header class="top"><div class="wrap">
<a class="word" href="../"><img src="../demo/logo.svg" width="28" height="28" alt="">Cloudhop</a>
<nav aria-label="Main">${PAGES.slice(0, 3).map(link).join('')}${link(PAGES.at(-1))}<a href="../demo/">Demo</a><a href="https://github.com/Inward17/CloudHop">GitHub</a></nav>
</div></header>
<main><div class="wrap">
<h1>${page.heading}</h1>
<p class="lead">${page.lead}</p>
${page.body.trim()}
<div class="cta"><a class="btn" href="../demo/">Try the demo</a><a class="btn ghost" href="https://github.com/Inward17/CloudHop">View on GitHub</a></div>
</div></main>
<footer><div class="wrap">
<h2>Guides</h2>
<ul>${PAGES.map((other) => `<li>${link(other)}</li>`).join('')}</ul>
<h2>Project</h2>
<ul><li><a href="../">Home</a></li><li><a href="../demo/">Demo</a></li><li><a href="https://github.com/Inward17/CloudHop">GitHub</a></li><li><a href="https://github.com/Inward17/CloudHop/blob/main/SECURITY.md">Security</a></li><li><a href="https://github.com/Inward17/CloudHop/blob/main/LICENSE">MIT license</a></li></ul>
<p>Testing phase: use sandbox accounts.</p>
</div></footer>
</body>
</html>
`;
}
