// Turns manifest files into a provider-neutral service map. Pure: no network.
// Repo content is untrusted, so it is only ever matched against fixed tables.

const code = (service, why) => ({ binding: { service, tier: 'code', why } });
const redesign = (service, why) => ({ binding: { service, tier: 'redesign', why } });
const blocked = (service, why) => ({ binding: { service, tier: 'blocked', why } });
const web = (framework) => ({ framework, kind: 'web' });
const stat = (framework) => ({ framework, kind: 'static' });
// A hosted backend the app calls over the network: it keeps working from any host once its variables move.
const keep = (service, why) => ({ binding: { service, tier: 'auto', why } });
const CONVEX = keep('Convex', 'Functions and data stay on Convex. A build that runs convex deploy needs CONVEX_DEPLOY_KEY as a secret on the new host');
const SUPABASE = keep('Supabase', 'Keeps calling Supabase. Move its URL and anon key; the service_role key stays a server-only secret');
const APPWRITE = keep('Appwrite', 'Keeps calling Appwrite. Add the new domain as a web platform in the Appwrite project');
const POCKETBASE = keep('PocketBase', 'Keeps calling your PocketBase server, which runs on any host with a persistent disk');

const NODE_DEPS = {
  next: web('Next.js'), nuxt: web('Nuxt'), express: web('Express'), fastify: web('Fastify'),
  '@nestjs/core': web('NestJS'), hono: web('Hono'), koa: web('Koa'), '@remix-run/node': web('Remix'),
  '@angular/core': stat('Angular'), '@vue/cli-service': stat('Vue CLI'),
  vite: stat('Vite'), astro: stat('Astro'), 'react-scripts': stat('Create React App'),
  pg: { datastore: 'postgres' }, postgres: { datastore: 'postgres' }, mysql: { datastore: 'mysql' },
  mysql2: { datastore: 'mysql' }, mongoose: { datastore: 'mongodb' }, mongodb: { datastore: 'mongodb' },
  redis: { datastore: 'redis' }, ioredis: { datastore: 'redis' },
  'better-sqlite3': { datastore: 'sqlite' }, sqlite3: { datastore: 'sqlite' },
  bullmq: { datastore: 'redis', worker: true }, bull: { datastore: 'redis', worker: true },
  'aws-sdk': code('AWS SDK v2', 'Calls need review for AWS-only services'),
  '@aws-sdk/client-s3': code('S3 SDK', 'Swap client or use S3-compatible endpoint'),
  '@aws-sdk/client-sqs': code('SQS', 'Replace with target queue service'),
  '@aws-sdk/client-sns': code('SNS', 'Replace with target pub/sub service'),
  '@aws-sdk/client-ses': code('SES', 'Change email provider; sender reputation does not move'),
  '@aws-sdk/client-bedrock-runtime': code('Bedrock', 'Swap model client'),
  '@aws-sdk/client-secrets-manager': code('Secrets Manager', 'Read secrets from environment instead'),
  '@aws-sdk/client-dynamodb': redesign('DynamoDB', 'No equal API elsewhere; data model must change'),
  '@aws-sdk/client-cognito-identity-provider': redesign('Cognito', 'User pools have no direct equal elsewhere'),
  '@aws-sdk/client-sfn': redesign('Step Functions', 'Workflows must be rebuilt'),
  '@aws-sdk/client-kms': blocked('KMS', 'Keys cannot be exported; re-encrypt data'),
  '@google-cloud/storage': code('Cloud Storage SDK', 'Swap client'),
  '@google-cloud/pubsub': code('Pub/Sub', 'Replace with target queue service'),
  '@google-cloud/vertexai': code('Vertex AI', 'Swap model client'),
  '@google-cloud/firestore': redesign('Firestore', 'No equal API elsewhere; data model must change'),
  'firebase-admin': redesign('Firebase', 'Auth and Firestore have no direct equal elsewhere'),
  '@google-cloud/bigquery': redesign('BigQuery', 'Queries and pipelines must be rebuilt'),
  '@azure/storage-blob': code('Blob Storage SDK', 'Swap client'),
  '@azure/service-bus': code('Service Bus', 'Replace with target queue service'),
  '@azure/cosmos': redesign('Cosmos DB', 'No equal API elsewhere; data model must change'),
  convex: CONVEX, '@supabase/supabase-js': SUPABASE, '@supabase/ssr': SUPABASE, appwrite: APPWRITE, 'node-appwrite': APPWRITE, pocketbase: POCKETBASE,
  firebase: keep('Firebase client', 'Keeps calling Firebase. Add the new domain to Authentication, Authorized domains'),
  '@nhost/nhost-js': keep('Nhost', 'Keeps calling Nhost. Add the new domain to its allowed redirect URLs'),
};

