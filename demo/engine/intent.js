// Maps a typed request to a proposal. Proposes only: nothing runs until the user approves.
// ponytail: keyword rules, so phrasing outside them gets a help message. Add an LLM that outputs this same shape when free-form chat matters.

// Same words as backend/cloudhop/intent.py, so the demo understands every cloud the dashboard can connect.
const CLOUD_WORDS = { aws: 'aws', amazon: 'aws', gcp: 'gcp', google: 'gcp', digitalocean: 'digitalocean', hetzner: 'hetzner', hostinger: 'hostinger' };
const CLOUD_NAMES = { aws: 'AWS', gcp: 'GCP', digitalocean: 'DigitalOcean', hetzner: 'Hetzner', hostinger: 'Hostinger' };
const CLOUD_PATTERN = Object.keys(CLOUD_WORDS).join('|');
const SPELLINGS = [[/\bdigital ocean\b/g, 'digitalocean'], [/\bgoogle cloud( platform)?\b/g, 'google'], [/\bamazon web services\b/g, 'amazon']];
// Clouds people name that Cloudhop cannot deploy to. Without this, "deploy to azure" would read as "deploy".
const OTHER_CLOUDS = { azure: 'Azure', oracle: 'Oracle Cloud', linode: 'Linode', akamai: 'Akamai', vultr: 'Vultr', ovh: 'OVH', scaleway: 'Scaleway', alibaba: 'Alibaba Cloud', ibm: 'IBM Cloud' };
// Same list prices as the backend's plans.server_monthly: the one server Cloudhop deploys, before traffic.
// Hostinger is left out on purpose: it is a VPS the user already pays for, so there is no estimate.
const SERVER_MONTHLY = { aws: 20, gcp: 18, digitalocean: 6, hetzner: 5 };
// Mirrors plans.cost_change: nothing is removed by approving, so `to` includes the server left as standby, and
// `afterRemoving` is the total once that one is destroyed.
function costChange(running, target, standby = null) {
  const before = [...new Set(running.filter(Boolean))];
  const after = [...new Set([...before, target])];
  if (after.some((cloud) => SERVER_MONTHLY[cloud] === undefined)) return null;
  const sum = (clouds) => clouds.reduce((total, cloud) => total + SERVER_MONTHLY[cloud], 0);
  return { from: sum(before), to: sum(after), afterRemoving: standby && standby !== target ? sum(after) - SERVER_MONTHLY[standby] : null, standby,
    currency: 'USD', estimated: true, pricesVerified: false, note: 'List prices for the servers alone, before traffic, taxes and credits.' };
}
const HELP = 'Try "deploy to aws", "switch to gcp", "roll back", "plan on aws", "check aws connection", "destroy aws" or "refresh costs".';
// Same guards as backend/cloudhop/intent.py: a keyword inside a question or a "don't" is not a request.
const NOT_A_REQUEST = /\b(not|cannot|never|dont|cancel|stop|avoid|why|whats?|how|when|where|whether|if|show|tell|explain)\b|n['\u2019]t\b|^\W*(who|which|is|are|was|were|does|did|has|have|should|do (i|we|you|they)|(can|could|would|will|may)(?! you))\b/;
const SWITCH = /\b(switch|move|migrate|hop)\b/;
const ROLLBACK = /\b(roll(ing)? ?back|undo|revert|go back)\b/;
const DESTROY = /\b(destroy|delete|tear ?down|remove)\b/;
const DEPLOY = /\b(re)?deploy\b|\b(ship|launch|go live)\b|\bpush( the)? latest\b|\brelease\b(?! notes?)|\bupdate\b(?=\W*$| (it|now|on|to|please)\b| (the |my |this )?(app|site|server|website)\b)/;
const OLD_VERSION = /\b(commit|deploy|deployment|release|version|change|changes|merge)\b/;

function mentionedClouds(text) {
  return [...text.matchAll(new RegExp(`\\b(${CLOUD_PATTERN})\\b`, 'g'))].map((match) => CLOUD_WORDS[match[1]]);
}

export function proposalFor(text, project) {
  const input = SPELLINGS.reduce((said, [spelling, word]) => said.replace(spelling, word), String(text ?? '').toLowerCase());
  const connected = Object.keys(project.clouds);
  const clouds = mentionedClouds(input);
  const { active, previous } = project;
  // Every server still billed (the mock works it out from the reports, like the backend); null means unknown.
  const billed = 'servers' in project ? project.servers : [active, previous];
  const costs = (target, standby = null) => (billed === null ? null : costChange(billed, target, standby));
  const requireConnected = (cloud) => (connected.includes(cloud) ? null : { reply: `${CLOUD_NAMES[cloud]} is not connected yet.` });
  const onlyOr = (cloud) => cloud ?? active ?? (connected.length === 1 ? connected[0] : null);

  if (NOT_A_REQUEST.test(input)) return { reply: `Nothing proposed: that reads as a question or a request not to do something. ${HELP}` };
  if (/\bcosts?\s+(to|of|for)\b/.test(input) && [SWITCH, ROLLBACK, DESTROY].some((words) => words.test(input))) {
    return { reply: 'Is that about costs, or a change? Say "refresh costs" to see spending, or name just the change, like "switch to gcp".' };
  }
  const other = input.match(new RegExp(`\\b(${Object.keys(OTHER_CLOUDS).join('|')})\\b`))?.[1];
  if (other && [SWITCH, ROLLBACK, DESTROY, DEPLOY, /\b(plan|verify|check)\b/].some((words) => words.test(input))) {
    return { reply: `Cloudhop does not work with ${OTHER_CLOUDS[other]}. It can use ${Object.values(CLOUD_NAMES).join(', ')}.` };
  }
  // "Undo the switch" is a rollback, unless it names a cloud the app is not on.
  const undoSwitch = ROLLBACK.test(input) && SWITCH.test(input);
  const last = clouds[clouds.length - 1];
  if (undoSwitch && last && last !== active) return { reply: `App is not on ${CLOUD_NAMES[last]}, so there is no switch to it to undo. Say "roll back" to go back to the previous cloud.` };
  if (SWITCH.test(input) && !undoSwitch) {
    const target = input.match(new RegExp(`\\bto\\s+(${CLOUD_PATTERN})\\b`))?.[1];
    const cloud = target ? CLOUD_WORDS[target] : mentionedClouds(input.replace(new RegExp(`\\bfrom (${CLOUD_PATTERN})\\b`, 'g'), '')).at(-1);
    if (!cloud) return { reply: 'Which cloud should it move to?' };
    if (cloud === active) return { reply: `App is already on ${CLOUD_NAMES[cloud]}.` };
    if (!active) return { reply: 'Nothing is deployed yet. Deploy first, then switch.' };
    if (project.portability === 'redesign' || project.portability === 'blocked') {
      return { reply: 'Switch refused: portability report found parts that cannot move automatically. Fix those first.' };
    }
    return requireConnected(cloud) ?? {
      action: 'switch', cloud, source: active, costChange: costs(cloud, active),
      summary: `Move app from ${CLOUD_NAMES[active]} to ${CLOUD_NAMES[cloud]}`,
      warnings: [
        'App stops accepting requests while the database is copied. Larger databases mean longer downtime.',
        'Public address changes. Update your DNS afterwards.',
        `Both clouds bill until you destroy ${CLOUD_NAMES[active]}.`,
      ],
    };
  }
  if (ROLLBACK.test(input)) {
    if (OLD_VERSION.test(input) && !undoSwitch) return { reply: 'Rolling back returns the app to its previous cloud, not to older code. To undo a deploy, revert the commit in your repo, then deploy again.' };
    if (!previous || !active) return { reply: 'There is no previous cloud to roll back to.' };
    const named = clouds.filter((cloud) => cloud !== active).at(-1);
    if (named && named !== previous) return { reply: `The previous cloud is ${CLOUD_NAMES[previous]}, not ${CLOUD_NAMES[named]}. Say "roll back" to return to ${CLOUD_NAMES[previous]}, or "switch to ${named}" to move the app and its data there.` };
    return {
      action: 'rollback', cloud: previous, source: active, costChange: costs(previous, active),
      summary: `Go back from ${CLOUD_NAMES[active]} to ${CLOUD_NAMES[previous]}`,
      warnings: [`Data written on ${CLOUD_NAMES[active]} since the switch will not be copied back.`],
    };
  }
  if (DESTROY.test(input)) {
    if (new Set(clouds).size > 1) return { reply: 'Destroy one cloud at a time. Say which one, like "destroy aws".' };
    const cloud = clouds[0];
    if (!cloud) return { reply: 'Say which cloud to destroy.' };
    return requireConnected(cloud) ?? {
      action: 'destroy', cloud, source: '', confirmText: cloud,
      summary: `Permanently delete everything Cloudhop created on ${CLOUD_NAMES[cloud]}`,
      warnings: [cloud === active ? 'This is your live cloud. Your app and its database will be gone.' : cloud === previous ? 'Its database copy will be gone, so rolling back will no longer be possible.' : 'The server and any data left on it will be gone.'],
    };
  }
  if (/\b(cost|costs|spend|credit|credits|bill|refresh)\b/.test(input)) {
    const cloud = onlyOr(clouds[0]);
    if (!cloud) return { reply: 'Connect a cloud first.' };
    return requireConnected(cloud) ?? { action: 'report', cloud, source: '', summary: `Refresh cost data from ${CLOUD_NAMES[cloud]}`, warnings: cloud === 'aws' ? ['AWS charges about $0.01 for each cost query.'] : [] };
  }
  if (/\b(verify|check|test)\b/.test(input)) {
    const cloud = onlyOr(clouds[0]);
    if (!cloud) return { reply: 'Connect a cloud first.' };
    return requireConnected(cloud) ?? { action: 'verify', cloud, source: '', summary: `Check connection to ${CLOUD_NAMES[cloud]}`, warnings: [] };
  }
  if (/\bplan\b/.test(input)) {
    const cloud = onlyOr(clouds[0]);
    if (!cloud) return { reply: 'Connect a cloud first.' };
    return requireConnected(cloud) ?? { action: 'plan', cloud, source: '', summary: `Preview changes on ${CLOUD_NAMES[cloud]} without applying them`, warnings: [] };
  }
  if (DEPLOY.test(input)) {
    const cloud = onlyOr(clouds[0]);
    if (!cloud) return { reply: 'Say which cloud to deploy to.' };
    if (active && cloud !== active) return { reply: `App runs on ${CLOUD_NAMES[active]}. Say "switch to ${cloud}" to move it.` };
    return requireConnected(cloud) ?? {
      action: 'deploy', cloud, source: '', costChange: active ? null : costs(cloud),
      summary: `Deploy latest default branch to ${CLOUD_NAMES[cloud]}`,
      warnings: [active ? 'The app restarts with the new version, so it can be away for a moment. If it does not start, the version running now comes back.'
        : 'Creates one small VM and a public address. You start paying the cloud provider.'],
    };
  }
  return { reply: HELP };
}
