// The demo's request parser must pick the cloud the user names, for every cloud the dashboard can connect.
// Run: node demo/engine/intent.test.mjs (CI runs it). intent.js is an ES module without a .mjs name, so it is loaded as source.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const source = readFileSync(new URL('./intent.js', import.meta.url), 'utf8');
const { proposalFor } = await import(`data:text/javascript,${encodeURIComponent(source)}`);
const project = (clouds, active = 'aws') => ({ clouds: Object.fromEntries(['aws', ...clouds].map((cloud) => [cloud, {}])), active, previous: null, portability: 'auto' });

for (const [cloud, name] of [['digitalocean', 'DigitalOcean'], ['hetzner', 'Hetzner'], ['hostinger', 'Hostinger']]) {
  const connected = project([cloud]);
  const moved = proposalFor(`switch to ${cloud}`, connected);
  assert.equal(moved.action, 'switch', `switch to ${cloud}: ${JSON.stringify(moved)}`);
  assert.equal(moved.cloud, cloud);
  assert.equal(proposalFor(`destroy ${cloud}`, connected).cloud, cloud);
  assert.equal(proposalFor(`verify ${cloud}`, connected).cloud, cloud);
  assert.equal(proposalFor(`plan on ${cloud}`, connected).cloud, cloud);
  assert.equal(proposalFor(`switch to ${cloud}`, project([])).reply, `${name} is not connected yet.`);
}
assert.equal(proposalFor('switch to gcp', project(['gcp'])).cloud, 'gcp', 'the first two clouds still work');
// Cost change for every cloud: an estimate with real numbers, or none for Hostinger (a VPS the user already pays for).
const prices = { aws: 20, gcp: 18, digitalocean: 6, hetzner: 5 };
for (const cloud of ['gcp', 'digitalocean', 'hetzner', 'hostinger']) {
  const change = proposalFor(`switch to ${cloud}`, project([cloud])).costChange;
  if (cloud === 'hostinger') assert.equal(change, null);
  else assert.deepEqual([change.from, change.to, change.afterRemoving], [20, 20 + prices[cloud], prices[cloud]], cloud);
  const first = proposalFor(`deploy to ${cloud}`, project([cloud], null)).costChange;
  if (cloud === 'hostinger') assert.equal(first, null);
  else assert.deepEqual([first.from, first.to, first.afterRemoving], [0, prices[cloud], null], `deploy ${cloud}`);
}
const back = proposalFor('roll back', { ...project(['hetzner'], 'hetzner'), previous: 'aws' }).costChange;
assert.deepEqual([back.from, back.to, back.afterRemoving], [25, 25, 20], 'rollback keeps both servers');
// With the full list of billed servers (AWS, GCP, Hetzner after two switches), every one is counted; null means unknown.
const chain = { ...project(['gcp', 'hetzner'], 'hetzner'), previous: 'gcp', servers: ['aws', 'gcp', 'hetzner'] };
const rolled = proposalFor('roll back', chain).costChange;
assert.deepEqual([rolled.from, rolled.to, rolled.afterRemoving], [43, 43, 38]);
assert.equal(proposalFor('roll back', { ...chain, servers: null }).costChange, null);
// What counts as a request. The backend's test_generate.py checks the same file, so the two copies cannot drift.
const onGcp = { ...project(['gcp'], 'gcp'), previous: 'aws' };
for (const [text, action] of JSON.parse(readFileSync(new URL('./intent.cases.json', import.meta.url), 'utf8'))) {
  assert.equal(proposalFor(text, onGcp).action ?? null, action, text);
}
console.log('demo intent: ok');