const PYTHON_DEPS = {
  django: web('Django'), flask: web('Flask'), fastapi: web('FastAPI'), streamlit: web('Streamlit'),
  psycopg: { datastore: 'postgres' }, psycopg2: { datastore: 'postgres' },
  'psycopg2-binary': { datastore: 'postgres' }, asyncpg: { datastore: 'postgres' },
  pymysql: { datastore: 'mysql' }, mysqlclient: { datastore: 'mysql' }, aiomysql: { datastore: 'mysql' },
  pymongo: { datastore: 'mongodb' }, motor: { datastore: 'mongodb' },
  redis: { datastore: 'redis' }, rq: { datastore: 'redis', worker: true }, celery: { worker: true },
  boto3: code('AWS SDK', 'Calls need review for AWS-only services'),
  'google-cloud-storage': code('Cloud Storage SDK', 'Swap client'),
  'google-cloud-pubsub': code('Pub/Sub', 'Replace with target queue service'),
  'google-cloud-firestore': redesign('Firestore', 'No equal API elsewhere; data model must change'),
  'google-cloud-bigquery': redesign('BigQuery', 'Queries and pipelines must be rebuilt'),
  'firebase-admin': redesign('Firebase', 'Auth and Firestore have no direct equal elsewhere'),
  'azure-storage-blob': code('Blob Storage SDK', 'Swap client'),
  'azure-cosmos': redesign('Cosmos DB', 'No equal API elsewhere; data model must change'),
  convex: CONVEX, supabase: SUPABASE, appwrite: APPWRITE, pocketbase: POCKETBASE,
};

const COMPOSE_IMAGES = {
  postgres: 'postgres', postgis: 'postgres', mysql: 'mysql', mariadb: 'mysql', redis: 'redis', valkey: 'redis',
  mongo: 'mongodb', minio: 'objects', rabbitmq: 'rabbitmq', elasticsearch: 'elasticsearch', kafka: 'kafka',
};

const OTHER_RUNTIMES = {
  'pom.xml': 'java', 'build.gradle': 'java', 'build.gradle.kts': 'java', 'go.mod': 'go',
  Gemfile: 'ruby', 'Cargo.toml': 'rust', 'composer.json': 'php',
};
const ENV_FILES = new Set(['.env.example', '.env.sample', '.env.template']); // Never a real .env: it holds secrets.
const COMPOSE_FILES = new Set(['docker-compose.yml', 'docker-compose.yaml', 'compose.yml', 'compose.yaml']);

export const MANIFESTS = new Set([
  'package.json', 'pnpm-workspace.yaml', 'requirements.txt', 'pyproject.toml', 'schema.prisma', 'Dockerfile', 'Procfile',
  ...ENV_FILES, ...COMPOSE_FILES, ...Object.keys(OTHER_RUNTIMES),
]);

const SPLIT_REQUIREMENTS = /(^|\/)requirements\/(base|common|main|prod|production)\.txt$/;
// Read only to find how a Python app starts, never to run it.
const ENTRY_FILES = new Set(['main.py', 'app.py', 'server.py', 'manage.py', 'streamlit_app.py']);
const MAX_ENTRY_FILES = 10;
export const BUILT_IN = ['node', 'python', 'static']; // Runtimes generate.dockerfileFor can write a Dockerfile for.
// Where each static framework's build puts the site. Angular's folder is named after the project, so it is looked up.
export const STATIC_OUTPUT = { 'Create React App': 'build', SvelteKit: 'build', Angular: null };
const PLAIN_PATH = /^[A-Za-z0-9_./-]+$/; // Safe to write in a Dockerfile command.
const PRISMA = { postgresql: 'postgres', postgres: 'postgres', mysql: 'mysql', mongodb: 'mongodb', sqlite: 'sqlite' };
// Frameworks whose build output starts the same way in every project, for a package.json without a start script.
const NODE_START = { 'Next.js': ['npx', 'next', 'start'], Nuxt: ['node', '.output/server/index.mjs'] };

