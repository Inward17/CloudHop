const root = document.getElementById('app');
const toast = document.getElementById('toast');
const BASE_TITLE = document.title;
const CLOUDS = ['aws', 'gcp', 'digitalocean', 'hetzner', 'hostinger'];
// Clouds reached over SSH with secrets kept in the user's CI (no keyless CI sign-in).
const SSH_CLOUDS = ['digitalocean', 'hetzner', 'hostinger'];
// The account detail a project's cloud setup is matched on.
const CLOUD_KEYS = { aws: 'accountId', gcp: 'projectId', digitalocean: 'region', hetzner: 'region', hostinger: 'host' };
const CLOUD_NAMES = { aws: 'AWS', gcp: 'GCP', digitalocean: 'DigitalOcean', hetzner: 'Hetzner', hostinger: 'Hostinger', vercel: 'Vercel', cloudflare_pages: 'Cloudflare Pages', render: 'Render', netlify: 'Netlify', koyeb: 'Koyeb', railway: 'Railway', heroku: 'Heroku', flyio: 'Fly.io', northflank: 'Northflank', do_apps: 'DigitalOcean App Platform', github_pages: 'GitHub Pages', coolify: 'Coolify' };
// Platforms a site can run on. move: Cloudhop can move a site there today. pause: the platform can pause a site.
// runs: what Cloudhop creates there (built files, or a running server). cost: the plan a move uses. pr: the move adds a
// workflow by pull request, which the user merges. git: the platform's own GitHub app must see the repo.
const SITE_PLATFORMS = {
  vercel: { name: 'Vercel', logo: 'vercel', account: 'vercel', move: true, pause: true, runs: 'static', cost: 'Free tier', git: true },
  cloudflare_pages: { name: 'Cloudflare Pages', logo: 'cloudflare', account: 'cloudflare', move: true, pause: false, runs: 'static', cost: 'Free tier', git: true },
  render: { name: 'Render', logo: 'render', account: 'render', move: true, pause: true, runs: 'static', cost: 'Free static site', git: true },
  netlify: { name: 'Netlify', logo: 'netlify', account: 'netlify', move: true, pause: true, runs: 'static', cost: 'Free tier', git: true },
  do_apps: { name: 'DigitalOcean App Platform', logo: 'digitalocean', account: 'do_apps', move: true, pause: true, runs: 'static', cost: 'Free static site', git: true },
  // Publishes from the repo with the project's own GitHub access, so it needs no account of its own.
  github_pages: { name: 'GitHub Pages', logo: 'github', account: null, move: true, pause: false, runs: 'static', cost: 'Free', pr: true },
  koyeb: { name: 'Koyeb', logo: 'koyeb', account: 'koyeb', move: true, pause: true, runs: 'server', cost: 'Free instance', git: true },
  northflank: { name: 'Northflank', logo: 'northflank', account: 'northflank', move: true, pause: true, runs: 'server', cost: 'Free sandbox', git: true },
  railway: { name: 'Railway', logo: 'railway', account: 'railway', move: true, pause: true, runs: 'server', cost: 'Usage billed', git: true },
  heroku: { name: 'Heroku', logo: 'heroku', account: 'heroku', move: true, pause: true, runs: 'server', cost: 'Paid dynos', nopush: true },
  flyio: { name: 'Fly.io', logo: 'flyio', account: 'flyio', move: true, pause: false, runs: 'server', cost: 'Usage billed', pr: true },
  coolify: { name: 'Coolify', logo: 'coolify', account: 'coolify', move: true, pause: true, runs: 'own', cost: 'Your server' },
};
// Accounts that can hold sites Cloudhop finds or moves.
const SITE_ACCOUNT_KINDS = ['cloudflare', 'vercel', 'render', 'netlify', 'koyeb', 'railway', 'heroku', 'flyio', 'northflank', 'do_apps', 'coolify'];
const MACHINES = { aws: 't3.small, Amazon Linux 2023', gcp: 'e2-small, Debian 12', digitalocean: 's-1vcpu-1gb, Ubuntu 24.04', hetzner: 'cheapest current x86 type, Ubuntu 24.04', hostinger: 'your own server' };
const LLMS = [
  ['anthropic', 'Claude', 'https://console.anthropic.com/settings/keys'], ['openai', 'OpenAI', 'https://platform.openai.com/api-keys'], ['gemini', 'Google Gemini', 'https://aistudio.google.com/apikey'],
  ['mistral', 'Mistral', 'https://console.mistral.ai/api-keys'], ['groq', 'Groq', 'https://console.groq.com/keys'], ['xai', 'xAI Grok', 'https://console.x.ai'],
  ['deepseek', 'DeepSeek', 'https://platform.deepseek.com/api_keys'], ['together', 'Together AI', 'https://api.together.ai/settings/api-keys'], ['openrouter', 'OpenRouter', 'https://openrouter.ai/keys'],
];
const KIND_NAMES = { github_app: 'GitHub App', github_token: 'GitHub token', gitlab_token: 'GitLab', bitbucket_token: 'Bitbucket', azure_token: 'Azure DevOps', aws: 'AWS', gcp: 'GCP', digitalocean: 'DigitalOcean', hetzner: 'Hetzner', hostinger: 'Hostinger', render: 'Render', vercel: 'Vercel', cloudflare: 'Cloudflare', netlify: 'Netlify', koyeb: 'Koyeb', railway: 'Railway', heroku: 'Heroku', flyio: 'Fly.io', northflank: 'Northflank', do_apps: 'DigitalOcean Apps', coolify: 'Coolify', convex: 'Convex', supabase: 'Supabase', firebase: 'Firebase', mcp: 'MCP server', ...Object.fromEntries(LLMS.map(([key, name]) => [key, name])) };
// Hosting platforms can be saved and checked now; deploying to them is not built yet.
const PLATFORM_KINDS = ['render', 'vercel', 'cloudflare', 'netlify', 'koyeb', 'railway', 'heroku', 'flyio', 'northflank', 'do_apps', 'coolify', 'convex', 'supabase', 'firebase'];
// Backends apps call (functions, database, auth). Their tokens are checked and their projects listed; sites do not move there.
const BACKEND_KINDS = ['convex', 'supabase', 'firebase'];
const CODE_KINDS = ['github_app', 'github_token', 'gitlab_token', 'bitbucket_token', 'azure_token'];
// Per code host: display name, repo format, its CI, and where pipeline secrets go.
const HOSTS = {
  github: { name: 'GitHub', example: 'owner/repo', ci: 'GitHub Actions', secrets: 'In GitHub, open the repo Settings, then Environments, then cloudhop, and add both as environment secrets. Not repository secrets: any branch can read those.' },
  gitlab: { name: 'GitLab', example: 'group/project', ci: 'GitLab CI', secrets: 'In GitLab, open the project Settings, then CI/CD, then Variables. Mark both masked.' },
  bitbucket: { name: 'Bitbucket', example: 'workspace/repo', ci: 'Bitbucket Pipelines', secrets: 'In Bitbucket, open Repository settings. Turn on Pipelines, then add both under Repository variables, marked secured.' },
  azure: { name: 'Azure DevOps', example: 'organization/project/repo', ci: 'Azure Pipelines', secrets: 'In Azure DevOps, open the cloudhop pipeline (created on the first run), choose Edit, then Variables. Mark both secret.' },
};
const hostOfKind = (kind) => (kind.startsWith('github') ? 'github' : kind.replace('_token', ''));
const TIERS = {
  auto: ['Moves automatically', 'ok'], code: ['Needs code change', 'warn'],
  redesign: ['Needs redesign', 'bad'], blocked: ['Cannot move', 'bad'],
};

// Stroke icons, 24x24. Fixed path data only, built with DOM calls.
const ICONS = {
  home: 'M3 10.5 12 3l9 7.5V21h-6v-6H9v6H3z',
  folder: 'M3 6.5A1.5 1.5 0 0 1 4.5 5H9l2 2h8.5A1.5 1.5 0 0 1 21 8.5v10a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5z',
  search: 'M11 4a7 7 0 1 1 0 14 7 7 0 0 1 0-14zM20 20l-4-4',
  chart: 'M4 20V11M10 20V5M16 20v-7M21 20H3',
  cloud: 'M7 18h10.5a4.5 4.5 0 0 0 .5-8.97A6 6 0 0 0 6.34 10.1 4 4 0 0 0 7 18z',
  rocket: 'M5 15c-1.5 1.5-2 5-2 5s3.5-.5 5-2M14 4c3-1 6-1 6-1s0 3-1 6l-6 6-5-5zM9 10H5l-2 3 4 1M14 15v4l-3 2-1-4',
  swap: 'M4 8h14l-4-4M20 16H6l4 4',
  undo: 'M9 14 4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3',
  refresh: 'M20 11a8 8 0 0 0-14.9-4M4 4v4h4M4 13a8 8 0 0 0 14.9 4M20 20v-4h-4',
  shield: 'M12 3 4 6v6c0 5 3.5 8 8 9 4.5-1 8-4 8-9V6zM9 12l2 2 4-4',
  trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3',
  external: 'M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  server: 'M4 4h16v7H4zM4 13h16v7H4zM8 7.5h.01M8 16.5h.01',
  plus: 'M12 5v14M5 12h14',
  x: 'M6 6l12 12M18 6 6 18',
  menu: 'M4 6h16M4 12h16M4 18h16',
  copy: 'M9 9h11v11H9zM5 15H4V4h11v1',
  wallet: 'M3 7h18v12H3zM3 7l3-3h12l3 3M16 13h2',
  clock: 'M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 7v5l3 2',
  check: 'M5 12l4 4 10-10',
  alert: 'M12 3 2 20h20zM12 10v4M12 17h.01',
  info: 'M12 3a9 9 0 1 1 0 18 9 9 0 0 1 0-18zM12 11v5M12 8h.01',
  bolt: 'M13 2 4 14h7l-1 8 9-12h-7z',
  settings: 'M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4',
  logout: 'M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10',
  key: 'M14 10a4 4 0 1 0-4 4l1 1h2v2h2v2h3v-3l-4-4z',
  user: 'M12 12a4.5 4.5 0 1 0 0-9 4.5 4.5 0 0 0 0 9zM4 21a8 8 0 0 1 16 0',
  monitor: 'M3 5h18v11H3zM8 20h8M12 16v4',
  sun: 'M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4',
  moon: 'M20 14.5A8 8 0 0 1 9.5 4 8 8 0 1 0 20 14.5z',
  lock: 'M6 11h12v10H6zM8 11V8a4 4 0 0 1 8 0v3',
  users: 'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM2 21v-1a6 6 0 0 1 12 0v1M16 3.5a4 4 0 0 1 0 7.5M18 15a6 6 0 0 1 4 5.5V21',
  gauge: 'M4 18a8 8 0 1 1 16 0M12 18l4-6',
  github: 'M9 19c-4.3 1.4-4.3-2.5-6-3m12 5v-3.5c0-1 .1-1.4-.5-2 2.8-.3 5.5-1.4 5.5-6a4.6 4.6 0 0 0-1.3-3.2 4.2 4.2 0 0 0-.1-3.2s-1.1-.3-3.5 1.3a12.3 12.3 0 0 0-6.2 0C6.5 2.8 5.4 3.1 5.4 3.1a4.2 4.2 0 0 0-.1 3.2A4.6 4.6 0 0 0 4 9.5c0 4.6 2.7 5.7 5.5 6-.6.6-.6 1.2-.5 2V21',
};
const NS = 'http://www.w3.org/2000/svg';

let user = null;
let methods = {};
let pollTimer = null;
let pollRefresh = null;
let toastTimer = null;
let projectsCache = [];
let currentProject = null;
const reportTokens = new Map(); // Shown once after creation, so kept only in memory.