const SKIP = /(^|\/)(node_modules|vendor|dist|build|tests?|__tests__|fixtures|\.[^/]+)\//;
const SIDE = /(^|\/)(examples?|samples?|docs)\//; // Skipped unless the repo has nothing else.
export const MAX_FILES = 40; // Workers free plan allows 50 subrequests per request.
const MAX_BYTES = 200_000;
const SCHEMES = { 'postgres://': 'postgres', 'postgresql://': 'postgres', 'mysql://': 'mysql', 'mongodb://': 'mongodb', 'redis://': 'redis', 'rediss://': 'redis', 'mongodb+srv://': 'mongodb' };

// Picks the manifest files worth reading, shallowest first, within the subrequest budget. Then, for a Python app, the few
// files that can hold its start, and for a repo with no manifest, the page of a plain HTML site.
export function selectManifests(entries) {
  const small = entries
    .filter((entry) => (entry.size ?? 0) <= MAX_BYTES && !SKIP.test(entry.path))
    .sort((a, b) => a.path.split('/').length - b.path.split('/').length);
  const manifests = small.filter((entry) => MANIFESTS.has(baseName(entry.path)) || SPLIT_REQUIREMENTS.test(entry.path));
  const main = manifests.filter((entry) => !SIDE.test(entry.path));
  const wanted = main.length ? main : manifests;
  let more = [];
  if (wanted.some((entry) => /(\.txt|pyproject\.toml)$/.test(entry.path))) {
    // An app in docs or examples must not be started instead of the real one, unless the repo has nothing else.
    const side = SIDE.test(wanted[0].path);
    more = small.filter((entry) => ENTRY_FILES.has(baseName(entry.path)) && (side || !SIDE.test(entry.path))).slice(0, MAX_ENTRY_FILES);
  } else if (!wanted.length) more = small.filter((entry) => entry.path === 'index.html');
  return { selected: [...wanted, ...more].slice(0, MAX_FILES), total: wanted.length };
}

const baseName = (path) => path.slice(path.lastIndexOf('/') + 1);
const dirName = (path) => (path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '.');

function lineOf(text, needle) {
  const wanted = needle.toLowerCase();
  const index = text.split('\n').findIndex((line) => line.toLowerCase().includes(wanted));
  return index === -1 ? null : index + 1;
}

// A package.json section, or {} when it is missing or not an object (repo content is untrusted).
const table = (obj, key) => (obj[key] && typeof obj[key] === 'object' && !Array.isArray(obj[key]) ? obj[key] : {});

// The part of a Dockerfile that ends up running: its last stage, then the earlier stages that one is built from. Also the
// image it all starts from, and the lines before the first FROM.
function finalStage(text) {
  let shared = '';
  let last = null;
  const named = new Map();
  for (const part of text.split(/^(?=[ \t]*FROM[ \t])/im)) {
    const start = part.match(/^[ \t]*FROM[ \t]+(?:--[^ \t\r\n]+[ \t]+)*([^ \t\r\n]+)(?:[ \t]+AS[ \t]+([^ \t\r\n]+))?/i);
    if (!start) {
      shared += part;
      continue;
    }
    const parent = named.get(start[1].toLowerCase());
    last = { part, image: parent ? parent.image : start[1], parent };
    if (start[2]) named.set(start[2].toLowerCase(), last);
  }
  const image = last?.image ?? '';
  const parts = [];
  for (; last; last = last.parent) parts.push(last.part);
  return [parts.join('\n'), image, shared];
}

// The first TCP port of the first EXPOSE that names one, also through a variable set in the same file. A web server image
// that names none listens on its usual port. Stages that only build or test the app do not count.
function dockerfilePort(file) {
  const [stage, base, shared] = finalStage(file);
  const text = `${stage}\n${shared}`;
  const tokens = [...text.matchAll(/^[ \t]*EXPOSE[ \t]+([^\r\n]+)/gim)].flatMap(([, ports]) => ports.split('#')[0].split(/\s+/).filter(Boolean)).slice(0, 50);
  for (let token of tokens) {
    const variable = token.match(/^\$(?:\{([A-Za-z_][A-Za-z0-9_]*)(?::-([0-9]{1,5}))?\}|([A-Za-z_][A-Za-z0-9_]*))(?:\/tcp)?$/);
    if (variable) {
      const value = text.match(new RegExp(`^[ \\t]*(?:ENV|ARG)[ \\t][^\\r\\n]*?\\b${variable[1] ?? variable[3]}[= \\t]+["']?([0-9]{1,5})\\b`, 'm'));
      token = value ? value[1] : variable[2] ?? '';
    }
    const port = Number(token.match(/^([0-9]{1,5})(?:\/tcp)?$/i)?.[1]);
    if (port >= 1 && port <= 65535) return port;
  }
  const image = base.split('/').at(-1).split(/[:@]/)[0].toLowerCase();
  return new Map([['nginx-unprivileged', 8080], ['nginx', 80], ['httpd', 80], ['caddy', 80]]).get(image) ?? null;
}