/* Helpers. Anything from a repo or API goes in as text, never HTML, because it is untrusted. */

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return node;
}
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}
// A service logo from brands.js, or null when there is none.
const BRAND_OF_KIND = { github_app: 'github', github_token: 'github', gitlab_token: 'gitlab', bitbucket_token: 'bitbucket', azure_token: 'azure', aws: 'aws', gcp: 'gcp', digitalocean: 'digitalocean', hetzner: 'hetzner', hostinger: 'hostinger', render: 'render', vercel: 'vercel', cloudflare: 'cloudflare', netlify: 'netlify', koyeb: 'koyeb', railway: 'railway', heroku: 'heroku', flyio: 'flyio', do_apps: 'digitalocean', github_pages: 'github', anthropic: 'claude', gemini: 'googlegemini', xai: 'x' };
function brandLogo(key, size = 20) {
  const brand = window.BRANDS?.[BRAND_OF_KIND[key] ?? key];
  if (!brand) return null;
  const [viewBox, color, d] = brand;
  return svg('svg', { viewBox, width: size, height: size, fill: color, 'aria-hidden': 'true', class: 'brand-logo' }, svg('path', { d }));
}
const icon = (name, size = 18) => svg('svg', { viewBox: '0 0 24 24', width: size, height: size, fill: 'none', stroke: 'currentColor', 'stroke-width': '1.8', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true', class: 'icon' }, svg('path', { d: ICONS[name] }));
const text = (tag, content, className = '') => el(tag, { textContent: content, className });
// USD (and older reports with no currency) keep the short $ form; other currencies show their own symbol or code.
const money = (value, currency) => (!currency || currency === 'USD'
  ? '$' + (value < 100 ? value.toFixed(2) : Math.round(value).toLocaleString())
  : new Intl.NumberFormat(undefined, { style: 'currency', currency, maximumFractionDigits: value < 100 ? 2 : 0 }).format(value));
// What a reported cost covers. AWS Cost Explorer reports the whole account, not only this app.
const COST_SCOPES = { 'aws-account': 'Whole AWS account, all workloads', unavailable: 'Not collected for this cloud yet' };
const pill = (label, tone = '') => text('span', label, `pill ${tone}`);
const external = (href, label) => el('a', { href, target: '_blank', rel: 'noopener noreferrer' }, label);
const evidence = (item) => (item ? text('code', `${item.file}${item.line ? ':' + item.line : ''}`, 'muted') : null);
const notice = (message, tone = '') => el('div', { className: `notice ${tone}` }, icon(tone === 'good' ? 'check' : tone === 'info' ? 'info' : 'alert'), el('div', {}, message));
const cardHead = (title, subtitle, ...right) => el('div', { className: 'card-head' }, el('div', {}, text('h2', title), subtitle ? text('p', subtitle, 'muted small') : null), right.length ? el('div', { className: 'row' }, right) : null);

function ago(at) {
  const seconds = Math.max(0, Math.round((Date.now() - at) / 1000));
  if (seconds < 60) return 'just now';
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return new Date(at).toLocaleDateString();
}
const duration = (ms) => (ms < 60_000 ? `${Math.round(ms / 1000)} s` : ms < 3_600_000 ? `${Math.round(ms / 60_000)} min` : `${(ms / 3_600_000).toFixed(1)} h`);

// The mark: a filled dot (where the app runs) hops along an arc to an open ring (where it moves).
function logoMark(size = 18) {
  return svg('svg', { viewBox: '2 4.5 20 20', width: size, height: size, fill: 'none', stroke: 'currentColor', 'stroke-width': '2', 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true' },
    svg('path', { d: 'M6.2 14.8C8 6.5 16 6.5 17.8 12.6' }),
    svg('path', { d: 'M15.47 11.05L17.8 12.6l1.13-2.56' }),
    svg('circle', { cx: 5.5, cy: 18, r: 2.4, fill: 'currentColor', stroke: 'none' }),
    svg('circle', { cx: 18.5, cy: 18, r: 2.2 }));
}

// Theme: light or dark. Until the user picks one, the page uses (and keeps following) the device's setting;
// theme.js applies the same choice before first paint.
const THEMES = { light: ['sun', 'Light theme', 'dark'], dark: ['moon', 'Dark theme', 'light'] };
const darkQuery = matchMedia('(prefers-color-scheme: dark)');
function savedTheme() {
  // An old "system" choice counts as no choice.
  try { return THEMES[localStorage.getItem('cloudhop-theme')] ? localStorage.getItem('cloudhop-theme') : null; } catch { return null; }
}
let chosenTheme = savedTheme();
const shownTheme = () => chosenTheme ?? (darkQuery.matches ? 'dark' : 'light');
function applyTheme() {
  const theme = shownTheme();
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0d1012' : '#f6f8f7');
  document.querySelectorAll('.theme-toggle').forEach((button) => button.showTheme?.());
}
applyTheme();
darkQuery.addEventListener('change', () => { if (!chosenTheme) applyTheme(); });
function themeButton() {
  const button = el('button', { className: 'plain theme-toggle' });
  button.showTheme = () => {
    const [iconName, label, other] = THEMES[shownTheme()];
    button.replaceChildren(icon(iconName, 18));
    button.title = `${label}. Switch to ${other}`;
    button.setAttribute('aria-label', `${label}. Switch to ${other} theme`);
  };
  button.onclick = () => {
    chosenTheme = THEMES[shownTheme()][2];
    try { localStorage.setItem('cloudhop-theme', chosenTheme); } catch { /* Not saved; still applies for this visit. */ }
    applyTheme();
  };
  button.showTheme();
  return button;
}

function brand(href = '#/') {
  return el('a', { className: 'brand', href, ariaLabel: 'Cloudhop home' }, el('span', { className: 'brand-mark' }, logoMark(19)), text('span', 'Cloudhop', 'brand-word'));
}

function avatar(person, size = 30) {
  const name = person?.name || person?.login || '?';
  if (person?.avatarUrl) return el('img', { className: 'avatar', src: person.avatarUrl, alt: '', width: size, height: size, referrerPolicy: 'no-referrer' });
  return el('span', { className: 'avatar', style: `width:${size}px;height:${size}px;font-size:${Math.round(size * 0.4)}px` }, name.slice(0, 1).toUpperCase());
}

function field(label, props, hint) {
  const input = el(props.tag ?? 'input', { ...props, tag: undefined });
  return [el('label', {}, label, input, hint ? text('span', hint, 'hint') : null), input];
}

function select(label, options, props = {}) {
  const input = el('select', props, options.map(([value, name]) => el('option', { value, textContent: name })));
  return [el('label', {}, label, input), input];
}

function showToast(message, kind = 'error') {
  clearTimeout(toastTimer);
  // Errors stay until dismissed (or the next page), and are announced at once; other notes fade after a while.
  const error = kind === 'error';
  toast.setAttribute('role', error ? 'alert' : 'status');
  toast.className = `toast ${kind}`;
  // Native replaceChildren turns null into a "null" text node, so the button is added only for errors.
  toast.replaceChildren(text('span', message ?? ''));
  if (error) toast.append(el('button', { type: 'button', className: 'toast-close', ariaLabel: 'Dismiss', onclick: () => { toast.hidden = true; } }, icon('x', 14)));
  // An open dialog covers (and disables) the page behind it, so the note goes inside the dialog.
  (document.querySelector('dialog[open]') ?? document.body).append(toast);
  toast.hidden = !message;
  if (message && !error) toastTimer = setTimeout(() => { toast.hidden = true; }, 7000);
}

// A dialog that closes, however it does, gives the note back to the page, or an error would vanish unread.
document.addEventListener('close', (event) => { if (event.target.contains(toast)) document.body.append(toast); }, true);

// Same-origin calls: the HttpOnly session cookie goes along automatically and scripts never see it.
async function api(path, options = {}) {
  const response = await fetch(`/api${path}`, {
    method: options.method ?? 'GET',
    headers: options.body ? { 'Content-Type': 'application/json' } : {},
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (response.status === 401 && path !== '/auth/login') {
    user = null;
    renderGate();
    throw Object.assign(new Error('Signed out'), { quiet: true });
  }
  if (!response.ok) throw Object.assign(new Error(data.error ?? 'Request failed'), { issues: data.issues });
  return data;
}

// Wraps a button action: marks it busy while running and shows any failure.
function action(button, work) {
  return async (event) => {
    event?.preventDefault();
    showToast(null);
    button.disabled = true;
    button.setAttribute('aria-busy', 'true');
    try {
      await work();
    } catch (error) {
      if (!error.quiet) showToast([error.message, ...(error.issues ?? [])].join(' '));
    } finally {
      button.disabled = false;
      button.removeAttribute('aria-busy');
    }
  };
}

function copyButton(value) {
  const button = el('button', { type: 'button', className: 'ghost small' }, icon('copy', 14), text('span', 'Copy'));
  button.onclick = async () => {
    try {
      await navigator.clipboard.writeText(value);
      button.lastChild.textContent = 'Copied';
    } catch {
      button.lastChild.textContent = 'Select and copy';
    }
    setTimeout(() => { button.lastChild.textContent = 'Copy'; }, 1800);
  };
  return button;
}

function confirmDialog(title, message, actionLabel) {
  return new Promise((resolve) => {
    const dialog = el('dialog');
    const done = (answer) => { dialog.close(); document.body.append(toast); dialog.remove(); resolve(answer); };
    dialog.append(el('div', { className: 'stack' },
      el('div', { className: 'row' }, el('div', { className: 'icon-box warn' }, icon('alert', 18)), text('h2', title, 'grow')),
      text('p', message, 'muted'),
      el('div', { className: 'row' },
        el('button', { type: 'button', className: 'danger', onclick: () => done(true) }, actionLabel),
        // Focus starts on Cancel, so a stray Enter never confirms.
        el('button', { type: 'button', className: 'ghost', autofocus: true, onclick: () => done(false) }, 'Cancel'))));
    dialog.addEventListener('cancel', () => done(false));
    document.body.append(dialog);
    dialog.showModal();
  });
}

function statusPill(project) {
  const next = nextStep(project);
  if (next?.urgent) return pill(next.label, next.tone);
  if (project.active) return pill(`Live on ${CLOUD_NAMES[project.active]}`, 'ok');
  if (project.prUrl) return pill('Ready to deploy', 'info');
  return pill('Setting up', 'warn');
}

// What a project needs from the user next, if anything: one rule for the Home tray, the sidebar badge and the
// Projects list. urgent: something started and is stuck on the user (a move that waits, failed or needs approval).
function nextStep(project) {
  const move = project.move;
  const to = move ? (SITE_PLATFORMS[move.to]?.name ?? move.to) : '';
  const href = (tab) => `#/p/${project.id}/${tab}`;
  if (move?.status === 'waiting') {
    return { urgent: true, tone: 'warn', label: 'Needs you', text: move.detail || `The move to ${to} is waiting for you.`, href: href('hosting'), go: 'Continue' };
  }
  if (move?.status === 'failed') {
    return { urgent: true, tone: 'bad', label: 'Move failed', text: `The move to ${to} stopped${move.detail ? `: ${move.detail}` : '.'}`, href: href('hosting'), go: 'See why' };
  }
  if (move?.status === 'planned') return { urgent: true, tone: 'warn', label: 'Needs you', text: `Review and approve the move to ${to}.`, href: href('hosting'), go: 'Review' };
  if (project.active) return null;
  if (project.kind === 'platform') {
    return project.hosting?.current ? null : { tone: 'warn', label: 'Setting up', text: 'Tell Cloudhop where the site runs, or move it.', href: href('hosting'), go: 'Continue' };
  }
  if (!Object.keys(project.clouds ?? {}).length) return { tone: 'warn', label: 'Setting up', text: 'Connect a cloud.', href: href('setup'), go: 'Continue' };
  if (!project.prUrl) return { tone: 'warn', label: 'Setting up', text: 'Install Cloudhop in the repo.', href: href('setup'), go: 'Continue' };
  return { tone: 'info', label: 'Ready to deploy', text: 'Merge the install pull request, then deploy.', href: href('overview'), go: 'Deploy' };
}

const needsCount = (projects) => projects.filter(nextStep).length;

function kpi(iconName, label, value, foot, dim = false) {
  return el('div', { className: 'card kpi' },
    el('div', { className: 'kpi-top' }, text('span', label), icon(iconName, 16)),
    text('b', value, dim ? 'dim' : ''),
    foot ?? null);
}

const ACTION_NAMES = { verify: 'a connection check', plan: 'a plan', deploy: 'a deploy', switch: 'a switch', rollback: 'a rollback', destroy: 'a removal', report: 'a data refresh' };

const EVENTS = {
  deployed: ['rocket', 'ok', (event) => `Deployed to ${CLOUD_NAMES[event.cloud]}`],
  switched: ['swap', 'ok', (event) => `Moved from ${CLOUD_NAMES[event.from] ?? 'other cloud'} to ${CLOUD_NAMES[event.cloud]}${event.downtimeSeconds !== undefined ? `, ${event.downtimeSeconds} s downtime` : ''}`],
  switch_failed: ['alert', 'bad', (event) => `Switch failed, still on ${CLOUD_NAMES[event.cloud]}`],
  rolled_back: ['undo', 'info', (event) => `Rolled back to ${CLOUD_NAMES[event.cloud]}`],
  destroyed: ['trash', '', (event) => `Removed everything on ${CLOUD_NAMES[event.cloud]}`],
  verified: ['shield', 'info', (event) => `Connection to ${CLOUD_NAMES[event.cloud]} works`],
  agent_read: ['search', '', (event) => `Agent (${event.task}) used ${event.tools?.length ? event.tools.map((call) => call.tool).join(', ') : 'no tools'}${event.by ? ` for ${event.by}` : ''}`],
  access: ['key', 'info', (event) => `Checked what Cloudhop may do on ${CLOUD_NAMES[event.cloud]}`],
  report: ['wallet', '', (event) => `Costs and server data refreshed from ${CLOUD_NAMES[event.cloud]}`],
  run_failed: ['alert', 'bad', (event) => `${(ACTION_NAMES[event.action] ?? 'the action').replace(/^an? |^the /, '').replace(/^./, (letter) => letter.toUpperCase())} on ${CLOUD_NAMES[event.cloud]} failed${event.restored ? '. The version that ran before is back' : ''}`],
  report_ignored: ['alert', 'warn', (event) => `Ignored a late result from ${CLOUD_NAMES[event.cloud] ?? 'the pipeline'}. ${event.reason ?? ''}`],
  outage: ['alert', 'bad', (event) => `Site stopped answering${event.status ? ` (${event.status})` : ''}`],
  recovered: ['activity', 'ok', () => 'Site is answering again'],
  report_token_rotated: ['key', '', (event) => `${event.by} issued a new report token`],
  hosting_found: ['search', 'info', (event) => `Found it running on ${CLOUD_NAMES[event.platform] ?? event.platform} as ${event.name}`],
  move_started: ['swap', 'info', (event) => `${event.by} approved a move to ${CLOUD_NAMES[event.to] ?? event.to}`],
  move_stopped: ['swap', 'warn', (event) => `${event.by} stopped the move to ${CLOUD_NAMES[event.to] ?? event.to}`],
  moved: ['swap', 'ok', (event) => `Moved to ${CLOUD_NAMES[event.to] ?? event.to}${event.from ? ` from ${CLOUD_NAMES[event.from] ?? event.from}` : ''}`],
  paused: ['clock', '', (event) => `${event.by} paused ${event.name} on ${CLOUD_NAMES[event.platform] ?? event.platform}`],
  requested: ['user', 'info', (event) => `${event.by} approved ${ACTION_NAMES[event.action] ?? event.action} on ${CLOUD_NAMES[event.cloud]}${event.source ? ` from ${CLOUD_NAMES[event.source]}` : ''}`],
};

function feed(events, showRepo = false) {
  if (!events.length) return text('p', 'No activity yet. Deploys, switches and cost updates show up here.', 'muted small');
  return el('ul', { className: 'feed' }, ...events.map((event) => {
    const [iconName, tone, describe] = EVENTS[event.event] ?? ['activity', '', () => event.event];
    return el('li', {},
      el('div', { className: `feed-icon ${tone}` }, icon(iconName, 14)),
      el('div', {}, text('div', describe(event)), text('div', `${showRepo ? event.repo + ' · ' : ''}${ago(event.at)}`, 'muted small')));
  }));
}

/* App frame: dark navigation rail and light workspace. */

// Asks again every 15 seconds, but only while the tab can be seen: each time can cost a GitHub call, and people leave tabs open.
function startPoll(refresh) {
  pollRefresh = () => { if (!document.hidden) refresh(); };
  pollTimer = setInterval(pollRefresh, 15000);
}

function stopPoll() {
  clearInterval(pollTimer);
  pollRefresh = null;
}

// Back in view: show what is new now, not at the next poll.
document.addEventListener('visibilitychange', () => pollRefresh?.());

function setPage(section, ...nodes) {
  stopPoll();
  document.body.classList.remove('nav-open');
  // The page eases in when the user arrives on it (or it replaces its loading placeholder), not when it redraws in
  // place after an action or a refresh.
  const skeletonShown = nodes[0]?.classList?.contains('skeleton');
  const entering = location.hash !== setPage.lastHash || setPage.lastWasSkeleton;
  setPage.lastHash = location.hash;
  setPage.lastWasSkeleton = skeletonShown;
  // The skip link jumps past the navigation to this page's heading (or the page itself while it loads).
  const toContent = () => { const target = root.querySelector('main h1') ?? root.querySelector('main'); target.tabIndex = -1; target.focus(); };
  const link = (href, iconName, label, key, count = 0) => el('a', { href, className: `nav-link ${section === key ? 'on' : ''}` }, icon(iconName, 17), text('span', label),
    count ? el('span', { className: 'nav-count', title: `${count} project${count === 1 ? '' : 's'} need you`, ariaLabel: `${count} need you` }, String(count)) : null);
  const waiting = needsCount(projectsCache);
  const recent = projectsCache.slice(0, 6).map((project) => el('a', {
    href: `#/p/${project.id}`, className: `nav-link ${currentProject === project.id ? 'on' : ''}`, title: project.repo,
  }, text('i', '', `dot ${project.active ? 'live' : ''}`), text('span', project.repo.split('/')[1])));
  const name = user?.name || user?.login || 'You';
  const signOut = el('button', { className: 'plain small', ariaLabel: 'Sign out', title: 'Sign out' }, icon('logout', 16));
  signOut.onclick = action(signOut, async () => {
    await api('/auth/logout', { method: 'POST' });
    user = null;
    renderGate();
  });

  root.replaceChildren(el('div', { className: 'shell' },
    el('button', { type: 'button', className: 'skip-link', onclick: toContent }, 'Skip to content'),
    el('nav', { className: 'nav', ariaLabel: 'Main' },
      brand(),
      link('#/', 'home', 'Home', 'home', waiting),
      link('#/projects', 'folder', 'Projects', 'projects'),
      link('#/accounts', 'users', 'Accounts', 'accounts'),
      link('#/analyze', 'chart', 'Analyze a repo', 'analyze'),
      link('#/logs', 'activity', 'Logs', 'logs'),
      link('#/status', 'gauge', 'Platform status', 'status'),
      user?.operator ? link('#/ops', 'alert', 'Operator log', 'ops') : null,
      recent.length ? text('div', 'Projects', 'nav-label') : null,
      recent,
      el('div', { className: 'nav-foot' },
        el('div', { className: 'nav-note' }, text('strong', 'Testing phase'), 'Use sandbox accounts.'),
        el('div', { className: 'user' },
          el('a', { href: '#/profile', className: `user-link ${section === 'profile' ? 'on' : ''}`, title: 'Your profile' }, avatar(user), el('span', { className: 'grow' }, text('span', name, 'user-name'), text('span', user?.login ? `@${user.login}` : '', 'user-login'))),
          signOut))),
    el('div', { className: 'workspace' },
      el('header', { className: 'topbar' },
        el('button', { className: 'plain menu-button', ariaLabel: 'Open menu', onclick: () => document.body.classList.toggle('nav-open') }, icon('menu', 20)),
        // On phones the sidebar (and its logo) is tucked away, so the top bar carries the logo.
        el('div', { className: 'topbar-brand' }, brand()),
        el('button', { className: 'search-trigger', ariaLabel: 'Search projects and actions', onclick: openPalette }, icon('search', 16), text('span', 'Search projects and actions'), text('kbd', 'Ctrl K')),
        themeButton(),
        el('a', { href: '#/profile', className: 'topbar-avatar', ariaLabel: 'Your profile', title: 'Your profile' }, avatar(user, 32))),
      el('main', { className: `content${entering && !skeletonShown ? ' enter' : ''}` }, el('div', { className: 'inner' }, ...nodes.filter(Boolean)))),
    // Phones: the main places at the thumb, with what needs you counted on Home. Hidden on wider screens.
    el('nav', { className: 'bottom-nav', ariaLabel: 'Main, phone' },
      link('#/', 'home', 'Home', 'home', waiting),
      link('#/projects', 'folder', 'Projects', 'projects'),
      link('#/accounts', 'users', 'Accounts', 'accounts'),
      el('button', { type: 'button', className: 'nav-link', onclick: (event) => { event.stopPropagation(); document.body.classList.toggle('nav-open'); } }, icon('menu', 17), text('span', 'More')))));
  // A new page gets its own tab title, and keyboard and screen reader users land on its heading instead of being
  // thrown back to the top of the document when the link they used is redrawn.
  const heading = root.querySelector('main h1');
  // Home's heading is a greeting, so its tab just says Home.
  if (heading) document.title = `${section === 'home' ? 'Home' : heading.textContent} · ${BASE_TITLE}`;
  if (entering && !skeletonShown && heading && (document.activeElement === document.body || !document.activeElement?.isConnected)) {
    heading.tabIndex = -1;
    heading.focus({ preventScroll: true });
  }
}

function pageHead({ crumbs = [], title, subtitle, actions = [] }) {
  return el('div', { className: 'stack tight' },
    crumbs.length ? el('nav', { className: 'crumbs', ariaLabel: 'Breadcrumb' },
      ...crumbs.flatMap(([label, href], index) => [index ? text('span', '/') : null, href ? el('a', { href, textContent: label }) : text('span', label)])) : null,
    el('div', { className: 'page-head' },
      el('div', {}, text('h1', title), subtitle ?? null),
      actions.length ? el('div', { className: 'row' }, ...actions) : null));
}

/* Command palette, like the console search in AWS and GCP. */

const palette = el('dialog', { className: 'palette', ariaLabel: 'Search' });

async function openPalette() {
  try {
    if (!projectsCache.length) projectsCache = (await api('/projects')).projects;
  } catch { /* Search still works for pages. */ }
  const project = projectsCache.find((item) => item.id === currentProject);
  const items = [
    { iconName: 'home', label: 'Home', hint: 'Page', go: '#/' },
    { iconName: 'folder', label: 'Projects', hint: 'Page', go: '#/projects' },
    { iconName: 'users', label: 'Accounts', hint: 'Page', go: '#/accounts' },
    { iconName: 'user', label: 'Your profile', hint: 'Page', go: '#/profile' },
    { iconName: 'chart', label: 'Analyze a repo', hint: 'Page', go: '#/analyze' },
    { iconName: 'gauge', label: 'Platform status', hint: 'Page', go: '#/status' },
    ...(user?.operator ? [{ iconName: 'alert', label: 'Operator log', hint: 'Page', go: '#/ops' }] : []),
    { iconName: 'plus', label: 'New project', hint: 'Action', go: '#/projects?new' },
    { iconName: 'plus', label: 'Add an account', hint: 'Action', go: '#/accounts?add' },
    ...projectsCache.map((item) => ({ iconName: 'folder', label: item.repo, hint: item.active ? `Live on ${CLOUD_NAMES[item.active]}` : 'Project', go: `#/p/${item.id}` })),
    ...(project ? [
      { iconName: 'gauge', label: `Metrics: ${project.repo.split('/')[1]}`, hint: 'Page', go: `#/p/${project.id}/metrics` },
      ...quickActions(project).map((quick) => ({ iconName: quick.iconName, label: `${quick.label}: ${project.repo.split('/')[1]}`, hint: 'Action', run: () => propose(project, quick.command) })),
    ] : []),
  ];
  const input = el('input', { placeholder: 'Search projects and actions', autocomplete: 'off', ariaLabel: 'Search', role: 'combobox', ariaExpanded: 'true', ariaAutoComplete: 'list' });
  input.setAttribute('aria-controls', 'palette-list');
  const list = el('ul', { id: 'palette-list', className: 'palette-list', role: 'listbox', ariaLabel: 'Results' });
  let matches = items;
  let selected = 0;
  const choose = (item) => {
    palette.close();
    if (item.run) item.run();
    else location.hash = item.go;
  };
  const draw = () => {
    const query = input.value.toLowerCase();
    matches = items.filter((item) => item.label.toLowerCase().includes(query));
    selected = Math.min(selected, Math.max(matches.length - 1, 0));
    list.replaceChildren(...(matches.length
      ? matches.map((item, index) => el('li', { id: `palette-${index}`, role: 'option', ariaSelected: String(index === selected), onclick: () => choose(item) }, icon(item.iconName, 16), text('span', item.label), text('small', item.hint)))
      : [text('li', 'Nothing found', 'muted')]));
    // Focus stays in the search box; this tells a screen reader which result the arrows are on.
    if (matches.length) input.setAttribute('aria-activedescendant', `palette-${selected}`);
    else input.removeAttribute('aria-activedescendant');
    list.children[selected]?.scrollIntoView({ block: 'nearest' });
  };
  input.oninput = () => { selected = 0; draw(); };
  input.onkeydown = (event) => {
    if (event.key === 'ArrowDown') { selected = Math.min(selected + 1, matches.length - 1); draw(); event.preventDefault(); }
    if (event.key === 'ArrowUp') { selected = Math.max(selected - 1, 0); draw(); event.preventDefault(); }
    if (event.key === 'Enter' && matches[selected]) choose(matches[selected]);
  };
  palette.replaceChildren(el('div', { className: 'palette-input' }, icon('search', 17), input, text('kbd', 'Esc')), list);
  draw();
  if (!palette.open) palette.showModal();
  input.focus();
}

document.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k' && user) {
    event.preventDefault();
    openPalette();
  }
});
palette.addEventListener('click', (event) => { if (event.target === palette) palette.close(); });
// On phones the menu slides over the page; tapping outside it closes it.
document.addEventListener('click', (event) => {
  if (document.body.classList.contains('nav-open') && !event.target.closest('.nav, .menu-button')) document.body.classList.remove('nav-open');
});

/* Sign in */

// Where to go after sign-in: a local dashboard link only (#/...), never the sign-in pages themselves, kept for this tab.
const RETURN_KEY = 'cloudhop-return';
const returnable = (hash) => typeof hash === 'string' && /^#\/[\w\-/?=&%.~+]{1,500}$/.test(hash) && !/^#\/(signin|denied)?(\?|$)/.test(hash);
function rememberReturn(hash) {
  try { if (returnable(hash)) sessionStorage.setItem(RETURN_KEY, hash); } catch { /* Storage blocked: sign-in lands on Home. */ }
}
function takeReturn() {
  try {
    const hash = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    return returnable(hash) ? hash : null;
  } catch { return null; }
}

function renderGate(denied = false) {
  stopPoll();
  const parts = [];
  if (denied) parts.push(notice('That GitHub account is not allowed on this Cloudhop yet. Ask the owner to add it to ALLOWED_GITHUB_USERS.'));
  if (methods.github) parts.push(el('button', { type: 'button', className: 'github', onclick: () => { location.href = '/api/auth/github'; } }, icon('github', 18), 'Continue with GitHub'));
  if (methods.github && methods.adminToken) parts.push(text('div', 'or', 'divider'));
  if (methods.adminToken) {
    const [label, input] = field('Admin token', { type: 'password', required: true, autocomplete: 'current-password' },
      'For local testing. It is ADMIN_TOKEN in backend/.env.');
    const button = el('button', { style: 'justify-content:center' }, 'Sign in with token');
    const form = el('form', { className: 'stack' }, label, button);
    form.onsubmit = action(button, async () => {
      const result = await api('/auth/login', { method: 'POST', body: { token: input.value } });
      user = (await api('/auth/me')).user;
      const next = takeReturn() ?? '#/';
      // Changing the hash already triggers routing; calling route() too would render twice at once.
      if (location.hash === next) route();
      else location.hash = next;
    });
    parts.push(form);
  }
  if (!methods.github && !methods.adminToken) parts.push(notice('No sign-in method is set up. Configure GitHub sign-in or ADMIN_TOKEN on the backend. See docs/setup.md.'));
  const point = (iconName, line) => el('li', {}, icon(iconName, 19), line);
  root.replaceChildren(el('div', { className: 'gate' },
    el('section', { className: 'gate-art' }, brand('#'),
      el('div', { className: 'stack', style: 'gap:24px' },
        text('h2', 'Your app, your cloud, and the freedom to leave.'),
        el('ul', {},
          point('rocket', 'Deploy from GitHub, GitLab, Bitbucket or Azure DevOps'),
          point('swap', 'Move between clouds when you ask'),
          point('gauge', 'Uptime, response time, spend and credits'),
          point('lock', 'No cloud keys or long-lived tokens stored'))),
      text('p', 'Keyless cloud access through GitHub OIDC', 'small')),
    el('section', { className: 'gate-form' }, el('div', {},
      el('div', { className: 'stack tight' }, text('h1', 'Sign in or create an account'), text('p', methods.github ? 'New here? Continuing with GitHub creates your account. No password to remember.' : 'Manage deployments in your own cloud accounts.', 'muted')),
      ...parts))));
}

/* Home */

function onboarding(projects, accounts) {
  const first = projects[0];
  const steps = [
    ['Connect your code host', accounts.some((account) => CODE_KINDS.includes(account.kind)), '#/accounts?add'],
    ['Add a cloud account', accounts.some((account) => CLOUDS.includes(account.kind)), '#/accounts?add'],
    ['Create a project', Boolean(first), '#/projects?new'],
    ['Install Cloudhop in the repo', Boolean(first?.prUrl), first ? `#/p/${first.id}/setup` : null],
    ['Deploy your app', Boolean(first?.active), first ? `#/p/${first.id}/overview` : null],
  ];
  const done = steps.filter(([, isDone]) => isDone).length;
  return el('section', { className: 'card stack' },
    cardHead('Get started', `${done} of ${steps.length} done`),
    el('div', { className: 'progress' }, el('i', { style: `width:${(done / steps.length) * 100}%` })),
    el('ul', { className: 'checklist' }, ...steps.map(([label, isDone, href]) => el('li', { className: isDone ? 'done' : '' },
      el('span', { className: `check ${isDone ? 'done' : ''}` }, icon('check', 13)),
      text('span', label, 'grow'),
      !isDone && href ? el('a', { href, className: 'small' }, 'Start') : null))));
}

// Where a project runs, in one line under its name.
function whereLine(project) {
  if (project.active) return `${project.kind === 'platform' ? 'Runs on' : 'Live on'} ${CLOUD_NAMES[project.active] ?? project.active}${project.previous ? ` · standby on ${CLOUD_NAMES[project.previous] ?? project.previous}` : ''}`;
  if (project.move?.status === 'running') return `Moving to ${SITE_PLATFORMS[project.move.to]?.name ?? project.move.to}`;
  return project.kind === 'platform' ? 'Hosting platform project' : 'Cloud server project';
}

// Status first: each row says whether it is up and, when it is not, what to do next instead of a row of dashes.
// Compact drops the response and spend columns so the table fits beside the activity card on Home.
function projectsTable(projects, compact = false) {
  const cell = (value) => el('td', { className: 'num hide-sm' }, value == null ? text('span', '-', 'muted') : value);
  const row = (project) => {
    const next = nextStep(project);
    const open = (event) => { if (!event.target.closest('a')) location.hash = next?.href ?? `#/p/${project.id}`; };
    const metrics = next
      ? [el('td', { colSpan: compact ? 1 : 3, className: 'next-step hide-sm' }, el('a', { href: next.href }, text('span', next.text), text('span', ` ${next.go} →`, 'next-go')))]
      : [cell(project.uptimePercent == null ? null : `${project.uptimePercent.toFixed(1)}%`),
        compact ? null : cell(project.averageMs == null ? null : `${project.averageMs} ms`),
        compact ? null : el('td', { className: 'num hide-sm', title: COST_SCOPES[project.costScope] ?? '' }, project.costMonthToDate == null ? text('span', '-', 'muted') : money(project.costMonthToDate, project.costCurrency))];
    return el('tr', { className: `link ${next?.urgent ? 'needs' : ''}`, onclick: open },
      el('td', {}, el('div', { className: 'stack tight' },
        el('a', { href: `#/p/${project.id}`, className: 'project-link' }, project.repo),
        el('span', { className: 'muted small' }, whereLine(project)),
        // On phones the metric columns are hidden, so the next step sits under the name instead.
        next ? el('a', { href: next.href, className: 'next-inline small show-sm' }, `${next.text} ${next.go} →`) : null)),
      el('td', {}, statusPill(project)),
      ...metrics.filter(Boolean),
      compact ? null : el('td', { className: 'hide-sm' }, project.url ? external(project.url, project.url.replace(/^https?:\/\//, '')) : text('span', '-', 'muted')));
  };
  // Projects that need you come first, the rest keep their order.
  const ordered = [...projects].sort((a, b) => Number(Boolean(nextStep(b)?.urgent)) - Number(Boolean(nextStep(a)?.urgent)));
  return el('div', { className: 'table-wrap' }, el('table', {},
    el('thead', {}, el('tr', {}, text('th', 'Project'), text('th', 'Status'), text('th', 'Uptime 24 h', 'num hide-sm'),
      compact ? null : text('th', 'Response', 'num hide-sm'), compact ? null : text('th', 'Spend this month', 'num hide-sm'), compact ? null : text('th', 'Address', 'hide-sm'))),
    el('tbody', {}, ...ordered.map(row))));
}

// Everything waiting on the user, across projects, each with the one action that moves it on.
function needsYouCard(projects) {
  const items = projects.map((project) => [project, nextStep(project)]).filter(([, next]) => next)
    .sort(([, a], [, b]) => Number(Boolean(b.urgent)) - Number(Boolean(a.urgent)));
  if (!items.length) return null;
  return el('section', { className: 'card stack needs-card', ariaLabel: 'Needs you' },
    cardHead('Needs you', `${items.length} thing${items.length === 1 ? '' : 's'} waiting on you`),
    el('ul', { className: 'needs-list' }, ...items.map(([project, next]) => el('li', {},
      el('span', { className: `needs-dot ${next.tone}` }),
      el('div', { className: 'grow' }, text('div', next.text), text('div', project.repo, 'muted small')),
      el('a', { href: next.href, className: `button ${next.urgent ? '' : 'ghost'} small` }, next.go)))));
}

async function renderHome(welcome = false) {
  // spend: the server counts each AWS account once, by the account that produced each report.
  const onPage = navLive();
  const [{ projects, events, spend }, { accounts }] = await Promise.all([api('/home'), api('/accounts')]);
  projectsCache = projects;
  if (!onPage()) return;
  currentProject = null;
  const live = projects.filter((project) => project.active);
  const withUptime = projects.filter((project) => project.uptimePercent != null);
  const hour = new Date().getHours();
  setPage('home',
    pageHead({
      title: `${welcome ? 'Welcome' : hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'}${user?.name ? ', ' + user.name.split(' ')[0] : ''}`,
      subtitle: text('p', 'How your deployments are doing right now.', 'muted'),
      actions: [el('button', { onclick: () => { location.hash = '#/projects?new'; } }, icon('plus', 16), 'New project')],
    }),
    needsYouCard(projects),
    platformAlert(),
    el('div', { className: 'grid grid-4' },
      kpi('folder', 'Projects', String(projects.length), text('div', `${accounts.length} connected accounts`, 'kpi-foot')),
      kpi('bolt', 'Live apps', String(live.length), text('div', live.length ? live.map((project) => CLOUD_NAMES[project.active]).join(', ') : 'Nothing deployed yet', 'kpi-foot')),
      withUptime.length
        ? kpi('activity', 'Uptime, 24 h average', `${(withUptime.reduce((sum, project) => sum + project.uptimePercent, 0) / withUptime.length).toFixed(2)}%`, text('div', 'Checked every 5 minutes', 'kpi-foot'))
        : kpi('activity', 'Uptime, 24 h average', 'No checks yet', text('div', 'Starts after first deploy', 'kpi-foot'), true),
      spend?.accounts && spend.total !== null
        ? kpi('wallet', 'Spend this month', money(spend.total, spend.currency),
          text('div', `AWS account totals, all workloads · ${spend.accounts} account${spend.accounts === 1 ? '' : 's'}`, 'kpi-foot'))
        : spend?.accounts ? kpi('wallet', 'Spend this month', 'Several currencies', text('div', 'See each project', 'kpi-foot'), true)
        : kpi('wallet', 'Spend this month', 'Not reported yet', text('div', 'Refreshed daily', 'kpi-foot'), true)),
    live.length < 1 ? onboarding(projects, accounts) : null,
    el('div', { className: 'grid grid-main' },
      el('section', { className: 'card flush' },
        cardHead('Projects', null, el('a', { href: '#/projects', className: 'small' }, 'View all')),
        projects.length ? projectsTable(projects.slice(0, 6), true) : el('div', { className: 'empty' }, text('p', 'No projects yet.', 'muted'))),
      el('section', { className: 'card' }, cardHead('Recent activity'), feed(events, true))));
}

/* Accounts */

function accountDetail(account) {
  const data = account.data;
  if (account.kind === 'github_app') return `Installation ${data.installationId}, short-lived tokens`;
  if (account.kind === 'github_token') return 'Personal token, encrypted';
  if (account.kind === 'gitlab_token') return 'gitlab.com access token, encrypted';
  if (account.kind === 'bitbucket_token') return 'Atlassian API token, encrypted';
  if (account.kind === 'azure_token') return `Organization ${data.organization}, token encrypted`;
  if (account.kind === 'aws') return `Account ${data.accountId}, ${data.region}`;
  if (LLMS.some(([key]) => key === account.kind)) return `Your key for the agent${data.model ? `, ${data.model}` : ''}, encrypted`;
  if (BACKEND_KINDS.includes(account.kind)) return 'Token encrypted. Backend your apps call, projects listed under Access';
  if (PLATFORM_KINDS.includes(account.kind)) {
    const platform = Object.values(SITE_PLATFORMS).find((item) => item.account === account.kind);
    return `Token encrypted. ${platform?.move ? 'Sites move here' : 'Finds sites'}${platform?.pause ? ', can pause' : ''}`;
  }
  if (account.kind === 'mcp') return `${data.readOnlyTools} of ${data.tools} tools offered to the agent (read-only)`;
  if (account.kind === 'hostinger') return `Server ${data.host}, signs in as ${data.user ?? 'root'}`;
  if (SSH_CLOUDS.includes(account.kind)) return `${account.kind === 'hetzner' ? 'Location' : 'Region'} ${data.region}, token stays in your CI`;
  return `Project ${data.projectId}, ${data.region}`;
}

function accountsTable(accounts, openAdd) {
  if (!accounts.length) {
    return el('div', { className: 'empty' }, el('div', { className: 'empty-art' }, icon('users', 26)), text('h2', 'No accounts yet'),
      text('p', 'Connect a code host and at least one cloud to deploy.', 'muted'),
      el('button', { onclick: () => openAdd() }, icon('plus', 16), 'Add account'));
  }
  return el('div', { className: 'table-wrap' }, el('table', { className: 'account-table' },
    el('thead', {}, el('tr', {}, text('th', 'Account'), text('th', 'Type'), text('th', 'What it does', 'hide-sm'), el('th', { className: 'num hide-sm', title: 'Cloudhop projects that deploy with this account. Repos it can reach are under Access.' }, 'Used by projects'), text('th', ''))),
    el('tbody', {}, ...accounts.map((account) => {
      const remove = el('button', { className: 'plain small', ariaLabel: `Remove ${account.label}`, title: 'Remove' }, icon('trash', 15));
      remove.onclick = action(remove, async () => {
        // Cloudhop reads the repo and starts runs with a code host's account, so the server keeps it while a project needs it.
        if (CODE_KINDS.includes(account.kind) && account.usedBy?.length) {
          return showToast(`${account.usedBy.join(', ')} ${account.usedBy.length === 1 ? 'deploys' : 'deploy'} with this account. Remove ${account.usedBy.length === 1 ? 'that project' : 'those projects'} from Cloudhop first, in Settings.`);
        }
        // A cloud deploys without the saved account. A site can no longer be managed without its own.
        const sites = CLOUDS.includes(account.kind) ? [] : account.usedBy ?? [];
        const message = sites.length ? `${sites.join(', ')} ${sites.length === 1 ? 'uses' : 'use'} this account. Without it Cloudhop can no longer pause or move ${sites.length === 1 ? 'it' : 'them'}. The sites themselves stay up.`
          : 'Cloudhop forgets this account. Nothing in your code host or cloud is changed.';
        if (!(await confirmDialog(`Remove ${account.label}?`, message, 'Remove'))) return;
        await api(`/accounts/${account.id}${sites.length ? '?confirm=true' : ''}`, { method: 'DELETE' });
        showToast('Account removed.', 'info');
        await renderAccounts();
      });
      const access = el('button', { className: 'ghost small', ariaLabel: `What Cloudhop can reach with ${account.label}`, onclick: () => showAccess(account) }, icon('shield', 14), text('span', 'Access'));
      return el('tr', {},
        el('td', {}, el('div', { className: 'stack tight' }, text('strong', account.label), account.needsReconnect ? el('div', {}, pill('Reconnect needed', 'warn')) : null)),
        el('td', {}, el('span', { className: 'kind' }, brandLogo(account.kind, 16), text('span', KIND_NAMES[account.kind], 'badge'))),
        el('td', { className: 'muted hide-sm' }, accountDetail(account)),
        el('td', { className: 'num hide-sm' }, String(account.projects)),
        el('td', {}, el('div', { className: 'row-actions' }, account.needsReconnect ? reconnectButton(account) : null, access, remove)));
    }))));
}

// GitHub App accounts saved before Cloudhop recorded which repos the person may use. Reconnecting signs in with
// GitHub again; the callback saves those repos on the same account.
function reconnectButton(account, label = 'Reconnect') {
  return el('button', {
    type: 'button', className: 'small', ariaLabel: `Reconnect ${account.label}`,
    onclick: () => { location.href = `/api/github/setup?installation_id=${encodeURIComponent(account.data.installationId)}`; },
  }, icon('refresh', 14), text('span', label));
}

/* Access: what each account lets Cloudhop reach. Code hosts are asked live; clouds show what the
   setup file grants and the latest permission check from a verify run. */

// Actions Cloudhop never needs. If a live check finds any allowed, the identity has extra permissions.
const UNNEEDED = new Set(['iam:CreateUser', 'iam:CreateAccessKey', 'iam:AttachUserPolicy', 'iam:PutRolePolicy', 'rds:DeleteDBInstance', 'lambda:CreateFunction', 'kms:ScheduleKeyDeletion', 'organizations:LeaveOrganization',
  'resourcemanager.projects.setIamPolicy', 'resourcemanager.projects.delete', 'iam.serviceAccountKeys.create', 'cloudsql.instances.delete', 'container.clusters.delete', 'secretmanager.versions.access', 'bigquery.datasets.delete']);
const HOST_OF_KIND = { github_app: 'GitHub', github_token: 'GitHub', gitlab_token: 'GitLab', bitbucket_token: 'Bitbucket', azure_token: 'Azure DevOps', render: 'Render', vercel: 'Vercel', cloudflare: 'Cloudflare', netlify: 'Netlify', koyeb: 'Koyeb', railway: 'Railway', heroku: 'Heroku', flyio: 'Fly.io', northflank: 'Northflank', do_apps: 'DigitalOcean', coolify: 'Coolify', convex: 'Convex', supabase: 'Supabase', firebase: 'Firebase', mcp: 'MCP server', ...Object.fromEntries(LLMS.map(([key, name]) => [key, name])) };

function accessFact(label, value) {
  return el('div', { className: 'access-fact' }, text('span', label, 'muted small'), text('strong', value));
}

function externalLink(href, label) {
  return el('a', { href, target: '_blank', rel: 'noopener noreferrer', className: 'small ext-link' }, label, icon('external', 12));
}

function codeAccessView(account, access) {
  const host = HOST_OF_KIND[account.kind];
  const all = access.selection === 'all';
  const count = `${access.total}${access.more ? '+' : ''} repo${access.total === 1 ? '' : 's'}`;
  const expires = account.kind === 'github_app' ? 'Each token lasts 1 hour'
    : access.expires ? `Expires ${new Date(access.expires).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}` : 'No expiry reported';
  return [
    el('div', { className: 'access-facts' },
      accessFact('Repos', all ? `All in ${access.owner ?? 'the account'}` : count),
      accessFact('Credential', expires)),
    all ? notice(`This installation can reach every repo in ${access.owner ?? 'the account'}, including repos added later. Cloudhop only needs the ones you deploy: choose "Only select repositories" on ${host}.`) : null,
    access.permissions?.length ? el('div', { className: 'stack tight' }, text('h3', 'Permissions you granted'), el('div', { className: 'pill-row' }, ...access.permissions.map((item) => pill(`${item.name.replace(/_/g, ' ')}: ${item.level}`, item.level === 'write' || item.level === 'admin' ? 'warn' : 'info')))) : null,
    access.scopes ? el('div', { className: 'stack tight' }, text('h3', 'Token scopes'), access.scopes.length ? el('div', { className: 'pill-row' }, ...access.scopes.map((scope) => pill(scope, 'info'))) : text('p', 'None', 'muted small')) : null,
    access.needsReconnect
      ? notice(el('div', { className: 'stack tight' }, text('span', access.note), el('div', {}, reconnectButton(account, 'Reconnect with GitHub'))))
      : access.note ? text('p', access.note, 'muted small') : null,
    el('div', { className: 'stack tight' },
      text('h3', all ? 'Repos it can reach now' : 'Repos it can reach'),
      access.repos.length
        ? el('div', { className: 'access-list' }, el('table', {}, el('tbody', {}, ...access.repos.map((repo) => el('tr', {},
          el('td', { className: 'mono small' }, repo.name),
          el('td', { className: 'num' }, repo.access ? text('span', repo.access, 'badge') : text('span', '', 'muted')))))))
        : text('p', 'None. Give this account access to a repo first.', 'muted small'),
      access.more ? text('p', 'Showing the first 100.', 'muted small') : null),
    access.manageUrl ? el('div', {}, externalLink(access.manageUrl, `Change access on ${host}`)) : null,
  ];
}

function cloudAccessView(account, access) {
  const cloud = CLOUD_NAMES[account.kind];
  const checks = access.live?.checks ?? [];
  const extra = checks.filter((check) => check.allowed && UNNEEDED.has(check.action));
  const checkList = (title, items, tone) => el('div', { className: 'stack tight' }, text('h3', title),
    items.length ? el('div', { className: 'pill-row' }, ...items.map((check) => pill(check.action, tone))) : text('p', 'None', 'muted small'));
  return [
    el('div', { className: 'access-facts' },
      accessFact('Used by', access.repos.length ? `${access.repos.length} project${access.repos.length === 1 ? '' : 's'}` : 'No project yet'),
      accessFact('Keys stored', 'None')),
    el('div', { className: 'stack tight' },
      text('h3', 'What the setup file grants'),
      el('ul', { className: 'security-list' }, ...access.grants.map(([title, body]) => el('li', {}, icon('key', 16), el('div', {}, text('strong', title), text('div', body, 'muted')))))),
    el('div', { className: 'stack tight' },
      text('h3', 'Who can use it'),
      text('p', access.repos.length
        ? `Only CI runs from ${access.repos.join(', ')}. Each project gets its own ${account.kind === 'aws' ? 'role' : 'service account'}, and each run gets credentials that expire within an hour.`
        : 'Nobody yet. Access is created per project when you run its setup file.', 'muted small')),
    access.live
      ? el('div', { className: 'stack' },
        text('p', `Last checked live ${ago(access.live.at)} by a verify run in ${access.live.repo}, using ${account.kind === 'aws' ? 'the AWS IAM policy simulator' : 'Google Cloud testIamPermissions'}.`, 'muted small'),
        extra.length ? notice(`This ${cloud} identity can do more than Cloudhop needs: ${extra.map((check) => check.action).join(', ')}. Check the policies attached to it in ${cloud}.`) : null,
        el('div', { className: 'grid grid-2' },
          checkList('Allowed', checks.filter((check) => check.allowed), extra.length ? 'warn' : 'ok'),
          checkList('Denied', checks.filter((check) => !check.allowed), '')))
      : notice(`Not checked live yet. Run "Check connection" on a project that uses this account: the run asks ${cloud} which actions its ${account.kind === 'aws' ? 'role' : 'service account'} may do, and the answer shows here.`, 'info'),
  ];
}

function mcpAccessView(account, access) {
  const offered = access.scopes.filter((scope) => scope.offered).length;
  return [
    el('div', { className: 'access-facts' }, accessFact('Tools', String(access.scopes.length)), accessFact('Offered to the agent', String(offered))),
    notice(access.note, 'info'),
    el('div', { className: 'access-list' }, el('table', {}, el('tbody', {}, ...access.scopes.map((scope) => el('tr', {},
      el('td', {}, scope.name), el('td', { className: 'num' }, pill(scope.offered ? 'Read-only, offered' : 'Not offered', scope.offered ? 'ok' : '')))))))];
}

function platformAccessView(account, access) {
  const name = KIND_NAMES[account.kind];
  const secret = account.kind === 'firebase' ? 'key' : 'token';
  return [
    el('div', { className: 'access-facts' },
      accessFact('Reaches', `${access.scopes.length} ${access.scopes.length === 1 ? 'place' : 'places'}`),
      accessFact(secret === 'key' ? 'Key' : 'Token', access.expires ? `Expires ${new Date(access.expires).toLocaleDateString([], { year: 'numeric', month: 'short', day: 'numeric' })}` : secret === 'key' ? 'Does not expire; rotate it in Google Cloud' : 'No expiry reported')),
    notice(BACKEND_KINDS.includes(account.kind) ? `Cloudhop uses this ${secret} only to list the ${name} projects your apps call. Sites never move to ${name}.` : `Platform projects use this token to find sites built from your repos and to move them to ${name}. Every move is planned first and needs your approval.`, 'info'),
    el('div', { className: 'stack tight' },
      text('h3', `What the ${secret} reaches`),
      access.scopes.length
        ? el('div', { className: 'access-list' }, el('table', {}, el('tbody', {}, ...access.scopes.map((scope) => el('tr', {},
          el('td', {}, scope.name), el('td', { className: 'num' }, text('span', scope.detail, 'badge')))))))
        : text('p', 'Nothing reported.', 'muted small')),
    access.note ? text('p', access.note, 'muted small') : null,
    el('div', {}, externalLink(access.manageUrl, secret === 'key' ? 'Manage service account keys in Google Cloud' : `Manage tokens on ${name}`)),
  ];
}

function showAccess(account) {
  const body = el('div', { className: 'stack', ariaBusy: 'true' }, el('p', { className: 'muted' }, `Asking ${HOST_OF_KIND[account.kind] ?? CLOUD_NAMES[account.kind]}…`), skelRows(4, 2));
  const close = el('button', { type: 'button', className: 'plain small', ariaLabel: 'Close', onclick: () => dialog.close() }, icon('x', 18));
  const dialog = el('dialog', { className: 'wide' }, el('div', { className: 'stack' },
    el('div', { className: 'row' }, el('div', { className: 'icon-box brand-box' }, brandLogo(account.kind, 22) ?? icon('shield', 18)),
      el('div', { className: 'grow' }, text('h2', 'What Cloudhop can reach'), text('p', `${account.label} · ${KIND_NAMES[account.kind]}`, 'muted small')), close),
    body));
  dialog.addEventListener('close', () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
  api(`/accounts/${account.id}/access`)
    .finally(() => body.removeAttribute('aria-busy'))
    .then((access) => body.replaceChildren(...(access.kind === 'cloud' ? cloudAccessView(account, access) : access.kind === 'mcp' ? mcpAccessView(account, access) : access.kind === 'platform' ? platformAccessView(account, access) : codeAccessView(account, access)).filter(Boolean)))
    .catch((error) => body.replaceChildren(notice(error.message)));
}

// One form per account type. Secrets are sent once, checked against the provider, then stored encrypted.
function accountForm(kind, rows, saveLabel, saved) {
  const inputs = {};
  const fields = rows.map(([key, label, props, hint]) => {
    const [wrapper, input] = field(label, { required: true, spellcheck: false, autocomplete: 'off', ...props }, hint);
    inputs[key] = input;
    return wrapper;
  });
  const submit = el('button', {}, saveLabel);
  const form = el('form', { className: 'stack sub-form' }, el('div', { className: 'fields' }, fields), el('div', {}, submit));
  form.onsubmit = action(submit, async () => {
    const body = Object.fromEntries(Object.entries(inputs).map(([key, input]) => [key, input.type === 'password' ? input.value : input.value.trim()]));
    await api('/accounts', { method: 'POST', body: { kind, ...body } });
    form.closest('dialog')?.close();
    showToast(saved, 'info');
    await renderAccounts();
  });
  return form;
}

// Account types in the add dialog: [key, name, icon, one line].
const ACCOUNT_TYPES = {
  code: [['github', 'GitHub', 'github', 'App or token'], ['gitlab', 'GitLab', 'folder', 'gitlab.com token'], ['bitbucket', 'Bitbucket', 'folder', 'Atlassian API token'], ['azure', 'Azure DevOps', 'folder', 'Organization token']],
  cloud: [['aws', 'AWS', 'cloud', 'Account number, no keys'], ['gcp', 'GCP', 'cloud', 'Project id, no keys'],
    ['azurecloud', 'Azure', 'cloud', '', true], ['digitalocean', 'DigitalOcean', 'cloud', 'Region · token stays in your CI'], ['hetzner', 'Hetzner', 'cloud', 'Location · token stays in your CI'],
    ['hostinger', 'Hostinger', 'cloud', 'Your VPS over SSH, no token']],
  platform: [['render', 'Render', 'cloud', 'API key · sites move here'], ['vercel', 'Vercel', 'cloud', 'Access token · sites move here'], ['cloudflare', 'Cloudflare', 'cloud', 'API token · sites move here'],
    ['netlify', 'Netlify', 'cloud', 'Access token · sites move here'], ['koyeb', 'Koyeb', 'cloud', 'API token · apps move here'], ['railway', 'Railway', 'cloud', 'Account token · apps move here'],
    ['heroku', 'Heroku', 'cloud', 'API key · apps move here'], ['flyio', 'Fly.io', 'cloud', 'Org token · apps move here'], ['northflank', 'Northflank', 'cloud', 'API token · apps move here'],
    ['do_apps', 'DigitalOcean Apps', 'cloud', 'Scoped token · sites move here'], ['coolify', 'Coolify', 'cloud', 'Your Coolify · apps move here'],
    ['convex', 'Convex', 'bolt', 'Team token · backend projects'], ['supabase', 'Supabase', 'bolt', 'Access token · backend projects'],
    ['firebase', 'Firebase', 'bolt', 'Service account key · backend projects']],
  ai: LLMS.map(([key, name]) => [key, name, 'bolt', 'Your key for the agent']),
  mcp: [['mcp', 'MCP server', 'bolt', 'Read-only tools for the agent']],
};

function platformPane(kind, name, hint, tokenUrl, use = `Platform projects use this token to find sites built from your repos and to move them to ${name}.`, secret = 'token', secretLabel = 'API token') {
  return el('div', { className: 'stack' },
    notice(`${use} It is checked with ${name}, stored encrypted and never shown again.`, 'info'),
    el('div', {}, externalLink(tokenUrl, `Create a ${name} ${secret}`)),
    accountForm(kind, [['label', 'Name', { placeholder: 'Sandbox', required: false }], ['token', secretLabel, { type: 'password' }, hint]], `Save ${name} account`, `${name} account saved, ${secret} encrypted.`));
}

function llmPane(kind, name, keysUrl) {
  const model = ['model', 'Model', { autocomplete: 'off', spellcheck: false }, `Model id exactly as ${name} lists it. It must support tool calling.`];
  return el('div', { className: 'stack' },
    notice(`The agent uses this key instead of Cloudhop's, so its requests bill to your ${name} account and your repo files and failed logs go to ${name}. The key is checked with ${name}, stored encrypted and never shown again. A new key replaces any earlier agent key.`, 'info'),
    el('div', {}, externalLink(keysUrl, `Create a ${name} key`)),
    accountForm(kind, [['token', 'API key', { type: 'password' }], ...(kind === 'anthropic' ? [] : [model])], 'Save key', `${name} key saved, encrypted.`));
}

function addAccountDialog() {
  const token = (hint) => ['token', 'Access token', { type: 'password' }, hint];
  const panes = {
    github: el('div', { className: 'stack' },
      el('div', { className: 'stack sub-form' },
        el('div', { className: 'row' }, el('div', { className: 'icon-box ok' }, icon('github', 18)), el('div', { className: 'grow' }, text('h3', 'GitHub App, recommended'), text('p', 'Pick repos on GitHub. Cloudhop keeps only an installation id and gets a fresh 1-hour token each time.', 'muted small'))),
        methods.githubApp
          ? el('div', {}, el('button', { type: 'button', className: 'github', onclick: () => { location.href = '/api/github/install'; } }, icon('github', 16), 'Install on GitHub'))
          : notice('The GitHub App is not configured on the backend yet. docs/setup.md explains the settings.', 'info')),
      text('h3', 'Or a personal token, for testing'),
      accountForm('github_token', [token('Fine-grained, limited to your repos, with read and write on Contents, Pull requests, Actions and Workflows (and Pages, for moves to GitHub Pages).')], 'Save GitHub token', 'GitHub token saved, encrypted.')),
    gitlab: el('div', { className: 'stack' },
      notice('Deploys run in GitLab CI on your default branch. Clouds trust only that project and branch.', 'info'),
      accountForm('gitlab_token', [token('gitlab.com personal or group access token with the api scope.')], 'Save GitLab account', 'GitLab account saved, token encrypted.')),
    bitbucket: el('div', { className: 'stack' },
      notice('Deploys run in Bitbucket Pipelines. Clouds trust only that repository.', 'info'),
      accountForm('bitbucket_token', [
        ['email', 'Atlassian account email', { type: 'email', autocomplete: 'email' }],
        token('API token with read and write on repositories, pull requests and pipelines. App passwords stop working in June 2026.'),
      ], 'Save Bitbucket account', 'Bitbucket account saved, token encrypted.')),
    azure: el('div', { className: 'stack' },
      notice('Deploys run in Azure Pipelines. You also create one service connection per project, as the setup steps explain.', 'info'),
      accountForm('azure_token', [
        ['organization', 'Organization', { placeholder: 'contoso' }, 'The name in dev.azure.com/<organization>.'],
        token('Personal access token with Code (read and write) and Build (read and execute).'),
      ], 'Save Azure DevOps account', 'Azure DevOps account saved, token encrypted.')),
    aws: el('div', { className: 'stack' },
      notice('Only the account number and region are saved. Access comes from a role you create with a file Cloudhop gives you per project, trusted by your CI.', 'info'),
      accountForm('aws', [['label', 'Name', { placeholder: 'Sandbox', required: false }], ['accountId', 'Account ID', { placeholder: '123456789012', inputMode: 'numeric' }], ['region', 'Default region', { value: 'us-east-1' }]], 'Save AWS account', 'AWS account saved. Connect it to a project in its Setup tab.')),
    gcp: el('div', { className: 'stack' },
      notice('Only project details are saved. Access comes from Workload Identity Federation, set up by a script Cloudhop gives you per project.', 'info'),
      accountForm('gcp', [['label', 'Name', { placeholder: 'Sandbox', required: false }], ['projectId', 'Project ID', { placeholder: 'my-project' }], ['projectNumber', 'Project number', { inputMode: 'numeric' }], ['region', 'Default region', { value: 'us-central1' }]], 'Save GCP account', 'GCP account saved. Connect it to a project in its Setup tab.')),
    digitalocean: el('div', { className: 'stack' },
      notice('Only the region is saved. DigitalOcean has no keyless sign-in for CI, so a scoped API token and an SSH key live in your CI secrets; the setup steps say which.', 'info'),
      accountForm('digitalocean', [['label', 'Name', { placeholder: 'Sandbox', required: false }], ['region', 'Region', { value: 'nyc3' }, 'A region slug such as nyc3, ams3 or blr1.']], 'Save DigitalOcean account', 'DigitalOcean account saved. Connect it to a project in its Setup tab.')),
    hetzner: el('div', { className: 'stack' },
      notice('Only the location is saved. Hetzner has no keyless sign-in for CI, so a project API token and an SSH key live in your CI secrets; the setup steps say which.', 'info'),
      accountForm('hetzner', [['label', 'Name', { placeholder: 'Sandbox', required: false }], ['region', 'Location', { value: 'fsn1' }, 'fsn1, nbg1, hel1, ash, hil or sin.'],
        ['serverType', 'Server type', { required: false, placeholder: 'Cheapest current x86' }, 'Leave empty to use the cheapest x86 type Hetzner offers there.']], 'Save Hetzner account', 'Hetzner account saved. Connect it to a project in its Setup tab.')),
    hostinger: el('div', { className: 'stack' },
      notice("For a Hostinger VPS you already have. Cloudhop signs in over SSH with a key you keep in your CI secrets. Hostinger's API tokens act as you with no limits, and making a server is a purchase, so Cloudhop never buys, cancels or deletes servers.", 'info'),
      accountForm('hostinger', [['label', 'Name', { placeholder: 'My VPS', required: false }], ['host', 'Server IPv4 address', { placeholder: '203.0.113.50', inputMode: 'decimal' }, 'The VPS IPv4 address from hPanel. The site gets an https address built from it.'],
        ['user', 'User', { value: 'root' }, 'Root, or a user with passwordless sudo.']], 'Save Hostinger server', 'Hostinger server saved. Connect it to a project in its Setup tab.')),
    render: platformPane('render', 'Render', 'API key from Account settings, API keys. Render keys have full access to your workspaces, so use a separate account for testing.', 'https://dashboard.render.com/u/settings#api-keys'),
    vercel: platformPane('vercel', 'Vercel', 'Access token from Account settings, Tokens. Limit it to one team and set an expiry date.', 'https://vercel.com/account/settings/tokens'),
    netlify: platformPane('netlify', 'Netlify', 'Personal access token from User settings, Applications. Set an expiry date. Cloudhop uses the first team it reaches.', 'https://app.netlify.com/user/applications#personal-access-tokens'),
    koyeb: platformPane('koyeb', 'Koyeb', 'API token from Organization settings, API. It acts for the whole organization, so use a separate one while testing.', 'https://app.koyeb.com/user/settings/api'),
    railway: platformPane('railway', 'Railway', 'Account token from Account settings, Tokens (a workspace token cannot identify you). Each move creates a new Railway project.', 'https://railway.com/account/tokens'),
    flyio: platformPane('flyio', 'Fly.io', 'Organization token (fly tokens create org) with an expiry. Deploys run in GitHub Actions with a separate deploy token for each app.', 'https://fly.io/dashboard/personal/tokens'),
    northflank: platformPane('northflank', 'Northflank', 'API token from Team settings, API, with a role limited to Projects and Services. Each move creates a new Northflank project.', 'https://app.northflank.com/s/account/settings/api/tokens'),
    do_apps: platformPane('do_apps', 'DigitalOcean App Platform', 'Custom-scoped token with only the app scopes (create, read, update). Static sites are free there.', 'https://cloud.digitalocean.com/account/api/tokens'),
    coolify: el('div', { className: 'stack' },
      notice('For your own Coolify, self-hosted or Coolify Cloud. Cloudhop calls its API at the address you give, which must be a public https address. The token is checked, stored encrypted and never shown again.', 'info'),
      accountForm('coolify', [['label', 'Name', { placeholder: 'Home server', required: false }], ['url', 'Coolify address', { placeholder: 'https://coolify.example.com', inputMode: 'url', spellcheck: false }, 'The address you open Coolify at.'],
        ['token', 'API token', { type: 'password' }, 'From Keys & Tokens, API tokens, with read and write (not root). Enable the API in Settings first.']], 'Save Coolify account', 'Coolify account saved, token encrypted.')),
    convex: platformPane('convex', 'Convex', 'Team access token from Team settings, Access tokens. It can change every project in the team, so use a separate team while testing.', 'https://dashboard.convex.dev/team/settings/access-tokens',
      'Cloudhop lists the Convex projects your apps call. The backend stays on Convex when a site moves; a build that runs convex deploy needs its CONVEX_DEPLOY_KEY as a secret on the new host.'),
    supabase: platformPane('supabase', 'Supabase', 'Personal access token from Account, Access tokens, with an expiry date. It acts as you in every organization.', 'https://supabase.com/dashboard/account/tokens',
      'Cloudhop lists the Supabase projects your apps call. The backend stays on Supabase when a site moves; copy its URL and anon key, never the service_role key, to public variables.'),
    firebase: platformPane('firebase', 'Firebase', 'Paste the whole JSON key of a service account that has only the Firebase Viewer role (IAM & Admin, Service accounts, Keys, Add key, JSON). It reaches every project where it has that role, read-only.', 'https://console.cloud.google.com/iam-admin/serviceaccounts',
      'Cloudhop lists the Firebase projects your apps call, read-only. The backend stays on Firebase when a site moves: the web app config (apiKey, authDomain, projectId) is public and moves as plain variables, and the new domain goes in Authentication, Authorized domains. A service account key is never public; keep it out of site builds.', 'service account key', 'Service account key (JSON)'),
    heroku: platformPane('heroku', 'Heroku', 'API key from Account settings, or an authorization from Applications with an expiry date. Heroku has no free dynos.', 'https://dashboard.heroku.com/account/applications'),
    cloudflare: platformPane('cloudflare', 'Cloudflare', 'API token from My Profile, API Tokens, with Cloudflare Pages Edit (and Zone DNS Read for domain checks). Limit it to one account and set an expiry date.', 'https://dash.cloudflare.com/profile/api-tokens'),
    ...Object.fromEntries(LLMS.map(([key, name, url]) => [key, llmPane(key, name, url)])),
    mcp: el('div', { className: 'stack' },
      notice('The agent may call only tools the server marks read-only, and treats their answers as data. Cloudhop checks the server answers before saving. Use a public https address.', 'info'),
      accountForm('mcp', [['label', 'Name', { placeholder: 'Team runbook', required: false }], ['url', 'Server address', { placeholder: 'https://mcp.example.com/mcp', inputMode: 'url' }, 'Its Streamable HTTP endpoint.'],
        ['token', 'Bearer token', { type: 'password', required: false }, 'Only if the server needs one. Stored encrypted.']], 'Save MCP server', 'MCP server saved. The agent can use its read-only tools.')),
  };
  const names = Object.fromEntries([...ACCOUNT_TYPES.code, ...ACCOUNT_TYPES.cloud, ...ACCOUNT_TYPES.platform, ...ACCOUNT_TYPES.ai, ...ACCOUNT_TYPES.mcp].map(([key, name]) => [key, name]));
  const dialog = el('dialog', { className: 'wide' });
  const close = () => el('button', { type: 'button', className: 'plain small', ariaLabel: 'Close', onclick: () => dialog.close() }, icon('x', 18));
  const tiles = (types) => el('div', { className: 'type-grid' }, ...types.map(([key, name, iconName, line, soon]) => el('button', soon
    ? { type: 'button', className: 'type-tile soon', disabled: true, title: `${name}: coming soon`, ariaLabel: `${name}, coming soon` }
    : { type: 'button', className: 'type-tile', onclick: () => show(key) },
  el('div', { className: 'icon-box brand-box' }, brandLogo(key, 22) ?? icon(iconName, 18)), text('strong', name), soon ? text('span', 'Coming soon', 'soon-badge') : text('span', line, 'muted small'))));
  const choose = () => dialog.replaceChildren(el('div', { className: 'stack' },
    el('div', { className: 'row' }, text('h2', 'Add an account', 'grow'), close()),
    text('p', 'Code hosts hold your repos. Clouds run your apps. Connect each once, then use it in any project.', 'muted'),
    text('h3', 'Code hosts'), tiles(ACCOUNT_TYPES.code),
    text('h3', 'Clouds'), tiles(ACCOUNT_TYPES.cloud),
    text('h3', 'Hosting platforms'), text('p', 'Sites can move between Vercel, Cloudflare Pages and Render.', 'muted small'), tiles(ACCOUNT_TYPES.platform),
    text('h3', 'AI agent'), text('p', 'Optional. Without a key of your own, the agent runs on Cloudhop.', 'muted small'), tiles(ACCOUNT_TYPES.ai),
    text('h3', 'MCP servers'), text('p', 'Optional. Gives the agent read-only tools from your own MCP servers.', 'muted small'), tiles(ACCOUNT_TYPES.mcp)));
  const show = (key) => dialog.replaceChildren(el('div', { className: 'stack' },
    el('div', { className: 'row' }, el('button', { type: 'button', className: 'plain small', ariaLabel: 'Back to account types', onclick: choose }, icon('undo', 16)), text('h2', `Add ${names[key]}`, 'grow'), close()),
    panes[key]));
  // Forget "?add=" once closed, so a reload does not reopen it.
  dialog.addEventListener('close', () => { if (location.hash.includes('?add')) history.replaceState(null, '', '#/accounts'); });
  return { node: dialog, open(key) { if (panes[key]) show(key); else choose(); dialog.showModal(); } };
}

function securityCard() {
  const item = (title, body) => el('li', {}, icon('lock', 16), el('div', {}, text('strong', title), text('div', body, 'muted')));
  return el('section', { className: 'card' }, cardHead('How Cloudhop keeps access safe', 'Same patterns as major hosting platforms.'),
    el('ul', { className: 'security-list' },
      item('No cloud keys', 'Deploys run in your own CI (GitHub Actions, GitLab CI, Bitbucket Pipelines or Azure Pipelines) with short-lived OIDC credentials, trusted only for your repo.'),
      item('Short-lived GitHub tokens', 'The GitHub App gives Cloudhop a token that expires within an hour, scoped to the repos you picked.'),
      item('Encrypted at rest', 'Personal tokens are AES-GCM encrypted with a server secret and bound to their record.'),
      item('Session cookie, not stored tokens', 'Sign-in sets an HttpOnly cookie that page scripts cannot read. Only its hash is stored.'),
      item('Approval before every change', 'Nothing deploys, moves or deletes without your approval in this dashboard.')));
}

// [title, what the group is for, account kinds, add dialog section]
const ACCOUNT_GROUPS = [
  ['Code hosts', 'Where your repos live; deploys run in their CI.', CODE_KINDS, 'code'],
  ['Clouds', 'Servers Cloudhop builds in your own cloud accounts.', CLOUDS, 'cloud'],
  ['Hosting platforms', 'Platforms Cloudhop finds sites on and moves them to, and backends your apps call.', PLATFORM_KINDS, 'platform'],
  ['AI keys', 'Your own key for the agent, used instead of Cloudhop\'s.', LLMS.map(([key]) => key), 'ai'],
  ['MCP servers', 'Outside tools the agent may read from, such as runbooks or monitoring.', ['mcp'], 'mcp'],
];
const ACCOUNT_EMPTY = { code: 'Connect GitHub, GitLab, Bitbucket or Azure DevOps to start a project.', cloud: 'Add a cloud to deploy a server.', platform: 'Add a platform to find or move a site.', ai: 'Optional: without one the agent uses Cloudhop\'s key.', mcp: 'Optional: add a server so the agent can look things up in your own tools.' };

async function renderAccounts(query = '') {
  const onPage = navLive();
  const { accounts, methods: available } = await api('/accounts');
  if (!onPage()) return;
  methods = { ...methods, ...available };
  currentProject = null;
  const params = new URLSearchParams(query);
  const adder = addAccountDialog();
  setPage('accounts',
    pageHead({ title: 'Accounts', subtitle: text('p', 'Code hosts and clouds your projects deploy with.', 'muted'), actions: [el('button', { onclick: () => adder.open() }, icon('plus', 16), 'Add account')] }),
    params.get('install') === 'denied' ? notice('That GitHub App installation is not visible to your GitHub account, so it was not added or updated.') : null,
    params.get('install') === 'updated' ? notice('GitHub App reconnected. Cloudhop saved the repos you can reach through it.', 'good') : null,
    params.get('install') === 'added' ? notice('GitHub App added.', 'good') : null,
    accounts.some((account) => account.needsReconnect)
      ? notice('A GitHub App account needs reconnecting before it can be used. Cloudhop now records which repos you can reach through an installation, and this one was added before that. Choose Reconnect next to it.')
      : null,
    // Grouped by what each kind of account is for, each group with its own count and, when empty, the way to fill it.
    accounts.length ? ACCOUNT_GROUPS.map(([title, why, kinds, addKey]) => {
      const mine = accounts.filter((account) => kinds.includes(account.kind));
      return el('section', { className: 'card flush' },
        cardHead(title, mine.length ? `${mine.length} connected. ${why}` : why,
          el('button', { className: 'ghost small', onclick: () => adder.open(addKey) }, icon('plus', 14), 'Add')),
        mine.length ? accountsTable(mine, (key) => adder.open(key)) : el('div', { className: 'empty slim' }, text('p', `None yet. ${ACCOUNT_EMPTY[addKey]}`, 'muted small')));
    }) : el('section', { className: 'card flush' }, accountsTable(accounts, (key) => adder.open(key))),
    securityCard(),
    adder.node);
  if (params.has('add')) adder.open(params.get('add'));
}

/* Profile */

function describeAgent(agent) {
  if (!agent) return 'Unknown device';
  const browser = /Edg\//.test(agent) ? 'Edge' : /Chrome\//.test(agent) ? 'Chrome' : /Firefox\//.test(agent) ? 'Firefox' : /Safari\//.test(agent) ? 'Safari' : /curl/i.test(agent) ? 'Command line' : 'Browser';
  const system = /Windows/.test(agent) ? 'Windows' : /iPhone|iPad/.test(agent) ? 'iOS' : /Mac OS X/.test(agent) ? 'macOS' : /Android/.test(agent) ? 'Android' : /Linux/.test(agent) ? 'Linux' : '';
  return system ? `${browser} on ${system}` : browser;
}

// AI assistants connect over MCP with a personal token. They read and propose; approving stays here.
function mcpCard({ tokens, url }) {
  const shown = el('div', { className: 'stack' });
  const [nameLabel, nameInput] = field('Name', { required: true, maxLength: 60, placeholder: 'Claude Desktop', autocomplete: 'off' }, 'The assistant that will use it, so you know which to revoke.');
  const create = el('button', {}, icon('plus', 15), 'Create token');
  const form = el('form', { className: 'row mcp-new' }, el('div', { className: 'grow' }, nameLabel), create);
  const snippet = (label, value) => el('div', { className: 'stack tight' }, text('div', label, 'muted small'), el('div', { className: 'row copy-row' }, text('code', value, 'grow mono'), copyButton(value)));
  form.onsubmit = action(create, async () => {
    const made = await api('/profile/mcp-tokens', { method: 'POST', body: { name: nameInput.value } });
    shown.replaceChildren(
      notice('Copy the token now. Cloudhop stores only its hash and cannot show it again.', 'info'),
      snippet('Token', made.token),
      snippet('Claude Code', `claude mcp add --transport http cloudhop ${made.url} --header "Authorization: Bearer ${made.token}"`),
      snippet('Claude Desktop, Cursor and other clients (JSON)', JSON.stringify({ mcpServers: { cloudhop: { type: 'http', url: made.url, headers: { Authorization: `Bearer ${made.token}` } } } })));
    nameInput.value = '';
    list.replaceChildren(...rows((await api('/profile/mcp-tokens')).tokens));
  });
  const rows = (items) => items.length ? items.map((token) => {
    const revoke = el('button', { className: 'ghost small' }, icon('trash', 14), 'Revoke');
    revoke.onclick = action(revoke, async () => {
      await api(`/profile/mcp-tokens/${token.id}`, { method: 'DELETE' });
      showToast(`Revoked ${token.name}. It stops working at once.`, 'info');
      list.replaceChildren(...rows((await api('/profile/mcp-tokens')).tokens));
    });
    return el('tr', {}, el('td', {}, text('strong', token.name)), el('td', { className: 'muted hide-sm' }, ago(token.createdAt)),
      el('td', { className: 'muted' }, token.lastUsedAt ? `Used ${ago(token.lastUsedAt)}` : 'Never used'), el('td', { style: 'text-align:right' }, revoke));
  }) : [el('tr', {}, el('td', { colSpan: 4, className: 'muted small' }, 'No tokens yet.'))];
  const list = el('tbody', {}, ...rows(tokens));
  return el('section', { className: 'card stack' },
    cardHead('AI assistants (MCP)', `Connect Claude, Cursor or another MCP client to ${url}. It can read your projects, status and activity, and propose deploys, switches and moves.`),
    notice('Assistants never approve or run anything. Each proposal comes back as a link that opens here, where you approve it.', 'info'),
    form, shown,
    el('div', { className: 'table-wrap' }, el('table', {}, el('thead', {}, el('tr', {}, text('th', 'Token'), text('th', 'Created', 'hide-sm'), text('th', 'Last used'), text('th', ''))), list)));
}

async function renderProfile() {
  const onPage = navLive();
  const [{ user: me, counts, sessions }, mcp] = await Promise.all([api('/profile'), api('/profile/mcp-tokens')]);
  if (!onPage()) return;
  currentProject = null;
  const since = new Date(me.createdAt).toLocaleDateString([], { year: 'numeric', month: 'long', day: 'numeric' });

  const head = el('section', { className: 'card profile-head' },
    avatar(me, 72),
    el('div', { className: 'stack tight grow' },
      text('h2', me.name || me.login, 'profile-name'),
      text('p', `@${me.login}${me.email ? ' · ' + me.email : ''}`, 'muted'),
      el('div', { className: 'row' }, me.viaGithub ? pill('Signed in with GitHub', 'ok') : pill('Local admin, for testing', 'warn'), text('span', `Member since ${since}`, 'muted small'))),
    me.viaGithub ? el('button', { className: 'ghost', onclick: () => window.open(`https://github.com/${encodeURIComponent(me.login)}`, '_blank', 'noopener') }, icon('github', 15), 'GitHub profile') : null);

  const [nameLabel, nameInput] = field('Display name', { required: true, value: me.name ?? '', maxLength: 80, autocomplete: 'name' });
  const [emailLabel, emailInput] = field('Email', { type: 'email', value: me.email ?? '', maxLength: 254, autocomplete: 'email' }, 'Optional. Cloudhop does not send alerts yet: outages and failed runs show in each project\'s activity.');
  const save = el('button', {}, 'Save changes');
  const details = el('form', { className: 'card stack' }, cardHead('Your details', me.viaGithub ? 'Your GitHub username and picture update each time you sign in.' : null), el('div', { className: 'fields' }, nameLabel, emailLabel), el('div', {}, save));
  details.onsubmit = action(save, async () => {
    await api('/profile', { method: 'PATCH', body: { name: nameInput.value, email: emailInput.value } });
    user = (await api('/auth/me')).user;
    showToast('Profile saved.', 'info');
    await renderProfile();
  });

  const others = sessions.filter((session) => !session.current).length;
  const endOthers = el('button', { className: 'ghost small' }, icon('logout', 14), 'Sign out other sessions');
  endOthers.disabled = others === 0;
  endOthers.onclick = action(endOthers, async () => {
    await api('/profile/sessions', { method: 'DELETE' });
    showToast('Signed out of every other session.', 'info');
    await renderProfile();
  });
  const sessionsCard = el('section', { className: 'card flush' },
    cardHead('Where you are signed in', `${sessions.length} active session${sessions.length === 1 ? '' : 's'}. Each lasts 7 days.`, endOthers),
    el('div', { className: 'table-wrap' }, el('table', {},
      el('thead', {}, el('tr', {}, text('th', 'Device'), text('th', 'Signed in'), text('th', 'Expires', 'hide-sm'))),
      el('tbody', {}, ...sessions.map((session) => el('tr', {},
        el('td', {}, el('div', { className: 'row' }, icon('monitor', 16), text('span', describeAgent(session.agent)), session.current ? pill('This device', 'ok') : null)),
        el('td', { className: 'muted' }, ago(session.createdAt)),
        el('td', { className: 'muted hide-sm' }, new Date(session.expiresAt).toLocaleDateString())))))));

  const [confirmLabel, confirmInput] = field(`Type ${me.login} to confirm`, { autocomplete: 'off', spellcheck: false });
  const remove = el('button', { className: 'danger' }, icon('trash', 15), 'Delete my account');
  remove.disabled = true;
  confirmInput.oninput = () => { remove.disabled = confirmInput.value !== me.login; };
  remove.onclick = action(remove, async () => {
    await api('/profile', { method: 'DELETE', body: { confirm: confirmInput.value } });
    user = null;
    history.replaceState(null, '', location.pathname);
    renderGate();
  });
  const danger = el('section', { className: 'card stack danger-zone' },
    cardHead('Delete account', 'Removes your profile, projects, saved accounts, history and sessions from Cloudhop.'),
    notice('Servers already running in your clouds and files in your repos are not touched. Destroy them from each project first if you want them gone.'),
    el('div', { className: 'fields' }, confirmLabel), el('div', {}, remove));

  setPage('profile',
    pageHead({ crumbs: [['Home', '#/'], ['Profile']], title: 'Your profile', subtitle: text('p', 'How you sign in, and what Cloudhop keeps about you.', 'muted') }),
    head,
    el('div', { className: 'grid grid-4' },
      kpi('folder', 'Projects', String(counts.projects), el('a', { href: '#/projects', className: 'kpi-foot' }, 'View projects')),
      kpi('users', 'Connected accounts', String(counts.accounts), el('a', { href: '#/accounts', className: 'kpi-foot' }, 'Manage accounts')),
      kpi('monitor', 'Active sessions', String(sessions.length), text('div', others ? `${others} on other devices` : 'Only this device', 'kpi-foot')),
      kpi('shield', 'Sign-in method', me.viaGithub ? 'GitHub' : 'Admin token', text('div', 'No password stored', 'kpi-foot'))),
    el('div', { className: 'grid grid-main' }, details, securityCard()),
    mcpCard(mcp),
    sessionsCard,
    danger);
}

/* Projects */

// Repo picker: a list of every repo the account can reach, open as soon as the field has focus,
// filtered as you type, and usable with arrow keys, Enter and Escape (ARIA combobox pattern).
function repoPicker(input) {
  const list = el('ul', { className: 'combo-list', id: 'repo-list', role: 'listbox', ariaLabel: 'Repositories' });
  list.hidden = true;
  input.setAttribute('role', 'combobox');
  input.setAttribute('aria-controls', 'repo-list');
  input.setAttribute('aria-autocomplete', 'list');
  input.setAttribute('aria-expanded', 'false');
  let repos = [];
  let status = 'loading';
  let shown = [];
  let active = -1;

  const note = (message) => el('li', { className: 'combo-note', role: 'presentation' }, message);
  const render = () => {
    // After a pick the field holds a full repo name: show every repo again, so changing it is one click.
    const typed = input.value.trim().toLowerCase();
    const query = repos.some((name) => name.toLowerCase() === typed) ? '' : typed;
    shown = repos.filter((name) => name.toLowerCase().includes(query));
    active = Math.min(active, shown.length - 1);
    if (status === 'loading') return list.replaceChildren(note('Loading repos this account can reach…'));
    if (status !== 'ready') return list.replaceChildren(note(status));
    if (!repos.length) return list.replaceChildren(note('This account reaches no repos yet. Give it access on the code host, then reopen this.'));
    if (!shown.length) return list.replaceChildren(note('No match. You can still paste a repo URL.'));
    list.replaceChildren(
      note(query ? `${shown.length} of ${repos.length} repos` : `${repos.length} ${repos.length === 1 ? 'repo' : 'repos'} this account can reach`),
      ...shown.slice(0, 100).map((name, index) => {
        const item = el('li', { role: 'option', id: `repo-option-${index}`, className: 'combo-option' }, icon('folder', 15), text('span', name));
        item.setAttribute('aria-selected', String(index === active));
        // mousedown, not click: keeps focus in the field so the list does not close first.
        item.addEventListener('mousedown', (event) => { event.preventDefault(); choose(name); });
        return item;
      }));
    if (active >= 0) {
      input.setAttribute('aria-activedescendant', `repo-option-${active}`);
      list.querySelector(`#repo-option-${active}`)?.scrollIntoView({ block: 'nearest' });
    } else input.removeAttribute('aria-activedescendant');
  };
  const open = () => { list.hidden = false; input.setAttribute('aria-expanded', 'true'); render(); };
  const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; input.removeAttribute('aria-activedescendant'); };
  const choose = (name) => { input.value = name; close(); input.dispatchEvent(new Event('change')); };

  input.addEventListener('focus', open);
  input.addEventListener('click', open);
  input.addEventListener('input', () => { active = -1; open(); });
  input.addEventListener('blur', close);
  input.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (list.hidden) open();
      const step = event.key === 'ArrowDown' ? 1 : -1;
      active = shown.length ? (active + step + shown.length) % shown.length : -1;
      render();
    } else if (event.key === 'Enter' && !list.hidden && active >= 0) {
      event.preventDefault();
      choose(shown[active]);
    } else if (event.key === 'Escape' && !list.hidden) {
      event.preventDefault(); // Closes the list, not the whole dialog.
      close();
    }
  });
  return {
    list,
    load(promise) {
      repos = [];
      status = 'loading';
      if (!list.hidden) render();
      promise
        .then((names) => { repos = names; status = 'ready'; })
        .catch((error) => { status = error.message || 'Could not load repos.'; })
        .finally(() => { if (!list.hidden) render(); });
    },
  };
}

async function newProjectDialog() {
  const { accounts } = await api('/accounts');
  const github = accounts.filter((account) => CODE_KINDS.includes(account.kind));
  const dialog = el('dialog');
  const close = el('button', { type: 'button', className: 'plain', ariaLabel: 'Close', onclick: () => dialog.close() }, icon('x'));
  const head = el('div', { className: 'dialog-head' }, el('div', { className: 'stack tight' }, text('h2', 'New project'), text('p', 'Pick a repo to deploy.', 'muted small')), close);
  if (!github.length) {
    dialog.append(el('div', { className: 'stack' }, head, notice('Connect GitHub, GitLab, Bitbucket or Azure DevOps first.', 'info'), el('div', {}, el('button', { type: 'button', onclick: () => { dialog.close(); location.hash = '#/accounts?add'; } }, 'Add a code host'))));
    return dialog;
  }
  const [accountLabel, accountSelect] = select('Code host account', github.map((account) => [account.id, `${account.label} (${KIND_NAMES[account.kind]})`]));
  const [repoLabel, repo] = field('Repository', { required: true, placeholder: 'owner/name', spellcheck: false, autocomplete: 'off', autofocus: true }, 'Pick one from the list, or paste a repo URL.');
  const setExample = () => { repo.placeholder = `Choose a repo, or type ${HOSTS[hostOfKind(github.find((account) => account.id === accountSelect.value).kind)].example}`; };
  setExample();
  const picker = repoPicker(repo);
  const loadRepos = () => picker.load(api(`/accounts/${accountSelect.value}/repos`).then((data) => data.repos));
  accountSelect.onchange = () => { setExample(); repo.value = ''; loadRepos(); };
  loadRepos();
  // Where should it run? A server in your cloud, or a hosting platform that builds from the repo.
  let kind = 'cloud';
  const kindChoice = (value, title, line, logos) => {
    const button = el('button', { type: 'button', className: 'kind-choice', onclick: () => { kind = value; for (const other of kinds) other.setAttribute('aria-pressed', String(other === button)); } },
      el('span', { className: 'kind-logos' }, ...logos.map((logo) => brandLogo(logo, 18))), text('strong', title), text('span', line, 'muted small'));
    button.setAttribute('aria-pressed', String(value === kind));
    return button;
  };
  const kinds = [
    kindChoice('cloud', 'Cloud server', 'AWS, GCP, DigitalOcean, Hetzner or your Hostinger VPS. Cloudhop sets up a server and a pipeline in your repo.', ['aws', 'gcp']),
    kindChoice('platform', 'Hosting platform', 'Vercel, Cloudflare Pages and more. No server; also for sites that already run there.', ['vercel', 'cloudflare']),
  ];
  const kindGroup = el('div', { className: 'stack tight' }, text('span', 'Where should it run?', 'label-text'), el('div', { className: 'kind-choices', role: 'group', ariaLabel: 'Where should it run?' }, ...kinds));
  const submit = el('button', {}, 'Create project');
  const form = el('form', { className: 'stack' }, head, accountLabel, el('div', { className: 'combo' }, repoLabel, picker.list), kindGroup, el('div', { className: 'row' }, submit));
  form.onsubmit = action(submit, async () => {
    const created = await api('/projects', { method: 'POST', body: { repo: repo.value, accountId: accountSelect.value, kind } });
    reportTokens.set(created.id, created.reportToken);
    projectsCache = [];
    dialog.close();
    location.hash = kind === 'platform' ? `#/p/${created.id}/hosting` : `#/p/${created.id}/setup`;
  });
  dialog.append(form);
  return dialog;
}

async function renderProjects(openNew) {
  const onPage = navLive();
  const { projects } = await api('/home');
  projectsCache = projects;
  const dialog = await newProjectDialog();
  if (!onPage()) return;
  currentProject = null;
  const filter = el('input', { placeholder: 'Filter projects', ariaLabel: 'Filter projects', style: 'max-width:280px' });
  const tableHolder = el('div', {}, projectsTable(projects));
  filter.oninput = () => {
    const query = filter.value.toLowerCase();
    tableHolder.replaceChildren(projectsTable(projects.filter((project) => project.repo.toLowerCase().includes(query))));
  };
  const add = el('button', { onclick: () => dialog.showModal() }, icon('plus', 16), 'New project');
  setPage('projects',
    pageHead({ title: 'Projects', subtitle: text('p', 'Apps you deploy and watch from here.', 'muted'), actions: [add] }),
    projects.length
      ? el('section', { className: 'card flush' }, el('div', { style: 'padding:14px 20px', className: 'row between' }, filter, text('span', `${projects.length} total`, 'muted small')), tableHolder)
      : el('section', { className: 'card empty' },
        el('div', { className: 'empty-art' }, icon('cloud', 28)),
        text('h2', 'Deploy your first app'),
        text('p', 'Pick a GitHub repo. Cloudhop works out what it needs and deploys it to your own cloud.', 'muted'),
        el('button', { onclick: () => dialog.showModal() }, icon('plus', 16), 'New project')),
    dialog);
  if (openNew) dialog.showModal();
}

/* Project actions */

function quickActions(project) {
  if (project.kind === 'platform') return [];
  const connected = CLOUDS.filter((cloud) => project.clouds[cloud]);
  if (!project.active) {
    return connected.flatMap((cloud) => [
      { iconName: 'shield', label: `Check ${CLOUD_NAMES[cloud]}`, detail: 'Confirm access works', command: `check ${cloud} connection` },
      { iconName: 'rocket', label: `Deploy to ${CLOUD_NAMES[cloud]}`, detail: 'Create the server and go live', command: `deploy to ${cloud}` },
    ]);
  }
  const other = connected.find((cloud) => cloud !== project.active);
  return [
    { iconName: 'rocket', label: 'Deploy latest', detail: 'Ship the default branch', command: 'deploy latest code' },
    other ? { iconName: 'swap', label: `Move to ${CLOUD_NAMES[other]}`, detail: 'Brief downtime while data copies', command: `switch to ${other}` } : null,
    project.previous ? { iconName: 'undo', label: 'Roll back', detail: `Return to ${CLOUD_NAMES[project.previous]}`, command: 'roll back' } : null,
    { iconName: 'refresh', label: 'Refresh data', detail: 'Pull spend, credits and server load', command: 'refresh costs' },
  ].filter(Boolean);
}

const proposalDialog = el('dialog', { ariaLabel: 'Confirm action' });

// Asks the backend what a command would do, then shows it for approval. Nothing runs before approval.
// What approving does to the monthly bill, from list prices. Approving never removes a server: a switch keeps the old
// one as standby, so the bill first goes up, and the saving comes once the standby is removed. Both are shown.
function costLine(change) {
  if (!change) return null;
  const tone = (to, from) => (to < from ? 'tone-ok' : to > from ? 'tone-warn' : '');
  const now = change.to === change.from ? `No change, $${change.to} a month` : change.from ? `$${change.from} to $${change.to} a month` : `About $${change.to} a month`;
  return el('div', { className: 'cost-line', title: change.note },
    el('div', { className: 'row between' }, text('span', change.from ? 'Monthly cost' : 'New monthly cost', 'muted'), text('strong', `${now}, estimated`, tone(change.to, change.from))),
    change.afterRemoving == null ? null : el('div', { className: 'row between' }, text('span', `After you remove ${CLOUD_NAMES[change.standby]}`, 'muted'),
      text('strong', `$${change.afterRemoving} a month`, tone(change.afterRemoving, change.from))));
}

// fromLink: the command came from an address (#/p/<id>?ask=...), which anyone can write, so the dialog says so.
// stillHere comes with a request from a link (#/p/<id>?ask=...): whether its page is still the one on screen.
async function propose(project, command, afterRun, onReply, stillHere = null) {
  try {
    const proposal = await api(`/projects/${project.id}/command`, { method: 'POST', body: { text: command } });
    // The answer can take a while. Over another page it would ask to approve something for a project not on screen.
    if (stillHere && !stillHere()) return;
    onReply?.('');
    if (proposal.reply) {
      if (onReply) onReply(proposal.reply);
      else showToast(proposal.reply, 'info');
      return;
    }
    const destructive = proposal.action === 'destroy';
    const approve = el('button', { type: 'button', className: destructive ? 'danger' : '' }, icon(destructive ? 'trash' : 'check', 16), destructive ? 'Destroy' : 'Approve and run');
    let confirm = null;
    let confirmInput = null;
    if (proposal.confirmText) {
      [confirm, confirmInput] = field(`Type ${proposal.confirmText} to confirm`, { autocomplete: 'off' });
      approve.disabled = true;
      confirmInput.oninput = () => { approve.disabled = confirmInput.value !== proposal.confirmText; };
    }
    approve.onclick = action(approve, async () => {
      await api(`/projects/${project.id}/run`, {
        method: 'POST',
        body: { action: proposal.action, cloud: proposal.cloud, source: proposal.source, approved: true, confirmText: confirmInput?.value },
      });
      proposalDialog.close();
      showToast('Started. Follow progress in Deployments.', 'info');
      afterRun?.();
    });
    const cancel = el('button', { type: 'button', className: 'ghost', autofocus: !confirm, onclick: () => proposalDialog.close() }, 'Cancel'); // Enter must not approve by accident.
    proposalDialog.replaceChildren(el('div', { className: 'proposal' },
      el('div', { className: 'row' }, el('div', { className: `icon-box ${destructive ? 'warn' : ''}` }, icon(destructive ? 'alert' : 'bolt', 18)), text('h2', proposal.summary, 'grow')),
      project.repo ? text('p', project.repo, 'muted') : null,
      stillHere ? notice('A link asked for this, for example from your AI assistant. Approve it only if you expected it.') : null,
      costLine(proposal.costChange),
      proposal.warnings.length ? el('ul', {}, ...proposal.warnings.map((warning) => text('li', warning))) : null,
      confirm,
      el('div', { className: 'row' }, approve, cancel)));
    proposalDialog.showModal();
  } catch (error) {
    if (!error.quiet) showToast(error.message);
  }
}

/* Project: shared header and tabs */

function projectHeader(project, tab) {
  const tabLink = (key, iconName, label) => el('a', { href: `#/p/${project.id}/${key}`, className: tab === key ? 'on' : '' }, icon(iconName, 15), label);
  const deploy = quickActions(project).find((quick) => quick.iconName === 'rocket');
  return [
    pageHead({
      crumbs: [['Projects', '#/projects'], [project.repo]],
      title: project.repo,
      subtitle: el('div', { className: 'row' }, statusPill(project), project.url ? external(project.url, project.url.replace(/^https?:\/\//, '')) : null),
      actions: [
        project.url ? el('button', { className: 'ghost hide-sm', onclick: () => window.open(project.url, '_blank', 'noopener') }, icon('external', 15), 'Open site') : null,
        deploy ? el('button', { onclick: () => propose(project, deploy.command) }, icon('rocket', 15), deploy.label) : null,
      ].filter(Boolean),
    }),
    project.renamedTo ? notice(`This repo is now called ${project.renamedTo}. Cloud sign-in still expects ${project.repo}, so deploys will be refused. Rename the repo back, or add it as a new project.`) : null,
    project.kind === 'platform'
      ? el('nav', { className: 'tabs', ariaLabel: 'Project' }, tabLink('hosting', 'cloud', 'Hosting'), tabLink('metrics', 'gauge', 'Metrics'), tabLink('logs', 'activity', 'Logs'))
      : el('nav', { className: 'tabs', ariaLabel: 'Project' },
        tabLink('overview', 'home', 'Overview'), tabLink('metrics', 'gauge', 'Metrics'), tabLink('deployments', 'activity', 'Deployments'),
        tabLink('infrastructure', 'server', 'Infrastructure'), tabLink('logs', 'activity', 'Logs'), tabLink('setup', 'settings', 'Setup')),
  ];
}

/* Project: overview */

function routeCard(project) {
  const node = (cloud) => {
    const connected = Boolean(project.clouds[cloud]);
    const live = project.active === cloud;
    let state = pill('Not connected');
    const standby = !live && project.previous === cloud;
    if (live) state = pill('Live', 'ok');
    else if (standby) state = pill('Standby', 'warn');
    else if (connected) state = pill('Connected', 'info');
    const billing = !live && (standby || project.servers?.includes(cloud));
    // A short pill fits the narrow card; the billing warning gets its own line instead of stretching it.
    return el('div', { className: `node ${live ? 'live' : ''} ${connected ? '' : 'off'}` },
      el('div', { className: 'node-name' }, icon('cloud', 17), CLOUD_NAMES[cloud]),
      el('div', {}, state),
      billing ? text('div', 'Still billing until you remove it', 'small warn-note') : null,
      text('div', project.clouds[cloud]?.region ?? 'No account yet', 'muted small mono'));
  };
  const used = CLOUDS.filter((cloud) => project.clouds[cloud]);
  if (!used.length) {
    return el('section', { className: 'card' },
      cardHead('Where it runs', 'Not set up yet.'),
      notice(el('span', {}, 'No cloud connected to this project. ', el('a', { href: `#/p/${project.id}/setup` }, 'Go to Setup')), 'info'));
  }
  // The route shows where the app runs and its standby; with more clouds connected, the rest are listed below it.
  const ordered = [...new Set([project.active, project.previous, ...(project.servers ?? []), ...used].filter((cloud) => cloud && project.clouds[cloud]))];
  const [first, second, ...rest] = ordered;
  const nodes = second ? [node(first), el('div', { className: `route-line ${project.active ? `active ${project.active === first ? 'left' : 'right'}` : ''}` }), node(second)] : [node(first)];
  return el('section', { className: 'card stack' },
    cardHead('Where it runs', 'Your app runs in your own cloud account.'),
    el('div', { className: second ? 'route' : '', ariaLabel: project.active ? `Live on ${CLOUD_NAMES[project.active]}` : 'Not deployed' }, ...nodes),
    rest.length ? text('p', `Also connected: ${rest.map((cloud) => `${CLOUD_NAMES[cloud]}${project.servers?.includes(cloud) ? ' (its old server still bills)' : ''}`).join(', ')}.`, 'muted small') : null);
}

function actionsCard(project, afterRun) {
  const tiles = quickActions(project).map((quick) => el('button', {
    type: 'button', className: `action-tile ${quick.danger ? 'danger-tile' : ''}`,
    onclick: () => propose(project, quick.command, afterRun),
  }, icon(quick.iconName, 19), text('span', quick.label), text('small', quick.detail)));
  return el('section', { className: 'card' },
    cardHead('Quick actions', 'Each one asks for approval first.'),
    tiles.length ? el('div', { className: 'actions-grid' }, tiles)
      : notice(el('span', {}, 'Connect a cloud first. ', el('a', { href: `#/p/${project.id}/setup` }, 'Go to Setup')), 'info'));
}

function askCard(project, afterRun) {
  const input = el('input', { required: true, placeholder: 'Try "move this to gcp" or "roll back"', autocomplete: 'off', ariaLabel: 'Ask Cloudhop' });
  const submit = el('button', {}, 'Ask');
  const form = el('form', { className: 'ask' }, icon('bolt', 17), input, submit);
  const answer = el('p', { className: 'agent-reply', hidden: true, role: 'status' });
  const onReply = (reply) => { answer.textContent = reply; answer.hidden = !reply; };
  form.onsubmit = action(submit, async () => {
    answer.replaceChildren(el('span', { className: 'typing', ariaLabel: 'Cloudhop is thinking' }, el('i'), el('i'), el('i')));
    answer.hidden = false;
    try {
      await propose(project, input.value, afterRun, onReply);
    } finally {
      if (answer.querySelector('.typing')) onReply('');
    }
  });
  return el('section', { className: 'card stack' }, cardHead('Ask Cloudhop', 'Ask about this project, or describe what you want done. Nothing runs until you approve it.'), form, answer);
}

// Hourly response-time averages for the overview sparkline.
function hourlyMs(timeline) {
  const hours = Array.from({ length: 24 }, () => []);
  for (const check of timeline) {
    const index = 23 - Math.floor((Date.now() - check.at) / 3_600_000);
    if (index >= 0 && index < 24 && check.ok && check.ms !== null) hours[index].push(check.ms);
  }
  return hours.map((values) => (values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null));
}

function healthCards(data) {
  const { project, uptime, timeline, latestCost, events } = data;
  const lastSwitch = events.find((event) => event.event === 'switched');
  const cost = latestCost?.costMonthToDate;
  const credits = Array.isArray(latestCost?.credits) ? latestCost.credits : [];
  const creditTotal = credits.reduce((sum, credit) => sum + Number(credit.amount), 0);
  const metricsLink = el('a', { href: `#/p/${project.id}/metrics`, className: 'small' }, 'Open metrics');
  return [
    el('div', { className: 'grid grid-4' },
      kpi('activity', 'Uptime, 24 h', uptime.uptimePercent === null ? 'No checks yet' : `${uptime.uptimePercent.toFixed(2)}%`,
        uptime.last
          ? el('div', { className: 'kpi-foot' }, pill(uptime.last.ok ? 'Up now' : 'Down now', uptime.last.ok ? 'ok' : 'bad'),
            text('span', ` ${uptime.checks} check${uptime.checks === 1 ? '' : 's'} · last ${ago(uptime.last.at)}`, 'muted'))
          : text('div', 'Starts after deploy', 'kpi-foot'), uptime.uptimePercent === null),
      el('div', { className: 'card kpi' },
        el('div', { className: 'kpi-top' }, text('span', 'Average response'), icon('clock', 16)),
        text('b', uptime.averageMs === null ? 'No checks yet' : `${uptime.averageMs} ms`, uptime.averageMs === null ? 'dim' : ''),
        Charts.sparkline(hourlyMs(timeline))),
      kpi('wallet', 'Spend this month', typeof cost === 'number' ? money(cost, latestCost.currency) : latestCost?.costScope === 'unavailable' || project.active === 'gcp' ? 'Not available for GCP' : 'Not reported yet',
        text('div', latestCost ? `${COST_SCOPES[latestCost.costScope] ?? CLOUD_NAMES[latestCost.cloud]}, updated ${ago(latestCost.at)}` : 'Refreshed daily', 'kpi-foot'), typeof cost !== 'number'),
      credits.length ? kpi('key', 'Credits remaining', money(creditTotal), text('div', `${credits.length} credit${credits.length === 1 ? '' : 's'} on file`, 'kpi-foot'))
        : lastSwitch?.downtimeSeconds !== undefined ? kpi('swap', 'Downtime, last switch', `${lastSwitch.downtimeSeconds} s`, text('div', ago(lastSwitch.at), 'kpi-foot'))
          : kpi('key', 'Credits remaining', 'None found', text('div', 'Read from AWS billing', 'kpi-foot'), true)),
    el('div', { className: 'grid grid-main' },
      el('div', { className: 'stack' }, el('div', { className: 'grid grid-2' }, routeCard(project), actionsCard(project))),
      el('section', { className: 'card' }, cardHead('Recent activity', null, el('a', { href: `#/p/${project.id}/deployments`, className: 'small' }, 'View all')), feed(events.slice(0, 6)), el('div', { style: 'margin-top:14px' }, metricsLink))),
  ];
}

// Redraws part of a page without taking the keyboard user's place away: the same button or link gets the focus again.
// `draw` may return the element that replaced `box`.
function keepFocus(box, draw) {
  const places = (node) => [...node.querySelectorAll('h1, a, button, input')];
  const held = box.contains(document.activeElement) ? document.activeElement : null;
  const index = places(box).indexOf(held);
  // Several buttons can read the same, so it is the second "Remove" that gets the focus again, not the first.
  const same = (nodes) => nodes.filter((node) => node.textContent === held.textContent && node.tagName === held.tagName);
  const nth = held ? same(places(box)).indexOf(held) : -1;
  const after = places(draw() ?? box);
  if (!held) return;
  const target = same(after)[nth] ?? same(after)[0] ?? after[index];
  if (target?.tagName === 'H1') target.tabIndex = -1;
  target?.focus({ preventScroll: true });
}

async function renderOverview(data) {
  const { project } = data;
  const live = el('div', { className: 'stack' }, healthCards(data));
  let shown = project;
  let [head, ...rest] = projectHeader(project, 'overview');
  // What the header shows. It is redrawn only when that changes, such as after a switch.
  const headKey = (item) => JSON.stringify([item.active, item.url, item.move, item.prUrl, Object.keys(item.clouds)]);
  // The server answered with the last known runs and is fetching new ones: ask again soon, if the page is still open.
  // One follow-up at a time: the poll, a tab coming back and a started action refresh too, and each can get that answer.
  let soon;
  const again = (answer) => {
    clearTimeout(soon);
    if (answer.renewing) soon = setTimeout(() => { if (live.isConnected && !document.hidden) refresh(); }, 2000);
  };
  // Refreshes can overlap. An answer to an older question never replaces a newer one on screen.
  let asked = 0;
  let drawn = 0;
  const refresh = async () => {
    const mine = ++asked;
    try {
      const fresh = await api(`/projects/${project.id}/status`);
      if (mine < drawn) return;
      drawn = mine;
      again(fresh);
      keepFocus(live, () => live.replaceChildren(...healthCards(fresh)));
      if (headKey(fresh.project) !== headKey(shown)) {
        const [next] = projectHeader(fresh.project, 'overview');
        keepFocus(head, () => { head.replaceWith(next); head = next; return next; });
        projectsCache = projectsCache.map((item) => (item.id === project.id ? { ...item, ...fresh.project } : item));
      }
      shown = fresh.project;
    } catch (error) {
      if (!error.quiet) showToast(error.message);
    }
  };
  setPage('projects', head, ...rest, live, askCard(project, () => setTimeout(refresh, 4000)));
  startPoll(refresh);
  again(data);
}

/* Project: metrics */

// 24-hour charts show times, adding the weekday for yesterday so both ends never read the same.
function timeFormatter(range) {
  return (t, long) => {
    const date = new Date(t);
    const time = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    const day = date.toLocaleDateString([], { weekday: 'short', day: 'numeric' });
    if (long) return `${day}, ${time}`;
    if (range === '7d') return day;
    return date.toDateString() === new Date().toDateString() ? time : `${date.toLocaleDateString([], { weekday: 'short' })} ${time}`;
  };
}

function uptimeTone(bar) {
  if (bar.v === null) return 'empty';
  if (bar.v >= 100) return 'ok';
  return bar.v > 0 ? 'warn' : 'bad';
}

function meter(label, value) {
  const tone = value === null ? '' : value >= 90 ? 'bad' : value >= 70 ? 'warn' : '';
  const state = value === null ? '' : value >= 90 ? 'High' : value >= 70 ? 'Elevated' : 'Normal';
  return el('div', { className: 'meter' },
    el('div', { className: 'row between small' }, text('span', label), text('strong', value === null ? 'No data' : `${value.toFixed(0)}%  ${state}`)),
    el('div', { className: 'meter-track', role: 'img', ariaLabel: `${label} ${value === null ? 'no data' : value.toFixed(0) + ' percent'}` }, el('i', { className: tone, style: `width:${Math.min(100, value ?? 0)}%` })));
}

async function renderMetrics(data, range = '24h') {
  const { project } = data;
  const onPage = navLive();
  const metrics = await api(`/projects/${project.id}/metrics?range=${range}`);
  if (!onPage()) return;
  const formatTime = timeFormatter(range);
  const rangeButtons = ['24h', '7d'].map((key) => el('button', {
    type: 'button', textContent: key === '24h' ? 'Last 24 hours' : 'Last 7 days', ariaPressed: String(key === range),
  }));
  // The pressed range spins and the charts dim while the other range loads.
  rangeButtons.forEach((button, index) => {
    button.onclick = action(button, async () => {
      root.querySelector('.content')?.setAttribute('aria-busy', 'true');
      await renderMetrics(data, index ? '7d' : '24h').finally(() => root.querySelector('.content')?.removeAttribute('aria-busy'));
    });
  });
  const msPoints = metrics.buckets.map((bucket) => ({ t: bucket.start, v: bucket.averageMs }));
  const hasMs = msPoints.some((point) => point.v !== null);
  const bucketRows = metrics.buckets.filter((bucket) => bucket.checks);
  const totalChecks = metrics.statuses.reduce((sum, status) => sum + status.count, 0);
  const resources = metrics.resources;

  const responseCard = el('section', { className: 'card' },
    cardHead('Response time', 'Average per time slot, from uptime checks every 5 minutes.'),
    hasMs
      ? Charts.line({ points: msPoints, from: metrics.since, to: metrics.now, format: (value) => `${Math.round(value)} ms`, formatTime, ariaLabel: 'Average response time' })
      : el('div', { className: 'empty' }, text('p', 'No successful checks in this period yet.', 'muted')),
    hasMs ? Charts.dataTable(['Time', 'Average', 'Slowest', 'Checks'], bucketRows.map((bucket) => [formatTime(bucket.start, true), bucket.averageMs === null ? '-' : `${bucket.averageMs} ms`, bucket.maxMs === null ? '-' : `${bucket.maxMs} ms`, String(bucket.checks)])) : null);

  const uptimeCard = el('section', { className: 'card' },
    cardHead('Availability', 'Share of checks that succeeded in each slot.', el('div', { className: 'legend' },
      el('span', {}, el('i', { style: 'background:var(--ok)' }), 'All up'),
      el('span', {}, el('i', { style: 'background:var(--warn)' }), 'Some failed'),
      el('span', {}, el('i', { style: 'background:var(--bad)' }), 'All failed'),
      el('span', {}, el('i', { style: 'background:var(--empty)' }), 'No data'))),
    Charts.columns({
      bars: metrics.buckets.map((bucket) => ({ t: bucket.start, v: bucket.uptimePercent, checks: bucket.checks })),
      formatTime, tone: uptimeTone, ariaLabel: 'Availability per time slot',
      describe: (bar) => [bar.v === null ? 'No checks' : `${bar.v.toFixed(1)}% up`, `${formatTime(bar.t, true)} · ${bar.checks} checks`],
    }),
    Charts.dataTable(['Time', 'Up', 'Checks'], bucketRows.map((bucket) => [formatTime(bucket.start, true), `${bucket.uptimePercent.toFixed(1)}%`, String(bucket.checks)])));

  const resourcesCard = el('section', { className: 'card stack' },
    cardHead('Server resources', resources ? 'From the last data refresh on the server.' : 'Collected when you refresh data from Overview.'),
    meter('CPU load', resources?.cpuLoadPercent ?? null),
    meter('Memory used', resources?.memoryPercent ?? null),
    meter('Disk used', resources?.diskPercent ?? null));

  const lastCost = metrics.costs.at(-1);
  const costMoney = (value) => money(value, lastCost?.currency);
  const costCard = el('section', { className: 'card' },
    cardHead('Spend this month', lastCost
      ? `Month-to-date, refreshed daily. ${COST_SCOPES[lastCost.scope] ?? CLOUD_NAMES[lastCost.cloud]}${lastCost.currency ? `, ${lastCost.currency}` : ''}. Updated ${ago(lastCost.at)}.`
      : 'Month-to-date cost, refreshed daily. AWS reports the whole account; GCP is not collected yet.'),
    metrics.costs.length >= 2
      ? Charts.line({ points: metrics.costs.map((cost) => ({ t: cost.at, v: cost.amount })), from: metrics.costs[0].at, to: lastCost.at, format: costMoney, formatTime: timeFormatter('7d'), height: 180, ariaLabel: 'Month-to-date spend' })
      : el('div', { className: 'empty' }, text('p', metrics.costs.length ? `${costMoney(metrics.costs[0].amount)} so far. A trend appears after the next daily refresh.` : 'No cost data yet.', 'muted')),
    metrics.costs.length ? Charts.dataTable(['Date', 'Cloud', 'Month to date'], metrics.costs.map((cost) => [new Date(cost.at).toLocaleString(), CLOUD_NAMES[cost.cloud], money(cost.amount, cost.currency)])) : null);

  const [healthLabel, healthInput] = field('Path to check', { value: project.healthPath ?? '/', spellcheck: false, autocomplete: 'off', placeholder: '/health' },
    'Must start with /. Only 2xx and 3xx answers count as up, so a login page or 404 shows as down. A deploy also waits for this page to answer, and goes back to the old version if it does not.');
  const saveHealth = el('button', { type: 'submit', className: 'ghost' }, 'Save');
  const healthForm = el('form', { className: 'stack tight' }, healthLabel, el('div', {}, saveHealth));
  healthForm.onsubmit = action(saveHealth, async () => {
    const saved = await api(`/projects/${project.id}/health`, { method: 'PUT', body: { path: healthInput.value.trim() || '/' } });
    project.healthPath = saved.healthPath;
    showToast(`Uptime checks now request ${saved.healthPath}.`, 'info');
  });
  const healthCard = el('section', { className: 'card' },
    cardHead('Health check', project.url ? `Every 5 minutes Cloudhop requests ${project.url.replace(/\/$/, '')}${project.healthPath ?? '/'}.` : 'Starts once the app has an address.'),
    healthForm);

  const statusCard = el('section', { className: 'card' },
    cardHead('Responses', 'HTTP status of each check.'),
    metrics.statuses.length
      ? el('div', { className: 'stack tight' }, ...metrics.statuses.map((status) => el('div', { className: 'hbar' },
        text('span', status.status, 'mono'),
        el('div', { className: 'hbar-track' }, el('i', { style: `width:${(status.count / totalChecks) * 100}%` })),
        text('span', `${status.count}`, 'num'))))
      : text('p', 'No checks in this period.', 'muted small'));

  const incidentsCard = el('section', { className: 'card flush' },
    cardHead('Outages', 'Runs of failed checks in a row.', metrics.incidents.length ? pill(`${metrics.incidents.length} in period`, 'bad') : pill('None', 'ok')),
    metrics.incidents.length
      ? el('div', { className: 'table-wrap' }, el('table', {},
        el('thead', {}, el('tr', {}, text('th', 'Started'), text('th', 'Lasted'), text('th', 'Failed checks', 'num'))),
        el('tbody', {}, ...metrics.incidents.map((incident) => el('tr', {},
          el('td', {}, formatTime(incident.start, true)),
          el('td', {}, incident.ongoing ? pill('Ongoing', 'bad') : duration(Math.max(incident.end - incident.start, 300_000))),
          el('td', { className: 'num' }, String(incident.failedChecks)))))))
      : el('div', { style: 'padding:0 20px 18px' }, text('p', 'No outages in this period.', 'muted small')));

  setPage('projects', ...projectHeader(project, 'metrics'),
    el('div', { className: 'row between' }, text('p', `${metrics.checks} checks in this period`, 'muted small'), el('div', { className: 'segmented', role: 'group', ariaLabel: 'Time range' }, rangeButtons)),
    el('div', { className: 'grid grid-4' },
      kpi('activity', 'Uptime', metrics.uptimePercent === null ? 'No checks yet' : `${metrics.uptimePercent.toFixed(2)}%`, null, metrics.uptimePercent === null),
      kpi('clock', 'Average response', metrics.averageMs === null ? 'No data' : `${metrics.averageMs} ms`, null, metrics.averageMs === null),
      kpi('gauge', 'Slowest 5% above', metrics.p95Ms === null ? 'No data' : `${metrics.p95Ms} ms`, text('div', '95th percentile', 'kpi-foot'), metrics.p95Ms === null),
      kpi('alert', 'Outages', String(metrics.incidents.length), text('div', metrics.incidents[0] ? `Last ${ago(metrics.incidents[0].start)}` : 'None in period', 'kpi-foot'))),
    responseCard,
    el('div', { className: 'grid grid-main' }, uptimeCard, resourcesCard),
    el('div', { className: 'grid grid-2' }, costCard, statusCard),
    el('div', { className: 'grid grid-2' }, healthCard, incidentsCard));
}

/* Project: deployments */

function runPill(run) {
  if (run.status === 'waiting') return pill('Waiting for approval', 'warn');
  if (run.status === 'queued') return pill('Waiting to start', 'warn');
  if (run.status !== 'completed') return pill('Running', 'warn run');
  if (run.conclusion === 'success') return pill('Succeeded', 'ok');
  if (run.conclusion === 'failure') return pill('Failed', 'bad');
  if (run.conclusion === 'cancelled') return pill('Cancelled');
  return pill(run.conclusion ?? run.status);
}

// Asks the agent why something failed and shows the answer. Reads only.
function explainButton(project, target) {
  const button = el('button', { type: 'button', className: 'ghost small' }, 'Explain');
  button.onclick = action(button, async () => {
    const { reply } = await api(`/projects/${project.id}/explain`, { method: 'POST', body: target });
    proposalDialog.replaceChildren(el('div', { className: 'proposal' },
      el('div', { className: 'row' }, el('div', { className: 'icon-box' }, icon('bolt', 18)), text('h2', 'What happened', 'grow')),
      text('p', reply, 'agent-reply'),
      el('div', { className: 'row' }, el('button', { type: 'button', className: 'ghost', onclick: () => proposalDialog.close() }, 'Close'))));
    proposalDialog.showModal();
  });
  return button;
}

// "cloudhop switch gcp aws" reads as "Move to GCP from AWS". Anything else shows as the pipeline named it.
const RUN_VERBS = { deploy: 'Deploy to', switch: 'Move to', rollback: 'Roll back to', destroy: 'Remove from', report: 'Data refresh from', verify: 'Connection check on', plan: 'Plan on' };
function runName(title) {
  const raw = String(title ?? '').replace(/^cloudhop /, '');
  const [action, cloud, source] = raw.split(' ');
  if (!RUN_VERBS[action] || !CLOUD_NAMES[cloud]) return raw;
  return `${RUN_VERBS[action]} ${CLOUD_NAMES[cloud]}${source && CLOUD_NAMES[source] ? ` from ${CLOUD_NAMES[source]}` : ''}`;
}

function renderDeployments(data) {
  const { project, runs, runsError, events } = data;
  const table = runs.length
    ? el('div', { className: 'table-wrap' }, el('table', {},
      el('thead', {}, el('tr', {}, text('th', 'Run'), text('th', 'Status'), text('th', 'Started', 'hide-sm'), text('th', ''))),
      el('tbody', {}, ...runs.map((run) => el('tr', {},
        el('td', {}, text('strong', runName(run.title))),
        el('td', {}, runPill(run)),
        el('td', { className: 'muted hide-sm' }, run.startedAt ? ago(Date.parse(run.startedAt)) : '-'),
        el('td', { style: 'text-align:right' }, run.conclusion === 'failure' ? explainButton(project, { runId: run.id }) : null, ' ', external(run.url, 'Logs')))))))
    : el('div', { className: 'empty' }, text('p', runsError && project.prUrl ? 'Runs appear after you merge the install PR.' : 'Nothing has run yet.', 'muted'));
  setPage('projects', ...projectHeader(project, 'deployments'),
    el('div', { className: 'grid grid-main' },
      el('section', { className: 'card flush' }, cardHead('Pipeline runs', `Each action runs in ${HOSTS[project.provider].ci} in your repo.`), table),
      el('section', { className: 'card' }, cardHead('History'), feed(events))));
}

/* Project: infrastructure */

function consoleLink(cloud, config) {
  if (cloud === 'aws') return `https://${config.region}.console.aws.amazon.com/ec2/home?region=${config.region}#Instances:`;
  if (cloud === 'gcp') return `https://console.cloud.google.com/compute/instances?project=${encodeURIComponent(config.projectId)}`;
  return { digitalocean: 'https://cloud.digitalocean.com/droplets', hetzner: 'https://console.hetzner.cloud/projects', hostinger: 'https://hpanel.hostinger.com/vps' }[cloud];
}

const CLOUD_DETAILS = {
  aws: (config) => [['Account', config.accountId], ['Region', config.region], ['Deploy role', config.roleArn], ['State bucket', config.stateBucket]],
  gcp: (config) => [['Project', config.projectId], ['Region', config.region], ['Service account', config.serviceAccount], ['State bucket', config.stateBucket]],
  digitalocean: (config) => [['Region', config.region], ['Size', config.size], ['CI secrets', 'DIGITALOCEAN_TOKEN, CLOUDHOP_SSH_KEY']],
  hetzner: (config) => [['Location', config.region], ['Server type', config.serverType ?? 'Cheapest current x86'], ['CI secrets', 'HCLOUD_TOKEN, CLOUDHOP_SSH_KEY']],
  hostinger: (config) => [['Server', config.host], ['User', config.user], ['CI secret', 'CLOUDHOP_SSH_KEY']],
};

function renderInfrastructure(data) {
  const { project } = data;
  const cards = CLOUDS.map((cloud) => {
    const config = project.clouds[cloud];
    if (!config) {
      return el('section', { className: 'card empty' }, el('div', { className: 'empty-art' }, icon('cloud', 26)),
        text('h2', `${CLOUD_NAMES[cloud]} not connected`), el('a', { href: `#/p/${project.id}/setup` }, 'Connect in Setup'));
    }
    const state = project.active === cloud ? pill('Live', 'ok') : project.previous === cloud ? pill('Standby, still billing', 'warn') : project.servers?.includes(cloud) ? pill('Server still billing', 'warn') : pill('No app running');
    const details = CLOUD_DETAILS[cloud](config);
    const hasApp = project.active === cloud || project.previous === cloud || project.servers?.includes(cloud);
    return el('section', { className: 'card stack' },
      el('div', { className: 'row between' }, el('div', { className: 'node-name' }, icon('cloud', 17), CLOUD_NAMES[cloud]), state),
      el('dl', { className: 'detail-list' }, ...details.flatMap(([key, value]) => [text('dt', key), el('dd', {}, text('code', value))])),
      hasApp ? el('div', { className: 'stack tight' }, text('h3', 'Resources'),
        el('ul', { className: 'list small' },
          el('li', { className: 'row' }, icon('server', 15), `Virtual machine, ${MACHINES[cloud]}`),
          el('li', { className: 'row' }, icon('folder', 15), 'Postgres and Redis in containers on that machine'),
          SSH_CLOUDS.includes(cloud) ? null : el('li', { className: 'row' }, icon('lock', 15), 'Private bucket for moving data'))) : null,
      el('div', {}, el('button', { className: 'ghost small', onclick: () => window.open(consoleLink(cloud, config), '_blank', 'noopener') }, icon('external', 14), `Open ${CLOUD_NAMES[cloud]} console`)));
  });
  setPage('projects', ...projectHeader(project, 'infrastructure'),
    notice('Each cloud runs one small virtual machine with your app, Postgres and Redis. Managed databases and autoscaling come later.', 'info'),
    el('div', { className: 'grid grid-2' }, cards));
}

/* Project: setup */

function step(number, done, title, intro, ...body) {
  return el('section', { className: `card step ${done ? 'done' : ''}` },
    el('div', { className: 'step-no' }, done ? icon('check', 15) : String(number)),
    el('div', { className: 'stack' }, el('div', { className: 'stack tight' }, text('h2', title), intro ? text('p', intro, 'muted small') : null), ...body));
}

function connectForms(project, accounts, onChange) {
  return el('div', { className: 'grid grid-2' }, ...CLOUDS.map((cloud) => {
    const saved = accounts.filter((account) => account.kind === cloud);
    const header = el('div', { className: 'row between' }, el('div', { className: 'node-name' }, icon('cloud', 17), CLOUD_NAMES[cloud]), project.clouds[cloud] ? pill('Connected', 'ok') : pill('Not connected'));
    if (!saved.length) {
      return el('div', { className: 'stack sub-form' }, header, text('p', `No ${CLOUD_NAMES[cloud]} account saved yet.`, 'muted small'), el('div', {}, el('a', { href: `#/accounts?add=${cloud}` }, `Add ${/^[AEIOU]/.test(CLOUD_NAMES[cloud]) ? 'an' : 'a'} ${CLOUD_NAMES[cloud]} account`)));
    }
    const [accountLabel, accountSelect] = select('Account', saved.map((account) => [account.id, account.label]));
    const current = saved.find((account) => account.data[CLOUD_KEYS[cloud]] === project.clouds[cloud]?.[CLOUD_KEYS[cloud]]);
    if (current) accountSelect.value = current.id;
    // A Hostinger server is one machine at one address, so it has no region to pick.
    const hasRegion = cloud !== 'hostinger';
    const [regionLabel, region] = field(cloud === 'hetzner' ? 'Location' : 'Region', { required: hasRegion, value: project.clouds[cloud]?.region ?? saved[0].data.region ?? '', spellcheck: false, autocomplete: 'off' });
    accountSelect.onchange = () => { region.value = saved.find((account) => account.id === accountSelect.value).data.region ?? ''; };
    const submit = el('button', {}, project.clouds[cloud] ? 'Update' : 'Connect');
    const result = el('div');
    const form = el('form', { className: 'stack sub-form' }, header, accountLabel, hasRegion ? regionLabel : null, el('div', {}, submit), result);
    form.onsubmit = action(submit, async () => {
      const data = await api(`/projects/${project.id}/clouds/${cloud}`, { method: 'PUT', body: { accountId: accountSelect.value, ...(hasRegion ? { region: region.value.trim() } : {}) } });
      project.clouds[cloud] = data.clouds[cloud];
      onChange();
      result.replaceChildren(notice(el('div', { className: 'stack tight' },
        text('strong', 'One step left in your cloud'),
        text('span', cloud === 'aws' ? 'Create a CloudFormation stack from this file in the AWS console.' : cloud === 'gcp' ? 'Read this script, then run it in Google Cloud Shell.'
          : 'Follow these steps: make an SSH key and add it, and the token where the cloud has one, as secrets in your CI. They never reach Cloudhop.'),
        el('a', { textContent: `Download ${data.bootstrapName}`, download: data.bootstrapName, href: URL.createObjectURL(new Blob([data.bootstrap], { type: 'text/plain' })) })), 'info'));
    });
    return form;
  }));
}

async function renderSetup(data) {
  const { project, runsError } = data;
  const onPage = navLive();
  const { accounts } = await api('/accounts');
  if (!onPage()) return;
  const connected = Object.keys(project.clouds).length > 0;
  const installed = Boolean(project.prUrl) && !runsError;
  const live = Boolean(project.active);
  const tokenBox = el('div');
  const drawToken = () => {
    const reportToken = reportTokens.get(project.id);
    tokenBox.replaceChildren(reportToken
      ? el('div', { className: 'stack tight' }, el('div', { className: 'secret-box' }, text('code', reportToken), copyButton(reportToken)), notice('Save this now. It is shown only once, and only its hash is stored.'))
      : text('p', 'Shown once when it was issued. Lets your pipeline report results back. Lost it? Regenerate a new one.', 'muted small'));
  };
  drawToken();
  const regenerate = el('button', { type: 'button', className: 'ghost small' }, icon('refresh', 14), 'Regenerate token');
  regenerate.onclick = action(regenerate, async () => {
    const ok = await confirmDialog('Regenerate the report token?', 'The current token stops working right away. Put the new one in your repo secret CLOUDHOP_REPORT_TOKEN, or results from your pipeline will be refused.', 'Regenerate');
    if (!ok) return;
    const { reportToken: fresh } = await api(`/projects/${project.id}/report-token`, { method: 'POST' });
    reportTokens.set(project.id, fresh);
    showToast('New report token issued. Update the repo secret.', 'info');
    drawToken(); // Only this box, so what is typed in the forms above stays.
  });
  const doneCount = [connected, installed, live].filter(Boolean).length;

  const installButton = el('button', {}, icon('plus', 15), project.prUrl ? 'Update the install PR' : 'Open install PR');
  installButton.disabled = !connected;
  const installResult = el('div', {}, project.prUrl
    ? el('p', { className: 'small' }, external(project.prUrl, 'View install PR'), text('span', installed ? '  Merged and working.' : '  Merge it to continue.', 'muted'))
    : null);
  installButton.onclick = action(installButton, async () => {
    const result = await api(`/projects/${project.id}/install`, { method: 'POST' });
    project.prUrl = result.prUrl;
    installResult.replaceChildren(el('div', { className: 'stack tight' },
      el('p', {}, external(result.prUrl, 'Review and merge the PR')),
      result.reachable ? null : notice('This backend runs on localhost, so GitHub cannot send results back. Deploy the backend, then open a new PR.')));
  });

  setPage('projects', ...projectHeader(project, 'setup'),
    el('section', { className: 'card stack tight' },
      el('div', { className: 'row between' }, text('h2', 'Setup progress'), text('span', `${doneCount} of 3 milestones`, 'muted small')),
      el('div', { className: 'progress', role: 'progressbar', ariaValueNow: String(doneCount), ariaValueMin: '0', ariaValueMax: '3', ariaLabel: 'Setup progress' }, el('i', { style: `width:${(doneCount / 3) * 100}%` }))),
    step(1, connected, 'Connect your clouds', 'Pick saved accounts. Each download lets only this repo\'s protected cloudhop environment deploy. Use a sandbox account while testing.',
      connectForms(project, accounts, () => { installButton.disabled = false; })),
    step(2, false, 'Add secrets to your repo', HOSTS[project.provider].secrets,
      el('div', { className: 'stack' },
        el('div', { className: 'stack tight' }, el('div', { className: 'row between' }, text('code', 'CLOUDHOP_REPORT_TOKEN'), regenerate),
          tokenBox),
        el('div', { className: 'stack tight' }, text('code', 'CLOUDHOP_ENV'),
          text('p', 'Your app settings, as NAME=value lines. Values are used exactly as typed, including $ and #. DATABASE_URL and REDIS_URL are filled in for you.', 'muted small')),
        project.provider === 'github' ? notice('Optional but recommended: in Settings, then Environments, add required reviewers to the cloudhop environment. Every cloud action then needs a second approval in GitHub, including the daily cost refresh.', 'info')
          : project.provider === 'gitlab' ? notice('Clouds trust pipelines on your default branch only. Protect that branch so only maintainers can push to it.', 'info')
            : project.provider === 'azure' ? notice('Also create a service connection named cloudhop that uses workload identity federation, then add its id as pipeline variable CLOUDHOP_SERVICE_CONNECTION_ID.', 'info')
              : null)),
    step(3, installed, 'Install in your repo', 'Opens a PR with deployment files. Check generated Dockerfiles, since start commands are best guesses. Update the PR after connecting another cloud; if it was merged, a new one opens.',
      el('div', { className: 'stack tight' }, el('div', {}, installButton), installResult)),
    step(4, live, 'Deploy', live ? `Live on ${CLOUD_NAMES[project.active]}.` : 'Check the connection, then deploy from Overview.',
      live ? null : el('div', {}, el('a', { href: `#/p/${project.id}/overview` }, 'Go to Overview'))),
    domainCard(project),
    deleteProjectCard(project));
}

// Forgets the project in Cloudhop only. Servers it created keep running (and billing) until destroyed.
function deleteProjectCard(project) {
  const [confirmLabel, confirmInput] = field(`Type ${project.repo} to confirm`, { autocomplete: 'off', spellcheck: false });
  const remove = el('button', { className: 'danger' }, icon('trash', 15), 'Delete project');
  // Every server that still bills; null when Cloudhop cannot tell, which leaves the two it knows about.
  const servers = (project.servers ?? [project.previous, project.active]).filter((cloud) => project.clouds[cloud]);
  const leave = el('input', { type: 'checkbox' });
  remove.disabled = true;
  const ready = () => { remove.disabled = confirmInput.value !== project.repo || (servers.length > 0 && !leave.checked); };
  confirmInput.oninput = ready;
  leave.onchange = ready;
  remove.onclick = action(remove, async () => {
    await api(`/projects/${project.id}`, { method: 'DELETE', body: { confirm: confirmInput.value, leaveServers: leave.checked } });
    reportTokens.delete(project.id);
    projectsCache = [];
    showToast(`${project.repo} removed from Cloudhop.`, 'info');
    location.hash = '#/projects';
  });
  const live = Object.keys(project.clouds).length > 0;
  // Servers that hold the app: standby first, since removing it is the usual way to stop paying twice.
  const removeServers = [...servers].sort((a, b) => (a === project.active) - (b === project.active)).map((cloud) => el('button', { type: 'button', className: 'ghost', onclick: () => propose(project, `destroy ${cloud}`, () => renderProject(project.id, 'setup')) },
    icon('trash', 15), `Remove the ${cloud === project.active ? 'live ' : cloud === project.previous ? 'standby ' : ''}server on ${CLOUD_NAMES[cloud]}`));
  return el('section', { className: 'card stack danger-zone' },
    cardHead('Danger zone', 'Each of these asks for approval, and removing a server asks you to type its cloud.'),
    removeServers.length ? el('div', { className: 'stack tight' }, text('h3', 'Remove servers'),
      text('p', 'Deletes the server, its disk and data in your cloud. Do this for a standby you no longer need, so it stops billing.', 'muted small'),
      el('div', { className: 'row' }, ...removeServers)) : null,
    text('h3', 'Delete project'),
    text('p', 'Removes this project, its history and uptime data from Cloudhop. Its report token stops working.', 'muted small'),
    live ? notice(`Servers and buckets Cloudhop created in ${Object.keys(project.clouds).map((cloud) => CLOUD_NAMES[cloud]).join(', ')} are not removed and keep billing. Remove them above first if you want them gone.`) : null,
    text('p', 'Files in your repo, including the Cloudhop pipeline, stay as they are. Delete them in the repo if you no longer need them.', 'muted small'),
    servers.length ? el('label', { className: 'log-auto' }, leave, `I will remove what still runs on ${servers.map((cloud) => CLOUD_NAMES[cloud]).join(', ')} in the cloud myself. It keeps billing until then.`) : null,
    el('div', { className: 'fields' }, confirmLabel), el('div', {}, remove));
}

async function renderProject(id, tab) {
  const onPage = navLive();
  const data = await api(`/projects/${id}/status`);
  if (!projectsCache.some((project) => project.id === id)) projectsCache = (await api('/projects')).projects;
  if (!onPage()) return;
  currentProject = id;
  data.project.renamedTo = data.renamedTo;
  const current = tab ?? (data.project.active ? 'overview' : 'setup');
  if (current === 'logs') {
    renderProjectLogs(data);
    return;
  }
  if (data.project.kind === 'platform') {
    if (current === 'metrics') await renderMetrics(data);
    else await renderHosting(data);
    return;
  }
  if (current === 'metrics') await renderMetrics(data);
  else if (current === 'deployments') renderDeployments(data);
  else if (current === 'infrastructure') renderInfrastructure(data);
  else if (current === 'setup') await renderSetup(data);
  else await renderOverview(data);
}

/* Hosting (platform projects): where it runs now, moving it, and pausing the old one. */

const STEP_TONE = { done: 'ok', running: 'info', waiting: 'warn', failed: 'bad', skipped: '', pending: '' };
const STEP_LABEL = { done: 'Done', running: 'Working', waiting: 'Needs you', failed: 'Failed', skipped: 'Skipped', pending: 'Not started' };
let movePoll = null;

function siteLogo(platform, size = 20) {
  return brandLogo(SITE_PLATFORMS[platform]?.logo ?? platform, size) ?? icon('cloud', size);
}

function siteSummary(site) {
  const settings = Object.entries(site.settings ?? {}).filter(([, value]) => value);
  return el('div', { className: 'stack tight' },
    el('div', { className: 'row' }, el('div', { className: 'icon-box brand-box' }, siteLogo(site.platform, 22)),
      el('div', { className: 'grow' }, text('strong', `${site.name} on ${CLOUD_NAMES[site.platform]}`), site.url ? el('div', {}, externalLink(site.url, site.url.replace(/^https?:\/\//, ''))) : null),
      site.paused ? pill('Paused', 'warn') : null),
    site.domains?.length ? text('p', `Domains: ${site.domains.join(', ')}`, 'muted small') : null,
    settings.length ? text('p', settings.map(([key, value]) => `${key.replace(/([A-Z])/g, ' $1').toLowerCase()}: ${value}`).join(' · '), 'muted small mono') : null,
    site.variables?.length ? el('div', { className: 'pill-row' }, ...site.variables.map((item) => pill(item.secret ? `${item.name} (secret)` : item.name, item.secret ? 'warn' : ''))) : null);
}

async function pauseSite(project, which, site) {
  const ok = await confirmDialog(`Pause ${site.name}?`, `${CLOUD_NAMES[site.platform]} stops serving it, so visitors get an error page and it stops costing build and serving time. You can resume it on ${CLOUD_NAMES[site.platform]}.`, 'Pause');
  if (!ok) return;
  await api(`/projects/${project.id}/hosting/pause`, { method: 'POST', body: { which, approved: true } });
  showToast(`${site.name} paused.`, 'info');
}

function oldSiteActions(project, which, site) {
  const box = el('div', { className: 'row' });
  if (SITE_PLATFORMS[site.platform]?.pause && !site.paused) {
    const pause = el('button', { className: 'ghost small' }, icon('clock', 14), 'Pause it');
    pause.onclick = action(pause, async () => { await pauseSite(project, which, site); await renderProject(project.id, 'hosting'); });
    box.append(pause);
  }
  if (site.deleteUrl || site.manageUrl) box.append(externalLink(site.deleteUrl || site.manageUrl, `Delete it yourself on ${CLOUD_NAMES[site.platform]}`));
  return el('div', { className: 'stack tight' },
    box,
    text('p', SITE_PLATFORMS[site.platform]?.pause ? 'Cloudhop never deletes sites. Pause to stop it serving (and, on most platforms, its costs), or delete it yourself from the link.' : `${CLOUD_NAMES[site.platform]} cannot pause a site. Cloudhop never deletes sites; delete it yourself from the link when you no longer need it.`, 'muted small'));
}

function whereItRunsCard(project, accounts) {
  const current = project.hosting.current;
  const body = el('div', { className: 'stack' });
  const hasPlatformAccounts = accounts.some((account) => SITE_ACCOUNT_KINDS.includes(account.kind));
  if (current) {
    body.append(siteSummary(current), oldSiteActions(project, 'current', current));
  } else if (!hasPlatformAccounts) {
    body.append(notice('Add a Cloudflare, Vercel, Render, Netlify or Koyeb account first, so Cloudhop can look for this site.', 'info'), el('div', {}, el('a', { href: '#/accounts?add' }, 'Add an account')));
  } else {
    const results = el('div', { className: 'stack' });
    const find = el('button', {}, icon('search', 15), 'Find it in my accounts');
    find.onclick = action(find, async () => {
      const { sites, searched, errors } = await api(`/projects/${project.id}/hosting/find`);
      results.replaceChildren(
        text('p', `Looked in ${searched.join(', ')}.`, 'muted small'),
        ...errors.map((message) => notice(message)),
        ...(sites.length ? sites.map((site) => {
          const use = el('button', { className: 'small' }, 'This is it');
          use.onclick = action(use, async () => {
            await api(`/projects/${project.id}/hosting/current`, { method: 'PUT', body: { accountId: site.accountId, siteId: site.id } });
            await renderProject(project.id, 'hosting');
          });
          return el('div', { className: 'card flat stack tight' }, siteSummary(site), el('div', {}, use));
        }) : [notice(`No site built from ${project.repo} was found. If it isn't deployed anywhere yet, go straight to Move it below.`, 'info')]));
    });
    body.append(text('p', 'Cloudhop looks through your saved hosting accounts for a site built from this repo, and copies its settings from there.', 'muted small'), el('div', {}, find), results);
  }
  return el('section', { className: 'card stack' }, cardHead('It runs on…', current ? 'Where this site is live now.' : 'Tell Cloudhop where this site runs today.'), body);
}

function planView(project, move, accounts) {
  const plan = move.plan;
  const target = SITE_PLATFORMS[plan.to];
  const secretBox = el('div', { className: 'stack tight' });
  let mode = 'cloudhop';
  if (plan.secrets.length) {
    const inputs = {};
    const form = el('div', { className: 'stack tight' }, ...plan.missingSecrets.map((name) => {
      const [label, input] = field(name, { type: 'password', autocomplete: 'off', spellcheck: false });
      inputs[name] = input;
      return label;
    }));
    const save = el('button', { type: 'button', className: 'ghost small' }, 'Save secrets');
    save.onclick = action(save, async () => {
      const values = Object.fromEntries(Object.entries(inputs).filter(([, input]) => input.value).map(([name, input]) => [name, input.value]));
      if (!Object.keys(values).length) return showToast('Enter at least one value.');
      await api(`/projects/${project.id}/secrets`, { method: 'PUT', body: { values } });
      showToast('Secrets saved, encrypted.', 'info');
      const fresh = await api(`/projects/${project.id}/moves`, { method: 'POST', body: { to: plan.to, accountId: plan.accountId } });
      holder.replaceChildren(planView(project, fresh, accounts));
    });
    const choice = (value, title, line) => el('label', { className: 'radio-card' }, el('input', { type: 'radio', name: 'secrets-mode', value, checked: value === mode, onchange: () => { mode = value; cloudhopBox.hidden = value !== 'cloudhop'; } }), el('span', {}, text('strong', title), text('span', line, 'muted small')));
    const cloudhopBox = el('div', { className: 'stack tight' }, plan.missingSecrets.length ? form : text('p', 'All secrets are saved in Cloudhop.', 'muted small'), plan.missingSecrets.length ? el('div', {}, save) : null);
    secretBox.append(
      text('h3', `${plan.secrets.length} secret${plan.secrets.length === 1 ? '' : 's'} cannot be read from the old site: ${plan.secrets.join(', ')}`),
      choice('cloudhop', 'Cloudhop adds them', 'Enter them once. Stored encrypted in Cloudhop and added to the new site for you.'),
      cloudhopBox,
      choice('manual', 'I will add them myself', `Cloudhop creates the ${target.name} project, shows you where to add them, and waits before deploying.`));
  }
  const approve = el('button', {}, icon('check', 15), 'Approve and start');
  approve.onclick = action(approve, async () => {
    const ok = await confirmDialog(`Move to ${target.name}?`, `Cloudhop creates the ${target.name} project, copies the settings, deploys and checks it. Your current site stays live; nothing is deleted.`, 'Start the move');
    if (!ok) return;
    await api(`/projects/${project.id}/moves/${move.id}/approve`, { method: 'POST', body: { approved: true, secretsMode: mode } });
    await renderProject(project.id, 'hosting');
  });
  const holder = el('div', { className: 'stack' },
    el('div', { className: 'card flat stack tight' },
      text('h3', `Plan: ${plan.from ? `${CLOUD_NAMES[plan.from.platform]} → ` : ''}${target.name}`),
      Object.keys(plan.settings).length ? text('p', `Build settings copied: ${Object.entries(plan.settings).map(([key, value]) => `${key} ${value}`).join(', ')}`, 'muted small mono') : text('p', 'Build settings: detected by the platform.', 'muted small'),
      plan.copy.length ? text('p', `Settings copied: ${plan.copy.join(', ')}`, 'muted small') : null,
      el('ol', { className: 'plan-steps' }, ...plan.steps.map((item) => el('li', {}, text('span', item.title), item.comingSoon ? text('span', 'Coming soon', 'soon-badge') : text('span', item.who, 'muted small')))),
      ...(plan.warnings ?? []).map((warning) => notice(warning)),
      notice(plan.gitAccess, 'info'),
      text('p', plan.keepsOldSite, 'muted small')),
    secretBox,
    el('div', {}, approve));
  return holder;
}

function progressView(project, move) {
  const plan = move.plan;
  const target = SITE_PLATFORMS[plan.to];
  const steps = move.state.steps ?? {};
  const list = el('ol', { className: 'move-steps' }, ...plan.steps.map((item) => {
    const state = steps[item.id] ?? { status: 'pending' };
    const extra = [];
    if (state.status === 'waiting' && state.action === 'git') {
      const retry = el('button', { className: 'small' }, "I've installed it, continue");
      retry.onclick = action(retry, async () => { await api(`/projects/${project.id}/moves/${move.id}/continue`, { method: 'POST' }); await renderProject(project.id, 'hosting'); });
      extra.push(el('div', { className: 'stack tight' },
        el('div', { className: 'row' }, externalLink(state.link, `Install ${target.name}'s GitHub app on ${project.repo}`), retry),
        el('div', { className: 'row' }, el('button', { className: 'ghost small', disabled: true, title: 'Coming soon' }, 'Upload the build instead'), text('span', 'Coming soon', 'soon-badge')),
        text('p', `Without ${target.name}'s GitHub app, Cloudhop would upload each build itself: it works, but new pushes would not deploy on their own. Cloudhop will ask before using that route.`, 'muted small')));
    }
    if (state.status === 'waiting' && state.action === 'pipeline') {
      const merged = el('button', { className: 'small' }, "I've merged it and added the secret, continue");
      merged.onclick = action(merged, async () => { await api(`/projects/${project.id}/moves/${move.id}/continue`, { method: 'POST' }); await renderProject(project.id, 'hosting'); });
      extra.push(el('div', { className: 'row' }, externalLink(state.link, 'Open the pull request'), merged));
    }
    if (state.status === 'waiting' && state.action === 'secrets') {
      const done = el('button', { className: 'small' }, "I've added them, continue");
      done.onclick = action(done, async () => { await api(`/projects/${project.id}/moves/${move.id}/continue`, { method: 'POST' }); await renderProject(project.id, 'hosting'); });
      extra.push(el('div', { className: 'row' }, externalLink(state.link, `Open the project on ${target.name}`), done));
    }
    if (state.status === 'failed') {
      const retry = el('button', { className: 'ghost small' }, icon('refresh', 14), 'Try again');
      retry.onclick = action(retry, async () => { await api(`/projects/${project.id}/moves/${move.id}/continue`, { method: 'POST' }); await renderProject(project.id, 'hosting'); });
      extra.push(el('div', { className: 'row' }, retry, explainButton(project, {})));
    }
    if (item.id === 'old' && move.status === 'done' && project.hosting.previous) extra.push(oldSiteActions(project, 'previous', project.hosting.previous));
    return el('li', { className: `move-step ${state.status}` },
      el('div', { className: 'row between' }, text('strong', item.title), item.comingSoon ? text('span', 'Coming soon', 'soon-badge') : pill(STEP_LABEL[state.status] ?? state.status, STEP_TONE[state.status])),
      state.detail ? text('p', state.detail, 'muted small') : null, ...extra);
  }));
  if (!['waiting', 'failed'].includes(move.status)) return el('div', { className: 'stack' }, list);
  const stop = el('button', { type: 'button', className: 'ghost small' }, 'Stop this move');
  stop.onclick = action(stop, async () => {
    const ok = await confirmDialog('Stop this move?', `Your current site stays live. Cloudhop deletes nothing: if a ${target.name} project was already created, remove it there.`, 'Stop the move');
    if (!ok) return;
    await api(`/projects/${project.id}/moves/${move.id}/stop`, { method: 'POST' });
    await renderProject(project.id, 'hosting');
  });
  return el('div', { className: 'stack' }, list, el('div', {}, stop));
}

function moveCard(project, accounts, latest) {
  const card = el('section', { className: 'card stack' });
  const active = latest && ['running', 'waiting', 'failed'].includes(latest.status);
  const head = cardHead('Move it', active ? `Moving to ${SITE_PLATFORMS[latest.plan.to].name}.` : 'Pick where it should run. Cloudhop plans the move and waits for your approval.');
  if (active) {
    card.append(head, progressView(project, latest));
    return card;
  }
  // A finished move keeps its steps on screen (check result, old-site options); a new move is one click away.
  const finished = latest?.status === 'done' ? el('div', { className: 'stack' }, text('h3', `Moved to ${SITE_PLATFORMS[latest.plan.to].name}`), progressView(project, latest)) : null;
  if (latest?.status === 'planned') {
    card.append(head, planView(project, latest, accounts));
    return card;
  }
  const currentPlatform = project.hosting.current?.platform;
  const targets = Object.entries(SITE_PLATFORMS).filter(([key]) => key !== currentPlatform);
  const accountPick = el('div');
  const holder = el('div', { className: 'stack' });
  const choose = (key) => {
    const target = SITE_PLATFORMS[key];
    const planButton = el('button', {}, 'Plan the move');
    const plan = (accountId) => action(planButton, async () => {
      const move = await api(`/projects/${project.id}/moves`, { method: 'POST', body: { to: key, ...(accountId ? { accountId } : {}) } });
      holder.replaceChildren(planView(project, move, accounts));
    });
    if (target.account === null) {
      // GitHub Pages uses the project's own GitHub access.
      planButton.onclick = plan(null);
      accountPick.replaceChildren(project.provider === 'github'
        ? el('div', { className: 'stack tight' }, text('p', `Uses this project's GitHub access to ${project.repo}.`, 'muted small'), el('div', {}, planButton))
        : notice(`${target.name} needs a GitHub repo.`, 'info'));
      return;
    }
    const saved = accounts.filter((account) => account.kind === target.account);
    if (!saved.length) {
      accountPick.replaceChildren(notice(`Add your ${target.name} account first.`, 'info'), el('div', {}, el('a', { href: `#/accounts?add=${target.account}` }, `Add a ${target.name} account`)));
      return;
    }
    const [label, select_] = select(`${target.name} account`, saved.map((account) => [account.id, account.label]));
    planButton.onclick = (event) => plan(select_.value)(event);
    accountPick.replaceChildren(el('div', { className: 'stack tight' }, label, el('div', {}, planButton)));
  };
  const tiles = el('div', { className: 'type-grid' });
  card.append(head, finished ?? tiles);
  if (finished) {
    const again = el('button', { className: 'ghost small', onclick: () => { again.replaceWith(tiles, accountPick, holder); } }, icon('swap', 14), 'Move it again');
    card.append(el('div', {}, again));
  }
  // Grouped by what each target runs, the group that fits the current site first, so like is compared with like.
  const kind = project.hosting.current?.kind;
  const groups = [
    ['static', 'Static sites', kind === 'static' ? 'Fits this site: it builds to static files.' : 'For sites that build to static files.'],
    ['server', 'App servers', kind === 'server' ? 'Fits this site: it runs a server process.' : 'For apps that run a server process.'],
    ['own', 'Your own server', 'Runs on a Coolify you host.'],
  ].sort(([a], [b]) => Number(b === kind) - Number(a === kind));
  const chips = (target) => [target.cost, !target.nopush && 'Deploys on push', target.git && 'Needs Git app', target.pr && 'Pull request step', target.pause && 'Can pause']
    .filter(Boolean).map((label) => text('span', label, 'chip'));
  const tile = ([key, target]) => el('button', target.move
    ? { type: 'button', className: 'type-tile', ariaPressed: 'false', onclick: (event) => {
      tiles.querySelectorAll('.type-tile').forEach((node) => { node.classList.toggle('on', node === event.currentTarget); node.ariaPressed = String(node === event.currentTarget); });
      choose(key);
    } }
    : { type: 'button', className: 'type-tile soon', disabled: true, ariaLabel: `${target.name}, coming soon` },
  el('div', { className: 'icon-box brand-box' }, siteLogo(key, 22)), text('strong', target.name),
  target.move ? el('div', { className: 'chips' }, ...chips(target)) : text('span', 'Coming soon', 'soon-badge'));
  tiles.className = 'stack';
  tiles.append(...groups.map(([runs, title, why]) => {
    const mine = targets.filter(([, target]) => target.runs === runs);
    return mine.length ? el('div', { className: 'stack tight' }, el('div', {}, text('h3', title), text('p', why, 'muted small')), el('div', { className: 'type-grid' }, ...mine.map(tile))) : null;
  }).filter(Boolean));
  if (!finished) card.append(accountPick, holder);
  return card;
}

function domainCard(project) {
  const saved = project.hosting?.domain ?? '';
  const known = project.hosting?.current?.domains ?? [];
  const [label, input] = field('Your domain', { value: saved || known[0] || '', placeholder: 'shop.example.com', spellcheck: false, autocomplete: 'off', inputMode: 'url' },
    'The address visitors use. Cloudhop only reads DNS for now; changing it is coming soon.');
  const result = el('div', { className: 'stack tight' });
  const save = el('button', { className: 'ghost small' }, 'Save');
  const check = el('button', { className: 'small' }, icon('search', 14), 'Check DNS');
  check.disabled = !saved;
  save.onclick = action(save, async () => {
    const { domain } = await api(`/projects/${project.id}/domain`, { method: 'PUT', body: { domain: input.value } });
    project.hosting = { ...project.hosting, domain };
    check.disabled = !domain;
    showToast(domain ? `Saved ${domain}.` : 'Domain removed.', 'info');
  });
  check.onclick = action(check, async () => {
    const info = await api(`/projects/${project.id}/domain/check`);
    if (!info.supported) return result.replaceChildren(notice(info.note, 'info'));
    const cf = info.cloudflare;
    result.replaceChildren(
      text('h3', `To point ${info.domain} at this site, its DNS needs:`),
      el('div', { className: 'table-wrap' }, el('table', {},
        el('thead', {}, el('tr', {}, text('th', 'Type'), text('th', 'Name'), text('th', 'Value'))),
        el('tbody', {}, ...info.records.map((record) => el('tr', {}, el('td', {}, text('span', record.type, 'badge')), el('td', { className: 'mono' }, record.name), el('td', { className: 'mono' }, record.content)))))),
      cf?.managedHere
        ? notice(`${cf.zoneName ?? info.domain} is on your Cloudflare account${cf.account ? ` (${cf.account})` : ''}. ${cf.replace.length ? `Moving it would replace: ${cf.replace.map((item) => `${item.type} ${item.content}`).join(', ')}.` : 'There is no record for it yet.'} Cloudhop will make this change for you once domain moves are available.`, 'info')
        : notice(cf?.note ?? 'Change this where your domain\'s DNS is managed. Cloudhop can make the change itself when the domain is on a Cloudflare account you have added.', 'info'));
  });
  return el('section', { className: 'card stack' },
    el('div', { className: 'row between' }, text('h2', 'Domain'), el('span', { className: 'row' }, text('span', 'Moving it: coming soon', 'soon-badge'))),
    known.length && !saved ? text('p', `Domains on the current site: ${known.join(', ')}`, 'muted small') : null,
    el('div', { className: 'fields' }, label),
    el('div', { className: 'row' }, save, check, el('button', { className: 'ghost small', disabled: true, title: 'Coming soon' }, 'Move domain')),
    result);
}

/* Logs: one timeline from Cloudhop's records. Per project, or across all projects. */

const STEP_NAMES = { create: 'Create project', variables: 'Settings and secrets', deploy: 'Build and deploy', verify: 'Check the new site', domain: 'Domain', old: 'Old site' };
const LEVEL_NAMES = { error: 'Error', warn: 'Warning', ok: 'Success', info: 'Info' };
const SOURCE_NAMES = { you: 'You', agent: 'Agent', pipeline: 'Pipeline', uptime: 'Uptime' };

function logMessage(entry) {
  const data = entry.data ?? {};
  if (entry.event === 'site_down') return `Site stopped answering (${data.status ?? 'no response'})`;
  if (entry.event === 'site_up') return `Site answering again${data.ms ? ` in ${data.ms} ms` : ''}`;
  if (entry.event === 'move_step') return `${STEP_NAMES[data.step] ?? data.step}: ${STEP_LABEL[data.status]?.toLowerCase() ?? data.status}${data.detail ? `. ${data.detail}` : ''}`;
  const known = EVENTS[entry.event];
  return known ? known[2](data) : entry.event.replace(/_/g, ' ');
}

function logsView(projectId) {
  const state = { level: '', source: '', search: '', entries: [], next: null, auto: false, request: 0 };
  let timer = null;
  // Placeholder rows until the first page of entries arrives; later reloads dim the list instead.
  const list = el('div', { className: 'log-list', role: 'log', ariaLive: 'polite', ariaBusy: 'true' }, skelRows(6, 3));
  const more = el('button', { className: 'ghost small' }, 'Load older');
  const count = text('span', '', 'muted small');
  const draw = () => {
    const query = state.search.toLowerCase();
    const shown = state.entries.filter((entry) => !query || `${logMessage(entry)} ${entry.repo} ${entry.event}`.toLowerCase().includes(query));
    count.textContent = `${shown.length} ${shown.length === 1 ? 'entry' : 'entries'}`;
    more.hidden = !state.next;
    if (!shown.length) return list.replaceChildren(el('p', { className: 'muted small', style: 'padding:16px' }, state.entries.length ? 'Nothing matches the search.' : 'No log entries yet. Actions, pipeline reports, moves and uptime changes appear here.'));
    list.replaceChildren(...shown.map((entry) => {
      const when = new Date(entry.at);
      const row = el('details', { className: `log-row ${entry.level}` },
        el('summary', {},
          text('time', `${when.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`, 'log-time'),
          el('span', { className: `log-level ${entry.level}`, title: LEVEL_NAMES[entry.level] }, LEVEL_NAMES[entry.level]),
          text('span', SOURCE_NAMES[entry.source] ?? entry.source, 'log-source'),
          projectId ? null : el('a', { href: `#/p/${entry.projectId}/logs`, className: 'log-repo' }, entry.repo),
          text('span', logMessage(entry), 'log-message')),
        el('pre', { className: 'log-data' }, JSON.stringify({ event: entry.event, ...entry.data }, null, 2)));
      return row;
    }));
  };
  const load = async (older = false) => {
    const params = new URLSearchParams();
    if (projectId) params.set('project', projectId);
    if (state.level) params.set('level', state.level);
    if (state.source) params.set('source', state.source);
    if (older && state.next) params.set('before', String(state.next));
    // Only the newest request may change the rows, cursor, error or busy state: an answer for filters the user has
    // since changed, or a page of older entries for a list that has since been replaced, is dropped.
    const mine = ++state.request;
    const newest = () => mine === state.request;
    list.setAttribute('aria-busy', 'true');
    let page;
    try {
      page = await api(`/logs?${params}`);
    } catch (error) {
      if (!newest()) return;
      // Nothing loaded yet: swap the placeholder rows for the error and a retry. Later failures keep the entries shown.
      if (!state.loaded) {
        const retry = el('button', { className: 'ghost small' }, icon('refresh', 14), 'Try again');
        retry.onclick = action(retry, () => load());
        list.replaceChildren(el('div', { className: 'empty slim', role: 'alert' }, text('p', `Logs did not load. ${error.message}`, 'muted small'), retry));
      }
      throw error;
    } finally {
      if (newest()) list.removeAttribute('aria-busy');
    }
    if (!newest()) return;
    const { entries, next } = page;
    state.loaded = true;
    state.entries = older ? [...state.entries, ...entries] : entries;
    state.next = next;
    draw();
  };
  const filter = (labelText, key, options) => {
    const [label, input] = select(labelText, [['', 'All'], ...Object.entries(options)]);
    input.onchange = () => { state[key] = input.value; load().catch((error) => showToast(error.message)); };
    return label;
  };
  const search = el('input', { type: 'search', placeholder: 'Search logs', ariaLabel: 'Search logs', oninput: () => { state.search = search.value; draw(); } });
  const refresh = el('button', { className: 'ghost small' }, icon('refresh', 14), 'Refresh');
  refresh.onclick = action(refresh, () => load());
  const auto = el('label', { className: 'log-auto' }, el('input', { type: 'checkbox', onchange: (event) => {
    state.auto = event.target.checked;
    clearInterval(timer);
    if (state.auto) timer = setInterval(() => { if (!document.body.contains(list)) return clearInterval(timer); load().catch(() => {}); }, 10000);
  } }), 'Auto-refresh');
  const download = el('button', { className: 'ghost small' }, icon('external', 14), 'Download');
  download.onclick = () => {
    const blob = new Blob([JSON.stringify(state.entries.map((entry) => ({ ...entry, time: new Date(entry.at).toISOString(), message: logMessage(entry) })), null, 2)], { type: 'application/json' });
    const link = el('a', { href: URL.createObjectURL(blob), download: `cloudhop-logs-${new Date().toISOString().slice(0, 10)}.json` });
    document.body.append(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  };
  more.onclick = action(more, () => load(true));
  load().catch((error) => showToast(error.message));
  return el('section', { className: 'card flush' },
    el('div', { className: 'log-tools' },
      filter('Level', 'level', LEVEL_NAMES), filter('Source', 'source', SOURCE_NAMES),
      el('label', { className: 'grow' }, 'Search', search),
      el('div', { className: 'row log-actions' }, refresh, auto, download)),
    el('div', { className: 'row between', style: 'padding:8px 20px' }, count, text('span', 'Click a line for its details.', 'muted small')),
    list,
    el('div', { style: 'padding:12px 20px' }, more));
}

function renderProjectLogs(data) {
  clearTimeout(movePoll);
  setPage('projects', ...projectHeader(data.project, 'logs'), logsView(data.project.id));
}

function renderAllLogs() {
  currentProject = null;
  setPage('logs', pageHead({ title: 'Logs', subtitle: text('p', 'Everything Cloudhop did, every approval, pipeline report, move step and uptime change, across your projects.', 'muted') }), logsView(null));
}

async function renderHosting(data) {
  const { project, events } = data;
  clearTimeout(movePoll);
  const onPage = navLive();
  const [{ accounts }, { move }] = await Promise.all([api('/accounts'), api(`/projects/${project.id}/moves/latest`)]);
  if (!onPage()) return;
  setPage('projects', ...projectHeader(project, 'hosting'),
    whereItRunsCard(project, accounts),
    moveCard(project, accounts, move),
    domainCard(project),
    el('section', { className: 'card' }, cardHead('Activity'), feed(events)),
    deleteProjectCard(project));
  // Keep the page current while the agent works.
  if (move?.status === 'running') movePoll = setTimeout(() => { if (location.hash.startsWith(`#/p/${project.id}`)) renderProject(project.id, 'hosting'); }, 3000);
}

/* Platform status and the operator log */

const STATE_LOOK = { up: ['Operational', 'ok'], maintenance: ['Maintenance', 'info'], degraded: ['Degraded', 'warn'], down: ['Down', 'bad'], unknown: ['Not checked', ''] };
const TROUBLE = ['degraded', 'down'];

// Filled in once the statuses arrive; stays empty when every platform the user depends on is fine.
function platformAlert() {
  const slot = el('div', { ariaLive: 'polite' });
  api('/status/platforms').then(({ platforms, used }) => {
    const hit = platforms.filter((item) => used.includes(item.key) && TROUBLE.includes(item.state));
    if (!hit.length || !document.body.contains(slot)) return;
    slot.replaceChildren(notice(el('span', {}, `${hit.map((item) => `${item.name} is ${STATE_LOOK[item.state][0].toLowerCase()}`).join(', ')}. Your projects use ${hit.length === 1 ? 'it' : 'them'}, so deploys and moves there may fail. `,
      el('a', { href: '#/status' }, 'See platform status'))));
  }).catch(() => {});
  return slot;
}

function statusRow(item, used) {
  const [label, tone] = STATE_LOOK[item.state] ?? STATE_LOOK.unknown;
  const mine = used.includes(item.key);
  return el('li', { className: `status-row${mine && TROUBLE.includes(item.state) ? ' trouble' : ''}` },
    el('span', { className: 'status-logo' }, brandLogo(item.key, 18) ?? icon('cloud', 16)),
    el('div', { className: 'grow' },
      el('div', { className: 'row' }, text('strong', item.name), mine ? pill('You use this', 'brand') : null),
      text('div', item.description, 'muted small')),
    pill(label, tone),
    el('a', { href: item.page, target: '_blank', rel: 'noopener noreferrer', className: 'icon-link', ariaLabel: `${item.name} status page` }, icon('external', 14)));
}

async function renderStatus() {
  currentProject = null;
  const onPage = navLive();
  const [platformData, health] = await Promise.all([api('/status/platforms'), fetch('/api/health').then((response) => response.json()).catch(() => null)]);
  if (!onPage()) return;
  const { platforms, used, checkedAt } = platformData;
  const trouble = platforms.filter((item) => used.includes(item.key) && TROUBLE.includes(item.state));
  const groups = [...new Set(platforms.map((item) => item.group))];
  // Within a group: platforms with trouble first, then the ones you use, then by name.
  const rank = (item) => (TROUBLE.includes(item.state) ? 0 : 2) + (used.includes(item.key) ? 0 : 1);
  const jobs = { ok: ['Running', 'ok'], starting: ['Starting', 'info'], off: ['Off', ''], late: ['Late', 'warn'], stopped: ['Stopped', 'bad'] };
  const refresh = el('button', { className: 'ghost small' }, icon('refresh', 14), 'Refresh');
  refresh.onclick = action(refresh, () => renderStatus());
  setPage('status',
    pageHead({
      title: 'Platform status',
      subtitle: text('p', `From each platform's public status page, checked every 5 minutes. Last checked ${ago(checkedAt)}.`, 'muted'),
      actions: [refresh],
    }),
    trouble.length ? notice(`${trouble.map((item) => item.name).join(', ')} ${trouble.length === 1 ? 'has' : 'have'} problems, and your projects use ${trouble.length === 1 ? 'it' : 'them'}. Deploys, moves and checks there may fail until ${trouble.length === 1 ? 'it recovers' : 'they recover'}.`) : null,
    el('section', { className: 'card' },
      cardHead('Cloudhop', 'This server', health ? pill(health.ok ? 'Healthy' : 'Problem', health.ok ? 'ok' : 'bad') : pill('Not reachable', 'bad')),
      health ? el('div', { className: 'status-health' },
        el('div', {}, text('span', 'Process', 'muted small'), pill('Up', 'ok')),
        el('div', {}, text('span', 'Database', 'muted small'), pill(health.checks.database === 'ok' ? 'Reachable' : 'Failing', health.checks.database === 'ok' ? 'ok' : 'bad')),
        el('div', {}, text('span', 'Background jobs', 'muted small'), pill(...(jobs[health.checks.backgroundJobs] ?? [health.checks.backgroundJobs, ''])),
          health.lastJobRunAt ? text('span', `Last run ${ago(health.lastJobRunAt)}`, 'muted small') : null)) : null),
    el('div', { className: 'grid grid-2' }, ...groups.map((group) => el('section', { className: 'card' },
      cardHead(group),
      el('ul', { className: 'list' }, ...platforms.filter((item) => item.group === group)
        .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name)).map((item) => statusRow(item, used)))))));
}

const OPS_KINDS = {
  request_failed: ['Failed request', 'error'], exception: ['Exception', 'error'], provider_error: ['Provider error', 'warn'],
  slow_request: ['Slow request', 'warn'], warning: ['Warning', 'warn'],
};

async function renderOps(query = '') {
  currentProject = null;
  const kind = new URLSearchParams(query).get('kind') ?? '';
  const onPage = navLive();
  const data = await api(`/ops/logs${kind ? `?kind=${encodeURIComponent(kind)}` : ''}`);
  if (!onPage()) return;
  let { entries } = data;
  let next = entries.length === 100 ? entries[entries.length - 1].id : null;
  const list = el('div', { className: 'log-list', role: 'log' });
  const more = el('button', { className: 'ghost small' }, 'Load older');
  // Buttons are display:inline-flex, which beats the hidden attribute, so the row around it is hidden instead.
  const moreRow = el('div', { style: 'padding:12px 20px' }, more);
  const draw = () => {
    moreRow.hidden = !next;
    list.replaceChildren(...(entries.length ? entries.map((entry) => {
      const [label, level] = OPS_KINDS[entry.kind] ?? [entry.kind, 'info'];
      const when = new Date(entry.at);
      return el('details', { className: `log-row ops-row ${level}` },
        el('summary', {},
          text('time', `${when.toLocaleDateString([], { month: 'short', day: 'numeric' })} ${when.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`, 'log-time'),
          el('span', { className: `log-level ${level}` }, label),
          text('code', entry.route ?? '', 'log-source'),
          text('span', entry.message, 'log-message')),
        el('pre', { className: 'log-data' }, JSON.stringify({ route: entry.route, ...entry.detail }, null, 2)));
    }) : [el('p', { className: 'muted small', style: 'padding:16px' }, kind ? 'Nothing of this kind.' : 'Nothing logged. Failed and slow requests, exceptions and provider errors appear here.')]));
  };
  more.onclick = action(more, async () => {
    const page = await api(`/ops/logs?before=${next}${kind ? `&kind=${encodeURIComponent(kind)}` : ''}`);
    entries = [...entries, ...page.entries];
    next = page.entries.length === 100 ? page.entries[page.entries.length - 1].id : null;
    draw();
  });
  draw();
  const filter = el('select', { ariaLabel: 'Kind', onchange: (event) => { location.hash = event.target.value ? `#/ops?kind=${event.target.value}` : '#/ops'; } },
    el('option', { value: '', textContent: 'Everything' }), ...Object.entries(OPS_KINDS).map(([key, [label]]) => el('option', { value: key, textContent: label, selected: key === kind })));
  const refresh = el('button', { className: 'ghost small' }, icon('refresh', 14), 'Refresh');
  refresh.onclick = action(refresh, () => renderOps(query));
  const count = (key) => data.counts24h[key] ?? 0;
  setPage('ops',
    pageHead({
      title: 'Operator log',
      subtitle: text('p', `Problems in Cloudhop itself, for the people who run it. Secrets, tokens and env values are removed before anything is stored. Keeps the newest ${data.limits.rows.toLocaleString()} entries, up to ${data.limits.days} days.`, 'muted'),
      actions: [refresh],
    }),
    el('div', { className: 'grid grid-4' },
      kpi('alert', 'Failed requests, 24 h', String(count('request_failed') + count('exception')), text('div', `${count('exception')} exception${count('exception') === 1 ? '' : 's'}`, 'kpi-foot'), !count('request_failed') && !count('exception')),
      kpi('cloud', 'Provider errors, 24 h', String(count('provider_error')), text('div', '5xx and rate limits from platforms', 'kpi-foot'), !count('provider_error')),
      kpi('clock', 'Slow requests, 24 h', String(count('slow_request')), text('div', `Over ${data.limits.slowMs / 1000} s`, 'kpi-foot'), !count('slow_request')),
      kpi('refresh', 'Background jobs', { ok: 'Running', starting: 'Starting', off: 'Off', late: 'Late', stopped: 'Stopped' }[data.health.backgroundJobs] ?? data.health.backgroundJobs,
        text('div', data.health.lastJobRunAt ? `Last run ${ago(data.health.lastJobRunAt)}` : 'No run yet', 'kpi-foot'))),
    el('section', { className: 'card flush' },
      el('div', { className: 'log-tools' }, el('label', {}, 'Kind', filter)),
      list,
      moreRow));
}

/* Analyze */

function addCreditRow(container) {
  const row = el('div', { className: 'credit-row' });
  const cloud = el('select', { ariaLabel: 'Cloud' }, CLOUDS.map((key) => el('option', { value: key, textContent: CLOUD_NAMES[key] })));
  const amount = el('input', { type: 'number', min: '1', placeholder: 'Amount in USD', ariaLabel: 'Amount in USD', required: true });
  const expires = el('input', { type: 'date', ariaLabel: 'Expiry date', required: true });
  const remove = el('button', { type: 'button', className: 'plain small', ariaLabel: 'Remove credit', onclick: () => row.remove() }, icon('x', 15));
  row.append(cloud, amount, expires, remove);
  container.append(row);
}

function detectedCard(data) {
  const { map } = data;
  const rows = [
    ...map.services.map((service) => ['server', service.path === '.' ? 'App' : service.path, `${service.framework ?? service.runtime}, ${service.kind}${service.port ? `, port ${service.port}` : ''}`, service.evidence[0]]),
    ...map.datastores.map((store) => ['folder', store.kind, 'Datastore', store.evidence[0]]),
    ...map.workers.map((worker) => ['refresh', 'Background worker', '', worker.evidence]),
  ];
  return el('section', { className: 'card' },
    cardHead('What it needs'),
    rows.length
      ? el('ul', { className: 'list' }, ...rows.map(([iconName, name, detail, source]) => el('li', { className: 'row' },
        icon(iconName, 15), el('div', { className: 'grow' }, text('strong', name), detail ? text('div', detail, 'muted small') : null), evidence(source))))
      : text('p', 'Nothing recognized.', 'muted'),
    map.envVars.length ? el('div', { className: 'stack tight', style: 'margin-top:14px' }, text('span', 'Environment variables to set', 'muted small'), text('code', map.envVars.join(', '))) : null);
}

function portabilityCard({ verdict, worst, items }) {
  return el('section', { className: 'card' },
    cardHead('Switching clouds', null, pill(verdict, TIERS[worst][1])),
    el('ul', { className: 'list' }, ...items.map((item) => el('li', { className: 'stack tight' },
      el('div', { className: 'row between' }, text('strong', item.name), pill(TIERS[item.tier][0], TIERS[item.tier][1])),
      text('p', item.why, 'muted small'), evidence(item.evidence)))));
}

function planCard(plan, best) {
  const { credit } = plan;
  return el('article', { className: `card plan ${best ? 'best' : ''}` },
    el('div', { className: 'row' }, best ? pill('Best fit', 'brand') : null, plan.deployable ? pill('Can deploy', 'ok') : pill('Estimate only')),
    el('div', { className: 'stack tight' }, text('h3', plan.name), text('p', plan.note, 'muted small')),
    el('div', {}, text('div', money(plan.monthly), 'price'), text('span', `per month, likely ${money(plan.low)} to ${money(plan.high)}`, 'muted small')),
    el('div', { className: 'plan-stats' },
      el('div', {}, text('span', 'You pay in 12 months'), text('b', money(credit.outOfPocket12))),
      credit.total ? el('div', {}, text('span', 'Covered by credits'), text('b', `${credit.coveredMonths >= 120 ? '120+' : credit.coveredMonths} months`)) : null,
      credit.total ? el('div', {}, text('span', 'Credits expire unused'), text('b', money(credit.wasted))) : null),
    el('details', {}, text('summary', 'Cost breakdown'),
      plan.lines.map((line) => el('div', { className: 'cost-line' }, text('span', line.label), text('span', money(line.amount))))));
}

function renderAnalyze() {
  currentProject = null;
  const [repoLabel, repo] = field('Public GitHub repo', { required: true, placeholder: 'owner/name', spellcheck: false, autocomplete: 'off' });
  const [trafficLabel, traffic] = field('Requests per day', { type: 'number', min: '0', value: '1000' });
  const credits = el('div');
  const addCredit = el('button', { type: 'button', className: 'ghost small', onclick: () => addCreditRow(credits) }, icon('plus', 14), 'Add credit');
  const submit = el('button', {}, icon('search', 15), 'Analyze');
  const results = el('div', { className: 'stack', ariaLive: 'polite' });
  const form = el('form', { className: 'card stack' },
    el('div', { className: 'fields' }, repoLabel, trafficLabel),
    el('div', { className: 'stack tight' }, text('h2', 'Cloud credits', 'h3'), text('p', 'Plans are ranked by what you actually pay after credits.', 'hint'), credits, el('div', {}, addCredit)),
    el('div', {}, submit));
  form.onsubmit = action(submit, async () => {
    const creditList = [...credits.children].map((row) => {
      const [cloud, amount, expiresOn] = row.querySelectorAll('select, input');
      return { cloud: cloud.value, amount: Number(amount.value), expiresOn: expiresOn.value };
    });
    const data = await api('/analyze', { method: 'POST', body: { repo: repo.value, requestsPerDay: Number(traffic.value), credits: creditList } });
    const notes = [...data.warnings, ...data.map.unknowns, ...data.deployIssues];
    results.replaceChildren(...[
      text('h2', data.repo),
      ...notes.map((note) => notice(note)),
      el('div', { className: 'grid grid-2' }, detectedCard(data), portabilityCard(data.portability)),
      el('div', { className: 'row between' }, text('h2', 'Ranked plans'), text('span', 'Unverified price estimates', 'muted small')),
      data.excluded.length ? notice(`Not priced: ${data.excluded.join(', ')}`) : null,
      el('div', { className: 'plan-grid' }, ...data.plans.map((plan, index) => planCard(plan, index === 0))),
    ].filter(Boolean));
  });
  setPage('analyze', pageHead({ title: 'Analyze a repo', subtitle: text('p', 'See what an app needs, what it costs on each cloud, and how hard it is to move.', 'muted') }), form, results);
}

/* Routing */

// Each navigation takes a ticket; a ticket stays current until the next navigation. (Tested in route.test.mjs.)
function navTicket() {
  const mine = ++navTicket.latest;
  return () => mine === navTicket.latest;
}
navTicket.latest = 0;
// For a page renderer: true while no navigation has happened since it started, so a slow response that arrives after
// the user moved on is dropped instead of drawn over the page they are on.
function navLive() {
  const mine = navTicket.latest;
  return () => mine === navTicket.latest;
}

async function route() {
  showToast(null);
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?');
  const parts = path.split('/');
  if (!user) {
    // A signed-out visit to the plain address shows the homepage; its buttons come back to #/signin. Any other
    // link (sign-in errors, #/denied, a deep link) still shows the sign-in screen.
    if (!path && !location.search) return location.replace('home.html');
    // A deep link (an assistant's approval link, say) is kept for after sign-in, which otherwise lands on Home.
    rememberReturn(location.hash);
    return renderGate(parts[0] === 'denied');
  }
  // Slow pages show a placeholder after a moment; fast ones never flash it. Only the newest navigation may draw it,
  // so leaving a slow page never covers the next one.
  const current = navTicket();
  const section = { accounts: 'accounts', profile: 'profile', projects: 'projects', p: 'projects', status: 'status', ops: 'ops' }[parts[0]] ?? 'home';
  const skeletonTimer = parts[0] === 'analyze' || parts[0] === 'logs' ? null : setTimeout(() => { if (current()) setPage(section, skeleton(parts[0] || 'home')); }, 180);
  try {
    if (parts[0] === 'analyze') renderAnalyze();
    else if (parts[0] === 'accounts') await renderAccounts(query);
    else if (parts[0] === 'logs') renderAllLogs();
    else if (parts[0] === 'status') await renderStatus();
    else if (parts[0] === 'ops') await renderOps(query);
    else if (parts[0] === 'profile') await renderProfile();
    else if (parts[0] === 'projects') await renderProjects(query === 'new');
    else if (parts[0] === 'p' && parts[1]) {
      await renderProject(parts[1], parts[2]);
      // An assistant's proposal link (#/p/<id>?ask=...): open the same approval dialog as typing it here. It still
      // needs the Approve click, and destroy still needs the cloud typed.
      const ask = new URLSearchParams(query).get('ask');
      // The page is drawn: stop the loading placeholder now, or a slow proposal would let it cover the page.
      clearTimeout(skeletonTimer);
      if (ask && current()) {
        history.replaceState(null, '', `#/${path}`);
        await propose(projectsCache.find((project) => project.id === parts[1]) ?? { id: parts[1] }, ask.slice(0, 200), undefined, undefined, current);
      }
    }
    // The homepage's buttons lead to #/signin, also for someone who is signed in already.
    else if (['', 'signin', 'denied'].includes(parts[0])) {
      if (parts[0]) history.replaceState(null, '', '#/');
      await renderHome(query === 'welcome');
    }
    else {
      currentProject = null;
      setPage('', el('div', { className: 'empty' }, el('h1', {}, 'There is no page here'), text('p', 'The link may be old or mistyped.', 'muted'), el('a', { href: '#/' }, 'Go to Home')));
    }
  } catch (error) {
    if (error.quiet) return;
    // A placeholder still on screen would spin forever; swap it for the error and a way to try again.
    // So would the page the user just left, or the logo on a first visit.
    if (current() && (root.querySelector('.skel') || location.hash !== setPage.lastHash)) {
      currentProject = null;
      setPage(section, el('div', { className: 'empty', role: 'alert' }, text('h1', 'This page did not load'), text('p', error.message || 'Try again in a moment.', 'muted'),
        el('div', { className: 'row' }, el('button', { onclick: () => route() }, icon('undo', 15), 'Try again'), el('a', { href: '#/projects' }, 'Go to Projects'))));
    } else showToast(error.message);
  } finally {
    clearTimeout(skeletonTimer);
  }
}

// Grey shapes in the layout the page is about to show, so nothing jumps when it arrives.
const skelBar = (width, className = '') => el('div', { className: `skel ${className}`, style: `width:${width}` });
const skelRows = (count, cols = 3) => el('div', { className: 'skel-rows' }, ...Array.from({ length: count }, (_, row) => el('div', { className: 'skel-row' },
  el('div', { className: 'skel-avatar skel' }), el('div', { className: 'stack tight grow' }, skelBar(`${55 - (row % 3) * 10}%`), skelBar(`${30 + (row % 2) * 10}%`, 'thin')),
  ...Array.from({ length: cols - 1 }, () => skelBar('64px', 'hide-sm')))));
const skelCard = (...children) => el('div', { className: 'card stack' }, ...children);

function skeleton(page = 'home') {
  const head = (withButton = true) => el('div', { className: 'row between skel-head' }, el('div', { className: 'stack tight grow' }, skelBar('min(320px, 60%)', 'title'), skelBar('min(220px, 40%)', 'thin')), withButton ? skelBar('120px', 'pill hide-sm') : null);
  const kpis = el('div', { className: 'grid grid-4' }, ...[1, 2, 3, 4].map(() => skelCard(skelBar('45%', 'thin'), skelBar('60%', 'title'), skelBar('70%', 'thin'))));
  const shapes = {
    home: () => [head(), skelCard(skelBar('30%'), skelRows(2, 1)), kpis, el('div', { className: 'grid grid-main' }, skelCard(skelRows(4)), skelCard(skelRows(4, 1)))],
    projects: () => [head(), el('div', { className: 'card' }, skelBar('min(280px, 70%)', 'field'), skelRows(5, 4))],
    accounts: () => [head(), ...[3, 2, 2].map((rows) => skelCard(el('div', { className: 'row between' }, skelBar('30%'), skelBar('60px', 'pill')), skelRows(rows)))],
    profile: () => [head(false), el('div', { className: 'grid grid-2' }, skelCard(skelBar('30%'), skelBar('100%', 'field'), skelBar('100%', 'field')), skelCard(skelBar('40%'), skelRows(3, 1)))],
    p: () => [el('div', { className: 'stack tight' }, skelBar('140px', 'thin'), head()), el('div', { className: 'skel-tabs' }, ...[80, 70, 96, 110].map((width) => skelBar(`${width}px`))), kpis,
      el('div', { className: 'grid grid-main' }, skelCard(skelBar('30%'), skelBar('100%', 'block')), skelCard(skelBar('40%'), skelRows(3, 1)))],
  };
  return el('div', { className: 'stack skeleton', ariaBusy: 'true', ariaLabel: 'Loading', role: 'status' }, ...(shapes[page] ?? shapes.home)());
}

document.body.append(palette, proposalDialog);

async function start() {
  try {
    const [offered, me] = await Promise.all([fetch('/api/auth/methods'), fetch('/api/auth/me')]);
    if (!offered.ok || (!me.ok && me.status !== 401)) throw new Error('Backend not ready');
    methods = await offered.json();
    if (me.ok) user = (await me.json()).user;
  } catch {
    // Not the sign-in screen: the user may well be signed in, and nothing is wrong with the setup.
    const retry = el('button', {}, icon('undo', 15), 'Try again');
    retry.onclick = action(retry, start);
    root.replaceChildren(el('main', { className: 'empty', role: 'alert' }, text('h1', 'Cloudhop is not answering'),
      text('p', 'It may be restarting. Your apps keep running meanwhile. Try again in a moment.', 'muted'), retry));
    return;
  }
  window.addEventListener('hashchange', route);
  // Back from GitHub sign-in (which lands on Home): carry on to the link that asked for it.
  const back = user ? takeReturn() : null;
  if (back) history.replaceState(null, '', back);
  route();
}
start();