// The command that starts a Python web app, from its framework and entry file, or null. {port} is filled in later.
function pythonStart(service, entries) {
  const prefix = service.path === '.' ? '' : `${service.path}/`;
  for (const { path, text } of entries) {
    const relative = path.slice(prefix.length);
    if (!path.startsWith(prefix) || !/^([A-Za-z0-9_]+\/)*[A-Za-z0-9_]+\.py$/.test(relative)) continue;
    const folder = dirName(relative);
    if (service.framework === 'Streamlit' && /^(import|from) streamlit\b/m.test(text)) {
      return ['streamlit', 'run', relative, '--server.port', '{port}', '--server.address', '0.0.0.0'];
    }
    if (service.framework === 'Django' && baseName(relative) === 'manage.py') {
      const settings = text.match(/DJANGO_SETTINGS_MODULE["'],\s*["']([A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)*?)\.settings/);
      if (settings) return ['gunicorn', '--bind', '0.0.0.0:{port}', ...(folder === '.' ? [] : ['--chdir', folder]), `${settings[1]}.wsgi`];
    }
    const app = text.match(/^([A-Za-z0-9_]+)[ \t]*(?::[^=\r\n]+)?=[ \t]*(?:[A-Za-z0-9_]+\.)?(FastAPI|Flask)\(/m);
    if (app && app[2] === service.framework) {
      const inSrc = relative.startsWith('src/');
      const target = `${(inSrc ? relative.slice(4) : relative).slice(0, -3).replaceAll('/', '.')}:${app[1]}`;
      if (app[2] === 'FastAPI') return ['uvicorn', target, '--host', '0.0.0.0', '--port', '{port}', ...(inSrc ? ['--app-dir', 'src'] : [])];
      return ['gunicorn', '--bind', '0.0.0.0:{port}', ...(inSrc ? ['--chdir', 'src'] : []), target];
    }
  }
  return null;
}

// Whether Cloudhop knows how to start this service.
export function starts(service) {
  return Boolean(service.hasDockerfile || service.kind === 'static' || service.hasStart || service.start
    || ['FastAPI', 'Flask', 'Django'].includes(service.framework) || !BUILT_IN.includes(service.runtime));
}

// Every finding keeps file and line so the user can check why it was detected.
export function analyzeFiles(files) {
  const services = new Map();
  const datastores = new Map();
  const bindings = new Map();
  const workers = [];
  const envVars = new Set();
  const unknowns = [];
  const entries = [];
  const commands = new Map();
  const roots = new Map();
  const generated = new Set();
  const packages = new Map(); // Package name to folder.
  const uses = new Map(); // Folder to the packages it uses.
  let rootBuild = false;

  // The folders to build for an app: the packages of this repo it uses first, itself last.
  const buildOrder = (dir, done) => {
    if (done.has(dir)) return [];
    done.add(dir);
    const first = (uses.get(dir) ?? []).filter((name) => packages.has(name)).flatMap((name) => buildOrder(packages.get(name), done));
    return [...first, dir];
  };

  const serviceAt = (dir) => {
    if (!services.has(dir)) {
      services.set(dir, { path: dir, runtime: null, framework: null, kind: null, port: null, hasDockerfile: false, hasStart: false, start: null, requirements: null, workspace: null, evidence: [] });
    }
    return services.get(dir);
  };
  const addDatastore = (kind, evidence) => {
    if (!datastores.has(kind)) datastores.set(kind, { kind, evidence: [] });
    datastores.get(kind).evidence.push(evidence);
  };

  const applyDep = (signal, dep, file, text, service, productionDep, line = null) => {
    const evidence = { file, line: line || lineOf(text, dep), detail: dep };
    if (signal.framework && (!service.kind || signal.kind === 'web')) {
      service.framework = signal.framework;
      service.kind = signal.kind;
      service.evidence.push(evidence);
    }
    if (!productionDep) return;
    if (signal.datastore) addDatastore(signal.datastore, evidence);
    if (signal.worker) workers.push({ path: service.path, evidence });
    if (signal.binding && !bindings.has(signal.binding.service)) {
      bindings.set(signal.binding.service, { ...signal.binding, evidence });
    }
  };

  for (const { path, text } of files) {
    const name = baseName(path);
    let dir = dirName(path);

    if (name === 'package.json') {
      let pkg;
      try {
        pkg = JSON.parse(text);
      } catch {
        unknowns.push(`Could not parse ${path}`);
        continue;
      }
      if (!pkg || typeof pkg !== 'object' || Array.isArray(pkg)) pkg = {};
      const prod = Object.keys(table(pkg, 'dependencies'));
      const dev = Object.keys(table(pkg, 'devDependencies'));
      const all = [...prod, ...dev];
      uses.set(dir, [...all, ...Object.keys(table(pkg, 'peerDependencies')), ...Object.keys(table(pkg, 'optionalDependencies'))]);
      const { start, build } = table(pkg, 'scripts');
      if (dir === '.') rootBuild = typeof build === 'string' && build !== '';
      else if (typeof pkg.name === 'string' && PLAIN_PATH.test(dir)) packages.set(pkg.name, dir);
      // A development server is not a way to run the app for its users.
      const hasStart = typeof start === 'string' && start !== '' && !/\b(ng serve|vue-cli-service serve|expo start)\b/.test(start);
      const manager = (typeof pkg.packageManager === 'string' ? pkg.packageManager : '').split('@')[0];
      if (Object.hasOwn(pkg, 'workspaces') || all.includes('turbo')) {
        roots.set(dir, { manager: roots.get(dir)?.manager ?? (['pnpm', 'yarn'].includes(manager) ? manager : 'npm'), turbo: all.includes('turbo') });
      }
      const framework = all.some((dep) => Object.hasOwn(NODE_DEPS, dep) && NODE_DEPS[dep].framework);
      if (!framework && (prod.includes('expo') || prod.includes('react-native'))) {
        unknowns.push(`${dir}: a mobile app, which Cloudhop does not deploy`);
        continue;
      }
      const isApp = hasStart || framework || all.includes('@sveltejs/kit');
      if (!isApp) continue; // Workspace root or shared library, not something that runs.
      const service = serviceAt(dir);
      service.runtime = 'node';
      service.hasStart = hasStart;
      for (const dep of prod) if (Object.hasOwn(NODE_DEPS, dep)) applyDep(NODE_DEPS[dep], dep, path, text, service, true);
      for (const dep of dev) if (Object.hasOwn(NODE_DEPS, dep)) applyDep(NODE_DEPS[dep], dep, path, text, service, false);
      if (all.includes('@sveltejs/kit')) {
        service.framework = 'SvelteKit';
        service.kind = all.includes('@sveltejs/adapter-static') ? 'static' : 'web';
        service.evidence.push({ file: path, line: lineOf(text, '@sveltejs/kit'), detail: '@sveltejs/kit' });
        if (all.includes('@sveltejs/adapter-node') && !hasStart) service.start = ['node', 'build'];
      }
      if (!hasStart) service.start ??= NODE_START[service.framework] ?? null; // The project's own start script always wins.
    } else if (name === 'pnpm-workspace.yaml') {
      roots.set(dir, { manager: 'pnpm', turbo: roots.get(dir)?.turbo ?? false });
    } else if (ENTRY_FILES.has(name)) {
      entries.push({ path, text });
    } else if (name === 'schema.prisma') {
      const source = text.match(/\bdatasource\s+[A-Za-z0-9_]+\s*\{[^}]{0,2000}?\bprovider\s*=\s*"([a-z]+)"/)?.[1];
      if (source && Object.hasOwn(PRISMA, source)) addDatastore(PRISMA[source], { file: path, line: lineOf(text, `"${source}"`), detail: `provider ${source}` });
    } else if (name === 'requirements.txt' || name === 'pyproject.toml' || SPLIT_REQUIREMENTS.test(path)) {
      const split = name !== 'requirements.txt' && name !== 'pyproject.toml';
      if (split) dir = dirName(dir);
      // Kept with its line: the file may spell it psycopg2_binary, so searching for the key would miss it.
      const deps = text.split('\n')
        .flatMap((line, index) => {
          const inline = name === 'pyproject.toml' && line.match(/^\s*dependencies\s*=\s*\[(.*)/);
          const names = inline ? [...inline[1].matchAll(/["']([A-Za-z0-9][A-Za-z0-9_.-]*)/g)].map((match) => match[1]) : [line.match(/^\s*["']?([A-Za-z0-9][A-Za-z0-9_.-]*)/)?.[1]];
          return names.map((found) => [found?.toLowerCase().replace(/[-_.]+/g, '-'), index + 1]);
        })
        .filter(([dep]) => dep && Object.hasOwn(PYTHON_DEPS, dep));
      // A pyproject without a framework is usually a workspace root or library, not something that runs.
      const isApp = name !== 'pyproject.toml' || services.has(dir) || deps.some(([dep]) => PYTHON_DEPS[dep].framework);
      if (!isApp) continue;
      const service = serviceAt(dir);
      service.runtime = 'python';
      if (name === 'requirements.txt') service.requirements = name;
      else if (split && service.requirements !== 'requirements.txt' && (!service.requirements || name.startsWith('prod'))) service.requirements = `requirements/${name}`;
      for (const [dep, line] of deps) applyDep(PYTHON_DEPS[dep], dep, path, text, service, true, line);
    } else if (name === 'Dockerfile') {
      const service = serviceAt(dir);
      service.hasDockerfile = true;
      service.runtime ??= 'container';
      service.port = dockerfilePort(text);
      // Only the ones written to build from the whole repo. Older ones expect just the app's own folder.
      if (text.startsWith('# Generated by Cloudhop') && text.split('\n').some((line) => line.trimEnd() === `WORKDIR /app/${dir}`)) generated.add(dir);
    } else if (name === 'Procfile') {
      const command = text.match(/^web:[ \t]*([^\r\n]+)/m)?.[1];
      if (command) commands.set(dir, command.trim());
      if (/^worker:/m.test(text)) workers.push({ path: dir, evidence: { file: path, line: lineOf(text, 'worker:'), detail: 'worker' } });
    } else if (COMPOSE_FILES.has(name)) {
      text.split('\n').forEach((line, index) => {
        const image = line.match(/^\s*image:\s*["']?(?:[\w.-]+(?::\d+)?\/)*([\w.-]+)/)?.[1]?.toLowerCase();
        if (image && Object.hasOwn(COMPOSE_IMAGES, image)) addDatastore(COMPOSE_IMAGES[image], { file: path, line: index + 1, detail: `image ${image}` });
      });
    } else if (ENV_FILES.has(name)) {
      text.split('\n').forEach((line, index) => {
        const match = line.match(/^\s*(?:export\s+)?([A-Z][A-Z0-9_]*)\s*=\s*["']?([A-Za-z][A-Za-z0-9+.-]*:\/\/)?/);
        if (!match) return;
        envVars.add(match[1]); // Name only: values stay out of the map.
        // "postgresql+asyncpg://" names the driver after the plus.
        const scheme = SCHEMES[match[2]] ?? SCHEMES[(match[2] ?? '').replace(/\+[^:]*/, '')];
        if (scheme) addDatastore(scheme, { file: path, line: index + 1, detail: match[1] });
      });
    } else if (Object.hasOwn(OTHER_RUNTIMES, name)) {
      const service = serviceAt(dir);
      if (!service.runtime || service.runtime === 'container') service.runtime = OTHER_RUNTIMES[name];
    }
  }

  if (services.size === 0 && files.some((file) => file.path === 'index.html')) {
    Object.assign(serviceAt('.'), { runtime: 'static', framework: 'HTML', kind: 'static', evidence: [{ file: 'index.html', line: 1, detail: 'index.html' }] });
  }
  for (const service of services.values()) {
    service.kind ??= 'web';
    if (commands.has(service.path) && service.kind === 'web' && !service.hasDockerfile && !service.hasStart) {
      service.start = ['sh', '-c', commands.get(service.path)];
    } else if (service.runtime === 'python' && !service.hasDockerfile) {
      service.start = pythonStart(service, entries);
    }
    // A Dockerfile Cloudhop wrote earlier still needs the whole repo to build.
    const own = service.hasDockerfile && !generated.has(service.path);
    if (service.runtime === 'node' && !own && service.path !== '.' && roots.has('.') && PLAIN_PATH.test(service.path)) {
      service.workspace = { ...roots.get('.'), rootBuild, order: buildOrder(service.path, new Set()) };
    }
  }

  // The start script of a workspace root starts the apps inside it, and Python files without a web framework (scripts,
  // notebooks) are not an app: neither is a service of its own next to a real one.
  const isSide = (service) => !service.hasDockerfile && !service.framework
    && (roots.has(service.path) || (!starts(service) && service.runtime === 'python'));
  const main = [...services.values()].filter((service) => !isSide(service));
  const list = main.length ? main : [...services.values()];
  for (const service of services.values()) {
    if (!list.includes(service)) unknowns.push(`${service.path}: left out, because it is not a web app of its own`);
  }
  if (list.length === 0) unknowns.push('No runnable service found. Is the app in a language other than Node or Python, or in an excluded folder?');
  for (const service of list) {
    if (!BUILT_IN.includes(service.runtime) && !service.hasDockerfile) {
      unknowns.push(`${service.path}: ${service.runtime} has no built-in build support yet and no Dockerfile`);
    }
    if (service.kind === 'web' && !service.framework && !service.hasDockerfile) {
      unknowns.push(`${service.path}: no known framework found, so start command needs confirming`);
    }
    if (service.framework === 'FastAPI' && !service.hasDockerfile && !service.start) unknowns.push(`${service.path}: no file that creates the FastAPI app was found, so main:app is assumed`);
    if (service.hasDockerfile && !service.port) {
      const port = service.kind === 'static' ? 80 : service.runtime === 'python' ? 8000 : 3000;
      unknowns.push(`${service.path}: the Dockerfile names no port, so ${port} is assumed. Add an EXPOSE line if the app uses another`);
    }
  }
  // SQLite, or a database named only in a compose file, next to a Postgres the code itself uses: a development tool.
  const fromCode = (store) => store.evidence.some((item) => !String(item.detail).startsWith('image '));
  const hasPostgres = datastores.has('postgres') && fromCode(datastores.get('postgres'));
  for (const store of datastores.values()) {
    store.local = hasPostgres && !['postgres', 'redis'].includes(store.kind) && (store.kind === 'sqlite' || !fromCode(store));
    if (store.local) unknowns.push(`${store.kind}: looks like a development tool next to Postgres, so the server runs without it`);
  }
  if (bindings.has('AWS SDK') || bindings.has('AWS SDK v2')) unknowns.push('Generic AWS SDK found. Source is not scanned yet, so which services it calls is unknown.');
  for (const path of new Set(workers.map((worker) => worker.path))) {
    unknowns.push(`${path}: background worker found. Cloudhop starts only the web process, so start the worker from it or run the worker elsewhere`);
  }
  if (workers.length > 0 && !datastores.has('redis') && !datastores.has('rabbitmq')) unknowns.push('Background worker found, but its message broker was not detected.');

  return { services: list, datastores: [...datastores.values()], workers, bindings: [...bindings.values()], envVars: [...envVars], unknowns };
}
